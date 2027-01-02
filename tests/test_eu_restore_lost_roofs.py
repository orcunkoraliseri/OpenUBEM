"""FINDING 309: roofs and ground floors lost while touching flats are cut, and
pieces left twice when a cut fails."""
from __future__ import annotations

import pandas as pd
import pytest
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

import scripts.run_eu_s2_campaign as camp


class _Surface:
    def __init__(self, **fields):
        self.coords = fields.pop("coords", [])
        self.__dict__.update(fields)

    def setcoords(self, ring):
        self.coords = list(ring)


class _Idf:
    def __init__(self, surfaces, zones=("A", "B")):
        self.idfobjects = {"BUILDINGSURFACE:DETAILED": surfaces, "ZONE": [_Surface(Name=z) for z in zones]}

    def newidfobject(self, _key, **fields):
        surface = _Surface(**fields)
        self.idfobjects["BUILDINGSURFACE:DETAILED"].append(surface)
        return surface


def _rect(x0, x1, z=9.0):
    return [(x0, 0.0, z), (x1, 0.0, z), (x1, 5.0, z), (x0, 5.0, z)]


def _top(name, zone, ring, kind="roof"):
    return _Surface(
        Outside_Boundary_Condition="",
        Name=name, Zone_Name=zone, Surface_Type=kind, Construction_Name="EU_Roof",
        Sun_Exposure="SunExposed", Wind_Exposure="WindExposed", coords=ring,
    )


def _snapshot():
    return camp._roof_snapshot(_Idf([_top("A roof", "A", _rect(0, 10)), _top("B roof", "B", _rect(10, 20))]))


def test_a_lost_roof_comes_back_unchanged():
    idf = _Idf([_top("A roof", "A", _rect(0, 10)), _top("B roof_1", "B", _rect(10, 10.0001))])
    stats = camp._restore_lost_roofs(idf, _snapshot())
    back = [s for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"] if s.Name == "B roof"]
    assert stats["roofs_restored"] == 1 and stats["area_m2"] == pytest.approx(50.0, abs=0.05)
    assert len(back) == 1 and back[0].Zone_Name == "B" and back[0].Sun_Exposure == "SunExposed"


def test_only_the_missing_part_is_added():
    idf = _Idf([_top("A roof", "A", _rect(0, 10)), _top("B roof", "B", _rect(10, 14))])
    stats = camp._restore_lost_roofs(idf, _snapshot())
    assert stats["roofs_restored"] == 1 and stats["area_m2"] == pytest.approx(30.0, abs=0.05)
    assert idf.idfobjects["BUILDINGSURFACE:DETAILED"][-1].Name == "B roof_R1"


def test_complete_roofs_and_covered_roofs_are_left_alone():
    tops = [_top("A roof_1", "A", _rect(0, 6)), _top("A roof_2", "A", _rect(6, 10), "ceiling"), _top("B roof", "B", _rect(10, 20))]
    idf = _Idf(tops)
    assert camp._restore_lost_roofs(idf, _snapshot())["roofs_restored"] == 0
    assert len(idf.idfobjects["BUILDINGSURFACE:DETAILED"]) == 3


def test_switch_off(monkeypatch):
    monkeypatch.setenv("OPENUBEM_EU_RESTORE_ROOFS", "0")
    idf = _Idf([_top("A roof", "A", _rect(0, 10))])
    assert camp._restore_lost_roofs(idf, _snapshot())["roofs_restored"] == 0


def test_a_lost_ground_floor_comes_back_and_upper_floors_do_not():
    ground, upper = _top("A floor", "A", _rect(0, 10, 0.0), "floor"), _top("B floor", "B", _rect(0, 10, 3.0), "floor")
    snapshot = camp._roof_snapshot(_Idf([ground, upper]))
    idf = _Idf([_top("A roof", "A", _rect(0, 10, 0.0))])
    stats = camp._restore_lost_roofs(idf, snapshot)
    back = idf.idfobjects["BUILDINGSURFACE:DETAILED"][-1]
    assert stats["floors_restored"] == 1 and stats["roofs_restored"] == 0
    assert (back.Name, back.Surface_Type, back.Outside_Boundary_Condition) == ("A floor", "floor", "ground")


def test_a_failed_cut_is_repeated_on_a_grid(monkeypatch):
    whole, overlap = box(0, 0, 10, 5), box(0, 0, 4, 5)
    monkeypatch.setattr(Polygon, "difference", lambda self, other, grid_size=None: self)
    assert camp._remainder(whole, overlap).area == pytest.approx(30.0, abs=0.02)
    monkeypatch.setenv("OPENUBEM_EU_CHECK_REMAINDER", "0")
    assert camp._remainder(whole, overlap).area == pytest.approx(50.0)


def test_a_ring_shaped_gap_is_written_as_hole_free_pieces():
    def square(a, b):
        return [(a, a, 9.0), (b, a, 9.0), (b, b, 9.0), (a, b, 9.0)]

    snapshot = camp._roof_snapshot(_Idf([_top("A roof", "A", square(0, 10))]))
    idf = _Idf([_top("A roof_1", "A", square(3, 7))])
    stats = camp._restore_lost_roofs(idf, snapshot)
    added = [Polygon([(p[0], p[1]) for p in s.coords]) for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"][1:]]
    survivor = box(3, 3, 7, 7)
    assert all(piece.is_valid and not piece.interiors for piece in added)
    assert sum(piece.area for piece in added) == pytest.approx(84.0, abs=0.05) == stats["area_m2"]
    assert all(piece.intersection(survivor).area < 1e-6 for piece in added)
    assert unary_union(added).area == pytest.approx(sum(piece.area for piece in added))
    assert stats["roofs_restored"] == len(added) == len({s.Name for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"][1:]})


def test_a_vanished_zone_is_not_restored():
    idf = _Idf([], zones=("A",))
    assert camp._restore_lost_roofs(idf, _snapshot())["roofs_restored"] == 1
    assert [s.Zone_Name for s in idf.idfobjects["BUILDINGSURFACE:DETAILED"]] == ["A"]


def test_a_zone_left_without_surfaces_is_restored():
    idf = _Idf([])
    assert camp._restore_lost_roofs(idf, _snapshot())["roofs_restored"] == 2


def test_a_repeated_extrusion_replaces_the_snapshot(monkeypatch, tmp_path):
    class _Stop(Exception):
        pass

    seen = []

    def extrude_twice(idf, zones, context):
        for _ in range(2):
            camp._surfaces._extrude_zone_groups(idf, zones, None)

    def capture(idf, snapshot):
        seen.extend(snapshot)
        raise _Stop

    monkeypatch.setattr(camp, "extrude_geometry", extrude_twice)
    monkeypatch.setattr(camp, "_extrude_zone_groups_per_storey", lambda *args: None)
    monkeypatch.setattr(camp, "_roof_snapshot", lambda idf: [{"name": "A roof"}])
    monkeypatch.setattr(camp, "_clip_zone_horizontals_to_own_polygon", lambda *args: {})
    monkeypatch.setattr(camp, "_restore_lost_roofs", capture)
    with pytest.raises(_Stop):
        camp.build_idf_for_building(pd.Series({"building_id": "retry"}), {}, [], tmp_path)
    assert seen == [{"name": "A roof"}]
