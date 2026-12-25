"""The U.S. ``run`` command: resume, parts, retries, card detection, listing."""

from __future__ import annotations

import csv
import sys
import types
from pathlib import Path

import pytest

import scripts.gpusim.us_gpusim_runner as runner

SCENARIOS = ("infiltration", "lighting")


def _case_list(tmp_path: Path, n: int) -> tuple[Path, Path]:
    idf_root = tmp_path / "idfs"
    idf_root.mkdir()
    path = tmp_path / "cases.csv"
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "cell",
                "geo_cell",
                "stem",
                "archetype",
                "city",
                "floor_area_m2",
                "epw_name",
                "idf_path",
                "source",
            ]
        )
        for i in range(n):
            (idf_root / f"way_{i}.idf").write_text("x" * (i + 1))
            for scenario in SCENARIOS:
                writer.writerow(
                    [
                        scenario,
                        "nyc_centre",
                        f"way_{i}",
                        "SmallOffice",
                        "nyc",
                        100 + i,
                        "a.epw",
                        f"way_{i}.idf",
                        "base",
                    ]
                )
    return idf_root, path


@pytest.fixture
def fake_engine(monkeypatch, tmp_path: Path) -> dict:
    state: dict = {"simulated": [], "fail": None, "uncovered": set()}
    epw = tmp_path / "a.epw"
    epw.write_text("weather")

    def prepare(building):
        return {
            "building": building,
            "item": {"zones": [{}]},
            "reason": "",
            "idf_sha256": runner.hashlib.sha256(
                Path(building["idf_file"]).read_bytes()
            ).hexdigest(),
        }

    def simulate(entries, context):
        if state["fail"]:
            state["fail"](entries)
        rows = []
        for entry in entries:
            stem = entry["building"]["stem"]
            for cell in entry["building"]["cells"]:
                state["simulated"].append((stem, cell))
                rows.append(
                    runner._finish_case(
                        entry,
                        cell,
                        context["backend"],
                        lambda: {
                            "hvac_covered": stem not in state["uncovered"],
                            "total_eui_kwh_m2": 1.5,
                        },
                    )
                )
        return rows

    monkeypatch.setattr(runner, "_prepare_building", prepare)
    monkeypatch.setattr(runner, "_simulate_entries", simulate)
    monkeypatch.setattr(runner, "_entry_bytes", lambda entry: 1)
    monkeypatch.setattr(runner, "_init_compile_worker", lambda *a: None)
    monkeypatch.setattr(runner, "load_epw_weather", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_resolve_epw_paths", lambda names, dirs: {n: epw for n in names})
    return state


def _run(idf_root: Path, cases: Path, out: Path, *extra: str) -> int:
    return runner.main(
        [
            "run",
            "--idf-root",
            str(idf_root),
            "--cases",
            str(cases),
            "--out-dir",
            str(out),
            "--device",
            "cpu",
            "--workers",
            "1",
            *extra,
        ]
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _keys(rows: list[dict[str, str]]) -> list[tuple[str, str]]:
    return [(r["stem"], r["cell"]) for r in rows]


def _expected(n: int) -> set[tuple[str, str]]:
    return {(f"way_{i}", c) for i in range(n) for c in ("baseline", *SCENARIOS)}


def test_resume_after_stop_keeps_every_case_once(tmp_path, fake_engine):
    idf_root, cases = _case_list(tmp_path, 7)
    out = tmp_path / "out"

    def stop_on_second_batch(entries):
        if fake_engine["simulated"]:
            raise KeyboardInterrupt

    fake_engine["fail"] = stop_on_second_batch
    with pytest.raises(KeyboardInterrupt):
        _run(idf_root, cases, out, "--batch-size", "3")
    saved = runner.read_results(out)
    assert len(saved) == 9 and not (out / "results.csv").exists()

    assert _run(idf_root, cases, out, "--batch-size", "3") == 2
    fake_engine["fail"] = None
    fake_engine["simulated"].clear()
    assert _run(idf_root, cases, out, "--batch-size", "3", "--resume") == 0
    keys = _keys(_rows(out / "results.csv"))
    assert len(keys) == 21 and set(keys) == _expected(7)
    assert len(fake_engine["simulated"]) == 12


def test_parts_cover_everything_exactly_once(tmp_path, fake_engine):
    idf_root, cases = _case_list(tmp_path, 8)
    keys: list[tuple[str, str]] = []
    for i in (1, 2, 3):
        out = tmp_path / f"part{i}"
        assert _run(idf_root, cases, out, "--part", f"{i}/3") == 0
        keys += _keys(_rows(out / "results.csv"))
    assert len(keys) == len(set(keys)) == 24 and set(keys) == _expected(8)


def test_out_of_memory_retries_on_smaller_batches(tmp_path, fake_engine):
    idf_root, cases = _case_list(tmp_path, 9)

    def too_big(entries):
        if len(entries) > 2:
            raise RuntimeError("OutOfMemoryError: out of memory")

    fake_engine["fail"] = too_big
    assert _run(idf_root, cases, tmp_path / "out") == 0
    rows = _rows(tmp_path / "out" / "results.csv")
    assert {r["status"] for r in rows} == {"ok"} and set(_keys(rows)) == _expected(9)


def test_failed_and_uncovered_cases_are_listed_by_name(tmp_path, fake_engine, capsys):
    idf_root, cases = _case_list(tmp_path, 4)
    (idf_root / "way_2.idf").unlink()
    fake_engine["uncovered"] = {"way_1"}

    def bad_building(entries):
        if any(e["building"]["stem"] == "way_3" for e in entries):
            raise ValueError("bad surface")

    fake_engine["fail"] = bad_building
    assert _run(idf_root, cases, tmp_path / "out") == 0
    rows = _rows(tmp_path / "out" / "results.csv")
    status = {(r["stem"], r["cell"]): r["status"] for r in rows}
    assert set(status) == _expected(4)
    assert {s: status[(s, "lighting")] for s in ("way_0", "way_1", "way_2", "way_3")} == {
        "way_0": "ok",
        "way_1": "uncovered",
        "way_2": "failed",
        "way_3": "failed",
    }
    listed = _keys(_rows(tmp_path / "out" / "not_ok.csv"))
    assert len(listed) == 9
    text = capsys.readouterr().out
    for stem in ("way_1", "way_2", "way_3"):
        assert f"nyc_centre:{stem}:baseline" in text


def test_limit_and_sample(tmp_path, fake_engine):
    idf_root, cases = _case_list(tmp_path, 10)
    assert _run(idf_root, cases, tmp_path / "a", "--limit", "2") == 0
    assert len(_rows(tmp_path / "a" / "results.csv")) == 6
    assert _run(idf_root, cases, tmp_path / "b", "--sample", "4") == 0
    assert len(_rows(tmp_path / "b" / "results.csv")) == 12


def _fake_cupy(monkeypatch, devices: int) -> None:
    module = types.ModuleType("cupy")
    module.cuda = types.SimpleNamespace(
        runtime=types.SimpleNamespace(
            getDeviceCount=lambda: devices,
            driverGetVersion=lambda: 12090,
            getDeviceProperties=lambda i: {"name": b"Fake RTX"},
            memGetInfo=lambda: (7 * 2**30, 8 * 2**30),
        )
    )
    monkeypatch.setitem(sys.modules, "cupy", module)
    monkeypatch.setitem(sys.modules, "torch", None)


def test_card_is_found_through_cupy_without_torch(monkeypatch):
    _fake_cupy(monkeypatch, devices=1)
    assert runner._select_backend("auto") == "cuda"
    assert runner._select_backend("cuda") == "cuda"
    assert runner._select_backend("cpu") == "cpu_host"


def test_no_card(monkeypatch):
    _fake_cupy(monkeypatch, devices=0)
    monkeypatch.setattr(runner.card_tools, "nvidia_smi", lambda: None)
    assert runner._select_backend("auto") == "cpu_host"
    with pytest.raises(runner.InputError):
        runner._select_backend("cuda")


def test_all_commands_share_complete_energy_total(tmp_path: Path, monkeypatch):
    import pandas as pd
    from openubem.gpusim.weather import load_epw_weather
    import scripts.gpusim.verify_m7c_s2b as m7c

    epw_name = "USA_NY_New.York-Central.Park.Obs-Belvedere.Castle.725053_TMYx.2011-2025.epw"
    epw_path = runner._resolve_epw_paths([epw_name], [])[epw_name]
    base_idf = (
        m7c._build_eu_3zone_apartment_idf(
            epw_path, "tot_chk", with_uncond_core=False
        )
        .replace("2.6,0.55", "3.27,0.36")
        .replace("Timestep,12;", "Timestep,6;")
        .replace("Timestep, 12;", "Timestep,6;")
    )
    extra_idf = """
    Schedule:Constant, TSetWH, Temperature, 60;
    Schedule:Constant, DrawWH, Fraction, 0.5;
    Schedule:Constant, MainsWH, Temperature, 10;
    Schedule:Constant, AmbWH, Temperature, 20;
    Schedule:Constant, AlwaysOne, Fraction, 1.0;
    Site:WaterMainsTemperature, Schedule, MainsWH;
    WaterHeater:Mixed,
      WH1, 0.2, TSetWH, 2.0, 82.22, Cycle, 50000, 0, 0, 0,
      Electricity, 2.5, , 100, Electricity, 0, 50, Electricity, 0,
      Schedule, AmbWH, , , 4.0, 1.0, 4.0, 1.0, 0.0001, DrawWH;
    Curve:Quadratic, RackCOP1, 1.0, 0.0, 0.0, 0.0, 50.0;
    Curve:Cubic, LatCurve1, 0.0, 0.0, 0.0, 0.0, -30.0, 30.0;
    Refrigeration:Case,
      Case1, , FLAT_SOUTH, 23.9, 55.0, 1000.0, 0.2, 0.85, 2.0, -2.0,
      CaseTemperatureMethod, LatCurve1, 50.0, 50.0, 100.0, 100.0, AlwaysOne, 1.0,
      0.0, 0.0, None, , , , 0.0, OffCycle;
    Refrigeration:CaseAndWalkInList, List1, Case1;
    Refrigeration:CompressorRack,
      Rack1, Outdoors, 2.0, RackCOP1, 200.0, , AirCooled,
      , , , , , , , , , , , , , , , , , List1;
    """
    idf_text = base_idf + "\n" + extra_idf
    area = 100.0
    stem = "way_900001"
    city = "austin"
    cell = "austin_centre"
    source = "base"
    idf_root = tmp_path / "idf_root"
    rel_dir = idf_root / "t07_resim_2026-09-09" / "idfs"
    rel_dir.mkdir(parents=True)
    idf_file = rel_dir / f"{stem}.idf"
    idf_file.write_text(idf_text, encoding="utf-8")

    weather_6 = load_epw_weather(epw_path, steps_per_hour=6)
    raw_text, _ = runner._read_us_idf(idf_file.read_bytes(), True)
    adapted = runner._adapt_raw_idf(raw_text)
    lights_kwh, equip_kwh, err = runner._compiled_gain_totals(adapted, stem, weather_6)
    assert err == ""

    cases_csv = tmp_path / "cases.csv"
    adopted_csv = tmp_path / "adopted.csv"
    key_csv = tmp_path / "key.csv"
    pd.DataFrame(
        [
            {
                "cell": "lighting",
                "geo_cell": cell,
                "osm_id": "way/900001",
                "stem": stem,
                "archetype": "SmallOffice",
                "city": city,
                "floor_area_m2": area,
                "epw_name": epw_name,
                "idf_path": f"{runner.SPEED_FLEETS_PREFIX}t07_resim_2026-09-09/idfs/{stem}.idf",
                "source": source,
            }
        ]
    ).to_csv(cases_csv, index=False)
    pd.DataFrame(
        [
            {
                "cell": cell,
                "city": city,
                "osm_id": "way/900001",
                "archetype_id": "SmallOffice",
                "floor_area_m2": area,
                "lighting_eui_kwh_m2": lights_kwh / area,
                "equipment_eui_kwh_m2": equip_kwh / area,
            }
        ]
    ).to_csv(adopted_csv, index=False)
    pd.DataFrame(
        [
            {
                "half": "dev",
                "cell": "baseline",
                "stem": stem,
                "archetype": "SmallOffice",
                "city": city,
                "floor_area_m2": area,
                "epw_name": epw_name,
                "source": source,
                **{col: 1.0 for col in runner.KEY_EUI_COLUMNS},
            }
        ]
    ).to_csv(key_csv, index=False)

    monkeypatch.setattr(runner, "SCENARIO_CASES_CSV", cases_csv)
    monkeypatch.setattr(runner, "ADOPTED_CSV", adopted_csv)
    monkeypatch.setattr(runner, "GATE_REFERENCE_CSV", adopted_csv)

    real_run_host = runner.run_general_host
    pump_kwh_total = 1234.5

    def _run_host_with_pump(batch, site_weathers, **kwargs):
        import numpy as np

        res = real_run_host(batch, site_weathers, **kwargs)
        n_b = res.hourly_heating_j.shape[0]
        zeros = np.zeros((n_b, 8760), dtype=np.float64)
        pumps = zeros.copy()
        pumps[:, 0] += pump_kwh_total * 3.6e6
        return runner.GeneralSimResult(
            **{
                **res.__dict__,
                "hourly_fan_j": zeros.copy() if res.hourly_fan_j is None else res.hourly_fan_j,
                "hourly_cooling_elec_j": zeros.copy() if res.hourly_cooling_elec_j is None else res.hourly_cooling_elec_j,
                "hourly_heating_elec_j": zeros.copy() if res.hourly_heating_elec_j is None else res.hourly_heating_elec_j,
                "hourly_heating_gas_j": zeros.copy() if res.hourly_heating_gas_j is None else res.hourly_heating_gas_j,
                "hourly_tower_j": zeros.copy() if res.hourly_tower_j is None else res.hourly_tower_j,
                "hourly_pump_j": pumps,
                "bldg_hvac_covered": np.ones(n_b, dtype=bool),
            }
        )

    monkeypatch.setattr(runner, "run_general_host", _run_host_with_pump)

    common = [
        "--idf-root",
        str(idf_root),
        "--weather-dir",
        str(epw_path.parent),
        "--device",
        "cpu",
        "--workers",
        "1",
        "--no-shading",
    ]
    d_chk = tmp_path / "chk"
    d_run = tmp_path / "run"
    d_pil = tmp_path / "pil"
    d_ret = tmp_path / "ret"

    assert runner.main(["check-physics", "--key", str(key_csv), "--half", "dev", "--out-dir", str(d_chk), *common]) == 0
    assert runner.main(["run", "--cases", str(cases_csv), "--out-dir", str(d_run), *common]) == 0
    assert runner.main(["hourly-pilot", "--cells", cell, "--out-dir", str(d_pil), *common]) == 0
    assert runner.main(["retrofit-scenarios", "--cells", cell, "--scenario-cells", "baseline", "--out-dir", str(d_ret), *common]) == 0

    chk_row = pd.read_csv(d_chk / "check_physics_cases.csv").iloc[0]
    run_df = pd.read_csv(d_run / "results.csv")
    run_row = run_df[run_df["cell"] == "baseline"].iloc[0]
    pil_row = pd.read_csv(d_pil / "us_gpusim_hourly_pilot_buildings.csv").iloc[0]
    ret_row = pd.read_csv(d_ret / runner.RETROFIT_BUILDINGS_CSV_NAME).iloc[0]

    assert chk_row["dhw_eui_kwh_m2"] > 0.0
    assert chk_row["refrigeration_eui_kwh_m2"] > 0.0
    assert chk_row["pumps_eui_kwh_m2"] == pytest.approx(pump_kwh_total / area, rel=1.0e-6)

    expected = float(chk_row["total_eui_kwh_m2"])
    assert float(run_row["total_eui_kwh_m2"]) == pytest.approx(expected, rel=1.0e-12, abs=1.0e-12)
    assert float(pil_row["total_eui_kwh_m2"]) == pytest.approx(expected, rel=1.0e-12, abs=1.0e-12)
    assert float(ret_row["total_eui_kwh_m2"]) == pytest.approx(expected, rel=1.0e-12, abs=1.0e-12)
    assert float(pil_row["total_kwh"]) == pytest.approx(expected * area, rel=1.0e-12, abs=1.0e-12)
    assert float(ret_row["total_kwh"]) == pytest.approx(expected * area, rel=1.0e-12, abs=1.0e-12)
    assert float(pil_row["pump_kwh"]) == pytest.approx(pump_kwh_total, rel=1.0e-6)
    assert float(pil_row["dhw_kwh"]) == pytest.approx(float(chk_row["dhw_eui_kwh_m2"]) * area, rel=1.0e-12)
    assert float(pil_row["refrigeration_kwh"]) == pytest.approx(float(chk_row["refrigeration_eui_kwh_m2"]) * area, rel=1.0e-12)
    assert float(pil_row["gwp_total_kgco2"]) > 0.0
    assert float(pil_row["gwp_total_kgco2"]) == pytest.approx(float(ret_row["gwp_total_kgco2"]), rel=1.0e-12)

    import numpy as np
    from openubem.gpusim.general_model import _compile_one_general_building, pack_compiled_general_buildings

    ext_raw = raw_text + "\nExterior:Lights, ExtL1, AlwaysOne, 400, AstronomicalClock;\nExterior:FuelEquipment, ExtG1, NaturalGas, AlwaysOne, 100;\n"
    comp = _compile_one_general_building(adapted, stem, [runner.REPO_ROOT], weather_6, compute_shading=False)
    batch = pack_compiled_general_buildings([comp], np.zeros(1, dtype=np.int32), building_ids=[stem])
    sim_res = _run_host_with_pump(batch, [weather_6], record_zone_temp=True, max_workers=1)
    weather_1 = load_epw_weather(epw_path, steps_per_hour=1)
    cop_tbl = runner._load_cop_table()
    z_end = len(comp["zones"])
    ext_chk = runner._case_row_from_sim("baseline", stem, "SmallOffice", "IdealLoads", city, area, ext_raw, 0, 0, z_end, sim_res, weather_1, cop_tbl, sim_sph=6)
    rec = runner.BuildingRecord(cell, city, "way/900001", stem, "SmallOffice", area, epw_name, adapted, source, "h", str(idf_file), 0, ext_raw)
    ext_pil, _ = runner._convert_building_hourly_and_annual(rec, 0, sim_res, np.zeros((1, 8760)), np.zeros((1, 8760)), np.zeros((1, 8760)), cop_tbl, raw_idf_text=ext_raw, z_start=0, z_end=z_end, weather_hr=weather_1, sim_sph=6)
    assert ext_chk["exterior_lighting_eui_kwh_m2"] > 0.0
    assert ext_chk["exterior_equipment_eui_kwh_m2"] > 0.0
    assert ext_pil["total_eui_kwh_m2"] == pytest.approx(ext_chk["total_eui_kwh_m2"], rel=1.0e-12, abs=1.0e-12)
    assert ext_pil["total_eui_kwh_m2"] > expected


def test_resume_refuses_code_sha256_and_validated_kinds_change(tmp_path, fake_engine, capsys):
    import json

    assert runner.VINTAGE_STAMP == "gpusim-adapted-2026-12-25"
    idf_root, cases = _case_list(tmp_path, 4)
    out = tmp_path / "out"

    def stop_on_second_batch(entries):
        if fake_engine["simulated"]:
            raise KeyboardInterrupt

    fake_engine["fail"] = stop_on_second_batch
    with pytest.raises(KeyboardInterrupt):
        _run(idf_root, cases, out, "--batch-size", "2")
    fake_engine["fail"] = None

    run_json_path = out / "run.json"
    sig = json.loads(run_json_path.read_text(encoding="utf-8"))
    assert "code sha256" in sig and len(sig["code sha256"]) == 64
    assert sig["validated_kinds"] == sorted(runner.us_other_systems.VALIDATED_KINDS)

    bad_code = dict(sig, **{"code sha256": "0" * 64})
    run_json_path.write_text(json.dumps(bad_code), encoding="utf-8")
    assert _run(idf_root, cases, out, "--batch-size", "2", "--resume") == 2
    assert "code sha256" in capsys.readouterr().err

    bad_kinds = dict(sig, validated_kinds=["fancoil"])
    run_json_path.write_text(json.dumps(bad_kinds), encoding="utf-8")
    assert _run(idf_root, cases, out, "--batch-size", "2", "--resume") == 2
    assert "validated_kinds" in capsys.readouterr().err

    run_json_path.write_text(json.dumps(sig), encoding="utf-8")
    assert _run(idf_root, cases, out, "--batch-size", "2", "--resume") == 0


def test_run_exit_codes_all_failed_sample_failed_and_mixed(tmp_path, fake_engine, capsys):
    sub1 = tmp_path / "c1"
    sub1.mkdir()
    idf_root, cases = _case_list(sub1, 4)
    for i in range(4):
        (idf_root / f"way_{i}.idf").unlink()
    assert _run(idf_root, cases, sub1 / "all_fail") == 1
    assert "ERROR:" in capsys.readouterr().err

    sub2 = tmp_path / "c2"
    sub2.mkdir()
    idf_root2, cases2 = _case_list(sub2, 4)
    fake_engine["uncovered"] = {"way_0", "way_1", "way_2", "way_3"}
    assert _run(idf_root2, cases2, sub2 / "all_uncov") == 1
    assert "ERROR:" in capsys.readouterr().err

    fake_engine["uncovered"] = set()
    (idf_root2 / "way_0.idf").unlink()
    assert _run(idf_root2, cases2, sub2 / "sample_fail", "--sample", "4") == 1
    assert "ERROR:" in capsys.readouterr().err

    sub3 = tmp_path / "c3"
    sub3.mkdir()
    idf_root3, cases3 = _case_list(sub3, 4)
    fake_engine["uncovered"] = {"way_1"}
    assert _run(idf_root3, cases3, sub3 / "sample_uncov", "--sample", "4") == 0
    (idf_root3 / "way_2.idf").unlink()
    assert _run(idf_root3, cases3, sub3 / "mixed") == 0


def test_nonfinite_zone_temp_fails_even_without_dhw_tank(tmp_path: Path, monkeypatch, capsys):
    import numpy as np
    import pandas as pd
    from openubem.gpusim.weather import load_epw_weather
    import scripts.gpusim.verify_m7c_s2b as m7c

    epw_name = "USA_NY_New.York-Central.Park.Obs-Belvedere.Castle.725053_TMYx.2011-2025.epw"
    epw_path = runner._resolve_epw_paths([epw_name], [])[epw_name]
    idf_text = (
        m7c._build_eu_3zone_apartment_idf(
            epw_path, "nan_chk", with_uncond_core=False
        )
        .replace("2.6,0.55", "3.27,0.36")
        .replace("Timestep,12;", "Timestep,6;")
        .replace("Timestep, 12;", "Timestep,6;")
    )
    assert "WaterHeater" not in idf_text

    area = 100.0
    stem = "way_900002"
    city = "austin"
    cell = "austin_centre"
    source = "base"
    idf_root = tmp_path / "idf_root"
    rel_dir = idf_root / "t07_resim_2026-09-09" / "idfs"
    rel_dir.mkdir(parents=True)
    idf_file = rel_dir / f"{stem}.idf"
    idf_file.write_text(idf_text, encoding="utf-8")

    weather_6 = load_epw_weather(epw_path, steps_per_hour=6)
    weather_1 = load_epw_weather(epw_path, steps_per_hour=1)
    raw_text, _ = runner._read_us_idf(idf_file.read_bytes(), True)
    adapted = runner._adapt_raw_idf(raw_text)
    lights_kwh, equip_kwh, err = runner._compiled_gain_totals(adapted, stem, weather_6)
    assert err == ""

    cases_csv = tmp_path / "cases.csv"
    adopted_csv = tmp_path / "adopted.csv"
    key_csv = tmp_path / "key.csv"
    pd.DataFrame(
        [
            {
                "cell": "lighting",
                "geo_cell": cell,
                "osm_id": "way/900002",
                "stem": stem,
                "archetype": "SmallOffice",
                "city": city,
                "floor_area_m2": area,
                "epw_name": epw_name,
                "idf_path": f"{runner.SPEED_FLEETS_PREFIX}t07_resim_2026-09-09/idfs/{stem}.idf",
                "source": source,
            }
        ]
    ).to_csv(cases_csv, index=False)
    pd.DataFrame(
        [
            {
                "cell": cell,
                "city": city,
                "osm_id": "way/900002",
                "archetype_id": "SmallOffice",
                "floor_area_m2": area,
                "lighting_eui_kwh_m2": lights_kwh / area,
                "equipment_eui_kwh_m2": equip_kwh / area,
            }
        ]
    ).to_csv(adopted_csv, index=False)
    pd.DataFrame(
        [
            {
                "half": "dev",
                "cell": "baseline",
                "stem": stem,
                "archetype": "SmallOffice",
                "city": city,
                "floor_area_m2": area,
                "epw_name": epw_name,
                "source": source,
                **{col: 1.0 for col in runner.KEY_EUI_COLUMNS},
            }
        ]
    ).to_csv(key_csv, index=False)

    monkeypatch.setattr(runner, "SCENARIO_CASES_CSV", cases_csv)
    monkeypatch.setattr(runner, "ADOPTED_CSV", adopted_csv)
    monkeypatch.setattr(runner, "GATE_REFERENCE_CSV", adopted_csv)

    real_run_host = runner.run_general_host

    def _run_host_with_nan_temp(batch, site_weathers, **kwargs):
        res = real_run_host(batch, site_weathers, **kwargs)
        n_b = res.hourly_heating_j.shape[0]
        zeros = np.zeros((n_b, 8760), dtype=np.float64)
        temps = res.zone_mean_air_temp_c.copy()
        temps[0, 10] = np.nan
        fields = dict(res.__dict__)
        fields.update(
            {
                "zone_mean_air_temp_c": temps,
                "hourly_fan_j": zeros.copy(),
                "hourly_cooling_elec_j": zeros.copy(),
                "hourly_heating_elec_j": zeros.copy() + 1000.0,
                "hourly_heating_gas_j": zeros.copy(),
                "hourly_tower_j": zeros.copy(),
                "hourly_pump_j": zeros.copy(),
                "bldg_hvac_covered": np.ones(n_b, dtype=bool),
            }
        )
        patched = runner.GeneralSimResult(**fields)
        object.__setattr__(patched, "unconverged_steps", np.full(n_b, 3, dtype=np.int32))
        return patched

    monkeypatch.setattr(runner, "run_general_host", _run_host_with_nan_temp)

    from openubem.gpusim.general_model import _compile_one_general_building, pack_compiled_general_buildings

    comp = _compile_one_general_building(adapted, stem, [runner.REPO_ROOT], weather_6, compute_shading=False)
    batch = pack_compiled_general_buildings([comp], np.zeros(1, dtype=np.int32), building_ids=[stem])
    sim_res = _run_host_with_nan_temp(batch, [weather_6], record_zone_temp=True, max_workers=1)
    cop_tbl = runner._load_cop_table()
    _, _, hvac, _, _, total_eui = runner._case_energy_from_sim(
        "SmallOffice",
        area,
        raw_text,
        0,
        0,
        len(comp["zones"]),
        sim_res,
        weather_1,
        cop_tbl,
        sim_sph=6,
        stem=stem,
    )
    assert hvac["zone_temp_nonfinite"] is True
    assert hvac["unconverged_steps"] == 3
    assert "non-finite zone temperature" in hvac["non_finite_reason"]
    assert "unconverged_steps=3" in hvac["non_finite_reason"]
    for key in ("heating_eui", "cooling_eui", "fans_eui", "pumps_eui", "tower_eui"):
        assert np.isnan(hvac[key])
    assert np.isnan(total_eui)
    out_text = capsys.readouterr().out
    assert f"WARNING {stem}: unconverged_steps=3" in out_text
    assert f"WARNING {stem}: non-finite zone temperature" in out_text

    common = [
        "--idf-root",
        str(idf_root),
        "--weather-dir",
        str(epw_path.parent),
        "--device",
        "cpu",
        "--workers",
        "1",
        "--no-shading",
    ]
    d_run = tmp_path / "run"
    d_chk = tmp_path / "chk"
    d_pil = tmp_path / "pil"
    d_ret = tmp_path / "ret"

    assert runner.main(["run", "--cases", str(cases_csv), "--out-dir", str(d_run), *common]) == 1
    run_rows = _rows(d_run / "results.csv")
    assert all(r["status"] == "failed" for r in run_rows)
    assert all("non-finite zone temperature" in r["reason"] for r in run_rows)
    assert all(r["heating_eui_kwh_m2"] == "" and r["total_eui_kwh_m2"] == "" for r in run_rows)

    assert runner.main(["check-physics", "--key", str(key_csv), "--half", "dev", "--out-dir", str(d_chk), *common]) == 0
    chk_df = pd.read_csv(d_chk / "check_physics_cases.csv")
    assert pd.isna(chk_df.iloc[0]["heating_eui_kwh_m2"])
    assert pd.isna(chk_df.iloc[0]["total_eui_kwh_m2"])

    assert runner.main(["hourly-pilot", "--cells", cell, "--out-dir", str(d_pil), *common]) == 0
    pil_df = pd.read_csv(d_pil / "us_gpusim_hourly_pilot_buildings.csv")
    assert pd.isna(pil_df.iloc[0]["heating_metered_kwh"])
    assert pd.isna(pil_df.iloc[0]["total_eui_kwh_m2"])

    assert runner.main(["retrofit-scenarios", "--cells", cell, "--scenario-cells", "baseline", "--out-dir", str(d_ret), *common]) == 0
    ret_df = pd.read_csv(d_ret / runner.RETROFIT_BUILDINGS_CSV_NAME)
    assert pd.isna(ret_df.iloc[0]["heating_metered_kwh"])
    assert pd.isna(ret_df.iloc[0]["total_eui_kwh_m2"])

    cmd_out = capsys.readouterr().out
    assert "non-finite zone temperature" in cmd_out
    assert "unconverged_steps=3" in cmd_out


def test_finished_case_keeps_its_unsettled_step_count():
    entry = {
        "building": {
            "geo_cell": "g",
            "osm_id": "way/1",
            "stem": "way_1",
            "archetype": "SmallOffice",
            "city": "nyc",
            "floor_area_m2": 10.0,
            "source": "base",
            "cells": ["baseline"],
        }
    }
    for steps, reason in ((0, ""), (7, "unconverged_steps=7")):
        row = runner._finish_case(
            entry,
            "baseline",
            "cpu",
            lambda: {
                "hvac_covered": True,
                "total_eui_kwh_m2": 1.5,
                "_unconverged_steps": steps,
            },
        )
        assert row["status"] == "ok"
        assert row["reason"] == reason
