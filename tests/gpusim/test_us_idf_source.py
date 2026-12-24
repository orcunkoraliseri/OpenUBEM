"""Tests for per-building U.S. IDF file selection and the input gate."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import zipfile

import numpy as np
import pandas as pd
import pytest

from openubem.gpusim.weather import load_epw_weather
from scripts.gpusim import us_gpusim_runner as runner

REPO_ROOT = Path(__file__).resolve().parents[2]
CELL = "austin_centre"
EPW_NAME = (
    "USA_NY_New.York-Central.Park.Obs-Belvedere.Castle.725053_TMYx.2011-2025.epw"
)
ARCHIVE = (
    REPO_ROOT
    / "docs/docs_VALIDATION/validations/overAll/results/phaseE"
    / CELL
    / f"{CELL}_step3_idfs_archive.zip"
)
SAMPLE_STEM = "way_1051117928"
AREA_M2 = 591.82
FOLDERS = {
    "base": "t07_resim_2026-09-09/idfs",
    "open35": "open35_resim_2026-09-30_full/idfs",
    "open38": "open38_fix_rerun_2026-09-30_full/idfs",
}
BUILDINGS = {"way/1": "base", "way/2": "open35", "way/3": "open38"}


def _sample_idf() -> str:
    if not ARCHIVE.is_file():
        pytest.skip(f"Missing IDF archive {ARCHIVE}")
    with zipfile.ZipFile(ARCHIVE, "r") as zf:
        return zf.read(f"step3/idfs/{SAMPLE_STEM}.idf").decode("utf-8")


def _fifth_lighting(idf_text: str) -> str:
    def _scale(match: re.Match[str]) -> str:
        return re.sub(
            r"([\d.]+)(,\s*!- Watts per Zone Floor Area)",
            lambda m: f"{float(m.group(1)) / 5.0}{m.group(2)}",
            match.group(0),
        )

    changed = re.sub(r"(?ms)^LIGHTS,.*?;[^\n]*$", _scale, idf_text)
    assert changed != idf_text
    return changed


@pytest.fixture(scope="module")
def sample() -> tuple[str, float, float]:
    """Return the sample IDF with its compiled lighting and equipment EUI."""
    idf_text = _sample_idf()
    weather_path = runner._resolve_epw_paths([EPW_NAME], [])[EPW_NAME]
    lights, equip, error = runner._compiled_gain_totals(
        runner._adapt_raw_idf(idf_text),
        SAMPLE_STEM,
        load_epw_weather(weather_path, steps_per_hour=6),
    )
    assert error == ""
    return idf_text, lights / AREA_M2, equip / AREA_M2


@pytest.fixture
def fleet(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sample: tuple[str, float, float],
) -> Path:
    """Three buildings, one per source, with a stale base copy of each."""
    idf_text, light_eui, equip_eui = sample
    idf_root = tmp_path / "idf_root"
    cases: list[dict[str, object]] = []
    adopted: list[dict[str, object]] = []
    for osm_id, source in BUILDINGS.items():
        stem = osm_id.replace("/", "_")
        for folder_source, folder in FOLDERS.items():
            path = idf_root / folder / f"{stem}.idf"
            path.parent.mkdir(parents=True, exist_ok=True)
            if folder_source == source:
                path.write_text(f"{idf_text}\n! {source} {stem}\n", encoding="utf-8")
            elif folder_source == "base":
                path.write_text(_fifth_lighting(idf_text), encoding="utf-8")
        for task in ("lighting", "setback"):
            cases.append(
                {
                    "cell": task,
                    "geo_cell": CELL,
                    "osm_id": osm_id,
                    "source": source,
                    "idf_path": (
                        f"{runner.SPEED_FLEETS_PREFIX}{FOLDERS[source]}/{stem}.idf"
                    ),
                    "epw_name": EPW_NAME,
                }
            )
        adopted.append(
            {
                "cell": CELL,
                "city": "austin",
                "osm_id": osm_id,
                "archetype_id": "SmallOffice",
                "floor_area_m2": AREA_M2,
                "lighting_eui_kwh_m2": light_eui,
                "equipment_eui_kwh_m2": equip_eui,
            }
        )
    case_csv = tmp_path / "cases.csv"
    adopted_csv = tmp_path / "adopted.csv"
    pd.DataFrame(cases).to_csv(case_csv, index=False)
    pd.DataFrame(adopted).to_csv(adopted_csv, index=False)
    monkeypatch.setattr(runner, "SCENARIO_CASES_CSV", case_csv)
    monkeypatch.setattr(runner, "ADOPTED_CSV", adopted_csv)
    monkeypatch.setattr(runner, "GATE_REFERENCE_CSV", adopted_csv)
    return idf_root


def _forbid_simulation(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("simulation started")

    monkeypatch.setattr(runner, "_run_batch_sim", _fail)


def _main(command: str, idf_root: Path | None, out_dir: Path, *extra: str) -> int:
    argv = [command, "--cells", CELL, "--out-dir", str(out_dir), "--workers", "1"]
    if idf_root is not None:
        argv += ["--idf-root", str(idf_root)]
    return runner.main([*argv, *extra])


def test_right_file_per_source(fleet: Path) -> None:
    records = runner._load_adopted_buildings([CELL], None, idf_root=fleet)

    assert [r.idf_source for r in records] == ["base", "open35", "open38"]
    for rec in records:
        relative = f"{FOLDERS[rec.idf_source]}/{rec.stem}.idf"
        assert rec.idf_file == relative
        expected = (fleet / relative).read_bytes()
        assert rec.idf_sha256 == hashlib.sha256(expected).hexdigest()


def test_missing_file_stops_before_simulation(
    fleet: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _forbid_simulation(monkeypatch)
    (fleet / FOLDERS["open35"] / "way_2.idf").unlink()
    (fleet / FOLDERS["open38"] / "way_3.idf").unlink()

    code = _main("hourly-pilot", fleet, tmp_path / "out")

    err = capsys.readouterr().err
    assert code == 2
    assert f"missing file (2): {CELL}:way/2, {CELL}:way/3" in err


def test_absent_and_duplicate_buildings_stop(
    fleet: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cases = pd.read_csv(runner.SCENARIO_CASES_CSV)
    cases = cases[cases["osm_id"] != "way/1"]
    conflicting = cases[cases["osm_id"] == "way/2"].head(1).copy()
    conflicting["idf_path"] = cases["idf_path"].iloc[-1]
    pd.concat([cases, conflicting]).to_csv(runner.SCENARIO_CASES_CSV, index=False)
    adopted = pd.read_csv(runner.ADOPTED_CSV)
    pd.concat([adopted, adopted.tail(1)]).to_csv(runner.ADOPTED_CSV, index=False)

    with pytest.raises(runner.InputError) as excinfo:
        runner._load_adopted_buildings([CELL], None, idf_root=fleet)

    message = str(excinfo.value)
    assert f"absent from case list (1): {CELL}:way/1" in message
    assert f"duplicate case-list file entries (1): {CELL}:way/2" in message
    assert f"duplicate building in selection (1): {CELL}:way/3" in message


def test_right_files_pass_the_gate(fleet: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"

    assert _main("check-inputs", fleet, out_dir) == 0

    gate = pd.read_csv(out_dir / runner.GATE_CSV_NAME)
    assert gate["passed"].all()
    assert gate["idf_source"].tolist() == ["base", "open35", "open38"]
    assert (gate["population"] == 3).all()


@pytest.mark.parametrize("command", ["check-inputs", "hourly-pilot"])
def test_wrong_file_fails_the_gate(
    command: str,
    fleet: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_simulation(monkeypatch)
    wrong = fleet / FOLDERS["open35"] / "way_2.idf"
    wrong.write_text(_fifth_lighting(wrong.read_text(encoding="utf-8")), "utf-8")
    out_dir = tmp_path / "out"

    assert _main(command, fleet, out_dir) == 2

    exceptions = pd.read_csv(out_dir / runner.GATE_EXCEPTIONS_CSV_NAME)
    assert exceptions["osm_id"].tolist() == ["way/2"]
    assert exceptions["reason"].iloc[0].startswith("lighting -80.0%")


def test_idf_root_is_required(fleet: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        _main("check-inputs", None, tmp_path / "out")


def test_legacy_flag_labels_every_row(
    fleet: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sample: tuple[str, float, float],
) -> None:
    zip_dir = tmp_path / "phaseE" / CELL
    zip_dir.mkdir(parents=True)
    with zipfile.ZipFile(zip_dir / f"{CELL}_step3_idfs_archive.zip", "w") as zf:
        for osm_id in BUILDINGS:
            zf.writestr(f"step3/idfs/{osm_id.replace('/', '_')}.idf", sample[0])
    monkeypatch.setattr(runner, "PHASEE_DIR", tmp_path / "phaseE")
    legacy = ("--idf-source", "legacy-archive", "--max-buildings", "1")
    host = ("--device", "cpu", "--no-shading")

    pilot_dir = tmp_path / "pilot"
    assert _main("hourly-pilot", None, pilot_dir, *legacy, *host) == 0
    retrofit_dir = tmp_path / "retrofit"
    assert (
        _main(
            "retrofit-scenarios",
            None,
            retrofit_dir,
            *legacy,
            *host,
            "--scenario-cells",
            "baseline",
        )
        == 0
    )

    for path in (
        pilot_dir / "us_gpusim_hourly_pilot_buildings.csv",
        pilot_dir / "us_gpusim_hourly_profiles.csv",
        pilot_dir / runner.GATE_CSV_NAME,
        retrofit_dir / "us_gpusim_retrofit_carbon.csv",
    ):
        labels = pd.read_csv(path)["idf_source"]
        assert len(labels) > 0
        assert np.all(labels == "legacy-archive"), path.name
    buildings = pd.read_csv(pilot_dir / "us_gpusim_hourly_pilot_buildings.csv")
    assert buildings["idf_sha256"].iloc[0] == (
        hashlib.sha256(sample[0].encode("utf-8")).hexdigest()
    )
    assert buildings["idf_file"].iloc[0].endswith("!step3/idfs/way_1.idf")


ZONES = ("way/1051117928_F0_whole", "way/1051117928_F1_whole")
EQUIPMENT_SCHEDULE = "Equipment_Schedule_MediumOffice"
PV_OBJECTS = """
Generator:PVWatts, PV_1, 5.0, Standard, FixedOpenRack, 0.14, Geometry, , , , 0.4;
ElectricLoadCenter:Generators, PV_Gens, PV_1, Generator:PVWatts, 5000, Always_On, ;
ElectricLoadCenter:Inverter:PVWatts, PV_Inverter, 1.1, 0.96;
ElectricLoadCenter:Distribution, PV_Center, PV_Gens, Baseload, , , , DirectCurrentWithInverter, PV_Inverter;
"""


def _zone_loads(adapted: str) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    weather_path = runner._resolve_epw_paths([EPW_NAME], [])[EPW_NAME]
    item = runner._compile_one_general_building(
        adapted,
        SAMPLE_STEM,
        [runner.REPO_ROOT],
        load_epw_weather(weather_path, steps_per_hour=6),
        compute_shading=False,
        shading_device="cpu",
    )
    return [
        (zd["lights_w_hr"], zd["equip_w_hr"], zd["gas_equip_w_hr"])
        for zd in item["zones"]
    ]


def _without_equipment(idf_text: str) -> str:
    changed = re.sub(r"(?ms)^ELECTRICEQUIPMENT,.*?;[^\n]*$", "", idf_text, flags=re.I)
    assert changed != idf_text
    return changed


def _equipment(kind: str, name: str, zone: str, method: str, use: str) -> str:
    level, per_area = ("500", "") if method == "EquipmentLevel" else ("", "7.5")
    co2 = "0, " if kind == "GasEquipment" else ""
    return (
        f"\n{kind}, {name}, {zone}, {EQUIPMENT_SCHEDULE}, {method}, {level}, "
        f"{per_area}, , 0, 0.5, 0, {co2}{use};\n"
    )


def test_solar_objects_are_stripped_with_identical_loads() -> None:
    plain = _sample_idf()
    adapted_plain = runner._adapt_raw_idf(plain)
    adapted_solar = runner._adapt_raw_idf(plain + PV_OBJECTS)

    assert adapted_solar == adapted_plain
    for a, b in zip(_zone_loads(adapted_plain), _zone_loads(adapted_solar)):
        for left, right in zip(a, b):
            assert np.array_equal(left, right)


@pytest.mark.parametrize("method", ["Watts/Area", "EquipmentLevel"])
def test_zone_list_is_expanded_to_one_object_per_zone(method: str) -> None:
    base = _without_equipment(_sample_idf())
    kinds = ("ElectricEquipment", "GasEquipment")
    listed = base + f"\nZoneList, Both, {ZONES[0]}, {ZONES[1]};\n"
    explicit = base
    for kind in kinds:
        listed += _equipment(kind, f"Cook_{kind}", "Both", method, "Cooking")
        for zone in ZONES:
            explicit += _equipment(kind, f"{zone} Cook_{kind}", zone, method, "Cooking")

    adapted = runner._adapt_raw_idf(listed)
    objects = runner.parse_expidf(adapted)

    assert not [o for o in objects if o.obj_type == "ZONELIST"]
    for kind in kinds:
        copies = [o for o in objects if o.obj_type == kind.upper()]
        assert [o.fields[1] for o in copies] == list(ZONES)
        assert len({o.fields[0] for o in copies}) == len(ZONES)
        assert copies[0].fields[2:] == copies[1].fields[2:]
    expected = _zone_loads(runner._adapt_raw_idf(explicit))
    for a, b in zip(_zone_loads(adapted), expected):
        assert a[1].sum() > 0.0 and a[2].sum() > 0.0
        for left, right in zip(a, b):
            assert np.array_equal(left, right)


def test_zone_list_with_unknown_zone_or_user_raises() -> None:
    idf_text = _sample_idf()
    with pytest.raises(ValueError, match="unknown zone 'nowhere'"):
        runner._adapt_raw_idf(idf_text + f"\nZoneList, Bad, {ZONES[0]}, nowhere;\n")
    with pytest.raises(ValueError, match="unsupported object type ZoneGroup"):
        runner._adapt_raw_idf(
            idf_text + f"\nZoneList, Both, {ZONES[0]};\nZoneGroup, G, Both, 2;\n"
        )


def test_electric_cooking_counts_in_the_gate_and_lift_does_not(
    fleet: Path, tmp_path: Path
) -> None:
    cooking = _equipment(
        "ElectricEquipment", "Cook", ZONES[1], "Watts/Area", "Cooking"
    )
    lift = _equipment(
        "ElectricEquipment", "Lift", ZONES[0], "EquipmentLevel", "Elevators"
    )
    weather_path = runner._resolve_epw_paths([EPW_NAME], [])[EPW_NAME]
    _, with_cooking, error = runner._compiled_gain_totals(
        runner._adapt_raw_idf(_sample_idf() + cooking),
        SAMPLE_STEM,
        load_epw_weather(weather_path, steps_per_hour=6),
    )
    assert error == ""
    adopted = pd.read_csv(runner.ADOPTED_CSV)
    adopted.loc[adopted["osm_id"] == "way/2", "equipment_eui_kwh_m2"] = (
        with_cooking / AREA_M2
    )
    adopted.to_csv(runner.ADOPTED_CSV, index=False)
    path = fleet / FOLDERS["open35"] / "way_2.idf"
    path.write_text(path.read_text(encoding="utf-8") + cooking + lift, "utf-8")
    out_dir = tmp_path / "out"

    assert _main("check-inputs", fleet, out_dir) == 0

    gate = pd.read_csv(out_dir / runner.GATE_CSV_NAME).set_index("osm_id")
    assert gate["passed"].all()
    assert gate.loc["way/2", "compiled_lift_eui_kwh_m2"] > 0.0
    assert gate.loc["way/2", "compiled_electric_cooking_eui_kwh_m2"] > 0.0
    assert gate.loc["way/1", "compiled_lift_eui_kwh_m2"] == 0.0
    assert gate.loc["way/2", "compiled_equipment_eui_kwh_m2"] == pytest.approx(
        gate.loc["way/1", "compiled_equipment_eui_kwh_m2"]
        + gate.loc["way/2", "compiled_electric_cooking_eui_kwh_m2"]
    )


def _retrofit(idf_root: Path, out_dir: Path, *extra: str) -> int:
    return _main(
        "retrofit-scenarios",
        idf_root,
        out_dir,
        "--device",
        "cpu",
        "--no-shading",
        "--batch-size",
        "1",
        "--scenario-cells",
        "baseline",
        "lighting",
        *extra,
    )


def _two_cities() -> None:
    adopted = pd.read_csv(runner.ADOPTED_CSV)
    adopted.loc[adopted["osm_id"] == "way/3", "city"] = "la"
    adopted.to_csv(runner.ADOPTED_CSV, index=False)


def test_resume_gives_the_uninterrupted_file(
    fleet: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _two_cities()
    whole_dir = tmp_path / "whole"
    assert _retrofit(fleet, whole_dir) == 0

    real_sim = runner._run_batch_sim
    calls: list[int] = []
    limit = [3]

    def _sim(*args: object, **kwargs: object) -> object:
        if len(calls) == limit[0]:
            raise KeyboardInterrupt
        calls.append(1)
        return real_sim(*args, **kwargs)

    monkeypatch.setattr(runner, "_run_batch_sim", _sim)
    cut_dir = tmp_path / "cut"
    with pytest.raises(KeyboardInterrupt):
        _retrofit(fleet, cut_dir)
    partial = cut_dir / f"{runner.RETROFIT_BUILDINGS_CSV_NAME}.partial"
    assert len(pd.read_csv(partial)) == 2
    assert not (cut_dir / runner.RETROFIT_BUILDINGS_CSV_NAME).exists()
    with partial.open("a", encoding="utf-8") as handle:
        handle.write("baseline,false,3,austin_centre,aus")

    assert _retrofit(fleet, cut_dir, "--resume", "--max-buildings", "2") == 2
    assert "building list" in capsys.readouterr().err
    assert _retrofit(fleet, cut_dir, "--resume", "--scenario-cells", "setback") == 2
    assert "scenarios differ" in capsys.readouterr().err
    changed_file = fleet / FOLDERS["open38"] / "way_3.idf"
    original = changed_file.read_bytes()
    changed_file.write_bytes(original + b"\n! edited\n")
    assert _retrofit(fleet, cut_dir, "--resume") == 2
    assert "file hashes differ" in capsys.readouterr().err
    changed_file.write_bytes(original)

    calls.clear()
    limit[0] = 100
    assert _retrofit(fleet, cut_dir, "--resume") == 0
    assert len(calls) == 4
    assert not partial.exists()
    for name in (runner.RETROFIT_BUILDINGS_CSV_NAME, "us_gpusim_retrofit_carbon.csv"):
        assert (cut_dir / name).read_bytes() == (whole_dir / name).read_bytes(), name


def test_city_rows_count_only_their_own_changed_buildings(
    fleet: Path, tmp_path: Path
) -> None:
    _two_cities()
    out_dir = tmp_path / "out"
    assert _retrofit(fleet, out_dir) == 0

    summary = pd.read_csv(out_dir / "us_gpusim_retrofit_carbon.csv")
    changed = summary[summary["scenario_cell"] == "lighting"].set_index("scope")
    assert changed["buildings_changed"].to_dict() == {"austin": 2, "la": 1, "fleet": 3}
    buildings = pd.read_csv(out_dir / runner.RETROFIT_BUILDINGS_CSV_NAME)
    assert len(buildings) == 6
    assert buildings.groupby("scenario_cell")["changed"].sum().to_dict() == {
        "baseline": 0,
        "lighting": 3,
    }
    for row in summary.itertuples(index=False):
        sub = buildings[buildings["scenario_cell"] == row.scenario_cell]
        if row.scope != "fleet":
            sub = sub[sub["city"] == row.scope]
        assert len(sub) == row.population
        eui = sub["total_kwh"].sum() / sub["floor_area_m2"].sum()
        assert eui == pytest.approx(row.pooled_eui_kwh_m2, rel=1.0e-12)
