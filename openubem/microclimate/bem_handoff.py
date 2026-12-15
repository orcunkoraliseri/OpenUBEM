"""Microclimate-to-BEM deterministic coupling contract and EPW morphing.

Implements:
- Non-destructive EPW hourly dry-bulb morphing for canyon UHI while preserving
  GHI/DNI/DHI radiation columns byte-identical (verified via SHA-256).
- BS EN ISO 15927-3 airfield and directional wall Wind-Driven Rain (WDR) indices.
- Machine-readable, provenance-tagged Stage 6 -> Stage 3/4 handoff manifest.
"""
from __future__ import annotations

import hashlib
from typing import Any

import numpy as np


def _radiation_signature(data_rows: list[list[str]]) -> str:
    """Compute SHA-256 digest over EPW GHI/DNI/DHI string columns (13, 14, 15)."""
    payload = "\n".join(f"{r[13]},{r[14]},{r[15]}" for r in data_rows)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def morph_epw_air_temp(
    epw_text: str,
    delta_t_hourly_c: np.ndarray,
) -> tuple[str, dict[str, Any]]:
    """Apply hourly urban canopy air-temperature delta to an EPW without altering solar.

    Args:
        epw_text: Source EPW text with 8 header lines and hourly CSV data rows.
        delta_t_hourly_c: Hourly dry-bulb offset array matching EPW data rows.

    Returns:
        Tuple of (morphed_epw_text, verification_report) confirming exact SHA-256
        byte-identity of GHI, DNI, and DHI radiation columns.
    """
    lines = epw_text.splitlines()
    if len(lines) < 9:
        raise ValueError("EPW text must have 8 header lines plus data rows")

    headers = lines[:8]
    rows = [ln.split(",") for ln in lines[8:] if ln.strip()]
    deltas = np.asarray(delta_t_hourly_c, dtype=np.float64).reshape(-1)
    if len(rows) != len(deltas):
        raise ValueError(
            f"delta_t_hourly_c length {len(deltas)} != EPW row count {len(rows)}"
        )

    sha_before = _radiation_signature(rows)
    morphed_rows: list[list[str]] = []
    for row, dt in zip(rows, deltas):
        if len(row) < 16:
            raise ValueError("Malformed EPW row with fewer than 16 columns")
        new_row = list(row)
        t_db_new = float(new_row[6]) + float(dt)
        t_dp_old = float(new_row[7])
        t_dp_new = min(t_db_new, t_dp_old)
        new_row[6] = f"{t_db_new:.2f}"
        new_row[7] = f"{t_dp_new:.2f}"
        morphed_rows.append(new_row)

    sha_after = _radiation_signature(morphed_rows)
    if sha_before != sha_after:
        raise RuntimeError("EPW radiation columns changed unexpectedly during morphing")

    out_text = "\n".join(headers + [",".join(r) for r in morphed_rows]) + "\n"
    report = {
        "n_rows": len(morphed_rows),
        "mean_delta_t_c": round(float(np.mean(deltas)), 4),
        "max_delta_t_c": round(float(np.max(deltas)), 4),
        "radiation_sha256_before": sha_before,
        "radiation_sha256_after": sha_after,
        "radiation_byte_identical": True,
    }
    return out_text, report


def compute_iso15927_wdr(
    hourly_rain_mm: np.ndarray,
    wind_speed_ms: np.ndarray,
    wind_dir_deg: np.ndarray,
    wall_azimuth_deg: float,
    terrain_roughness_cr: float = 0.8,
    topography_ct: float = 1.0,
    obstruction_o: float = 0.8,
    wall_factor_w: float = 0.4,
) -> dict[str, float]:
    """Compute BS EN ISO 15927-3 airfield and directional wall Wind-Driven Rain.

    Args:
        hourly_rain_mm: Hourly rainfall depth in mm.
        wind_speed_ms: Hourly 10 m wind speed in m/s.
        wind_dir_deg: Hourly wind direction (degrees clockwise from North).
        wall_azimuth_deg: Outward normal azimuth of target facade (deg from North).
        terrain_roughness_cr: Terrain roughness factor C_R.
        topography_ct: Topography factor C_T.
        obstruction_o: Obstruction shelter factor O.
        wall_factor_w: Wall factor W.

    Returns:
        Dictionary containing airfield WDR index (l/m2), directional wall WDR
        index (l/m2), wet hours count, and windward rain hours count.
    """
    rain = np.maximum(0.0, np.asarray(hourly_rain_mm, dtype=np.float64).reshape(-1))
    wspd = np.maximum(0.0, np.asarray(wind_speed_ms, dtype=np.float64).reshape(-1))
    wdir = np.asarray(wind_dir_deg, dtype=np.float64).reshape(-1)
    if not (rain.shape == wspd.shape == wdir.shape) or rain.size == 0:
        raise ValueError(
            "rain, wind_speed, and wind_dir must have equal non-empty shape"
        )

    airfield_hourly = (2.0 / 9.0) * wspd * np.power(rain, 8.0 / 9.0)
    cos_inc = np.cos(np.deg2rad(wdir - float(wall_azimuth_deg)))
    wall_scale = (
        float(terrain_roughness_cr)
        * float(topography_ct)
        * float(obstruction_o)
        * float(wall_factor_w)
    )
    wall_hourly = np.where(cos_inc > 0.0, airfield_hourly * wall_scale * cos_inc, 0.0)

    return {
        "airfield_wdr_l_m2": round(float(np.sum(airfield_hourly)), 3),
        "wall_wdr_l_m2": round(float(np.sum(wall_hourly)), 3),
        "rain_hours": float(np.sum(rain > 0.0)),
        "windward_rain_hours": float(np.sum((rain > 0.0) & (cos_inc > 0.0))),
    }


def build_env_to_bem_handoff(
    site_id: str,
    *,
    cluhi_delta_c: list[float],
    wind_shelter_by_sector: dict[str, float],
    wdr_by_facade: dict[str, dict[str, float]],
    canopy_transmissivity_seasonal: dict[str, float],
    provenance: str = "estimated",
) -> dict[str, Any]:
    """Build deterministic provenance-tagged Stage 6 -> Stage 3/4 coupling contract.

    Args:
        site_id: Neighbourhood or district identifier.
        cluhi_delta_c: Hourly or representative canyon air-temperature delta list.
        wind_shelter_by_sector: Directional infiltration wind-shelter multipliers.
        wdr_by_facade: Directional ISO 15927-3 WDR summary per facade orientation.
        canopy_transmissivity_seasonal: Leaf-on and leaf-off canopy transmissivities.
        provenance: Provenance token ('observed', 'imputed', 'estimated', or
            'standard_default').

    Returns:
        Versioned JSON-serializable environmental handoff contract.
    """
    if provenance not in {"observed", "imputed", "estimated", "standard_default"}:
        raise ValueError(f"Invalid provenance token: {provenance!r}")

    return {
        "schema_version": "1.0",
        "site_id": str(site_id),
        "provenance": provenance,
        "cluhi_morphing": {
            "n_values": len(cluhi_delta_c),
            "mean_delta_c": (
                round(float(np.mean(cluhi_delta_c)), 4) if cluhi_delta_c else 0.0
            ),
            "delta_t_c": [round(float(v), 4) for v in cluhi_delta_c],
        },
        "wind_shelter_by_sector": {
            str(k): round(float(v), 4)
            for k, v in sorted(wind_shelter_by_sector.items())
        },
        "wdr_by_facade": dict(sorted(wdr_by_facade.items())),
        "canopy_transmissivity_seasonal": {
            str(k): round(float(v), 4)
            for k, v in sorted(canopy_transmissivity_seasonal.items())
        },
    }
