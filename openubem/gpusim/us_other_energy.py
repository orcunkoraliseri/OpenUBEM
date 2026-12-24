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
DEFAULT_MAINS_TEMP_C: float = 10.0
DEFAULT_ZONE_AMBIENT_C: float = 22.0
DEFAULT_ZONE_RH_PCT: float = 50.0
DEFAULT_WATER_HEATER_MAX_TEMP_C: float = 82.22
ICE_FUSION_J_KG: float = 334_000.0
WATER_VAP_J_KG: float = 2_501_000.0
CASE_R_AIR_M2_K_W: float = 0.3169
EVAP_COND_PUMP_W_PER_W: float = 0.004266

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
        zname = _field(obj, 0)
        if not zname:
            continue
        zkey = zname.casefold()
        zone_names.append(zname)
        zone_area_declared[zkey] = _float_field(obj, 9, 0.0)
        mult = max(1.0, _float_field(obj, 5, 1.0))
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


def _simulate_water_heater_mixed(
    wh: ParsedIdfObject,
    tm_c: np.ndarray,
    dry_bulb_hr_c: np.ndarray,
    zone_temps_c: dict[str, np.ndarray],
    const_scheds: dict[str, float],
    compact_scheds: dict[str, np.ndarray],
    file_scheds: dict[str, ParsedIdfObject],
    curves: dict[str, ParsedIdfObject],
    search_dirs: list[Path],
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Simulate WaterHeater:Mixed per EnergyPlus Engineering Ref §19.3.1."""
    tank_vol = max(_float_field(wh, 1, 0.3785), 0.00379)
    t_set_hr = _resolve_hourly_schedule(
        _field(wh, 2),
        const_scheds,
        compact_scheds,
        file_scheds,
        search_dirs,
        60.0,
    )
    deadband = max(0.0, _float_field(wh, 3, 0.0))
    t_max = _float_field(wh, 4, DEFAULT_WATER_HEATER_MAX_TEMP_C)
    ctrl = _field(wh, 5, "Cycle").casefold()
    cap_max = max(0.0, _float_field(wh, 6, 0.0))
    cap_min = max(0.0, _float_field(wh, 7, 0.0))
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
        zkey = _field(wh, 21).casefold()
        t_amb_hr = zone_temps_c.get(
            zkey, np.full(8760, DEFAULT_ZONE_AMBIENT_C, dtype=np.float64)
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

    m_dot_cp_hr = pk_flow * flow_frac_hr * WATER_RHO_CP_J_M3_K
    q_draw_req = m_dot_cp_hr * (t_set_hr - t_cold_hr)
    q_loss_ss = ua_on * (t_set_hr - t_amb_hr)
    q_ss_net = q_draw_req + q_loss_ss - p_on_rate * f_on_tank

    can_closed_form = (
        deadband == 0.0
        and abs(ua_on - ua_off) < 1.0e-9
        and p_off_rate == 0.0
        and p_on_rate == 0.0
        and plf_curve is None
        and float(np.max(q_ss_net)) <= cap_max
    )
    if can_closed_form:
        q_heat_hr = np.maximum(q_ss_net, 0.0) / 1000.0
        fuel_hr = q_heat_hr / eff
        return {fuel_heater: fuel_hr}, q_heat_hr

    m_cp = tank_vol * WATER_RHO_CP_J_M3_K
    dt = 3600.0
    t_tank = float(t_set_hr[0])
    heater_on = False
    q_heat_hr = np.zeros(8760, dtype=np.float64)
    fuel_arrays: dict[str, np.ndarray] = {}

    def _add_fuel(f_name: str, hr_idx: int, val_kwh: float) -> None:
        if val_kwh <= 0.0:
            return
        if f_name not in fuel_arrays:
            fuel_arrays[f_name] = np.zeros(8760, dtype=np.float64)
        fuel_arrays[f_name][hr_idx] += val_kwh

    for h in range(8760):
        t_set = float(t_set_hr[h])
        t_cut_in = t_set - deadband
        t_amb = float(t_amb_hr[h])
        t_use = float(t_cold_hr[h])
        mc_use = float(m_dot_cp_hr[h])
        if ctrl == "modulate":
            q_req = (
                mc_use * (t_set - t_use)
                + ua_on * (t_set - t_amb)
                - p_on_rate * f_on_tank
            )
            if cap_min <= q_req <= cap_max:
                q_h = q_req
                t_tank = t_set
                rt = 1.0
                plr = q_h / max(cap_max, 1.0e-9)
                plf = float(_eval_curve_1d(plf_curve, plr))
                plf = max(0.1, plf)
                q_heat_hr[h] = q_h / 1000.0
                _add_fuel(fuel_heater, h, (q_h / 1000.0) / (eff * plf))
                _add_fuel(fuel_on, h, (p_on_rate / 1000.0) * rt)
                continue

        t_rem = dt
        q_tot_j = 0.0
        on_time = 0.0
        off_time = 0.0
        if t_tank <= t_cut_in:
            heater_on = True
        elif t_tank >= t_set:
            heater_on = False

        def _step_segment_time(
            t_start: float, t_target_val: float, is_on: bool, max_dt: float
        ) -> tuple[float, float, bool]:
            ua_val = ua_on if is_on else ua_off
            q_h_val = cap_max if is_on else 0.0
            q_p_val = p_on_rate * f_on_tank if is_on else p_off_rate * f_off_tank
            b_val = -(ua_val + mc_use) / m_cp
            a_val = (q_h_val + q_p_val + ua_val * t_amb + mc_use * t_use) / m_cp
            if abs(b_val) > 1.0e-12:
                t_inf = -a_val / b_val
                t_end = t_inf + (t_start - t_inf) * math.exp(b_val * max_dt)
                crossed = (
                    is_on and t_end >= t_target_val and t_start < t_target_val
                ) or (
                    (not is_on) and t_end <= t_target_val and t_start > t_target_val
                )
                if crossed:
                    ratio_ln = (t_target_val - t_inf) / (t_start - t_inf)
                    seg = min(
                        max_dt,
                        max(0.0, math.log(max(ratio_ln, 1.0e-12)) / b_val),
                    )
                    return seg, t_target_val, True
                return max_dt, min(t_end, t_max), False
            t_end = t_start + a_val * max_dt
            crossed = (is_on and a_val > 0.0 and t_end >= t_target_val) or (
                (not is_on) and a_val < 0.0 and t_end <= t_target_val
            )
            if crossed and abs(a_val) > 1.0e-12:
                seg = min(max_dt, max(0.0, (t_target_val - t_start) / a_val))
                return seg, t_target_val, True
            return max_dt, min(t_end, t_max), False

        for _ in range(4):
            if t_rem <= 1.0e-6:
                break
            t_target = t_set if heater_on else t_cut_in
            t_seg, t_tank, hit = _step_segment_time(t_tank, t_target, heater_on, t_rem)
            if heater_on:
                q_tot_j += cap_max * t_seg
                on_time += t_seg
            else:
                off_time += t_seg
            t_rem -= t_seg
            if hit and t_rem > 1.0e-6:
                heater_on = not heater_on
                if deadband > 1.0e-6:
                    t_on_full, _, hit_on = _step_segment_time(
                        t_cut_in, t_set, True, t_rem
                    )
                    t_off_full, _, hit_off = _step_segment_time(
                        t_set, t_cut_in, False, t_rem
                    )
                    t_cyc = t_on_full + t_off_full
                    if hit_on and hit_off and t_cyc > 1.0e-6 and t_rem >= t_cyc:
                        n_cyc = int(t_rem // t_cyc)
                        q_tot_j += n_cyc * cap_max * t_on_full
                        on_time += n_cyc * t_on_full
                        off_time += n_cyc * t_off_full
                        t_rem -= n_cyc * t_cyc

        q_kwh = q_tot_j * J_TO_KWH
        q_heat_hr[h] = q_kwh
        rt_frac = on_time / dt
        off_frac = off_time / dt
        if q_kwh > 0.0:
            plr = (q_tot_j / max(on_time, 1.0e-9)) / max(cap_max, 1.0e-9)
            plf = max(0.1, float(_eval_curve_1d(plf_curve, plr)))
            _add_fuel(fuel_heater, h, q_kwh / (eff * plf))
        _add_fuel(fuel_on, h, (p_on_rate / 1000.0) * rt_frac)
        _add_fuel(fuel_off, h, (p_off_rate / 1000.0) * off_frac)

    if fuel_heater not in fuel_arrays:
        fuel_arrays[fuel_heater] = np.zeros(8760, dtype=np.float64)
    return fuel_arrays, q_heat_hr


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
    zone_temps_c: dict[str, np.ndarray],
    zone_rh_pct: dict[str, np.ndarray],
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
        _field(o, 0).casefold(): o
        for o in objects
        if o.obj_type == "REFRIGERATION:CASE" and _field(o, 0)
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
        heat_loc = _field(rk, 1, "Outdoors").casefold()
        cop_des = max(1.0e-6, _float_field(rk, 2, 2.0))
        cop_curve = curves.get(_field(rk, 3).casefold())
        cond_fan_w = max(0.0, _float_field(rk, 4, 250.0))
        cond_fan_curve = curves.get(_field(rk, 5).casefold())
        cond_type = _field(rk, 6, "AirCooled").casefold()
        evap_eff = _float_field(rk, 16, 0.9)
        list_name = _field(rk, 24).casefold()
        case_keys = lists.get(list_name, [list_name] if list_name in cases else [])

        if heat_loc == "zone":
            zkey = _field(rk, 23).casefold()
            t_cond = zone_temps_c.get(
                zkey, np.full(8760, DEFAULT_ZONE_AMBIENT_C, dtype=np.float64)
            )
        elif cond_type == "evaporativelycooled" and wet_bulb_hr_c is not None:
            t_cond = wet_bulb_hr_c + (1.0 - evap_eff) * (dry_bulb_hr_c - wet_bulb_hr_c)
        else:
            t_cond = dry_bulb_hr_c

        cop_op = np.maximum(1.0e-6, cop_des * _eval_curve_1d(cop_curve, t_cond))
        q_evap_hr = np.zeros(8760, dtype=np.float64)
        q_rated_sum = 0.0

        for ck in case_keys:
            ca = cases.get(ck)
            if ca is None:
                continue
            zkey = _field(ca, 2).casefold()
            t_zone = zone_temps_c.get(
                zkey, np.full(8760, DEFAULT_ZONE_AMBIENT_C, dtype=np.float64)
            )
            rh_zone = zone_rh_pct.get(
                zkey, np.full(8760, DEFAULT_ZONE_RH_PCT, dtype=np.float64)
            )
            t_amb_r = _float_field(ca, 3, 23.9)
            rh_r = _float_field(ca, 4, 55.0)
            q_tot_r = _float_field(ca, 5, 0.0)
            lhr_r = _float_field(ca, 6, 0.0)
            rtf_r = _float_field(ca, 7, 0.85)
            length = max(0.0, _float_field(ca, 8, 0.0))
            t_case = _float_field(ca, 9, 0.0)
            q_rated_sum += q_tot_r * length

            lat_type = _field(ca, 10, "CaseTemperatureMethod").casefold()
            lat_curve = curves.get(_field(ca, 11).casefold())
            f_fan_std = _float_field(ca, 12, 0.0)
            f_fan_op = _float_field(ca, 13, f_fan_std)
            f_lt_std = _float_field(ca, 14, 0.0)
            f_lt_inst = _float_field(ca, 15, f_lt_std)
            lt_sched = _resolve_hourly_schedule(
                _field(ca, 16),
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                1.0,
            )
            f_l = _float_field(ca, 17, 1.0)
            p_as_nom = _float_field(ca, 18, 0.0)
            f_as = _float_field(ca, 19, 0.0)
            as_ctrl = _field(ca, 20, "None").casefold()
            rh_min = _float_field(ca, 21, -10.0)
            h_case = max(1.0e-6, _float_field(ca, 22, 1.5))
            p_def_nom = _float_field(ca, 24, 0.0)
            def_type = _field(ca, 25, "OffCycle").casefold()
            def_sched = _resolve_hourly_schedule(
                _field(ca, 26),
                const_scheds,
                compact_scheds,
                file_scheds,
                search_dirs,
                0.0,
            )
            drip_name = _field(ca, 27)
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
            def_corr_type = _field(ca, 28, "None").casefold()
            def_corr_curve = curves.get(_field(ca, 29).casefold())
            cc_sched = _resolve_hourly_schedule(
                _field(ca, 33),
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
            evap_pump_kwh_hr = np.full(
                8760, (EVAP_COND_PUMP_W_PER_W * q_rated_sum) / 1000.0, dtype=np.float64
            )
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

    z_temps_norm = {
        k.casefold(): np.asarray(v, dtype=np.float64)
        for k, v in (zone_temps_c or {}).items()
    }
    z_rh_norm = {
        k.casefold(): np.asarray(v, dtype=np.float64)
        for k, v in (zone_rh_pct or {}).items()
    }
    _, zone_areas, zone_mult, zone_lists, zone_people = _resolve_zone_structures(
        objects
    )

    tm_c = compute_water_mains_temp_c(
        dry_bulb_hr, objects, const_scheds, compact_scheds, file_scheds, dirs
    )

    dhw_elec_hr = np.zeros(8760, dtype=np.float64)
    dhw_gas_hr = np.zeros(8760, dtype=np.float64)
    dhw_other_hr = np.zeros(8760, dtype=np.float64)
    dhw_by_fuel: dict[str, float] = {}
    for wh in (o for o in objects if o.obj_type == "WATERHEATER:MIXED"):
        fuels_hr, _ = _simulate_water_heater_mixed(
            wh,
            tm_c,
            dry_bulb_hr,
            z_temps_norm,
            const_scheds,
            compact_scheds,
            file_scheds,
            curves,
            dirs,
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
        z_temps_norm,
        z_rh_norm,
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
    not_covered: set[str] = set()
    if "hvac_covered" in pred.columns:
        flags = pred["hvac_covered"].astype(str).str.casefold()
        not_covered = set(pred.loc[flags != "true", "stem"].astype(str))
        pred = pred[~pred["stem"].astype(str).isin(not_covered)]
    pred["cell"] = pred["cell"].astype(str)
    pred["stem"] = pred["stem"].astype(str)
    key["cell"] = key["cell"].astype(str)
    key["stem"] = key["stem"].astype(str)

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
        all(pooled[u]["passed"] for u in T27_END_USES)
        and all(r["passed"] for r in by_building_type)
        and all(r["passed"] for r in by_system_type)
        and median_passed
        and all(s["passed"] for s in savings)
    )
    return {
        "n_not_covered_buildings": len(not_covered),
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
    if score.get("n_not_covered_buildings"):
        lines.append(
            f"Not covered (no simulated HVAC system), left out: "
            f"{score['n_not_covered_buildings']} buildings"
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
