import logging
import tempfile
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, Polygon

from openubem.idf.builder import BuildingIDF
from tests.test_builder_elevators_wired import _make_row

SWITCH = "OPENUBEM_WALL_ORIENTATION_FIX"
L_SHAPE = Polygon([(0, 0), (0, 40), (18, 40), (18, 18), (40, 18), (40, 0)])
SQUARE = Polygon([(0, 0), (0, 35), (35, 35), (35, 0)])
CASES = {
    "square_single_zone": ("SmallOffice", SQUARE, 1),
    "l_single_zone": ("SmallOffice", L_SHAPE, 1),
    "l_one_zone_per_floor": ("MidriseApartment", L_SHAPE, 3),
    "l_perimeter_core": ("LargeOffice", L_SHAPE, 3),
    "square_perimeter_core": ("LargeOffice", SQUARE, 3),
}


def _build(case):
    archetype, footprint, levels = CASES[case]
    row = _make_row(archetype, footprint_area_m2=1200.0, levels=levels)
    row["geometry"] = footprint
    row["footprint_area_m2"] = footprint.area
    gdf = gpd.GeoDataFrame([row], geometry="geometry", crs="EPSG:32618")
    builder = BuildingIDF(row)
    with tempfile.TemporaryDirectory() as tmp_dir:
        (Path(tmp_dir) / "idfs").mkdir()
        manifest = builder.build(gdf, {}, Path(tmp_dir))
        assert manifest["idf_path"], manifest
        text = Path(manifest["idf_path"]).read_text()
    return manifest, builder.idf, text


def _coords(obj):
    return [tuple(float(c) for c in p) for p in obj.coords]


def _normal(pts):
    nx = ny = nz = 0.0
    for p, q in zip(pts, pts[1:] + pts[:1]):
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return nx, ny, nz


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _surfaces(idf):
    return {s.Name.upper(): s for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"]}


def _windows(idf):
    return {w.Name.upper(): w for w in idf.idfobjects["FENESTRATIONSURFACE:DETAILED"]}


def _outdoor_wall_facing(idf):
    surfaces = _surfaces(idf).values()
    floors = {}
    for s in surfaces:
        if s.Surface_Type.lower() == "floor":
            floors.setdefault(s.Zone_Name.upper(), []).append(Polygon([p[:2] for p in _coords(s)]))
    facing = []
    for s in surfaces:
        if s.Surface_Type.lower() != "wall" or s.Outside_Boundary_Condition.lower() != "outdoors":
            continue
        pts = _coords(s)
        nx, ny, _ = _normal(pts)
        length = (nx * nx + ny * ny) ** 0.5
        ux, uy = nx / length, ny / length
        zmin = min(p[2] for p in pts)
        base = [p for p in pts if p[2] - zmin < 0.02]
        a, b = max(((p, q) for p in base for q in base), key=lambda e: Point(e[0][:2]).distance(Point(e[1][:2])))
        score = 0
        for frac in (0.13, 0.37, 0.5, 0.63, 0.87):
            x, y = a[0] + frac * (b[0] - a[0]), a[1] + frac * (b[1] - a[1])
            front = any(f.contains(Point(x + 0.05 * ux, y + 0.05 * uy)) for f in floors[s.Zone_Name.upper()])
            back = any(f.contains(Point(x - 0.05 * ux, y - 0.05 * uy)) for f in floors[s.Zone_Name.upper()])
            score += int(back and not front) - int(front and not back)
        assert score != 0, s.Name
        facing.append("outward" if score > 0 else "inward")
    return facing


def _shape(obj):
    pts = _coords(obj)
    normal = _normal(pts)
    return (
        sorted(tuple(round(c, 6) for c in p) for p in pts),
        round(0.5 * _dot(normal, normal) ** 0.5, 6),
    )


@pytest.mark.parametrize("case", list(CASES))
def test_fix_on_faces_outward_and_keeps_geometry(case, monkeypatch):
    monkeypatch.setenv(SWITCH, "0")
    _, off, _ = _build(case)
    monkeypatch.delenv(SWITCH)
    records = []
    logger = logging.getLogger("openubem.idf")
    for level in ("info", "warning"):
        monkeypatch.setattr(logger, level, lambda msg, *args: records.append(msg % args))
    manifest, on, _ = _build(case)

    off_facing = _outdoor_wall_facing(off)
    on_facing = _outdoor_wall_facing(on)
    assert "inward" in off_facing
    assert on_facing and on_facing.count("inward") == 0

    surfaces = _surfaces(on)
    windows = _windows(on)
    assert windows
    for window in windows.values():
        host = surfaces[window.Building_Surface_Name.upper()]
        assert _dot(_normal(_coords(window)), _normal(_coords(host))) > 0, window.Name

    pairs = [s for s in surfaces.values() if s.Outside_Boundary_Condition.lower() == "surface"]
    if manifest["num_zones"] > 1:
        assert pairs
    for s in pairs:
        partner = surfaces[s.Outside_Boundary_Condition_Object.upper()]
        assert _dot(_normal(_coords(s)), _normal(_coords(partner))) < 0, s.Name

    for before, after in ((_surfaces(off), surfaces), (_windows(off), windows)):
        assert before.keys() == after.keys()
        for name in before:
            assert _shape(before[name]) == _shape(after[name]), name

    assert "wall orientation fix turned walls=" in "\n".join(records)
    assert "unresolved same-direction" not in "\n".join(records)


def test_cases_cover_multi_zone_strategies(monkeypatch):
    strategies = {case: _build(case)[0]["zoning_strategy"] for case in CASES}
    assert strategies["l_single_zone"] == "single_zone"
    assert strategies["l_one_zone_per_floor"] == "one_zone_per_floor"
    assert "perimeter_core" in (strategies["l_perimeter_core"], strategies["square_perimeter_core"])


def test_counterclockwise_footprint_walls_are_not_turned(monkeypatch):
    monkeypatch.setitem(CASES, "ccw", ("SmallOffice", Polygon(list(L_SHAPE.exterior.coords)[::-1]), 1))
    monkeypatch.setenv(SWITCH, "0")
    _, off, _ = _build("ccw")
    monkeypatch.delenv(SWITCH)
    _, on, _ = _build("ccw")
    assert "inward" not in _outdoor_wall_facing(off)
    walls = {n: _coords(s) for n, s in _surfaces(off).items() if s.Surface_Type.lower() == "wall"}
    assert walls == {n: _coords(s) for n, s in _surfaces(on).items() if s.Surface_Type.lower() == "wall"}


@pytest.mark.parametrize("value", ["0", "false", "off"])
def test_switch_off_skips_orientation(value, monkeypatch):
    def _fail(idf):
        raise AssertionError("orientation ran")

    monkeypatch.setattr("openubem.idf.builder.normalise_surface_orientation", _fail)
    monkeypatch.setenv(SWITCH, value)
    _build("l_single_zone")
