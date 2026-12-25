import ctypes
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim import general_model as G
from openubem.gpusim import us_other_systems as other
from openubem.gpusim.subset import parse_expidf
from openubem.gpusim.us_adapter import _covered_unit_zones
from tests.gpusim import us_other_templates as T

KERNEL = Path(G.__file__).parent / "backends" / "kernel"
PB = 101000.0
ELEV = 10.0

_WRAPPER = r"""
#include <math.h>
#define GPUSIM_FN static inline
#define GPUSIM_GLOBAL
#define GPUSIM_GLOBAL_CONST const
#define GPUSIM_FMAX(a, b) ((a) > (b) ? (a) : (b))
#define GPUSIM_FMIN(a, b) ((a) < (b) ? (a) : (b))
#define GPUSIM_FABS(a) fabsf(a)
#include "us_single_zone.h"
#include "us_vav.h"
#include "us_other.h"

extern "C" void zone_step(const float *s, const float *lp, float *lead, const float *x, float *out) {
    float pw[8] = {0};
    float t, m, w, q, ch, cc;
    us_ot_zone_step(s, lp, lead, x[0], x[1], x[2], x[3], 1, 1, x[4], x[5], x[6], x[7], &t, &m, &w, &q, &ch, &cc, pw);
    for (int i = 0; i < 8; ++i) out[i] = pw[i];
    out[8] = t; out[9] = ch; out[10] = cc; out[11] = q;
}

extern "C" void plant_step(int type, const float *sys, float *out, int stride, int out_stride, int hdr) {
    us_ot_building_step(type, 0, 1, 0, 0, 1.0f, sys, out, stride, out_stride, hdr);
}
"""


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        pytest.skip("no C++ compiler")
    tmp = tmp_path_factory.mktemp("us_other")
    (tmp / "w.cpp").write_text(_WRAPPER)
    lib = tmp / "libusother.so"
    subprocess.run(
        [compiler, "-O2", "-std=c++17", "-shared", "-fPIC", f"-I{KERNEL}", "-o", str(lib), str(tmp / "w.cpp")],
        check=True,
    )
    return ctypes.CDLL(str(lib))


def _ptr(a):
    return a.ctypes.data_as(ctypes.c_void_p)


def _sized(kind):
    spec = T.spec(kind)
    rows, lead = other.size_units(kind, spec, [T.RECORD], ELEV)
    row = np.zeros(32, dtype=np.float32)
    row[0] = other.KIND_CODES[kind]
    for k, v in rows[0].items():
        row[k] = v
    return spec, rows[0], row, np.asarray(lead, dtype=np.float32)


def _zone(kernel, row, lp, cooling, load, w_z, t_out, w_out, water=None):
    coeff = 2000.0
    heat_sp, cool_sp = 21.0, 24.0
    sp = cool_sp if cooling else heat_sp
    rhs = coeff * sp + (load if cooling else -load)
    x = np.asarray([coeff, rhs, heat_sp, cool_sp, w_z, t_out, w_out, PB], dtype=np.float32)
    lead = np.zeros(68, dtype=np.float32)
    if water is not None:
        lead[26], lead[29] = 1.0, water
    out = np.zeros(12, dtype=np.float32)
    kernel.zone_step(_ptr(row), _ptr(lp), _ptr(lead), _ptr(x), _ptr(out))
    return out.astype(float), sp


CASES = [(True, 800.0, 30.0), (True, 9000.0, 35.0), (False, 700.0, -5.0), (False, 20000.0, -12.0), (False, 500.0, 25.0)]


def _close(got, want):
    assert got == pytest.approx(want, rel=3.0e-3, abs=1.0)


@pytest.mark.parametrize("cooling,load,t_out", CASES)
def test_water_heat_pump_unit(kernel, cooling, load, t_out):
    spec, row, s, lp = _sized("wshp")
    z = {
        "mass": row[9], "oa_mass": row[11], "flow": row[2], "cool_cap": row[12], "cool_sens": row[13],
        "cool_power": row[14], "heat_cap": row[15], "heat_power": row[16], "fan_power": row[10],
        "backup_cap": row[17],
    }
    out, sp = _zone(kernel, s, lp, cooling, load, 0.007, t_out, 0.006, water=25.0)
    water_t = other.clip(
        25.0 + spec["pump_motor_eff"] * lp[1] / (lp[0] * np.prod(other.water_props(25.0))),
        spec["loop_min_t"], spec["loop_max_t"],
    )
    want = other.wshp_zone_step(
        spec, z, sp, 0.007, -load if cooling else 0.0, 0.0 if cooling else load, t_out, 0.006, PB, water_t
    )
    _close(out[0], want["fan"])
    _close(out[1], want["cooling"])
    _close(out[2], want["heating_elec"] + want["backup"])
    _close(out[4], want["source"])


@pytest.mark.parametrize("cooling,load,t_out", CASES)
def test_fan_coil_unit(kernel, cooling, load, t_out):
    spec, row, s, lp = _sized("fancoil")
    lead = np.zeros(32 + len(lp), dtype=np.float32)
    lead[32:] = lp
    z = {
        "mass": row[9], "oa_mass": row[11], "fan_power": row[10], "cool_cap": row[12], "cool_ua": row[18],
        "heat_cap": row[15],
    }
    out, sp = _zone(kernel, s, lead[32:], cooling, load, 0.008, t_out, 0.009)
    cool, heat = other.fancoil_zone_step(
        spec, z, sp, 0.008, -load if cooling else 0.0, 0.0 if cooling else load, t_out, 0.009, PB
    )
    _close(out[0], row[10])
    if cooling and out[10] > 0.0:
        _close(out[10], cool)
    if not cooling and out[9] > 0.0:
        _close(out[9], heat)


@pytest.mark.parametrize("cooling,load,t_out", CASES)
def test_ptac_unit(kernel, cooling, load, t_out):
    spec, row, s, lp = _sized("ptac")
    z = {
        "mass": row[9], "fan_power": row[10], "oa_fraction": row[11], "cool_cap": row[12], "a0": row[13],
        "flow": row[2], "heat_cap": row[15], "shr": 0.0,
    }
    out, sp = _zone(kernel, s, lp, cooling, load, 0.008, t_out, 0.009)
    fan, cool, gas = other.ptac_zone_step(
        spec, z, sp, 0.008, -load if cooling else 0.0, 0.0 if cooling else load, t_out, 0.009, PB
    )
    _close(out[0], fan)
    _close(out[1], cool)
    _close(out[3], gas)


def _plant(kernel, kind, lp, q0, q1, flag, water=None):
    stride, out_stride, hdr = 192, 68 + 9 * 8760, 68
    sys = np.zeros(stride, dtype=np.float32)
    sys[0] = other.KIND_CODES[kind]
    sys[32 : 32 + len(lp)] = lp
    out = np.zeros(out_stride, dtype=np.float32)
    out[20], out[21], out[22] = q0, q1, flag
    if water is not None:
        out[26], out[29] = 1.0, water
    kernel.plant_step(other.KIND_CODES[kind], _ptr(sys), _ptr(out), stride, out_stride, hdr)
    e = out[hdr:].reshape(9, 8760)[:, 0].astype(float)
    return out, e


@pytest.mark.parametrize("water,source", [(20.0, -40000.0), (25.0, 3000.0), (32.9, 9000.0)])
def test_water_loop(kernel, water, source):
    spec, _, _, lp = _sized("wshp")
    loop = {"flow": lp[0], "pump_power": lp[1], "boiler_cap": lp[3]}
    out, e = _plant(kernel, "wshp", lp, source, 0.0, 1.0, water=water)
    rho, cp = other.water_props(water)
    mcp = loop["flow"] * rho * cp
    row, _ = other.wshp_loop_step(
        spec, loop, [], [(21.0, 0.007, -1.0, 0.0)], (20.0, 0.007, PB), water
    )
    _close(e[7], row["pump"])
    _close(e[6], row["gas"])
    pumped = water + spec["pump_motor_eff"] * loop["pump_power"] / mcp
    want = min(max(pumped, spec["loop_min_t"]), spec["loop_max_t"]) + source / mcp
    assert out[29] == pytest.approx(want, abs=0.01)


def test_fan_coil_plant(kernel):
    spec, row, _, lp = _sized("fancoil")
    _, e = _plant(kernel, "fancoil", lp, 9000.0, 4000.0, 0.0)
    zone = {"fan_power": row[10], "cool_cap": row[12], "heat_cap": row[15]}
    original = other.fancoil_zone_step
    other.fancoil_zone_step = lambda *a: (9000.0, 4000.0)
    try:
        got = other.simulate_fancoil(spec, [zone], [[0.0]], [[0.0]], [[0.0]], [[0.0]], [0.0], [0.0], [PB], [3.6e6])
    finally:
        other.fancoil_zone_step = original
    _close(e[4], got["cooling"])
    _close(e[6], got["gas"])
    _close(e[7], got["pump"])


def _idf(kind, plant_types):
    zone = "HVACTemplate:Zone:" + kind + "," + ",".join(T.ZONES[{"WaterToAirHeatPump": "wshp", "FanCoil": "fancoil", "PTAC": "ptac"}[kind]]) + ";\n"
    return parse_expidf(zone + "".join(f"{p},x;\n" for p in plant_types))


def test_only_validated_types_are_reported_as_covered():
    assert other.VALIDATED_KINDS == ("wshp", "fancoil", "ptac")
    assert _covered_unit_zones(_idf("WaterToAirHeatPump", other.PLANT_TYPES["wshp"])) == {"z"}
    assert _covered_unit_zones(_idf("FanCoil", other.PLANT_TYPES["fancoil"])) == {"z"}
    assert _covered_unit_zones(_idf("PTAC", ())) == {"z"}
