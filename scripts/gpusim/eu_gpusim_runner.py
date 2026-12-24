"""Run the packed European homes on the gpusim general kernel (PLAN T22).

Reads an unpacked ``eu_full`` bundle (``cases.csv``, ``idf/``, ``schedules/``,
``weather/``), optionally exposes the outdoor roofs to sun and wind, compiles
every home, runs it on CUDA or on the host CPU and writes ``res.csv`` (one row
per home) and ``zones.csv`` (heating kWh per zone).
"""

from __future__ import annotations

import argparse
import csv
import gc
import hashlib
import io
import json
import logging
import multiprocessing
import os
import re
import signal
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
for _var in (
    "RAYON_NUM_THREADS",
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_var, "1")

import numpy as np

logging.getLogger("openubem.config").setLevel(logging.ERROR)

from openubem.gpusim.backends import general_cuda
from openubem.gpusim.backends.general_cuda import GeneralSimResult, run_general_cuda
from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.backends.kernel.pack import deduplicate_weather
from openubem.gpusim.general_model import (
    _compile_one_general_building,
    pack_compiled_general_buildings,
)
from openubem.gpusim.progress import ProgressTracker
from openubem.gpusim.weather import WeatherSeries, load_epw_weather
from scripts.gpusim import card_tools
from scripts.gpusim.us_gpusim_runner import (
    _compact_compiled_item,
    _select_backend,
    _write_durably,
)

ENGINE = "openubem.gpusim general kernel (ideal loads)"
OUTDOOR_TOKENS = ("OUTDOORS", "SURFACE", "ADIABATIC", "GROUND")
ROOF_TYPES = ("ROOF", "CEILING", "ROOFCEILING")
ZONE_RX = re.compile(r"_F(\d+)_DWELLING_(\d+)$", re.IGNORECASE)
TIMESTEP_RX = re.compile(r"^[ \t]*Timestep[ \t]*,\s*(\d+)", re.IGNORECASE | re.MULTILINE)

RES_FIELDS = [
    "name",
    "city",
    "building_id",
    "stem",
    "epw",
    "area",
    "engine",
    "backend",
    "roof_sun",
    "roofs_exposed",
    "nosun_left",
    "rc",
    "heat_kwh",
    "n_zones",
    "note",
]
ZONE_FIELDS = [
    "site",
    "stem",
    "building_id",
    "zone",
    "floor",
    "dwelling",
    "floor_area_m2",
    "heating_kwh",
]

CPU_BATCH_BYTES = 1_000_000_000
CPU_BATCH_HOMES = 16
CUDA_FREE_FRACTION = 0.6
CUDA_BATCH_BYTES_MAX = 4_000_000_000
CUDA_BATCH_HOMES = 256
LARGE_HOME_ZONES = 100
LOCKED_WAIT_S = 600
FAILURES_IN_A_ROW = 20
EXIT_CARD_STOPPED = 3
EXIT_USER_STOPPED = 130

_WORKER: dict[str, Any] = {}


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


def expose_roofs(text: str) -> tuple[str, int, int]:
    """Flip outdoor roofs/ceilings from NoSun/NoWind to SunExposed/WindExposed.

    Same rule as ``eu_full_driver.py::expose_roofs`` of the EnergyPlus run.

    Args:
        text: Raw IDF contents.

    Returns:
        Tuple of (updated_text, roofs_changed, outdoor_dark_roofs_left).
    """
    changed = 0
    out: list[str] = []
    for obj in re.split(r"(?<=;)", text):
        fields = _roof_fields(obj)
        if fields is not None:
            k = fields[1]
            if fields[0][k + 2 : k + 4] != ["SUNEXPOSED", "WINDEXPOSED"]:
                obj = re.sub(r"\bNoSun\b", "SunExposed", obj, count=1, flags=re.I)
                obj = re.sub(r"\bNoWind\b", "WindExposed", obj, count=1, flags=re.I)
                changed += 1
        out.append(obj)
    updated = "".join(out)
    return updated, changed, count_dark_outdoor_roofs(updated)


def _roof_fields(obj: str) -> tuple[list[str], int] | None:
    """Return (fields, boundary_index) when ``obj`` is an outdoor roof surface."""
    cleaned = re.sub(r"![^\n]*", "", obj).strip().rstrip(";")
    fields = [x.strip().upper() for x in cleaned.split(",")]
    if fields[0] != "BUILDINGSURFACE:DETAILED" or len(fields) <= 8:
        return None
    if fields[2] not in ROOF_TYPES:
        return None
    k = next((i for i in range(4, 9) if fields[i] in OUTDOOR_TOKENS), None)
    if k is None or fields[k] != "OUTDOORS":
        return None
    return fields, k


def count_dark_outdoor_roofs(text: str) -> int:
    """Count outdoor roofs/ceilings that still lack SunExposed and WindExposed."""
    left = 0
    for obj in re.split(r"(?<=;)", text):
        fields = _roof_fields(obj)
        if fields is not None:
            k = fields[1]
            if fields[0][k + 2 : k + 4] != ["SUNEXPOSED", "WINDEXPOSED"]:
                left += 1
    return left


def _weather(
    cache: dict[tuple[str, int], WeatherSeries], bundle: Path, epw: str, sph: int
) -> WeatherSeries:
    """Load one bundle weather file at ``sph`` steps per hour, once per process."""
    key = (epw, sph)
    if key not in cache:
        cache[key] = load_epw_weather(bundle / "weather" / epw, steps_per_hour=sph)
    return cache[key]


def _init_worker(bundle: str, roof_sun: int) -> None:
    """Set the bundle and roof option of a compile process."""
    if multiprocessing.parent_process() is not None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    _WORKER.clear()
    _WORKER.update(bundle=Path(bundle), roof_sun=roof_sun, weathers={})


def _compile_case(case: dict[str, str]) -> dict[str, Any]:
    """Compile one home; a failure is returned as text in ``reason``."""
    bundle: Path = _WORKER["bundle"]
    out: dict[str, Any] = {
        "case": case,
        "item": None,
        "sph": 0,
        "roofs_exposed": "",
        "nosun_left": "",
        "reason": "",
    }
    try:
        text = (bundle / "idf" / f"{case['name']}.idf").read_text(
            encoding="utf-8", errors="replace"
        )
        if _WORKER["roof_sun"]:
            text, out["roofs_exposed"], out["nosun_left"] = expose_roofs(text)
        else:
            out["roofs_exposed"] = 0
            out["nosun_left"] = count_dark_outdoor_roofs(text)
        match = TIMESTEP_RX.search(text)
        if match is None:
            raise ValueError("no Timestep object")
        out["sph"] = int(match.group(1))
        item = _compile_one_general_building(
            text,
            case["name"],
            [bundle],
            _weather(_WORKER["weathers"], bundle, case["epw"], out["sph"]),
            compute_shading=True,
            shading_device="cpu",
            periodic_shadow_days=20,
        )
        out["item"] = _compact_compiled_item(item)
    except Exception as exc:
        out["reason"] = _reason("compile", exc)
    return out


def _reason(stage: str, exc: BaseException) -> str:
    """One-line failure reason."""
    return " ".join(f"{stage}: {type(exc).__name__}: {exc}".split())[:300]


def _estimate_bytes(item: dict[str, Any]) -> int:
    """Upper estimate of the device memory one compiled home needs in a batch."""
    zones = item["zones"]
    n_surf = [len(z["surfaces"]) for z in zones]
    return (
        len(zones) * (5 * 8760 * 4 + 256)
        + sum(n_surf) * (8760 + 1600)
        + sum(n * n for n in n_surf) * 4
        + 2 * 8760 * 4
        + 512
    )


def _batch_limits(backend: str) -> tuple[int, int]:
    """Return (memory budget in bytes, most homes) for the next batch."""
    if backend != "cuda":
        return CPU_BATCH_BYTES, CPU_BATCH_HOMES
    import cupy as cp

    cp.get_default_memory_pool().free_all_blocks()
    free_bytes = int(cp.cuda.runtime.memGetInfo()[0])
    budget = min(int(free_bytes * CUDA_FREE_FRACTION), CUDA_BATCH_BYTES_MAX)
    if sys.platform == "win32":
        ram = card_tools.total_ram_bytes()
        if ram:
            budget = min(budget, ram // 4)
    return budget, CUDA_BATCH_HOMES


def _simulate_batch(
    batch: Any, site_weathers: list[WeatherSeries], backend: str, workers: int
) -> GeneralSimResult:
    """Run one packed batch on the chosen backend."""
    if backend == "cuda":
        return run_general_cuda(batch, site_weathers, zone_parallel=True)
    return run_general_host(batch, site_weathers, max_workers=workers)


def _res_row(
    entry: dict[str, Any], backend: str, roof_sun: int, **values: Any
) -> dict[str, Any]:
    """Build one ``res.csv`` row from a compile result."""
    case = entry["case"]
    row = {k: case.get(k, "") for k in ("name", "city", "building_id", "stem", "epw", "area")}
    row.update(
        engine=ENGINE,
        backend=backend,
        roof_sun=roof_sun,
        roofs_exposed=entry["roofs_exposed"],
        nosun_left=entry["nosun_left"],
        rc=1,
        heat_kwh="",
        n_zones=0,
        note="",
    )
    row.update(values)
    return row


def _zone_count(entries: list[dict[str, Any]]) -> int:
    """Zones of compiled homes."""
    return sum(len(e["item"]["zones"]) for e in entries)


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


def _run_entries(
    entries: list[dict[str, Any]],
    weathers: list[WeatherSeries],
    backend: str,
    workers: int,
    roof_sun: int,
    guard: card_tools.LaunchGuard | None = None,
) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """Simulate compiled homes; split the batch when it cannot be packed or run.

    Args:
        entries: Compile results sharing one timestep.
        weathers: Weather series of each entry.
        backend: ``"cuda"`` or ``"cpu_host"``.
        workers: Host thread count.
        roof_sun: Roof option written to the rows.
        guard: Card batch limits, updated from the launch times and failures.

    Returns:
        One ``(res_row, zone_rows)`` pair per entry, in order.

    Raises:
        CardStopped: When the card was reset or stopped a launch.
    """
    try:
        site_weathers, site_idx = deduplicate_weather(weathers, len(entries))
        batch = pack_compiled_general_buildings(
            [e["item"] for e in entries],
            site_idx,
            building_ids=[e["case"]["name"] for e in entries],
        )
        res = _simulate_batch(batch, site_weathers, backend, workers)
    except Exception as exc:
        if backend == "cuda" and card_tools.is_card_dead(exc):
            raise CardStopped(entries, _reason("card", exc)) from exc
        failure = _reason("simulate", exc)
        no_memory = card_tools.is_out_of_memory(exc)
    else:
        failure = ""
    if failure:
        _release_card(backend)
        if len(entries) == 1:
            row = _res_row(entries[0], backend, roof_sun, note=failure)
            return [(row, [])]
        mid = len(entries) // 2
        if no_memory and guard is not None:
            guard.shrink(_zone_count(entries) // 2)
        return _run_entries(
            entries[:mid], weathers[:mid], backend, workers, roof_sun, guard
        ) + _run_entries(
            entries[mid:], weathers[mid:], backend, workers, roof_sun, guard
        )
    if guard is not None:
        guard.observe(float(getattr(res, "max_launch_s", 0.0)), _zone_count(entries))

    out: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for b, entry in enumerate(entries):
        case = entry["case"]
        z0, z1 = int(batch.zone_offset[b]), int(batch.zone_offset[b + 1])
        total = float(res.annual_heating_kwh[b])
        if not np.isfinite(total):
            row = _res_row(
                entry, backend, roof_sun, note="simulate: non-finite heating result"
            )
            out.append((row, []))
            continue
        zones: list[dict[str, Any]] = []
        for zi in range(z0, z1):
            zone = batch.zone_names[zi].split("::", 1)[-1]
            match = ZONE_RX.search(zone)
            zones.append(
                {
                    "site": case["city"],
                    "stem": case["stem"],
                    "building_id": case["building_id"],
                    "zone": zone,
                    "floor": int(match.group(1)) if match else "",
                    "dwelling": int(match.group(2)) if match else "",
                    "floor_area_m2": round(float(batch.zone_floor_area[zi]), 6),
                    "heating_kwh": round(float(res.zone_annual_kwh[zi]), 6),
                }
            )
        zones.sort(
            key=lambda r: (
                r["floor"] == "",
                r["floor"] if r["floor"] != "" else 0,
                r["dwelling"] if r["dwelling"] != "" else 0,
                r["zone"],
            )
        )
        row = _res_row(
            entry,
            backend,
            roof_sun,
            rc=0,
            heat_kwh=round(total, 6),
            n_zones=z1 - z0,
        )
        out.append((row, zones))
    return out


def _by_zone_cap(
    entries: list[dict[str, Any]], guard: card_tools.LaunchGuard | None
) -> Iterator[list[dict[str, Any]]]:
    """Cut a batch that is over the card's zone cap; a single home always runs."""
    group: list[dict[str, Any]] = []
    zones = 0
    for entry in entries:
        n_zones = len(entry["item"]["zones"])
        if group and guard is not None and zones + n_zones > guard.zone_cap:
            yield group
            group, zones = [], 0
        group.append(entry)
        zones += n_zones
    if group:
        yield group


def _cancel(pool: ProcessPoolExecutor | None, wait: bool = False) -> None:
    """Drop the homes still waiting to be prepared."""
    if pool is not None:
        pool.shutdown(wait=wait, cancel_futures=True)


def _csv_text(rows: list[dict[str, Any]], fields: list[str], header: bool) -> str:
    """Serialize rows as CSV text with ``\\n`` line ends."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    if header:
        writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _read_rows(path: Path) -> list[dict[str, str]]:
    """Read the whole lines of a CSV file, ignoring a cut-off last line."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    text = text[: text.rfind("\n") + 1]
    return [
        row
        for row in csv.DictReader(io.StringIO(text))
        if None not in row and None not in row.values()
    ]


def _when_unlocked(action: Callable[[], Any], path: Path) -> None:
    """Run ``action``, waiting while another program holds ``path`` (Windows)."""
    started = time.monotonic()
    while True:
        try:
            action()
            return
        except PermissionError:
            if time.monotonic() - started > LOCKED_WAIT_S:
                raise
            print(
                f"Waiting: {path.name} is locked. Close it if it is open in Excel.",
                flush=True,
            )
            time.sleep(5)


def _append(path: Path, text: str) -> None:
    """Append ``text`` to ``path`` and force it to disk."""
    _when_unlocked(lambda: _write_durably(path, text, "a"), path)


def _replace(path: Path, text: str) -> None:
    """Atomically replace ``path`` with ``text``."""
    tmp = path.with_name(path.name + ".tmp")

    def _swap() -> None:
        _write_durably(tmp, text, "w")
        os.replace(tmp, path)

    _when_unlocked(_swap, path)


def _completed(
    out_dir: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, list[dict[str, str]]]]:
    """Homes already done: successful rows whose zone rows are all present.

    Returns:
        ``(res rows by name, zone rows by stem)``. Failed homes are left out so
        that a resumed run tries them again.
    """
    zones: dict[str, list[dict[str, str]]] = {}
    for row in _read_rows(out_dir / "zones.csv"):
        zones.setdefault(row["stem"], []).append(row)
    done = {
        row["name"]: row
        for row in _read_rows(out_dir / "res.csv")
        if row["rc"] == "0" and len(zones.get(row["stem"], [])) == int(row["n_zones"])
    }
    keep = {row["stem"] for row in done.values()}
    return done, {stem: rows for stem, rows in zones.items() if stem in keep}


def _weight(case: dict[str, str]) -> float:
    """Size of a home: IDF bytes, else floor area."""
    return float(case.get("bytes") or case.get("area") or 1.0)


def sample_cases(cases: list[dict[str, str]], n: int) -> list[dict[str, str]]:
    """Pick ``n`` homes spread evenly from the largest to the smallest."""
    ordered = sorted(cases, key=lambda c: (-_weight(c), c["name"]))
    if n >= len(ordered):
        return ordered
    keep = {ordered[i * len(ordered) // n]["name"] for i in range(n)}
    return [c for c in cases if c["name"] in keep]


def duration_text(seconds: float) -> str:
    """A rounded duration in plain words."""
    if seconds < 90:
        return f"{seconds:.0f} seconds"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} minutes"
    return f"{seconds / 3600:.1f} hours"


def estimate_text(
    timing: dict[str, float], all_cases: list[dict[str, str]], n_measured: int
) -> str:
    """Measured sample time and the time it implies for every home."""
    if not timing.get("weight") or not timing.get("loop_s"):
        return "No time estimate: nothing new was run."
    ratio = sum(_weight(c) for c in all_cases) / timing["weight"]
    full = timing["setup_s"] + timing["loop_s"] * ratio
    return (
        f"Measured on this PC: {duration_text(timing['loop_s'])} for {n_measured} "
        f"homes. Rough estimate for all {len(all_cases)} homes: "
        f"{duration_text(full)}."
    )


def default_workers() -> int:
    """Processor cores minus two; on Windows also one per 2 GB of memory."""
    workers = max(1, (os.cpu_count() or 2) - 2)
    if sys.platform == "win32":
        ram = card_tools.total_ram_bytes()
        if ram:
            workers = min(workers, max(1, ram // 2_000_000_000))
    return workers


def resolve_backend(device: str) -> str:
    """Pick the backend; on Windows only the NVIDIA card is accepted."""
    if sys.platform != "win32":
        return _select_backend(device)
    if device.strip().lower() == "cpu":
        raise SystemExit(
            "STOP: on Windows this program runs on the NVIDIA card only. "
            "Nothing was run."
        )
    problem = card_tools.card_problem()
    if problem:
        raise SystemExit(f"STOP: {problem} Nothing was run.")
    return "cuda"


def _prepare_card() -> None:
    """Compile the card program once, before any home is prepared."""
    print("Compiling the graphics card program (can take a minute) ...", flush=True)
    try:
        general_cuda._compile_general_cuda_module()
    except Exception as exc:
        raise SystemExit(
            f"STOP: the graphics card program did not compile. "
            f"{card_tools.DRIVER_ADVICE} Detail: {_reason('compile', exc)}"
        ) from exc


def _keep_awake() -> None:
    """Ask Windows not to sleep while this process runs."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    except (AttributeError, OSError):
        pass


def select_cases(
    cases: list[dict[str, str]], names: list[str] | None, limit: int | None
) -> list[dict[str, str]]:
    """Filter ``cases.csv`` rows by ``--names`` (names or a file) and ``--limit``."""
    if names:
        if len(names) == 1 and Path(names[0]).is_file():
            lines = Path(names[0]).read_text(encoding="utf-8").splitlines()
            names = [x.split(",")[0].strip() for x in lines if x.strip()]
            names = [x for x in names if x != "name"]
        wanted = set(names)
        unknown = sorted(wanted - {c["name"] for c in cases})
        if unknown:
            raise SystemExit(f"--names not in cases.csv: {', '.join(unknown[:5])}")
        cases = [c for c in cases if c["name"] in wanted]
    if limit is not None:
        cases = cases[: max(0, limit)]
    return cases


def _chunks(items: list[dict[str, str]], size: int) -> Iterator[list[dict[str, str]]]:
    """Yield consecutive slices of ``size`` items."""
    for start in range(0, len(items), size):
        yield items[start : start + size]


def run(args: argparse.Namespace) -> int:
    """Compile and simulate the selected homes; return the number that failed."""
    bundle = Path(args.bundle).resolve()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    cases_bytes = (bundle / "cases.csv").read_bytes()
    all_cases = list(csv.DictReader(io.StringIO(cases_bytes.decode("utf-8-sig"))))
    cases = select_cases(all_cases, args.names, args.limit)
    if not cases:
        raise SystemExit("no homes selected")
    t_start = time.perf_counter()
    all_cases = cases
    if args.sample:
        cases = sample_cases(cases, args.sample)
    backend = resolve_backend(args.device)
    workers = max(1, min(int(args.workers or default_workers()), 61))
    _keep_awake()
    if backend == "cuda":
        _prepare_card()

    signature = {
        "engine": ENGINE,
        "backend": backend,
        "roof_sun": args.roof_sun,
        "cases.csv sha256": hashlib.sha256(cases_bytes).hexdigest(),
        "homes": [c["name"] for c in cases],
    }
    res_path, zones_path = out_dir / "res.csv", out_dir / "zones.csv"
    run_path = out_dir / "run.json"
    done: dict[str, dict[str, Any]] = {}
    done_zones: dict[str, list[dict[str, Any]]] = {}
    if args.resume and res_path.is_file():
        if not run_path.is_file():
            raise SystemExit(f"--resume refused: {run_path} is missing")
        previous = json.loads(run_path.read_text(encoding="utf-8"))
        differing = [k for k, v in signature.items() if previous.get(k) != v]
        if differing:
            raise SystemExit(
                f"--resume refused: {', '.join(differing)} differ from the run that "
                f"wrote {res_path}"
            )
        done, done_zones = _completed(out_dir)
    _replace(run_path, json.dumps(signature))
    _replace(res_path, _csv_text(list(done.values()), RES_FIELDS, header=True))
    _replace(
        zones_path,
        _csv_text(
            [z for rows in done_zones.values() for z in rows], ZONE_FIELDS, header=True
        ),
    )

    results: dict[str, dict[str, Any]] = dict(done)
    zone_results: dict[str, list[dict[str, Any]]] = dict(done_zones)
    guard = (
        card_tools.LaunchGuard(out_dir / "card_limit.json", args.resume)
        if backend == "cuda"
        else None
    )
    todo = [c for c in cases if c["name"] not in done]
    todo.sort(key=lambda c: (-_weight(c), c["name"]))
    print(
        f"homes {len(cases)} | already done {len(done)} | to run {len(todo)} | "
        f"backend {backend} | roof sun {args.roof_sun} | workers {workers}",
        flush=True,
    )
    tracker = _Tracker(
        "eu-gpusim",
        len(todo),
        unit="homes",
        status_path=out_dir / "progress.json",
    )
    n_written = 0
    n_compiled = 0
    failed_in_a_row = 0
    timing_path = out_dir / "timing.json"
    timing = {"loop_s": 0.0, "weight": 0.0, "setup_s": 0.0}
    if args.resume and timing_path.is_file():
        try:
            timing.update(json.loads(timing_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    weights = {c["name"]: _weight(c) for c in cases}

    def _write(pairs: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> None:
        nonlocal n_written, failed_in_a_row
        zone_rows = [z for _, zones in pairs for z in zones]
        if zone_rows:
            _append(zones_path, _csv_text(zone_rows, ZONE_FIELDS, header=False))
        _append(
            res_path, _csv_text([row for row, _ in pairs], RES_FIELDS, header=False)
        )
        for row, zones in pairs:
            results[row["name"]] = row
            zone_results[row["stem"]] = zones
            if row["rc"] != 0:
                print(f"FAILED {row['name']}: {row['note']}", flush=True)
                if row["note"].startswith("simulate"):
                    failed_in_a_row += 1
            else:
                failed_in_a_row = 0
        n_written += len(pairs)
        if failed_in_a_row >= FAILURES_IN_A_ROW:
            raise SystemExit(
                f"STOP: {failed_in_a_row} homes failed one after the other. "
                f"Last reason: {pairs[-1][0]['note']}"
            )

    weather_cache: dict[tuple[str, int], WeatherSeries] = {}
    pending: dict[tuple[int, bool], list[dict[str, Any]]] = {}
    limits: dict[tuple[int, bool], tuple[int, int]] = {}
    used: dict[tuple[int, bool], int] = {}
    zones_pending: dict[tuple[int, bool], int] = {}
    mark = 0.0

    def _flush(key: tuple[int, bool]) -> None:
        nonlocal mark
        entries = pending.pop(key)
        used.pop(key)
        zones_pending.pop(key)
        for group in _by_zone_cap(entries, guard):
            weathers = [
                _weather(weather_cache, bundle, e["case"]["epw"], key[0])
                for e in group
            ]
            _write(
                _run_entries(group, weathers, backend, workers, args.roof_sun, guard)
            )
            now = time.perf_counter()
            timing["loop_s"] += now - mark
            timing["weight"] += sum(weights[e["case"]["name"]] for e in group)
            mark = now
            _replace(timing_path, json.dumps(timing))
            detail = f"batch of {len(group)} homes done"
            if guard is not None:
                detail += f", longest card launch so far {guard.max_launch_s:.2f} s"
            tracker.update(n_written, detail=detail)

    pool: ProcessPoolExecutor | None = None
    try:
        if guard is not None and guard.skip:
            for case in [c for c in todo if c["name"] in guard.skip]:
                entry = {"case": case, "roofs_exposed": "", "nosun_left": ""}
                note = guard.skip[case["name"]]
                _write([(_res_row(entry, backend, args.roof_sun, note=note), [])])
            todo = [c for c in todo if c["name"] not in guard.skip]
        if workers > 1 and len(todo) > 1:
            n_procs = min(workers, len(todo))
            pool = ProcessPoolExecutor(
                max_workers=n_procs,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_init_worker,
                initargs=(str(bundle), args.roof_sun),
            )
            list(pool.map(time.sleep, [0.5] * n_procs))
        else:
            _init_worker(str(bundle), args.roof_sun)
        mark = time.perf_counter()
        timing["setup_s"] = mark - t_start
        for chunk in _chunks(todo, 4 * workers if pool is not None else 1):
            compiled = (
                pool.map(_compile_case, chunk)
                if pool is not None
                else map(_compile_case, chunk)
            )
            for entry in compiled:
                n_compiled += 1
                if entry["reason"]:
                    row = _res_row(entry, backend, args.roof_sun, note=entry["reason"])
                    _write([(row, [])])
                    continue
                n_zones = len(entry["item"]["zones"])
                key = (entry["sph"], n_zones > LARGE_HOME_ZONES)
                size = _estimate_bytes(entry["item"])
                if key in pending:
                    budget, max_homes = limits[key]
                    if (
                        used[key] + size > budget
                        or len(pending[key]) >= max_homes
                        or (
                            guard is not None
                            and zones_pending[key] + n_zones > guard.zone_cap
                        )
                    ):
                        _flush(key)
                if key not in pending:
                    pending[key], used[key], zones_pending[key] = [], 0, 0
                    limits[key] = _batch_limits(backend)
                pending[key].append(entry)
                used[key] += size
                zones_pending[key] += n_zones
            tracker.update(
                n_written, detail=f"prepared {n_compiled}/{len(todo)} homes"
            )
        for key in list(pending):
            _flush(key)
    except CardStopped as stop:
        assert guard is not None
        if len(stop.entries) == 1:
            guard.exclude(stop.entries[0]["case"]["name"], stop.reason)
        else:
            guard.shrink(_zone_count(stop.entries) // 2)
        _cancel(pool, wait=True)
        print(
            "STOP: the graphics card stopped the last batch (Windows resets a card "
            "that is busy for about 2 seconds). Finished homes are saved. Run the "
            f"same command again; batches will be smaller. Detail: {stop.reason}",
            flush=True,
        )
        raise
    except BaseException:
        _cancel(pool)
        raise
    if pool is not None:
        pool.shutdown(wait=True)

    ordered = [results[c["name"]] for c in cases]
    _replace(res_path, _csv_text(ordered, RES_FIELDS, header=True))
    _replace(
        zones_path,
        _csv_text(
            [z for c in cases for z in zone_results.get(c["stem"], [])],
            ZONE_FIELDS,
            header=True,
        ),
    )
    failed = [r for r in ordered if str(r["rc"]) != "0"]
    tracker.finish(detail=f"ok {len(ordered) - len(failed)} | failed {len(failed)}")
    print(
        f"done: {len(ordered)} homes, {len(failed)} failed -> {res_path}, {zones_path}",
        flush=True,
    )
    if args.sample:
        print(estimate_text(timing, all_cases, len(cases)), flush=True)
    return len(failed)


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, help="unpacked eu_full folder")
    parser.add_argument("--out", required=True, help="output folder")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument(
        "--names", nargs="+", help="home names, or one file with a name per line"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--sample", type=int, help="run N homes spread by size and estimate the rest"
    )
    parser.add_argument(
        "--workers",
        type=int,
        help="compile processes, and CPU threads of the host kernel",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--roof-sun", type=int, choices=(0, 1), default=1)
    args = parser.parse_args(argv)
    try:
        run(args)
    except CardStopped:
        return EXIT_CARD_STOPPED
    return 0


def _command_line() -> None:
    """Exit with 3 after a card stop and 130 after Ctrl+C."""
    try:
        code = main()
    except KeyboardInterrupt:
        print(
            "Stopped by you. Finished homes are saved. Run the same command again "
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
