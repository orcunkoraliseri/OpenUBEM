"""Read EnergyPlus SQL outputs and evaluate building-level comfort and mould risk."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from openubem.comfort.metrics import (
    VTT_SCREENING_DISCLAIMER,
    compute_corner_surface_state,
    evaluate_tm52,
    evaluate_winter_discomfort,
    fanger_pmv_ppd,
    vtt_grade,
    vtt_mould_index_batch,
)

_CORE_VARS = (
    "Zone Mean Air Temperature",
    "Zone Operative Temperature",
    "Zone People Occupant Count",
    "Site Outdoor Air Drybulb Temperature",
    "Zone Air Relative Humidity",
    "Surface Inside Face Temperature",
)

_TIME_SERIES_QUERY = """
SELECT t.Month AS month, t.Day AS day, t.Hour AS hour,
       d.Name AS name, UPPER(d.KeyValue) AS key_value,
       AVG(r.Value) AS value
FROM   ReportData r
JOIN   ReportDataDictionary d
       ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
JOIN   Time t                 ON r.TimeIndex = t.TimeIndex
WHERE  d.ReportingFrequency = ?
  AND  d.Name IN ({names})
  AND  (t.WarmupFlag IS NULL OR t.WarmupFlag = 0)
GROUP BY t.Month, t.Day, t.Hour, d.Name, UPPER(d.KeyValue)
ORDER BY t.Month, t.Day, t.Hour
"""


def _connect_readonly(sql_path: Path) -> sqlite3.Connection:
    """Open an EnergyPlus SQLite database in read-only URI mode."""
    return sqlite3.connect(f"file:{sql_path}?mode=ro", uri=True)


def _query_frequency(conn: sqlite3.Connection, freq: str) -> pd.DataFrame:
    """Query comfort variables at a specific EnergyPlus reporting frequency."""
    placeholders = ",".join("?" * len(_CORE_VARS))
    sql = _TIME_SERIES_QUERY.format(names=placeholders)
    params: list[Any] = [freq, *_CORE_VARS]
    return pd.read_sql_query(sql, conn, params=params)


def read_zone_comfort_series(sql_path: Path) -> dict[str, Any]:
    """Extract zone-hourly comfort and hygrothermal arrays from EnergyPlus SQL.

    Args:
        sql_path: Path to an EnergyPlus eplusout.sql database.

    Returns:
        Dictionary with months, days, hours, zone_names, floor_areas_m2,
        multipliers, t_air_c, t_op_c, occ_count, t_out_c, rh_pct (or None),
        and t_surf_in_c (or None).

    Raises:
        FileNotFoundError: If sql_path does not exist.
        ValueError: If no Hourly or Zone Timestep comfort rows are present.
    """
    path = Path(sql_path)
    if not path.is_file():
        raise FileNotFoundError(f"SQLite file not found: {path}")

    conn = _connect_readonly(path)
    try:
        zones_df = pd.read_sql_query(
            "SELECT ZoneName, FloorArea, Multiplier FROM Zones ORDER BY ZoneIndex",
            conn,
        )
        raw = _query_frequency(conn, "Hourly")
        freq_used = "Hourly"
        if raw.empty:
            raw = _query_frequency(conn, "Zone Timestep")
            freq_used = "Zone Timestep"
    finally:
        conn.close()

    if raw.empty:
        raise ValueError(
            f"No Hourly or Zone Timestep comfort output rows found in {path}"
        )

    if zones_df.empty:
        zone_names = sorted(
            raw.loc[raw["name"] == "Zone Mean Air Temperature", "key_value"]
            .dropna()
            .unique()
            .tolist()
        )
        floor_areas = np.ones(len(zone_names), dtype=np.float64)
        multipliers = np.ones(len(zone_names), dtype=np.float64)
    else:
        zone_names = [str(z).upper() for z in zones_df["ZoneName"].tolist()]
        floor_areas = zones_df["FloorArea"].to_numpy(dtype=np.float64)
        multipliers = zones_df["Multiplier"].fillna(1.0).to_numpy(dtype=np.float64)

    if not zone_names:
        raise ValueError(f"No zones resolved in {path}")

    stamps = (
        raw[["month", "day", "hour"]]
        .drop_duplicates()
        .sort_values(["month", "day", "hour"])
        .reset_index(drop=True)
    )
    n_h = len(stamps)
    n_z = len(zone_names)
    stamp_index = pd.MultiIndex.from_frame(stamps)

    def _pivot_zone_var(var_name: str, default: float = np.nan) -> np.ndarray | None:
        sub = raw[raw["name"] == var_name]
        if sub.empty:
            return None
        piv = sub.pivot(
            index=["month", "day", "hour"],
            columns="key_value",
            values="value",
        )
        piv = piv.reindex(stamp_index)
        arr = np.full((n_h, n_z), default, dtype=np.float64)
        for zi, zname in enumerate(zone_names):
            if zname in piv.columns:
                arr[:, zi] = piv[zname].to_numpy(dtype=np.float64)
        return arr

    t_air = _pivot_zone_var("Zone Mean Air Temperature")
    if t_air is None:
        raise ValueError(f"Missing Zone Mean Air Temperature rows in {path}")
    t_op = _pivot_zone_var("Zone Operative Temperature")
    if t_op is None:
        t_op = t_air.copy()
    occ = _pivot_zone_var("Zone People Occupant Count", default=0.0)
    if occ is None:
        occ = np.zeros((n_h, n_z), dtype=np.float64)
    rh_pct = _pivot_zone_var("Zone Air Relative Humidity")

    t_surf_sub = raw[raw["name"] == "Surface Inside Face Temperature"]
    t_surf_in: np.ndarray | None = None
    if not t_surf_sub.empty:
        surf_mean = (
            t_surf_sub.groupby(["month", "day", "hour"])["value"]
            .mean()
            .reindex(stamp_index)
            .to_numpy(dtype=np.float64)
        )
        t_surf_in = np.repeat(surf_mean[:, None], n_z, axis=1)

    tout_sub = raw[raw["name"] == "Site Outdoor Air Drybulb Temperature"]
    if tout_sub.empty:
        t_out = np.full(n_h, 15.0, dtype=np.float64)
    else:
        t_out = (
            tout_sub.groupby(["month", "day", "hour"])["value"]
            .mean()
            .reindex(stamp_index)
            .to_numpy(dtype=np.float64)
        )

    return {
        "frequency": freq_used,
        "months": stamps["month"].to_numpy(dtype=np.int32),
        "days": stamps["day"].to_numpy(dtype=np.int32),
        "hours": stamps["hour"].to_numpy(dtype=np.int32),
        "zone_names": zone_names,
        "floor_areas_m2": floor_areas,
        "multipliers": multipliers,
        "t_air_c": t_air,
        "t_op_c": t_op,
        "occ_count": occ,
        "t_out_c": t_out,
        "rh_pct": rh_pct,
        "t_surf_in_c": t_surf_in,
    }


def evaluate_building_comfort(
    sql_path: Path,
    *,
    category: int = 2,
    sensitivity: str = "medium_resistant",
    met_w_m2: float = 69.8,
    clo_summer: float = 0.5,
    clo_winter: float = 0.95,
    device: str = "cpu",
) -> dict[str, Any]:
    """Evaluate building comfort, TM52 overheating, winter cold, and VTT mould risk.

    Args:
        sql_path: Path to an EnergyPlus eplusout.sql file.
        category: EN 16798-1 adaptive category (1, 2, or 3).
        sensitivity: VTT material sensitivity ('sensitive' or 'medium_resistant').
        met_w_m2: Occupant metabolic rate in W/m2 for Fanger PMV/PPD.
        clo_summer: Clothing insulation for May-Sep in clo.
        clo_winter: Clothing insulation for Oct-Apr in clo.
        device: Compute backend ('cpu', 'cuda', 'mps', or 'auto').

    Returns:
        Dictionary of building-level comfort, overheating, winter discomfort, PMV/PPD,
        and VTT mould screening indicators with explicit provenance fields.
    """
    series = read_zone_comfort_series(sql_path)
    months = series["months"]
    days = series["days"]
    hours = series["hours"]
    t_air = series["t_air_c"]
    t_op = series["t_op_c"]
    occ = series["occ_count"]
    t_out = series["t_out_c"]
    areas = series["floor_areas_m2"] * series["multipliers"]
    n_h, n_z = t_air.shape

    if float(np.nansum(occ)) > 1e-9:
        occ_mask_2d = occ > 0.0
        occ_provenance = "observed_zone_people"
    else:
        occ_hr = (hours >= 8) & (hours <= 18)
        occ_mask_2d = np.repeat(occ_hr[:, None], n_z, axis=1)
        occ_provenance = "fallback_08_18_schedule"

    tm52_zones = [
        evaluate_tm52(
            t_op[:, zi],
            t_out,
            months,
            days,
            occ_mask_2d[:, zi],
            category=category,
        )
        for zi in range(n_z)
    ]
    winter_zones = [
        evaluate_winter_discomfort(t_op[:, zi], occ_mask_2d[:, zi], months=months)
        for zi in range(n_z)
    ]

    area_sum = float(np.sum(areas)) if float(np.sum(areas)) > 0.0 else float(n_z)
    tm52_fail_pct = (
        100.0
        * float(sum(a for z, a in zip(tm52_zones, areas) if z["failed"]))
        / area_sum
    )
    tm52_deg_hrs = float(sum(z["tm52_deg_hrs"] for z in tm52_zones))
    winter_u18_hrs = float(np.mean([z["hours_below_cat3"] for z in winter_zones]))
    winter_u19_hrs = float(
        np.mean([z["hours_below_office_cat3"] for z in winter_zones])
    )
    winter_u20_hrs = float(np.mean([z["hours_below_cat2"] for z in winter_zones]))

    rh_arr = series["rh_pct"]
    if rh_arr is None:
        rh_for_pmv = np.full_like(t_air, 50.0)
        rh_provenance = "rh_assumed_50pct"
        vtt_max = float("nan")
        vtt_provenance = "rh_absent"
        vtt_status = vtt_grade(vtt_max)
    else:
        rh_for_pmv = rh_arr
        rh_provenance = "observed_zone_rh"
        t_surf = (
            series["t_surf_in_c"]
            if series["t_surf_in_c"] is not None
            else t_air
        )
        t_corner, rh_corner = compute_corner_surface_state(
            t_air_c=t_air,
            rh_pct=rh_arr,
            t_surf_in_c=t_surf,
            t_out_c=t_out,
            has_ext_wall=np.ones(n_z, dtype=bool),
        )
        vtt_vals = vtt_mould_index_batch(
            t_corner, rh_corner, sensitivity=sensitivity, device=device
        )
        vtt_max = float(np.nanmax(vtt_vals))
        vtt_status = vtt_grade(vtt_max)
        vtt_provenance = (
            "observed_surface_temp"
            if series["t_surf_in_c"] is not None
            else "f_rsi_corner_from_air_temp"
        )

    is_summer = np.isin(months, (5, 6, 7, 8, 9))[:, None]
    clo_arr = np.where(is_summer, float(clo_summer), float(clo_winter))
    t_mrt = 2.0 * t_op - t_air
    pmv, ppd = fanger_pmv_ppd(
        ta_c=t_air,
        tr_c=t_mrt,
        rh_pct=rh_for_pmv,
        met_w_m2=float(met_w_m2),
        clo=clo_arr,
        device=device,
    )
    occ_pmv = pmv[occ_mask_2d]
    occ_ppd = ppd[occ_mask_2d]
    mean_occ_pmv = float(np.nanmean(occ_pmv)) if occ_pmv.size else float("nan")
    mean_occ_ppd = float(np.nanmean(occ_ppd)) if occ_ppd.size else float("nan")

    return {
        "n_hours": n_h,
        "n_zones": n_z,
        "frequency": series["frequency"],
        "tm52_fail_area_pct": round(tm52_fail_pct, 4),
        "tm52_deg_hrs_sum": round(tm52_deg_hrs, 4),
        "winter_unmet_hrs_cat3_mean": round(winter_u18_hrs, 4),
        "winter_unmet_hrs_office_cat3_mean": round(winter_u19_hrs, 4),
        "winter_unmet_hrs_cat2_mean": round(winter_u20_hrs, 4),
        "occ_mean_pmv": (
            round(mean_occ_pmv, 4) if np.isfinite(mean_occ_pmv) else mean_occ_pmv
        ),
        "occ_mean_ppd_pct": (
            round(mean_occ_ppd, 4) if np.isfinite(mean_occ_ppd) else mean_occ_ppd
        ),
        "vtt_mould_index_max": vtt_max,
        "vtt_mould_grade": vtt_status,
        "vtt_disclaimer": VTT_SCREENING_DISCLAIMER,
        "occ_provenance": occ_provenance,
        "rh_provenance": rh_provenance,
        "vtt_provenance": vtt_provenance,
    }
