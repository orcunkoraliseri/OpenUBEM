import ctypes
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim import general_model as G
from openubem.gpusim import us_systems as U
from openubem.gpusim.shading import compute_building_shadows
from tests.gpusim.test_us_systems import _load_fixtures

HEADER = Path(G.__file__).parent / "backends" / "kernel" / "us_single_zone.h"
REL_TOL = 1.0e-3
ABS_TOL_KWH = 0.05

_WRAPPER = r"""
#include <math.h>
#define GPUSIM_FN static inline
#define GPUSIM_GLOBAL
#define GPUSIM_GLOBAL_CONST const
#include "us_single_zone.h"

extern "C" void run(const float *s, float oa_frac, const double *x, int n, double *out) {
    float mass_prev = 0.0f;
    for (int i = 0; i < n; ++i) {
        UsSzOut o;
        us_sz_step(s, oa_frac, (float)x[i], (float)x[n + i], (float)x[2 * n + i], (float)x[3 * n + i],
                   (float)x[4 * n + i], (float)x[5 * n + i], (float)x[6 * n + i], mass_prev, &o);
        mass_prev = o.mass_run;
        out[i] = o.fan_w;
        out[n + i] = o.cool_w;
        out[2 * n + i] = o.heat_elec_w + o.defrost_w;
        out[3 * n + i] = o.gas_w;
        out[4 * n + i] = o.coil_total_w;
        out[5 * n + i] = o.coil_sens_w;
        out[6 * n + i] = o.coil_heat_w;
    }
}
"""


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        pytest.skip("no C++ compiler")
    tmp = tmp_path_factory.mktemp("us_sz")
    (tmp / "w.cpp").write_text(_WRAPPER)
    lib = tmp / "libussz.so"
    subprocess.run(
        [compiler, "-O2", "-std=c++17", "-shared", "-fPIC", f"-I{HEADER.parent}", "-o", str(lib), str(tmp / "w.cpp")],
        check=True,
    )
    fn = ctypes.CDLL(str(lib)).run
    fn.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    return fn


def test_kernel_matches_python_model(kernel):
    meta, data = _load_fixtures()
    for stem, m in meta.items():
        spec = U.parse_system(m["system"])
        design = m["design"]
        info = {"single_zone": {"spec": spec, "elevation": m["elevation"]}, "supply_max": None,
                "sf_heat": 1.0, "sf_cool": 1.0, "v_oa": design["oa_flow"]}
        sized = U.size(
            spec,
            {k: v for k, v in design.items() if not k.endswith("_avg")},
            m["elevation"],
        )
        peaks = np.zeros(G.SYS_OUT_HDR, dtype=np.float32)
        peaks[4:9] = [
            design["heat_load"],
            design["heat_t_zone"],
            design["heat_w_zone"],
            design["heat_t_out"],
            design["heat_w_out"],
        ]
        peaks[9:14] = [
            design["cool_load"],
            design["cool_t_zone"],
            design["cool_w_zone"],
            design["cool_t_out"],
            design["cool_w_out"],
        ]
        if design.get("heat_flow"):
            peaks[14] = design["heat_flow"]
        if design.get("cool_flow"):
            peaks[15] = design["cool_flow"]
        row = np.zeros(G.SYS_STRIDE, dtype=np.float32)
        G._size_single_zone(row, info, peaks)
        x = np.ascontiguousarray(data[stem][0], dtype=np.float64)
        n = x.shape[1]
        out = np.zeros((7, n))
        kernel(row.ctypes.data, float(sized["oa_fraction"]), x.ctypes.data, n, out.ctypes.data)
        ref = U.simulate(sized, *x)
        expected = (
            ref["fan"], ref["cooling"], np.asarray(ref["heating_elec"]) + np.asarray(ref["defrost"]),
            ref["gas"], ref["coil_total"], ref["coil_sensible"], ref["heat_delivered"],
        )
        for k, series in enumerate(expected):
            a = float(np.sum(series)) / m["sph"] / 1000.0
            b = float(out[k].sum()) / m["sph"] / 1000.0
            assert abs(b - a) <= max(REL_TOL * abs(a), ABS_TOL_KWH), f"{stem} {k}: kernel {b} python {a}"


def test_wall_shared_with_a_neighbour_is_in_shade():
    wall = np.array([[0.0, 0.0, 3.0], [0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 0.0, 3.0]])
    neighbour = np.array([[5.0, 0.0, 6.0], [5.0, 0.0, 0.0], [20.0, 0.0, 0.0], [20.0, 0.0, 6.0]])
    sun = np.tile(np.array([0.0, -0.6, 0.8]), (8760, 1))
    args = ([wall], np.array([[0.0, -1.0, 0.0]]), np.array([True]), [neighbour], sun)
    plain, dome_plain, _ = compute_building_shadows(*args, device="cpu")
    shared, dome_shared, _ = compute_building_shadows(*args, device="cpu", party_walls=True)
    assert plain[0, 0] == pytest.approx(1.0)
    assert shared[0, 0] == pytest.approx(0.5)
    assert dome_shared[0] == pytest.approx(0.5 * dome_plain[0])


def test_host_single_zone_end_to_end_matches_python_model():
    from openubem.gpusim.backends.general_host import run_general_host
    from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim
    from tests.gpusim.test_us_fresh_air import _single, _weather
    from tests.gpusim.test_us_room_load import GAIN_W

    idf = _single(GAIN_W, "unitary", oa=("Flow/Person", "0.01", "0", "0"))
    start = idf.index("HVACTemplate:Zone:Unitary,")
    unitary = (
        "HVACTemplate:Zone:Unitary,Z1,Sys_Z1,Tstat,autosize,,,Flow/Person,0.01,0,0,,,None;\n"
        "HVACTemplate:System:Unitary,Sys_Z1,,Z1,autosize,,0.6,600.0,0.9,1.0,"
        "SingleSpeedDX,,12.8,autosize,autosize,3.0,Gas,,autosize,,0.8,,,,,DifferentialDryBulb;\n"
    )
    idf = (
        "Site:Location,Test,40.0,-74.0,-5.0,0.0;\n"
        + idf[:start]
        + unitary
    )
    adapted, _ = adapt_us_idf_for_gpusim(idf)
    weather = _weather(30.0, 0.012)
    compiled = G._compile_one_general_building(
        adapted, "sz_e2e", [Path(".")], weather, compute_shading=False
    )
    batch = G.pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    pre = run_general_host(G.sizing_batch(batch), [weather], max_workers=1)
    sized_batch = G.size_zone_systems(batch, pre.zone_peak_flow_m3_s)
    res = run_general_host(sized_batch, [weather], max_workers=1, record_zone_temp=True)

    info = batch.zone_sys_info[0]
    p = pre.zone_peak_flow_m3_s[0]
    design = {
        "heat_load": float(p[4]) * info["sf_heat"],
        "heat_t_zone": float(p[5]),
        "heat_w_zone": float(p[6]),
        "heat_t_out": float(p[7]),
        "heat_w_out": float(p[8]),
        "cool_load": float(p[9]) * info["sf_cool"],
        "cool_t_zone": float(p[10]),
        "cool_w_zone": float(p[11]),
        "cool_t_out": float(p[12]),
        "cool_w_out": float(p[13]),
        "heat_flow": float(p[14]) * info["sf_heat"] if float(p[14]) > 0.0 else None,
        "cool_flow": float(p[15]) * info["sf_cool"] if float(p[15]) > 0.0 else None,
        "oa_flow": info["v_oa"],
    }
    sized = U.size(info["single_zone"]["spec"], design, info["single_zone"]["elevation"])
    sph = int(batch.steps_per_hour)
    t_z = res.zone_mean_air_temp_c[0].astype(np.float64)
    w_z = np.full(8760 * sph, 0.010, dtype=np.float64)
    q_c = np.repeat(res.hourly_cooling_j[0] / 3600.0, sph)
    q_h = np.repeat(res.hourly_heating_j[0] / 3600.0, sph)
    pb = np.full(8760 * sph, float(weather.baro_press[0]), dtype=np.float64)
    t_o = weather.dry_bulb.astype(np.float64)
    w_o = weather.hum_rat.astype(np.float64)
    py_res = U.simulate(sized, t_z, w_z, q_c, q_h, t_o, w_o, pb)
    fan_host = float(res.hourly_fan_j.sum()) / 3.6e6
    cool_host = float(res.hourly_cooling_elec_j.sum()) / 3.6e6
    fan_py = float(np.sum(py_res["fan"])) / sph / 1000.0
    cool_py = float(np.sum(py_res["cooling"])) / sph / 1000.0
    assert sized_batch.zone_sys[0, 2] == pytest.approx(sized["flow"], rel=1.0e-5)
    assert fan_host == pytest.approx(fan_py, rel=0.05, abs=1.0)
    assert cool_host == pytest.approx(cool_py, rel=0.05, abs=1.0)
