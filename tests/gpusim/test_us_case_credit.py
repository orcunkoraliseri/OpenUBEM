"""T26h: refrigerated case credits reach the room heat and moisture balance."""

from __future__ import annotations

import ctypes
from pathlib import Path
import subprocess

import numpy as np
import pytest

from openubem.gpusim.backends import general_host
from openubem.gpusim.general_model import (
    _compile_one_general_building,
    pack_compiled_general_buildings,
)
from openubem.gpusim.subset import parse_expidf
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim
from openubem.gpusim.us_case_credit import build_zone_cases

from tests.gpusim.test_us_fresh_air import _single, _weather
from tests.gpusim.test_us_room_load import GAIN_W, _kwh, _solve

PB_AUSTIN = 99600.0

CURVES = """
Curve:Cubic,RH,-0.4641,0.0268,0,0,17.32,80;
Curve:Cubic,MultiShelf,0.026526281,0.001078032,-6.02558e-05,1.23732e-06,-35,20;
Curve:Cubic,SingleShelf,0.020375634,0.000243779,1.14001e-05,1.81142e-07,-35,20;
Schedule:Compact,DefLow,ON/OFF,Through: 12/31,For: AllDays,Interpolate: Average,
  Until: 4:00,0,Until: 4:20,1,Until: 14:00,0,Until: 14:20,1,Until: 24:00,0;
Schedule:Compact,DefMed,ON/OFF,Through: 12/31,For: AllDays,Interpolate: Average,
  Until: 8:00,0,Until: 8:20,1,Until: 18:00,0,Until: 18:20,1,Until: 24:00,0;
Schedule:Compact,DefOff,ON/OFF,Through: 12/31,For: AllDays,Interpolate: Average,
  Until: 11:00,0,Until: 11:20,1,Until: 23:00,0,Until: 23:20,1,Until: 24:00,0;
"""

_CASE = (
    "Refrigeration:Case,{name},,Z1,23.9,55,{cap},{lhr},0.85,{length},{tcase},{ltype},{curve},"
    "{fan},{fan},{light},{light},,1,{asw},0,{astype},-10,1.5,1,{dp},{dtype},{dsched},,"
    "{ctype},,0,,,,0;\n"
)


def _cases_idf() -> str:
    rows = (
        ("LT", 615.8, 0.13, 8.168, -23.3, "RelativeHumidityMethod", "RH", 57.9, 99.8, 70, "Constant", 1106.5,
         "HotGasWithTemperatureTermination", "DefLow", "CaseTemperatureMethod"),
        ("DD", 1890, 0.3, 8.377, -1.1, "CaseTemperatureMethod", "MultiShelf", 78.7, 307.3, 218.7, "Constant", 0,
         "OffCycle", "DefOff", "None"),
        ("MT", 456.6, 0.1, 18.151, -4.4, "CaseTemperatureMethod", "SingleShelf", 47.2, 86.8, 0, "None", 585.8,
         "ElectricWithTemperatureTermination", "DefMed", "CaseTemperatureMethod"),
        ("PR", 1154, 0.3, 10.472, 3.3, "CaseTemperatureMethod", "MultiShelf", 50, 90, 0, "None", 0,
         "OffCycle", "DefOff", "None"),
        ("IC", 615.8, 0.13, 17.173, -23.3, "RelativeHumidityMethod", "RH", 57.9, 99.8, 70, "Constant", 1106.5,
         "HotGasWithTemperatureTermination", "DefLow", "CaseTemperatureMethod"),
    )
    keys = ("name", "cap", "lhr", "length", "tcase", "ltype", "curve", "fan", "light", "asw", "astype",
            "dp", "dtype", "dsched", "ctype")
    return CURVES + "".join(_CASE.format(**dict(zip(keys, r))) for r in rows)


SIMPLE_CASE = """
Curve:Cubic,LatC,0.02,0.001,0,0,-35,20;
Refrigeration:Case,C1,,Z1,23.9,55,1000,0.2,0.85,10,3.3,CaseTemperatureMethod,LatC,
  50,50,90,90,,1,100,0,Constant,-10,1.5,0,0,OffCycle,,,None,,0,,,,0;
"""


def _built(extra: str):
    adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary") + extra)
    objects = parse_expidf(adapted)
    by_type: dict = {}
    for obj in objects:
        by_type.setdefault(obj.obj_type, []).append(obj)
    return build_zone_cases(by_type, objects, [Path(".")])["z1"]


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    kdir = general_host._KERNEL_DIR
    header = general_host._HEADER_PATH.read_text(encoding="utf-8")
    for name in ("us_single_zone.h", "us_vav.h", "us_other.h"):
        header = header.replace(f'#include "{name}"', (kdir / name).read_text(encoding="utf-8"))
    src = general_host._HOST_WRAPPER_SRC.replace('#include "general_common.h"', header)
    src += """
extern "C" void t_case(int n, int hr, int sph, float t, float w, float pb, const float *par,
                       const float *hrs, float *rh, float *sen, float *lat) {
    gen_zone_case_credit(0, n, hr, sph, 1, t, w, pb, par, hrs, rh, sen, lat);
}
"""
    folder = tmp_path_factory.mktemp("case")
    (folder / "k.cpp").write_text(src, encoding="utf-8")
    subprocess.run(
        [general_host._find_cpp_compiler(), "-O2", "-std=c++17", "-shared", "-fPIC",
         str(folder / "k.cpp"), "-o", str(folder / "k.so"), "-pthread"],
        check=True,
    )
    lib = ctypes.CDLL(str(folder / "k.so"))
    ptr = ctypes.POINTER(ctypes.c_float)
    lib.t_case.argtypes = [ctypes.c_int] * 3 + [ctypes.c_float] * 3 + [ptr] * 5

    def run(cases, hr, t, w, pb):
        par = np.stack([p for p, _ in cases]).astype(np.float32)
        hrs = np.stack([h for _, h in cases]).astype(np.float32)
        rh = np.zeros((len(cases), 8760), dtype=np.float32)
        out = [ctypes.c_float(), ctypes.c_float()]
        lib.t_case(
            len(cases), hr, 1, t, w, pb, par.ctypes.data_as(ptr), hrs.ctypes.data_as(ptr),
            rh.ctypes.data_as(ptr), ctypes.byref(out[0]), ctypes.byref(out[1]),
        )
        return out[0].value, out[1].value, float(rh[0, hr])

    return run


def _humrat(t: float, rh: float, pb: float) -> float:
    k = t + 273.15
    psat = np.exp(
        -5.8002206e3 / k + 1.3914993 - 4.8640239e-2 * k + 4.1764768e-5 * k**2
        - 1.4452093e-8 * k**3 + 6.5459673 * np.log(k)
    )
    pw = psat * rh / 100.0
    return float(0.62198 * pw / (pb - pw))


def test_credit_matches_hand_values(kernel) -> None:
    """DesignSensCaseCredit 5400 W and latent capacity 1700 W at 20 C and 40 %."""
    cases = _built(SIMPLE_CASE)
    par = cases[0][0]
    assert par[3] == pytest.approx(1000 * 0.8 * 0.85 * 10 - (90 + 50) * 10)
    assert par[4] == pytest.approx(1000 * 10 * 0.2 * 0.85)

    sen, lat, rh = kernel(cases, 100, 20.0, _humrat(20.0, 40.0, PB_AUSTIN), PB_AUSTIN)
    assert rh == pytest.approx(40.0, abs=0.01)
    assert sen == pytest.approx(100 * 10 - 5400 * (20.0 - 3.3) / (23.9 - 3.3), rel=1.0e-5)
    ratio = 1.0 - (55.0 - 40.0) * (0.02 + 0.001 * 3.3)
    assert lat == pytest.approx(-1700.0 * ratio, rel=1.0e-4)


def test_return_air_share_and_credit_schedule(kernel) -> None:
    """Zone share is 1 - min(RA, 0.8) * 0.625; the credit fraction scales only the case loads."""
    w = _humrat(20.0, 40.0, PB_AUSTIN)
    full = _built(SIMPLE_CASE)
    sen, lat, _ = kernel(full, 0, 20.0, w, PB_AUSTIN)
    half_ra = SIMPLE_CASE.replace("None,,0,,,,0;", "None,,0.4,,,,0;")
    sen_ra, lat_ra, _ = kernel(_built(half_ra), 0, 20.0, w, PB_AUSTIN)
    assert sen_ra == pytest.approx(sen * 0.75, rel=1.0e-5)
    assert lat_ra == pytest.approx(lat * 0.75, rel=1.0e-5)

    covered = SIMPLE_CASE.replace("None,,0,,,,0;", "None,,0,,Half,,0;") + "Schedule:Constant,Half,,0.5;\n"
    sen_c, lat_c, _ = kernel(_built(covered), 0, 20.0, w, PB_AUSTIN)
    q_prime = 5400 * (20.0 - 3.3) / (23.9 - 3.3)
    assert sen_c == pytest.approx(1000.0 - 0.5 * q_prime, rel=1.0e-5)
    assert lat_c == pytest.approx(0.5 * lat, rel=1.0e-5)


def test_credit_matches_energyplus_hours(kernel) -> None:
    """Five supermarket cases against EnergyPlus 23.1 hourly outputs at its room state."""
    cases = _built(_cases_idf())
    for hr, t, w, sen_ep, lat_ep in EP_HOURS:
        sen, lat, _ = kernel(cases, hr, t, w, PB_AUSTIN)
        assert sen == pytest.approx(sen_ep, rel=0.01)
        assert lat == pytest.approx(lat_ep, rel=0.03)


def test_defrost_removes_latent_only(kernel) -> None:
    cases = _built(_cases_idf())
    w = _humrat(21.0, 45.0, PB_AUSTIN)
    sen_free, lat_free, _ = kernel(cases, 2, 21.0, w, PB_AUSTIN)
    sen_def, lat_def, _ = kernel(cases, 4, 21.0, w, PB_AUSTIN)
    assert sen_def == pytest.approx(sen_free, rel=1.0e-6)
    assert abs(lat_def) < abs(lat_free)


def test_adapter_adds_nothing_without_cases() -> None:
    adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary"))
    assert "OpenUBEM:ZoneRefrigerationCase" not in adapted
    batch = pack_compiled_general_buildings(
        [_compile_one_general_building(adapted, "n", [Path(".")], _weather(5.0, 0.004), compute_shading=False)],
        np.zeros(1, dtype=np.int32),
    )
    assert batch.zone_case_offset is None


def test_cases_cool_and_dry_the_room() -> None:
    """In the full run the cases add heating, remove cooling and record the room humidity."""
    weather = _weather(5.0, 0.004)
    base, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary"))
    cased, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary") + SIMPLE_CASE)
    _, plain = _solve(base, weather)
    batch, loaded = _solve(cased, weather)
    assert batch.zone_case_offset.tolist() == [0, 1]
    assert _kwh(loaded.hourly_heating_j) > _kwh(plain.hourly_heating_j) + 1000.0
    assert np.isfinite(loaded.zone_case_rh_pct[0]).all()
    assert plain.zone_case_rh_pct is None


EP_HOURS = (
    (50, 15.6, 0.0027553, -13843.8, -1930.8),
    (1000, 21.1, 0.0046468, -17762.0, -3090.6),
    (4361, 22.1205, 0.0053938, -18631.9, -3794.7),
    (6000, 15.6, 0.0042991, -13843.8, -5427.7),
)
