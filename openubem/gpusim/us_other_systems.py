from __future__ import annotations

import math

from openubem.gpusim.us_systems import (
    CP_DA,
    CP_V,
    CURVES,
    FLOW_CAP_MAX,
    FLOW_CAP_MIN,
    HFG,
    RATED_PRESSURE,
    bypass_factor,
    cool_cap_ft,
    cooling_coil,
    quad,
    rated_shr,
    solve_plr,
    clip,
    design_flow,
    std_density,
    std_pressure,
    cp_air,
    enthalpy,
    read_objects,
    rho_air,
    t_from_hw,
    wet_bulb,
)
from openubem.gpusim.us_vav import (
    PUMP_SHAFT_PER_FLOW_HEAD,
    WATER_RHO_REF,
    BoilerSpec,
    ChillerSpec,
    CurveBiquadratic,
    CurveQuadratic,
    boiler_step,
    calc_chw_coil_ua,
    parse_plant,
    chiller_eir_step,
    chw_cooling_coil_step,
    pump_constant_speed_step,
    water_cp_j_kg_k,
    water_rho_kg_m3,
)

T_REF_K = 283.15
KELVIN = 273.15
IMPELLER_EFF = 0.78

WSHP_OUTPUTS = ("fan", "pump", "cooling", "heating_elec", "backup", "gas", "tower_heat")


def quad_linear(c, a: float, b: float, d: float, e: float) -> float:
    return c[0] + c[1] * a + c[2] * b + c[3] * d + c[4] * e


def quint_linear(c, a: float, b: float, d: float, e: float, f: float) -> float:
    return c[0] + c[1] * a + c[2] * b + c[3] * d + c[4] * e + c[5] * f


def ratio(t: float) -> float:
    return (t + KELVIN) / T_REF_K


def water_props(t: float) -> tuple[float, float]:
    rho = 999.83952 + 16.945176 * t - 7.9870401e-3 * t * t - 46.170461e-6 * t**3 + 105.56302e-9 * t**4 - 280.54253e-12 * t**5
    rho /= 1.0 + 16.897850e-3 * t
    cp = 4217.4 - 3.720283 * t + 0.1412855 * t**2 - 2.654387e-3 * t**3 + 2.093236e-5 * t**4
    return rho, cp


def pump_power(flow: float, head: float, motor_eff: float) -> float:
    return flow * head / (motor_eff * IMPELLER_EFF)


def cycling_run_fraction(plr: float, max_cycles: float, tau: float, on_fraction: float) -> float:
    if plr <= 0.0:
        return 0.0
    if plr >= 1.0:
        return 1.0
    plf = 1.0
    error = 1.0
    for _ in range(100):
        if error < 1e-5:
            break
        a = 4.0 * tau * max_cycles / 3600.0 * (1.0 - plr / plf)
        new = 1.0 - a if a < 1.5e-3 else 1.0 - a * (1.0 - math.exp(-1.0 / a))
        error = abs((new - plf) / plf)
        plf = new
    else:
        plf = 1.0
    r = plr / plf
    return min(r + (1.0 - r) * on_fraction, 1.0)


def size_wshp_zone(spec: dict, design: dict) -> dict:
    p = design["std_pressure"]
    rho_std = design["std_density"]
    flow = max(design["cool_flow"], design["heat_flow"])
    t_in = design["cool_t_in"]
    w_in = design["cool_w_in"]
    rho = rho_air(p, t_in, w_in)
    fan_power = flow * spec["fan_dp"] / spec["fan_eff"]
    w_sup = min(w_in, design["supply_w"])
    t_sup = min(t_in, design["supply_t"]) - fan_power / (cp_air(w_in) * rho * flow)
    wb = wet_bulb(t_in, w_in, p)
    water_t = design["loop_exit_t"]
    total_load = rho * flow * (enthalpy(t_in, w_in) - enthalpy(t_sup, w_sup))
    sens_load = rho * flow * (enthalpy(t_in, w_in) - enthalpy(t_sup, w_in))
    total = total_load / quad_linear(spec["cool_cap"], ratio(wb), ratio(water_t), 1.0, 1.0)
    sens = sens_load / quint_linear(spec["cool_sens"], ratio(t_in), ratio(wb), ratio(water_t), 1.0, 1.0)
    rho_w, cp_w = water_props(water_t)
    water_flow = total / (design["loop_delta_t"] * rho_w * cp_w)
    oa_part = min(design["oa_flow"] / max(design["heat_flow"], 1e-9), 1.0)
    heat_t_in = design["heat_zone_t"] + oa_part * (design["heat_out_t"] - design["heat_zone_t"])
    backup = rho_std * design["heat_flow"] * cp_air(design["supply_w"]) * (design["heat_supply_t"] - heat_t_in)
    return {
        "flow": flow,
        "mass": flow * rho_std,
        "oa_mass": design["oa_flow"] * rho_std,
        "fan_power": fan_power,
        "cool_cap": total,
        "cool_sens": sens,
        "heat_cap": total * spec["heat_cap_ratio"],
        "cool_power": total / spec["cool_cop"],
        "heat_power": total * spec["heat_cap_ratio"] / spec["heat_cop"],
        "water_flow": water_flow,
        "backup_cap": backup,
    }


def size_wshp_loop(spec: dict, zones: list[dict]) -> dict:
    flow = sum(z["water_flow"] for z in zones)
    rho_b, cp_b = water_props(spec["boiler_sizing_t"])
    return {
        "flow": flow,
        "pump_power": pump_power(flow, spec["pump_head"], spec["pump_motor_eff"]),
        "boiler_cap": flow * spec["loop_delta_t"] * rho_b * cp_b,
    }


def wshp_zone_step(
    spec: dict,
    z: dict,
    t_zone: float,
    w_zone: float,
    q_cool: float,
    q_heat: float,
    t_out: float,
    w_out: float,
    p: float,
    water_t: float,
) -> dict:
    out = {"plr": 0.0, "fan": 0.0, "cooling": 0.0, "heating_elec": 0.0, "backup": 0.0, "source": 0.0}
    cooling = q_cool < 0.0
    if not cooling and not q_heat > 0.0:
        return out
    mass = z["mass"]
    frac = min(z["oa_mass"] / mass, 1.0)
    w_in = w_zone + frac * (w_out - w_zone)
    h_in = enthalpy(t_zone, w_zone) + frac * (enthalpy(t_out, w_out) - enthalpy(t_zone, w_zone))
    t_in = t_from_hw(h_in, w_in)
    vl = mass / (z["flow"] * rho_air(spec["std_baro"], t_in, w_in))
    if cooling:
        wb = wet_bulb(t_in, w_in, p)
        total = z["cool_cap"] * quad_linear(spec["cool_cap"], ratio(wb), ratio(water_t), vl, 1.0)
        sens = z["cool_sens"] * quint_linear(spec["cool_sens"], ratio(t_in), ratio(wb), ratio(water_t), vl, 1.0)
        sens = min(sens, total)
        power = z["cool_power"] * quad_linear(spec["cool_pow"], ratio(wb), ratio(water_t), vl, 1.0)
        t_coil = t_in - sens / (mass * cp_air(w_in))
        h_coil = h_in - total / mass
        w_coil = (h_coil - CP_DA * t_coil) / (HFG + CP_V * t_coil)
        t_supply = t_coil + z["fan_power"] / (mass * cp_air(w_coil))
        net = mass * cp_air(min(w_coil, w_zone)) * (t_zone - t_supply)
        load = -q_cool
    else:
        total = z["heat_cap"] * quad_linear(spec["heat_cap"], ratio(t_in), ratio(water_t), vl, 1.0)
        power = z["heat_power"] * quad_linear(spec["heat_pow"], ratio(t_in), ratio(water_t), vl, 1.0)
        t_supply = t_in + (total + z["fan_power"]) / (mass * cp_air(w_in))
        net = mass * cp_air(min(w_in, w_zone)) * (t_supply - t_zone)
        load = q_heat
    plr = clip(load / net, 0.0, 1.0) if net > 0.0 else 1.0
    rtf = cycling_run_fraction(plr, spec["max_cycles"], spec["tau"], spec["on_fraction"])
    out["plr"] = plr
    out["fan"] = z["fan_power"] * plr
    elec = power * rtf
    if cooling:
        out["cooling"] = elec
        out["source"] = total * plr + elec
    else:
        out["heating_elec"] = elec
        out["source"] = -(total * plr - elec)
        if plr >= 1.0 and load > net and t_out <= spec["backup_max_t_out"]:
            out["backup"] = min(load - net, z["backup_cap"])
    return out


def wshp_loop_step(spec: dict, loop: dict, zones: list[dict], inputs, weather, water_t: float):
    t_out, w_out, p = weather
    row = {k: 0.0 for k in WSHP_OUTPUTS}
    source = 0.0
    running = False
    rho_w, cp_w = water_props(water_t)
    mcp = loop["flow"] * rho_w * cp_w
    low, high = spec["loop_min_t"], spec["loop_max_t"]
    coil_t = water_t
    boiler = 0.0
    if any(qc < 0.0 or qh > 0.0 for _, _, qc, qh in inputs):
        running = True
        row["pump"] = loop["pump_power"]
        pumped = water_t + spec["pump_motor_eff"] * loop["pump_power"] / mcp
        coil_t = clip(pumped, low, high)
        if pumped < low:
            boiler = min(mcp * (low - pumped), loop["boiler_cap"])
            coil_t = pumped + boiler / mcp
        elif pumped > high:
            row["tower_heat"] = mcp * (pumped - high)
    for z, (t_zone, w_zone, q_cool, q_heat) in zip(zones, inputs):
        r = wshp_zone_step(spec, z, t_zone, w_zone, q_cool, q_heat, t_out, w_out, p, coil_t)
        for k in ("fan", "cooling", "heating_elec", "backup"):
            row[k] += r[k]
        source += r["source"]
    if boiler > 0.0:
        c = spec["boiler_curve"]
        plr = boiler / loop["boiler_cap"]
        row["gas"] = boiler / (spec["boiler_eff"] * (c[0] + c[1] * plr + c[2] * plr * plr))
    return row, coil_t + source / mcp if running else water_t


def simulate_wshp(spec: dict, zones: list[dict], t_zone, w_zone, q_cool, q_heat, t_out, w_out, pressure, seconds) -> dict:
    loop = size_wshp_loop(spec, zones)
    totals = {k: 0.0 for k in WSHP_OUTPUTS}
    water_t = spec["loop_start_t"]
    n = len(zones)
    for i in range(len(t_out)):
        inputs = [(float(t_zone[j][i]), float(w_zone[j][i]), float(q_cool[j][i]), float(q_heat[j][i])) for j in range(n)]
        row, water_t = wshp_loop_step(
            spec, loop, zones, inputs, (float(t_out[i]), float(w_out[i]), float(pressure[i])), water_t
        )
        for k in WSHP_OUTPUTS:
            totals[k] += row[k] * float(seconds[i])
    return {k: v / 3.6e6 for k, v in totals.items()}


def size_ptac_zone(spec: dict, design: dict) -> dict:
    rho = design["std_density"]
    p = design["std_pressure"]
    flow = max(design["cool_flow"], design["heat_flow"])
    fan_power = flow * spec["fan_dp"] / spec["fan_eff"]
    t_in, w_in = design["cool_t_in"], design["cool_w_in"]
    w_sup = min(w_in, spec["supply_w"])
    t_sup = spec["supply_t"] - fan_power / (rho * flow * cp_air(w_in))
    load = rho * flow * (enthalpy(t_in, w_in) - enthalpy(t_sup, w_sup))
    cool_cap = load / cool_cap_ft(wet_bulb(t_in, w_in, p), design["cool_out_t"])
    cool_cap = clip(cool_cap, flow / FLOW_CAP_MAX, flow / FLOW_CAP_MIN)
    shr = rated_shr(flow, cool_cap, RATED_PRESSURE)
    a0 = bypass_factor(cool_cap, shr, flow, RATED_PRESSURE)
    oa_part = min(design["oa_flow"] / max(design["heat_flow"], 1e-9), 1.0)
    heat_t_in = design["heat_zone_t"] + oa_part * (design["heat_out_t"] - design["heat_zone_t"])
    return {
        "flow": flow,
        "mass": flow * rho,
        "oa_fraction": min(design["oa_flow"] / flow, 1.0),
        "fan_power": fan_power,
        "cool_cap": cool_cap,
        "shr": shr,
        "a0": 0.0 if a0 is None else a0,
        "heat_cap": rho * design["heat_flow"] * cp_air(spec["supply_w"]) * (spec["heat_supply_t"] - heat_t_in),
    }


def ptac_zone_step(
    spec: dict,
    z: dict,
    t_zone: float,
    w_zone: float,
    q_cool: float,
    q_heat: float,
    t_out: float,
    w_out: float,
    p: float,
) -> tuple[float, float, float]:
    cooling = q_cool < 0.0
    if not cooling and not q_heat > 0.0:
        return 0.0, 0.0, 0.0
    mass, fan, frac = z["mass"], z["fan_power"], z["oa_fraction"]
    t_mix = t_zone + frac * (t_out - t_zone)
    w_mix = w_zone + frac * (w_out - w_zone)
    cp = cp_air(min(w_mix, w_zone))
    oa = mass * cp * (t_zone - t_mix)
    if cooling:
        _, sens, power = cooling_coil(
            z["cool_cap"], z["flow"], z["a0"], spec["cool_cop"], t_mix, w_mix, mass, t_out, p
        )
        plr, _ = solve_plr(-q_cool, sens, oa, -fan, CURVES["cool_plf"])
        run = min(plr / quad(CURVES["cool_plf"], plr), 1.0)
        return fan * run, power * run, 0.0
    cap = z["heat_cap"]
    plr, _ = solve_plr(q_heat, cap, -oa, fan, CURVES["gas_plf"])
    run = min(plr / quad(CURVES["gas_plf"], plr), 1.0)
    return fan * run, 0.0, cap * run / spec["gas_eff"]


def simulate_ptac(spec: dict, zones: list[dict], t_zone, w_zone, q_cool, q_heat, t_out, w_out, pressure, seconds) -> dict:
    totals = {"fan": 0.0, "cooling": 0.0, "gas": 0.0}
    for j, z in enumerate(zones):
        for i in range(len(t_out)):
            fan, cool, gas = ptac_zone_step(
                spec, z, float(t_zone[j][i]), float(w_zone[j][i]), float(q_cool[j][i]), float(q_heat[j][i]),
                float(t_out[i]), float(w_out[i]), float(pressure[i]),
            )
            dt = float(seconds[i])
            totals["fan"] += fan * dt
            totals["cooling"] += cool * dt
            totals["gas"] += gas * dt
    return {k: v / 3.6e6 for k, v in totals.items()}


def read_ptac(expanded_idf: str) -> tuple[dict, list[str]]:
    objects = read_objects(expanded_idf)
    units = by_name(objects, "ZoneHVAC:PackagedTerminalAirConditioner")
    unit = next(iter(units.values()))
    fan = by_name(objects, "Fan:OnOff")[unit[13].lower()]
    heat = by_name(objects, "Coil:Heating:Fuel")[unit[15].lower()]
    cool = by_name(objects, "Coil:Cooling:DX:SingleSpeed")[unit[17].lower()]
    sizing = next(o[1:] for o in objects if o[0].lower() == "sizing:zone")
    spec = {
        "fan_eff": float(fan[2]),
        "fan_dp": float(fan[3]),
        "cool_cop": float(cool[4]),
        "gas_eff": float(heat[3]),
        "supply_t": float(sizing[2]),
        "supply_w": float(sizing[7]),
        "heat_supply_t": float(sizing[5]),
    }
    return spec, [u[0] for u in units.values()]


def vav_pump_power(flow: float, head: float, motor_eff: float) -> float:
    return head * flow * PUMP_SHAFT_PER_FLOW_HEAD / motor_eff


def size_fancoil_zone(spec: dict, design: dict) -> dict:
    rho = design["std_density"]
    flow = max(design["cool_flow"], design["heat_flow"])
    t_in, w_in = design["cool_t_in"], design["cool_w_in"]
    t_sup, w_sup = spec["supply_t"], min(w_in, spec["supply_w"])
    cool_cap = rho * flow * (enthalpy(t_in, w_in) - enthalpy(t_sup, w_sup))
    oa_part = min(design["oa_flow"] / max(design["heat_flow"], 1e-9), 1.0)
    heat_t_in = design["heat_zone_t"] + oa_part * (design["heat_out_t"] - design["heat_zone_t"])
    heat_cap = rho * design["heat_flow"] * cp_air(spec["supply_w"]) * (spec["heat_supply_t"] - heat_t_in)
    return {
        "flow": flow,
        "mass": flow * rho,
        "oa_mass": design["oa_flow"] * rho,
        "fan_power": flow * spec["fan_dp"] / spec["fan_eff"],
        "cool_cap": cool_cap,
        "cool_ua": calc_chw_coil_ua(t_in, w_in, t_sup, w_sup, cool_cap, spec["chiller"].chw_exit_temp_c, spec["chiller"].chw_delta_t_c),
        "heat_cap": heat_cap,
    }


def size_fancoil_plant(spec: dict, zones: list[dict]) -> dict:
    boiler, chiller = spec["boiler"], spec["chiller"]
    heat = sum(z["heat_cap"] for z in zones)
    cool = sum(z["cool_cap"] for z in zones)
    t_hw, t_chw, t_cnd = boiler.loop_exit_temp_c, chiller.chw_exit_temp_c, chiller.cond_exit_temp_c
    hw_flow = heat / (water_cp_j_kg_k(t_hw) * water_rho_kg_m3(t_hw) * boiler.loop_delta_t_c)
    chw_flow = cool / (water_cp_j_kg_k(t_chw) * WATER_RHO_REF * chiller.chw_delta_t_c)
    chiller_cap = cool * chiller.sizing_factor
    cond_flow = chiller_cap * (1.0 + 1.0 / chiller.nominal_cop) / (
        water_cp_j_kg_k(t_cnd) * WATER_RHO_REF * chiller.cond_delta_t_c
    )
    return {
        "boiler_cap": heat * boiler.sizing_factor,
        "hw_flow": hw_flow,
        "chw_flow": chw_flow,
        "cond_flow": cond_flow,
        "chiller_cap": chiller_cap,
        "hw_pump_power": vav_pump_power(hw_flow, boiler.pump_head_pa, boiler.pump_motor_eff),
        "chw_pump_power": vav_pump_power(chw_flow, chiller.chw_pump_head_pa, chiller.chw_pump_motor_eff),
        "cond_pump_power": vav_pump_power(cond_flow, chiller.cond_pump_head_pa, chiller.cond_pump_motor_eff),
    }


def fancoil_zone_step(
    spec: dict,
    z: dict,
    t_zone: float,
    w_zone: float,
    q_cool: float,
    q_heat: float,
    t_out: float,
    w_out: float,
    p: float,
) -> tuple[float, float]:
    mass = z["mass"]
    frac = min(z["oa_mass"] / mass, 1.0)
    w_mix = w_zone + frac * (w_out - w_zone)
    h_mix = enthalpy(t_zone, w_zone) + frac * (enthalpy(t_out, w_out) - enthalpy(t_zone, w_zone))
    cp = cp_air(w_mix)
    t_fan = t_from_hw(h_mix, w_mix) + z["fan_power"] / (mass * cp)
    off = mass * cp_air(min(w_mix, w_zone)) * (t_fan - t_zone)
    if off > q_cool:
        t_set = t_zone + q_cool / (mass * cp_air(min(w_mix, w_zone)))
        chiller = spec["chiller"]
        t_full = chiller.chw_exit_temp_c + 0.5
        _, _, total, _ = chw_cooling_coil_step(
            mass, t_fan, w_mix, max(t_set, t_full), chiller.chw_exit_temp_c,
            z["cool_cap"], z["cool_ua"], mass, p,
        )
        return min(total, z["cool_cap"]), 0.0
    if off < q_heat:
        t_set = t_zone + q_heat / (mass * cp_air(min(w_mix, w_zone)))
        return 0.0, min(max(mass * cp * (t_set - t_fan), 0.0), z["heat_cap"])
    return 0.0, 0.0


def simulate_fancoil(spec: dict, zones: list[dict], t_zone, w_zone, q_cool, q_heat, t_out, w_out, pressure, seconds) -> dict:
    plant = size_fancoil_plant(spec, zones)
    boiler, chiller = spec["boiler"], spec["chiller"]
    totals = {k: 0.0 for k in ("fan", "pump", "cooling", "gas", "coil_cool", "coil_heat")}
    fan = sum(z["fan_power"] for z in zones)
    n = len(zones)
    for i in range(len(t_out)):
        cool = heat = 0.0
        for j in range(n):
            c, h = fancoil_zone_step(
                spec, zones[j], float(t_zone[j][i]), float(w_zone[j][i]), float(q_cool[j][i]),
                float(q_heat[j][i]), float(t_out[i]), float(w_out[i]), float(pressure[i]),
            )
            cool += c
            heat += h
        dt = float(seconds[i])
        _, hw_pump, hw_heat = pump_constant_speed_step(heat > 1.0, plant["hw_flow"], plant["hw_pump_power"], boiler.pump_motor_eff)
        _, chw_pump, chw_heat = pump_constant_speed_step(cool > 1.0, plant["chw_flow"], plant["chw_pump_power"], chiller.chw_pump_motor_eff)
        _, cnd_pump, _ = pump_constant_speed_step(cool > 1.0, plant["cond_flow"], plant["cond_pump_power"], chiller.cond_pump_motor_eff)
        _, gas, _, _ = boiler_step(max(0.0, heat - hw_heat), boiler, plant["boiler_cap"], plant["hw_flow"], boiler.loop_exit_temp_c)
        elec = 0.0
        if cool > 1.0:
            _, elec, _, _ = chiller_eir_step(
                cool + chw_heat, chiller.chw_exit_temp_c, chiller.cond_exit_temp_c, chiller, plant["chiller_cap"]
            )
        for key, value in (
            ("fan", fan), ("pump", hw_pump + chw_pump + cnd_pump), ("cooling", elec),
            ("gas", gas), ("coil_cool", cool), ("coil_heat", heat),
        ):
            totals[key] += value * dt
    return {k: v / 3.6e6 for k, v in totals.items()}


def biquadratic_curve(f: list[str]) -> CurveBiquadratic:
    return CurveBiquadratic(*[float(v) for v in f[1:11]])


def read_fancoil(expanded_idf: str) -> tuple[dict, list[str]]:
    objects = read_objects(expanded_idf)
    units = by_name(objects, "ZoneHVAC:FourPipeFanCoil")
    fans = by_name(objects, "Fan:SystemModel")
    curves = {**by_name(objects, "Curve:BiQuadratic")}
    quadratic = by_name(objects, "Curve:Quadratic")
    unit = next(iter(units.values()))
    fan = fans[unit[13].lower()]
    plants = {o[2].lower(): o[1:] for o in objects if o[0].lower() == "sizing:plant"}
    pumps = [o[1:] for o in objects if o[0].lower() in ("pump:constantspeed", "pump:variablespeed")]

    def pump(inlet: str) -> list[str]:
        return next(q for q in pumps if inlet in q[0].lower())

    boiler = next(o[1:] for o in objects if o[0].lower() == "boiler:hotwater")
    chiller = next(o[1:] for o in objects if o[0].lower() == "chiller:electric:eir")
    sizing = next(o[1:] for o in objects if o[0].lower() == "sizing:zone")
    hw, chw, cnd = pump("hw supply pump"), pump("chw supply pump"), pump("cndw supply pump")
    spec = {
        "fan_dp": float(fan[7]),
        "fan_eff": float(fan[14]),
        "supply_t": float(sizing[2]),
        "supply_w": float(sizing[7]),
        "heat_supply_t": float(sizing[5]),
        "boiler": BoilerSpec(
            boiler_type="boiler", nominal_eff=float(boiler[3]), fuel_type=boiler[1], sizing_factor=1.0,
            min_plr=float(boiler[7]), max_plr=float(boiler[8]), upper_temp_c=float(boiler[12]), temp_mode=boiler[4],
            eff_curve=biquadratic_curve(curves[boiler[5].lower()]) if boiler[5].lower() in curves
            else CurveQuadratic(*[float(v) for v in quadratic[boiler[5].lower()][1:6]]),
            loop_exit_temp_c=float(plants["heating"][2]), loop_delta_t_c=float(plants["heating"][3]),
            pump_head_pa=float(hw[4]), pump_motor_eff=float(hw[6]),
        ),
        "chiller": ChillerSpec(
            nominal_cop=float(chiller[2]), sizing_factor=1.0, min_plr=float(chiller[10]), max_plr=float(chiller[11]),
            min_unload_ratio=float(chiller[13]), lower_temp_limit_c=float(chiller[21]),
            cap_ft=biquadratic_curve(curves[chiller[7].lower()]), eir_ft=biquadratic_curve(curves[chiller[8].lower()]),
            eir_fplr=CurveQuadratic(*[float(v) for v in quadratic[chiller[9].lower()][1:6]]),
            chw_exit_temp_c=float(plants["cooling"][2]), chw_delta_t_c=float(plants["cooling"][3]),
            chw_pump_head_pa=float(chw[4]), chw_pump_motor_eff=float(chw[6]),
            cond_exit_temp_c=float(plants["condenser"][2]), cond_delta_t_c=float(plants["condenser"][3]),
            cond_pump_head_pa=float(cnd[4]), cond_pump_motor_eff=float(cnd[6]), tower_sizing_factor=1.0,
        ),
    }
    return spec, [u[0] for u in units.values()]


def by_name(objects: list[list[str]], kind: str) -> dict[str, list[str]]:
    return {o[1].lower(): o[1:] for o in objects if o[0].lower() == kind.lower()}


def coefficients(f: list[str], count: int) -> list[float]:
    return [float(v) for v in f[1 : 1 + count]]


def _schedule_scalar(objects: list[list[str]], name: str) -> float:
    key = name.strip().lower()
    for obj in objects:
        kind = obj[0].lower()
        if len(obj) < 3 or obj[1].strip().lower() != key:
            continue
        if kind == "schedule:constant":
            return float(obj[3])
        if kind == "schedule:compact":
            for field in reversed(obj[3:]):
                try:
                    return float(field)
                except ValueError:
                    continue
    return float(name.split()[-1])


def read_wshp(expanded_idf: str, elevation: float = 0.0) -> tuple[dict, list[str]]:
    objects = read_objects(expanded_idf)
    units = by_name(objects, "ZoneHVAC:WaterToAirHeatPump")
    fans = by_name(objects, "Fan:OnOff")
    cool = by_name(objects, "Coil:Cooling:WaterToAirHeatPump:EquationFit")
    heat = by_name(objects, "Coil:Heating:WaterToAirHeatPump:EquationFit")
    quad = by_name(objects, "Curve:QuadLinear")
    quint = by_name(objects, "Curve:QuintLinear")
    cubic2 = by_name(objects, "Curve:Quadratic")
    unit = next(iter(units.values()))
    fan = fans[unit[13].lower()]
    hc = heat[unit[15].lower()]
    cc = cool[unit[17].lower()]
    plant = next(o[1:] for o in objects if o[0].lower() == "sizing:plant" and o[2].lower() == "condenser")
    pump = next(o[1:] for o in objects if o[0].lower() == "pump:constantspeed")
    boiler = next(o[1:] for o in objects if o[0].lower() == "boiler:hotwater")
    setpoint = next(o[1:] for o in objects if o[0].lower() == "setpointmanager:scheduled:dualsetpoint")
    sizing = next(o[1:] for o in objects if o[0].lower() == "sizing:zone")
    high = _schedule_scalar(objects, setpoint[2])
    low = _schedule_scalar(objects, setpoint[3])
    spec = {
        "fan_eff": float(fan[2]),
        "fan_dp": float(fan[3]),
        "max_cycles": float(unit[18]),
        "tau": float(unit[19]),
        "on_fraction": float(unit[20]),
        "backup_max_t_out": float(unit[25]),
        "cool_cop": float(cc[9]),
        "heat_cop": float(hc[8]),
        "heat_cap_ratio": float(hc[11]),
        "cool_cap": coefficients(quad[cc[13].lower()], 5),
        "cool_sens": coefficients(quint[cc[14].lower()], 6),
        "cool_pow": coefficients(quad[cc[15].lower()], 5),
        "heat_cap": coefficients(quad[hc[12].lower()], 5),
        "heat_pow": coefficients(quad[hc[13].lower()], 5),
        "loop_exit_t": float(plant[2]),
        "loop_delta_t": float(plant[3]),
        "loop_max_t": high,
        "loop_min_t": low,
        "loop_start_t": low,
        "pump_head": float(pump[4]),
        "pump_motor_eff": float(pump[6]),
        "boiler_eff": float(boiler[3]),
        "boiler_curve": coefficients(cubic2[boiler[5].lower()], 3),
        "boiler_sizing_t": float(plant[2]),
        "supply_t": float(sizing[2]),
        "supply_w": float(sizing[7]),
        "heat_supply_t": float(sizing[5]),
        "std_baro": std_pressure(elevation),
    }
    return spec, [u[0] for u in units.values()]


KIND_CODES = {"wshp": 6, "fancoil": 7, "ptac": 8}
VALIDATED_KINDS = ("wshp", "fancoil", "ptac")
ZONE_TEMPLATE_KINDS = {
    "HVACTEMPLATE:ZONE:WATERTOAIRHEATPUMP": "wshp",
    "HVACTEMPLATE:ZONE:FANCOIL": "fancoil",
    "HVACTEMPLATE:ZONE:PTAC": "ptac",
}
PLANT_TYPES = {
    "wshp": ("HVACTEMPLATE:PLANT:MIXEDWATERLOOP", "HVACTEMPLATE:PLANT:BOILER", "HVACTEMPLATE:PLANT:TOWER"),
    "fancoil": (
        "HVACTEMPLATE:PLANT:HOTWATERLOOP",
        "HVACTEMPLATE:PLANT:BOILER",
        "HVACTEMPLATE:PLANT:CHILLEDWATERLOOP",
        "HVACTEMPLATE:PLANT:CHILLER",
        "HVACTEMPLATE:PLANT:TOWER",
    ),
    "ptac": (),
}
WSHP_EXPANDED = {
    "cool_cap": [-9.32564313298629, 11.088084240584, -1.75195196204063, 0.760820340847872, 0.0],
    "cool_sens": [-5.26562830117273, 17.3118017582604, -11.4496890368762, -0.944804890543481, 0.739606605780884, 0.0],
    "cool_pow": [-3.25323327026219, -0.990977022339372, 4.03828937789764, 0.952179101682919, 0.0],
    "heat_cap": [-1.30782327125798, -2.37467612404102, 4.00919247797279, 0.615580752610271, 0.0],
    "heat_pow": [-2.17352461285805, 0.830808361346509, 1.5682782658283, 0.689709515714146, 0.0],
    "boiler_curve": [0.97, 0.0633, -0.0333],
    "backup_max_t_out": 20.0,
    "heat_cap_ratio": 1.0,
    "std_baro": 101325.0,
}
SUPPLY_W = 0.008


def _num(f: list[str], i: int, default: float) -> float:
    return float(f[i]) if i < len(f) and f[i].strip() and f[i].strip().lower() != "autosize" else default


def unit_supported(kind: str, zone: list[str]) -> bool:
    def word(i: int, default: str) -> str:
        return (zone[i].strip() if i < len(zone) and zone[i].strip() else default).lower()

    if kind == "wshp":
        return (
            word(13, "DrawThrough") == "drawthrough"
            and word(17, "Coil:Cooling:WaterToAirHeatPump:EquationFit").endswith("equationfit")
            and word(31, "Electric") == "electric"
        )
    if kind == "fancoil":
        return word(14, "ChilledWater") == "chilledwater" and word(17, "HotWater") == "hotwater"
    return (
        word(13, "DrawThrough") == "drawthrough"
        and word(17, "SingleSpeedDX") == "singlespeeddx"
        and word(22, "Electric") == "gas"
    )


def unit_spec(kind: str, zone: list[str], plant: dict[str, list[str]]) -> dict:
    """Equipment of one unit type from the HVACTemplate zone and plant fields."""
    if kind == "ptac":
        return {
            "fan_eff": _num(zone, 14, 0.7),
            "fan_dp": _num(zone, 15, 75.0),
            "cool_cop": _num(zone, 21, 3.0),
            "gas_eff": _num(zone, 25, 0.8),
        }
    if kind == "fancoil":
        boiler, chiller = parse_plant(
            plant["HVACTEMPLATE:PLANT:BOILER"],
            plant["HVACTEMPLATE:PLANT:HOTWATERLOOP"],
            plant["HVACTEMPLATE:PLANT:CHILLER"],
            plant["HVACTEMPLATE:PLANT:CHILLEDWATERLOOP"],
            plant["HVACTEMPLATE:PLANT:TOWER"],
        )
        return {"fan_eff": _num(zone, 10, 0.7), "fan_dp": _num(zone, 11, 75.0), "boiler": boiler, "chiller": chiller}
    loop, boiler = plant["HVACTEMPLATE:PLANT:MIXEDWATERLOOP"], plant["HVACTEMPLATE:PLANT:BOILER"]
    spec = dict(WSHP_EXPANDED)
    spec.update(
        fan_eff=_num(zone, 14, 0.7),
        fan_dp=_num(zone, 15, 75.0),
        cool_cop=_num(zone, 20, 3.5),
        heat_cop=_num(zone, 23, 4.2),
        max_cycles=_num(zone, 26, 2.5),
        tau=_num(zone, 27, 60.0),
        on_fraction=_num(zone, 28, 0.01),
        loop_exit_t=_num(loop, 6, 33.0),
        loop_max_t=_num(loop, 6, 33.0),
        loop_min_t=_num(loop, 8, 20.0),
        loop_start_t=_num(loop, 8, 20.0),
        loop_delta_t=_num(loop, 15, 5.6),
        pump_head=_num(loop, 10, 179352.0),
        pump_motor_eff=0.9,
        boiler_eff=_num(boiler, 3, 0.8),
        boiler_sizing_t=_num(loop, 6, 33.0),
    )
    return spec


def _plant_params(spec: dict, plant: dict) -> list[float]:
    from openubem.gpusim.us_vav import VAV_PARAM_COUNT, _curve_values

    p = [0.0] * VAV_PARAM_COUNT
    b, c = spec["boiler"], spec["chiller"]

    def put(start: int, *values: float) -> None:
        p[start : start + len(values)] = [float(v) for v in values]

    put(
        20, 1.0, plant["boiler_cap"], plant["hw_flow"], plant["hw_pump_power"], b.pump_motor_eff,
        b.nominal_eff, isinstance(b.eff_curve, CurveBiquadratic), b.temp_mode == "EnteringBoiler",
        b.loop_exit_temp_c, b.upper_temp_c, b.max_plr, *_curve_values(b.eff_curve),
    )
    put(
        41, plant["chiller_cap"], c.nominal_cop, c.max_plr, c.min_plr, c.min_unload_ratio,
        c.lower_temp_limit_c, c.chw_exit_temp_c, plant["chw_pump_power"], c.chw_pump_motor_eff,
        plant["cond_flow"], plant["cond_pump_power"], c.cond_exit_temp_c,
        *_curve_values(c.cap_ft), *_curve_values(c.eir_ft), *_curve_values(c.eir_fplr),
    )
    return p


def size_units(kind: str, spec: dict, records: list[dict], elevation: float) -> tuple[list[dict], list[float]]:
    """Zone parameter values and building parameters from the engine's sizing pass.

    Each record holds the heating and cooling peak rows [load W, zone C, zone w, outdoor C,
    outdoor w], the sizing factors, the design outdoor air flow and the supply temperatures.
    """
    p_std, rho = std_pressure(elevation), std_density(elevation)
    designs = []
    for r in records:
        heat, cool = r["heat"], r["cool"]
        if r["supply_max"] is not None:
            flow_c = flow_h = r["supply_max"]
        else:
            flow_c = (
                r["cool_flow"] * r["sf_cool"]
                if r.get("cool_flow", 0.0) > 0.0
                else design_flow(cool[0] * r["sf_cool"], cool[1], r["t_cool"], rho)
            )
            flow_h = (
                r["heat_flow"] * r["sf_heat"]
                if r.get("heat_flow", 0.0) > 0.0
                else design_flow(heat[0] * r["sf_heat"], heat[1], r["t_heat"], rho)
            )
        if not max(flow_c, flow_h) > 0.0:
            raise ValueError("Zone unit: design loads are zero, cannot size it")
        oa = r["v_oa"]
        frac = min(oa / flow_c, 1.0) if flow_c > 0.0 else 0.0
        t_in = cool[1] + frac * (cool[3] - cool[1])
        w_in = cool[2] + frac * (cool[4] - cool[2])
        if kind == "fancoil":
            flow = max(flow_c, flow_h)
            t_in += flow * spec["fan_dp"] / spec["fan_eff"] / (flow * rho * cp_air(w_in))
        designs.append(
            {
                "std_pressure": p_std, "std_density": rho, "cool_flow": flow_c, "heat_flow": flow_h,
                "cool_t_in": t_in, "cool_w_in": w_in, "cool_out_t": cool[3], "heat_zone_t": heat[1],
                "heat_out_t": heat[3], "oa_flow": oa, "supply_t": r["t_cool"], "supply_w": SUPPLY_W,
                "heat_supply_t": r["t_heat"], "loop_exit_t": spec.get("loop_exit_t"),
                "loop_delta_t": spec.get("loop_delta_t"),
            }
        )
    full = [dict(spec, supply_t=d["supply_t"], supply_w=SUPPLY_W, heat_supply_t=d["heat_supply_t"]) for d in designs]
    if kind == "wshp":
        sized = [size_wshp_zone(s, d) for s, d in zip(full, designs)]
        loop = size_wshp_loop(spec, sized)
        lead = [
            loop["flow"], loop["pump_power"], spec["pump_motor_eff"], loop["boiler_cap"],
            spec["loop_min_t"], spec["loop_max_t"], spec["boiler_eff"], *spec["boiler_curve"],
            p_std, spec["max_cycles"], spec["tau"], spec["on_fraction"],
            spec["backup_max_t_out"], spec["loop_start_t"], *spec["cool_cap"], *spec["cool_sens"],
            *spec["cool_pow"], *spec["heat_cap"], *spec["heat_pow"],
        ]
        rows = [
            {
                2: z["flow"], 9: z["mass"], 10: z["fan_power"], 11: z["oa_mass"], 12: z["cool_cap"],
                13: z["cool_sens"], 14: z["cool_power"], 15: z["heat_cap"], 16: z["heat_power"],
                17: z["backup_cap"],
            }
            for z in sized
        ]
        return rows, lead
    if kind == "fancoil":
        sized = [size_fancoil_zone(s, d) for s, d in zip(full, designs)]
        rows = [
            {
                2: z["flow"], 9: z["mass"], 10: z["fan_power"], 11: z["oa_mass"], 12: z["cool_cap"],
                15: z["heat_cap"], 18: z["cool_ua"],
            }
            for z in sized
        ]
        return rows, _plant_params(spec, size_fancoil_plant(spec, sized))
    sized = [size_ptac_zone(s, d) for s, d in zip(full, designs)]
    rows = [
        {
            2: z["flow"], 9: z["mass"], 10: z["fan_power"], 11: z["oa_fraction"], 12: z["cool_cap"],
            13: z["a0"], 14: spec["cool_cop"], 15: z["heat_cap"],
        }
        for z in sized
    ]
    return rows, [spec["gas_eff"]]
