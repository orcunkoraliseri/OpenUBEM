"""Non-HVAC energy end uses and T27 physics scoring for U.S. OpenUBEM builds."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from openubem.gpusim.general_model import _newell_area_and_normal, _parse_vertices
from openubem.gpusim.schedules import (
    compile_schedule_compact_hourly,
    load_schedule_file_hourly,
    resolve_schedule_path,
)
from openubem.gpusim.subset import ParsedIdfObject, parse_expidf
from openubem.gpusim.weather import WeatherSeries

J_TO_KWH: float = 1.0 / 3_600_000.0
MONTH_DAYS: tuple[int, ...] = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
WATER_RHO_KG_M3: float = 1000.0
WATER_CP_J_KG_K: float = 4180.0
WATER_RHO_CP_J_M3_K: float = WATER_RHO_KG_M3 * WATER_CP_J_KG_K
WATER_PROP_RHO_KG_M3: tuple[float, ...] = (
    999.8,
    999.9,
    999.7,
    999.1,
    998.2,
    997.0,
    995.6,
    994.0,
    992.2,
    990.2,
    988.0,
    985.7,
    983.2,
    980.5,
    977.7,
    974.8,
    971.8,
    968.6,
    965.3,
    961.9,
    958.3,
)
WATER_PROP_CP_J_KG_K: tuple[float, ...] = (
    4217.0,
    4198.0,
    4191.0,
    4185.0,
    4181.0,
    4179.0,
    4180.0,
    4180.0,
    4180.0,
    4180.0,
    4181.0,
    4183.0,
    4185.0,
    4188.0,
    4192.0,
    4196.0,
    4200.0,
    4203.0,
    4208.0,
    4213.0,
    4218.0,
)
WATER_INIT_RHO_KG_M3: float = 999.9
MIN_DEADBAND_INPUT_C: float = 0.0001
DEFAULT_DEADBAND_C: float = 0.5
WT_INFINITY_S: float = 99999999.9
DEFAULT_TIMESTEP_SPH: int = 6
DEFAULT_MAINS_TEMP_C: float = 10.0
DEFAULT_ZONE_AMBIENT_C: float = 22.0
DEFAULT_ZONE_RH_PCT: float = 50.0
DEFAULT_WATER_HEATER_MAX_TEMP_C: float = 82.22
ICE_FUSION_J_KG: float = 334_000.0
WATER_VAP_J_KG: float = 2_501_000.0
CASE_R_AIR_M2_K_W: float = 0.3169
EVAP_COND_PUMP_W_PER_W: float = 0.004266
DEFAULT_EVAP_COND_PUMP_W: float = 1000.0
EVAP_COND_CUTOUT_TDB_C: float = 4.0

_ZONE_FIELDS: tuple[str, ...] = (
    "Name",
    "Direction of Relative North",
    "X Origin",
    "Y Origin",
    "Z Origin",
    "Type",
    "Multiplier",
    "Ceiling Height",
    "Volume",
    "Floor Area",
)
_ZONE_IDX: dict[str, int] = {name: i for i, name in enumerate(_ZONE_FIELDS)}

_RACK_FIELDS: tuple[str, ...] = (
    "Name",
    "Heat Rejection Location",
    "Design Compressor Rack COP",
    "Compressor Rack COP Function of Temperature Curve Name",
    "Design Condenser Fan Power",
    "Condenser Fan Power Function of Temperature Curve Name",
    "Condenser Type",
    "Water-Cooled Condenser Inlet Node Name",
    "Water-Cooled Condenser Outlet Node Name",
    "Water-Cooled Loop Flow Type",
    "Water-Cooled Condenser Outlet Temperature Schedule Name",
    "Water-Cooled Condenser Design Flow Rate",
    "Water-Cooled Condenser Maximum Flow Rate",
    "Water-Cooled Condenser Maximum Water Outlet Temperature",
    "Water-Cooled Condenser Minimum Water Inlet Temperature",
    "Evaporative Condenser Availability Schedule Name",
    "Evaporative Condenser Effectiveness",
    "Evaporative Condenser Air Flow Rate",
    "Basin Heater Capacity",
    "Basin Heater Setpoint Temperature",
    "Design Evaporative Condenser Water Pump Power",
    "Evaporative Water Supply Tank Name",
    "Condenser Air Inlet Node Name",
    "End-Use Subcategory",
    "Refrigeration Case Name or WalkIn Name or CaseAndWalkInList Name",
    "Heat Rejection Zone Name",
)
_RACK_IDX: dict[str, int] = {name: i for i, name in enumerate(_RACK_FIELDS)}

_CASE_FIELDS: tuple[str, ...] = (
    "Name",
    "Availability Schedule Name",
    "Zone Name",
    "Rated Ambient Temperature",
    "Rated Ambient Relative Humidity",
    "Rated Total Cooling Capacity per Unit Length",
    "Rated Latent Heat Ratio",
    "Rated Runtime Fraction",
    "Case Length",
    "Case Operating Temperature",
    "Latent Case Credit Curve Type",
    "Latent Case Credit Curve Name",
    "Standard Case Fan Power per Unit Length",
    "Operating Case Fan Power per Unit Length",
    "Standard Case Lighting Power per Unit Length",
    "Installed Case Lighting Power per Unit Length",
    "Case Lighting Schedule Name",
    "Fraction of Lighting Energy to Case",
    "Case Anti-Sweat Heater Power per Unit Length",
    "Minimum Anti-Sweat Heater Power per Unit Length",
    "Anti-Sweat Heater Control Type",
    "Humidity at Zero Anti-Sweat Heater Energy",
    "Case Height",
    "Fraction of Anti-Sweat Heater Energy to Case",
    "Case Defrost Power per Unit Length",
    "Case Defrost Type",
    "Case Defrost Schedule Name",
    "Case Defrost Drip-Down Schedule Name",
    "Defrost Energy Correction Curve Type",
    "Defrost Energy Correction Curve Name",
    "Under Case HVAC Return Air Fraction",
    "Refrigerated Case Restocking Schedule Name",
    "Case Credit Fraction Schedule Name",
    "Design Evaporator Temperature or Brine Inlet Temperature",
)
_CASE_IDX: dict[str, int] = {name: i for i, name in enumerate(_CASE_FIELDS)}

T27_END_USES: tuple[str, ...] = (
    "heating_eui_kwh_m2",
    "cooling_eui_kwh_m2",
    "fans_eui_kwh_m2",
    "pumps_eui_kwh_m2",
    "total_eui_kwh_m2",
)
T27_POOLED_PCT_LIMIT: float = 5.0
T27_SUBGROUP_PCT_LIMIT: float = 10.0
T27_SUBGROUP_MIN_COUNT: int = 30
T27_LOW_EUI_THRESHOLD: float = 1.0
T27_LOW_EUI_ABS_LIMIT: float = 0.5
T27_MEDIAN_PCT_LIMIT: float = 5.0
T27_SAVING_PP_LIMIT: float = 1.0

KEY_EUI_COLUMNS: tuple[str, ...] = (
    "total_eui_kwh_m2",
    "heating_eui_kwh_m2",
    "cooling_eui_kwh_m2",
    "fans_eui_kwh_m2",
    "pumps_eui_kwh_m2",
    "heat_rejection_eui_kwh_m2",
    "lighting_eui_kwh_m2",
    "equipment_eui_kwh_m2",
)

_DOW_MAP: dict[str, int] = {
    "sunday": 0,
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
}


@dataclass(frozen=True)
class OtherEnergyResult:
    """Annual and hourly non-HVAC end-use energy matching ``parser.py``."""

    dhw_elec_kwh: float
    dhw_gas_kwh: float
    dhw_district_kwh: float
    dhw_other_fuel_kwh: float
    dhw_kwh: float
    elevators_elec_kwh: float
    cooking_gas_kwh: float
    cooking_elec_kwh: float
    refrigeration_rack_elec_kwh: float
    refrigeration_lumped_elec_kwh: float
    refrigeration_kwh: float
    general_equip_elec_kwh: float
    other_equip_elec_kwh: float
    equipment_elec_kwh: float
    lighting_elec_kwh: float
    exterior_lighting_elec_kwh: float
    exterior_equipment_elec_kwh: float
    exterior_equipment_gas_kwh: float
    exterior_equipment_other_kwh: float
    humidification_elec_kwh: float
    heat_rejection_elec_kwh: float
    heat_recovery_kwh: float
    generators_kwh: float
    non_hvac_elec_kwh: float
    non_hvac_gas_kwh: float
    non_hvac_district_kwh: float
    non_hvac_total_kwh: float
    hourly_dhw_elec_kwh: np.ndarray = field(repr=False)
    hourly_dhw_gas_kwh: np.ndarray = field(repr=False)
    hourly_dhw_district_kwh: np.ndarray = field(repr=False)
    hourly_elevators_elec_kwh: np.ndarray = field(repr=False)
    hourly_cooking_gas_kwh: np.ndarray = field(repr=False)
    hourly_refrigeration_elec_kwh: np.ndarray = field(repr=False)
    hourly_exterior_lighting_elec_kwh: np.ndarray = field(repr=False)
    hourly_equipment_elec_kwh: np.ndarray = field(repr=False)
    hourly_lighting_elec_kwh: np.ndarray = field(repr=False)
    dhw_by_fuel_kwh: dict[str, float] = field(default_factory=dict)

    def to_eui_dict(self, floor_area_m2: float) -> dict[str, float]:
        """Convert annual non-HVAC kWh totals to EUI (kWh/m2)."""
        area = max(float(floor_area_m2), 1.0e-6)
        ext_eq = (
            self.exterior_equipment_elec_kwh
            + self.exterior_equipment_gas_kwh
            + self.exterior_equipment_other_kwh
        )
        return {
            "lighting_eui_kwh_m2": self.lighting_elec_kwh / area,
            "equipment_eui_kwh_m2": self.equipment_elec_kwh / area,
            "dhw_eui_kwh_m2": self.dhw_kwh / area,
            "dhw_elec_eui_kwh_m2": self.dhw_elec_kwh / area,
            "dhw_gas_eui_kwh_m2": self.dhw_gas_kwh / area,
            "dhw_district_eui_kwh_m2": self.dhw_district_kwh / area,
            "cooking_eui_kwh_m2": self.cooking_gas_kwh / area,
            "cooking_elec_eui_kwh_m2": self.cooking_elec_kwh / area,
            "refrigeration_eui_kwh_m2": self.refrigeration_kwh / area,
            "refrigeration_lumped_eui_kwh_m2": (
                self.refrigeration_lumped_elec_kwh / area
            ),
            "elevators_eui_kwh_m2": self.elevators_elec_kwh / area,
            "exterior_lighting_eui_kwh_m2": self.exterior_lighting_elec_kwh / area,
            "exterior_equipment_eui_kwh_m2": ext_eq / area,
            "heat_rejection_eui_kwh_m2": self.heat_rejection_elec_kwh / area,
            "humidification_eui_kwh_m2": self.humidification_elec_kwh / area,
            "heat_recovery_eui_kwh_m2": self.heat_recovery_kwh / area,
            "generators_eui_kwh_m2": self.generators_kwh / area,
            "non_hvac_eui_kwh_m2": self.non_hvac_total_kwh / area,
        }


def _field(obj: ParsedIdfObject, index: int, default: str = "") -> str:
    """Return stripped field string at index or default when missing/blank."""
    if index >= len(obj.fields):
        return default
    val = obj.fields[index].strip()
    return val if val else default


def _to_float(raw: str, default: float = 0.0) -> float:
    """Parse float string or return default when blank or non-numeric."""
    text = raw.strip()
    if not text:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def _float_field(obj: ParsedIdfObject, index: int, default: float = 0.0) -> float:
    """Return float field value at index or default."""
    return _to_float(_field(obj, index), default)


def _norm_fuel(raw: str) -> str:
    """Normalize EnergyPlus fuel type name."""
    low = raw.strip().casefold()
    if low in ("", "electricity", "electric"):
        return "Electricity"
    if low in ("naturalgas", "gas"):
        return "NaturalGas"
    if low == "districtheating":
        return "DistrictHeating"
    return raw.strip()


def _parse_md_to_doy(md: str) -> int:
    """Convert MM/DD string to 0-based day-of-year (0..364)."""
    month_start = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    m_s, d_s = md.strip().split("/")
    m = max(1, min(12, int(m_s)))
    d = max(1, min(MONTH_DAYS[m - 1], int(d_s)))
    return month_start[m - 1] + (d - 1)


def _match_day_types(for_clause: str, dow: int) -> bool:
    """Match Schedule:Compact For: clause against day-of-week (0=Sun..6=Sat)."""
    tokens = [t.strip().casefold() for t in for_clause.split()]
    if any(t in ("alldays", "allotherdays") for t in tokens):
        return True
    if "weekdays" in tokens and 1 <= dow <= 5:
        return True
    if "weekends" in tokens and dow in (0, 6):
        return True
    return any(name in tokens and dow == idx for name, idx in _DOW_MAP.items())


def _compile_subhourly_compact_hourly(
    fields: list[str],
    start_day_of_week: int = 0,
) -> np.ndarray | None:
    """Compute minute-weighted hourly average when Schedule:Compact uses sub-hours."""
    has_minutes = False
    for raw in fields[2:]:
        low = raw.strip().casefold()
        if low.startswith("until:"):
            parts = low.split(":", 1)[1].strip().split(":")
            if len(parts) == 2 and int(parts[1]) not in (0, 60):
                has_minutes = True
                break
    if not has_minutes:
        return None

    out = np.zeros((365, 24), dtype=np.float64)
    filled = np.zeros((365, 24), dtype=bool)
    idx = 2
    n = len(fields)
    doy_start = 0
    while idx < n:
        tok = fields[idx].strip()
        low = tok.casefold()
        if low.startswith("through:"):
            doy_end = _parse_md_to_doy(tok.split(":", 1)[1])
            idx += 1
            while idx < n and not fields[idx].strip().casefold().startswith("through:"):
                sub = fields[idx].strip()
                if sub.casefold().startswith("for:"):
                    for_str = sub.split(":", 1)[1]
                    is_other = "allotherdays" in for_str.casefold()
                    idx += 1
                    day_mins = np.zeros(1440, dtype=np.float64)
                    min_prev = 0
                    while idx < n:
                        nxt = fields[idx].strip()
                        nlow = nxt.casefold()
                        if nlow.startswith("through:") or nlow.startswith("for:"):
                            break
                        if nlow.startswith("interpolate:"):
                            idx += 1
                            continue
                        if nlow.startswith("until:"):
                            hh_s, mm_s = nxt.split(":", 1)[1].strip().split(":")
                            min_end = max(
                                min_prev,
                                min(1440, int(hh_s) * 60 + int(mm_s)),
                            )
                            val = float(fields[idx + 1].strip())
                            day_mins[min_prev:min_end] = val
                            min_prev = min_end
                            idx += 2
                        else:
                            idx += 1
                    day_vals = day_mins.reshape(24, 60).mean(axis=1)
                    for d in range(doy_start, doy_end + 1):
                        dow = (start_day_of_week + d) % 7
                        if is_other:
                            if not np.all(filled[d]):
                                out[d] = day_vals
                                filled[d] = True
                        elif _match_day_types(for_str, dow):
                            out[d] = day_vals
                            filled[d] = True
                else:
                    idx += 1
            doy_start = doy_end + 1
        else:
            idx += 1
    return out.reshape(8760)


def _build_schedule_cache(
    objects: list[ParsedIdfObject],
    search_dirs: list[Path],
) -> tuple[
    dict[str, float],
    dict[str, np.ndarray],
    dict[str, ParsedIdfObject],
]:
    """Compile all IDF schedule definitions into lookup maps."""
    rp_objs = [o for o in objects if o.obj_type == "RUNPERIOD"]
    start_dow = (
        _DOW_MAP.get(_field(rp_objs[0], 7, "Sunday").casefold(), 0)
        if rp_objs
        else 0
    )
    const_scheds: dict[str, float] = {}
    compact_scheds: dict[str, np.ndarray] = {}
    file_scheds: dict[str, ParsedIdfObject] = {}
    for obj in objects:
        if obj.obj_type == "SCHEDULE:CONSTANT":
            const_scheds[_field(obj, 0).casefold()] = _float_field(obj, 2, 0.0)
        elif obj.obj_type == "SCHEDULE:COMPACT":
            name = _field(obj, 0).casefold()
            subhr = _compile_subhourly_compact_hourly(obj.fields, start_dow)
            compact_scheds[name] = (
                subhr
                if subhr is not None
                else compile_schedule_compact_hourly(
                    obj.fields, start_day_of_week=start_dow
                )
            )
        elif obj.obj_type == "SCHEDULE:FILE":
            file_scheds[_field(obj, 0).casefold()] = obj
    return const_scheds, compact_scheds, file_scheds


def _resolve_hourly_schedule(
    sched_name: str,
    const_scheds: dict[str, float],
    compact_scheds: dict[str, np.ndarray],
    file_scheds: dict[str, ParsedIdfObject],
    search_dirs: list[Path],
    default_val: float = 1.0,
) -> np.ndarray:
    """Resolve schedule name to an 8760-hour numpy float64 array."""
    key = sched_name.strip().casefold()
    if not key:
        return np.full(8760, default_val, dtype=np.float64)
    if key in const_scheds:
        return np.full(8760, const_scheds[key], dtype=np.float64)
    if key in compact_scheds:
        return compact_scheds[key].copy()
    if key in file_scheds:
        fsch = file_scheds[key]
        csv_path = resolve_schedule_path(_field(fsch, 2), search_dirs)
        return load_schedule_file_hourly(
            csv_path,
            column_number=int(round(_float_field(fsch, 3, 1.0))),
            rows_to_skip=int(round(_float_field(fsch, 4, 0.0))),
            num_hours=int(round(_float_field(fsch, 5, 8760.0))),
        )
    raise ValueError(f"Unknown schedule '{sched_name}'")


def _build_curve_map(objects: list[ParsedIdfObject]) -> dict[str, ParsedIdfObject]:
    """Index Curve:* IDF objects by casefolded name."""
    return {
        _field(obj, 0).casefold(): obj
        for obj in objects
        if obj.obj_type.startswith("CURVE:") and _field(obj, 0)
    }


def _eval_curve_1d(curve: ParsedIdfObject | None, x: np.ndarray | float) -> np.ndarray:
    """Evaluate Curve:Linear, Curve:Quadratic, or Curve:Cubic with clamping."""
    arr = np.asarray(x, dtype=np.float64)
    if curve is None:
        return np.ones_like(arr, dtype=np.float64)
    ctype = curve.obj_type
    if ctype == "CURVE:LINEAR":
        c1 = _float_field(curve, 1, 1.0)
        c2 = _float_field(curve, 2, 0.0)
        xmin = _float_field(curve, 3, -1.0e9)
        xmax = _float_field(curve, 4, 1.0e9)
        xc = np.clip(arr, xmin, xmax)
        return c1 + c2 * xc
    if ctype == "CURVE:QUADRATIC":
        c1 = _float_field(curve, 1, 1.0)
        c2 = _float_field(curve, 2, 0.0)
        c3 = _float_field(curve, 3, 0.0)
        xmin = _float_field(curve, 4, -1.0e9)
        xmax = _float_field(curve, 5, 1.0e9)
        xc = np.clip(arr, xmin, xmax)
        return c1 + c2 * xc + c3 * xc * xc
    if ctype == "CURVE:CUBIC":
        c1 = _float_field(curve, 1, 1.0)
        c2 = _float_field(curve, 2, 0.0)
        c3 = _float_field(curve, 3, 0.0)
        c4 = _float_field(curve, 4, 0.0)
        xmin = _float_field(curve, 5, -1.0e9)
        xmax = _float_field(curve, 6, 1.0e9)
        xc = np.clip(arr, xmin, xmax)
        return c1 + c2 * xc + c3 * xc * xc + c4 * xc * xc * xc
    return np.ones_like(arr, dtype=np.float64)


def _hourly_weather_arrays(
    weather: WeatherSeries,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Return 8760-hour dry-bulb C and optional solar cosine zenith arrays."""
    sph = max(1, int(weather.steps_per_hour))
    db = np.asarray(weather.dry_bulb, dtype=np.float64)
    if db.size == 8760 * sph and sph > 1:
        db_hr = db.reshape(8760, sph).mean(axis=1)
    elif db.size == 8760:
        db_hr = db
    else:
        db_hr = np.resize(db, 8760)
    sol_hr: np.ndarray | None = None
    if weather.solcos_z is not None:
        sz = np.asarray(weather.solcos_z, dtype=np.float64)
        if sz.size == 8760 * sph and sph > 1:
            sol_hr = sz.reshape(8760, sph).mean(axis=1)
        elif sz.size == 8760:
            sol_hr = sz
    return db_hr, sol_hr


def compute_water_mains_temp_c(
    dry_bulb_hourly_c: np.ndarray,
    objects: list[ParsedIdfObject],
    const_scheds: dict[str, float],
    compact_scheds: dict[str, np.ndarray],
    file_scheds: dict[str, ParsedIdfObject],
    search_dirs: list[Path],
) -> np.ndarray:
    """Compute hourly water mains temperature per EnergyPlus Engineering Ref §19.4.1."""
    wmt_objs = [o for o in objects if o.obj_type == "SITE:WATERMAINSTEMPERATURE"]
    if not wmt_objs:
        return np.full(8760, DEFAULT_MAINS_TEMP_C, dtype=np.float64)

    wmt = wmt_objs[0]
    method = _field(wmt, 0, "CorrelationFromWeatherFile").casefold()
    if method == "schedule":
        return _resolve_hourly_schedule(
            _field(wmt, 1),
            const_scheds,
            compact_scheds,
            file_scheds,
            search_dirs,
            DEFAULT_MAINS_TEMP_C,
        )

    if method == "correlation":
        t_avg_c = _float_field(wmt, 2, float(np.mean(dry_bulb_hourly_c)))
        dt_max_c = _float_field(wmt, 3, 0.0)
        t_avg_f = t_avg_c * 1.8 + 32.0
        dt_max_f = dt_max_c * 1.8
    else:
        t_f = np.asarray(dry_bulb_hourly_c, dtype=np.float64) * 1.8 + 32.0
        t_avg_f = float(np.mean(t_f))
        m_means: list[float] = []
        cursor = 0
        for days_in_m in MONTH_DAYS:
            hrs = days_in_m * 24
            m_means.append(float(np.mean(t_f[cursor : cursor + hrs])))
            cursor += hrs
        dt_max_f = max(m_means) - min(m_means)

    ratio = 0.4 + 0.01 * (t_avg_f - 44.0)
    lag = 35.0 - 1.0 * (t_avg_f - 44.0)
    days = np.repeat(np.arange(1, 366, dtype=np.float64), 24)
    tm_f = (t_avg_f + 6.0) + ratio * (dt_max_f / 2.0) * np.sin(
        np.radians(0.986 * (days - 15.0 - lag) - 90.0)
    )
    return (tm_f - 32.0) / 1.8


def _normalize_zone_series_map(
    raw_map: dict[str, np.ndarray] | None,
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray], set[str]] | None:
    """Index full casefolded keys and unambiguous bare zone names from ``b::ROOM``."""
    if raw_map is None:
        return None
    full_map: dict[str, np.ndarray] = {}
    bare_map: dict[str, np.ndarray] = {}
    bare_sources: dict[str, set[str]] = {}
    for raw_key, raw_vals in raw_map.items():
        full_key = raw_key.strip().casefold()
        arr = np.asarray(raw_vals, dtype=np.float64)
        full_map[full_key] = arr
        if "::" in full_key:
            bare_key = full_key.rsplit("::", 1)[1].strip()
            bare_sources.setdefault(bare_key, set()).add(full_key)
            bare_map[bare_key] = arr
    ambiguous = {bk for bk, srcs in bare_sources.items() if len(srcs) > 1}
    for bk in ambiguous:
        bare_map.pop(bk, None)
    return full_map, bare_map, ambiguous


def _lookup_zone_series(
    zone_index: tuple[dict[str, np.ndarray], dict[str, np.ndarray], set[str]] | None,
    raw_zone_name: str,
    *,
    default_val: float,
    label: str,
) -> np.ndarray:
    """Look up hourly zone series by exact or ``building::ROOM`` bare name."""
    if zone_index is None:
        return np.full(8760, default_val, dtype=np.float64)
    full_map, bare_map, ambiguous = zone_index
    zkey = raw_zone_name.strip().casefold()
    if zkey in full_map:
        return full_map[zkey]
    if zkey in ambiguous:
        raise ValueError(
            f"Ambiguous zone name {raw_zone_name!r} in {label}: "
            "matches multiple building prefixes"
        )
    if zkey in bare_map:
        return bare_map[zkey]
    sample = sorted(full_map.keys())[:5]
    raise ValueError(
        f"Zone {raw_zone_name!r} not found in {label} (available sample: {sample})"
    )


def _resolve_zone_structures(
    objects: list[ParsedIdfObject],
) -> tuple[
    list[str],
    dict[str, float],
    dict[str, float],
    dict[str, list[str]],
    dict[str, float],
]:
    """Extract zone names, areas, multipliers, ZoneLists, and design people."""
    zone_names: list[str] = []
    zone_area_declared: dict[str, float] = {}
    zone_mult: dict[str, float] = {}
    for obj in objects:
        if obj.obj_type != "ZONE":
            continue
        zname = _field(obj, _ZONE_IDX["Name"])
        if not zname:
            continue
        zkey = zname.casefold()
        zone_names.append(zname)
        zone_area_declared[zkey] = _float_field(obj, _ZONE_IDX["Floor Area"], 0.0)
        mult = max(1.0, _float_field(obj, _ZONE_IDX["Multiplier"], 1.0))
        zone_mult[zkey] = mult

    poly_areas: dict[str, float] = {}
    for surf in objects:
        if surf.obj_type != "BUILDINGSURFACE:DETAILED":
            continue
        if _field(surf, 1).casefold() != "floor":
            continue
        zkey = _field(surf, 3).casefold()
        if not zkey:
            continue
        verts = _parse_vertices(surf.fields, 11)
        gross_area, _ = _newell_area_and_normal(verts)
        if gross_area > 1.0e-6:
            poly_areas[zkey] = poly_areas.get(zkey, 0.0) + gross_area
    zone_areas: dict[str, float] = {}
    for zname in zone_names:
        zkey = zname.casefold()
        area = zone_area_declared[zkey]
        if area <= 1.0e-6:
            area = max(poly_areas.get(zkey, 0.0), 1.0)
        zone_areas[zkey] = area

    zone_key_map = {z.casefold(): z for z in zone_names}
    zone_lists: dict[str, list[str]] = {}
    for obj in objects:
        if obj.obj_type != "ZONELIST":
            continue
        lname = _field(obj, 0).casefold()
        members = [
            zone_key_map[f.strip().casefold()]
            for f in obj.fields[1:]
            if f.strip().casefold() in zone_key_map
        ]
        zone_lists[lname] = members

    zone_people: dict[str, float] = {z.casefold(): 0.0 for z in zone_names}
    for obj in objects:
        if obj.obj_type != "PEOPLE":
            continue
        target = _field(obj, 1).casefold()
        targets = (
            [m.casefold() for m in zone_lists[target]]
            if target in zone_lists
            else ([target] if target in zone_areas else [])
        )
        meth = _field(obj, 3, "People").casefold()
        for zkey in targets:
            area = zone_areas[zkey]
            if meth == "people/area":
                n_ppl = _float_field(obj, 5, 0.0) * area
            elif meth == "area/person":
                n_ppl = area / max(_float_field(obj, 6, 10.0), 1.0e-6)
            else:
                n_ppl = _float_field(obj, 4, 0.0)
            zone_people[zkey] += n_ppl

    return zone_names, zone_areas, zone_mult, zone_lists, zone_people


def _expand_zone_targets(
    raw_target: str,
    zone_areas: dict[str, float],
    zone_lists: dict[str, list[str]],
) -> list[str]:
    """Expand a Zone or ZoneList name to lowercase zone keys."""
    key = raw_target.strip().casefold()
    if key in zone_lists:
        return [m.casefold() for m in zone_lists[key]]
    if key in zone_areas:
        return [key]
    return []


def _parse_steps_per_hour(objects: list[ParsedIdfObject]) -> int:
    """Read IDF Timestep field 0, defaulting to 6 steps per hour."""
    for obj in objects:
        if obj.obj_type == "TIMESTEP":
            val = _float_field(obj, 0, float(DEFAULT_TIMESTEP_SPH))
            return max(1, min(60, int(round(val))))
    return DEFAULT_TIMESTEP_SPH


def _simulate_water_heater_mixed(
    wh: ParsedIdfObject,
    tm_c: np.ndarray,
    dry_bulb_hr_c: np.ndarray,
    zone_temps_index: (
        tuple[dict[str, np.ndarray], dict[str, np.ndarray], set[str]] | None
    ),
    const_scheds: dict[str, float],
    compact_scheds: dict[str, np.ndarray],
    file_scheds: dict[str, ParsedIdfObject],
    curves: dict[str, ParsedIdfObject],
    search_dirs: list[Path],
    *,
    steps_per_hour: int = DEFAULT_TIMESTEP_SPH,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Simulate WaterHeater:Mixed per EnergyPlus v23.1.0 WaterThermalTanks.cc."""
    tank_vol = max(_float_field(wh, 1, 0.3785), 0.00379)
    t_set_hr = _resolve_hourly_schedule(
        _field(wh, 2),
        const_scheds,
        compact_scheds,
        file_scheds,
        search_dirs,
        60.0,
    )
    raw_deadband = _float_field(wh, 3, 0.0)
    deadband = (
        raw_deadband if raw_deadband > MIN_DEADBAND_INPUT_C else DEFAULT_DEADBAND_C
    )
    t_max = _float_field(wh, 4, DEFAULT_WATER_HEATER_MAX_TEMP_C)
    ctrl = _field(wh, 5, "Cycle").casefold()
    is_cycle = ctrl == "cycle"
    cap_max = max(0.0, _float_field(wh, 6, 0.0))
    cap_min = cap_max if is_cycle else max(0.0, _float_field(wh, 7, 0.0))
    fuel_heater = _norm_fuel(_field(wh, 10, "Electricity"))
    eff = max(1.0e-6, _float_field(wh, 11, 1.0))
    plf_curve = curves.get(_field(wh, 12).casefold())
    p_off_rate = max(0.0, _float_field(wh, 13, 0.0))
    fuel_off = _norm_fuel(_field(wh, 14, fuel_heater))
    f_off_tank = _float_field(wh, 15, 0.0)
    p_on_rate = max(0.0, _float_field(wh, 16, 0.0))
    fuel_on = _norm_fuel(_field(wh, 17, fuel_heater))
    f_on_tank = _float_field(wh, 18, 0.0)

    amb_ind = _field(wh, 19, "Zone").casefold()
    if amb_ind == "schedule":
        t_amb_hr = _resolve_hourly_schedule(
            _field(wh, 20),
            const_scheds,
            compact_scheds,
            file_scheds,
            search_dirs,
            DEFAULT_ZONE_AMBIENT_C,
        )
    elif amb_ind == "outdoors":
        t_amb_hr = dry_bulb_hr_c
    else:
        t_amb_hr = _lookup_zone_series(
            zone_temps_index,
            _field(wh, 21),
            default_val=DEFAULT_ZONE_AMBIENT_C,
            label="zone_temps_c",
        )

    ua_off = max(0.0, _float_field(wh, 23, 0.0))
    ua_on = max(0.0, _float_field(wh, 25, ua_off))
    pk_flow = max(0.0, _float_field(wh, 27, 0.0))
    flow_frac_hr = _resolve_hourly_schedule(
        _field(wh, 28),
        const_scheds,
        compact_scheds,
        file_scheds,
        search_dirs,
        0.0,
    )
    cold_sched = _field(wh, 29)
    t_cold_hr = (
        _resolve_hourly_schedule(
            cold_sched,
            const_scheds,
            compact_scheds,
            file_scheds,
            search_dirs,
            DEFAULT_MAINS_TEMP_C,
        )
        if cold_sched
        else tm_c
    )

    t_db_hr = t_set_hr - deadband
    m_use_np = pk_flow * flow_frac_hr * WATER_INIT_RHO_KG_M3
    t_grid = np.linspace(0.0, 100.0, len(WATER_PROP_RHO_KG_M3), dtype=np.float64)
    rho_db_hr = np.interp(t_db_hr, t_grid, WATER_PROP_RHO_KG_M3)
    cp_db_hr = np.interp(t_db_hr, t_grid, WATER_PROP_CP_J_KG_K)
    m_kg_db_hr = rho_db_hr * tank_vol
    inv_cp_hr = 1.0 / cp_db_hr
    inv_m_cp_hr = 1.0 / (m_kg_db_hr * cp_db_hr)

    sph = max(1, int(steps_per_hour))
    sec_in_step = 3600.0 / sph
    max_cycles = int(sec_in_step)
    q_off_tank = p_off_rate * f_off_tank
    q_on_tank = p_on_rate * f_on_tank
    q_on_heat = q_on_tank + cap_max
    inv_3600_kw = 1.0 / 3_600_000.0
    inf_s = WT_INFINITY_S
    rho_tbl = WATER_PROP_RHO_KG_M3
    cp_tbl = WATER_PROP_CP_J_KG_K
    _log = math.log
    _exp = math.exp
    no_plf = plf_curve is None
    has_p_on = p_on_rate > 0.0
    has_p_off = p_off_rate > 0.0
    inv_eff = 1.0 / eff
    can_fast_merge = is_cycle and no_plf and sph > 1
    merged_max_cyc = max_cycles * sph + 1
    cyc_margin = max_cycles - 1

    loss_on_hr = ua_on * inv_cp_hr + m_use_np
    loss_off_hr = ua_off * inv_cp_hr + m_use_np
    m_t_use_hr = m_use_np * t_cold_hr
    q_need_on_hr = (
        m_use_np * cp_db_hr * (t_set_hr - t_cold_hr)
        + ua_on * (t_set_hr - t_amb_hr)
        - q_on_tank
    )

    def _vec_ode(
        loss_arr: np.ndarray,
        ua_val: float,
        q_val: float,
        ti_arr: np.ndarray,
        tf_arr: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        a_arr = np.where(
            loss_arr != 0.0,
            (q_val * inv_cp_hr + ua_val * t_amb_hr * inv_cp_hr + m_t_use_hr)
            / m_kg_db_hr,
            q_val * inv_m_cp_hr,
        )
        b_arr = np.where(loss_arr != 0.0, -loss_arr / m_kg_db_hr, 0.0)
        safe_b = np.where(loss_arr != 0.0, b_arr, -1.0)
        t_inf_arr = np.where(loss_arr != 0.0, -a_arr / safe_b, 0.0)
        denom = ti_arr - t_inf_arr
        safe_denom = np.where(denom != 0.0, denom, 1.0)
        qr = (tf_arr - t_inf_arr) / safe_denom
        valid_exp = (
            (loss_arr != 0.0)
            & (t_inf_arr != ti_arr)
            & (t_inf_arr != tf_arr)
            & (qr > 0.0)
        )
        safe_qr = np.where(valid_exp, qr, 1.0)
        t_exp = np.log(safe_qr) / safe_b
        safe_a = np.where(a_arr != 0.0, a_arr, 1.0)
        t_lin = np.where(
            (loss_arr == 0.0) & (a_arr != 0.0), (tf_arr - ti_arr) / safe_a, inf_s
        )
        t_arr = np.where(loss_arr != 0.0, np.where(valid_exp, t_exp, inf_s), t_lin)
        t_arr = np.where(t_arr < 0.0, inf_s, t_arr)
        return a_arr, b_arr, t_inf_arr, t_arr

    a_on_hr, b_on_hr, t_inf_on_hr, t_on_full_hr = _vec_ode(
        loss_on_hr, ua_on, q_on_heat, t_db_hr, t_set_hr
    )
    a_off_hr, b_off_hr, t_inf_off_hr, t_off_full_hr = _vec_ode(
        loss_off_hr, ua_off, q_off_tank, t_set_hr, t_db_hr
    )

    m_use_list = m_use_np.tolist()
    t_set_list = t_set_hr.tolist()
    t_db_list = t_db_hr.tolist()
    t_amb_list = t_amb_hr.tolist()
    t_cold_list = t_cold_hr.tolist()
    loss_on_list = loss_on_hr.tolist()
    loss_off_list = loss_off_hr.tolist()
    a_on_list = a_on_hr.tolist()
    b_on_list = b_on_hr.tolist()
    t_inf_on_list = t_inf_on_hr.tolist()
    t_on_full_list = t_on_full_hr.tolist()
    a_off_list = a_off_hr.tolist()
    b_off_list = b_off_hr.tolist()
    t_inf_off_list = t_inf_off_hr.tolist()
    t_off_full_list = t_off_full_hr.tolist()
    q_need_on_list = q_need_on_hr.tolist()

    t_tank = float(t_set_list[0])
    mode = 0
    q_heat_list = [0.0] * 8760
    fuel_heater_list = [0.0] * 8760
    fuel_on_list = [0.0] * 8760 if has_p_on else None
    fuel_off_list = [0.0] * 8760 if has_p_off else None
    mc_p1 = max_cycles + 1
    mc_hr_all = (
        is_cycle
        and no_plf
        and not has_p_on
        and not has_p_off
        and bool(np.all(t_set_hr == t_set_hr[0]))
        and bool(np.all(q_need_on_hr < cap_max))
        and bool(np.all(t_on_full_hr > 0.0))
        and bool(np.all(t_on_full_hr < inf_s))
        and bool(np.all(t_off_full_hr > 0.0))
        and bool(np.all(t_off_full_hr < inf_s))
        and bool(np.all((t_on_full_hr + t_off_full_hr) * mc_p1 <= sec_in_step))
    )
    if mc_hr_all:
        h0_on = max_cycles * t_on_full_list[0]
        if sph > 1:
            h0_on += (sph - 1) * mc_p1 * t_on_full_list[0]
        q_heat_np = sph * mc_p1 * cap_max * t_on_full_hr * inv_3600_kw
        q_heat_np[0] = cap_max * h0_on * inv_3600_kw
        fuel_np = q_heat_np * inv_eff
        return {fuel_heater: fuel_np}, q_heat_np

    for h in range(8760):
        t_set = t_set_list[h]
        t_db = t_db_list[h]
        t_amb = t_amb_list[h]
        t_use = t_cold_list[h]
        m_use = m_use_list[h]
        loss_on = loss_on_list[h]
        loss_off = loss_off_list[h]
        a_on = a_on_list[h]
        b_on = b_on_list[h]
        t_inf_on = t_inf_on_list[h]
        t_on_full = t_on_full_list[h]
        a_off = a_off_list[h]
        b_off = b_off_list[h]
        t_inf_off = t_inf_off_list[h]
        t_off_full = t_off_full_list[h]
        q_need_on = q_need_on_list[h]

        if ctrl == "modulate":
            q_req = q_need_on
            if cap_min <= q_req <= cap_max:
                t_tank = t_set
                mode = 1
                plr = q_req / cap_max if cap_max > 0.0 else 0.0
                plf = (
                    max(0.1, float(_eval_curve_1d(plf_curve, plr)))
                    if not no_plf
                    else 1.0
                )
                q_kwh = q_req / 1000.0
                q_heat_list[h] = q_kwh
                fuel_heater_list[h] += q_kwh * inv_eff / plf
                if fuel_on_list is not None:
                    fuel_on_list[h] += p_on_rate / 1000.0
                continue

        if t_tank < t_db or t_tank > t_set:
            if t_tank <= 0.0:
                rho_w = rho_tbl[0]
                cp_w = cp_tbl[0]
            elif t_tank >= 100.0:
                rho_w = rho_tbl[20]
                cp_w = cp_tbl[20]
            else:
                pos = t_tank * 0.2
                idx = int(pos)
                frac = pos - idx
                rho_w = rho_tbl[idx] + frac * (rho_tbl[idx + 1] - rho_tbl[idx])
                cp_w = cp_tbl[idx] + frac * (cp_tbl[idx + 1] - cp_tbl[idx])
            m_kg = rho_w * tank_vol
            inv_cp = 1.0 / cp_w
            inv_m_cp = 1.0 / (m_kg * cp_w)
            loss_on = ua_on * inv_cp + m_use
            loss_off = ua_off * inv_cp + m_use
            m_t_use = m_use * t_use
            if loss_on != 0.0:
                a_on = (q_on_heat * inv_cp + ua_on * t_amb * inv_cp + m_t_use) / m_kg
                b_on = -loss_on / m_kg
                t_inf_on = -a_on / b_on
                if t_inf_on == t_db or t_inf_on == t_set:
                    t_on_full = inf_s
                else:
                    q_r = (t_set - t_inf_on) / (t_db - t_inf_on)
                    t_on_full = _log(q_r) / b_on if q_r > 0.0 else inf_s
                    if t_on_full < 0.0:
                        t_on_full = inf_s
            else:
                t_inf_on = 0.0
                a_on = q_on_heat * inv_m_cp
                b_on = 0.0
                t_on_full = (t_set - t_db) / a_on if a_on != 0.0 else inf_s
                if t_on_full < 0.0:
                    t_on_full = inf_s
            if loss_off != 0.0:
                a_off = (
                    q_off_tank * inv_cp + ua_off * t_amb * inv_cp + m_t_use
                ) / m_kg
                b_off = -loss_off / m_kg
                t_inf_off = -a_off / b_off
                if t_inf_off == t_set or t_inf_off == t_db:
                    t_off_full = inf_s
                else:
                    q_r = (t_db - t_inf_off) / (t_set - t_inf_off)
                    t_off_full = _log(q_r) / b_off if q_r > 0.0 else inf_s
                    if t_off_full < 0.0:
                        t_off_full = inf_s
            else:
                t_inf_off = 0.0
                a_off = q_off_tank * inv_m_cp
                b_off = 0.0
                t_off_full = (t_db - t_set) / a_off if a_off != 0.0 else inf_s
                if t_off_full < 0.0:
                    t_off_full = inf_s
            q_need_on = (
                m_use * cp_w * (t_set - t_use)
                + ua_on * (t_set - t_amb)
                - q_on_tank
            )

        both_finite = (
            0.0 < t_on_full < inf_s
            and 0.0 < t_off_full < inf_s
            and q_need_on < cap_max
        )
        can_merge_hour = False
        if can_fast_merge:
            if both_finite:
                if (
                    (t_on_full + t_off_full) * cyc_margin > sec_in_step
                    and t_db <= t_tank <= t_set
                ):
                    can_merge_hour = True
            elif (
                t_on_full >= inf_s
                or t_off_full >= inf_s
                or q_need_on >= cap_max
            ):
                can_merge_hour = True

        if (
            can_fast_merge
            and both_finite
            and mode == 1
            and t_tank == t_db
            and (t_on_full + t_off_full) * mc_p1 <= sec_in_step
        ):
            tot_on = sph * mc_p1 * t_on_full
            tot_off = sph * mc_p1 * t_off_full
            e_h_hr = cap_max * tot_on
            q_heat_list[h] = e_h_hr * inv_3600_kw
            if e_h_hr > 0.0:
                fuel_heater_list[h] += e_h_hr * inv_eff * inv_3600_kw
            if fuel_on_list is not None and tot_on > 0.0:
                fuel_on_list[h] += p_on_rate * tot_on * inv_3600_kw
            if fuel_off_list is not None and tot_off > 0.0:
                fuel_off_list[h] += p_off_rate * tot_off * inv_3600_kw
            continue

        n_steps = 1 if can_merge_hour else sph
        step_dur = 3600.0 if can_merge_hour else sec_in_step
        step_max_cycles = merged_max_cyc if can_merge_hour else max_cycles
        e_heater_hr_j = 0.0
        e_fuel_hr_j = 0.0
        on_time_hr = 0.0
        off_time_hr = 0.0

        for s_idx in range(n_steps):
            start_mode = mode
            start_temp = t_tank
            t_rem = step_dur
            cycle_on_count = 0
            e_heater_j = 0.0
            e_fuel_step_j = 0.0
            on_time = 0.0
            off_time = 0.0
            hit_max_cycles = False

            while t_rem > 0.0:
                if mode == 1:
                    if t_tank > t_set:
                        mode = 0
                        continue
                    if t_tank < t_set:
                        if is_cycle and t_tank == t_db and q_need_on < cap_max:
                            t_cyc = t_on_full + t_off_full
                            if (
                                0.0 < t_on_full < inf_s
                                and 0.0 < t_off_full < inf_s
                                and t_rem >= t_cyc
                            ):
                                k_time = int(t_rem // t_cyc)
                                k_cyc = step_max_cycles - cycle_on_count + 1
                                k_pairs = k_time if k_time < k_cyc else k_cyc
                                seg_on = k_pairs * t_on_full
                                seg_off = k_pairs * t_off_full
                                e_heater_j += cap_max * seg_on
                                on_time += seg_on
                                off_time += seg_off
                                t_rem -= k_pairs * t_cyc
                                cycle_on_count += k_pairs
                                if cycle_on_count > step_max_cycles:
                                    hit_max_cycles = True
                                    break
                                continue
                        if t_tank == t_db:
                            t_need = t_on_full
                        elif loss_on == 0.0:
                            t_need = (t_set - t_tank) / a_on if a_on != 0.0 else inf_s
                            if t_need < 0.0:
                                t_need = inf_s
                        elif t_inf_on == t_tank or t_inf_on == t_set:
                            t_need = inf_s
                        else:
                            q_r = (t_set - t_inf_on) / (t_tank - t_inf_on)
                            t_need = _log(q_r) / b_on if q_r > 0.0 else inf_s
                            if t_need < 0.0:
                                t_need = inf_s
                        if t_need > t_rem:
                            t_need = t_rem
                            if loss_on == 0.0:
                                new_t = a_on * t_need + t_tank
                            else:
                                new_t = (
                                    (t_tank - t_inf_on) * _exp(b_on * t_need)
                                    + t_inf_on
                                )
                        else:
                            new_t = t_set
                        e_seg = cap_max * t_need
                        e_heater_j += e_seg
                        if not is_cycle:
                            plf = (
                                max(0.1, float(_eval_curve_1d(plf_curve, 1.0)))
                                if not no_plf
                                else 1.0
                            )
                            e_fuel_step_j += e_seg * inv_eff / plf
                        on_time += t_need
                        t_tank = new_t
                        t_rem -= t_need
                    else:
                        if q_need_on <= 0.0 or q_need_on < cap_min:
                            mode = 0
                            continue
                        if q_need_on <= cap_max:
                            q_h = q_need_on
                            new_t = t_set
                        else:
                            q_h = cap_max
                            if loss_on == 0.0:
                                new_t = a_on * t_rem + t_tank
                            else:
                                new_t = (
                                    (t_tank - t_inf_on) * _exp(b_on * t_rem)
                                    + t_inf_on
                                )
                        e_seg = q_h * t_rem
                        e_heater_j += e_seg
                        if not is_cycle:
                            plr = q_h / cap_max if cap_max > 0.0 else 0.0
                            plf = (
                                max(0.1, float(_eval_curve_1d(plf_curve, plr)))
                                if not no_plf
                                else 1.0
                            )
                            e_fuel_step_j += e_seg * inv_eff / plf
                        on_time += t_rem
                        t_tank = new_t
                        t_rem = 0.0
                elif mode == 0:
                    if t_tank < t_db:
                        mode = 1
                        cycle_on_count += 1
                        continue
                    if t_tank == t_db:
                        t_need = 0.0
                    elif t_tank == t_set:
                        t_need = t_off_full
                    elif loss_off == 0.0:
                        t_need = (t_db - t_tank) / a_off if a_off != 0.0 else inf_s
                        if t_need < 0.0:
                            t_need = inf_s
                    elif t_inf_off == t_tank or t_inf_off == t_db:
                        t_need = inf_s
                    else:
                        q_r = (t_db - t_inf_off) / (t_tank - t_inf_off)
                        t_need = _log(q_r) / b_off if q_r > 0.0 else inf_s
                        if t_need < 0.0:
                            t_need = inf_s
                    if t_need <= t_rem:
                        t_tank = t_db
                        mode = 1
                        cycle_on_count += 1
                        off_time += t_need
                        t_rem -= t_need
                    else:
                        if loss_off == 0.0:
                            new_t = a_off * t_rem + t_tank
                        else:
                            new_t = (
                                (t_tank - t_inf_off) * _exp(b_off * t_rem)
                                + t_inf_off
                            )
                        if new_t < t_max:
                            t_tank = new_t
                            off_time += t_rem
                            t_rem = 0.0
                        else:
                            if t_tank >= t_max:
                                t_hit = t_rem
                            elif loss_off == 0.0:
                                t_raw = (
                                    (t_max - t_tank) / a_off
                                    if a_off != 0.0
                                    else inf_s
                                )
                                t_hit = t_rem if t_raw < 0.0 else min(t_rem, t_raw)
                            elif t_inf_off == t_tank or t_inf_off == t_max:
                                t_hit = t_rem
                            else:
                                q_r = (t_max - t_inf_off) / (t_tank - t_inf_off)
                                t_raw = _log(q_r) / b_off if q_r > 0.0 else inf_s
                                t_hit = (
                                    t_rem
                                    if (t_raw < 0.0 or t_raw > t_rem)
                                    else t_raw
                                )
                            t_tank = t_max
                            mode = 2
                            off_time += t_hit
                            t_rem -= t_hit
                else:
                    if loss_off == 0.0:
                        new_t = a_off * t_rem + t_tank
                    else:
                        new_t = (
                            (t_tank - t_inf_off) * _exp(b_off * t_rem)
                            + t_inf_off
                        )
                    if new_t < t_max:
                        mode = 0
                        continue
                    t_tank = t_max
                    off_time += t_rem
                    t_rem = 0.0

                if cycle_on_count > step_max_cycles:
                    hit_max_cycles = True
                    break

            if is_cycle:
                if e_heater_j > 0.0:
                    if no_plf:
                        e_fuel_one = e_heater_j * inv_eff
                    else:
                        rtf = on_time / step_dur
                        plf = max(0.1, float(_eval_curve_1d(plf_curve, rtf)))
                        e_fuel_one = e_heater_j * inv_eff / plf
                else:
                    e_fuel_one = 0.0
            else:
                e_fuel_one = e_fuel_step_j

            if hit_max_cycles and mode == start_mode and t_tank == start_temp:
                rep = n_steps - s_idx
                e_heater_hr_j += e_heater_j * rep
                e_fuel_hr_j += e_fuel_one * rep
                on_time_hr += on_time * rep
                off_time_hr += off_time * rep
                break
            e_heater_hr_j += e_heater_j
            e_fuel_hr_j += e_fuel_one
            on_time_hr += on_time
            off_time_hr += off_time

        q_heat_list[h] = e_heater_hr_j * inv_3600_kw
        if e_fuel_hr_j > 0.0:
            fuel_heater_list[h] += e_fuel_hr_j * inv_3600_kw
        if fuel_on_list is not None and on_time_hr > 0.0:
            fuel_on_list[h] += p_on_rate * on_time_hr * inv_3600_kw
        if fuel_off_list is not None and off_time_hr > 0.0:
            fuel_off_list[h] += p_off_rate * off_time_hr * inv_3600_kw

    fuel_arrays: dict[str, np.ndarray] = {
        fuel_heater: np.asarray(fuel_heater_list, dtype=np.float64)
    }
    if fuel_on_list is not None:
        arr_on = np.asarray(fuel_on_list, dtype=np.float64)
        if fuel_on in fuel_arrays:
            fuel_arrays[fuel_on] = fuel_arrays[fuel_on] + arr_on
        else:
            fuel_arrays[fuel_on] = arr_on
    if fuel_off_list is not None:
        arr_off = np.asarray(fuel_off_list, dtype=np.float64)
        if fuel_off in fuel_arrays:
            fuel_arrays[fuel_off] = fuel_arrays[fuel_off] + arr_off
        else:
            fuel_arrays[fuel_off] = arr_off
    return fuel_arrays, np.asarray(q_heat_list, dtype=np.float64)


def _compute_water_use_district_kwh(
    objects: list[ParsedIdfObject],
    tm_c: np.ndarray,
    const_scheds: dict[str, float],
    compact_scheds: dict[str, np.ndarray],
    file_scheds: dict[str, ParsedIdfObject],
    search_dirs: list[Path],
) -> np.ndarray:
    """Compute WaterSystems:DistrictHeating from unconnected WaterUse objects."""
    wu_by_name = {
        _field(o, 0).casefold(): o
        for o in objects
        if o.obj_type == "WATERUSE:EQUIPMENT" and _field(o, 0)
    }
    used_eq: set[str] = set()
    dh_hr = np.zeros(8760, dtype=np.float64)

    for conn in (o for o in objects if o.obj_type == "WATERUSE:CONNECTIONS"):
        inlet = _field(conn, 1)
        outlet = _field(conn, 2)
        if inlet or outlet:
            continue
        hot_sched = _field(conn, 5)
        if not hot_sched:
            continue
        t_hot_hr = _resolve_hourly_schedule(
            hot_sched,
            const_scheds,
            compact_scheds,
            file_scheds,
            search_dirs,
            60.0,
        )
        cold_sched = _field(conn, 6)
        t_cold_hr = (
            _resolve_hourly_schedule(
                cold_sched,
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                DEFAULT_MAINS_TEMP_C,
            )
            if cold_sched
            else tm_c
        )
        for eq_raw in conn.fields[10:]:
            eq_key = eq_raw.strip().casefold()
            if not eq_key or eq_key not in wu_by_name:
                continue
            used_eq.add(eq_key)
            wu = wu_by_name[eq_key]
            pk_flow = max(0.0, _float_field(wu, 2, 0.0))
            frac_hr = _resolve_hourly_schedule(
                _field(wu, 3),
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                1.0,
            )
            tgt_sched = _field(wu, 4)
            t_tgt_hr = (
                _resolve_hourly_schedule(
                    tgt_sched,
                    const_scheds,
                    compact_scheds,
                    file_scheds,
                    search_dirs,
                    60.0,
                )
                if tgt_sched
                else t_hot_hr
            )
            t_eff_hr = np.minimum(t_tgt_hr, t_hot_hr)
            dt_hr = np.maximum(0.0, t_eff_hr - t_cold_hr)
            dh_hr += pk_flow * frac_hr * WATER_RHO_CP_J_M3_K * dt_hr / 1000.0

    for eq_key, wu in wu_by_name.items():
        if eq_key in used_eq:
            continue
        tgt_sched = _field(wu, 4)
        hot_sched = _field(wu, 5)
        if not tgt_sched or not hot_sched:
            continue
        pk_flow = max(0.0, _float_field(wu, 2, 0.0))
        frac_hr = _resolve_hourly_schedule(
            _field(wu, 3),
            const_scheds,
            compact_scheds,
            file_scheds,
            search_dirs,
            1.0,
        )
        t_tgt_hr = _resolve_hourly_schedule(
            tgt_sched, const_scheds, compact_scheds, file_scheds, search_dirs, 60.0
        )
        t_hot_hr = _resolve_hourly_schedule(
            hot_sched, const_scheds, compact_scheds, file_scheds, search_dirs, 60.0
        )
        cold_sched = _field(wu, 6)
        t_cold_hr = (
            _resolve_hourly_schedule(
                cold_sched,
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                DEFAULT_MAINS_TEMP_C,
            )
            if cold_sched
            else tm_c
        )
        t_eff_hr = np.minimum(t_tgt_hr, t_hot_hr)
        dt_hr = np.maximum(0.0, t_eff_hr - t_cold_hr)
        dh_hr += pk_flow * frac_hr * WATER_RHO_CP_J_M3_K * dt_hr / 1000.0

    return dh_hr


def _dewpoint_from_t_rh(t_c: np.ndarray, rh_pct: np.ndarray) -> np.ndarray:
    """Compute approximate dew-point temperature C from dry-bulb C and RH %."""
    rh = np.clip(rh_pct, 1.0, 100.0) / 100.0
    gamma = (17.27 * t_c) / (237.7 + t_c) + np.log(rh)
    return (237.7 * gamma) / (17.27 - gamma)


def _compute_refrigeration_rack_kwh(
    objects: list[ParsedIdfObject],
    dry_bulb_hr_c: np.ndarray,
    wet_bulb_hr_c: np.ndarray | None,
    zone_temps_index: (
        tuple[dict[str, np.ndarray], dict[str, np.ndarray], set[str]] | None
    ),
    zone_rh_index: (
        tuple[dict[str, np.ndarray], dict[str, np.ndarray], set[str]] | None
    ),
    const_scheds: dict[str, float],
    compact_scheds: dict[str, np.ndarray],
    file_scheds: dict[str, ParsedIdfObject],
    curves: dict[str, ParsedIdfObject],
    search_dirs: list[Path],
) -> np.ndarray:
    """Compute Refrigeration:Electricity from Refrigeration:Case + CompressorRack."""
    racks = [o for o in objects if o.obj_type == "REFRIGERATION:COMPRESSORRACK"]
    if not racks:
        return np.zeros(8760, dtype=np.float64)

    cases = {
        _field(o, _CASE_IDX["Name"]).casefold(): o
        for o in objects
        if o.obj_type == "REFRIGERATION:CASE" and _field(o, _CASE_IDX["Name"])
    }
    lists = {
        _field(o, 0).casefold(): [
            f.strip().casefold() for f in o.fields[1:] if f.strip()
        ]
        for o in objects
        if o.obj_type == "REFRIGERATION:CASEANDWALKINLIST" and _field(o, 0)
    }
    tot_kwh_hr = np.zeros(8760, dtype=np.float64)

    for rk in racks:
        heat_loc = _field(
            rk, _RACK_IDX["Heat Rejection Location"], "Outdoors"
        ).casefold()
        cop_des = max(
            1.0e-6, _float_field(rk, _RACK_IDX["Design Compressor Rack COP"], 2.0)
        )
        cop_curve = curves.get(
            _field(
                rk,
                _RACK_IDX["Compressor Rack COP Function of Temperature Curve Name"],
            ).casefold()
        )
        cond_fan_w = max(
            0.0, _float_field(rk, _RACK_IDX["Design Condenser Fan Power"], 250.0)
        )
        cond_fan_curve = curves.get(
            _field(
                rk,
                _RACK_IDX["Condenser Fan Power Function of Temperature Curve Name"],
            ).casefold()
        )
        cond_type = _field(rk, _RACK_IDX["Condenser Type"], "AirCooled").casefold()
        evap_sched_name = _field(
            rk, _RACK_IDX["Evaporative Condenser Availability Schedule Name"]
        )
        evap_sched = _resolve_hourly_schedule(
            evap_sched_name,
            const_scheds,
            compact_scheds,
            file_scheds,
            search_dirs,
            1.0,
        )
        evap_eff = _float_field(
            rk, _RACK_IDX["Evaporative Condenser Effectiveness"], 0.9
        )
        list_key = "Refrigeration Case Name or WalkIn Name or CaseAndWalkInList Name"
        list_name = _field(rk, _RACK_IDX[list_key]).casefold()
        case_keys = lists.get(list_name, [list_name] if list_name in cases else [])
        if heat_loc == "zone":
            evap_avail = np.zeros(8760, dtype=bool)
            t_cond = _lookup_zone_series(
                zone_temps_index,
                _field(rk, _RACK_IDX["Heat Rejection Zone Name"]),
                default_val=DEFAULT_ZONE_AMBIENT_C,
                label="zone_temps_c",
            )
        else:
            evap_avail = (evap_sched > 0.0) & (dry_bulb_hr_c >= EVAP_COND_CUTOUT_TDB_C)
            if cond_type == "evaporativelycooled" and wet_bulb_hr_c is not None:
                t_eff = wet_bulb_hr_c + (1.0 - evap_eff) * (
                    dry_bulb_hr_c - wet_bulb_hr_c
                )
                t_cond = np.where(evap_avail, t_eff, dry_bulb_hr_c)
            else:
                t_cond = dry_bulb_hr_c

        cop_op = np.maximum(1.0e-6, cop_des * _eval_curve_1d(cop_curve, t_cond))
        q_evap_hr = np.zeros(8760, dtype=np.float64)
        q_rated_sum = 0.0

        for ck in case_keys:
            ca = cases.get(ck)
            if ca is None:
                continue
            raw_zname = _field(ca, _CASE_IDX["Zone Name"])
            t_zone = _lookup_zone_series(
                zone_temps_index,
                raw_zname,
                default_val=DEFAULT_ZONE_AMBIENT_C,
                label="zone_temps_c",
            )
            rh_zone = _lookup_zone_series(
                zone_rh_index,
                raw_zname,
                default_val=DEFAULT_ZONE_RH_PCT,
                label="zone_rh_pct",
            )
            t_amb_r = _float_field(ca, _CASE_IDX["Rated Ambient Temperature"], 23.9)
            rh_r = _float_field(ca, _CASE_IDX["Rated Ambient Relative Humidity"], 55.0)
            q_tot_r = _float_field(
                ca, _CASE_IDX["Rated Total Cooling Capacity per Unit Length"], 0.0
            )
            lhr_r = _float_field(ca, _CASE_IDX["Rated Latent Heat Ratio"], 0.0)
            rtf_r = _float_field(ca, _CASE_IDX["Rated Runtime Fraction"], 0.85)
            length = max(0.0, _float_field(ca, _CASE_IDX["Case Length"], 0.0))
            t_case = _float_field(ca, _CASE_IDX["Case Operating Temperature"], 0.0)
            q_rated_sum += q_tot_r * length

            lat_type = _field(
                ca, _CASE_IDX["Latent Case Credit Curve Type"], "CaseTemperatureMethod"
            ).casefold()
            lat_curve = curves.get(
                _field(ca, _CASE_IDX["Latent Case Credit Curve Name"]).casefold()
            )
            f_fan_std = _float_field(
                ca, _CASE_IDX["Standard Case Fan Power per Unit Length"], 0.0
            )
            f_fan_op = _float_field(
                ca, _CASE_IDX["Operating Case Fan Power per Unit Length"], f_fan_std
            )
            f_lt_std = _float_field(
                ca, _CASE_IDX["Standard Case Lighting Power per Unit Length"], 0.0
            )
            f_lt_inst = _float_field(
                ca, _CASE_IDX["Installed Case Lighting Power per Unit Length"], f_lt_std
            )
            lt_sched = _resolve_hourly_schedule(
                _field(ca, _CASE_IDX["Case Lighting Schedule Name"]),
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                1.0,
            )
            f_l = _float_field(
                ca, _CASE_IDX["Fraction of Lighting Energy to Case"], 1.0
            )
            p_as_nom = _float_field(
                ca, _CASE_IDX["Case Anti-Sweat Heater Power per Unit Length"], 0.0
            )
            f_as = _float_field(
                ca, _CASE_IDX["Fraction of Anti-Sweat Heater Energy to Case"], 0.0
            )
            as_ctrl = _field(
                ca, _CASE_IDX["Anti-Sweat Heater Control Type"], "None"
            ).casefold()
            rh_min = _float_field(
                ca, _CASE_IDX["Humidity at Zero Anti-Sweat Heater Energy"], -10.0
            )
            h_case = max(1.0e-6, _float_field(ca, _CASE_IDX["Case Height"], 1.5))
            p_def_nom = _float_field(
                ca, _CASE_IDX["Case Defrost Power per Unit Length"], 0.0
            )
            def_type = _field(ca, _CASE_IDX["Case Defrost Type"], "OffCycle").casefold()
            def_sched = _resolve_hourly_schedule(
                _field(ca, _CASE_IDX["Case Defrost Schedule Name"]),
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                0.0,
            )
            drip_name = _field(ca, _CASE_IDX["Case Defrost Drip-Down Schedule Name"])
            drip_sched = (
                _resolve_hourly_schedule(
                    drip_name,
                    const_scheds,
                    compact_scheds,
                    file_scheds,
                    search_dirs,
                    0.0,
                )
                if drip_name
                else def_sched
            )
            def_corr_type = _field(
                ca, _CASE_IDX["Defrost Energy Correction Curve Type"], "None"
            ).casefold()
            def_corr_curve = curves.get(
                _field(ca, _CASE_IDX["Defrost Energy Correction Curve Name"]).casefold()
            )
            cc_sched = _resolve_hourly_schedule(
                _field(ca, _CASE_IDX["Case Credit Fraction Schedule Name"]),
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                1.0,
            )

            is_active_def = (
                "hotgas" in def_type
                or "electric" in def_type
                or "hotfluid" in def_type
            )
            fan_off_frac = (
                drip_sched
                if is_active_def
                else np.zeros(8760, dtype=np.float64)
            )
            p_fan = f_fan_op * length * np.clip(1.0 - fan_off_frac, 0.0, 1.0)
            p_lt = f_lt_inst * length * lt_sched

            if as_ctrl == "none" or p_as_nom <= 0.0:
                p_as = np.zeros(8760, dtype=np.float64)
            elif as_ctrl == "relativehumidity":
                denom = max(1.0e-6, rh_r - rh_min)
                p_as = (
                    p_as_nom
                    * length
                    * np.clip(1.0 - (rh_r - rh_zone) / denom, 0.0, 1.0)
                )
            elif as_ctrl == "dewpoint":
                t_dp = _dewpoint_from_t_rh(t_zone, rh_zone)
                t_dp_r = float(
                    _dewpoint_from_t_rh(np.array([t_amb_r]), np.array([rh_r]))[0]
                )
                p_as = (
                    p_as_nom
                    * length
                    * np.clip((t_dp - t_case) / max(1.0e-6, t_dp_r - t_case), 0.0, 1.0)
                )
            elif as_ctrl == "heatbalance":
                t_dp = _dewpoint_from_t_rh(t_zone, rh_zone)
                t_dp_r = float(
                    _dewpoint_from_t_rh(np.array([t_amb_r]), np.array([rh_r]))[0]
                )
                r_case = (t_dp_r - t_case) / max(
                    1.0e-6, p_as_nom / h_case - (t_dp_r - t_amb_r) / CASE_R_AIR_M2_K_W
                )
                p_as = np.maximum(
                    0.0,
                    (
                        (t_dp - t_zone) * h_case / CASE_R_AIR_M2_K_W
                        + (t_dp - t_case) * h_case / r_case
                    )
                    * length,
                )
            else:
                p_as = np.full(8760, p_as_nom * length, dtype=np.float64)

            if def_corr_type == "casetemperaturemethod" and def_corr_curve is not None:
                c_val = float(_eval_curve_1d(def_corr_curve, t_case))
                def_ratio = np.clip(1.0 - (rh_r - rh_zone) * c_val, 0.0, 1.0)
            elif (
                def_corr_type == "relativehumiditymethod"
                and def_corr_curve is not None
            ):
                def_ratio = np.clip(_eval_curve_1d(def_corr_curve, rh_zone), 0.0, 1.0)
            elif def_corr_type == "dewpointmethod" and def_corr_curve is not None:
                t_dp = _dewpoint_from_t_rh(t_zone, rh_zone)
                def_ratio = np.clip(_eval_curve_1d(def_corr_curve, t_dp), 0.0, 1.0)
            else:
                def_ratio = np.ones(8760, dtype=np.float64)

            q_def_gross = p_def_nom * length * def_sched * def_ratio
            p_def_elec = (
                q_def_gross
                if "electric" in def_type
                else np.zeros(8760, dtype=np.float64)
            )
            tot_kwh_hr += (p_fan + p_lt + p_as + p_def_elec) / 1000.0

            if lat_type == "relativehumiditymethod":
                lat_ratio = np.maximum(0.0, _eval_curve_1d(lat_curve, rh_zone))
            elif lat_type == "dewpointmethod":
                t_dp = _dewpoint_from_t_rh(t_zone, rh_zone)
                lat_ratio = np.maximum(0.0, _eval_curve_1d(lat_curve, t_dp))
            else:
                c_val = float(_eval_curve_1d(lat_curve, t_case))
                lat_ratio = np.maximum(0.0, 1.0 - (rh_r - rh_zone) * c_val)

            q_lat = q_tot_r * lhr_r * rtf_r * cc_sched * lat_ratio * length * np.clip(
                1.0 - fan_off_frac, 0.0, 1.0
            )
            frost_melt_w = q_lat * (
                ICE_FUSION_J_KG / (ICE_FUSION_J_KG + WATER_VAP_J_KG)
            )
            q_def_load = (
                np.maximum(0.0, q_def_gross - frost_melt_w)
                if is_active_def
                else np.zeros(8760, dtype=np.float64)
            )
            q_ccsens_r = (
                q_tot_r * rtf_r * (1.0 - lhr_r)
                - f_lt_std * f_l
                - p_as_nom * f_as
                - f_fan_std
            ) * length
            denom_t = t_amb_r - t_case
            q_ccsens = (
                q_ccsens_r * ((t_zone - t_case) / denom_t) * cc_sched
                if abs(denom_t) > 1.0e-6
                else np.zeros(8760, dtype=np.float64)
            )
            q_evap_hr += np.maximum(
                0.0,
                q_ccsens + q_lat + p_fan + p_lt * f_l + p_as * f_as + q_def_load,
            )

        comp_kwh_hr = (q_evap_hr / cop_op) / 1000.0
        has_load = q_evap_hr > 0.0
        if cond_type != "watercooled":
            fan_mult = (
                np.clip(_eval_curve_1d(cond_fan_curve, t_cond), 0.0, 1.0)
                if cond_fan_curve is not None
                else np.ones(8760, dtype=np.float64)
            )
            cond_fan_kwh_hr = np.where(has_load, (cond_fan_w * fan_mult) / 1000.0, 0.0)
        else:
            cond_fan_kwh_hr = np.zeros(8760, dtype=np.float64)

        if cond_type == "evaporativelycooled":
            pump_raw = _field(
                rk, _RACK_IDX["Design Evaporative Condenser Water Pump Power"]
            )
            if pump_raw.casefold() == "autocalculate":
                evap_pump_w = EVAP_COND_PUMP_W_PER_W * q_rated_sum
            elif pump_raw:
                evap_pump_w = max(0.0, _to_float(pump_raw, 0.0))
            else:
                evap_pump_w = DEFAULT_EVAP_COND_PUMP_W
            evap_pump_kwh_hr = np.where(evap_avail, evap_pump_w / 1000.0, 0.0)
        else:
            evap_pump_kwh_hr = np.zeros(8760, dtype=np.float64)

        tot_kwh_hr += comp_kwh_hr + cond_fan_kwh_hr + evap_pump_kwh_hr

    return tot_kwh_hr


def compute_other_energy(
    idf_text: str,
    weather: WeatherSeries,
    *,
    zone_temps_c: dict[str, np.ndarray] | None = None,
    zone_rh_pct: dict[str, np.ndarray] | None = None,
    search_dirs: list[Path] | None = None,
) -> OtherEnergyResult:
    """Compute all non-HVAC EnergyPlus end uses from an IDF and weather series."""
    objects = parse_expidf(idf_text)
    dirs = list(search_dirs) if search_dirs is not None else []
    const_scheds, compact_scheds, file_scheds = _build_schedule_cache(objects, dirs)
    curves = _build_curve_map(objects)
    dry_bulb_hr, solcos_z_hr = _hourly_weather_arrays(weather)
    wet_bulb_hr: np.ndarray | None = None
    if weather.wet_bulb is not None:
        sph = max(1, int(weather.steps_per_hour))
        wb = np.asarray(weather.wet_bulb, dtype=np.float64)
        wet_bulb_hr = (
            wb.reshape(8760, sph).mean(axis=1)
            if wb.size == 8760 * sph and sph > 1
            else (wb if wb.size == 8760 else np.resize(wb, 8760))
        )

    z_temps_index = _normalize_zone_series_map(zone_temps_c)
    z_rh_index = _normalize_zone_series_map(zone_rh_pct)
    _, zone_areas, zone_mult, zone_lists, zone_people = _resolve_zone_structures(
        objects
    )

    tm_c = compute_water_mains_temp_c(
        dry_bulb_hr, objects, const_scheds, compact_scheds, file_scheds, dirs
    )
    idf_sph = _parse_steps_per_hour(objects)

    dhw_elec_hr = np.zeros(8760, dtype=np.float64)
    dhw_gas_hr = np.zeros(8760, dtype=np.float64)
    dhw_other_hr = np.zeros(8760, dtype=np.float64)
    dhw_by_fuel: dict[str, float] = {}
    for wh in (o for o in objects if o.obj_type == "WATERHEATER:MIXED"):
        fuels_hr, _ = _simulate_water_heater_mixed(
            wh,
            tm_c,
            dry_bulb_hr,
            z_temps_index,
            const_scheds,
            compact_scheds,
            file_scheds,
            curves,
            dirs,
            steps_per_hour=idf_sph,
        )
        for fname, arr in fuels_hr.items():
            kwh = float(np.sum(arr))
            dhw_by_fuel[fname] = dhw_by_fuel.get(fname, 0.0) + kwh
            if fname == "Electricity":
                dhw_elec_hr += arr
            elif fname == "NaturalGas":
                dhw_gas_hr += arr
            else:
                dhw_other_hr += arr

    dhw_district_hr = _compute_water_use_district_kwh(
        objects, tm_c, const_scheds, compact_scheds, file_scheds, dirs
    )

    lighting_hr = np.zeros(8760, dtype=np.float64)
    for lt in (o for o in objects if o.obj_type == "LIGHTS"):
        targets = _expand_zone_targets(_field(lt, 1), zone_areas, zone_lists)
        if not targets:
            continue
        sched = _resolve_hourly_schedule(
            _field(lt, 2), const_scheds, compact_scheds, file_scheds, dirs, 1.0
        )
        meth = _field(lt, 3, "LightingLevel").casefold()
        for zkey in targets:
            mult = zone_mult.get(zkey, 1.0)
            if meth == "watts/area":
                design_w = _float_field(lt, 5, 0.0) * zone_areas[zkey]
            elif meth == "watts/person":
                design_w = _float_field(lt, 6, 0.0) * zone_people.get(zkey, 0.0)
            else:
                design_w = _float_field(lt, 4, 0.0)
            lighting_hr += (design_w * mult * sched) / 1000.0

    elevators_hr = np.zeros(8760, dtype=np.float64)
    cooking_elec_hr = np.zeros(8760, dtype=np.float64)
    refrig_lumped_hr = np.zeros(8760, dtype=np.float64)
    general_equip_hr = np.zeros(8760, dtype=np.float64)
    other_equip_hr = np.zeros(8760, dtype=np.float64)

    for eq in (o for o in objects if o.obj_type == "ELECTRICEQUIPMENT"):
        targets = _expand_zone_targets(_field(eq, 1), zone_areas, zone_lists)
        if not targets:
            continue
        sched = _resolve_hourly_schedule(
            _field(eq, 2), const_scheds, compact_scheds, file_scheds, dirs, 1.0
        )
        meth = _field(eq, 3, "EquipmentLevel").casefold()
        subcat = _field(eq, 10, "General").casefold()
        for zkey in targets:
            mult = zone_mult.get(zkey, 1.0)
            if meth == "watts/area":
                design_w = _float_field(eq, 5, 0.0) * zone_areas[zkey]
            elif meth == "watts/person":
                design_w = _float_field(eq, 6, 0.0) * zone_people.get(zkey, 0.0)
            else:
                design_w = _float_field(eq, 4, 0.0)
            kwh_arr = (design_w * mult * sched) / 1000.0
            if subcat == "elevators":
                elevators_hr += kwh_arr
            elif subcat == "cooking":
                cooking_elec_hr += kwh_arr
            elif subcat == "refrigeration":
                refrig_lumped_hr += kwh_arr
            elif subcat in ("", "general"):
                general_equip_hr += kwh_arr
            else:
                other_equip_hr += kwh_arr

    equipment_hr = (
        general_equip_hr
        + cooking_elec_hr
        + refrig_lumped_hr
        + other_equip_hr
    )

    cooking_gas_hr = np.zeros(8760, dtype=np.float64)
    for ge in (o for o in objects if o.obj_type == "GASEQUIPMENT"):
        targets = _expand_zone_targets(_field(ge, 1), zone_areas, zone_lists)
        if not targets:
            continue
        sched = _resolve_hourly_schedule(
            _field(ge, 2), const_scheds, compact_scheds, file_scheds, dirs, 1.0
        )
        meth = _field(ge, 3, "EquipmentLevel").casefold()
        for zkey in targets:
            mult = zone_mult.get(zkey, 1.0)
            if meth == "watts/area":
                design_w = _float_field(ge, 5, 0.0) * zone_areas[zkey]
            elif meth == "watts/person":
                design_w = _float_field(ge, 6, 0.0) * zone_people.get(zkey, 0.0)
            else:
                design_w = _float_field(ge, 4, 0.0)
            cooking_gas_hr += (design_w * mult * sched) / 1000.0

    refrig_rack_hr = _compute_refrigeration_rack_kwh(
        objects,
        dry_bulb_hr,
        wet_bulb_hr,
        z_temps_index,
        z_rh_index,
        const_scheds,
        compact_scheds,
        file_scheds,
        curves,
        dirs,
    )

    ext_light_hr = np.zeros(8760, dtype=np.float64)
    for el in (o for o in objects if o.obj_type == "EXTERIOR:LIGHTS"):
        sched = _resolve_hourly_schedule(
            _field(el, 1), const_scheds, compact_scheds, file_scheds, dirs, 1.0
        )
        design_w = max(0.0, _float_field(el, 2, 0.0))
        ctrl = _field(el, 3, "AstronomicalClock").casefold()
        if ctrl == "astronomicalclock" and solcos_z_hr is not None:
            night_mask = np.where(solcos_z_hr <= 0.0, 1.0, 0.0)
            ext_light_hr += (design_w * sched * night_mask) / 1000.0
        else:
            ext_light_hr += (design_w * sched) / 1000.0

    ext_eq_elec = 0.0
    ext_eq_gas = 0.0
    ext_eq_other = 0.0
    for ef in (
        o
        for o in objects
        if o.obj_type in ("EXTERIOR:FUELEQUIPMENT", "EXTERIOR:WATEREQUIPMENT")
    ):
        if ef.obj_type == "EXTERIOR:WATEREQUIPMENT":
            continue
        fuel = _norm_fuel(_field(ef, 1, "Electricity"))
        sched = _resolve_hourly_schedule(
            _field(ef, 2), const_scheds, compact_scheds, file_scheds, dirs, 1.0
        )
        design_w = max(0.0, _float_field(ef, 3, 0.0))
        kwh = float(np.sum((design_w * sched) / 1000.0))
        if fuel == "Electricity":
            ext_eq_elec += kwh
        elif fuel == "NaturalGas":
            ext_eq_gas += kwh
        else:
            ext_eq_other += kwh

    dhw_elec = float(np.sum(dhw_elec_hr))
    dhw_gas = float(np.sum(dhw_gas_hr))
    dhw_district = float(np.sum(dhw_district_hr))
    dhw_other = float(np.sum(dhw_other_hr))
    dhw_tot = dhw_elec + dhw_gas + dhw_district + dhw_other

    elevators_elec = float(np.sum(elevators_hr))
    cooking_gas = float(np.sum(cooking_gas_hr))
    cooking_elec = float(np.sum(cooking_elec_hr))
    refrig_rack_elec = float(np.sum(refrig_rack_hr))
    refrig_lumped_elec = float(np.sum(refrig_lumped_hr))
    general_equip_elec = float(np.sum(general_equip_hr))
    other_equip_elec = float(np.sum(other_equip_hr))
    equipment_elec = float(np.sum(equipment_hr))
    lighting_elec = float(np.sum(lighting_hr))
    ext_light_elec = float(np.sum(ext_light_hr))

    non_hvac_elec = (
        dhw_elec
        + elevators_elec
        + equipment_elec
        + lighting_elec
        + ext_light_elec
        + ext_eq_elec
        + refrig_rack_elec
    )
    non_hvac_gas = dhw_gas + cooking_gas + ext_eq_gas
    non_hvac_district = dhw_district
    non_hvac_total = (
        non_hvac_elec + non_hvac_gas + non_hvac_district + dhw_other + ext_eq_other
    )

    return OtherEnergyResult(
        dhw_elec_kwh=dhw_elec,
        dhw_gas_kwh=dhw_gas,
        dhw_district_kwh=dhw_district,
        dhw_other_fuel_kwh=dhw_other,
        dhw_kwh=dhw_tot,
        elevators_elec_kwh=elevators_elec,
        cooking_gas_kwh=cooking_gas,
        cooking_elec_kwh=cooking_elec,
        refrigeration_rack_elec_kwh=refrig_rack_elec,
        refrigeration_lumped_elec_kwh=refrig_lumped_elec,
        refrigeration_kwh=refrig_rack_elec,
        general_equip_elec_kwh=general_equip_elec,
        other_equip_elec_kwh=other_equip_elec,
        equipment_elec_kwh=equipment_elec,
        lighting_elec_kwh=lighting_elec,
        exterior_lighting_elec_kwh=ext_light_elec,
        exterior_equipment_elec_kwh=ext_eq_elec,
        exterior_equipment_gas_kwh=ext_eq_gas,
        exterior_equipment_other_kwh=ext_eq_other,
        humidification_elec_kwh=0.0,
        heat_rejection_elec_kwh=0.0,
        heat_recovery_kwh=0.0,
        generators_kwh=0.0,
        non_hvac_elec_kwh=non_hvac_elec,
        non_hvac_gas_kwh=non_hvac_gas,
        non_hvac_district_kwh=non_hvac_district,
        non_hvac_total_kwh=non_hvac_total,
        hourly_dhw_elec_kwh=dhw_elec_hr,
        hourly_dhw_gas_kwh=dhw_gas_hr,
        hourly_dhw_district_kwh=dhw_district_hr,
        hourly_elevators_elec_kwh=elevators_hr,
        hourly_cooking_gas_kwh=cooking_gas_hr,
        hourly_refrigeration_elec_kwh=refrig_rack_hr,
        hourly_exterior_lighting_elec_kwh=ext_light_hr,
        hourly_equipment_elec_kwh=equipment_hr,
        hourly_lighting_elec_kwh=lighting_hr,
        dhw_by_fuel_kwh=dhw_by_fuel,
    )


def classify_system_type(idf_text: str) -> str:
    """Classify the primary HVACTemplate system type in an IDF."""
    objects = parse_expidf(idf_text)
    obj_types = {o.obj_type for o in objects}
    if "HVACTEMPLATE:SYSTEM:VAV" in obj_types:
        return "VAV"
    if "HVACTEMPLATE:SYSTEM:PACKAGEDVAV" in obj_types:
        return "PackagedVAV"
    if "HVACTEMPLATE:SYSTEM:UNITARYHEATPUMP:AIRTOAIR" in obj_types:
        return "UnitaryHeatPump"
    if "HVACTEMPLATE:SYSTEM:UNITARY" in obj_types:
        return "Unitary"
    if "HVACTEMPLATE:ZONE:WATERTOAIRHEATPUMP" in obj_types:
        return "WaterToAirHeatPump"
    if "HVACTEMPLATE:ZONE:FANCOIL" in obj_types:
        return "FanCoil"
    if "HVACTEMPLATE:ZONE:PTAC" in obj_types:
        return "PTAC"
    if "HVACTEMPLATE:ZONE:PTHP" in obj_types:
        return "PTHP"
    return "NoTemplate"


def _pooled_eui(df: pd.DataFrame, col: str) -> float:
    """Floor-area-weighted pooled EUI (kWh/m2)."""
    area = df["floor_area_m2"].to_numpy(dtype=np.float64)
    tot_area = float(np.sum(area))
    if tot_area <= 0.0:
        return 0.0
    vals = df[col].to_numpy(dtype=np.float64)
    return float(np.sum(vals * area) / tot_area)


def _metric_check(pred_val: float, key_val: float, pct_limit: float) -> dict[str, Any]:
    """Compare pred vs key using % limit when key >= 1 kWh/m2 else 0.5 kWh/m2."""
    diff = pred_val - key_val
    if abs(key_val) < T27_LOW_EUI_THRESHOLD:
        passed = abs(diff) <= T27_LOW_EUI_ABS_LIMIT
        pct_err = float("nan")
        rule = f"|diff|<={T27_LOW_EUI_ABS_LIMIT}"
    else:
        pct_err = 100.0 * diff / key_val
        passed = abs(pct_err) <= pct_limit
        rule = f"|err|<={pct_limit}%"
    return {
        "pred": pred_val,
        "key": key_val,
        "diff_kwh_m2": diff,
        "pct_err": pct_err,
        "rule": rule,
        "passed": passed,
    }


def score_physics_against_key(
    pred_df: pd.DataFrame,
    key_df: pd.DataFrame,
) -> dict[str, Any]:
    """Compute T27 scoring tables comparing predictions against the EnergyPlus key."""
    req_pred = {"cell", "stem", "floor_area_m2", *T27_END_USES}
    missing_pred = req_pred - set(pred_df.columns)
    if missing_pred:
        raise ValueError(f"Prediction table missing columns: {sorted(missing_pred)}")

    req_key = {"cell", "stem", "archetype", "floor_area_m2", *T27_END_USES}
    missing_key = req_key - set(key_df.columns)
    if missing_key:
        raise ValueError(f"Key table missing columns: {sorted(missing_key)}")

    pred = pred_df.copy()
    key = key_df.copy()
    pred["cell"] = pred["cell"].astype(str)
    pred["stem"] = pred["stem"].astype(str)
    key["cell"] = key["cell"].astype(str)
    key["stem"] = key["stem"].astype(str)

    raw_pred_pairs = set(zip(pred["cell"], pred["stem"]))
    key_pairs = sorted(set(zip(key["cell"], key["stem"])))
    missing_pairs = [pair for pair in key_pairs if pair not in raw_pred_pairs]
    missing_stems = sorted({stem for _, stem in missing_pairs})
    missing_cases = [f"{cell}:{stem}" for cell, stem in missing_pairs]

    not_covered: set[str] = set()
    if "hvac_covered" in pred.columns:
        flags = pred["hvac_covered"].astype(str).str.casefold()
        not_covered = set(pred.loc[flags != "true", "stem"].astype(str))
        pred = pred[~pred["stem"].astype(str).isin(not_covered)]
    not_covered_stems = sorted(not_covered)

    if "system_type" not in pred.columns:
        pred["system_type"] = "Unknown"
    if "archetype" not in pred.columns:
        merged_arch = key[["cell", "stem", "archetype"]].drop_duplicates()
        pred = pred.merge(merged_arch, on=["cell", "stem"], how="left")
        pred["archetype"] = pred["archetype"].fillna("Unknown")

    joined = pred.merge(
        key,
        on=["cell", "stem"],
        suffixes=("_pred", "_key"),
        how="inner",
    )
    if joined.empty:
        raise ValueError("No matching (cell, stem) rows between predictions and key")

    joined["floor_area_m2"] = joined["floor_area_m2_key"].astype(np.float64)
    joined["archetype"] = joined["archetype_key"].astype(str)
    joined["system_type"] = joined["system_type"].astype(str)

    base_rows = joined[joined["cell"] == "baseline"]
    eval_rows = base_rows if not base_rows.empty else joined

    def _pooled_block(sub: pd.DataFrame, pct_limit: float) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for col in (*T27_END_USES, "heat_rejection_eui_kwh_m2"):
            p_col = f"{col}_pred"
            k_col = f"{col}_key"
            if p_col not in sub.columns or k_col not in sub.columns:
                continue
            p_df = sub[["floor_area_m2", p_col]].rename(columns={p_col: col})
            k_df = sub[["floor_area_m2", k_col]].rename(columns={k_col: col})
            out[col] = _metric_check(
                _pooled_eui(p_df, col), _pooled_eui(k_df, col), pct_limit
            )
        return out

    pooled = _pooled_block(eval_rows, T27_POOLED_PCT_LIMIT)

    def _group_block(group_col: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for gval, sub in eval_rows.groupby(group_col, sort=True):
            n_bldg = int(len(sub))
            area = float(sub["floor_area_m2"].sum())
            metrics = _pooled_block(sub, T27_SUBGROUP_PCT_LIMIT)
            gated = n_bldg >= T27_SUBGROUP_MIN_COUNT
            all_pass = (
                all(metrics[u]["passed"] for u in T27_END_USES) if gated else True
            )
            rows.append(
                {
                    "group": str(gval),
                    "n_buildings": n_bldg,
                    "floor_area_m2": area,
                    "gated": gated,
                    "passed": all_pass,
                    "metrics": metrics,
                }
            )
        return rows

    by_building_type = _group_block("archetype")
    by_system_type = _group_block("system_type")

    p_tot = eval_rows["total_eui_kwh_m2_pred"].to_numpy(dtype=np.float64)
    k_tot = eval_rows["total_eui_kwh_m2_key"].to_numpy(dtype=np.float64)
    valid_tot = np.abs(k_tot) >= 1.0e-9
    rel_errs = (
        100.0 * (p_tot[valid_tot] - k_tot[valid_tot]) / k_tot[valid_tot]
        if np.any(valid_tot)
        else np.array([0.0], dtype=np.float64)
    )
    median_signed_pct = float(np.median(rel_errs))
    median_abs_pct = float(np.median(np.abs(rel_errs)))
    median_passed = median_abs_pct <= T27_MEDIAN_PCT_LIMIT

    savings: list[dict[str, Any]] = []
    if not base_rows.empty:
        base_idx = base_rows.set_index("stem")
        non_base_cells = [c for c in joined["cell"].unique() if c != "baseline"]
        for cell_name in sorted(non_base_cells):
            cdf = joined[joined["cell"] == cell_name].set_index("stem")
            common = base_idx.index.intersection(cdf.index)
            if common.empty:
                continue
            b_sub = base_idx.loc[common]
            c_sub = cdf.loc[common]
            b_area = b_sub["floor_area_m2"].to_numpy(dtype=np.float64)
            tot_a = float(np.sum(b_area))
            pb = float(
                np.sum(
                    b_sub["total_eui_kwh_m2_pred"].to_numpy(dtype=np.float64) * b_area
                )
                / tot_a
            )
            pc = float(
                np.sum(
                    c_sub["total_eui_kwh_m2_pred"].to_numpy(dtype=np.float64) * b_area
                )
                / tot_a
            )
            kb = float(
                np.sum(
                    b_sub["total_eui_kwh_m2_key"].to_numpy(dtype=np.float64) * b_area
                )
                / tot_a
            )
            kc = float(
                np.sum(
                    c_sub["total_eui_kwh_m2_key"].to_numpy(dtype=np.float64) * b_area
                )
                / tot_a
            )
            p_sav = 100.0 * (pb - pc) / pb if pb > 0.0 else 0.0
            k_sav = 100.0 * (kb - kc) / kb if kb > 0.0 else 0.0
            diff_pp = p_sav - k_sav

            sign_ok = True
            wrong_sign_groups: list[str] = []
            for grp_col in ("archetype", "system_type"):
                for gval in b_sub[grp_col].unique():
                    mask = (b_sub[grp_col] == gval).to_numpy()
                    ga = b_area[mask]
                    gs = float(np.sum(ga))
                    if gs <= 0.0:
                        continue
                    g_pb = float(
                        np.sum(
                            b_sub["total_eui_kwh_m2_pred"].to_numpy(dtype=np.float64)[
                                mask
                            ]
                            * ga
                        )
                        / gs
                    )
                    g_pc = float(
                        np.sum(
                            c_sub["total_eui_kwh_m2_pred"].to_numpy(dtype=np.float64)[
                                mask
                            ]
                            * ga
                        )
                        / gs
                    )
                    g_kb = float(
                        np.sum(
                            b_sub["total_eui_kwh_m2_key"].to_numpy(dtype=np.float64)[
                                mask
                            ]
                            * ga
                        )
                        / gs
                    )
                    g_kc = float(
                        np.sum(
                            c_sub["total_eui_kwh_m2_key"].to_numpy(dtype=np.float64)[
                                mask
                            ]
                            * ga
                        )
                        / gs
                    )
                    g_ps = g_pb - g_pc
                    g_ks = g_kb - g_kc
                    if abs(g_ks) > 0.05 and (g_ps * g_ks) < 0.0:
                        sign_ok = False
                        wrong_sign_groups.append(f"{grp_col}={gval}")

            savings.append(
                {
                    "cell": cell_name,
                    "n_buildings": int(len(common)),
                    "pred_saving_pct": p_sav,
                    "key_saving_pct": k_sav,
                    "diff_pp": diff_pp,
                    "sign_ok": sign_ok,
                    "wrong_sign_groups": wrong_sign_groups,
                    "passed": abs(diff_pp) <= T27_SAVING_PP_LIMIT and sign_ok,
                }
            )

    overall_pass = (
        len(missing_pairs) == 0
        and len(not_covered_stems) == 0
        and all(pooled[u]["passed"] for u in T27_END_USES)
        and all(r["passed"] for r in by_building_type)
        and all(r["passed"] for r in by_system_type)
        and median_passed
        and all(s["passed"] for s in savings)
    )
    return {
        "n_key_cases": len(key_pairs),
        "n_missing_cases": len(missing_pairs),
        "n_missing_buildings": len(missing_stems),
        "missing_cases": missing_cases,
        "missing_stems": missing_stems,
        "n_not_covered_buildings": len(not_covered_stems),
        "not_covered_stems": not_covered_stems,
        "n_matched_cases": int(len(joined)),
        "n_eval_buildings": int(len(eval_rows)),
        "pooled": pooled,
        "by_building_type": by_building_type,
        "by_system_type": by_system_type,
        "median_signed_pct": median_signed_pct,
        "median_abs_pct": median_abs_pct,
        "median_passed": median_passed,
        "savings": savings,
        "overall_pass": overall_pass,
    }


def format_t27_table(score: dict[str, Any]) -> str:
    """Format T27 scoring results into a readable summary table."""
    lines: list[str] = []
    lines.append(
        f"T27 Physics Score | cases={score['n_matched_cases']} "
        f"| eval_buildings={score['n_eval_buildings']} "
        f"| overall={'PASS' if score['overall_pass'] else 'FAIL'}"
    )
    if score.get("n_missing_cases"):
        lines.append(
            f"Missing from predictions (FAIL): "
            f"{score['n_missing_cases']} cases, "
            f"{score['n_missing_buildings']} buildings: "
            f"{', '.join(score['missing_stems'])}"
        )
    if score.get("n_not_covered_buildings"):
        stems = score.get("not_covered_stems", [])
        detail = f": {', '.join(stems)}" if stems else ""
        lines.append(
            f"Not covered (no simulated HVAC system), FAIL: "
            f"{score['n_not_covered_buildings']} buildings{detail}"
        )
    lines.append("")
    lines.append("1. Pooled EUI (kWh/m2)")
    lines.append(
        f"{'EndUse':<26} {'Pred':>9} {'Key':>9} {'Diff':>9} {'Err%':>8} {'Status':>7}"
    )
    for col, m in score["pooled"].items():
        err_s = f"{m['pct_err']:+.2f}%" if not math.isnan(m["pct_err"]) else "   n/a"
        st = "PASS" if m["passed"] else "FAIL"
        if col == "heat_rejection_eui_kwh_m2":
            st = "INFO"
        lines.append(
            f"{col:<26} {m['pred']:9.3f} {m['key']:9.3f} "
            f"{m['diff_kwh_m2']:+9.3f} {err_s:>8} {st:>7}"
        )

    lines.append("")
    lines.append(
        f"2. Median building total error: abs={score['median_abs_pct']:.2f}%, "
        f"signed={score['median_signed_pct']:+.2f}% "
        f"({'PASS' if score['median_passed'] else 'FAIL'})"
    )

    for title, rows in (
        ("3. By Building Type", score["by_building_type"]),
        ("4. By System Type", score["by_system_type"]),
    ):
        lines.append("")
        lines.append(title)
        lines.append(
            f"{'Group':<24} {'N':>4} {'Heat%':>8} {'Cool%':>8} "
            f"{'Fan%':>8} {'Pump%':>8} {'Tot%':>8} {'Gate':>7}"
        )
        for r in rows:
            m = r["metrics"]
            vals = []
            for u in T27_END_USES:
                pe = m[u]["pct_err"]
                vals.append(
                    f"{m[u]['diff_kwh_m2']:+.2f}u"
                    if math.isnan(pe)
                    else f"{pe:+.2f}%"
                )
            gate = (
                ("PASS" if r["passed"] else "FAIL")
                if r["gated"]
                else "n<30"
            )
            lines.append(
                f"{r['group']:<24} {r['n_buildings']:4d} "
                + " ".join(f"{v:>8}" for v in vals)
                + f" {gate:>7}"
            )

    if score["savings"]:
        lines.append("")
        lines.append("5. Saving per Measure (vs baseline)")
        lines.append(
            f"{'Cell':<32} {'N':>4} {'Pred%':>8} {'Key%':>8} "
            f"{'DiffPP':>8} {'Sign':>6} {'Status':>7}"
        )
        for s in score["savings"]:
            st = "PASS" if s["passed"] else "FAIL"
            sgn = "OK" if s["sign_ok"] else "BAD"
            lines.append(
                f"{s['cell']:<32} {s['n_buildings']:4d} {s['pred_saving_pct']:7.2f}% "
                f"{s['key_saving_pct']:7.2f}% {s['diff_pp']:+8.2f} {sgn:>6} {st:>7}"
            )
    return "\n".join(lines)
