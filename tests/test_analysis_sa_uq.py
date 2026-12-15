"""Offline unit tests for openubem.analysis (Morris, surrogate Sobol, CRN, Shapley)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy.stats import qmc

from openubem.analysis import (
    BlendedSurrogate,
    ParameterSpec,
    analyze_morris,
    jansen_sobol,
    jansen_sobol_linear_pce_gpu,
    paired_crn_compare,
    pawn_sensitivity,
    sample_morris_optimal,
    savage_score_corr,
    select_representative_weeks,
    shapley_attribution,
    spearman_rho,
    true_range_coverage,
)


def test_morris_sampling_and_screening_convergence() -> None:
    """Verify optimal Morris sampling, log10 mapping, and Sarrazin cutoff."""
    params = [
        ParameterSpec("u_wall", 0.2, 2.0, scale="linear"),
        ParameterSpec("ach_base", 0.1, 1.0, scale="log10"),
        ParameterSpec("shgc", 0.3, 0.7, scale="linear"),
        ParameterSpec("noise_param", 0.0, 1.0, scale="linear"),
    ]
    x_u, x_p = sample_morris_optimal(params, r_final=20, num_levels=4, seed=7)
    assert x_u.shape == (20 * 5, 4)
    assert np.all((x_u >= 0.0) & (x_u <= 1.0))
    assert np.all((x_p[:, 1] >= 0.1) & (x_p[:, 1] <= 1.0))

    y = 10.0 * x_u[:, 0] + 4.0 * (x_u[:, 1] ** 2) + 1.5 * x_u[:, 2] + 0.02 * x_u[:, 3]
    report = analyze_morris(x_u, y, params, num_levels=4, n_boot=200, seed=7)
    assert "u_wall" in report["active_names"]
    assert "ach_base" in report["active_names"]
    assert "noise_param" in report["frozen_names"]
    assert report["spearman_half_vs_full"] >= 0.90
    assert report["savage_half_vs_full"] >= 0.90


def test_rank_correlations() -> None:
    """Verify Spearman and top-weighted Savage-score rank correlation."""
    a = np.array([10.0, 5.0, 2.0, 1.0, 0.5])
    b = np.array([11.0, 4.5, 2.1, 0.4, 1.2])
    assert math.isclose(spearman_rho(a, a), 1.0, abs_tol=1e-9)
    assert math.isclose(savage_score_corr(a, a), 1.0, abs_tol=1e-9)
    assert savage_score_corr(a, b) > 0.85


def test_representative_week_selection() -> None:
    """Verify 5-week EPW stratification produces weights summing to 52."""
    n_h = 8760
    hours_idx = np.arange(n_h)
    day_of_yr = hours_idx // 24
    months = np.clip((day_of_yr // 30) + 1, 1, 12)
    days = (day_of_yr % 30) + 1
    seasonal_t = 12.0 - 10.0 * np.cos(2.0 * np.pi * day_of_yr / 365.0)
    diurnal = 3.0 * np.sin(2.0 * np.pi * (hours_idx % 24) / 24.0)
    df = pd.DataFrame({
        "month": months,
        "day": days,
        "dry_bulb_c": seasonal_t + diurnal,
        "relative_humidity_pct": 70.0 + 15.0 * np.sin(2.0 * np.pi * day_of_yr / 180.0),
        "global_horizontal_wm2": np.maximum(
            0.0, 500.0 * np.sin(np.pi * (hours_idx % 24) / 24.0)
        ),
        "wind_speed_ms": np.full(n_h, 3.5),
    })
    plan = select_representative_weeks(df, lead_in_days=10)
    assert len(plan["medoids"]) == 5
    assert len(set(plan["medoids"])) == 5
    assert sum(plan["weights_52"]) == 52
    assert all(len(span) == 2 for span in plan["lead_in_hours"])


def test_surrogate_sobol_and_pawn_fallback() -> None:
    """Verify PCE/GP surrogate passes Q2>=0.95 on smooth polynomial and PAWN gates."""
    k = 4
    x_u = qmc.Sobol(d=k, scramble=True, seed=11).random_base2(7)
    y_smooth = 5.0 * x_u[:, 0] + 3.0 * (x_u[:, 1] ** 2) + 1.5 * x_u[:, 0] * x_u[:, 2]

    surr = BlendedSurrogate(k=k, q2_threshold=0.95, seed=11).fit(x_u, y_smooth)
    assert surr.method == "surrogate"
    assert surr.q2_best >= 0.95

    s1, st = jansen_sobol(surr.predict, k=k, m_qmc=2048, seed=11)
    assert s1[0] > s1[3]
    assert st[0] > st[3]
    assert st[2] > st[3]

    s1_pce_cpu, st_pce_cpu = jansen_sobol_linear_pce_gpu(
        surr.pce.intercept_,
        surr.pce.weights_,
        surr.pce.term_specs_,
        k=k,
        m_qmc=1024,
        seed=11,
        device="cpu",
    )
    assert np.all((s1_pce_cpu >= 0.0) & (st_pce_cpu >= 0.0))

    rng = np.random.default_rng(123)
    y_noisy = rng.normal(0.0, 10.0, size=len(x_u))
    surr_bad = BlendedSurrogate(k=k, q2_threshold=0.95, seed=11).fit(x_u, y_noisy)
    assert surr_bad.method == "pawn_fallback"
    assert surr_bad.pawn_scores is not None
    assert len(pawn_sensitivity(x_u, y_noisy)) == k


def test_paired_crn_shapley_and_coverage() -> None:
    """Verify Paired CRN dominance, 2^K Shapley additivity, and PICP_90."""
    rng = np.random.default_rng(5)
    base = 100.0 + rng.normal(0.0, 10.0, size=200)
    var_a = base * 0.70
    var_b = base * 0.85
    crn = paired_crn_compare(
        {"BASE": base, "A": var_a, "B": var_b}, baseline_key="BASE"
    )
    assert crn["variants"]["A"]["prob_beats_base"] == 1.0
    assert crn["pairwise_dominance"]["A"]["B"] == 1.0

    coalitions = {
        frozenset(): 100.0,
        frozenset({"HP"}): 50.0,
        frozenset({"GLZ"}): 85.0,
        frozenset({"PPL"}): 90.0,
        frozenset({"HP", "GLZ"}): 42.0,
        frozenset({"HP", "PPL"}): 44.0,
        frozenset({"GLZ", "PPL"}): 77.0,
        frozenset({"HP", "GLZ", "PPL"}): 36.0,
    }
    shp = shapley_attribution(coalitions, ["HP", "GLZ", "PPL"])
    assert shp["additivity_error"] < 1e-9
    assert math.isclose(shp["combined_saving"], 64.0, abs_tol=1e-9)
    assert 0.80 <= shp["interaction_ratio"] <= 0.90

    y_obs = np.linspace(1.0, 10.0, 10)
    p05 = np.full(10, 1.5)
    p95 = np.full(10, 9.5)
    cov = true_range_coverage(y_obs, p05, p95)
    assert math.isclose(cov["picp_90"], 0.80, abs_tol=1e-6)
    assert cov["within_target_band"] is True
