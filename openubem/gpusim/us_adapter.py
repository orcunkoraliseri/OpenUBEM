"""U.S. OpenUBEM IDF adapter and text-level retrofit applier for ``gpusim``."""

from __future__ import annotations

import math
import re

from openubem.gpusim import us_other_systems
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

_ZONE_TEMPLATES: dict[str, dict[str, object]] = {
    "HVACTEMPLATE:ZONE:UNITARY": {
        "system": 1, "oa": 6, "dsoa": 21, "distribution": 22, "supply_max": (3,),
        "sizing": (4, 5), "t_cool": (15, 16, 12.8), "t_heat": (18, 19, 50.0),
    },
    "HVACTEMPLATE:ZONE:VAV": {
        "system": 1, "oa": 10, "dsoa": 20, "distribution": 33, "supply_max": (3,),
        "sizing": (4, 5), "t_heat": (29, 30, 50.0), "min_method": 6, "min_frac": 7,
    },
    "HVACTEMPLATE:ZONE:PTAC": {
        "oa": 7, "dsoa": 34, "distribution": 35, "supply_max": (2, 3),
        "sizing": (5, 6), "t_cool": (28, 29, 14.0), "t_heat": (31, 32, 50.0),
        "availability": 11, "fan_mode": 12, "doas": 27,
    },
    "HVACTEMPLATE:ZONE:PTHP": {
        "oa": 7, "dsoa": 44, "distribution": 45, "supply_max": (2, 3),
        "sizing": (5, 6), "t_cool": (38, 39, 14.0), "t_heat": (41, 42, 50.0),
        "availability": 11, "fan_mode": 12, "doas": 37,
    },
    "HVACTEMPLATE:ZONE:WATERTOAIRHEATPUMP": {
        "oa": 7, "dsoa": 39, "distribution": 40, "supply_max": (2, 3),
        "sizing": (5, 6), "t_cool": (32, 33, 14.0), "t_heat": (35, 36, 50.0),
        "availability": 11, "fan_mode": 12, "doas": 30,
    },
    "HVACTEMPLATE:ZONE:FANCOIL": {
        "oa": 5, "dsoa": 25, "distribution": 26, "supply_max": (2,),
        "sizing": (3, 4), "t_cool": (21, 16, 14.0), "t_heat": (23, None, 50.0),
        "availability": 9, "capacity_control": 27, "oa_schedule": 30, "doas": 20,
    },
}

_SYSTEM_TEMPLATES: dict[str, dict[str, object]] = {
    "HVACTEMPLATE:SYSTEM:UNITARY": {
        "zone": "HVACTEMPLATE:ZONE:UNITARY", "availability": 1, "fan_mode": 4,
        "min_oa": 22, "min_oa_schedule": 23, "economizer": 24, "lockout": 25,
        "limits": (26, 27), "night": 33, "none_fields": (35, 38, 40),
    },
    "HVACTEMPLATE:SYSTEM:UNITARYHEATPUMP:AIRTOAIR": {
        "zone": "HVACTEMPLATE:ZONE:UNITARY", "availability": 1, "fan_mode": 6,
        "min_oa": 35, "min_oa_schedule": 36, "economizer": 37, "lockout": 38,
        "limits": (39, 42), "night": 45, "none_fields": (47, 50),
    },
    "HVACTEMPLATE:SYSTEM:PACKAGEDVAV": {
        "zone": "HVACTEMPLATE:ZONE:VAV", "availability": 1, "cool_setpoint": 12,
        "min_oa": 24, "min_oa_control": 25, "min_oa_schedule": 26, "economizer": 27,
        "lockout": 28, "limits": (29, 32), "night": 36, "none_fields": (38, 43, 46),
    },
    "HVACTEMPLATE:SYSTEM:VAV": {
        "zone": "HVACTEMPLATE:ZONE:VAV", "availability": 1, "cool_setpoint": 11,
        "min_oa": 25, "min_oa_control": 26, "min_oa_schedule": 27, "economizer": 28,
        "lockout": 29, "limits": (30, 31), "night": 38, "none_fields": (40, 45, 48),
    },
}

_FRESH_AIR_TYPE = "OpenUBEM:ZoneOutdoorAir"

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


def _supply_temperature(
    obj: ParsedIdfObject, spec: tuple[int, int | None, float]
) -> str:
    method_idx, value_idx, default = spec
    method = _field(obj, method_idx, "SupplyAirTemperature")
    if method.casefold() not in ("supplyairtemperature", "systemsupplyairtemperature"):
        raise ValueError(
            f"{obj.raw_type} {_field(obj, 0)!r}: unsupported supply temperature "
            f"method {method!r}"
        )
    if value_idx is None:
        return f"{default:g}"
    return _field(obj, value_idx, f"{default:g}")


def _outdoor_air_fields(
    zone: ParsedIdfObject,
    spec: dict[str, object],
    dsoa_by_name: dict[str, ParsedIdfObject],
) -> tuple[list[str], str, bool]:
    """Method and rates of one zone template, its schedule, and whether it asks.

    Blank fields take the EnergyPlus 23.1 IDD defaults (Flow/Person, 0.00944).
    """
    base = int(spec["oa"])
    method = _field(zone, base, "Flow/Person")
    person = _field(zone, base + 1, "0.00944")
    area = _field(zone, base + 2, "0")
    flow = _field(zone, base + 3, "0")
    ach = "0"
    schedule = _field(zone, int(spec["oa_schedule"])) if "oa_schedule" in spec else ""
    if method.casefold() == "detailedspecification":
        name = _field(zone, int(spec["dsoa"]))
        dsoa = dsoa_by_name.get(name.casefold())
        if dsoa is None:
            raise ValueError(f"Unknown DesignSpecification:OutdoorAir {name!r}")
        method = _field(dsoa, 1, "Flow/Person")
        person = _field(dsoa, 2, "0.00944")
        area = _field(dsoa, 3, "0")
        flow = _field(dsoa, 4, "0")
        ach = _field(dsoa, 5, "0")
        schedule = _field(dsoa, 6, schedule)
    rates = {
        "flow/person": (person,),
        "flow/area": (area,),
        "flow/zone": (flow,),
        "airchanges/hour": (ach,),
        "sum": (person, area, flow, ach),
        "maximum": (person, area, flow, ach),
    }
    if method.casefold() not in rates:
        raise ValueError(f"Unsupported outdoor air method: {method}")
    asks = any((_to_float(v, default=0.0) or 0.0) > 0.0 for v in rates[method.casefold()])
    return [method, person, area, flow, ach], schedule, asks


def _single_zone_pairs(
    objects: list[ParsedIdfObject],
) -> list[tuple[ParsedIdfObject, ParsedIdfObject]]:
    """(zone template, system) pairs the engine simulates as single-zone systems.

    Covered: a unitary or air-to-air heat pump system that serves only its control
    zone, with the fan cycling with the load and a gas heating coil.
    """
    zones = [o for o in objects if o.obj_type == "HVACTEMPLATE:ZONE:UNITARY"]
    served: dict[str, int] = {}
    for zone in zones:
        key = _field(zone, 1).casefold()
        served[key] = served.get(key, 0) + 1
    systems = {
        _field(o, 0).casefold(): o
        for o in objects
        if o.obj_type
        in ("HVACTEMPLATE:SYSTEM:UNITARY", "HVACTEMPLATE:SYSTEM:UNITARYHEATPUMP:AIRTOAIR")
    }
    constants = {
        _field(o, 0).casefold(): _to_float(_field(o, 2), default=None)
        for o in objects
        if o.obj_type == "SCHEDULE:CONSTANT"
    }
    pairs = []
    for zone in zones:
        key = _field(zone, 1).casefold()
        system = systems.get(key)
        if system is None or served[key] != 1:
            continue
        if _field(system, 2).casefold() != _field(zone, 0).casefold():
            continue
        unitary = system.obj_type == "HVACTEMPLATE:SYSTEM:UNITARY"
        fan_mode = _field(system, 4 if unitary else 6, "Cycling").casefold()
        if fan_mode != "cycling" and constants.get(fan_mode) != 0.0:
            continue
        if unitary and _field(system, 15).casefold() != "gas":
            continue
        pairs.append((zone, system))
    return pairs


def _single_zone_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """One ``OpenUBEM:SingleZoneSystem`` (zone, system object) per covered zone."""
    return [
        _format_idf_object(
            "OpenUBEM:SingleZoneSystem", [_field(zone, 0), system.raw_type, *system.fields]
        )
        for zone, system in _single_zone_pairs(objects)
    ]


_VAV_TEMPLATE_TYPES = (
    "HVACTEMPLATE:THERMOSTAT",
    "HVACTEMPLATE:ZONE:VAV",
    "HVACTEMPLATE:SYSTEM:VAV",
    "HVACTEMPLATE:SYSTEM:PACKAGEDVAV",
    "HVACTEMPLATE:PLANT:HOTWATERLOOP",
    "HVACTEMPLATE:PLANT:BOILER",
    "HVACTEMPLATE:PLANT:CHILLEDWATERLOOP",
    "HVACTEMPLATE:PLANT:CHILLER",
    "HVACTEMPLATE:PLANT:TOWER",
    "SIZING:PARAMETERS",
)


def _covered_vav_zones(objects: list[ParsedIdfObject]) -> set[str]:
    """Zones of a building whose one VAV system and plant the engine models."""
    systems = [o for o in objects if o.obj_type.startswith("HVACTEMPLATE:SYSTEM:")]
    zones = [o for o in objects if o.obj_type.startswith("HVACTEMPLATE:ZONE:")]
    if len(systems) != 1 or not zones:
        return set()
    system = systems[0]
    packaged = system.obj_type == "HVACTEMPLATE:SYSTEM:PACKAGEDVAV"
    if not packaged and system.obj_type != "HVACTEMPLATE:SYSTEM:VAV":
        return set()
    types = {o.obj_type for o in objects}
    hot_water = {"HVACTEMPLATE:PLANT:HOTWATERLOOP", "HVACTEMPLATE:PLANT:BOILER"} <= types
    chilled = {
        "HVACTEMPLATE:PLANT:CHILLEDWATERLOOP",
        "HVACTEMPLATE:PLANT:CHILLER",
        "HVACTEMPLATE:PLANT:TOWER",
    } <= types
    cooling = _field(system, 9 if packaged else 8, "TwoSpeedDX" if packaged else "ChilledWater")
    if cooling.casefold() != ("twospeeddx" if packaged else "chilledwater"):
        return set()
    if not packaged and not (chilled and hot_water):
        return set()
    central = _field(system, 16 if packaged else 12, "HotWater").casefold()
    if central not in ("hotwater", "electric") or (central == "hotwater" and not hot_water):
        return set()
    for zone in zones:
        if zone.obj_type != "HVACTEMPLATE:ZONE:VAV":
            return set()
        reheat = _field(zone, 14, "HotWater").casefold()
        if reheat not in ("hotwater", "electric") or (reheat == "hotwater" and not hot_water):
            return set()
    return {_field(o, 0).casefold() for o in zones}


def _covered_unit_zones(objects: list[ParsedIdfObject]) -> set[str]:
    """Zones of a building served only by one kind of water heat pump, fan coil or PTAC."""
    zones = [o for o in objects if o.obj_type.startswith("HVACTEMPLATE:ZONE:")]
    types = {o.obj_type for o in zones}
    if len(types) != 1 or any(o.obj_type.startswith("HVACTEMPLATE:SYSTEM:") for o in objects):
        return set()
    kind = us_other_systems.ZONE_TEMPLATE_KINDS.get(next(iter(types)))
    if kind not in us_other_systems.VALIDATED_KINDS:
        return set()
    present = [o.obj_type for o in objects]
    if any(present.count(t) != 1 for t in us_other_systems.PLANT_TYPES[kind]):
        return set()
    if not all(us_other_systems.unit_supported(kind, [str(f) for f in o.fields]) for o in zones):
        return set()
    return {_field(o, 0).casefold() for o in zones}


def _unit_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """``OpenUBEM:ZoneUnit`` and ``OpenUBEM:ZoneUnitPlant`` copies for a covered building."""
    covered = _covered_unit_zones(objects)
    if not covered:
        return []
    blocks = []
    kinds = set()
    for o in objects:
        kind = us_other_systems.ZONE_TEMPLATE_KINDS.get(o.obj_type)
        if kind is not None:
            kinds.add(kind)
            blocks.append(_format_idf_object("OpenUBEM:ZoneUnit", [kind, *o.fields]))
    wanted = {t for k in kinds for t in us_other_systems.PLANT_TYPES[k]}
    blocks += [
        _format_idf_object("OpenUBEM:ZoneUnitPlant", [o.obj_type, *o.fields])
        for o in objects
        if o.obj_type in wanted
    ]
    return blocks


def _vav_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """``OpenUBEM:VavTemplate`` copies (template type, template fields) for a covered VAV building."""
    if not _covered_vav_zones(objects):
        return []
    return [
        _format_idf_object("OpenUBEM:VavTemplate", [o.raw_type, *o.fields])
        for o in objects
        if o.obj_type in _VAV_TEMPLATE_TYPES
    ]


def _zone_water_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """One ``OpenUBEM:ZoneWaterUse`` per ``WaterUse:Equipment`` that heats a zone.

    Fields: zone, peak flow, flow, target, hot supply, sensible and latent schedules.
    """
    hot_of: dict[str, str] = {}
    for conn in (o for o in objects if o.obj_type == "WATERUSE:CONNECTIONS"):
        for name in conn.fields[10:]:
            hot_of[name.strip().casefold()] = _field(conn, 5)
    blocks = []
    for use in (o for o in objects if o.obj_type == "WATERUSE:EQUIPMENT"):
        if not _field(use, 7) or not (_field(use, 8) or _field(use, 9)):
            continue
        key = _field(use, 0).casefold()
        hot = hot_of[key] if key in hot_of else _field(use, 5)
        if not hot:
            raise NotImplementedError(
                f"WaterUse:Equipment {_field(use, 0)}: zone gain without a hot supply schedule"
            )
        blocks.append(
            _format_idf_object(
                "OpenUBEM:ZoneWaterUse",
                [_field(use, 7), _field(use, 2, "0"), _field(use, 3), _field(use, 4), hot,
                 _field(use, 8), _field(use, 9)],
            )
        )
    return blocks


def _zone_fresh_air_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """One ``OpenUBEM:ZoneOutdoorAir`` block per zone whose HVAC brings outdoor air.

    Reads every ``HVACTemplate:Zone:*`` and its system. A system with no outdoor
    air, no economizer and no availability schedule yields no block.

    Raises:
        ValueError: A template asks for something the engine does not model.
    """
    systems: dict[str, ParsedIdfObject] = {}
    dsoa_by_name: dict[str, ParsedIdfObject] = {}
    for obj in objects:
        if obj.obj_type.startswith("HVACTEMPLATE:SYSTEM:"):
            systems[_field(obj, 0).casefold()] = obj
        elif obj.obj_type == "DESIGNSPECIFICATION:OUTDOORAIR":
            dsoa_by_name[_field(obj, 0).casefold()] = obj

    single_zones = {_field(o, 0).casefold() for o, _ in _single_zone_pairs(objects)}
    single_zones |= _covered_vav_zones(objects)
    single_zones |= _covered_unit_zones(objects)
    rows: dict[str, list[tuple[list[str], bool]]] = {}
    for zone in objects:
        if not zone.obj_type.startswith("HVACTEMPLATE:ZONE:"):
            continue
        if zone.obj_type == "HVACTEMPLATE:ZONE:IDEALLOADSAIRSYSTEM":
            continue
        spec = _ZONE_TEMPLATES.get(zone.obj_type)
        if spec is None:
            raise ValueError(f"Outdoor air is not supported for {zone.raw_type}")
        name = _field(zone, 0)
        oa, oa_schedule, asks = _outdoor_air_fields(zone, spec, dsoa_by_name)
        if _field(zone, int(spec["distribution"])):
            raise ValueError(f"{name!r}: zone air distribution effectiveness is not supported")
        if "doas" in spec and _field(zone, int(spec["doas"])):
            raise ValueError(f"{name!r}: dedicated outdoor air systems are not supported")
        supply = [
            _to_float(_field(zone, i), default=None) for i in spec["supply_max"]
        ]
        supply = [v for v in supply if v is not None]
        sf_heat, sf_cool = (_field(zone, i, "1") for i in spec["sizing"])

        group = name
        system_type = "SingleFan"
        system_oa = ""
        system_oa_schedule = ""
        availability = ""
        fan_mode = "Cycling"
        economizer = "NoEconomizer"
        min_frac = "0"
        t_cool = ""
        if "system" in spec:
            group = _field(zone, int(spec["system"]))
            system = systems.get(group.casefold())
            if system is None:
                raise ValueError(f"{name!r}: unknown HVAC system {group!r}")
            sys_spec = _SYSTEM_TEMPLATES.get(system.obj_type)
            if sys_spec is None or sys_spec["zone"] != zone.obj_type:
                raise ValueError(f"Outdoor air is not supported for {system.raw_type}")
            availability = _field(system, int(sys_spec["availability"]))
            economizer = _field(system, int(sys_spec["economizer"]), "NoEconomizer")
            system_oa = _field(system, int(sys_spec["min_oa"]), "autosize")
            system_oa_schedule = _field(system, int(sys_spec["min_oa_schedule"]))
            if economizer.casefold() not in ("noeconomizer", "differentialdrybulb"):
                raise ValueError(f"{group!r}: unsupported economizer {economizer!r}")
            if economizer.casefold() != "noeconomizer":
                if _field(system, int(sys_spec["lockout"]), "NoLockout").casefold() != "nolockout":
                    raise ValueError(f"{group!r}: only NoLockout economizers are supported")
                if any(_field(system, i) for i in sys_spec["limits"]):
                    raise ValueError(f"{group!r}: economizer limit temperatures are not supported")
            for i in sys_spec["none_fields"]:
                if _field(system, i, "None").casefold() != "none":
                    raise ValueError(
                        f"{group!r}: heat recovery, dehumidification and humidifiers "
                        "are not supported"
                    )
            night = _field(system, int(sys_spec["night"]), "StayOff")
            if availability and night.casefold() != "stayoff":
                raise ValueError(f"{group!r}: unsupported night cycle control {night!r}")
            if "fan_mode" in sys_spec:
                fan_mode = _field(system, int(sys_spec["fan_mode"]), "Cycling")
            if "cool_setpoint" in sys_spec:
                control = _field(
                    system, int(sys_spec["min_oa_control"]), "ProportionalMinimum"
                ).casefold()
                system_type = (
                    "VAVProportional" if control == "proportionalminimum" else "VAVFixed"
                )
                t_cool = _field(system, int(sys_spec["cool_setpoint"]), "12.8")
                if _field(zone, int(spec["min_method"]), "Constant").casefold() != "constant":
                    raise ValueError(f"{name!r}: only a constant VAV minimum flow is supported")
                min_frac = _field(zone, int(spec["min_frac"]), "0.2")
        else:
            availability = _field(zone, int(spec["availability"]))
            if "fan_mode" in spec:
                fan_mode = _field(zone, int(spec["fan_mode"]), "Cycling")
            elif _field(zone, int(spec["capacity_control"])).casefold() != "cyclingfan":
                fan_mode = "Continuous"
        if not t_cool:
            t_cool = _supply_temperature(zone, spec["t_cool"])
        fields = [
            name,
            group,
            system_type,
            *oa,
            oa_schedule,
            system_oa,
            system_oa_schedule,
            availability,
            fan_mode,
            t_cool,
            _supply_temperature(zone, spec["t_heat"]),
            economizer,
            min_frac,
            f"{max(supply):.8g}" if supply else "autosize",
            sf_heat,
            sf_cool,
        ]
        needed = (
            asks
            or economizer.casefold() != "noeconomizer"
            or bool(availability)
            or name.casefold() in single_zones
        )
        rows.setdefault(group.casefold(), []).append((fields, needed))

    return [
        _format_idf_object(_FRESH_AIR_TYPE, fields)
        for members in rows.values()
        if any(needed for _, needed in members)
        for fields, _ in members
    ]


def _zone_skin_loss_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """One ``OpenUBEM:ZoneSkinLoss`` (zone, UA W/K, tank C) per water heater standing in a zone.

    Raises:
        ValueError: The tank setpoint is not constant, or on and off cycle losses differ.
    """
    constants = {
        _field(o, 0).casefold(): _field(o, 2)
        for o in objects
        if o.obj_type == "SCHEDULE:CONSTANT"
    }
    blocks: list[str] = []
    for heater in (o for o in objects if o.obj_type == "WATERHEATER:MIXED"):
        if _field(heater, 19).casefold() != "zone":
            continue
        name = _field(heater, 0)
        off = _to_float(_field(heater, 23)) * _to_float(_field(heater, 24), 1.0)
        on = _to_float(_field(heater, 25)) * _to_float(_field(heater, 26), 1.0)
        setpoint = constants.get(_field(heater, 2).casefold())
        if setpoint is None or abs(on - off) > 1.0e-6:
            raise ValueError(f"{name}: unsupported water heater tank losses to the zone")
        blocks.append(
            _format_idf_object(
                "OpenUBEM:ZoneSkinLoss", [_field(heater, 21), f"{off:g}", setpoint]
            )
        )
    return blocks


def _zone_no_cooling_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """One ``OpenUBEM:ZoneNoCooling`` per zone on a unitary system without a cooling coil."""
    no_coil = {
        _field(o, 0).casefold()
        for o in objects
        if o.obj_type == "HVACTEMPLATE:SYSTEM:UNITARY" and _field(o, 9).casefold() == "none"
    }
    return [
        _format_idf_object("OpenUBEM:ZoneNoCooling", [_field(o, 0)])
        for o in objects
        if o.obj_type == "HVACTEMPLATE:ZONE:UNITARY" and _field(o, 1).casefold() in no_coil
    ]


def _replace_field_value_outside_comments(
    piece: str, field_index: int, new_value: str
) -> tuple[str, bool]:
    """Replace one IDF field token in ``piece`` without touching ``!`` comments."""
    idx = 0
    length = len(piece)
    cur_field = 0
    tok_start: int | None = None
    tok_end = 0
    while idx < length:
        ch = piece[idx]
        if ch == "!":
            nl = piece.find("\n", idx)
            idx = length if nl < 0 else nl + 1
            continue
        if ch in (",", ";"):
            if cur_field == field_index:
                if tok_start is None:
                    return piece[:idx] + new_value + piece[idx:], True
                old_tok = piece[tok_start:tok_end]
                if old_tok.casefold() == new_value.casefold():
                    return piece, False
                return piece[:tok_start] + new_value + piece[tok_end:], True
            cur_field += 1
            tok_start = None
            tok_end = 0
        elif not ch.isspace():
            if tok_start is None:
                tok_start = idx
            tok_end = idx + 1
        idx += 1
    return piece, False


def expose_us_roofs(text: str) -> tuple[str, int]:
    """Give outdoor roofs and ceilings sun and wind exposure (FINDING 302).

    Returns the text and the number of surfaces changed.
    """
    pieces = re.split(r"(?<=;)", text)
    changed = 0
    for i, piece in enumerate(pieces):
        body = re.sub(r"![^\n]*", "", piece).strip().rstrip(";")
        fields = [value.strip().upper() for value in body.split(",")]
        if fields[0] != "BUILDINGSURFACE:DETAILED":
            continue
        if fields[2] not in ("ROOF", "CEILING", "ROOFCEILING"):
            continue
        boundary = next(
            (
                k
                for k in range(4, 9)
                if fields[k] in ("OUTDOORS", "SURFACE", "ADIABATIC", "GROUND")
            ),
            None,
        )
        if boundary is None or fields[boundary] != "OUTDOORS":
            continue
        if fields[boundary + 2 : boundary + 4] == ["SUNEXPOSED", "WINDEXPOSED"]:
            continue
        updated = piece
        did_change = False
        if fields[boundary + 2] == "NOSUN":
            updated, chg = _replace_field_value_outside_comments(
                updated, boundary + 2, "SunExposed"
            )
            did_change = did_change or chg
        if fields[boundary + 3] == "NOWIND":
            updated, chg = _replace_field_value_outside_comments(
                updated, boundary + 3, "WindExposed"
            )
            did_change = did_change or chg
        if did_change:
            pieces[i] = updated
            changed += 1
    return "".join(pieces), changed


def _zone_refrigeration_case_blocks(objects: list[ParsedIdfObject]) -> list[str]:
    """Carry the refrigerated cases and their latent curves past the strip step."""
    cases = [o for o in objects if o.obj_type == "REFRIGERATION:CASE"]
    if not cases:
        return []
    wanted = {_field(o, 11).casefold() for o in cases}
    blocks = [
        _format_idf_object("OpenUBEM:ZoneRefrigerationCase", o.fields) for o in cases
    ]
    blocks.extend(
        _format_idf_object("OpenUBEM:RefrigerationCaseCurve", [o.raw_type, *o.fields])
        for o in objects
        if o.obj_type.startswith("CURVE:") and _field(o, 0).casefold() in wanted
    )
    return blocks


def adapt_us_idf_for_gpusim(idf_text: str) -> tuple[str, dict[str, int]]:
    """Strip HVAC, DHW and generation objects and emit IdealLoads per zone.

    Objects naming a ``ZoneList`` become one copy per zone, and the list is
    dropped. Zones whose HVAC templates bring outdoor air, run an economizer or
    follow an availability schedule also get one ``OpenUBEM:ZoneOutdoorAir``.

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
        if obj.obj_type in ("ZONELIST", "DESIGNSPECIFICATION:OUTDOORAIR"):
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
        conditioned_zones = {
            _field(obj, 0).casefold()
            for obj in objects
            if (
                (
                    obj.obj_type.startswith("HVACTEMPLATE:ZONE:")
                    and obj.obj_type != "HVACTEMPLATE:ZONE:IDEALLOADSAIRSYSTEM"
                )
                or obj.obj_type == "ZONEHVAC:EQUIPMENTCONNECTIONS"
            )
            and _field(obj, 0)
        }
        if conditioned_zones:
            unconditioned = [
                zname
                for zname in zone_names
                if zname.casefold() not in conditioned_zones
            ]
            if unconditioned:
                raise ValueError(
                    "Unconditioned zone(s) without HVAC template are not supported: "
                    f"{unconditioned}"
                )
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

    kept_blocks.extend(_zone_fresh_air_blocks(objects))
    kept_blocks.extend(_zone_skin_loss_blocks(objects))
    kept_blocks.extend(_zone_no_cooling_blocks(objects))
    kept_blocks.extend(_single_zone_blocks(objects))
    kept_blocks.extend(_vav_blocks(objects))
    kept_blocks.extend(_unit_blocks(objects))
    kept_blocks.extend(_zone_water_blocks(objects))
    kept_blocks.extend(_zone_refrigeration_case_blocks(objects))
    if any(o.obj_type == "WINDOWMATERIAL:SIMPLEGLAZINGSYSTEM" for o in objects):
        kept_blocks.append(_format_idf_object("OpenUBEM:SolarMethod", ["EnergyPlus"]))

    summary = {
        "zones": len(zone_names),
        "thermostats": len(thermostat_names),
        "stripped_objects": stripped_count,
        "ideal_loads_emitted": ideal_emitted,
    }
    return "\n\n".join(kept_blocks) + "\n", summary


def _surface_polygon_area(fields: list[str]) -> float:
    """Compute planar polygon area via Newell's method from BuildingSurface fields."""
    n_verts_raw = _to_float(fields[10], default=None) if len(fields) > 10 else None
    coord_tokens = fields[11:] if len(fields) > 11 else []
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
