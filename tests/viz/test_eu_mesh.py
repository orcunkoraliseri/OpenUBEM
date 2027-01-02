from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

pytest.importorskip("_openubem_rust")

from openubem.viz import eu_mesh, eu_mesh_page

VIEWER = eu_mesh_page.ASSETS / "eu_mesh_viewer.js"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

DECODE = """
const fs = require('fs');
const zlib = require('zlib');
const { decodeMesh, countMesh } = require(process.argv[1]);
const page = fs.readFileSync(process.argv[2], 'utf8');
const packed = page.match(/id="mesh">([^<]+)</)[1];
const data = decodeMesh(new Uint8Array(zlib.gunzipSync(Buffer.from(packed, 'base64'))));
console.log(JSON.stringify({ counts: countMesh(data), blocks: data.header.blocks.length,
  used: data.used, first: Array.from(data.groups[0].subarray(0, 9)) }));
"""


PASCAL = """
const fs = require('fs');
const vm = require('vm');
const zlib = require('zlib');
const html = fs.readFileSync(process.argv[1], 'utf8');
const box = { module: { exports: {} }, TextDecoder };
vm.createContext(box);
vm.runInContext(html.match(/<script>\\n([\\s\\S]*?)\\n<\\/script>/)[1], box);
const { decodeMesh, pascalScene } = box.module.exports;
const packed = html.match(/id="mesh">([^<]+)</)[1];
const data = decodeMesh(new Uint8Array(zlib.gunzipSync(Buffer.from(packed, 'base64'))));
console.log(JSON.stringify(data.header.buildings.map((building, i) => pascalScene(data, i))));
"""


def _surface(name, kind, zone, boundary, partner, points):
    values = ",".join(str(v) for p in points for v in p)
    return (
        f"BuildingSurface:Detailed,{name},{kind},C,{zone},,{boundary},{partner},"
        f"NoSun,NoWind,autocalculate,autocalculate,{values};\n"
    )


def _window(name, host, points):
    values = ",".join(str(v) for p in points for v in p)
    return f"FenestrationSurface:Detailed,{name},Window,G,{host},,autocalculate,,1,autocalculate,{values};\n"


def _box(zone, x0, x1, boundaries):
    z0, z1, y = 0.0, 3.0, 6.0
    faces = {
        "south": ("Wall", [(x0, 0, z1), (x0, 0, z0), (x1, 0, z0), (x1, 0, z1)]),
        "east": ("Wall", [(x1, 0, z1), (x1, 0, z0), (x1, y, z0), (x1, y, z1)]),
        "north": ("Wall", [(x1, y, z1), (x1, y, z0), (x0, y, z0), (x0, y, z1)]),
        "west": ("Wall", [(x0, y, z1), (x0, y, z0), (x0, 0, z0), (x0, 0, z1)]),
        "floor": ("Floor", [(x0, 0, z0), (x0, y, z0), (x1, y, z0), (x1, 0, z0)]),
        "roof": ("Roof", [(x0, 0, z1), (x1, 0, z1), (x1, y, z1), (x0, y, z1)]),
    }
    text = f"Zone,{zone},0,0,0,0,1,1;\n"
    for side, (kind, points) in faces.items():
        boundary, partner = boundaries.get(side, ("Outdoors", ""))
        text += _surface(f"{zone} {side}", kind, zone, boundary, partner, points)
    return text


def _window_on_south(name, host, x0, x1):
    return _window(name, host, [(x0, 0, 2.0), (x0, 0, 1.0), (x1, 0, 1.0), (x1, 0, 2.0)])


def _one_flat() -> str:
    zone = "b_F0_dwelling_0"
    text = _box(zone, 0.0, 5.0, {"floor": ("Ground", "")})
    return text + _window_on_south("w0", f"{zone} south", 1.0, 2.5)


def _two_flats() -> str:
    left, right = "c_F0_dwelling_0", "c_F0_dwelling_1"
    text = _box(left, 0.0, 4.0, {"floor": ("Ground", ""), "east": ("Surface", f"{right} west"), "west": ("Adiabatic", "")})
    text += _box(right, 4.0, 9.0, {"floor": ("Ground", ""), "west": ("Surface", f"{left} east")})
    text += _window_on_south("w0", f"{left} south", 0.5, 1.5)
    text += _window_on_south("w1", f"{right} south", 5.0, 6.0)
    text += _window_on_south("w2", f"{right} south", 7.0, 8.2)
    return text


def _run(tmp_path, text):
    path = tmp_path / "model.idf"
    path.write_text(text, encoding="utf-8")
    building = eu_mesh.build([str(path)])[0]
    assert building["error"] is None
    model = eu_mesh.model_quantities(str(path))
    mesh = eu_mesh.mesh_quantities(building)
    return building, model, mesh, eu_mesh.compare(model, mesh)


def _assert_all_pass(row):
    for name in eu_mesh.AREA_CHECKS + eu_mesh.COUNT_CHECKS + eu_mesh.EXTRA_AREA_CHECKS:
        assert eu_mesh.passes(name, row[name]["error"]), (name, row[name])


def test_one_flat_matches_the_model(tmp_path):
    building, model, mesh, row = _run(tmp_path, _one_flat())
    _assert_all_pass(row)
    assert mesh["outer_wall_net_m2"] == pytest.approx(22 * 3 - 1.5)
    assert mesh["glass_m2"] == pytest.approx(1.5)
    assert mesh["roof_m2"] == pytest.approx(30.0)
    assert (mesh["flats"], mesh["windows"]) == (1, 1)
    assert len(building["groups"]["inner_walls"]["kind"]) == 0


def test_two_flats_share_one_inner_wall(tmp_path):
    building, model, mesh, row = _run(tmp_path, _two_flats())
    _assert_all_pass(row)
    inner = eu_mesh.decode_positions(building["groups"]["inner_walls"], building["step_mm"])
    assert eu_mesh.triangle_areas(inner).sum() == pytest.approx(18.0)
    assert mesh["party_wall_m2"] == pytest.approx(18.0)
    assert mesh["zone_floor_m2"] == pytest.approx({"C_F0_DWELLING_0": 24.0, "C_F0_DWELLING_1": 30.0})
    assert (mesh["flats"], mesh["windows"]) == (2, 3)
    assert [z["flat"] for z in building["zones"]] == [0, 1]


def test_broken_model_is_returned_with_its_reason(tmp_path):
    path = tmp_path / "broken.idf"
    path.write_text(_one_flat().replace("b_F0_dwelling_0,,Outdoors", "nowhere,,Outdoors", 1), encoding="utf-8")
    missing = tmp_path / "missing.idf"
    first, second = eu_mesh.build([str(path), str(missing)])
    assert "missing zone" in first["error"]
    assert "cannot read" in second["error"]
    assert first["zones"] == [] and first["groups"] == {}


def test_missing_roof_would_be_reported(tmp_path):
    _, model, mesh, _ = _run(tmp_path, _one_flat())
    mesh["roof_m2"] = 0.0
    mesh["windows"] = 0
    row = eu_mesh.compare(model, mesh)
    assert not eu_mesh.passes("roof_m2", row["roof_m2"]["error"])
    assert not eu_mesh.passes("windows", row["windows"]["error"])
    assert np.isclose(row["glass_m2"]["error"], 0.0)


def _synthetic_page(tmp_path):
    records = []
    for building_id, text in (("one", _one_flat()), ("two", _two_flats())):
        path = tmp_path / f"{building_id}.idf"
        path.write_text(text, encoding="utf-8")
        records.append(
            {"id": building_id, "height": 3.0, "height_note": "measured by the city", "floors": 1,
             "footprint": 30.0, "year": None, "heat": 80.0, "area": 30.0, "mesh": eu_mesh.build([str(path)])[0]}
        )
    block = {"id": "grey", "height": 6.0, "height_note": "assumed, not measured", "floors": None,
             "footprint": 16.0, "year": None, "kind": "not_home", "why": "Not a home building.",
             "rings": [[[20.0, 0.0], [24.0, 0.0], [24.0, 4.0], [20.0, 4.0]]]}
    meta = {"site": "XX-TST-TOWN", "name": "Test town", "licence": "CC BY 4.0", "datasets": "test",
            "crs": "EPSG:32633", "results_date": "1 January 2026", "listed": 3}
    data = eu_mesh_page.PageData(meta, records, [block])
    page = tmp_path / "page.html"
    page.write_text(eu_mesh_page.render_page(data), encoding="utf-8")
    return data, page


def test_page_loads_nothing_from_outside(tmp_path):
    _, page = _synthetic_page(tmp_path)
    text = page.read_text(encoding="utf-8")
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", text)
    assert not re.search(r"""url\(\s*["']?https?:""", text)
    assert not re.search(r"<link\b|@import", text)
    assert "{{" not in text.replace(VIEWER.read_text(encoding="utf-8"), "")
    core = re.search(r'id="three-core">([^<]+)<', text).group(1)
    assert gzip.decompress(base64.b64decode(core)) == (eu_mesh_page.ASSETS / "three.core.js").read_bytes()


@needs_node
def test_viewer_script_parses():
    subprocess.run(["node", "--check", str(VIEWER)], check=True)


@needs_node
def test_packed_data_decodes_in_node_with_the_same_counts(tmp_path):
    data, page = _synthetic_page(tmp_path)
    run = subprocess.run(
        ["node", "-e", DECODE, str(VIEWER), str(page)], check=True, capture_output=True, text=True
    )
    found = json.loads(run.stdout)
    for record, counts in zip(data.buildings, found["counts"]):
        expected = eu_mesh.mesh_quantities(record["mesh"])
        assert counts["id"] == record["id"]
        assert (counts["flats"], counts["windows"]) == (expected["flats"], expected["windows"])
        assert counts["zoneWindows"] == expected["windows"]
        assert counts["triangles"] == sum(len(g["kind"]) for g in record["mesh"]["groups"].values())
    assert found["blocks"] == 1
    assert found["used"] == len(eu_mesh_page.pack_data(data))
    first = np.frombuffer(data.buildings[0]["mesh"]["groups"]["outer_walls"]["positions"], dtype="<i2")
    assert found["first"] == first[:9].tolist()


def test_drawing_sizes_match_the_mesh_builder():
    source = (eu_mesh.REPO_ROOT / "crates" / "openubem-mesh" / "src" / "openings.rs").read_text(encoding="utf-8")
    for name, centimetres in (
        ("GLASS_INSET_M", eu_mesh_page.GLASS_INSET_CM),
        ("FRAME_WIDTH_M", eu_mesh_page.FRAME_WIDTH_CM),
        ("FRAME_LIFT_M", eu_mesh_page.FRAME_LIFT_CM),
    ):
        value = float(re.search(rf"const {name}: f64 = ([0-9.]+);", source).group(1))
        assert round(value * 100) == centimetres


def test_run_output_must_match_the_model_it_is_credited_to(tmp_path):
    path = tmp_path / "two.idf"
    path.write_text(_two_flats(), encoding="utf-8")
    model = eu_mesh.model_quantities(str(path))
    zones = {
        name: (floor, model["zone_glass_m2"].get(name, 0.0), model["zone_windows"].get(name, 0))
        for name, floor in model["zone_floor_m2"].items()
    }
    assert eu_mesh.run_matches_model(zones, model)
    first = next(iter(zones))
    assert not eu_mesh.run_matches_model(zones | {first: (zones[first][0] + 0.5, *zones[first][1:])}, model)
    assert not eu_mesh.run_matches_model({first: zones[first]}, model)


def test_same_file_ignores_line_endings(tmp_path):
    path = tmp_path / "a.idf"
    path.write_bytes(b"Zone,\n  a;\n")
    assert eu_mesh.same_file(path, hashlib.sha256(b"Zone,\r\n  a;\r\n").hexdigest(), "sha256")
    assert not eu_mesh.same_file(path, hashlib.sha256(b"Zone,\n  b;\n").hexdigest(), "sha256")


def test_index_counts_come_from_the_pages(tmp_path):
    _, page = _synthetic_page(tmp_path)
    page.rename(tmp_path / "eu_FI-HEL-KALLIO_mesh.html")
    index = eu_mesh_page.build_index(tmp_path)
    assert index["cities"] == {
        "FI-HEL-KALLIO": {"name": "Test town", "buildings": 2, "flats": 3, "blocks": 1}
    }
    text = index["path"].read_text(encoding="utf-8")
    assert 'href="eu_FI-HEL-KALLIO_mesh.html"' in text
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", text)


def _pascal(page):
    run = subprocess.run(["node", "-e", PASCAL, str(page)], check=True, capture_output=True, text=True)
    return json.loads(run.stdout)


def _of_type(scene, kind):
    return [node for node in scene["nodes"].values() if node["type"] == kind]


@needs_node
def test_pascal_file_holds_the_walls_windows_and_flats(tmp_path):
    _, page = _synthetic_page(tmp_path)
    one, two = _pascal(page)
    for found, walls, windows, flats in ((one, 4, 1, 1), (two, 7, 3, 2)):
        scene = found["scene"]
        assert [len(_of_type(scene, kind)) for kind in ("site", "building", "level")] == [1, 1, 1]
        assert len(_of_type(scene, "wall")) == walls
        assert len(_of_type(scene, "window")) == windows
        assert len(_of_type(scene, "zone")) == len(_of_type(scene, "slab")) == flats
        assert found["report"]["unwritten"] == found["report"]["lost"] == []
        assert scene["rootNodeIds"] == [_of_type(scene, "site")[0]["id"]]
        assert all("thickness" not in wall for wall in _of_type(scene, "wall"))
        for node in scene["nodes"].values():
            if node["parentId"]:
                assert node["id"] in scene["nodes"][node["parentId"]]["children"]
    window = _of_type(one["scene"], "window")[0]
    assert window["position"] == pytest.approx([1.75, 1.5, 0.0])
    assert (window["width"], window["height"]) == pytest.approx((1.5, 1.0))
    wall = one["scene"]["nodes"][window["wallId"]]
    assert window["parentId"] == wall["id"]
    assert (wall["start"], wall["end"], wall["height"]) == ([-2.5, 3.0], [2.5, 3.0], 3.0)
    assert _of_type(one["scene"], "level")[0]["height"] == 3.0
    assert [zone["metadata"]["flat"] for zone in _of_type(two["scene"], "zone")] == [1, 2]


@needs_node
def test_pascal_window_goes_on_the_wall_that_has_the_hole(tmp_path):
    zone = "d_F0_dwelling_0"
    text = f"Zone,{zone},0,0,0,0,1,1;\n"
    text += _surface("floor", "Floor", zone, "Ground", "", [(0, 0, 0), (0, 6, 0), (6, 6, 0), (6, 0, 0)])
    text += _surface("short", "Wall", zone, "Outdoors", "", [(0, 0, 3), (0, 0, 0), (2, 0, 0), (2, 0, 3)])
    text += _surface("long", "Wall", zone, "Outdoors", "", [(0, 0.001, 3), (0, 0.001, 0), (6, 0.001, 0), (6, 0.001, 3)])
    text += _surface("sliver", "Wall", zone, "Outdoors", "", [(6, 0, 3), (6, 0, 0), (6, 0.01, 3)])
    text += _window_on_south("w0", "short", 0.5, 1.5)
    path = tmp_path / "overlap.idf"
    path.write_text(text, encoding="utf-8")
    record = {"id": "overlap", "height": 3.0, "height_note": "assumed, not measured", "floors": 1,
              "footprint": 36.0, "year": None, "heat": 80.0, "area": 36.0, "mesh": eu_mesh.build([str(path)])[0]}
    meta = {"site": "XX-TST-TOWN", "name": "Test town", "licence": "CC BY 4.0", "datasets": "test",
            "results_date": "1 January 2026", "listed": 1}
    page = tmp_path / "page.html"
    page.write_text(eu_mesh_page.render_page(eu_mesh_page.PageData(meta, [record], [])), encoding="utf-8")
    scene, report = _pascal(page)[0].values()
    walls = {round(abs(w["end"][0] - w["start"][0])): w for w in _of_type(scene, "wall")}
    assert sorted(walls) == [2, 6]
    assert len(walls[2]["children"]) == 1 and walls[6]["children"] == []
    assert [item["why"] for item in report["unwritten"]] == ["not a rectangle"]
    assert report["lost"] == []


def _city_with_results(tmp_path, monkeypatch, updated_rows):
    monkeypatch.setattr(eu_mesh, "EU11_ROOT", tmp_path)
    monkeypatch.setattr(eu_mesh, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(eu_mesh, "HEATING_UPDATE", tmp_path / "spread_2026-12-30.csv")
    monkeypatch.setattr(eu_mesh, "_tree_home", lambda *args: {"proof": None})
    city = eu_mesh.City("XX-TEST", "Test", "2026-10-10", "licence", "datasets")
    city.tree_dir.mkdir()
    city.run_manifest.write_text("building_id,idf_sha256\n1,a\n2,b\n")
    (city.tree_dir / "prepared_buildings.csv").write_text("building_id,stem\n1,a\n2,b\n")
    city.results.write_text(
        "district,building_id,has_result,eui_heating_kwh_m2,floor_area_m2\n"
        "XX-TEST,1,True,11.0,100\nXX-TEST,2,True,12.0,100\n"
    )
    eu_mesh.HEATING_UPDATE.write_text("site,building_id,eui_kwh_m2\n" + updated_rows)
    return city


def _page_date(city, monkeypatch):
    listed = pd.DataFrame(
        [{"building_id": b, "height_m": 9.0, "height_source": "measured (source)", "storey_count": 3, "levels": 3,
          "footprint_area_m2": 50.0, "year_built": 1990, "use": "residential"} for b in ("1", "2")]
    )
    records = {"listed": listed, "shapes": {b: box(0, 0, 1, 1) for b in ("1", "2")}, "excluded_why": {}}
    monkeypatch.setattr(eu_mesh, "city_records", lambda city: records)
    monkeypatch.setattr(eu_mesh, "build", lambda paths: [])
    monkeypatch.setattr(eu_mesh_page, "_left_out", lambda city: {})
    monkeypatch.setattr(eu_mesh_page, "_no_result_reasons", lambda city: {})
    return eu_mesh_page.collect_page(city).meta["results_date"]


def test_uncovered_city_keeps_its_own_heating_and_date(tmp_path, monkeypatch):
    city = _city_with_results(tmp_path, monkeypatch, "YY-OTHER,1,99.0\n")
    assert list(eu_mesh.home_models(city)["heat"]) == [11.0, 12.0]
    assert _page_date(city, monkeypatch) == "10 October 2026"


def test_covered_city_takes_the_updated_heating_and_date(tmp_path, monkeypatch):
    city = _city_with_results(tmp_path, monkeypatch, "XX-TEST,1,21.0\nXX-TEST,2,22.0\n")
    assert list(eu_mesh.home_models(city)["heat"]) == [21.0, 22.0]
    assert _page_date(city, monkeypatch) == "30 December 2026"


def test_partly_covered_city_is_refused(tmp_path, monkeypatch):
    city = _city_with_results(tmp_path, monkeypatch, "XX-TEST,1,21.0\n")
    with pytest.raises(ValueError, match="XX-TEST: 1 homes have no updated heating, first 2"):
        eu_mesh.home_models(city)
