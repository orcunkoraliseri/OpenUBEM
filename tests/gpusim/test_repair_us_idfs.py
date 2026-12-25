from __future__ import annotations

import csv
import os
from pathlib import Path
import subprocess
import sys

import geopandas as gpd
from geomeppy import IDF
import pytest
from shapely.geometry import Polygon

from openubem import config
from openubem.idf.builder import BuildingIDF
from openubem.idf.interior_walls import _parse_objects
from openubem.idf.surface_orientation import (
    _newell,
    check_interzone_pairs,
    measure_outdoor_walls,
    normalise_surface_orientation,
)
from scripts.gpusim.repair_us_idfs import (
    CSV_FIELDS,
    JOIN_CSV_FIELDS,
    _TextIDF,
    join_tiny_rooms,
    repair_one_idf,
    run_repair,
)
from tests.test_builder_elevators_wired import _make_row

L_CW = [(0, 0), (0, 40), (18, 40), (18, 18), (40, 18), (40, 0)]


def _build_unfixed_idf(target_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("OPENUBEM_INTERIOR_WALL_FIX", "0")
    monkeypatch.setenv("OPENUBEM_WALL_ORIENTATION_FIX", "0")
    footprint = Polygon(L_CW)
    row = _make_row("LargeOffice", footprint_area_m2=footprint.area, levels=3)
    row["geometry"] = footprint
    row["footprint_area_m2"] = footprint.area
    gdf = gpd.GeoDataFrame([row], geometry="geometry", crs="EPSG:32618")
    build_dir = target_path.parent / "_build"
    (build_dir / "idfs").mkdir(parents=True, exist_ok=True)
    manifest = BuildingIDF(row).build(gdf, {}, build_dir)
    text = Path(manifest["idf_path"]).read_text(encoding="utf-8")
    target_path.write_text(text, encoding="utf-8")
    return target_path


def _surface_area(coords) -> float:
    nx, ny, nz = _newell([tuple(float(c) for c in p) for p in coords])
    return 0.5 * (nx * nx + ny * ny + nz * nz) ** 0.5


def _non_wall_records(text: str) -> list[list[str]]:
    return [
        [field[0] for field in fields]
        for fields, _ in _parse_objects(text)
        if fields[0][0].upper() not in {"BUILDINGSURFACE:DETAILED", "FENESTRATIONSURFACE:DETAILED"}
    ]


def test_repair_one_idf_joins_and_turns_without_modifying_non_walls(tmp_path, monkeypatch):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    src = _build_unfixed_idf(in_dir / "bldg_a.idf", monkeypatch)
    orig_bytes = src.read_bytes()

    stems_file = tmp_path / "stems.txt"
    stems_file.write_text("bldg_a\n", encoding="utf-8")

    summary = run_repair(in_dir, stems_file, out_dir, workers=1)
    assert summary["total"] == 1
    assert summary["processed"] == 1
    assert summary["errors"] == 0
    assert src.read_bytes() == orig_bytes

    repaired_path = out_dir / "bldg_a.idf"
    assert repaired_path.is_file()
    rows = list(csv.DictReader(open(out_dir / "repair_summary.csv", encoding="utf-8")))
    assert len(rows) == 1
    row = rows[0]
    assert list(row.keys()) == CSV_FIELDS
    assert int(row["walls_turned"]) > 0
    assert float(row["walls_turned_area_m2"]) > 0.0
    assert int(row["walls_joined"]) > 0
    assert float(row["walls_joined_area_m2"]) > 0.0
    assert int(row["walls_left"]) == 0
    assert float(row["walls_left_area_m2"]) == 0.0
    assert int(row["outdoor_inward_after"]) == 0
    assert row["errors"] == ""

    orig_text = src.read_text(encoding="utf-8")
    rep_text = repaired_path.read_text(encoding="utf-8")
    assert _non_wall_records(orig_text) == _non_wall_records(rep_text)

    IDF.setiddname(str(config.ENERGYPLUS_IDD_PATH))
    orig_idf = IDF(str(src))
    rep_idf = IDF(str(repaired_path))

    assert measure_outdoor_walls(orig_idf)["inward"] > 0
    assert measure_outdoor_walls(rep_idf)["inward"] == 0
    pairs = check_interzone_pairs(rep_idf)
    assert pairs["interzone_pairs"] > 0
    assert pairs["interzone_opposite"] == pairs["interzone_pairs"]
    assert pairs["interzone_bad"] == []

    orig_vols = {z.Name: float(z.Volume) for z in orig_idf.idfobjects["ZONE"]}
    rep_vols = {z.Name: float(z.Volume) for z in rep_idf.idfobjects["ZONE"]}
    assert orig_vols == rep_vols

    orig_floor = sum(
        _surface_area(s.coords)
        for s in orig_idf.idfobjects["BUILDINGSURFACE:DETAILED"]
        if str(s.Surface_Type).strip().lower() == "floor"
    )
    rep_floor = sum(
        _surface_area(s.coords)
        for s in rep_idf.idfobjects["BUILDINGSURFACE:DETAILED"]
        if str(s.Surface_Type).strip().lower() == "floor"
    )
    assert rep_floor == pytest.approx(orig_floor, abs=1e-6)

    orig_wins = {
        w.Name: _surface_area(w.coords)
        for w in orig_idf.idfobjects["FENESTRATIONSURFACE:DETAILED"]
    }
    rep_wins = {
        w.Name: _surface_area(w.coords)
        for w in rep_idf.idfobjects["FENESTRATIONSURFACE:DETAILED"]
    }
    assert set(rep_wins).issubset(set(orig_wins))
    assert len(orig_wins) - len(rep_wins) == int(row["windows_removed"])
    for name, area in rep_wins.items():
        assert area == pytest.approx(orig_wins[name], abs=1e-6)


def test_text_idf_matches_geomeppy_normalise_surface_orientation(tmp_path, monkeypatch):
    src = _build_unfixed_idf(tmp_path / "sample.idf", monkeypatch)
    text = src.read_text(encoding="utf-8")

    text_idf = _TextIDF(text)
    res_text = normalise_surface_orientation(text_idf)

    IDF.setiddname(str(config.ENERGYPLUS_IDD_PATH))
    geo_idf = IDF(str(src))
    res_geo = normalise_surface_orientation(geo_idf)

    assert res_text["WALL"] == res_geo["WALL"]
    assert res_text["FLOOR"] == res_geo["FLOOR"]
    assert res_text["CEILING"] == res_geo["CEILING"]
    assert res_text["ROOF"] == res_geo["ROOF"]
    assert res_text["windows_reversed"] == res_geo["windows_reversed"]
    assert res_text["interzone_pairs"] == res_geo["interzone_pairs"]
    assert res_text["interzone_opposite"] == res_geo["interzone_opposite"]

    rendered = _TextIDF(text_idf.render())
    geo_by_name = {s.Name: [tuple(float(c) for c in p) for p in s.coords] for s in geo_idf.idfobjects["BUILDINGSURFACE:DETAILED"]}
    for s in rendered.idfobjects["BUILDINGSURFACE:DETAILED"]:
        exp_pts = geo_by_name[s.Name]
        assert _newell(s.coords) == pytest.approx(_newell(exp_pts), abs=1e-6)
        assert sorted(tuple(round(c, 6) for c in p) for p in s.coords) == sorted(
            tuple(round(c, 6) for c in p) for p in exp_pts
        )


def test_refuses_to_overwrite_input(tmp_path, monkeypatch):
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    src = _build_unfixed_idf(in_dir / "bldg_a.idf", monkeypatch)
    stems_file = tmp_path / "stems.txt"
    stems_file.write_text("bldg_a\n", encoding="utf-8")

    with pytest.raises(ValueError, match="differ from input_dir"):
        run_repair(in_dir, stems_file, in_dir, workers=1)
    with pytest.raises(ValueError, match="overwrite input"):
        repair_one_idf(src, src)


def test_resume_and_error_reporting(tmp_path, monkeypatch):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    src_a = _build_unfixed_idf(in_dir / "bldg_a.idf", monkeypatch)
    src_b = in_dir / "bldg_b.idf"
    src_b.write_text(src_a.read_text(encoding="utf-8"), encoding="utf-8")

    stems_1 = tmp_path / "stems1.txt"
    stems_1.write_text("bldg_a\n", encoding="utf-8")
    first = run_repair(in_dir, stems_1, out_dir, workers=1)
    assert first["processed"] == 1
    assert first["resumed"] == 0

    sentinel_mtime = (out_dir / "bldg_a.idf").stat().st_mtime_ns
    stems_2 = tmp_path / "stems2.txt"
    stems_2.write_text("bldg_a\nbldg_b\nmissing_stem\n", encoding="utf-8")

    resumed = run_repair(in_dir, stems_2, out_dir, workers=1, resume=True)
    assert resumed["total"] == 3
    assert resumed["resumed"] == 1
    assert resumed["processed"] == 2
    assert resumed["errors"] == 1
    assert (out_dir / "bldg_a.idf").stat().st_mtime_ns == sentinel_mtime

    rows = {
        r["stem"]: r
        for r in csv.DictReader(open(out_dir / "repair_summary.csv", encoding="utf-8"))
    }
    assert rows["bldg_a"]["status"] == "resumed"
    assert rows["bldg_b"]["status"] == "ok"
    assert rows["missing_stem"]["status"] == "error"
    assert "FileNotFoundError" in rows["missing_stem"]["errors"]

    rerun = run_repair(in_dir, stems_1, out_dir, workers=1, resume=False)
    assert rerun["processed"] == 1
    assert rerun["resumed"] == 0


def test_cli_one_command(tmp_path, monkeypatch):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    _build_unfixed_idf(in_dir / "bldg_cli.idf", monkeypatch)
    stems = tmp_path / "stems.txt"
    stems.write_text("bldg_cli\n", encoding="utf-8")

    repo_root = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root)
    proc = subprocess.run(
        [
            sys.executable,
            str(repo_root / "scripts" / "gpusim" / "repair_us_idfs.py"),
            "--input-dir",
            str(in_dir),
            "--stems",
            str(stems),
            "--out-dir",
            str(out_dir),
            "--workers",
            "1",
        ],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "errors=0" in proc.stdout
    assert (out_dir / "bldg_cli.idf").is_file()
    assert (out_dir / "repair_summary.csv").is_file()


def test_failed_repair_removes_stale_output_and_writes_empty_output_path(tmp_path, monkeypatch):
    import scripts.gpusim.repair_us_idfs as repair_mod

    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    out_dir.mkdir()

    src_inward = _build_unfixed_idf(in_dir / "bldg_inward.idf", monkeypatch)
    src_exc = in_dir / "bldg_exc.idf"
    src_exc.write_text(src_inward.read_text(encoding="utf-8"), encoding="utf-8")

    stale_inward = out_dir / "bldg_inward.idf"
    stale_exc = out_dir / "bldg_exc.idf"
    stale_inward.write_text("stale inward", encoding="utf-8")
    stale_exc.write_text("stale exc", encoding="utf-8")

    monkeypatch.setattr(repair_mod, "_count_inward_outdoor_walls", lambda _: 2)
    real_repair_idf_file = repair_mod.repair_idf_file

    def _fail_on_exc(source_path: Path, target_path: Path):
        if Path(source_path).stem == "bldg_exc":
            raise RuntimeError("simulated repair failure")
        return real_repair_idf_file(source_path, target_path)

    monkeypatch.setattr(repair_mod, "repair_idf_file", _fail_on_exc)

    stems = tmp_path / "stems.txt"
    stems.write_text("bldg_inward\nbldg_exc\n", encoding="utf-8")

    summary = run_repair(in_dir, stems, out_dir, workers=1, resume=False)
    assert summary["total"] == 2
    assert summary["errors"] == 2
    assert not stale_inward.exists()
    assert not stale_exc.exists()
    assert list(out_dir.glob("*.idf")) == []

    rows = {
        r["stem"]: r
        for r in csv.DictReader(open(out_dir / "repair_summary.csv", encoding="utf-8"))
    }
    assert rows["bldg_inward"]["status"] == "error"
    assert rows["bldg_inward"]["output_path"] == ""
    assert "inward_after=2" in rows["bldg_inward"]["errors"]
    assert rows["bldg_exc"]["status"] == "error"
    assert rows["bldg_exc"]["output_path"] == ""
    assert "RuntimeError: simulated repair failure" in rows["bldg_exc"]["errors"]


ROOM = [(0, 0), (10, 0), (10, 2), (10, 10), (0, 10)]
TINY = [(10, 0), (11.6, 0), (10, 2)]
ROOM_SIDE = [(0, 0), (10, 0), (10, 1.5), (10, 10), (0, 10)]
TINY_LEFT = [(10, 0), (10.8, 0), (10, 1.5)]
TINY_RIGHT = [(10.8, 0), (12, 0), (10, 1.5)]


def _obj(*fields) -> str:
    return ",\n  ".join(str(f) for f in fields) + ";\n\n"


def _idf_text(zones, storeys=1, equipment=None, system=None, control=None) -> str:
    equipment = equipment or {}
    system = system or {}
    out = []
    edges = {}
    for level in range(storeys):
        for base, ring in zones.items():
            for a, b in zip(ring, ring[1:] + ring[:1]):
                edges[(level, a, b)] = f"{base}_{level} wall {a} {b}".replace(",", "")
    for level in range(storeys):
        z0, z1 = 3.0 * level, 3.0 * level + 3.0
        for base, ring in zones.items():
            zone = f"{base}_{level}"
            area = Polygon(ring).area
            out.append(_obj("Zone", zone, 0, 0, 0, 0, 1, 1, "autocalculate", 3.0 * area, "autocalculate"))
            for a, b in zip(ring, ring[1:] + ring[:1]):
                partner = edges.get((level, b, a))
                coords = [*a, z1, *a, z0, *b, z0, *b, z1]
                obc = ["surface", partner, "NoSun", "NoWind"] if partner else ["outdoors", "", "SunExposed", "WindExposed"]
                out.append(_obj("BuildingSurface:Detailed", edges[(level, a, b)], "wall", "C", zone, "", *obc, "", 4, *coords))
                if not partner and base == "tiny":
                    mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
                    out.append(_obj("FenestrationSurface:Detailed", edges[(level, a, b)] + " win", "Window", "G", edges[(level, a, b)], "", "", "", "", 3, *a, 1, *b, 1, *mid, 2))
            for kind, z, points, outside in (
                ("floor", z0, ring[::-1], "ground" if level == 0 else "surface"),
                ("roof" if level == storeys - 1 else "ceiling", z1, ring, "outdoors" if level == storeys - 1 else "surface"),
            ):
                other = level - 1 if kind == "floor" else level + 1
                partner = f"{base}_{other} {'ceiling' if kind == 'floor' else 'floor'}" if outside == "surface" else ""
                coords = [c for p in points for c in (*p, z)]
                out.append(_obj("BuildingSurface:Detailed", f"{zone} {kind}", kind, "C", zone, "", outside, partner, "NoSun", "NoWind", "", len(points), *coords))
            out.append(_obj("People", f"People_{zone}", zone, "S", "People/Area", "", 0.05, "", 0.3))
            out.append(_obj("Lights", f"Lights_{zone}", zone, "S", "Watts/Area", "", 10, ""))
            method = equipment.get(base)
            fields = ["EquipmentLevel", method, "", ""] if method else ["Watts/Area", "", 8, ""]
            out.append(_obj("ElectricEquipment", f"Equipment_{zone}", zone, "S", *fields))
            name = system.get(base, f"{zone}_Sys")
            out.append(_obj("HVACTemplate:Thermostat", f"{zone}_Thermostat", "H", "", "C"))
            out.append(_obj("HVACTemplate:Zone:Unitary", zone, name, f"{zone}_Thermostat", "autosize"))
    for name in dict.fromkeys(
        system.get(base, f"{base}_{level}_Sys") for level in range(storeys) for base in zones
    ):
        owner = control or name[: -len("_Sys")]
        out.append(_obj("HVACTemplate:System:Unitary", name, "", owner, "autosize"))
    return "".join(out)


def _records(text):
    return [[f[0] for f in fields] for fields, _ in _parse_objects(text)]


def _totals(text):
    records = _records(text)
    surfaces = {r[1]: r for r in records if r[0] == "BuildingSurface:Detailed"}

    def points(r, first):
        return [tuple(float(r[j + k]) for k in range(3)) for j in range(first, len(r), 3)]

    floor = {}
    totals = dict.fromkeys(("floor", "volume", "wall", "roof", "window", "people", "lights", "equipment"), 0.0)
    for r in surfaces.values():
        area = _surface_area(points(r, 12))
        if r[2] == "floor":
            floor[r[4]] = floor.get(r[4], 0.0) + area
            totals["floor"] += area
        elif r[2] == "roof":
            totals["roof"] += area
        elif r[6] == "outdoors":
            totals["wall"] += area
        if r[6] == "surface":
            assert surfaces[r[7]][7] == r[1]
    for r in records:
        if r[0] == "Zone":
            totals["volume"] += float(r[9])
        elif r[0] == "FenestrationSurface:Detailed":
            assert r[4] in surfaces
            totals["window"] += _surface_area(points(r, 10))
        elif r[0] in ("People", "Lights", "ElectricEquipment"):
            key = {"People": "people", "Lights": "lights", "ElectricEquipment": "equipment"}[r[0]]
            column = 6 if r[0] == "People" or r[4] == "Watts/Area" else 5
            totals[key] += float(r[column]) * (1.0 if r[4] == "EquipmentLevel" else floor[r[2]])
    return totals


def _assert_conserved(before, after, gone):
    assert _totals(after) == pytest.approx(_totals(before), rel=1e-6)
    named = {value for record in _records(after) for value in record[1:]}
    assert not named & set(gone)


def test_join_one_tiny_room():
    text = _idf_text({"room": ROOM, "tiny": TINY})
    joined, report = join_tiny_rooms(text)
    assert (report["rooms_joined"], report["rooms_left"]) == (1, 0)
    assert report["rooms_joined_area_m2"] == pytest.approx(1.6)
    _assert_conserved(text, joined, ["tiny_0", "tiny_0_Sys", "tiny_0_Thermostat"])
    assert _totals(joined)["window"] > 0


def test_join_tiny_room_on_several_storeys():
    text = _idf_text({"room": ROOM, "tiny": TINY}, storeys=3)
    joined, report = join_tiny_rooms(text)
    assert (report["rooms_joined"], report["rooms_left"]) == (3, 0)
    _assert_conserved(text, joined, ["tiny_0", "tiny_1", "tiny_2"])


def test_join_two_tiny_rooms_side_by_side_smallest_first():
    text = _idf_text({"room": ROOM_SIDE, "left": TINY_LEFT, "right": TINY_RIGHT})
    joined, report = join_tiny_rooms(text)
    assert (report["rooms_joined"], report["rooms_left"]) == (2, 0)
    assert report["rooms_joined_area_m2"] == pytest.approx(1.5)
    _assert_conserved(text, joined, ["left_0", "right_0"])


def test_tiny_room_without_shared_wall_is_left():
    text = _idf_text({"tiny": TINY})
    joined, report = join_tiny_rooms(text)
    assert joined == text
    assert (report["rooms_joined"], report["rooms_left"]) == (0, 1)
    assert "no shared wall" in report["warnings"][0]


def test_shared_system_control_zone_moves_to_neighbour():
    text = _idf_text({"room": ROOM, "tiny": TINY}, system={"room": "Big_Sys", "tiny": "Big_Sys"}, control="tiny_0")
    joined, report = join_tiny_rooms(text)
    assert report["rooms_joined"] == 1
    systems = [r for r in _records(joined) if r[0] == "HVACTemplate:System:Unitary"]
    assert [(r[1], r[3]) for r in systems] == [("Big_Sys", "room_0")]
    _assert_conserved(text, joined, ["tiny_0"])


def test_absolute_load_is_added_to_neighbour_or_room_is_left():
    text = _idf_text({"room": ROOM, "tiny": TINY}, equipment={"room": 500, "tiny": 40})
    joined, report = join_tiny_rooms(text)
    assert report["rooms_joined"] == 1
    levels = [float(r[5]) for r in _records(joined) if r[0] == "ElectricEquipment"]
    assert levels == [540.0]
    _assert_conserved(text, joined, ["tiny_0"])

    other = _idf_text({"room": ROOM, "tiny": TINY}, equipment={"tiny": 40})
    unchanged, report = join_tiny_rooms(other)
    assert unchanged == other
    assert report["rooms_left"] == 1


def test_join_option_off_by_default(tmp_path):
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    (in_dir / "a.idf").write_text(_idf_text({"room": ROOM, "tiny": TINY}), encoding="utf-8")
    stems = tmp_path / "stems.txt"
    stems.write_text("a\n", encoding="utf-8")

    run_repair(in_dir, stems, tmp_path / "off", workers=1)
    row = next(csv.DictReader(open(tmp_path / "off" / "repair_summary.csv", encoding="utf-8")))
    assert list(row) == CSV_FIELDS
    assert ["Zone", "tiny_0"] in [r[:2] for r in _records((tmp_path / "off" / "a.idf").read_text(encoding="utf-8"))]

    run_repair(in_dir, stems, tmp_path / "on", workers=1, join_tiny=True)
    row = next(csv.DictReader(open(tmp_path / "on" / "repair_summary.csv", encoding="utf-8")))
    assert list(row) == CSV_FIELDS + JOIN_CSV_FIELDS
    assert (row["rooms_joined"], row["rooms_left"]) == ("1", "0")
    assert ["Zone", "tiny_0"] not in [r[:2] for r in _records((tmp_path / "on" / "a.idf").read_text(encoding="utf-8"))]


ROOM_UNDER_TINY = [(0, -3), (12, -3), (12, 0), (10, 0), (10, 2), (10, 10), (0, 10)]


@pytest.mark.parametrize("room", [ROOM, ROOM_UNDER_TINY])
def test_join_keeps_every_surviving_surface(tmp_path, room):
    source = tmp_path / "a.idf"
    source.write_text(_idf_text({"room": room, "tiny": TINY}), encoding="utf-8")
    surfaces = {}
    for flag in (False, True):
        target = tmp_path / f"out_{flag}" / "a.idf"
        row = repair_one_idf(source, target, join_tiny=flag)
        assert row["errors"] == ""
        surfaces[flag] = {
            r[1]: [r[2], *r[6:]]
            for r in _records(target.read_text(encoding="utf-8"))
            if r[0] == "BuildingSurface:Detailed"
        }
    assert row["rooms_joined"] == 1
    assert surfaces[True] == {name: surfaces[False][name] for name in surfaces[True]}
