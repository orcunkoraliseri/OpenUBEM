"""Offline parity and physics tests for Wave 2 Rust comfort & ray-tracing kernels."""
from __future__ import annotations

import numpy as np
import pytest

from openubem.comfort.metrics import fanger_pmv_ppd, vtt_mould_index_batch
from openubem.microclimate.urban_raytrace import (
    build_reinhart_sky,
    compute_bre_vsc,
    compute_one_bounce_reflection,
    compute_wdr_obstruction,
    iso15927_obstruction_factor,
)


def _wall_polygon(
    x0: float, x1: float, y: float, z0: float, z1: float
) -> np.ndarray:
    """Create a vertical rectangular wall quad parallel to X-Z."""
    return np.array(
        [[x0, y, z0], [x1, y, z0], [x1, y, z1], [x0, y, z1]], dtype=np.float64
    )


def test_vtt_mould_rust_vs_numpy_exact_parity_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify bit-exact VTT parity across material classes, NaNs, and fallback."""
    rng = np.random.default_rng(7)
    n_hours, n_zones = 24 * 90, 12
    t_surf = rng.uniform(4.0, 26.0, size=(n_hours, n_zones))
    rh_surf = rng.uniform(45.0, 99.0, size=(n_hours, n_zones))
    t_surf[10:25, 3] = np.nan
    rh_surf[100:120, 5] = np.nan

    py_by_sens: dict[str, np.ndarray] = {}
    for sens in ("sensitive", "medium_resistant"):
        py_out = vtt_mould_index_batch(
            t_surf, rh_surf, sensitivity=sens, use_rust=False
        )
        rust_out = vtt_mould_index_batch(
            t_surf, rh_surf, sensitivity=sens, use_rust=True
        )
        assert float(np.max(np.abs(py_out - rust_out))) == 0.0
        py_by_sens[sens] = py_out

    monkeypatch.setenv("OPENUBEM_RUST_BACKEND", "off")
    off_out = vtt_mould_index_batch(t_surf, rh_surf, sensitivity="sensitive")
    assert float(np.max(np.abs(off_out - py_by_sens["sensitive"]))) == 0.0

    monkeypatch.setenv("OPENUBEM_RUST_BACKEND", "on")
    auto_out = vtt_mould_index_batch(
        t_surf, rh_surf, sensitivity="sensitive", device="auto"
    )
    assert float(np.max(np.abs(auto_out - py_by_sens["sensitive"]))) == 0.0


def test_fanger_pmv_ppd_rust_vs_numpy_parity() -> None:
    """Verify Rust vs NumPy Fanger PMV/PPD parity on 2D arrays and scalars."""
    rng = np.random.default_rng(19)
    ta = rng.uniform(17.0, 29.0, size=(365, 24))
    tr = ta + rng.uniform(-1.5, 1.5, size=(365, 24))
    rh = rng.uniform(25.0, 85.0, size=(365, 24))
    met = rng.uniform(58.15, 80.0, size=(365, 24))
    clo = rng.uniform(0.4, 1.1, size=(365, 24))

    pmv_py, ppd_py = fanger_pmv_ppd(ta, tr, rh, met, clo, use_rust=False)
    pmv_rs, ppd_rs = fanger_pmv_ppd(ta, tr, rh, met, clo, use_rust=True)
    assert pmv_rs.shape == (365, 24)
    assert ppd_rs.shape == (365, 24)
    assert float(np.max(np.abs(pmv_py - pmv_rs))) < 1.0e-12
    assert float(np.max(np.abs(ppd_py - ppd_rs))) < 1.0e-10

    s_pmv_py, s_ppd_py = fanger_pmv_ppd(22.0, 22.0, 50.0, 69.78, 0.5, use_rust=False)
    s_pmv_rs, s_ppd_rs = fanger_pmv_ppd(22.0, 22.0, 50.0, 69.78, 0.5, use_rust=True)
    assert abs(float(s_pmv_py) - float(s_pmv_rs)) < 1.0e-12
    assert abs(float(s_ppd_py) - float(s_ppd_rs)) < 1.0e-10


def test_bre_vsc_analytical_and_rust_python_parity() -> None:
    """Verify BRE BR 209 VSC open sky (39.62% wall, 100% roof) and canyon reduction."""
    dirs, _, omegas = build_reinhart_sky(4)
    assert len(dirs) == 2305
    assert abs(float(np.sum(omegas)) - 2.0 * np.pi) < 1.0e-12

    pts = np.array([[0.0, 0.0, 2.0], [0.0, 0.0, 5.0]], dtype=np.float64)
    nrms = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    empty_v = np.zeros((0, 3), dtype=np.float64)
    empty_o = np.array([0], dtype=np.uint32)

    open_py = compute_bre_vsc(
        pts, nrms, empty_v, empty_o, reinhart_mf=4, use_rust=False
    )
    open_rs = compute_bre_vsc(pts, nrms, empty_v, empty_o, reinhart_mf=4, use_rust=True)
    assert abs(float(open_rs[0]) - 39.62) < 0.15
    assert abs(float(open_rs[1]) - 100.0) < 0.01
    assert float(np.max(np.abs(open_py - open_rs))) < 1.0e-6

    occ_v = _wall_polygon(-20.0, 20.0, -5.0, 0.0, 20.0)
    occ_o = np.array([0, 4], dtype=np.uint32)
    canyon_py = compute_bre_vsc(pts, nrms, occ_v, occ_o, reinhart_mf=4, use_rust=False)
    canyon_rs = compute_bre_vsc(pts, nrms, occ_v, occ_o, reinhart_mf=4, use_rust=True)
    assert float(canyon_rs[0]) < 39.6
    assert float(np.max(np.abs(canyon_py - canyon_rs))) < 1.0e-6


def test_one_bounce_reflection_albedo_scaling_and_parity() -> None:
    """Verify open sky gives 0, facing sunlit wall reflects & scales with albedo."""
    pts = np.array([[0.0, 0.0, 2.0]], dtype=np.float64)
    nrms = np.array([[0.0, -1.0, 0.0]], dtype=np.float64)
    occ_v = _wall_polygon(-10.0, 10.0, -6.0, 0.0, 12.0)
    occ_o = np.array([0, 4], dtype=np.uint32)
    occ_nrms = np.array([[0.0, 1.0, 0.0]], dtype=np.float64)
    sun_dirs = np.tile([0.0, 0.6, 0.8], (120, 1))
    dni = np.full(120, 650.0, dtype=np.float64)
    dhi = np.full(120, 90.0, dtype=np.float64)

    open_res = compute_one_bounce_reflection(
        pts,
        nrms,
        np.zeros((0, 3), dtype=np.float64),
        np.array([0], dtype=np.uint32),
        np.zeros((0,), dtype=np.float64),
        np.zeros((0, 3), dtype=np.float64),
        sun_dirs,
        dni,
        dhi,
        use_rust=True,
    )
    assert float(open_res["annual_kwh_m2"][0]) == 0.0

    r_low = compute_one_bounce_reflection(
        pts,
        nrms,
        occ_v,
        occ_o,
        np.array([0.2]),
        occ_nrms,
        sun_dirs,
        dni,
        dhi,
        residual_cap=1.0,
        use_rust=True,
    )
    r_high = compute_one_bounce_reflection(
        pts,
        nrms,
        occ_v,
        occ_o,
        np.array([0.4]),
        occ_nrms,
        sun_dirs,
        dni,
        dhi,
        residual_cap=1.0,
        use_rust=True,
    )
    r_py = compute_one_bounce_reflection(
        pts,
        nrms,
        occ_v,
        occ_o,
        np.array([0.4]),
        occ_nrms,
        sun_dirs,
        dni,
        dhi,
        residual_cap=1.0,
        use_rust=False,
    )
    assert float(r_low["annual_kwh_m2"][0]) > 0.0
    ratio = float(r_high["annual_kwh_m2"][0]) / float(r_low["annual_kwh_m2"][0])
    assert abs(ratio - 2.0) < 1.0e-7
    for key in ("annual_kwh_m2", "peak_w_m2", "hit_fraction"):
        assert float(np.max(np.abs(r_high[key] - r_py[key]))) < 1.0e-6


def test_wdr_obstruction_table2_and_rust_python_parity() -> None:
    """Verify ISO 15927-3 upwind distance, shelter factor O_k, roof, and parity."""
    assert abs(float(iso15927_obstruction_factor(2.0)) - 0.20) < 1.0e-12
    assert abs(float(iso15927_obstruction_factor(200.0)) - 1.00) < 1.0e-12

    pts = np.array([[0.0, 0.0, 2.0], [0.0, 0.0, 8.0]], dtype=np.float64)
    nrms = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    empty_v = np.zeros((0, 3), dtype=np.float64)
    empty_o = np.array([0], dtype=np.uint32)

    open_rs = compute_wdr_obstruction(pts, nrms, empty_v, empty_o, use_rust=True)
    assert float(open_rs["obstruction_dist_m"][0]) == 250.0
    assert float(open_rs["obstruction_factor_o_k"][0]) == 1.0

    occ_v = _wall_polygon(-20.0, 20.0, -10.0, 0.0, 12.0)
    occ_o = np.array([0, 4], dtype=np.uint32)
    wall_py = compute_wdr_obstruction(pts, nrms, occ_v, occ_o, use_rust=False)
    wall_rs = compute_wdr_obstruction(pts, nrms, occ_v, occ_o, use_rust=True)
    assert abs(float(wall_rs["obstruction_dist_m"][0]) - 9.85) < 0.05
    assert 0.30 < float(wall_rs["obstruction_factor_o_k"][0]) < 0.40
    assert float(wall_rs["obstruction_dist_m"][1]) == 250.0
    assert float(wall_rs["obstruction_factor_o_k"][1]) == 1.0
    for key in ("obstruction_dist_m", "obstruction_factor_o_k"):
        assert float(np.max(np.abs(wall_rs[key] - wall_py[key]))) < 1.0e-6
