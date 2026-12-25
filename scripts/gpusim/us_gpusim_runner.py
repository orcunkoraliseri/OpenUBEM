"""GPU (CUDA) and Rust/native-host runner for adapted U.S. OpenUBEM simulations."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import dataclass, fields
import gc
import hashlib
import io
import json
import multiprocessing
import os
from pathlib import Path
import signal
import sys
import time
from typing import Any
import zipfile

_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
if __name__ in ("__main__", "__mp_main__"):
    for _var in (
        "RAYON_NUM_THREADS",
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        os.environ.setdefault(_var, "1")

import numpy as np
import pandas as pd

os.environ.setdefault("OPENUBEM_RUST_BACKEND", "auto")

from openubem.gpusim.backends import general_cuda
from openubem.gpusim.backends.general_cuda import GeneralSimResult, run_general_cuda
from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.backends.kernel.pack import deduplicate_weather
from openubem.gpusim.general_model import (
    GeneralBatch,
    _compile_one_general_building,
    pack_compiled_general_buildings,
    zone_hour_inputs,
)
from openubem.gpusim.progress import ProgressTracker
from openubem.gpusim.retrofit_patch import (
    BuildingRetrofitDeltas,
    apply_scenario_patch_to_batch,
    compute_building_retrofit_deltas,
)
from openubem.gpusim.subset import parse_expidf
from openubem.gpusim.us_adapter import (
    adapt_us_idf_for_gpusim,
    apply_retrofit_measures_to_idf_text,
    expose_us_roofs,
)
from openubem.gpusim.us_other_energy import (
    KEY_EUI_COLUMNS,
    classify_system_type,
    compute_other_energy,
    format_t27_table,
    score_physics_against_key,
)
from openubem.gpusim import us_other_systems
from openubem.gpusim.weather import WeatherSeries, load_epw_weather
from openubem.results.carbon import compute_gwp
from openubem.scenarios.campaign import build_full_factorial_campaign
from openubem.scenarios.measures import _MEASURES_PATH, load_measures
from scripts.gpusim import card_tools

ENGINE_STAMP: str = "gpusim_s2b_ideal_loads"
VINTAGE_STAMP: str = "gpusim-adapted-2026-12-25"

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
GATE_REFERENCE_CSV: Path = (
    REPO_ROOT
    / "openubem/outputs/comparisons/paper_adopted_fleet_dhw-fix_per_building_2026-10-21.csv"
)
SPEED_FLEETS_PREFIX: str = "/speed-scratch/o_iseri/openubem/fleets/"
CASE_LIST_SOURCE: str = "case-list"
LEGACY_SOURCE: str = "legacy-archive"
GATE_TOLERANCE: float = 0.01
GATE_MIN_PASS_FRACTION: float = 0.99
ROOF_REPORT_NAME = "roof_exposure.json"
GATE_CSV_NAME: str = "us_gpusim_input_gate_buildings.csv"
GATE_EXCEPTIONS_CSV_NAME: str = "us_gpusim_input_gate_exceptions.csv"
SEPARATE_END_USES: dict[str, str] = {
    "elevators": "lift",
    "cooking": "electric_cooking",
}
SEPARATE_EQUIPMENT_GROUPS: tuple[str, ...] = (
    "lift",
    "electric_cooking",
    "other_electric",
)
RETROFIT_BUILDINGS_CSV_NAME: str = "us_gpusim_retrofit_buildings.csv"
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
    idf_source: str
    idf_sha256: str
    idf_file: str
    roofs_exposed: int = 0
    raw_idf_text: str = ""


class InputError(RuntimeError):
    """Building input files are unusable; no simulation may start."""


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


def _read_us_idf(payload: bytes, expose_roofs: bool) -> tuple[str, int]:
    """Decode one raw U.S. IDF and apply the roof exposure step when on."""
    text = payload.decode("utf-8", errors="replace")
    return expose_us_roofs(text) if expose_roofs else (text, 0)


def _write_roof_report(
    out_dir: Path, records: list[BuildingRecord], enabled: bool
) -> None:
    """Record whether roof exposure was on and how many surfaces changed."""
    counts = {f"{r.cell}:{r.osm_id}": r.roofs_exposed for r in records}
    report = {
        "expose_roofs": enabled,
        "buildings": len(records),
        "buildings_changed": sum(n > 0 for n in counts.values()),
        "roofs_changed": sum(counts.values()),
        "roofs_changed_by_building": counts,
    }
    (out_dir / ROOF_REPORT_NAME).write_text(
        json.dumps(report, indent=1) + "\n", encoding="utf-8"
    )
    print(
        f"roof exposure {'on' if enabled else 'off'}: {report['roofs_changed']} "
        f"roofs changed in {report['buildings_changed']} of {len(records)} buildings",
        flush=True,
    )


def _source_label(sources: Any) -> str:
    """Join the distinct input sources of a population into one label."""
    return "|".join(sorted({str(v) for v in sources}))


def _resolve_idf_files(df: pd.DataFrame, idf_root: Path) -> list[tuple[str, Path, str]]:
    """Find the case-list IDF file of every selected building, failing closed.

    Args:
        df: Selected buildings with ``cell`` and ``osm_id`` columns.
        idf_root: Folder holding the three Speed IDF folders.

    Returns:
        One ``(source, file_path, path_relative_to_idf_root)`` tuple per row.

    Raises:
        InputError: A building is duplicated, absent from the case list, or its
            file is missing; every affected id is listed.
    """
    cases = pd.read_csv(
        SCENARIO_CASES_CSV,
        usecols=["geo_cell", "osm_id", "source", "idf_path"],
        dtype=str,
    ).drop_duplicates()
    lookup: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for case in cases.itertuples(index=False):
        lookup.setdefault((case.geo_cell, case.osm_id), []).append(
            (case.source, case.idf_path)
        )

    problems: dict[str, list[str]] = {}
    resolved: list[tuple[str, Path, str]] = []
    seen_ids: set[tuple[str, str]] = set()
    file_owner: dict[str, str] = {}
    for row in df.itertuples(index=False):
        key = (str(row.cell), str(row.osm_id))
        label = f"{key[0]}:{key[1]}"
        if key in seen_ids:
            problems.setdefault("duplicate building in selection", []).append(label)
            continue
        seen_ids.add(key)
        entries = lookup.get(key)
        if not entries:
            problems.setdefault("absent from case list", []).append(label)
            continue
        if len(entries) > 1:
            problems.setdefault("duplicate case-list file entries", []).append(label)
            continue
        source, idf_path = entries[0]
        if not str(idf_path).startswith(SPEED_FLEETS_PREFIX):
            problems.setdefault("unexpected idf_path prefix", []).append(label)
            continue
        relative = str(idf_path)[len(SPEED_FLEETS_PREFIX) :]
        if relative in file_owner:
            problems.setdefault("duplicate file shared by buildings", []).extend(
                [file_owner[relative], label]
            )
            continue
        file_owner[relative] = label
        path = idf_root / relative
        if not path.is_file():
            problems.setdefault("missing file", []).append(label)
            continue
        resolved.append((source, path, relative))

    if problems:
        lines = [
            f"{reason} ({len(ids)}): {', '.join(ids)}"
            for reason, ids in problems.items()
        ]
        raise InputError(
            f"Input files rejected under {idf_root}; no simulation started.\n"
            + "\n".join(lines)
        )
    return resolved


def _load_adopted_buildings(
    cells: list[str] | None,
    max_buildings: int | None,
    *,
    idf_root: Path | None = None,
    idf_source: str = CASE_LIST_SOURCE,
    max_workers: int = 1,
    progress_path: Path | None = None,
    progress_mirror: Path | None = None,
    expose_roofs: bool = True,
) -> list[BuildingRecord]:
    """Load and adapt each building's U.S. IDF with percentage progress logging.

    Args:
        cells: Geographic cells to keep, or ``None`` for all.
        max_buildings: Keep only the first rows of the selection.
        idf_root: Folder holding the three Speed IDF folders.
        idf_source: ``"case-list"`` reads the file named by the case list;
            ``"legacy-archive"`` reads the old Step-3 archive (tests only).
        max_workers: Process count used to adapt IDFs.
        progress_path: Progress heartbeat JSON path.
        progress_mirror: Optional mirror of the heartbeat.
        expose_roofs: Give outdoor roofs sun and wind before adapting.

    Returns:
        One record per selected building.

    Raises:
        InputError: The building files are unusable.
    """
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

    if idf_source not in (CASE_LIST_SOURCE, LEGACY_SOURCE):
        raise InputError(f"Unsupported idf source: {idf_source!r}")
    resolved: list[tuple[str, Path, str]] = []
    if idf_source == CASE_LIST_SOURCE:
        if idf_root is None:
            raise InputError("--idf-root is required to read the case-list files")
        resolved = _resolve_idf_files(df, Path(idf_root))

    tracker = ProgressTracker(
        "load",
        total_rows,
        unit="buildings",
        status_path=progress_path,
        mirror_path=progress_mirror,
    )
    meta_rows: list[tuple[str, str, str, str, str, float, str, str, str, str]] = []
    raw_idfs: list[str] = []
    roof_counts: list[int] = []
    zips: dict[str, zipfile.ZipFile] = {}
    try:
        for r_idx, row in enumerate(df.itertuples(index=False)):
            cell = str(row.cell)
            stem = (
                str(row.osm_id).replace("/", "_").replace(":", "_").replace(" ", "_")
            )
            if idf_source == LEGACY_SOURCE:
                if cell not in zips:
                    zpath = PHASEE_DIR / cell / f"{cell}_step3_idfs_archive.zip"
                    if not zpath.is_file():
                        raise FileNotFoundError(f"Missing Step-3 IDF archive: {zpath}")
                    zips[cell] = zipfile.ZipFile(zpath, "r")
                entry = f"step3/idfs/{stem}.idf"
                payload = zips[cell].read(entry)
                source = LEGACY_SOURCE
                idf_file = f"{cell}/{cell}_step3_idfs_archive.zip!{entry}"
            else:
                source, path, idf_file = resolved[r_idx]
                payload = path.read_bytes()
            raw_text, n_roofs = _read_us_idf(payload, expose_roofs)
            raw_idfs.append(raw_text)
            roof_counts.append(n_roofs)
            meta_rows.append(
                (
                    cell,
                    str(row.city),
                    str(row.osm_id),
                    stem,
                    str(row.archetype_id),
                    float(row.floor_area_m2),
                    epw_map[cell],
                    source,
                    hashlib.sha256(payload).hexdigest(),
                    idf_file,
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
            idf_source=meta[7],
            idf_sha256=meta[8],
            idf_file=meta[9],
            roofs_exposed=n_roofs,
            raw_idf_text=raw_text,
        )
        for meta, adapted, n_roofs, raw_text in zip(
            meta_rows, adapted_texts, roof_counts, raw_idfs
        )
    ]
    tracker.finish(detail=f"loaded {len(records)} adapted IDFs")
    return records


def _select_backend(device: str) -> str:
    """Resolve requested simulation device string to ``'cuda'`` or ``'cpu_host'``."""
    req = device.strip().lower()
    if req not in ("auto", "cuda", "cpu"):
        raise ValueError(f"Unsupported --device {device!r}; use auto, cuda, or cpu")
    if req == "cpu":
        return "cpu_host"
    problem = card_tools.card_problem()
    if problem is None:
        return "cuda"
    if req == "cuda":
        raise InputError(f"CUDA + CuPy requested but unavailable: {problem}")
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


def _compiled_gain_totals(
    idf_text: str,
    stem: str,
    weather: WeatherSeries,
) -> tuple[float, float, str]:
    """Return yearly lighting kWh, equipment kWh, and any compile error."""
    try:
        item = _compile_one_general_building(
            idf_text,
            stem,
            [REPO_ROOT],
            weather,
            compute_shading=False,
            shading_device="cpu",
        )
    except Exception as exc:
        return float("nan"), float("nan"), f"{type(exc).__name__}: {exc}"
    lights = sum(float(np.sum(zd["lights_w_hr"])) for zd in item["zones"]) / 1000.0
    equip = sum(float(np.sum(zd["equip_w_hr"])) for zd in item["zones"]) / 1000.0
    return lights, equip, ""


def _split_electric_equipment(idf_text: str) -> dict[str, str]:
    """Split an IDF by electric-equipment end use.

    Args:
        idf_text: Adapted IDF text.

    Returns:
        IDF text per group. ``general`` holds end use ``General`` only; every
        other group present holds that group's electric equipment only.
    """
    objects = parse_expidf(idf_text)
    groups: list[str | None] = []
    for obj in objects:
        if obj.obj_type != "ELECTRICEQUIPMENT":
            groups.append(None)
            continue
        use = obj.fields[10].strip().casefold() if len(obj.fields) > 10 else ""
        if use in ("", "general"):
            groups.append("general")
        else:
            groups.append(SEPARATE_END_USES.get(use, "other_electric"))
    present = {g for g in groups if g is not None} - {"general"}
    if not present:
        return {"general": idf_text}
    return {
        name: "\n".join(
            ",".join([obj.raw_type, *obj.fields]) + ";"
            for obj, group in zip(objects, groups)
            if group is None or group == name
        )
        for name in ("general", *sorted(present))
    }


def _gate_gain_totals(
    idf_text: str,
    stem: str,
    weather: WeatherSeries,
) -> tuple[float, float, str, dict[str, float]]:
    """Return lighting, electric equipment without lifts, error and end uses."""
    variants = _split_electric_equipment(idf_text)
    lights, general, error = _compiled_gain_totals(variants["general"], stem, weather)
    separate = dict.fromkeys(SEPARATE_EQUIPMENT_GROUPS, 0.0)
    for name, text in variants.items():
        if name == "general" or error:
            continue
        _, separate[name], error = _compiled_gain_totals(text, stem, weather)
    compared = general + separate["electric_cooking"] + separate["other_electric"]
    return lights, compared, error, separate


def _gate_worker_task(
    task: tuple[str, str, str],
) -> tuple[float, float, str, dict[str, float]]:
    """Spawn-safe wrapper of ``_gate_gain_totals`` for one building."""
    idf_text, stem, epw_name = task
    return _gate_gain_totals(idf_text, stem, _WORKER_WEATHERS[epw_name])


def _run_input_gate(
    records: list[BuildingRecord],
    epw_paths: dict[str, Path],
    weather_cache: dict[str, WeatherSeries],
    out_dir: Path,
    *,
    max_workers: int,
    progress_path: Path | None = None,
    progress_mirror: Path | None = None,
) -> pd.DataFrame:
    """Compare compiled lighting and equipment with the adopted table.

    Equipment is all electric equipment except lifts; gas is not compared.
    Lifts, electric cooking and other electric end uses also get their own
    columns.

    A building passes when both yearly values are within ``GATE_TOLERANCE`` of
    the adopted ones. The gate passes when at least ``GATE_MIN_PASS_FRACTION``
    of the selection passes. Every building and every exception is written to
    ``out_dir``.

    Args:
        records: Selected buildings.
        epw_paths: Weather file path per EPW name.
        weather_cache: Loaded weather per EPW name.
        out_dir: Folder receiving the two gate CSV files.
        max_workers: Process count used to compile.
        progress_path: Progress heartbeat JSON path.
        progress_mirror: Optional mirror of the heartbeat.

    Returns:
        One row per building with compiled values, adopted values and reason.

    Raises:
        InputError: Fewer than the required share of buildings pass.
    """
    ref = pd.read_csv(
        GATE_REFERENCE_CSV,
        usecols=["cell", "osm_id", "lighting_eui_kwh_m2", "equipment_eui_kwh_m2"],
        dtype={"cell": str, "osm_id": str},
    ).set_index(["cell", "osm_id"])
    if not ref.index.is_unique:
        raise InputError(f"Duplicate buildings in {GATE_REFERENCE_CSV.name}")
    adopted = ref.to_dict("index")

    total = len(records)
    tracker = ProgressTracker(
        "input-gate",
        total,
        unit="buildings",
        status_path=progress_path,
        mirror_path=progress_mirror,
    )
    step_report = max(1, min(256, total // 4 if total >= 4 else 1))
    totals: list[tuple[float, float, str, dict[str, float]]] = []

    def _collect(results: Any) -> None:
        for idx, result in enumerate(results, start=1):
            totals.append(result)
            if idx % step_report == 0 and idx < total:
                tracker.update(idx, detail="compiling gains")

    if max_workers > 1 and total >= 8:
        with ProcessPoolExecutor(
            max_workers=min(max_workers, total),
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_init_compile_worker,
            initargs=({k: str(v) for k, v in epw_paths.items()}, {}, False, False),
        ) as pool:
            tasks = [(r.idf_text, r.stem, r.epw_name) for r in records]
            _collect(pool.map(_gate_worker_task, tasks, chunksize=4))
    else:
        _collect(
            _gate_gain_totals(r.idf_text, r.stem, weather_cache[r.epw_name])
            for r in records
        )

    rows: list[dict[str, object]] = []
    for rec, (lights_kwh, equip_kwh, error, separate) in zip(records, totals):
        area = max(rec.floor_area_m2, 1.0e-6)
        row: dict[str, object] = {
            "cell": rec.cell,
            "city": rec.city,
            "osm_id": rec.osm_id,
            "stem": rec.stem,
            "archetype_id": rec.archetype_id,
            "floor_area_m2": rec.floor_area_m2,
            "idf_source": rec.idf_source,
            "idf_sha256": rec.idf_sha256,
            "idf_file": rec.idf_file,
        }
        reasons: list[str] = [f"compile failed: {error}"] if error else []
        target = adopted.get((rec.cell, rec.osm_id))
        if target is None:
            reasons.append("absent from adopted table")
        for name, kwh in (("lighting", lights_kwh), ("equipment", equip_kwh)):
            compiled = kwh / area
            expected = (
                float(target[f"{name}_eui_kwh_m2"]) if target else float("nan")
            )
            row[f"compiled_{name}_eui_kwh_m2"] = compiled
            row[f"adopted_{name}_eui_kwh_m2"] = expected
            if error or target is None:
                continue
            if not abs(compiled - expected) <= GATE_TOLERANCE * abs(expected):
                change = (
                    f"{100.0 * (compiled / expected - 1.0):+.1f}%"
                    if expected
                    else "adopted is zero"
                )
                reasons.append(
                    f"{name} {change} (compiled {compiled:.2f}, "
                    f"adopted {expected:.2f} kWh/m2)"
                )
        for group in SEPARATE_EQUIPMENT_GROUPS:
            row[f"compiled_{group}_eui_kwh_m2"] = separate[group] / area
        row["passed"] = not reasons
        row["reason"] = "; ".join(reasons)
        row["population"] = total
        row["adopted_table"] = GATE_REFERENCE_CSV.name
        row["engine"] = ENGINE_STAMP
        row["vintage"] = VINTAGE_STAMP
        rows.append(row)

    gate_df = pd.DataFrame(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    gate_csv = out_dir / GATE_CSV_NAME
    gate_df.to_csv(gate_csv, index=False)
    exceptions = gate_df[~gate_df["passed"]]
    exceptions_csv = out_dir / GATE_EXCEPTIONS_CSV_NAME
    exceptions.to_csv(exceptions_csv, index=False)

    n_pass = total - len(exceptions)
    share = n_pass / total
    verdict = "PASS" if share >= GATE_MIN_PASS_FRACTION else "FAIL"
    tracker.finish(detail=f"gate {verdict} | {n_pass}/{total}")
    for source, group in gate_df.groupby("idf_source"):
        print(
            f"input gate [{source}]: {int(group['passed'].sum())} pass, "
            f"{int((~group['passed']).sum())} fail of {len(group)}",
            flush=True,
        )
    for exc_row in exceptions.itertuples(index=False):
        print(
            f"  exception {exc_row.cell}:{exc_row.osm_id} [{exc_row.idf_source}] "
            f"{exc_row.reason}",
            flush=True,
        )
    summary = (
        f"input gate {verdict}: {n_pass} of {total} buildings ({100.0 * share:.1f}%) "
        f"within {100.0 * GATE_TOLERANCE:.0f}% on lighting and equipment, "
        f"required {100.0 * GATE_MIN_PASS_FRACTION:.0f}% -> {gate_csv}, "
        f"{exceptions_csv}"
    )
    if verdict == "FAIL":
        raise InputError(summary)
    print(summary, flush=True)
    return gate_df


def run_check_inputs(args: argparse.Namespace) -> None:
    """Run only the input gate on the selected buildings; no simulation."""
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    status_path, mirror_path = _resolve_progress_paths(args, out_dir)
    eff_workers = max(1, int(args.workers))
    records = _load_adopted_buildings(
        args.cells if args.cells else None,
        args.max_buildings,
        idf_root=Path(args.idf_root) if args.idf_root else None,
        idf_source=args.idf_source,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
        expose_roofs=args.expose_roofs,
    )
    if not records:
        raise ValueError("No buildings matched the requested cells/filter")
    _write_roof_report(out_dir, records, args.expose_roofs)
    epw_paths = _resolve_epw_paths(
        [r.epw_name for r in records],
        [Path(d) for d in (args.weather_dir or [])],
    )
    weather_cache = {
        name: load_epw_weather(path, steps_per_hour=6)
        for name, path in epw_paths.items()
    }
    _run_input_gate(
        records,
        epw_paths,
        weather_cache,
        out_dir,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
    )


def _run_batch_sim(
    batch: GeneralBatch,
    site_weathers: list[WeatherSeries],
    backend: str,
    *,
    max_workers: int,
    record_zone_temp: bool = False,
) -> tuple[GeneralSimResult, np.ndarray, np.ndarray, np.ndarray]:
    """Execute one packed ``GeneralBatch`` on CUDA GPU or multi-threaded CPU host."""
    if backend == "cuda":
        res = run_general_cuda(
            batch,
            site_weathers,
            record_zone_temp=record_zone_temp,
            zone_parallel=True,
        )
    else:
        res = run_general_host(
            batch,
            site_weathers,
            record_zone_temp=record_zone_temp,
            max_workers=max_workers,
        )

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


def _hvac_covered(res: GeneralSimResult, b_idx: int) -> bool:
    """True when every conditioned zone of the building has a simulated HVAC system."""
    flags = getattr(res, "bldg_hvac_covered", None)
    return bool(flags is not None and flags[b_idx])


def _zone_ranges(compiled: list[dict[str, Any]]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    cursor = 0
    for comp in compiled:
        nz = len(comp["zones"])
        ranges.append((cursor, cursor + nz))
        cursor += nz
    return ranges


def _convert_building_hourly_and_annual(
    rec: BuildingRecord,
    b_idx: int,
    res: GeneralSimResult,
    lights_kwh_hr: np.ndarray,
    equip_kwh_hr: np.ndarray,
    gas_equip_kwh_hr: np.ndarray,
    cop_table: dict[str, dict[str, object]],
    *,
    raw_idf_text: str | None = None,
    z_start: int = 0,
    z_end: int = 0,
    weather_hr: WeatherSeries | None = None,
    sim_sph: int = 6,
) -> tuple[dict[str, object], dict[str, np.ndarray]]:
    """Convert simulated thermal loads and gains to metered energy and GWP."""
    if weather_hr is None:
        raise ValueError("weather_hr is required to compute complete building energy")
    raw_text = rec.raw_idf_text if raw_idf_text is None else raw_idf_text
    area, covered, hvac, other, oe, total_eui = _case_energy_from_sim(
        rec.archetype_id,
        rec.floor_area_m2,
        raw_text,
        b_idx,
        z_start,
        z_end,
        res,
        weather_hr,
        cop_table,
        sim_sph=sim_sph,
        cop_fallback=True,
        stem=f"{rec.cell}:{rec.stem}",
    )
    heat_th_hr = hvac["heat_th_hr"]
    cool_th_hr = hvac["cool_th_hr"]
    fan_hr = hvac["fan_hr"]
    pump_hr = hvac["pump_hr"]
    cool_elec_hr = hvac["cool_elec_hr"]
    heat_elec_hr = hvac["heat_elec_hr"]
    heat_gas_hr = hvac["heat_gas_hr"]

    lights_kwh = other.lighting_elec_kwh
    equip_kwh = other.equipment_elec_kwh
    gas_eq_kwh = other.cooking_gas_kwh
    district_kwh = other.non_hvac_district_kwh

    if hvac["zone_temp_nonfinite"] or not np.isfinite(total_eui):
        heat_gas_kwh = float("nan")
        heat_elec_kwh = float("nan")
        cool_elec_kwh = float("nan")
        fans_kwh = float("nan")
        pumps_kwh = float("nan")
        elec_kwh = float("nan")
        gas_kwh = float("nan")
        total_kwh = float("nan")
        total_eui = float("nan")
        gwp_total_kg = float("nan")
    else:
        heat_gas_kwh = float(np.sum(heat_gas_hr))
        heat_elec_kwh = float(np.sum(heat_elec_hr))
        cool_elec_kwh = float(np.sum(cool_elec_hr))
        fans_kwh = float(np.sum(fan_hr))
        pumps_kwh = float(np.sum(pump_hr))
        elec_kwh = (
            heat_elec_kwh + cool_elec_kwh + fans_kwh + pumps_kwh + other.non_hvac_elec_kwh
        )
        gas_kwh = heat_gas_kwh + other.non_hvac_gas_kwh
        total_kwh = total_eui * area

        state = CITY_TO_STATE[rec.city]
        gwp_row = compute_gwp(
            {
                "heating_eui_kwh_m2": heat_gas_kwh / area,
                "cooling_eui_kwh_m2": cool_elec_kwh / area,
                "fans_eui_kwh_m2": hvac["fans_eui"],
                "pumps_eui_kwh_m2": hvac["pumps_eui"],
                "lighting_eui_kwh_m2": oe["lighting_eui_kwh_m2"],
                "equipment_eui_kwh_m2": oe["equipment_eui_kwh_m2"] + heat_elec_kwh / area,
                "dhw_gas_eui_kwh_m2": oe["dhw_gas_eui_kwh_m2"],
                "dhw_elec_eui_kwh_m2": oe["dhw_elec_eui_kwh_m2"],
                "dhw_district_eui_kwh_m2": oe["dhw_district_eui_kwh_m2"],
                "cooking_eui_kwh_m2": oe["cooking_eui_kwh_m2"],
                "refrigeration_eui_kwh_m2": oe["refrigeration_eui_kwh_m2"],
                "elevators_eui_kwh_m2": oe["elevators_eui_kwh_m2"],
                "exterior_lighting_eui_kwh_m2": oe["exterior_lighting_eui_kwh_m2"],
                "exterior_equipment_eui_kwh_m2": oe["exterior_equipment_eui_kwh_m2"],
                "humidification_eui_kwh_m2": oe["humidification_eui_kwh_m2"],
                "heat_recovery_eui_kwh_m2": oe["heat_recovery_eui_kwh_m2"],
                "generators_eui_kwh_m2": oe["generators_eui_kwh_m2"],
            },
            state,
        )
        gwp_total_kg = float(gwp_row["gwp_total_kgco2_m2"]) * area

    elec_hr = (
        fan_hr
        + pump_hr
        + cool_elec_hr
        + heat_elec_hr
        + other.hourly_lighting_elec_kwh
        + other.hourly_equipment_elec_kwh
        + other.hourly_dhw_elec_kwh
        + other.hourly_elevators_elec_kwh
        + other.hourly_refrigeration_elec_kwh
        + other.hourly_exterior_lighting_elec_kwh
    )
    gas_hr = (
        heat_gas_hr
        + other.hourly_cooking_gas_kwh
        + other.hourly_dhw_gas_kwh
    )

    summary_row: dict[str, object] = {
        "cell": rec.cell,
        "city": rec.city,
        "osm_id": rec.osm_id,
        "stem": rec.stem,
        "archetype_id": rec.archetype_id,
        "floor_area_m2": rec.floor_area_m2,
        "idf_source": rec.idf_source,
        "idf_sha256": rec.idf_sha256,
        "idf_file": rec.idf_file,
        "heating_thermal_kwh": float(np.sum(heat_th_hr)),
        "cooling_thermal_kwh": float(np.sum(cool_th_hr)),
        "heating_metered_kwh": heat_gas_kwh + heat_elec_kwh,
        "cooling_metered_kwh": cool_elec_kwh,
        "fan_kwh": fans_kwh,
        "pump_kwh": pumps_kwh,
        "hvac_status": "covered" if covered else "not_covered_fixed_table",
        "lighting_kwh": lights_kwh,
        "equipment_kwh": equip_kwh,
        "gas_equipment_kwh": gas_eq_kwh,
        "dhw_kwh": other.dhw_kwh,
        "refrigeration_kwh": other.refrigeration_kwh,
        "elevators_kwh": other.elevators_elec_kwh,
        "exterior_lighting_kwh": other.exterior_lighting_elec_kwh,
        "exterior_equipment_kwh": (
            other.exterior_equipment_elec_kwh
            + other.exterior_equipment_gas_kwh
            + other.exterior_equipment_other_kwh
        ),
        "district_kwh": district_kwh,
        "electricity_kwh": elec_kwh,
        "gas_kwh": gas_kwh,
        "total_kwh": total_kwh,
        "total_eui_kwh_m2": total_eui,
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
        idf_root=Path(args.idf_root) if args.idf_root else None,
        idf_source=args.idf_source,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
        expose_roofs=args.expose_roofs,
    )
    if not records:
        raise ValueError("No buildings matched the requested cells/filter")
    _write_roof_report(out_dir, records, args.expose_roofs)

    epw_paths = _resolve_epw_paths(
        [r.epw_name for r in records],
        [Path(d) for d in (args.weather_dir or [])],
    )
    weather_cache = {
        name: load_epw_weather(path, steps_per_hour=6)
        for name, path in epw_paths.items()
    }
    weather_1 = {
        name: load_epw_weather(path, steps_per_hour=1)
        for name, path in epw_paths.items()
    }
    _run_input_gate(
        records,
        epw_paths,
        weather_cache,
        out_dir,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
    )
    backend = _select_backend(args.device)
    cop_table = _load_cop_table()

    bldg_rows: list[dict[str, object]] = []
    city_hourly: dict[str, dict[str, np.ndarray]] = {}
    city_counts: dict[str, int] = {}
    city_out: dict[str, int] = {}
    city_sources: dict[str, set[str]] = {}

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
                vav_ep_coil_tolerance=args.vav_coil_tolerance,
            )
            res, l_hr, e_hr, g_hr = _run_batch_sim(
                batch,
                site_weathers,
                backend,
                max_workers=eff_workers,
                record_zone_temp=True,
            )
            zone_ranges = _zone_ranges(compiled)
            for idx, rec in enumerate(chunk):
                z0, z1 = zone_ranges[idx]
                srow, hdict = _convert_building_hourly_and_annual(
                    rec,
                    idx,
                    res,
                    l_hr,
                    e_hr,
                    g_hr,
                    cop_table,
                    raw_idf_text=rec.raw_idf_text,
                    z_start=z0,
                    z_end=z1,
                    weather_hr=weather_1[rec.epw_name],
                    sim_sph=weather_cache[rec.epw_name].steps_per_hour,
                )
                bldg_rows.append(srow)
                city_counts[rec.city] = city_counts.get(rec.city, 0) + 1
                city_out[rec.city] = city_out.get(rec.city, 0) + int(srow["hvac_status"] != "covered")
                city_sources.setdefault(rec.city, set()).add(rec.idf_source)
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
                        "not_covered_buildings": city_out[city],
                        "idf_source": _source_label(city_sources[city]),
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


def _run_signature(
    records: list[BuildingRecord],
    campaign_cells: list[Any],
    measure_specs: dict[str, object],
    epw_paths: dict[str, Path],
    *,
    backend: str,
    shading: bool,
    expose_roofs: bool = True,
) -> dict[str, object]:
    """Describe what a partial per-building file was computed from."""
    measures = json.dumps(measure_specs, sort_keys=True, default=str)
    return {
        "building list": [f"{r.cell}:{r.osm_id}" for r in records],
        "file hashes": [r.idf_sha256 for r in records],
        "weather file hashes": {
            name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in sorted(epw_paths.items())
        },
        "scenarios": [[c.name, list(c.measure_ids)] for c in campaign_cells],
        "measure settings": hashlib.sha256(measures.encode("utf-8")).hexdigest(),
        "engine": ENGINE_STAMP,
        "vintage": VINTAGE_STAMP,
        "backend": backend,
        "shading": shading,
        "roof exposure": expose_roofs,
    }


def _completed_rows(
    partial: Path,
    batches: list[list[BuildingRecord]],
    scenario_names: list[str],
) -> tuple[str, list[str], int]:
    """Read the leading complete batches of a partial per-building file.

    Args:
        partial: Partial per-building file of an interrupted run.
        batches: Building batches of the current run.
        scenario_names: Scenario names in run order.

    Returns:
        ``(header_line, kept_row_lines, number_of_complete_batches)``. A batch
        counts only when every building has a whole row for every scenario.
    """
    text = partial.read_text(encoding="utf-8")
    lines = text[: text.rfind("\n") + 1].split("\n")[:-1]
    if not lines:
        return "", [], 0
    columns = next(csv.reader(lines[:1]))
    rows: dict[tuple[str, str, str], str] = {}
    for line in lines[1:]:
        values = next(csv.reader([line]))
        if len(values) != len(columns):
            continue
        row = dict(zip(columns, values))
        rows[(row["cell"], row["osm_id"], row["scenario_cell"])] = line

    kept: list[str] = []
    n_done = 0
    for chunk in batches:
        keys = [(r.cell, r.osm_id, name) for name in scenario_names for r in chunk]
        if not all(key in rows for key in keys):
            break
        kept.extend(rows[key] for key in keys)
        n_done += 1
    return lines[0], kept, n_done


def _write_durably(path: Path, text: str, mode: str) -> None:
    """Write or append text and force it to disk."""
    with path.open(mode, encoding="utf-8", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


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
        idf_root=Path(args.idf_root) if args.idf_root else None,
        idf_source=args.idf_source,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
        expose_roofs=args.expose_roofs,
    )
    if not records:
        raise ValueError("No buildings matched the requested cells/filter")
    _write_roof_report(out_dir, records, args.expose_roofs)

    epw_paths = _resolve_epw_paths(
        [r.epw_name for r in records],
        [Path(d) for d in (args.weather_dir or [])],
    )
    weather_cache = {
        name: load_epw_weather(path, steps_per_hour=6)
        for name, path in epw_paths.items()
    }
    weather_1 = {
        name: load_epw_weather(path, steps_per_hour=1)
        for name, path in epw_paths.items()
    }
    _run_input_gate(
        records,
        epw_paths,
        weather_cache,
        out_dir,
        max_workers=eff_workers,
        progress_path=status_path,
        progress_mirror=mirror_path,
    )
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

    scenario_names = [c.name for c in campaign_cells]
    batches = [
        records[start : start + batch_size]
        for start in range(0, len(records), batch_size)
    ]
    final_csv = out_dir / RETROFIT_BUILDINGS_CSV_NAME
    partial_csv = out_dir / f"{RETROFIT_BUILDINGS_CSV_NAME}.partial"
    manifest_path = out_dir / f"{partial_csv.name}.json"
    signature = _run_signature(
        records,
        campaign_cells,
        measure_specs,
        epw_paths,
        backend=backend,
        shading=not args.no_shading,
        expose_roofs=args.expose_roofs,
    )
    header = ""
    kept_lines: list[str] = []
    n_done = 0
    if args.resume and partial_csv.is_file():
        if not manifest_path.is_file():
            raise InputError(f"--resume refused: {manifest_path} is missing")
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        differing = [k for k, v in signature.items() if previous.get(k) != v]
        if differing:
            raise InputError(
                f"--resume refused: {', '.join(differing)} differ from the run that "
                f"wrote {partial_csv}"
            )
        header, kept_lines, n_done = _completed_rows(
            partial_csv, batches, scenario_names
        )
        print(
            f"resume: {n_done} of {n_batches} batches already complete in "
            f"{partial_csv}",
            flush=True,
        )
    if header:
        tmp_path = out_dir / f"{partial_csv.name}.tmp"
        _write_durably(tmp_path, "".join(f"{x}\n" for x in [header, *kept_lines]), "w")
        os.replace(tmp_path, partial_csv)
    else:
        partial_csv.unlink(missing_ok=True)
        _write_durably(manifest_path, json.dumps(signature), "w")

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

    runs_done = sum(len(c) for c in batches[:n_done]) * len(campaign_cells)
    if runs_done:
        tracker.update(runs_done, detail=f"resumed after batch {n_done}/{n_batches}")
    try:
        for b_num, chunk in enumerate(batches[n_done:], start=n_done + 1):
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
                vav_ep_coil_tolerance=args.vav_coil_tolerance,
            )

            # 1. Baseline simulation for this chunk
            res_b, l_b, e_b, g_b = _run_batch_sim(
                base_batch,
                site_weathers,
                backend,
                max_workers=eff_workers,
                record_zone_temp=True,
            )
            zone_ranges = _zone_ranges(compiled)
            chunk_baseline_rows: list[dict[str, object]] = [
                _convert_building_hourly_and_annual(
                    rec,
                    idx,
                    res_b,
                    l_b,
                    e_b,
                    g_b,
                    cop_table,
                    raw_idf_text=rec.raw_idf_text,
                    z_start=zone_ranges[idx][0],
                    z_end=zone_ranges[idx][1],
                    weather_hr=weather_1[rec.epw_name],
                    sim_sph=weather_cache[rec.epw_name].steps_per_hour,
                )[0]
                for idx, rec in enumerate(chunk)
            ]
            batch_rows: list[dict[str, object]] = [
                {
                    "scenario_cell": "baseline",
                    "changed": "false",
                    "population": len(records),
                    **row,
                }
                for row in chunk_baseline_rows
            ]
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
                            vav_ep_coil_tolerance=args.vav_coil_tolerance,
                        )
                        sub_patched, _ = apply_scenario_patch_to_batch(
                            sub_base, sub_deltas, scell.measure_ids
                        )
                        res_s, l_s, e_s, g_s = _run_batch_sim(
                            sub_patched,
                            sub_sw,
                            backend,
                            max_workers=eff_workers,
                            record_zone_temp=True,
                        )
                        sub_ranges = _zone_ranges(sub_comp)
                        for local_i, orig_i in enumerate(changed_idx):
                            cell_raw, _ = apply_retrofit_measures_to_idf_text(
                                chunk[orig_i].raw_idf_text,
                                scell.measure_ids,
                                chunk[orig_i].archetype_id,
                                measure_specs,
                            )
                            cell_chunk_rows[orig_i] = (
                                _convert_building_hourly_and_annual(
                                    chunk[orig_i],
                                    local_i,
                                    res_s,
                                    l_s,
                                    e_s,
                                    g_s,
                                    cop_table,
                                    raw_idf_text=cell_raw,
                                    z_start=sub_ranges[local_i][0],
                                    z_end=sub_ranges[local_i][1],
                                    weather_hr=weather_1[chunk[orig_i].epw_name],
                                    sim_sph=weather_cache[
                                        chunk[orig_i].epw_name
                                    ].steps_per_hour,
                                )[0]
                            )
                    else:
                        res_s, l_s, e_s, g_s = _run_batch_sim(
                            patched_batch,
                            site_weathers,
                            backend,
                            max_workers=eff_workers,
                            record_zone_temp=True,
                        )
                        for orig_i in changed_idx:
                            cell_raw, _ = apply_retrofit_measures_to_idf_text(
                                chunk[orig_i].raw_idf_text,
                                scell.measure_ids,
                                chunk[orig_i].archetype_id,
                                measure_specs,
                            )
                            cell_chunk_rows[orig_i] = (
                                _convert_building_hourly_and_annual(
                                    chunk[orig_i],
                                    orig_i,
                                    res_s,
                                    l_s,
                                    e_s,
                                    g_s,
                                    cop_table,
                                    raw_idf_text=cell_raw,
                                    z_start=zone_ranges[orig_i][0],
                                    z_end=zone_ranges[orig_i][1],
                                    weather_hr=weather_1[chunk[orig_i].epw_name],
                                    sim_sph=weather_cache[
                                        chunk[orig_i].epw_name
                                    ].steps_per_hour,
                                )[0]
                            )

                changed_set = set(changed_idx)
                batch_rows.extend(
                    {
                        "scenario_cell": scell.name,
                        "changed": "true" if idx in changed_set else "false",
                        "population": len(records),
                        **row,
                    }
                    for idx, row in enumerate(cell_chunk_rows)
                )
                runs_done += len(chunk)
                tracker.update(
                    runs_done,
                    detail=(
                        f"batch {b_num}/{n_batches} | {scell.name} "
                        f"(changed={len(changed_idx)}/{len(chunk)})"
                    ),
                )

            _write_durably(
                partial_csv,
                pd.DataFrame(batch_rows).to_csv(
                    index=False,
                    header=not partial_csv.is_file(),
                    lineterminator="\n",
                ),
                "a",
            )
    finally:
        if pool is not None:
            pool.shutdown(wait=True)

    summary_rows: list[dict[str, object]] = []
    table = pd.read_csv(
        partial_csv,
        dtype={"cell": str, "osm_id": str, "stem": str},
    )
    base_df = table[table["scenario_cell"] == "baseline"]

    def _agg_scope(
        df: pd.DataFrame, base_sub: pd.DataFrame, scope: str, cell_name: str
    ) -> dict[str, object]:
        out_rows = df["hvac_status"] != "covered"
        n_out = int(out_rows.sum())
        area_out = float(df.loc[out_rows, "floor_area_m2"].sum())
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
            "not_covered_buildings": n_out,
            "not_covered_floor_area_m2": area_out,
            "buildings_changed": int(df["changed"].sum()),
            "pooled_eui_kwh_m2": eui,
            "carbon_t": carb_t,
            "saving_kwh_m2": sav_eui,
            "saving_pct": sav_pct,
            "carbon_saved_t": b_carb_t - carb_t,
            "idf_source": _source_label(df["idf_source"]),
            "backend": backend,
            "engine": ENGINE_STAMP,
            "vintage": VINTAGE_STAMP,
        }

    for scell in campaign_cells:
        cdf = table[table["scenario_cell"] == scell.name]
        for city in sorted(cdf["city"].unique()):
            c_sub = cdf[cdf["city"] == city]
            b_sub = base_df[base_df["city"] == city]
            summary_rows.append(_agg_scope(c_sub, b_sub, city, scell.name))
        summary_rows.append(_agg_scope(cdf, base_df, "fleet", scell.name))

    out_csv = out_dir / "us_gpusim_retrofit_carbon.csv"
    pd.DataFrame(summary_rows).to_csv(out_csv, index=False)
    os.replace(partial_csv, final_csv)
    manifest_path.unlink(missing_ok=True)
    elapsed = time.perf_counter() - t0
    tracker.finish(detail=f"backend={backend} | elapsed={elapsed:.1f}s")
    print(
        f"retrofit-scenarios done: {len(records)} buildings x {len(campaign_cells)} "
        f"cells, backend={backend}, elapsed={elapsed:.2f}s -> {out_csv}",
        flush=True,
    )


_SOURCE_IDF_DIRS: dict[str, str] = {
    "base": "t07_resim_2026-09-09",
    "open35": "open35_resim_2026-09-30_full",
    "open38": "open38_fix_rerun_2026-09-30_full",
}


def _resolve_physics_idf(
    stem: str, city: str, source: str, idf_root: Path
) -> Path:
    """Resolve raw IDF path for a key row under ``idf_root``."""
    direct_root = idf_root / f"{stem}.idf"
    if direct_root.is_file():
        return direct_root
    src_dir = _SOURCE_IDF_DIRS.get(source)
    if src_dir is not None:
        idfs_dir = idf_root / src_dir / "idfs"
        cand = idfs_dir / f"{stem}.idf"
        if cand.is_file():
            return cand
        hits = sorted(idfs_dir.glob(f"*__{city}_*__{stem}.idf"))
        if len(hits) > 1:
            auto_hits = [h for h in hits if h.name.startswith("auto__")]
            if auto_hits:
                hits = auto_hits
        if len(hits) == 1:
            return hits[0]
    raise FileNotFoundError(
        f"Missing IDF for stem={stem!r}, city={city!r}, source={source!r} "
        f"under {idf_root}"
    )


def _run_batch_with_temps(
    batch: GeneralBatch,
    site_weathers: list[WeatherSeries],
    backend: str,
    *,
    max_workers: int,
) -> GeneralSimResult:
    """Run one packed ``GeneralBatch`` while recording zone temperatures."""
    if backend == "cuda":
        return run_general_cuda(
            batch, site_weathers, record_zone_temp=True, zone_parallel=True
        )
    return run_general_host(
        batch, site_weathers, record_zone_temp=True, max_workers=max_workers
    )


def _zone_hourly_temps(
    res: GeneralSimResult, z_start: int, z_end: int, sph: int
) -> dict[str, np.ndarray]:
    """Extract hourly mean air temperature C per zone from a ``GeneralSimResult``."""
    if res.zone_mean_air_temp_c is None:
        return {}
    out: dict[str, np.ndarray] = {}
    for zi in range(z_start, z_end):
        arr = np.asarray(res.zone_mean_air_temp_c[zi], dtype=np.float64)
        if arr.size > 8760 and arr.size % 8760 == 0:
            hr = arr.reshape(8760, arr.size // 8760).mean(axis=1)
        elif arr.size == 8760:
            hr = arr
        elif sph > 1 and arr.size == 8760 * sph:
            hr = arr.reshape(8760, sph).mean(axis=1)
        else:
            hr = np.resize(arr, 8760)
        out[res.zone_names[zi]] = hr
    return out


def _total_eui_kwh_m2(
    heating_eui: float,
    cooling_eui: float,
    fans_eui: float,
    pumps_eui: float,
    oe: dict[str, float],
) -> float:
    return (
        heating_eui
        + cooling_eui
        + fans_eui
        + pumps_eui
        + oe["lighting_eui_kwh_m2"]
        + oe["equipment_eui_kwh_m2"]
        + oe["dhw_eui_kwh_m2"]
        + oe["cooking_eui_kwh_m2"]
        + oe["refrigeration_eui_kwh_m2"]
        + oe["elevators_eui_kwh_m2"]
        + oe["exterior_lighting_eui_kwh_m2"]
        + oe["exterior_equipment_eui_kwh_m2"]
        + oe["humidification_eui_kwh_m2"]
        + oe["heat_recovery_eui_kwh_m2"]
        + oe["generators_eui_kwh_m2"]
    )


def _case_energy_from_sim(
    archetype: str,
    floor_area_m2: float,
    raw_idf_text: str,
    b_idx: int,
    z_start: int,
    z_end: int,
    res: GeneralSimResult,
    weather_hr: WeatherSeries,
    cop_table: dict[str, dict[str, object]],
    *,
    sim_sph: int = 6,
    cop_fallback: bool = False,
    stem: str = "",
) -> tuple[float, bool, dict[str, Any], Any, dict[str, float], float]:
    area = max(float(floor_area_m2), 1.0e-6)
    covered = _hvac_covered(res, b_idx)
    unconverged = getattr(res, "unconverged_steps", None)
    unconv_n = 0
    label = stem or f"building[{b_idx}]"
    if unconverged is not None and b_idx < len(unconverged) and int(unconverged[b_idx]) > 0:
        unconv_n = int(unconverged[b_idx])
        print(f"WARNING {label}: unconverged_steps={unconv_n}", flush=True)
    heat_th_hr = res.hourly_heating_j[b_idx] / 3.6e6
    cool_th_hr = (
        res.hourly_cooling_j[b_idx] / 3.6e6
        if res.hourly_cooling_j is not None
        else np.zeros(8760, dtype=np.float64)
    )
    if covered:
        fan_hr = res.hourly_fan_j[b_idx] / 3.6e6
        cool_elec_hr = res.hourly_cooling_elec_j[b_idx] / 3.6e6
        heat_elec_hr = res.hourly_heating_elec_j[b_idx] / 3.6e6
        heat_gas_hr = res.hourly_heating_gas_j[b_idx] / 3.6e6
        pump_hr = res.hourly_pump_j[b_idx] / 3.6e6
        heating_j = res.hourly_heating_elec_j[b_idx] + res.hourly_heating_gas_j[b_idx]
        heating_eui = float(np.sum(heating_j)) / 3.6e6 / area
        cooling_eui = float(np.sum(res.hourly_cooling_elec_j[b_idx])) / 3.6e6 / area
        fans_eui = float(np.sum(res.hourly_fan_j[b_idx])) / 3.6e6 / area
        pumps_eui = float(np.sum(res.hourly_pump_j[b_idx])) / 3.6e6 / area
        tower_eui = float(np.sum(res.hourly_tower_j[b_idx])) / 3.6e6 / area
    elif cop_fallback:
        entry = cop_table.get(archetype, cop_table["OpenUBEMUnknown"])
        cool_cop = float(entry.get("cooling_cop") or 3.0)
        raw_eff = entry.get("heating_efficiency")
        htg_eff = float(raw_eff) if raw_eff is not None else 0.8
        fan_hr = np.zeros(8760, dtype=np.float64)
        pump_hr = np.zeros(8760, dtype=np.float64)
        cool_elec_hr = cool_th_hr / max(cool_cop, 1.0e-6)
        if str(entry.get("heating_coil_type") or "Gas") == "Electric":
            heat_elec_hr = heat_th_hr / max(htg_eff, 1.0e-6)
            heat_gas_hr = np.zeros(8760, dtype=np.float64)
        else:
            heat_elec_hr = np.zeros(8760, dtype=np.float64)
            heat_gas_hr = heat_th_hr / max(htg_eff, 1.0e-6)
        heating_eui = float(np.sum(heat_elec_hr + heat_gas_hr)) / area
        cooling_eui = float(np.sum(cool_elec_hr)) / area
        fans_eui = 0.0
        pumps_eui = 0.0
        tower_eui = 0.0
    else:
        fan_hr = np.zeros(8760, dtype=np.float64)
        pump_hr = np.zeros(8760, dtype=np.float64)
        cool_elec_hr = np.zeros(8760, dtype=np.float64)
        heat_elec_hr = np.zeros(8760, dtype=np.float64)
        heat_gas_hr = np.zeros(8760, dtype=np.float64)
        heating_eui = cooling_eui = fans_eui = pumps_eui = tower_eui = float("nan")

    z_temps = _zone_hourly_temps(res, z_start, z_end, sim_sph)
    zone_temp_nonfinite = any(
        not bool(np.all(np.isfinite(arr))) for arr in z_temps.values()
    )
    if (
        not zone_temp_nonfinite
        and res.zone_mean_air_temp_c is not None
        and z_end > z_start
    ):
        raw_slice = np.asarray(
            res.zone_mean_air_temp_c[z_start:z_end], dtype=np.float64
        )
        if not bool(np.all(np.isfinite(raw_slice))):
            zone_temp_nonfinite = True
    z_rh = None
    if res.zone_case_rh_pct is not None:
        z_rh = {
            res.zone_names[zi]: np.asarray(res.zone_case_rh_pct[zi], dtype=np.float64)
            for zi in range(z_start, z_end)
            if np.isfinite(res.zone_case_rh_pct[zi]).all()
        } or None
    other = compute_other_energy(
        raw_idf_text, weather_hr, zone_temps_c=z_temps, zone_rh_pct=z_rh
    )
    oe = other.to_eui_dict(area)
    total_eui = _total_eui_kwh_m2(heating_eui, cooling_eui, fans_eui, pumps_eui, oe)
    hvac_eui_nonfinite = (covered or cop_fallback) and any(
        not np.isfinite(v)
        for v in (heating_eui, cooling_eui, fans_eui, pumps_eui, tower_eui)
    )
    oe_nonfinite = any(not np.isfinite(v) for v in oe.values())
    if zone_temp_nonfinite:
        print(f"WARNING {label}: non-finite zone temperature", flush=True)
        heating_eui = cooling_eui = fans_eui = pumps_eui = tower_eui = float("nan")
        total_eui = float("nan")
    elif hvac_eui_nonfinite or oe_nonfinite or not np.isfinite(total_eui):
        if covered or cop_fallback:
            print(f"WARNING {label}: non-finite result", flush=True)
        total_eui = float("nan")
    reasons: list[str] = []
    if zone_temp_nonfinite:
        reasons.append("non-finite zone temperature")
    elif (covered or cop_fallback) and (
        hvac_eui_nonfinite or oe_nonfinite or not np.isfinite(total_eui)
    ):
        reasons.append("non-finite result")
    if unconv_n > 0 and reasons:
        reasons.append(f"unconverged_steps={unconv_n}")
    non_finite_reason = "; ".join(reasons)
    hvac = {
        "heat_th_hr": heat_th_hr,
        "cool_th_hr": cool_th_hr,
        "fan_hr": fan_hr,
        "pump_hr": pump_hr,
        "cool_elec_hr": cool_elec_hr,
        "heat_elec_hr": heat_elec_hr,
        "heat_gas_hr": heat_gas_hr,
        "heating_eui": heating_eui,
        "cooling_eui": cooling_eui,
        "fans_eui": fans_eui,
        "pumps_eui": pumps_eui,
        "tower_eui": tower_eui,
        "zone_temp_nonfinite": zone_temp_nonfinite,
        "unconverged_steps": unconv_n,
        "non_finite_reason": non_finite_reason,
    }
    return area, covered, hvac, other, oe, total_eui


def _case_row_from_sim(
    cell_name: str,
    stem: str,
    archetype: str,
    system_type: str,
    city: str,
    floor_area_m2: float,
    raw_idf_text: str,
    b_idx: int,
    z_start: int,
    z_end: int,
    res: GeneralSimResult,
    weather_hr: WeatherSeries,
    cop_table: dict[str, dict[str, object]],
    sim_sph: int = 6,
) -> dict[str, object]:
    """Build one ``check-physics`` output row with the key's end-use names."""
    _, covered, hvac, _, oe, total_eui = _case_energy_from_sim(
        archetype,
        floor_area_m2,
        raw_idf_text,
        b_idx,
        z_start,
        z_end,
        res,
        weather_hr,
        cop_table,
        sim_sph=sim_sph,
        cop_fallback=False,
        stem=f"{cell_name}:{stem}" if cell_name else stem,
    )
    heating_eui = hvac["heating_eui"]
    cooling_eui = hvac["cooling_eui"]
    fans_eui = hvac["fans_eui"]
    pumps_eui = hvac["pumps_eui"]
    tower_eui = hvac["tower_eui"]
    return {
        "cell": cell_name,
        "stem": stem,
        "archetype": archetype,
        "system_type": system_type,
        "hvac_covered": covered,
        "city": city,
        "floor_area_m2": floor_area_m2,
        "total_eui_kwh_m2": total_eui,
        "heating_eui_kwh_m2": heating_eui,
        "cooling_eui_kwh_m2": cooling_eui,
        "fans_eui_kwh_m2": fans_eui,
        "pumps_eui_kwh_m2": pumps_eui,
        "tower_eui_kwh_m2": tower_eui,
        "heat_rejection_eui_kwh_m2": oe["heat_rejection_eui_kwh_m2"],
        "lighting_eui_kwh_m2": oe["lighting_eui_kwh_m2"],
        "equipment_eui_kwh_m2": oe["equipment_eui_kwh_m2"],
        "dhw_eui_kwh_m2": oe["dhw_eui_kwh_m2"],
        "dhw_elec_eui_kwh_m2": oe["dhw_elec_eui_kwh_m2"],
        "dhw_gas_eui_kwh_m2": oe["dhw_gas_eui_kwh_m2"],
        "dhw_district_eui_kwh_m2": oe["dhw_district_eui_kwh_m2"],
        "cooking_eui_kwh_m2": oe["cooking_eui_kwh_m2"],
        "cooking_elec_eui_kwh_m2": oe["cooking_elec_eui_kwh_m2"],
        "refrigeration_eui_kwh_m2": oe["refrigeration_eui_kwh_m2"],
        "refrigeration_lumped_eui_kwh_m2": oe["refrigeration_lumped_eui_kwh_m2"],
        "elevators_eui_kwh_m2": oe["elevators_eui_kwh_m2"],
        "exterior_lighting_eui_kwh_m2": oe["exterior_lighting_eui_kwh_m2"],
        "exterior_equipment_eui_kwh_m2": oe["exterior_equipment_eui_kwh_m2"],
        "_zone_temp_nonfinite": bool(hvac["zone_temp_nonfinite"]),
        "_unconverged_steps": int(hvac["unconverged_steps"]),
        "_non_finite_reason": hvac["non_finite_reason"],
    }


CASE_COLUMNS: list[str] = [
    "cell",
    "stem",
    "archetype",
    "system_type",
    "hvac_covered",
    "city",
    "floor_area_m2",
    *KEY_EUI_COLUMNS,
    "tower_eui_kwh_m2",
    "dhw_eui_kwh_m2",
    "dhw_elec_eui_kwh_m2",
    "dhw_gas_eui_kwh_m2",
    "dhw_district_eui_kwh_m2",
    "cooking_eui_kwh_m2",
    "cooking_elec_eui_kwh_m2",
    "refrigeration_eui_kwh_m2",
    "refrigeration_lumped_eui_kwh_m2",
    "elevators_eui_kwh_m2",
    "exterior_lighting_eui_kwh_m2",
    "exterior_equipment_eui_kwh_m2",
]


def run_check_physics(args: argparse.Namespace) -> None:
    """Run physics verification against the EnergyPlus answer key and print T27."""
    if args.half == "heldout" and not args.final:
        raise InputError("--half heldout is allowed only together with --final")

    key_path = (
        Path(args.key)
        if args.key
        else (REPO_ROOT / "scratchpad/us_key.csv")
    )
    if not key_path.is_file():
        raise FileNotFoundError(f"Missing EnergyPlus answer key: {key_path}")

    raw_key = pd.read_csv(key_path, dtype={"cell": str, "stem": str, "half": str})
    key_df = raw_key[raw_key["half"] == args.half].copy()
    if args.stems:
        stem_set = {str(s) for s in args.stems}
        key_df = key_df[key_df["stem"].isin(stem_set)].copy()
    if args.cells:
        cell_set = {str(c) for c in args.cells}
        key_df = key_df[key_df["cell"].isin(cell_set)].copy()
    if args.max_buildings is not None:
        keep_stems = list(dict.fromkeys(key_df["stem"].tolist()))[: args.max_buildings]
        key_df = key_df[key_df["stem"].isin(set(keep_stems))].copy()
    if key_df.empty:
        raise ValueError("No answer-key rows matched the requested filters")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cases_csv = out_dir / "check_physics_cases.csv"
    t27_txt = out_dir / "check_physics_t27.txt"

    if args.pred_csv:
        pred_df = pd.read_csv(args.pred_csv, dtype={"cell": str, "stem": str})
        valid_pairs = set(zip(key_df["cell"], key_df["stem"]))
        mask = [
            (c, s) in valid_pairs
            for c, s in zip(pred_df["cell"], pred_df["stem"])
        ]
        pred_df = pred_df[mask].copy()
        pred_df.to_csv(cases_csv, index=False)
        score = score_physics_against_key(pred_df, key_df)
        report = format_t27_table(score)
        t27_txt.write_text(report + "\n", encoding="utf-8")
        print(report, flush=True)
        return

    if not args.idf_root:
        raise InputError("--idf-root is required when --pred-csv is not provided")
    idf_root = Path(args.idf_root)

    base_meta = key_df.drop_duplicates(subset=["stem"], keep="first")
    selected_cells = list(dict.fromkeys(key_df["cell"].tolist()))
    if "baseline" in selected_cells:
        selected_cells = ["baseline", *[c for c in selected_cells if c != "baseline"]]

    campaign_map = {c.name: c for c in build_full_factorial_campaign()}
    for cname in selected_cells:
        if cname not in campaign_map:
            raise ValueError(f"Unknown scenario cell {cname!r}")

    measure_specs = load_measures()
    extra_weather_dirs = [Path(d) for d in (args.weather_dir or [])]
    if (idf_root / "t07_resim_2026-09-09" / "weather").is_dir():
        extra_weather_dirs.append(idf_root / "t07_resim_2026-09-09" / "weather")
    epw_paths = _resolve_epw_paths(
        base_meta["epw_name"].tolist(), extra_weather_dirs
    )
    weather_6 = {
        name: load_epw_weather(path, steps_per_hour=6)
        for name, path in epw_paths.items()
    }
    weather_1 = {
        name: load_epw_weather(path, steps_per_hour=1)
        for name, path in epw_paths.items()
    }

    records: list[BuildingRecord] = []
    raw_by_stem: dict[str, str] = {}
    sys_by_stem: dict[str, str] = {}
    for row in base_meta.itertuples(index=False):
        idf_path = _resolve_physics_idf(
            str(row.stem), str(row.city), str(row.source), idf_root
        )
        raw_bytes = idf_path.read_bytes()
        raw_txt, n_roofs = _read_us_idf(raw_bytes, args.expose_roofs)
        adapted_txt, _ = adapt_us_idf_for_gpusim(raw_txt)
        raw_by_stem[str(row.stem)] = raw_txt
        sys_by_stem[str(row.stem)] = classify_system_type(raw_txt)
        records.append(
            BuildingRecord(
                cell="key",
                city=str(row.city),
                osm_id=str(row.stem),
                stem=str(row.stem),
                archetype_id=str(row.archetype),
                floor_area_m2=float(row.floor_area_m2),
                epw_name=str(row.epw_name),
                idf_text=adapted_txt,
                idf_source=str(row.source),
                idf_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                idf_file=str(idf_path),
                roofs_exposed=n_roofs,
            )
        )
    _write_roof_report(out_dir, records, args.expose_roofs)

    backend = _select_backend(args.device)
    cop_table = _load_cop_table()
    eff_workers = max(1, int(args.workers))
    batch_size = max(1, int(args.batch_size))
    needed_pairs = set(zip(key_df["cell"], key_df["stem"]))
    case_rows: list[dict[str, object]] = []
    non_baseline_cells = [campaign_map[c] for c in selected_cells if c != "baseline"]

    for start in range(0, len(records), batch_size):
        chunk = records[start : start + batch_size]
        compiled, deltas_list = _compile_chunk(
            chunk,
            weather_6,
            pool=None,
            compute_shading=not args.no_shading,
            measure_specs=measure_specs if non_baseline_cells else None,
        )
        weathers = [weather_6[rec.epw_name] for rec in chunk]
        site_weathers, site_indices = deduplicate_weather(weathers, len(chunk))
        base_batch = pack_compiled_general_buildings(
            compiled,
            site_indices,
            building_ids=[r.stem for r in chunk],
            vav_ep_coil_tolerance=args.vav_coil_tolerance,
        )
        res_b = _run_batch_with_temps(
            base_batch, site_weathers, backend, max_workers=eff_workers
        )
        zone_ranges: list[tuple[int, int]] = []
        z_cursor = 0
        for comp in compiled:
            nz = len(comp["zones"])
            zone_ranges.append((z_cursor, z_cursor + nz))
            z_cursor += nz

        base_rows_by_stem: dict[str, dict[str, object]] = {}
        for idx, rec in enumerate(chunk):
            z0, z1 = zone_ranges[idx]
            row_b = _case_row_from_sim(
                "baseline",
                rec.stem,
                rec.archetype_id,
                sys_by_stem[rec.stem],
                rec.city,
                rec.floor_area_m2,
                raw_by_stem[rec.stem],
                idx,
                z0,
                z1,
                res_b,
                weather_1[rec.epw_name],
                cop_table,
                sim_sph=weather_6[rec.epw_name].steps_per_hour,
            )
            base_rows_by_stem[rec.stem] = row_b
            if ("baseline", rec.stem) in needed_pairs:
                case_rows.append(row_b)

        for scell in non_baseline_cells:
            patched_batch, changed_idx = apply_scenario_patch_to_batch(
                base_batch, deltas_list, scell.measure_ids
            )
            res_s = (
                _run_batch_with_temps(
                    patched_batch, site_weathers, backend, max_workers=eff_workers
                )
                if changed_idx
                else res_b
            )
            changed_set = set(changed_idx)
            for idx, rec in enumerate(chunk):
                if (scell.name, rec.stem) not in needed_pairs:
                    continue
                if idx not in changed_set:
                    unchanged_row = dict(base_rows_by_stem[rec.stem])
                    unchanged_row["cell"] = scell.name
                    case_rows.append(unchanged_row)
                    continue
                cell_raw, _ = apply_retrofit_measures_to_idf_text(
                    raw_by_stem[rec.stem],
                    scell.measure_ids,
                    rec.archetype_id,
                    measure_specs,
                )
                z0, z1 = zone_ranges[idx]
                case_rows.append(
                    _case_row_from_sim(
                        scell.name,
                        rec.stem,
                        rec.archetype_id,
                        sys_by_stem[rec.stem],
                        rec.city,
                        rec.floor_area_m2,
                        cell_raw,
                        idx,
                        z0,
                        z1,
                        res_s,
                        weather_1[rec.epw_name],
                        cop_table,
                        sim_sph=weather_6[rec.epw_name].steps_per_hour,
                    )
                )

    pred_df = pd.DataFrame(case_rows)
    col_order = CASE_COLUMNS
    pred_df = pred_df[[c for c in col_order if c in pred_df.columns]]
    pred_df.to_csv(cases_csv, index=False)
    score = score_physics_against_key(pred_df, key_df)
    report = format_t27_table(score)
    t27_txt.write_text(report + "\n", encoding="utf-8")
    print(report, flush=True)


CASES_CSV_DEFAULT = SCENARIO_CASES_CSV
BATCH_DIR_NAME = "batches"
CPU_BATCH_BYTES = 1_000_000_000
CPU_BATCH_BUILDINGS = 16
CUDA_FREE_FRACTION = 0.6
CUDA_BATCH_BYTES_MAX = 4_000_000_000
CUDA_BATCH_BUILDINGS = 256
LARGE_BUILDING_ZONES = 100
LOCKED_WAIT_S = 600
EXIT_CARD_STOPPED = 3
EXIT_USER_STOPPED = 130
SURFACE_STATE_BYTES = (13 + 12) * 4
ZONE_STATE_BYTES = 30 * 4
BUILDING_STATE_BYTES = 2 * 8760 * 4 + 5 * 4
RUN_FIELDS: list[str] = [
    "geo_cell",
    "osm_id",
    *CASE_COLUMNS,
    "status",
    "reason",
    "source",
    "idf_file",
    "idf_sha256",
    "backend",
    "engine",
    "vintage",
]


class CardStopped(RuntimeError):
    """The card cannot be used any more by this process."""

    def __init__(self, entries: list[dict[str, Any]], reason: str) -> None:
        super().__init__(reason)
        self.entries = entries
        self.reason = reason


class _Tracker(ProgressTracker):
    """Progress tracker that survives a locked ``progress.json`` on Windows."""

    def _write_heartbeat(self, **values: Any) -> None:
        try:
            super()._write_heartbeat(**values)
        except OSError:
            pass


def _reason(stage: str, exc: BaseException) -> str:
    """One-line failure reason."""
    return " ".join(f"{stage}: {type(exc).__name__}: {exc}".split())[:300]


def load_case_list(path: Path) -> list[dict[str, Any]]:
    """Group a case list by building; every building gets the baseline case first.

    Args:
        path: CSV with ``cell`` (scenario), ``stem``, ``archetype``, ``city``,
            ``floor_area_m2``, ``epw_name``, ``idf_path``, ``source`` and
            optionally ``geo_cell`` and ``osm_id``.

    Returns:
        One dict per building, in file order, with its scenario names in ``cells``.

    Raises:
        InputError: Columns are missing, a scenario is unknown, a case is listed
            twice, or the rows of one building disagree.
    """
    if not path.is_file():
        raise FileNotFoundError(f"Missing case list: {path}")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        columns = set(reader.fieldnames or [])
    needed = {
        "cell",
        "stem",
        "archetype",
        "city",
        "floor_area_m2",
        "epw_name",
        "idf_path",
        "source",
    }
    if needed - columns:
        raise InputError(f"{path} lacks columns: {', '.join(sorted(needed - columns))}")
    known = {c.name for c in build_full_factorial_campaign()}
    buildings: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if row["cell"] not in known:
            raise InputError(f"Unknown scenario cell {row['cell']!r} in {path}")
        key = (row.get("geo_cell") or "", row["stem"])
        info = {
            "geo_cell": key[0],
            "stem": key[1],
            "osm_id": row.get("osm_id") or row["stem"],
            "archetype": row["archetype"],
            "city": row["city"],
            "floor_area_m2": float(row["floor_area_m2"]),
            "epw_name": row["epw_name"],
            "idf_path": row["idf_path"],
            "source": row["source"],
        }
        entry = buildings.setdefault(key, {**info, "cells": []})
        if any(entry[k] != v for k, v in info.items()):
            raise InputError(f"Rows of building {key} disagree in {path}")
        if row["cell"] in entry["cells"]:
            raise InputError(f"Case listed twice: {key} {row['cell']}")
        entry["cells"].append(row["cell"])
    for entry in buildings.values():
        entry["cells"] = ["baseline", *[c for c in entry["cells"] if c != "baseline"]]
    return list(buildings.values())


def _building_key(building: dict[str, Any]) -> tuple[str, str]:
    return (building["geo_cell"], building["stem"])


def parse_part(text: str) -> tuple[int, int]:
    """Read ``i/n`` with ``1 <= i <= n``."""
    try:
        index, count = (int(x) for x in text.split("/"))
    except ValueError as exc:
        raise InputError(f"--part must look like 2/4, not {text!r}") from exc
    if not 1 <= index <= count:
        raise InputError(f"--part needs 1 <= i <= n, not {text!r}")
    return index, count


def select_part(
    buildings: list[dict[str, Any]], index: int, count: int
) -> list[dict[str, Any]]:
    """Deal the buildings, largest first, to ``count`` parts and return one."""
    ordered = sorted(
        buildings, key=lambda b: (-b["floor_area_m2"], _building_key(b))
    )
    return ordered[index - 1 :: count]


def sample_buildings(
    buildings: list[dict[str, Any]], n: int
) -> list[dict[str, Any]]:
    """Pick ``n`` buildings spread evenly from the largest to the smallest."""
    ordered = sorted(
        buildings, key=lambda b: (-b["floor_area_m2"], _building_key(b))
    )
    if n >= len(ordered):
        return ordered
    return [ordered[i * len(ordered) // n] for i in range(max(0, n))]


def _case_idf_path(building: dict[str, Any], idf_root: Path) -> Path:
    """The IDF named by the case list, under ``idf_root``."""
    named = str(building["idf_path"])
    if named.startswith(SPEED_FLEETS_PREFIX):
        named = named[len(SPEED_FLEETS_PREFIX) :]
    if named and (idf_root / named).is_file():
        return idf_root / named
    return _resolve_physics_idf(
        building["stem"], building["city"], building["source"], idf_root
    )


def _prepare_building(building: dict[str, Any]) -> dict[str, Any]:
    """Compile one building once for all its cases; failures come back as text."""
    out: dict[str, Any] = {"building": building, "item": None, "reason": ""}
    try:
        payload = Path(building["idf_file"]).read_bytes()
        out["idf_sha256"] = hashlib.sha256(payload).hexdigest()
        raw, _ = _read_us_idf(payload, building["expose_roofs"])
        adapted, _ = adapt_us_idf_for_gpusim(raw)
        item = _compile_one_general_building(
            adapted,
            building["stem"],
            [REPO_ROOT],
            _WORKER_WEATHERS[building["epw_name"]],
            compute_shading=_WORKER_COMPUTE_SHADING,
            shading_device="cpu",
            periodic_shadow_days=20,
        )
        out["deltas"] = (
            compute_building_retrofit_deltas(
                adapted, building["archetype"], _WORKER_MEASURES, item, [REPO_ROOT]
            )
            if _WORKER_WITH_DELTAS
            else None
        )
        out["system_type"] = classify_system_type(raw)
        out["raw"] = raw
        out["item"] = _compact_compiled_item(item)
    except Exception as exc:
        out["reason"] = _reason("compile", exc)
    return out


def _init_run_worker(*initargs: Any) -> None:
    """Initialize one compile process; the parent handles Ctrl+C."""
    if multiprocessing.parent_process() is not None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    _init_compile_worker(*initargs)


def estimate_batch_bytes(batch: GeneralBatch) -> int:
    """Card memory of one batch in the run pass, which is the larger of the two.

    The sizing pass runs first, on the same arrays without the zone temperature
    history, and its arrays go back to the memory pool before the run pass.
    """
    total = 0
    for field in fields(batch):
        value = getattr(batch, field.name)
        if isinstance(value, np.ndarray) and not field.name.startswith("bldg_"):
            total += value.nbytes
    zone_hour = zone_hour_inputs(batch)
    if zone_hour is not None:
        total += zone_hour.nbytes
    n_zones = batch.n_zones_total
    if batch.zone_sys is not None:
        total += n_zones * general_cuda.SYS_OUT_STRIDE * 4
    total += n_zones * 8760 * batch.steps_per_hour * 4
    total += n_zones * ZONE_STATE_BYTES
    total += batch.n_surfs_total * SURFACE_STATE_BYTES
    total += batch.batch_size * BUILDING_STATE_BYTES
    return total


def _entry_bytes(entry: dict[str, Any]) -> int:
    """Card memory one compiled building adds to a batch."""
    return estimate_batch_bytes(
        pack_compiled_general_buildings(
            [entry["item"]],
            np.zeros(1, dtype=np.int32),
            building_ids=[entry["building"]["stem"]],
        )
    )


def _batch_limits(backend: str, max_buildings: int | None) -> tuple[int, int]:
    """Return (memory budget in bytes, most buildings) for the next batch."""
    if backend != "cuda":
        return CPU_BATCH_BYTES, max_buildings or CPU_BATCH_BUILDINGS
    import cupy as cp

    cp.get_default_memory_pool().free_all_blocks()
    free_bytes = int(cp.cuda.runtime.memGetInfo()[0])
    budget = min(int(free_bytes * CUDA_FREE_FRACTION), CUDA_BATCH_BYTES_MAX)
    if sys.platform == "win32":
        ram = card_tools.total_ram_bytes()
        if ram:
            budget = min(budget, ram // 4)
    return budget, max_buildings or CUDA_BATCH_BUILDINGS


def _release_card(backend: str) -> None:
    """Give cached card memory back after a failed batch."""
    gc.collect()
    if backend != "cuda":
        return
    try:
        import cupy as cp

        cp.get_default_memory_pool().free_all_blocks()
    except Exception:
        pass


def _run_row(
    entry: dict[str, Any], cell: str, backend: str, **values: Any
) -> dict[str, Any]:
    """One output row of one case."""
    building = entry["building"]
    row: dict[str, Any] = {k: "" for k in RUN_FIELDS}
    row.update(
        geo_cell=building["geo_cell"],
        osm_id=building["osm_id"],
        cell=cell,
        stem=building["stem"],
        archetype=building["archetype"],
        city=building["city"],
        floor_area_m2=building["floor_area_m2"],
        source=building["source"],
        idf_file=building.get("idf_rel", ""),
        idf_sha256=entry.get("idf_sha256", ""),
        backend=backend,
        engine=ENGINE_STAMP,
        vintage=VINTAGE_STAMP,
        status="failed",
    )
    row.update(values)
    return row


def _finish_case(
    entry: dict[str, Any], cell: str, backend: str, make_row: Any
) -> dict[str, Any]:
    """Turn one simulated case into a row marked ok, uncovered or failed."""
    try:
        raw_values = make_row()
    except Exception as exc:
        return _run_row(entry, cell, backend, reason=_reason("report", exc))
    zone_temp_nonfinite = bool(raw_values.get("_zone_temp_nonfinite", False))
    unconv_n = int(raw_values.get("_unconverged_steps", 0))
    nf_reason = str(raw_values.get("_non_finite_reason", ""))
    values = {k: v for k, v in raw_values.items() if k in CASE_COLUMNS}
    if zone_temp_nonfinite:
        reason = nf_reason or "non-finite zone temperature"
        if unconv_n > 0 and "unconverged_steps=" not in reason:
            reason = f"{reason}; unconverged_steps={unconv_n}"
        return _run_row(entry, cell, backend, reason=reason)
    if not values["hvac_covered"]:
        status, reason = "uncovered", "no simulated system for every conditioned zone"
    elif not np.isfinite(values["total_eui_kwh_m2"]):
        reason = nf_reason or "non-finite result"
        if unconv_n > 0 and "unconverged_steps=" not in reason:
            reason = f"{reason}; unconverged_steps={unconv_n}"
        return _run_row(entry, cell, backend, reason=reason)
    else:
        status = "ok"
        reason = f"unconverged_steps={unconv_n}" if unconv_n > 0 else ""
    for name in ("cell", "stem", "archetype", "city", "floor_area_m2"):
        values.pop(name, None)
    return _run_row(entry, cell, backend, status=status, reason=reason, **values)


def _simulate_entries(
    entries: list[dict[str, Any]], context: dict[str, Any]
) -> list[dict[str, Any]]:
    """Simulate compiled buildings, baseline and measure cells, without recompiling."""
    backend = context["backend"]
    workers = context["workers"]
    weather_6 = context["weather_6"]
    weather_1 = context["weather_1"]
    cop_table = context["cop_table"]
    campaign = context["campaign"]
    guard = context["guard"]
    wanted = {cell for e in entries for cell in e["building"]["cells"]}
    compiled = [e["item"] for e in entries]
    site_weathers, site_indices = deduplicate_weather(
        [weather_6[e["building"]["epw_name"]] for e in entries], len(entries)
    )
    base_batch = pack_compiled_general_buildings(
        compiled,
        site_indices,
        building_ids=[e["building"]["stem"] for e in entries],
    )
    res_b = _run_batch_with_temps(
        base_batch, site_weathers, backend, max_workers=workers
    )
    if guard is not None:
        guard.observe(
            float(getattr(res_b, "max_launch_s", 0.0)), base_batch.n_zones_total
        )
    zone_ends = np.cumsum([len(c["zones"]) for c in compiled])
    ranges = [(int(z1) - len(c["zones"]), int(z1)) for z1, c in zip(zone_ends, compiled)]

    def _row(cell: str, idx: int, raw: str, res: GeneralSimResult) -> dict[str, Any]:
        building = entries[idx]["building"]
        z0, z1 = ranges[idx]
        return _case_row_from_sim(
            cell,
            building["stem"],
            building["archetype"],
            entries[idx]["system_type"],
            building["city"],
            building["floor_area_m2"],
            raw,
            idx,
            z0,
            z1,
            res,
            weather_1[building["epw_name"]],
            cop_table,
            sim_sph=weather_6[building["epw_name"]].steps_per_hour,
        )

    rows: list[dict[str, Any]] = []
    base_rows: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        row = _finish_case(
            entry,
            "baseline",
            backend,
            lambda: _row("baseline", idx, entry["raw"], res_b),
        )
        base_rows.append(row)
        if "baseline" in entry["building"]["cells"]:
            rows.append(row)

    for name, scenario in campaign.items():
        if name == "baseline" or name not in wanted:
            continue
        patched, changed_idx = apply_scenario_patch_to_batch(
            base_batch, [e["deltas"] for e in entries], scenario.measure_ids
        )
        res_s = (
            _run_batch_with_temps(patched, site_weathers, backend, max_workers=workers)
            if changed_idx
            else res_b
        )
        changed = set(changed_idx)
        for idx, entry in enumerate(entries):
            if name not in entry["building"]["cells"]:
                continue
            if idx not in changed:
                rows.append({**base_rows[idx], "cell": name})
                continue

            def _make() -> dict[str, Any]:
                cell_raw, _ = apply_retrofit_measures_to_idf_text(
                    entry["raw"],
                    scenario.measure_ids,
                    entry["building"]["archetype"],
                    context["measure_specs"],
                )
                return _row(name, idx, cell_raw, res_s)

            rows.append(_finish_case(entry, name, backend, _make))
    return rows


def _run_entries(
    entries: list[dict[str, Any]], context: dict[str, Any]
) -> list[dict[str, Any]]:
    """Simulate a batch; split it and try again when it cannot be packed or run.

    Raises:
        CardStopped: When the card was reset or stopped a launch.
    """
    backend = context["backend"]
    guard = context["guard"]
    try:
        return _simulate_entries(entries, context)
    except Exception as exc:
        if backend == "cuda" and card_tools.is_card_dead(exc):
            raise CardStopped(entries, _reason("card", exc)) from exc
        failure = _reason("simulate", exc)
        no_memory = card_tools.is_out_of_memory(exc)
    _release_card(backend)
    if len(entries) == 1:
        return [
            _run_row(entries[0], cell, backend, reason=failure)
            for cell in entries[0]["building"]["cells"]
        ]
    mid = len(entries) // 2
    if no_memory:
        print(
            f"batch of {len(entries)} buildings did not fit; retrying in two halves",
            flush=True,
        )
        if guard is not None:
            guard.shrink(sum(len(e["item"]["zones"]) for e in entries) // 2)
    return _run_entries(entries[:mid], context) + _run_entries(entries[mid:], context)


def _by_zone_cap(
    entries: list[dict[str, Any]], guard: card_tools.LaunchGuard | None
) -> list[list[dict[str, Any]]]:
    """Cut a batch over the card's zone cap; a single building always runs."""
    groups: list[list[dict[str, Any]]] = []
    zones = 0
    for entry in entries:
        n_zones = len(entry["item"]["zones"])
        if not groups or (guard is not None and zones + n_zones > guard.zone_cap):
            groups.append([])
            zones = 0
        groups[-1].append(entry)
        zones += n_zones
    return groups


def _csv_text(rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=RUN_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(
        {
            k: "" if isinstance(v, float) and np.isnan(v) else v
            for k, v in row.items()
        }
        for row in rows
    )
    return buf.getvalue()


def _replace(path: Path, text: str) -> None:
    """Atomically replace ``path``, waiting while another program holds it."""
    tmp = path.with_name(path.name + ".tmp")
    started = time.monotonic()
    while True:
        try:
            _write_durably(tmp, text, "w")
            os.replace(tmp, path)
            return
        except PermissionError:
            if time.monotonic() - started > LOCKED_WAIT_S:
                raise
            print(
                f"Waiting: {path.name} is locked. Close it if it is open in Excel.",
                flush=True,
            )
            time.sleep(5)


def _batch_files(out_dir: Path) -> list[Path]:
    return sorted((out_dir / BATCH_DIR_NAME).glob("batch_*.csv"))


def read_results(out_dir: Path) -> dict[tuple[str, str, str], dict[str, str]]:
    """Latest saved row of every case, keyed by (geo_cell, stem, cell)."""
    rows: dict[tuple[str, str, str], dict[str, str]] = {}
    for path in _batch_files(out_dir):
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                rows[(row["geo_cell"], row["stem"], row["cell"])] = row
    return rows


def _case_name(row: dict[str, Any]) -> str:
    return f"{row['geo_cell']}:{row['stem']}:{row['cell']}"


def _default_workers() -> int:
    workers = max(1, (os.cpu_count() or 2) - 2)
    if sys.platform == "win32":
        ram = card_tools.total_ram_bytes()
        if ram:
            workers = min(workers, max(1, ram // 2_000_000_000))
    return min(workers, 61)


def _duration_text(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} seconds"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} minutes"
    return f"{seconds / 3600:.1f} hours"


def _engine_code_sha256() -> str:
    root_resolved = REPO_ROOT.resolve()
    candidates: list[Path] = []
    candidates.extend((REPO_ROOT / "openubem" / "gpusim").rglob("*.py"))
    candidates.extend(
        (REPO_ROOT / "openubem" / "gpusim" / "backends" / "kernel").glob("*.h")
    )
    candidates.extend(
        [
            REPO_ROOT / "scripts" / "gpusim" / "us_gpusim_runner.py",
            REPO_ROOT / "scripts" / "gpusim" / "card_tools.py",
            REPO_ROOT / "openubem" / "scenarios" / "measures.py",
            _MEASURES_PATH,
        ]
    )

    def _rel_key(path: Path) -> str:
        try:
            return path.relative_to(root_resolved).as_posix()
        except ValueError:
            return path.as_posix()

    unique_paths = sorted(
        {p.resolve() for p in candidates if p.is_file()},
        key=_rel_key,
    )
    digest = hashlib.sha256()
    for path in unique_paths:
        digest.update(_rel_key(path).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def run_cases(args: argparse.Namespace) -> tuple[int, int, int]:
    """Run every case of a case list, saving each finished batch."""
    t_start = time.perf_counter()
    out_dir = Path(args.out_dir)
    idf_root = Path(args.idf_root)
    case_path = Path(args.cases)
    if not idf_root.is_dir():
        raise InputError(f"--idf-root is not a folder: {idf_root}")
    buildings = load_case_list(case_path)
    if args.limit is not None:
        buildings = buildings[: max(0, args.limit)]
    population = buildings
    if args.sample is not None:
        buildings = sample_buildings(buildings, args.sample)
    index, count = parse_part(args.part)
    buildings = select_part(buildings, index, count)
    if not buildings:
        raise InputError("No buildings selected")

    backend = _select_backend(args.device)
    if backend == "cuda":
        print("Compiling the graphics card program (can take a minute) ...", flush=True)
        general_cuda._compile_general_cuda_module()
    workers = max(1, min(int(args.workers or _default_workers()), 61))

    extra_weather = [Path(d) for d in (args.weather_dir or [])]
    if (idf_root / "t07_resim_2026-09-09" / "weather").is_dir():
        extra_weather.append(idf_root / "t07_resim_2026-09-09" / "weather")
    epw_paths: dict[str, Path] = {}
    for name in sorted({b["epw_name"] for b in buildings}):
        try:
            epw_paths.update(_resolve_epw_paths([name], extra_weather))
        except FileNotFoundError:
            print(f"Missing weather file: {name}", flush=True)

    signature = {
        "engine": ENGINE_STAMP,
        "vintage": VINTAGE_STAMP,
        "code sha256": _engine_code_sha256(),
        "validated_kinds": sorted(us_other_systems.VALIDATED_KINDS),
        "backend": backend,
        "case list sha256": hashlib.sha256(case_path.read_bytes()).hexdigest(),
        "weather sha256": {
            n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in epw_paths.items()
        },
        "part": args.part,
        "limit": args.limit,
        "sample": args.sample,
        "roof exposure": args.expose_roofs,
        "shading": not args.no_shading,
    }
    run_path = out_dir / "run.json"
    if _batch_files(out_dir) and not args.resume:
        raise InputError(f"{out_dir} holds results; add --resume or use a new folder")
    (out_dir / BATCH_DIR_NAME).mkdir(parents=True, exist_ok=True)
    if _batch_files(out_dir):
        if not run_path.is_file():
            raise InputError(f"--resume refused: {run_path} is missing")
        previous = json.loads(run_path.read_text(encoding="utf-8"))
        differing = [k for k, v in signature.items() if previous.get(k) != v]
        if differing:
            raise InputError(
                f"--resume refused: {', '.join(differing)} differ from the run that "
                f"wrote {out_dir}"
            )
    _replace(run_path, json.dumps(signature))

    guard = (
        card_tools.LaunchGuard(out_dir / "card_limit.json", args.resume)
        if backend == "cuda"
        else None
    )
    saved = read_results(out_dir)
    done = {k: r for k, r in saved.items() if r["status"] in ("ok", "uncovered")}
    todo: list[dict[str, Any]] = []
    unusable: list[tuple[dict[str, Any], str]] = []
    weights: dict[tuple[str, str], float] = {}
    for building in buildings:
        key = _building_key(building)
        cells = [c for c in building["cells"] if (*key, c) not in done]
        b = {**building, "cells": cells, "expose_roofs": args.expose_roofs}
        reason = ""
        try:
            path = _case_idf_path(building, idf_root)
            b["idf_file"] = str(path)
            b["idf_rel"] = path.relative_to(idf_root).as_posix()
            weights[key] = float(path.stat().st_size)
        except FileNotFoundError as exc:
            reason = _reason("input", exc)
        finished = [done[(*key, c)] for c in building["cells"] if (*key, c) in done]
        if finished and not reason:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if any(r["idf_sha256"] != digest for r in finished):
                raise InputError(f"--resume refused: {b['idf_rel']} has changed")
        if not cells:
            continue
        if not reason and building["epw_name"] not in epw_paths:
            reason = f"input: missing weather file {building['epw_name']}"
        if not reason and guard is not None and building["stem"] in guard.skip:
            reason = guard.skip[building["stem"]]
        if reason:
            unusable.append((b, reason))
        else:
            todo.append(b)
    todo.sort(key=lambda b: (-weights[_building_key(b)], _building_key(b)))

    n_cases = sum(len(b["cells"]) for b in buildings)
    n_todo = sum(len(b["cells"]) for b in todo) + sum(
        len(b["cells"]) for b, _ in unusable
    )
    print(
        f"part {args.part} | buildings {len(buildings)} | cases {n_cases} | already "
        f"done {n_cases - n_todo} | to run {n_todo} | backend {backend} | "
        f"workers {workers}",
        flush=True,
    )
    tracker = _Tracker(
        "us-gpusim",
        n_todo,
        unit="cases",
        status_path=out_dir / "progress.json",
    )
    timing = {"prepare_s": 0.0, "simulate_s": 0.0}
    n_written = 0
    batch_no = max((int(p.stem[6:]) for p in _batch_files(out_dir)), default=0)

    def _write(rows: list[dict[str, Any]]) -> None:
        nonlocal n_written, batch_no
        batch_no += 1
        _replace(
            out_dir / BATCH_DIR_NAME / f"batch_{batch_no:06d}.csv", _csv_text(rows)
        )
        for row in rows:
            if row["status"] != "ok":
                print(
                    f"{row['status'].upper()} {_case_name(row)}: {row['reason']}",
                    flush=True,
                )
        n_written += len(rows)

    for building, reason in unusable:
        _write(
            [
                _run_row({"building": building}, c, backend, reason=reason)
                for c in building["cells"]
            ]
        )

    measure_specs = load_measures()
    initargs = (
        {k: str(v) for k, v in epw_paths.items()},
        measure_specs,
        not args.no_shading,
        any(c != "baseline" for b in todo for c in b["cells"]),
    )
    context: dict[str, Any] = {
        "backend": backend,
        "workers": workers,
        "guard": guard,
        "measure_specs": measure_specs,
        "campaign": {c.name: c for c in build_full_factorial_campaign()},
        "cop_table": _load_cop_table(),
        "weather_6": {
            n: load_epw_weather(p, steps_per_hour=6) for n, p in epw_paths.items()
        },
        "weather_1": {
            n: load_epw_weather(p, steps_per_hour=1) for n, p in epw_paths.items()
        },
    }
    pending: dict[bool, list[dict[str, Any]]] = {}
    used: dict[bool, int] = {}
    zones: dict[bool, int] = {}
    limits: dict[bool, tuple[int, int]] = {}

    def _flush(key: bool) -> None:
        entries = pending.pop(key)
        used.pop(key)
        zones.pop(key)
        for group in _by_zone_cap(entries, guard):
            started = time.perf_counter()
            _write(_run_entries(group, context))
            timing["simulate_s"] += time.perf_counter() - started
            detail = f"batch of {len(group)} buildings done"
            if guard is not None:
                detail += f", longest card launch so far {guard.max_launch_s:.2f} s"
            tracker.update(n_written, detail=detail)

    pool: ProcessPoolExecutor | None = None
    try:
        if workers > 1 and len(todo) > 1:
            pool = ProcessPoolExecutor(
                max_workers=min(workers, len(todo)),
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_init_run_worker,
                initargs=initargs,
            )
        else:
            _init_compile_worker(*initargs)
        chunk_size = 4 * workers if pool is not None else 1
        for start in range(0, len(todo), chunk_size):
            chunk = todo[start : start + chunk_size]
            started = time.perf_counter()
            prepared = list(
                pool.map(_prepare_building, chunk)
                if pool is not None
                else map(_prepare_building, chunk)
            )
            timing["prepare_s"] += time.perf_counter() - started
            for entry in prepared:
                if entry["reason"]:
                    _write(
                        [
                            _run_row(entry, c, backend, reason=entry["reason"])
                            for c in entry["building"]["cells"]
                        ]
                    )
                    continue
                n_zones = len(entry["item"]["zones"])
                key = n_zones > LARGE_BUILDING_ZONES
                try:
                    size = _entry_bytes(entry)
                except Exception as exc:
                    _write(
                        [
                            _run_row(entry, c, backend, reason=_reason("pack", exc))
                            for c in entry["building"]["cells"]
                        ]
                    )
                    continue
                if key in pending:
                    budget, max_buildings = limits[key]
                    if (
                        used[key] + size > budget
                        or len(pending[key]) >= max_buildings
                        or (guard is not None and zones[key] + n_zones > guard.zone_cap)
                    ):
                        _flush(key)
                if key not in pending:
                    pending[key], used[key], zones[key] = [], 0, 0
                    limits[key] = _batch_limits(backend, args.batch_size)
                pending[key].append(entry)
                used[key] += size
                zones[key] += n_zones
            tracker.update(n_written, detail="buildings prepared")
        for key in list(pending):
            _flush(key)
    except CardStopped as stop:
        assert guard is not None
        if len(stop.entries) == 1:
            guard.exclude(stop.entries[0]["building"]["stem"], stop.reason)
        else:
            guard.shrink(sum(len(e["item"]["zones"]) for e in stop.entries) // 2)
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
        print(
            "STOP: the graphics card stopped the last batch. Finished cases are "
            "saved. Run the same command again; batches will be smaller. Detail: "
            f"{stop.reason}",
            flush=True,
        )
        raise
    except BaseException:
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        raise
    if pool is not None:
        pool.shutdown(wait=True)

    saved = read_results(out_dir)
    ordered = [
        saved[(*_building_key(b), c)] for b in buildings for c in b["cells"]
    ]
    _replace(out_dir / "results.csv", _csv_text(ordered))
    not_ok = [r for r in ordered if r["status"] != "ok"]
    _replace(out_dir / "not_ok.csv", _csv_text(not_ok))
    n_failed = sum(r["status"] == "failed" for r in not_ok)
    n_uncovered = len(not_ok) - n_failed
    n_ok = len(ordered) - len(not_ok)
    tracker.finish(
        detail=f"ok {n_ok} | uncovered {n_uncovered} | "
        f"failed {n_failed}"
    )
    for row in not_ok:
        print(f"{row['status'].upper()} {_case_name(row)}", flush=True)
    n_unsettled = sum(
        r["status"] == "ok" and "unconverged_steps=" in r["reason"] for r in ordered
    )
    if n_unsettled:
        print(
            f"WARNING: {n_unsettled} finished cases have unsettled steps "
            f"(see the reason column of {out_dir / 'results.csv'})",
            flush=True,
        )
    print(
        f"done: {len(ordered)} cases, {n_failed} failed, {n_uncovered} uncovered "
        f"(listed in {out_dir / 'not_ok.csv'}) -> {out_dir / 'results.csv'} | "
        f"compile {timing['prepare_s']:.1f} s, simulate and report "
        f"{timing['simulate_s']:.1f} s",
        flush=True,
    )
    if args.sample is not None and todo:
        elapsed = time.perf_counter() - t_start
        total = elapsed * len(population) / len(buildings)
        print(
            f"Measured here: {_duration_text(elapsed)} for {len(buildings)} "
            f"buildings. Rough estimate for all {len(population)} buildings on "
            f"this one machine: {_duration_text(total)}.",
            flush=True,
        )
    return n_ok, n_failed, n_uncovered


def _add_run_parser(sub: Any) -> None:
    sp = sub.add_parser("run", help="run every case of a case list, resumable")
    sp.add_argument("--idf-root", required=True, help="folder holding the IDF archive")
    sp.add_argument("--cases", default=str(CASES_CSV_DEFAULT), help="case list csv")
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--part", default="1/1", help="i/n: run independent part i of n")
    sp.add_argument("--limit", type=int, help="first N buildings of the case list")
    sp.add_argument("--sample", type=int, help="N buildings spread by floor area")
    sp.add_argument("--resume", action="store_true")
    sp.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    sp.add_argument("--weather-dir", nargs="*", default=None)
    sp.add_argument("--workers", type=int, help="compile processes and host threads")
    sp.add_argument("--batch-size", type=int, help="most buildings per batch")
    sp.add_argument("--no-shading", action="store_true")
    sp.add_argument(
        "--expose-roofs", action=argparse.BooleanOptionalAction, default=True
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
        (
            "check-inputs",
            REPO_ROOT / "openubem/outputs/comparisons/gpusim_us_input_check",
        ),
        (
            "check-physics",
            REPO_ROOT / "openubem/outputs/comparisons/gpusim_us_physics_check",
        ),
    ):
        sp = sub.add_parser(cmd_name)
        sp.add_argument("--cells", nargs="*", default=None)
        sp.add_argument("--max-buildings", type=int, default=None)
        sp.add_argument("--idf-root", type=str, default=None)
        sp.add_argument(
            "--idf-source",
            choices=(CASE_LIST_SOURCE, LEGACY_SOURCE),
            default=CASE_LIST_SOURCE,
        )
        sp.add_argument("--weather-dir", nargs="*", default=None)
        sp.add_argument("--out-dir", type=str, default=str(default_out))
        sp.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 1))
        sp.add_argument("--progress-file", type=str, default=None)
        sp.add_argument("--progress-mirror", type=str, default=None)
        sp.add_argument(
            "--expose-roofs", action=argparse.BooleanOptionalAction, default=True
        )
        if cmd_name != "check-inputs":
            sp.add_argument("--device", type=str, default="auto")
            sp.add_argument("--batch-size", type=int, default=256)
            sp.add_argument("--no-shading", action="store_true")
            sp.add_argument(
                "--vav-coil-tolerance", action=argparse.BooleanOptionalAction, default=True
            )
        if cmd_name == "retrofit-scenarios":
            sp.add_argument("--scenario-cells", nargs="*", default=None)
            sp.add_argument("--resume", action="store_true")
        if cmd_name == "check-physics":
            sp.add_argument("--key", type=str, default=None)
            sp.add_argument(
                "--half",
                choices=("dev", "heldout"),
                default="dev",
            )
            sp.add_argument("--final", action="store_true")
            sp.add_argument("--stems", nargs="*", default=None)
            sp.add_argument("--pred-csv", type=str, default=None)
    _add_run_parser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        try:
            n_ok, n_failed, n_uncovered = run_cases(args)
        except CardStopped:
            return EXIT_CARD_STOPPED
        except (FileNotFoundError, InputError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        if n_ok == 0:
            print(
                f"ERROR: all cases failed or were uncovered "
                f"(ok={n_ok}, failed={n_failed}, uncovered={n_uncovered}); "
                f"inspect {Path(args.out_dir) / 'not_ok.csv'}",
                file=sys.stderr,
            )
            return 1
        if args.sample is not None and n_failed > 0:
            print(
                f"ERROR: sample run had {n_failed} failed case(s) "
                f"(ok={n_ok}, uncovered={n_uncovered}); "
                f"inspect {Path(args.out_dir) / 'not_ok.csv'}",
                file=sys.stderr,
            )
            return 1
        return 0
    if (
        args.command != "check-physics"
        and args.idf_source == CASE_LIST_SOURCE
        and not args.idf_root
    ):
        parser.error("--idf-root is required (except with --idf-source legacy-archive)")
    try:
        if args.command == "hourly-pilot":
            run_hourly_pilot(args)
        elif args.command == "retrofit-scenarios":
            run_retrofit_scenarios(args)
        elif args.command == "check-inputs":
            run_check_inputs(args)
        elif args.command == "check-physics":
            run_check_physics(args)
        else:
            return 2
    except (FileNotFoundError, InputError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


def _command_line() -> None:
    """Exit with 3 after a card stop and 130 after Ctrl+C."""
    try:
        code = main()
    except KeyboardInterrupt:
        print(
            "Stopped by you. Finished cases are saved. Run the same command again "
            "to continue.",
            flush=True,
        )
        sys.exit(EXIT_USER_STOPPED)
    if code == EXIT_CARD_STOPPED:
        sys.stdout.flush()
        os._exit(code)
    sys.exit(code)


if __name__ == "__main__":
    _command_line()
