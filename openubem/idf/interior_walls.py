from __future__ import annotations

import math
import os
import re
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from openubem.idf.surface_orientation import _newell

_KEY_DECIMALS = 2
_PROBE_M = 0.05


def interior_wall_fix_enabled() -> bool:
    val = os.environ.get("OPENUBEM_INTERIOR_WALL_FIX", "1").strip().lower()
    return val in {"1", "true", "on"}


def _mid_and_normal(pts):
    nx, ny, nz = _newell(pts)
    length = math.hypot(nx, ny, nz)
    if length == 0.0:
        return None
    mid = tuple(sum(p[i] for p in pts) / len(pts) for i in range(2))
    return mid, (nx / length, ny / length, nz / length)


def _side_flags(pts, area, step):
    probe = _mid_and_normal(pts)
    if probe is None or area is None:
        return None
    (mx, my), (nx, ny, _) = probe
    return (
        area.contains(Point(mx + step * nx, my + step * ny)),
        area.contains(Point(mx - step * nx, my - step * ny)),
    )


def _floor_union(polys):
    return unary_union([Polygon([p[:2] for p in pts]).buffer(0).buffer(0.01) for pts in polys])


def _plan(walls, floors):
    groups: dict = {}
    for index, (_, _, pts) in enumerate(walls):
        key = frozenset(tuple(round(c, _KEY_DECIMALS) for c in p) for p in pts)
        groups.setdefault(key, []).append(index)

    by_zone: dict = {}
    by_level: dict = {}
    for zone, pts in floors:
        by_zone.setdefault(zone, []).append(pts)
        by_level.setdefault(round(min(p[2] for p in pts), 1), []).append(pts)
    zone_area = {z: _floor_union(v) for z, v in by_zone.items()}

    pairs, reverse, paired = [], [], set()
    for members in groups.values():
        if len(members) != 2:
            continue
        a, b = members
        if walls[a][1] == walls[b][1] or len(walls[a][2]) != len(walls[b][2]):
            continue
        flips, normals = [], []
        for i in members:
            _, zone, pts = walls[i]
            flags = _side_flags(pts, zone_area.get(zone), _PROBE_M)
            if flags is None or flags[0] == flags[1]:
                break
            flips.append(flags[0])
            normal = _mid_and_normal(pts)[1]
            normals.append(tuple(-c for c in normal) if flags[0] else normal)
        if len(flips) != 2 or sum(x * y for x, y in zip(*normals)) > -0.99:
            continue
        pairs.append((a, b))
        paired.update(members)
        reverse.extend(i for i, flip in zip(members, flips) if flip)

    level_area = {z: _floor_union(v) for z, v in by_level.items()}
    unpaired = []
    for index, (name, _, pts) in enumerate(walls):
        if index in paired:
            continue
        z0 = min(p[2] for p in pts)
        level = next((k for k in level_area if abs(k - z0) < 0.35), None)
        if level is None:
            continue
        flags = _side_flags(pts, level_area[level], 0.1)
        if flags and flags[0] and flags[1]:
            unpaired.append(name)
    return pairs, reverse, unpaired


def pair_interior_walls(idf) -> dict:
    surfaces, walls, floors = [], [], []
    for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"]:
        kind = str(s.Surface_Type).strip().lower()
        if kind == "floor":
            floors.append((s.Zone_Name, [tuple(map(float, p)) for p in s.coords]))
        elif kind == "wall" and str(s.Outside_Boundary_Condition).strip().lower() == "outdoors":
            surfaces.append(s)
            walls.append((s.Name, s.Zone_Name, [tuple(map(float, p)) for p in s.coords]))
    pairs, reverse, unpaired = _plan(walls, floors)
    for i in reverse:
        surfaces[i].setcoords(list(reversed(walls[i][2])))
    for a, b in pairs:
        for i, j in ((a, b), (b, a)):
            surfaces[i].Outside_Boundary_Condition = "surface"
            surfaces[i].Outside_Boundary_Condition_Object = walls[j][0]
            surfaces[i].Sun_Exposure = "NoSun"
            surfaces[i].Wind_Exposure = "NoWind"
    return {"paired_walls": 2 * len(pairs), "reversed_walls": len(reverse), "unpaired": unpaired}


def _parse_objects(text: str):
    masked = re.sub(r"!.*", lambda m: " " * len(m.group()), text)
    objects, fields, start = [], [], 0
    for m in re.finditer(r"[,;]", masked):
        chunk = masked[start:m.start()]
        value = chunk.strip()
        left = start + (len(chunk) - len(chunk.lstrip()) if value else len(chunk))
        fields.append((value, left, left + len(value)))
        start = m.end()
        if m.group() == ";":
            objects.append((fields, m.end()))
            fields = []
    return objects


def repair_idf_file(source, target) -> dict:
    with open(source, encoding="utf-8", errors="surrogateescape", newline="") as handle:
        text = handle.read()
    objects = _parse_objects(text)

    records, walls, floors, windows = [], [], [], []
    for fields, end in objects:
        kind = fields[0][0].lower()
        if kind == "fenestrationsurface:detailed":
            windows.append((fields, end))
        if kind != "buildingsurface:detailed":
            continue
        first = 12
        if len(fields) < first + 9 or (len(fields) - first) % 3:
            raise ValueError(f"unexpected surface layout: {fields[1][0]}")
        pts = [tuple(float(fields[j + k][0]) for k in range(3)) for j in range(first, len(fields), 3)]
        surface_type = fields[2][0].lower()
        if surface_type == "floor":
            floors.append((fields[4][0], pts))
        elif surface_type == "wall" and fields[6][0].lower() == "outdoors":
            records.append(fields)
            walls.append((fields[1][0], fields[4][0], pts))
    pairs, reverse, unpaired = _plan(walls, floors)

    edits = []
    for a, b in pairs:
        for i, j in ((a, b), (b, a)):
            for position, value in ((6, "surface"), (7, walls[j][0]), (8, "NoSun"), (9, "NoWind")):
                _, left, right = records[i][position]
                edits.append((left, right, value))
    for i in reverse:
        fields = records[i]
        spans = fields[12:]
        triples = [spans[j:j + 3] for j in range(0, len(spans), 3)]
        for old, new in zip(triples, reversed(triples)):
            for (_, left, right), (value, _, _) in zip(old, new):
                edits.append((left, right, value))

    paired_names = {walls[i][0].lower() for pair in pairs for i in pair}
    removed = []
    for fields, end in windows:
        if fields[4][0].lower() not in paired_names:
            continue
        left = text.rfind("\n", 0, fields[0][1]) + 1
        right = text.find("\n", end) + 1 or len(text)
        blank = re.compile(r"[ \t\r]*\n").match(text, right)
        edits.append((left, blank.end() if blank else right, ""))
        removed.append(fields[1][0])

    for left, right, value in sorted(edits, reverse=True):
        text = text[:left] + value + text[right:]
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        handle.write(text)
    return {
        "paired_walls": 2 * len(pairs),
        "reversed_walls": len(reverse),
        "removed_windows": removed,
        "unpaired": unpaired,
    }
