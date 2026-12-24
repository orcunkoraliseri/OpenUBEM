"""Surrogate-assisted Sobol UQ, representative weeks, paired CRN, and Shapley.

Implements:
- EPW-only 5-week stratified representative week selection with 10-day lead-in.
- Sparse Polynomial Chaos Expansion (degree-2 Legendre + LassoCV).
- Detrended ARD Matern-5/2 Gaussian Process surrogate with Q^2 validation gate.
- Kolmogorov-Smirnov PAWN sensitivity fallback when surrogate Q^2 < threshold.
- Owen-scrambled QMC Jansen/Saltelli Sobol indices (NumPy CPU and CUDA GPU).
- Paired Common Random Numbers (CRN) dominance & quantile comparison.
- Exact 2^K Shapley attribution and interaction ratio R_int.
- Out-of-sample true-range coverage (PICP_90 & sharpness).
"""
from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp, qmc
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
from sklearn.linear_model import LassoCV, Ridge
from sklearn.model_selection import KFold

from openubem.comfort.metrics import _resolve_device


def _q2_score(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute predictive R^2 / Q^2 without external leakage."""
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)
    mask = np.isfinite(yt) & np.isfinite(yp)
    if int(np.sum(mask)) < 3:
        return float("nan")
    yt = yt[mask]
    yp = yp[mask]
    ss_tot = float(np.sum((yt - np.mean(yt)) ** 2))
    if ss_tot <= 1e-12:
        return 1.0 if float(np.sum((yt - yp) ** 2)) <= 1e-12 else 0.0
    return float(1.0 - np.sum((yt - yp) ** 2) / ss_tot)


def _pam_medoid_1d(feats_std: np.ndarray, indices: np.ndarray) -> int:
    """Return index of the Partitioning Around Medoids representative."""
    if len(indices) == 0:
        raise ValueError("Cannot compute medoid of empty index set")
    if len(indices) == 1:
        return int(indices[0])
    sub = feats_std[indices]
    d2 = np.sum((sub[:, None, :] - sub[None, :, :]) ** 2, axis=2)
    return int(indices[int(np.argmin(d2.sum(axis=1)))])


def select_representative_weeks(
    epw_df: pd.DataFrame,
    lead_in_days: int = 10,
) -> dict[str, Any]:
    """Select 5 stratified representative weeks from an 8,760-hour EPW DataFrame.

    Args:
        epw_df: Hourly weather DataFrame with at least 8,736 rows and columns
            month, day, dry_bulb_c, relative_humidity_pct,
            global_horizontal_wm2, wind_speed_ms.
        lead_in_days: Pre-conditioning lead-in days recorded before each slice.

    Returns:
        Dictionary containing medoid week indices, labels, date ranges,
        weights_52 summing to 52, year_weights scaled to 8760h, lead-in spans,
        and heating degree-day scaling factor.
    """
    if len(epw_df) < 52 * 168:
        raise ValueError(
            f"epw_df must contain at least 8736 hourly rows; got {len(epw_df)}"
        )

    df = epw_df.iloc[: 52 * 168].reset_index(drop=True)
    months = df["month"].to_numpy(dtype=np.int32)
    days = df["day"].to_numpy(dtype=np.int32)
    t_out = df["dry_bulb_c"].to_numpy(dtype=np.float64)
    rh_out = df["relative_humidity_pct"].to_numpy(dtype=np.float64)
    ghi = df["global_horizontal_wm2"].to_numpy(dtype=np.float64)
    ws = df["wind_speed_ms"].to_numpy(dtype=np.float64)

    n_weeks = 52
    feats = np.zeros((n_weeks, 10), dtype=np.float64)
    dom_months = np.zeros(n_weeks, dtype=np.int32)
    hdd155 = np.zeros(n_weeks, dtype=np.float64)
    cdd16 = np.zeros(n_weeks, dtype=np.float64)
    sum_ghi = np.zeros(n_weeks, dtype=np.float64)
    dates: list[str] = []

    for w in range(n_weeks):
        a, b = w * 168, (w + 1) * 168
        tw = t_out[a:b]
        t_daily = tw.reshape(7, 24)
        daily_mean = t_daily.mean(axis=1)
        diurnal = float(np.mean(t_daily.max(axis=1) - t_daily.min(axis=1)))
        hdd_w = float(np.sum(np.maximum(0.0, 15.5 - daily_mean)))
        cdd_w = float(np.sum(np.maximum(0.0, daily_mean - 16.0)))
        ghi_w = float(np.sum(ghi[a:b])) / 1000.0
        feats[w, :] = [
            float(np.mean(tw)),
            diurnal,
            float(np.min(tw)),
            float(np.max(tw)),
            ghi_w,
            float(np.max(ghi[a:b])),
            float(np.mean(rh_out[a:b])),
            float(np.mean(ws[a:b])),
            hdd_w,
            cdd_w,
        ]
        dom_months[w] = int(np.bincount(months[a:b]).argmax())
        hdd155[w] = hdd_w
        cdd16[w] = cdd_w
        sum_ghi[w] = ghi_w
        dates.append(
            f"{months[a]:02d}-{days[a]:02d}..{months[b - 1]:02d}-{days[b - 1]:02d}"
        )

    mu = feats.mean(axis=0)
    sd = np.where(feats.std(axis=0) > 1e-9, feats.std(axis=0), 1.0)
    feats_std = (feats - mu) / sd

    win_idx = np.where(np.isin(dom_months, (1, 2, 3, 11, 12)))[0]
    if win_idx.size == 0:
        win_idx = np.argsort(feats[:, 0])[:16]
    oct_idx = np.where(dom_months == 10)[0]
    sum_idx = np.where(np.isin(dom_months, (5, 6, 7, 8, 9)))[0]
    core_sum_idx = np.where(np.isin(dom_months, (6, 7, 8)))[0]

    w_cold = int(win_idx[int(np.argmax(hdd155[win_idx]))])
    hdd_med = float(np.median(hdd155[win_idx]))
    mild_pool = win_idx[hdd155[win_idx] <= hdd_med]
    if mild_pool.size > 1 and np.any(mild_pool != w_cold):
        mild_pool = mild_pool[mild_pool != w_cold]
    w_mild = _pam_medoid_1d(feats_std, mild_pool)

    shoulder_pool = oct_idx if oct_idx.size else np.where(dom_months == 4)[0]
    if shoulder_pool.size == 0:
        shoulder_pool = np.arange(n_weeks)
    w_aut = int(shoulder_pool[int(np.argmax(feats_std[shoulder_pool, 6]))])

    t_span = max(1.0, float(np.ptp(feats[sum_idx, 0])))
    sum_score = (
        (cdd16[sum_idx] / max(1.0, float(np.max(cdd16[sum_idx]))))
        + (feats[sum_idx, 0] - float(np.min(feats[sum_idx, 0]))) / t_span
        + 0.5 * (sum_ghi[sum_idx] / max(1.0, float(np.max(sum_ghi[sum_idx]))))
    )
    w_sum_pk = int(sum_idx[int(np.argmax(sum_score))])
    core_pool = core_sum_idx[core_sum_idx != w_sum_pk]
    if core_pool.size == 0:
        core_pool = sum_idx[sum_idx != w_sum_pk]
    w_sum_typ = _pam_medoid_1d(feats_std, core_pool)

    medoids = [w_cold, w_mild, w_aut, w_sum_typ, w_sum_pk]
    labels = [
        "winter_cold",
        "winter_mild",
        "shoulder_max_rh",
        "summer_medoid",
        "summer_peak",
    ]

    weights_52 = np.zeros(5, dtype=np.float64)
    for w in range(n_weeks):
        if w in win_idx:
            d0 = float(np.sum((feats_std[w] - feats_std[w_cold]) ** 2))
            d1 = float(np.sum((feats_std[w] - feats_std[w_mild]) ** 2))
            cluster = 0 if d0 <= d1 else 1
        elif dom_months[w] in (4, 10):
            cluster = 2
        else:
            d3 = float(np.sum((feats_std[w] - feats_std[w_sum_typ]) ** 2))
            d4 = float(np.sum((feats_std[w] - feats_std[w_sum_pk]) ** 2))
            cluster = 3 if d3 <= d4 else 4
        weights_52[cluster] += 1.0

    year_scale = 8760.0 / (52.0 * 168.0)
    year_weights = weights_52 * year_scale
    lead_spans = [
        (max(0, w * 168 - lead_in_days * 24), (w + 1) * 168) for w in medoids
    ]

    return {
        "medoids": medoids,
        "labels": labels,
        "dates": [dates[w] for w in medoids],
        "weights_52": [int(x) for x in weights_52.tolist()],
        "year_weights": [round(float(x), 6) for x in year_weights.tolist()],
        "lead_in_hours": [list(pair) for pair in lead_spans],
        "lead_in_days": int(lead_in_days),
    }


def _build_legendre_degree2_basis(
    x_unit: np.ndarray,
) -> tuple[np.ndarray, list[tuple[int, int, str]]]:
    """Construct degree-2 orthonormal Legendre basis on [0, 1]^k."""
    x = np.asarray(x_unit, dtype=np.float64)
    n, k = x.shape
    z = 2.0 * x - 1.0
    l1 = math.sqrt(3.0) * z
    l2 = math.sqrt(5.0) * 0.5 * (3.0 * (z ** 2) - 1.0)

    cols: list[np.ndarray] = []
    specs: list[tuple[int, int, str]] = []
    for i in range(k):
        cols.append(l1[:, i])
        specs.append((i, -1, "l1"))
    for i in range(k):
        cols.append(l2[:, i])
        specs.append((i, -1, "l2"))
    for i in range(k):
        for j in range(i + 1, k):
            cols.append(l1[:, i] * l1[:, j])
            specs.append((i, j, "cross"))
    if not cols:
        return np.zeros((n, 0), dtype=np.float64), specs
    return np.column_stack(cols), specs


class SparsePCEModel:
    """Degree-2 Legendre Polynomial Chaos Expansion fitted with LassoCV."""

    def __init__(
        self,
        k: int,
        log_transform: bool = False,
        seed: int = 42,
        cv_folds: int = 5,
    ) -> None:
        self.k = int(k)
        self.log_transform = bool(log_transform)
        self.seed = int(seed)
        self.cv_folds = int(cv_folds)
        self.intercept_: float = 0.0
        self.weights_: np.ndarray = np.array([], dtype=np.float64)
        self.term_specs_: list[tuple[int, int, str]] = []
        self.q2_cv: float = float("nan")

    def fit(self, x_unit: np.ndarray, y: np.ndarray) -> "SparsePCEModel":
        """Fit sparse PCE model and compute out-of-fold Q^2 score."""
        x = np.asarray(x_unit, dtype=np.float64)
        y_raw = np.asarray(y, dtype=np.float64).reshape(-1)
        phi, specs = _build_legendre_degree2_basis(x)
        self.term_specs_ = specs

        y_tf = np.log1p(np.maximum(0.0, y_raw)) if self.log_transform else y_raw
        n_splits = max(2, min(self.cv_folds, len(y_raw)))
        kf = KFold(n_splits=n_splits, shuffle=True, random_state=self.seed)

        oof_pred = np.empty_like(y_raw)
        for tr_idx, va_idx in kf.split(phi):
            model = LassoCV(
                cv=max(2, min(5, len(tr_idx))),
                random_state=self.seed,
                max_iter=5000,
            )
            model.fit(phi[tr_idx], y_tf[tr_idx])
            p_va = model.predict(phi[va_idx])
            oof_pred[va_idx] = (
                np.expm1(np.clip(p_va, -20.0, 20.0)) if self.log_transform else p_va
            )

        full = LassoCV(
            cv=max(2, min(5, len(y_raw))),
            random_state=self.seed,
            max_iter=5000,
        )
        full.fit(phi, y_tf)
        self.intercept_ = float(full.intercept_)
        self.weights_ = np.asarray(full.coef_, dtype=np.float64)
        self.q2_cv = _q2_score(y_raw, oof_pred)
        return self

    def predict(self, x_unit: np.ndarray) -> np.ndarray:
        """Evaluate fitted PCE surrogate on unit-cube samples."""
        phi, _ = _build_legendre_degree2_basis(x_unit)
        pred = self.intercept_ + phi @ self.weights_
        if self.log_transform:
            return np.expm1(np.clip(pred, -20.0, 20.0))
        return pred


class DetrendedARDGPModel:
    """Ridge-detrended ARD Matern-5/2 Gaussian Process surrogate."""

    def __init__(
        self,
        k: int,
        log_transform: bool = False,
        seed: int = 42,
        cv_folds: int = 5,
    ) -> None:
        self.k = int(k)
        self.log_transform = bool(log_transform)
        self.seed = int(seed)
        self.cv_folds = int(cv_folds)
        self.trend: Ridge | None = None
        self.gp: GaussianProcessRegressor | None = None
        self.q2_cv: float = float("nan")

    def _fit_single(
        self, x_tr: np.ndarray, y_tr: np.ndarray
    ) -> tuple[Ridge, GaussianProcessRegressor]:
        trend = Ridge(alpha=1.0)
        trend.fit(x_tr, y_tr)
        resid = y_tr - trend.predict(x_tr)
        kernel = ConstantKernel(1.0, (1e-4, 1e4)) * Matern(
            length_scale=np.ones(self.k),
            length_scale_bounds=(0.05, 50.0),
            nu=2.5,
        ) + WhiteKernel(noise_level=1e-4, noise_level_bounds=(1e-8, 1.0))
        gp = GaussianProcessRegressor(
            kernel=kernel,
            random_state=self.seed,
            n_restarts_optimizer=1,
            normalize_y=True,
        )
        gp.fit(x_tr, resid)
        return trend, gp

    def fit(self, x_unit: np.ndarray, y: np.ndarray) -> "DetrendedARDGPModel":
        """Fit detrended ARD GP and compute cross-validated Q^2."""
        x = np.asarray(x_unit, dtype=np.float64)
        y_raw = np.asarray(y, dtype=np.float64).reshape(-1)
        y_tf = np.log1p(np.maximum(0.0, y_raw)) if self.log_transform else y_raw

        n_splits = max(2, min(self.cv_folds, len(y_raw)))
        kf = KFold(n_splits=n_splits, shuffle=True, random_state=self.seed)
        oof = np.empty_like(y_raw)
        for tr_idx, va_idx in kf.split(x):
            tr_m, gp_m = self._fit_single(x[tr_idx], y_tf[tr_idx])
            pred_va = tr_m.predict(x[va_idx]) + gp_m.predict(x[va_idx])
            oof[va_idx] = (
                np.expm1(np.clip(pred_va, -20.0, 20.0))
                if self.log_transform
                else pred_va
            )

        self.trend, self.gp = self._fit_single(x, y_tf)
        self.q2_cv = _q2_score(y_raw, oof)
        return self

    def predict(self, x_unit: np.ndarray) -> np.ndarray:
        """Predict mean response on unit-cube samples."""
        if self.trend is None or self.gp is None:
            raise RuntimeError("Model must be fitted before predict()")
        x = np.asarray(x_unit, dtype=np.float64)
        pred = self.trend.predict(x) + self.gp.predict(x)
        if self.log_transform:
            return np.expm1(np.clip(pred, -20.0, 20.0))
        return pred


def pawn_sensitivity(
    x_unit: np.ndarray,
    y: np.ndarray,
    n_slices: int = 10,
) -> np.ndarray:
    """Compute distribution-based PAWN sensitivity indices via 2-sample KS stats.

    Args:
        x_unit: Unit-cube input array of shape [n_samples, k].
        y: Scalar output array of length n_samples.
        n_slices: Number of conditioning quantile slices per input.

    Returns:
        1D NumPy array of median KS statistics per parameter.
    """
    x = np.asarray(x_unit, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64).reshape(-1)
    n, k = x.shape
    eff_slices = max(2, min(int(n_slices), max(2, n // 5)))
    scores = np.zeros(k, dtype=np.float64)

    for j in range(k):
        edges = np.quantile(x[:, j], np.linspace(0.0, 1.0, eff_slices + 1))
        ks_vals: list[float] = []
        for s in range(eff_slices):
            if s == eff_slices - 1:
                mask = (x[:, j] >= edges[s]) & (x[:, j] <= edges[s + 1])
            else:
                mask = (x[:, j] >= edges[s]) & (x[:, j] < edges[s + 1])
            if int(np.sum(mask)) >= 2:
                stat = ks_2samp(y_arr, y_arr[mask]).statistic
                ks_vals.append(float(stat))
        scores[j] = float(np.median(ks_vals)) if ks_vals else 0.0
    return scores


class BlendedSurrogate:
    """Blended PCE + ARD GP surrogate with Q^2 validation gate and PAWN fallback."""

    def __init__(
        self,
        k: int,
        q2_threshold: float = 0.95,
        log_transform: bool = False,
        seed: int = 42,
    ) -> None:
        self.k = int(k)
        self.q2_threshold = float(q2_threshold)
        self.pce = SparsePCEModel(k=k, log_transform=log_transform, seed=seed)
        self.gp = DetrendedARDGPModel(k=k, log_transform=log_transform, seed=seed)
        self.w_pce: float = 0.5
        self.w_gp: float = 0.5
        self.q2_best: float = float("nan")
        self.method: str = "unfitted"
        self.pawn_scores: np.ndarray | None = None

    def fit(self, x_unit: np.ndarray, y: np.ndarray) -> "BlendedSurrogate":
        """Fit PCE and ARD GP, evaluate Q^2 gate, and prepare PAWN if gated."""
        x = np.asarray(x_unit, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.float64).reshape(-1)
        self.pce.fit(x, y_arr)
        self.gp.fit(x, y_arr)

        qp = max(0.0, float(self.pce.q2_cv)) if np.isfinite(self.pce.q2_cv) else 0.0
        qg = max(0.0, float(self.gp.q2_cv)) if np.isfinite(self.gp.q2_cv) else 0.0
        if qp + qg <= 1e-12:
            self.w_pce, self.w_gp = 0.5, 0.5
        else:
            self.w_pce = qp / (qp + qg)
            self.w_gp = qg / (qp + qg)

        self.q2_best = max(
            float(self.pce.q2_cv) if np.isfinite(self.pce.q2_cv) else -1.0,
            float(self.gp.q2_cv) if np.isfinite(self.gp.q2_cv) else -1.0,
        )
        if self.q2_best >= self.q2_threshold:
            self.method = "surrogate"
        else:
            self.method = "pawn_fallback"
            self.pawn_scores = pawn_sensitivity(x, y_arr)
        return self

    def predict(self, x_unit: np.ndarray) -> np.ndarray:
        """Predict blended surrogate mean response."""
        return self.w_pce * self.pce.predict(x_unit) + self.w_gp * self.gp.predict(
            x_unit
        )


def jansen_sobol(
    predictor: Callable[[np.ndarray], np.ndarray],
    k: int,
    m_qmc: int = 4096,
    seed: int = 42,
    device: str = "cpu",
) -> tuple[np.ndarray, np.ndarray]:
    """Estimate first-order S1 and total-order ST Sobol indices (Jansen 1999).

    Args:
        predictor: Callable accepting [n, k] unit-cube samples and returning [n].
        k: Input dimension.
        m_qmc: Base QMC Sobol sample size (rounded up to next power of 2 if needed).
        seed: Random seed for Owen-scrambled Sobol sequence.
        device: Reserved compute device ('cpu', 'cuda', 'mps', or 'auto').

    Returns:
        Tuple (s1, st) of 1D float64 arrays of length k.
    """
    _ = _resolve_device(device)
    pow2 = int(math.ceil(math.log2(max(8, int(m_qmc)))))
    ab = qmc.Sobol(d=2 * k, scramble=True, seed=seed).random_base2(pow2)
    a_mat = ab[:, :k]
    b_mat = ab[:, k:]

    y_a = np.asarray(predictor(a_mat), dtype=np.float64).reshape(-1)
    y_b = np.asarray(predictor(b_mat), dtype=np.float64).reshape(-1)
    var_y = float(np.var(np.concatenate([y_a, y_b])))
    if var_y <= 1e-18:
        return np.zeros(k, dtype=np.float64), np.zeros(k, dtype=np.float64)

    s1 = np.zeros(k, dtype=np.float64)
    st = np.zeros(k, dtype=np.float64)
    for j in range(k):
        ab_j = a_mat.copy()
        ab_j[:, j] = b_mat[:, j]
        y_ab = np.asarray(predictor(ab_j), dtype=np.float64).reshape(-1)
        s1[j] = 1.0 - float(np.mean((y_b - y_ab) ** 2)) / (2.0 * var_y)
        st[j] = float(np.mean((y_a - y_ab) ** 2)) / (2.0 * var_y)

    return np.clip(s1, 0.0, 1.0), np.clip(st, 0.0, 1.0)


def jansen_sobol_linear_pce_gpu(
    intercept: float,
    weights: np.ndarray,
    term_specs: list[tuple[int, int, str]],
    k: int,
    m_qmc: int = 4096,
    seed: int = 42,
    device: str = "auto",
) -> tuple[np.ndarray, np.ndarray]:
    """Compute Jansen/Saltelli Sobol indices for a degree-2 Legendre PCE on GPU/CPU.

    Args:
        intercept: Fitted PCE intercept scalar.
        weights: 1D coefficient vector aligned with term_specs.
        term_specs: List of (idx_i, idx_j, kind) term tuples from SparsePCEModel.
        k: Input dimension.
        m_qmc: Base QMC Sobol sample size.
        seed: Random seed for Owen-scrambled Sobol sequence.
        device: Compute backend ('cpu', 'cuda', 'mps', or 'auto').

    Returns:
        Tuple (s1, st) of 1D float64 arrays of length k.
    """
    resolved = _resolve_device(device)
    pow2 = int(math.ceil(math.log2(max(8, int(m_qmc)))))
    ab = qmc.Sobol(d=2 * k, scramble=True, seed=seed).random_base2(pow2)
    a_np = ab[:, :k]
    b_np = ab[:, k:]

    if resolved == "cpu":
        w_np = np.asarray(weights, dtype=np.float64)

        def _eval_np(x_u: np.ndarray) -> np.ndarray:
            phi, _ = _build_legendre_degree2_basis(x_u)
            return float(intercept) + phi @ w_np

        return jansen_sobol(_eval_np, k=k, m_qmc=m_qmc, seed=seed, device="cpu")

    import torch

    dtype = torch.float32 if resolved == "mps" else torch.float64
    dev = torch.device(resolved)
    w_t = torch.as_tensor(weights, dtype=dtype, device=dev)
    b0 = torch.tensor(float(intercept), dtype=dtype, device=dev)
    a_t = torch.as_tensor(a_np, dtype=dtype, device=dev)
    b_t = torch.as_tensor(b_np, dtype=dtype, device=dev)

    l1_idx = [idx for idx, (_, _, kind) in enumerate(term_specs) if kind == "l1"]
    l2_idx = [idx for idx, (_, _, kind) in enumerate(term_specs) if kind == "l2"]
    cr_pairs = [
        (idx, ti, tj)
        for idx, (ti, tj, kind) in enumerate(term_specs)
        if kind == "cross"
    ]
    w_l1 = w_t[l1_idx] if l1_idx else None
    w_l2 = w_t[l2_idx] if l2_idx else None
    cr_i = [p[1] for p in cr_pairs]
    cr_j = [p[2] for p in cr_pairs]
    w_cr = w_t[[p[0] for p in cr_pairs]] if cr_pairs else None
    c1 = math.sqrt(3.0)
    c2 = math.sqrt(5.0) * 0.5

    def _eval_torch(x_t: "torch.Tensor") -> "torch.Tensor":
        z = 2.0 * x_t - 1.0
        l1 = c1 * z
        l2 = c2 * (3.0 * (z * z) - 1.0)
        out = b0.expand(x_t.shape[0]).clone()
        if w_l1 is not None:
            out = out + l1 @ w_l1
        if w_l2 is not None:
            out = out + l2 @ w_l2
        if w_cr is not None:
            out = out + (l1[:, cr_i] * l1[:, cr_j]) @ w_cr
        return out

    y_a = _eval_torch(a_t)
    y_b = _eval_torch(b_t)
    var_y = float(torch.var(torch.cat([y_a, y_b]), unbiased=False).item())
    if var_y <= 1e-18:
        return np.zeros(k, dtype=np.float64), np.zeros(k, dtype=np.float64)

    s1 = np.zeros(k, dtype=np.float64)
    st = np.zeros(k, dtype=np.float64)
    for j in range(k):
        ab_j = a_t.clone()
        ab_j[:, j] = b_t[:, j]
        y_ab = _eval_torch(ab_j)
        s1[j] = 1.0 - float(torch.mean((y_b - y_ab) ** 2).item()) / (2.0 * var_y)
        st[j] = float(torch.mean((y_a - y_ab) ** 2).item()) / (2.0 * var_y)

    return np.clip(s1, 0.0, 1.0), np.clip(st, 0.0, 1.0)


def paired_crn_compare(
    samples_by_variant: dict[str, np.ndarray],
    baseline_key: str,
    lower_is_better: bool = True,
) -> dict[str, Any]:
    """Compare retrofit variants across identical Paired Common Random Numbers.

    Args:
        samples_by_variant: Mapping of variant name to 1D array of aligned
            paired-row outcomes of identical length N.
        baseline_key: Key in samples_by_variant used as the reference comparator.
        lower_is_better: Whether smaller values represent improvement.

    Returns:
        Dictionary containing per-variant percentiles, paired differences against
        baseline_key, and pairwise dominance probabilities P(A beats B).
    """
    if baseline_key not in samples_by_variant:
        raise KeyError(f"baseline_key {baseline_key!r} missing from variants")

    arrays = {
        key: np.asarray(val, dtype=np.float64).reshape(-1)
        for key, val in samples_by_variant.items()
    }
    lengths = {len(v) for v in arrays.values()}
    if len(lengths) != 1 or 0 in lengths:
        raise ValueError("All variants must have equal non-zero sample lengths")

    base = arrays[baseline_key]
    summary: dict[str, dict[str, float]] = {}
    for name, vals in arrays.items():
        pct = np.percentile(vals, [5.0, 25.0, 50.0, 75.0, 95.0])
        delta = vals - base
        d_pct = np.percentile(delta, [5.0, 50.0, 95.0])
        beats_base = (
            float(np.mean(vals < base))
            if lower_is_better
            else float(np.mean(vals > base))
        )
        summary[name] = {
            "p05": float(pct[0]),
            "p25": float(pct[1]),
            "p50": float(pct[2]),
            "p75": float(pct[3]),
            "p95": float(pct[4]),
            "delta_vs_base_p05": float(d_pct[0]),
            "delta_vs_base_p50": float(d_pct[1]),
            "delta_vs_base_p95": float(d_pct[2]),
            "prob_beats_base": beats_base,
        }

    names = list(arrays.keys())
    dominance: dict[str, dict[str, float]] = {}
    for a_name in names:
        dominance[a_name] = {}
        va = arrays[a_name]
        for b_name in names:
            vb = arrays[b_name]
            if a_name == b_name:
                dominance[a_name][b_name] = 0.0
            else:
                prob = (
                    float(np.mean(va < vb))
                    if lower_is_better
                    else float(np.mean(va > vb))
                )
                dominance[a_name][b_name] = prob

    return {
        "baseline": baseline_key,
        "n_samples": int(next(iter(lengths))),
        "lower_is_better": bool(lower_is_better),
        "variants": summary,
        "pairwise_dominance": dominance,
    }


def shapley_attribution(
    coalition_values: dict[frozenset[str], float],
    measure_names: list[str],
) -> dict[str, Any]:
    """Compute exact 2^K Shapley attribution and interaction ratio R_int.

    Args:
        coalition_values: Mapping from frozenset of measure names to coalition
            metric value (must cover all 2^K subsets of measure_names).
        measure_names: Ordered list of individual measure identifiers.

    Returns:
        Dictionary with Shapley values phi per measure (on savings = base - val),
        combined saving, sum of single savings, additivity_error, and
        interaction_ratio R_int.
    """
    k = len(measure_names)
    if k == 0:
        raise ValueError("measure_names must not be empty")
    empty_key = frozenset()
    full_key = frozenset(measure_names)
    if empty_key not in coalition_values or full_key not in coalition_values:
        raise KeyError("coalition_values must include empty and full subsets")

    base_val = float(coalition_values[empty_key])
    phi: dict[str, float] = {}
    k_fact = math.factorial(k)

    for j_name in measure_names:
        others = [m for m in measure_names if m != j_name]
        acc = 0.0
        for mask_int in range(1 << (k - 1)):
            subset = frozenset(
                others[bit] for bit in range(k - 1) if (mask_int >> bit) & 1
            )
            with_j = subset | {j_name}
            if subset not in coalition_values or with_j not in coalition_values:
                raise KeyError(f"Missing coalition subset {subset!r} or {with_j!r}")
            s_len = len(subset)
            weight = (math.factorial(s_len) * math.factorial(k - s_len - 1)) / k_fact
            saving_with = base_val - float(coalition_values[with_j])
            saving_without = base_val - float(coalition_values[subset])
            acc += weight * (saving_with - saving_without)
        phi[j_name] = float(acc)

    combined_saving = base_val - float(coalition_values[full_key])
    single_sum = sum(
        base_val - float(coalition_values[frozenset({m})]) for m in measure_names
    )
    add_err = abs(sum(phi.values()) - combined_saving)
    r_int = (
        combined_saving / single_sum
        if abs(single_sum) > 1e-12
        else float("nan")
    )

    return {
        "shapley_savings": phi,
        "combined_saving": float(combined_saving),
        "linear_sum_single_savings": float(single_sum),
        "interaction_ratio": float(r_int),
        "additivity_error": float(add_err),
    }


def true_range_coverage(
    y_obs: np.ndarray,
    p05: np.ndarray,
    p95: np.ndarray,
) -> dict[str, Any]:
    """Evaluate out-of-sample probabilistic coverage (PICP_90) and sharpness.

    Args:
        y_obs: Observed target values.
        p05: Lower 5th percentile interval bounds.
        p95: Upper 95th percentile interval bounds.

    Returns:
        Dictionary with picp_90, sharpness_mean_width, n_valid, and
        within_target_band (0.80 <= picp_90 <= 0.95).
    """
    obs = np.asarray(y_obs, dtype=np.float64)
    lo = np.asarray(p05, dtype=np.float64)
    hi = np.asarray(p95, dtype=np.float64)
    mask = np.isfinite(obs) & np.isfinite(lo) & np.isfinite(hi)
    n_valid = int(np.sum(mask))
    if n_valid == 0:
        raise ValueError("No finite observations for coverage evaluation")

    covered = (obs[mask] >= lo[mask]) & (obs[mask] <= hi[mask])
    picp = float(np.mean(covered))
    width = float(np.mean(hi[mask] - lo[mask]))
    return {
        "n_valid": n_valid,
        "picp_90": round(picp, 6),
        "sharpness_mean_width": round(width, 6),
        "within_target_band": 0.80 <= picp <= 0.95,
    }
