"""Opt-in GLUE behavioural sensor calibration and ASHRAE 14 metrics."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class GlueThresholds:
    """Acceptance thresholds for fail-closed GLUE behavioural screening."""

    max_abs_mbe: float = 1.0
    max_rmse: float = 1.5
    max_abs_winter_mbe: float | None = None
    max_winter_rmse: float | None = None
    min_behavioural_count: int = 20


def compute_ashrae14_metrics(
    sim: np.ndarray | list[float],
    meas: np.ndarray | list[float],
    *,
    p: int = 1,
    sign_convention: str = "S - M",
) -> dict[str, Any]:
    """Compute ASHRAE Guideline 14-2023 NMBE and CV(RMSE) with exact (n - p) DOF.

    Args:
        sim: Simulated series values.
        meas: Measured reference series values.
        p: Number of regression parameters subtracted in degrees of freedom.
        sign_convention: Error residual sign ('S - M' or 'm - s').

    Returns:
        Dictionary of NMBE (%), CV(RMSE) (%), and monthly/hourly pass booleans.
    """
    s = np.asarray(sim, dtype=np.float64)
    m = np.asarray(meas, dtype=np.float64)
    if s.shape != m.shape or s.ndim != 1:
        raise ValueError(
            f"sim and meas must be 1D with equal length, got {s.shape} vs {m.shape}"
        )
    if not (np.all(np.isfinite(s)) and np.all(np.isfinite(m))):
        raise ValueError("sim and meas arrays must contain only finite values")

    n = int(len(m))
    p_int = int(p)
    if p_int < 0:
        raise ValueError(f"p must be non-negative, got {p_int}")
    if n <= p_int:
        raise ValueError(f"ASHRAE 14 requires n > p (got n={n}, p={p_int})")

    mean_m = float(np.mean(m))
    if mean_m <= 0.0:
        raise ValueError(f"Measured mean must be positive, got {mean_m}")
    if sign_convention not in ("S - M", "m - s"):
        raise ValueError(
            f"sign_convention must be 'S - M' or 'm - s', got {sign_convention!r}"
        )

    dof = n - p_int
    e_sm = s - m
    err = e_sm if sign_convention == "S - M" else -e_sm

    nmbe_pct = 100.0 * float(np.sum(err)) / (dof * mean_m)
    nmbe_sm_pct = 100.0 * float(np.sum(e_sm)) / (dof * mean_m)
    cv_rmse_pct = 100.0 * float(np.sqrt(np.sum(err * err) / dof)) / mean_m

    return {
        "n": n,
        "p": p_int,
        "dof": dof,
        "sign_convention": sign_convention,
        "nmbe_pct": round(nmbe_pct, 2),
        "nmbe_pct_s_minus_m": round(nmbe_sm_pct, 2),
        "nmbe_pct_m_minus_s": round(-nmbe_sm_pct, 2),
        "cv_rmse_pct": round(cv_rmse_pct, 2),
        "nmbe_pct_exact": nmbe_pct,
        "cv_rmse_pct_exact": cv_rmse_pct,
        "pass_monthly_nmbe5_cv15": bool(abs(nmbe_pct) <= 5.0 and cv_rmse_pct <= 15.0),
        "pass_hourly_nmbe10_cv30": bool(abs(nmbe_pct) <= 10.0 and cv_rmse_pct <= 30.0),
        "sim_sum": round(float(np.sum(s)), 3),
        "meas_sum": round(float(np.sum(m)), 3),
        "meas_mean": round(mean_m, 4),
    }


def load_hourly_sensor_table(
    path: Path | str,
    *,
    timestamp_col: str = "timestamp",
    zone_col: str = "zone_id",
    temp_col: str = "temp_c",
    rh_col: str | None = "rh_pct",
) -> pd.DataFrame:
    """Load hourly indoor sensor observations from CSV or Parquet safely.

    Args:
        path: Input `.csv` or `.parquet` file path.
        timestamp_col: Timestamp column name.
        zone_col: Zone identifier column name.
        temp_col: Measured air or operative temperature column name (deg C).
        rh_col: Optional relative humidity column name (%).

    Returns:
        Normalized DataFrame with parsed UTC-naive `datetime64` timestamps and
        `provenance = 'observed'` attached when absent.
    """
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(f"Sensor file does not exist: {src}")

    suffix = src.suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(src)
    elif suffix in {".parquet", ".pq"}:
        df = pd.read_parquet(src)
    else:
        raise ValueError(f"Unsupported sensor file extension: {suffix!r}")

    required = [timestamp_col, zone_col, temp_col]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Sensor table missing required columns: {missing}")

    out = df.copy()
    parsed_ts = pd.to_datetime(out[timestamp_col], utc=True, errors="raise")
    out[timestamp_col] = parsed_ts.dt.tz_convert(None)
    out[zone_col] = out[zone_col].astype(str)
    out[temp_col] = pd.to_numeric(out[temp_col], errors="raise").astype(np.float64)
    if out.empty or not bool(np.all(np.isfinite(out[temp_col].to_numpy()))):
        raise ValueError("Sensor table must be non-empty with finite temperatures")

    if rh_col is not None and rh_col in out.columns:
        out[rh_col] = pd.to_numeric(out[rh_col], errors="coerce").astype(np.float64)
    if "provenance" not in out.columns:
        out["provenance"] = "observed"
    return out


def _residual_stats(sim_vals: np.ndarray, obs_vals: np.ndarray) -> dict[str, Any]:
    """Compute signed MBE (`S - M`), RMSE, and MAE on finite paired samples."""
    fin = np.isfinite(sim_vals) & np.isfinite(obs_vals)
    n = int(np.sum(fin))
    if n == 0:
        return {"n_pairs": 0, "mbe": None, "rmse": None, "mae": None}
    diff = sim_vals[fin] - obs_vals[fin]
    return {
        "n_pairs": n,
        "mbe": round(float(np.mean(diff)), 6),
        "rmse": round(float(np.sqrt(np.mean(diff * diff))), 6),
        "mae": round(float(np.mean(np.abs(diff))), 6),
    }


def evaluate_sensor_residuals(
    sim_df: pd.DataFrame,
    obs_df: pd.DataFrame,
    *,
    zone_col: str = "zone_id",
    timestamp_col: str = "timestamp",
    value_col: str = "temp_c",
    holdout_mask: np.ndarray | pd.Series | None = None,
) -> dict[str, Any]:
    """Evaluate residual MBE (`S - M`), RMSE, and MAE against paired sensor rows.

    Args:
        sim_df: Simulated time-series table containing join keys and `value_col`.
        obs_df: Observed sensor table containing join keys and `value_col`.
        zone_col: Zone identifier column name.
        timestamp_col: Timestamp column name.
        value_col: Value column compared (`S - M`).
        holdout_mask: Optional boolean mask aligned to `obs_df` marking holdout rows.

    Returns:
        Dictionary with `overall`, `by_zone`, `train`, and optional `holdout` metrics.
    """
    for name, frame in (("sim_df", sim_df), ("obs_df", obs_df)):
        for req in (zone_col, timestamp_col, value_col):
            if req not in frame.columns:
                raise ValueError(f"{name} missing required column {req!r}")

    sim_clean = sim_df[[zone_col, timestamp_col, value_col]].copy()
    obs_clean = obs_df[[zone_col, timestamp_col, value_col]].copy()
    sim_clean[zone_col] = sim_clean[zone_col].astype(str)
    obs_clean[zone_col] = obs_clean[zone_col].astype(str)
    sim_clean[timestamp_col] = pd.to_datetime(
        sim_clean[timestamp_col], utc=True
    ).dt.tz_convert(None)
    obs_clean[timestamp_col] = pd.to_datetime(
        obs_clean[timestamp_col], utc=True
    ).dt.tz_convert(None)

    if holdout_mask is not None:
        hmask = np.asarray(holdout_mask, dtype=bool).reshape(-1)
        if len(hmask) != len(obs_clean):
            raise ValueError(
                f"holdout_mask len ({len(hmask)}) != obs_df len ({len(obs_clean)})"
            )
        obs_clean["_is_holdout"] = hmask
    else:
        obs_clean["_is_holdout"] = False

    merged = pd.merge(
        sim_clean,
        obs_clean,
        on=[zone_col, timestamp_col],
        how="inner",
        suffixes=("_sim", "_obs"),
    )
    if merged.empty:
        raise ValueError("Zero aligned sensor-simulation pairs found on join keys")

    sim_v = merged[f"{value_col}_sim"].to_numpy(dtype=np.float64)
    obs_v = merged[f"{value_col}_obs"].to_numpy(dtype=np.float64)
    is_hold = merged["_is_holdout"].to_numpy(dtype=bool)

    by_zone: dict[str, dict[str, Any]] = {}
    for zid, grp in merged.groupby(zone_col, sort=True):
        by_zone[str(zid)] = _residual_stats(
            grp[f"{value_col}_sim"].to_numpy(dtype=np.float64),
            grp[f"{value_col}_obs"].to_numpy(dtype=np.float64),
        )

    out: dict[str, Any] = {
        "overall": _residual_stats(sim_v, obs_v),
        "by_zone": by_zone,
        "train": _residual_stats(sim_v[~is_hold], obs_v[~is_hold]),
    }
    if holdout_mask is not None:
        out["holdout"] = _residual_stats(sim_v[is_hold], obs_v[is_hold])
    return out


def _build_candidate_summary(
    x_row: np.ndarray,
    param_names: list[str],
    metrics: dict[str, np.ndarray],
    idx: int,
) -> dict[str, Any]:
    """Assemble rounded parameter and metric dictionary for candidate `idx`."""
    pred = {
        "mbe": round(float(metrics["mbe"][idx]), 4),
        "rmse": round(float(metrics["rmse"][idx]), 4),
    }
    if "winter_mbe" in metrics:
        pred["winter_mbe"] = round(float(metrics["winter_mbe"][idx]), 4)
    if "winter_rmse" in metrics:
        pred["winter_rmse"] = round(float(metrics["winter_rmse"][idx]), 4)
    return {
        "params": {pn: round(float(x_row[j]), 6) for j, pn in enumerate(param_names)},
        "predicted": pred,
    }


def evaluate_glue_acceptance(
    x_candidates: np.ndarray,
    candidate_metrics: dict[str, np.ndarray],
    param_names: list[str],
    *,
    thresholds: GlueThresholds | None = None,
    holdout_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate strict fail-closed GLUE acceptance without threshold relaxation.

    Args:
        x_candidates: Parameter sample matrix of shape `[N, P]`.
        candidate_metrics: Dict with `mbe` and `rmse` `[N]` arrays, plus optional
            `winter_mbe` and `winter_rmse` `[N]` arrays.
        param_names: Ordered parameter names matching `x_candidates.shape[1]`.
        thresholds: Optional `GlueThresholds` overrides.
        holdout_check: Optional untouched holdout evaluation dict with `pass` bool.

    Returns:
        Structured GLUE acceptance dictionary with promoted MAP vector and quantiles on
        strict pass, or explicit fail-closed diagnosis on failure.
    """
    thr = thresholds if thresholds is not None else GlueThresholds()
    x_mat = np.asarray(x_candidates, dtype=np.float64)
    if x_mat.ndim != 2 or x_mat.shape[1] != len(param_names):
        raise ValueError(
            f"x_candidates {x_mat.shape} incompatible with {len(param_names)} params"
        )
    if "mbe" not in candidate_metrics or "rmse" not in candidate_metrics:
        raise ValueError("candidate_metrics must contain 'mbe' and 'rmse'")

    mbe = np.asarray(candidate_metrics["mbe"], dtype=np.float64).reshape(-1)
    rmse = np.asarray(candidate_metrics["rmse"], dtype=np.float64).reshape(-1)
    n_cand = len(x_mat)
    if len(mbe) != n_cand or len(rmse) != n_cand:
        raise ValueError("Candidate metric lengths must match x_candidates rows")

    m_mbe = np.abs(mbe) <= float(thr.max_abs_mbe)
    m_rmse = rmse <= float(thr.max_rmse)
    strict_mask = m_mbe & m_rmse
    pass_counts = {
        "mbe_pass": int(np.sum(m_mbe)),
        "rmse_pass": int(np.sum(m_rmse)),
    }

    norm_mbe = max(1.0e-6, float(thr.max_abs_mbe))
    norm_rmse = max(1.0e-6, float(thr.max_rmse) * 0.25)
    loss = (mbe / norm_mbe) ** 2 + ((rmse - float(np.min(rmse))) / norm_rmse) ** 2

    normalized_metrics = {"mbe": mbe, "rmse": rmse}
    if thr.max_abs_winter_mbe is not None or "winter_mbe" in candidate_metrics:
        if "winter_mbe" not in candidate_metrics:
            raise ValueError("max_abs_winter_mbe set but 'winter_mbe' missing")
        w_mbe = np.asarray(
            candidate_metrics["winter_mbe"], dtype=np.float64
        ).reshape(-1)
        if len(w_mbe) != n_cand:
            raise ValueError("winter_mbe length mismatch")
        normalized_metrics["winter_mbe"] = w_mbe
        if thr.max_abs_winter_mbe is not None:
            m_wmbe = np.abs(w_mbe) <= float(thr.max_abs_winter_mbe)
            strict_mask = strict_mask & m_wmbe
            pass_counts["winter_mbe_pass"] = int(np.sum(m_wmbe))
            loss = loss + (w_mbe / max(1.0e-6, float(thr.max_abs_winter_mbe))) ** 2

    if thr.max_winter_rmse is not None or "winter_rmse" in candidate_metrics:
        if "winter_rmse" not in candidate_metrics:
            raise ValueError("max_winter_rmse set but 'winter_rmse' missing")
        w_rmse = np.asarray(
            candidate_metrics["winter_rmse"], dtype=np.float64
        ).reshape(-1)
        if len(w_rmse) != n_cand:
            raise ValueError("winter_rmse length mismatch")
        normalized_metrics["winter_rmse"] = w_rmse
        if thr.max_winter_rmse is not None:
            m_wrmse = w_rmse <= float(thr.max_winter_rmse)
            strict_mask = strict_mask & m_wrmse
            pass_counts["winter_rmse_pass"] = int(np.sum(m_wrmse))
            norm_wr = max(1.0e-6, float(thr.max_winter_rmse) * 0.25)
            loss = loss + ((w_rmse - float(np.min(w_rmse))) / norm_wr) ** 2

    pass_counts["all_strict_pass"] = int(np.sum(strict_mask))
    fail_counts = {
        k.replace("_pass", "_fail"): n_cand - v for k, v in pass_counts.items()
    }

    diag_idx = int(np.argmin(loss))
    diag_summary = _build_candidate_summary(
        x_mat[diag_idx], param_names, normalized_metrics, diag_idx
    )
    diag_cand = {
        "note": "DIAGNOSTIC_ONLY_NOT_PROMOTED_FOR_RELEASE",
        "candidate_id": diag_idx,
        "params": diag_summary["params"],
        "predicted": diag_summary["predicted"],
        "objective_loss": round(float(loss[diag_idx]), 6),
    }

    passing_ids = [int(i) for i in np.flatnonzero(strict_mask)]
    n_strict = len(passing_ids)
    holdout_failed = bool(
        holdout_check is not None and holdout_check.get("pass") is False
    )

    if n_strict < int(thr.min_behavioural_count) or holdout_failed:
        reasons: list[str] = []
        if n_strict < int(thr.min_behavioural_count):
            reasons.append(
                f"strict_passing_count={n_strict} "
                f"< min_behavioural_count={thr.min_behavioural_count}"
            )
        if holdout_failed:
            reasons.append("untouched_holdout_check_failed")
        branch = (
            "fail_closed_insufficient_strict_gate"
            if n_strict < int(thr.min_behavioural_count)
            else "fail_closed_holdout_failed"
        )
        return {
            "release": False,
            "status": "DIAGNOSE_STRUCTURE_BEFORE_RESAMPLING",
            "branch": branch,
            "failure_reasons": reasons,
            "thresholds": {
                "max_abs_mbe": thr.max_abs_mbe,
                "max_rmse": thr.max_rmse,
                "max_abs_winter_mbe": thr.max_abs_winter_mbe,
                "max_winter_rmse": thr.max_winter_rmse,
                "min_behavioural_count": thr.min_behavioural_count,
            },
            "n_candidates": n_cand,
            "n_behavioural": n_strict,
            "per_criterion_pass_counts": pass_counts,
            "per_criterion_fail_counts": fail_counts,
            "strict_passing_candidate_ids": passing_ids,
            "map_promoted": False,
            "promoted_map_candidate_id": None,
            "promoted_map_params": None,
            "promoted_map_predicted": None,
            "posterior_parameter_quantiles": None,
            "behavioural_vectors": [],
            "diagnostic_only_min_loss_candidate": diag_cand,
        }

    best_pos = int(np.argmin(loss[strict_mask]))
    map_idx = int(passing_ids[best_pos])
    map_summary = _build_candidate_summary(
        x_mat[map_idx], param_names, normalized_metrics, map_idx
    )

    behav_x = x_mat[strict_mask]
    quantiles: dict[str, dict[str, float]] = {}
    for j, pn in enumerate(param_names):
        col = behav_x[:, j]
        quantiles[pn] = {
            "map": map_summary["params"][pn],
            "p05": round(float(np.percentile(col, 5.0)), 6),
            "p50": round(float(np.percentile(col, 50.0)), 6),
            "p95": round(float(np.percentile(col, 95.0)), 6),
        }

    order = np.argsort(loss[strict_mask])
    vectors: list[dict[str, Any]] = []
    for vec_rank, pos_in_pass in enumerate(order):
        cid = int(passing_ids[int(pos_in_pass)])
        cand_info = _build_candidate_summary(
            x_mat[cid], param_names, normalized_metrics, cid
        )
        row: dict[str, Any] = {
            "vector_id": f"glue_{vec_rank:04d}",
            "candidate_id": cid,
            **cand_info["params"],
            "pred_mbe": cand_info["predicted"]["mbe"],
            "pred_rmse": cand_info["predicted"]["rmse"],
            "objective_loss": round(float(loss[cid]), 6),
        }
        if "winter_mbe" in cand_info["predicted"]:
            row["pred_winter_mbe"] = cand_info["predicted"]["winter_mbe"]
        if "winter_rmse" in cand_info["predicted"]:
            row["pred_winter_rmse"] = cand_info["predicted"]["winter_rmse"]
        vectors.append(row)

    return {
        "release": True,
        "status": "STRICT_GLUE_PASS",
        "branch": "strict_glue_accepted",
        "failure_reasons": [],
        "thresholds": {
            "max_abs_mbe": thr.max_abs_mbe,
            "max_rmse": thr.max_rmse,
            "max_abs_winter_mbe": thr.max_abs_winter_mbe,
            "max_winter_rmse": thr.max_winter_rmse,
            "min_behavioural_count": thr.min_behavioural_count,
        },
        "n_candidates": n_cand,
        "n_behavioural": n_strict,
        "per_criterion_pass_counts": pass_counts,
        "per_criterion_fail_counts": fail_counts,
        "strict_passing_candidate_ids": passing_ids,
        "map_promoted": True,
        "promoted_map_candidate_id": map_idx,
        "promoted_map_params": map_summary["params"],
        "promoted_map_predicted": map_summary["predicted"],
        "posterior_parameter_quantiles": quantiles,
        "behavioural_vectors": vectors,
        "diagnostic_only_min_loss_candidate": diag_cand,
    }
