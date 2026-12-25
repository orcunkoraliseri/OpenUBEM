"""Regression tests for T25f measures, non-HVAC energy, and T27 scoring."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from openubem.gpusim.us_adapter import (
    _surface_polygon_area,
    adapt_us_idf_for_gpusim,
    apply_retrofit_measures_to_idf_text,
    expose_us_roofs,
)
from openubem.gpusim.us_other_energy import (
    EVAP_COND_PUMP_W_PER_W,
    compute_other_energy,
    format_t27_table,
    score_physics_against_key,
)
from openubem.gpusim.weather import WeatherSeries
from openubem.scenarios.measures import load_measures


def _make_weather(
    dry_bulb_c: float = 20.0,
    wet_bulb_c: float | None = 15.0,
) -> WeatherSeries:
    """Create a constant 8760-hour WeatherSeries for unit tests."""
    n = 8760
    w24 = np.full(24, dry_bulb_c, dtype=np.float64)
    wb = (
        np.full(n, wet_bulb_c, dtype=np.float64)
        if wet_bulb_c is not None
        else None
    )
    return WeatherSeries(
        dry_bulb=np.full(n, dry_bulb_c, dtype=np.float64),
        dew_point=np.full(n, dry_bulb_c - 5.0, dtype=np.float64),
        rel_hum=np.full(n, 50.0, dtype=np.float64),
        baro_press=np.full(n, 101325.0, dtype=np.float64),
        hum_rat=np.full(n, 0.008, dtype=np.float64),
        horiz_ir=np.full(n, 300.0, dtype=np.float64),
        sky_temp=np.full(n, 0.0, dtype=np.float64),
        warmup_dry_bulb=w24,
        warmup_dew_point=np.full(24, dry_bulb_c - 5.0, dtype=np.float64),
        warmup_rel_hum=np.full(24, 50.0, dtype=np.float64),
        warmup_baro_press=np.full(24, 101325.0, dtype=np.float64),
        warmup_hum_rat=np.full(24, 0.008, dtype=np.float64),
        warmup_horiz_ir=np.full(24, 300.0, dtype=np.float64),
        warmup_sky_temp=np.full(24, 0.0, dtype=np.float64),
        elevation=0.0,
        steps_per_hour=1,
        solcos_z=np.full(n, -0.5, dtype=np.float64),
        wet_bulb=wb,
    )


def _box_idf_with_space_name(
    *,
    infil_rate: float = 0.001,
    lighting_level_w: float = 1000.0,
    extra: str = "",
) -> str:
    """Build a 10x10x3 m EnergyPlus 23.1 IDF box with Space Name field."""
    return (
        "Version, 23.1;\n"
        "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Schedule:Constant, AlwaysOn, Fraction, 1.0;\n"
        "BuildingSurface:Detailed, F1, Floor, C1, Z1, , Ground, , "
        "NoSun, NoWind, autocalculate, autocalculate, "
        "0, 10, 0, 10, 10, 0, 10, 0, 0, 0, 0, 0;\n"
        "BuildingSurface:Detailed, R1, Roof, C1, Z1, , Outdoors, , "
        "SunExposed, WindExposed, autocalculate, autocalculate, "
        "0, 0, 3, 10, 0, 3, 10, 10, 3, 0, 10, 3;\n"
        "BuildingSurface:Detailed, W1, Wall, C1, Z1, , Outdoors, , "
        "SunExposed, WindExposed, autocalculate, autocalculate, "
        "0, 0, 3, 0, 0, 0, 10, 0, 0, 10, 0, 3;\n"
        "BuildingSurface:Detailed, W2, Wall, C1, Z1, , Outdoors, , "
        "SunExposed, WindExposed, autocalculate, autocalculate, "
        "10, 0, 3, 10, 0, 0, 10, 10, 0, 10, 10, 3;\n"
        "BuildingSurface:Detailed, W3, Wall, C1, Z1, , Outdoors, , "
        "SunExposed, WindExposed, autocalculate, autocalculate, "
        "10, 10, 3, 10, 10, 0, 0, 10, 0, 0, 10, 3;\n"
        "BuildingSurface:Detailed, W4, Wall, C1, Z1, , Outdoors, , "
        "SunExposed, WindExposed, autocalculate, autocalculate, "
        "0, 10, 3, 0, 10, 0, 0, 0, 0, 0, 0, 3;\n"
        f"Lights, L1, Z1, AlwaysOn, LightingLevel, {lighting_level_w}, , , 0, 0, 0;\n"
        "ZoneInfiltration:DesignFlowRate, Inf1, Z1, AlwaysOn, "
        f"Flow/ExteriorWallArea, , , {infil_rate}, , 1, 0, 0, 0;\n"
        f"{extra}"
    )


def test_surface_polygon_area_reads_space_name_layout() -> None:
    """Vertex coordinates start at field 11 in EnergyPlus 23.1 IDD."""
    fields = [
        "R1",
        "Roof",
        "C1",
        "Z1",
        "",
        "Outdoors",
        "",
        "SunExposed",
        "WindExposed",
        "autocalculate",
        "autocalculate",
        "0", "0", "3",
        "10", "0", "3",
        "10", "5", "3",
        "0", "5", "3",
    ]
    assert _surface_polygon_area(fields) == pytest.approx(50.0)


def test_infiltration_tightening_changes_real_layout_idf() -> None:
    """Infiltration tightening computes S/AAGW from field-11 vertices."""
    specs = load_measures()
    params = specs["infiltration_tightening"]["parameters"]
    conv = float(params["conversion_factor"])
    i75 = float(params["i75pa_target_m3_s_m2"])
    env_s = 100.0 + 100.0 + 4.0 * 30.0
    aagw = 4.0 * 30.0
    expected = conv * i75 * env_s / aagw
    idf = _box_idf_with_space_name(infil_rate=0.001)
    mod_text, changed = apply_retrofit_measures_to_idf_text(
        idf, ("infiltration_tightening",), "SmallOffice", specs
    )
    assert changed is True
    assert f"{expected:.8g}" in mod_text


def test_lighting_level_measure_uses_floor_area() -> None:
    """LightingLevel retrofit converts W using floor area from field-11 vertices."""
    specs = load_measures()
    idf = _box_idf_with_space_name(lighting_level_w=1000.0)
    mod_text, changed = apply_retrofit_measures_to_idf_text(
        idf, ("lighting_power_density",), "SmallOffice", specs
    )
    assert changed is True
    assert "600" in mod_text


def test_compute_other_energy_matches_prefixed_zone_names() -> None:
    """compute_other_energy matches building::ROOM keys from the engine."""
    idf = (
        "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Schedule:Constant, TSet, Temperature, 60;\n"
        "Schedule:Constant, DrawFrac, Fraction, 0.2;\n"
        "Schedule:Constant, MainsT, Temperature, 10;\n"
        "Site:WaterMainsTemperature, Schedule, MainsT;\n"
        "WaterHeater:Mixed, WH1, 0.2, TSet, 0.0, 82.22, Cycle, 50000, 0, 0, 0, "
        "Electricity, 1.0, , 0, Electricity, 0, 0, Electricity, 0, "
        "Zone, , Z1, , 10.0, 1.0, 10.0, 1.0, 0.0001, DrawFrac;\n"
        "Curve:Quadratic, RackCOP, 1.0, -0.01, 0.0, 0.0, 60.0;\n"
        "Curve:Cubic, LatCurve, 0.0, 0.0, 0.0, 0.0, -30.0, 30.0;\n"
        "Refrigeration:Case, Case1, , Z1, 23.9, 55.0, 1000.0, 0.2, 0.85, 2.0, "
        "-2.0, CaseTemperatureMethod, LatCurve, 50.0, 50.0, 100.0, 100.0, , "
        "1.0, 100.0, 0.0, Constant, -10.0, 1.5, 0.2, 0.0, OffCycle;\n"
        "Refrigeration:CaseAndWalkInList, List1, Case1;\n"
        "Refrigeration:CompressorRack, Rack1, Zone, 2.0, RackCOP, 200.0, , "
        "AirCooled, , , , , , , , , , , , , , , , , Refrigeration, List1, Z1;\n"
    )
    weather = _make_weather(15.0)
    t35 = np.full(8760, 35.0, dtype=np.float64)
    t22 = np.full(8760, 22.0, dtype=np.float64)
    res_pref = compute_other_energy(idf, weather, zone_temps_c={"bldg_1::Z1": t35})
    res_bare = compute_other_energy(idf, weather, zone_temps_c={"Z1": t35})
    res_22 = compute_other_energy(idf, weather, zone_temps_c={"Z1": t22})
    assert res_pref.dhw_elec_kwh == pytest.approx(res_bare.dhw_elec_kwh)
    assert res_pref.refrigeration_rack_elec_kwh == pytest.approx(
        res_bare.refrigeration_rack_elec_kwh
    )
    assert abs(res_pref.dhw_elec_kwh - res_22.dhw_elec_kwh) > 100.0
    assert (
        abs(res_pref.refrigeration_rack_elec_kwh - res_22.refrigeration_rack_elec_kwh)
        > 100.0
    )


def test_compute_other_energy_raises_on_missing_or_ambiguous_zone() -> None:
    """Missing or ambiguous zone temperature keys raise ValueError."""
    wh_idf = (
        "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Schedule:Constant, TSet, Temperature, 60;\n"
        "Schedule:Constant, DrawFrac, Fraction, 0.2;\n"
        "WaterHeater:Mixed, WH1, 0.2, TSet, 0.0, 82.22, Cycle, 50000, 0, 0, 0, "
        "Electricity, 1.0, , 0, Electricity, 0, 0, Electricity, 0, "
        "Zone, , Z1, , 10.0, 1.0, 10.0, 1.0, 0.0001, DrawFrac;\n"
    )
    weather = _make_weather(15.0)
    arr = np.full(8760, 20.0, dtype=np.float64)
    with pytest.raises(ValueError, match="Z1"):
        compute_other_energy(wh_idf, weather, zone_temps_c={"bldg_1::OTHER": arr})
    with pytest.raises(ValueError, match="Z1"):
        compute_other_energy(wh_idf, weather, zone_temps_c={})
    with pytest.raises(ValueError, match="[Aa]mbiguous"):
        compute_other_energy(
            wh_idf, weather, zone_temps_c={"b1::Z1": arr, "b2::Z1": arr}
        )

    rack_idf = (
        "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Curve:Quadratic, RackCOP, 1.0, 0.0, 0.0, 0.0, 60.0;\n"
        "Curve:Cubic, LatCurve, 0.0, 0.0, 0.0, 0.0, -30.0, 30.0;\n"
        "Refrigeration:Case, Case1, , Z1, 23.9, 55.0, 1000.0, 0.2, 0.85, 2.0, "
        "-2.0, CaseTemperatureMethod, LatCurve, 50.0, 50.0, 100.0, 100.0, , "
        "1.0, 0.0, 0.0, None, , , , 0.0, OffCycle;\n"
        "Refrigeration:CaseAndWalkInList, List1, Case1;\n"
        "Refrigeration:CompressorRack, Rack1, Zone, 2.0, RackCOP, 200.0, , "
        "AirCooled, , , , , , , , , , , , , , , , , Refrigeration, List1, MechZ;\n"
    )
    with pytest.raises(ValueError, match="MechZ"):
        compute_other_energy(rack_idf, weather, zone_temps_c={"b1::Z1": arr})


def test_refrigeration_idd_field_indices_and_case_credit() -> None:
    """Case reads f_as at field 23, cc_sched at 32, and Rack reads zone at 25."""
    idf = (
        "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Zone, MechZ, 0, 0, 0, 0, 1, 1, 3.0, 50.0, 150.0;\n"
        "Schedule:Constant, HalfOn, Fraction, 0.5;\n"
        "Schedule:Constant, AlwaysOn, Fraction, 1.0;\n"
        "Curve:Quadratic, RackCOP, 1.0, -0.01, 0.0, 0.0, 60.0;\n"
        "Curve:Cubic, LatCurve, 0.0, 0.0, 0.0, 0.0, -30.0, 30.0;\n"
        "Refrigeration:Case, Case1, , Z1, 23.9, 55.0, 1000.0, 0.2, 0.85, 2.0, "
        "-2.0, CaseTemperatureMethod, LatCurve, 50.0, 50.0, 100.0, 100.0, "
        "AlwaysOn, 1.0, 100.0, 20.0, Constant, -10.0, 1.5, 0.2, 0.0, OffCycle, "
        ", , None, , 0.0, , HalfOn, -10.0;\n"
        "Refrigeration:CaseAndWalkInList, List1, Case1;\n"
        "Refrigeration:CompressorRack, Rack1, Zone, 2.0, RackCOP, 200.0, , "
        "AirCooled, , , , , , , , , , , , , , , , , Refrigeration, List1, MechZ;\n"
    )
    weather = _make_weather(15.0)
    temps = {
        "b::Z1": np.full(8760, 28.0, dtype=np.float64),
        "b::MechZ": np.full(8760, 40.0, dtype=np.float64),
    }
    res = compute_other_energy(idf, weather, zone_temps_c=temps)
    length = 2.0
    p_fan = 50.0 * length
    p_lt = 100.0 * length
    p_as = 100.0 * length
    f_as = 0.2
    cc_sched = 0.5
    q_lat = 1000.0 * 0.2 * 0.85 * cc_sched * 1.0 * length
    q_ccsens_r = (
        1000.0 * 0.85 * 0.8 - 100.0 * 1.0 - 100.0 * f_as - 50.0
    ) * length
    q_ccsens = q_ccsens_r * ((28.0 - (-2.0)) / (23.9 - (-2.0))) * cc_sched
    q_evap = max(0.0, q_ccsens + q_lat + p_fan + p_lt + p_as * f_as)
    cop = 2.0 * (1.0 - 0.01 * 40.0)
    expected_kwh = ((p_fan + p_lt + p_as + 200.0) + q_evap / cop) * 8.76
    assert res.refrigeration_rack_elec_kwh == pytest.approx(expected_kwh, rel=1e-6)


def test_evap_condenser_pump_power_and_availability() -> None:
    """Evap condenser pump runs continuously when available and honors field 20."""

    def _idf(pump_field: str, avail_sched: str, lt_sched: str = "AlwaysOff") -> str:
        return (
            "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
            "Schedule:Constant, AlwaysOff, Fraction, 0.0;\n"
            "Schedule:Constant, AlwaysOn, Fraction, 1.0;\n"
            "Curve:Quadratic, RackCOP, 1.0, 0.0, 0.0, 0.0, 60.0;\n"
            "Curve:Cubic, LatCurve, 0.0, 0.0, 0.0, 0.0, -30.0, 30.0;\n"
            "Refrigeration:Case, Case1, , Z1, 23.9, 55.0, 1000.0, 0.0, 0.0, 10.0, "
            "-2.0, CaseTemperatureMethod, LatCurve, 0.0, 0.0, 0.0, 0.0, "
            f"{lt_sched}, 0.0, 0.0, 0.0, None, , , , 0.0, OffCycle;\n"
            "Refrigeration:CaseAndWalkInList, List1, Case1;\n"
            "Refrigeration:CompressorRack, Rack1, Outdoors, 2.0, RackCOP, 0.0, , "
            f"EvaporativelyCooled, , , , , , , , , {avail_sched}, 0.9, , , , "
            f"{pump_field}, , , Refrigeration, List1;\n"
        )

    warm = _make_weather(20.0, wet_bulb_c=12.0)
    cold = _make_weather(2.0, wet_bulb_c=0.0)
    q_rated = 1000.0 * 10.0

    res_auto = compute_other_energy(_idf("autocalculate", "AlwaysOn"), warm)
    assert res_auto.refrigeration_rack_elec_kwh == pytest.approx(
        EVAP_COND_PUMP_W_PER_W * q_rated * 8.76, rel=1e-6
    )

    res_explicit = compute_other_energy(_idf("250.0", "AlwaysOn"), warm)
    assert res_explicit.refrigeration_rack_elec_kwh == pytest.approx(
        250.0 * 8.76, rel=1e-6
    )

    res_blank = compute_other_energy(_idf("", "AlwaysOn"), warm)
    assert res_blank.refrigeration_rack_elec_kwh == pytest.approx(
        1000.0 * 8.76, rel=1e-6
    )

    res_sched_off = compute_other_energy(_idf("250.0", "AlwaysOff"), warm)
    assert res_sched_off.refrigeration_rack_elec_kwh == pytest.approx(0.0)

    res_cold = compute_other_energy(_idf("250.0", "AlwaysOn"), cold)
    assert res_cold.refrigeration_rack_elec_kwh == pytest.approx(0.0)


def test_water_heater_cycling_plf_uses_rtf() -> None:
    """Cycling WaterHeater:Mixed evaluates PLF at RTF rather than 1.0."""

    def _idf(plf_name: str) -> str:
        return (
            "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
            "Schedule:Constant, TSet, Temperature, 60;\n"
            "Schedule:Constant, DrawFrac, Fraction, 0.1;\n"
            "Schedule:Constant, MainsT, Temperature, 10;\n"
            "Schedule:Constant, AmbT, Temperature, 20;\n"
            "Site:WaterMainsTemperature, Schedule, MainsT;\n"
            "Curve:Quadratic, HalfPLF, 0.5, 0.5, 0.0, 0.0, 1.0;\n"
            "WaterHeater:Mixed, WH1, 0.3, TSet, 2.0, 82.22, Cycle, 50000, 0, 0, 0, "
            f"NaturalGas, 0.8, {plf_name}, 0, NaturalGas, 0, 0, NaturalGas, 0, "
            "Schedule, AmbT, , , 4.0, 1.0, 4.0, 1.0, 0.0001, DrawFrac;\n"
        )

    weather = _make_weather(15.0)
    res_no_plf = compute_other_energy(_idf(""), weather)
    res_plf = compute_other_energy(_idf("HalfPLF"), weather)
    q_load_w = 0.0001 * 0.1 * 4_180_000.0 * 50.0 + 4.0 * 40.0
    rtf = q_load_w / 50_000.0
    expected_ratio = 1.0 / (0.5 + 0.5 * rtf)
    actual_ratio = res_plf.dhw_gas_kwh / res_no_plf.dhw_gas_kwh
    assert actual_ratio == pytest.approx(expected_ratio, rel=0.05)
    assert actual_ratio > 1.8


def test_water_heater_cycling_zero_deadband_no_runaway() -> None:
    """Zero-deadband cycling WaterHeater:Mixed does not overheat with parasitics."""

    def _idf(p_off_w: float) -> str:
        return (
            "Zone, Z1, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
            "Schedule:Constant, TSet, Temperature, 60;\n"
            "Schedule:Constant, DrawFrac, Fraction, 0.1;\n"
            "Schedule:Constant, MainsT, Temperature, 10;\n"
            "Schedule:Constant, AmbT, Temperature, 20;\n"
            "Site:WaterMainsTemperature, Schedule, MainsT;\n"
            "WaterHeater:Mixed, WH1, 0.3, TSet, 0.0, 82.22, Cycle, 50000, 0, 0, 0, "
            f"NaturalGas, 0.8, , {p_off_w}, NaturalGas, 0.0, 0, NaturalGas, 0.0, "
            "Schedule, AmbT, , , 4.0, 1.0, 4.0, 1.0, 0.0001, DrawFrac;\n"
        )

    weather = _make_weather(15.0)
    res_zero = compute_other_energy(_idf(0.0), weather)
    res_para = compute_other_energy(_idf(10.0), weather)
    rho_init = 999.9
    cp_tank = 4184.8
    q_load_w = 0.0001 * 0.1 * rho_init * cp_tank * (59.75 - 10.0) + 4.0 * (59.75 - 20.0)
    off_frac = 1.0 - q_load_w / 50_000.0
    expected_delta = 0.01 * off_frac * 8760.0
    assert (res_para.dhw_gas_kwh - res_zero.dhw_gas_kwh) == pytest.approx(
        expected_delta, rel=1e-4
    )


def _score_rows() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return matching 2-building key and pred DataFrames for scoring tests."""
    key_rows = [
        {
            "cell": "baseline",
            "stem": "b1",
            "archetype": "SmallOffice",
            "floor_area_m2": 100.0,
            "heating_eui_kwh_m2": 20.0,
            "cooling_eui_kwh_m2": 10.0,
            "fans_eui_kwh_m2": 5.0,
            "pumps_eui_kwh_m2": 0.0,
            "total_eui_kwh_m2": 100.0,
        },
        {
            "cell": "baseline",
            "stem": "b2",
            "archetype": "SmallOffice",
            "floor_area_m2": 100.0,
            "heating_eui_kwh_m2": 20.0,
            "cooling_eui_kwh_m2": 10.0,
            "fans_eui_kwh_m2": 5.0,
            "pumps_eui_kwh_m2": 0.0,
            "total_eui_kwh_m2": 100.0,
        },
    ]
    pred_rows = [
        {**row, "system_type": "Unitary", "hvac_covered": True}
        for row in key_rows
    ]
    return pd.DataFrame(key_rows), pd.DataFrame(pred_rows)


def test_score_physics_fails_on_missing_and_uncovered() -> None:
    """Missing and uncovered buildings are counted, listed, and fail overall_pass."""
    key_df, pred_df = _score_rows()
    score_miss = score_physics_against_key(pred_df.iloc[:1].copy(), key_df)
    assert score_miss["overall_pass"] is False
    assert score_miss["n_missing_cases"] == 1
    assert score_miss["n_missing_buildings"] == 1
    assert score_miss["missing_stems"] == ["b2"]
    assert score_miss["missing_cases"] == ["baseline:b2"]
    table_miss = format_t27_table(score_miss)
    assert "FAIL" in table_miss
    assert "Missing" in table_miss
    assert "b2" in table_miss

    uncov_df = pred_df.copy()
    uncov_df.loc[uncov_df["stem"] == "b2", "hvac_covered"] = False
    score_uncov = score_physics_against_key(uncov_df, key_df)
    assert score_uncov["overall_pass"] is False
    assert score_uncov["n_not_covered_buildings"] == 1
    assert score_uncov["not_covered_stems"] == ["b2"]
    table_uncov = format_t27_table(score_uncov)
    assert "FAIL" in table_uncov
    assert "Not covered" in table_uncov
    assert "b2" in table_uncov


def test_adapt_refuses_unconditioned_zone() -> None:
    """Templated IDFs containing an unconditioned zone raise ValueError."""
    idf = (
        "Version, 23.1;\n"
        "Zone, Office, 0, 0, 0, 0, 1, 1, 3.0, 100.0, 300.0;\n"
        "Zone, Uncond_Attic, 0, 0, 0, 0, 1, 1, 2.0, 100.0, 200.0;\n"
        "HVACTemplate:Thermostat, Tstat, , 20, , 25;\n"
        "HVACTemplate:Zone:Unitary, Office, Sys1, Tstat;\n"
        "HVACTemplate:System:Unitary, Sys1;\n"
    )
    with pytest.raises(ValueError, match="Uncond_Attic"):
        adapt_us_idf_for_gpusim(idf)


def test_zone_multiplier_reads_field_6_not_type() -> None:
    """Zone Multiplier is IDD field 6, not field 5 (Type)."""
    idf = (
        "Zone, Z1, 0, 0, 0, 0, 2, 5, 3.0, 300.0, 100.0;\n"
        "Schedule:Constant, AlwaysOn, Fraction, 1.0;\n"
        "Lights, L1, Z1, AlwaysOn, LightingLevel, 1000.0;\n"
    )
    res = compute_other_energy(idf, _make_weather(15.0))
    assert math.isclose(res.lighting_elec_kwh, 5.0 * 8760.0, rel_tol=1e-9)


def test_expose_us_roofs_preserves_comments_and_updates_fields() -> None:
    """Comments mentioning NoSun/NoWind are preserved while fields are updated."""
    idf = (
        "BuildingSurface:Detailed,\n"
        "  Roof_1, !- Name (formerly NoSun / NoWind)\n"
        "  Roof,\n"
        "  C1,\n"
        "  Z1,\n"
        "  ,\n"
        "  Outdoors,\n"
        "  ,\n"
        "  NoSun, !- Sun Exposure\n"
        "  NoWind, !- Wind Exposure\n"
        "  autocalculate,\n"
        "  3,\n"
        "  0,0,3, 1,0,3, 1,1,3;\n"
    )
    out, changed = expose_us_roofs(idf)
    assert changed == 1
    assert "formerly NoSun / NoWind" in out
    assert "SunExposed, !- Sun Exposure" in out
    assert "WindExposed, !- Wind Exposure" in out
