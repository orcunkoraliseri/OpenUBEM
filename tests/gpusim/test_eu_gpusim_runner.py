"""Tests of the packed European home runner on small synthetic bundles (PLAN T22)."""

from __future__ import annotations

import csv
import dataclasses
import shutil
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim.general_model import pack_compiled_general_buildings
from openubem.gpusim.schedules import resolve_schedule_path
from scripts.gpusim import eu_gpusim_runner as runner

REPO = Path(__file__).resolve().parents[2]
EPW = "es_madrid_2009_2010_y2010.epw"
HOMES = {"XX_aaaa": (6.0, 5.0), "XX_bbbb": (8.0, 6.0), "XX_cccc": (10.0, 7.0)}


def _surface(name: str, kind: str, boundary: str, sun: str, wind: str, verts) -> str:
    coords = ", ".join(f"{v}" for point in verts for v in point)
    return (
        f"BUILDINGSURFACE:DETAILED, {name}, {kind}, C_{kind}, Z_F0_dwelling_0, , "
        f"{boundary}, , {sun}, {wind}, autocalculate, autocalculate, {coords};\n"
    )


def _idf(stem: str, w: float, d: float, h: float = 3.0) -> str:
    sun = ("outdoors", "SunExposed", "WindExposed")
    walls = [
        [(0, 0, h), (0, 0, 0), (w, 0, 0), (w, 0, h)],
        [(w, 0, h), (w, 0, 0), (w, d, 0), (w, d, h)],
        [(w, d, h), (w, d, 0), (0, d, 0), (0, d, h)],
        [(0, d, h), (0, d, 0), (0, 0, 0), (0, 0, h)],
    ]
    head = f"""Version, 23.1;
SimulationControl, Yes, Yes, Yes, No, Yes, No, 1;
Building, Synthetic, 0, City, , , FullExterior, , ;
ShadowCalculation, PolygonClipping, Periodic, 1;
HeatBalanceAlgorithm, ConductionTransferFunction, 200, 0.1, 10000000;
Timestep, 6;
Site:Location, Madrid, 40.45, -3.55, 1, 609;
RunPeriod, RunPeriod1, 1, 1, , 12, 31, , Sunday, No, No, No, Yes, Yes;
ScheduleTypeLimits, Any Number;
SCHEDULE:CONSTANT, AlwaysOn, , 1;
SCHEDULE:CONSTANT, CoolingOff, , 0;
SCHEDULE:FILE, Gain, Any Number, ../../schedules/{stem}/gain.csv, 1, 0, 8760, Comma, No, 60, Yes;
MATERIAL, M_Mass, MediumRough, 0.1, 1, 1800, 900, 0.9, 0.7, 0.7;
MATERIAL:NOMASS, M_wall, MediumRough, 1.9, 0.9, 0.7, 0.7;
MATERIAL:NOMASS, M_roof, MediumRough, 2.1, 0.9, 0.7, 0.7;
MATERIAL:NOMASS, M_floor, MediumRough, 1.9, 0.9, 0.7, 0.7;
WINDOWMATERIAL:SIMPLEGLAZINGSYSTEM, M_win, 2.8, 0.8, 0.8;
CONSTRUCTION, C_wall, M_wall;
CONSTRUCTION, C_roof, M_roof;
CONSTRUCTION, C_floor, M_floor;
CONSTRUCTION, C_window, M_win;
CONSTRUCTION, C_mass, M_Mass;
GlobalGeometryRules, UpperLeftCorner, CounterClockWise, World;
ZONE, Z_F0_dwelling_0, 0, 0, 0, 0, 1, 1, autocalculate, autocalculate, autocalculate, , , Yes;
"""
    body = "".join(
        _surface(f"Wall{i}", "wall", sun[0], sun[1], sun[2], verts)
        for i, verts in enumerate(walls)
    )
    body += _surface(
        "Floor", "floor", "ground", "NoSun", "NoWind",
        [(0, 0, 0), (0, d, 0), (w, d, 0), (w, 0, 0)],
    )
    body += _surface(
        "Roof", "roof", "outdoors", "NoSun", "WindExposed",
        [(0, d, h), (0, 0, h), (w, 0, h), (w, d, h)],
    )
    tail = f"""FENESTRATIONSURFACE:DETAILED, Win, Window, C_window, Wall0, , autocalculate, , 1, autocalculate, 1, 0, 2, 1, 0, 1, 3, 0, 1, 3, 0, 2;
INTERNALMASS, Mass, C_mass, Z_F0_dwelling_0, , {w * d / 3};
OTHEREQUIPMENT, Gains, Electricity, Z_F0_dwelling_0, Gain, Watts/Area, , 1, , 0, 0, 0, 0, Gains;
ZONEVENTILATION:DESIGNFLOWRATE, Vent, Z_F0_dwelling_0, AlwaysOn, AirChanges/Hour, , , , 0.6, Natural, 0, 1, 1, 0, 0, 0, -100, , 100, , -100, , -100, , 100, , 40;
HVACTEMPLATE:THERMOSTAT, Heat, , 20, , 50;
HVACTEMPLATE:ZONE:IDEALLOADSAIRSYSTEM, Z_F0_dwelling_0, Heat, AlwaysOn, 50, 13, 0.0156, 0.0077, NoLimit, , , NoLimit, , , AlwaysOn, CoolingOff, ConstantSensibleHeatRatio, 0.7, 60, None, 30, None, 0.00944, 0.0, 0, , None, NoEconomizer, None, 0.70, 0.65;
"""
    return head + body + tail


def _bundle(root: Path, broken: tuple[str, ...] = ()) -> Path:
    for sub in ("idf", "schedules", "weather"):
        (root / sub).mkdir(parents=True)
    shutil.copy(REPO / "openubem" / "data" / "weather" / EPW, root / "weather" / EPW)
    rows = []
    for name, (w, d) in list(HOMES.items()) + [(n, (5.0, 5.0)) for n in broken]:
        stem = name.split("_", 1)[1]
        (root / "schedules" / stem).mkdir()
        if name not in broken:
            (root / "schedules" / stem / "gain.csv").write_text("3.0\n" * 8760)
        (root / "idf" / f"{name}.idf").write_text(_idf(stem, w, d))
        rows.append(
            {
                "name": name,
                "city": "XX-CITY",
                "building_id": f"way/{stem}",
                "stem": stem,
                "epw": EPW,
                "area": w * d,
            }
        )
    with (root / "cases.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return root


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _bundle(tmp_path_factory.mktemp("bundle"), broken=("XX_dddd",))


def _run(bundle: Path, out: Path, *extra: str) -> None:
    runner.main(
        ["--bundle", str(bundle), "--out", str(out), "--device", "cpu", "--workers", "1"]
        + list(extra)
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _outputs(out: Path) -> tuple[bytes, bytes]:
    return (out / "res.csv").read_bytes(), (out / "zones.csv").read_bytes()


@pytest.fixture(scope="module")
def full_run(bundle: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("full")
    _run(bundle, out)
    return out


def test_expose_roofs_flips_only_the_outdoor_roof() -> None:
    text = _idf("aaaa", 6.0, 5.0)
    updated, changed, left = runner.expose_roofs(text)
    assert (changed, left) == (1, 0)
    assert runner.count_dark_outdoor_roofs(text) == 1
    assert "Roof, roof, C_roof, Z_F0_dwelling_0, , outdoors, , SunExposed, WindExposed" in updated
    assert "ground, , NoSun, NoWind" in updated


@pytest.mark.parametrize(
    "raw",
    ["../../schedules/s1/g.csv", "..\\..\\schedules\\s1\\g.csv", "schedules/s1/g.csv"],
)
def test_schedule_lookup_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    target = tmp_path / "bundle" / "schedules" / "s1" / "g.csv"
    target.parent.mkdir(parents=True)
    target.write_text("1\n")
    monkeypatch.chdir(tmp_path)
    assert resolve_schedule_path(raw, [tmp_path / "bundle"]) == target


def test_schedule_lookup_basename_and_missing(tmp_path: Path) -> None:
    (tmp_path / "g_only.csv").write_text("1\n")
    found = resolve_schedule_path("C:\\elsewhere\\g_only.csv", [tmp_path])
    assert found == tmp_path / "g_only.csv"
    with pytest.raises(FileNotFoundError):
        resolve_schedule_path("../../schedules/s9/none.csv", [tmp_path])


def test_run_writes_homes_zones_and_lists_the_failed_home(full_run: Path) -> None:
    rows = {r["name"]: r for r in _rows(full_run / "res.csv")}
    assert list(rows) == list(HOMES) + ["XX_dddd"]
    assert rows["XX_dddd"]["rc"] == "1"
    assert "Could not locate Schedule:File" in rows["XX_dddd"]["note"]
    zones = _rows(full_run / "zones.csv")
    assert len(zones) == len(HOMES)
    for zone in zones:
        row = rows[f"XX_{zone['stem']}"]
        assert row["rc"] == "0" and row["roofs_exposed"] == "1"
        assert float(zone["heating_kwh"]) == pytest.approx(float(row["heat_kwh"]), rel=1e-5)
        assert float(zone["heating_kwh"]) > 0.0
        assert (zone["floor"], zone["dwelling"]) == ("0", "0")
    assert (full_run / "progress.json").is_file()


def test_roof_sun_off_heats_more(bundle: Path, full_run: Path, tmp_path: Path) -> None:
    _run(bundle, tmp_path, "--roof-sun", "0", "--names", "XX_bbbb")
    off = _rows(tmp_path / "res.csv")[0]
    on = {r["name"]: r for r in _rows(full_run / "res.csv")}["XX_bbbb"]
    assert (off["roofs_exposed"], off["nosun_left"]) == ("0", "1")
    assert float(off["heat_kwh"]) > float(on["heat_kwh"])


def test_resume_gives_the_same_files(
    bundle: Path, full_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner._simulate_batch
    calls = []

    def _interrupted(*args):
        if calls:
            raise KeyboardInterrupt
        calls.append(1)
        return real(*args)

    monkeypatch.setattr(runner, "CPU_BATCH_HOMES", 1)
    monkeypatch.setattr(runner, "_simulate_batch", _interrupted)
    with pytest.raises(KeyboardInterrupt):
        _run(bundle, tmp_path)
    assert sum(r["rc"] == "0" for r in _rows(tmp_path / "res.csv")) == 1
    with (tmp_path / "res.csv").open("a") as handle:
        handle.write("XX_bbbb,XX-CI")
    monkeypatch.setattr(runner, "_simulate_batch", real)
    _run(bundle, tmp_path, "--resume")
    assert _outputs(tmp_path) == _outputs(full_run)


def test_resume_refuses_other_roof_option(bundle: Path, tmp_path: Path) -> None:
    _run(bundle, tmp_path, "--names", "XX_aaaa")
    with pytest.raises(SystemExit, match="roof_sun"):
        _run(bundle, tmp_path, "--names", "XX_aaaa", "--resume", "--roof-sun", "0")


def test_process_pool_gives_the_same_files(
    bundle: Path, full_run: Path, tmp_path: Path
) -> None:
    runner.main(
        ["--bundle", str(bundle), "--out", str(tmp_path), "--device", "cpu", "--workers", "2"]
    )
    assert _outputs(tmp_path) == _outputs(full_run)


def test_memory_error_splits_the_batch(
    bundle: Path, full_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner._simulate_batch

    def _small_card(batch, *args):
        if batch.batch_size > 1:
            raise MemoryError("card full")
        return real(batch, *args)

    monkeypatch.setattr(runner, "_simulate_batch", _small_card)
    _run(bundle, tmp_path)
    assert _outputs(tmp_path) == _outputs(full_run)


def test_home_that_cannot_be_simulated_is_listed(
    bundle: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _no_room(*args):
        raise MemoryError("card full")

    monkeypatch.setattr(runner, "_simulate_batch", _no_room)
    _run(bundle, tmp_path, "--names", "XX_aaaa", "XX_bbbb")
    rows = _rows(tmp_path / "res.csv")
    assert [r["rc"] for r in rows] == ["1", "1"]
    assert all(r["note"] == "simulate: MemoryError: card full" for r in rows)


def test_memory_estimate_covers_the_packed_batch(bundle: Path) -> None:
    runner._init_worker(str(bundle), 1)
    entry = runner._compile_case(_rows(bundle / "cases.csv")[0])
    assert entry["reason"] == ""
    assert entry["sph"] == 6
    batch = pack_compiled_general_buildings([entry["item"]], np.zeros(1, dtype=np.int32))
    packed = sum(
        value.nbytes
        for field in dataclasses.fields(batch)
        if not field.name.startswith("bldg_")
        and isinstance(value := getattr(batch, field.name), np.ndarray)
    )
    assert packed <= runner._estimate_bytes(entry["item"]) <= 2 * packed


def test_cuda_budget_and_call(monkeypatch: pytest.MonkeyPatch) -> None:
    free = 4 * 1024**3 - 500 * 1024**2
    pool = types.SimpleNamespace(free_all_blocks=lambda: None)
    fake = types.SimpleNamespace(
        get_default_memory_pool=lambda: pool,
        cuda=types.SimpleNamespace(
            runtime=types.SimpleNamespace(memGetInfo=lambda: (free, 4 * 1024**3))
        ),
    )
    monkeypatch.setitem(sys.modules, "cupy", fake)
    budget, max_homes = runner._batch_limits("cuda")
    assert budget == int(free * runner.CUDA_FREE_FRACTION) < free
    assert max_homes == runner.CUDA_BATCH_HOMES
    seen = {}
    monkeypatch.setattr(
        runner, "run_general_cuda", lambda b, w, **kw: seen.update(batch=b, kw=kw)
    )
    runner._simulate_batch("batch", [], "cuda", 1)
    assert seen == {"batch": "batch", "kw": {"zone_parallel": True}}


def test_names_file_and_limit(bundle: Path, tmp_path: Path) -> None:
    cases = _rows(bundle / "cases.csv")
    listing = tmp_path / "names.txt"
    listing.write_text("name\nXX_cccc\nXX_aaaa\n")
    picked = runner.select_cases(cases, [str(listing)], None)
    assert [c["name"] for c in picked] == ["XX_aaaa", "XX_cccc"]
    assert len(runner.select_cases(cases, None, 2)) == 2
    with pytest.raises(SystemExit):
        runner.select_cases(cases, ["XX_zzzz"], None)
