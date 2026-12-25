from dataclasses import dataclass
import math
import re
from typing import Sequence

KELVIN_CONV = 273.15
TRIPLE_POINT_WATER_K = 273.16
STD_PRESSURE_PA = 101325.0
R_DRY_AIR = 287.0
WATER_RHO_REF = 999.972
WATER_CP_REF = 4186.0
PUMP_SHAFT_PER_FLOW_HEAD = 1.282051
DX_FLOW_CAP_MIN = 0.00004027
DX_FLOW_CAP_MAX = 0.00006041
DX_RATED_TDB_C = 26.67
DX_RATED_TWB_C = 19.44
DX_RATED_TCOND_C = 35.0
DX_LOW_SPEED_RATIO = 1.0 / 3.0
DX_LOW_SPEED_COP_MULT = 1.5
DX_DEFAULT_MAX_RATED_SHR = 0.80
TOWER_RHO_STD = 999.972
TOWER_FAN_POWER_PER_W = 0.0105
SMALL_FLOW_KG_S = 1.0e-7
SMALL_TEMP_DIFF_K = 1.0e-4


@dataclass(frozen=True)
class CurveQuadratic:
    """Quadratic curve c1 + c2*x + c3*x^2 with input bounds."""

    c1: float
    c2: float
    c3: float
    min_x: float
    max_x: float


@dataclass(frozen=True)
class CurveCubic:
    """Cubic curve c1 + c2*x + c3*x^2 + c4*x^3 with input bounds."""

    c1: float
    c2: float
    c3: float
    c4: float
    min_x: float
    max_x: float


@dataclass(frozen=True)
class CurveBiquadratic:
    """Biquadratic curve in x and y with input bounds."""

    c1: float
    c2: float
    c3: float
    c4: float
    c5: float
    c6: float
    min_x: float
    max_x: float
    min_y: float
    max_y: float


@dataclass(frozen=True)
class CurveQuartic:
    """Quartic curve c1 + c2*x + c3*x^2 + c4*x^3 + c5*x^4."""

    c1: float
    c2: float
    c3: float
    c4: float
    c5: float
    min_x: float = 0.0
    max_x: float = 1.0


DEFAULT_DX_CAP_FT = CurveBiquadratic(
    0.476428,
    0.0401147,
    0.000226411,
    -0.000827136,
    -0.0000073224,
    -0.000446278,
    12.77778,
    23.88889,
    23.88889,
    46.11111,
)
DEFAULT_DX_CAP_FF = CurveCubic(0.47278589, 1.2433415, -1.0387055, 0.32257813, 0.5, 1.5)
DEFAULT_DX_EIR_FT = CurveBiquadratic(
    0.632475,
    -0.0121321,
    0.000507773,
    0.0155377,
    0.00027284,
    -0.000679201,
    12.77778,
    23.88889,
    23.88889,
    46.11111,
)
DEFAULT_DX_EIR_FF = CurveCubic(1.0079484, 0.34544129, -0.6922891, 0.33889943, 0.5, 1.5)
DEFAULT_DX_PLF = CurveQuadratic(0.85, 0.15, 0.0, 0.0, 1.0)
DEFAULT_DX_LOW_CAP_FT = DEFAULT_DX_CAP_FT
DEFAULT_DX_LOW_EIR_FT = CurveBiquadratic(
    0.774645,
    -0.0343731,
    0.000783173,
    0.0146596,
    0.000488851,
    -0.000752036,
    12.77778,
    23.88889,
    23.88889,
    46.11111,
)
DEFAULT_FAN_PLR = CurveQuartic(0.35071223, 0.30850535, -0.54137364, 0.87198823, 0.0)
DEFAULT_BOILER_EFF_CURVE = CurveQuadratic(0.97, 0.0633, -0.0333, 0.0, 1.0)
DEFAULT_COND_BOILER_EFF_CURVE = CurveBiquadratic(
    1.124970374,
    0.014963852,
    -0.02599835,
    0.0,
    -0.00000140464,
    -0.00153624,
    0.1,
    1.0,
    30.0,
    85.0,
)
DEFAULT_CHILLER_CAP_FT = CurveBiquadratic(
    0.257896,
    0.0389016,
    -0.00021708,
    0.0468684,
    -0.00094284,
    -0.00034344,
    5.0,
    10.0,
    24.0,
    35.0,
)
DEFAULT_CHILLER_EIR_FT = CurveBiquadratic(
    0.933884,
    -0.058212,
    0.00450036,
    0.00243,
    0.000486,
    -0.001215,
    5.0,
    10.0,
    24.0,
    35.0,
)
DEFAULT_CHILLER_EIR_FPLR = CurveQuadratic(0.222903, 0.313387, 0.46371, 0.0, 1.0)


@dataclass(frozen=True)
class VavZoneSpec:
    """Zone-level VAV terminal and sizing inputs."""

    name: str
    thermostat_name: str
    heating_schedule: str
    cooling_schedule: str
    floor_area_m2: float
    volume_m3: float
    people_count: float
    people_schedule: str
    min_flow_frac: float
    oa_method: str
    oa_per_person: float
    oa_per_area: float
    oa_per_zone: float
    reheat_type: str
    damper_action: str
    max_reheat_temp_c: float
    cool_design_sat_c: float
    cool_design_dt_c: float
    heat_design_sat_c: float
    heat_design_dt_c: float
    cool_sizing_factor: float
    heat_sizing_factor: float
    max_flow_m3_s: float | None = None


@dataclass(frozen=True)
class DxTwoSpeedSpec:
    """Two-speed DX cooling coil performance parameters."""

    high_cop: float
    low_cop: float
    cap_ft: CurveBiquadratic
    cap_ff: CurveCubic
    eir_ft: CurveBiquadratic
    eir_ff: CurveCubic
    plf_fplr: CurveQuadratic
    low_cap_ft: CurveBiquadratic
    low_eir_ft: CurveBiquadratic


@dataclass(frozen=True)
class FanSpec:
    """Variable-volume draw-through supply fan specification."""

    total_eff: float
    delta_p_pa: float
    motor_eff: float
    motor_in_air_frac: float
    min_flow_frac: float
    plr_curve: CurveQuartic
    placement: str


@dataclass(frozen=True)
class BoilerSpec:
    """Hot water boiler specification."""

    boiler_type: str
    nominal_eff: float
    fuel_type: str
    sizing_factor: float
    min_plr: float
    max_plr: float
    upper_temp_c: float
    temp_mode: str
    eff_curve: CurveQuadratic | CurveBiquadratic
    loop_exit_temp_c: float
    loop_delta_t_c: float
    pump_head_pa: float
    pump_motor_eff: float


@dataclass(frozen=True)
class ChillerSpec:
    """Water-cooled centrifugal electric EIR chiller specification."""

    nominal_cop: float
    sizing_factor: float
    min_plr: float
    max_plr: float
    min_unload_ratio: float
    lower_temp_limit_c: float
    cap_ft: CurveBiquadratic
    eir_ft: CurveBiquadratic
    eir_fplr: CurveQuadratic
    chw_exit_temp_c: float
    chw_delta_t_c: float
    chw_pump_head_pa: float
    chw_pump_motor_eff: float
    cond_exit_temp_c: float
    cond_delta_t_c: float
    cond_pump_head_pa: float
    cond_pump_motor_eff: float
    tower_sizing_factor: float


@dataclass(frozen=True)
class VavSystemSpec:
    """Complete parsed specification for a PackagedVAV or VAV air loop."""

    system_name: str
    system_type: str
    cooling_coil_type: str
    central_heating_type: str
    cool_supply_min_c: float
    cool_supply_max_c: float
    central_heat_setpoint_c: float
    oa_control_type: str
    economizer_type: str
    cool_sizing_factor: float
    heat_sizing_factor: float
    fan: FanSpec
    zones: tuple[VavZoneSpec, ...]
    dx_coil: DxTwoSpeedSpec | None = None
    boiler: BoilerSpec | None = None
    chiller: ChillerSpec | None = None


@dataclass(frozen=True)
class VavSizes:
    """Autosized capacities, flows, and coil parameters."""

    zone_max_flow_m3_s: tuple[float, ...]
    zone_min_flow_m3_s: tuple[float, ...]
    zone_reheat_cap_w: tuple[float, ...]
    zone_oa_design_m3_s: tuple[float, ...]
    sys_max_flow_m3_s: float
    sys_min_oa_m3_s: float
    fan_max_power_w: float
    central_heat_cap_w: float
    dx_high_cap_w: float = 0.0
    dx_high_flow_m3_s: float = 0.0
    dx_high_shr: float = 0.0
    dx_low_cap_w: float = 0.0
    dx_low_flow_m3_s: float = 0.0
    dx_low_shr: float = 0.0
    dx_high_ao: float = 0.0
    dx_low_ao: float = 0.0
    hw_flow_m3_s: float = 0.0
    hw_pump_power_w: float = 0.0
    boiler_cap_w: float = 0.0
    chw_coil_cap_w: float = 0.0
    chw_flow_m3_s: float = 0.0
    chw_pump_power_w: float = 0.0
    chiller_cap_w: float = 0.0
    cond_flow_m3_s: float = 0.0
    cond_pump_power_w: float = 0.0
    tower_high_fan_w: float = 0.0
    tower_low_fan_w: float = 0.0
    tower_high_ua_w_k: float = 0.0
    tower_low_ua_w_k: float = 0.0
    tower_free_ua_w_k: float = 0.0
    tower_high_air_m3_s: float = 0.0
    tower_low_air_m3_s: float = 0.0
    tower_free_air_m3_s: float = 0.0
    chw_ao: float = 0.0
    chw_ua_w_k: float = 0.0
    chw_ma_des_kg_s: float = 0.0


def clamp(val: float, lo: float, hi: float) -> float:
    """Clamp val to the closed interval [lo, hi]."""
    if val < lo:
        return lo
    if val > hi:
        return hi
    return val


def eval_quadratic(curve: CurveQuadratic, x: float) -> float:
    """Evaluate a bounded quadratic curve."""
    xc = clamp(x, curve.min_x, curve.max_x)
    return curve.c1 + xc * (curve.c2 + xc * curve.c3)


def eval_cubic(curve: CurveCubic, x: float) -> float:
    """Evaluate a bounded cubic curve."""
    xc = clamp(x, curve.min_x, curve.max_x)
    return curve.c1 + xc * (curve.c2 + xc * (curve.c3 + xc * curve.c4))


def eval_quartic(curve: CurveQuartic, x: float) -> float:
    """Evaluate a bounded quartic curve."""
    xc = clamp(x, curve.min_x, curve.max_x)
    return curve.c1 + xc * (curve.c2 + xc * (curve.c3 + xc * (curve.c4 + xc * curve.c5)))


def eval_biquadratic(curve: CurveBiquadratic, x: float, y: float) -> float:
    """Evaluate a bounded biquadratic curve."""
    xc = clamp(x, curve.min_x, curve.max_x)
    yc = clamp(y, curve.min_y, curve.max_y)
    return (
        curve.c1
        + curve.c2 * xc
        + curve.c3 * xc * xc
        + curve.c4 * yc
        + curve.c5 * yc * yc
        + curve.c6 * xc * yc
    )


def psy_psat_fn_temp(temp_c: float) -> float:
    """Saturation pressure of water vapor [Pa] from Engineering Reference / ASHRAE."""
    tkel = temp_c + KELVIN_CONV
    if tkel < 173.15:
        return 0.001405102123874164
    if tkel > 473.15:
        return 1555073.745636215
    log_t = math.log(tkel)
    if tkel < TRIPLE_POINT_WATER_K:
        ex = (
            -5674.5359 / tkel
            + 6.3925247
            + tkel * (
                -0.9677843e-2
                + tkel * (0.62215701e-6 + tkel * (0.20747825e-8 - 0.9484024e-12 * tkel))
            )
            + 4.1635019 * log_t
        )
    else:
        ex = (
            -5800.2206 / tkel
            + 1.3914993
            + tkel * (
                -0.048640239 + tkel * (0.41764768e-4 - 0.14452093e-7 * tkel)
            )
            + 6.5459673 * log_t
        )
    return math.exp(ex)


def psy_cp_air_fn_w(w: float) -> float:
    """Moist air specific heat [J/(kg*K)] per Psychrometrics.hh::PsyCpAirFnW."""
    ws = w if w > 1.0e-5 else 1.0e-5
    return 1004.84 + ws * 1858.95


def psy_rho_air_fn_pb_tdb_w(pb: float, tdb: float, w: float) -> float:
    """Moist air density [kg/m3] per Psychrometrics.hh::PsyRhoAirFnPbTdbW."""
    ws = w if w > 1.0e-5 else 1.0e-5
    return pb / (R_DRY_AIR * (tdb + KELVIN_CONV) * (1.0 + 1.6077687 * ws))


def psy_h_fn_tdb_w(tdb: float, w: float) -> float:
    """Moist air specific enthalpy [J/kg] per Psychrometrics.hh::PsyHFnTdbW."""
    ws = w if w > 1.0e-5 else 1.0e-5
    return 1004.84 * tdb + ws * (2500940.0 + 1858.95 * tdb)


def psy_tdb_fn_h_w(h: float, w: float) -> float:
    """Dry-bulb temperature [C] from enthalpy and humidity ratio."""
    ws = w if w > 1.0e-5 else 1.0e-5
    return (h - 2500940.0 * ws) / (1004.84 + 1858.95 * ws)


def psy_w_fn_tdb_h(tdb: float, h: float) -> float:
    """Humidity ratio [kg/kg] from dry-bulb temperature and enthalpy."""
    w = (h - 1004.84 * tdb) / (2500940.0 + 1858.95 * tdb)
    return w if w > 1.0e-5 else 1.0e-5


def psy_w_fn_tdp_pb(tdp: float, pb: float) -> float:
    """Saturation humidity ratio [kg/kg] at dew-point temperature and pressure."""
    t = tdp
    pdew = psy_psat_fn_temp(t)
    guard = 0
    while pdew >= pb and guard < 40:
        t -= 1.0
        pdew = psy_psat_fn_temp(t)
        guard += 1
    if pdew >= pb:
        return 1.0
    w = 0.62198 * pdew / (pb - pdew)
    return w if w > 1.0e-5 else 1.0e-5


def psy_w_fn_tdb_twb_pb(tdb: float, twb: float, pb: float) -> float:
    """Humidity ratio [kg/kg] from dry-bulb, wet-bulb, and barometric pressure."""
    ws_wb = psy_w_fn_tdp_pb(twb, pb)
    num = (2501.0 - 2.326 * twb) * ws_wb - 1.006 * (tdb - twb)
    den = 2501.0 + 1.86 * tdb - 4.186 * twb
    w = num / den
    return w if w > 1.0e-5 else 1.0e-5


def psy_rh_fn_tdb_w_pb(tdb: float, w: float, pb: float) -> float:
    """Relative humidity fraction from dry-bulb, humidity ratio, and pressure."""
    ws = w if w > 1.0e-5 else 1.0e-5
    pw = pb * ws / (0.62198 + ws)
    ps = psy_psat_fn_temp(tdb)
    return clamp(pw / ps, 0.0, 1.0)


def psy_twb_fn_tdb_w_pb(tdb: float, w: float, pb: float) -> float:
    """Wet-bulb temperature [C] solved by bisection on psychometric balance."""
    ws = w if w > 1.0e-5 else 1.0e-5
    lo = -60.0
    hi = tdb
    if psy_w_fn_tdp_pb(hi, pb) <= ws:
        return hi
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if psy_w_fn_tdb_twb_pb(tdb, mid, pb) < ws:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def psy_tsat_fn_h_pb(h: float, pb: float) -> float:
    """Saturation temperature [C] matching enthalpy h at barometric pressure pb."""
    lo = -60.0
    hi = 80.0
    for _ in range(48):
        mid = 0.5 * (lo + hi)
        hm = psy_h_fn_tdb_w(mid, psy_w_fn_tdp_pb(mid, pb))
        if hm < h:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def psy_tdp_fn_w_pb(w: float, pb: float) -> float:
    """Dew-point temperature [C] from humidity ratio and barometric pressure."""
    ws = w if w > 1.0e-5 else 1.0e-5
    pw = pb * ws / (0.62198 + ws)
    lo = -60.0
    hi = 99.0
    for _ in range(44):
        mid = 0.5 * (lo + hi)
        if psy_psat_fn_temp(mid) < pw:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def water_rho_kg_m3(temp_c: float) -> float:
    """Liquid water density [kg/m3] polynomial near atmospheric pressure."""
    t = clamp(temp_c, 0.0, 100.0)
    return (
        999.83952
        + 16.945176 * t
        - 7.9870401e-3 * t * t
        - 46.170461e-6 * t * t * t
        + 105.56302e-9 * t * t * t * t
        - 280.54253e-12 * t * t * t * t * t
    ) / (1.0 + 16.879850e-3 * t)


def water_cp_j_kg_k(temp_c: float) -> float:
    """Liquid water specific heat [J/(kg*K)] near atmospheric pressure."""
    t = clamp(temp_c, 0.0, 100.0)
    return 4217.4 - 3.720283 * t + 0.1412855 * t * t - 2.654387e-3 * t * t * t + 2.093236e-5 * t * t * t * t


def _strip_and_parse_idf(idf_text: str) -> list[tuple[str, list[str]]]:
    cleaned = [line.split("!", 1)[0] for line in idf_text.splitlines()]
    blob = "\n".join(cleaned)
    objs: list[tuple[str, list[str]]] = []
    for chunk in blob.split(";"):
        text = chunk.strip()
        if not text:
            continue
        parts = [p.strip() for p in text.split(",")]
        if parts[0]:
            objs.append((parts[0].upper(), parts[1:]))
    return objs


def _fstr(fields: Sequence[str], idx: int, default: str = "") -> str:
    if idx < len(fields) and fields[idx] != "":
        return fields[idx]
    return default


def _fflt(fields: Sequence[str], idx: int, default: float) -> float:
    raw = _fstr(fields, idx, "")
    if raw == "" or raw.lower() in ("autosize", "autocalculate"):
        return default
    return float(raw)


def _fflt_opt(fields: Sequence[str], idx: int) -> float | None:
    raw = _fstr(fields, idx, "")
    if raw == "" or raw.lower() in ("autosize", "autocalculate"):
        return None
    return float(raw)


def _polygon_area_m2(coords: list[tuple[float, float, float]]) -> float:
    if len(coords) < 3:
        return 0.0
    x0, y0, z0 = coords[0]
    sx = sy = sz = 0.0
    for i in range(1, len(coords) - 1):
        ax, ay, az = coords[i][0] - x0, coords[i][1] - y0, coords[i][2] - z0
        bx, by, bz = coords[i + 1][0] - x0, coords[i + 1][1] - y0, coords[i + 1][2] - z0
        sx += ay * bz - az * by
        sy += az * bx - ax * bz
        sz += ax * by - ay * bx
    return 0.5 * math.sqrt(sx * sx + sy * sy + sz * sz)


def _parse_curve_objects(
    objs: list[tuple[str, list[str]]],
) -> dict[str, CurveQuadratic | CurveCubic | CurveBiquadratic]:
    curves: dict[str, CurveQuadratic | CurveCubic | CurveBiquadratic] = {}
    for otype, f in objs:
        if otype == "CURVE:QUADRATIC" and len(f) >= 6:
            curves[f[0].upper()] = CurveQuadratic(
                _fflt(f, 1, 0.0),
                _fflt(f, 2, 0.0),
                _fflt(f, 3, 0.0),
                _fflt(f, 4, 0.0),
                _fflt(f, 5, 1.0),
            )
        elif otype == "CURVE:CUBIC" and len(f) >= 7:
            curves[f[0].upper()] = CurveCubic(
                _fflt(f, 1, 0.0),
                _fflt(f, 2, 0.0),
                _fflt(f, 3, 0.0),
                _fflt(f, 4, 0.0),
                _fflt(f, 5, 0.0),
                _fflt(f, 6, 1.0),
            )
        elif otype == "CURVE:BIQUADRATIC" and len(f) >= 11:
            curves[f[0].upper()] = CurveBiquadratic(
                _fflt(f, 1, 0.0),
                _fflt(f, 2, 0.0),
                _fflt(f, 3, 0.0),
                _fflt(f, 4, 0.0),
                _fflt(f, 5, 0.0),
                _fflt(f, 6, 0.0),
                _fflt(f, 7, -100.0),
                _fflt(f, 8, 100.0),
                _fflt(f, 9, -100.0),
                _fflt(f, 10, 100.0),
            )
    return curves


def parse_plant(
    boiler_fields: list[str] | None,
    hw_loop_fields: list[str] | None,
    chiller_fields: list[str] | None,
    chw_loop_fields: list[str] | None,
    tower_fields: list[str] | None,
) -> tuple[BoilerSpec | None, ChillerSpec | None]:
    """Boiler and chiller of the HVACTemplate plant objects."""
    boiler: BoilerSpec | None = None
    if boiler_fields is not None and hw_loop_fields is not None:
        bf = boiler_fields
        hl = hw_loop_fields
        btype = _fstr(bf, 1, "HotWaterBoiler")
        is_cond = "CONDENSING" in btype.upper()
        boiler = BoilerSpec(
            boiler_type=btype,
            nominal_eff=_fflt(bf, 3, 0.8),
            fuel_type=_fstr(bf, 4, "NaturalGas"),
            sizing_factor=_fflt(bf, 6, 1.0),
            min_plr=_fflt(bf, 7, 0.0),
            max_plr=_fflt(bf, 8, 1.1),
            upper_temp_c=_fflt(bf, 10, 100.0),
            temp_mode="EnteringBoiler" if is_cond else "LeavingBoiler",
            eff_curve=(
                DEFAULT_COND_BOILER_EFF_CURVE
                if is_cond
                else DEFAULT_BOILER_EFF_CURVE
            ),
            loop_exit_temp_c=_fflt(hl, 6, 60.0),
            loop_delta_t_c=_fflt(hl, 18, 11.0),
            pump_head_pa=_fflt(hl, 8, 179352.0),
            pump_motor_eff=0.9,
        )

    chiller: ChillerSpec | None = None
    if chiller_fields is not None and chw_loop_fields is not None:
        cf = chiller_fields
        cl = chw_loop_fields
        t_sf = _fflt(tower_fields, 8, 1.0) if tower_fields is not None else 1.0
        chiller = ChillerSpec(
            nominal_cop=_fflt(cf, 3, 6.908),
            sizing_factor=_fflt(cf, 6, 1.0),
            min_plr=_fflt(cf, 7, 0.0),
            max_plr=_fflt(cf, 8, 1.0),
            min_unload_ratio=_fflt(cf, 10, 0.25),
            lower_temp_limit_c=_fflt(cf, 11, 5.0),
            cap_ft=DEFAULT_CHILLER_CAP_FT,
            eir_ft=DEFAULT_CHILLER_EIR_FT,
            eir_fplr=DEFAULT_CHILLER_EIR_FPLR,
            chw_exit_temp_c=_fflt(cl, 6, 6.67),
            chw_delta_t_c=_fflt(cl, 29, 8.33),
            chw_pump_head_pa=_fflt(cl, 8, 179352.0),
            chw_pump_motor_eff=0.9,
            cond_exit_temp_c=_fflt(cl, 14, 29.4),
            cond_delta_t_c=5.6,
            cond_pump_head_pa=_fflt(cl, 15, 179352.0),
            cond_pump_motor_eff=0.9,
            tower_sizing_factor=t_sf,
        )

    return boiler, chiller


def parse_vav_system(idf_text: str) -> VavSystemSpec:
    """Parse an unexpanded EnergyPlus IDF with HVACTemplate PVAV or VAV."""
    objs = _strip_and_parse_idf(idf_text)
    curves = _parse_curve_objects(objs)

    cool_sf = 1.15
    heat_sf = 1.25
    for otype, f in objs:
        if otype == "SIZING:PARAMETERS":
            heat_sf = _fflt(f, 0, 1.25)
            cool_sf = _fflt(f, 1, 1.15)

    zone_volumes: dict[str, float] = {}
    zone_areas: dict[str, float] = {}
    zone_orig_names: dict[str, str] = {}
    for otype, f in objs:
        if otype == "ZONE" and f:
            zu = f[0].upper()
            zone_orig_names[zu] = f[0]
            zone_volumes[zu] = _fflt(f, 8, 0.0)
            zone_areas[zu] = _fflt(f, 9, 0.0)

    floor_areas_calc: dict[str, float] = {}
    for otype, f in objs:
        if otype == "BUILDINGSURFACE:DETAILED" and len(f) >= 20:
            if _fstr(f, 1).upper() != "FLOOR":
                continue
            zu = _fstr(f, 3).upper()
            coords: list[tuple[float, float, float]] = []
            i = 11
            while i + 2 < len(f):
                try:
                    coords.append((float(f[i]), float(f[i + 1]), float(f[i + 2])))
                except ValueError:
                    break
                i += 3
            if len(coords) >= 3:
                floor_areas_calc[zu] = floor_areas_calc.get(zu, 0.0) + _polygon_area_m2(coords)
    for zu, area in floor_areas_calc.items():
        if zone_areas.get(zu, 0.0) <= 0.0:
            zone_areas[zu] = area

    people_info: dict[str, tuple[float, str]] = {}
    for otype, f in objs:
        if otype == "PEOPLE" and len(f) >= 6:
            zu = _fstr(f, 1).upper()
            sched = _fstr(f, 2)
            method = _fstr(f, 3, "People").upper()
            area = zone_areas.get(zu, 0.0)
            if method == "PEOPLE":
                cnt = _fflt(f, 4, 0.0)
            elif method == "PEOPLE/AREA":
                cnt = _fflt(f, 5, 0.0) * area
            elif method == "AREA/PERSON":
                val = _fflt(f, 6, 0.0)
                cnt = area / val if val > 0.0 else 0.0
            else:
                cnt = _fflt(f, 4, 0.0)
            prev_cnt, prev_sch = people_info.get(zu, (0.0, sched))
            people_info[zu] = (prev_cnt + cnt, sched or prev_sch)

    thermostats: dict[str, tuple[str, str]] = {}
    for otype, f in objs:
        if otype == "HVACTEMPLATE:THERMOSTAT" and f:
            thermostats[f[0].upper()] = (_fstr(f, 1), _fstr(f, 3))

    hw_loop_fields: list[str] | None = None
    boiler_fields: list[str] | None = None
    chw_loop_fields: list[str] | None = None
    chiller_fields: list[str] | None = None
    tower_fields: list[str] | None = None
    sys_pvav_fields: list[str] | None = None
    sys_vav_fields: list[str] | None = None
    zone_vav_objs: list[list[str]] = []

    for otype, f in objs:
        if otype == "HVACTEMPLATE:SYSTEM:PACKAGEDVAV":
            sys_pvav_fields = f
        elif otype == "HVACTEMPLATE:SYSTEM:VAV":
            sys_vav_fields = f
        elif otype == "HVACTEMPLATE:ZONE:VAV":
            zone_vav_objs.append(f)
        elif otype == "HVACTEMPLATE:PLANT:HOTWATERLOOP":
            hw_loop_fields = f
        elif otype == "HVACTEMPLATE:PLANT:BOILER":
            boiler_fields = f
        elif otype == "HVACTEMPLATE:PLANT:CHILLEDWATERLOOP":
            chw_loop_fields = f
        elif otype == "HVACTEMPLATE:PLANT:CHILLER":
            chiller_fields = f
        elif otype == "HVACTEMPLATE:PLANT:TOWER":
            tower_fields = f

    if sys_pvav_fields is not None:
        sf = sys_pvav_fields
        sys_type = "PackagedVAV"
        sys_name = _fstr(sf, 0)
        fan = FanSpec(
            total_eff=_fflt(sf, 5, 0.7),
            delta_p_pa=_fflt(sf, 6, 1000.0),
            motor_eff=_fflt(sf, 7, 0.9),
            motor_in_air_frac=_fflt(sf, 8, 1.0),
            min_flow_frac=0.25,
            plr_curve=DEFAULT_FAN_PLR,
            placement=_fstr(sf, 4, "DrawThrough"),
        )
        cool_type = _fstr(sf, 9, "TwoSpeedDX")
        cool_sp = _fflt(sf, 12, 12.8)
        high_cop = _fflt(sf, 15, 3.0)
        heat_type = _fstr(sf, 16, "HotWater")
        heat_sp = _fflt(sf, 19, 10.0)
        oa_ctrl = _fstr(sf, 25, "ProportionalMinimum")
        econ = _fstr(sf, 27, "DifferentialDryBulb")
        dx_coil = DxTwoSpeedSpec(
            high_cop=high_cop,
            low_cop=high_cop * DX_LOW_SPEED_COP_MULT,
            cap_ft=curves.get("DX COIL CAP-FT", DEFAULT_DX_CAP_FT),
            cap_ff=curves.get("DX COIL CAP-FF", DEFAULT_DX_CAP_FF),
            eir_ft=curves.get("DX COIL EIR-FT", DEFAULT_DX_EIR_FT),
            eir_ff=curves.get("DX COIL EIR-FF", DEFAULT_DX_EIR_FF),
            plf_fplr=curves.get("DX COIL PLF", DEFAULT_DX_PLF),
            low_cap_ft=curves.get("DX COIL LOW CAP-FT", DEFAULT_DX_LOW_CAP_FT),
            low_eir_ft=curves.get("DX COIL LOW EIR-FT", DEFAULT_DX_LOW_EIR_FT),
        )
        cool_max_c = 18.0
    elif sys_vav_fields is not None:
        sf = sys_vav_fields
        sys_type = "VAV"
        sys_name = _fstr(sf, 0)
        fan = FanSpec(
            total_eff=_fflt(sf, 4, 0.7),
            delta_p_pa=_fflt(sf, 5, 1000.0),
            motor_eff=_fflt(sf, 6, 0.9),
            motor_in_air_frac=_fflt(sf, 7, 1.0),
            min_flow_frac=0.25,
            plr_curve=DEFAULT_FAN_PLR,
            placement=_fstr(sf, 36, "DrawThrough"),
        )
        cool_type = _fstr(sf, 8, "ChilledWater")
        cool_sp = _fflt(sf, 11, 12.8)
        heat_type = _fstr(sf, 12, "HotWater")
        heat_sp = _fflt(sf, 15, 10.0)
        oa_ctrl = _fstr(sf, 26, "ProportionalMinimum")
        econ = _fstr(sf, 28, "DifferentialDryBulb")
        dx_coil = None
        cool_max_c = 18.0
    else:
        raise ValueError("No HVACTemplate:System:PackagedVAV or VAV found")

    zones: list[VavZoneSpec] = []
    for zf in zone_vav_objs:
        zname = _fstr(zf, 0)
        zu = zname.upper()
        tname = _fstr(zf, 2)
        h_sch, c_sch = thermostats.get(tname.upper(), ("", ""))
        ppl_cnt, ppl_sch = people_info.get(zu, (0.0, ""))
        zones.append(
            VavZoneSpec(
                name=zname,
                thermostat_name=tname,
                heating_schedule=h_sch,
                cooling_schedule=c_sch,
                floor_area_m2=zone_areas.get(zu, 0.0),
                volume_m3=zone_volumes.get(zu, 0.0),
                people_count=ppl_cnt,
                people_schedule=ppl_sch,
                min_flow_frac=_fflt(zf, 7, 0.3),
                oa_method=_fstr(zf, 10, "Flow/Person"),
                oa_per_person=_fflt(zf, 11, 0.0),
                oa_per_area=_fflt(zf, 12, 0.0),
                oa_per_zone=_fflt(zf, 13, 0.0),
                reheat_type=_fstr(zf, 14, "HotWater"),
                damper_action=_fstr(zf, 16, "Reverse"),
                max_reheat_temp_c=_fflt(zf, 19, 50.0),
                cool_design_sat_c=_fflt(zf, 27, 12.8),
                cool_design_dt_c=_fflt(zf, 28, 11.11),
                heat_design_sat_c=_fflt(zf, 30, 50.0),
                heat_design_dt_c=_fflt(zf, 31, 30.0),
                cool_sizing_factor=_fflt(zf, 5, cool_sf),
                heat_sizing_factor=_fflt(zf, 4, heat_sf),
                max_flow_m3_s=_fflt_opt(zf, 3),
            )
        )

    boiler, chiller = parse_plant(boiler_fields, hw_loop_fields, chiller_fields, chw_loop_fields, tower_fields)

    return VavSystemSpec(
        system_name=sys_name,
        system_type=sys_type,
        cooling_coil_type=cool_type,
        central_heating_type=heat_type,
        cool_supply_min_c=cool_sp,
        cool_supply_max_c=cool_max_c,
        central_heat_setpoint_c=heat_sp,
        oa_control_type=oa_ctrl,
        economizer_type=econ,
        cool_sizing_factor=cool_sf,
        heat_sizing_factor=heat_sf,
        fan=fan,
        zones=tuple(zones),
        dx_coil=dx_coil,
        boiler=boiler,
        chiller=chiller,
    )


def zone_air_flow_step(
    q_cool_pred_w: float,
    q_heat_pred_w: float,
    t_zone_c: float,
    t_sup_c: float,
    w_sup: float,
    m_max_kg_s: float,
    m_min_kg_s: float,
    reverse_t_max_c: float | None = None,
) -> tuple[float, float, float]:
    """Compute VAV terminal mass flow [kg/s], damper position, and reheat load [W].

    Follows Engineering Reference Section 14.1.3 (Single Duct VAV Reheat, Reverse).
    """
    if m_max_kg_s <= SMALL_FLOW_KG_S:
        return 0.0, 0.0, 0.0
    cp = psy_cp_air_fn_w(w_sup)
    m_min = clamp(m_min_kg_s, 0.0, m_max_kg_s)
    dt = t_zone_c - t_sup_c
    if q_cool_pred_w < 0.0 and dt > SMALL_TEMP_DIFF_K:
        m_req = (-q_cool_pred_w) / (cp * dt)
        m_air = clamp(m_req, m_min, m_max_kg_s)
    else:
        m_air = m_min
    if (
        reverse_t_max_c is not None
        and q_heat_pred_w > 0.0
        and reverse_t_max_c - t_zone_c > SMALL_TEMP_DIFF_K
    ):
        m_air = max(m_air, min(q_heat_pred_w / (cp * (reverse_t_max_c - t_zone_c)), m_max_kg_s))
    damper = m_air / m_max_kg_s
    q_base = m_air * cp * (t_sup_c - t_zone_c)
    if q_heat_pred_w > 0.0 and q_heat_pred_w > q_base:
        q_reheat = q_heat_pred_w - q_base
    else:
        q_reheat = 0.0
    return m_air, damper, q_reheat


def warmest_supply_temp_step(
    zone_q_cool_w: Sequence[float],
    zone_t_c: Sequence[float],
    zone_m_max_kg_s: Sequence[float],
    w_sup: float,
    t_min_c: float,
    t_max_c: float,
) -> float:
    """Compute supply air setpoint [C] per SetpointManager:Warmest (eq. 18.266)."""
    cp = psy_cp_air_fn_w(w_sup)
    t_set = t_max_c
    any_cool = False
    for q_c, t_z, m_max in zip(zone_q_cool_w, zone_t_c, zone_m_max_kg_s):
        if q_c < -1.0 and m_max > SMALL_FLOW_KG_S:
            any_cool = True
            tz_set = t_z + q_c / (cp * m_max)
            if tz_set < t_set:
                t_set = tz_set
    if not any_cool:
        return t_max_c
    return clamp(t_set, t_min_c, t_max_c)


def minimum_oa_flow(
    m_sys_kg_s: float, m_sys_max_kg_s: float, m_oa_min_des_kg_s: float, proportional_min: bool
) -> float:
    """Minimum outdoor-air mass flow [kg/s] at the current system flow."""
    if proportional_min and m_sys_max_kg_s > SMALL_FLOW_KG_S:
        m_oa_min_des_kg_s *= m_sys_kg_s / m_sys_max_kg_s
    return clamp(m_oa_min_des_kg_s, 0.0, m_sys_kg_s)


def outdoor_air_and_mixed_air_step(
    m_sys_kg_s: float,
    m_sys_max_kg_s: float,
    m_oa_min_des_kg_s: float,
    t_ret_c: float,
    w_ret: float,
    t_oa_c: float,
    w_oa: float,
    t_mix_sp_c: float,
    proportional_min: bool,
    diff_dry_bulb_econ: bool,
) -> tuple[float, float, float, float]:
    """Compute OA mass flow [kg/s], econ flag, mixed T [C], mixed W [kg/kg]."""
    if m_sys_kg_s <= SMALL_FLOW_KG_S:
        return 0.0, 0.0, t_ret_c, w_ret
    m_oa_min = minimum_oa_flow(m_sys_kg_s, m_sys_max_kg_s, m_oa_min_des_kg_s, proportional_min)
    m_oa = m_oa_min
    econ_on = 0.0
    if diff_dry_bulb_econ and t_oa_c < t_ret_c:
        dt = t_ret_c - t_oa_c
        if dt > SMALL_TEMP_DIFF_K:
            frac_need = (t_ret_c - t_mix_sp_c) / dt
            m_need = clamp(frac_need, 0.0, 1.0) * m_sys_kg_s
            if m_need > m_oa_min:
                m_oa = m_need
                econ_on = 1.0
    oa_frac = m_oa / m_sys_kg_s
    t_mix = oa_frac * t_oa_c + (1.0 - oa_frac) * t_ret_c
    w_mix = oa_frac * w_oa + (1.0 - oa_frac) * w_ret
    return m_oa, econ_on, t_mix, w_mix


def coil_controller_tolerance_k(water_flow_m3_s: float) -> float:
    """Autosized water-coil controller tolerance [K] for the coil design water flow."""
    return min(0.001, 0.001 / (2100.0 * max(water_flow_m3_s, 1.0e-9)))


def economizer_enthalpy_mix(
    x_min: float,
    t_ret_c: float,
    w_ret: float,
    t_oa_c: float,
    w_oa: float,
    t_sp_c: float,
    diff_dry_bulb_econ: bool,
) -> tuple[float, float]:
    """OA fraction and mixed-air temperature minus setpoint [K] with enthalpy mixing.

    The economizer finds the fraction by regula falsi to 1e-4 K. The residual is
    computed from its closed-form contraction, so it keeps its precision in float32.
    """
    c_r = psy_cp_air_fn_w(w_ret)
    c_o = psy_cp_air_fn_w(w_oa)
    x = x_min
    if diff_dry_bulb_econ and t_oa_c < t_ret_c and t_ret_c - t_oa_c > SMALL_TEMP_DIFF_K:
        f_lin = clamp((t_ret_c - t_sp_c) / (t_ret_c - t_oa_c), x_min, 1.0)
        if f_lin >= 1.0:
            return 1.0, t_oa_c - t_sp_c
        x = f_lin
        if f_lin > x_min:
            num = c_r * (t_ret_c - t_sp_c)
            k = num + c_o * (t_sp_c - t_oa_c)
            x_star = num / k
            if x_min < x_star < 1.0:
                d_star = (1.0 - x_star) * c_r + x_star * c_o
                dc = c_r - c_o
                rho = (1.0 - x_star) * dc / d_star
                rho_dry = (x_min - x_star) * dc / d_star
                err = x_min - x_star
                dt_res = 0.0
                for i in range(8):
                    err *= rho if i == 0 or dc >= 0.0 else rho_dry
                    dt_res = -k * err / (d_star - dc * err)
                    if abs(dt_res) < 1.0e-4:
                        break
                return x_star + err, dt_res
    dt_res = ((1.0 - x) * c_r * (t_ret_c - t_sp_c) + x * c_o * (t_oa_c - t_sp_c)) / (
        (1.0 - x) * c_r + x * c_o
    )
    return x, dt_res


def vav_fan_step(
    m_air_kg_s: float,
    m_max_kg_s: float,
    t_in_c: float,
    w_in: float,
    pb_pa: float,
    fan: FanSpec,
) -> tuple[float, float, float]:
    """Compute VAV fan power [W], fan heat [W], and outlet dry-bulb [C]."""
    if m_air_kg_s <= SMALL_FLOW_KG_S or m_max_kg_s <= SMALL_FLOW_KG_S:
        return 0.0, 0.0, t_in_c
    flow_frac = clamp(m_air_kg_s / m_max_kg_s, 0.0, 1.0)
    part_load_frac = max(flow_frac, fan.min_flow_frac)
    f_pl = eval_quartic(fan.plr_curve, part_load_frac)
    rho_std = psy_rho_air_fn_pb_tdb_w(pb_pa, 20.0, 0.0)
    v_max = m_max_kg_s / rho_std
    p_max = v_max * fan.delta_p_pa / fan.total_eff
    power_w = f_pl * p_max
    q_air_w = power_w * (
        fan.motor_eff + (1.0 - fan.motor_eff) * fan.motor_in_air_frac
    )
    cp = psy_cp_air_fn_w(w_in)
    t_out_c = t_in_c + q_air_w / (m_air_kg_s * cp)
    return power_w, q_air_w, t_out_c


def vav_fan_temp_rise_c(
    m_air_kg_s: float,
    m_max_kg_s: float,
    w_in: float,
    pb_pa: float,
    fan: FanSpec,
) -> float:
    """Compute supply fan temperature rise [K] for setpoint offset."""
    _, _, t_out = vav_fan_step(m_air_kg_s, m_max_kg_s, 0.0, w_in, pb_pa, fan)
    return t_out


def dx_calc_rated_ao(
    rated_cap_w: float,
    rated_shr: float,
    rated_flow_m3_s: float,
) -> float:
    """Compute coil Ao [kg/s] from rated ADP/BF (Engineering Reference 15.133-15.135)."""
    pb = STD_PRESSURE_PA
    t_in = DX_RATED_TDB_C
    w_in = psy_w_fn_tdb_twb_pb(t_in, DX_RATED_TWB_C, pb)
    h_in = psy_h_fn_tdb_w(t_in, w_in)
    rho_in = psy_rho_air_fn_pb_tdb_w(pb, t_in, w_in)
    m_air = rated_flow_m3_s * rho_in
    if m_air <= SMALL_FLOW_KG_S or rated_cap_w <= 0.0:
        return 0.0
    dh = rated_cap_w / m_air
    h_out = h_in - dh
    h_tin_wout = h_in - (1.0 - rated_shr) * dh
    w_out = psy_w_fn_tdb_h(t_in, h_tin_wout)
    if w_out > w_in:
        w_out = w_in
    t_out = psy_tdb_fn_h_w(h_out, w_out)
    dt = t_in - t_out
    if dt <= SMALL_TEMP_DIFF_K or w_in - w_out <= 1.0e-7:
        return 0.0
    slope_rated = (w_in - w_out) / dt
    t_dp_in = psy_tdp_fn_w_pb(w_in, pb)
    hi = min(t_out, t_dp_in)
    lo = -30.0
    f_hi = (w_in - psy_w_fn_tdp_pb(hi, pb)) / max(t_in - hi, 1.0e-6) - slope_rated
    f_lo = (w_in - psy_w_fn_tdp_pb(lo, pb)) / max(t_in - lo, 1.0e-6) - slope_rated
    if f_hi >= 0.0:
        t_adp = hi
    elif f_lo <= 0.0:
        t_adp = lo
    else:
        for _ in range(44):
            mid = 0.5 * (lo + hi)
            fm = (
                w_in - psy_w_fn_tdp_pb(mid, pb)
            ) / max(t_in - mid, 1.0e-6) - slope_rated
            if fm > 0.0:
                lo = mid
            else:
                hi = mid
        t_adp = 0.5 * (lo + hi)
    w_adp = psy_w_fn_tdp_pb(t_adp, pb)
    h_adp = psy_h_fn_tdb_w(t_adp, w_adp)
    den = h_in - h_adp
    if den <= 1.0:
        return 0.0
    bf = (h_out - h_adp) / den
    if bf <= 1.0e-6 or bf >= 0.999999:
        return 0.0
    return -m_air * math.log(bf)


def _dx_outlet_for_q_ao(
    m_air_kg_s: float,
    t_in_c: float,
    w_in: float,
    q_tot_w: float,
    ao_kg_s: float,
    pb_pa: float,
) -> tuple[float, float, float]:
    h_in = psy_h_fn_tdb_w(t_in_c, w_in)
    h_out = h_in - q_tot_w / m_air_kg_s
    if ao_kg_s <= 0.0:
        t_out = t_in_c - q_tot_w / (m_air_kg_s * psy_cp_air_fn_w(w_in))
        w_out = w_in
        ws = psy_w_fn_tdp_pb(t_out, pb_pa)
        if ws < w_out:
            t_out = psy_tsat_fn_h_pb(h_out, pb_pa)
            w_out = psy_w_fn_tdp_pb(t_out, pb_pa)
        return t_out, w_out, h_out
    bf = math.exp(-ao_kg_s / m_air_kg_s)
    one_m_bf = 1.0 - bf
    if one_m_bf <= 1.0e-6:
        return t_in_c, w_in, h_in
    h_adp = h_in - (h_in - h_out) / one_m_bf
    t_adp = psy_tsat_fn_h_pb(h_adp, pb_pa)
    w_adp = psy_w_fn_tdp_pb(t_adp, pb_pa)
    t_dp_in = psy_tdp_fn_w_pb(w_in, pb_pa)
    if t_adp >= t_dp_in:
        w_out = w_in
        t_out = psy_tdb_fn_h_w(h_out, w_out)
    else:
        w_out = clamp(w_in - one_m_bf * (w_in - w_adp), 1.0e-5, w_in)
        t_out = psy_tdb_fn_h_w(h_out, w_out)
        if w_out > psy_w_fn_tdp_pb(t_out, pb_pa):
            t_out = psy_tsat_fn_h_pb(h_out, pb_pa)
            w_out = psy_w_fn_tdp_pb(t_out, pb_pa)
    return t_out, w_out, h_out


def dx_full_load_state(
    m_air_kg_s: float,
    t_in_c: float,
    w_in: float,
    t_cond_c: float,
    pb_pa: float,
    rated_cap_w: float,
    rated_cop: float,
    rated_flow_m3_s: float,
    ao_kg_s: float,
    cap_ft: CurveBiquadratic,
    cap_ff: CurveCubic,
    eir_ft: CurveBiquadratic,
    eir_ff: CurveCubic,
    flow_ref_m3_s: float | None = None,
) -> tuple[float, float, float, float, float, float]:
    """Compute steady-state full-load DX coil (t_out, w_out, h_out, q_tot, q_sens, elec)."""
    if m_air_kg_s <= SMALL_FLOW_KG_S or rated_cap_w <= 0.0:
        h_in = psy_h_fn_tdb_w(t_in_c, w_in)
        return t_in_c, w_in, h_in, 0.0, 0.0, 0.0
    rho_rated = psy_rho_air_fn_pb_tdb_w(STD_PRESSURE_PA, DX_RATED_TDB_C, 0.0111)
    ref_v = rated_flow_m3_s if flow_ref_m3_s is None else flow_ref_m3_s
    m_rated = ref_v * rho_rated
    ff = clamp(m_air_kg_s / max(m_rated, SMALL_FLOW_KG_S), 0.5, 1.5)
    t_wb_in = psy_twb_fn_tdb_w_pb(t_in_c, w_in, pb_pa)
    q_tot = rated_cap_w * eval_biquadratic(cap_ft, t_wb_in, t_cond_c) * eval_cubic(cap_ff, ff)
    if q_tot <= 0.0:
        h_in = psy_h_fn_tdb_w(t_in_c, w_in)
        return t_in_c, w_in, h_in, 0.0, 0.0, 0.0
    eir = (
        (1.0 / rated_cop)
        * eval_biquadratic(eir_ft, t_wb_in, t_cond_c)
        * eval_cubic(eir_ff, ff)
    )
    elec_w = max(0.0, q_tot * eir)
    t_out, w_out, h_out = _dx_outlet_for_q_ao(
        m_air_kg_s, t_in_c, w_in, q_tot, ao_kg_s, pb_pa
    )
    q_sens = m_air_kg_s * psy_cp_air_fn_w(w_in) * (t_in_c - t_out)
    return t_out, w_out, h_out, q_tot, q_sens, elec_w


def dx_two_speed_coil_step(
    m_air_kg_s: float,
    t_in_c: float,
    w_in: float,
    t_cond_c: float,
    t_sp_c: float,
    pb_pa: float,
    dx: DxTwoSpeedSpec,
    sizes: VavSizes,
) -> tuple[float, float, float, float, float, float]:
    """Simulate two-speed DX coil meeting outlet temperature setpoint t_sp_c.

    Returns (t_out, w_out, q_tot_w, q_sens_w, elec_w, rtf).
    """
    if m_air_kg_s <= SMALL_FLOW_KG_S or t_in_c <= t_sp_c + SMALL_TEMP_DIFF_K:
        return t_in_c, w_in, 0.0, 0.0, 0.0, 0.0
    t_lo, w_lo, _, qt_lo, qs_lo, p_lo = dx_full_load_state(
        m_air_kg_s,
        t_in_c,
        w_in,
        t_cond_c,
        pb_pa,
        sizes.dx_low_cap_w,
        dx.low_cop,
        sizes.dx_low_flow_m3_s,
        sizes.dx_low_ao,
        dx.low_cap_ft,
        dx.cap_ff,
        dx.low_eir_ft,
        dx.eir_ff,
        flow_ref_m3_s=sizes.dx_high_flow_m3_s,
    )
    if qt_lo <= 0.0 or t_in_c - t_lo <= SMALL_TEMP_DIFF_K:
        return t_in_c, w_in, 0.0, 0.0, 0.0, 0.0
    if t_lo <= t_sp_c:
        plr = clamp((t_in_c - t_sp_c) / (t_in_c - t_lo), 0.0, 1.0)
        plf = eval_quadratic(dx.plf_fplr, plr)
        if plf < 0.7:
            plf = 0.7
        if plf < plr:
            plf = plr
        rtf = clamp(plr / plf, 0.0, 1.0)
        t_out = t_in_c - plr * (t_in_c - t_lo)
        w_out = w_in - plr * (w_in - w_lo)
        return t_out, w_out, qt_lo * plr, qs_lo * plr, p_lo * rtf, rtf
    t_hi, w_hi, _, qt_hi, qs_hi, p_hi = dx_full_load_state(
        m_air_kg_s,
        t_in_c,
        w_in,
        t_cond_c,
        pb_pa,
        sizes.dx_high_cap_w,
        dx.high_cop,
        sizes.dx_high_flow_m3_s,
        sizes.dx_high_ao,
        dx.cap_ft,
        dx.cap_ff,
        dx.eir_ft,
        dx.eir_ff,
        flow_ref_m3_s=sizes.dx_high_flow_m3_s,
    )
    if t_hi >= t_sp_c or t_lo - t_hi <= SMALL_TEMP_DIFF_K:
        return t_hi, w_hi, qt_hi, qs_hi, p_hi, 1.0
    lo_s = 0.0
    hi_s = 1.0
    for _ in range(14):
        sm = 0.5 * (lo_s + hi_s)
        qt_m = sm * qt_hi + (1.0 - sm) * qt_lo
        ao_m = sm * sizes.dx_high_ao + (1.0 - sm) * sizes.dx_low_ao
        tm, _, _ = _dx_outlet_for_q_ao(m_air_kg_s, t_in_c, w_in, qt_m, ao_m, pb_pa)
        if tm > t_sp_c:
            lo_s = sm
        else:
            hi_s = sm
    sr = 0.5 * (lo_s + hi_s)
    q_tot = sr * qt_hi + (1.0 - sr) * qt_lo
    ao_b = sr * sizes.dx_high_ao + (1.0 - sr) * sizes.dx_low_ao
    t_out, w_out, _ = _dx_outlet_for_q_ao(m_air_kg_s, t_in_c, w_in, q_tot, ao_b, pb_pa)
    q_sens = m_air_kg_s * psy_cp_air_fn_w(w_in) * (t_in_c - t_out)
    eir_lo = p_lo / qt_lo
    eir_hi = p_hi / qt_hi
    elec = q_tot * (sr * eir_hi + (1.0 - sr) * eir_lo)
    return t_out, w_out, q_tot, q_sens, elec, 1.0


def central_heating_coil_step(
    m_air_kg_s: float,
    t_in_c: float,
    w_in: float,
    t_sp_c: float,
    cap_w: float,
) -> tuple[float, float]:
    """Compute central heating coil outlet temperature [C] and heat output [W]."""
    if m_air_kg_s <= SMALL_FLOW_KG_S or t_in_c >= t_sp_c - SMALL_TEMP_DIFF_K:
        return t_in_c, 0.0
    cp = psy_cp_air_fn_w(w_in)
    q_req = m_air_kg_s * cp * (t_sp_c - t_in_c)
    q_out = min(q_req, cap_w) if cap_w > 0.0 else 0.0
    t_out = t_in_c + q_out / (m_air_kg_s * cp)
    return t_out, q_out


def reheat_coil_step(
    m_air_kg_s: float,
    t_in_c: float,
    w_in: float,
    q_req_w: float,
    cap_w: float,
    max_temp_c: float,
) -> tuple[float, float]:
    """Compute zone reheat coil outlet temperature [C] and heat output [W]."""
    if m_air_kg_s <= SMALL_FLOW_KG_S or q_req_w <= 0.0:
        return t_in_c, 0.0
    cp = psy_cp_air_fn_w(w_in)
    q_max_temp = max(0.0, m_air_kg_s * cp * (max_temp_c - t_in_c))
    q_out = min(q_req_w, q_max_temp)
    if cap_w > 0.0:
        q_out = min(q_out, cap_w)
    t_out = t_in_c + q_out / (m_air_kg_s * cp)
    return t_out, q_out


def pump_constant_speed_step(
    load_active: bool,
    design_flow_m3_s: float,
    design_power_w: float,
    motor_eff: float,
) -> tuple[float, float, float]:
    """Compute intermittent constant-speed pump (flow m3/s, elec W, fluid heat W)."""
    if not load_active or design_flow_m3_s <= 0.0:
        return 0.0, 0.0, 0.0
    return design_flow_m3_s, design_power_w, design_power_w * motor_eff


def boiler_step(
    q_load_w: float,
    boiler: BoilerSpec,
    boiler_cap_w: float,
    loop_flow_m3_s: float,
    t_supply_sp_c: float,
) -> tuple[float, float, float, float]:
    """Compute boiler (heat W, fuel W, inlet T C, outlet T C) per eq. 14.101-14.104."""
    if q_load_w <= 0.0 or boiler_cap_w <= 0.0:
        return 0.0, 0.0, t_supply_sp_c, t_supply_sp_c
    q_out = min(q_load_w, boiler_cap_w * boiler.max_plr)
    plr = clamp(q_out / boiler_cap_w, 0.0, boiler.max_plr)
    rho_w = water_rho_kg_m3(boiler.loop_exit_temp_c)
    cp_w = water_cp_j_kg_k(boiler.loop_exit_temp_c)
    m_w = loop_flow_m3_s * rho_w
    dt = q_out / (m_w * cp_w) if m_w > 0.0 else boiler.loop_delta_t_c
    t_out = min(t_supply_sp_c, boiler.upper_temp_c)
    t_in = t_out - dt
    if isinstance(boiler.eff_curve, CurveBiquadratic):
        t_curve = t_in if boiler.temp_mode == "EnteringBoiler" else t_out
        eff_mod = eval_biquadratic(boiler.eff_curve, plr, t_curve)
    else:
        eff_mod = eval_quadratic(boiler.eff_curve, plr)
    eff = max(0.01, boiler.nominal_eff * eff_mod)
    fuel_w = q_out / eff
    return q_out, fuel_w, t_in, t_out


def calc_dx_rated_shr(rated_flow_m3_s: float, rated_cap_w: float) -> float:
    """Compute rated SHR per Engineering Reference 10.7.14.8 clamped to saturation."""
    if rated_cap_w <= 0.0:
        return DX_DEFAULT_MAX_RATED_SHR
    fcr = clamp(rated_flow_m3_s / rated_cap_w, DX_FLOW_CAP_MIN, DX_FLOW_CAP_MAX)
    shr = 0.431 + 6086.0 * fcr
    pb = STD_PRESSURE_PA
    t_in = DX_RATED_TDB_C
    w_in = psy_w_fn_tdb_twb_pb(t_in, DX_RATED_TWB_C, pb)
    h_in = psy_h_fn_tdb_w(t_in, w_in)
    rho_in = psy_rho_air_fn_pb_tdb_w(pb, t_in, w_in)
    dh = rated_cap_w / (rated_flow_m3_s * rho_in)
    h_out = h_in - dh
    while shr < DX_DEFAULT_MAX_RATED_SHR:
        nxt = shr + 0.001
        w_out = psy_w_fn_tdb_h(t_in, h_in - (1.0 - nxt) * dh)
        t_out = psy_tdb_fn_h_w(h_out, w_out)
        w_sat = psy_w_fn_tdp_pb(t_out, pb)
        if w_out > w_sat:
            break
        shr = nxt
    return min(shr, 1.0)


def size_vav_system(
    spec: VavSystemSpec,
    zone_cool_peak_w: Sequence[float],
    zone_heat_peak_w: Sequence[float],
    zone_cool_t_c: Sequence[float],
    zone_heat_t_c: Sequence[float],
    zone_cool_w: Sequence[float],
    zone_cool_oa_m3_s: Sequence[float],
    sys_cool_t_mix_c: float,
    sys_cool_w_mix: float,
    sys_cool_t_out_c: float,
    sys_heat_t_mix_c: float,
    sys_heat_w_mix: float,
    sys_cool_w_sup: float,
    pb_pa: float,
    design_oa_m3_s: float,
) -> VavSizes:
    """Size zones, air loop fan, DX/CHW coils, boiler, chiller, tower, and pumps."""
    rho_std = psy_rho_air_fn_pb_tdb_w(pb_pa, 20.0, 0.0)
    z_max: list[float] = []
    z_min: list[float] = []
    z_rh: list[float] = []
    z_oa: list[float] = []

    hw_rho_exit = water_rho_kg_m3(spec.boiler.loop_exit_temp_c) if spec.boiler else WATER_RHO_REF
    hw_cp_exit = water_cp_j_kg_k(spec.boiler.loop_exit_temp_c) if spec.boiler else WATER_CP_REF

    for i, z in enumerate(spec.zones):
        q_c = max(0.0, zone_cool_peak_w[i])
        q_h = max(0.0, zone_heat_peak_w[i])
        cp_c = psy_cp_air_fn_w(zone_cool_w[i])
        dt_c = max(zone_cool_t_c[i] - z.cool_design_sat_c, 1.0)
        v_cool = q_c / (rho_std * cp_c * dt_c)
        cp_h = psy_cp_air_fn_w(0.008)
        dt_h = max(z.heat_design_sat_c - zone_heat_t_c[i], 1.0)
        v_heat = q_h / (rho_std * cp_h * dt_h)
        v_des = z.max_flow_m3_s if z.max_flow_m3_s is not None else max(v_cool, v_heat)
        v_min = v_des * z.min_flow_frac
        z_max.append(v_des)
        z_min.append(v_min)
        z_oa.append(zone_cool_oa_m3_s[i])
        t_rh_in = spec.central_heat_setpoint_c
        t_rh_out = z.max_reheat_temp_c
        v_rh = max(v_min, v_heat)
        t_rh_zone = (
            zone_cool_t_c[i]
            if (q_h <= 0.0 and zone_heat_t_c[i] == 0.0)
            else zone_heat_t_c[i]
        )
        q_rh_load = q_h + rho_std * v_rh * cp_h * max(0.0, t_rh_zone - t_rh_in)
        q_rh_cap = rho_std * v_rh * cp_h * max(0.0, t_rh_out - t_rh_in)
        q_rh = min(q_rh_load, q_rh_cap)
        z_rh.append(q_rh)

    sys_v = sum(z_max)
    m_sys_max = sys_v * rho_std
    fan_p_max = sys_v * spec.fan.delta_p_pa / spec.fan.total_eff
    fan_q_des = fan_p_max * (
        spec.fan.motor_eff + (1.0 - spec.fan.motor_eff) * spec.fan.motor_in_air_frac
    )

    cp_hm = psy_cp_air_fn_w(sys_heat_w_mix)
    central_heat_cap = max(
        0.0,
        rho_std * sum(z_min) * cp_hm * (spec.central_heat_setpoint_c - sys_heat_t_mix_c),
    )

    dx_hi_cap = dx_hi_flow = dx_hi_shr = 0.0
    dx_lo_cap = dx_lo_flow = dx_lo_shr = 0.0
    dx_hi_ao = dx_lo_ao = 0.0
    if spec.dx_coil is not None and sys_v > 0.0:
        dx_hi_flow = sys_v
        h_mix = psy_h_fn_tdb_w(sys_cool_t_mix_c, sys_cool_w_mix)
        h_sup = psy_h_fn_tdb_w(spec.cool_supply_min_c, sys_cool_w_sup)
        twb_mix = psy_twb_fn_tdb_w_pb(sys_cool_t_mix_c, sys_cool_w_mix, pb_pa)
        cap_mod = eval_biquadratic(spec.dx_coil.cap_ft, twb_mix, sys_cool_t_out_c)
        q_peak = rho_std * sys_v * max(0.0, h_mix - h_sup) + fan_q_des
        dx_hi_cap = q_peak / max(cap_mod, 0.01)
        fcr = dx_hi_flow / max(dx_hi_cap, 1.0)
        if fcr < DX_FLOW_CAP_MIN:
            dx_hi_cap = dx_hi_flow / DX_FLOW_CAP_MIN
        elif fcr > DX_FLOW_CAP_MAX:
            dx_hi_cap = dx_hi_flow / DX_FLOW_CAP_MAX
        dx_hi_shr = calc_dx_rated_shr(dx_hi_flow, dx_hi_cap)
        dx_lo_flow = dx_hi_flow * DX_LOW_SPEED_RATIO
        dx_lo_cap = dx_hi_cap * DX_LOW_SPEED_RATIO
        dx_lo_shr = dx_hi_shr
        dx_hi_ao = dx_calc_rated_ao(dx_hi_cap, dx_hi_shr, dx_hi_flow)
        dx_lo_ao = dx_calc_rated_ao(dx_lo_cap, dx_lo_shr, dx_lo_flow)

    hw_flow = hw_pump_w = boiler_cap = 0.0
    if spec.boiler is not None:
        dt_hw = spec.boiler.loop_delta_t_c
        hw_cap_sum = central_heat_cap
        for z, q_rh in zip(spec.zones, z_rh):
            if z.reheat_type.upper() == "HOTWATER":
                hw_cap_sum += q_rh
        hw_flow = hw_cap_sum / (hw_cp_exit * hw_rho_exit * dt_hw)
        boiler_cap = hw_cap_sum * spec.boiler.sizing_factor
        hw_pump_w = (
            spec.boiler.pump_head_pa
            * hw_flow
            * PUMP_SHAFT_PER_FLOW_HEAD
            / spec.boiler.pump_motor_eff
        )

    chw_cap = chw_flow = chw_pump_w = chiller_cap = 0.0
    cond_flow = cond_pump_w = 0.0
    tw_hi_w = tw_lo_w = tw_hi_ua = tw_lo_ua = tw_free_ua = 0.0
    tw_hi_air = tw_lo_air = tw_free_air = 0.0
    chw_ao = 0.0
    chw_ua = 0.0
    chw_ma_des = 0.0
    if spec.chiller is not None and sys_v > 0.0:
        w_out_des = min(sys_cool_w_mix, sys_cool_w_sup)
        h_mix = psy_h_fn_tdb_w(sys_cool_t_mix_c, sys_cool_w_mix)
        t_out_des = spec.cool_supply_min_c - (
            fan_q_des / (max(m_sys_max, SMALL_FLOW_KG_S) * psy_cp_air_fn_w(w_out_des))
        )
        h_sup = psy_h_fn_tdb_w(t_out_des, w_out_des)
        chw_cap = rho_std * sys_v * max(0.0, h_mix - h_sup)
        chw_ma_des = rho_std * sys_v
        chw_ua = calc_chw_coil_ua(
            sys_cool_t_mix_c, sys_cool_w_mix, t_out_des, w_out_des,
            chw_cap, spec.chiller.chw_exit_temp_c, spec.chiller.chw_delta_t_c,
        )
        chw_ao = calc_coil_ao_from_states(
            sys_cool_t_mix_c, sys_cool_w_mix, t_out_des, w_out_des,
            sys_v, STD_PRESSURE_PA,
        )
        cp_chw = water_cp_j_kg_k(spec.chiller.chw_exit_temp_c)
        chw_flow = chw_cap / (cp_chw * WATER_RHO_REF * spec.chiller.chw_delta_t_c)
        chiller_cap = (
            cp_chw * WATER_RHO_REF * spec.chiller.chw_delta_t_c
            * chw_flow * spec.chiller.sizing_factor
        )
        chw_pump_w = (
            spec.chiller.chw_pump_head_pa
            * chw_flow
            * PUMP_SHAFT_PER_FLOW_HEAD
            / spec.chiller.chw_pump_motor_eff
        )
        q_rej_des = chiller_cap * (1.0 + 1.0 / spec.chiller.nominal_cop)
        cp_cnd = water_cp_j_kg_k(spec.chiller.cond_exit_temp_c)
        cond_flow = q_rej_des / (cp_cnd * WATER_RHO_REF * spec.chiller.cond_delta_t_c)
        cond_pump_w = (
            spec.chiller.cond_pump_head_pa
            * cond_flow
            * PUMP_SHAFT_PER_FLOW_HEAD
            / spec.chiller.cond_pump_motor_eff
        )
        q_tower_nom = cp_cnd * TOWER_RHO_STD * cond_flow * spec.chiller.cond_delta_t_c
        tw_hi_w = TOWER_FAN_POWER_PER_W * q_tower_nom * spec.chiller.tower_sizing_factor
        tw_lo_w = tw_hi_w * 0.16
        tw_hi_air = tw_hi_w / 377.84
        tw_lo_air = tw_hi_air * 0.5
        tw_free_air = tw_hi_air * 0.1
        tw_hi_ua = _size_tower_ua(
            cond_flow,
            tw_hi_air,
            spec.chiller.cond_exit_temp_c,
            spec.chiller.cond_delta_t_c,
            pb_pa,
        )
        tw_lo_ua = tw_hi_ua * 0.6
        tw_free_ua = tw_hi_ua * 0.1

    return VavSizes(
        zone_max_flow_m3_s=tuple(z_max),
        zone_min_flow_m3_s=tuple(z_min),
        zone_reheat_cap_w=tuple(z_rh),
        zone_oa_design_m3_s=tuple(z_oa),
        sys_max_flow_m3_s=sys_v,
        sys_min_oa_m3_s=design_oa_m3_s,
        fan_max_power_w=fan_p_max,
        central_heat_cap_w=central_heat_cap,
        dx_high_cap_w=dx_hi_cap,
        dx_high_flow_m3_s=dx_hi_flow,
        dx_high_shr=dx_hi_shr,
        dx_low_cap_w=dx_lo_cap,
        dx_low_flow_m3_s=dx_lo_flow,
        dx_low_shr=dx_lo_shr,
        dx_high_ao=dx_hi_ao,
        dx_low_ao=dx_lo_ao,
        hw_flow_m3_s=hw_flow,
        hw_pump_power_w=hw_pump_w,
        boiler_cap_w=boiler_cap,
        chw_coil_cap_w=chw_cap,
        chw_flow_m3_s=chw_flow,
        chw_pump_power_w=chw_pump_w,
        chiller_cap_w=chiller_cap,
        cond_flow_m3_s=cond_flow,
        cond_pump_power_w=cond_pump_w,
        tower_high_fan_w=tw_hi_w,
        tower_low_fan_w=tw_lo_w,
        tower_high_ua_w_k=tw_hi_ua,
        tower_low_ua_w_k=tw_lo_ua,
        tower_free_ua_w_k=tw_free_ua,
        tower_high_air_m3_s=tw_hi_air,
        tower_low_air_m3_s=tw_lo_air,
        tower_free_air_m3_s=tw_free_air,
        chw_ao=chw_ao,
        chw_ua_w_k=chw_ua,
        chw_ma_des_kg_s=chw_ma_des,
    )


def _tower_outlet_temp(
    t_w_in_c: float,
    m_w_kg_s: float,
    t_air_wb_c: float,
    m_air_kg_s: float,
    ua_w_k: float,
    pb_pa: float,
    w_air_in: float | None = None,
) -> float:
    """Compute Merkel counterflow tower outlet water temperature [C] per eq. 16.17-16.27."""
    if m_w_kg_s <= SMALL_FLOW_KG_S or m_air_kg_s <= SMALL_FLOW_KG_S or ua_w_k <= 0.0:
        return t_w_in_c
    if t_w_in_c <= t_air_wb_c:
        return t_w_in_c
    t_ref_w = 0.5 * (t_w_in_c + max(t_air_wb_c, t_w_in_c - 5.6))
    cp_w = water_cp_j_kg_k(t_ref_w)
    c_w = m_w_kg_s * cp_w
    w_wb_in = psy_w_fn_tdp_pb(t_air_wb_c, pb_pa)
    cp_a = psy_cp_air_fn_w(w_wb_in if w_air_in is None else w_air_in)
    h_in = psy_h_fn_tdb_w(t_air_wb_c, w_wb_in)
    t_wb_out = min(t_w_in_c, t_air_wb_c + 5.0)
    q_tot = 0.0
    for _ in range(30):
        dt_wb = max(t_wb_out - t_air_wb_c, 1.0e-4)
        h_out = psy_h_fn_tdb_w(t_wb_out, psy_w_fn_tdp_pb(t_wb_out, pb_pa))
        cp_e = max(100.0, (h_out - h_in) / dt_wb)
        ua_e = ua_w_k * cp_e / cp_a
        c_a = m_air_kg_s * cp_e
        c_min = min(c_w, c_a)
        c_max = max(c_w, c_a)
        cr = c_min / c_max
        ntu = ua_e / c_min
        if cr < 0.9999:
            ex = math.exp(-ntu * (1.0 - cr))
            eff = (1.0 - ex) / (1.0 - cr * ex)
        else:
            eff = ntu / (1.0 + ntu)
        q_tot = eff * c_min * (t_w_in_c - t_air_wb_c)
        t_wb_new = t_air_wb_c + q_tot / c_a
        if abs(t_wb_new - t_wb_out) < 1.0e-4:
            return clamp(t_w_in_c - q_tot / c_w, t_air_wb_c, t_w_in_c)
        t_wb_out = 0.5 * (
            t_wb_out + clamp(t_wb_new, t_air_wb_c + 1.0e-3, t_w_in_c)
        )
    return clamp(t_w_in_c - q_tot / c_w, t_air_wb_c, t_w_in_c)


def _size_tower_ua(
    cond_flow_m3_s: float,
    air_flow_m3_s: float,
    t_out_des_c: float,
    dt_des_c: float,
    pb_pa: float = STD_PRESSURE_PA,
) -> float:
    """Invert Merkel tower model to size design UA [W/K] per Eng. Ref. 10.7.24.4."""
    t_in = t_out_des_c + dt_des_c
    t_wb_des = 25.6
    w_a = psy_w_fn_tdb_twb_pb(35.0, t_wb_des, pb_pa)
    rho_a = psy_rho_air_fn_pb_tdb_w(pb_pa, 35.0, w_a)
    m_w = cond_flow_m3_s * TOWER_RHO_STD
    m_a = air_flow_m3_s * rho_a
    lo = 1.0
    hi = 5.0e6
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if _tower_outlet_temp(t_in, m_w, t_wb_des, m_a, mid, pb_pa, w_a) > t_out_des_c:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def calc_coil_ao_from_states(
    t_in_c: float,
    w_in: float,
    t_out_c: float,
    w_out: float,
    flow_m3_s: float,
    pb_pa: float,
) -> float:
    """Compute wet-coil Ao [kg/s] from design inlet and outlet moist air states."""
    rho_in = psy_rho_air_fn_pb_tdb_w(pb_pa, t_in_c, w_in)
    m_air = flow_m3_s * rho_in
    dt = t_in_c - t_out_c
    if m_air <= SMALL_FLOW_KG_S or dt <= SMALL_TEMP_DIFF_K or w_in - w_out <= 1.0e-7:
        return 0.0
    h_in = psy_h_fn_tdb_w(t_in_c, w_in)
    h_out = psy_h_fn_tdb_w(t_out_c, w_out)
    slope_rated = (w_in - w_out) / dt
    t_dp_in = psy_tdp_fn_w_pb(w_in, pb_pa)
    hi = min(t_out_c, t_dp_in)
    lo = -30.0
    f_hi = (w_in - psy_w_fn_tdp_pb(hi, pb_pa)) / max(t_in_c - hi, 1.0e-6) - slope_rated
    f_lo = (w_in - psy_w_fn_tdp_pb(lo, pb_pa)) / max(t_in_c - lo, 1.0e-6) - slope_rated
    if f_hi >= 0.0:
        t_adp = hi
    elif f_lo <= 0.0:
        t_adp = lo
    else:
        for _ in range(44):
            mid = 0.5 * (lo + hi)
            fm = (
                w_in - psy_w_fn_tdp_pb(mid, pb_pa)
            ) / max(t_in_c - mid, 1.0e-6) - slope_rated
            if fm > 0.0:
                lo = mid
            else:
                hi = mid
        t_adp = 0.5 * (lo + hi)
    h_adp = psy_h_fn_tdb_w(t_adp, psy_w_fn_tdp_pb(t_adp, pb_pa))
    den = h_in - h_adp
    if den <= 1.0:
        return 0.0
    bf = (h_out - h_adp) / den
    if bf <= 1.0e-6 or bf >= 0.999999:
        return 0.0
    return -m_air * math.log(bf)


def calc_chw_coil_ua(
    t_in_c: float,
    w_in: float,
    t_out_c: float,
    w_out: float,
    q_des_w: float,
    t_chw_in_c: float,
    chw_delta_t_c: float,
) -> float:
    """Compute CHW coil UA [W/K] per Engineering Reference eq. 15.27-15.29."""
    if q_des_w <= 0.0:
        return 0.0
    t_chw_out = t_chw_in_c + chw_delta_t_c
    cp_d = psy_cp_air_fn_w(w_in)
    if w_in - w_out <= 1.0e-6:
        d1 = t_in_c - t_chw_out
        d2 = t_out_c - t_chw_in_c
        if d1 > 0.0 and d2 > 0.0 and abs(d1 - d2) > 0.01:
            dtlm = (d1 - d2) / math.log(d1 / d2)
        else:
            dtlm = max(0.5 * (d1 + d2), 1.0)
        return q_des_w / dtlm
    hi = psy_h_fn_tdb_w(t_in_c, w_in)
    ho = psy_h_fn_tdb_w(t_out_c, w_out)
    hwi = psy_h_fn_tdb_w(t_chw_in_c, psy_w_fn_tdp_pb(t_chw_in_c, STD_PRESSURE_PA))
    hwo = psy_h_fn_tdb_w(t_chw_out, psy_w_fn_tdp_pb(t_chw_out, STD_PRESSURE_PA))
    d1 = hi - hwo
    d2 = ho - hwi
    if d1 > 0.0 and d2 > 0.0 and abs(d1 - d2) > 1.0:
        dhlm = (d1 - d2) / math.log(d1 / d2)
    else:
        dhlm = max(0.5 * (d1 + d2), 100.0)
    return cp_d * (q_des_w / dhlm)


def chw_cooling_coil_step(
    m_air_kg_s: float,
    t_in_c: float,
    w_in: float,
    t_sp_c: float,
    t_chw_in_c: float,
    chw_cap_w: float,
    chw_ua_w_k: float,
    chw_ma_des_kg_s: float,
    pb_pa: float,
    dt_in_k: float | None = None,
    tol_k: float = SMALL_TEMP_DIFF_K,
) -> tuple[float, float, float, float]:
    """Compute CHW coil (t_out, w_out, q_tot_w, q_sens_w) per eq. 15.27-15.51."""
    if dt_in_k is None:
        dt_in_k = t_in_c - t_sp_c
        if t_in_c <= t_sp_c + tol_k:
            return t_in_c, w_in, 0.0, 0.0
    elif dt_in_k <= tol_k:
        return t_in_c, w_in, 0.0, 0.0
    if m_air_kg_s <= SMALL_FLOW_KG_S:
        return t_in_c, w_in, 0.0, 0.0
    t_target = max(t_sp_c, t_chw_in_c + 0.5)
    drop_k = dt_in_k if t_target == t_sp_c else t_in_c - t_target
    cp_in = psy_cp_air_fn_w(w_in)
    h_in = psy_h_fn_tdb_w(t_in_c, w_in)
    if chw_ua_w_k <= 0.0 or chw_ma_des_kg_s <= SMALL_FLOW_KG_S:
        w_out = min(w_in, psy_w_fn_tdp_pb(t_target, pb_pa))
        h_out = psy_h_fn_tdb_w(t_target, w_out)
        q_tot = max(0.0, m_air_kg_s * (h_in - h_out))
        return t_target, w_out, q_tot, m_air_kg_s * cp_in * drop_k
    ua_ext_d = chw_ua_w_k * (1.0 + 1.0 / 3.3)
    ua_int_d = 3.3 * ua_ext_d
    ua_e = ua_ext_d * ((m_air_kg_s / chw_ma_des_kg_s) ** 0.8)
    t_dp = psy_tdp_fn_w_pb(w_in, pb_pa)
    q_ref = chw_cap_w if chw_cap_w > 0.0 else m_air_kg_s * cp_in * 15.0
    q_tot = m_air_kg_s * cp_in * drop_k
    w_out = w_in
    for _ in range(3):
        f_q = clamp(q_tot / max(q_ref, 1.0), 0.05, 1.5)
        ua_i = ua_int_d * (f_q ** 0.8)
        ua_eff = 1.0 / (1.0 / ua_e + 1.0 / ua_i)
        bf = math.exp(-ua_eff / (m_air_kg_s * cp_in))
        om = 1.0 - bf
        if om <= 1.0e-6:
            return t_in_c, w_in, 0.0, 0.0
        t_cond = (t_target - t_in_c * bf) / om
        if t_cond >= t_dp:
            q_tot = m_air_kg_s * cp_in * drop_k
            w_out = w_in
        else:
            t_c = max(t_cond, t_chw_in_c)
            h_c = psy_h_fn_tdb_w(t_c, psy_w_fn_tdp_pb(t_c, pb_pa))
            h_out = h_in - om * (h_in - h_c)
            q_tot = max(0.0, m_air_kg_s * (h_in - h_out))
            w_out = clamp(psy_w_fn_tdb_h(t_target, h_out), 1.0e-5, w_in)
    q_sens = m_air_kg_s * cp_in * drop_k
    return t_target, w_out, q_tot, q_sens


def chiller_eir_step(
    q_load_w: float,
    t_chw_out_sp_c: float,
    t_cond_in_c: float,
    chiller: ChillerSpec,
    chiller_cap_w: float,
) -> tuple[float, float, float, float]:
    """Compute EIR chiller (q_evap_w, elec_w, q_cond_w, plr) per eq. 14.234-14.239."""
    if q_load_w <= 0.0 or chiller_cap_w <= 0.0:
        return 0.0, 0.0, 0.0, 0.0
    t_evap = max(t_chw_out_sp_c, chiller.lower_temp_limit_c)
    q_avail = chiller_cap_w * eval_biquadratic(chiller.cap_ft, t_evap, t_cond_in_c)
    if q_avail <= 0.0:
        return 0.0, 0.0, 0.0, 0.0
    q_evap = min(q_load_w, q_avail * chiller.max_plr)
    plr_raw = clamp(q_evap / q_avail, 0.0, chiller.max_plr)
    if chiller.min_plr > 0.0 and plr_raw < chiller.min_plr:
        cyc = clamp(plr_raw / chiller.min_plr, 0.0, 1.0)
        plr = max(chiller.min_plr, chiller.min_unload_ratio)
    else:
        cyc = 1.0
        plr = max(plr_raw, chiller.min_unload_ratio)
    eir = (
        (1.0 / chiller.nominal_cop)
        * eval_biquadratic(chiller.eir_ft, t_evap, t_cond_in_c)
        * eval_quadratic(chiller.eir_fplr, plr)
    )
    elec_w = max(0.0, q_avail * eir * cyc)
    q_cond = q_evap + elec_w
    return q_evap, elec_w, q_cond, plr * cyc


def cooling_tower_two_speed_step(
    q_rej_w: float,
    m_w_kg_s: float,
    t_cond_sp_c: float,
    t_oa_db_c: float,
    t_oa_wb_c: float,
    pb_pa: float,
    sizes: VavSizes,
) -> tuple[float, float]:
    """Compute two-speed cooling tower (t_w_out_c, fan_w) per eq. 16.38-16.41."""
    if q_rej_w <= 0.0 or m_w_kg_s <= SMALL_FLOW_KG_S:
        return t_cond_sp_c, 0.0
    cp_w = water_cp_j_kg_k(t_cond_sp_c)
    t_w_in = t_cond_sp_c + q_rej_w / (m_w_kg_s * cp_w)
    w_oa = psy_w_fn_tdb_twb_pb(t_oa_db_c, t_oa_wb_c, pb_pa)
    rho_a = psy_rho_air_fn_pb_tdb_w(pb_pa, t_oa_db_c, w_oa)
    t_free = _tower_outlet_temp(
        t_w_in, m_w_kg_s, t_oa_wb_c, sizes.tower_free_air_m3_s * rho_a,
        sizes.tower_free_ua_w_k, pb_pa, w_oa,
    )
    if t_free <= t_cond_sp_c:
        return max(t_cond_sp_c, t_free), 0.0
    t_lo = _tower_outlet_temp(
        t_w_in, m_w_kg_s, t_oa_wb_c, sizes.tower_low_air_m3_s * rho_a,
        sizes.tower_low_ua_w_k, pb_pa, w_oa,
    )
    if t_lo <= t_cond_sp_c:
        f_lo = clamp((t_free - t_cond_sp_c) / max(t_free - t_lo, 1.0e-4), 0.0, 1.0)
        return t_cond_sp_c, f_lo * sizes.tower_low_fan_w
    t_hi = _tower_outlet_temp(
        t_w_in, m_w_kg_s, t_oa_wb_c, sizes.tower_high_air_m3_s * rho_a,
        sizes.tower_high_ua_w_k, pb_pa, w_oa,
    )
    if t_hi <= t_cond_sp_c:
        f_hi = clamp((t_lo - t_cond_sp_c) / max(t_lo - t_hi, 1.0e-4), 0.0, 1.0)
        fan_w = (1.0 - f_hi) * sizes.tower_low_fan_w + f_hi * sizes.tower_high_fan_w
        return t_cond_sp_c, fan_w
    return t_hi, sizes.tower_high_fan_w


def simulate_vav_step(
    spec: VavSystemSpec,
    sizes: VavSizes,
    zone_q_cool_pred_w: Sequence[float],
    zone_q_heat_pred_w: Sequence[float],
    zone_t_c: Sequence[float],
    zone_w: Sequence[float],
    zone_oa_m3_s: Sequence[float],
    t_oa_c: float,
    w_oa: float,
    t_oa_wb_c: float,
    pb_pa: float,
    t_sup_prev_c: float,
    w_sup_prev: float,
    t_cond_prev_c: float,
    ep_coil_tol: bool = True,
) -> dict[str, float]:
    """Run one time step of the full VAV air loop, CHW plant, tower, and HW plant."""
    rho_std = psy_rho_air_fn_pb_tdb_w(pb_pa, 20.0, 0.0)
    z_m_max = [v * rho_std for v in sizes.zone_max_flow_m3_s]
    z_m_min = [v * rho_std for v in sizes.zone_min_flow_m3_s]
    m_sys_max = sum(z_m_max)

    m_zones: list[float] = []
    q_rh_req: list[float] = []
    for i in range(len(spec.zones)):
        m_z, _, q_rh = zone_air_flow_step(
            zone_q_cool_pred_w[i],
            zone_q_heat_pred_w[i],
            zone_t_c[i],
            t_sup_prev_c,
            w_sup_prev,
            z_m_max[i],
            z_m_min[i],
        )
        m_zones.append(m_z)
        q_rh_req.append(q_rh)

    m_sys = sum(m_zones)
    if m_sys <= SMALL_FLOW_KG_S:
        return {
            "m_sys": 0.0,
            "m_oa": 0.0,
            "econ": 0.0,
            "t_sup": t_sup_prev_c,
            "w_sup": w_sup_prev,
            "t_cond": t_cond_prev_c,
            "fan_w": 0.0,
            "cc_tot_w": 0.0,
            "cc_sens_w": 0.0,
            "chiller_w": 0.0,
            "tower_w": 0.0,
            "chw_pump_w": 0.0,
            "cnd_pump_w": 0.0,
            "hw_pump_w": 0.0,
            "boiler_heat_w": 0.0,
            "boiler_gas_w": 0.0,
            "reheat_hw_w": 0.0,
            "central_heat_w": 0.0,
        }

    t_ret = sum(m * t for m, t in zip(m_zones, zone_t_c)) / m_sys
    w_ret = sum(m * w for m, w in zip(m_zones, zone_w)) / m_sys
    t_sup_sp = warmest_supply_temp_step(
        zone_q_cool_pred_w,
        zone_t_c,
        z_m_max,
        w_sup_prev,
        spec.cool_supply_min_c,
        spec.cool_supply_max_c,
    )
    dt_fan = vav_fan_temp_rise_c(m_sys, m_sys_max, w_ret, pb_pa, spec.fan)
    t_cc_sp = t_sup_sp - dt_fan

    m_oa_des = sum(zone_oa_m3_s) * rho_std
    m_oa, econ_on, t_mix, w_mix = outdoor_air_and_mixed_air_step(
        m_sys,
        m_sys_max,
        m_oa_des,
        t_ret,
        w_ret,
        t_oa_c,
        w_oa,
        t_cc_sp,
        spec.oa_control_type.upper() == "PROPORTIONALMINIMUM",
        spec.economizer_type.upper() == "DIFFERENTIALDRYBULB",
    )

    assert spec.chiller is not None
    dt_res = None
    tol_k = SMALL_TEMP_DIFF_K
    if ep_coil_tol and m_sys > SMALL_FLOW_KG_S:
        x_min = minimum_oa_flow(
            m_sys, m_sys_max, m_oa_des, spec.oa_control_type.upper() == "PROPORTIONALMINIMUM"
        ) / m_sys
        x_oa, dt_res = economizer_enthalpy_mix(
            x_min, t_ret, w_ret, t_oa_c, w_oa, t_cc_sp,
            spec.economizer_type.upper() == "DIFFERENTIALDRYBULB",
        )
        m_oa = x_oa * m_sys
        econ_on = 1.0 if x_oa > x_min else 0.0
        t_mix = t_cc_sp + dt_res
        w_mix = x_oa * w_oa + (1.0 - x_oa) * w_ret
        tol_k = coil_controller_tolerance_k(sizes.chw_flow_m3_s)
    t_cc, w_cc, cc_tot, cc_sens = chw_cooling_coil_step(
        m_sys, t_mix, w_mix, t_cc_sp, spec.chiller.chw_exit_temp_c,
        sizes.chw_coil_cap_w, sizes.chw_ua_w_k, sizes.chw_ma_des_kg_s, pb_pa,
        dt_res, tol_k,
    )
    t_hc, q_hc = central_heating_coil_step(
        m_sys, t_cc, w_cc, spec.central_heat_setpoint_c, sizes.central_heat_cap_w
    )
    fan_w, _, t_sup = vav_fan_step(m_sys, m_sys_max, t_hc, w_cc, pb_pa, spec.fan)

    if dt_res is None:
        cool_on = cc_tot > 1.0
    else:
        cool_on = cc_tot >= 4186.0e-9 * max(t_mix - spec.chiller.chw_exit_temp_c, 0.5)
    _, chw_pump_w, chw_pump_heat = pump_constant_speed_step(
        cool_on, sizes.chw_flow_m3_s, sizes.chw_pump_power_w,
        spec.chiller.chw_pump_motor_eff,
    )
    _, cnd_pump_w, _ = pump_constant_speed_step(
        cool_on, sizes.cond_flow_m3_s, sizes.cond_pump_power_w,
        spec.chiller.cond_pump_motor_eff,
    )
    q_evap_req = cc_tot + chw_pump_heat if cool_on else 0.0
    t_cnd_in = t_cond_prev_c if cool_on else spec.chiller.cond_exit_temp_c
    q_evap, chiller_w, q_cond, _ = chiller_eir_step(
        q_evap_req, spec.chiller.chw_exit_temp_c, t_cnd_in,
        spec.chiller, sizes.chiller_cap_w,
    )
    m_cnd = sizes.cond_flow_m3_s * TOWER_RHO_STD
    t_cnd_out, tower_w = cooling_tower_two_speed_step(
        q_cond, m_cnd, spec.chiller.cond_exit_temp_c, t_oa_c, t_oa_wb_c, pb_pa, sizes
    )

    rh_hw = 0.0
    for i, z in enumerate(spec.zones):
        rh_cap = (
            sizes.zone_reheat_cap_w[i]
            if z.reheat_type.upper() == "ELECTRIC"
            else 0.0
        )
        _, q_rh = reheat_coil_step(
            m_zones[i], t_sup, w_cc, q_rh_req[i],
            rh_cap, z.max_reheat_temp_c,
        )
        rh_hw += q_rh

    hw_coil_load = rh_hw + q_hc
    boiler_heat = boiler_gas = hw_pump_w = 0.0
    if spec.boiler is not None:
        _, hw_pump_w, hw_pump_heat = pump_constant_speed_step(
            hw_coil_load > 1.0, sizes.hw_flow_m3_s, sizes.hw_pump_power_w,
            spec.boiler.pump_motor_eff,
        )
        boiler_heat, boiler_gas, _, _ = boiler_step(
            max(0.0, hw_coil_load - hw_pump_heat), spec.boiler, sizes.boiler_cap_w,
            sizes.hw_flow_m3_s, spec.boiler.loop_exit_temp_c,
        )

    return {
        "m_sys": m_sys,
        "m_oa": m_oa,
        "econ": econ_on,
        "t_sup": t_sup,
        "w_sup": w_cc,
        "t_cond": t_cnd_out,
        "fan_w": fan_w,
        "cc_tot_w": cc_tot,
        "cc_sens_w": cc_sens,
        "chiller_w": chiller_w,
        "tower_w": tower_w,
        "chw_pump_w": chw_pump_w,
        "cnd_pump_w": cnd_pump_w,
        "hw_pump_w": hw_pump_w,
        "boiler_heat_w": boiler_heat,
        "boiler_gas_w": boiler_gas,
        "reheat_hw_w": rh_hw,
        "central_heat_w": q_hc,
    }


def simulate_pvav_step(
    spec: VavSystemSpec,
    sizes: VavSizes,
    zone_q_cool_pred_w: Sequence[float],
    zone_q_heat_pred_w: Sequence[float],
    zone_t_c: Sequence[float],
    zone_w: Sequence[float],
    zone_oa_m3_s: Sequence[float],
    t_oa_c: float,
    w_oa: float,
    pb_pa: float,
    t_sup_prev_c: float,
    w_sup_prev: float,
) -> dict[str, float]:
    """Run one time step of the full PackagedVAV air loop and HW plant."""
    rho_std = psy_rho_air_fn_pb_tdb_w(pb_pa, 20.0, 0.0)
    z_m_max = [v * rho_std for v in sizes.zone_max_flow_m3_s]
    z_m_min = [v * rho_std for v in sizes.zone_min_flow_m3_s]
    m_sys_max = sum(z_m_max)

    m_zones: list[float] = []
    q_rh_req: list[float] = []
    for i in range(len(spec.zones)):
        m_z, _, q_rh = zone_air_flow_step(
            zone_q_cool_pred_w[i],
            zone_q_heat_pred_w[i],
            zone_t_c[i],
            t_sup_prev_c,
            w_sup_prev,
            z_m_max[i],
            z_m_min[i],
        )
        m_zones.append(m_z)
        q_rh_req.append(q_rh)

    m_sys = sum(m_zones)
    if m_sys <= SMALL_FLOW_KG_S:
        return {
            "m_sys": 0.0,
            "m_oa": 0.0,
            "econ": 0.0,
            "t_sup": t_sup_prev_c,
            "w_sup": w_sup_prev,
            "fan_w": 0.0,
            "dx_elec_w": 0.0,
            "dx_tot_w": 0.0,
            "dx_sens_w": 0.0,
            "dx_rtf": 0.0,
            "central_heat_w": 0.0,
            "reheat_elec_w": 0.0,
            "reheat_hw_w": 0.0,
            "boiler_heat_w": 0.0,
            "boiler_gas_w": 0.0,
            "pump_w": 0.0,
        }

    t_ret = sum(m * t for m, t in zip(m_zones, zone_t_c)) / m_sys
    w_ret = sum(m * w for m, w in zip(m_zones, zone_w)) / m_sys
    t_sup_sp = warmest_supply_temp_step(
        zone_q_cool_pred_w,
        zone_t_c,
        z_m_max,
        w_sup_prev,
        spec.cool_supply_min_c,
        spec.cool_supply_max_c,
    )
    dt_fan = vav_fan_temp_rise_c(m_sys, m_sys_max, w_ret, pb_pa, spec.fan)
    t_cc_sp = t_sup_sp - dt_fan

    m_oa_des = sum(zone_oa_m3_s) * rho_std
    m_oa, econ_on, t_mix, w_mix = outdoor_air_and_mixed_air_step(
        m_sys,
        m_sys_max,
        m_oa_des,
        t_ret,
        w_ret,
        t_oa_c,
        w_oa,
        t_cc_sp,
        spec.oa_control_type.upper() == "PROPORTIONALMINIMUM",
        spec.economizer_type.upper() == "DIFFERENTIALDRYBULB",
    )

    assert spec.dx_coil is not None
    t_cc, w_cc, dx_tot, dx_sens, dx_elec, dx_rtf = dx_two_speed_coil_step(
        m_sys, t_mix, w_mix, t_oa_c, t_cc_sp, pb_pa, spec.dx_coil, sizes
    )
    t_hc, q_hc = central_heating_coil_step(
        m_sys, t_cc, w_cc, spec.central_heat_setpoint_c, sizes.central_heat_cap_w
    )
    fan_w, _, t_sup = vav_fan_step(m_sys, m_sys_max, t_hc, w_cc, pb_pa, spec.fan)

    rh_elec = 0.0
    rh_hw = 0.0
    for i, z in enumerate(spec.zones):
        rh_cap = (
            sizes.zone_reheat_cap_w[i]
            if z.reheat_type.upper() == "ELECTRIC"
            else 0.0
        )
        _, q_rh = reheat_coil_step(
            m_zones[i],
            t_sup,
            w_cc,
            q_rh_req[i],
            rh_cap,
            z.max_reheat_temp_c,
        )
        if z.reheat_type.upper() == "ELECTRIC":
            rh_elec += q_rh
        else:
            rh_hw += q_rh

    hw_coil_load = rh_hw
    if spec.central_heating_type.upper() == "HOTWATER":
        hw_coil_load += q_hc
    else:
        rh_elec += q_hc

    boiler_heat = boiler_gas = pump_w = 0.0
    if spec.boiler is not None:
        _, pump_w, pump_heat = pump_constant_speed_step(
            hw_coil_load > 1.0,
            sizes.hw_flow_m3_s,
            sizes.hw_pump_power_w,
            spec.boiler.pump_motor_eff,
        )
        q_boiler_req = max(0.0, hw_coil_load - pump_heat)
        boiler_heat, boiler_gas, _, _ = boiler_step(
            q_boiler_req,
            spec.boiler,
            sizes.boiler_cap_w,
            sizes.hw_flow_m3_s,
            spec.boiler.loop_exit_temp_c,
        )

    return {
        "m_sys": m_sys,
        "m_oa": m_oa,
        "econ": econ_on,
        "t_sup": t_sup,
        "w_sup": w_cc,
        "fan_w": fan_w,
        "dx_elec_w": dx_elec,
        "dx_tot_w": dx_tot,
        "dx_sens_w": dx_sens,
        "dx_rtf": dx_rtf,
        "central_heat_w": q_hc,
        "reheat_elec_w": rh_elec,
        "reheat_hw_w": rh_hw,
        "boiler_heat_w": boiler_heat,
        "boiler_gas_w": boiler_gas,
        "pump_w": pump_w,
    }


VAV_PARAM_COUNT = 155


def _curve_values(curve: object) -> list[float]:
    if isinstance(curve, CurveBiquadratic):
        return [
            curve.c1, curve.c2, curve.c3, curve.c4, curve.c5, curve.c6,
            curve.min_x, curve.max_x, curve.min_y, curve.max_y,
        ]
    if isinstance(curve, CurveQuartic):
        return [curve.c1, curve.c2, curve.c3, curve.c4, curve.c5, curve.min_x, curve.max_x]
    if isinstance(curve, CurveCubic):
        return [curve.c1, curve.c2, curve.c3, curve.c4, curve.min_x, curve.max_x]
    return [curve.c1, curve.c2, curve.c3, curve.min_x, curve.max_x]


def vav_params(spec: VavSystemSpec, sizes: VavSizes, ep_coil_tol: bool = True) -> list[float]:
    """Pack one sized air system for ``backends/kernel/us_vav.h`` (indices ``US_VAV_*``)."""
    p = [0.0] * VAV_PARAM_COUNT

    def put(start: int, *values: float) -> None:
        p[start : start + len(values)] = [float(v) for v in values]

    fan = spec.fan
    is_dx = spec.dx_coil is not None
    put(
        0,
        is_dx,
        spec.system_type == "PackagedVAV" and spec.central_heating_type.upper() != "HOTWATER",
        spec.oa_control_type.upper() == "PROPORTIONALMINIMUM",
        spec.economizer_type.upper() == "DIFFERENTIALDRYBULB",
        spec.cool_supply_min_c,
        spec.cool_supply_max_c,
        spec.central_heat_setpoint_c,
    )
    put(8, fan.motor_eff, fan.motor_in_air_frac, fan.min_flow_frac, *_curve_values(fan.plr_curve))
    put(18, sizes.fan_max_power_w, sizes.central_heat_cap_w)
    b = spec.boiler
    if b is not None:
        put(
            20,
            1.0,
            sizes.boiler_cap_w,
            sizes.hw_flow_m3_s,
            sizes.hw_pump_power_w,
            b.pump_motor_eff,
            b.nominal_eff,
            isinstance(b.eff_curve, CurveBiquadratic),
            b.temp_mode == "EnteringBoiler",
            b.loop_exit_temp_c,
            b.upper_temp_c,
            b.max_plr,
            *_curve_values(b.eff_curve),
        )
    c = spec.chiller
    if c is not None:
        put(
            41,
            sizes.chiller_cap_w,
            c.nominal_cop,
            c.max_plr,
            c.min_plr,
            c.min_unload_ratio,
            c.lower_temp_limit_c,
            c.chw_exit_temp_c,
            sizes.chw_pump_power_w,
            c.chw_pump_motor_eff,
            sizes.cond_flow_m3_s,
            sizes.cond_pump_power_w,
            c.cond_exit_temp_c,
            *_curve_values(c.cap_ft),
            *_curve_values(c.eir_ft),
            *_curve_values(c.eir_fplr),
        )
        put(
            78,
            sizes.tower_free_air_m3_s,
            sizes.tower_free_ua_w_k,
            sizes.tower_low_air_m3_s,
            sizes.tower_low_ua_w_k,
            sizes.tower_high_air_m3_s,
            sizes.tower_high_ua_w_k,
            sizes.tower_low_fan_w,
            sizes.tower_high_fan_w,
            sizes.chw_coil_cap_w,
            sizes.chw_ua_w_k,
            sizes.chw_ma_des_kg_s,
        )
    dx = spec.dx_coil
    if dx is not None:
        put(
            89,
            sizes.dx_high_cap_w,
            dx.high_cop,
            sizes.dx_high_flow_m3_s,
            sizes.dx_high_ao,
            sizes.dx_low_cap_w,
            dx.low_cop,
            sizes.dx_low_flow_m3_s,
            sizes.dx_low_ao,
            *_curve_values(dx.cap_ft),
            *_curve_values(dx.cap_ff),
            *_curve_values(dx.eir_ft),
            *_curve_values(dx.eir_ff),
            *_curve_values(dx.plf_fplr),
            *_curve_values(dx.low_cap_ft),
            *_curve_values(dx.low_eir_ft),
        )
    elif ep_coil_tol:
        put(154, coil_controller_tolerance_k(sizes.chw_flow_m3_s))
    return p


def size_from_zone_peaks(
    spec: VavSystemSpec,
    cool: Sequence[Sequence[float]],
    heat: Sequence[Sequence[float]],
    oa_m3_s: Sequence[float],
    pb_pa: float,
    supply_w: float = 0.008,
) -> VavSizes:
    """Size one air system from per-zone peak records of the sizing pass.

    ``cool`` and ``heat`` hold, per zone of ``spec.zones``, the design load [W] with
    its sizing factor, zone temperature, zone humidity ratio, outdoor temperature
    and outdoor humidity ratio at that zone's peak. System design mixed air is the
    flow-weighted value of those states (non-coincident system sizing).
    """
    rho = psy_rho_air_fn_pb_tdb_w(pb_pa, 20.0, 0.0)

    def flows(records: Sequence[Sequence[float]], cooling: bool) -> list[float]:
        out = []
        for z, r in zip(spec.zones, records):
            if cooling:
                cp = psy_cp_air_fn_w(r[2])
                dt = max(r[1] - z.cool_design_sat_c, 1.0)
            else:
                cp = psy_cp_air_fn_w(supply_w)
                dt = max(z.heat_design_sat_c - r[1], 1.0)
            out.append(max(r[0], 0.0) / (rho * cp * dt))
        return out

    v_cool = flows(cool, True)
    v_heat = flows(heat, False)
    oa_total = float(sum(oa_m3_s))

    def mixed(records: Sequence[Sequence[float]], weights: Sequence[float]) -> list[float]:
        total = sum(weights)
        if total <= 0.0:
            weights = [1.0] * len(records)
            total = float(len(records))
        t_ret, w_ret, t_out, w_out = (
            sum(w * r[k] for w, r in zip(weights, records)) / total for k in (1, 2, 3, 4)
        )
        frac = clamp(oa_total / total, 0.0, 1.0)
        return [
            frac * t_out + (1.0 - frac) * t_ret,
            frac * w_out + (1.0 - frac) * w_ret,
            t_out,
        ]

    cool_mix = mixed(cool, v_cool)
    heat_mix = mixed(heat, v_heat)
    return size_vav_system(
        spec,
        [r[0] for r in cool],
        [r[0] for r in heat],
        [r[1] for r in cool],
        [r[1] for r in heat],
        [r[2] for r in cool],
        list(oa_m3_s),
        cool_mix[0],
        cool_mix[1],
        cool_mix[2],
        heat_mix[0],
        heat_mix[1],
        supply_w,
        pb_pa,
        oa_total,
    )
