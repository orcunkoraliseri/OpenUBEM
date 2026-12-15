"""Offline tests for cache_guard, runner/parallel opt-in hooks, and explorer."""
from __future__ import annotations

import base64
import gzip
import json
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from openubem.simulation.cache_guard import (
    compute_run_fingerprint,
    enforce_err_size_cap,
    is_fingerprint_current,
    write_run_fingerprint,
)
from openubem.simulation.parallel import SimTask, _split_resume
from openubem.simulation.runner import run_energyplus
from openubem.viz.explorer_bundle import (
    ExplorerPage,
    build_explorer_bundle,
    render_compliance_scorecard_html,
)


def test_fingerprint_invalidation_and_split_resume(tmp_path: Path) -> None:
    """Verify SHA-256 cache guard invalidates stale runs when IDF/EPW changes."""
    idf = tmp_path / "b1.idf"
    epw = tmp_path / "weather.epw"
    idf.write_text("Version, 23.1;\n", encoding="utf-8")
    epw.write_text("LOCATION,Test\n", encoding="utf-8")

    sim_root = tmp_path / "sim"
    wd = sim_root / "b1"
    wd.mkdir(parents=True)
    (wd / "eplusout.end").write_text(
        "EnergyPlus Completed Successfully-- 0 Warning; 0 Severe Errors",
        encoding="utf-8",
    )
    (wd / "eplusout.sql").write_text("stub", encoding="utf-8")

    task = SimTask("b1", str(idf), str(epw), str(wd))

    # Default legacy mode still treats completed dir without fingerprint as cached.
    fresh_def, cached_def = _split_resume(
        [task], force_rerun=False, sim_root=sim_root
    )
    assert len(fresh_def) == 0 and len(cached_def) == 1

    # Opt-in verify_fingerprint rejects missing fingerprint and re-queues fresh.
    fp = compute_run_fingerprint(idf, epw, "23.1")
    assert is_fingerprint_current(wd, fp) is False
    write_run_fingerprint(wd, fp)
    assert is_fingerprint_current(wd, fp) is True

    fresh_ok, cached_ok = _split_resume(
        [task],
        force_rerun=False,
        sim_root=sim_root,
        verify_fingerprint=True,
        ep_version="23.1",
    )
    assert len(fresh_ok) == 0 and len(cached_ok) == 1

    # Mutate IDF -> fingerprint mismatch -> invalidated and queued as fresh.
    idf.write_text("Version, 23.1;\nZone, Z1;\n", encoding="utf-8")
    fresh_stale, cached_stale = _split_resume(
        [task],
        force_rerun=False,
        sim_root=sim_root,
        verify_fingerprint=True,
        ep_version="23.1",
    )
    assert len(fresh_stale) == 1 and len(cached_stale) == 0


def test_err_size_cap_and_runner_opt_in(tmp_path: Path) -> None:
    """Verify atomic eplusout.err truncation cap directly and via run_energyplus."""
    err_file = tmp_path / "eplusout.err"
    err_file.write_bytes(b"HEAD_" * 500 + b"MID_" * 5000 + b"TAIL_" * 500)
    res = enforce_err_size_cap(err_file, max_bytes=4096, head_bytes=512, tail_bytes=512)
    assert res["truncated"] is True
    assert res["final_bytes"] <= 4096
    content = err_file.read_bytes()
    assert content.startswith(b"HEAD_")
    assert b"OPENUBEM TRUNCATED" in content
    assert content.endswith(b"TAIL_")

    task = SimTask(
        "b1",
        str(tmp_path / "b1.idf"),
        str(tmp_path / "b1.epw"),
        str(tmp_path / "run_cap"),
    )
    wd = Path(task.work_dir)
    wd.mkdir(parents=True)
    (wd / "eplusout.err").write_bytes(b"W" * 5000)

    mock_proc = MagicMock()
    mock_proc.returncode = 0
    mock_proc.stdout = "ok"
    mock_proc.stderr = ""
    with patch(
        "openubem.simulation.runner.subprocess.run", return_value=mock_proc
    ):
        run_energyplus(task, max_err_bytes=1024)
    assert (wd / "eplusout.err").stat().st_size <= 1024


def test_offline_explorer_bundle_and_scorecard(tmp_path: Path) -> None:
    """Verify offline scorecard, gzip+srcdoc bundling, and zero URL/em-dash guard."""
    scorecard = render_compliance_scorecard_html(
        "Indoor Comfort & Mould Risk \u2014 Summary",
        [
            {
                "label": "Summer Overheating",
                "status": "PASS",
                "metric": "0.0%",
                "detail": "Meets adaptive comfort standard",
            },
            {
                "label": "Corner Mould Risk",
                "status": "WARNING",
                "metric": "1.25",
                "detail": "Inspect cold bridge",
            },
        ],
        disclaimer="SCREENING ONLY \u2014 VERIFY BEFORE DESIGN",
    )
    assert "\u2014" not in scorecard
    assert "PASS [OK]" in scorecard
    assert "WARN [!]" in scorecard

    pages = [
        ExplorerPage(
            route="overview",
            title="Overview",
            group="step",
            html_content="<html><body><h1>District Overview</h1></body></html>",
        ),
        ExplorerPage(
            route="comfort_report",
            title="Comfort Scorecard",
            group="report",
            parent_route="overview",
            html_content=scorecard,
        ),
    ]
    out_html = tmp_path / "explorer.html"
    audit = build_explorer_bundle(pages, out_html)
    assert audit["page_count"] == 2
    assert audit["external_url_count"] == 0
    assert audit["em_dash_count"] == 0

    bundle_txt = out_html.read_text(encoding="utf-8")
    assert "DecompressionStream" in bundle_txt
    assert "frame.srcdoc" in bundle_txt
    assert "URL.createObjectURL" not in bundle_txt

    m = re.search(r"const PAGES = (\[.*?\]);", bundle_txt)
    assert m is not None
    packed = json.loads(m.group(1))
    for item in packed:
        decoded = gzip.decompress(base64.b64decode(item["gzip_b64"])).decode("utf-8")
        assert "\u2014" not in decoded
        assert "http://" not in decoded.lower()
        assert "https://" not in decoded.lower()

    bad_page = ExplorerPage(
        route="bad",
        title="Bad",
        group="step",
        html_content=(
            "<html><script src='https://cdn.example.com/a.js'></script></html>"
        ),
    )
    with pytest.raises(ValueError, match="zero external URLs"):
        build_explorer_bundle([bad_page], tmp_path / "bad.html")
