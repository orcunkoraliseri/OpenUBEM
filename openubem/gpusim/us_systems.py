import math
import re

CP_DA = 1.00484e3
CP_V = 1.85895e3
HFG = 2.50094e6
RD = 287.042

RATED_PRESSURE = 101325.0
RATED_T_IN = 26.667
RATED_WB_IN = 19.444
RATED_T_OUT = 35.0
T_SUPPLY_COOL = 12.8
W_SUPPLY = 0.008
T_SUPPLY_HEAT = 50.0
FLOW_CAP_MIN = 0.00004027
FLOW_CAP_MAX = 0.00006041
DEFROST_CAPACITY_DIVISOR = 1.01667
DEFROST_LOAD_COEFF = 0.01
DEFROST_REF_TEMP = 7.222

CURVES = {
    "cool_cap_ft": (0.942587793, 0.009543347, 0.00068377, -0.011042676, 0.000005249, -0.00000972),
    "cool_cap_ff": (0.8, 0.2, 0.0),
    "cool_eir_ft": (0.342414409, 0.034885008, -0.0006237, 0.004977216, 0.000437951, -0.000728028),
    "cool_eir_ff": (1.1552, -0.1808, 0.0256),
    "cool_plf": (0.85, 0.15, 0.0),
    "heat_cap_ft": (0.758746, 0.027626, 0.000148716, 0.0000034992),
    "heat_cap_ff": (0.84, 0.16, 0.0, 0.0),
    "heat_eir_ft": (1.19248, -0.0300438, 0.00103745, -0.000023328),
    "heat_eir_ff": (1.3824, -0.4336, 0.0512),
    "heat_plf": (0.75, 0.25, 0.0),
    "gas_plf": (0.8, 0.2, 0.0),
}
COOL_FT_LIMITS = (12.77778, 23.88889, 18.0, 46.11111)
OUTPUTS = (
    "fan",
    "cooling",
    "heating_elec",
    "defrost",
    "gas",
    "coil_total",
    "coil_sensible",
    "heat_delivered",
    "runtime",
)


def clip(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def quad(c: tuple[float, ...], x: float) -> float:
    return c[0] + x * (c[1] + x * c[2])


def cubic(c: tuple[float, ...], x: float) -> float:
    return c[0] + x * (c[1] + x * (c[2] + x * c[3]))


def biquad(c: tuple[float, ...], x: float, y: float) -> float:
    return c[0] + c[1] * x + c[2] * x * x + c[3] * y + c[4] * y * y + c[5] * x * y


def psat(t: float) -> float:
    k = t + 273.15
    if t < 0.0:
        v = (
            -5.6745359e3 / k
            + 6.3925247
            - 9.677843e-3 * k
            + 6.2215701e-7 * k * k
            + 2.0747825e-9 * k ** 3
            - 9.484024e-13 * k ** 4
            + 4.1635019 * math.log(k)
        )
    else:
        v = (
            -5.8002206e3 / k
            + 1.3914993
            - 4.8640239e-2 * k
            + 4.1764768e-5 * k * k
            - 1.4452093e-8 * k ** 3
            + 6.5459673 * math.log(k)
        )
    return math.exp(v)


def wsat(t: float, p: float) -> float:
    ps = min(psat(t), 0.9 * p)
    return 0.621945 * ps / (p - ps)


def w_from_rh(t: float, rh: float, p: float) -> float:
    pv = rh * psat(t)
    return 0.621945 * pv / (p - pv)


def w_from_wb(t: float, wb: float, p: float) -> float:
    ws = wsat(wb, p)
    return ((2501.0 - 2.326 * wb) * ws - 1.006 * (t - wb)) / (
        2501.0 + 1.86 * t - 4.186 * wb
    )


def enthalpy(t: float, w: float) -> float:
    return CP_DA * t + w * (HFG + CP_V * t)


def t_from_hw(h: float, w: float) -> float:
    return (h - HFG * w) / (CP_DA + CP_V * w)


def w_from_th(t: float, h: float) -> float:
    return (h - CP_DA * t) / (HFG + CP_V * t)


def cp_air(w: float) -> float:
    return CP_DA + CP_V * w


def rho_air(p: float, t: float, w: float) -> float:
    return p / (RD * (t + 273.15) * (1.0 + 1.607858 * w))


def std_pressure(elevation: float) -> float:
    return 101325.0 * (1.0 - 2.25577e-5 * elevation) ** 5.2559


def std_density(elevation: float) -> float:
    return rho_air(std_pressure(elevation), 20.0, 0.0)


def wet_bulb(t: float, w: float, p: float) -> float:
    lo, hi = -50.0, t
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        ws = wsat(mid, p)
        wm = ((2501.0 - 2.326 * mid) * ws - 1.006 * (t - mid)) / (
            2501.0 + 1.86 * t - 4.186 * mid
        )
        if wm > w:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def t_sat_from_h(h: float, p: float) -> float:
    lo, hi = -60.0, 80.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if enthalpy(mid, wsat(mid, p)) > h:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def adp_temperature(
    t_in: float, w_in: float, t_out: float, w_out: float, p: float
) -> float | None:
    slope = (w_in - w_out) / (t_in - t_out)

    def gap(t: float) -> float:
        return w_in - slope * (t_in - t) - wsat(t, p)

    hi = t_out
    if gap(hi) > 0.0:
        return None
    t = hi
    while t > t_out - 40.0:
        t -= 0.5
        if gap(t) > 0.0:
            lo, up = t, t + 0.5
            for _ in range(40):
                mid = 0.5 * (lo + up)
                if gap(mid) > 0.0:
                    lo = mid
                else:
                    up = mid
            return 0.5 * (lo + up)
    return None


def rated_state(
    capacity: float, shr: float, flow: float, p: float
) -> tuple[float, float, float, float, float, float]:
    w_in = w_from_wb(RATED_T_IN, RATED_WB_IN, p)
    mass = flow * rho_air(p, RATED_T_IN, w_in)
    h_in = enthalpy(RATED_T_IN, w_in)
    h_out = h_in - capacity / mass
    h_tin_wout = h_in - (1.0 - shr) * (h_in - h_out)
    w_out = w_from_th(RATED_T_IN, h_tin_wout)
    t_out = t_from_hw(h_out, w_out)
    return w_in, mass, h_in, h_out, t_out, w_out


def bypass_factor(
    capacity: float, shr: float, flow: float, p: float = RATED_PRESSURE
) -> float | None:
    w_in, mass, h_in, h_out, t_out, w_out = rated_state(capacity, shr, flow, p)
    if w_out <= 0.0 or w_out > wsat(t_out, p):
        return None
    t_adp = adp_temperature(RATED_T_IN, w_in, t_out, w_out, p)
    if t_adp is None:
        return None
    h_adp = enthalpy(t_adp, wsat(t_adp, p))
    bf = (h_out - h_adp) / (h_in - h_adp)
    if not 0.0 < bf < 1.0:
        return None
    return -math.log(bf) * mass


def rated_shr(flow: float, capacity: float, p: float = RATED_PRESSURE) -> float:
    ratio = clip(flow / capacity, FLOW_CAP_MIN, FLOW_CAP_MAX)
    shr = 0.431 + 6086.0 * ratio
    while shr < 0.8 and bypass_factor(capacity, shr + 0.001, flow, p) is not None:
        shr += 0.001
    while bypass_factor(capacity, shr, flow, p) is None and shr < 0.999:
        shr += 0.001
    return shr


def cool_cap_ft(wb: float, t_out: float) -> float:
    return biquad(
        CURVES["cool_cap_ft"],
        clip(wb, COOL_FT_LIMITS[0], COOL_FT_LIMITS[1]),
        clip(t_out, COOL_FT_LIMITS[2], COOL_FT_LIMITS[3]),
    )


def cooling_coil(
    rated_cap: float,
    rated_flow: float,
    a0: float,
    cop: float,
    t_in: float,
    w_in: float,
    mass: float,
    t_out: float,
    p: float,
) -> tuple[float, float, float]:
    ff = clip(mass / rho_air(p, t_in, w_in) / rated_flow, 0.5, 1.5)
    bf = math.exp(-a0 / mass)
    w = w_in
    wb = t_in
    total = 0.0
    shr = 1.0
    for _ in range(2):
        wb = wet_bulb(t_in, w, p)
        total = rated_cap * cool_cap_ft(wb, t_out) * quad(CURVES["cool_cap_ff"], ff)
        h_in = enthalpy(t_in, w)
        h_adp = h_in - total / mass / (1.0 - bf)
        w_adp = wsat(t_sat_from_h(h_adp, p), p)
        if w >= w_adp:
            shr = clip((enthalpy(t_in, w_adp) - h_adp) / (h_in - h_adp), 0.0, 1.0)
            break
        w = w_adp
        shr = 1.0
    eir = (
        biquad(
            CURVES["cool_eir_ft"],
            clip(wb, COOL_FT_LIMITS[0], COOL_FT_LIMITS[1]),
            clip(t_out, COOL_FT_LIMITS[2], COOL_FT_LIMITS[3]),
        )
        * quad(CURVES["cool_eir_ff"], ff)
        / cop
    )
    return total, total * shr, total * eir


def heating_coil(
    rated_cap: float,
    rated_flow: float,
    cop: float,
    defrost_fraction: float,
    t_in: float,
    w_in: float,
    mass: float,
    t_out: float,
    w_out: float,
    p: float,
) -> tuple[float, float, float, float, bool]:
    ff = mass / rho_air(p, t_in, w_in) / rated_flow
    tx = clip(t_out, -20.0, 20.0)
    total = (
        rated_cap
        * cubic(CURVES["heat_cap_ft"], tx)
        * cubic(CURVES["heat_cap_ff"], clip(ff, 0.5, 1.5))
    )
    eir = (
        cubic(CURVES["heat_eir_ft"], tx)
        * quad(CURVES["heat_eir_ff"], clip(ff, 0.0, 1.0))
        / cop
    )
    cap_mult = 1.0
    pow_mult = 1.0
    q_defrost = 0.0
    defrosting = t_out < 5.0
    if defrosting:
        dw = max(1.0e-6, w_out - wsat(0.82 * t_out - 8.589, p))
        cap_mult = clip(0.909 - 107.33 * dw, 0.0, 1.0)
        pow_mult = clip(0.90 - 36.45 * dw, 0.0, 1.0)
        q_defrost = (
            DEFROST_LOAD_COEFF
            * defrost_fraction
            * (DEFROST_REF_TEMP - t_out)
            * (rated_cap / DEFROST_CAPACITY_DIVISOR)
        )
    return total * cap_mult, total * eir, pow_mult, q_defrost, defrosting


def solve_plr(
    load: float,
    coil: float,
    oa: float,
    fan: float,
    plf: tuple[float, ...],
) -> tuple[float, bool]:
    plr = 1.0
    for _ in range(8):
        denom = coil + oa + fan / quad(plf, plr)
        if denom <= 0.0:
            return 1.0, False
        plr = min(load / denom, 1.0)
    return plr, coil + oa + fan / quad(plf, plr) >= load


def cooling_step(
    s: dict, x: tuple[float, float, float, float, float, float], mass_prev: float
) -> tuple[float, float, float, float]:
    mass = s["mass"]
    fan_power = s["fan_power"]
    t_z, w_z, load, t_o, w_o, p = x
    cp = cp_air(w_z)
    rise = fan_power / (mass * cp)
    frac = s["oa_fraction"]
    if s["economizer"] and t_o < t_z:
        t_sp = s["t_sp_min"]
        if mass_prev > 1.0e-3:
            t_sp = clip(t_z - load / (mass_prev * cp), s["t_sp_min"], 45.0)
        frac = clip((t_sp - rise - t_z) / (t_o - t_z), s["oa_fraction"], 1.0)
    t_m = t_z + frac * (t_o - t_z)
    w_m = w_z + frac * (w_o - w_z)
    oa = mass * cp * (t_z - t_m)
    air = oa - fan_power
    if air >= load * (1.0 - 1.0e-6):
        frt = min(load / max(air, 1.0e-9), 1.0)
        return frt, 0.0, 0.0, 0.0
    total, sens, power = cooling_coil(
        s["cool_cap"],
        s["flow"],
        s["a0"],
        s["cool_cop"],
        t_m + rise,
        w_m,
        mass,
        t_o,
        p,
    )
    plr, _ = solve_plr(load, sens, oa, -fan_power, CURVES["cool_plf"])
    frt = min(plr / quad(CURVES["cool_plf"], plr), 1.0)
    return frt, power * frt, total * plr, sens * plr


def heating_step(
    s: dict, x: tuple[float, float, float, float, float, float]
) -> tuple[float, float, float, float, float]:
    mass = s["mass"]
    fan_power = s["fan_power"]
    t_z, w_z, load, t_o, w_o, p = x
    frac = s["oa_fraction"]
    t_m = t_z + frac * (t_o - t_z)
    w_m = w_z + frac * (w_o - w_z)
    cp = cp_air(w_m)
    rise = fan_power / (mass * cp)
    oa = mass * cp * (t_m - t_z)
    net = oa + fan_power
    elec = 0.0
    defrost = 0.0
    gas = 0.0
    if not s["heat_pump"]:
        cap = s["gas_cap"]
        plr, _ = solve_plr(load, cap, oa, fan_power, CURVES["gas_plf"])
        frt = min(plr / quad(CURVES["gas_plf"], plr), 1.0)
        gas = cap * frt / s["gas_eff"]
        return frt, elec, defrost, gas, cap * plr
    cap_delivered = 0.0
    if t_o > s["hp_min_t"]:
        cap, power, pow_mult, q_defrost, defrosting = heating_coil(
            s["heat_cap"],
            s["flow"],
            s["heat_cop"],
            s["defrost_fraction"],
            t_m + rise,
            w_m,
            mass,
            t_o,
            w_o,
            p,
        )
        plr, met = solve_plr(load, cap, oa, fan_power, CURVES["heat_plf"])
        if not met:
            plr = 1.0
        plr_eff = min(1.0, plr + (q_defrost / cap if cap > 0.0 else 0.0))
        frt = min(plr_eff / quad(CURVES["heat_plf"], plr_eff), 1.0)
        elec = power * frt * pow_mult
        if defrosting:
            defrost = (
                s["heat_cap"] / DEFROST_CAPACITY_DIVISOR * s["defrost_fraction"] * frt
            )
        if met and plr + (q_defrost / cap if cap > 0.0 else 0.0) <= 1.0:
            return frt, elec, defrost, gas, cap * plr
        cap_delivered = cap
    backup = 0.0
    if t_o < s["backup_max_t"]:
        limit = mass * cp * (T_SUPPLY_HEAT - (t_m + rise)) - cap_delivered
        backup = clip(
            load - net - cap_delivered, 0.0, max(min(s["backup_cap"], limit), 0.0)
        )
    if backup > 0.0:
        gas = backup / (
            s["backup_eff"] * quad(CURVES["gas_plf"], backup / s["backup_cap"])
        )
    return 1.0, elec, defrost, gas, cap_delivered + backup


def run_step(
    s: dict,
    t_z: float,
    w_z: float,
    q_cool: float,
    q_heat: float,
    t_o: float,
    w_o: float,
    p: float,
    state: float,
) -> tuple[tuple[float, ...], float]:
    fan_c = 0.0
    fan_h = 0.0
    cool = 0.0
    cool_total = 0.0
    cool_sens = 0.0
    elec = 0.0
    defrost = 0.0
    gas = 0.0
    heat = 0.0
    if q_cool > 0.0 and s["cool_cap"] > 0.0:
        fan_c, cool, cool_total, cool_sens = cooling_step(
            s, (t_z, w_z, q_cool, t_o, w_o, p), state
        )
    if q_heat > 0.0:
        fan_h, elec, defrost, gas, heat = heating_step(
            s, (t_z, w_z, q_heat, t_o, w_o, p)
        )
    frt = min(fan_c + fan_h, 1.0)
    return (
        s["fan_power"] * frt,
        cool,
        elec,
        defrost,
        gas,
        cool_total,
        cool_sens,
        heat,
        frt,
    ), frt * s["mass"]


def run_hour(
    s: dict,
    t_z: float,
    w_z: float,
    q_cool: float,
    q_heat: float,
    t_o: float,
    w_o: float,
    p: float,
    state: float,
) -> tuple[tuple[float, ...], float]:
    return run_step(s, t_z, w_z, q_cool, q_heat, t_o, w_o, p, state)


def simulate(
    system: dict,
    t_zone,
    w_zone,
    q_cool,
    q_heat,
    t_out,
    w_out,
    pressure,
) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {k: [] for k in OUTPUTS}
    state = 0.0
    for args in zip(t_zone, w_zone, q_cool, q_heat, t_out, w_out, pressure):
        row, state = run_step(system, *[float(a) for a in args], state)
        for k, v in zip(OUTPUTS, row):
            out[k].append(v)
    return out


def design_flow(load: float, t_zone: float, t_supply: float, rho: float) -> float:
    return load / (cp_air(W_SUPPLY) * abs(t_supply - t_zone) * rho)


def heating_design_capacity(
    flow: float,
    oa_flow: float,
    t_zone: float,
    w_zone: float,
    t_out: float,
    w_out: float,
    rho: float,
) -> float:
    if flow <= 0.0:
        return 0.0
    frac = min(oa_flow / flow, 1.0)
    t_m = t_zone + frac * (t_out - t_zone)
    w_m = w_zone + frac * (w_out - w_zone)
    return rho * flow * cp_air(w_m) * (T_SUPPLY_HEAT - t_m)


def size(spec: dict, design: dict, elevation: float) -> dict:
    p = std_pressure(elevation)
    rho = std_density(elevation)
    d = design
    flow_c = d.get("cool_flow") or design_flow(
        d["cool_load"], d.get("cool_t_zone_avg", d["cool_t_zone"]), T_SUPPLY_COOL, rho
    )
    flow_h = d.get("heat_flow") or design_flow(
        d["heat_load"], d.get("heat_t_zone_avg", d["heat_t_zone"]), T_SUPPLY_HEAT, rho
    )
    flow_h = max(flow_h, d["oa_flow"])
    flow = max(flow_c, flow_h)
    mass = rho * flow
    fan_power = flow * spec["fan_dp"] / spec["fan_eff"]
    out = {
        "flow": flow,
        "cool_flow": flow_c,
        "mass": mass,
        "fan_power": fan_power,
        "oa_fraction": min(d["oa_flow"] / flow, 1.0),
        "cool_cap": 0.0,
        "shr": 0.0,
        "a0": 0.0,
    }
    if spec["cooling"] and (d.get("cool_flow") or d["cool_load"] > 0.0):
        frac = out["oa_fraction"]
        t_m = d["cool_t_zone"] + frac * (d["cool_t_out"] - d["cool_t_zone"])
        w_m = d["cool_w_zone"] + frac * (d["cool_w_out"] - d["cool_w_zone"])
        rise = fan_power / (mass * cp_air(w_m))
        t_in = t_m + rise
        load = mass * (enthalpy(t_in, w_m) - enthalpy(T_SUPPLY_COOL, W_SUPPLY))
        cap = load / cool_cap_ft(wet_bulb(t_in, w_m, p), d["cool_t_out"])
        out["cool_cap"] = clip(cap, flow / FLOW_CAP_MAX, flow / FLOW_CAP_MIN)
        out["shr"] = rated_shr(flow, out["cool_cap"], RATED_PRESSURE)
        a0 = bypass_factor(out["cool_cap"], out["shr"], flow, RATED_PRESSURE)
        out["a0"] = 0.0 if a0 is None else a0
    backup = heating_design_capacity(
        flow_h,
        d["oa_flow"],
        d.get("heat_t_zone_avg", d["heat_t_zone"]),
        d["heat_w_zone"],
        d["heat_t_out"],
        d["heat_w_out"],
        rho,
    )
    out["heat_cap"] = out["cool_cap"] if spec["heat_pump"] else 0.0
    out["backup_cap"] = backup if spec["heat_pump"] else 0.0
    out["gas_cap"] = 0.0 if spec["heat_pump"] else backup
    for k in (
        "heat_pump",
        "economizer",
        "cool_cop",
        "heat_cop",
        "hp_min_t",
        "backup_max_t",
        "backup_eff",
        "gas_eff",
        "defrost_fraction",
        "t_sp_min",
    ):
        out[k] = spec[k]
    return out


def read_objects(path: str) -> list[list[str]]:
    with open(path, errors="replace") as fh:
        text = re.sub(r"!.*", "", fh.read())
    return [[f.strip() for f in o.split(",")] for o in text.split(";") if o.strip()]


def parse_system(obj: list[str]) -> dict:
    kind = obj[0].lower()
    f = obj[1:]

    def num(i: int, default: float = 0.0) -> float:
        try:
            return float(f[i])
        except (ValueError, IndexError):
            return default

    base = {
        "name": f[0],
        "zone": f[2],
        "heat_cop": 0.0,
        "hp_min_t": 0.0,
        "backup_max_t": 0.0,
        "backup_eff": 0.0,
        "gas_eff": 0.0,
        "defrost_fraction": 0.0,
    }
    if kind == "hvactemplate:system:unitary":
        base.update(
            heat_pump=False,
            fan_eff=num(5),
            fan_dp=num(6),
            cooling=f[9].lower() != "none",
            cool_cop=num(14),
            gas_eff=num(19),
        )
        base["economizer"] = base["cooling"] and f[24].lower() == "differentialdrybulb"
        base["t_sp_min"] = num(11, T_SUPPLY_COOL)
        if f[15].lower() != "gas":
            raise ValueError("unsupported heating coil type: " + f[15])
        return base
    if kind == "hvactemplate:system:unitaryheatpump:airtoair":
        base.update(
            heat_pump=True,
            fan_eff=num(8),
            fan_dp=num(9),
            cooling=True,
            cool_cop=num(17),
            heat_cop=num(22),
            hp_min_t=num(23),
            defrost_fraction=num(27),
            backup_max_t=num(31),
            backup_eff=num(32),
            t_sp_min=13.0,
        )
        base["economizer"] = f[37].lower() == "differentialdrybulb"
        if (
            f[25].lower() != "reversecycle"
            or f[26].lower() != "timed"
            or f[28].lower() != "gas"
        ):
            raise ValueError("unsupported heat pump options")
        return base
    raise ValueError("unsupported system: " + obj[0])


def read_systems(path: str) -> list[dict]:
    types = (
        "hvactemplate:system:unitary",
        "hvactemplate:system:unitaryheatpump:airtoair",
    )
    return [parse_system(o) for o in read_objects(path) if o[0].lower() in types]


def read_elevation(path: str) -> float:
    for o in read_objects(path):
        if o[0].lower() == "site:location":
            return float(o[5])
    raise ValueError("no Site:Location")
