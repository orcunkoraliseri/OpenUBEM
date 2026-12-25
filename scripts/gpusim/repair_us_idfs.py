#!/usr/bin/env python3
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import math
import os
from pathlib import Path
import time
from typing import Any

from shapely import set_precision
from shapely.geometry import Polygon
from shapely.ops import unary_union

from openubem.idf.interior_walls import _parse_objects, repair_idf_file
from openubem.idf.surface_orientation import (
    _newell,
    _pts,
    _stype,
    _wall_probe,
    _zone_centroids,
    _zone_floors,
    normalise_surface_orientation,
)

SOURCE_IDF_DIRS: dict[str, str] = {
    "open38": "open38_fix_rerun_2026-09-30_full",
    "open35": "open35_resim_2026-09-30_full",
    "base": "t07_resim_2026-09-09",
}

CSV_FIELDS: list[str] = [
    "stem",
    "source",
    "input_path",
    "output_path",
    "status",
    "walls_turned",
    "walls_turned_area_m2",
    "all_walls_turned",
    "all_walls_turned_area_m2",
    "walls_joined",
    "walls_joined_area_m2",
    "walls_left",
    "walls_left_area_m2",
    "outdoor_walls_before",
    "outdoor_walls_before_area_m2",
    "outdoor_walls_after",
    "outdoor_walls_after_area_m2",
    "outdoor_inward_after",
    "windows_removed",
    "windows_reversed",
    "interzone_pairs",
    "interzone_opposite",
    "warnings",
    "errors",
]

JOIN_CSV_FIELDS: list[str] = ["rooms_joined", "rooms_joined_area_m2", "rooms_left"]

_TINY_ROOM_M2 = 2.0
_STRAIGHT_M = 0.01
_GRID_M = 0.001
_ABSOLUTE_METHODS: dict[str, set[str]] = {
    "people": {"people"},
    "lights": {"lightinglevel"},
    "electricequipment": {"equipmentlevel"},
    "gasequipment": {"equipmentlevel"},
    "zoneinfiltration:designflowrate": {"flow/zone", "designflowrate"},
}


def _count_inward_outdoor_walls(text_idf: _TextIDF) -> int:
    surfaces = list(text_idf.idfobjects["BUILDINGSURFACE:DETAILED"])
    floors = _zone_floors(surfaces)
    centroids = _zone_centroids(surfaces, floors)
    inward = 0
    for surface in surfaces:
        if _stype(surface) != "WALL":
            continue
        if str(surface.Outside_Boundary_Condition).strip().upper() != "OUTDOORS":
            continue
        pts = _pts(surface)
        if len(pts) < 3:
            continue
        zone = str(surface.Zone_Name).strip().upper()
        facing, _, _ = _wall_probe(pts, floors.get(zone, []), centroids.get(zone))
        if facing == "inward":
            inward += 1
    return inward


def _surface_area(pts: list[tuple[float, float, float]]) -> float:
    """Return 3D polygon area in square metres via Newell's normal."""
    nx, ny, nz = _newell(pts)
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


def _is_triangle(polygons: list[list[tuple[float, float, float]]]) -> bool:
    union = unary_union(
        [set_precision(Polygon([p[:2] for p in pts]).buffer(0), _GRID_M) for pts in polygons]
    )
    if union.geom_type != "Polygon" or union.interiors:
        return False
    ring = list(union.exterior.coords)[:-1]
    trimmed = True
    while trimmed and len(ring) > 3:
        trimmed = False
        for i, (x, y) in enumerate(ring):
            (ax, ay), (bx, by) = ring[i - 1], ring[(i + 1) % len(ring)]
            length = math.hypot(bx - ax, by - ay)
            if length:
                offset = abs((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / length
            else:
                offset = math.hypot(x - ax, y - ay)
            if offset < _STRAIGHT_M:
                del ring[i]
                trimmed = True
                break
    return len(ring) == 3


def _kind(fields: list[tuple[str, int, int]]) -> str:
    return fields[0][0].lower()


def _value(fields: list[tuple[str, int, int]], index: int) -> str:
    return fields[index][0].lower() if index < len(fields) else ""


def _number(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def _surface_points(fields: list[tuple[str, int, int]]) -> list[tuple[float, float, float]]:
    return [
        tuple(float(fields[j + k][0]) for k in range(3)) for j in range(12, len(fields), 3)
    ]


def _zone_floor_polygons(objects) -> dict[str, list[list[tuple[float, float, float]]]]:
    floors: dict[str, list] = {}
    for fields, _ in objects:
        if _kind(fields) == "buildingsurface:detailed" and _value(fields, 2) == "floor":
            floors.setdefault(_value(fields, 4), []).append(_surface_points(fields))
    return floors


def _tiny_zones(floors) -> dict[str, float]:
    tiny: dict[str, float] = {}
    for zone, polygons in floors.items():
        area = sum(_surface_area(pts) for pts in polygons)
        if area < _TINY_ROOM_M2 and _is_triangle(polygons):
            tiny[zone] = area
    return tiny


def _object_removal(text: str, fields, end: int) -> tuple[int, int, str]:
    left = text.rfind("\n", 0, fields[0][1]) + 1
    right = text.find("\n", end) + 1 or len(text)
    after = right
    while after < len(text) and text[after] in " \t\r":
        after += 1
    if after < len(text) and text[after] == "\n":
        right = after + 1
    return left, right, ""


def _load_signature(fields) -> tuple[bool, tuple]:
    method = _value(fields, 4)
    absolute = method in _ABSOLUTE_METHODS[_kind(fields)]
    rest: list[Any] = []
    for index in range(3, len(fields)):
        value = _value(fields, index)
        number = _number(value)
        rest.append("" if absolute and index == 5 else value if number is None else number)
    return absolute, (_kind(fields), *rest)


def _join_room(text: str, objects, floors, tiny: str) -> tuple[str | None, str]:
    """Join one zone into its neighbour; return (new text, "") or (None, reason)."""
    surfaces = {
        _value(f, 1): f for f, _ in objects if _kind(f) == "buildingsurface:detailed"
    }
    zones = {_value(f, 1): (f, end) for f, end in objects if _kind(f) == "zone"}
    if tiny not in zones:
        return None, "no zone object"
    level = round(min(p[2] for pts in floors[tiny] for p in pts), 1)

    best_length, neighbour = 0.0, ""
    for fields in surfaces.values():
        if (
            _value(fields, 4) != tiny
            or _value(fields, 2) != "wall"
            or _value(fields, 6) != "surface"
        ):
            continue
        partner = surfaces.get(_value(fields, 7))
        if partner is None:
            continue
        other = _value(partner, 4)
        if other == tiny or other not in zones or other not in floors:
            continue
        if round(min(p[2] for pts in floors[other] for p in pts), 1) != level:
            continue
        pts = _surface_points(fields)
        length = max(math.dist(a[:2], b[:2]) for a in pts for b in pts)
        if length > best_length:
            best_length, neighbour = length, other
    if not neighbour:
        return None, "no shared wall"

    tiny_fields, tiny_end = zones[tiny]
    neighbour_fields = zones[neighbour][0]
    neighbour_name = neighbour_fields[1][0]
    multipliers = [_number(_value(f, 7) or "1") or 1.0 for f in (tiny_fields, neighbour_fields)]
    if multipliers[0] != multipliers[1]:
        return None, "zone multipliers differ"

    edits: list[tuple[int, int, str]] = []
    removed: set[int] = set()

    def remove(fields, end: int) -> None:
        removed.add(fields[0][1])
        edits.append(_object_removal(text, fields, end))

    def replace(fields, index: int, value: str) -> None:
        _, left, right = fields[index]
        edits.append((left, right, value))

    remove(tiny_fields, tiny_end)
    for index in (9, 10):
        values = [_number(_value(f, index)) for f in (tiny_fields, neighbour_fields)]
        if values[0] is None and values[1] is None:
            continue
        if values[0] is None or values[1] is None:
            return None, "zone volume or floor area cannot be added"
        replace(neighbour_fields, index, repr(values[0] + values[1]))

    between: set[str] = set()
    for name, fields in surfaces.items():
        if _value(fields, 2) != "wall" or _value(fields, 6) != "surface":
            continue
        partner = surfaces.get(_value(fields, 7))
        if partner is not None and {_value(fields, 4), _value(partner, 4)} == {tiny, neighbour}:
            between.update((name, _value(fields, 7)))
    for fields, end in objects:
        kind = _kind(fields)
        if kind == "buildingsurface:detailed":
            if _value(fields, 1) in between:
                remove(fields, end)
            elif _value(fields, 4) == tiny:
                replace(fields, 4, neighbour_name)
        elif kind == "fenestrationsurface:detailed" and _value(fields, 4) in between:
            remove(fields, end)

    lists = {
        _value(f, 1): [_value(f, i) for i in range(2, len(f))]
        for f, _ in objects
        if _kind(f) == "zonelist"
    }
    own: dict[str, list] = {tiny: [], neighbour: []}
    for fields, end in objects:
        if _kind(fields) not in _ABSOLUTE_METHODS:
            continue
        target = _value(fields, 2)
        if target in own:
            own[target].append((fields, end))
        elif target in lists:
            members = lists[target]
            if (tiny in members) != (neighbour in members):
                return None, f"zone list load not shared: {fields[1][0]}"
            if tiny in members and _load_signature(fields)[0]:
                return None, f"absolute zone list load: {fields[1][0]}"

    densities: dict[str, Counter] = {tiny: Counter(), neighbour: Counter()}
    for zone, loads in own.items():
        for fields, _ in loads:
            absolute, signature = _load_signature(fields)
            if not absolute:
                densities[zone][signature] += 1
    if densities[tiny] != densities[neighbour]:
        return None, "loads per area differ"
    receivers = [f for f, _ in own[neighbour] if _load_signature(f)[0]]
    for fields, end in own[tiny]:
        remove(fields, end)
        absolute, signature = _load_signature(fields)
        if not absolute:
            continue
        match = next((f for f in receivers if _load_signature(f)[1] == signature), None)
        values = [_number(_value(f, 5)) for f in (fields, match) if f is not None]
        if len(values) != 2 or None in values:
            return None, f"absolute load cannot be added: {fields[1][0]}"
        receivers.remove(match)
        replace(match, 5, repr(values[0] + values[1]))

    zone_units = [(f, e) for f, e in objects if _kind(f).startswith("hvactemplate:zone:")]
    systems: set[str] = set()
    thermostats: set[str] = set()
    for fields, end in zone_units:
        if _value(fields, 1) != tiny:
            continue
        remove(fields, end)
        if _kind(fields).endswith("idealloadsairsystem"):
            thermostats.add(_value(fields, 2))
        else:
            systems.add(_value(fields, 2))
            thermostats.add(_value(fields, 3))
    kept_units = [f for f, _ in zone_units if f[0][1] not in removed]
    for fields, end in objects:
        kind = _kind(fields)
        if kind == "hvactemplate:thermostat" and _value(fields, 1) in thermostats:
            if not any(_value(fields, 1) in (_value(u, 2), _value(u, 3)) for u in kept_units):
                remove(fields, end)
        elif kind.startswith("hvactemplate:system:"):
            name = _value(fields, 1)
            served = [u for u in kept_units if _value(u, 2) == name]
            if name in systems and not served:
                remove(fields, end)
            elif _value(fields, 3) == tiny:
                if not any(_value(u, 1) == neighbour for u in served):
                    return None, f"neighbour not served by system {fields[1][0]}"
                replace(fields, 3, neighbour_name)

    deleted_systems = {
        _value(f, 1)
        for f, _ in objects
        if f[0][1] in removed and _kind(f).startswith("hvactemplate:system:")
    }
    edited = {left for left, _, _ in edits}
    for fields, end in objects:
        if fields[0][1] in removed:
            continue
        for index in range(1, len(fields)):
            value = _value(fields, index)
            _, left, right = fields[index]
            if left in edited:
                continue
            if value == tiny and _kind(fields) == "zonelist" and index >= 2:
                if index + 1 < len(fields):
                    edits.append((left, fields[index + 1][1], ""))
                else:
                    edits.append((fields[index - 1][2], right, ""))
            elif value == tiny or value in deleted_systems:
                return None, f"still named by {fields[0][0]} {fields[1][0]}"

    for left, right, value in sorted(edits, reverse=True):
        text = text[:left] + value + text[right:]
    return text, ""


def join_tiny_rooms(text: str) -> tuple[str, dict[str, Any]]:
    """Join triangular zones under 2 m2 to the neighbour with the longest shared wall."""
    objects = _parse_objects(text)
    floors = _zone_floor_polygons(objects)
    original = {z: sum(_surface_area(p) for p in polys) for z, polys in floors.items()}
    joined: list[str] = []
    reasons: dict[str, str] = {}
    while True:
        tiny = _tiny_zones(floors)
        for zone in sorted(tiny, key=lambda z: (tiny[z], z)):
            if zone in reasons:
                continue
            new_text, reason = _join_room(text, objects, floors, zone)
            if new_text is None:
                reasons[zone] = reason
                continue
            text = new_text
            joined.append(zone)
            reasons = {}
            break
        else:
            break
        objects = _parse_objects(text)
        floors = _zone_floor_polygons(objects)
    return text, {
        "rooms_joined": len(joined),
        "rooms_joined_area_m2": round(sum(original[z] for z in joined), 4),
        "rooms_left": len(tiny),
        "warnings": [f"room_left {z}: {reasons[z]}" for z in sorted(tiny)],
    }


def _coord_start(fields: list[tuple[str, int, int]], default_start: int) -> int:
    """Determine the first coordinate field index for a surface object."""
    if len(fields) >= default_start + 9 and (len(fields) - default_start) % 3 == 0:
        return default_start
    alt = default_start - 1
    if len(fields) >= alt + 9 and (len(fields) - alt) % 3 == 0:
        return alt
    raise ValueError(f"unexpected coordinate layout for {fields[0][0]} {fields[1][0]}")


class _TextBuildingSurface:
    """Lightweight surface adapter compatible with surface_orientation helpers."""

    def __init__(self, fields: list[tuple[str, int, int]]) -> None:
        self._fields = fields
        self._first = _coord_start(fields, 12)
        self.Name = fields[1][0]
        self.Surface_Type = fields[2][0]
        self.Construction_Name = fields[3][0]
        self.Zone_Name = fields[4][0]
        self.Outside_Boundary_Condition = fields[6][0]
        self.Outside_Boundary_Condition_Object = fields[7][0]
        self._coords = [
            tuple(float(fields[j + k][0]) for k in range(3))
            for j in range(self._first, len(fields), 3)
        ]
        self.flipped = False
        self._edits: list[tuple[int, int, str]] = []

    @property
    def coords(self) -> list[tuple[float, float, float]]:
        return list(self._coords)

    def setcoords(self, new_coords: list[tuple[float, float, float]]) -> None:
        spans = self._fields[self._first :]
        triples = [spans[j : j + 3] for j in range(0, len(spans), 3)]
        self._edits.clear()
        if list(new_coords) == list(reversed(self._coords)):
            for old, new in zip(triples, reversed(triples)):
                for (_, left, right), (value, _, _) in zip(old, new):
                    self._edits.append((left, right, value))
            self.flipped = not self.flipped
        else:
            for triple, pt in zip(triples, new_coords):
                for (_, left, right), coord in zip(triple, pt):
                    self._edits.append((left, right, repr(float(coord))))
        self._coords = [tuple(float(c) for c in p) for p in new_coords]


class _TextFenestrationSurface:
    """Lightweight fenestration adapter compatible with surface_orientation helpers."""

    def __init__(self, fields: list[tuple[str, int, int]]) -> None:
        self._fields = fields
        self._first = _coord_start(fields, 10)
        self.Name = fields[1][0]
        self.Surface_Type = fields[2][0]
        self.Building_Surface_Name = fields[4][0]
        self._coords = [
            tuple(float(fields[j + k][0]) for k in range(3))
            for j in range(self._first, len(fields), 3)
        ]
        self.flipped = False
        self._edits: list[tuple[int, int, str]] = []

    @property
    def coords(self) -> list[tuple[float, float, float]]:
        return list(self._coords)

    def setcoords(self, new_coords: list[tuple[float, float, float]]) -> None:
        spans = self._fields[self._first :]
        triples = [spans[j : j + 3] for j in range(0, len(spans), 3)]
        self._edits.clear()
        if list(new_coords) == list(reversed(self._coords)):
            for old, new in zip(triples, reversed(triples)):
                for (_, left, right), (value, _, _) in zip(old, new):
                    self._edits.append((left, right, value))
            self.flipped = not self.flipped
        else:
            for triple, pt in zip(triples, new_coords):
                for (_, left, right), coord in zip(triple, pt):
                    self._edits.append((left, right, repr(float(coord))))
        self._coords = [tuple(float(c) for c in p) for p in new_coords]


class _TextIDF:
    """Minimal IDF view exposing BuildingSurface and FenestrationSurface objects."""

    def __init__(self, text: str) -> None:
        self._text = text
        surfaces: list[_TextBuildingSurface] = []
        windows: list[_TextFenestrationSurface] = []
        for fields, _ in _parse_objects(text):
            kind = fields[0][0].upper()
            if kind == "BUILDINGSURFACE:DETAILED":
                surfaces.append(_TextBuildingSurface(fields))
            elif kind == "FENESTRATIONSURFACE:DETAILED":
                windows.append(_TextFenestrationSurface(fields))
        self.idfobjects: dict[str, list[Any]] = {
            "BUILDINGSURFACE:DETAILED": surfaces,
            "FENESTRATIONSURFACE:DETAILED": windows,
        }

    def render(self) -> str:
        edits: list[tuple[int, int, str]] = []
        for surface in self.idfobjects["BUILDINGSURFACE:DETAILED"]:
            edits.extend(surface._edits)
        for window in self.idfobjects["FENESTRATIONSURFACE:DETAILED"]:
            edits.extend(window._edits)
        text = self._text
        for left, right, value in sorted(edits, reverse=True):
            text = text[:left] + value + text[right:]
        return text


def load_stems(stems_path: Path) -> list[str]:
    """Read building stems from a text file, preserving order and skipping blanks."""
    stems: list[str] = []
    seen: set[str] = set()
    with open(stems_path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line not in seen:
                seen.add(line)
                stems.append(line)
    return stems


def load_key_hints(key_path: Path | None, stem_set: set[str]) -> dict[str, tuple[str, str]]:
    """Return {stem: (source, city)} only for stems present in stem_set."""
    if key_path is None:
        return {}
    hints: dict[str, tuple[str, str]] = {}
    with open(key_path, encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            stem = row.get("stem", "")
            if stem not in stem_set:
                continue
            cell = row.get("cell", "baseline")
            if cell and cell != "baseline":
                continue
            hints[stem] = (row.get("source", ""), row.get("city", ""))
    return hints


def _pick_glob_hit(hits: list[Path]) -> Path | None:
    if not hits:
        return None
    if len(hits) > 1:
        auto_hits = [h for h in hits if h.name.startswith("auto__")]
        if auto_hits:
            return auto_hits[0]
    return hits[0]


def resolve_input_idf(
    stem: str,
    input_dir: Path,
    hint: tuple[str, str] | None = None,
) -> tuple[Path, str]:
    """Locate the input IDF path and source tag for a single stem."""
    direct = input_dir / f"{stem}.idf"
    if direct.is_file():
        return direct, hint[0] if hint and hint[0] else "direct"

    direct_idfs = input_dir / "idfs" / f"{stem}.idf"
    if direct_idfs.is_file():
        return direct_idfs, hint[0] if hint and hint[0] else "direct"

    if hint and hint[0] in SOURCE_IDF_DIRS:
        source, city = hint
        idfs_dir = input_dir / SOURCE_IDF_DIRS[source] / "idfs"
        cand = idfs_dir / f"{stem}.idf"
        if cand.is_file():
            return cand, source
        pattern = f"*__{city}_*__{stem}.idf" if city else f"*__{stem}.idf"
        picked = _pick_glob_hit(sorted(idfs_dir.glob(pattern)))
        if picked is not None:
            return picked, source

    for source, folder in SOURCE_IDF_DIRS.items():
        idfs_dir = input_dir / folder / "idfs"
        if not idfs_dir.is_dir():
            continue
        cand = idfs_dir / f"{stem}.idf"
        if cand.is_file():
            return cand, source
        picked = _pick_glob_hit(sorted(idfs_dir.glob(f"*__{stem}.idf")))
        if picked is not None:
            return picked, source

    picked = _pick_glob_hit(sorted(input_dir.rglob(f"{stem}.idf")))
    if picked is not None:
        return picked, hint[0] if hint and hint[0] else "unknown"
    picked = _pick_glob_hit(sorted(input_dir.rglob(f"*__{stem}.idf")))
    if picked is not None:
        return picked, hint[0] if hint and hint[0] else "unknown"
    raise FileNotFoundError(f"Missing IDF for stem={stem!r} under {input_dir}")


def repair_one_idf(
    source_path: Path, target_path: Path, join_tiny: bool = False
) -> dict[str, Any]:
    """Join inside walls and normalise surface orientations without touching inputs."""
    if source_path.resolve() == target_path.resolve():
        raise ValueError(f"Refusing to overwrite input file: {source_path}")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.stem}.idf.tmp")
    try:
        orig_text = source_path.read_text(encoding="utf-8", errors="surrogateescape")
        orig_idf = _TextIDF(orig_text)
        orig_walls = [
            s
            for s in orig_idf.idfobjects["BUILDINGSURFACE:DETAILED"]
            if s.Surface_Type.strip().lower() == "wall"
            and s.Outside_Boundary_Condition.strip().lower() == "outdoors"
        ]
        outdoor_before_count = len(orig_walls)
        outdoor_before_area = sum(_surface_area(s.coords) for s in orig_walls)
        area_by_name = {s.Name: _surface_area(s.coords) for s in orig_walls}

        join_report = repair_idf_file(source_path, tmp_path)

        mid_text = tmp_path.read_text(encoding="utf-8", errors="surrogateescape")
        text_idf = _TextIDF(mid_text)

        outdoor_after_join = [
            s
            for s in text_idf.idfobjects["BUILDINGSURFACE:DETAILED"]
            if s.Surface_Type.strip().lower() == "wall"
            and s.Outside_Boundary_Condition.strip().lower() == "outdoors"
        ]
        outdoor_after_count = len(outdoor_after_join)
        outdoor_after_area = sum(_surface_area(s.coords) for s in outdoor_after_join)

        after_join_names = {s.Name for s in outdoor_after_join}
        joined_area = sum(
            area for name, area in area_by_name.items() if name not in after_join_names
        )
        unpaired_names = set(join_report["unpaired"])
        left_area = sum(
            area for name, area in area_by_name.items() if name in unpaired_names
        )

        orient_report = normalise_surface_orientation(text_idf)
        inward_after = _count_inward_outdoor_walls(text_idf)

        all_turned_walls = [
            s
            for s in text_idf.idfobjects["BUILDINGSURFACE:DETAILED"]
            if s.Surface_Type.strip().lower() == "wall" and s.flipped
        ]
        outdoor_turned_walls = [
            s
            for s in all_turned_walls
            if s.Outside_Boundary_Condition.strip().lower() == "outdoors"
        ]
        walls_turned_area = sum(_surface_area(s.coords) for s in outdoor_turned_walls)
        all_walls_turned_area = sum(_surface_area(s.coords) for s in all_turned_walls)

        error_parts: list[str] = []
        if inward_after > 0:
            error_parts.append(f"inward_after={inward_after}")
        warning_parts: list[str] = []
        if orient_report["interzone_bad"]:
            warning_parts.append(f"interzone_bad={len(orient_report['interzone_bad'])}")
        if orient_report["pair_rule3"]:
            warning_parts.append(f"pair_rule3={len(orient_report['pair_rule3'])}")

        room_report: dict[str, Any] = {}
        if not error_parts:
            final_text = text_idf.render()
            if join_tiny:
                final_text, room_report = join_tiny_rooms(final_text)
                warning_parts.extend(room_report.pop("warnings"))
            tmp_path.write_text(final_text, encoding="utf-8", errors="surrogateescape")
            os.replace(tmp_path, target_path)
        else:
            tmp_path.unlink(missing_ok=True)
            target_path.unlink(missing_ok=True)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        target_path.unlink(missing_ok=True)
        raise

    return {
        **room_report,
        "walls_turned": len(outdoor_turned_walls),
        "walls_turned_area_m2": round(walls_turned_area, 4),
        "all_walls_turned": orient_report["WALL"]["reversed"],
        "all_walls_turned_area_m2": round(all_walls_turned_area, 4),
        "walls_joined": join_report["paired_walls"],
        "walls_joined_area_m2": round(joined_area, 4),
        "walls_left": len(join_report["unpaired"]),
        "walls_left_area_m2": round(left_area, 4),
        "outdoor_walls_before": outdoor_before_count,
        "outdoor_walls_before_area_m2": round(outdoor_before_area, 4),
        "outdoor_walls_after": outdoor_after_count,
        "outdoor_walls_after_area_m2": round(outdoor_after_area, 4),
        "outdoor_inward_after": inward_after,
        "windows_removed": len(join_report["removed_windows"]),
        "windows_reversed": orient_report["windows_reversed"],
        "interzone_pairs": orient_report["interzone_pairs"],
        "interzone_opposite": orient_report["interzone_opposite"],
        "warnings": "; ".join(warning_parts),
        "errors": "; ".join(error_parts),
    }


def _empty_row(stem: str, source: str, input_path: str, output_path: str, status: str, err: str) -> dict[str, Any]:
    return {
        "stem": stem,
        "source": source,
        "input_path": input_path,
        "output_path": output_path,
        "status": status,
        "walls_turned": 0,
        "walls_turned_area_m2": 0.0,
        "all_walls_turned": 0,
        "all_walls_turned_area_m2": 0.0,
        "walls_joined": 0,
        "walls_joined_area_m2": 0.0,
        "walls_left": 0,
        "walls_left_area_m2": 0.0,
        "outdoor_walls_before": 0,
        "outdoor_walls_before_area_m2": 0.0,
        "outdoor_walls_after": 0,
        "outdoor_walls_after_area_m2": 0.0,
        "outdoor_inward_after": 0,
        "windows_removed": 0,
        "windows_reversed": 0,
        "interzone_pairs": 0,
        "interzone_opposite": 0,
        "warnings": "",
        "errors": err,
    }


def _worker_task(
    stem: str,
    input_dir: str,
    out_dir: str,
    hint: tuple[str, str] | None,
    join_tiny: bool = False,
) -> dict[str, Any]:
    in_root = Path(input_dir)
    out_root = Path(out_dir)
    target_path = out_root / f"{stem}.idf"
    source_str = ""
    src_tag = hint[0] if hint else ""
    try:
        source_path, src_tag = resolve_input_idf(stem, in_root, hint)
        source_str = str(source_path)
        metrics = repair_one_idf(source_path, target_path, join_tiny)
        has_error = bool(metrics["errors"])
        return {
            "stem": stem,
            "source": src_tag,
            "input_path": source_str,
            "output_path": "" if has_error else str(target_path),
            "status": "error" if has_error else "ok",
            **metrics,
        }
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        return _empty_row(
            stem,
            src_tag,
            source_str,
            "",
            "error",
            f"{type(exc).__name__}: {exc}",
        )


def _load_existing_rows(
    csv_path: Path, out_dir: Path, join_tiny: bool = False
) -> dict[str, dict[str, Any]]:
    if not csv_path.is_file():
        return {}
    existing: dict[str, dict[str, Any]] = {}
    with open(csv_path, encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if ("rooms_joined" in (reader.fieldnames or [])) != join_tiny:
            return {}
        for row in reader:
            stem = row.get("stem", "")
            if not stem:
                continue
            target = out_dir / f"{stem}.idf"
            if row.get("status") in {"ok", "resumed"} and not row.get("errors") and target.is_file():
                row["status"] = "resumed"
                existing[stem] = row
    return existing


def _write_csv(
    csv_path: Path, rows: list[dict[str, Any]], join_tiny: bool = False
) -> None:
    tmp = csv_path.with_name(f".{csv_path.name}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        fieldnames = CSV_FIELDS + JOIN_CSV_FIELDS if join_tiny else CSV_FIELDS
        writer = csv.DictWriter(handle, fieldnames=fieldnames, restval=0)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, csv_path)


def run_repair(
    input_dir: Path,
    stems_path: Path,
    out_dir: Path,
    key_path: Path | None = None,
    workers: int = 2,
    resume: bool = True,
    join_tiny: bool = False,
) -> dict[str, Any]:
    """Repair all IDFs listed in stems_path from input_dir into out_dir."""
    input_dir = Path(input_dir)
    out_dir = Path(out_dir)
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")
    if input_dir.resolve() == out_dir.resolve():
        raise ValueError("out_dir must differ from input_dir so inputs are never overwritten")

    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob(".*.idf.tmp"):
        stale.unlink(missing_ok=True)

    stems = load_stems(stems_path)
    hints = load_key_hints(key_path, set(stems))
    csv_path = out_dir / "repair_summary.csv"

    results_by_stem: dict[str, dict[str, Any]] = (
        _load_existing_rows(csv_path, out_dir, join_tiny) if resume else {}
    )
    todo = [s for s in stems if s not in results_by_stem]
    t0 = time.monotonic()
    total = len(stems)
    completed = len(results_by_stem)

    if todo:
        if workers <= 1:
            for stem in todo:
                row = _worker_task(
                    stem, str(input_dir), str(out_dir), hints.get(stem), join_tiny
                )
                results_by_stem[stem] = row
                completed += 1
                if completed % 50 == 0 or completed == total:
                    ordered = [results_by_stem[s] for s in stems if s in results_by_stem]
                    _write_csv(csv_path, ordered, join_tiny)
                    elapsed = time.monotonic() - t0
                    pct = 100.0 * completed / total if total else 100.0
                    print(
                        f"repair_us_idfs: {completed}/{total} ({pct:.1f}%) elapsed={elapsed:.1f}s",
                        flush=True,
                    )
        else:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(
                        _worker_task,
                        stem,
                        str(input_dir),
                        str(out_dir),
                        hints.get(stem),
                        join_tiny,
                    ): stem
                    for stem in todo
                }
                for fut in as_completed(futures):
                    row = fut.result()
                    results_by_stem[row["stem"]] = row
                    completed += 1
                    if completed % 50 == 0 or completed == total:
                        ordered = [results_by_stem[s] for s in stems if s in results_by_stem]
                        _write_csv(csv_path, ordered, join_tiny)
                        elapsed = time.monotonic() - t0
                        pct = 100.0 * completed / total if total else 100.0
                        print(
                            f"repair_us_idfs: {completed}/{total} ({pct:.1f}%) elapsed={elapsed:.1f}s",
                            flush=True,
                        )

    ordered_rows = [results_by_stem[s] for s in stems]
    _write_csv(csv_path, ordered_rows, join_tiny)
    error_count = sum(1 for r in ordered_rows if r["errors"] or r["status"] == "error")
    return {
        "total": total,
        "processed": len(todo),
        "resumed": total - len(todo),
        "errors": error_count,
        "csv_path": str(csv_path),
        "out_dir": str(out_dir),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Repair U.S. IDF files: join interior walls and turn outdoor walls outward."
    )
    parser.add_argument("--input-dir", required=True, type=Path, help="Input IDF root directory")
    parser.add_argument("--stems", required=True, type=Path, help="Path to stem list file")
    parser.add_argument("--out-dir", required=True, type=Path, help="New output directory")
    parser.add_argument("--key", default=None, type=Path, help="Optional us_key.csv for source hints")
    parser.add_argument("--workers", default=2, type=int, help="Parallel worker processes")
    parser.add_argument("--resume", action="store_true", default=True, help="Resume existing outputs")
    parser.add_argument("--no-resume", dest="resume", action="store_false", help="Reprocess all stems")
    parser.add_argument(
        "--join-tiny-rooms",
        action="store_true",
        help="Join triangular zones under 2 m2 to a neighbour",
    )
    args = parser.parse_args()

    summary = run_repair(
        input_dir=args.input_dir,
        stems_path=args.stems,
        out_dir=args.out_dir,
        key_path=args.key,
        workers=args.workers,
        resume=args.resume,
        join_tiny=args.join_tiny_rooms,
    )
    print(
        f"done: total={summary['total']} processed={summary['processed']} "
        f"resumed={summary['resumed']} errors={summary['errors']} -> {summary['csv_path']}",
        flush=True,
    )


if __name__ == "__main__":
    main()
