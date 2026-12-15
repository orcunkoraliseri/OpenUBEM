"""Offline unit tests for open_meteo_epw and microclimate.bem_handoff."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from openubem.acquisition.open_meteo_epw import (
    build_epw_text,
    extract_stress_spells,
    fetch_open_meteo_era5,
    horizontal_ir_walton,
    solar_position_and_split,
)
from openubem.microclimate.bem_handoff import (
    build_env_to_bem_handoff,
    compute_iso15927_wdr,
    morph_epw_air_temp,
)


def _synthetic_8760_df() -> pd.DataFrame:
    ts = pd.date_range("2024-01-01 00:00", periods=8760, freq="1h", tz="UTC")
    hrs = np.arange(8760, dtype=np.float64)
    ghi = np.maximum(0.0, 600.0 * np.sin(np.pi * (hrs % 24) / 24.0))
    split = solar_position_and_split(ts, lat=51.38, lon=-2.36, ghi_wm2=ghi)
    t_db = 10.0 - 8.0 * np.cos(2.0 * np.pi * hrs / 8760.0)
    t_dp = t_db - 2.5
    cloud = np.full(8760, 50.0)
    return pd.DataFrame({
        "year": ts.year,
        "month": ts.month,
        "day": ts.day,
        "hour": ts.hour + 1,
        "dry_bulb_c": t_db,
        "dew_point_c": t_dp,
        "relative_humidity_pct": np.full(8760, 75.0),
        "atmospheric_pressure_pa": np.full(8760, 101325.0),
        "horiz_ir_wm2": horizontal_ir_walton(t_db, t_dp, cloud),
        "global_horizontal_wm2": ghi,
        "direct_normal_wm2": split["dni_brl"],
        "diffuse_horizontal_wm2": split["dhi_brl"],
        "wind_direction_deg": np.full(8760, 225.0),
        "wind_speed_ms": np.full(8760, 4.0),
        "total_sky_cover_tenths": np.full(8760, 5.0),
        "precip_mm": np.where((np.arange(8760) % 12) == 0, 1.5, 0.0),
    })


def test_solar_split_epw_and_stress_spells(tmp_path: Path) -> None:
    """Verify zenith>85 DNI=0 guard, EPW build, stress spells, and offline cache."""
    ts = pd.date_range("2024-06-21 00:00", periods=24, freq="1h", tz="UTC")
    ghi = np.maximum(0.0, 750.0 * np.sin(np.pi * np.arange(24) / 24.0))
    split = solar_position_and_split(ts, lat=51.38, lon=-2.36, ghi_wm2=ghi)
    low_sun = split["zenith_deg"] > 85.0
    assert np.all(split["dni_brl"][low_sun] == 0.0)
    assert np.all(split["dni_engerer2"][low_sun] == 0.0)
    assert np.all(split["dhi_brl"] >= 0.0)

    df = _synthetic_8760_df()
    epw_txt = build_epw_text(
        {"city": "TestSite", "country": "GBR", "lat": 51.38, "lon": -2.36},
        df,
    )
    lines = epw_txt.splitlines()
    assert len(lines) == 8768
    assert lines[0].startswith("LOCATION,TestSite")

    cold = extract_stress_spells(df, mode="winter_cold", pre_days=14, peak_days=8)
    hot = extract_stress_spells(df, mode="summer_hot", pre_days=14, peak_days=8)
    assert cold["peak_mean_temp_c"] < hot["peak_mean_temp_c"]

    cache_dir = tmp_path / "om_cache"
    with pytest.raises(FileNotFoundError, match="Offline cache miss"):
        fetch_open_meteo_era5(
            51.38, -2.36, "2024-01-01", "2024-01-02", cache_dir, offline=True
        )

    key_raw = "openmeteo_era5|51.3800|-2.3600|2024-01-01|2024-01-02"
    cache_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    (cache_dir / f"{cache_key}.json").write_text(
        json.dumps({"hourly": {"temperature_2m": [5.0, 6.0]}}), encoding="utf-8"
    )
    cached = fetch_open_meteo_era5(
        51.38, -2.36, "2024-01-01", "2024-01-02", cache_dir, offline=True
    )
    assert cached["hourly"]["temperature_2m"] == [5.0, 6.0]


def test_epw_morphing_wdr_and_handoff() -> None:
    """Verify EPW air temp morphing preserves radiation SHA and WDR physics."""
    df = _synthetic_8760_df()
    epw_txt = build_epw_text({"lat": 51.38, "lon": -2.36}, df)
    deltas = np.full(8760, 1.5)
    morphed, rep = morph_epw_air_temp(epw_txt, deltas)
    assert rep["radiation_byte_identical"] is True
    assert rep["mean_delta_t_c"] == 1.5
    assert morphed != epw_txt

    rain = np.array([2.0, 5.0, 0.0, 3.0])
    wspd = np.array([6.0, 8.0, 4.0, 5.0])
    wdir_sw = np.full(4, 225.0)
    wdr_sw = compute_iso15927_wdr(rain, wspd, wdir_sw, wall_azimuth_deg=225.0)
    wdr_ne = compute_iso15927_wdr(rain, wspd, wdir_sw, wall_azimuth_deg=45.0)
    assert wdr_sw["wall_wdr_l_m2"] > 0.0
    assert wdr_ne["wall_wdr_l_m2"] == 0.0

    handoff = build_env_to_bem_handoff(
        "test_district",
        cluhi_delta_c=[0.5, 1.2, 1.8],
        wind_shelter_by_sector={"SW": 0.72, "NE": 0.85},
        wdr_by_facade={"SW": wdr_sw},
        canopy_transmissivity_seasonal={"leaf_on": 0.25, "leaf_off": 0.72},
        provenance="estimated",
    )
    assert handoff["schema_version"] == "1.0"
    assert handoff["provenance"] == "estimated"
