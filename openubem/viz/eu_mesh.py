from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

from openubem import _rust

REPO_ROOT = Path(__file__).resolve().parents[2]
EU11_ROOT = REPO_ROOT / "openubem" / "outputs" / "eu_evidence" / "EU-11"
OUT_DIR = REPO_ROOT / "openubem" / "outputs" / "3D" / "eu_mesh"

GROUPS = ("outer_walls", "inner_walls", "floors", "roofs", "glass", "frames")
OUTDOORS, ADIABATIC = 0, 2
AREA_LIMIT = 0.005
AREA_CHECKS = ("outer_wall_net_m2", "glass_m2", "roof_m2", "zone_floor_m2")
COUNT_CHECKS = ("flats", "windows")
EXTRA_AREA_CHECKS = ("party_wall_m2",)
BUILDING_AREAS = ("outer_wall_net_m2", "glass_m2", "roof_m2", "party_wall_m2")


RESULTS_DIR = REPO_ROOT / "docs" / "docs_ACTIVE" / "europeanLocations" / "results"
PAGES_3D = OUT_DIR.parent
FIXED_ROOT = EU11_ROOT / "rulebook_2026-09-30"
FIXED_DIR = FIXED_ROOT / "partner_fixed_homes_2026-10-08"
FIXED_RUNS = FIXED_ROOT / "sim_local_2026-10-07"
FIXED_ROUNDS = ("j12g", "j12h", "j12r")
FIXED_SOURCE = "local_2026-10-08"
HEATING_UPDATE = REPO_ROOT / "openubem" / "outputs" / "comparisons" / "eu_gpu_flat_spread_2026-12-30.csv"
OLDER_RESULTS = "EU11_results_2026-10-08_per_home.csv"


@dataclass(frozen=True)
class City:
    site: str
    name: str
    stamp: str
    licence: str
    datasets: str
    older: bool = False
    heights_from: str = "measured by the city"

    @property
    def tree(self) -> str:
        return f"{self.site}_win_{self.stamp}"

    @property
    def tree_dir(self) -> Path:
        return EU11_ROOT / self.tree

    @property
    def run_manifest(self) -> Path:
        folder = f"{self.site}_merged_win_{self.stamp}" if self.older else self.tree
        return EU11_ROOT / folder / f"{self.site.lower().replace('-', '_')}_manifest.csv"

    @property
    def results(self) -> Path:
        name = OLDER_RESULTS if self.older else f"EU22_results_{self.site}_{self.stamp}_per_home.csv"
        return RESULTS_DIR / name

    @property
    def data_dir(self) -> Path:
        return PAGES_3D / f"eu_{self.site}_data"


_OSM_LICENCE = "Open Database Licence 1.0, © OpenStreetMap contributors"
_OSM_DATA = "OpenStreetMap building outlines"
_FROM_MAP = "measured, from the map data"

CITIES = {
    city.site: city
    for city in (
        City("FI-HEL-KALLIO", "Helsinki, Kallio", "2026-10-10", "CC BY 4.0, City of Helsinki",
             "City of Helsinki building register"),
        City("HU-BUD-ERZSEBETVAROS", "Budapest, Erzsébetváros", "2026-10-10",
             "Open Database Licence 1.0, © OpenStreetMap contributors; CC BY 4.0, Hungarian Central Statistical Office",
             "OpenStreetMap building outlines, floors and years; Hungarian census 2011", heights_from=_FROM_MAP),
        City("CA-MTL-PLATEAU", "Montréal, Plateau", "2026-10-09",
             "CC BY 4.0, Ville de Montréal; Open Government Licence, Canada",
             "Ville de Montréal building outlines and property records; Statistics Canada boundaries"),
        City("AM-EVN-NORNORK", "Yerevan, Nor Nork", "2026-10-09",
             "Open Database Licence 1.0, © OpenStreetMap contributors; Armstat",
             "OpenStreetMap buildings and land use; Armenian housing statistics 2020", heights_from=_FROM_MAP),
        City("ZA-CPT-WOODSTOCK", "Cape Town, Woodstock", "2026-10-09",
             "City of Cape Town, no named licence, use limited by its data notice; "
             "OpenStreetMap, Open Database Licence 1.0",
             "City of Cape Town building outlines; OpenStreetMap"),
        City("ES-MAD-BERRUGUETE", "Madrid, Berruguete", "2026-10-06", _OSM_LICENCE, _OSM_DATA,
             older=True, heights_from=_FROM_MAP),
        City("FR-LYO-HAUTCOEURPENTES", "Lyon, Haut Cœur des Pentes", "2026-10-06",
             "Licence Ouverte 2.0 (Etalab)", "IGN, French national building database",
             older=True, heights_from="measured, from the national map"),
        City("GB-LDN-STDUNSTANS", "London, St Dunstan's", "2026-10-06", _OSM_LICENCE, _OSM_DATA,
             older=True, heights_from=_FROM_MAP),
        City("IT-BOL-GALVANI2", "Bologna, Galvani", "2026-10-06", "CC BY 4.0, Comune di Bologna",
             "Comune di Bologna building outlines", older=True),
        City("AT-VIE-RUDOLFSHEIM", "Vienna, Rudolfsheim", "2026-10-10",
             "CC BY 4.0 (Datenquelle: Stadt Wien, data.wien.gv.at)",
             "City of Vienna building outlines and building information"),
    )
}


def city_results(city: City) -> pd.DataFrame:
    table = pd.read_csv(city.results, dtype={"building_id": str})
    return table[(table["district"] == city.site) & (table["has_result"].astype(str) == "True")]


def updated_heating(city: City) -> pd.Series:
    table = pd.read_csv(HEATING_UPDATE, dtype={"building_id": str})
    return table[table["site"] == city.site].set_index("building_id")["eui_kwh_m2"]


def same_file(path: Path, digest: str, algorithm: str) -> bool:
    unix = path.read_bytes().replace(b"\r\n", b"\n")
    return any(
        hashlib.new(algorithm, data).hexdigest() == digest for data in (unix, unix.replace(b"\n", b"\r\n"))
    )


def tree_offset(tree: Path) -> tuple[float, float]:
    path = tree / "origin_offset.json"
    if not path.is_file():
        return 0.0, 0.0
    offset = json.loads(path.read_text(encoding="utf-8"))
    return float(offset["dx"]), float(offset["dy"])


def run_zones(path: Path) -> dict[str, tuple[float, float, int]]:
    zones = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(" Zone Information,"):
            fields = [field.strip() for field in line.split(",")]
            zones[fields[1].upper()] = (float(fields[22]), float(fields[25]), int(fields[27]))
    return zones


def run_completed(out: Path) -> bool:
    end, code = out / "eplusout.end", out / "task.rc"
    return (
        (out / "eplusout.eio").is_file()
        and end.is_file()
        and code.is_file()
        and code.read_text(encoding="utf-8", errors="replace").strip() == "0"
        and "Completed Successfully" in end.read_text(encoding="utf-8", errors="replace")
    )


def run_matches_model(zones: dict, model: dict) -> bool:
    if set(zones) != set(model["zone_floor_m2"]):
        return False
    return all(
        abs(floor - model["zone_floor_m2"][name]) <= 0.02
        and abs(glass - model["zone_glass_m2"].get(name, 0.0)) <= 0.02
        and count == model["zone_windows"].get(name, 0)
        for name, (floor, glass, count) in zones.items()
    )


def _tree_home(city: City, result, run: pd.DataFrame, stems: dict) -> dict:
    stem = stems.get(result.building_id)
    path = city.tree_dir / "idfs" / f"{stem}.idf"
    home = {"stem": stem, "path": str(path), "tree": city.tree, "shift": tree_offset(city.tree_dir)}
    if not path.is_file() or result.building_id not in run.index:
        return home | {"proof": None, "why": "no model file or no run record"}
    row = run.loc[result.building_id]
    wrong = []
    if not same_file(path, row["idf_sha256"], "sha256"):
        wrong.append("model file differs from the one in the run record")
    if abs(float(row["heating_kwh"]) - result.heating_kwh) > 1e-3:
        wrong.append("heating differs from the run record")
    if abs(float(row["floor_area_m2"]) - result.floor_area_m2) > 1e-2:
        wrong.append("floor area differs from the run record")
    if wrong:
        return home | {"proof": None, "why": "; ".join(wrong)}
    return home | {"proof": "run record: same model file fingerprint, heating and floor area", "why": None}


def _fixed_home(city: City, result, fixed: pd.DataFrame) -> dict:
    row = fixed.loc[result.building_id]
    path = FIXED_DIR / city.site / "idfs" / f"{row['stem']}.idf"
    home = {"stem": row["stem"], "path": str(path), "shift": (0.0, 0.0),
            "tree": f"{FIXED_ROOT.name}/{FIXED_DIR.name}"}
    if not path.is_file() or not same_file(path, row["md5"], "md5"):
        return home | {"proof": None, "why": "model file differs from the one in the run list"}
    model = model_quantities(str(path))
    if abs(sum(model["zone_floor_m2"].values()) - result.floor_area_m2) > 1e-2:
        return home | {"proof": None, "why": "floor area of the model differs from the result"}
    for name in dict.fromkeys((row["source_run"], *FIXED_ROUNDS)):
        out = FIXED_RUNS / f"{name}_{city.site}" / "out" / row["stem"]
        if not run_completed(out):
            continue
        if not run_matches_model(run_zones(out / "eplusout.eio"), model):
            return home | {"proof": None, "why": f"the output of run {name} does not match the model"}
        return home | {
            "tree": f"{home['tree']} (run {name})",
            "proof": "run output: same zones, floor areas and windows; result has the model's floor area; "
            "heating not re-read, the run's results database is not on this machine",
            "why": None,
        }
    return home | {"proof": None, "why": "no completed run output"}


def home_models(city: City) -> pd.DataFrame:
    run = pd.read_csv(city.run_manifest, dtype={"building_id": str, "idf_sha256": str}).set_index("building_id")
    prepared = pd.read_csv(city.tree_dir / "prepared_buildings.csv", dtype=str)
    stems = dict(zip(prepared["building_id"], prepared["stem"]))
    fixed = None
    if city.older:
        fixed = pd.read_csv(FIXED_DIR / "manifest_all_193.csv", dtype=str)
        fixed = fixed[fixed["district"] == city.site].set_index("building_id")
    heating = updated_heating(city)
    results = city_results(city)
    covered = not heating.empty
    if covered:
        missing = [bid for bid in results["building_id"] if bid not in heating.index]
        if missing:
            raise ValueError(f"{city.site}: {len(missing)} homes have no updated heating, first {missing[0]}")
    homes = []
    for result in results.itertuples():
        source = getattr(result, "eui_source", f"win_{city.stamp}")
        if source == f"win_{city.stamp}":
            home = _tree_home(city, result, run, stems)
        elif source == FIXED_SOURCE and fixed is not None and result.building_id in fixed.index:
            home = _fixed_home(city, result, fixed)
        else:
            home = {"stem": None, "path": "", "tree": None, "shift": (0.0, 0.0), "proof": None,
                    "why": f"unknown result source {source}"}
        homes.append(
            {"building_id": result.building_id,
             "heat": float(heating[result.building_id] if covered else result.eui_heating_kwh_m2),
             "area": result.floor_area_m2, **home}
        )
    return pd.DataFrame(homes)


def city_records(city: City) -> dict:
    sources = json.loads((city.data_dir / "sources.json").read_text(encoding="utf-8"))
    listed = pd.read_csv(city.data_dir / "buildings.csv", dtype={"building_id": str})
    shapes, excluded_why = {}, {}
    for ending in ("02_residential_manifest.gpkg", "02_excluded_manifest.gpkg"):
        found = [p for p in sources["generated_from"] if p.endswith(ending)]
        if len(found) != 1:
            raise ValueError(f"sources.json lists {len(found)} files ending in {ending}")
        frame = gpd.read_file(REPO_ROOT / found[0])
        for row in frame.itertuples():
            shapes[str(row.osm_id)] = row.geometry
            if ending == "02_excluded_manifest.gpkg":
                excluded_why[str(row.osm_id)] = row.exclusion_reason
    return {"sources": sources, "listed": listed.rename(columns={"class": "use"}), "shapes": shapes,
            "excluded_why": excluded_why}


def build(paths: list[str]) -> list[dict]:
    return _rust.mesh_build_buildings(paths)


def decode_positions(group: dict, step_mm: int) -> np.ndarray:
    steps = np.frombuffer(group["positions"], dtype="<i2").reshape(-1, 3, 3)
    return steps.astype(np.float64) * step_mm / 1000.0


def triangle_areas(triangles: np.ndarray) -> np.ndarray:
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def polygon_area(ring: np.ndarray) -> float:
    shifted = ring - ring[0]
    return 0.5 * float(np.linalg.norm(np.cross(shifted, np.roll(shifted, -1, axis=0)).sum(axis=0)))


def model_quantities(path: str) -> dict:
    objects = _rust.idf_parse_objects(Path(path).read_text(encoding="utf-8", errors="replace"))
    zones: dict[str, float] = {}
    surfaces: dict[str, tuple[str, str, float, str]] = {}
    windows: list[tuple[str, float]] = []
    for kind, _, fields in objects:
        if kind == "ZONE":
            zones[fields[0].upper()] = 0.0
        elif kind == "BUILDINGSURFACE:DETAILED":
            ring = np.array([v for v in fields[11:] if v], dtype=float).reshape(-1, 3)
            surfaces[fields[0].upper()] = (
                fields[1].lower(), fields[5].lower(), polygon_area(ring), fields[3].upper()
            )
            if fields[1].lower() == "floor":
                zones[fields[3].upper()] += surfaces[fields[0].upper()][2]
        elif kind == "FENESTRATIONSURFACE:DETAILED":
            ring = np.array([v for v in fields[9:] if v], dtype=float).reshape(-1, 3)
            windows.append((fields[3].upper(), polygon_area(ring)))

    def net_wall(boundary: str) -> float:
        gross = sum(a for t, b, a, _ in surfaces.values() if t == "wall" and b == boundary)
        holes = sum(a for host, a in windows if surfaces[host][:2] == ("wall", boundary))
        return gross - holes

    zone_glass: dict[str, float] = {}
    zone_windows: dict[str, int] = {}
    for host, area in windows:
        zone = surfaces[host][3]
        zone_glass[zone] = zone_glass.get(zone, 0.0) + area
        zone_windows[zone] = zone_windows.get(zone, 0) + 1

    return {
        "zone_glass_m2": zone_glass,
        "zone_windows": zone_windows,
        "outer_wall_net_m2": net_wall("outdoors"),
        "party_wall_m2": net_wall("adiabatic"),
        "glass_m2": sum(a for _, a in windows),
        "roof_m2": sum(a for t, b, a, _ in surfaces.values() if t in ("roof", "ceiling") and b != "surface"),
        "zone_floor_m2": zones,
        "flats": sum(1 for name in zones if re.search(r"_DWELLING_\d+$", name)),
        "windows": len(windows),
    }


def mesh_quantities(building: dict) -> dict:
    groups = building["groups"]
    step = building["step_mm"]
    areas = {name: triangle_areas(decode_positions(groups[name], step)) for name in GROUPS}
    kinds = {name: np.frombuffer(groups[name]["kind"], dtype=np.uint8) for name in GROUPS}
    floors = {}
    for zone in building["zones"]:
        start, count = zone["ranges"]["floors"]
        floors[zone["name"].upper()] = float(areas["floors"][start : start + count].sum())
    window_ids = np.frombuffer(groups["glass"]["item"], dtype="<u2")
    return {
        "outer_wall_net_m2": float(areas["outer_walls"][kinds["outer_walls"] == OUTDOORS].sum()),
        "party_wall_m2": float(areas["outer_walls"][kinds["outer_walls"] == ADIABATIC].sum()),
        "glass_m2": float(areas["glass"].sum()),
        "roof_m2": float(areas["roofs"].sum()),
        "zone_floor_m2": floors,
        "flats": sum(1 for zone in building["zones"] if zone["flat"] is not None),
        "windows": int(np.unique(window_ids[areas["glass"] > 0]).size),
    }


def relative_error(model: float, mesh: float) -> float:
    if model <= 1e-9:
        return 0.0 if mesh <= 1e-9 else 1.0
    return abs(mesh - model) / model


def compare(model: dict, mesh: dict) -> dict:
    row = {}
    for name in BUILDING_AREAS:
        row[name] = {
            "model": model[name],
            "mesh": mesh[name],
            "error": relative_error(model[name], mesh[name]),
        }
    names = set(model["zone_floor_m2"]) | set(mesh["zone_floor_m2"])
    pairs = {
        n: (model["zone_floor_m2"].get(n, 0.0), mesh["zone_floor_m2"].get(n, 0.0)) for n in names
    }
    worst = max(pairs, key=lambda n: relative_error(*pairs[n]), default=None)
    before, after = pairs.get(worst, (0.0, 0.0))
    row["zone_floor_m2"] = {
        "zone": worst,
        "model": before,
        "mesh": after,
        "error": relative_error(before, after),
        "zones_over": sum(relative_error(*p) > AREA_LIMIT for p in pairs.values()),
    }
    for name in COUNT_CHECKS:
        row[name] = {"model": model[name], "mesh": mesh[name], "error": abs(mesh[name] - model[name])}
    return row


def passes(name: str, error: float) -> bool:
    return error <= (0 if name in COUNT_CHECKS else AREA_LIMIT)


def summarise(rows: list[dict]) -> dict:
    out = {}
    for name in AREA_CHECKS + COUNT_CHECKS + EXTRA_AREA_CHECKS:
        built = [r for r in rows if r["error"] is None]
        worst = max(built, key=lambda r: r["checks"][name]["error"], default=None)
        out[name] = {
            "within": sum(passes(name, r["checks"][name]["error"]) for r in built),
            "built": len(built),
            "worst_error": None if worst is None else worst["checks"][name]["error"],
            "worst_id": None if worst is None else worst["building_id"],
            "outside_ids": [
                r["building_id"] for r in built if not passes(name, r["checks"][name]["error"])
            ],
        }
    return out


def check_city(city: City, progress=lambda text: None) -> dict:
    started = time.perf_counter()
    progress("finding the model of each home")
    homes = home_models(city)
    records = city_records(city)
    confirmed = homes[homes["proof"].notna()]
    present = [Path(p).is_file() for p in confirmed["path"]]
    paths = [p for p, there in zip(confirmed["path"], present) if there]
    progress(f"meshing {len(paths)} models")
    build_started = time.perf_counter()
    buildings = build(paths)
    build_seconds = time.perf_counter() - build_started
    by_path = {b["path"]: b for b in buildings}
    progress(f"meshed in {build_seconds:.2f} s")

    rows = []
    step = max(1, len(homes) // 10)
    for number, home in enumerate(homes.itertuples(), start=1):
        row = {"building_id": home.building_id, "stem": home.stem, "tree": home.tree,
               "confirmed": home.proof is not None, "proof": home.proof or home.why, "error": None}
        building = by_path.get(home.path) if home.proof else None
        if home.proof is None:
            row["error"] = "model not confirmed"
        elif building is None:
            row["error"] = "model file not found"
        else:
            row["error"] = building["error"]
        if row["error"] is None:
            row["checks"] = compare(model_quantities(home.path), mesh_quantities(building))
            centre = Point(building["origin"][0] + home.shift[0], building["origin"][1] + home.shift[1])
            row["metres_from_outline"] = round(float(records["shapes"][home.building_id].distance(centre)), 2)
        rows.append(row)
        if number % step == 0 or number == len(homes):
            progress(f"checked {100 * number // len(homes)}%")

    failures = [
        r["building_id"]
        for r in rows
        if r["error"] is not None
        or any(not passes(n, r["checks"][n]["error"]) for n in AREA_CHECKS + COUNT_CHECKS)
    ]
    trees = pd.Series([r["tree"] for r in rows if r["confirmed"]], dtype=str).value_counts()
    return {
        "site": city.site,
        "tree": city.tree,
        "trees": {name: int(count) for name, count in trees.items()},
        "results_file": str(city.results.relative_to(REPO_ROOT)),
        "area_limit": AREA_LIMIT,
        "expected": len(homes),
        "present": sum(present),
        "built": sum(r["error"] is None for r in rows),
        "passed": len(rows) - len(failures),
        "unconfirmed": [r["building_id"] for r in rows if not r["confirmed"]],
        "max_metres_from_outline": max((r.get("metres_from_outline", 0.0) for r in rows), default=0.0),
        "build_seconds": round(build_seconds, 3),
        "total_seconds": round(time.perf_counter() - started, 3),
        "quantities": summarise(rows),
        "failures": failures,
        "buildings": rows,
    }


def write_check(result: dict, out_dir: Path = OUT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"eu_{result['site']}_mesh_check.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    return path
