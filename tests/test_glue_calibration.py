"""Offline unit tests for ASHRAE 14 metrics and fail-closed GLUE calibration."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from openubem.analysis import (
    GlueThresholds,
    compute_ashrae14_metrics,
    evaluate_glue_acceptance,
    evaluate_sensor_residuals,
    load_hourly_sensor_table,
)


def test_compute_ashrae14_metrics_exact_dof_and_guards() -> None:
    """Verify exact (n - p) ASHRAE 14 NMBE, CV(RMSE), sign flip, and guards."""
    meas = np.full(12, 100.0, dtype=np.float64)
    sim = np.array([103.0] * 12, dtype=np.float64)
    res_sm = compute_ashrae14_metrics(sim, meas, p=1, sign_convention="S - M")
    res_ms = compute_ashrae14_metrics(sim, meas, p=1, sign_convention="m - s")

    expected_nmbe = 100.0 * (12.0 * 3.0) / (11.0 * 100.0)
    expected_cv = 100.0 * np.sqrt((12.0 * 9.0) / 11.0) / 100.0
    assert res_sm["dof"] == 11
    assert abs(res_sm["nmbe_pct_exact"] - expected_nmbe) < 1.0e-9
    assert abs(res_sm["cv_rmse_pct_exact"] - expected_cv) < 1.0e-9
    assert abs(res_ms["nmbe_pct_exact"] + expected_nmbe) < 1.0e-9
    assert res_sm["pass_monthly_nmbe5_cv15"] is True
    assert res_sm["pass_hourly_nmbe10_cv30"] is True

    with pytest.raises(ValueError, match="n > p"):
        compute_ashrae14_metrics([100.0], [100.0], p=1)
    with pytest.raises(ValueError, match="positive"):
        compute_ashrae14_metrics([0.0, 0.0], [0.0, 0.0], p=0)


def test_load_hourly_sensor_table_csv_and_parquet(tmp_path: Path) -> None:
    """Verify CSV and Parquet sensor loading attaches observed provenance."""
    raw = pd.DataFrame(
        {
            "timestamp": [
                "2026-07-01T00:00:00Z",
                "2026-07-01T01:00:00Z",
                "2026-07-01T00:00:00Z",
            ],
            "zone_id": ["Z1", "Z1", "Z2"],
            "temp_c": [21.5, 21.8, 22.1],
            "rh_pct": [51.0, 52.0, 49.0],
        }
    )
    csv_path = tmp_path / "sensors.csv"
    pq_path = tmp_path / "sensors.parquet"
    raw.to_csv(csv_path, index=False)
    raw.to_parquet(pq_path, index=False)

    df_csv = load_hourly_sensor_table(csv_path)
    df_pq = load_hourly_sensor_table(pq_path)
    assert list(df_csv["provenance"].unique()) == ["observed"]
    assert list(df_pq["provenance"].unique()) == ["observed"]
    assert len(df_csv) == 3 and len(df_pq) == 3
    assert pd.api.types.is_datetime64_any_dtype(df_csv["timestamp"])


def test_evaluate_sensor_residuals_train_holdout_split() -> None:
    """Verify MBE sign (S - M), RMSE, per-zone breakdown, and holdout split."""
    obs = pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-07-01", periods=4, freq="h"),
            "zone_id": ["Z1", "Z1", "Z2", "Z2"],
            "temp_c": [20.0, 22.0, 21.0, 23.0],
        }
    )
    sim = pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-07-01", periods=4, freq="h"),
            "zone_id": ["Z1", "Z1", "Z2", "Z2"],
            "temp_c": [21.0, 23.0, 21.5, 22.5],
        }
    )
    holdout = np.array([False, False, False, True])
    res = evaluate_sensor_residuals(sim, obs, holdout_mask=holdout)
    assert res["overall"]["n_pairs"] == 4
    assert abs(res["overall"]["mbe"] - 0.5) < 1.0e-6
    assert abs(res["by_zone"]["Z1"]["mbe"] - 1.0) < 1.0e-6
    assert abs(res["by_zone"]["Z2"]["mbe"] - 0.0) < 1.0e-6
    assert res["holdout"]["n_pairs"] == 1
    assert abs(res["holdout"]["mbe"] - (-0.5)) < 1.0e-6


def test_glue_acceptance_strict_pass_and_fail_closed() -> None:
    """Verify strict MAP promotion on pass and fail-closed rejection on gate miss."""
    rng = np.random.default_rng(42)
    x_cand = rng.uniform(0.0, 1.0, size=(30, 2))
    mbe = np.linspace(-0.4, 0.4, 30)
    rmse = np.linspace(0.6, 1.2, 30)
    metrics = {"mbe": mbe, "rmse": rmse}
    thr = GlueThresholds(max_abs_mbe=0.5, max_rmse=1.3, min_behavioural_count=20)

    ok = evaluate_glue_acceptance(x_cand, metrics, ["ach", "u_wall"], thresholds=thr)
    assert ok["release"] is True
    assert ok["map_promoted"] is True
    assert ok["n_behavioural"] == 30
    assert ok["promoted_map_candidate_id"] in ok["strict_passing_candidate_ids"]
    for pn in ("ach", "u_wall"):
        q = ok["posterior_parameter_quantiles"][pn]
        assert q["p05"] <= q["p50"] <= q["p95"]

    strict_insufficient = GlueThresholds(
        max_abs_mbe=0.1, max_rmse=0.8, min_behavioural_count=20
    )
    fail_cnt = evaluate_glue_acceptance(
        x_cand, metrics, ["ach", "u_wall"], thresholds=strict_insufficient
    )
    assert fail_cnt["release"] is False
    assert fail_cnt["map_promoted"] is False
    assert fail_cnt["promoted_map_params"] is None
    assert fail_cnt["behavioural_vectors"] == []
    assert fail_cnt["diagnostic_only_min_loss_candidate"]["note"] == (
        "DIAGNOSTIC_ONLY_NOT_PROMOTED_FOR_RELEASE"
    )

    fail_holdout = evaluate_glue_acceptance(
        x_cand,
        metrics,
        ["ach", "u_wall"],
        thresholds=thr,
        holdout_check={"pass": False},
    )
    assert fail_holdout["release"] is False
    assert fail_holdout["map_promoted"] is False
    assert "untouched_holdout_check_failed" in fail_holdout["failure_reasons"]
