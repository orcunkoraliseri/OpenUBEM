from __future__ import annotations

import base64
import gzip
import html
import json
import re
import struct
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from openubem.viz import eu_mesh

ASSETS = Path(__file__).resolve().parent / "assets"
GLASS_INSET_CM = 10
FRAME_WIDTH_CM = 6
FRAME_LIFT_CM = 1

LEFT_OUT_REASONS = {
    "V1_divided_shape_rule_broken": "Left out: the split into flats gave shapes that break our layout rules.",
    "V2_divided_unbalanced": "Left out: the split into flats gave flats of very uneven size.",
    "U1_cut_lost_at_idf_write": "Left out: the split into flats was lost when the model was written.",
}
LEFT_OUT_OTHER = "Left out: this building could not be split into flats correctly."
EXCLUDED_REASONS = {
    "non_residential": "Not a home building, according to the building records.",
    "unknown": "The building records do not say what this building is used for.",
    "annex": "A side building, not a home building.",
}
EXCLUDED_OTHER = "Not a home building."
NO_RESULT = "A model exists, but there is no result for it."
NO_MODEL = "No building model could be made, so there is no result."
BLOCKED_REASONS = {
    "UNDIVIDED_NOT_SIMULATED": "It could not be split into flats, so it was not simulated.",
    "GEOMETRY_FAULT": "Its shape has a fault, so there is no result for it.",
}
NOT_CONFIRMED = "We could not show which building model gave the result of this building."
HEIGHT_NOTES = {
    "storeys x 3.0 m": "estimated from the number of floors",
    "assumed 9.0 m": "assumed, not measured",
}


TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{{NAME}} — 3D buildings</title>
<style>
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; overflow: hidden; }
body { font: 13px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; color: #1d2430; background: #cfdde9; }
#view { position: fixed; inset: 0; width: 100%; height: 100%; display: block; touch-action: none; }
.box { position: fixed; background: rgba(255,255,255,.95); border: 1px solid #c9d1db; border-radius: 10px; box-shadow: 0 4px 18px rgba(20,30,50,.16); }
#card { top: 12px; left: 12px; width: 300px; max-height: calc(100% - 24px); overflow: auto; padding: 12px 14px; }
#panel { top: 12px; right: 12px; bottom: 12px; width: 330px; display: flex; flex-direction: column; }
#panel[hidden], #tip[hidden], #loading[hidden], [hidden] { display: none !important; }
h1 { font-size: 17px; margin: 0 0 4px; }
h2 { font-size: 15px; margin: 0; padding-right: 34px; }
p { margin: 4px 0; }
.muted { color: #5b6676; font-size: 12px; }
.looks { display: flex; gap: 4px; margin: 10px 0 8px; }
.looks button { flex: 1; white-space: nowrap; }
button { font: inherit; color: inherit; background: #fff; border: 1px solid #b9c3cf; border-radius: 7px; padding: 6px 8px; cursor: pointer; }
button.on { background: #1f5f99; border-color: #1f5f99; color: #fff; }
input[type=range] { width: 100%; margin: 2px 0 8px; }
.row { display: flex; gap: 10px; align-items: center; justify-content: space-between; }
.row label { display: flex; gap: 5px; align-items: center; cursor: pointer; }
#legend { margin-top: 10px; }
.ramp { height: 10px; border-radius: 3px; margin: 4px 0 2px; }
.ends { display: flex; justify-content: space-between; font-size: 12px; }
.key { display: flex; gap: 6px; align-items: center; font-size: 12px; margin-top: 4px; }
.key i { width: 13px; height: 13px; border-radius: 3px; flex: none; }
details { margin-top: 10px; }
summary { cursor: pointer; font-weight: 600; }
#about ul { padding-left: 17px; margin: 6px 0; }
#about li { margin: 3px 0; }
pre { white-space: pre-wrap; font-size: 10.5px; color: #5b6676; }
#close { position: absolute; top: 8px; right: 8px; width: 30px; height: 30px; padding: 0; font-size: 17px; }
#head { padding: 12px 14px 8px; border-bottom: 1px solid #dde3ea; }
#panel.short { bottom: auto; }
#panel.short #head { border-bottom: 0; }
#list { overflow: auto; flex: 1; min-height: 0; padding: 0 14px 12px; }
.big { font-size: 20px; font-weight: 700; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 1px 10px; margin: 6px 0 0; font-size: 12px; }
dt { color: #5b6676; }
dd { margin: 0; }
#flat { margin-top: 8px; padding: 8px 10px; border-radius: 8px; background: #e2f5f5; border: 1px solid #00a3a3; }
h3 { font-size: 12px; margin: 10px 0 4px; color: #5b6676; position: sticky; top: 0; background: #fff; padding: 3px 0; }
.flat { display: flex; justify-content: space-between; width: 100%; margin-bottom: 3px; text-align: left; border-color: #dde3ea; }
.flat.on { background: #cdeeee; border-color: #00a3a3; color: inherit; }
#tip { position: fixed; pointer-events: none; background: #1d2430; color: #fff; padding: 5px 8px; border-radius: 6px; font-size: 12px; max-width: 260px; }
#loading { position: fixed; inset: 0; display: flex; align-items: center; justify-content: center; font-size: 16px; }
@media (max-width: 700px) {
  #card { top: 6px; left: 6px; right: 6px; width: auto; max-height: 62%; padding: 8px 10px; }
  h1 { font-size: 15px; }
  #summary { font-size: 11.5px; }
  .looks { margin: 6px 0 4px; }
  input[type=range] { margin: 0 0 4px; }
  #legend { margin-top: 4px; }
  #about { margin-top: 4px; }
  #panel { top: auto; left: 6px; right: 6px; bottom: 6px; width: auto; height: 46%; }
  #panel.short { bottom: 6px; height: auto; }
  body.picked #summary, body.picked #about, body.picked #legend .key { display: none; }
  .big { font-size: 17px; }
  #head { padding: 8px 12px 6px; }
  #head dl { grid-template-columns: auto 1fr auto 1fr; font-size: 11.5px; }
}
</style>
</head>
<body>
<canvas id="view"></canvas>
<div id="loading">Opening the 3D model…</div>
<div id="card" class="box" hidden>
  <h1>{{NAME}}</h1>
  <p id="summary"></p>
  <div class="looks">
    <button data-look="solid" class="on">Solid</button>
    <button data-look="see">See-through</button>
    <button data-look="heat">Heating use</button>
  </div>
  <div id="floorsLabel"></div>
  <input type="range" id="floors" min="1" step="1" aria-label="Floors shown">
  <div class="row">
    <button id="home">Whole district</button>
    <label><input type="checkbox" id="showBlocks" checked> Grey blocks</label>
  </div>
  <div id="legend"></div>
  <details id="about">
    <summary>About this page</summary>
    <ul>
      <li>Coloured buildings are drawn from the building models that were simulated.</li>
      <li>Grey blocks were not simulated. They show the ground outline and height from the building records.</li>
      <li>Windows are where the model puts them, usually one strip or slit per wall. The models have no doors.</li>
      <li>Roofs are flat because the models have flat roofs.</li>
      <li>Two sizes are drawing choices, not data. The glass sits {{GLASS_CM}} cm inside the wall. Frames are {{FRAME_CM}} cm wide, {{LIFT_CM}} cm in front of the glass.</li>
      <li>"Save for Pascal" saves one building: its floors, walls, flats and windows. It has no roof. The model has no wall thickness, so Pascal draws its own 10 cm. Window frames and sills, and the 30 m ground square in Pascal, are Pascal's own, not data. When Pascal opens the file, it may join floor pieces and add rooms of its own.</li>
      <li>Sun and shadows are for looks only. They do not show the sun used in the simulation.</li>
      <li>Heating use is in kWh per m² of floor a year. It is one figure for each whole building, from the simulation results of {{DATE}}. It is not split by flat.</li>
      <li>The heating colours stop at the lowest and highest 2 buildings in 100.</li>
      <li>Map data: {{LICENCE}}.</li>
      <li>Building data: {{DATASETS}}.</li>
      <li>3D drawing library: three.js, MIT licence.</li>
    </ul>
    <details><summary>three.js licence text</summary><pre>{{THREE_LICENCE}}</pre></details>
  </details>
</div>
<div id="panel" class="box" hidden>
  <button id="close" title="Close" aria-label="Close">×</button>
  <div id="head"></div>
  <div id="list"></div>
</div>
<div id="tip" hidden></div>
{{PAYLOADS}}
<script>
{{VIEWER}}
</script>
</body>
</html>
"""


@dataclass
class PageData:
    meta: dict
    buildings: list[dict]
    blocks: list[dict]


def _number(value, digits: int = 1):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits)


def _whole(value):
    number = _number(value, 0)
    return None if number is None or number <= 0 else int(number)


def _rings(geometry) -> list[list[list[float]]]:
    if geometry.geom_type == "MultiPolygon":
        geometry = max(geometry.geoms, key=lambda part: part.area)
    shape = geometry.simplify(0.05, preserve_topology=True)
    return [[[x, y] for x, y, *_ in list(ring.coords)[:-1]] for ring in [shape.exterior, *shape.interiors]]


def _left_out(city: eu_mesh.City) -> dict[str, str]:
    if not city.older:
        frame = pd.read_csv(city.tree_dir / "left_out.csv", dtype=str)
        frame = frame[frame["district"] == city.site]
        return {b: LEFT_OUT_REASONS.get(c, LEFT_OUT_OTHER) for b, c in zip(frame["building_id"], frame["cls"])}
    undivided = pd.read_csv(
        eu_mesh.EU11_ROOT / "division_residual_2026-09-29" / "undivided_excluded_2026-10-01.csv", dtype=str
    )
    out = dict.fromkeys(undivided.loc[undivided["district"] == city.site, "building_id"], LEFT_OUT_OTHER)
    frame = pd.read_csv(eu_mesh.FIXED_DIR / "exclude_all_232.csv", dtype=str)
    frame = frame[frame["district"] == city.site]
    for building_id, found in zip(frame["building_id"], frame["floor_plan_class"]):
        out[building_id] = LEFT_OUT_REASONS.get(found, LEFT_OUT_OTHER)
    return out


def _no_result_reasons(city: eu_mesh.City) -> dict[str, str]:
    prepared = pd.read_csv(city.tree_dir / "prepared_buildings.csv", dtype=str)
    out = dict.fromkeys(prepared["building_id"], NO_RESULT)
    if city.older:
        frame = pd.read_csv(city.run_manifest.parent / "excluded_buildings.csv", dtype=str)
        for building_id, blocker in zip(frame["building_id"], frame["blocker"]):
            for start, reason in BLOCKED_REASONS.items():
                if str(blocker).startswith(start):
                    out[building_id] = reason
    return out


def _results_date(path: Path) -> str:
    found = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
    if not found:
        return "an unknown date"
    day = date.fromisoformat(found.group(1))
    return f"{day.day} {day:%B %Y}"


def collect_page(city: eu_mesh.City, progress=lambda text: None) -> PageData:
    records = eu_mesh.city_records(city)
    listed = records["listed"]
    shapes = records["shapes"]
    progress("finding the model of each home")
    homes = eu_mesh.home_models(city).set_index("building_id")
    missing = sorted(set(homes.index) - set(listed["building_id"]))
    if missing:
        raise ValueError(f"{len(missing)} homes with a result are not in the building list: {missing[:5]}")
    left_out = _left_out(city)
    reasons = _no_result_reasons(city)

    confirmed = homes[homes["proof"].notna()]
    wanted = [b for b in listed["building_id"] if b in confirmed.index]
    progress(f"meshing {len(wanted)} models")
    meshes = dict(zip(wanted, eu_mesh.build([confirmed.at[b, "path"] for b in wanted])))
    failed = {b: m["error"] for b, m in meshes.items() if m["error"] is not None}
    if failed:
        raise ValueError(f"{len(failed)} models could not be drawn: {failed}")

    heights = HEIGHT_NOTES | {"measured (source)": city.heights_from}
    buildings, blocks = [], []
    for row in listed.itertuples():
        building_id = row.building_id
        record = {
            "id": building_id,
            "height": _number(row.height_m),
            "height_note": heights[row.height_source],
            "floors": _whole(row.storey_count) or _whole(row.levels),
            "footprint": _number(row.footprint_area_m2, 0),
            "year": _whole(row.year_built),
        }
        if building_id in meshes:
            home = confirmed.loc[building_id]
            mesh = meshes[building_id]
            x, y, z = mesh["origin"]
            record["mesh"] = mesh | {"origin": (x + home["shift"][0], y + home["shift"][1], z)}
            record["heat"] = _number(home["heat"])
            record["area"] = _number(home["area"], 0)
            buildings.append(record)
            continue
        record["rings"] = _rings(shapes[building_id])
        if building_id in homes.index:
            record["kind"] = "not_confirmed"
            record["why"] = NOT_CONFIRMED
        elif row.use == "excluded":
            record["kind"] = "not_home"
            record["why"] = EXCLUDED_REASONS.get(records["excluded_why"].get(building_id), EXCLUDED_OTHER)
        elif building_id in left_out:
            record["kind"] = "left_out"
            record["why"] = left_out[building_id]
        else:
            record["kind"] = "no_result"
            record["why"] = reasons.get(building_id, NO_MODEL)
        blocks.append(record)

    meta = {
        "site": city.site,
        "name": city.name,
        "licence": city.licence,
        "datasets": city.datasets,
        "results_date": _results_date(city.results if eu_mesh.updated_heating(city).empty else eu_mesh.HEATING_UPDATE),
        "listed": len(listed),
    }
    return PageData(meta, buildings, blocks)


def _shuffled_delta(raw: bytes) -> bytes:
    values = np.frombuffer(raw, dtype="<i2").reshape(-1, 3)
    steps = np.diff(values, axis=0, prepend=np.zeros((1, 3), dtype="<i2")).astype("<i2")
    pairs = np.frombuffer(steps.tobytes(), dtype=np.uint8)
    return pairs[0::2].tobytes() + pairs[1::2].tobytes()


def _center(data: PageData) -> tuple[float, float]:
    points = [point for block in data.blocks for point in block["rings"][0]]
    points += [b["mesh"]["origin"][:2] for b in data.buildings]
    low = np.min(np.array(points, dtype=float), axis=0)
    high = np.max(np.array(points, dtype=float), axis=0)
    return float(round((low[0] + high[0]) / 2)), float(round((low[1] + high[1]) / 2))


def pack_data(data: PageData) -> bytes:
    center = _center(data)
    header = {"meta": data.meta | {"glass_cm": GLASS_INSET_CM}, "buildings": [], "blocks": []}
    totals = dict.fromkeys(eu_mesh.GROUPS, 0)
    for record in data.buildings:
        mesh = record["mesh"]
        glass_window = np.frombuffer(mesh["groups"]["glass"]["item"], dtype="<u2")
        zones = []
        for zone in mesh["zones"]:
            start, count = zone["ranges"]["glass"]
            zones.append(
                [
                    -1 if zone["storey"] is None else zone["storey"],
                    -1 if zone["flat"] is None else zone["flat"],
                    round(zone["floor_area"], 1),
                    int(np.unique(glass_window[start : start + count]).size),
                    [zone["ranges"][name][1] for name in eu_mesh.GROUPS],
                ]
            )
        counts = [len(mesh["groups"][name]["kind"]) for name in eu_mesh.GROUPS]
        for name, count in zip(eu_mesh.GROUPS, counts):
            totals[name] += count
        entry = {key: value for key, value in record.items() if key != "mesh"}
        entry["origin"] = [
            round(mesh["origin"][0] - center[0], 3),
            round(mesh["origin"][1] - center[1], 3),
            round(mesh["origin"][2], 3),
        ]
        entry["step"] = mesh["step_mm"]
        entry["tris"] = counts
        entry["zones"] = zones
        header["buildings"].append(entry)
    for record in data.blocks:
        entry = dict(record)
        entry["rings"] = [
            [[round(x - center[0], 2), round(y - center[1], 2)] for x, y in ring] for ring in record["rings"]
        ]
        header["blocks"].append(entry)
    header["totals"] = [totals[name] for name in eu_mesh.GROUPS]

    text = json.dumps(header, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    text += b" " * (-(4 + len(text)) % 4)
    parts = [struct.pack("<I", len(text)), text]
    for name in eu_mesh.GROUPS:
        parts.append(_shuffled_delta(b"".join(b["mesh"]["groups"][name]["positions"] for b in data.buildings)))
    parts.append(b"".join(b["mesh"]["groups"]["glass"]["item"] for b in data.buildings))
    parts.append(b"".join(b["mesh"]["groups"]["inner_walls"]["other"] for b in data.buildings))
    for name in ("outer_walls", "inner_walls"):
        parts.append(b"".join(b["mesh"]["groups"][name]["item"] for b in data.buildings))
    return b"".join(parts)


def _embed(element_id: str, raw: bytes) -> str:
    packed = base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode("ascii")
    return f'<script type="application/octet-stream" id="{element_id}">{packed}</script>'


def render_page(data: PageData) -> str:
    viewer = (ASSETS / "eu_mesh_viewer.js").read_text(encoding="utf-8")
    fields = {
        "NAME": html.escape(data.meta["name"]),
        "GLASS_CM": str(GLASS_INSET_CM),
        "FRAME_CM": str(FRAME_WIDTH_CM),
        "LIFT_CM": str(FRAME_LIFT_CM),
        "DATE": html.escape(data.meta["results_date"]),
        "LICENCE": html.escape(data.meta["licence"]),
        "DATASETS": html.escape(data.meta["datasets"]),
        "THREE_LICENCE": html.escape((ASSETS / "three.LICENSE").read_text(encoding="utf-8")),
        "PAYLOADS": "\n".join(
            [
                _embed("three-core", (ASSETS / "three.core.js").read_bytes()),
                _embed("three-module", (ASSETS / "three.module.js").read_bytes()),
                _embed("mesh", pack_data(data)),
            ]
        ),
        "VIEWER": viewer,
    }
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: fields[match.group(1)], TEMPLATE)


def build_page(city: eu_mesh.City, progress=lambda text: None, out_dir: Path = eu_mesh.OUT_DIR) -> dict:
    started = time.perf_counter()
    data = collect_page(city, progress)
    progress("writing the page")
    text = render_page(data)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"eu_{city.site}_mesh.html"
    path.write_text(text, encoding="utf-8")
    kinds = pd.Series([b["kind"] for b in data.blocks], dtype=str).value_counts().to_dict()
    return {
        "path": path,
        "bytes": path.stat().st_size,
        "listed": data.meta["listed"],
        "simulated": len(data.buildings),
        "blocks": kinds,
        "seconds": round(time.perf_counter() - started, 2),
    }


def page_counts(path: Path) -> dict:
    packed = re.search(r'id="mesh">([^<]+)<', path.read_text(encoding="utf-8")).group(1)
    raw = gzip.decompress(base64.b64decode(packed))
    header = json.loads(raw[4 : 4 + struct.unpack("<I", raw[:4])[0]])
    return {
        "name": header["meta"]["name"],
        "buildings": len(header["buildings"]),
        "flats": sum(zone[1] >= 0 for building in header["buildings"] for zone in building["zones"]),
        "blocks": len(header["blocks"]),
    }


INDEX = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>European neighbourhoods — 3D buildings</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; font: 13px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; color: #1d2430; background: #cfdde9; }
main { max-width: 960px; margin: 0 auto; padding: 24px 16px 32px; }
.box { display: block; background: rgba(255,255,255,.95); border: 1px solid #c9d1db; border-radius: 10px; box-shadow: 0 4px 18px rgba(20,30,50,.16); padding: 12px 14px; }
h1 { font-size: 20px; margin: 0 0 4px; }
h2 { font-size: 15px; margin: 0 0 8px; }
p { margin: 4px 0; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; margin-top: 12px; }
a.box { color: inherit; text-decoration: none; }
a.box:hover, a.box:focus { border-color: #1f5f99; }
.big { font-size: 20px; font-weight: 700; }
.muted { color: #5b6676; font-size: 12px; }
.open { margin-top: 8px; color: #1f5f99; font-weight: 600; }
.local { margin-top: 6px; color: #8a5300; font-size: 12px; }
</style>
</head>
<body>
<main>
<div class="box">
  <h1>European neighbourhoods in 3D</h1>
  <p>{{TOTAL}}</p>
  <p class="muted">Each page is one file. It opens without an internet connection. Heating use is shown in kWh per m² a year.</p>
</div>
<div class="cards">
{{CARDS}}
</div>
</main>
</body>
</html>
"""

LOCAL_ONLY = {"ZA-CPT-WOODSTOCK": "On this computer only. This page is not shared or published."}


def build_index(out_dir: Path = eu_mesh.OUT_DIR) -> dict:
    found = []
    for site, city in eu_mesh.CITIES.items():
        path = out_dir / f"eu_{site}_mesh.html"
        if path.is_file():
            found.append((site, path.name, page_counts(path)))
    found.sort(key=lambda item: item[2]["name"])
    cards = []
    for site, file_name, counts in found:
        local = f'<p class="local">{LOCAL_ONLY[site]}</p>' if site in LOCAL_ONLY else ""
        cards.append(
            f'<a class="box" href="{file_name}">\n'
            f'  <h2>{html.escape(counts["name"])}</h2>\n'
            f'  <p><span class="big">{counts["buildings"]:,}</span> buildings with results</p>\n'
            f'  <p><span class="big">{counts["flats"]:,}</span> flats</p>\n'
            f'  <p class="muted">{counts["blocks"]:,} other buildings shown as grey blocks</p>\n'
            f'  {local}<p class="open">Open the 3D view →</p>\n</a>'
        )
    total = (
        f"{len(found)} neighbourhoods, {sum(c['buildings'] for _, _, c in found):,} buildings with results, "
        f"{sum(c['flats'] for _, _, c in found):,} flats."
    )
    path = out_dir / "index.html"
    path.write_text(INDEX.replace("{{TOTAL}}", total).replace("{{CARDS}}", "\n".join(cards)), encoding="utf-8")
    return {"path": path, "cities": {site: counts for site, _, counts in found}}
