"""Clean-room Campolongo/Ruano Morris global sensitivity screening.

Implements:
- Campolongo et al. (2007, 2011) Euclidean trajectory spread maximization.
- Ruano et al. (2012) greedy 1-swap trajectory refinement.
- Sarrazin et al. (2016) bootstrap sigma_p05 active/frozen parameter cutoff.
- Spearman rank and Savage-score trajectory convergence diagnostics.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.stats import rankdata

from openubem.comfort.metrics import _resolve_device


@dataclass(frozen=True)
class ParameterSpec:
    """Definition of one uncertain scalar input parameter for screening or UQ.

    Attributes:
        name: Parameter identifier.
        low: Lower physical bound.
        high: Upper physical bound.
        scale: Sampling scale ('linear' or 'log10').
        tier: Execution tier ('sim' for simulator inputs, 'post' for post-processing).
    """

    name: str
    low: float
    high: float
    scale: str = "linear"
    tier: str = "sim"

    def __post_init__(self) -> None:
        if self.scale not in {"linear", "log10"}:
            raise ValueError(f"Unsupported scale {self.scale!r}")
        if self.high <= self.low:
            raise ValueError(
                f"Parameter {self.name!r} requires high > low ({self.low}, {self.high})"
            )
        if self.scale == "log10" and self.low <= 0.0:
            raise ValueError(
                f"log10 parameter {self.name!r} requires low > 0; got {self.low}"
            )

    def to_physical(self, u: np.ndarray | float) -> np.ndarray:
        """Map unit-cube coordinates in [0, 1] to physical parameter values.

        Args:
            u: Unit-interval values in [0, 1].

        Returns:
            NumPy float64 array of physical parameter values.
        """
        u_arr = np.clip(np.asarray(u, dtype=np.float64), 0.0, 1.0)
        if self.scale == "log10":
            lo = np.log10(self.low)
            hi = np.log10(self.high)
            return np.power(10.0, lo + u_arr * (hi - lo))
        return self.low + u_arr * (self.high - self.low)


def _generate_one_trajectory(
    k: int,
    num_levels: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Generate one randomized Morris radial/winding trajectory in [0, 1]^k."""
    delta = float(num_levels) / (2.0 * float(num_levels - 1))
    grid_vals = np.linspace(0.0, 1.0 - delta, num_levels // 2, dtype=np.float64)
    if grid_vals.size == 0:
        grid_vals = np.array([0.0], dtype=np.float64)

    x_star = rng.choice(grid_vals, size=k, replace=True)
    b_mat = np.tril(np.ones((k + 1, k), dtype=np.float64), k=-1)
    signs = rng.choice(np.array([-1.0, 1.0]), size=k)
    perm = rng.permutation(k)

    d_mat = np.diag(signs)
    p_mat = np.zeros((k, k), dtype=np.float64)
    for col, p_idx in enumerate(perm):
        p_mat[p_idx, col] = 1.0

    j_mat = np.ones((k + 1, k), dtype=np.float64)
    b_prime = (
        j_mat * x_star[None, :]
        + (delta / 2.0) * (((2.0 * b_mat - j_mat) @ d_mat) + j_mat)
    ) @ p_mat
    return np.clip(np.round(b_prime, 10), 0.0, 1.0)


def sample_morris_optimal(
    params: list[ParameterSpec],
    r_final: int = 20,
    num_levels: int = 4,
    r_candidates: int = 200,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Sample optimal Morris trajectories via Campolongo spread + Ruano 1-swap.

    Args:
        params: Ordered list of ParameterSpec definitions.
        r_final: Number of selected trajectories.
        num_levels: Even integer number of Morris grid levels (typically 4 or 6).
        r_candidates: Size of candidate pool to optimize from.
        seed: Random seed for reproducible trajectory generation.

    Returns:
        Tuple (x_unit, x_physical), each of shape [r_final * (k + 1), k].
    """
    k = len(params)
    if k == 0:
        raise ValueError("params must not be empty")
    if num_levels < 4 or num_levels % 2 != 0:
        raise ValueError(f"num_levels must be an even integer >= 4; got {num_levels}")
    if r_final < 2:
        raise ValueError(f"r_final must be >= 2; got {r_final}")

    n_cand = max(r_final, int(r_candidates))
    rng = np.random.default_rng(seed)
    trajs = np.stack(
        [_generate_one_trajectory(k, num_levels, rng) for _ in range(n_cand)],
        axis=0,
    )

    if n_cand == r_final:
        selected_idx = np.arange(r_final, dtype=np.int32)
    else:
        flat = trajs.reshape(n_cand, -1)
        dist_mat = np.zeros((n_cand, n_cand), dtype=np.float64)
        for i in range(n_cand):
            pts_i = trajs[i]
            for j in range(i + 1, n_cand):
                pts_j = trajs[j]
                diff = pts_i[:, None, :] - pts_j[None, :, :]
                d_ij = float(np.sum(np.sqrt(np.sum(diff * diff, axis=2))))
                dist_mat[i, j] = d_ij
                dist_mat[j, i] = d_ij
        _ = flat

        first_i, first_j = np.unravel_index(np.argmax(dist_mat), dist_mat.shape)
        selected: list[int] = [int(first_i), int(first_j)]
        chosen_mask = np.zeros(n_cand, dtype=bool)
        chosen_mask[selected] = True

        while len(selected) < r_final:
            remaining = np.where(~chosen_mask)[0]
            scores = np.sum(dist_mat[remaining][:, selected] ** 2, axis=1)
            best = int(remaining[int(np.argmax(scores))])
            selected.append(best)
            chosen_mask[best] = True

        selected_idx = np.array(selected, dtype=np.int32)
        improved = True
        while improved:
            improved = False
            for pos in range(r_final):
                cur = int(selected_idx[pos])
                others = np.delete(selected_idx, pos)
                cur_score = float(np.sum(dist_mat[cur, others] ** 2))
                remaining = np.where(~chosen_mask)[0]
                if remaining.size == 0:
                    break
                cand_scores = np.sum(dist_mat[remaining][:, others] ** 2, axis=1)
                best_pos = int(np.argmax(cand_scores))
                if float(cand_scores[best_pos]) > cur_score + 1e-12:
                    nxt = int(remaining[best_pos])
                    chosen_mask[cur] = False
                    chosen_mask[nxt] = True
                    selected_idx[pos] = nxt
                    improved = True

    x_unit = trajs[selected_idx].reshape(-1, k)
    x_phys = np.column_stack(
        [spec.to_physical(x_unit[:, i]) for i, spec in enumerate(params)]
    )
    return x_unit, x_phys


def spearman_rho(a: np.ndarray, b: np.ndarray) -> float:
    """Compute Spearman rank correlation between two 1D vectors.

    Args:
        a: First vector of scores.
        b: Second vector of scores.

    Returns:
        Spearman correlation coefficient in [-1, 1], or NaN if underdetermined.
    """
    va = np.asarray(a, dtype=np.float64)
    vb = np.asarray(b, dtype=np.float64)
    mask = np.isfinite(va) & np.isfinite(vb)
    if int(np.sum(mask)) < 3:
        return float("nan")
    ra = rankdata(va[mask])
    rb = rankdata(vb[mask])
    if float(np.std(ra)) <= 1e-12 or float(np.std(rb)) <= 1e-12:
        return 0.0
    return float(np.corrcoef(ra, rb)[0, 1])


def savage_score_corr(a: np.ndarray, b: np.ndarray) -> float:
    """Compute top-weighted Savage-score rank correlation (Campolongo 2007).

    Args:
        a: First importance vector (higher means more important).
        b: Second importance vector (higher means more important).

    Returns:
        Savage-score correlation emphasizing top-ranked parameters.
    """
    va = np.asarray(a, dtype=np.float64)
    vb = np.asarray(b, dtype=np.float64)
    mask = np.isfinite(va) & np.isfinite(vb)
    n = int(np.sum(mask))
    if n < 3:
        return float("nan")
    va = va[mask]
    vb = vb[mask]

    def _savage(vals: np.ndarray) -> np.ndarray:
        ranks_desc = rankdata(-vals, method="average")
        inv = 1.0 / np.arange(1, n + 1, dtype=np.float64)
        scores = np.array(
            [float(np.sum(inv[int(round(r)) - 1 :])) for r in ranks_desc],
            dtype=np.float64,
        )
        return scores

    sa = _savage(va)
    sb = _savage(vb)
    if float(np.std(sa)) <= 1e-12 or float(np.std(sb)) <= 1e-12:
        return 0.0
    return float(np.corrcoef(sa, sb)[0, 1])


def analyze_morris(
    x_unit: np.ndarray,
    y: np.ndarray,
    params: list[ParameterSpec],
    num_levels: int = 4,
    n_boot: int = 500,
    seed: int = 42,
    device: str = "cpu",
) -> dict[str, Any]:
    """Compute Morris elementary effects, Sarrazin cutoff, and rank convergence.

    Args:
        x_unit: Unit-cube samples [r * (k + 1), k] from sample_morris_optimal.
        y: Scalar output vector of length r * (k + 1).
        params: Parameter specifications matching columns of x_unit.
        num_levels: Number of grid levels used during sampling.
        n_boot: Number of trajectory bootstrap resamples for sigma_p05.
        seed: Random seed for bootstrap resampling.
        device: Compute backend ('cpu', 'cuda', 'mps', or 'auto') for bootstrap.

    Returns:
        Dictionary with per-parameter metrics (mu, mu_star, sigma, sigma_p05,
        active flag) and half-vs-full convergence correlations.
    """
    x_arr = np.asarray(x_unit, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64).reshape(-1)
    k = len(params)
    step_rows = k + 1
    if x_arr.ndim != 2 or x_arr.shape[1] != k or x_arr.shape[0] != len(y_arr):
        raise ValueError("x_unit and y shapes do not match ParameterSpec list")
    if len(y_arr) % step_rows != 0:
        raise ValueError("Row count of x_unit/y must be a multiple of (k + 1)")

    r = len(y_arr) // step_rows
    if r < 2:
        raise ValueError(f"At least 2 trajectories required; got {r}")

    delta = float(num_levels) / (2.0 * float(num_levels - 1))
    ee = np.full((r, k), np.nan, dtype=np.float64)

    for traj_i in range(r):
        s = traj_i * step_rows
        for j in range(k):
            dx = x_arr[s + j + 1] - x_arr[s + j]
            changed = int(np.argmax(np.abs(dx)))
            step_val = float(dx[changed])
            if abs(step_val) < 1e-12:
                step_val = delta
            ee[traj_i, changed] = (y_arr[s + j + 1] - y_arr[s + j]) / step_val

    mu = np.nanmean(ee, axis=0)
    mu_star = np.nanmean(np.abs(ee), axis=0)
    sigma = np.nanstd(ee, axis=0, ddof=1)

    resolved = _resolve_device(device)
    rng = np.random.default_rng(seed)
    boot_idx = rng.integers(0, r, size=(max(1, n_boot), r))
    if resolved != "cpu":
        import torch

        dtype = torch.float32 if resolved == "mps" else torch.float64
        ee_t = torch.as_tensor(ee, dtype=dtype, device=torch.device(resolved))
        idx_t = torch.as_tensor(boot_idx, dtype=torch.long, device=ee_t.device)
        samples_t = ee_t[idx_t]
        boot_sigma = (
            torch.std(samples_t, dim=1, unbiased=True)
            .detach()
            .cpu()
            .numpy()
            .astype(np.float64)
        )
    else:
        boot_sigma = np.nanstd(ee[boot_idx], axis=1, ddof=1)

    sigma_p05 = np.nanpercentile(boot_sigma, 5.0, axis=0)

    max_mu_star = float(np.nanmax(mu_star)) if np.any(np.isfinite(mu_star)) else 0.0
    max_sigma = float(np.nanmax(sigma)) if np.any(np.isfinite(sigma)) else 0.0
    active = (mu_star >= 0.10 * max_mu_star) | (
        (sigma >= 0.15 * max_sigma) & (sigma_p05 >= 0.05 * max_sigma)
    )

    r_half = max(2, r // 2)
    mu_star_half = np.nanmean(np.abs(ee[:r_half]), axis=0)
    rho = spearman_rho(mu_star_half, mu_star)
    savage = savage_score_corr(mu_star_half, mu_star)

    ranking = np.argsort(-mu_star)
    rows: list[dict[str, Any]] = []
    for idx in ranking:
        spec = params[int(idx)]
        rows.append({
            "name": spec.name,
            "tier": spec.tier,
            "mu": float(mu[idx]),
            "mu_star": float(mu_star[idx]),
            "sigma": float(sigma[idx]),
            "sigma_p05": float(sigma_p05[idx]),
            "active": bool(active[idx]),
        })

    return {
        "n_trajectories": r,
        "n_parameters": k,
        "parameters": rows,
        "active_names": [row["name"] for row in rows if row["active"]],
        "frozen_names": [row["name"] for row in rows if not row["active"]],
        "spearman_half_vs_full": rho,
        "savage_half_vs_full": savage,
    }
