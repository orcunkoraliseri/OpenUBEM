"""Tests for U.S. IDF adaptation, equipment/infiltration parsing, and host run."""

from __future__ import annotations

from pathlib import Path
import json
import zipfile

import numpy as np
import pytest

from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.backends.kernel.pack import deduplicate_weather
from openubem.gpusim.general_model import (
    _compile_one_general_building,
    check_general_subset,
    pack_compiled_general_buildings,
)
from openubem.gpusim.progress import ProgressTracker
from openubem.gpusim.retrofit_patch import (
    apply_scenario_patch_to_batch,
    compute_building_retrofit_deltas,
)
from openubem.gpusim.us_adapter import (
    adapt_us_idf_for_gpusim,
    apply_retrofit_measures_to_idf_text,
)
from openubem.gpusim.weather import load_epw_weather
from openubem.scenarios.campaign import build_full_factorial_campaign
from openubem.scenarios.measures import load_measures

REPO_ROOT = Path(__file__).resolve().parents[2]
PHASEE_DIR = REPO_ROOT / "docs/docs_VALIDATION/validations/overAll/results/phaseE"
NYC_EPW = (
    REPO_ROOT
    / "scratchpad/t11cc_work/phaseC/fleet_pkg/weather"
    / "USA_NY_New.York-Central.Park.Obs-Belvedere.Castle.725053_TMYx.2011-2025.epw"
)


def _sample_pilot_idfs(cell: str, limit: int = 10) -> list[tuple[str, str]]:
    zpath = PHASEE_DIR / cell / f"{cell}_step3_idfs_archive.zip"
    if not zpath.is_file():
        pytest.skip(f"Missing IDF archive {zpath}")
    items: list[tuple[str, str]] = []
    with zipfile.ZipFile(zpath, "r") as zf:
        names = sorted(n for n in zf.namelist() if n.endswith(".idf"))[:limit]
        for name in names:
            items.append((name, zf.read(name).decode("utf-8", errors="replace")))
    return items


@pytest.mark.parametrize("cell", ["austin_centre", "la_centre", "nyc_centre"])
def test_adapt_us_idf_passes_general_subset(cell: str) -> None:
    """Adapt >= 10 real U.S. IDFs per pilot cell and confirm S2b/S3 acceptance."""
    samples = _sample_pilot_idfs(cell, limit=10)
    assert len(samples) == 10
    for name, raw in samples:
        adapted, counts = adapt_us_idf_for_gpusim(raw)
        assert counts["zones"] >= 1
        assert counts["ideal_loads_emitted"] == counts["zones"]
        rung, res = check_general_subset(adapted)
        assert res.passed, f"{cell}/{name}: {res.reason}"
        assert rung in ("S2a", "S3", "S2b")


def test_infiltration_exterior_wall_and_exterior_area() -> None:
    """Verify Flow/ExteriorWallArea and Flow/ExteriorArea produce non-zero flow."""
    samples = _sample_pilot_idfs("nyc_centre", limit=1)
    adapted, _ = adapt_us_idf_for_gpusim(samples[0][1])
    weather = load_epw_weather(NYC_EPW, steps_per_hour=6)

    comp = _compile_one_general_building(
        adapted,
        "infil_wall",
        [REPO_ROOT],
        weather,
        compute_shading=False,
    )
    batch = pack_compiled_general_buildings([comp], np.array([0], dtype=np.int32))
    assert float(np.sum(batch.zone_vent_flow_hr)) > 0.0

    ext_idf = adapted.replace("Flow/ExteriorWallArea", "Flow/ExteriorArea")
    comp_ext = _compile_one_general_building(
        ext_idf,
        "infil_ext",
        [REPO_ROOT],
        weather,
        compute_shading=False,
    )
    batch_ext = pack_compiled_general_buildings(
        [comp_ext], np.array([0], dtype=np.int32)
    )
    assert float(np.sum(batch_ext.zone_vent_flow_hr)) >= float(
        np.sum(batch.zone_vent_flow_hr)
    )


def test_hourly_lights_equip_and_gas_equip_populated() -> None:
    """Verify bldg_lights_w_hr, bldg_equip_w_hr, and bldg_gas_equip_w_hr."""
    samples = _sample_pilot_idfs("nyc_centre", limit=3)
    weather = load_epw_weather(NYC_EPW, steps_per_hour=6)
    compiled = []
    for name, raw in samples:
        adapted, _ = adapt_us_idf_for_gpusim(raw)
        compiled.append(
            _compile_one_general_building(
                adapted,
                Path(name).stem,
                [REPO_ROOT],
                weather,
                compute_shading=False,
            )
        )
    batch = pack_compiled_general_buildings(
        compiled, np.zeros(len(compiled), dtype=np.int32)
    )
    assert batch.bldg_lights_w_hr is not None
    assert batch.bldg_equip_w_hr is not None
    assert batch.bldg_gas_equip_w_hr is not None
    assert batch.bldg_lights_w_hr.shape == (3, 8760)
    assert float(np.sum(batch.bldg_lights_w_hr)) > 0.0
    assert float(np.sum(batch.bldg_equip_w_hr)) > 0.0
    assert np.all(batch.bldg_gas_equip_w_hr >= 0.0)


def test_run_general_host_real_nyc_buildings() -> None:
    """Run 3 real adapted nyc_centre buildings on multi-threaded native host."""
    if not NYC_EPW.is_file():
        pytest.skip(f"Missing NYC EPW {NYC_EPW}")
    samples = _sample_pilot_idfs("nyc_centre", limit=3)
    weather = load_epw_weather(NYC_EPW, steps_per_hour=6)
    compiled = []
    for name, raw in samples:
        adapted, _ = adapt_us_idf_for_gpusim(raw)
        compiled.append(
            _compile_one_general_building(
                adapted,
                Path(name).stem,
                [REPO_ROOT],
                weather,
                compute_shading=True,
                shading_device="auto",
                periodic_shadow_days=20,
            )
        )
    site_weathers, site_idx = deduplicate_weather(weather, len(compiled))
    batch = pack_compiled_general_buildings(compiled, site_idx)
    res = run_general_host(batch, site_weathers, max_workers=4)

    assert res.hourly_heating_j.shape == (3, 8760)
    assert res.hourly_cooling_j is not None
    assert res.hourly_cooling_j.shape == (3, 8760)
    assert res.annual_cooling_kwh is not None
    assert np.all(np.isfinite(res.hourly_heating_j))
    assert np.all(np.isfinite(res.hourly_cooling_j))
    assert np.all(res.annual_heating_kwh > 0.0)
    assert np.all(res.annual_cooling_kwh > 0.0)

    heat_sum = np.sum(res.hourly_heating_j, axis=1) / 3.6e6
    cool_sum = np.sum(res.hourly_cooling_j, axis=1) / 3.6e6
    assert np.allclose(heat_sum, res.annual_heating_kwh, rtol=1e-5, atol=1e-5)
    assert np.allclose(cool_sum, res.annual_cooling_kwh, rtol=1e-5, atol=1e-5)


def test_retrofit_measures_reduce_loads_on_adapted_idf() -> None:
    """Verify lighting_led and infiltration_airtightness each work on adapted IDFs."""
    if not NYC_EPW.is_file():
        pytest.skip(f"Missing NYC EPW {NYC_EPW}")
    samples = _sample_pilot_idfs("nyc_centre", limit=10)
    specs = load_measures()

    adapted = ""
    mod_infil = ""
    for _, raw in samples:
        cand, _ = adapt_us_idf_for_gpusim(raw)
        patched, chg = apply_retrofit_measures_to_idf_text(
            cand, ("infiltration_airtightness",), "SmallOffice", specs
        )
        if chg:
            adapted = cand
            mod_infil = patched
            break
    assert adapted, "Expected at least one nyc_centre sample tightened by infiltration"

    mod_text, changed = apply_retrofit_measures_to_idf_text(
        adapted,
        ("lighting_led", "infiltration_airtightness"),
        "SmallOffice",
        specs,
    )
    assert changed is True

    weather = load_epw_weather(NYC_EPW, steps_per_hour=6)
    c_base = _compile_one_general_building(
        adapted, "base", [REPO_ROOT], weather, compute_shading=False
    )
    c_infil = _compile_one_general_building(
        mod_infil, "infil", [REPO_ROOT], weather, compute_shading=False
    )
    c_mod = _compile_one_general_building(
        mod_text, "mod", [REPO_ROOT], weather, compute_shading=False
    )
    site_weathers, site_idx = deduplicate_weather(weather, 3)
    batch = pack_compiled_general_buildings([c_base, c_infil, c_mod], site_idx)
    res = run_general_host(batch, site_weathers, max_workers=2)

    infil_flow = np.array(
        [
            float(
                np.sum(
                    batch.zone_vent_flow_hr[
                        batch.zone_offset[i] : batch.zone_offset[i + 1]
                    ]
                )
            )
            for i in range(len(batch.zone_offset) - 1)
        ]
    )
    assert infil_flow[1] < infil_flow[0]

    assert batch.bldg_lights_w_hr is not None
    assert float(np.sum(batch.bldg_lights_w_hr[2])) < float(
        np.sum(batch.bldg_lights_w_hr[0])
    )
    assert res.annual_cooling_kwh is not None
    assert float(res.annual_cooling_kwh[2]) <= float(res.annual_cooling_kwh[0])
    assert float(res.annual_heating_kwh[1]) != float(res.annual_heating_kwh[0])
    assert float(res.annual_heating_kwh[2]) != float(res.annual_heating_kwh[0])


def test_us_adapter_strips_hvac_curve_objects() -> None:
    """Verify leftover Curve:* objects from packaged HVAC are stripped cleanly."""
    raw = _sample_pilot_idfs("nyc_centre", limit=1)[0][1] + (
        "\nCurve:Linear,\n  DummyLin, 0.0, 1.0, 0.0, 100.0;\n"
        "Curve:Quadratic,\n  DummyQuad, 0.0, 1.0, 0.0, 0.0, 100.0;\n"
        "Curve:Cubic,\n  DummyCub, 0.0, 1.0, 0.0, 0.0, 0.0, 100.0;\n"
    )
    adapted, counts = adapt_us_idf_for_gpusim(raw)
    assert "Curve:Linear" not in adapted
    assert "Curve:Quadratic" not in adapted
    assert "Curve:Cubic" not in adapted
    assert counts["stripped_objects"] >= 3
    rung, check = check_general_subset(adapted)
    assert check.passed, check.reason
    assert rung is not None


def test_retrofit_patch_matches_full_recompile() -> None:
    """In-memory batch patching must match full IDF re-compilation across all 8 cells."""
    epw_path = NYC_EPW
    if not epw_path.is_file():
        epw_path = (
            REPO_ROOT
            / "openubem/data/weather"
            / "USA_NY_New.York-Central.Park.Obs-Belvedere.Castle.725053_TMYx.2011-2025.epw"
        )
    if not epw_path.is_file():
        pytest.skip("NYC EPW not found locally")

    pool = _sample_pilot_idfs("nyc_centre", limit=6)
    samples = pool[:2] + pool[4:6] if len(pool) >= 6 else pool
    if len(samples) < 2:
        pytest.skip("nyc_centre Step-3 IDF archive not available")

    weather = load_epw_weather(epw_path, steps_per_hour=6)
    measure_specs = load_measures()
    campaign_cells = build_full_factorial_campaign(measure_specs)
    archetype_id = "OpenUBEMCommercialOffice"

    adapted_list: list[str] = []
    stems: list[str] = []
    compiled_base: list[dict[str, object]] = []
    deltas_list = []
    for stem, raw in samples:
        adapted, _ = adapt_us_idf_for_gpusim(raw)
        adapted_list.append(adapted)
        stems.append(stem)
        comp = _compile_one_general_building(
            adapted,
            stem,
            [REPO_ROOT],
            weather,
            compute_shading=False,
            shading_device="cpu",
            periodic_shadow_days=20,
        )
        compiled_base.append(comp)
        deltas_list.append(
            compute_building_retrofit_deltas(
                adapted, archetype_id, measure_specs, comp, [REPO_ROOT]
            )
        )

    site_weathers, site_indices = deduplicate_weather(
        [weather] * len(samples), len(samples)
    )
    base_batch = pack_compiled_general_buildings(
        compiled_base, site_indices, building_ids=stems
    )

    infil_cell_changed = False
    for scell in campaign_cells:
        if scell.name == "baseline":
            continue
        patched_batch, patched_changed = apply_scenario_patch_to_batch(
            base_batch, deltas_list, scell.measure_ids
        )
        ref_compiled = []
        ref_changed: list[int] = []
        for idx, (stem, adapted) in enumerate(zip(stems, adapted_list)):
            mod_text, chg = apply_retrofit_measures_to_idf_text(
                adapted, scell.measure_ids, archetype_id, measure_specs
            )
            if chg:
                ref_changed.append(idx)
            ref_compiled.append(
                _compile_one_general_building(
                    mod_text,
                    stem,
                    [REPO_ROOT],
                    weather,
                    compute_shading=False,
                    shading_device="cpu",
                    periodic_shadow_days=20,
                )
            )
        assert patched_changed == ref_changed, scell.name
        if scell.measure_ids == ("infiltration_tightening",):
            infil_cell_changed = bool(ref_changed)
        ref_batch = pack_compiled_general_buildings(
            ref_compiled, site_indices, building_ids=stems
        )
        np.testing.assert_allclose(
            patched_batch.zone_gain_conv_hr,
            ref_batch.zone_gain_conv_hr,
            rtol=1.0e-5,
            atol=1.0e-3,
        )
        np.testing.assert_allclose(
            patched_batch.zone_gain_rad_hr,
            ref_batch.zone_gain_rad_hr,
            rtol=1.0e-5,
            atol=1.0e-3,
        )
        np.testing.assert_allclose(
            patched_batch.bldg_lights_w_hr,
            ref_batch.bldg_lights_w_hr,
            rtol=1.0e-5,
            atol=1.0e-3,
        )
        np.testing.assert_allclose(
            patched_batch.zone_vent_flow_hr,
            ref_batch.zone_vent_flow_hr,
            rtol=1.0e-5,
            atol=1.0e-6,
        )
        np.testing.assert_allclose(
            patched_batch.zone_heat_sp_hr,
            ref_batch.zone_heat_sp_hr,
            rtol=1.0e-5,
            atol=1.0e-4,
        )
        np.testing.assert_allclose(
            patched_batch.zone_cool_sp_hr,
            ref_batch.zone_cool_sp_hr,
            rtol=1.0e-5,
            atol=1.0e-4,
        )
    assert infil_cell_changed, "Expected infiltration_tightening to change >= 1 sample"

    # Full physics parity check on combined all-3-measures cell
    all_cell = campaign_cells[-1]
    patched_all, _ = apply_scenario_patch_to_batch(
        base_batch, deltas_list, all_cell.measure_ids
    )
    ref_all_compiled = [
        _compile_one_general_building(
            apply_retrofit_measures_to_idf_text(
                adapted, all_cell.measure_ids, archetype_id, measure_specs
            )[0],
            stem,
            [REPO_ROOT],
            weather,
            compute_shading=False,
            shading_device="cpu",
            periodic_shadow_days=20,
        )
        for stem, adapted in zip(stems, adapted_list)
    ]
    ref_all_batch = pack_compiled_general_buildings(
        ref_all_compiled, site_indices, building_ids=stems
    )
    res_patch = run_general_host(patched_all, site_weathers, max_workers=2)
    res_ref = run_general_host(ref_all_batch, site_weathers, max_workers=2)
    np.testing.assert_allclose(
        res_patch.annual_heating_kwh, res_ref.annual_heating_kwh, rtol=1.0e-4, atol=1e-2
    )
    np.testing.assert_allclose(
        res_patch.annual_cooling_kwh, res_ref.annual_cooling_kwh, rtol=1.0e-4, atol=1e-2
    )


def test_progress_tracker_emits_percent_and_heartbeat(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ProgressTracker prints flushed percentages and writes atomic JSON heartbeats."""
    status_file = tmp_path / "progress.json"
    mirror_file = tmp_path / "mirror" / "progress.json"
    tracker = ProgressTracker(
        "smoke",
        4,
        unit="runs",
        status_path=status_file,
        mirror_path=mirror_file,
        heartbeat_interval_s=0.0,
    )
    tracker.update(2, detail="halfway")
    tracker.finish(detail="complete")

    out = capsys.readouterr().out
    assert "0/4 runs (  0.0%)" in out
    assert "2/4 runs ( 50.0%)" in out
    assert "4/4 runs (100.0%)" in out

    for path in (status_file, mirror_file):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["stage"] == "smoke"
        assert data["completed"] == 4
        assert data["total"] == 4
        assert data["percent"] == 100.0
        assert data["done"] is True
