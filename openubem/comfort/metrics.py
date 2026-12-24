"""Indoor thermal comfort, overheating, and VTT mould risk screening metrics.

Implements peer-reviewed indoor environmental compliance methods:
- ISO 7730:2005 Annex D Fanger PMV/PPD (CPU NumPy and CUDA/MPS PyTorch).
- CIBSE TM52:2013 and BS EN 16798-1:2019 adaptive overheating criteria.
- BS EN 16798-1:2019 winter underheating hours and degree-hours.
- Viitanen & Ojanen (2007) VTT Mould Index screening with BS EN ISO 13788
  f_Rsi thermal-bridge corner psychrometrics.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from openubem._rust_bridge import (
    get_rust_backend_mode,
    is_rust_available,
    load_rust_module,
)
from openubem.rust_shadow import shadow_compare

VTT_SCREENING_DISCLAIMER = "SCREENING_ONLY_NEVER_FABRIC_CLEARANCE"

_CATEGORY_OFFSET = {1: 2.0, 2: 3.0, 3: 4.0}
_VTT_PARAMS = {
    "sensitive": (1.0, 80.0, 0.032, 2.0, 0.008),
    "medium_resistant": (0.25, 80.0, 0.015, 1.4, 0.016),
}


def _resolve_device(device: str) -> str:
    """Resolve requested compute device ('cpu', 'cuda', 'mps', or 'auto').

    Args:
        device: Target device string.

    Returns:
        Resolved device name ('cpu', 'cuda', or 'mps').
    """
    req = str(device).strip().lower()
    if req == "cpu":
        return "cpu"
    import torch

    if req == "auto":
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    if req == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA device requested but torch.cuda is unavailable")
        return "cuda"
    if req == "mps":
        if not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
            raise RuntimeError("MPS device requested but torch.backends.mps is off")
        return "mps"
    raise ValueError(f"Unsupported compute device: {device!r}")


def saturation_vapour_pressure_pa(t_c: np.ndarray | float) -> np.ndarray:
    """Compute Magnus-Tetens saturation water vapour pressure in Pascals.

    Args:
        t_c: Temperature in degrees Celsius.

    Returns:
        Saturation vapour pressure array in Pa.
    """
    t_arr = np.asarray(t_c, dtype=np.float64)
    denom = np.maximum(1.0, t_arr + 237.29)
    return 610.78 * np.exp((17.2694 * t_arr) / denom)


def fanger_pmv_ppd(
    ta_c: np.ndarray | float,
    tr_c: np.ndarray | float,
    rh_pct: np.ndarray | float,
    met_w_m2: np.ndarray | float,
    clo: np.ndarray | float,
    vel_m_s: float = 0.10,
    wme_w_m2: float = 0.0,
    device: str = "cpu",
    use_rust: bool | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute ISO 7730:2005 Annex D Fanger PMV and PPD.

    Args:
        ta_c: Indoor air dry-bulb temperature in degrees Celsius.
        tr_c: Mean radiant temperature in degrees Celsius.
        rh_pct: Relative humidity in percent (0 to 100).
        met_w_m2: Metabolic rate in W/m2 (e.g., 58.15 W/m2 = 1.0 met).
        clo: Clothing insulation in clo units.
        vel_m_s: Relative air velocity in m/s.
        wme_w_m2: External mechanical work in W/m2.
        device: Compute backend ('cpu', 'cuda', 'mps', or 'auto').
        use_rust: Optional override forcing Rust CPU (`True`) or NumPy (`False`).

    Returns:
        Tuple of (pmv, ppd) NumPy float64 arrays matching broadcast shape.
    """
    resolved = _resolve_device(device)
    if resolved != "cpu":
        return _fanger_pmv_ppd_torch(
            ta_c=ta_c,
            tr_c=tr_c,
            rh_pct=rh_pct,
            met_w_m2=met_w_m2,
            clo=clo,
            vel_m_s=vel_m_s,
            wme_w_m2=wme_w_m2,
            device=resolved,
        )

    ta_b, tr_b, rh_b, m_b, clo_b = np.broadcast_arrays(
        np.asarray(ta_c, dtype=np.float64),
        np.asarray(tr_c, dtype=np.float64),
        np.asarray(rh_pct, dtype=np.float64),
        np.asarray(met_w_m2, dtype=np.float64),
        np.asarray(clo, dtype=np.float64),
    )
    mode = get_rust_backend_mode()
    rust_avail = is_rust_available()
    if use_rust is True and not rust_avail:
        raise RuntimeError("Rust backend requested for PMV/PPD but unavailable")

    run_rust = (
        use_rust is True
        or (
            use_rust is None
            and mode in {"on", "shadow"}
            and rust_avail
            and ta_b.size >= 64
        )
    )
    if run_rust:
        rust_mod = load_rust_module()
        if rust_mod is None or not hasattr(rust_mod, "comfort_fanger_pmv_ppd_batch"):
            if use_rust is True:
                raise RuntimeError(
                    "comfort_fanger_pmv_ppd_batch missing from openubem._rust"
                )
        else:
            pmv_r, ppd_r = rust_mod.comfort_fanger_pmv_ppd_batch(
                np.ascontiguousarray(ta_b.ravel(), dtype=np.float64),
                np.ascontiguousarray(tr_b.ravel(), dtype=np.float64),
                np.ascontiguousarray(rh_b.ravel(), dtype=np.float64),
                np.ascontiguousarray(m_b.ravel(), dtype=np.float64),
                np.ascontiguousarray(clo_b.ravel(), dtype=np.float64),
                float(vel_m_s),
                float(wme_w_m2),
            )
            pmv_arr = np.asarray(pmv_r, dtype=np.float64).reshape(ta_b.shape)
            ppd_arr = np.asarray(ppd_r, dtype=np.float64).reshape(ta_b.shape)
            if use_rust is None and mode == "shadow":
                pmv_py, ppd_py = _fanger_pmv_ppd_numpy(
                    ta_b, tr_b, rh_b, m_b, clo_b, vel_m_s, wme_w_m2
                )
                shadow_compare("comfort.pmv", pmv_py, pmv_arr, bucket="B2")
                shadow_compare("comfort.ppd", ppd_py, ppd_arr, bucket="B2")
                return pmv_py, ppd_py
            return pmv_arr, ppd_arr

    return _fanger_pmv_ppd_numpy(ta_b, tr_b, rh_b, m_b, clo_b, vel_m_s, wme_w_m2)


def _fanger_pmv_ppd_numpy(
    ta_c: np.ndarray,
    tr_c: np.ndarray,
    rh_pct: np.ndarray,
    met_w_m2: np.ndarray,
    clo: np.ndarray,
    vel_m_s: float,
    wme_w_m2: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Run vectorized Fanger PMV/PPD using pure NumPy float64 arrays."""
    ta = np.asarray(ta_c, dtype=np.float64)
    tr = np.asarray(tr_c, dtype=np.float64)
    rh = np.clip(np.asarray(rh_pct, dtype=np.float64), 0.0, 100.0)
    m = np.asarray(met_w_m2, dtype=np.float64)
    mw = m - float(wme_w_m2)

    pa = rh * 10.0 * np.exp(16.6536 - 4030.183 / np.maximum(1.0, ta + 235.0))
    icl = 0.155 * np.asarray(clo, dtype=np.float64)
    fcl = np.where(icl <= 0.078, 1.0 + 1.290 * icl, 1.05 + 0.645 * icl)
    hcf = 12.1 * math.sqrt(max(1e-6, float(vel_m_s)))
    taa = ta + 273.0
    tra = tr + 273.0
    tcla = taa + (35.5 - ta) / (3.5 * icl + 0.1)

    p1 = icl * fcl
    p2 = p1 * 3.96
    p3 = p1 * 100.0
    p4 = p1 * taa
    p5 = 308.7 - 0.028 * mw + p2 * ((tra / 100.0) ** 4)

    xn = tcla / 100.0
    xf = xn.copy()
    hc = np.full_like(xn, hcf, dtype=np.float64)
    for _ in range(30):
        xf = 0.5 * (xf + xn)
        hcn = 2.38 * (np.abs(100.0 * xf - taa) ** 0.25)
        hc = np.maximum(hcf, hcn)
        xn = (p5 + p4 * hc - p2 * (xf ** 4)) / (100.0 + p3 * hc)

    tcl = 100.0 * xn - 273.0
    hl1 = 3.05 * 0.001 * (5733.0 - 6.99 * mw - pa)
    hl2 = np.where(mw > 58.15, 0.42 * (mw - 58.15), 0.0)
    hl3 = 1.7 * 0.00001 * m * (5867.0 - pa)
    hl4 = 0.0014 * m * (34.0 - ta)
    hl5 = 3.96 * fcl * ((xn ** 4) - ((tra / 100.0) ** 4))
    hl6 = fcl * hc * (tcl - ta)

    ts = 0.303 * np.exp(-0.036 * m) + 0.028
    pmv = ts * (mw - hl1 - hl2 - hl3 - hl4 - hl5 - hl6)
    ppd = 100.0 - 95.0 * np.exp(-0.03353 * (pmv ** 4) - 0.2179 * (pmv ** 2))
    return np.asarray(pmv, dtype=np.float64), np.asarray(
        np.clip(ppd, 5.0, 100.0), dtype=np.float64
    )


def _fanger_pmv_ppd_torch(
    *,
    ta_c: np.ndarray | float,
    tr_c: np.ndarray | float,
    rh_pct: np.ndarray | float,
    met_w_m2: np.ndarray | float,
    clo: np.ndarray | float,
    vel_m_s: float,
    wme_w_m2: float,
    device: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Run vectorized Fanger PMV/PPD on CUDA (float64) or MPS (float32)."""
    import torch

    dtype = torch.float32 if device == "mps" else torch.float64
    dev = torch.device(device)
    ta = torch.as_tensor(ta_c, dtype=dtype, device=dev)
    tr = torch.as_tensor(tr_c, dtype=dtype, device=dev)
    rh = torch.clamp(torch.as_tensor(rh_pct, dtype=dtype, device=dev), 0.0, 100.0)
    m = torch.as_tensor(met_w_m2, dtype=dtype, device=dev)
    mw = m - float(wme_w_m2)

    pa = rh * 10.0 * torch.exp(16.6536 - 4030.183 / torch.clamp(ta + 235.0, min=1.0))
    icl = 0.155 * torch.as_tensor(clo, dtype=dtype, device=dev)
    fcl = torch.where(icl <= 0.078, 1.0 + 1.290 * icl, 1.05 + 0.645 * icl)
    hcf = 12.1 * math.sqrt(max(1e-6, float(vel_m_s)))
    taa = ta + 273.0
    tra = tr + 273.0
    tcla = taa + (35.5 - ta) / (3.5 * icl + 0.1)

    p1 = icl * fcl
    p2 = p1 * 3.96
    p3 = p1 * 100.0
    p4 = p1 * taa
    p5 = 308.7 - 0.028 * mw + p2 * ((tra / 100.0) ** 4)

    xn = tcla / 100.0
    xf = xn.clone()
    hc = torch.full_like(xn, hcf)
    for _ in range(30):
        xf = 0.5 * (xf + xn)
        hcn = 2.38 * (torch.abs(100.0 * xf - taa) ** 0.25)
        hc = torch.clamp(hcn, min=hcf)
        xn = (p5 + p4 * hc - p2 * (xf ** 4)) / (100.0 + p3 * hc)

    tcl = 100.0 * xn - 273.0
    hl1 = 3.05 * 0.001 * (5733.0 - 6.99 * mw - pa)
    hl2 = torch.where(mw > 58.15, 0.42 * (mw - 58.15), torch.zeros_like(mw))
    hl3 = 1.7 * 0.00001 * m * (5867.0 - pa)
    hl4 = 0.0014 * m * (34.0 - ta)
    hl5 = 3.96 * fcl * ((xn ** 4) - ((tra / 100.0) ** 4))
    hl6 = fcl * hc * (tcl - ta)

    ts = 0.303 * torch.exp(-0.036 * m) + 0.028
    pmv = ts * (mw - hl1 - hl2 - hl3 - hl4 - hl5 - hl6)
    ppd = 100.0 - 95.0 * torch.exp(-0.03353 * (pmv ** 4) - 0.2179 * (pmv ** 2))
    ppd = torch.clamp(ppd, 5.0, 100.0)
    return pmv.detach().cpu().numpy().astype(np.float64), (
        ppd.detach().cpu().numpy().astype(np.float64)
    )


def compute_tm52_tmax(
    months: np.ndarray,
    days: np.ndarray,
    t_out_c: np.ndarray,
    category: int = 2,
) -> np.ndarray:
    """Compute CIBSE TM52:2013 / EN 16798-1 adaptive upper comfort limit T_max.

    Args:
        months: Month numbers (1..12) per timestep.
        days: Day-of-month numbers (1..31) per timestep.
        t_out_c: Outdoor dry-bulb temperature in degrees Celsius.
        category: EN 16798-1 building category (1, 2, or 3).

    Returns:
        Hourly adaptive upper operative temperature limit T_max in degrees Celsius.
    """
    if category not in _CATEGORY_OFFSET:
        raise ValueError(f"category must be 1, 2, or 3; got {category!r}")
    offset = 18.8 + _CATEGORY_OFFSET[category]

    m_arr = np.asarray(months, dtype=np.int32)
    d_arr = np.asarray(days, dtype=np.int32)
    t_arr = np.asarray(t_out_c, dtype=np.float64)
    n_h = len(t_arr)
    if n_h == 0:
        return np.array([], dtype=np.float64)
    if len(m_arr) != n_h or len(d_arr) != n_h:
        raise ValueError("months, days, and t_out_c must have identical lengths")

    day_keys = m_arr * 100 + d_arr
    daily_means: list[float] = []
    day_bounds: list[tuple[int, int]] = []
    i = 0
    while i < n_h:
        j = i + 1
        while j < n_h and day_keys[j] == day_keys[i]:
            j += 1
        seg = t_arr[i:j]
        valid = seg[np.isfinite(seg)]
        daily_means.append(float(np.mean(valid)) if valid.size else 15.0)
        day_bounds.append((i, j))
        i = j

    n_d = len(daily_means)
    trm_prev = float(np.mean(daily_means[-14:])) if n_d >= 14 else daily_means[0]
    tmax_hr = np.empty(n_h, dtype=np.float64)
    for d_idx, (a, b) in enumerate(day_bounds):
        prev_day = (
            daily_means[d_idx - 1] if (d_idx > 0 or n_d >= 14) else daily_means[0]
        )
        trm_prev = 0.2 * prev_day + 0.8 * trm_prev
        tmax_hr[a:b] = 0.33 * trm_prev + offset
    return tmax_hr


def evaluate_tm52(
    t_op_c: np.ndarray,
    t_out_c: np.ndarray,
    months: np.ndarray,
    days: np.ndarray,
    occ_mask: np.ndarray,
    category: int = 2,
    summer_months: tuple[int, ...] = (5, 6, 7, 8, 9),
) -> dict[str, Any]:
    """Evaluate all three CIBSE TM52:2013 overheating criteria for one zone.

    Args:
        t_op_c: Hourly zone operative temperature in degrees Celsius.
        t_out_c: Hourly outdoor dry-bulb temperature in degrees Celsius.
        months: Month numbers (1..12) per hour.
        days: Day numbers (1..31) per hour.
        occ_mask: Boolean mask of occupied hours.
        category: EN 16798-1 adaptive category (1, 2, or 3).
        summer_months: Non-heating months included in TM52 evaluation.

    Returns:
        Dictionary containing criteria metrics, failure count, failed flag, and
        continuous exceedance degree-hours.
    """
    top = np.asarray(t_op_c, dtype=np.float64)
    m_arr = np.asarray(months, dtype=np.int32)
    d_arr = np.asarray(days, dtype=np.int32)
    occ = np.asarray(occ_mask, dtype=bool)
    tmax = compute_tm52_tmax(m_arr, d_arr, t_out_c, category=category)

    eval_mask = (
        occ & np.isin(m_arr, summer_months) & np.isfinite(top) & np.isfinite(tmax)
    )
    n_occ = int(np.sum(eval_mask))
    if n_occ == 0:
        return {
            "occupied_summer_hours": 0,
            "criterion_1_he_pct": 0.0,
            "criterion_1_fail": False,
            "criterion_2_max_we": 0.0,
            "criterion_2_fail": False,
            "criterion_3_upp_hrs": 0,
            "criterion_3_fail": False,
            "criteria_failed": 0,
            "failed": False,
            "tm52_deg_hrs": 0.0,
        }

    delta_t = top - tmax
    dt_rounded = np.rint(delta_t)
    exceed_1 = eval_mask & (delta_t >= 1.0)
    he_pct = 100.0 * float(np.sum(exceed_1)) / float(n_occ)

    wf = np.where(eval_mask & (dt_rounded >= 1.0), dt_rounded, 0.0)
    day_keys = m_arr * 100 + d_arr
    max_we = 0.0
    if np.any(wf > 0.0):
        idx = 0
        n_h = len(day_keys)
        while idx < n_h:
            end = idx + 1
            while end < n_h and day_keys[end] == day_keys[idx]:
                end += 1
            if np.any(eval_mask[idx:end]):
                day_we = float(np.sum(wf[idx:end]))
                if day_we > max_we:
                    max_we = day_we
            idx = end

    upp_hrs = int(np.sum(eval_mask & (dt_rounded > 4.0)))
    c1_fail = he_pct > 3.0
    c2_fail = max_we > 6.0
    c3_fail = upp_hrs > 0
    n_failed = int(c1_fail) + int(c2_fail) + int(c3_fail)
    deg_hrs = float(np.sum(np.maximum(0.0, delta_t[eval_mask])))

    return {
        "occupied_summer_hours": n_occ,
        "criterion_1_he_pct": round(he_pct, 4),
        "criterion_1_fail": bool(c1_fail),
        "criterion_2_max_we": round(max_we, 4),
        "criterion_2_fail": bool(c2_fail),
        "criterion_3_upp_hrs": upp_hrs,
        "criterion_3_fail": bool(c3_fail),
        "criteria_failed": n_failed,
        "failed": n_failed >= 2,
        "tm52_deg_hrs": round(deg_hrs, 4),
    }


def evaluate_winter_discomfort(
    t_op_c: np.ndarray,
    occ_mask: np.ndarray,
    months: np.ndarray | None = None,
    winter_months: tuple[int, ...] = (11, 12, 1, 2, 3),
    cat2_c: float = 20.0,
    cat3_c: float = 18.0,
    office_cat3_c: float = 19.0,
) -> dict[str, float]:
    """Evaluate BS EN 16798-1 winter cold discomfort metrics for one zone.

    Args:
        t_op_c: Hourly operative temperature in degrees Celsius.
        occ_mask: Boolean mask of occupied hours.
        months: Optional month numbers (1..12); if provided, filters to winter_months.
        winter_months: Months treated as the winter heating season.
        cat2_c: Category II lower operative temperature target in degrees C.
        cat3_c: Category III lower residential operative temperature limit in degrees C.
        office_cat3_c: Category III lower office operative temperature limit in deg C.

    Returns:
        Dictionary of cold hours and continuous degree-hours below thresholds.
    """
    top = np.asarray(t_op_c, dtype=np.float64)
    mask = np.asarray(occ_mask, dtype=bool) & np.isfinite(top)
    if months is not None:
        mask = mask & np.isin(np.asarray(months, dtype=np.int32), winter_months)

    n_occ = int(np.sum(mask))
    if n_occ == 0:
        return {
            "occupied_winter_hours": 0.0,
            "hours_below_cat3": 0.0,
            "hours_below_office_cat3": 0.0,
            "hours_below_cat2": 0.0,
            "pct_below_cat3": 0.0,
            "cold_deg_hrs_cat3": 0.0,
            "cold_deg_hrs_office": 0.0,
        }

    vals = top[mask]
    below_cat3 = float(np.sum(vals < cat3_c))
    below_off = float(np.sum(vals < office_cat3_c))
    below_cat2 = float(np.sum(vals < cat2_c))
    return {
        "occupied_winter_hours": float(n_occ),
        "hours_below_cat3": below_cat3,
        "hours_below_office_cat3": below_off,
        "hours_below_cat2": below_cat2,
        "pct_below_cat3": round(100.0 * below_cat3 / float(n_occ), 4),
        "cold_deg_hrs_cat3": round(float(np.sum(np.maximum(0.0, cat3_c - vals))), 4),
        "cold_deg_hrs_office": round(
            float(np.sum(np.maximum(0.0, office_cat3_c - vals))), 4
        ),
    }


def compute_corner_surface_state(
    t_air_c: np.ndarray,
    rh_pct: np.ndarray,
    t_surf_in_c: np.ndarray,
    t_out_c: np.ndarray,
    has_ext_wall: np.ndarray,
    is_foundation: np.ndarray | None = None,
    f_rsi_wall: float = 0.55,
    f_rsi_foundation: float = 0.70,
    ground_ref_c: float = 11.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute BS EN ISO 13788 2D thermal-bridge corner surface temperature and RH.

    Args:
        t_air_c: Zone air temperature array of shape [n_hours, n_zones] in deg C.
        rh_pct: Zone relative humidity array of shape [n_hours, n_zones] in percent.
        t_surf_in_c: 1D interior wall surface temperature [n_hours, n_zones] in deg C.
        t_out_c: Outdoor air temperature [n_hours] in degrees Celsius.
        has_ext_wall: Boolean flag per zone [n_zones] indicating exterior exposure.
        is_foundation: Optional boolean flag [n_zones] for ground-contact zones.
        f_rsi_wall: Temperature factor at external wall 2D corners.
        f_rsi_foundation: Temperature factor at foundation junctions.
        ground_ref_c: Deep ground reference temperature in degrees Celsius.

    Returns:
        Tuple of (t_corner_c, rh_corner_pct) arrays of shape [n_hours, n_zones].
    """
    t_air = np.asarray(t_air_c, dtype=np.float64)
    rh = np.clip(np.asarray(rh_pct, dtype=np.float64), 0.0, 100.0)
    t_surf = np.asarray(t_surf_in_c, dtype=np.float64)
    t_out = np.asarray(t_out_c, dtype=np.float64)
    ext_mask = np.asarray(has_ext_wall, dtype=bool)
    n_z = t_air.shape[1]
    fnd_mask = (
        np.asarray(is_foundation, dtype=bool)
        if is_foundation is not None
        else np.zeros(n_z, dtype=bool)
    )

    t_surf_eff = np.where(np.isnan(t_surf), t_air, t_surf)
    t_ref_2d = np.where(fnd_mask[None, :], float(ground_ref_c), t_out[:, None])
    f_rsi = np.where(fnd_mask[None, :], float(f_rsi_foundation), float(f_rsi_wall))
    t_corner_2d = t_ref_2d + f_rsi * (t_air - t_ref_2d)
    t_corner = np.where(
        ext_mask[None, :] & (t_air > t_ref_2d),
        np.minimum(t_surf_eff, t_corner_2d),
        t_surf_eff,
    )
    pv_in = 0.01 * rh * saturation_vapour_pressure_pa(t_air)
    rh_corner = np.clip(
        100.0 * pv_in / np.maximum(1.0, saturation_vapour_pressure_pa(t_corner)),
        0.0,
        100.0,
    )
    return t_corner, rh_corner


def vtt_grade(m_index: float) -> str:
    """Classify VTT Mould Index into screening bands (PASS / WARNING / FAIL).

    Args:
        m_index: Peak VTT Mould Index on the 0..6 scale.

    Returns:
        Risk band string: 'PASS', 'WARNING', 'FAIL', or 'UNAVAILABLE'.
    """
    if not math.isfinite(m_index):
        return "UNAVAILABLE"
    if m_index < 1.0:
        return "PASS"
    if m_index < 2.0:
        return "WARNING"
    return "FAIL"


def vtt_mould_index(
    t_surf_c: np.ndarray,
    rh_surf_pct: np.ndarray,
    sensitivity: str = "medium_resistant",
) -> float:
    """Compute Viitanen & Ojanen (2007) VTT Mould Index for one surface series.

    Args:
        t_surf_c: Hourly surface temperature in degrees Celsius.
        rh_surf_pct: Hourly surface relative humidity in percent.
        sensitivity: Material sensitivity class ('sensitive' or 'medium_resistant').

    Returns:
        Peak VTT Mould Index observed across the series (0.0 to 6.0).
    """
    ts_2d = np.asarray(t_surf_c, dtype=np.float64).reshape(-1, 1)
    rh_2d = np.asarray(rh_surf_pct, dtype=np.float64).reshape(-1, 1)
    res = vtt_mould_index_batch(ts_2d, rh_2d, sensitivity=sensitivity, device="cpu")
    return float(res[0])


def vtt_mould_index_batch(
    t_surf_c: np.ndarray,
    rh_surf_pct: np.ndarray,
    sensitivity: str = "medium_resistant",
    device: str = "cpu",
    use_rust: bool | None = None,
) -> np.ndarray:
    """Compute vectorized VTT Mould Index across multiple surfaces or zones.

    Args:
        t_surf_c: Array of shape [n_hours, n_zones] in degrees Celsius.
        rh_surf_pct: Array of shape [n_hours, n_zones] in percent RH.
        sensitivity: Material sensitivity class ('sensitive' or 'medium_resistant').
        device: Compute backend ('cpu', 'cuda', 'mps', or 'auto').
        use_rust: Optional override forcing Rust CPU (`True`) or NumPy (`False`).

    Returns:
        1D NumPy array of shape [n_zones] containing peak VTT Mould Index values.
    """
    if sensitivity not in _VTT_PARAMS:
        raise ValueError(
            f"sensitivity must be one of {tuple(_VTT_PARAMS)}; got {sensitivity!r}"
        )
    req = str(device).strip().lower()
    resolved = "cpu" if req == "auto" else _resolve_device(req)
    if resolved != "cpu":
        return _vtt_mould_index_batch_torch(
            t_surf_c=t_surf_c,
            rh_surf_pct=rh_surf_pct,
            sensitivity=sensitivity,
            device=resolved,
        )

    ts_arr = np.asarray(t_surf_c, dtype=np.float64)
    rh_arr = np.asarray(rh_surf_pct, dtype=np.float64)
    if ts_arr.ndim != 2 or rh_arr.shape != ts_arr.shape:
        raise ValueError("t_surf_c and rh_surf_pct must be 2D arrays of matching shape")

    mode = get_rust_backend_mode()
    rust_avail = is_rust_available()
    if use_rust is True and not rust_avail:
        raise RuntimeError("Rust backend requested for VTT mould but unavailable")

    run_rust = (
        use_rust is True
        or (use_rust is None and mode in {"on", "shadow"} and rust_avail)
    )
    if run_rust:
        rust_mod = load_rust_module()
        if rust_mod is None or not hasattr(rust_mod, "comfort_vtt_mould_index_batch"):
            if use_rust is True:
                raise RuntimeError(
                    "comfort_vtt_mould_index_batch missing from openubem._rust"
                )
        else:
            raw_r = rust_mod.comfort_vtt_mould_index_batch(
                np.ascontiguousarray(ts_arr, dtype=np.float64),
                np.ascontiguousarray(rh_arr, dtype=np.float64),
                sensitivity == "sensitive",
            )
            rust_out = np.round(np.asarray(raw_r, dtype=np.float64), 3)
            if use_rust is None and mode == "shadow":
                py_out = _vtt_mould_index_batch_numpy(ts_arr, rh_arr, sensitivity)
                shadow_compare("comfort.vtt_mould", py_out, rust_out, bucket="B1")
                return py_out
            return rust_out

    return _vtt_mould_index_batch_numpy(ts_arr, rh_arr, sensitivity)


def _vtt_mould_index_batch_numpy(
    ts_arr: np.ndarray,
    rh_arr: np.ndarray,
    sensitivity: str,
) -> np.ndarray:
    """Compute vectorized VTT Mould Index in pure NumPy float64."""
    k3, rh_crit_min, c_mat, k1_high, decay_day = _VTT_PARAMS[sensitivity]

    n_h, n_z = ts_arr.shape
    m_idx = np.zeros(n_z, dtype=np.float64)
    m_max_seen = np.zeros(n_z, dtype=np.float64)
    decay_step = decay_day / 24.0

    for h in range(n_h):
        ts = ts_arr[h]
        rhs = rh_arr[h]
        valid = np.isfinite(ts) & np.isfinite(rhs)
        if not np.any(valid):
            continue

        rh_crit = np.where(
            (ts <= 0.0) | (ts >= 50.0),
            100.0,
            np.where(
                ts < 20.0,
                -0.00267 * (ts ** 3) + 0.160 * (ts ** 2) - 3.13 * ts + 100.0,
                rh_crit_min,
            ),
        )
        growing = valid & (rhs >= rh_crit)
        decaying = valid & (rhs < rh_crit)

        if np.any(growing):
            denom_crit = np.where(rh_crit < 100.0, rh_crit - 100.0, -1.0)
            m_max_raw = np.where(
                rh_crit < 100.0,
                1.0 + 7.0 * ((rh_crit - rhs) / denom_crit),
                1.0,
            )
            m_max_val = np.clip(m_max_raw, 1.0, 6.0)
            can_grow = growing & (m_idx < m_max_val)
            k1 = np.where(m_idx < 1.0, 1.0, k1_high)
            k2 = np.maximum(0.0, 1.0 - np.exp(2.3 * (m_idx - m_max_val)))
            temp_fac = np.clip(ts / 20.0, 0.1, 1.5)
            rh_fac = (rhs - rh_crit) / np.maximum(5.0, 100.0 - rh_crit)
            dm_step = (k1 * k2 * k3 * c_mat * rh_fac * temp_fac) / 24.0
            m_idx = np.where(can_grow, np.minimum(6.0, m_idx + dm_step), m_idx)

        if np.any(decaying):
            m_idx = np.where(decaying, np.maximum(0.0, m_idx - decay_step), m_idx)

        m_max_seen = np.maximum(m_max_seen, m_idx)

    return np.round(m_max_seen, 3)


def _vtt_mould_index_batch_torch(
    *,
    t_surf_c: np.ndarray,
    rh_surf_pct: np.ndarray,
    sensitivity: str,
    device: str,
) -> np.ndarray:
    """Run vectorized VTT Mould Index across zones on CUDA or MPS."""
    import torch

    k3, rh_crit_min, c_mat, k1_high, decay_day = _VTT_PARAMS[sensitivity]
    dtype = torch.float32 if device == "mps" else torch.float64
    dev = torch.device(device)

    ts_arr = torch.as_tensor(t_surf_c, dtype=dtype, device=dev)
    rh_arr = torch.as_tensor(rh_surf_pct, dtype=dtype, device=dev)
    if ts_arr.ndim != 2 or rh_arr.shape != ts_arr.shape:
        raise ValueError("t_surf_c and rh_surf_pct must be 2D arrays of matching shape")

    n_h, n_z = ts_arr.shape
    m_idx = torch.zeros(n_z, dtype=dtype, device=dev)
    m_max_seen = torch.zeros(n_z, dtype=dtype, device=dev)
    decay_step = decay_day / 24.0
    zero = torch.zeros(1, dtype=dtype, device=dev)

    for h in range(n_h):
        ts = ts_arr[h]
        rhs = rh_arr[h]
        valid = torch.isfinite(ts) & torch.isfinite(rhs)
        rh_crit = torch.where(
            (ts <= 0.0) | (ts >= 50.0),
            torch.full_like(ts, 100.0),
            torch.where(
                ts < 20.0,
                -0.00267 * (ts ** 3) + 0.160 * (ts ** 2) - 3.13 * ts + 100.0,
                torch.full_like(ts, rh_crit_min),
            ),
        )
        growing = valid & (rhs >= rh_crit)
        decaying = valid & (rhs < rh_crit)

        denom_crit = torch.where(rh_crit < 100.0, rh_crit - 100.0, -torch.ones_like(ts))
        m_max_raw = torch.where(
            rh_crit < 100.0,
            1.0 + 7.0 * ((rh_crit - rhs) / denom_crit),
            torch.ones_like(ts),
        )
        m_max_val = torch.clamp(m_max_raw, 1.0, 6.0)
        can_grow = growing & (m_idx < m_max_val)

        k1 = torch.where(
            m_idx < 1.0,
            torch.ones_like(m_idx),
            torch.full_like(m_idx, k1_high),
        )
        k2 = torch.maximum(zero, 1.0 - torch.exp(2.3 * (m_idx - m_max_val)))
        temp_fac = torch.clamp(ts / 20.0, 0.1, 1.5)
        rh_fac = (rhs - rh_crit) / torch.clamp(100.0 - rh_crit, min=5.0)
        dm_step = (k1 * k2 * k3 * c_mat * rh_fac * temp_fac) / 24.0

        m_idx = torch.where(can_grow, torch.clamp(m_idx + dm_step, max=6.0), m_idx)
        m_idx = torch.where(decaying, torch.maximum(zero, m_idx - decay_step), m_idx)
        m_max_seen = torch.maximum(m_max_seen, m_idx)

    out = m_max_seen.detach().cpu().numpy().astype(np.float64)
    return np.round(out, 3)
