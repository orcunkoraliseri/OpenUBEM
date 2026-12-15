"""Distributional and physics-coupled RLVR rewards with DP and support gates.

Clean-room port of the Reinforcement Learning with Verifiable Rewards (RLVR)
scoring stack from ``GSSCanada``: leave-one-out (LOO) negative-gradient
estimators of the strictly proper Energy Score and linear Hamming MMD^2
rewards, analytic zero-concentrated differential privacy (zCDP) noise
calibration, 48-dim joint-support gating (``JointSupportGate``), and ensemble
LCB / ``PAR``-shaped physics rewards with invalid/gated flooring.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import sys
from typing import Any, Sequence

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.occupancy_ai.diary_to_openubem_schedule import (  # noqa: E402
    diary_to_8760,
)
from scripts.occupancy_ai.household_codecs import (  # noqa: E402
    C2I,
    EVE_JOINT_SLOTS,
    IS_HOME,
    N_SLOTS,
    RUNTOK_RE,
    SLP,
    ParseResult,
    completion_of,
    make_synthetic_household,
    parse_completion,
)

try:
    import occ_rs as _OCC_RS
except ImportError:
    _OCC_RS = None

MIN_CELL: int = 30
PEER_GUARD: int = 4
EPS_STD: float = 1e-8
STD_FLOOR: float = 1e-6
_RSYNC_CROSSOVER_N: int = 48
_R_ENERGY_CROSSOVER_PAIRS: int = 4096


def _occ_backend() -> str:
    """Resolve optional ``occ_rs`` dispatch mode, failing closed if absent."""
    default_mode = "auto" if _OCC_RS is not None else "python"
    mode = os.environ.get("OCC_BACKEND", default_mode).strip().lower()
    if mode not in ("auto", "python", "rust", "shadow"):
        raise ValueError(f"Unsupported OCC_BACKEND={mode!r}")
    if _OCC_RS is None:
        if mode in ("rust", "shadow"):
            raise RuntimeError(
                f"OCC_BACKEND={mode!r} requires optional 'occ_rs' extension, "
                "which is not installed"
            )
        return "python"
    return mode


def s_q_es(states: np.ndarray | Sequence[Any]) -> np.ndarray:
    """Compute household synchronization hours/day ``[all_away, awake, eve]``.

    Args:
        states: Integer activity array of shape ``[..., K, 144]``.

    Returns:
        Float array of shape ``[..., 3]`` containing hours/day for all-away,
        all-home-awake, and evening joint waking (19:00-23:00).
    """
    st = np.asarray(states)
    home = IS_HOME[st]
    asleep = st == SLP
    all_away = (~home).all(axis=-2)
    all_home_awake = (home & ~asleep).all(axis=-2) & home.all(axis=-2)
    eve = np.zeros(all_home_awake.shape[-1], dtype=bool)
    eve[EVE_JOINT_SLOTS] = True
    eve_joint = all_home_awake & eve
    stacked = np.stack(
        [all_away.sum(-1), all_home_awake.sum(-1), eve_joint.sum(-1)],
        axis=-1,
    )
    return stacked / 6.0


def s_q_atus(copres: np.ndarray | Sequence[Any]) -> np.ndarray:
    """Compute ATUS co-presence hours/day ``[with_r_home, separate_waking]``.

    Args:
        copres: Integer co-presence array of shape ``[..., 144]``.

    Returns:
        Float array of shape ``[..., 2]``.
    """
    cp = np.asarray(copres)
    stacked = np.stack(
        [
            (cp == C2I["WITH_R_HOME"]).sum(-1),
            (cp == C2I["SEPARATE_WAKING"]).sum(-1),
        ],
        axis=-1,
    )
    return stacked / 6.0


def n_trans(states: np.ndarray | Sequence[Any]) -> np.ndarray:
    """Compute mean slot-to-slot state transitions per household member.

    Args:
        states: Integer activity array of shape ``[..., K, 144]``.

    Returns:
        Array of mean transition counts over 143 adjacent pairs.
    """
    st = np.asarray(states)
    return (st[..., 1:] != st[..., :-1]).sum(-1).mean(-1)


def features_4d(states: np.ndarray | Sequence[Any]) -> np.ndarray:
    """Compute 4D behavioral summary ``[all_away, home_awake, eve, n_trans]``.

    Args:
        states: Integer activity array of shape ``[..., K, 144]``.

    Returns:
        Float64 array of shape ``[..., 4]``.
    """
    sq = s_q_es(states)
    ntr = n_trans(states)[..., None]
    return np.concatenate([sq, ntr], axis=-1).astype(np.float64)


def whiten(x: np.ndarray | Sequence[float]) -> np.ndarray:
    """Standardize a 1D array using population std plus ``EPS_STD``.

    Args:
        x: Input 1D reward vector.

    Returns:
        Zero-mean standardized array.
    """
    arr = np.asarray(x, dtype=np.float64)
    return (arr - arr.mean()) / (arr.std() + EPS_STD)


def r_valid_vec(
    valid_mask: Sequence[bool] | np.ndarray,
    valid_cells: Sequence[int] | np.ndarray,
    total_cells: Sequence[int] | np.ndarray,
) -> np.ndarray:
    """Compute discrete validity reward (1.0 if valid, <0.2 partial credit).

    Args:
        valid_mask: Boolean mask of structurally valid rollouts.
        valid_cells: Count of valid block-member cells per rollout.
        total_cells: Total expected cells per rollout.

    Returns:
        1D float64 reward array.
    """
    vm = np.asarray(valid_mask, dtype=bool)
    part = (
        0.2
        * np.asarray(valid_cells, dtype=np.float64)
        / np.maximum(1.0, np.asarray(total_cells, dtype=np.float64))
    )
    part = np.minimum(part, 0.2 - 1e-12)
    return np.where(vm, 1.0, part)


def dense_format_score(
    txt: str,
    k: int,
    parse_res: ParseResult,
    hit_cap: bool = False,
) -> float:
    """Compute smooth format shaping score in ``[0, 0.5)`` for invalid outputs.

    The 24-slot run-sum proximity term targets the 6-block ``SyncBlock-24``
    formatting convention.

    Args:
        txt: Raw completion string.
        k: Expected household member count.
        parse_res: Strict ``ParseResult`` returned by ``parse_completion``.
        hit_cap: Whether decoding hit the maximum generation token limit.

    Returns:
        ``1.0`` for valid completions and a bounded value in ``[0.0, 0.50)``
        otherwise.
    """
    if parse_res.ok:
        return 1.0
    total_cells = max(1, 6 * int(k))
    n_blocks = len(re.findall(r"\[B[1-6]\b[^\]]*\]", txt))
    s_blk = min(n_blocks, 6) / 6.0
    m_segs = re.findall(r"\bM(\d+)\s*:\s*([^|\n<]+)", txt)
    s_ml = min(len(m_segs), total_cells) / float(total_cells)
    sum_prox = 0.0
    for _, body in m_segs[:total_cells]:
        toks = RUNTOK_RE.findall(body)
        if toks:
            tot = sum(int(length) for _, length in toks)
            sum_prox += math.exp(-0.20 * abs(tot - 24))
    s_sum = sum_prox / float(total_cells)
    s_end = 1.0 if ("<END_HH>" in txt and not hit_cap) else 0.0
    s_vc = float(parse_res.valid_cells) / float(max(1, parse_res.total_cells))
    return (
        0.10 * s_blk
        + 0.10 * s_ml
        + 0.15 * s_sum
        + 0.10 * s_end
        + 0.05 * s_vc
    )


def dense_format_score_batch(
    raw_texts: Sequence[str],
    ks: Sequence[int] | int,
    results: Sequence[ParseResult],
    hit_caps: Sequence[bool] | None = None,
) -> np.ndarray:
    """Batch-compute ``dense_format_score`` with optional ``occ_rs`` dispatch.

    Args:
        raw_texts: Raw model completions.
        ks: Member count or per-item list of member counts.
        results: Aligned ``ParseResult`` list.
        hit_caps: Optional per-item token-cap flags.

    Returns:
        1D float64 array of format scores.
    """
    n_items = len(raw_texts)
    if n_items == 0:
        return np.zeros(0, dtype=np.float64)
    hc = [False] * n_items if hit_caps is None else [bool(x) for x in hit_caps]
    k_list = (
        [int(ks)] * n_items
        if isinstance(ks, (int, np.integer))
        else [int(x) for x in ks]
    )

    def _py() -> np.ndarray:
        """Evaluate dense format score per rollout in pure Python."""
        return np.array(
            [
                dense_format_score(raw_texts[i], k_list[i], results[i], hc[i])
                for i in range(n_items)
            ],
            dtype=np.float64,
        )

    mode = _occ_backend()
    if mode == "python":
        return _py()

    out = np.empty(n_items, dtype=np.float64)
    by_k: dict[int, list[int]] = {}
    for idx, kv in enumerate(k_list):
        by_k.setdefault(kv, []).append(idx)
    for kv, idxs in by_k.items():
        sub_txt = [raw_texts[i] for i in idxs]
        sub_hc = [hc[i] for i in idxs]
        vals = _OCC_RS.rlvr.dense_format_score_batch(sub_txt, kv, sub_hc)
        for pos, i in enumerate(idxs):
            out[i] = float(vals[pos])

    if mode == "shadow":
        py_out = _py()
        max_d = float(np.max(np.abs(py_out - out)))
        if max_d > 1e-12:
            raise AssertionError(
                f"dense_format_score_batch shadow mismatch: {max_d:.3e}"
            )
    return out


def build_stratum_cell(states_list: Sequence[np.ndarray]) -> dict[str, Any]:
    """Build stratum reference arrays (``scale``, ``ref_z``, ``marg_144``).

    Args:
        states_list: Non-empty sequence of reference ``[K, 144]`` arrays.

    Returns:
        Dictionary used by ``r_energy_vec`` and ``r_linear_mmd_vec``.

    Raises:
        ValueError: If ``states_list`` is empty.
    """
    if not states_list:
        raise ValueError("states_list must be non-empty")
    stacked = np.stack([np.asarray(s, dtype=np.int8) for s in states_list])
    feats = features_4d(stacked)
    scale = np.std(feats, axis=0) + 0.1
    ref_z = feats / scale[None, :]
    marg_144 = np.zeros((N_SLOTS, 8), dtype=np.float64)
    for act in range(8):
        marg_144[:, act] = (stacked == act).mean(axis=(0, 1))
    marg_144 = np.maximum(1e-6, marg_144)
    marg_144 = marg_144 / marg_144.sum(axis=1, keepdims=True)
    return {
        "n_est": float(len(stacked)),
        "scale": scale.astype(np.float64),
        "ref_z": ref_z.astype(np.float64),
        "marg_144": marg_144.astype(np.float64),
    }


def _energy_4d_dispatch(z: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Compute LOO negative-gradient estimator of 4D Energy Score."""
    nv = int(z.shape[0])
    m_ref = int(u.shape[0])
    mode = _occ_backend()
    use_rs = (
        mode == "rust"
        or mode == "shadow"
        or (mode == "auto" and nv * m_ref >= _R_ENERGY_CROSSOVER_PAIRS)
    )

    def _py() -> np.ndarray:
        """Compute 4D Energy Score gradient in pure NumPy."""
        d_zu = np.linalg.norm(z[:, None, :] - u[None, :, :], axis=-1).mean(
            axis=1
        )
        d_zz = np.linalg.norm(z[:, None, :] - z[None, :, :], axis=-1)
        off = ~np.eye(nv, dtype=bool)
        rep = (d_zz * off).sum(axis=1) / max(1, nv - 1)
        return -d_zu + rep

    if not use_rs:
        return _py()
    rs = _OCC_RS.rlvr.energy_score_loo_1to1(z, u)
    if mode == "shadow":
        py = _py()
        if py.shape != rs.shape or (
            py.size and float(np.max(np.abs(py - rs))) > 1e-11
        ):
            raise AssertionError("r_energy shadow mismatch")
    return rs


def r_energy_vec(
    states_v: np.ndarray,
    cell: dict[str, Any],
    rng: np.random.RandomState,
    m_ref: int = 128,
) -> np.ndarray:
    """Compute per-rollout LOO Energy Score gradient reward estimator.

    Properness holds in the gradient field under group-centered advantages
    (the uncentered scalar estimator includes pairwise LOO repulsion).

    Args:
        states_v: Valid rollout state tensor ``[nv, K, 144]``.
        cell: Stratum summary dictionary from ``build_stratum_cell``.
        rng: NumPy random generator for reference sub-sampling.
        m_ref: Positive number of reference vectors sampled per batch.

    Returns:
        1D float64 reward array of shape ``[nv]``.

    Raises:
        ValueError: If ``m_ref <= 0`` or ``cell["ref_z"]`` is empty.
    """
    if int(m_ref) <= 0:
        raise ValueError(f"m_ref must be positive, got {m_ref}")
    ref_z = cell["ref_z"]
    if len(ref_z) == 0:
        raise ValueError("cell['ref_z'] must be non-empty")
    z = features_4d(states_v) / cell["scale"][None, :]
    pick = rng.choice(len(ref_z), size=int(m_ref), replace=len(ref_z) < m_ref)
    return _energy_4d_dispatch(z, ref_z[pick])


def r_linear_mmd_vec(
    states_v: np.ndarray,
    cell: dict[str, Any],
) -> np.ndarray:
    """Compute LOO negative-gradient estimator of Linear Hamming MMD^2.

    Properness holds in the gradient field under group-centered advantages.

    Args:
        states_v: Valid rollout state tensor ``[nv, K, 144]``.
        cell: Stratum summary dictionary containing ``marg_144``.

    Returns:
        1D float64 reward array of shape ``[nv]``.

    Raises:
        ValueError: If ``states_v`` lacks 3D shape or contains out-of-range
            activity indices.
    """
    st_int = np.asarray(states_v, dtype=int)
    marg = cell["marg_144"]
    if st_int.ndim != 3:
        raise ValueError(f"Expected 3D states_v [nv, K, 144], got {st_int.shape}")
    if st_int.size and (
        int(st_int.min()) < 0 or int(st_int.max()) >= int(marg.shape[1])
    ):
        raise ValueError("states_v contains out-of-range activity indices")
    nv, _, n_slots = st_int.shape
    t_idx = np.arange(n_slots)[None, None, :]
    attract = marg[t_idx, st_int].mean(axis=(1, 2))
    flat = st_int.reshape(nv, -1)
    n_elems = float(flat.shape[1])
    k_yy = (flat[:, None, :] == flat[None, :, :]).sum(axis=-1) / n_elems
    off = ~np.eye(nv, dtype=bool)
    repel = (k_yy * off).sum(axis=1) / max(1, nv - 1)
    return attract - repel


def gaussian_sigma_for_zcdp(rho: float, l2_sens: float) -> float:
    """Compute Gaussian mechanism standard deviation for ``rho``-zCDP.

    Args:
        rho: Privacy loss parameter ``rho > 0``.
        l2_sens: Non-negative query L2 sensitivity.

    Returns:
        Noise standard deviation ``sigma``.

    Raises:
        ValueError: If ``rho <= 0``, ``l2_sens < 0``, or non-finite inputs.
    """
    if not (math.isfinite(rho) and rho > 0.0):
        raise ValueError(f"rho must be finite and > 0, got {rho}")
    if not (math.isfinite(l2_sens) and l2_sens >= 0.0):
        raise ValueError(
            f"l2_sens must be finite and >= 0, got {l2_sens}"
        )
    return float(l2_sens / math.sqrt(2.0 * rho))


def eps_from_zcdp(rho: float, delta: float) -> float:
    """Convert ``rho``-zCDP to ``(eps, delta)``-differential privacy.

    Args:
        rho: Privacy loss parameter ``rho >= 0``.
        delta: Target failure probability ``0 < delta < 1``.

    Returns:
        Equivalent privacy budget ``epsilon``.

    Raises:
        ValueError: If ``rho < 0``, ``delta`` not in ``(0, 1)``, or non-finite.
    """
    if not (math.isfinite(rho) and rho >= 0.0):
        raise ValueError(f"rho must be finite and >= 0, got {rho}")
    if not (math.isfinite(delta) and 0.0 < delta < 1.0):
        raise ValueError(f"delta must satisfy 0 < delta < 1, got {delta}")
    return float(rho + 2.0 * math.sqrt(rho * math.log(1.0 / delta)))


def rho_for_eps_delta(eps: float, delta: float) -> float:
    """Solve for ``rho`` given target ``(eps, delta)``-DP budget.

    Args:
        eps: Target privacy budget ``epsilon > 0``.
        delta: Target failure probability ``0 < delta < 1``.

    Returns:
        Corresponding zCDP parameter ``rho``.

    Raises:
        ValueError: If ``eps <= 0``, ``delta`` not in ``(0, 1)``, or non-finite.
    """
    if not (math.isfinite(eps) and eps > 0.0):
        raise ValueError(f"eps must be finite and > 0, got {eps}")
    if not (math.isfinite(delta) and 0.0 < delta < 1.0):
        raise ValueError(f"delta must satisfy 0 < delta < 1, got {delta}")
    log_inv = math.log(1.0 / delta)
    sqrt_rho = math.sqrt(log_inv + eps) - math.sqrt(log_inv)
    return float(sqrt_rho * sqrt_rho)


@dataclass
class JointSupportGate:
    """Joint-support OOD gate (``I_gate``) guarding surrogate RLVR rollouts.

    Enforces exact ``(K, day)`` stratum bounds for ``[all_away, all_home_awake,
    eve_joint]`` and standardized 48-dim kNN distance by default; ``n_trans``
    bounds are reported as ``n_trans_pass`` telemetry unless
    ``enforce_n_trans=True`` is requested in ``check()``.
    """

    stratum_bounds: dict[tuple[int, str], dict[str, tuple[float, float]]]
    global_bounds: dict[str, tuple[float, float]]
    train_x48: np.ndarray
    feat_mean: np.ndarray
    feat_std: np.ndarray
    knn_k: int
    dist_threshold: float

    @classmethod
    def fit(
        cls,
        states_list: Sequence[np.ndarray],
        day_types: Sequence[str],
        knn_k: int = 5,
    ) -> "JointSupportGate":
        """Fit per-stratum bounds and 48-dim kNN threshold on reference diaries.

        Args:
            states_list: Reference ``[K, 144]`` household state arrays.
            day_types: Day type labels per household.
            knn_k: Number of nearest neighbors for 48-dim distance check.

        Returns:
            Fitted ``JointSupportGate`` instance.

        Raises:
            ValueError: If fewer than 2 reference households are supplied,
                ``day_types`` length mismatches, or ``knn_k < 1``.
        """
        if len(states_list) < 2:
            raise ValueError(
                "JointSupportGate.fit requires at least 2 reference households"
            )
        if len(day_types) != len(states_list):
            raise ValueError("day_types length must match states_list")
        if int(knn_k) < 1:
            raise ValueError(f"knn_k must be >= 1, got {knn_k}")
        x48_rows: list[np.ndarray] = []
        sq_rows: list[np.ndarray] = []
        ntr_rows: list[float] = []
        by_stratum: dict[tuple[int, str], list[int]] = {}

        for idx, (st, day) in enumerate(zip(states_list, day_types)):
            st_arr = np.asarray(st, dtype=np.int8)
            k_val = int(st_arr.shape[0])
            sched = diary_to_8760(st_arr, regime="const20")
            x48_rows.append(
                np.concatenate([sched["presence_24"], sched["appliance_24"]])
            )
            sq_rows.append(s_q_es(st_arr[None, ...])[0])
            ntr_rows.append(float(n_trans(st_arr[None, ...])[0]))
            by_stratum.setdefault((k_val, str(day)), []).append(idx)

        sq_mat = np.asarray(sq_rows, dtype=np.float64)
        ntr_arr = np.asarray(ntr_rows, dtype=np.float64)
        x48 = np.asarray(x48_rows, dtype=np.float64)
        f_mean = x48.mean(axis=0)
        f_std = np.maximum(x48.std(axis=0), 1e-3)
        z48 = (x48 - f_mean) / f_std

        def _bounds(indices: list[int]) -> dict[str, tuple[float, float]]:
            """Compute [P0.5, P99.5] feature intervals for one stratum."""
            sub_sq = sq_mat[indices]
            sub_nt = ntr_arr[indices]
            return {
                "all_away": (
                    float(np.percentile(sub_sq[:, 0], 0.5)),
                    float(np.percentile(sub_sq[:, 0], 99.5)),
                ),
                "all_home_awake": (
                    float(np.percentile(sub_sq[:, 1], 0.5)),
                    float(np.percentile(sub_sq[:, 1], 99.5)),
                ),
                "eve_joint": (
                    float(np.percentile(sub_sq[:, 2], 0.5)),
                    float(np.percentile(sub_sq[:, 2], 99.5)),
                ),
                "n_trans": (
                    float(np.percentile(sub_nt, 0.5)),
                    float(np.percentile(sub_nt, 99.5)),
                ),
            }

        all_idx = list(range(len(states_list)))
        g_bounds = _bounds(all_idx)
        s_bounds = {
            key: _bounds(idxs) if len(idxs) >= MIN_CELL else g_bounds
            for key, idxs in by_stratum.items()
        }

        k_eff = min(knn_k, max(1, len(z48) - 1))
        d2 = np.sum((z48[:, None, :] - z48[None, :, :]) ** 2, axis=-1)
        np.fill_diagonal(d2, np.inf)
        knn_d = np.sqrt(np.sort(d2, axis=1)[:, :k_eff]).mean(axis=1)
        thresh = float(np.percentile(knn_d, 99.5))

        return cls(
            stratum_bounds=s_bounds,
            global_bounds=g_bounds,
            train_x48=z48,
            feat_mean=f_mean,
            feat_std=f_std,
            knn_k=k_eff,
            dist_threshold=thresh,
        )

    def check(
        self,
        states_batch: Sequence[np.ndarray],
        day_types: Sequence[str],
        enforce_n_trans: bool = False,
    ) -> dict[str, np.ndarray]:
        """Evaluate joint-support gate on candidate household rollouts.

        Unseen ``(K, day)`` strata fail closed (``gate_pass=False``) rather
        than falling back to ``global_bounds``. By default ``n_trans_pass`` is
        logged as behavioral telemetry (matching upstream ``GSSCanada``); pass
        ``enforce_n_trans=True`` to include ``n_trans_pass`` inside
        ``gate_pass``.

        Args:
            states_batch: Sequence of candidate ``[K, 144]`` integer arrays.
            day_types: Day type labels aligned with ``states_batch``.
            enforce_n_trans: When ``True``, require ``n_trans`` bounds inside
                ``gate_pass``.

        Returns:
            Dictionary with ``gate_pass``, ``n_trans_pass``, ``knn_dist``,
            and ``boundary_hit`` arrays.

        Raises:
            ValueError: If ``len(day_types) != len(states_batch)``.
        """
        n_items = len(states_batch)
        if len(day_types) != n_items:
            raise ValueError("day_types length must match states_batch")
        if n_items == 0:
            return {
                "gate_pass": np.zeros(0, dtype=bool),
                "n_trans_pass": np.zeros(0, dtype=bool),
                "knn_dist": np.zeros(0, dtype=np.float64),
                "boundary_hit": np.zeros(0, dtype=bool),
            }

        x48 = np.zeros((n_items, 48), dtype=np.float64)
        stratum_ok = np.ones(n_items, dtype=bool)
        nt_ok = np.ones(n_items, dtype=bool)
        for i, (st, day) in enumerate(zip(states_batch, day_types)):
            st_arr = np.asarray(st, dtype=np.int8)
            k_val = int(st_arr.shape[0])
            sched = diary_to_8760(st_arr, regime="const20")
            x48[i] = np.concatenate(
                [sched["presence_24"], sched["appliance_24"]]
            )
            sq = s_q_es(st_arr[None, ...])[0]
            ntr = float(n_trans(st_arr[None, ...])[0])
            key = (k_val, str(day))
            if key not in self.stratum_bounds:
                stratum_ok[i] = False
                bounds = self.global_bounds
            else:
                bounds = self.stratum_bounds[key]
            for col_i, name in enumerate(
                ("all_away", "all_home_awake", "eve_joint")
            ):
                lo, hi = bounds[name]
                if not (lo - 1e-9 <= sq[col_i] <= hi + 1e-9):
                    stratum_ok[i] = False
            nt_lo, nt_hi = bounds["n_trans"]
            nt_ok[i] = (nt_lo - 1e-9) <= ntr <= (nt_hi + 1e-9)

        z = (x48 - self.feat_mean) / self.feat_std
        d2 = np.sum((z[:, None, :] - self.train_x48[None, :, :]) ** 2, axis=-1)
        knn_d = np.sqrt(np.sort(d2, axis=1)[:, : self.knn_k]).mean(axis=1)
        dist_ok = knn_d <= self.dist_threshold + 1e-12
        gate_pass = (
            stratum_ok & nt_ok & dist_ok
            if enforce_n_trans
            else stratum_ok & dist_ok
        )
        return {
            "gate_pass": gate_pass,
            "n_trans_pass": nt_ok,
            "knn_dist": knn_d,
            "boundary_hit": ~gate_pass,
        }


def compute_r_phys(
    pred_energy_m: np.ndarray,
    e_ref_m: np.ndarray | float,
    sigma_e: float,
    lambda_u: float = 0.0,
    tau: float | None = None,
    clip_bound: float | None = None,
) -> np.ndarray:
    """Compute ensemble LCB physical saving reward with ``PAR`` or ``Clip``.

    Args:
        pred_energy_m: Surrogate predicted total energy ``[G, M]`` or ``[G]``.
        e_ref_m: Baseline energy ``[M]`` or scalar.
        sigma_e: Positive building energy standard deviation.
        lambda_u: Lower-confidence-bound uncertainty penalty multiplier.
        tau: Sigmoidal ``PAR`` scale ``tau * tanh(R / tau)``.
        clip_bound: Hard symmetric clipping bound (mutually exclusive with
            ``tau``).

    Returns:
        1D float64 physics reward array of shape ``[G]``.

    Raises:
        ValueError: If ``sigma_e <= 0``, both ``tau`` and ``clip_bound`` are
            provided, or either bound is non-positive.
    """
    if sigma_e <= 0.0:
        raise ValueError(f"sigma_e must be positive, got {sigma_e}")
    if tau is not None and clip_bound is not None:
        raise ValueError("Specify at most one of tau or clip_bound")
    if tau is not None and tau <= 0.0:
        raise ValueError(f"tau must be positive, got {tau}")
    if clip_bound is not None and clip_bound <= 0.0:
        raise ValueError(f"clip_bound must be positive, got {clip_bound}")

    e_arr = np.asarray(pred_energy_m, dtype=np.float64)
    if e_arr.ndim == 1:
        e_arr = e_arr[:, None]
    ref_arr = np.asarray(e_ref_m, dtype=np.float64)
    if ref_arr.ndim == 0:
        ref_arr = np.full(e_arr.shape[1], float(ref_arr), dtype=np.float64)

    r_m = -(e_arr - ref_arr[None, :]) / float(sigma_e)
    if e_arr.shape[1] == 1 or lambda_u == 0.0:
        r_ens = r_m.mean(axis=1)
    else:
        r_ens = r_m.mean(axis=1) - float(lambda_u) * r_m.std(axis=1, ddof=0)

    if tau is not None:
        return tau * np.tanh(r_ens / tau)
    if clip_bound is not None:
        return np.clip(r_ens, -clip_bound, clip_bound)
    return r_ens


def compute_group_advantages(
    results: Sequence[ParseResult],
    cell: dict[str, Any] | None,
    rng: np.random.RandomState,
    r_phys_raw: np.ndarray,
    gate_pass: np.ndarray | None = None,
    w_b: float = 1.0,
    w_p: float = 1.0,
    w_m: float = 2.0,
    w_valid: float = 1.0,
    m_ref: int = 128,
    raw_texts: list[str] | None = None,
    hit_caps: list[bool] | None = None,
    k: int = 2,
    tau_bound: float | None = None,
) -> dict[str, np.ndarray]:
    """Compute centre-only group advantages with strict invalid/gated floor.

    When fewer than ``PEER_GUARD`` (4) rollouts pass both syntax and gate
    checks, behavioral and physics advantages are zeroed on passing rollouts
    (insufficient peer variance) and floored on failing rollouts when present.

    Args:
        results: Parsed rollout objects of length ``G``.
        cell: Stratum statistics dictionary (required when ``w_b != 0``).
        rng: NumPy random generator for reference sub-sampling.
        r_phys_raw: Raw physics saving rewards ``[G]``.
        gate_pass: Boolean ``JointSupportGate`` mask ``[G]``.
        w_b: Behavioral anchor weight.
        w_p: Physics reward weight.
        w_m: Linear MMD weight inside behavioral reward.
        w_valid: Syntax validity advantage weight.
        m_ref: Reference sample size for Energy Score.
        raw_texts: Optional raw completion texts for dense format shaping.
        hit_caps: Optional token-cap flags.
        k: Household member count ``K``.
        tau_bound: Optional shaping bound for floor computation.

    Returns:
        Dictionary of component rewards, advantages, masks, and combined ``A``.

    Raises:
        ValueError: On mismatched lengths or missing ``cell`` when ``w_b != 0``.
    """
    g_size = len(results)
    valid = np.array([bool(r.ok) for r in results], dtype=bool)
    gp = (
        np.ones(g_size, dtype=bool)
        if gate_pass is None
        else np.asarray(gate_pass, dtype=bool)
    )
    if len(gp) != g_size:
        raise ValueError(f"gate_pass length {len(gp)} != G={g_size}")
    r_p_raw = np.asarray(r_phys_raw, dtype=np.float64).copy()
    if len(r_p_raw) != g_size:
        raise ValueError(f"r_phys_raw length {len(r_p_raw)} != G={g_size}")
    if raw_texts is not None and len(raw_texts) != g_size:
        raise ValueError(f"raw_texts length {len(raw_texts)} != G={g_size}")

    if raw_texts is not None:
        r_v = dense_format_score_batch(raw_texts, k, list(results), hit_caps)
    else:
        r_v = r_valid_vec(
            valid,
            [r.valid_cells for r in results],
            [r.total_cells for r in results],
        )
    a_v = whiten(r_v) * float(w_valid)

    v_pass = np.flatnonzero(valid & gp)
    v_fail = np.flatnonzero(~(valid & gp))

    r_e = np.zeros(g_size, dtype=np.float64)
    r_m = np.zeros(g_size, dtype=np.float64)
    a_beh = np.zeros(g_size, dtype=np.float64)
    if w_b != 0.0:
        if cell is None:
            raise ValueError("cell stats required when w_b != 0")
        if len(v_pass) >= PEER_GUARD:
            st_v = np.stack([results[i].states for i in v_pass])
            re_v = r_energy_vec(st_v, cell, rng=rng, m_ref=m_ref)
            rm_v = r_linear_mmd_vec(st_v, cell)
            r_e[v_pass] = re_v
            r_m[v_pass] = rm_v
            tot_beh = re_v + float(w_m) * rm_v
            a_beh[v_pass] = tot_beh - tot_beh.mean()
            a_beh[v_fail] = float(np.min(a_beh[v_pass])) - 1.0
        elif len(v_fail):
            a_beh[valid & ~gp] = -1.0
            a_beh[~valid] = -2.0

    if len(v_pass):
        max_abs_v = float(np.max(np.abs(r_p_raw[v_pass])))
        tau_eff = (
            float(tau_bound)
            if tau_bound is not None
            else max(5.0, max_abs_v + 1.0)
        )
        r_phys_floor = min(
            float(np.min(r_p_raw[v_pass])) - 1.0,
            -tau_eff - 1.0,
        )
    else:
        tau_eff = float(tau_bound) if tau_bound is not None else 5.0
        r_phys_floor = -tau_eff - 1.0

    r_phys = r_p_raw.copy()
    r_phys[v_fail] = r_phys_floor

    a_phys = np.zeros(g_size, dtype=np.float64)
    if len(v_pass) >= PEER_GUARD:
        mu_p = float(r_phys[v_pass].mean())
        a_phys[v_pass] = r_phys[v_pass] - mu_p
        a_phys[v_fail] = min(
            float(np.min(a_phys[v_pass])) - 1.0,
            r_phys_floor - mu_p,
        )
    elif len(v_fail):
        a_phys[valid & ~gp] = -1.0
        a_phys[~valid] = -2.0

    a_tot = a_v + float(w_b) * a_beh + float(w_p) * a_phys
    return {
        "valid": valid,
        "gate_pass": gp,
        "valid_pass": valid & gp,
        "r_valid": r_v,
        "r_energy": r_e,
        "r_mmd": r_m,
        "r_phys": r_phys,
        "A_valid": a_v,
        "A_beh": a_beh,
        "A_phys": a_phys,
        "A": a_tot,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run synthetic RLVR reward, support gate, and DP accounting demo."""
    parser = argparse.ArgumentParser(
        description="Demonstrate RLVR behavioral, physics, and support-gate rewards."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run deterministic synthetic RLVR advantage scoring demo.",
    )
    args = parser.parse_args(argv)
    if not args.demo:
        parser.print_help()
        return 0

    ref_states = [
        make_synthetic_household(k_members=2, day="Wkday", seed=100 + i)[
            "states"
        ]
        for i in range(40)
    ]
    day_types = ["weekday"] * len(ref_states)
    gate = JointSupportGate.fit(ref_states, day_types, knn_k=5)
    cell = build_stratum_cell(ref_states)

    rollout_states = [
        make_synthetic_household(k_members=2, day="Wkday", seed=200 + i)[
            "states"
        ]
        for i in range(6)
    ]
    ood_all_away = np.full((2, N_SLOTS), 6, dtype=np.int8)
    rollout_states.append(ood_all_away)

    texts = [
        completion_of(
            {
                "K": 2,
                "states": st,
                "copres": None,
            },
            "SyncBlock-24",
        )
        for st in rollout_states
    ]
    texts.append("MALFORMED_ROLLOUT")
    results = [parse_completion(t, 2, "SyncBlock-24") for t in texts]

    gate_in = [
        r.states if r.ok and r.states is not None else ood_all_away
        for r in results
    ]
    gate_out = gate.check(gate_in, ["weekday"] * len(results))

    rng = np.random.RandomState(42)
    pred_e = rng.normal(loc=55.0, scale=4.0, size=(len(results), 5))
    r_phys_raw = compute_r_phys(
        pred_e, e_ref_m=58.0, sigma_e=5.0, lambda_u=0.5, tau=3.0
    )
    adv = compute_group_advantages(
        results,
        cell,
        rng,
        r_phys_raw,
        gate_pass=gate_out["gate_pass"],
        raw_texts=texts,
        k=2,
        tau_bound=3.0,
    )
    rho = rho_for_eps_delta(0.50, 1e-5)
    print(
        f"[OK] valid_pass={int(adv['valid_pass'].sum())}/{len(results)} "
        f"ood_flagged={bool(gate_out['boundary_hit'][6])} "
        f"zcdp_rho={rho:.4f} adv_min={adv['A'].min():.2f} "
        f"adv_max={adv['A'].max():.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
