import logging
import tempfile
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from openubem.idf.builder import BuildingIDF
from openubem.idf.interior_walls import repair_idf_file
from tests.test_builder_elevators_wired import _make_row

SWITCH = "OPENUBEM_INTERIOR_WALL_FIX"
L_CW = [(0, 0), (0, 40), (18, 40), (18, 18), (40, 18), (40, 0)]
SQUARE_CW = [(0, 0), (0, 35), (35, 35), (35, 0)]
FOOTPRINTS = {
    "l_clockwise": L_CW,
    "l_counterclockwise": L_CW[::-1],
    "square_clockwise": SQUARE_CW,
    "square_counterclockwise": SQUARE_CW[::-1],
}


def _build(name):
    footprint = Polygon(FOOTPRINTS[name])
    row = _make_row("LargeOffice", footprint_area_m2=footprint.area, levels=3)
    row["geometry"] = footprint
    row["footprint_area_m2"] = footprint.area
    gdf = gpd.GeoDataFrame([row], geometry="geometry", crs="EPSG:32618")
    builder = BuildingIDF(row)
    with tempfile.TemporaryDirectory() as tmp_dir:
        (Path(tmp_dir) / "idfs").mkdir()
        manifest = builder.build(gdf, {}, Path(tmp_dir))
        assert manifest["zoning_strategy"] == "perimeter_core", manifest
        text = Path(manifest["idf_path"]).read_text()
    return builder.idf, text


def _coords(obj):
    return [tuple(float(c) for c in p) for p in obj.coords]


def _normal(pts):
    nx = ny = nz = 0.0
    for p, q in zip(pts, pts[1:] + pts[:1]):
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return nx, ny, nz


def _walls(idf):
    return [s for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"] if s.Surface_Type.lower() == "wall"]


def _inside_walls(idf):
    floors = {}
    for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"]:
        if s.Surface_Type.lower() == "floor":
            pts = _coords(s)
            floors.setdefault(round(pts[0][2], 1), []).append(Polygon([p[:2] for p in pts]).buffer(0.01))
    areas = {z: unary_union(v) for z, v in floors.items()}
    found = []
    for wall in _walls(idf):
        pts = _coords(wall)
        nx, ny, nz = _normal(pts)
        length = (nx * nx + ny * ny + nz * nz) ** 0.5
        mx = sum(p[0] for p in pts) / len(pts)
        my = sum(p[1] for p in pts) / len(pts)
        area = areas[round(min(p[2] for p in pts), 1)]
        if all(area.contains(Point(mx + d * nx / length, my + d * ny / length)) for d in (0.1, -0.1)):
            found.append(wall)
    return found


def _windows(idf):
    return {
        w.Building_Surface_Name.upper(): sorted(_coords(w))
        for w in idf.idfobjects["FENESTRATIONSURFACE:DETAILED"]
    }


def _outer(idf):
    inside = {w.Name for w in _inside_walls(idf)}
    windows = _windows(idf)
    return {
        w.Name: (
            str(w.Outside_Boundary_Condition).lower(),
            w.Sun_Exposure,
            w.Wind_Exposure,
            w.Construction_Name,
            _coords(w),
            windows.get(w.Name.upper()),
        )
        for w in _walls(idf)
        if w.Name not in inside
    }


def _assert_paired(idf):
    inside = _inside_walls(idf)
    assert inside
    by_name = {w.Name.upper(): w for w in _walls(idf)}
    windows = _windows(idf)
    for wall in _walls(idf):
        if str(wall.Outside_Boundary_Condition).lower() == "surface":
            assert wall.Name.upper() not in windows
    for wall in inside:
        assert str(wall.Outside_Boundary_Condition).lower() == "surface"
        assert (wall.Sun_Exposure, wall.Wind_Exposure) == ("NoSun", "NoWind")
        other = by_name[wall.Outside_Boundary_Condition_Object.upper()]
        assert other.Outside_Boundary_Condition_Object.upper() == wall.Name.upper()
        assert other.Construction_Name == wall.Construction_Name
        a, b = _normal(_coords(wall)), _normal(_coords(other))
        assert a == pytest.approx(tuple(-c for c in b), abs=1e-3)


@pytest.mark.parametrize("name", list(FOOTPRINTS))
def test_interior_walls_are_interzone_pairs(name, monkeypatch, caplog):
    monkeypatch.delenv(SWITCH, raising=False)
    with caplog.at_level(logging.INFO, logger="openubem.idf.builder"):
        on, _ = _build(name)
    _assert_paired(on)
    monkeypatch.setenv(SWITCH, "0")
    off, _ = _build(name)
    assert _outer(on) == _outer(off)


@pytest.mark.parametrize("name", ["l_clockwise", "square_clockwise"])
@pytest.mark.parametrize("wall_orientation_off", [False, True])
def test_switch_off_shows_the_fault_and_file_repair_removes_it(
    name, wall_orientation_off, monkeypatch, tmp_path
):
    monkeypatch.setenv(SWITCH, "0")
    if wall_orientation_off:
        monkeypatch.setenv("OPENUBEM_WALL_ORIENTATION_FIX", "0")
    idf, text = _build(name)
    inside = [w for w in _inside_walls(idf) if str(w.Outside_Boundary_Condition).lower() == "outdoors"]
    assert inside
    assert all(w.Name.upper() in _windows(idf) for w in inside)

    source = tmp_path / "before.idf"
    source.write_text(text)
    report = repair_idf_file(source, tmp_path / "after.idf")
    assert report["unpaired"] == []
    assert report["paired_walls"] == len(inside)
    assert len(report["removed_windows"]) == len(inside)
    if wall_orientation_off:
        assert report["reversed_walls"] > 0

    from geomeppy import IDF

    repaired = IDF(str(tmp_path / "after.idf"))
    _assert_paired(repaired)
    assert _outer(repaired).keys() == _outer(idf).keys()
    assert _windows(repaired).keys() == {
        k for k in _windows(idf) if k not in {w.Name.upper() for w in inside}
    }
