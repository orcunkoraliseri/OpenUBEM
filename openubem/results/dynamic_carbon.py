"""Multi-basis operational carbon accounting and winter evening peak metrics.

Supports three complementary carbon accounting bases:
1. Snapshot static conversion factors (year-1 / annual reporting).
2. Multi-year grid decarbonisation trajectory (lifecycle cumulative CO2e).
3. Hourly time-varying grid intensity capturing winter evening peak covariance.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class CarbonTrajectory:
    """Multi-year emission factor trajectory for lifecycle operational carbon.

    Attributes:
        name: Trajectory identifier.
        source: Provenance/source citation for factors.
        years: Tuple of calendar years covered.
        elec_kgco2_kwh: Annual grid electricity factor per year (kg CO2e/kWh).
        gas_kgco2_kwh: Annual natural gas factor per year (kg CO2e/kWh).
        district_kgco2_kwh: Annual district energy factor per year (kg CO2e/kWh).
    """

    name: str
    source: str
    years: tuple[int, ...]
    elec_kgco2_kwh: tuple[float, ...]
    gas_kgco2_kwh: tuple[float, ...]
    district_kgco2_kwh: tuple[float, ...]

    def __post_init__(self) -> None:
        n = len(self.years)
        if n == 0:
            raise ValueError("Trajectory must contain at least one year")
        if (
            len(self.elec_kgco2_kwh) != n
            or len(self.gas_kgco2_kwh) != n
            or len(self.district_kgco2_kwh) != n
        ):
            raise ValueError("All trajectory factor tuples must match years length")


def builtin_trajectory(
    kind: str,
    *,
    start_year: int = 2026,
    horizon_years: int = 25,
    initial_elec_factor: float = 0.14395,
    final_elec_factor: float = 0.025,
    gas_factor: float = 0.181,
    district_factor: float = 0.226,
) -> CarbonTrajectory:
    """Construct a built-in multi-year grid decarbonisation trajectory.

    Args:
        kind: Trajectory shape ('flat_snapshot' or 'linear_decarb_2050').
        start_year: First appraisal year.
        horizon_years: Number of appraisal years.
        initial_elec_factor: Starting grid electricity factor (kg CO2e/kWh).
        final_elec_factor: End-of-horizon grid electricity factor (kg CO2e/kWh).
        gas_factor: Constant natural gas factor (kg CO2e/kWh).
        district_factor: Constant district heating factor (kg CO2e/kWh).

    Returns:
        Configured CarbonTrajectory instance.
    """
    if horizon_years < 1:
        raise ValueError("horizon_years must be >= 1")
    years = tuple(start_year + i for i in range(horizon_years))
    if kind == "flat_snapshot":
        elec = tuple(float(initial_elec_factor) for _ in years)
    elif kind == "linear_decarb_2050":
        vals = np.linspace(
            float(initial_elec_factor),
            float(final_elec_factor),
            horizon_years,
            dtype=np.float64,
        )
        elec = tuple(round(float(v), 6) for v in vals)
    else:
        raise ValueError(f"Unsupported builtin trajectory kind: {kind!r}")

    return CarbonTrajectory(
        name=kind,
        source=f"builtin_{kind}",
        years=years,
        elec_kgco2_kwh=elec,
        gas_kgco2_kwh=tuple(float(gas_factor) for _ in years),
        district_kgco2_kwh=tuple(float(district_factor) for _ in years),
    )


def compute_snapshot_carbon(
    elec_kwh: float,
    gas_kwh: float,
    district_kwh: float = 0.0,
    *,
    elec_factor: float,
    gas_factor: float = 0.181,
    district_factor: float = 0.226,
    source: str = "custom",
) -> dict[str, Any]:
    """Compute annual operational emissions using static snapshot factors.

    Args:
        elec_kwh: Annual electricity demand in kWh.
        gas_kwh: Annual natural gas demand in kWh.
        district_kwh: Annual district heating demand in kWh.
        elec_factor: Electricity emission factor in kg CO2e/kWh.
        gas_factor: Natural gas emission factor in kg CO2e/kWh.
        district_factor: District heating emission factor in kg CO2e/kWh.
        source: Provenance label for factor lineage.

    Returns:
        Dictionary of component and total kg CO2e plus provenance metadata.
    """
    vals = [float(elec_kwh), float(gas_kwh), float(district_kwh)]
    if any(np.isnan(v) for v in vals):
        nan = float("nan")
        return {
            "basis": "snapshot",
            "elec_kgco2e": nan,
            "gas_kgco2e": nan,
            "district_kgco2e": nan,
            "total_kgco2e": nan,
            "source": source,
            "provenance": "nan_propagated",
        }

    e_co2 = vals[0] * float(elec_factor)
    g_co2 = vals[1] * float(gas_factor)
    d_co2 = vals[2] * float(district_factor)
    return {
        "basis": "snapshot",
        "elec_kgco2e": round(e_co2, 4),
        "gas_kgco2e": round(g_co2, 4),
        "district_kgco2e": round(d_co2, 4),
        "total_kgco2e": round(e_co2 + g_co2 + d_co2, 4),
        "elec_factor": float(elec_factor),
        "gas_factor": float(gas_factor),
        "district_factor": float(district_factor),
        "source": source,
        "provenance": "observed_factors",
    }


def compute_trajectory_carbon(
    annual_elec_kwh: float,
    annual_gas_kwh: float,
    trajectory: CarbonTrajectory,
    annual_district_kwh: float = 0.0,
) -> dict[str, Any]:
    """Compute cumulative multi-year operational carbon under a grid trajectory.

    Args:
        annual_elec_kwh: Annual electricity demand in kWh/yr.
        annual_gas_kwh: Annual gas demand in kWh/yr.
        trajectory: CarbonTrajectory specifying year-by-year emission factors.
        annual_district_kwh: Annual district heat demand in kWh/yr.

    Returns:
        Dictionary with cumulative total_kgco2e, annual_mean_kgco2e, annual
        breakdown list, and trajectory provenance.
    """
    if any(
        np.isnan(float(v))
        for v in (annual_elec_kwh, annual_gas_kwh, annual_district_kwh)
    ):
        nan = float("nan")
        return {
            "basis": "trajectory",
            "trajectory_name": trajectory.name,
            "horizon_years": len(trajectory.years),
            "total_kgco2e": nan,
            "annual_mean_kgco2e": nan,
            "yearly": [],
            "source": trajectory.source,
            "provenance": "nan_propagated",
        }

    yearly: list[dict[str, float | int]] = []
    tot = 0.0
    for yr, fe, fg, fd in zip(
        trajectory.years,
        trajectory.elec_kgco2_kwh,
        trajectory.gas_kgco2_kwh,
        trajectory.district_kgco2_kwh,
    ):
        yr_co2 = (
            float(annual_elec_kwh) * fe
            + float(annual_gas_kwh) * fg
            + float(annual_district_kwh) * fd
        )
        tot += yr_co2
        yearly.append({"year": int(yr), "kgco2e": round(yr_co2, 4)})

    return {
        "basis": "trajectory",
        "trajectory_name": trajectory.name,
        "horizon_years": len(trajectory.years),
        "total_kgco2e": round(tot, 4),
        "annual_mean_kgco2e": round(tot / float(len(trajectory.years)), 4),
        "yearly": yearly,
        "source": trajectory.source,
        "provenance": "trajectory_factors",
    }


def compute_hourly_carbon(
    hourly_elec_kwh: np.ndarray,
    hourly_elec_intensity_kgco2_kwh: np.ndarray,
    hourly_gas_kwh: np.ndarray | None = None,
    gas_factor: float = 0.181,
    months: np.ndarray | None = None,
    hours: np.ndarray | None = None,
    winter_months: tuple[int, ...] = (11, 12, 1, 2),
    peak_hours: tuple[int, ...] = (16, 17, 18, 19),
) -> dict[str, Any]:
    """Compute hourly time-varying grid carbon, covariance ratio, and winter peaks.

    Args:
        hourly_elec_kwh: Hourly electricity demand in kWh (equals kW average).
        hourly_elec_intensity_kgco2_kwh: Hourly marginal or regional grid carbon
            intensity in kg CO2e/kWh.
        hourly_gas_kwh: Optional hourly gas demand in kWh.
        gas_factor: Constant gas emission factor in kg CO2e/kWh.
        months: Optional month numbers (1..12) aligned with hourly arrays.
        hours: Optional hour-of-day numbers (1..24 or 0..23) aligned with arrays.
        winter_months: Winter months used for winter evening peak extraction.
        peak_hours: Evening peak window hours (default 16:00 to 19:00).

    Returns:
        Dictionary with hourly_elec_co2e, flat_avg_elec_co2e, total_co2e,
        peak_covariance_ratio, peak_elec_kw, and winter_evening_peak_kw.
    """
    elec = np.asarray(hourly_elec_kwh, dtype=np.float64).reshape(-1)
    intensity = np.asarray(hourly_elec_intensity_kgco2_kwh, dtype=np.float64).reshape(
        -1
    )
    if elec.shape != intensity.shape or elec.size == 0:
        raise ValueError(
            "hourly_elec_kwh and hourly_elec_intensity_kgco2_kwh must match "
            "non-empty shape"
        )

    gas = (
        np.asarray(hourly_gas_kwh, dtype=np.float64).reshape(-1)
        if hourly_gas_kwh is not None
        else np.zeros_like(elec)
    )
    if gas.shape != elec.shape:
        raise ValueError("hourly_gas_kwh must match hourly_elec_kwh shape")

    if not (np.all(np.isfinite(elec)) and np.all(np.isfinite(intensity))):
        nan = float("nan")
        return {
            "basis": "hourly",
            "hourly_elec_co2e_kg": nan,
            "flat_avg_elec_co2e_kg": nan,
            "gas_co2e_kg": nan,
            "total_co2e_kg": nan,
            "peak_covariance_ratio": nan,
            "peak_elec_kw": nan,
            "winter_evening_peak_kw": nan,
            "provenance": "nan_propagated",
        }

    elec_co2_hourly = float(np.sum(elec * intensity))
    elec_co2_flat = float(np.sum(elec)) * float(np.mean(intensity))
    gas_co2 = float(np.sum(gas)) * float(gas_factor)
    cov_ratio = (
        elec_co2_hourly / elec_co2_flat if abs(elec_co2_flat) > 1e-12 else 1.0
    )

    peak_elec = float(np.max(elec))
    winter_evening_peak = float("nan")
    if months is not None and hours is not None:
        m_arr = np.asarray(months, dtype=np.int32).reshape(-1)
        h_arr = np.asarray(hours, dtype=np.int32).reshape(-1)
        if m_arr.shape != elec.shape or h_arr.shape != elec.shape:
            raise ValueError("months and hours must match hourly_elec_kwh shape")
        we_mask = np.isin(m_arr, winter_months) & np.isin(h_arr, peak_hours)
        if np.any(we_mask):
            winter_evening_peak = float(np.max(elec[we_mask]))

    return {
        "basis": "hourly",
        "hourly_elec_co2e_kg": round(elec_co2_hourly, 4),
        "flat_avg_elec_co2e_kg": round(elec_co2_flat, 4),
        "gas_co2e_kg": round(gas_co2, 4),
        "total_co2e_kg": round(elec_co2_hourly + gas_co2, 4),
        "peak_covariance_ratio": round(cov_ratio, 6),
        "peak_elec_kw": round(peak_elec, 4),
        "winter_evening_peak_kw": (
            round(winter_evening_peak, 4)
            if np.isfinite(winter_evening_peak)
            else winter_evening_peak
        ),
        "provenance": "hourly_grid_intensity",
    }


def evaluate_three_basis_carbon(
    hourly_elec_kwh: np.ndarray,
    hourly_elec_intensity_kgco2_kwh: np.ndarray,
    *,
    annual_gas_kwh: float,
    snapshot_elec_factor: float,
    trajectory: CarbonTrajectory,
    annual_district_kwh: float = 0.0,
    gas_factor: float = 0.181,
    district_factor: float = 0.226,
    months: np.ndarray | None = None,
    hours: np.ndarray | None = None,
) -> dict[str, Any]:
    """Evaluate snapshot, multi-year trajectory, and hourly carbon bases together.

    Args:
        hourly_elec_kwh: Hourly electricity load in kWh.
        hourly_elec_intensity_kgco2_kwh: Hourly grid carbon intensity in kg CO2e/kWh.
        annual_gas_kwh: Annual natural gas consumption in kWh.
        snapshot_elec_factor: Static annual grid factor in kg CO2e/kWh.
        trajectory: CarbonTrajectory for lifecycle cumulative emissions.
        annual_district_kwh: Annual district heating consumption in kWh.
        gas_factor: Gas emission factor in kg CO2e/kWh.
        district_factor: District emission factor in kg CO2e/kWh.
        months: Optional month numbers aligned with hourly series.
        hours: Optional hour numbers aligned with hourly series.

    Returns:
        Structured dictionary holding all three carbon bases and winter peak KPIs.
    """
    elec_arr = np.asarray(hourly_elec_kwh, dtype=np.float64).reshape(-1)
    annual_elec_kwh = (
        float(np.sum(elec_arr)) if np.all(np.isfinite(elec_arr)) else float("nan")
    )
    hourly_gas = (
        np.full_like(elec_arr, float(annual_gas_kwh) / float(len(elec_arr)))
        if np.isfinite(annual_gas_kwh)
        else np.full_like(elec_arr, float("nan"))
    )

    snap = compute_snapshot_carbon(
        annual_elec_kwh,
        annual_gas_kwh,
        annual_district_kwh,
        elec_factor=snapshot_elec_factor,
        gas_factor=gas_factor,
        district_factor=district_factor,
        source="snapshot",
    )
    traj = compute_trajectory_carbon(
        annual_elec_kwh,
        annual_gas_kwh,
        trajectory,
        annual_district_kwh=annual_district_kwh,
    )
    hrly = compute_hourly_carbon(
        elec_arr,
        hourly_elec_intensity_kgco2_kwh,
        hourly_gas_kwh=hourly_gas,
        gas_factor=gas_factor,
        months=months,
        hours=hours,
    )
    return {
        "snapshot": snap,
        "trajectory": traj,
        "hourly": hrly,
    }
