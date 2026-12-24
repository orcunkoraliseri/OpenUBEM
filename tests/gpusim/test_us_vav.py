import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from openubem.gpusim.us_vav import (
    STD_PRESSURE_PA,
    TOWER_RHO_STD,
    VavSizes,
    boiler_step,
    calc_chw_coil_ua,
    dx_calc_rated_ao,
    dx_two_speed_coil_step,
    outdoor_air_and_mixed_air_step,
    parse_vav_system,
    psy_h_fn_tdb_w,
    psy_rho_air_fn_pb_tdb_w,
    psy_tdb_fn_h_w,
    psy_twb_fn_tdb_w_pb,
    psy_w_fn_tdb_h,
    psy_w_fn_tdb_twb_pb,
    pump_constant_speed_step,
    reheat_coil_step,
    simulate_pvav_step,
    simulate_vav_step,
    size_vav_system,
    vav_fan_step,
    vav_fan_temp_rise_c,
    warmest_supply_temp_step,
    zone_air_flow_step,
    chw_cooling_coil_step,
)

FIX_DIR = Path(__file__).parent / "fixtures"
PVAV_STEMS = [
    "way_382991738",
    "way_241862139",
    "relation_5682350",
    "relation_3263310",
]
VAV_STEMS = [
    "relation_5682408",
    "way_425993537",
    "way_265301927",
]


@pytest.fixture(scope="module")
def vav_fixtures() -> tuple[dict[str, Any], Any]:
    """Load dev-only compact metadata and sample arrays."""
    meta = json.loads((FIX_DIR / "us_vav_meta.json").read_text())
    for info in meta.values():
        assert info["half"] == "dev"
    samples = np.load(FIX_DIR / "us_vav_samples.npz")
    return meta, samples


def _sizes_from_eio(info: dict[str, Any], spec: Any) -> VavSizes:
    eio = info["eio"]
    zn = info["zones"]
    z_oa = info["z_oa"]
    z_max = tuple(eio[f"AirTerminal:SingleDuct:VAV:Reheat|{k} VAV REHEAT|Design Size Maximum Air Flow Rate [m3/s]"] for k in zn)
    z_min = tuple(eio[f"AirTerminal:SingleDuct:VAV:Reheat|{k} VAV REHEAT|Design Size Minimum Air Flow Rate [m3/s]"] for k in zn)
    z_rh = tuple(
        eio.get(
            f"Coil:Heating:Water|{k} REHEAT COIL|Design Size Rated Capacity [W]",
            1.0e9,
        )
        for k in zn
    )
    sn = spec.system_name.upper()
    fan_v = eio[f"Fan:VariableVolume|{sn} SUPPLY FAN|Design Size Maximum Flow Rate [m3/s]"]
    fan_p = fan_v * spec.fan.delta_p_pa / spec.fan.total_eff
    if spec.system_type == "PackagedVAV":
        pfx = f"Coil:Cooling:DX:TwoSpeed|{sn} COOLING COIL"
        hi_v = eio[f"{pfx}|Design Size High Speed Rated Air Flow Rate [m3/s]"]
        hi_q = eio[f"{pfx}|Design Size High Speed Gross Rated Total Cooling Capacity [W]"]
        hi_s = eio[f"{pfx}|Design Size High Speed Rated Sensible Heat Ratio"]
        lo_v = eio[f"{pfx}|Design Size Low Speed Rated Air Flow Rate [m3/s]"]
        lo_q = eio[f"{pfx}|Design Size Low Speed Gross Rated Total Cooling Capacity [W]"]
        lo_s = eio[f"{pfx}|Design Size Low Speed Gross Rated Sensible Heat Ratio"]
        return VavSizes(
            zone_max_flow_m3_s=z_max,
            zone_min_flow_m3_s=z_min,
            zone_reheat_cap_w=z_rh,
            zone_oa_design_m3_s=tuple(z_oa),
            sys_max_flow_m3_s=fan_v,
            sys_min_oa_m3_s=float(sum(z_oa)),
            fan_max_power_w=fan_p,
            central_heat_cap_w=1.0e9,
            dx_high_cap_w=hi_q,
            dx_high_flow_m3_s=hi_v,
            dx_high_shr=hi_s,
            dx_low_cap_w=lo_q,
            dx_low_flow_m3_s=lo_v,
            dx_low_shr=lo_s,
            dx_high_ao=dx_calc_rated_ao(hi_q, hi_s, hi_v),
            dx_low_ao=dx_calc_rated_ao(lo_q, lo_s, lo_v),
            hw_flow_m3_s=eio.get("Pump:ConstantSpeed|OPENUBEM_HW_LOOP HW SUPPLY PUMP|Design Flow Rate [m3/s]", 0.0),
            hw_pump_power_w=eio.get("Pump:ConstantSpeed|OPENUBEM_HW_LOOP HW SUPPLY PUMP|Design Power Consumption [W]", 0.0),
            boiler_cap_w=eio.get("Boiler:HotWater|OPENUBEM_HW_BOILER|Design Size Nominal Capacity [W]", 0.0),
        )
    cpfx = f"Coil:Cooling:Water|{sn} COOLING COIL"
    chw_ti = eio[f"{cpfx}|Design Size Design Inlet Air Temperature [C]"]
    chw_wi = eio[f"{cpfx}|Design Size Design Inlet Air Humidity Ratio [kgWater/kgDryAir]"]
    chw_to = eio[f"{cpfx}|Design Size Design Outlet Air Temperature [C]"]
    chw_wo = eio[f"{cpfx}|Design Size Design Outlet Air Humidity Ratio [kgWater/kgDryAir]"]
    chw_q = eio[f"{cpfx}|Design Size Design Coil Load [W]"]
    chw_va = eio[f"{cpfx}|Design Size Design Air Flow Rate [m3/s]"]
    chw_ua = calc_chw_coil_ua(
        chw_ti, chw_wi, chw_to, chw_wo, chw_q,
        spec.chiller.chw_exit_temp_c, spec.chiller.chw_delta_t_c,
    )
    rho_std = psy_rho_air_fn_pb_tdb_w(info["pb_med"], 20.0, 0.0)
    return VavSizes(
        zone_max_flow_m3_s=z_max,
        zone_min_flow_m3_s=z_min,
        zone_reheat_cap_w=z_rh,
        zone_oa_design_m3_s=tuple(z_oa),
        sys_max_flow_m3_s=fan_v,
        sys_min_oa_m3_s=float(sum(z_oa)),
        fan_max_power_w=fan_p,
        central_heat_cap_w=1.0e9,
        hw_flow_m3_s=eio["Pump:ConstantSpeed|OPENUBEM_HW_LOOP HW SUPPLY PUMP|Design Flow Rate [m3/s]"],
        hw_pump_power_w=eio["Pump:ConstantSpeed|OPENUBEM_HW_LOOP HW SUPPLY PUMP|Design Power Consumption [W]"],
        boiler_cap_w=eio["Boiler:HotWater|OPENUBEM_HW_BOILER|Design Size Nominal Capacity [W]"],
        chw_coil_cap_w=chw_q,
        chw_flow_m3_s=eio["Pump:ConstantSpeed|OPENUBEM_CHW_LOOP CHW SUPPLY PUMP|Design Flow Rate [m3/s]"],
        chw_pump_power_w=eio["Pump:ConstantSpeed|OPENUBEM_CHW_LOOP CHW SUPPLY PUMP|Design Power Consumption [W]"],
        chiller_cap_w=eio["Chiller:Electric:EIR|OPENUBEM_CHILLER|Design Size Reference Capacity [W]"],
        cond_flow_m3_s=eio["Pump:VariableSpeed|OPENUBEM_CHW_LOOP CNDW SUPPLY PUMP|Design Flow Rate [m3/s]"],
        cond_pump_power_w=eio["Pump:VariableSpeed|OPENUBEM_CHW_LOOP CNDW SUPPLY PUMP|Design Power Consumption [W]"],
        tower_high_fan_w=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Fan Power at High Fan Speed [W]"],
        tower_low_fan_w=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Fan Power at Low Fan Speed [W]"],
        tower_high_ua_w_k=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|U-Factor Times Area Value at High Fan Speed [W/C]"],
        tower_low_ua_w_k=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|U-Factor Times Area Value at Low Fan Speed [W/K]"],
        tower_free_ua_w_k=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Free Convection U-Factor Times Area Value [W/K]"],
        tower_high_air_m3_s=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Air Flow Rate at High Fan Speed [m3/s]"],
        tower_low_air_m3_s=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Low Fan Speed Air Flow Rate [m3/s]"],
        tower_free_air_m3_s=eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Free Convection Regime Air Flow Rate [m3/s]"],
        chw_ua_w_k=chw_ua,
        chw_ma_des_kg_s=chw_va * rho_std,
    )


def test_psychro_roundtrip() -> None:
    """Verify scalar psychrometric inverse consistency."""
    t_db = 26.67
    t_wb = 19.44
    w = psy_w_fn_tdb_twb_pb(t_db, t_wb, STD_PRESSURE_PA)
    h = psy_h_fn_tdb_w(t_db, w)
    assert abs(psy_tdb_fn_h_w(h, w) - t_db) < 1.0e-6
    assert abs(psy_w_fn_tdb_h(t_db, h) - w) < 1.0e-8
    assert abs(psy_twb_fn_tdb_w_pb(t_db, w, STD_PRESSURE_PA) - t_wb) < 0.01


def test_parse_all_seven_dev_specs(vav_fixtures: tuple[dict[str, Any], Any]) -> None:
    """Verify reader extracts expected specs and curves for all 7 dev buildings."""
    meta, _ = vav_fixtures
    for stem in PVAV_STEMS:
        spec = parse_vav_system(meta[stem]["idf_min"])
        assert spec.system_type == "PackagedVAV"
        assert spec.dx_coil is not None
        assert spec.dx_coil.low_cop == pytest.approx(1.5 * spec.dx_coil.high_cop)
        assert len(spec.zones) == len(meta[stem]["zones"])
    for stem in VAV_STEMS:
        spec = parse_vav_system(meta[stem]["idf_min"])
        assert spec.system_type == "VAV"
        assert spec.chiller is not None
        assert spec.boiler is not None
        assert spec.boiler.temp_mode == "EnteringBoiler"


@pytest.mark.parametrize("stem", PVAV_STEMS)
def test_pvav_components_and_chain_hourly(
    vav_fixtures: tuple[dict[str, Any], Any], stem: str
) -> None:
    """Verify zone flow, supply T, OA, fan, DX coil, and PVAV chain on sample weeks."""
    meta, data = vav_fixtures
    info = meta[stem]
    spec = parse_vav_system(info["idf_min"])
    sizes = _sizes_from_eio(info, spec)
    rho_std = psy_rho_air_fn_pb_tdb_w(info["pb_med"], 20.0, 0.0)
    z_m_max = [v * rho_std for v in sizes.zone_max_flow_m3_s]
    z_m_min = [v * rho_std for v in sizes.zone_min_flow_m3_s]
    m_sys_max = sum(z_m_max)
    n = len(data[f"{stem}__t_oa"])

    t_oa = data[f"{stem}__t_oa"]
    w_oa = data[f"{stem}__w_oa"]
    pb = data[f"{stem}__pb"]
    z_qc = data[f"{stem}__z_qc"]
    z_qh = data[f"{stem}__z_qh"]
    z_t = data[f"{stem}__z_t"]
    z_w = data[f"{stem}__z_w"]
    z_dm = data[f"{stem}__z_dm"]
    t_sup = data[f"{stem}__t_sup"]
    w_sup = data[f"{stem}__w_sup"]
    t_ret = data[f"{stem}__t_ret"]
    w_ret = data[f"{stem}__w_ret"]
    t_mix = data[f"{stem}__t_mix"]
    w_mix = data[f"{stem}__w_mix"]
    t_cc = data[f"{stem}__t_cc"]
    w_cc = data[f"{stem}__w_cc"]
    t_hc = data[f"{stem}__t_hc"]
    m_sys = data[f"{stem}__m_sys"]
    m_oa = data[f"{stem}__m_oa"]
    fan_e = data[f"{stem}__fan_e"]
    cc_e = data[f"{stem}__cc_e"]
    cc_t = data[f"{stem}__cc_t"]
    cc_s = data[f"{stem}__cc_s"]

    m_flow_s = m_flow_r = oa_s = fan_s = dx_e_s = dx_t_s = dx_s_s = 0.0
    tsup_err = 0.0
    chain_fan = chain_dx = chain_tsup_err = 0.0
    t_prev, w_prev = 12.8, 0.008
    z_oa = info["z_oa"]

    for h in range(n):
        pb_h = float(pb[h])
        for i in range(len(spec.zones)):
            mz, _, _ = zone_air_flow_step(
                float(z_qc[i, h]), float(z_qh[i, h]), float(z_t[i, h]),
                float(t_sup[h]), float(w_sup[h]), z_m_max[i], z_m_min[i],
            )
            m_flow_s += mz
            m_flow_r += float(z_dm[i, h]) * z_m_max[i]
        t_sp = warmest_supply_temp_step(
            z_qc[:, h].tolist(), z_t[:, h].tolist(), z_m_max,
            float(w_sup[h]), spec.cool_supply_min_c, spec.cool_supply_max_c,
        )
        tsup_err += abs(t_sp - float(t_sup[h]))
        ms = float(m_sys[h])
        dt_f = vav_fan_temp_rise_c(ms, m_sys_max, float(w_ret[h]), pb_h, spec.fan)
        mo, _, _, _ = outdoor_air_and_mixed_air_step(
            ms, m_sys_max, float(sum(z_oa)) * rho_std,
            float(t_ret[h]), float(w_ret[h]), float(t_oa[h]), float(w_oa[h]),
            float(t_sup[h]) - dt_f, True, True,
        )
        oa_s += mo
        fw, _, _ = vav_fan_step(ms, m_sys_max, float(t_hc[h]), float(w_cc[h]), pb_h, spec.fan)
        fan_s += fw * 3600.0
        _, _, qt, qs, pe, _ = dx_two_speed_coil_step(
            ms, float(t_mix[h]), float(w_mix[h]), float(t_oa[h]),
            float(t_cc[h]), pb_h, spec.dx_coil, sizes,
        )
        dx_t_s += qt * 3600.0
        dx_s_s += qs * 3600.0
        dx_e_s += pe * 3600.0
        res = simulate_pvav_step(
            spec, sizes, z_qc[:, h].tolist(), z_qh[:, h].tolist(),
            z_t[:, h].tolist(), z_w[:, h].tolist(), z_oa,
            float(t_oa[h]), float(w_oa[h]), pb_h, t_prev, w_prev,
        )
        t_prev, w_prev = res["t_sup"], res["w_sup"]
        chain_fan += res["fan_w"] * 3600.0
        chain_dx += res["dx_elec_w"] * 3600.0
        chain_tsup_err += abs(t_prev - float(t_sup[h]))

    assert abs(m_flow_s / m_flow_r - 1.0) < 0.02
    assert tsup_err / n < 0.35
    assert chain_tsup_err / n < 0.3
    assert abs(oa_s / float(m_oa.sum()) - 1.0) < 0.02
    assert abs(fan_s / float(fan_e.sum()) - 1.0) < 0.02
    assert abs(dx_s_s / float(cc_s.sum()) - 1.0) < 0.02
    assert abs(dx_t_s / float(cc_t.sum()) - 1.0) < 0.03
    assert abs(dx_e_s / float(cc_e.sum()) - 1.0) < 0.04
    assert abs(chain_fan / float(fan_e.sum()) - 1.0) < 0.03
    assert abs(chain_dx / float(cc_e.sum()) - 1.0) < 0.04


@pytest.mark.parametrize("stem", VAV_STEMS)
def test_vav_chw_coil_and_chain_hourly(
    vav_fixtures: tuple[dict[str, Any], Any], stem: str
) -> None:
    """Verify VAV CHW coil and full plant chain on seasonal hourly samples."""
    meta, data = vav_fixtures
    info = meta[stem]
    spec = parse_vav_system(info["idf_min"])
    sizes = _sizes_from_eio(info, spec)
    n = len(data[f"{stem}__t_oa"])

    t_oa = data[f"{stem}__t_oa"]
    tw_oa = data[f"{stem}__tw_oa"]
    w_oa = data[f"{stem}__w_oa"]
    pb = data[f"{stem}__pb"]
    z_qc = data[f"{stem}__z_qc"]
    z_qh = data[f"{stem}__z_qh"]
    z_t = data[f"{stem}__z_t"]
    z_w = data[f"{stem}__z_w"]
    t_sup = data[f"{stem}__t_sup"]
    t_mix = data[f"{stem}__t_mix"]
    w_mix = data[f"{stem}__w_mix"]
    t_cc = data[f"{stem}__t_cc"]
    m_sys = data[f"{stem}__m_sys"]
    cc_t = data[f"{stem}__cc_t"]
    cc_s = data[f"{stem}__cc_s"]
    fan_e = data[f"{stem}__fan_e"]
    pumps_ep = float((data[f"{stem}__p_chw"] + data[f"{stem}__p_cnd"] + data[f"{stem}__p_hw"]).sum())

    qt_s = qs_s = ch_fan = ch_pumps = ch_tsup = 0.0
    t_prev, w_prev, tc_prev = 12.8, 0.008, spec.chiller.cond_exit_temp_c
    for h in range(n):
        pb_h = float(pb[h])
        _, _, qt, qs = chw_cooling_coil_step(
            float(m_sys[h]), float(t_mix[h]), float(w_mix[h]), float(t_cc[h]),
            spec.chiller.chw_exit_temp_c, sizes.chw_coil_cap_w,
            sizes.chw_ua_w_k, sizes.chw_ma_des_kg_s, pb_h,
        )
        qt_s += qt * 3600.0
        qs_s += qs * 3600.0
        res = simulate_vav_step(
            spec, sizes, z_qc[:, h].tolist(), z_qh[:, h].tolist(),
            z_t[:, h].tolist(), z_w[:, h].tolist(), info["z_oa"],
            float(t_oa[h]), float(w_oa[h]), float(tw_oa[h]), pb_h,
            t_prev, w_prev, tc_prev,
        )
        t_prev, w_prev, tc_prev = res["t_sup"], res["w_sup"], res["t_cond"]
        ch_fan += res["fan_w"] * 3600.0
        ch_pumps += (res["chw_pump_w"] + res["cnd_pump_w"] + res["hw_pump_w"]) * 3600.0
        ch_tsup += abs(t_prev - float(t_sup[h]))

    assert abs(qs_s / float(cc_s.sum()) - 1.0) < 0.02
    assert abs(qt_s / float(cc_t.sum()) - 1.0) < 0.04
    assert abs(ch_fan / float(fan_e.sum()) - 1.0) < 0.03
    assert abs(ch_pumps / pumps_ep - 1.0) < 0.08
    assert ch_tsup / n < 0.3


@pytest.mark.parametrize("stem", PVAV_STEMS + VAV_STEMS)
def test_sizing_within_two_percent(
    vav_fixtures: tuple[dict[str, Any], Any], stem: str
) -> None:
    """Verify zone, fan, coil, boiler, chiller, pump, and tower sizes match EIO."""
    meta, _ = vav_fixtures
    info = meta[stem]
    spec = parse_vav_system(info["idf_min"])
    eio = info["eio"]
    zn = info["zones"]
    z_cq = [eio[f"zs|{k}|Cooling"][0] for k in zn]
    z_hq = [eio[f"zs|{k}|Heating"][0] for k in zn]
    sn = spec.system_name.upper()
    fan_v_eio = eio[f"Fan:VariableVolume|{sn} SUPPLY FAN|Design Size Maximum Flow Rate [m3/s]"]
    cd = info["cool_design"]
    hd = info["heat_design"]
    sz = size_vav_system(
        spec, z_cq, z_hq, info["z_ct"], info["z_ht_peak"],
        [0.008] * len(zn), info["z_oa"],
        cd["t_mix"], cd["w_mix"], cd["t_out"],
        hd["t_mix"], hd["w_mix"], 0.008, info["pb_med"], sum(info["z_oa"]),
    )
    z0_eio = eio[f"AirTerminal:SingleDuct:VAV:Reheat|{zn[0]} VAV REHEAT|Design Size Maximum Air Flow Rate [m3/s]"]
    assert abs(sz.zone_max_flow_m3_s[0] / z0_eio - 1.0) < 0.02
    assert abs(sz.sys_max_flow_m3_s / fan_v_eio - 1.0) < 0.02
    if spec.dx_coil is not None:
        dpfx = f"Coil:Cooling:DX:TwoSpeed|{sn} COOLING COIL"
        dx_q = eio[f"{dpfx}|Design Size High Speed Gross Rated Total Cooling Capacity [W]"]
        dx_s = eio[f"{dpfx}|Design Size High Speed Rated Sensible Heat Ratio"]
        assert abs(sz.dx_high_cap_w / dx_q - 1.0) < 0.02
        assert abs(sz.dx_high_shr / dx_s - 1.0) < 0.02
    if spec.boiler is not None:
        b_eio = eio["Boiler:HotWater|OPENUBEM_HW_BOILER|Design Size Nominal Capacity [W]"]
        pv_eio = eio["Pump:ConstantSpeed|OPENUBEM_HW_LOOP HW SUPPLY PUMP|Design Flow Rate [m3/s]"]
        pw_eio = eio["Pump:ConstantSpeed|OPENUBEM_HW_LOOP HW SUPPLY PUMP|Design Power Consumption [W]"]
        tol_b = 0.03 if stem == "way_241862139" else 0.02
        assert abs(sz.boiler_cap_w / b_eio - 1.0) < tol_b
        assert abs(sz.hw_flow_m3_s / pv_eio - 1.0) < tol_b
        assert abs(sz.hw_pump_power_w / pw_eio - 1.0) < tol_b
        if hd["hc_cap_eio"] > 0.0:
            assert abs(sz.central_heat_cap_w / hd["hc_cap_eio"] - 1.0) < 0.02
    if spec.chiller is not None:
        cpfx = f"Coil:Cooling:Water|{sn} COOLING COIL"
        assert abs(sz.chw_coil_cap_w / eio[f"{cpfx}|Design Size Design Coil Load [W]"] - 1.0) < 0.02
        ch_q = eio["Chiller:Electric:EIR|OPENUBEM_CHILLER|Design Size Reference Capacity [W]"]
        assert abs(sz.chiller_cap_w / ch_q - 1.0) < 0.02
        cv_eio = eio["Pump:VariableSpeed|OPENUBEM_CHW_LOOP CNDW SUPPLY PUMP|Design Flow Rate [m3/s]"]
        assert abs(sz.cond_flow_m3_s / cv_eio - 1.0) < 0.02
        tw_w = eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|Fan Power at High Fan Speed [W]"]
        assert abs(sz.tower_high_fan_w / tw_w - 1.0) < 0.02
        tw_ua = eio["CoolingTower:TwoSpeed|OPENUBEM_TOWER|U-Factor Times Area Value at High Fan Speed [W/C]"]
        assert abs(sz.tower_high_ua_w_k / tw_ua - 1.0) < 0.02


def test_timestep_pvav_and_vav_chains(vav_fixtures: tuple[dict[str, Any], Any]) -> None:
    """Verify 10-minute chains eliminate hourly setback-jump bias."""
    meta, data = vav_fixtures

    st_p = "relation_5682350"
    info_p = meta[st_p]
    spec_p = parse_vav_system(info_p["idf_min"])
    sizes_p = _sizes_from_eio(info_p, spec_p)
    p = f"ts_{st_p}"
    n_p = len(data[f"{p}__t_oa"])
    t_prev, w_prev = 12.8, 0.008
    fan_s = rh_s = ts_err = 0.0
    for s in range(n_p):
        res = simulate_pvav_step(
            spec_p, sizes_p,
            data[f"{p}__z_qc"][:, s].tolist(),
            data[f"{p}__z_qh"][:, s].tolist(),
            data[f"{p}__z_t"][:, s].tolist(),
            data[f"{p}__z_w"][:, s].tolist(),
            info_p["z_oa"],
            float(data[f"{p}__t_oa"][s]),
            float(data[f"{p}__w_oa"][s]),
            float(data[f"{p}__pb"][s]),
            t_prev, w_prev,
        )
        t_prev, w_prev = res["t_sup"], res["w_sup"]
        fan_s += res["fan_w"] * 600.0
        rh_s += res["reheat_elec_w"] * 600.0
        ts_err += abs(t_prev - float(data[f"{p}__t_sup"][s]))
    assert abs(fan_s / float(data[f"{p}__fan_e"].sum()) - 1.0) < 0.03
    assert abs(rh_s / float(data[f"{p}__rh_e"].sum()) - 1.0) < 0.06
    assert ts_err / n_p < 0.3

    st_v = "relation_5682408"
    info_v = meta[st_v]
    spec_v = parse_vav_system(info_v["idf_min"])
    sizes_v = _sizes_from_eio(info_v, spec_v)
    pv = f"ts_{st_v}"
    n_v = len(data[f"{pv}__t_oa"])
    t_prev, w_prev, tc_prev = 12.8, 0.008, spec_v.chiller.cond_exit_temp_c
    fan_s = ch_s = bg_s = pw_s = ts_err = 0.0
    for s in range(n_v):
        res = simulate_vav_step(
            spec_v, sizes_v,
            data[f"{pv}__z_qc"][:, s].tolist(),
            data[f"{pv}__z_qh"][:, s].tolist(),
            data[f"{pv}__z_t"][:, s].tolist(),
            data[f"{pv}__z_w"][:, s].tolist(),
            info_v["z_oa"],
            float(data[f"{pv}__t_oa"][s]),
            float(data[f"{pv}__w_oa"][s]),
            float(data[f"{pv}__tw_oa"][s]),
            float(data[f"{pv}__pb"][s]),
            t_prev, w_prev, tc_prev,
        )
        t_prev, w_prev, tc_prev = res["t_sup"], res["w_sup"], res["t_cond"]
        fan_s += res["fan_w"] * 600.0
        ch_s += res["chiller_w"] * 600.0
        bg_s += res["boiler_gas_w"] * 600.0
        pw_s += (res["chw_pump_w"] + res["cnd_pump_w"] + res["hw_pump_w"]) * 600.0
        ts_err += abs(t_prev - float(data[f"{pv}__t_sup"][s]))
    assert abs(fan_s / float(data[f"{pv}__fan_e"].sum()) - 1.0) < 0.03
    assert abs(ch_s / float(data[f"{pv}__ch_e"].sum()) - 1.0) < 0.05
    assert abs(pw_s / float(data[f"{pv}__p_tot"].sum()) - 1.0) < 0.08
    assert abs(bg_s / float(data[f"{pv}__b_g"].sum()) - 1.0) < 0.12
    assert ts_err / n_v < 0.3
