"""Compile-once, patch-in-memory retrofit scenario deltas for ``GeneralBatch``.

Eliminates redundant IDF re-parsing, thermal-conduction modal synthesis,
view-factor computation, and exterior ray-traced shading across full-factorial
retrofit campaigns by applying exact orthogonal array deltas to a compiled
baseline ``GeneralBatch``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from openubem.gpusim.compile import (
    BOUND_DOOR,
    BOUND_OUTDOORS,
    BOUND_WINDOW,
    SURF_WALL,
)
from openubem.gpusim.general_model import GeneralBatch
from openubem.gpusim.schedules import (
    compile_schedule_compact_hourly,
    load_schedule_file_hourly,
    resolve_schedule_path,
)
from openubem.gpusim.subset import ParsedIdfObject, parse_expidf
from openubem.gpusim.us_adapter import (
    _MEASURE_ALIASES,
    _apply_infiltration_measure,
    _apply_lighting_measure,
    _apply_thermostat_setback_measure,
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
class BuildingRetrofitDeltas:
    """Orthogonal per-building ``GeneralBatch`` deltas for atomic retrofits.

    Attributes:
        n_zones: Number of zones in the compiled building.
        lighting_changed: Whether ``lighting_power_density`` modifies this building.
        d_lights_w_hr: Delta building lighting watts ``[8760]`` (float32) or None.
        d_gain_conv_hr: Delta convective gains ``[n_zones, 8760]`` (float32) or None.
        d_gain_rad_hr: Delta radiant gains ``[n_zones, 8760]`` (float32) or None.
        infiltration_changed: Whether ``infiltration_tightening`` modifies building.
        d_vent_flow_hr: Delta vent/infil flow ``[n_zones, 8760]`` (float32) or None.
        thermostat_changed: Whether ``thermostat_setback`` modifies this building.
        setback_heat_sp_hr: Setback heating setpoints ``[n_zones, 8760]`` or None.
        setback_cool_sp_hr: Setback cooling setpoints ``[n_zones, 8760]`` or None.
    """

    n_zones: int
    lighting_changed: bool
    d_lights_w_hr: np.ndarray | None
    d_gain_conv_hr: np.ndarray | None
    d_gain_rad_hr: np.ndarray | None
    infiltration_changed: bool
    d_vent_flow_hr: np.ndarray | None
    thermostat_changed: bool
    setback_heat_sp_hr: np.ndarray | None
    setback_cool_sp_hr: np.ndarray | None


def _field(obj: ParsedIdfObject, index: int, default: str = "") -> str:
    """Return stripped IDF field value at ``index`` or ``default``."""
    if index < len(obj.fields):
        val = obj.fields[index].strip()
        if val:
            return val
    return default


def _float_field(obj: ParsedIdfObject, index: int, default: float = 0.0) -> float:
    """Parse IDF field value at ``index`` as float with fallback."""
    raw = _field(obj, index)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


class _LazyScheduleResolver:
    """Resolve IDF schedule names to hourly ``[8760]`` arrays on demand."""

    def __init__(
        self,
        objects: list[ParsedIdfObject],
        start_dow: int,
        search_dirs: list[Path],
    ) -> None:
        self._start_dow = start_dow
        self._search_dirs = search_dirs
        self._const: dict[str, float] = {}
        self._compact_objs: dict[str, ParsedIdfObject] = {}
        self._file_objs: dict[str, ParsedIdfObject] = {}
        self._cache: dict[str, np.ndarray] = {}
        for obj in objects:
            if obj.obj_type == "SCHEDULE:CONSTANT":
                self._const[_field(obj, 0).casefold()] = _float_field(obj, 2, 0.0)
            elif obj.obj_type == "SCHEDULE:COMPACT":
                name = _field(obj, 0).casefold()
                if name:
                    self._compact_objs[name] = obj
            elif obj.obj_type == "SCHEDULE:FILE":
                name = _field(obj, 0).casefold()
                if name:
                    self._file_objs[name] = obj

    def add_compact(self, obj: ParsedIdfObject) -> None:
        """Register a newly synthesized ``Schedule:Compact`` object."""
        name = _field(obj, 0).casefold()
        if name:
            self._compact_objs[name] = obj
            self._cache.pop(name, None)

    def resolve(self, name: str, default: float) -> np.ndarray:
        """Resolve schedule name to a float64 array of length 8760."""
        key = name.strip().casefold()
        if not key:
            return np.full(8760, default, dtype=np.float64)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        if key in self._const:
            arr = np.full(8760, self._const[key], dtype=np.float64)
            self._cache[key] = arr
            return arr
        c_obj = self._compact_objs.get(key)
        if c_obj is not None:
            arr = compile_schedule_compact_hourly(
                c_obj.fields, start_day_of_week=self._start_dow
            )
            self._cache[key] = arr
            return arr
        f_obj = self._file_objs.get(key)
        if f_obj is not None:
            fname = _field(f_obj, 2)
            col = int(round(_float_field(f_obj, 3, 1.0)))
            skip = int(round(_float_field(f_obj, 4, 0.0)))
            path = resolve_schedule_path(fname, self._search_dirs)
            arr = load_schedule_file_hourly(path, column=col, rows_to_skip=skip)
            self._cache[key] = arr
            return arr
        return np.full(8760, default, dtype=np.float64)


def _eval_lights(
    light_objs: list[ParsedIdfObject],
    zone_key_to_local: dict[str, int],
    zone_floor_areas: list[float],
    resolver: _LazyScheduleResolver,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Evaluate building lighting watts and per-zone convective/radiant gains."""
    n_z = len(zone_floor_areas)
    bldg_l = np.zeros(8760, dtype=np.float64)
    z_conv = np.zeros((n_z, 8760), dtype=np.float64)
    z_rad = np.zeros((n_z, 8760), dtype=np.float64)
    for lt in light_objs:
        zkey = _field(lt, 1).casefold()
        zi = zone_key_to_local.get(zkey)
        if zi is None:
            continue
        meth = _field(lt, 3, "LightingLevel").casefold()
        design_w = (
            _float_field(lt, 5, 0.0) * zone_floor_areas[zi]
            if meth == "watts/area"
            else _float_field(lt, 4, 0.0)
        )
        sched = resolver.resolve(_field(lt, 2), 1.0)
        f_ret = _float_field(lt, 7, 0.0)
        f_rad = _float_field(lt, 8, 0.0) + _float_field(lt, 9, 0.0)
        f_conv = max(0.0, 1.0 - f_ret - f_rad)
        q_tot = design_w * sched
        z_conv[zi] += q_tot * f_conv
        z_rad[zi] += q_tot * f_rad
        bldg_l += q_tot
    return bldg_l, z_conv, z_rad


def _eval_infiltration(
    infil_objs: list[ParsedIdfObject],
    zone_key_to_local: dict[str, int],
    zone_floor_areas: list[float],
    zone_volumes: list[float],
    zone_ext_wall_areas: list[float],
    zone_ext_areas: list[float],
    resolver: _LazyScheduleResolver,
) -> np.ndarray:
    """Evaluate per-zone hourly infiltration volumetric flow ``[n_z, 8760]``."""
    n_z = len(zone_floor_areas)
    z_vent = np.zeros((n_z, 8760), dtype=np.float64)
    for obj in infil_objs:
        zkey = _field(obj, 1).casefold()
        zi = zone_key_to_local.get(zkey)
        if zi is None:
            continue
        sched = resolver.resolve(_field(obj, 2), 1.0)
        meth = _field(obj, 3).casefold()
        if meth == "airchanges/hour":
            flow = _float_field(obj, 7, 0.0) * zone_volumes[zi] / 3600.0
        elif meth == "flow/zone":
            flow = _float_field(obj, 4, 0.0)
        elif meth == "flow/area":
            flow = _float_field(obj, 5, 0.0) * zone_floor_areas[zi]
        elif meth == "flow/exteriorwallarea":
            flow = _float_field(obj, 6, 0.0) * zone_ext_wall_areas[zi]
        elif meth == "flow/exteriorarea":
            flow = _float_field(obj, 6, 0.0) * zone_ext_areas[zi]
        else:
            flow = 0.0
        z_vent[zi] += flow * sched
    return z_vent


def _resolve_setback_setpoints(
    raw_objects: list[ParsedIdfObject],
    mod_tstat_objs: list[ParsedIdfObject],
    zones: list[dict[str, Any]],
    zone_key_to_local: dict[str, int],
    resolver: _LazyScheduleResolver,
) -> tuple[np.ndarray, np.ndarray]:
    """Resolve post-setback heating and cooling setpoints for all zones."""
    n_z = len(zones)
    heat_sp = np.stack([z["heat_sp_hr"] for z in zones], axis=0).astype(
        np.float64, copy=True
    )
    cool_sp = np.stack([z["cool_sp_hr"] for z in zones], axis=0).astype(
        np.float64, copy=True
    )

    for obj in mod_tstat_objs:
        if obj.obj_type == "SCHEDULE:COMPACT":
            resolver.add_compact(obj)

    tmpl_tstats: dict[str, ParsedIdfObject] = {
        _field(o, 0).casefold(): o
        for o in mod_tstat_objs
        if o.obj_type == "HVACTEMPLATE:THERMOSTAT"
    }
    dual_sp: dict[str, tuple[str, str]] = {
        _field(o, 0).casefold(): (_field(o, 1), _field(o, 2))
        for o in mod_tstat_objs
        if o.obj_type == "THERMOSTATSETPOINT:DUALSETPOINT"
    }

    # Direct ZoneControl:Thermostat -> ThermostatSetpoint:DualSetpoint
    for zc in raw_objects:
        if zc.obj_type != "ZONECONTROL:THERMOSTAT":
            continue
        zi = zone_key_to_local.get(_field(zc, 1).casefold())
        if zi is None or not zones[zi]["has_hvac"]:
            continue
        sp_pair = dual_sp.get(_field(zc, 4).casefold())
        if sp_pair is not None:
            h_name, c_name = sp_pair
            heat_sp[zi] = resolver.resolve(h_name, 20.0)
            cool_sp[zi] = resolver.resolve(c_name, 50.0)

    # Expanded HVACTemplate:Zone:IdealLoadsAirSystem -> HVACTemplate:Thermostat
    for ideal in raw_objects:
        if ideal.obj_type != "HVACTEMPLATE:ZONE:IDEALLOADSAIRSYSTEM":
            continue
        zi = zone_key_to_local.get(_field(ideal, 0).casefold())
        if zi is None or not zones[zi]["has_hvac"]:
            continue
        tstat = tmpl_tstats.get(_field(ideal, 1).casefold())
        if tstat is None:
            continue
        h_sched = _field(tstat, 1, "")
        h_const = _field(tstat, 2, "")
        c_sched = _field(tstat, 3, "")
        c_const = _field(tstat, 4, "")
        if h_sched:
            heat_sp[zi] = resolver.resolve(h_sched, 20.0)
        elif h_const:
            heat_sp[zi] = np.full(8760, float(h_const), dtype=np.float64)
        else:
            heat_sp[zi] = np.full(8760, 20.0, dtype=np.float64)

        if c_sched:
            cool_sp[zi] = resolver.resolve(c_sched, 50.0)
        elif c_const:
            cool_sp[zi] = np.full(8760, float(c_const), dtype=np.float64)
        else:
            cool_sp[zi] = np.full(8760, 50.0, dtype=np.float64)

    return heat_sp.astype(np.float32), cool_sp.astype(np.float32)


def compute_building_retrofit_deltas(
    idf_text: str,
    archetype_id: str,
    measure_specs: dict[str, object],
    compiled_item: dict[str, Any],
    search_dirs: list[Path],
) -> BuildingRetrofitDeltas:
    """Precompute orthogonal array deltas for all atomic retrofit measures.

    Calls the canonical measure logic from ``openubem.gpusim.us_adapter`` so
    in-memory ``GeneralBatch`` patching matches full IDF re-compilation.

    Args:
        idf_text: Adapted baseline IDF text for one building.
        archetype_id: Building archetype name for measure scoping.
        measure_specs: Parsed ``measures.json`` dictionary.
        compiled_item: Compiled baseline building dict from
            ``_compile_one_general_building``.
        search_dirs: Directories used to resolve ``Schedule:File`` paths.

    Returns:
        ``BuildingRetrofitDeltas`` ready for O(1) batch patching.
    """
    raw_objects = parse_expidf(idf_text)
    zones: list[dict[str, Any]] = compiled_item["zones"]
    n_z = len(zones)
    zone_key_to_local = {str(zd["name"]).casefold(): zi for zi, zd in enumerate(zones)}
    zone_floor_areas = [float(zd["floor_area"]) for zd in zones]
    zone_volumes = [float(zd["volume"]) for zd in zones]
    zone_ext_wall_areas: list[float] = []
    zone_ext_areas: list[float] = []
    for zd in zones:
        surfs = zd["surfaces"]
        if "ext_wall_gross_area" in zd:
            zone_ext_wall_areas.append(float(zd["ext_wall_gross_area"]))
        else:
            zone_ext_wall_areas.append(
                sum(
                    float(s["area"])
                    for s in surfs
                    if s["boundary"] == BOUND_OUTDOORS
                    and s["surf_class"] == SURF_WALL
                )
            )
        zone_ext_areas.append(
            sum(
                float(s["area"])
                for s in surfs
                if s["boundary"] in (BOUND_OUTDOORS, BOUND_WINDOW, BOUND_DOOR)
            )
        )

    rp_objs = [o for o in raw_objects if o.obj_type == "RUNPERIOD"]
    start_dow = (
        _DOW_MAP.get(_field(rp_objs[0], 7, "Sunday").casefold(), 0) if rp_objs else 0
    )
    resolver = _LazyScheduleResolver(raw_objects, start_dow, search_dirs)
    surf_objs = [o for o in raw_objects if o.obj_type == "BUILDINGSURFACE:DETAILED"]

    # 1. Lighting power density (M_LED)
    d_lights_w_hr: np.ndarray | None = None
    d_gain_conv_hr: np.ndarray | None = None
    d_gain_rad_hr: np.ndarray | None = None
    light_spec = measure_specs.get("lighting_power_density", {})
    orig_lights = [o for o in raw_objects if o.obj_type == "LIGHTS"]
    cloned_lights = [
        ParsedIdfObject(o.obj_type, o.raw_type, list(o.fields)) for o in orig_lights
    ]
    lighting_changed = False
    if isinstance(light_spec, dict) and orig_lights:
        lighting_changed = _apply_lighting_measure(
            cloned_lights + surf_objs, archetype_id, light_spec
        )
        if lighting_changed:
            base_l, base_c, base_r = _eval_lights(
                orig_lights, zone_key_to_local, zone_floor_areas, resolver
            )
            mod_l, mod_c, mod_r = _eval_lights(
                cloned_lights, zone_key_to_local, zone_floor_areas, resolver
            )
            d_lights_w_hr = (mod_l - base_l).astype(np.float32)
            d_gain_conv_hr = (mod_c - base_c).astype(np.float32)
            d_gain_rad_hr = (mod_r - base_r).astype(np.float32)

    # 2. Infiltration tightening (M_AIR)
    d_vent_flow_hr: np.ndarray | None = None
    infil_spec = measure_specs.get("infiltration_tightening", {})
    orig_infil = [
        o for o in raw_objects if o.obj_type == "ZONEINFILTRATION:DESIGNFLOWRATE"
    ]
    cloned_infil = [
        ParsedIdfObject(o.obj_type, o.raw_type, list(o.fields)) for o in orig_infil
    ]
    infiltration_changed = False
    if isinstance(infil_spec, dict) and orig_infil:
        infiltration_changed = _apply_infiltration_measure(
            cloned_infil + surf_objs, infil_spec
        )
        if infiltration_changed:
            base_v = _eval_infiltration(
                orig_infil,
                zone_key_to_local,
                zone_floor_areas,
                zone_volumes,
                zone_ext_wall_areas,
                zone_ext_areas,
                resolver,
            )
            mod_v = _eval_infiltration(
                cloned_infil,
                zone_key_to_local,
                zone_floor_areas,
                zone_volumes,
                zone_ext_wall_areas,
                zone_ext_areas,
                resolver,
            )
            d_vent_flow_hr = (mod_v - base_v).astype(np.float32)

    # 3. Thermostat setback (M_SETBACK)
    setback_heat_sp_hr: np.ndarray | None = None
    setback_cool_sp_hr: np.ndarray | None = None
    tstat_spec = measure_specs.get("thermostat_setback", {})
    tstat_types = {
        "HVACTEMPLATE:THERMOSTAT",
        "THERMOSTATSETPOINT:DUALSETPOINT",
        "SCHEDULE:COMPACT",
    }
    cloned_tstat = [
        ParsedIdfObject(o.obj_type, o.raw_type, list(o.fields))
        for o in raw_objects
        if o.obj_type in tstat_types
    ]
    thermostat_changed = False
    if isinstance(tstat_spec, dict) and cloned_tstat:
        thermostat_changed = _apply_thermostat_setback_measure(cloned_tstat, tstat_spec)
        if thermostat_changed:
            setback_heat_sp_hr, setback_cool_sp_hr = _resolve_setback_setpoints(
                raw_objects, cloned_tstat, zones, zone_key_to_local, resolver
            )

    return BuildingRetrofitDeltas(
        n_zones=n_z,
        lighting_changed=lighting_changed,
        d_lights_w_hr=d_lights_w_hr,
        d_gain_conv_hr=d_gain_conv_hr,
        d_gain_rad_hr=d_gain_rad_hr,
        infiltration_changed=infiltration_changed,
        d_vent_flow_hr=d_vent_flow_hr,
        thermostat_changed=thermostat_changed,
        setback_heat_sp_hr=setback_heat_sp_hr,
        setback_cool_sp_hr=setback_cool_sp_hr,
    )


def apply_scenario_patch_to_batch(
    base_batch: GeneralBatch,
    deltas_list: list[BuildingRetrofitDeltas],
    measure_ids: tuple[str, ...],
) -> tuple[GeneralBatch, list[int]]:
    """Apply a scenario cell's active measures to a packed ``GeneralBatch``.

    Only copies and patches the 1–6 modified float32 arrays, leaving geometry,
    constructions, CTF conduction modes, view factors, and exterior shading
    untouched in memory.

    Args:
        base_batch: Packed baseline ``GeneralBatch`` for the current chunk.
        deltas_list: Precomputed ``BuildingRetrofitDeltas`` aligned with
            ``base_batch`` buildings.
        measure_ids: Measure IDs (or aliases) active in this scenario cell.

    Returns:
        Tuple ``(patched_batch, changed_indices)`` where ``changed_indices``
        lists local building indices modified by at least one active measure.
    """
    canonical: set[str] = set()
    for raw_id in measure_ids:
        mapped = _MEASURE_ALIASES.get(raw_id)
        if mapped is None:
            raise ValueError(f"Unknown retrofit measure {raw_id!r}")
        canonical.add(mapped)

    use_led = "lighting_power_density" in canonical
    use_air = "infiltration_tightening" in canonical
    use_setback = "thermostat_setback" in canonical

    changed_indices: list[int] = []
    for bi, delta in enumerate(deltas_list):
        if (
            (use_led and delta.lighting_changed)
            or (use_air and delta.infiltration_changed)
            or (use_setback and delta.thermostat_changed)
        ):
            changed_indices.append(bi)

    if not changed_indices:
        return base_batch, changed_indices

    updates: dict[str, Any] = {}
    zone_offset = base_batch.zone_offset

    if use_led and any(d.lighting_changed for d in deltas_list):
        conv = base_batch.zone_gain_conv_hr.copy()
        rad = base_batch.zone_gain_rad_hr.copy()
        lights = (
            base_batch.bldg_lights_w_hr.copy()
            if base_batch.bldg_lights_w_hr is not None
            else np.zeros((len(base_batch.building_ids), 8760), dtype=np.float32)
        )
        for bi, delta in enumerate(deltas_list):
            if not delta.lighting_changed:
                continue
            z0 = int(zone_offset[bi])
            z1 = int(zone_offset[bi + 1])
            if delta.d_gain_conv_hr is not None:
                conv[z0:z1] += delta.d_gain_conv_hr
            if delta.d_gain_rad_hr is not None:
                rad[z0:z1] += delta.d_gain_rad_hr
            if delta.d_lights_w_hr is not None:
                lights[bi] += delta.d_lights_w_hr
        updates["zone_gain_conv_hr"] = conv
        updates["zone_gain_rad_hr"] = rad
        updates["bldg_lights_w_hr"] = lights

    if use_air and any(d.infiltration_changed for d in deltas_list):
        vent = base_batch.zone_vent_flow_hr.copy()
        for bi, delta in enumerate(deltas_list):
            if not delta.infiltration_changed or delta.d_vent_flow_hr is None:
                continue
            z0 = int(zone_offset[bi])
            z1 = int(zone_offset[bi + 1])
            vent[z0:z1] += delta.d_vent_flow_hr
        updates["zone_vent_flow_hr"] = vent

    if use_setback and any(d.thermostat_changed for d in deltas_list):
        heat_sp = base_batch.zone_heat_sp_hr.copy()
        cool_sp = base_batch.zone_cool_sp_hr.copy()
        for bi, delta in enumerate(deltas_list):
            if not delta.thermostat_changed:
                continue
            z0 = int(zone_offset[bi])
            z1 = int(zone_offset[bi + 1])
            if delta.setback_heat_sp_hr is not None:
                heat_sp[z0:z1] = delta.setback_heat_sp_hr
            if delta.setback_cool_sp_hr is not None:
                cool_sp[z0:z1] = delta.setback_cool_sp_hr
        updates["zone_heat_sp_hr"] = heat_sp
        updates["zone_cool_sp_hr"] = cool_sp

    return replace(base_batch, **updates), changed_indices
