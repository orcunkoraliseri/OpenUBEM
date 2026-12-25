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
    assert_close(got, ref, ("fan",), 0.04, 1.0)
    assert_close(got, ref, ("cooling", "gas"), 0.04, 20.0)


def test_cycling_run_fraction():
    assert other.cycling_run_fraction(0.0, 2.5, 60.0, 0.01) == 0.0
    assert other.cycling_run_fraction(1.0, 2.5, 60.0, 0.01) == 1.0
    assert 0.5 < other.cycling_run_fraction(0.5, 2.5, 60.0, 0.01) < 0.6


def test_fixtures_stay_small():
    assert sum(p.stat().st_size for p in FIXTURES.glob("us_other_*.json")) < 1_000_000


def test_read_ptac_parses_fields(tmp_path: Path):
    idf = (
        "ZoneHVAC:PackagedTerminalAirConditioner,PTAC1,,,,,,,,,,,,,F1,,H1,,C1;\n"
        "Fan:OnOff,F1,,0.65,120.0;\n"
        "Coil:Heating:Fuel,H1,,,0.82;\n"
        "Coil:Cooling:DX:SingleSpeed,C1,,,,3.2;\n"
        "Sizing:Zone,Z1,,13.5,,,41.0,,0.0085;\n"
    )
    path = tmp_path / "ptac.idf"
    path.write_text(idf, encoding="utf-8")
    spec, names = other.read_ptac(str(path))
    assert names == ["PTAC1"]
    assert spec == {
        "fan_eff": 0.65,
        "fan_dp": 120.0,
        "cool_cop": 3.2,
        "gas_eff": 0.82,
        "supply_t": 13.5,
        "supply_w": 0.0085,
        "heat_supply_t": 41.0,
    }


def test_read_fancoil_parses_fields(tmp_path: Path):
    idf = (
        "ZoneHVAC:FourPipeFanCoil,FC1,,,,,,,,,,,,,F1;\n"
        "Fan:SystemModel,F1,,,,,,,150.0,,,,,,,0.62;\n"
        "Sizing:Plant,HW,Heating,82.0,11.0;\n"
        "Sizing:Plant,CHW,Cooling,6.7,5.5;\n"
        "Sizing:Plant,CND,Condenser,29.4,5.6;\n"
        "Pump:VariableSpeed,HW Supply Pump,,,,180000.0,,0.88;\n"
        "Pump:VariableSpeed,CHW Supply Pump,,,,160000.0,,0.87;\n"
        "Pump:ConstantSpeed,CNDW Supply Pump,,,,140000.0,,0.85;\n"
        "Boiler:HotWater,B1,NaturalGas,,0.81,LeavingBoiler,BC,,0.0,1.0,,,,95.0;\n"
        "Curve:Quadratic,BC,0.97,0.06,-0.03,0.0,1.0;\n"
        "Chiller:Electric:EIR,CH1,,5.2,,,,,CC,CE,CP,0.1,1.0,,0.25,,,,,,,,5.0;\n"
        "Curve:BiQuadratic,CC,1.0,0,0,0,0,0,0,10,0,40;\n"
        "Curve:BiQuadratic,CE,1.0,0,0,0,0,0,0,10,0,40;\n"
        "Curve:Quadratic,CP,0.1,0.9,0.0,0.0,1.0;\n"
        "Sizing:Zone,Z1,,12.8,,,40.0,,0.008;\n"
    )
    path = tmp_path / "fc.idf"
    path.write_text(idf, encoding="utf-8")
    spec, names = other.read_fancoil(str(path))
    assert names == ["FC1"]
    assert spec["fan_dp"] == pytest.approx(150.0)
    assert spec["fan_eff"] == pytest.approx(0.62)
    assert spec["boiler"].nominal_eff == pytest.approx(0.81)
    assert spec["boiler"].loop_exit_temp_c == pytest.approx(82.0)
    assert spec["boiler"].pump_head_pa == pytest.approx(180000.0)
    assert spec["chiller"].nominal_cop == pytest.approx(5.2)
    assert spec["chiller"].chw_exit_temp_c == pytest.approx(6.7)
    assert spec["chiller"].cond_pump_head_pa == pytest.approx(140000.0)


def test_read_wshp_parses_fields_and_schedules(tmp_path: Path):
    idf = (
        "ZoneHVAC:WaterToAirHeatPump,W1,,,,,,,,,,,,,F1,,H1,,C1,2.5,60,0.01,,,,,20.0;\n"
        "Fan:OnOff,F1,,0.7,75.0;\n"
        "Coil:Heating:WaterToAirHeatPump:EquationFit,H1,,,,,,,,4.2,,,1.0,Q1,Q1;\n"
        "Coil:Cooling:WaterToAirHeatPump:EquationFit,C1,,,,,,,,,3.5,,,,Q1,QN1,Q1;\n"
        "Curve:QuadLinear,Q1,1,0,0,0,0;\n"
        "Curve:QuintLinear,QN1,1,0,0,0,0,0;\n"
        "Sizing:Plant,Loop,Condenser,33.0,5.6;\n"
        "Pump:ConstantSpeed,P1,,,,179352.0,,0.9;\n"
        "Boiler:HotWater,B1,,,0.8,,Q2;\n"
        "Curve:Quadratic,Q2,0.97,0.0633,-0.0333;\n"
        "SetpointManager:Scheduled:DualSetpoint,SP1,,CondHigh,CondLow;\n"
        "Schedule:Constant,CondHigh,,31.0;\n"
        "Schedule:Compact,CondLow,Temperature,Through: 12/31,For: AllDays,Until: 24:00,19.0;\n"
        "Sizing:Zone,Z1,,14.0,,,40.0,,0.008;\n"
    )
    path = tmp_path / "wshp.idf"
    path.write_text(idf, encoding="utf-8")
    spec, names = other.read_wshp(str(path), elevation=500.0)
    assert names == ["W1"]
    assert spec["fan_eff"] == pytest.approx(0.7)
    assert spec["cool_cop"] == pytest.approx(3.5)
    assert spec["heat_cop"] == pytest.approx(4.2)
    assert spec["loop_max_t"] == pytest.approx(31.0)
    assert spec["loop_min_t"] == pytest.approx(19.0)
    assert spec["std_baro"] == pytest.approx(other.std_pressure(500.0), rel=1.0e-5)
