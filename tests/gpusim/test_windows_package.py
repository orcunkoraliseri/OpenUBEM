"""Windows package: card detection, batch limits, check and compare (no card).

CuPy, ``nvidia-smi`` and card failures are faked; where a card result is
needed, the processor kernel stands in for it.
"""

from __future__ import annotations

import csv
import errno
import hashlib
import json
import shutil
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import scripts.gpusim.check_windows as check
import scripts.gpusim.eu_gpusim_runner as runner
import scripts.gpusim.verify_m7c_s2b as m7c
from openubem.gpusim.backends import general_cuda, general_host
from scripts.gpusim import card_tools
from tests.gpusim.test_eu_gpusim_runner import _bundle, _outputs, _rows

GB = 1024**3
CARD = {
    "name": "Fake RTX",
    "driver_cuda": (12, 9),
    "total": 8 * GB,
    "free": 7 * GB,
    "count": 1,
}


@pytest.fixture(scope="module", autouse=True)
def _compiler() -> None:
    try:
        general_host._find_cpp_compiler()
    except RuntimeError as exc:
        pytest.skip(str(exc))


def _fake_cupy(monkeypatch, version: int = 12090, devices: int = 1, error=None):
    def count():
        if error:
            raise RuntimeError(error)
        return devices

    cp = types.ModuleType("cupy")
    cp.cuda = types.SimpleNamespace(
        runtime=types.SimpleNamespace(
            getDeviceCount=count,
            driverGetVersion=lambda: version,
            getDeviceProperties=lambda i: {"name": b"Fake RTX"},
            memGetInfo=lambda: (3 * GB, 4 * GB),
        )
    )
    monkeypatch.setitem(sys.modules, "cupy", cp)


def _fake_smi(monkeypatch, cuda: str | None = "12.9") -> None:
    def run(cmd):
        if cuda is None:
            return ""
        if len(cmd) > 1:
            return "Fake RTX, 576.02, 4096, 3800\n"
        return f"| Driver Version: 576.02   CUDA Version: {cuda} |"

    monkeypatch.setattr(card_tools, "_smi_path", lambda: "nvidia-smi" if cuda else None)
    monkeypatch.setattr(card_tools, "_run", run)


def _host_as_card(monkeypatch, fail=None) -> None:
    """Make ``backend="cuda"`` run on the processor; ``fail(batch)`` may raise."""

    def simulate(batch, weathers, backend, workers):
        if fail is not None:
            fail(batch)
        return general_host.run_general_host(batch, weathers, max_workers=2)

    monkeypatch.setattr(runner, "_simulate_batch", simulate)
    monkeypatch.setattr(runner, "resolve_backend", lambda device: "cuda")
    monkeypatch.setattr(runner, "_prepare_card", lambda: None)
    monkeypatch.setattr(runner, "_batch_limits", lambda backend: (10**9, 256))


def _main(bundle: Path, out: Path, *extra: str) -> int:
    return runner.main(
        ["--bundle", str(bundle), "--out", str(out), "--workers", "1", *extra]
    )


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _bundle(tmp_path_factory.mktemp("win bundle"))


@pytest.fixture(scope="module")
def plain(bundle: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("plain")
    _main(bundle, out, "--device", "cpu")
    return out


def test_nvidia_smi_is_parsed(monkeypatch):
    _fake_smi(monkeypatch, "12.4")
    smi = card_tools.nvidia_smi()
    assert smi["name"] == "Fake RTX" and smi["driver"] == "576.02"
    assert smi["cuda"] == (12, 4) and smi["total_mb"] == 4096
    _fake_smi(monkeypatch, None)
    assert card_tools.nvidia_smi() is None


def test_card_problems_are_plain_messages(monkeypatch):
    _fake_smi(monkeypatch, None)
    _fake_cupy(monkeypatch)
    assert card_tools.card_problem() is None
    _fake_cupy(monkeypatch, version=11080)
    assert "too old" in card_tools.card_problem()
    _fake_cupy(monkeypatch, error="cudaErrorNoDevice")
    assert "No NVIDIA graphics card" in card_tools.card_problem()
    _fake_smi(monkeypatch, "11.0")
    _fake_cupy(monkeypatch, error="cudaErrorInsufficientDriver")
    assert "Update the NVIDIA driver" in card_tools.card_problem()
    monkeypatch.setitem(sys.modules, "cupy", None)
    assert "did not load" in card_tools.card_problem()


@pytest.mark.parametrize("device", ["auto", "cuda", "cpu"])
def test_windows_never_falls_back_to_the_processor(monkeypatch, device):
    monkeypatch.setattr(runner, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(card_tools, "card_problem", lambda: "No NVIDIA card.")
    with pytest.raises(SystemExit, match="STOP"):
        runner.resolve_backend(device)
    monkeypatch.setattr(card_tools, "card_problem", lambda: None)
    if device != "cpu":
        assert runner.resolve_backend(device) == "cuda"


def test_launch_guard_shrinks_grows_and_is_kept(tmp_path):
    state = tmp_path / "card_limit.json"
    guard = card_tools.LaunchGuard(state)
    guard.observe(2.0, 2000)
    assert guard.zone_cap == 700
    guard.observe(0.1, 700)
    assert guard.zone_cap == 1051
    guard.shrink(100)
    guard.exclude("home", "card: launch timed out")
    again = card_tools.LaunchGuard(state, resume=True)
    assert again.zone_cap == 100 and again.skip == {"home": "card: launch timed out"}
    assert card_tools.LaunchGuard(state, resume=False).skip == {}
    assert not state.exists()


def test_out_of_memory_splits_until_it_fits(bundle, plain, tmp_path, monkeypatch):
    class OutOfMemoryError(MemoryError):
        pass

    sizes: list[int] = []

    def fail(batch):
        sizes.append(batch.batch_size)
        if batch.batch_size > 1:
            raise OutOfMemoryError("Out of memory allocating 1,000,000 bytes")

    _host_as_card(monkeypatch, fail)
    assert _main(bundle, tmp_path) == 0
    assert max(sizes) > 1
    assert all(row["rc"] == "0" for row in _rows(tmp_path / "res.csv"))
    assert (tmp_path / "zones.csv").read_bytes() == (plain / "zones.csv").read_bytes()
    assert json.loads((tmp_path / "card_limit.json").read_text())["zone_cap"] < 2000


def test_one_home_that_does_not_fit_is_listed(bundle, tmp_path, monkeypatch):
    def fail(batch):
        if "XX_bbbb" in batch.building_ids:
            raise RuntimeError("cudaErrorMemoryAllocation: out of memory")

    _host_as_card(monkeypatch, fail)
    assert _main(bundle, tmp_path) == 0
    rows = {r["name"]: r for r in _rows(tmp_path / "res.csv")}
    assert "out of memory" in rows["XX_bbbb"]["note"]
    assert [r["rc"] for n, r in rows.items() if n != "XX_bbbb"] == ["0", "0"]


def test_card_stop_exits_3_and_resume_finishes(bundle, plain, tmp_path, monkeypatch):
    def dead(batch):
        raise RuntimeError("CUDA_ERROR_LAUNCH_TIMEOUT: the launch timed out")

    _host_as_card(monkeypatch, dead)
    assert _main(bundle, tmp_path, "--resume") == runner.EXIT_CARD_STOPPED
    assert json.loads((tmp_path / "card_limit.json").read_text())["zone_cap"] == 1
    _host_as_card(monkeypatch)
    assert _main(bundle, tmp_path, "--resume") == 0
    assert (tmp_path / "zones.csv").read_bytes() == (plain / "zones.csv").read_bytes()


def test_a_home_that_stops_the_card_alone_is_skipped(bundle, tmp_path, monkeypatch):
    def dead(batch):
        if "XX_bbbb" in batch.building_ids:
            raise RuntimeError("cudaErrorLaunchFailure: unspecified launch failure")

    _host_as_card(monkeypatch, dead)
    codes = []
    for _ in range(5):
        codes.append(_main(bundle, tmp_path, "--resume"))
        if codes[-1] == 0:
            break
    assert codes[-1] == 0 and set(codes[:-1]) == {runner.EXIT_CARD_STOPPED}
    rows = {r["name"]: r for r in _rows(tmp_path / "res.csv")}
    assert rows["XX_bbbb"]["note"].startswith("card:")
    assert sum(r["rc"] == "0" for r in rows.values()) == len(rows) - 1


def test_locked_result_file_is_waited_for(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    calls = []

    def action():
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("in use")

    runner._when_unlocked(action, tmp_path / "res.csv")
    assert len(calls) == 3 and "Excel" in capsys.readouterr().out


def test_sample_is_spread_by_size_and_timed(bundle, tmp_path, capsys):
    cases = [{"name": f"h{i:03d}", "bytes": str(1000 - i)} for i in range(100)]
    picked = [c["name"] for c in runner.sample_cases(cases, 10)]
    assert picked == [f"h{i:03d}" for i in range(0, 100, 10)]
    _main(bundle, tmp_path, "--device", "cpu", "--sample", "2", "--resume")
    out = capsys.readouterr().out
    assert len(_rows(tmp_path / "res.csv")) == 2
    assert "Rough estimate for all 3 homes" in out


def test_homes_compile_without_torch_and_rust(bundle, monkeypatch):
    monkeypatch.setenv("OPENUBEM_RUST_BACKEND", "off")
    monkeypatch.setitem(sys.modules, "torch", None)
    runner._init_worker(str(bundle), 1)
    with (bundle / "cases.csv").open(newline="") as handle:
        case = next(csv.DictReader(handle))
    assert runner._compile_case(case)["reason"] == ""


@pytest.fixture(scope="module")
def check_case(tmp_path_factory: pytest.TempPathFactory):
    """A bundle with a one-zone and a multi-zone home, and its reference."""
    root = _bundle(tmp_path_factory.mktemp("check bundle"))
    duplex = m7c._build_2storey_duplex_idf(m7c.BOLOGNA_EPW, "duplex")
    (root / "idf" / "XX_dup.idf").write_text(duplex, encoding="utf-8")
    shutil.copy(m7c.BOLOGNA_EPW, root / "weather" / m7c.BOLOGNA_EPW.name)
    with (root / "cases.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows.append(
        dict(rows[0], name="XX_dup", stem="dup", epw=m7c.BOLOGNA_EPW.name)
    )
    for row in rows:
        data = (root / "idf" / f"{row['name']}.idf").read_bytes()
        row["sha"] = hashlib.sha256(data).hexdigest()
    with (root / "cases.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    reference = root.parent / f"{root.name}.json"
    check.make_reference(root, [rows[0]["name"], "XX_dup"], reference)
    return root, reference


def _check(monkeypatch, root: Path, reference: Path, out: Path) -> bool:
    _host_as_card(monkeypatch)
    _fake_smi(monkeypatch)
    monkeypatch.setattr(card_tools, "cupy_card", lambda: dict(CARD))
    monkeypatch.setattr(general_cuda, "_compile_general_cuda_module", lambda: None)
    return check.run_check(root, out, reference)


def test_check_passes(check_case, tmp_path, monkeypatch, capsys):
    root, reference = check_case
    assert _check(monkeypatch, root, reference, tmp_path), capsys.readouterr().out
    out = capsys.readouterr().out
    assert "PASS" in out and "Zone order check: 1 homes" in out


def test_check_stops_on_wrong_card_result(check_case, tmp_path, monkeypatch, capsys):
    root, reference = check_case
    wrong = json.loads(reference.read_text())
    wrong["homes"]["XX_dup"]["heat_kwh"] *= 1.02
    changed = tmp_path / "ref.json"
    changed.write_text(json.dumps(wrong))
    assert not _check(monkeypatch, root, changed, tmp_path)
    assert "[PROBLEM] Sample on the card" in capsys.readouterr().out


def test_check_stops_on_damaged_data(check_case, tmp_path, monkeypatch, capsys):
    root, reference = check_case
    copy = Path(shutil.copytree(root, tmp_path / "copy"))
    next((copy / "schedules").rglob("gain.csv")).unlink()
    (copy / "idf" / "XX_dup.idf").write_text("cut off")
    assert not _check(monkeypatch, copy, reference, tmp_path)
    out = capsys.readouterr().out
    assert "[PROBLEM] Home files" in out and "[PROBLEM] Schedules" in out


def test_check_stops_without_a_card(check_case, tmp_path, monkeypatch, capsys):
    root, reference = check_case
    _fake_smi(monkeypatch, None)
    _fake_cupy(monkeypatch, error="cudaErrorNoDevice")
    assert not check.run_check(root, tmp_path, reference)
    out = capsys.readouterr().out
    assert "No NVIDIA graphics card" in out and "STOP:" in out


def test_check_stops_on_old_driver(check_case, tmp_path, monkeypatch, capsys):
    root, reference = check_case
    _fake_smi(monkeypatch, "11.8")
    _fake_cupy(monkeypatch, version=11080)
    assert not check.run_check(root, tmp_path, reference)
    out = capsys.readouterr().out
    assert "too old" in out and "STOP:" in out


def test_check_stops_on_full_disk(check_case, tmp_path, monkeypatch, capsys):
    root, reference = check_case
    usage = shutil.disk_usage(tmp_path)._replace(free=500_000_000)
    monkeypatch.setattr(check.shutil, "disk_usage", lambda path: usage)
    assert not _check(monkeypatch, root, reference, tmp_path)
    out = capsys.readouterr().out
    assert "[PROBLEM] Free disk space" in out and "STOP:" in out


def test_full_disk_mid_run_keeps_finished_homes_and_resumes(
    bundle, plain, tmp_path, monkeypatch
):
    _host_as_card(monkeypatch)
    monkeypatch.setattr(runner, "_batch_limits", lambda backend: (10**9, 1))
    real_append = runner._append
    calls = {"res": 0}

    def fail_on_second_res(path: Path, text: str) -> None:
        if path.name == "res.csv":
            calls["res"] += 1
            if calls["res"] == 2:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write("XX_partial,cut")
                raise OSError(errno.ENOSPC, "No space left on device")
        real_append(path, text)

    monkeypatch.setattr(runner, "_append", fail_on_second_res)
    with pytest.raises(OSError, match="No space left on device"):
        _main(bundle, tmp_path, "--resume")
    assert len(runner._read_rows(tmp_path / "res.csv")) == 1
    monkeypatch.setattr(runner, "_append", real_append)
    assert _main(bundle, tmp_path, "--resume") == 0
    assert all(row["rc"] == "0" for row in _rows(tmp_path / "res.csv"))
    assert len(_rows(tmp_path / "res.csv")) == 3
    assert (tmp_path / "zones.csv").read_bytes() == (plain / "zones.csv").read_bytes()


def test_compare_verdicts(plain, tmp_path, capsys):
    assert check.compare(plain / "res.csv", plain / "res.csv")
    rows = _rows(plain / "res.csv")
    rows[0]["heat_kwh"] = str(float(rows[0]["heat_kwh"]) * 1.05)
    other = tmp_path / "res.csv"
    with other.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    assert not check.compare(other, plain / "res.csv")
    out = capsys.readouterr().out
    assert "Homes more than 1 % apart: 1" in out and "+5.00 %" in out


def test_start_files_are_plain_ascii():
    folder = Path(runner.__file__).parent
    assert (folder / "run_eu_windows.ps1").read_bytes().isascii()
    bat = (folder / "run_eu_windows.bat").read_bytes()
    assert bat.isascii() and b"-ExecutionPolicy Bypass" in bat
    stripped = bat.replace(b"\r\n", b"")
    assert b"\n" not in stripped and b"\r" not in stripped


SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "gpusim"


@pytest.mark.parametrize("name", ["run_us_windows.ps1", "run_eu_windows.ps1"])
def test_wheel_is_installed_after_every_sync(name):
    text = (SCRIPTS / name).read_text(encoding="ascii")
    order = [
        text.index("& $Uv sync --frozen"),
        text.index("-Filter 'openubem_rust-*.whl'"),
        text.index("& $Uv pip install --no-deps --python $Python $Wheel.FullName"),
        text.index('& $Python -c "import _openubem_rust"'),
        text.index("Shading will be much slower. Continuing."),
        text.index("Step 2 of 4"),
    ]
    assert order == sorted(order)


def test_us_start_file_uses_the_transfer_folder():
    text = (SCRIPTS / "run_us_windows.ps1").read_text(encoding="ascii")
    default = text.index("$Cases = Join-Path $IdfRoot 'cases.csv'")
    assert default < text.index("paper_scenario_case_list_2026-10-21.csv")
    assert "Join-Path $IdfRoot 'sample40_reference.csv'" in text
    assert "--compare-us (Join-Path $SampleOut 'results.csv') $Reference" in text
    assert text.index("--compare-us") < text.index("if ($SampleOnly)")


def _us_results(path: Path, rows: list[tuple[str, str, str, str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["geo_cell", "stem", "cell", "status", "total_eui_kwh_m2"])
        writer.writerows([["g", *row] for row in rows])
    return path


def test_us_compare_verdicts(tmp_path, capsys):
    rows = [
        ("a", "baseline", "ok", "100.0"),
        ("a", "led", "ok", "90.0"),
        ("b", "baseline", "ok", "50.0"),
        ("c", "baseline", "uncovered", ""),
    ]
    ref = _us_results(tmp_path / "ref.csv", rows)

    def verdict(changed):
        res = _us_results(tmp_path / "res.csv", changed)
        code = check.main(["--compare-us", str(res), str(ref)])
        return code, capsys.readouterr().out

    code, out = verdict(rows)
    assert code == 0 and "Verdict: good" in out
    code, out = verdict([rows[0], ("a", "led", "ok", "91.8"), *rows[2:]])
    assert code == 1 and "Worst case: a, led: total energy +2.000 %" in out
    assert "look before using" in out
    assert verdict([rows[0], ("a", "led", "ok", "90.8"), *rows[2:]])[0] == 0
    assert verdict([*rows[:2], rows[3]])[0] == 0
    assert verdict([rows[0], *rows[2:]])[0] == 1
    assert verdict([rows[0], ("a", "led", "failed", ""), *rows[2:]])[0] == 1
    assert verdict([*rows, ("d", "baseline", "ok", "1.0")])[0] == 1
    assert verdict([("z", "baseline", "ok", "1.0")])[0] == 1


def test_us_start_file_is_plain_ascii():
    assert (SCRIPTS / "run_us_windows.ps1").read_bytes().isascii()


def test_launch_guard_recovers_after_one_slow_building(tmp_path):
    guard = card_tools.LaunchGuard(tmp_path / "card_limit.json")
    guard.observe(1.4, 3)
    assert guard.ceiling == 3
    for _ in range(40):
        guard.observe(0.1, guard.zone_cap)
    assert guard.zone_cap > 1_000


def test_launch_guard_stays_below_a_batch_that_did_not_fit(tmp_path):
    state = tmp_path / "card_limit.json"
    guard = card_tools.LaunchGuard(state)
    guard.shrink(200)
    for _ in range(40):
        guard.observe(0.1, guard.zone_cap)
    assert guard.zone_cap == guard.ceiling == 300
    again = card_tools.LaunchGuard(state, resume=True)
    again.observe(0.1, 300)
    assert again.ceiling == 300


def test_reorder_zones_moves_every_surface_array():
    item = {
        "zones": [{"surfaces": [0, 1]}, {"surfaces": [2]}],
        "dif_sky": np.array([0, 1, 2]),
        "dif_horizon": np.array([0, 1, 2]),
        "sunlit_u8": np.array([0, 1, 2]),
    }
    new = check.reorder_zones({"item": item}, [1, 0])["item"]
    for key in ("dif_sky", "dif_horizon", "sunlit_u8"):
        assert new[key].tolist() == [2, 0, 1]
