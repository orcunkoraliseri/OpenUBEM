"""Stage tests for T26g: room moisture, water use, sizing, substep memory, and system fixes."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.general_model import (
    _compile_one_general_building,
    pack_compiled_general_buildings,
    sizing_batch,
)
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim

from tests.gpusim.test_us_fresh_air import T_COOL, _single, _weather
from tests.gpusim.test_us_room_load import GAIN_W, _kwh, _solve


def _people_sensible_ep231(t_c: float, m_w: float) -> float:
    """EnergyPlus v23.1.0 InternalHeatGains.cc:7194,7350-7358 sensible gain per person (W)."""
    c = (
        6.4611027,
        0.946892,
        0.0000255737,
        7.139322,
        -0.0627909,
        0.0000589271,
        -0.198550,
        0.000940018,
        -0.00000149532,
    )
    s = (
        c[0]
        + m_w * (c[1] + m_w * c[2])
        + t_c * (c[3] + m_w * (c[4] + m_w * c[5]) + t_c * (c[6] + m_w * (c[7] + m_w * c[8])))
    )
    return min(m_w, max(0.0, s))


def _run_unitary(
    extra: str,
    t_out: float = 30.0,
    w_out: float = 0.012,
    *,
    zero_inf_oa: bool = False,
):
    oa = ("Flow/Zone", "0", "0", "1e-6") if zero_inf_oa else ("Flow/Person", "0.01", "0", "0")
    idf = _single(GAIN_W, "unitary", oa=oa)
    if zero_inf_oa:
        idf = idf.replace("Flow/Zone,0.1,", "Flow/Zone,0,")
    adapted, _ = adapt_us_idf_for_gpusim(idf + extra)
    return _solve(adapted, _weather(t_out, w_out))


def test_equipment_latent_gain_reaches_moisture_balance() -> None:
    """Electric, gas, and other equipment latent fractions enter the moisture balance."""
    ctrl = (
        "ElectricEquipment,EL,Z1,One,EquipmentLevel,500,,,0.0,0.0,0.5;\n"
        "GasEquipment,GL,Z1,One,EquipmentLevel,400,,,0.0,0.0,0.25;\n"
        "OtherEquipment,OL,Electricity,Z1,One,EquipmentLevel,200,,,0.0,0.0,0.5;\n"
    )
    extra = (
        "ElectricEquipment,EL,Z1,One,EquipmentLevel,500,,,0.5,0.0,0.0;\n"
        "GasEquipment,GL,Z1,One,EquipmentLevel,400,,,0.25,0.0,0.0;\n"
        "OtherEquipment,OL,Electricity,Z1,One,EquipmentLevel,200,,,0.5,0.0,0.0;\n"
    )
    plain_batch, plain = _run_unitary(ctrl, t_out=24.0, w_out=0.010, zero_inf_oa=True)
    batch, loaded = _run_unitary(extra, t_out=24.0, w_out=0.010, zero_inf_oa=True)

    assert plain_batch.zone_latent_hr is None
    np.testing.assert_allclose(batch.zone_latent_hr[0, 100], 450.0, rtol=1.0e-6)
    assert sizing_batch(batch).zone_latent_hr is batch.zone_latent_hr

    added_lat = _kwh(loaded.hourly_coil_latent_j) - _kwh(plain.hourly_coil_latent_j)
    expected_lat = 450.0 * 8760.0 / 1000.0
    assert added_lat == pytest.approx(expected_lat, rel=0.03)


def test_people_autocalculate_latent_reaches_moisture_balance() -> None:
    """Autocalculated people add (metabolic - sensible) latent gain to zone air."""
    sens = _people_sensible_ep231(T_COOL, 120.0)
    ctrl = f"ElectricEquipment,EQS,Z1,One,EquipmentLevel,{10.0 * sens},,,0.0,0.3,0.0;\n"
    extra = (
        "Schedule:Constant,Act,,120;\n"
        "People,PA,Z1,One,People,10,,,0.3,autocalculate,Act;\n"
    )
    _, plain = _run_unitary(ctrl, t_out=24.0, w_out=0.010, zero_inf_oa=True)
    batch, loaded = _run_unitary(extra, t_out=24.0, w_out=0.010, zero_inf_oa=True)

    lat_w = 10.0 * (120.0 - sens)
    added_lat = _kwh(loaded.hourly_coil_latent_j) - _kwh(plain.hourly_coil_latent_j)
    expected_lat = lat_w * 8760.0 / 1000.0
    assert batch.zone_people is not None
    assert added_lat == pytest.approx(expected_lat, rel=0.03)


def test_people_explicit_sensible_fraction_uses_field_and_adds_latent() -> None:
    """Explicit People sensible heat fraction uses field 8 and sends remainder to latent."""
    ctrl = "ElectricEquipment,EQS,Z1,One,EquipmentLevel,900,,,0.0,0.3,0.0;\n"
    extra = (
        "Schedule:Constant,Act,,120;\n"
        "People,PE,Z1,One,People,10,,,0.3,0.75,Act;\n"
    )
    plain_batch, plain = _run_unitary("", t_out=24.0, w_out=0.010, zero_inf_oa=True)
    _, ctrl_res = _run_unitary(ctrl, t_out=24.0, w_out=0.010, zero_inf_oa=True)
    batch, loaded = _run_unitary(extra, t_out=24.0, w_out=0.010, zero_inf_oa=True)

    d_conv = float(batch.zone_gain_conv_hr[0, 100] - plain_batch.zone_gain_conv_hr[0, 100])
    d_rad = float(batch.zone_gain_rad_hr[0, 100] - plain_batch.zone_gain_rad_hr[0, 100])
    assert d_conv == pytest.approx(10.0 * 120.0 * 0.75 * 0.7, rel=1.0e-5)
    assert d_rad == pytest.approx(10.0 * 120.0 * 0.75 * 0.3, rel=1.0e-5)
    np.testing.assert_allclose(batch.zone_latent_hr[0, 100], 300.0, rtol=1.0e-6)
    added_lat = _kwh(loaded.hourly_coil_latent_j) - _kwh(ctrl_res.hourly_coil_latent_j)
    assert added_lat == pytest.approx(300.0 * 8760.0 / 1000.0, rel=0.03)


def test_sizing_pass_receives_internal_latent_gain() -> None:
    """Moisture gains enter the sizing pass humidity ratio used for coil sizing."""
    extra = "ElectricEquipment,EL,Z1,One,EquipmentLevel,2000,,,1.0,0.0,0.0;\n"
    plain_adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "vav"))
    wet_adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "vav") + extra)
    weather = _weather(30.0, 0.010)
    b_plain = pack_compiled_general_buildings(
        [_compile_one_general_building(plain_adapted, "p", [Path(".")], weather, compute_shading=False)],
        np.zeros(1, dtype=np.int32),
    )
    b_wet = pack_compiled_general_buildings(
        [_compile_one_general_building(wet_adapted, "w", [Path(".")], weather, compute_shading=False)],
        np.zeros(1, dtype=np.int32),
    )
    b_plain.zone_sys[0, 0] = 4.0
    b_wet.zone_sys[0, 0] = 4.0
    r_plain = run_general_host(sizing_batch(b_plain), [weather], max_workers=1)
    r_wet = run_general_host(sizing_batch(b_wet), [weather], max_workers=1)

    w_plain = float(r_plain.zone_peak_flow_m3_s[0, 11])
    w_wet = float(r_wet.zone_peak_flow_m3_s[0, 11])
    assert w_plain > 0.0
    assert w_wet > w_plain + 5.0e-4


def test_gen_people_sensible_matches_ep231_source_constants() -> None:
    """Kernel people sensible polynomial matches InternalHeatGains.cc:7194."""
    extra = (
        "Schedule:Constant,Act,,250;\n"
        "People,PC,Z1,One,People,1000,,,0.0,autocalculate,Act;\n"
    )
    _, plain = _run_unitary("", t_out=24.0, w_out=0.006)
    _, loaded = _run_unitary(extra, t_out=24.0, w_out=0.006)

    sens_ep = _people_sensible_ep231(T_COOL, 250.0)
    sens_old = (
        6.461927
        + 0.946892 * 250.0
        + 0.0000255737 * 250.0**2
        + 7.139322 * T_COOL
        - 0.0627909 * T_COOL * 250.0
        + 0.0000589172 * T_COOL * 250.0**2
        - 0.198550 * T_COOL**2
        + 0.000940018 * T_COOL**2 * 250.0
        - 0.00000149532 * T_COOL**2 * 250.0**2
    )
    assert abs(sens_ep - sens_old) > 0.01
    got_w = (_kwh(loaded.hourly_cooling_j) - _kwh(plain.hourly_cooling_j)) * 1000.0 / 8760.0
    assert abs(got_w - 1000.0 * sens_ep) < abs(got_w - 1000.0 * sens_old)


def test_water_use_multiple_fixtures_evaluated_independently() -> None:
    """Two WaterUse:Equipment fixtures apply the zone cap per fixture (WaterUse.cc:1258-1275)."""
    extra = (
        "Schedule:Constant,HotWater,,60;\n"
        "Schedule:Constant,Flow,,1;\n"
        "Schedule:Constant,Sens,,0;\n"
        "Schedule:Constant,Lat,,0.6;\n"
        "WaterUse:Equipment,U1,DHW,2e-7,Flow,,HotWater,,Z1,Sens,Lat;\n"
        "WaterUse:Equipment,U2,DHW,2e-5,Flow,,HotWater,,Z1,Sens,Lat;\n"
        "WaterUse:Connections,Conn,,,,,HotWater,,None,Plant,,U1,U2;\n"
    )
    _, plain = _run_unitary("", t_out=24.0, w_out=0.010, zero_inf_oa=True)
    batch, loaded = _run_unitary(extra, t_out=24.0, w_out=0.010, zero_inf_oa=True)

    assert batch.zone_water_fix_offset is not None
    assert batch.zone_water_fix is not None
    assert list(batch.zone_water_fix_offset) == [0, 2]

    added_lat = _kwh(loaded.hourly_coil_latent_j) - _kwh(plain.hourly_coil_latent_j)
    rho_dry = 101325.0 / (287.0 * (24.0 + 273.15) * (1.0 + 1.6077687 * 1.0e-5))
    k_cap = rho_dry * 300.0 / 600.0
    m_sup = float(np.sum(loaded.hourly_cooling_j)) / (8760.0 * 3600.0) / (
        (1004.84 + 0.015 * 1858.95) * (24.0 - 12.8)
    )
    w_sat_24 = 0.018874
    w_sat_sup = 0.009262
    w_fix = (m_sup * w_sat_sup + 0.6 * 0.0002 + 0.6 * k_cap * w_sat_24) / (m_sup + 0.6 * k_cap)
    w_sum = (m_sup * w_sat_sup + 1.2 * k_cap * w_sat_24) / (m_sup + 1.2 * k_cap)
    evap_fix_kwh = m_sup * (w_fix - w_sat_sup) * 2.501e6 * 8.76
    evap_sum_kwh = m_sup * (w_sum - w_sat_sup) * 2.501e6 * 8.76
    assert evap_fix_kwh < evap_sum_kwh * 0.90
    assert added_lat == pytest.approx(evap_fix_kwh, rel=0.05)


def test_water_use_supersaturated_air_no_negative_evaporation() -> None:
    """WaterUse evaporation never goes negative when zone humidity exceeds saturation."""
    dry_fx = (
        "Schedule:Constant,HotWater,,60;\n"
        "Schedule:Constant,Flow,,1;\n"
        "Schedule:Constant,Sens,,0;\n"
        "Schedule:Constant,Lat,,0.0;\n"
        "ElectricEquipment,Steam,Z1,One,EquipmentLevel,100000,,,1.0,0.0,0.0;\n"
        "WaterUse:Equipment,U1,DHW,1e-4,Flow,,HotWater,,Z1,Sens,Lat;\n"
        "WaterUse:Connections,Conn,,,,,HotWater,,None,Plant,,U1;\n"
    )
    wet_fx = dry_fx.replace("Lat,,0.0;", "Lat,,0.8;")
    _, r_zero = _run_unitary(dry_fx, t_out=24.0, w_out=0.030, zero_inf_oa=False)
    _, r_wet = _run_unitary(wet_fx, t_out=24.0, w_out=0.030, zero_inf_oa=False)

    assert _kwh(r_wet.hourly_coil_latent_j) >= _kwh(r_zero.hourly_coil_latent_j) - 1.0e-6


def test_sizing_peak_records_instantaneous_zone_temp_and_humrat() -> None:
    """Zone sizing stores instantaneous T_z and W_z at peak (ZoneEquipmentManager.cc:1496-1535,1593-1604)."""
    idf = _single(GAIN_W, "vav")
    adapted, _ = adapt_us_idf_for_gpusim(idf)
    weather = _weather(-5.0, 0.002)
    compiled = _compile_one_general_building(adapted, "sz", [Path(".")], weather, compute_shading=False)
    batch = pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    batch.zone_sys[0, 0] = 4.0
    hsp = np.full(8760, 15.0, dtype=np.float32)
    csp = np.full(8760, 30.0, dtype=np.float32)
    for d in range(365):
        hsp[d * 24 + 7 : d * 24 + 18] = 21.0
        csp[d * 24 + 7 : d * 24 + 18] = 24.0
    batch.zone_heat_sp_hr[0] = hsp
    batch.zone_cool_sp_hr[0] = csp
    res_h = run_general_host(sizing_batch(batch), [weather], max_workers=1)
    assert float(res_h.zone_peak_flow_m3_s[0, 4]) > 0.0
    assert float(res_h.zone_peak_flow_m3_s[0, 5]) == pytest.approx(21.0, abs=0.05)
    assert float(res_h.zone_peak_flow_m3_s[0, 14]) > 0.0
    rho_std = 101325.0 / (287.0 * (20.0 + 273.15) * (1.0 + 1.6077687 * 1.0e-5))
    naive_fh = float(res_h.zone_peak_flow_m3_s[0, 4]) / (1008.6 * (50.0 - 21.0) * rho_std)
    assert float(res_h.zone_peak_flow_m3_s[0, 14]) < naive_fh

    hot_weather = _weather(38.0, 0.012)
    compiled_c = _compile_one_general_building(adapted, "sc", [Path(".")], hot_weather, compute_shading=False)
    batch_c = pack_compiled_general_buildings([compiled_c], np.zeros(1, dtype=np.int32))
    batch_c.zone_sys[0, 0] = 4.0
    batch_c.zone_heat_sp_hr[0] = hsp
    batch_c.zone_cool_sp_hr[0] = csp
    res_c = run_general_host(sizing_batch(batch_c), [hot_weather], max_workers=1, record_zone_temp=True)
    assert float(res_c.zone_peak_flow_m3_s[0, 9]) > 0.0
    assert float(res_c.zone_peak_flow_m3_s[0, 10]) == pytest.approx(24.0, abs=0.15)
    assert float(res_c.zone_peak_flow_m3_s[0, 15]) > 0.0
    rho_std = 101325.0 / (287.0 * (20.0 + 273.15) * (1.0 + 1.6077687 * 1.0e-5))
    cp_sup = 1004.84 + 0.008 * 1858.95
    naive_fc = float(res_c.zone_peak_flow_m3_s[0, 9]) / (cp_sup * (24.0 - 12.8) * rho_std)
    assert float(res_c.zone_peak_flow_m3_s[0, 15]) == pytest.approx(naive_fc, rel=0.02)
    assert float(res_c.zone_peak_flow_m3_s[0, 15]) <= naive_fc * 1.005
    temps_c = res_c.zone_mean_air_temp_c[0]
    assert np.any(np.isclose(temps_c, float(res_c.zone_peak_flow_m3_s[0, 10]), atol=1.0e-5))


def test_single_zone_sizing_handles_zero_heating_or_cooling_load() -> None:
    """Single-zone sizing handles cooling-only or heating-only design loads without crashing."""
    from openubem.gpusim import general_model, us_systems

    spec = {
        "name": "Sys1",
        "cooling": True,
        "heat_pump": False,
        "economizer": False,
        "fan_dp": 250.0,
        "fan_eff": 0.6,
        "cool_cop": 3.0,
        "heat_cop": 3.0,
        "hp_min_t": -10.0,
        "backup_max_t": 10.0,
        "backup_eff": 0.8,
        "gas_eff": 0.8,
        "defrost_fraction": 0.0,
        "t_sp_min": 12.8,
    }
    info = {"single_zone": {"spec": spec, "elevation": 0.0}, "sf_heat": 1.25, "sf_cool": 1.15, "v_oa": 0.05, "supply_max": None}
    cool_only = np.zeros(14, dtype=np.float32)
    cool_only[9:14] = [5000.0, 24.0, 0.009, 35.0, 0.012]
    row_c = np.zeros(24, dtype=np.float32)
    general_model._size_single_zone(row_c, info, cool_only)
    assert row_c[12] > 0.0
    assert row_c[21] > 0.0
    assert row_c[21] == pytest.approx(
        us_systems.heating_design_capacity(
            0.05, 0.05, 0.0, 0.0, 0.0, 0.0, us_systems.std_density(0.0)
        ),
        rel=1.0e-5,
    )

    heat_only = np.zeros(14, dtype=np.float32)
    heat_only[4:9] = [5000.0, 21.0, 0.005, -5.0, 0.002]
    row_h = np.zeros(24, dtype=np.float32)
    general_model._size_single_zone(row_h, info, heat_only)
    assert row_h[12] == 0.0
    assert row_h[21] > 0.0

    both_zero = np.zeros(14, dtype=np.float32)
    with pytest.raises(ValueError):
        general_model._size_single_zone(np.zeros(24, dtype=np.float32), info, both_zero)
    assert us_systems.heating_design_capacity(0.0, 0.05, 21.0, 0.005, -5.0, 0.002, 1.2) == 0.0


def test_substep_trial_does_not_overwrite_mass_prev() -> None:
    """Discarded full-step trial must restore GEN_SZ_STATE_MASS before substepping."""
    import ctypes
    import subprocess
    import tempfile
    from openubem.gpusim.backends import general_host as gh

    adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary"))
    weather = _weather(18.0, 0.008)
    compiled = _compile_one_general_building(adapted, "sub", [Path(".")], weather, compute_shading=False)
    batch = pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    hsp = np.full(8760, 12.0, dtype=np.float32)
    csp = np.full(8760, 35.0, dtype=np.float32)
    for d in range(365):
        csp[d * 24 + 8 : d * 24 + 18] = 20.0
    batch.zone_heat_sp_hr[0] = hsp
    batch.zone_cool_sp_hr[0] = csp
    batch.zone_gain_conv_hr[0] = 6000.0
    row = batch.zone_sys[0]
    row[0] = 4.0
    row[1] = 1.0
    row[2] = 0.5
    row[8:24] = [0.0, 0.6, 200.0, 12.8, 12000.0, 1.5, 3.0, 0.0, 0.0, -10.0, 10.0, 0.0, 0.8, 10000.0, 0.8, 0.0]
    batch.zone_sys[0, 192 : 192 + 8760] = 0.02
    batch.zone_sys[0, 192 + 8760 :] = 1.0
    res = run_general_host(batch, [weather], max_workers=1)
    assert np.isfinite(res.hourly_cooling_elec_j).all()

    kdir = Path(__file__).resolve().parents[2] / "openubem/gpusim/backends/kernel"
    hdr = (kdir / "general_common.h").read_text(encoding="utf-8")
    for inc in ("us_single_zone.h", "us_vav.h", "us_other.h"):
        hdr = hdr.replace(f'#include "{inc}"', (kdir / inc).read_text(encoding="utf-8"))
    broken_hdr = hdr.replace("if (is_sz) sz_state[GEN_SZ_STATE_MASS] = mass_prev_save;", "")
    assert broken_hdr != hdr
    src = gh._HOST_WRAPPER_SRC.replace('#include "general_common.h"', broken_hdr)
    with tempfile.TemporaryDirectory() as td:
        cpp = Path(td) / "broken.cpp"
        lib_path = Path(td) / "broken.so"
        cpp.write_text(src, encoding="utf-8")
        subprocess.run(["clang++", "-O2", "-std=c++17", "-shared", "-fPIC", str(cpp), "-o", str(lib_path)], check=True)
        lib = ctypes.CDLL(str(lib_path))
        lib.gen_run_host_batch.argtypes = [ctypes.POINTER(gh._HostBatchArgs)]
        lib.gen_run_host_batch.restype = ctypes.c_int
        orig = gh._load_host_library
        gh._load_host_library = lambda: lib
        try:
            res_broken = gh.run_general_host(batch, [weather], max_workers=1)
        finally:
            gh._load_host_library = orig
    diff_cool = abs(float(res.hourly_cooling_elec_j.sum() - res_broken.hourly_cooling_elec_j.sum()))
    diff_fan = abs(float(res.hourly_fan_j.sum() - res_broken.hourly_fan_j.sum()))
    assert max(diff_cool, diff_fan) > 0.0


def test_ptac_sizing_does_not_double_count_fan_heat() -> None:
    """PTAC cooling sizing counts draw-through fan heat once."""
    import json
    from openubem.gpusim import us_other_systems as other

    case = json.loads((Path(__file__).parent / "fixtures/us_other_ptac.json").read_text())
    z = other.size_ptac_zone(case["spec"], case["designs"][0])
    assert z["cool_cap"] == pytest.approx(case["sizes"][0]["cool_cap"], rel=1.0e-3)


def test_wshp_elevation_pressure_and_schedule_setpoints(tmp_path: Path) -> None:
    """WSHP uses site barometric pressure (WaterToAirHeatPumpSimple.cc:3163,3417) and parses schedule values."""
    from openubem.gpusim import us_other_systems as other

    _, params_sea = other.size_units(
        "wshp",
        dict(other.WSHP_EXPANDED, fan_eff=0.7, fan_dp=75.0, cool_cop=3.5, heat_cop=4.2,
             max_cycles=2.5, tau=60.0, on_fraction=0.01, loop_exit_t=33.0, loop_max_t=33.0,
             loop_min_t=20.0, loop_start_t=20.0, loop_delta_t=5.6, pump_head=179352.0,
             pump_motor_eff=0.9, boiler_eff=0.8, boiler_sizing_t=33.0),
        [{"heat": [5000.0, 21.0, 0.005, -5.0, 0.002], "cool": [5000.0, 24.0, 0.009, 32.0, 0.010],
          "sf_heat": 1.25, "sf_cool": 1.15, "v_oa": 0.05, "supply_max": None, "t_cool": 14.0, "t_heat": 40.0}],
        0.0,
    )
    _, params_denver = other.size_units(
        "wshp",
        dict(other.WSHP_EXPANDED, fan_eff=0.7, fan_dp=75.0, cool_cop=3.5, heat_cop=4.2,
             max_cycles=2.5, tau=60.0, on_fraction=0.01, loop_exit_t=33.0, loop_max_t=33.0,
             loop_min_t=20.0, loop_start_t=20.0, loop_delta_t=5.6, pump_head=179352.0,
             pump_motor_eff=0.9, boiler_eff=0.8, boiler_sizing_t=33.0),
        [{"heat": [5000.0, 21.0, 0.005, -5.0, 0.002], "cool": [5000.0, 24.0, 0.009, 32.0, 0.010],
          "sf_heat": 1.25, "sf_cool": 1.15, "v_oa": 0.05, "supply_max": None, "t_cool": 14.0, "t_heat": 40.0}],
        1600.0,
    )
    assert params_sea[10] == pytest.approx(101325.0, rel=1.0e-5)
    assert params_denver[10] == pytest.approx(other.std_pressure(1600.0), rel=1.0e-5)
    assert params_denver[10] < 85000.0

    idf = (
        "ZoneHVAC:WaterToAirHeatPump,U1, , , , , , , , , , , , , F1, , H1, , C1, 2.5, 60, 0.01, , , , , 20;\n"
        "Fan:OnOff,F1,,0.7,75;\n"
        "Coil:Heating:WaterToAirHeatPump:EquationFit,H1,,,,,,,,4.2,,,1.0,Q1,Q1;\n"
        "Coil:Cooling:WaterToAirHeatPump:EquationFit,C1,,,,,,,,,3.5,,,,Q1,QN1,Q1;\n"
        "Curve:QuadLinear,Q1,1,0,0,0,0;\n"
        "Curve:QuintLinear,QN1,1,0,0,0,0,0;\n"
        "Sizing:Plant,Loop,Condenser,33,5.6;\n"
        "Pump:ConstantSpeed,P1,,,,179352,,0.9;\n"
        "Boiler:HotWater,B1,,,0.8,,Q2;\n"
        "Curve:Quadratic,Q2,0.97,0.0633,-0.0333;\n"
        "SetpointManager:Scheduled:DualSetpoint,SP1,,CondLoop_High_SP,CondLoop_Low_SP;\n"
        "Schedule:Constant,CondLoop_High_SP,,31.5;\n"
        "Schedule:Constant,CondLoop_Low_SP,,19.5;\n"
        "Sizing:Zone,Z1,,14.0,,,40.0,,0.008;\n"
    )
    idf_path = tmp_path / "wshp.idf"
    idf_path.write_text(idf, encoding="utf-8")
    spec, _ = other.read_wshp(str(idf_path), elevation=1600.0)
    assert spec["loop_max_t"] == pytest.approx(31.5)
    assert spec["loop_min_t"] == pytest.approx(19.5)
    assert spec["std_baro"] == pytest.approx(other.std_pressure(1600.0), rel=1.0e-5)


def test_f1_surface_convergence_nan_guard_and_unconverged_count(tmp_path: Path) -> None:
    """High-gain room converges cleanly, and NaN inside the loop cannot silently break."""
    import ctypes
    import subprocess
    from dataclasses import replace

    adapted, _ = adapt_us_idf_for_gpusim(_single(5000.0, "unitary"))
    weather = _weather(42.0, 0.018)
    compiled = _compile_one_general_building(adapted, "hot", [Path(".")], weather, compute_shading=False)
    batch = pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    batch = replace(batch, zone_has_cooling=np.ones(1, dtype=np.int32))
    res = run_general_host(batch, [weather], max_workers=1, record_zone_temp=True)
    assert res.unconverged_steps is not None
    assert res.unconverged_steps.shape == (1,)
    assert res.unconverged_steps.dtype == np.int32
    assert int(res.unconverged_steps[0]) == 0
    assert np.isfinite(res.zone_mean_air_temp_c).all()

    kdir = Path(__file__).resolve().parents[2] / "openubem/gpusim/backends/kernel"
    code = r"""
#define GPUSIM_HOST
#include <math.h>
#include "general_common.h"
extern "C" int check_nan_guard(void) {
    float max_del_t = 0.0f;
    float new_ti = NAN;
    float old_ti = 20.0f;
    float stored_ti = old_ti;
    if (!(new_ti == new_ti)) {
        max_del_t = 1.0e30f;
    } else {
        stored_ti = new_ti;
        float dt_s = fabsf(new_ti - old_ti);
        if (!(dt_s <= max_del_t)) max_del_t = (dt_s == dt_s) ? dt_s : 1.0e30f;
    }
    int ok_no_break = !((max_del_t <= GEN_MAX_DEL_T) && (max_del_t == max_del_t));
    int ok_kept = (stored_ti == 20.0f);
    return (ok_no_break && ok_kept) ? 1 : 0;
}
"""
    cpp = tmp_path / "nan_guard.cpp"
    so = tmp_path / "nan_guard.so"
    cpp.write_text(code, encoding="utf-8")
    subprocess.run(["clang++", "-O2", "-std=c++17", "-shared", "-fPIC", f"-I{kdir}", str(cpp), "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.check_nan_guard.restype = ctypes.c_int
    assert lib.check_nan_guard() == 1


def test_f2_zero_heating_peak_vav_and_single_zone() -> None:
    """Zero heating design load records min zone temp and sizes non-zero reheat and heater."""
    from openubem.gpusim import us_systems, us_vav

    idf = _single(GAIN_W, "vav")
    adapted, _ = adapt_us_idf_for_gpusim(idf)
    weather = _weather(30.0, 0.010)
    compiled = _compile_one_general_building(adapted, "zh", [Path(".")], weather, compute_shading=False)
    batch = pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    batch.zone_sys[0, 0] = 4.0
    pre = run_general_host(sizing_batch(batch), [weather], max_workers=1)
    p = pre.zone_peak_flow_m3_s[0]
    assert float(p[4]) == 0.0
    assert float(p[5]) > 15.0

    zspec = us_vav.VavZoneSpec(
        name="Z1",
        thermostat_name="T1",
        heating_schedule="H1",
        cooling_schedule="C1",
        floor_area_m2=100.0,
        volume_m3=300.0,
        people_count=10.0,
        people_schedule="One",
        min_flow_frac=0.3,
        oa_method="Flow/Zone",
        oa_per_person=0.0,
        oa_per_area=0.0,
        oa_per_zone=0.2,
        reheat_type="HotWater",
        damper_action="Normal",
        max_reheat_temp_c=40.0,
        cool_design_sat_c=12.8,
        cool_design_dt_c=11.1,
        heat_design_sat_c=50.0,
        heat_design_dt_c=11.1,
        cool_sizing_factor=1.0,
        heat_sizing_factor=1.0,
        max_flow_m3_s=None,
    )
    spec = us_vav.VavSystemSpec(
        system_name="Sys",
        system_type="VAV",
        cooling_coil_type="ChilledWater",
        central_heating_type="HotWater",
        cool_supply_min_c=12.8,
        cool_supply_max_c=12.8,
        central_heat_setpoint_c=10.0,
        oa_control_type="FixedMinimum",
        economizer_type="NoEconomizer",
        cool_sizing_factor=1.0,
        heat_sizing_factor=1.0,
        fan=us_vav.FanSpec(0.6, 500.0, 0.9, 1.0, 0.25, us_vav.CurveQuartic(0.04, 0.06, -0.04, 0.94, 0.0), "DrawThrough"),
        zones=(zspec,),
        dx_coil=None,
        boiler=None,
        chiller=None,
    )
    sz = us_vav.size_from_zone_peaks(
        spec, [[50000.0, 24.0, 0.009, 32.0, 0.010]], [[0.0, 0.0, 0.0, 5.0, 0.004]], [0.2], 101325.0
    )
    assert sz.zone_reheat_cap_w[0] > 1000.0

    sz_spec = {
        "name": "SZ",
        "cooling": True,
        "heat_pump": False,
        "economizer": False,
        "fan_dp": 250.0,
        "fan_eff": 0.6,
        "cool_cop": 3.0,
        "heat_cop": 3.0,
        "hp_min_t": -10.0,
        "backup_max_t": 10.0,
        "backup_eff": 0.8,
        "gas_eff": 0.8,
        "defrost_fraction": 0.0,
        "t_sp_min": 12.8,
    }
    design = {
        "heat_load": 0.0,
        "heat_t_zone": 21.1,
        "heat_w_zone": 0.005,
        "heat_t_out": 5.0,
        "heat_w_out": 0.004,
        "cool_load": 5000.0,
        "cool_t_zone": 24.0,
        "cool_w_zone": 0.009,
        "cool_t_out": 32.0,
        "cool_w_out": 0.010,
        "oa_flow": 0.12,
    }
    sized_sz = us_systems.size(sz_spec, design, 0.0)
    assert sized_sz["gas_cap"] > 1000.0


def test_f3_hw_vav_reheat_cap_and_zero_cap(tmp_path: Path) -> None:
    """HW VAV reheat stores its coil cap in slot 6 and 0.0 caps reheat to 0 W."""
    import ctypes
    import subprocess
    from openubem.gpusim import general_model, us_vav

    zspec = us_vav.VavZoneSpec(
        name="Z1",
        thermostat_name="T1",
        heating_schedule="H1",
        cooling_schedule="C1",
        floor_area_m2=100.0,
        volume_m3=300.0,
        people_count=10.0,
        people_schedule="One",
        min_flow_frac=0.3,
        oa_method="Flow/Zone",
        oa_per_person=0.0,
        oa_per_area=0.0,
        oa_per_zone=0.1,
        reheat_type="HotWater",
        damper_action="Normal",
        max_reheat_temp_c=40.0,
        cool_design_sat_c=12.8,
        cool_design_dt_c=11.1,
        heat_design_sat_c=40.0,
        heat_design_dt_c=11.1,
        cool_sizing_factor=1.0,
        heat_sizing_factor=1.0,
        max_flow_m3_s=None,
    )
    spec = us_vav.VavSystemSpec(
        system_name="V1",
        system_type="VAV",
        cooling_coil_type="ChilledWater",
        central_heating_type="HotWater",
        cool_supply_min_c=12.8,
        cool_supply_max_c=12.8,
        central_heat_setpoint_c=10.0,
        oa_control_type="FixedMinimum",
        economizer_type="NoEconomizer",
        cool_sizing_factor=1.0,
        heat_sizing_factor=1.0,
        fan=us_vav.FanSpec(0.6, 500.0, 0.9, 1.0, 0.25, us_vav.CurveQuartic(0.04, 0.06, -0.04, 0.94, 0.0), "DrawThrough"),
        zones=(zspec,),
        dx_coil=None,
        boiler=None,
        chiller=None,
    )
    zone_sys = np.zeros((1, general_model.SYS_STRIDE), dtype=np.float32)
    infos = [{
        "vav": {"spec": spec, "zone": zspec, "elevation": 0.0, "ep_coil_tol": True},
        "sf_heat": 1.0,
        "sf_cool": 1.0,
        "v_oa": 0.1,
    }]
    peaks = np.zeros((1, general_model.SYS_OUT_HDR), dtype=np.float32)
    peaks[0, 4:9] = [4000.0, 21.0, 0.006, -5.0, 0.002]
    peaks[0, 9:14] = [10000.0, 24.0, 0.009, 32.0, 0.011]
    general_model._size_vav_plant(zone_sys, infos, [0], peaks)
    assert float(zone_sys[0, 6]) > 0.0

    kdir = Path(__file__).resolve().parents[2] / "openubem/gpusim/backends/kernel"
    code = r"""
#define GPUSIM_HOST
#include <math.h>
#include "general_common.h"
extern "C" float run_rh(float cap) {
    float sys[32] = {0};
    sys[US_VAV_Z_DESIGN] = 1.0f;
    sys[US_VAV_Z_MIN_FRAC] = 0.3f;
    sys[US_VAV_Z_T_RH_MAX] = 40.0f;
    sys[US_VAV_Z_RH_CAP] = cap;
    float zt = 0.0f, m = 0.0f, q_rh = 0.0f, q_c = 0.0f;
    us_vav_zone_step(sys, 12.8f, 0.008f, 1.2f, 500.0f, 5000.0f, 21.0f, 24.0f, 1, &zt, &m, &q_rh, &q_c);
    return q_rh;
}
"""
    cpp = tmp_path / "vav_rh.cpp"
    so = tmp_path / "vav_rh.so"
    cpp.write_text(code, encoding="utf-8")
    subprocess.run(["clang++", "-O2", "-std=c++17", "-shared", "-fPIC", f"-I{kdir}", str(cpp), "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.run_rh.argtypes = [ctypes.c_float]
    lib.run_rh.restype = ctypes.c_float
    assert lib.run_rh(0.0) == 0.0
    assert lib.run_rh(500.0) == pytest.approx(500.0, rel=1.0e-5)
    assert lib.run_rh(-1.0) > 500.0


def test_f4_setback_recovery_selects_peak_flow_and_uses_t_mat() -> None:
    """Sizing picks peak flow over setback-recovery load spike and divides by (t_heat - t_mat)."""
    idf = _single(GAIN_W, "unitary")
    adapted, _ = adapt_us_idf_for_gpusim(idf)
    weather = _weather(-10.0, 0.001)
    compiled = _compile_one_general_building(adapted, "f4", [Path(".")], weather, compute_shading=False)
    batch = pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    hsp = np.full(8760, 21.1, dtype=np.float32)
    for d in range(365):
        hsp[d * 24 + 8 : d * 24 + 18] = 15.6
    batch.zone_heat_sp_hr[0] = hsp
    batch.zone_cool_sp_hr[0] = np.full(8760, 30.0, dtype=np.float32)
    batch.zone_sys[0, 0] = 4.0
    pre = run_general_host(sizing_batch(batch), [weather], max_workers=1)
    p = pre.zone_peak_flow_m3_s[0]
    assert float(p[5]) == pytest.approx(21.1, abs=0.1)
    rho = 101325.0 / (287.0 * (20.0 + 273.15) * (1.0 + 1.6077687 * 1.0e-5))
    cp_sup = 1004.84 + 0.008 * 1858.95
    naive_flow = float(p[4]) / (rho * cp_sup * (50.0 - float(p[5])))
    assert float(p[14]) > 0.0
    assert float(p[14]) < naive_flow


def test_defrost_unmet_does_not_subtract_from_delivered_capacity(tmp_path: Path) -> None:
    """DX heat pump defrost load never reduces delivered heating capacity (DXCoils.cc:11102,11222)."""
    import ctypes
    import subprocess
    from openubem.gpusim import us_systems

    spec = {
        "mass": 0.5,
        "flow": 0.42,
        "fan_power": 150.0,
        "oa_fraction": 0.0,
        "heat_pump": True,
        "hp_min_t": -20.0,
        "heat_cap": 5000.0,
        "heat_cop": 3.0,
        "defrost_fraction": 0.1,
        "backup_max_t": 10.0,
        "backup_cap": 0.0,
        "backup_eff": 1.0,
        "gas_cap": 0.0,
        "gas_eff": 1.0,
    }
    t_in = 20.0 + 150.0 / (0.5 * us_systems.cp_air(0.004))
    cap_no_def, _, _, _, _ = us_systems.heating_coil(
        5000.0, 0.42, 3.0, 0.0, t_in, 0.004, 0.5, 0.0, 0.003, 101325.0
    )
    cap_def, _, _, q_def, defrosting = us_systems.heating_coil(
        5000.0, 0.42, 3.0, 0.1, t_in, 0.004, 0.5, 0.0, 0.003, 101325.0
    )
    assert defrosting and q_def > 10.0
    assert cap_def == pytest.approx(cap_no_def, rel=1.0e-6)
    _, _, _, _, deliv_py = us_systems.heating_step(
        spec, (20.0, 0.004, 20000.0, 0.0, 0.003, 101325.0)
    )
    assert deliv_py == pytest.approx(cap_def, rel=1.0e-5)

    kdir = Path(__file__).resolve().parents[2] / "openubem/gpusim/backends/kernel"
    code = r"""
#define GPUSIM_HOST
#include <math.h>
#include "general_common.h"
extern "C" float run_def(void) {
    float s[US_SZ_P_COUNT] = {0};
    s[US_SZ_P_DESIGN] = 0.42f;
    s[US_SZ_P_HEAT_PUMP] = 1.0f;
    s[US_SZ_P_MASS] = 0.5f;
    s[US_SZ_P_FAN] = 150.0f;
    s[US_SZ_P_HEAT_CAP] = 5000.0f;
    s[US_SZ_P_HEAT_COP] = 3.0f;
    s[US_SZ_P_HP_MIN_T] = -20.0f;
    s[US_SZ_P_BACKUP_MAX_T] = 10.0f;
    s[US_SZ_P_BACKUP_EFF] = 1.0f;
    s[US_SZ_P_DEFROST] = 0.1f;
    UsSzOut o;
    us_sz_step(s, 0.0f, 20.0f, 0.004f, 0.0f, 20000.0f, 0.0f, 0.003f, 101325.0f, 0.0f, &o);
    return o.coil_heat_w;
}
"""
    cpp = tmp_path / "sz_def.cpp"
    so = tmp_path / "sz_def.so"
    cpp.write_text(code, encoding="utf-8")
    subprocess.run(["clang++", "-O2", "-std=c++17", "-shared", "-fPIC", f"-I{kdir}", str(cpp), "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.run_def.restype = ctypes.c_float
    assert lib.run_def() == pytest.approx(deliv_py, rel=1.0e-4)


def test_zone_multiplier_scales_energy_and_area_not_zone_temp() -> None:
    """Zone Multiplier=5 scales area and energy outputs 5x while keeping 1-zone air temp identical."""
    idf1 = _single(GAIN_W, "unitary")
    idf5 = idf1.replace("Zone,Z1,0,0,0,0,1,1,", "Zone,Z1,0,0,0,0,1,5,", 1)
    assert idf5 != idf1
    weather = _weather(30.0, 0.012)
    a1, _ = adapt_us_idf_for_gpusim(idf1)
    a5, _ = adapt_us_idf_for_gpusim(idf5)
    b1 = pack_compiled_general_buildings(
        [_compile_one_general_building(a1, "m1", [Path(".")], weather, compute_shading=False)],
        np.zeros(1, dtype=np.int32),
    )
    b5 = pack_compiled_general_buildings(
        [_compile_one_general_building(a5, "m5", [Path(".")], weather, compute_shading=False)],
        np.zeros(1, dtype=np.int32),
    )
    assert float(b5.zone_multiplier[0]) == pytest.approx(5.0)
    assert float(b5.zone_floor_area[0]) == pytest.approx(5.0 * float(b1.zone_floor_area[0]))
    r1 = run_general_host(b1, [weather], max_workers=1, record_zone_temp=True)
    r5 = run_general_host(b5, [weather], max_workers=1, record_zone_temp=True)
    np.testing.assert_allclose(r5.zone_mean_air_temp_c, r1.zone_mean_air_temp_c, atol=1.0e-5)
    assert float(r5.annual_cooling_kwh[0]) == pytest.approx(5.0 * float(r1.annual_cooling_kwh[0]), rel=1.0e-5)
    assert float(r5.zone_annual_cool_kwh[0]) == pytest.approx(5.0 * float(r1.zone_annual_cool_kwh[0]), rel=5.0e-3)
    assert float(r5.hourly_fan_j.sum()) == pytest.approx(5.0 * float(r1.hourly_fan_j.sum()), rel=1.0e-5)
    assert float(r5.hourly_cooling_elec_j.sum()) == pytest.approx(5.0 * float(r1.hourly_cooling_elec_j.sum()), rel=1.0e-5)
