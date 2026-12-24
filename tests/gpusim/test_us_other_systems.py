import json
from pathlib import Path

import pytest

from openubem.gpusim import us_other_systems as other
from openubem.gpusim.us_vav import BoilerSpec, ChillerSpec, CurveBiquadratic, CurveQuadratic

FIXTURES = Path(__file__).parent / "fixtures"


def load(kind: str) -> dict:
    return json.loads((FIXTURES / f"us_other_{kind}.json").read_text())


def curve(d: dict):
    return CurveBiquadratic(**d) if "c6" in d else CurveQuadratic(**d)


def spec_of(case: dict) -> dict:
    spec = dict(case["spec"])
    if "boiler" in spec and isinstance(spec["boiler"], dict):
        spec["boiler"] = BoilerSpec(**{**spec["boiler"], "eff_curve": curve(spec["boiler"]["eff_curve"])})
        chiller = dict(spec["chiller"])
        for key in ("cap_ft", "eir_ft", "eir_fplr"):
            chiller[key] = curve(chiller[key])
        spec["chiller"] = ChillerSpec(**chiller)
    return spec


def check_sizes(case: dict, zones: list[dict]) -> None:
    for zone, reference in zip(zones, case["sizes"]):
        for key, value in reference.items():
            assert zone[key] == pytest.approx(value, rel=0.02), key


def run_windows(case: dict, simulate) -> tuple[dict, dict]:
    got: dict = {}
    ref: dict = {}
    for w in case["windows"]:
        n = len(w["t_out"])
        result = simulate(
            w, w["t_zone"], w["w_zone"], w["q_cool"], w["q_heat"], w["t_out"], w["w_out"], w["pressure"],
            [w["seconds"]] * n,
        )
        for key, value in result.items():
            got[key] = got.get(key, 0.0) + value
        for key, value in w["reference"].items():
            ref[key] = ref.get(key, 0.0) + value
    return got, ref


def assert_close(got: dict, ref: dict, keys, rel: float, floor: float) -> None:
    for key in keys:
        assert got[key] == pytest.approx(ref[key], rel=rel, abs=floor), key


def test_water_heat_pump():
    case = load("wshp")
    spec = spec_of(case)
    zones = [other.size_wshp_zone(spec, d) for d in case["designs"]]
    check_sizes(case, zones)
    got, ref = run_windows(case, lambda w, *a: other.simulate_wshp({**spec, "loop_start_t": w["loop_start_t"]}, zones, *a))
    got["heating"] = got["heating_elec"] + got["backup"] + got["gas"]
    ref["heating"] = ref["heating_coil"] + ref["gas"]
    assert_close(got, ref, ("fan", "pump", "cooling"), 0.04, 20.0)
    assert_close(got, ref, ("heating",), 0.08, 20.0)


def test_fan_coil():
    case = load("fancoil")
    spec = spec_of(case)
    zones = [other.size_fancoil_zone(spec, d) for d in case["designs"]]
    check_sizes(case, zones)
    got, ref = run_windows(case, lambda w, *a: other.simulate_fancoil(spec, zones, *a))
    assert_close(got, ref, ("fan", "pump", "gas"), 0.04, 20.0)
    assert_close(got, ref, ("cooling",), 0.08, 20.0)


def test_ptac():
    case = load("ptac")
    spec = spec_of(case)
    zones = [other.size_ptac_zone(spec, d) for d in case["designs"]]
    check_sizes(case, zones)
    got, ref = run_windows(case, lambda w, *a: other.simulate_ptac(spec, zones, *a))
    assert_close(got, ref, ("fan", "cooling", "gas"), 0.04, 20.0)


def test_cycling_run_fraction():
    assert other.cycling_run_fraction(0.0, 2.5, 60.0, 0.01) == 0.0
    assert other.cycling_run_fraction(1.0, 2.5, 60.0, 0.01) == 1.0
    assert 0.5 < other.cycling_run_fraction(0.5, 2.5, 60.0, 0.01) < 0.6


def test_fixtures_stay_small():
    assert sum(p.stat().st_size for p in FIXTURES.glob("us_other_*.json")) < 1_000_000
