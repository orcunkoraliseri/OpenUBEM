"""U.S. OpenUBEM IDF adapter and text-level retrofit applier for ``gpusim``."""

from __future__ import annotations

import math
import re

from openubem.gpusim.subset import ParsedIdfObject, parse_expidf

_DESIGN_DAY_KEYWORDS: tuple[str, ...] = ("winterdesignday", "summerdesignday")
_NON_WORKDAY_KEYWORDS: tuple[str, ...] = (
    "weekend",
    "holiday",
    "saturday",
    "sunday",
    "customday1",
    "customday2",
    "allotherdays",
)
_ENVELOPE_SURFACE_TYPES: frozenset[str] = frozenset(
    {"wall", "roof", "ceiling", "floor"}
)
_ENVELOPE_BOUNDARIES: frozenset[str] = frozenset(
    {
        "outdoors",
        "ground",
        "groundfcfactormethod",
        "groundslabpreprocessoraverage",
        "othersidecoefficients",
    }
)
_UNTIL_RE = re.compile(r"^until\s*:\s*(\d{1,2})\s*:\s*(\d{2})", re.IGNORECASE)

_STRIP_EXACT_TYPES: frozenset[str] = frozenset(
    {
        "WATERHEATER:MIXED",
        "WATERUSE:CONNECTIONS",
        "WATERUSE:EQUIPMENT",
        "SITE:WATERMAINSTEMPERATURE",
    }
)
_STRIP_PREFIXES: tuple[str, ...] = (
    "CURVE:",
    "HVACTEMPLATE:PLANT:",
    "HVACTEMPLATE:SYSTEM:",
    "REFRIGERATION:",
    "GENERATOR:",
    "ELECTRICLOADCENTER:",
)
_ZONELIST_USER_TYPES: frozenset[str] = frozenset(
    {
        "LIGHTS",
        "PEOPLE",
        "ELECTRICEQUIPMENT",
        "GASEQUIPMENT",
        "ZONEINFILTRATION:DESIGNFLOWRATE",
        "ZONEVENTILATION:DESIGNFLOWRATE",
    }
)

_MEASURE_ALIASES: dict[str, str] = {
    "lighting_led": "lighting_power_density",
    "lighting_power_density": "lighting_power_density",
    "thermostat_setback": "thermostat_setback",
    "infiltration_airtightness": "infiltration_tightening",
    "infiltration_tightening": "infiltration_tightening",
}


def _field(obj: ParsedIdfObject, index: int, default: str = "") -> str:
    if index >= len(obj.fields):
        return default
    val = obj.fields[index].strip()
    return val if val else default


def _to_float(raw: str, default: float | None = 0.0) -> float | None:
    text = raw.strip()
    if not text:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def _format_idf_object(raw_type: str, fields: list[str]) -> str:
    if not fields:
        return f"{raw_type};"
    return f"{raw_type},\n  " + ",\n  ".join(fields) + ";"


def _should_strip_for_gpusim(obj_type: str) -> bool:
    if obj_type in _STRIP_EXACT_TYPES:
        return True
    if obj_type.startswith(_STRIP_PREFIXES):
        return True
    if obj_type.startswith("HVACTEMPLATE:ZONE:") and (
        obj_type != "HVACTEMPLATE:ZONE:IDEALLOADSAIRSYSTEM"
    ):
        return True
    return False


def _zone_lists(
    objects: list[ParsedIdfObject], zone_names: list[str]
) -> dict[str, list[str]]:
    zones = {name.casefold(): name for name in zone_names}
    lists: dict[str, list[str]] = {}
    for obj in objects:
        if obj.obj_type != "ZONELIST":
            continue
        list_name = _field(obj, 0)
        members: list[str] = []
        for raw in obj.fields[1:]:
            member = raw.strip()
            if not member:
                continue
            if member.casefold() not in zones:
                raise ValueError(
                    f"ZoneList {list_name!r} names unknown zone {member!r}"
                )
            members.append(zones[member.casefold()])
        lists[list_name.casefold()] = members
    return lists


def adapt_us_idf_for_gpusim(idf_text: str) -> tuple[str, dict[str, int]]:
    """Strip HVAC, DHW and generation objects and emit IdealLoads per zone.

    Objects naming a ``ZoneList`` become one copy per zone, and the list is
    dropped.

    Args:
        idf_text: Raw EnergyPlus IDF text built for U.S. archetypes.

    Returns:
        Tuple ``(adapted_idf_text, summary_counts)`` where ``summary_counts``
        reports ``zones``, ``thermostats``, ``stripped_objects``, and
        ``ideal_loads_emitted``.

    Raises:
        ValueError: A ``ZoneList`` names an unknown zone, or is used by an
            object type that cannot be expanded.
    """
    objects = parse_expidf(idf_text)
    thermostat_names: dict[str, str] = {}
    zone_names: list[str] = []
    zone_to_stripped_tstat: dict[str, str] = {}
    has_ideal_loads = False
    kept_blocks: list[str] = []
    stripped_count = 0

    for obj in objects:
        if obj.obj_type == "HVACTEMPLATE:THERMOSTAT":
            tname = _field(obj, 0)
            if tname:
                thermostat_names[tname.casefold()] = tname
        elif obj.obj_type == "ZONE":
            zname = _field(obj, 0)
            if zname:
                zone_names.append(zname)
        elif obj.obj_type == "HVACTEMPLATE:ZONE:IDEALLOADSAIRSYSTEM":
            has_ideal_loads = True

    zone_lists = _zone_lists(objects, zone_names)

    for obj in objects:
        if obj.obj_type == "ZONELIST":
            continue
        if zone_lists:
            if obj.obj_type in _ZONELIST_USER_TYPES:
                members = zone_lists.get(_field(obj, 1).casefold())
                if members is not None:
                    for zone in members:
                        fields = [f"{zone} {_field(obj, 0)}", zone, *obj.fields[2:]]
                        kept_blocks.append(_format_idf_object(obj.raw_type, fields))
                    continue
            else:
                used = [
                    f.strip()
                    for f in obj.fields[1:]
                    if f.strip().casefold() in zone_lists
                ]
                if used:
                    raise ValueError(
                        f"ZoneList {used[0]!r} is used by unsupported object type "
                        f"{obj.raw_type}"
                    )
        if _should_strip_for_gpusim(obj.obj_type):
            stripped_count += 1
            if obj.obj_type.startswith("HVACTEMPLATE:ZONE:") and len(obj.fields) >= 2:
                z_ref = _field(obj, 0).casefold()
                for cand in obj.fields[1:4]:
                    ckey = cand.strip().casefold()
                    if ckey and ckey in thermostat_names:
                        zone_to_stripped_tstat[z_ref] = thermostat_names[ckey]
                        break
            continue
        kept_blocks.append(_format_idf_object(obj.raw_type, obj.fields))

    ideal_emitted = 0
    if not has_ideal_loads:
        sole_tstat = (
            next(iter(thermostat_names.values()))
            if len(thermostat_names) == 1
            else ""
        )
        for zname in zone_names:
            zkey = zname.casefold()
            tstat = thermostat_names.get(f"{zkey}_thermostat")
            if tstat is None:
                tstat = zone_to_stripped_tstat.get(zkey, sole_tstat)
            fields = [
                zname,
                tstat,
                "",
                "50",
                "13",
                "0.0156",
                "0.0077",
                "NoLimit",
                "",
                "",
                "NoLimit",
            ]
            kept_blocks.append(
                _format_idf_object("HVACTemplate:Zone:IdealLoadsAirSystem", fields)
            )
            ideal_emitted += 1

    summary = {
        "zones": len(zone_names),
        "thermostats": len(thermostat_names),
        "stripped_objects": stripped_count,
        "ideal_loads_emitted": ideal_emitted,
    }
    return "\n\n".join(kept_blocks) + "\n", summary


def _surface_polygon_area(fields: list[str]) -> float:
    """Compute planar polygon area via Newell's method from BuildingSurface fields."""
    n_verts_raw = _to_float(fields[9], default=None) if len(fields) > 9 else None
    coord_tokens = fields[10:] if len(fields) > 10 else []
    n_avail = len(coord_tokens) // 3
    n_verts = int(round(n_verts_raw)) if n_verts_raw is not None else n_avail
    if n_verts <= 0 or n_verts > n_avail:
        n_verts = n_avail
    if n_verts < 3:
        return 0.0
    pts: list[tuple[float, float, float]] = []
    for idx in range(n_verts):
        base = idx * 3
        x = _to_float(coord_tokens[base], default=None)
        y = _to_float(coord_tokens[base + 1], default=None)
        z = _to_float(coord_tokens[base + 2], default=None)
        if x is None or y is None or z is None:
            return 0.0
        pts.append((x, y, z))
    nx = 0.0
    ny = 0.0
    nz = 0.0
    for idx in range(n_verts):
        x0, y0, z0 = pts[idx]
        x1, y1, z1 = pts[(idx + 1) % n_verts]
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


def _zone_floor_areas(objects: list[ParsedIdfObject]) -> dict[str, float]:
    areas: dict[str, float] = {}
    for obj in objects:
        if obj.obj_type != "BUILDINGSURFACE:DETAILED":
            continue
        stype = _field(obj, 1).casefold()
        if stype != "floor":
            continue
        zkey = _field(obj, 3).casefold()
        if not zkey:
            continue
        areas[zkey] = areas.get(zkey, 0.0) + _surface_polygon_area(obj.fields)
    return areas


def _apply_lighting_measure(
    objects: list[ParsedIdfObject],
    archetype_id: str,
    spec: dict[str, object],
) -> bool:
    in_scope = spec.get("in_scope_archetypes", [])
    if in_scope and archetype_id not in in_scope:
        return False
    params = spec.get("parameters", {})
    if not isinstance(params, dict):
        return False
    target_lpd = float(params.get("target_lpd_w_m2", 6.0))
    floor_areas = _zone_floor_areas(objects)
    changed = False
    for obj in objects:
        if obj.obj_type != "LIGHTS":
            continue
        method = _field(obj, 3, "Watts/Area").casefold()
        if method == "watts/area":
            while len(obj.fields) <= 5:
                obj.fields.append("")
            cur = _to_float(obj.fields[5], default=0.0)
            if cur is not None and cur > 0.0 and cur > target_lpd:
                obj.fields[5] = f"{target_lpd:g}"
                changed = True
        elif method in ("lightinglevel", "lighting level"):
            zkey = _field(obj, 1).casefold()
            area = floor_areas.get(zkey, 0.0)
            if area > 0.0 and len(obj.fields) > 4:
                cur_w = _to_float(obj.fields[4], default=0.0)
                if cur_w is not None and cur_w > 0.0 and (cur_w / area) > target_lpd:
                    obj.fields[4] = f"{target_lpd * area:.6g}"
                    changed = True
    return changed


def _apply_infiltration_measure(
    objects: list[ParsedIdfObject],
    spec: dict[str, object],
) -> bool:
    params = spec.get("parameters", {})
    if not isinstance(params, dict):
        return False
    conv = float(params.get("conversion_factor", 0.112))
    i75 = float(params.get("i75pa_target_m3_s_m2", 0.0017))

    infil_objs = [
        o for o in objects if o.obj_type == "ZONEINFILTRATION:DESIGNFLOWRATE"
    ]
    if not infil_objs:
        return False

    covered_zones = {_field(o, 1).casefold() for o in infil_objs if _field(o, 1)}
    env_s = 0.0
    aagw = 0.0
    aflr = 0.0
    for obj in objects:
        if obj.obj_type != "BUILDINGSURFACE:DETAILED":
            continue
        stype = _field(obj, 1).casefold()
        zkey = _field(obj, 3).casefold()
        obc = _field(obj, 5).casefold()
        area = _surface_polygon_area(obj.fields)
        if stype in _ENVELOPE_SURFACE_TYPES and obc in _ENVELOPE_BOUNDARIES:
            env_s += area
        if zkey in covered_zones:
            if stype == "wall" and obc == "outdoors":
                aagw += area
            if stype == "floor":
                aflr += area

    if env_s <= 0.0:
        return False

    changed = False
    for obj in infil_objs:
        method = _field(obj, 3).casefold()
        if method == "flow/exteriorwallarea" and aagw > 0.0:
            target = conv * i75 * env_s / aagw
            while len(obj.fields) <= 6:
                obj.fields.append("")
            cur = _to_float(obj.fields[6], default=0.0)
            if cur is not None and cur > target:
                obj.fields[6] = f"{target:.8g}"
                changed = True
        elif method == "flow/area" and aflr > 0.0:
            target = conv * i75 * env_s / aflr
            while len(obj.fields) <= 5:
                obj.fields.append("")
            cur = _to_float(obj.fields[5], default=0.0)
            if cur is not None and cur > target:
                obj.fields[5] = f"{target:.8g}"
                changed = True
    return changed


def _is_nonworkday(for_str: str) -> bool:
    low = for_str.casefold()
    return any(k in low for k in _NON_WORKDAY_KEYWORDS)


def _is_design_day(for_str: str) -> bool:
    low = for_str.casefold()
    return any(k in low for k in _DESIGN_DAY_KEYWORDS)


def _evaluate_compact_setback(
    sched: ParsedIdfObject,
    delta_c: float,
    role: str,
) -> list[tuple[int, float]]:
    workday_vals: list[tuple[int, float]] = []
    cur_for = ""
    for idx in range(2, len(sched.fields)):
        text = sched.fields[idx].strip()
        low = text.casefold()
        if low.startswith("through:"):
            continue
        if low.startswith("for:") or low.startswith("for "):
            cur_for = text
            continue
        if low.startswith("until:"):
            continue
        val = _to_float(text, default=None)
        if val is None:
            continue
        if _is_design_day(cur_for) or _is_nonworkday(cur_for):
            continue
        workday_vals.append((idx, val))
    if not workday_vals:
        return []
    vals = [v for _, v in workday_vals]
    occupied = max(vals) if role == "heating" else min(vals)
    setback = min(vals) if role == "heating" else max(vals)
    if occupied == setback:
        return []
    updates: list[tuple[int, float]] = []
    for idx, val in workday_vals:
        if val != setback:
            continue
        new_val = (occupied - delta_c) if role == "heating" else (occupied + delta_c)
        if role == "heating" and new_val >= val:
            continue
        if role == "cooling" and new_val <= val:
            continue
        updates.append((idx, new_val))
    return updates


def _apply_thermostat_setback_measure(
    objects: list[ParsedIdfObject],
    spec: dict[str, object],
) -> bool:
    params = spec.get("parameters", {})
    if not isinstance(params, dict):
        return False
    delta_heat = float(params.get("heating_setback_delta_c", 5.5556))
    delta_cool = float(params.get("cooling_setup_delta_c", 2.7778))

    compact_by_name: dict[str, ParsedIdfObject] = {
        _field(o, 0).casefold(): o
        for o in objects
        if o.obj_type == "SCHEDULE:COMPACT" and _field(o, 0)
    }
    existing_names = set(compact_by_name.keys())
    clones_to_add: list[ParsedIdfObject] = []
    changed = False

    tstat_specs = (
        ("HVACTEMPLATE:THERMOSTAT", (("heating", 1, delta_heat), ("cooling", 3, delta_cool))),
        (
            "THERMOSTATSETPOINT:DUALSETPOINT",
            (("heating", 1, delta_heat), ("cooling", 2, delta_cool)),
        ),
    )

    for obj in objects:
        for obj_type, role_fields in tstat_specs:
            if obj.obj_type != obj_type:
                continue
            tstat_name = _field(obj, 0) or "thermostat"
            for role, fidx, delta_c in role_fields:
                sched_name = _field(obj, fidx)
                if not sched_name:
                    continue
                orig = compact_by_name.get(sched_name.casefold())
                if orig is None:
                    continue
                updates = _evaluate_compact_setback(orig, delta_c, role)
                if not updates:
                    continue
                base_clone = f"{sched_name}__setback_{tstat_name}_{role}"
                clone_name = base_clone
                suffix = 1
                while clone_name.casefold() in existing_names:
                    suffix += 1
                    clone_name = f"{base_clone}_{suffix}"
                existing_names.add(clone_name.casefold())
                new_fields = list(orig.fields)
                new_fields[0] = clone_name
                for pos, new_val in updates:
                    new_fields[pos] = f"{new_val:.6g}"
                clones_to_add.append(
                    ParsedIdfObject(
                        obj_type="SCHEDULE:COMPACT",
                        raw_type=orig.raw_type,
                        fields=new_fields,
                    )
                )
                while len(obj.fields) <= fidx:
                    obj.fields.append("")
                obj.fields[fidx] = clone_name
                changed = True

    objects.extend(clones_to_add)
    return changed


def apply_retrofit_measures_to_idf_text(
    idf_text: str,
    measures: tuple[str, ...],
    archetype_id: str,
    measure_specs: dict[str, object],
) -> tuple[str, bool]:
    """Apply active retrofit measures to an adapted IDF string without ``geomeppy``.

    Args:
        idf_text: Input EnergyPlus IDF text (typically adapted for ``gpusim``).
        measures: Sequence of measure IDs or aliases
            (``lighting_led``/``lighting_power_density``,
            ``thermostat_setback``,
            ``infiltration_airtightness``/``infiltration_tightening``).
        archetype_id: Building archetype name used for lighting scoping.
        measure_specs: Parsed ``openubem/data/scenarios/measures.json`` dict.

    Returns:
        Tuple ``(modified_idf_text, changed)``.
    """
    if not measures:
        return idf_text, False

    objects = [
        ParsedIdfObject(o.obj_type, o.raw_type, list(o.fields))
        for o in parse_expidf(idf_text)
    ]
    canonical: list[str] = []
    for raw_id in measures:
        mapped = _MEASURE_ALIASES.get(raw_id)
        if mapped is None:
            raise ValueError(f"Unknown retrofit measure {raw_id!r}")
        if mapped not in canonical:
            canonical.append(mapped)

    any_changed = False
    for mid in canonical:
        spec = measure_specs.get(mid, {})
        if not isinstance(spec, dict):
            spec = {}
        if mid == "lighting_power_density":
            any_changed = (
                _apply_lighting_measure(objects, archetype_id, spec) or any_changed
            )
        elif mid == "thermostat_setback":
            any_changed = (
                _apply_thermostat_setback_measure(objects, spec) or any_changed
            )
        elif mid == "infiltration_tightening":
            any_changed = _apply_infiltration_measure(objects, spec) or any_changed

    if not any_changed:
        return idf_text, False
    rebuilt = "\n\n".join(
        _format_idf_object(o.raw_type, o.fields) for o in objects
    ) + "\n"
    return rebuilt, True
