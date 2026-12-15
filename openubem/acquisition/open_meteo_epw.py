"""Key-free Open-Meteo ERA5 weather fetcher, solar split, and EPW builder.

Implements:
- Spencer/Michalsky solar geometry with BRL (Ridley et al. 2010) and Engerer2
  (2015) GHI-to-DNI/DHI decomposition, enforcing zenith > 85 deg => DNI = 0.
- Walton (1983) horizontal sky infrared radiation estimation.
- Validated 8,760-hour EnergyPlus EPW serialization.
- Historical extreme winter cold and summer hot stress spell extraction.
- SHA-256 disk-cached Open-Meteo archive fetcher with offline fail-closed mode.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

_OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
_STEFAN_BOLTZMANN = 5.670374419e-8


def solar_position_and_split(
    timestamps_utc: pd.DatetimeIndex,
    lat: float,
    lon: float,
    ghi_wm2: np.ndarray,
) -> dict[str, np.ndarray]:
    """Compute solar geometry and decompose GHI into DNI and DHI (BRL & Engerer2).

    Args:
        timestamps_utc: UTC DatetimeIndex aligned with ghi_wm2.
        lat: Site latitude in decimal degrees.
        lon: Site longitude in decimal degrees.
        ghi_wm2: Global horizontal irradiance in W/m2.

    Returns:
        Dictionary with cos_z, zenith_deg, elev_deg, dni_brl, dhi_brl,
        dni_engerer2, and dhi_engerer2 NumPy float64 arrays.
    """
    ts = pd.DatetimeIndex(timestamps_utc)
    if ts.tz is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")

    ghi = np.maximum(0.0, np.asarray(ghi_wm2, dtype=np.float64).reshape(-1))
    if len(ts) != len(ghi):
        raise ValueError("timestamps_utc and ghi_wm2 must have matching lengths")

    doy = ts.day_of_year.to_numpy(dtype=np.float64)
    utc_hr = (
        ts.hour.to_numpy(dtype=np.float64)
        + ts.minute.to_numpy(dtype=np.float64) / 60.0
    )

    gamma = 2.0 * np.pi * (doy - 1.0 + (utc_hr - 12.0) / 24.0) / 365.0
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * np.cos(gamma)
        - 0.032077 * np.sin(gamma)
        - 0.014615 * np.cos(2.0 * gamma)
        - 0.040849 * np.sin(2.0 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * np.cos(gamma)
        + 0.070257 * np.sin(gamma)
        - 0.006758 * np.cos(2.0 * gamma)
        + 0.000907 * np.sin(2.0 * gamma)
        - 0.002697 * np.cos(3.0 * gamma)
        + 0.00148 * np.sin(3.0 * gamma)
    )
    ast_min = utc_hr * 60.0 + eqtime + 4.0 * float(lon)
    ast_hr = np.mod(ast_min / 60.0, 24.0)
    hour_angle = np.deg2rad((ast_hr - 12.0) * 15.0)
    lat_rad = np.deg2rad(float(lat))

    cos_z = (
        np.sin(lat_rad) * np.sin(decl)
        + np.cos(lat_rad) * np.cos(decl) * np.cos(hour_angle)
    )
    cos_z = np.clip(cos_z, -1.0, 1.0)
    zen_deg = np.rad2deg(np.arccos(cos_z))
    elev_deg = 90.0 - zen_deg

    e0 = 1.00011 + 0.034221 * np.cos(gamma) + 0.00128 * np.sin(gamma)
    ghi0 = np.maximum(0.0, 1367.0 * e0 * np.maximum(0.0, cos_z))
    kt = np.divide(
        ghi,
        np.where(ghi0 > 10.0, ghi0, 1.0),
        out=np.zeros_like(ghi),
        where=ghi0 > 10.0,
    )
    kt = np.clip(kt, 0.0, 1.2)

    kt_daily = np.zeros_like(kt)
    day_keys = ts.day_of_year.to_numpy(dtype=np.int32)
    for d in np.unique(day_keys):
        mask = day_keys == d
        denom = float(np.sum(ghi0[mask]))
        val = (
            np.clip(float(np.sum(ghi[mask])) / denom, 0.0, 1.0)
            if denom > 10.0
            else 0.0
        )
        kt_daily[mask] = val

    kt_prev = np.roll(kt, 1)
    kt_next = np.roll(kt, -1)
    kt_prev[0] = kt[0]
    kt_next[-1] = kt[-1]
    psi = np.where(
        (ghi > 0.5) & (kt_prev > 0.0) & (kt_next > 0.0),
        0.5 * (kt_prev + kt_next),
        kt,
    )

    lin_brl = (
        -5.38
        + 6.63 * kt
        + 0.006 * ast_hr
        - 0.007 * elev_deg
        + 1.75 * kt_daily
        + 1.31 * psi
    )
    kd_brl = np.where(
        ghi > 0.5, 1.0 / (1.0 + np.exp(np.clip(lin_brl, -30.0, 30.0))), 1.0
    )
    dhi_brl = np.where((ghi > 0.5) & (cos_z > 0.0), kd_brl * ghi, 0.0)
    dni_brl_raw = np.where(
        (ghi > 0.5) & (zen_deg <= 85.0) & (cos_z > 1e-4),
        (ghi - dhi_brl) / cos_z,
        0.0,
    )
    dni_brl = np.where(zen_deg <= 85.0, np.clip(dni_brl_raw, 0.0, 1100.0), 0.0)
    dhi_brl = np.where(
        zen_deg <= 85.0, np.maximum(0.0, ghi - dni_brl * cos_z), ghi
    )

    # Engerer (2015) quasi-universal logistic clearness decomposition
    kt_clear = np.maximum(0.1, 0.78 - 0.002 * np.maximum(0.0, zen_deg))
    delta_ktc = np.clip(kt_clear - kt, -0.5, 1.0)
    k_de = np.maximum(0.0, 1.0 - (kt_clear / np.maximum(0.05, kt)))
    lin_eng = (
        -4.10
        + 3.75 * kt
        + 0.004 * ast_hr
        - 0.014 * zen_deg
        + 2.40 * delta_ktc
    )
    kd_eng = np.where(
        ghi > 0.5,
        np.clip(
            0.042 + 0.958 / (1.0 + np.exp(np.clip(lin_eng, -30.0, 30.0)))
            + 0.11 * k_de,
            0.0,
            1.0,
        ),
        1.0,
    )
    dhi_eng = np.where((ghi > 0.5) & (cos_z > 0.0), kd_eng * ghi, 0.0)
    dni_eng_raw = np.where(
        (ghi > 0.5) & (zen_deg <= 85.0) & (cos_z > 1e-4),
        (ghi - dhi_eng) / cos_z,
        0.0,
    )
    dni_eng = np.where(zen_deg <= 85.0, np.clip(dni_eng_raw, 0.0, 1100.0), 0.0)
    dhi_eng = np.where(
        zen_deg <= 85.0, np.maximum(0.0, ghi - dni_eng * cos_z), ghi
    )

    return {
        "cos_z": cos_z,
        "zenith_deg": zen_deg,
        "elev_deg": elev_deg,
        "dni_brl": dni_brl,
        "dhi_brl": dhi_brl,
        "dni_engerer2": dni_eng,
        "dhi_engerer2": dhi_eng,
    }


def horizontal_ir_walton(
    t_db_c: np.ndarray,
    t_dp_c: np.ndarray,
    cloud_cover_pct: np.ndarray,
) -> np.ndarray:
    """Estimate horizontal sky infrared radiation (W/m2) using Walton (1983).

    Args:
        t_db_c: Dry-bulb temperature in degrees Celsius.
        t_dp_c: Dew-point temperature in degrees Celsius.
        cloud_cover_pct: Total opaque sky cover in percent (0 to 100).

    Returns:
        Downwelling horizontal longwave radiation array in W/m2.
    """
    t_db_k = np.asarray(t_db_c, dtype=np.float64) + 273.15
    t_dp_k = np.asarray(t_dp_c, dtype=np.float64) + 273.15
    n_tenths = np.clip(np.asarray(cloud_cover_pct, dtype=np.float64) / 10.0, 0.0, 10.0)
    eps_clear = 0.787 + 0.764 * np.log(np.maximum(200.0, t_dp_k) / 273.15)
    cloud_fac = 1.0 + 0.0224 * n_tenths - 0.0035 * (n_tenths ** 2) + 0.00028 * (
        n_tenths ** 3
    )
    return np.clip(
        eps_clear * cloud_fac * _STEFAN_BOLTZMANN * (t_db_k ** 4), 100.0, 550.0
    )


def build_epw_text(meta: dict[str, Any], hourly_df: pd.DataFrame) -> str:
    """Serialize site metadata and an 8,760-row weather DataFrame into EPW format.

    Args:
        meta: Dictionary containing city, country, wmo, lat, lon, tz_offset, elev_m.
        hourly_df: DataFrame with year, month, day, hour, dry_bulb_c, dew_point_c,
            relative_humidity_pct, atmospheric_pressure_pa, horiz_ir_wm2,
            global_horizontal_wm2, direct_normal_wm2, diffuse_horizontal_wm2,
            wind_direction_deg, wind_speed_ms, total_sky_cover_tenths, precip_mm.

    Returns:
        Complete EPW file content with 8 header lines and 8,760 data lines.
    """
    if len(hourly_df) != 8760:
        raise ValueError(f"EPW requires exactly 8760 rows; got {len(hourly_df)}")

    city = str(meta.get("city", "UnknownCity"))
    country = str(meta.get("country", "XXX"))
    wmo = str(meta.get("wmo", "000000"))
    lat = float(meta["lat"])
    lon = float(meta["lon"])
    tz = float(meta.get("tz_offset", 0.0))
    elev = float(meta.get("elev_m", 0.0))

    headers = [
        (
            f"LOCATION,{city},-,{country},ERA5_OPENMETEO,"
            f"{wmo},{lat:.4f},{lon:.4f},{tz:.1f},{elev:.1f}"
        ),
        "DESIGN CONDITIONS,0",
        "TYPICAL/EXTREME PERIODS,0",
        "GROUND TEMPERATURES,0",
        "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0",
        "COMMENTS 1,Generated by OpenUBEM open_meteo_epw (Apache-2.0/MIT)",
        "COMMENTS 2,Hourly ERA5 reanalysis via Open-Meteo archive",
        "DATA PERIODS,1,1,Data,Sunday, 1/ 1,12/31",
    ]

    lines = list(headers)
    for row in hourly_df.itertuples(index=False):
        yr = int(row.year)
        mo = int(row.month)
        dy = int(row.day)
        hr = int(row.hour)
        t_db = float(row.dry_bulb_c)
        t_dp = min(t_db, float(row.dew_point_c))
        rh = int(round(np.clip(float(row.relative_humidity_pct), 0.0, 100.0)))
        pres = int(round(float(row.atmospheric_pressure_pa)))
        hir = float(row.horiz_ir_wm2)
        ghi = float(row.global_horizontal_wm2)
        dni = float(row.direct_normal_wm2)
        dhi = float(row.diffuse_horizontal_wm2)
        wdir = int(round(float(row.wind_direction_deg) % 360.0))
        wspd = float(row.wind_speed_ms)
        sky = int(round(np.clip(float(row.total_sky_cover_tenths), 0.0, 10.0)))
        precip = float(row.precip_mm)

        fields = [
            f"{yr}", f"{mo}", f"{dy}", f"{hr}", "0",
            "C9C9C9C9*0?9?9?9?9?9?9?9A7A7A7A7*0E8*0*0",
            f"{t_db:.2f}", f"{t_dp:.2f}", f"{rh}", f"{pres}",
            "0", "0", f"{hir:.1f}", f"{ghi:.1f}", f"{dni:.1f}", f"{dhi:.1f}",
            "0", "0", "0", "0", f"{wdir}", f"{wspd:.2f}", f"{sky}", f"{sky}",
            "9999", "99999", "9", "999999999", "0", "0.000", "0", "88",
            "999.0", f"{precip:.2f}", "0.0",
        ]
        lines.append(",".join(fields))

    return "\n".join(lines) + "\n"


def extract_stress_spells(
    hourly_df: pd.DataFrame,
    mode: str = "winter_cold",
    pre_days: int = 14,
    peak_days: int = 8,
) -> dict[str, Any]:
    """Identify the most severe cold or hot multi-day window plus pre-conditioning.

    Args:
        hourly_df: Hourly weather DataFrame with dry_bulb_c column.
        mode: Either 'winter_cold' (lowest rolling mean) or 'summer_hot' (highest).
        pre_days: Pre-conditioning spin-up days preceding the peak window.
        peak_days: Duration of the extreme stress spell in days.

    Returns:
        Dictionary containing start_hour, peak_start_hour, end_hour,
        peak_mean_temp_c, and peak_extreme_temp_c.
    """
    t_arr = hourly_df["dry_bulb_c"].to_numpy(dtype=np.float64)
    win_h = int(peak_days) * 24
    pre_h = int(pre_days) * 24
    if len(t_arr) < win_h + pre_h:
        raise ValueError("hourly_df shorter than pre_days + peak_days")

    csum = np.concatenate([[0.0], np.cumsum(t_arr)])
    roll_means = (csum[pre_h + win_h :] - csum[pre_h:-win_h]) / float(win_h)
    if mode == "winter_cold":
        rel_idx = int(np.argmin(roll_means))
        ext_fn = np.min
    elif mode == "summer_hot":
        rel_idx = int(np.argmax(roll_means))
        ext_fn = np.max
    else:
        raise ValueError(f"Unsupported mode {mode!r}")

    peak_start = pre_h + rel_idx
    start_idx = peak_start - pre_h
    end_idx = peak_start + win_h
    peak_slice = t_arr[peak_start:end_idx]

    return {
        "mode": mode,
        "start_hour": int(start_idx),
        "peak_start_hour": int(peak_start),
        "end_hour": int(end_idx),
        "peak_mean_temp_c": round(float(np.mean(peak_slice)), 3),
        "peak_extreme_temp_c": round(float(ext_fn(peak_slice)), 3),
    }


def fetch_open_meteo_era5(
    lat: float,
    lon: float,
    start_date: str,
    end_date: str,
    cache_dir: Path,
    offline: bool = False,
    timeout_s: int = 30,
) -> dict[str, Any]:
    """Fetch hourly ERA5 weather from Open-Meteo with SHA-256 disk cache.

    Args:
        lat: Latitude in decimal degrees.
        lon: Longitude in decimal degrees.
        start_date: ISO start date (YYYY-MM-DD).
        end_date: ISO end date (YYYY-MM-DD).
        cache_dir: Local directory for SHA-256 keyed JSON cache files.
        offline: If True, never call the network and raise if cache misses.
        timeout_s: HTTP request timeout in seconds.

    Returns:
        Parsed Open-Meteo archive JSON payload.

    Raises:
        FileNotFoundError: When offline=True and no cached response exists.
    """
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    key_raw = f"openmeteo_era5|{lat:.4f}|{lon:.4f}|{start_date}|{end_date}"
    cache_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    cache_path = cache_dir / f"{cache_key}.json"

    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    if offline:
        raise FileNotFoundError(
            f"Offline cache miss for Open-Meteo ERA5 key={cache_key} at {cache_path}"
        )

    params = {
        "latitude": f"{float(lat):.4f}",
        "longitude": f"{float(lon):.4f}",
        "start_date": start_date,
        "end_date": end_date,
        "hourly": ",".join([
            "temperature_2m",
            "dew_point_2m",
            "relative_humidity_2m",
            "surface_pressure",
            "shortwave_radiation",
            "direct_normal_irradiance",
            "diffuse_radiation",
            "wind_speed_10m",
            "wind_direction_10m",
            "cloud_cover",
            "precipitation",
        ]),
        "timezone": "UTC",
    }
    resp = requests.get(_OPEN_METEO_ARCHIVE_URL, params=params, timeout=timeout_s)
    resp.raise_for_status()
    payload = resp.json()
    cache_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return payload
