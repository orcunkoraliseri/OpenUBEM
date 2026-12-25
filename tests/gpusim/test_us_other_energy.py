"""Tests for non-HVAC U.S. end-use energy and T27 physics scoring."""

from __future__ import annotations

import csv
import math
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from openubem.gpusim.us_other_energy import (
    KEY_EUI_COLUMNS,
    classify_system_type,
    compute_other_energy,
    format_t27_table,
    score_physics_against_key,
)
from openubem.gpusim.weather import WeatherSeries, load_epw_weather
from openubem.results.parser import _parse_meters_sql

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "gpusim"))
import us_gpusim_runner

SCRATCH = Path("/private/tmp/claude-501/s/033627742012/scratchpad")
USDIAG_DIR = SCRATCH / "usdiag"
US_KEY_CSV = SCRATCH / "us_key.csv"


def _synthetic_weather(dry_bulb_c: float = 15.0, night: bool = False) -> WeatherSeries:
    """Create a minimal 8760-hour synthetic WeatherSeries for unit tests."""
    n = 8760
    db = np.full(n, dry_bulb_c, dtype=np.float64)
    dp = np.full(n, dry_bulb_c - 5.0, dtype=np.float64)
    rh = np.full(n, 60.0, dtype=np.float64)
    pb = np.full(n, 101325.0, dtype=np.float64)
    hr = np.full(n, 0.008, dtype=np.float64)
    ir = np.full(n, 300.0, dtype=np.float64)
    sky = np.full(n, 0.0, dtype=np.float64)
    solcos_z = np.tile(
        np.array([-0.5] * 12 + [0.5] * 12, dtype=np.float64)
        if not night
        else np.full(24, -0.5, dtype=np.float64),
        365,
    )
    w24 = np.full(24, dry_bulb_c, dtype=np.float64)
    return WeatherSeries(
        dry_bulb=db,
        dew_point=dp,
        rel_hum=rh,
        baro_press=pb,
        hum_rat=hr,
        horiz_ir=ir,
        sky_temp=sky,
        warmup_dry_bulb=w24,
        warmup_dew_point=np.full(24, dry_bulb_c - 5.0, dtype=np.float64),
        warmup_rel_hum=np.full(24, 60.0, dtype=np.float64),
        warmup_baro_press=np.full(24, 101325.0, dtype=np.float64),
        warmup_hum_rat=np.full(24, 0.008, dtype=np.float64),
        warmup_horiz_ir=np.full(24, 300.0, dtype=np.float64),
        warmup_sky_temp=np.full(24, 0.0, dtype=np.float64),
        elevation=10.0,
        steps_per_hour=1,
        solcos_z=solcos_z,
    )


def test_water_heater_deadband_cop_and_mains_schedule() -> None:
    """Verify WaterHeater:Mixed ODE, COP, losses, and scheduled mains temp."""
    idf = """
    Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 150, 50;
    Schedule:Constant, TSet, Temperature, 60;
    Schedule:Constant, DrawFrac, Fraction, 0.5;
    Schedule:Constant, MainsT, Temperature, 10;
    Schedule:Constant, AmbT, Temperature, 20;
    Site:WaterMainsTemperature, Schedule, MainsT;
    WaterHeater:Mixed,
      WH1, 0.2, TSet, 2.0, 82.22, Cycle, 50000, 0, 0, 0,
      Electricity, 2.5, , 100, Electricity, 0, 50, Electricity, 0,
      Schedule, AmbT, , , 4.0, 1.0, 4.0, 1.0, 0.0001, DrawFrac;
    """
    weather = _synthetic_weather(15.0)
    res = compute_other_energy(idf, weather)
    q_draw_kw = 0.0001 * 0.5 * 4180000.0 * (60.0 - 10.0) / 1000.0
    q_loss_kw = 4.0 * (60.0 - 20.0) / 1000.0
    expected_heat_kwh = (q_draw_kw + q_loss_kw) * 8760.0
    on_frac = (q_draw_kw + q_loss_kw) / 50.0
    para_kwh = (0.05 * on_frac + 0.1 * (1.0 - on_frac)) * 8760.0
    assert res.dhw_elec_kwh == pytest.approx(
        expected_heat_kwh / 2.5 + para_kwh, rel=0.03
    )
    assert res.dhw_gas_kwh == 0.0


def test_exterior_lights_equipment_lifts_cooking_and_refrig() -> None:
    """Verify fuel split and non-double-counting across remaining end uses."""
    idf = """
    Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 300, 100;
    Schedule:Constant, AlwaysOn, Fraction, 1.0;
    Schedule:Constant, HalfOn, Fraction, 0.5;
    Lights, L1, Z1, AlwaysOn, Watts/Area, , 10.0;
    ElectricEquipment, EqGen, Z1, AlwaysOn, EquipmentLevel, 500, , , 0, 0, 0, General;
    ElectricEquipment, EqElev, Z1, HalfOn, EquipmentLevel, 1000, , , 0, 0, 0, Elevators;
    ElectricEquipment, EqCook, Z1, AlwaysOn, EquipmentLevel, 200, , , 0, 0, 0, Cooking;
    ElectricEquipment, EqRef, Z1, AlwaysOn, EquipmentLevel, 300, , , 0, 0, 0, Refrigeration;
    GasEquipment, GasCook, Z1, HalfOn, EquipmentLevel, 2000, , , 0, 0, 0, Cooking;
    Exterior:Lights, ExtL, AlwaysOn, 400, AstronomicalClock;
    Exterior:FuelEquipment, ExtG, NaturalGas, AlwaysOn, 100;
    Curve:Quadratic, RackCOP, 1.0, 0.0, 0.0, 0.0, 50.0;
    Curve:Cubic, LatCurve, 0.0, 0.0, 0.0, 0.0, -30.0, 30.0;
    Refrigeration:Case,
      Case1, , Z1, 23.9, 55.0, 1000.0, 0.2, 0.85, 2.0, -2.0,
      CaseTemperatureMethod, LatCurve, 50.0, 50.0, 100.0, 100.0, AlwaysOn, 1.0,
      100.0, 20.0, Constant, -10.0, 1.5, 0.2, 0.0, OffCycle,
      , , None, , 0.0, , HalfOn, -10.0;
    Refrigeration:CaseAndWalkInList, List1, Case1;
    Refrigeration:CompressorRack,
      Rack1, Outdoors, 2.0, RackCOP, 200.0, , AirCooled,
      , , , , , , , , , , , , , , , , , List1;
    """
    weather = _synthetic_weather(15.0)
    res = compute_other_energy(idf, weather)
    assert res.lighting_elec_kwh == pytest.approx(1.0 * 8760.0)
    assert res.elevators_elec_kwh == pytest.approx(0.5 * 8760.0)
    assert res.cooking_elec_kwh == pytest.approx(0.2 * 8760.0)
    assert res.refrigeration_lumped_elec_kwh == pytest.approx(0.3 * 8760.0)
    assert res.general_equip_elec_kwh == pytest.approx(0.5 * 8760.0)
    assert res.equipment_elec_kwh == pytest.approx((0.5 + 0.2 + 0.3) * 8760.0)
    assert res.cooking_gas_kwh == pytest.approx(1.0 * 8760.0)
    assert res.exterior_lighting_elec_kwh == pytest.approx(0.4 * 4380.0)
    assert res.exterior_equipment_gas_kwh == pytest.approx(0.1 * 8760.0)
    p_fan = 100.0
    p_lt = 200.0
    p_as = 200.0
    f_as = 0.2
    cc_sched = 0.5
    q_lat = 1000.0 * 0.2 * 0.85 * cc_sched * 2.0
    q_ccsens_r = (1000.0 * 0.85 * 0.8 - 100.0 - 100.0 * f_as - 50.0) * 2.0
    q_ccsens = q_ccsens_r * ((22.0 - (-2.0)) / (23.9 - (-2.0))) * cc_sched
    q_evap = max(0.0, q_ccsens + q_lat + p_fan + p_lt + p_as * f_as)
    expected_refrig_kwh = ((p_fan + p_lt + p_as + 200.0) + q_evap / 2.0) * 8.76
    assert res.refrigeration_rack_elec_kwh == pytest.approx(
        expected_refrig_kwh, rel=1e-6
    )
    assert res.heat_rejection_elec_kwh == 0.0


def test_classify_system_type() -> None:
    """Verify HVACTemplate system classification names."""
    assert classify_system_type("HVACTemplate:System:VAV, S1;") == "VAV"
    assert classify_system_type("HVACTemplate:System:PackagedVAV, S1;") == "PackagedVAV"
    assert classify_system_type("HVACTemplate:System:Unitary, S1;") == "Unitary"
    assert (
        classify_system_type("HVACTemplate:System:UnitaryHeatPump:AirToAir, S1;")
        == "UnitaryHeatPump"
    )
    assert (
        classify_system_type("HVACTemplate:Zone:WaterToAirHeatPump, Z1;")
        == "WaterToAirHeatPump"
    )
    assert classify_system_type("HVACTemplate:Zone:FanCoil, Z1;") == "FanCoil"
    assert classify_system_type("Zone, Z1;") == "NoTemplate"


@pytest.mark.skipif(
    not USDIAG_DIR.is_dir() or not US_KEY_CSV.is_file(),
    reason="Scratch usdiag reference runs not present",
)
def test_usdiag_17_runs_within_one_percent_and_tower_check() -> None:
    """Verify every remaining energy item within 1% on all 17 usdiag SQL runs."""
    with open(US_KEY_CSV, encoding="utf-8") as f:
        dev_key = {
            (r["cell"], r["stem"]): r
            for r in csv.DictReader(f)
            if r.get("half") == "dev"
        }
    with open(USDIAG_DIR / "cases.csv", encoding="utf-8") as f:
        cases = list(csv.DictReader(f))
    assert len(cases) == 17

    tower_stems: list[str] = []
    for case in cases:
        stem = case["stem"]
        idf_txt = (USDIAG_DIR / case["idf"]).read_text(
            encoding="utf-8", errors="replace"
        )
        weather = load_epw_weather(Path(case["epw"]), steps_per_hour=1)
        sql = USDIAG_DIR / "out" / stem / "eplusout.sql"
        meters = _parse_meters_sql(sql)

        z_temps: dict[str, list[float]] = {}
        with sqlite3.connect(f"file:{sql}?mode=ro", uri=True) as conn:
            for kv, val in conn.execute(
                "SELECT d.KeyValue, r.Value "
                "FROM ReportData r "
                "JOIN ReportDataDictionary d "
                "ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex "
                "WHERE d.ReportingFrequency='Hourly' "
                "AND d.Name='Zone Mean Air Temperature' "
                "ORDER BY d.KeyValue, r.TimeIndex"
            ).fetchall():
                z_temps.setdefault(kv.strip(), []).append(float(val))
            ep_lt = float(
                conn.execute(
                    "SELECT r.Value/3.6e6 FROM ReportData r "
                    "JOIN ReportDataDictionary d "
                    "ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex "
                    "WHERE d.ReportingFrequency='Run Period' "
                    "AND d.Name='InteriorLights:Electricity'"
                ).fetchone()[0]
            )
            ep_eq_all = float(
                conn.execute(
                    "SELECT r.Value/3.6e6 FROM ReportData r "
                    "JOIN ReportDataDictionary d "
                    "ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex "
                    "WHERE d.ReportingFrequency='Run Period' "
                    "AND d.Name='InteriorEquipment:Electricity'"
                ).fetchone()[0]
            )
            hr_row = conn.execute(
                "SELECT r.Value/3.6e6 FROM ReportData r "
                "JOIN ReportDataDictionary d "
                "ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex "
                "WHERE d.ReportingFrequency='Run Period' "
                "AND d.Name='HeatRejection:Electricity'"
            ).fetchone()
            ep_hr_kwh = float(hr_row[0]) if hr_row else 0.0

        res = compute_other_energy(
            idf_txt,
            weather,
            zone_temps_c={k: np.array(v, dtype=np.float64) for k, v in z_temps.items()},
        )
        ep_eq = ep_eq_all - meters["Elevators:InteriorEquipment:Electricity"]
        pairs = (
            ("dhw_elec", res.dhw_elec_kwh, meters["WaterSystems:Electricity"]),
            ("dhw_gas", res.dhw_gas_kwh, meters["WaterSystems:NaturalGas"]),
            ("dhw_dist", res.dhw_district_kwh, meters["WaterSystems:DistrictHeating"]),
            ("elev", res.elevators_elec_kwh, meters["Elevators:InteriorEquipment:Electricity"]),
            ("cook_gas", res.cooking_gas_kwh, meters["InteriorEquipment:NaturalGas"]),
            ("lights", res.lighting_elec_kwh, ep_lt),
            ("equip", res.equipment_elec_kwh, ep_eq),
        )
        for label, pred_v, ref_v in pairs:
            if ref_v > 0.0:
                rel_err = abs(pred_v - ref_v) / ref_v
                assert rel_err <= 0.01, (
                    f"{stem} {label}: pred={pred_v:.2f}, ref={ref_v:.2f}, "
                    f"err={rel_err * 100:.2f}%"
                )
            else:
                assert pred_v == 0.0

        krow = dev_key[("baseline", stem)]
        assert float(krow["heat_rejection_eui_kwh_m2"]) == 0.0
        if ep_hr_kwh > 0.0:
            tower_stems.append(stem)

    assert len(tower_stems) == 5


def test_t27_scoring_table_handmade_example() -> None:
    """Verify T27 pooled, subgroup, median, and saving metrics on a small example."""
    key_df = pd.DataFrame(
        [
            {
                "cell": "baseline",
                "stem": "b1",
                "archetype": "SmallOffice",
                "floor_area_m2": 100.0,
                "heating_eui_kwh_m2": 20.0,
                "cooling_eui_kwh_m2": 10.0,
                "fans_eui_kwh_m2": 10.0,
                "pumps_eui_kwh_m2": 0.2,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 10.0,
                "equipment_eui_kwh_m2": 10.0,
                "total_eui_kwh_m2": 100.0,
            },
            {
                "cell": "baseline",
                "stem": "b2",
                "archetype": "LargeOffice",
                "floor_area_m2": 300.0,
                "heating_eui_kwh_m2": 10.0,
                "cooling_eui_kwh_m2": 20.0,
                "fans_eui_kwh_m2": 20.0,
                "pumps_eui_kwh_m2": 0.6,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 10.0,
                "equipment_eui_kwh_m2": 10.0,
                "total_eui_kwh_m2": 200.0,
            },
            {
                "cell": "lighting",
                "stem": "b1",
                "archetype": "SmallOffice",
                "floor_area_m2": 100.0,
                "heating_eui_kwh_m2": 20.0,
                "cooling_eui_kwh_m2": 10.0,
                "fans_eui_kwh_m2": 10.0,
                "pumps_eui_kwh_m2": 0.2,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 6.0,
                "equipment_eui_kwh_m2": 10.0,
                "total_eui_kwh_m2": 90.0,
            },
            {
                "cell": "lighting",
                "stem": "b2",
                "archetype": "LargeOffice",
                "floor_area_m2": 300.0,
                "heating_eui_kwh_m2": 10.0,
                "cooling_eui_kwh_m2": 20.0,
                "fans_eui_kwh_m2": 20.0,
                "pumps_eui_kwh_m2": 0.6,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 6.0,
                "equipment_eui_kwh_m2": 10.0,
                "total_eui_kwh_m2": 180.0,
            },
        ]
    )
    pred_df = pd.DataFrame(
        [
            {
                "cell": "baseline",
                "stem": "b1",
                "system_type": "Unitary",
                "floor_area_m2": 100.0,
                "heating_eui_kwh_m2": 20.5,
                "cooling_eui_kwh_m2": 10.2,
                "fans_eui_kwh_m2": 10.0,
                "pumps_eui_kwh_m2": 0.5,
                "heat_rejection_eui_kwh_m2": 0.0,
                "total_eui_kwh_m2": 102.0,
            },
            {
                "cell": "baseline",
                "stem": "b2",
                "system_type": "VAV",
                "floor_area_m2": 300.0,
                "heating_eui_kwh_m2": 10.2,
                "cooling_eui_kwh_m2": 20.4,
                "fans_eui_kwh_m2": 20.4,
                "pumps_eui_kwh_m2": 0.8,
                "heat_rejection_eui_kwh_m2": 0.3,
                "total_eui_kwh_m2": 206.0,
            },
            {
                "cell": "lighting",
                "stem": "b1",
                "system_type": "Unitary",
                "floor_area_m2": 100.0,
                "heating_eui_kwh_m2": 20.5,
                "cooling_eui_kwh_m2": 10.2,
                "fans_eui_kwh_m2": 10.0,
                "pumps_eui_kwh_m2": 0.5,
                "heat_rejection_eui_kwh_m2": 0.0,
                "total_eui_kwh_m2": 91.8,
            },
            {
                "cell": "lighting",
                "stem": "b2",
                "system_type": "VAV",
                "floor_area_m2": 300.0,
                "heating_eui_kwh_m2": 10.2,
                "cooling_eui_kwh_m2": 20.4,
                "fans_eui_kwh_m2": 20.4,
                "pumps_eui_kwh_m2": 0.8,
                "heat_rejection_eui_kwh_m2": 0.3,
                "total_eui_kwh_m2": 185.4,
            },
        ]
    )
    score = score_physics_against_key(pred_df, key_df)
    assert score["pooled"]["total_eui_kwh_m2"]["key"] == pytest.approx(175.0)
    assert score["pooled"]["total_eui_kwh_m2"]["pred"] == pytest.approx(180.0)
    assert score["pooled"]["pumps_eui_kwh_m2"]["passed"] is True
    assert score["pooled"]["heat_rejection_eui_kwh_m2"]["pred"] == pytest.approx(0.225)
    assert score["median_abs_pct"] == pytest.approx(2.5)
    assert score["savings"][0]["key_saving_pct"] == pytest.approx(10.0)
    assert score["savings"][0]["pred_saving_pct"] == pytest.approx(10.0)
    assert score["overall_pass"] is True
    text = format_t27_table(score)
    assert "Pooled EUI" in text
    assert "By Building Type" in text
    assert "By System Type" in text
    assert "Saving per Measure" in text


def test_check_physics_heldout_requires_final_and_cli_pred_csv(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify --half heldout fails without --final and --pred-csv writes cases."""
    key_path = tmp_path / "key.csv"
    pred_path = tmp_path / "pred.csv"
    out_dir = tmp_path / "out"

    pd.DataFrame(
        [
            {
                "cell": "baseline",
                "stem": "b1",
                "archetype": "SmallOffice",
                "city": "austin",
                "epw_name": "a.epw",
                "source": "base",
                "half": "dev",
                "unchanged": 0,
                "total_eui_kwh_m2": 100.0,
                "heating_eui_kwh_m2": 20.0,
                "cooling_eui_kwh_m2": 20.0,
                "fans_eui_kwh_m2": 10.0,
                "pumps_eui_kwh_m2": 0.0,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 10.0,
                "equipment_eui_kwh_m2": 10.0,
                "floor_area_m2": 100.0,
            },
            {
                "cell": "baseline",
                "stem": "h1",
                "archetype": "SmallOffice",
                "city": "austin",
                "epw_name": "a.epw",
                "source": "base",
                "half": "heldout",
                "unchanged": 0,
                "total_eui_kwh_m2": 999.0,
                "heating_eui_kwh_m2": 999.0,
                "cooling_eui_kwh_m2": 0.0,
                "fans_eui_kwh_m2": 0.0,
                "pumps_eui_kwh_m2": 0.0,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 0.0,
                "equipment_eui_kwh_m2": 0.0,
                "floor_area_m2": 100.0,
            },
        ]
    ).to_csv(key_path, index=False)

    rc_fail = us_gpusim_runner.main(
        [
            "check-physics",
            "--key",
            str(key_path),
            "--half",
            "heldout",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc_fail != 0

    pd.DataFrame(
        [
            {
                "cell": "baseline",
                "stem": "b1",
                "system_type": "Unitary",
                "floor_area_m2": 100.0,
                "total_eui_kwh_m2": 100.0,
                "heating_eui_kwh_m2": 20.0,
                "cooling_eui_kwh_m2": 20.0,
                "fans_eui_kwh_m2": 10.0,
                "pumps_eui_kwh_m2": 0.0,
                "heat_rejection_eui_kwh_m2": 0.0,
                "lighting_eui_kwh_m2": 10.0,
                "equipment_eui_kwh_m2": 10.0,
            }
        ]
    ).to_csv(pred_path, index=False)

    rc_ok = us_gpusim_runner.main(
        [
            "check-physics",
            "--key",
            str(key_path),
            "--pred-csv",
            str(pred_path),
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc_ok == 0
    captured = capsys.readouterr().out
    assert "T27 Physics Score" in captured
    assert "PASS" in captured
    cases_out = pd.read_csv(out_dir / "check_physics_cases.csv")
    assert len(cases_out) == 1
    assert set(KEY_EUI_COLUMNS).issubset(cases_out.columns)


def test_zone_hourly_temps_averages_subhourly_without_truncation() -> None:
    """Verify 52,560-step prefixed zone temps average and couple into DHW."""
    n_hrs = 8760
    sph = 6
    sub_offsets = np.arange(sph, dtype=np.float32) * np.float32(0.1)
    winter = np.repeat(np.float32(18.0), n_hrs // 2 * sph) + np.tile(
        sub_offsets, n_hrs // 2
    )
    summer = np.repeat(np.float32(26.0), n_hrs // 2 * sph) + np.tile(
        sub_offsets, n_hrs // 2
    )
    temps = np.concatenate([winter, summer]).reshape(1, n_hrs * sph)
    fake_res = SimpleNamespace(zone_names=["bldg_0::Z1"], zone_mean_air_temp_c=temps)

    for passed_sph in (6, 1):
        out = us_gpusim_runner._zone_hourly_temps(fake_res, 0, 1, passed_sph)
        arr = out["bldg_0::Z1"]
        assert arr.shape == (n_hrs,)
        assert np.allclose(arr[: n_hrs // 2], 18.25, atol=1.0e-5)
        assert np.allclose(arr[n_hrs // 2 :], 26.25, atol=1.0e-5)

    idf = (
        "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Schedule:Constant, TSet, Temperature, 60;\n"
        "Schedule:Constant, DrawFrac, Fraction, 0.2;\n"
        "Schedule:Constant, MainsT, Temperature, 10;\n"
        "Site:WaterMainsTemperature, Schedule, MainsT;\n"
        "WaterHeater:Mixed, WH1, 0.2, TSet, 0.0, 82.22, Cycle, 50000, 0, 0, 0, "
        "Electricity, 1.0, , 0, Electricity, 0, 0, Electricity, 0, "
        "Zone, , Z1, , 10.0, 1.0, 10.0, 1.0, 0.0001, DrawFrac;\n"
    )
    weather = _synthetic_weather(15.0)
    out = us_gpusim_runner._zone_hourly_temps(fake_res, 0, 1, 6)
    res_pref = compute_other_energy(idf, weather, zone_temps_c=out)
    res_bare = compute_other_energy(
        idf, weather, zone_temps_c={"Z1": out["bldg_0::Z1"]}
    )
    assert res_pref.dhw_elec_kwh == pytest.approx(res_bare.dhw_elec_kwh)
    with pytest.raises(ValueError, match="Z1"):
        compute_other_energy(
            idf, weather, zone_temps_c={"bldg_0::OTHER": out["bldg_0::Z1"]}
        )


def test_water_heater_zero_deadband_defaults_to_half_degree_c() -> None:
    """Verify deadband <= 0.0001 defaults to 0.5 C per WaterThermalTanks.cc:2374."""
    def _idf(db_val: str) -> str:
        return (
            "Timestep, 6;\n"
            "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 150, 50;\n"
            "Schedule:Constant, TSet, Temperature, 60;\n"
            "Schedule:Constant, DrawFrac, Fraction, 0.0;\n"
            "Schedule:Constant, MainsT, Temperature, 10;\n"
            "Schedule:Constant, AmbT, Temperature, 20;\n"
            "Site:WaterMainsTemperature, Schedule, MainsT;\n"
            "WaterHeater:Mixed, WH1, 0.3785, TSet, "
            f"{db_val}, 82.22, Cycle, 1000, 0, 0, 0, "
            "NaturalGas, 0.808, , 0, NaturalGas, 0, 0, NaturalGas, 0, "
            "Schedule, AmbT, , , 7.56, 1.0, 7.56, 1.0, 0.00001, DrawFrac;\n"
        )

    weather = _synthetic_weather(15.0)
    res_zero = compute_other_energy(_idf("0.0"), weather)
    res_tiny = compute_other_energy(_idf("0.0001"), weather)
    res_half = compute_other_energy(_idf("0.5"), weather)
    res_above = compute_other_energy(_idf("0.000101"), weather)

    assert res_zero.dhw_gas_kwh == pytest.approx(res_half.dhw_gas_kwh, rel=1.0e-9)
    assert res_tiny.dhw_gas_kwh == pytest.approx(res_half.dhw_gas_kwh, rel=1.0e-9)
    q_ss_kwh = 7.56 * (60.0 - 20.0) * 8760.0 / 1000.0 / 0.808
    assert res_zero.dhw_gas_kwh < q_ss_kwh - 10.0
    assert res_above.dhw_gas_kwh < res_half.dhw_gas_kwh - 10.0


def test_water_heater_cycle_max_cycles_cap_and_timestep() -> None:
    """Verify MaxCycles early break and IDF Timestep per WaterThermalTanks.cc:6910."""
    def _idf(sph: int) -> str:
        return (
            f"Timestep, {sph};\n"
            "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 150, 50;\n"
            "Schedule:Constant, TSet, Temperature, 60;\n"
            "Schedule:Constant, DrawFrac, Fraction, 0.5;\n"
            "Schedule:Constant, MainsT, Temperature, 10;\n"
            "Schedule:Constant, AmbT, Temperature, 22;\n"
            "Site:WaterMainsTemperature, Schedule, MainsT;\n"
            "WaterHeater:Mixed, WH1, 0.3785, TSet, 0, , Cycle, 10792201, , 0, 0, "
            "NaturalGas, 0.808, , 0, NaturalGas, 0, 0, NaturalGas, 0, "
            "Schedule, AmbT, , , 7.56, 1.0, 7.56, 1.0, 0.03125, DrawFrac;\n"
        )

    weather = _synthetic_weather(15.0)
    rho_db = 985.7 + 0.9 * (983.2 - 985.7)
    cp_db = 4183.0 + 0.9 * (4185.0 - 4183.0)
    m_kg = rho_db * 0.3785
    m_use = 0.03125 * 0.5 * 999.9
    ua = 7.56
    q_max = 10792201.0
    eff = 0.808
    a_on = (q_max / cp_db + ua * 22.0 / cp_db + m_use * 10.0) / m_kg
    b_on = -(ua / cp_db + m_use) / m_kg
    t_inf = -a_on / b_on
    t_on = math.log((60.0 - t_inf) / (59.5 - t_inf)) / b_on

    for sph in (6, 10):
        max_cyc = int(3600.0 / sph)
        total_legs = (
            max_cyc + (sph - 1) * (max_cyc + 1) + 8759 * sph * (max_cyc + 1)
        )
        expected_gas_kwh = total_legs * q_max * t_on / eff / 3_600_000.0
        res = compute_other_energy(_idf(sph), weather)
        assert res.dhw_gas_kwh == pytest.approx(expected_gas_kwh, rel=1.0e-6)
        un_capped_kwh = (
            (m_use * cp_db * 50.0 + ua * 38.0) * 8760.0 / 1000.0 / eff
        )
        assert res.dhw_gas_kwh < 0.8 * un_capped_kwh
