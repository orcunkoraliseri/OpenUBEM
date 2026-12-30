"""FINDING 309: roofs lost while touching flats are cut against each other."""
from __future__ import annotations

import pytest

import scripts.run_eu_s2_campaign as camp


class _Surface:
    def __init__(self, **fields):
        self.coords = fields.pop("coords", [])
        self.__dict__.update(fields)

    def setcoords(self, ring):
        self.coords = list(ring)


class _Idf:
    def __init__(self, surfaces):
        self.idfobjects = {"BUILDINGSURFACE:DETAILED": surfaces}

    def newidfobject(self, _key, **fields):
        surface = _Surface(**fields)
        self.idfobjects["BUILDINGSURFACE:DETAILED"].append(surface)
        return surface


def _rect(x0, x1, z=9.0):
    return [(x0, 0.0, z), (x1, 0.0, z), (x1, 5.0, z), (x0, 5.0, z)]


def _top(name, zone, ring, kind="roof"):
    return _Surface(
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
