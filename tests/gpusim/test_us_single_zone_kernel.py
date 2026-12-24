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
        sized = U.size(spec, design, m["elevation"])
        peaks = np.zeros(G.SYS_OUT_HDR)
        peaks[4:9] = 1.0
        peaks[9:14] = 1.0
        row = np.zeros(G.SYS_STRIDE, dtype=np.float32)
        original = U.size
        U.size = lambda *a, **k: sized
        try:
            G._size_single_zone(row, info, peaks)
        finally:
            U.size = original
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
