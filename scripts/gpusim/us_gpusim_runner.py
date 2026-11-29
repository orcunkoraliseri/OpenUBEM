"""GPU (CUDA) and Rust/native-host runner for adapted U.S. OpenUBEM simulations."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
from typing import Any
import zipfile

import numpy as np
import pandas as pd

os.environ.setdefault("OPENUBEM_RUST_BACKEND", "auto")

from openubem.gpusim.backends.general_cuda import GeneralSimResult, run_general_cuda
from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.backends.kernel.pack import deduplicate_weather
from openubem.gpusim.dispatch import probe_hardware
from openubem.gpusim.general_model import (
    GeneralBatch,
    _compile_one_general_building,
    pack_compiled_general_buildings,
)
from openubem.gpusim.progress import ProgressTracker
from openubem.gpusim.retrofit_patch import (
    BuildingRetrofitDeltas,
    apply_scenario_patch_to_batch,
    compute_building_retrofit_deltas,
)
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim
from openubem.gpusim.weather import WeatherSeries, load_epw_weather
from openubem.results.carbon import compute_gwp
from openubem.scenarios.campaign import build_full_factorial_campaign
from openubem.scenarios.measures import load_measures

ENGINE_STAMP: str = "gpusim_s2b_ideal_loads"
VINTAGE_STAMP: str = "gpusim-adapted-2026-11-29"

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
PHASEE_DIR: Path = (
    REPO_ROOT / "docs/docs_VALIDATION/validations/overAll/results/phaseE"
)
ADOPTED_CSV: Path = (
    REPO_ROOT
    / "openubem/outputs/comparisons/paper_adopted_fleet_per_building_2026-10-21.csv"
)
SCENARIO_CASES_CSV: Path = (
    REPO_ROOT
    / "openubem/outputs/comparisons/paper_scenario_case_list_2026-10-21.csv"
)
COP_JSON: Path = REPO_ROOT / "openubem/data/loads/hvac_cop_by_archetype.json"
DEFAULT_WEATHER_DIRS: tuple[Path, ...] = (
    REPO_ROOT / "scratchpad/t11cc_work/phaseC/fleet_pkg/weather",
    REPO_ROOT / "openubem/data/weather",
)
PILOT_CELLS: tuple[str, ...] = ("austin_centre", "la_centre", "nyc_centre")
CITY_TO_STATE: dict[str, str] = {"nyc": "NY", "la": "CA", "austin": "TX"}

_WINTER_MONTHS: frozenset[int] = frozenset({12, 1, 2})
_SUMMER_MONTHS: frozenset[int] = frozenset({6, 7, 8})
_MONTH_DAYS: tuple[int, ...] = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# Per-process worker globals initialized once by _init_compile_worker
_WORKER_WEATHERS: dict[str, WeatherSeries] = {}
_WORKER_MEASURES: dict[str, object] = {}
_WORKER_COMPUTE_SHADING: bool = True
_WORKER_WITH_DELTAS: bool = False


@dataclass(frozen=True)
class BuildingRecord:
    """Single U.S. building input record for adapted ``gpusim`` execution."""

    cell: str
    city: str
    osm_id: str
    stem: str
    archetype_id: str
    floor_area_m2: float
    epw_name: str
    idf_text: str


def _hour_season_masks() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return boolean masks for winter, summer, and hour-of-day indices."""
    months = np.empty(8760, dtype=np.int32)
    cursor = 0
    for m_idx, days in enumerate(_MONTH_DAYS, start=1):
        hours = days * 24
        months[cursor : cursor + hours] = m_idx
        cursor += hours
    winter = np.isin(months, sorted(_WINTER_MONTHS))
    summer = np.isin(months, sorted(_SUMMER_MONTHS))
    hod = np.arange(8760, dtype=np.int32) % 24
    return winter, summer, hod


def _load_cop_table() -> dict[str, dict[str, object]]:
    """Load archetype HVAC cooling COP and heating efficiency lookup table."""
    return json.loads(COP_JSON.read_text(encoding="utf-8"))


def _cell_epw_map() -> dict[str, str]:
    """Map each U.S. geographic cell name to its canonical EPW filename."""
    df = pd.read_csv(SCENARIO_CASES_CSV, usecols=["geo_cell", "epw_name"])
    dedup = df.drop_duplicates(subset=["geo_cell"])
    return dict(zip(dedup["geo_cell"], dedup["epw_name"]))


def _resolve_epw_paths(
    epw_names: list[str],
    extra_dirs: list[Path],
) -> dict[str, Path]:
    """Resolve required EPW weather filenames across search directories."""
    search_dirs = [*extra_dirs, *DEFAULT_WEATHER_DIRS]
    found: dict[str, Path] = {}
    missing: list[str] = []
    for name in sorted(set(epw_names)):
        match: Path | None = None
        for d in search_dirs:
            cand = d / name
            if cand.is_file():
                match = cand
                break
        if match is None:
            missing.append(name)
        else:
            found[name] = match
    if missing:
        raise FileNotFoundError(
            "Missing required U.S. EPW weather file(s): "
            + ", ".join(missing)
            + ". Provide their directory via --weather-dir."
        )
    return found


def _adapt_raw_idf(raw_idf: str) -> str:
    """Worker-safe wrapper returning only adapted IDF text."""
    adapted_idf, _ = adapt_us_idf_for_gpusim(raw_idf)
    return adapted_idf


def _load_adopted_buildings(
    cells: list[str] | None,
    max_buildings: int | None,
    *,
    max_workers: int = 1,
    progress_path: Path | None = None,
    progress_mirror: Path | None = None,
) -> list[BuildingRecord]:
    """Load and adapt U.S. Step-3 IDF archives with percentage progress logging."""
    df = pd.read_csv(
        ADOPTED_CSV,
        usecols=["cell", "city", "osm_id", "archetype_id", "floor_area_m2"],
    )
    if cells:
        df = df[df["cell"].isin(cells)]
    if max_buildings is not None:
        df = df.head(max_buildings)

    epw_map = _cell_epw_map()
    total_rows = len(df)
    if total_rows == 0:
        return []

    tracker = ProgressTracker(
        "load",
        total_rows,
        unit="buildings",
        status_path=progress_path,
        mirror_path=progress_mirror,
    )
    meta_rows: list[tuple[str, str, str, str, str, float, str]] = []
    raw_idfs: list[str] = []
    zips: dict[str, zipfile.ZipFile] = {}
    try:
        for row in df.itertuples(index=False):
            cell = str(row.cell)
            if cell not in zips:
                zpath = PHASEE_DIR / cell / f"{cell}_step3_idfs_archive.zip"
                if not zpath.is_file():
                    raise FileNotFoundError(f"Missing Step-3 IDF archive: {zpath}")
                zips[cell] = zipfile.ZipFile(zpath, "r")
            zf = zips[cell]
            stem = (
                str(row.osm_id).replace("/", "_").replace(":", "_").replace(" ", "_")
            )
            entry = f"step3/idfs/{stem}.idf"
            raw_idfs.append(zf.read(entry).decode("utf-8", errors="replace"))
            meta_rows.append(
                (
                    cell,
                    str(row.city),
                    str(row.osm_id),
                    stem,
                    str(row.archetype_id),
                    float(row.floor_area_m2),
                    epw_map[cell],
                )
            )
    finally:
        for zf in zips.values():
            zf.close()

    adapted_texts: list[str] = []
    eff_workers = max(1, int(max_workers))
    step_report = max(1, min(512, total_rows // 4 if total_rows >= 4 else 1))
    if eff_workers > 1 and total_rows >= 64:
        ctx = multiprocessing.get_context("spawn")
        chunksize = max(1, min(32, total_rows // (eff_workers * 4)))
        with ProcessPoolExecutor(max_workers=eff_workers, mp_context=ctx) as pool:
            for idx, adapted in enumerate(
                pool.map(_adapt_raw_idf, raw_idfs, chunksize=chunksize), start=1
            ):
                adapted_texts.append(adapted)
                if idx % step_report == 0 and idx < total_rows:
                    tracker.update(idx, detail="adapting IDFs")
    else:
        for idx, raw_idf in enumerate(raw_idfs, start=1):
            adapted_texts.append(_adapt_raw_idf(raw_idf))
            if idx % step_report == 0 and idx < total_rows:
                tracker.update(idx, detail="adapting IDFs")

    records = [
        BuildingRecord(
            cell=meta[0],
            city=meta[1],
            osm_id=meta[2],
            stem=meta[3],
            archetype_id=meta[4],
            floor_area_m2=meta[5],
            epw_name=meta[6],
            idf_text=adapted,
        )
        for meta, adapted in zip(meta_rows, adapted_texts)
    ]
    tracker.finish(detail=f"loaded {len(records)} adapted IDFs")
    return records


def _select_backend(device: str) -> str:
    """Resolve requested simulation device string to ``'cuda'`` or ``'cpu_host'``."""
    req = device.strip().lower()
    if req not in ("auto", "cuda", "cpu"):
        raise ValueError(f"Unsupported --device {device!r}; use auto, cuda, or cpu")
    prof = probe_hardware()
    if req == "cuda":
        if not prof.has_cuda_kernels:
            raise RuntimeError("CUDA + CuPy requested but unavailable on this host")
        return "cuda"
    if req == "auto" and prof.has_cuda_kernels:
        return "cuda"
    return "cpu_host"


def _compact_compiled_item(item: dict[str, Any]) -> dict[str, Any]:
    """Quantize sunlit_hr to uint8 and drop unused vertices for compact IPC."""
    sunlit_hr = item.get("sunlit_hr")
    if sunlit_hr is not None:
        item["sunlit_u8"] = np.clip(
            np.round(sunlit_hr.T * 255.0), 0.0, 255.0
        ).astype(np.uint8)
        item["sunlit_hr"] = None
    for zd in item["zones"]:
        for surf in zd["surfaces"]:
            surf.pop("verts", None)
    return item


def _init_compile_worker(
    epw_path_strs: dict[str, str],
    measure_specs: dict[str, object],
    compute_shading: bool,
    with_deltas: bool,
) -> None:
    """Initialize spawn-safe compilation worker with EPW cache and Rayon cap."""
    global _WORKER_WEATHERS, _WORKER_MEASURES
    global _WORKER_COMPUTE_SHADING, _WORKER_WITH_DELTAS
    os.environ.setdefault("RAYON_NUM_THREADS", "1")
    os.environ.setdefault("OPENUBEM_RUST_BACKEND", "auto")
    _WORKER_WEATHERS = {
        name: load_epw_weather(Path(p_str), steps_per_hour=6)
        for name, p_str in epw_path_strs.items()
    }
    _WORKER_MEASURES = measure_specs
    _WORKER_COMPUTE_SHADING = compute_shading
    _WORKER_WITH_DELTAS = with_deltas


def _compile_worker_task(
    task: tuple[str, str, str, str],
) -> tuple[dict[str, Any], BuildingRetrofitDeltas | None]:
    """Compile one building and optionally compute orthogonal retrofit deltas."""
    idf_text, stem, epw_name, archetype_id = task
    compiled = _compile_one_general_building(
        idf_text,
        stem,
        [REPO_ROOT],
        _WORKER_WEATHERS[epw_name],
        compute_shading=_WORKER_COMPUTE_SHADING,
        shading_device="cpu",
        periodic_shadow_days=20,
    )
    deltas: BuildingRetrofitDeltas | None = None
    if _WORKER_WITH_DELTAS:
        deltas = compute_building_retrofit_deltas(
            idf_text,
            archetype_id,
            _WORKER_MEASURES,
            compiled,
            [REPO_ROOT],
        )
    return _compact_compiled_item(compiled), deltas


def _compile_chunk(
    chunk: list[BuildingRecord],
    weather_cache: dict[str, WeatherSeries],
    *,
    pool: ProcessPoolExecutor | None,
    compute_shading: bool,
    measure_specs: dict[str, object] | None = None,
) -> tuple[list[dict[str, Any]], list[BuildingRetrofitDeltas]]:
    """Compile a building chunk in parallel (or in-process for tiny runs)."""
    if pool is not None:
        tasks = [
            (rec.idf_text, rec.stem, rec.epw_name, rec.archetype_id) for rec in chunk
        ]
        chunksize = max(1, min(8, len(tasks) // max(1, (pool._max_workers * 2))))
        pairs = list(pool.map(_compile_worker_task, tasks, chunksize=chunksize))
        compiled = [p[0] for p in pairs]
        deltas = [p[1] for p in pairs if p[1] is not None]
        return compiled, deltas

    compiled_list: list[dict[str, Any]] = []
    deltas_list: list[BuildingRetrofitDeltas] = []
    for rec in chunk:
        item = _compile_one_general_building(
            rec.idf_text,
            rec.stem,
            [REPO_ROOT],
            weather_cache[rec.epw_name],
            compute_shading=compute_shading,
            shading_device="cpu",
            periodic_shadow_days=20,
        )
        if measure_specs is not None:
            deltas_list.append(
                compute_building_retrofit_deltas(
                    rec.idf_text,
                    rec.archetype_id,
                    measure_specs,
                    item,
                    [REPO_ROOT],
                )
            )
        compiled_list.append(_compact_compiled_item(item))
    return compiled_list, deltas_list


def _run_batch_sim(
    batch: GeneralBatch,
    site_weathers: list[WeatherSeries],
    backend: str,
    *,
    max_workers: int,
) -> tuple[GeneralSimResult, np.ndarray, np.ndarray, np.ndarray]:
    """Execute one packed ``GeneralBatch`` on CUDA GPU or multi-threaded CPU host."""
    if backend == "cuda":
        res = run_general_cuda(batch, site_weathers, zone_parallel=True)
    else:
        res = run_general_host(batch, site_weathers, max_workers=max_workers)

    n_bldg = len(batch.building_ids)
    lights_kwh_hr = (
        batch.bldg_lights_w_hr.astype(np.float64) / 1000.0
        if batch.bldg_lights_w_hr is not None
        else np.zeros((n_bldg, 8760), dtype=np.float64)
    )
    equip_kwh_hr = (
        batch.bldg_equip_w_hr.astype(np.float64) / 1000.0
        if batch.bldg_equip_w_hr is not None
        else np.zeros((n_bldg, 8760), dtype=np.float64)
    )
    gas_equip_kwh_hr = (
        batch.bldg_gas_equip_w_hr.astype(np.float64) / 1000.0
        if batch.bldg_gas_equip_w_hr is not None
        else np.zeros((n_bldg, 8760), dtype=np.float64)
    )
    return res, lights_kwh_hr, equip_kwh_hr, gas_equip_kwh_hr


def _convert_building_hourly_and_annual(
    rec: BuildingRecord,
    b_idx: int,
    res: GeneralSimResult,
    lights_kwh_hr: np.ndarray,
    equip_kwh_hr: np.ndarray,
    gas_equip_kwh_hr: np.ndarray,
    cop_table: dict[str, dict[str, object]],
) -> tuple[dict[str, object], dict[str, np.ndarray]]:
    """Convert simulated thermal loads and gains to metered energy and GWP."""
    entry = cop_table.get(rec.archetype_id, cop_table["OpenUBEMUnknown"])
    cool_cop = float(entry.get("cooling_cop") or 3.0)
    htg_type = str(entry.get("heating_coil_type") or "Gas")
    raw_eff = entry.get("heating_efficiency")
    htg_eff = float(raw_eff) if raw_eff is not None else 0.8

    heat_th_hr = res.hourly_heating_j[b_idx] / 3.6e6
    cool_th_hr = (
        res.hourly_cooling_j[b_idx] / 3.6e6
        if res.hourly_cooling_j is not None
        else np.zeros(8760, dtype=np.float64)
    )
    cool_elec_hr = cool_th_hr / max(cool_cop, 1.0e-6)
    if htg_type == "Electric":
        heat_elec_hr = heat_th_hr / max(htg_eff, 1.0e-6)
        heat_gas_hr = np.zeros(8760, dtype=np.float64)
    else:
        heat_elec_hr = np.zeros(8760, dtype=np.float64)
        heat_gas_hr = heat_th_hr / max(htg_eff, 1.0e-6)

    lights_hr = lights_kwh_hr[b_idx]
    equip_hr = equip_kwh_hr[b_idx]
    gas_eq_hr = gas_equip_kwh_hr[b_idx]

    elec_hr = lights_hr + equip_hr + cool_elec_hr + heat_elec_hr
    gas_hr = gas_eq_hr + heat_gas_hr

    area = max(rec.floor_area_m2, 1.0e-6)
    heat_gas_kwh = float(np.sum(heat_gas_hr))
    heat_elec_kwh = float(np.sum(heat_elec_hr))
    cool_elec_kwh = float(np.sum(cool_elec_hr))
    lights_kwh = float(np.sum(lights_hr))
    equip_kwh = float(np.sum(equip_hr))
    gas_eq_kwh = float(np.sum(gas_eq_hr))
    elec_kwh = float(np.sum(elec_hr))
    gas_kwh = float(np.sum(gas_hr))
    total_kwh = elec_kwh + gas_kwh

    state = CITY_TO_STATE[rec.city]
    gwp_row = compute_gwp(
        {
            "heating_eui_kwh_m2": heat_gas_kwh / area,
            "cooling_eui_kwh_m2": cool_elec_kwh / area,
            "lighting_eui_kwh_m2": lights_kwh / area,
            "equipment_eui_kwh_m2": (equip_kwh + heat_elec_kwh) / area,
            "cooking_eui_kwh_m2": gas_eq_kwh / area,
        },
        state,
    )
    gwp_total_kg = float(gwp_row["gwp_total_kgco2_m2"]) * area

    summary_row: dict[str, object] = {
        "cell": rec.cell,
        "city": rec.city,
        "osm_id": rec.osm_id,
        "stem": rec.stem,
        "archetype_id": rec.archetype_id,
        "floor_area_m2": rec.floor_area_m2,
        "heating_thermal_kwh": float(np.sum(heat_th_hr)),
        "cooling_thermal_kwh": float(np.sum(cool_th_hr)),
        "heating_metered_kwh": heat_gas_kwh + heat_elec_kwh,
        "cooling_metered_kwh": cool_elec_kwh,
        "lighting_kwh": lights_kwh,
        "equipment_kwh": equip_kwh,
        "gas_equipment_kwh": gas_eq_kwh,
        "electricity_kwh": elec_kwh,
        "gas_kwh": gas_kwh,
        "total_kwh": total_kwh,
        "total_eui_kwh_m2": total_kwh / area,
        "gwp_total_kgco2": gwp_total_kg,
        "engine": ENGINE_STAMP,
        "vintage": VINTAGE_STAMP,
    }
    hourly_dict = {
        "heating_kwh": heat_gas_hr + heat_elec_hr,
        "cooling_kwh": cool_elec_hr,
        "electricity_kwh": elec_hr,
        "gas_kwh": gas_hr,
    }
    return summary_row, hourly_dict


def _resolve_progress_paths(
    args: argparse.Namespace, out_dir: Path
) -> tuple[Path, Path | None]:
    """Resolve local progress heartbeat JSON path and optional mirror path."""
    raw_file = getattr(args, "progress_file", None)
    status_path = Path(raw_file) if raw_file else (out_dir / "progress.json")
    raw_mirror = getattr(args, "progress_mirror", None)
    mirror_path = Path(raw_mirror) if raw_mirror else None
    return status_path, mirror_path


def run_hourly_pilot(args: argparse.Namespace) -> None:
    """Execute the U.S. hourly pilot campaign on GPU or native Rust/host CPU."""
    t0 = time.perf_counter()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    status_path, mirror_path = _resolve_progress_paths(args, out_dir)

    cells = args.cells if args.cells else list(PILOT_CELLS)
    eff_workers = max(1, int(args.workers))
    records = _load_adopted_buildings(
        cells,
        args.max_buildings,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
    )
    if not records:
        raise ValueError("No buildings matched the requested cells/filter")

    epw_paths = _resolve_epw_paths(
        [r.epw_name for r in records],
        [Path(d) for d in (args.weather_dir or [])],
    )
    weather_cache = {
        name: load_epw_weather(path, steps_per_hour=6)
        for name, path in epw_paths.items()
    }
    backend = _select_backend(args.device)
    cop_table = _load_cop_table()

    bldg_rows: list[dict[str, object]] = []
    city_hourly: dict[str, dict[str, np.ndarray]] = {}
    city_counts: dict[str, int] = {}

    batch_size = max(1, int(args.batch_size))
    n_batches = (len(records) + batch_size - 1) // batch_size
    tracker = ProgressTracker(
        "hourly-pilot",
        len(records),
        unit="buildings",
        status_path=status_path,
        mirror_path=mirror_path,
    )

    use_pool = eff_workers > 1 and len(records) >= 8
    pool: ProcessPoolExecutor | None = None
    if use_pool:
        ctx = multiprocessing.get_context("spawn")
        pool = ProcessPoolExecutor(
            max_workers=min(eff_workers, len(records)),
            mp_context=ctx,
            initializer=_init_compile_worker,
            initargs=(
                {k: str(v) for k, v in epw_paths.items()},
                {},
                not args.no_shading,
                False,
            ),
        )

    try:
        for b_num, start in enumerate(range(0, len(records), batch_size), start=1):
            chunk = records[start : start + batch_size]
            compiled, _ = _compile_chunk(
                chunk,
                weather_cache,
                pool=pool,
                compute_shading=not args.no_shading,
                measure_specs=None,
            )
            weathers = [weather_cache[rec.epw_name] for rec in chunk]
            site_weathers, site_indices = deduplicate_weather(weathers, len(chunk))
            batch = pack_compiled_general_buildings(
                compiled,
                site_indices,
                building_ids=[r.stem for r in chunk],
            )
            res, l_hr, e_hr, g_hr = _run_batch_sim(
                batch, site_weathers, backend, max_workers=eff_workers
            )
            for idx, rec in enumerate(chunk):
                srow, hdict = _convert_building_hourly_and_annual(
                    rec, idx, res, l_hr, e_hr, g_hr, cop_table
                )
                bldg_rows.append(srow)
                city_counts[rec.city] = city_counts.get(rec.city, 0) + 1
                if rec.city not in city_hourly:
                    city_hourly[rec.city] = {
                        k: np.zeros(8760, dtype=np.float64) for k in hdict
                    }
                for k, arr in hdict.items():
                    city_hourly[rec.city][k] += arr
            tracker.update(
                len(bldg_rows),
                detail=f"batch {b_num}/{n_batches} | backend={backend}",
            )
    finally:
        if pool is not None:
            pool.shutdown(wait=True)

    bldg_df = pd.DataFrame(bldg_rows)
    bldg_csv = out_dir / "us_gpusim_hourly_pilot_buildings.csv"
    bldg_df.to_csv(bldg_csv, index=False)

    winter_mask, summer_mask, hod = _hour_season_masks()
    profile_rows: list[dict[str, object]] = []
    for city, series_map in sorted(city_hourly.items()):
        pop = city_counts[city]
        total_series = series_map["electricity_kwh"] + series_map["gas_kwh"]
        peak_hr = int(np.argmax(total_series))
        peak_val = float(total_series[peak_hr])
        for season_name, mask in (("winter", winter_mask), ("summer", summer_mask)):
            for hour in range(24):
                sel = mask & (hod == hour)
                profile_rows.append(
                    {
                        "city": city,
                        "season": season_name,
                        "hour_of_day": hour,
                        "heating_kwh": float(np.mean(series_map["heating_kwh"][sel])),
                        "cooling_kwh": float(np.mean(series_map["cooling_kwh"][sel])),
                        "electricity_kwh": float(
                            np.mean(series_map["electricity_kwh"][sel])
                        ),
                        "gas_kwh": float(np.mean(series_map["gas_kwh"][sel])),
                        "annual_peak_hour": peak_hr,
                        "annual_peak_total_kwh": peak_val,
                        "population": pop,
                        "backend": backend,
                        "engine": ENGINE_STAMP,
                        "vintage": VINTAGE_STAMP,
                    }
                )

    prof_csv = out_dir / "us_gpusim_hourly_profiles.csv"
    pd.DataFrame(profile_rows).to_csv(prof_csv, index=False)
    elapsed = time.perf_counter() - t0
    tracker.finish(detail=f"backend={backend} | elapsed={elapsed:.1f}s")
    print(
        f"hourly-pilot done: {len(bldg_df)} buildings, backend={backend}, "
        f"elapsed={elapsed:.2f}s -> {bldg_csv}, {prof_csv}",
        flush=True,
    )


def run_retrofit_scenarios(args: argparse.Namespace) -> None:
    """Execute full-factorial retrofit scenarios via compile-once batch patching."""
    t0 = time.perf_counter()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    status_path, mirror_path = _resolve_progress_paths(args, out_dir)

    cells = args.cells if args.cells else None
    eff_workers = max(1, int(args.workers))
    records = _load_adopted_buildings(
        cells,
        args.max_buildings,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
    )
    if not records:
        raise ValueError("No buildings matched the requested cells/filter")

    epw_paths = _resolve_epw_paths(
        [r.epw_name for r in records],
        [Path(d) for d in (args.weather_dir or [])],
    )
    weather_cache = {
        name: load_epw_weather(path, steps_per_hour=6)
        for name, path in epw_paths.items()
    }
    backend = _select_backend(args.device)
    cop_table = _load_cop_table()
    measure_specs = load_measures()
    campaign_cells = build_full_factorial_campaign(measure_specs)
    if args.scenario_cells:
        allowed = set(args.scenario_cells)
        campaign_cells = [c for c in campaign_cells if c.name in allowed]
        if not any(c.name == "baseline" for c in campaign_cells):
            campaign_cells.insert(0, build_full_factorial_campaign(measure_specs)[0])

    batch_size = max(1, int(args.batch_size))
    n_batches = (len(records) + batch_size - 1) // batch_size
    total_runs = len(records) * len(campaign_cells)
    tracker = ProgressTracker(
        "retrofit-scenarios",
        total_runs,
        unit="runs",
        status_path=status_path,
        mirror_path=mirror_path,
    )

    all_cell_rows: dict[str, list[dict[str, object]]] = {
        c.name: [] for c in campaign_cells
    }
    changed_counts: dict[str, int] = {c.name: 0 for c in campaign_cells}
    non_baseline_cells = [c for c in campaign_cells if c.name != "baseline"]

    use_pool = eff_workers > 1 and len(records) >= 8
    pool: ProcessPoolExecutor | None = None
    if use_pool:
        ctx = multiprocessing.get_context("spawn")
        pool = ProcessPoolExecutor(
            max_workers=min(eff_workers, len(records)),
            mp_context=ctx,
            initializer=_init_compile_worker,
            initargs=(
                {k: str(v) for k, v in epw_paths.items()},
                measure_specs,
                not args.no_shading,
                True,
            ),
        )

    runs_done = 0
    try:
        for b_num, start in enumerate(range(0, len(records), batch_size), start=1):
            chunk = records[start : start + batch_size]
            compiled, deltas_list = _compile_chunk(
                chunk,
                weather_cache,
                pool=pool,
                compute_shading=not args.no_shading,
                measure_specs=measure_specs,
            )
            weathers = [weather_cache[rec.epw_name] for rec in chunk]
            site_weathers, site_indices = deduplicate_weather(weathers, len(chunk))
            base_batch = pack_compiled_general_buildings(
                compiled,
                site_indices,
                building_ids=[r.stem for r in chunk],
            )

            # 1. Baseline simulation for this chunk
            res_b, l_b, e_b, g_b = _run_batch_sim(
                base_batch, site_weathers, backend, max_workers=eff_workers
            )
            chunk_baseline_rows: list[dict[str, object]] = [
                _convert_building_hourly_and_annual(
                    rec, idx, res_b, l_b, e_b, g_b, cop_table
                )[0]
                for idx, rec in enumerate(chunk)
            ]
            all_cell_rows["baseline"].extend(chunk_baseline_rows)
            runs_done += len(chunk)
            tracker.update(
                runs_done,
                detail=f"batch {b_num}/{n_batches} | baseline | backend={backend}",
            )

            # 2. All retrofit scenario cells patched in-memory on base_batch
            for scell in non_baseline_cells:
                patched_batch, changed_idx = apply_scenario_patch_to_batch(
                    base_batch, deltas_list, scell.measure_ids
                )
                changed_counts[scell.name] += len(changed_idx)
                cell_chunk_rows: list[dict[str, object]] = [
                    dict(row) for row in chunk_baseline_rows
                ]

                if changed_idx:
                    # On CPU host, subset packing avoids simulating unchanged buildings
                    if backend != "cuda" and len(changed_idx) < int(0.75 * len(chunk)):
                        sub_recs = [chunk[i] for i in changed_idx]
                        sub_comp = [compiled[i] for i in changed_idx]
                        sub_deltas = [deltas_list[i] for i in changed_idx]
                        sub_w = [weather_cache[r.epw_name] for r in sub_recs]
                        sub_sw, sub_si = deduplicate_weather(sub_w, len(sub_recs))
                        sub_base = pack_compiled_general_buildings(
                            sub_comp,
                            sub_si,
                            building_ids=[r.stem for r in sub_recs],
                        )
                        sub_patched, _ = apply_scenario_patch_to_batch(
                            sub_base, sub_deltas, scell.measure_ids
                        )
                        res_s, l_s, e_s, g_s = _run_batch_sim(
                            sub_patched, sub_sw, backend, max_workers=eff_workers
                        )
                        for local_i, orig_i in enumerate(changed_idx):
                            cell_chunk_rows[orig_i] = (
                                _convert_building_hourly_and_annual(
                                    chunk[orig_i],
                                    local_i,
                                    res_s,
                                    l_s,
                                    e_s,
                                    g_s,
                                    cop_table,
                                )[0]
                            )
                    else:
                        res_s, l_s, e_s, g_s = _run_batch_sim(
                            patched_batch,
                            site_weathers,
                            backend,
                            max_workers=eff_workers,
                        )
                        for orig_i in changed_idx:
                            cell_chunk_rows[orig_i] = (
                                _convert_building_hourly_and_annual(
                                    chunk[orig_i],
                                    orig_i,
                                    res_s,
                                    l_s,
                                    e_s,
                                    g_s,
                                    cop_table,
                                )[0]
                            )

                all_cell_rows[scell.name].extend(cell_chunk_rows)
                runs_done += len(chunk)
                tracker.update(
                    runs_done,
                    detail=(
                        f"batch {b_num}/{n_batches} | {scell.name} "
                        f"(changed={len(changed_idx)}/{len(chunk)})"
                    ),
                )
    finally:
        if pool is not None:
            pool.shutdown(wait=True)

    summary_rows: list[dict[str, object]] = []
    base_df = pd.DataFrame(all_cell_rows["baseline"])

    def _agg_scope(
        df: pd.DataFrame, base_sub: pd.DataFrame, scope: str, cell_name: str, n_chg: int
    ) -> dict[str, object]:
        area = float(df["floor_area_m2"].sum())
        kwh = float(df["total_kwh"].sum())
        eui = kwh / area if area > 0 else 0.0
        carb_t = float(df["gwp_total_kgco2"].sum()) / 1000.0
        b_area = float(base_sub["floor_area_m2"].sum())
        b_eui = float(base_sub["total_kwh"].sum()) / b_area if b_area > 0 else 0.0
        b_carb_t = float(base_sub["gwp_total_kgco2"].sum()) / 1000.0
        sav_eui = b_eui - eui
        sav_pct = (100.0 * sav_eui / b_eui) if b_eui > 0 else 0.0
        return {
            "scope": scope,
            "scenario_cell": cell_name,
            "population": len(df),
            "buildings_changed": n_chg,
            "pooled_eui_kwh_m2": eui,
            "carbon_t": carb_t,
            "saving_kwh_m2": sav_eui,
            "saving_pct": sav_pct,
            "carbon_saved_t": b_carb_t - carb_t,
            "backend": backend,
            "engine": ENGINE_STAMP,
            "vintage": VINTAGE_STAMP,
        }

    for scell in campaign_cells:
        cdf = pd.DataFrame(all_cell_rows[scell.name])
        n_chg = changed_counts[scell.name]
        for city in sorted(cdf["city"].unique()):
            c_sub = cdf[cdf["city"] == city]
            b_sub = base_df[base_df["city"] == city]
            summary_rows.append(_agg_scope(c_sub, b_sub, city, scell.name, n_chg))
        summary_rows.append(_agg_scope(cdf, base_df, "fleet", scell.name, n_chg))

    out_csv = out_dir / "us_gpusim_retrofit_carbon.csv"
    pd.DataFrame(summary_rows).to_csv(out_csv, index=False)
    elapsed = time.perf_counter() - t0
    tracker.finish(detail=f"backend={backend} | elapsed={elapsed:.1f}s")
    print(
        f"retrofit-scenarios done: {len(records)} buildings x {len(campaign_cells)} "
        f"cells, backend={backend}, elapsed={elapsed:.2f}s -> {out_csv}",
        flush=True,
    )


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for ``us_gpusim_runner``."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name, default_out in (
        ("hourly-pilot", REPO_ROOT / "openubem/outputs/comparisons/gpusim_us_pilot"),
        (
            "retrofit-scenarios",
            REPO_ROOT / "openubem/outputs/comparisons/gpusim_us_scenarios",
        ),
    ):
        sp = sub.add_parser(cmd_name)
        sp.add_argument("--cells", nargs="*", default=None)
        sp.add_argument("--max-buildings", type=int, default=None)
        sp.add_argument("--weather-dir", nargs="*", default=None)
        sp.add_argument("--out-dir", type=str, default=str(default_out))
        sp.add_argument("--device", type=str, default="auto")
        sp.add_argument("--batch-size", type=int, default=256)
        sp.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 1))
        sp.add_argument("--no-shading", action="store_true")
        sp.add_argument("--progress-file", type=str, default=None)
        sp.add_argument("--progress-mirror", type=str, default=None)
        if cmd_name == "retrofit-scenarios":
            sp.add_argument("--scenario-cells", nargs="*", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "hourly-pilot":
            run_hourly_pilot(args)
        elif args.command == "retrofit-scenarios":
            run_retrofit_scenarios(args)
        else:
            return 2
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
