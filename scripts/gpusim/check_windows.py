"""Check that a Windows PC with an NVIDIA card can run the European homes.

``python scripts/gpusim/check_windows.py --bundle eu_full`` prints one line per
item, compiles the CUDA program, runs a few homes on the card and compares them
with results made on the Mac by the processor path. It ends with PASS (exit 0)
or STOP (exit 1). ``--compare res.csv reference.csv`` compares two result files;
``--compare-us`` does the same for two U.S. ``results.csv`` files.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import random
import re
import shutil
import statistics
import struct
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.gpusim import card_tools

REFERENCE_PATH = Path(__file__).with_name("windows_check_reference.json")
MIN_CARD_BYTES = 3_500_000_000
MIN_CARD_FREE_BYTES = 2_000_000_000
MIN_RAM_BYTES = 7_500_000_000
MIN_DISK_BYTES = 2_000_000_000
WINDOWS_PATH_LIMIT = 259
LONGEST_BUNDLE_FILE = 74
HOME_TOLERANCE = 0.005
ORDER_RTOL = 1.0e-5
ORDER_ATOL_KWH = 1.0e-3
COMPARE_LIMIT = 0.01
SCHEDULE_RX = re.compile(rb"(\.\.[\\/][^,;!\r\n]*\.csv)[ \t]*[,;]")


class Report:
    """Print one line per item and remember whether any was a problem."""

    def __init__(self) -> None:
        self.failed = False

    def ok(self, item: str, text: str) -> None:
        print(f"[OK]      {item}: {text}", flush=True)

    def info(self, item: str, text: str) -> None:
        print(f"[NOTE]    {item}: {text}", flush=True)

    def problem(self, item: str, text: str) -> None:
        self.failed = True
        print(f"[PROBLEM] {item}: {text}", flush=True)

    def check(self, item: str, good: bool, text: str, advice: str) -> bool:
        if good:
            self.ok(item, text)
        else:
            self.problem(item, f"{text}. What to do: {advice}")
        return good


def _gb(n: float) -> str:
    return f"{n / 1e9:.1f} GB"


def check_software(report: Report) -> bool:
    """Python, the Python packages and the optional Rust module."""
    bits = struct.calcsize("P") * 8
    report.check(
        "Python",
        sys.version_info >= (3, 10) and bits == 64,
        f"{platform.python_version()} ({bits} bit)",
        "start with run_eu_windows.bat, which installs Python 3.11",
    )
    try:
        import scripts.gpusim.eu_gpusim_runner
    except Exception as exc:
        report.problem(
            "Program",
            f"does not load ({exc}). What to do: start with run_eu_windows.bat, "
            "and check that the openubem and scripts folders were copied whole",
        )
        return False
    report.ok("Program", "all Python packages load")
    try:
        import _openubem_rust

        report.ok("Rust module", "installed (faster preparation of homes)")
    except ImportError:
        report.info(
            "Rust module",
            "not installed. Nothing to do: results are the same, preparing the "
            "homes is slower",
        )
    return True


def check_card(report: Report) -> bool:
    """CuPy, driver, card name and memory."""
    smi = card_tools.nvidia_smi()
    if smi is None:
        report.info("nvidia-smi", "not found or sees no card")
    else:
        report.ok(
            "NVIDIA driver",
            f"version {smi['driver']}, supports CUDA up to "
            f"{card_tools.version_text(smi['cuda'])}",
        )
    try:
        card = card_tools.cupy_card()
    except card_tools.CardUnavailable as exc:
        report.problem("Graphics card", str(exc))
        return False
    report.ok("Card software (CuPy)", "loads")
    problem = card_tools.driver_problem(card["driver_cuda"])
    if problem:
        report.problem("CUDA version", problem)
        return False
    version = card_tools.version_text(card["driver_cuda"])
    if card["driver_cuda"] < card_tools.BUILD_CUDA:
        report.info(
            "CUDA version",
            f"driver supports {version}, the program was built with "
            f"{card_tools.version_text(card_tools.BUILD_CUDA)}. If the compile "
            f"step below fails: {card_tools.DRIVER_ADVICE}",
        )
    else:
        report.ok("CUDA version", f"driver supports {version}")
    extra = f" ({card['count']} cards, the first is used)" if card["count"] > 1 else ""
    report.ok("Card name", card["name"] + extra)
    report.check(
        "Card memory",
        card["total"] >= MIN_CARD_BYTES,
        f"{_gb(card['total'])} total",
        "use a PC with a card of at least 4 GB",
    )
    report.check(
        "Free card memory",
        card["free"] >= MIN_CARD_FREE_BYTES,
        f"{_gb(card['free'])} free",
        "close other programs that use the card (games, video, 3D tools)",
    )
    return True


def check_machine(report: Report, bundle: Path, out: Path) -> None:
    """Memory, disk space and folder length."""
    ram = card_tools.total_ram_bytes()
    if ram:
        report.check(
            "PC memory", ram >= MIN_RAM_BYTES, _gb(ram), "use a PC with 8 GB or more"
        )
    folder = out.resolve()
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    free = shutil.disk_usage(folder).free
    report.check(
        "Free disk space",
        free >= MIN_DISK_BYTES,
        f"{_gb(free)} free where results go",
        "free at least 2 GB on that drive",
    )
    if sys.platform == "win32":
        length = len(str(bundle.resolve())) + 1 + LONGEST_BUNDLE_FILE
        report.check(
            "Folder path length",
            length <= WINDOWS_PATH_LIMIT,
            f"longest data file path is {length} characters",
            "move the data folder somewhere shorter, for example C:\\Users\\"
            "<you>\\openubem",
        )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scan_bundle(bundle: Path) -> dict[str, Any]:
    """Read every home file of the bundle and list what is missing or damaged."""
    with (bundle / "cases.csv").open(newline="", encoding="utf-8") as handle:
        cases = list(csv.DictReader(handle))
    missing: list[str] = []
    damaged: list[str] = []
    no_schedule: list[str] = []
    listings: dict[str, set[str]] = {}
    n_schedules = 0
    for i, case in enumerate(cases, 1):
        try:
            data = (bundle / "idf" / f"{case['name']}.idf").read_bytes()
        except OSError:
            missing.append(case["name"])
            continue
        if case.get("sha") and hashlib.sha256(data).hexdigest() != case["sha"]:
            damaged.append(case["name"])
            continue
        for ref in SCHEDULE_RX.findall(data):
            parts = re.split(r"[\\/]", ref.decode("utf-8", errors="replace").strip())
            while parts and parts[0] == "..":
                parts.pop(0)
            folder = "/".join(parts[:-1])
            if folder not in listings:
                try:
                    listings[folder] = {p.name for p in (bundle / folder).iterdir()}
                except OSError:
                    listings[folder] = set()
            n_schedules += 1
            if parts[-1] not in listings[folder]:
                no_schedule.append(case["name"])
                break
        if i % 1000 == 0:
            print(f"          ... {i}/{len(cases)} homes read", flush=True)
    return {
        "homes": len(cases),
        "missing": missing,
        "damaged": damaged,
        "no_schedule": no_schedule,
        "schedules": n_schedules,
    }


def check_bundle(report: Report, bundle: Path, reference: dict[str, Any]) -> bool:
    """Home count, home files, schedules and weather files."""
    if not (bundle / "cases.csv").is_file():
        report.problem(
            "Data folder",
            f"no cases.csv in {bundle}. What to do: copy the whole eu_full folder "
            "there, or give its place with -Bundle",
        )
        return False
    print("          Reading the data files, this can take a few minutes ...", flush=True)
    found = scan_bundle(bundle)
    recopy = "copy the eu_full folder again (with OneDrive: 'Always keep on this device')"
    good = report.check(
        "Homes",
        found["homes"] == reference["homes_total"]
        and _sha256(bundle / "cases.csv") == reference["cases_sha256"],
        f"{found['homes']} homes listed, {reference['homes_total']} expected",
        recopy,
    )
    bad = found["missing"] + found["damaged"]
    good &= report.check(
        "Home files",
        not bad,
        f"{len(found['missing'])} missing, {len(found['damaged'])} changed or cut off"
        + (f" (first: {bad[0]})" if bad else ""),
        recopy,
    )
    good &= report.check(
        "Schedules",
        not found["no_schedule"],
        f"{found['schedules']} schedule files listed, {len(found['no_schedule'])} homes "
        "with a missing one",
        recopy,
    )
    wrong = [
        name
        for name, digest in reference["weather_sha256"].items()
        if not (bundle / "weather" / name).is_file()
        or _sha256(bundle / "weather" / name) != digest
    ]
    good &= report.check(
        "Weather files",
        not wrong,
        f"{len(reference['weather_sha256']) - len(wrong)} of "
        f"{len(reference['weather_sha256'])} correct",
        recopy,
    )
    return bool(good)


def _sample_cases(bundle: Path, names: list[str]) -> list[dict[str, str]]:
    with (bundle / "cases.csv").open(newline="", encoding="utf-8") as handle:
        cases = {c["name"]: c for c in csv.DictReader(handle)}
    absent = [n for n in names if n not in cases]
    if absent:
        raise ValueError(f"sample homes not in cases.csv: {absent[0]}")
    return [cases[n] for n in names]


def prepare_sample(bundle: Path, names: list[str], roof_sun: int) -> list[dict[str, Any]]:
    """Compile the sample homes on the processor."""
    from scripts.gpusim import eu_gpusim_runner as runner

    runner._init_worker(str(bundle), roof_sun)
    entries = [runner._compile_case(c) for c in _sample_cases(bundle, names)]
    failed = [e["reason"] for e in entries if e["reason"]]
    if failed:
        raise ValueError(failed[0])
    return entries


def simulate_sample(
    bundle: Path,
    entries: list[dict[str, Any]],
    backend: str,
    roof_sun: int,
    guard: card_tools.LaunchGuard | None = None,
) -> dict[str, dict[str, Any]]:
    """Run prepared homes; return heating per home and per zone."""
    from scripts.gpusim import eu_gpusim_runner as runner

    cache: dict[Any, Any] = {}
    out: dict[str, dict[str, Any]] = {}
    for sph in sorted({e["sph"] for e in entries}):
        group = [e for e in entries if e["sph"] == sph]
        weathers = [
            runner._weather(cache, bundle, e["case"]["epw"], sph) for e in group
        ]
        for row, zones in runner._run_entries(
            group, weathers, backend, 2, roof_sun, guard
        ):
            if row["rc"] != 0:
                raise ValueError(f"{row['name']}: {row['note']}")
            out[row["name"]] = {
                "heat_kwh": float(row["heat_kwh"]),
                "zones": {z["zone"]: float(z["heating_kwh"]) for z in zones},
            }
    return out


def reorder_zones(entry: dict[str, Any], order: list[int]) -> dict[str, Any]:
    """Copy of a prepared home with its zones, and their surfaces, in ``order``."""
    import numpy as np

    item = entry["item"]
    counts = [len(z["surfaces"]) for z in item["zones"]]
    starts = np.concatenate([[0], np.cumsum(counts)]).astype(int)
    rows = np.concatenate([np.arange(starts[i], starts[i + 1]) for i in order])
    new = dict(item)
    new["zones"] = [item["zones"][i] for i in order]
    for key in ("dif_sky", "dif_horizon", "sunlit_u8"):
        if new.get(key) is not None:
            new[key] = new[key][rows]
    return {**entry, "item": new}


def zone_difference(
    first: dict[str, dict[str, Any]], other: dict[str, dict[str, Any]]
) -> tuple[int, float]:
    """(zones over the order tolerance, largest difference in kWh)."""
    over, worst = 0, 0.0
    for name, home in first.items():
        for zone, value in home["zones"].items():
            diff = abs(other[name]["zones"][zone] - value)
            worst = max(worst, diff)
            if not diff <= max(ORDER_ATOL_KWH, ORDER_RTOL * abs(value)):
                over += 1
    return over, worst


def check_kernel(report: Report) -> bool:
    """Compile the real CUDA program."""
    from openubem.gpusim.backends import general_cuda

    print("          Compiling the graphics card program ...", flush=True)
    started = time.perf_counter()
    try:
        general_cuda._compile_general_cuda_module()
    except Exception as exc:
        report.problem(
            "Card program",
            f"does not compile. What to do: {card_tools.DRIVER_ADVICE} "
            f"Detail: {str(exc)[:600]}",
        )
        return False
    report.ok("Card program", f"compiled in {time.perf_counter() - started:.0f} seconds")
    return True


def check_results(
    report: Report,
    bundle: Path,
    reference: dict[str, Any],
    backend: str = "cuda",
) -> None:
    """Sample homes against the Mac results, then the zone-order check."""
    names = list(reference["homes"])
    print(f"          Preparing {len(names)} sample homes ...", flush=True)
    guard = card_tools.LaunchGuard() if backend == "cuda" else None
    try:
        entries = prepare_sample(bundle, names, reference["roof_sun"])
        started = time.perf_counter()
        got = simulate_sample(bundle, entries, backend, reference["roof_sun"], guard)
        seconds = time.perf_counter() - started
    except Exception as exc:
        report.problem("Sample on the card", f"did not finish. Detail: {str(exc)[:600]}")
        return
    homes = {
        n: abs(got[n]["heat_kwh"] / reference["homes"][n]["heat_kwh"] - 1) for n in names
    }
    worst_name = max(homes, key=homes.get)
    report.check(
        "Sample on the card",
        all(d <= HOME_TOLERANCE for d in homes.values()),
        f"{len(names)} homes in {seconds:.0f} seconds, largest difference from the "
        f"Mac results {100 * homes[worst_name]:.3f} % (limit "
        f"{100 * HOME_TOLERANCE} %)",
        "do not run; send this output to the person who maintains the program",
    )
    if guard is not None:
        report.check(
            "Card launch time",
            guard.max_launch_s <= 1.5,
            f"longest launch {guard.max_launch_s:.2f} seconds (Windows stops one at "
            "about 2)",
            "close other programs using the card; the run also shrinks batches itself",
        )
    multi = [e for e in entries if len(e["item"]["zones"]) > 1]
    rng = random.Random(7)
    orders = {
        "same order again": [list(range(len(e["item"]["zones"]))) for e in multi],
        "reversed": [list(range(len(e["item"]["zones"])))[::-1] for e in multi],
        "shuffled": [
            rng.sample(range(len(e["item"]["zones"])), len(e["item"]["zones"]))
            for e in multi
        ],
    }
    base = {e["case"]["name"]: got[e["case"]["name"]] for e in multi}
    total_over, worst = 0, 0.0
    try:
        for order in orders.values():
            moved = [reorder_zones(e, o) for e, o in zip(multi, order)]
            other = simulate_sample(
                bundle, moved, backend, reference["roof_sun"], guard
            )
            over, diff = zone_difference(base, other)
            total_over += over
            worst = max(worst, diff)
    except Exception as exc:
        report.problem("Zone order check", f"did not finish. Detail: {str(exc)[:600]}")
        return
    report.check(
        "Zone order check",
        total_over == 0 and bool(multi),
        f"{len(multi)} homes with several zones, {total_over} zone results changed "
        f"with the order (largest change {worst:.4f} kWh)",
        "do not run; the card does not keep zones in step. Send this output to the "
        "person who maintains the program",
    )


def _heating(path: Path) -> tuple[dict[str, float], set[str]]:
    good: dict[str, float] = {}
    failed: set[str] = set()
    with path.open(newline="", encoding="utf-8-sig", errors="replace") as handle:
        for row in csv.DictReader(handle):
            try:
                if str(row.get("rc", "0")).strip() not in ("0", ""):
                    raise ValueError
                good[row["name"]] = float(row["heat_kwh"])
            except (TypeError, ValueError):
                failed.add(row["name"])
    return good, failed


def compare(res_path: Path, reference_path: Path) -> bool:
    """Print how far ``res_path`` is from ``reference_path``; ``True`` when close."""
    res, res_failed = _heating(res_path)
    ref, _ = _heating(reference_path)
    common = sorted(set(res) & set(ref))
    absent = sorted(set(ref) - set(res) - res_failed)
    failed = sorted(res_failed & set(ref))
    if not common:
        print("STOP: the two files have no home in common.", flush=True)
        return False
    diffs = {
        n: (res[n] / ref[n] - 1 if ref[n] else (0.0 if res[n] == 0 else float("inf")))
        for n in common
    }
    pooled = sum(res[n] for n in common) / sum(ref[n] for n in common) - 1
    median = statistics.median(abs(d) for d in diffs.values())
    over = sorted(
        (n for n in common if not abs(diffs[n]) <= COMPARE_LIMIT),
        key=lambda n: -abs(diffs[n]),
    )
    print(f"Homes compared: {len(common)}")
    print(f"Reference homes not in the results: {len(absent)}; failed: {len(failed)}")
    print(f"Total heating of all compared homes: {100 * pooled:+.3f} % difference")
    print(f"Typical home (median): {100 * median:.3f} % difference")
    print(f"Homes more than {100 * COMPARE_LIMIT:.0f} % apart: {len(over)}")
    for n in over[:10]:
        print(f"  {n}: {100 * diffs[n]:+.2f} %")
    good = not over and not failed and not absent
    if good:
        print("Verdict: good. Every home agrees within 1 %.", flush=True)
    else:
        print(
            "Verdict: look before using. Some homes differ by more than 1 %, failed "
            "or are missing.",
            flush=True,
        )
    return good


def _totals(path: Path) -> dict[tuple[str, str, str], tuple[str, float | None]]:
    out: dict[tuple[str, str, str], tuple[str, float | None]] = {}
    with path.open(newline="", encoding="utf-8-sig", errors="replace") as handle:
        for row in csv.DictReader(handle):
            try:
                total: float | None = float(row["total_eui_kwh_m2"])
            except (TypeError, ValueError):
                total = None
            key = (row.get("geo_cell") or "", row["stem"], row["cell"])
            out[key] = (row["status"], total)
    return out


def compare_us(res_path: Path, reference_path: Path) -> bool:
    """Compare U.S. total energy per building and case; ``True`` when within 1 %."""
    res = _totals(res_path)
    ref = _totals(reference_path)
    common = sorted(set(res) & set(ref))
    buildings = {k[:2] for k in res}
    absent = sorted(k for k in set(ref) - set(res) if k[:2] in buildings)
    unknown = sorted(set(res) - set(ref))
    diffs: dict[tuple[str, str, str], float] = {}
    broken: list[tuple[str, str, str]] = []
    for key in common:
        (status, value), (ref_status, ref_value) = res[key], ref[key]
        if status == ref_status == "ok" and value is not None and ref_value is not None:
            diffs[key] = (
                value / ref_value - 1
                if ref_value
                else (0.0 if value == 0 else float("inf"))
            )
        elif status != ref_status or status == "ok":
            broken.append(key)
    if not diffs:
        print("STOP: the two files have no finished case in common.", flush=True)
        return False
    over = [k for k in diffs if not abs(diffs[k]) <= COMPARE_LIMIT]
    worst = max(diffs, key=lambda k: (diffs[k] != diffs[k], abs(diffs[k])))
    print(f"Cases compared: {len(diffs)} in {len({k[:2] for k in diffs})} buildings")
    print(
        f"Cases missing: {len(absent)}; not in the reference: {len(unknown)}; "
        f"failed or different status: {len(broken)}"
    )
    print(
        f"Worst case: {worst[1]}, {worst[2]}: total energy "
        f"{100 * diffs[worst]:+.3f} % difference"
    )
    print(f"Cases more than {100 * COMPARE_LIMIT:.0f} % apart: {len(over)}")
    good = not (over or absent or unknown or broken)
    if good:
        print("Verdict: good. Every compared case agrees within 1 %.", flush=True)
    else:
        print(
            "Verdict: look before using. Some cases differ by more than 1 %, failed "
            "or are missing.",
            flush=True,
        )
    return good


def make_reference(
    bundle: Path, names: list[str], target: Path, roof_sun: int = 1
) -> None:
    """Write the reference results of ``names`` using the processor path."""
    entries = prepare_sample(bundle, names, roof_sun)
    homes = simulate_sample(bundle, entries, "cpu_host", roof_sun)
    with (bundle / "cases.csv").open(newline="", encoding="utf-8") as handle:
        cases = list(csv.DictReader(handle))
    payload = {
        "made_with": f"processor path, {platform.system()} {platform.machine()}",
        "roof_sun": roof_sun,
        "homes_total": len(cases),
        "cases_sha256": _sha256(bundle / "cases.csv"),
        "weather_sha256": {
            name: _sha256(bundle / "weather" / name)
            for name in sorted({c["epw"] for c in cases})
        },
        "homes": {n: homes[n] for n in names},
    }
    target.write_text(json.dumps(payload, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {target.name}: {len(names)} homes", flush=True)


def run_check(
    bundle: Path,
    out: Path,
    reference_path: Path = REFERENCE_PATH,
    software: Callable[[Report], bool] = check_software,
) -> bool:
    """Print every item; ``True`` when the PC is ready."""
    report = Report()
    ready = software(report)
    card = check_card(report)
    check_machine(report, bundle, out)
    if ready:
        reference = json.loads(reference_path.read_text(encoding="utf-8"))
        data = check_bundle(report, bundle, reference)
        if card and check_kernel(report) and data:
            check_results(report, bundle, reference)
    if report.failed:
        print("\nSTOP: fix the PROBLEM lines above, then run again.", flush=True)
        return False
    print("\nPASS: this PC is ready for the run.", flush=True)
    return True


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", default=str(REPO_ROOT / "eu_full"))
    parser.add_argument("--out", default=str(REPO_ROOT / "eu_results"))
    parser.add_argument("--reference", default=str(REFERENCE_PATH))
    parser.add_argument(
        "--compare", nargs=2, metavar=("RESULTS_CSV", "REFERENCE_CSV")
    )
    parser.add_argument(
        "--compare-us", nargs=2, metavar=("RESULTS_CSV", "REFERENCE_CSV")
    )
    parser.add_argument(
        "--make-reference",
        nargs="+",
        metavar="NAME",
        help="write --reference from these homes (processor path, Mac or Linux)",
    )
    args = parser.parse_args(argv)
    if args.compare:
        return 0 if compare(Path(args.compare[0]), Path(args.compare[1])) else 1
    if args.compare_us:
        return 0 if compare_us(Path(args.compare_us[0]), Path(args.compare_us[1])) else 1
    if args.make_reference:
        make_reference(Path(args.bundle), args.make_reference, Path(args.reference))
        return 0
    return 0 if run_check(Path(args.bundle), Path(args.out), Path(args.reference)) else 1


if __name__ == "__main__":
    sys.exit(main())
