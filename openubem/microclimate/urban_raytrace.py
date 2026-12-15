"""Urban ray-tracing extensions: BRE VSC, 1-bounce reflection, and WDR shelter.

Dispatches to compiled Rust BVH kernels (`openubem._rust`) when enabled and falls back
transparently to pure-NumPy ray-triangle intersection when Rust is off or absent.
"""
from __future__ import annotations

import math

import numpy as np

from openubem._rust_bridge import (
    get_rust_backend_mode,
    is_rust_available,
    load_rust_module,
)
from openubem.rust_shadow import shadow_compare

_T_EPS_M = 1.0e-3
_NORMAL_NUDGE_M = 2.0e-3
_WDR_NUDGE_M = 0.15
_TREGENZA_AZ_COUNTS = (30, 30, 24, 24, 18, 12, 6)
_ISO15927_DIST = np.array(
    [4.0, 8.0, 15.0, 25.0, 40.0, 60.0, 100.0, 120.0], dtype=np.float64
)
_ISO15927_O = np.array(
    [0.20, 0.30, 0.40, 0.50, 0.65, 0.80, 0.95, 1.00], dtype=np.float64
)


def iso15927_obstruction_factor(dist_m: np.ndarray | float) -> np.ndarray:
    """Map upwind obstruction distance (m) to BS EN ISO 15927-3 Table 2 factor O_k.

    Args:
        dist_m: Scalar or array of upwind horizontal obstruction distances in metres.

    Returns:
        NumPy float64 array of shelter factors clamped to [0.20, 1.00].
    """
    d_arr = np.asarray(dist_m, dtype=np.float64)
    return np.asarray(
        np.interp(d_arr, _ISO15927_DIST, _ISO15927_O), dtype=np.float64
    )


def build_reinhart_sky(
    mf: int = 2,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build Reinhart MF:m subdivision of the Tregenza 145-patch sky dome.

    Args:
        mf: Subdivision multiplier (1 -> 145, 2 -> 577, 4 -> 2305 patches).

    Returns:
        Tuple of `(dirs [M, 3], elev_rad [M], solid_angle [M])` float64 arrays.
    """
    m = max(1, int(mf))
    dirs: list[list[float]] = []
    elevs: list[float] = []
    omegas: list[float] = []
    d_alt_deg = 12.0 / float(m)

    for band_idx, base_az in enumerate(_TREGENZA_AZ_COUNTS):
        n_az = base_az * m
        d_az = 2.0 * math.pi / float(n_az)
        for sub in range(m):
            el0 = math.radians(band_idx * 12.0 + sub * d_alt_deg)
            el1 = math.radians(band_idx * 12.0 + (sub + 1) * d_alt_deg)
            el_mid = 0.5 * (el0 + el1)
            d_omega = d_az * (math.sin(el1) - math.sin(el0))
            cos_el = math.cos(el_mid)
            sin_el = math.sin(el_mid)
            for j in range(n_az):
                az = (j + 0.5) * d_az
                vx = cos_el * math.sin(az)
                vy = cos_el * math.cos(az)
                vz = sin_el
                norm = math.sqrt(vx * vx + vy * vy + vz * vz)
                dirs.append([vx / norm, vy / norm, vz / norm])
                elevs.append(el_mid)
                omegas.append(d_omega)

    el84 = math.radians(84.0)
    dirs.append([0.0, 0.0, 1.0])
    elevs.append(math.radians(87.0))
    omegas.append(2.0 * math.pi * (1.0 - math.sin(el84)))
    return (
        np.asarray(dirs, dtype=np.float64),
        np.asarray(elevs, dtype=np.float64),
        np.asarray(omegas, dtype=np.float64),
    )


def _triangulate_with_poly_ids(
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fan-triangulate CSR occluder polygons, returning tris, poly IDs, centroids."""
    verts = np.asarray(occ_verts_flat, dtype=np.float64)
    offsets = np.asarray(occ_offsets, dtype=np.int64)
    n_polys = max(0, len(offsets) - 1)
    tris: list[np.ndarray] = []
    poly_ids: list[int] = []
    centroids = np.zeros((n_polys, 3), dtype=np.float64)

    for pid in range(n_polys):
        start = int(offsets[pid])
        end = int(offsets[pid + 1])
        if end <= start:
            continue
        poly = verts[start:end]
        centroids[pid] = np.mean(poly, axis=0)
        if len(poly) < 3:
            continue
        v0 = poly[0]
        for i in range(len(poly) - 2):
            tris.append(np.stack([v0, poly[i + 1], poly[i + 2]], axis=0))
            poly_ids.append(pid)

    if not tris:
        return (
            np.zeros((0, 3, 3), dtype=np.float64),
            np.zeros((0,), dtype=np.int64),
            centroids,
        )
    return (
        np.asarray(tris, dtype=np.float64),
        np.asarray(poly_ids, dtype=np.int64),
        centroids,
    )


def _closest_hit_batch(
    origins: np.ndarray,
    dirs: np.ndarray,
    tris: np.ndarray,
    max_dist_m: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized Moller-Trumbore closest-hit across `[R, 3]` rays and `[T, 3, 3]`."""
    n_rays = len(origins)
    if len(tris) == 0 or n_rays == 0:
        return (
            np.full(n_rays, -1, dtype=np.int64),
            np.full(n_rays, np.inf, dtype=np.float64),
        )

    v0 = tris[:, 0, :]
    e1 = tris[:, 1, :] - v0
    e2 = tris[:, 2, :] - v0

    h = np.cross(dirs[:, None, :], e2[None, :, :])
    a = np.sum(e1[None, :, :] * h, axis=2)
    valid = np.abs(a) > 1.0e-12
    safe_a = np.where(valid, a, 1.0)
    f = 1.0 / safe_a
    s = origins[:, None, :] - v0[None, :, :]
    u = f * np.sum(s * h, axis=2)
    q = np.cross(s, e1[None, :, :])
    v = f * np.sum(dirs[:, None, :] * q, axis=2)
    t = f * np.sum(e2[None, :, :] * q, axis=2)

    hit_mask = (
        valid
        & (u >= -1.0e-5)
        & (u <= 1.0 + 1.0e-5)
        & (v >= -1.0e-5)
        & ((u + v) <= 1.0 + 1.0e-5)
        & (t > _T_EPS_M)
        & (t <= float(max_dist_m))
    )
    t_masked = np.where(hit_mask, t, np.inf)
    best_tri = np.argmin(t_masked, axis=1)
    best_t = t_masked[np.arange(n_rays), best_tri]
    best_tri = np.where(np.isfinite(best_t), best_tri, -1)
    return best_tri, best_t


def _should_use_rust(use_rust: bool | None) -> tuple[bool, str]:
    """Resolve Rust dispatch decision cleanly."""
    mode = get_rust_backend_mode()
    avail = is_rust_available()
    if use_rust is True:
        if not avail:
            raise RuntimeError("Rust shading backend requested but unavailable")
        return True, mode
    if use_rust is False:
        return False, mode
    return (mode in {"on", "shadow"} and avail), mode


def _normalize_rows(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Normalize `[N, 3]` vectors, returning `(unit_vecs, valid_mask)`."""
    norms = np.linalg.norm(arr, axis=1)
    valid = norms > 1.0e-12
    safe = np.where(valid[:, None], norms[:, None], 1.0)
    return arr / safe, valid


def compute_bre_vsc(
    points: np.ndarray,
    normals: np.ndarray,
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
    *,
    reinhart_mf: int = 4,
    use_rust: bool | None = None,
) -> np.ndarray:
    """Compute BRE BR 209:2022 CIE overcast Vertical Sky Component (%) at points.

    Args:
        points: Query positions of shape `[N, 3]` in metres.
        normals: Outward surface normals of shape `[N, 3]`.
        occ_verts_flat: Flattened occluder polygon vertices `[V, 3]`.
        occ_offsets: CSR offsets `[P + 1]` into `occ_verts_flat`.
        reinhart_mf: Reinhart sky subdivision factor (default `4` -> 2,305 patches).
        use_rust: Optional override forcing Rust (`True`) or NumPy (`False`).

    Returns:
        1D NumPy float64 array `[N]` of Vertical Sky Component percentages.
    """
    pts = np.ascontiguousarray(points, dtype=np.float64)
    nrms = np.ascontiguousarray(normals, dtype=np.float64)
    o_verts = np.ascontiguousarray(occ_verts_flat, dtype=np.float64)
    o_off = np.ascontiguousarray(occ_offsets, dtype=np.uint32)
    mf = max(1, int(reinhart_mf))

    run_rust, mode = _should_use_rust(use_rust)
    if run_rust:
        rust_mod = load_rust_module()
        if rust_mod is None or not hasattr(rust_mod, "shading_compute_bre_vsc"):
            if use_rust is True:
                raise RuntimeError(
                    "shading_compute_bre_vsc missing from openubem._rust"
                )
        else:
            rust_out = np.asarray(
                rust_mod.shading_compute_bre_vsc(pts, nrms, o_verts, o_off, mf),
                dtype=np.float64,
            )
            if use_rust is None and mode == "shadow":
                py_out = _compute_bre_vsc_numpy(pts, nrms, o_verts, o_off, mf)
                shadow_compare("shading.bre_vsc", py_out, rust_out, bucket="B3")
                return py_out
            return rust_out

    return _compute_bre_vsc_numpy(pts, nrms, o_verts, o_off, mf)


def _compute_bre_vsc_numpy(
    points: np.ndarray,
    normals: np.ndarray,
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
    reinhart_mf: int,
) -> np.ndarray:
    """Pure-NumPy fallback for BRE BR 209:2022 Vertical Sky Component (%)."""
    n_pts = len(points)
    if n_pts == 0:
        return np.zeros((0,), dtype=np.float64)

    dirs, elevs, omegas = build_reinhart_sky(reinhart_mf)
    sin_el = np.sin(elevs)
    lum = (1.0 + 2.0 * sin_el) / 3.0
    l_dw = lum * omegas
    denom = float(np.sum(l_dw * sin_el))
    if denom <= 1.0e-12:
        return np.zeros((n_pts,), dtype=np.float64)

    tris, _, _ = _triangulate_with_poly_ids(occ_verts_flat, occ_offsets)
    unit_n, valid_n = _normalize_rows(normals)
    out = np.zeros((n_pts,), dtype=np.float64)

    for i in range(n_pts):
        if not valid_n[i]:
            continue
        cos_i = dirs @ unit_n[i]
        keep = cos_i > 0.0
        if not np.any(keep):
            continue
        k_dirs = dirs[keep]
        orig = np.broadcast_to(points[i] + _NORMAL_NUDGE_M * unit_n[i], k_dirs.shape)
        _, hit_t = _closest_hit_batch(orig, k_dirs, tris, 1.0e6)
        unocc = ~np.isfinite(hit_t)
        num = float(np.sum(l_dw[keep][unocc] * cos_i[keep][unocc]))
        out[i] = 100.0 * num / denom
    return out


def compute_one_bounce_reflection(
    points: np.ndarray,
    normals: np.ndarray,
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
    occ_albedos: np.ndarray,
    occ_normals: np.ndarray,
    sun_dirs: np.ndarray,
    dni: np.ndarray,
    dhi: np.ndarray,
    *,
    reinhart_mf: int = 2,
    residual_cap: float = 1.05,
    max_dist_m: float = 1200.0,
    use_rust: bool | None = None,
) -> dict[str, np.ndarray]:
    """Compute 1-bounce Lambertian exterior solar reflection across hourly weather.

    Args:
        points: Query positions `[N, 3]` in metres.
        normals: Target outward normals `[N, 3]`.
        occ_verts_flat: Flattened occluder polygon vertices `[V, 3]`.
        occ_offsets: CSR offsets `[P + 1]` into `occ_verts_flat`.
        occ_albedos: Solar shortwave reflectance per occluder polygon `[P]`.
        occ_normals: Outward normals per occluder polygon `[P, 3]`.
        sun_dirs: Hourly solar unit vectors `[H, 3]`.
        dni: Hourly direct normal irradiance in W/m2 `[H]`.
        dhi: Hourly diffuse horizontal irradiance in W/m2 `[H]`.
        reinhart_mf: Reinhart sky subdivision factor (default `2` -> 577 patches).
        residual_cap: Canyon multi-bounce amplification upper bound.
        max_dist_m: Maximum reflection ray distance in metres.
        use_rust: Optional override forcing Rust (`True`) or NumPy (`False`).

    Returns:
        Dictionary with `annual_kwh_m2`, `peak_w_m2`, and `hit_fraction` arrays.
    """
    pts = np.ascontiguousarray(points, dtype=np.float64)
    nrms = np.ascontiguousarray(normals, dtype=np.float64)
    o_verts = np.ascontiguousarray(occ_verts_flat, dtype=np.float64)
    o_off = np.ascontiguousarray(occ_offsets, dtype=np.uint32)
    o_alb = np.ascontiguousarray(occ_albedos, dtype=np.float64)
    o_nrms = np.ascontiguousarray(occ_normals, dtype=np.float64)
    s_dirs = np.ascontiguousarray(sun_dirs, dtype=np.float64)
    dni_arr = np.ascontiguousarray(dni, dtype=np.float64)
    dhi_arr = np.ascontiguousarray(dhi, dtype=np.float64)
    mf = max(1, int(reinhart_mf))
    cap = float(residual_cap)
    mdist = float(max_dist_m)

    run_rust, mode = _should_use_rust(use_rust)
    if run_rust:
        rust_mod = load_rust_module()
        if rust_mod is None or not hasattr(rust_mod, "shading_compute_one_bounce"):
            if use_rust is True:
                raise RuntimeError(
                    "shading_compute_one_bounce missing from openubem._rust"
                )
        else:
            ann, peak, hfrac = rust_mod.shading_compute_one_bounce(
                pts, nrms, o_verts, o_off, o_alb, o_nrms,
                s_dirs, dni_arr, dhi_arr, mf, cap, mdist,
            )
            rust_res = {
                "annual_kwh_m2": np.asarray(ann, dtype=np.float64),
                "peak_w_m2": np.asarray(peak, dtype=np.float64),
                "hit_fraction": np.asarray(hfrac, dtype=np.float64),
            }
            if use_rust is None and mode == "shadow":
                py_res = _compute_one_bounce_numpy(
                    pts, nrms, o_verts, o_off, o_alb, o_nrms,
                    s_dirs, dni_arr, dhi_arr, mf, cap, mdist,
                )
                shadow_compare("shading.one_bounce", py_res, rust_res, bucket="B3")
                return py_res
            return rust_res

    return _compute_one_bounce_numpy(
        pts, nrms, o_verts, o_off, o_alb, o_nrms,
        s_dirs, dni_arr, dhi_arr, mf, cap, mdist,
    )


def _compute_one_bounce_numpy(
    points: np.ndarray,
    normals: np.ndarray,
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
    occ_albedos: np.ndarray,
    occ_normals: np.ndarray,
    sun_dirs: np.ndarray,
    dni: np.ndarray,
    dhi: np.ndarray,
    reinhart_mf: int,
    residual_cap: float,
    max_dist_m: float,
) -> dict[str, np.ndarray]:
    """Pure-NumPy fallback for 1-bounce Lambertian exterior solar reflection."""
    n_pts = len(points)
    zeros = {
        "annual_kwh_m2": np.zeros((n_pts,), dtype=np.float64),
        "peak_w_m2": np.zeros((n_pts,), dtype=np.float64),
        "hit_fraction": np.zeros((n_pts,), dtype=np.float64),
    }
    if n_pts == 0 or len(occ_offsets) <= 1 or len(dni) == 0:
        return zeros

    tris, tri_poly_id, poly_centroids = _triangulate_with_poly_ids(
        occ_verts_flat, occ_offsets
    )
    if len(tris) == 0:
        return zeros

    dirs, _, omegas = build_reinhart_sky(reinhart_mf)
    unit_n, valid_n = _normalize_rows(normals)
    occ_unit_n, occ_valid_n = _normalize_rows(occ_normals)
    cap = max(1.0, float(residual_cap))
    n_hrs = len(dni)

    point_weights: list[tuple[dict[int, float], float, float]] = []
    hit_pids: set[int] = set()

    for k in range(n_pts):
        if not valid_n[k]:
            point_weights.append(({}, 1.0, 0.0))
            continue
        cos_k = dirs @ unit_n[k]
        keep = cos_k > 0.0
        if not np.any(keep):
            point_weights.append(({}, 1.0, 0.0))
            continue

        k_dirs = dirs[keep]
        k_geom = cos_k[keep] * omegas[keep] / math.pi
        orig = np.broadcast_to(points[k] + _NORMAL_NUDGE_M * unit_n[k], k_dirs.shape)
        hit_tids, _ = _closest_hit_batch(orig, k_dirs, tris, max_dist_m)

        denom_w = float(np.sum(k_geom))
        hit_mask = hit_tids >= 0
        if not np.any(hit_mask):
            point_weights.append(({}, 1.0, 0.0))
            continue

        sky_w = float(np.sum(k_geom[~hit_mask]))
        hit_w = float(np.sum(k_geom[hit_mask]))
        w_map: dict[int, float] = {}
        rho_num = 0.0
        for idx_hit in np.flatnonzero(hit_mask):
            pid = int(tri_poly_id[int(hit_tids[idx_hit])])
            rho = float(np.clip(occ_albedos[pid], 0.0, 1.0))
            gw = float(k_geom[idx_hit])
            w_map[pid] = w_map.get(pid, 0.0) + rho * gw
            rho_num += rho * gw
            hit_pids.add(pid)

        svf_k = float(np.clip(sky_w / denom_w, 0.0, 1.0)) if denom_w > 1e-12 else 1.0
        rho_bar = (rho_num / hit_w) if hit_w > 1e-12 else 0.0
        mult = min(cap, 1.0 / max(0.2, 1.0 - rho_bar * max(0.0, 1.0 - 2.0 * svf_k)))
        h_frac = float(np.clip(hit_w / denom_w, 0.0, 1.0)) if denom_w > 1e-12 else 0.0
        point_weights.append((w_map, mult, h_frac))

    poly_irr: dict[int, np.ndarray] = {}
    dhi_pos = np.maximum(0.0, dhi)
    sun_up = (dni > 0.0) & (sun_dirs[:, 2] > 0.0)

    for pid in sorted(hit_pids):
        if not occ_valid_n[pid]:
            poly_irr[pid] = np.zeros((n_hrs,), dtype=np.float64)
            continue
        no = occ_unit_n[pid]
        c_nudge = poly_centroids[pid] + _NORMAL_NUDGE_M * no
        cos_o = dirs @ no
        keep = cos_o > 0.0
        poly_svf = 0.0
        if np.any(keep):
            k_dirs = dirs[keep]
            k_w = cos_o[keep] * omegas[keep]
            orig = np.broadcast_to(c_nudge, k_dirs.shape)
            _, hit_t = _closest_hit_batch(orig, k_dirs, tris, 1.0e6)
            sky_den = float(np.sum(k_w))
            if sky_den > 1.0e-12:
                svf_val = np.sum(k_w[~np.isfinite(hit_t)]) / sky_den
                poly_svf = float(np.clip(svf_val, 0.0, 1.0))

        cos_s = sun_dirs @ no
        cand = sun_up & (cos_s > 0.0)
        e_dir = np.zeros((n_hrs,), dtype=np.float64)
        if np.any(cand):
            c_dirs = sun_dirs[cand]
            orig_s = np.broadcast_to(c_nudge, c_dirs.shape)
            _, s_hit = _closest_hit_batch(orig_s, c_dirs, tris, 1.0e6)
            unocc = ~np.isfinite(s_hit)
            e_dir[cand] = np.where(unocc, dni[cand] * cos_s[cand], 0.0)
        poly_irr[pid] = e_dir + dhi_pos * poly_svf

    annual = np.zeros((n_pts,), dtype=np.float64)
    peak = np.zeros((n_pts,), dtype=np.float64)
    hfrac = np.zeros((n_pts,), dtype=np.float64)
    for k, (w_map, mult, h_frac) in enumerate(point_weights):
        if not w_map:
            continue
        series = np.zeros((n_hrs,), dtype=np.float64)
        for pid, weight in w_map.items():
            series += (weight * mult) * poly_irr[pid]
        annual[k] = float(np.sum(series)) / 1000.0
        peak[k] = float(np.max(series))
        hfrac[k] = h_frac

    return {
        "annual_kwh_m2": annual,
        "peak_w_m2": peak,
        "hit_fraction": hfrac,
    }


def compute_wdr_obstruction(
    points: np.ndarray,
    normals: np.ndarray,
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
    *,
    max_dist_m: float = 250.0,
    use_rust: bool | None = None,
) -> dict[str, np.ndarray]:
    """Compute BS EN ISO 15927-3 upwind obstruction distances and O_k factors.

    Args:
        points: Query positions `[N, 3]` in metres.
        normals: Outward facade normals `[N, 3]`.
        occ_verts_flat: Flattened occluder polygon vertices `[V, 3]`.
        occ_offsets: CSR offsets `[P + 1]` into `occ_verts_flat`.
        max_dist_m: Search radius in metres (default 250.0 m).
        use_rust: Optional override forcing Rust (`True`) or NumPy (`False`).

    Returns:
        Dictionary with `obstruction_dist_m` and `obstruction_factor_o_k`.
    """
    pts = np.ascontiguousarray(points, dtype=np.float64)
    nrms = np.ascontiguousarray(normals, dtype=np.float64)
    o_verts = np.ascontiguousarray(occ_verts_flat, dtype=np.float64)
    o_off = np.ascontiguousarray(occ_offsets, dtype=np.uint32)
    cap = max(1.0, float(max_dist_m))

    run_rust, mode = _should_use_rust(use_rust)
    if run_rust:
        rust_mod = load_rust_module()
        if rust_mod is None or not hasattr(rust_mod, "shading_compute_wdr_obstruction"):
            if use_rust is True:
                raise RuntimeError(
                    "shading_compute_wdr_obstruction missing from openubem._rust"
                )
        else:
            dists, factors = rust_mod.shading_compute_wdr_obstruction(
                pts, nrms, o_verts, o_off, cap
            )
            rust_res = {
                "obstruction_dist_m": np.asarray(dists, dtype=np.float64),
                "obstruction_factor_o_k": np.asarray(factors, dtype=np.float64),
            }
            if use_rust is None and mode == "shadow":
                py_res = _compute_wdr_obstruction_numpy(pts, nrms, o_verts, o_off, cap)
                shadow_compare("shading.wdr_obstruction", py_res, rust_res, bucket="B3")
                return py_res
            return rust_res

    return _compute_wdr_obstruction_numpy(pts, nrms, o_verts, o_off, cap)


def _compute_wdr_obstruction_numpy(
    points: np.ndarray,
    normals: np.ndarray,
    occ_verts_flat: np.ndarray,
    occ_offsets: np.ndarray,
    max_dist_m: float,
) -> dict[str, np.ndarray]:
    """Pure-NumPy fallback for BS EN ISO 15927-3 upwind obstruction distances."""
    n_pts = len(points)
    if n_pts == 0:
        return {
            "obstruction_dist_m": np.zeros((0,), dtype=np.float64),
            "obstruction_factor_o_k": np.zeros((0,), dtype=np.float64),
        }

    tris, _, _ = _triangulate_with_poly_ids(occ_verts_flat, occ_offsets)
    unit_n, valid_n = _normalize_rows(normals)
    fan_angles = (math.radians(-20.0), 0.0, math.radians(20.0))
    dists = np.full((n_pts,), float(max_dist_m), dtype=np.float64)

    for i in range(n_pts):
        if not valid_n[i]:
            continue
        nu = unit_n[i]
        h2 = nu[0] * nu[0] + nu[1] * nu[1]
        if h2 < 1.0e-4:
            continue
        h_inv = 1.0 / math.sqrt(h2)
        hx = nu[0] * h_inv
        hy = nu[1] * h_inv
        orig = points[i] + _WDR_NUDGE_M * nu
        fan_dirs = np.array(
            [
                [
                    hx * math.cos(ang) - hy * math.sin(ang),
                    hx * math.sin(ang) + hy * math.cos(ang),
                    0.0,
                ]
                for ang in fan_angles
            ],
            dtype=np.float64,
        )
        origins = np.broadcast_to(orig, fan_dirs.shape)
        _, hit_t = _closest_hit_batch(origins, fan_dirs, tris, max_dist_m)
        finite_t = hit_t[np.isfinite(hit_t)]
        if finite_t.size > 0:
            dists[i] = float(min(max_dist_m, float(np.min(finite_t))))

    factors = iso15927_obstruction_factor(dists)
    return {
        "obstruction_dist_m": dists,
        "obstruction_factor_o_k": factors,
    }
