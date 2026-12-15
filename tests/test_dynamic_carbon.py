"""Offline unit tests for openubem.results.dynamic_carbon."""
from __future__ import annotations

import math

import numpy as np

from openubem.results.dynamic_carbon import (
    builtin_trajectory,
    compute_hourly_carbon,
    compute_snapshot_carbon,
    compute_trajectory_carbon,
    evaluate_three_basis_carbon,
)


def test_snapshot_and_trajectory_carbon() -> None:
    """Verify snapshot and multi-year grid decarbonisation trajectory math."""
    snap = compute_snapshot_carbon(
        elec_kwh=1000.0,
        gas_kwh=2000.0,
        district_kwh=500.0,
        elec_factor=0.15,
        gas_factor=0.181,
        district_factor=0.226,
    )
    assert math.isclose(
        snap["total_kgco2e"], 150.0 + 362.0 + 113.0, rel_tol=1e-9
    )

    traj_flat = builtin_trajectory(
        "flat_snapshot",
        start_year=2026,
        horizon_years=10,
        initial_elec_factor=0.15,
        gas_factor=0.181,
    )
    traj_dec = builtin_trajectory(
        "linear_decarb_2050",
        start_year=2026,
        horizon_years=10,
        initial_elec_factor=0.15,
        final_elec_factor=0.02,
        gas_factor=0.181,
    )
    res_flat = compute_trajectory_carbon(1000.0, 0.0, traj_flat)
    res_dec = compute_trajectory_carbon(1000.0, 0.0, traj_dec)
    assert math.isclose(res_flat["total_kgco2e"], 1500.0, rel_tol=1e-9)
    assert res_dec["total_kgco2e"] < res_flat["total_kgco2e"]


def test_hourly_peak_covariance_and_winter_evening() -> None:
    """Verify hourly intensity covariance > 1 when peak loads hit dirty hours."""
    n_h = 48
    months = np.array([1] * 24 + [7] * 24, dtype=np.int32)
    hours = np.tile(np.arange(1, 25, dtype=np.int32), 2)

    elec = np.full(n_h, 10.0)
    intensity = np.full(n_h, 0.10)
    we_mask = np.isin(months, (11, 12, 1, 2)) & np.isin(hours, (16, 17, 18, 19))
    elec[we_mask] = 45.0
    intensity[we_mask] = 0.35

    res = compute_hourly_carbon(
        elec, intensity, months=months, hours=hours
    )
    assert res["peak_covariance_ratio"] > 1.0
    assert res["winter_evening_peak_kw"] == 45.0
    assert res["peak_elec_kw"] == 45.0


def test_three_basis_and_nan_propagation() -> None:
    """Verify combined three-basis report and NaN propagation."""
    traj = builtin_trajectory("linear_decarb_2050", horizon_years=5)
    res = evaluate_three_basis_carbon(
        np.full(24, 10.0),
        np.full(24, 0.14),
        annual_gas_kwh=100.0,
        snapshot_elec_factor=0.14,
        trajectory=traj,
        months=np.full(24, 1, dtype=np.int32),
        hours=np.arange(1, 25, dtype=np.int32),
    )
    assert res["snapshot"]["provenance"] == "observed_factors"
    assert res["trajectory"]["horizon_years"] == 5
    assert math.isclose(res["hourly"]["peak_covariance_ratio"], 1.0, abs_tol=1e-6)

    nan_snap = compute_snapshot_carbon(
        float("nan"), 100.0, elec_factor=0.14
    )
    assert math.isnan(nan_snap["total_kgco2e"])
    assert nan_snap["provenance"] == "nan_propagated"
