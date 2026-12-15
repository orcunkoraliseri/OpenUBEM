"""Membership-inference and memorization privacy audit harness.

Clean-room port of the privacy auditing suite from ``GSSCanada``: exact
one-sided Clopper-Pearson upper bounds, ROC-AUC and TPR-at-fixed-FPR metrics,
LoRA-Leak likelihood ratios, offline LiRA over shadow models, DIBA prompt-level
stacking audits, exact/near copy excess counters, and a synthetic ``ToyNGram``
demonstration model.
"""

from __future__ import annotations

import argparse
import os
from typing import Any, Sequence
import zlib

import numpy as np
from scipy import stats as sps
from sklearn.ensemble import RandomForestClassifier, StackingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    import occ_rs as _OCC_RS
except ImportError:
    _OCC_RS = None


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


def cp_upper_one_sided(k: float, n: int, conf: float = 0.95) -> float:
    """Compute one-sided exact Clopper-Pearson upper confidence bound.

    Args:
        k: Non-negative observed positive count (may be fractional).
        n: Non-negative total trial count (``n == 0`` returns ``1.0``).
        conf: One-sided confidence level in ``(0, 1)`` (default ``0.95``).

    Returns:
        Exact upper bound ``Beta(conf; k + 1, n - k)`` clamped to ``1.0``.

    Raises:
        ValueError: If ``k < 0``, ``n < 0``, or ``conf`` is outside ``(0, 1)``.
    """
    k_val = float(k)
    n_val = int(n)
    if k_val < 0.0:
        raise ValueError(f"k must be >= 0, got {k}")
    if n_val < 0:
        raise ValueError(f"n must be >= 0, got {n}")
    if not (0.0 < conf < 1.0):
        raise ValueError(f"conf must lie in (0, 1), got {conf}")
    if k_val >= n_val:
        return 1.0
    return float(sps.beta.ppf(conf, k_val + 1.0, n_val - k_val))


def cp_upper_reference(k: int, n: int, conf: float = 0.95) -> float:
    """Reference one-sided Clopper-Pearson upper bound via ``scipy.stats``.

    Args:
        k: Integer observed positive count.
        n: Total trial count.
        conf: One-sided confidence level.

    Returns:
        Exact upper confidence limit matching ``cp_upper_one_sided``.
    """
    ci = sps.binomtest(int(k), int(n)).proportion_ci(
        confidence_level=2.0 * conf - 1.0,
        method="exact",
    )
    return float(ci.high)


def roc_auc(
    member_scores: Sequence[float] | np.ndarray,
    nonmember_scores: Sequence[float] | np.ndarray,
) -> float:
    """Compute binary ROC-AUC separating member vs. non-member scores.

    Args:
        member_scores: Attack scores on training members.
        nonmember_scores: Attack scores on held-out non-members.

    Returns:
        Scalar ROC-AUC in ``[0, 1]``.
    """
    labels = np.r_[
        np.ones(len(member_scores)),
        np.zeros(len(nonmember_scores)),
    ]
    scores = np.r_[
        np.asarray(member_scores, dtype=np.float64),
        np.asarray(nonmember_scores, dtype=np.float64),
    ]
    return float(roc_auc_score(labels, scores))


def tpr_at_fpr(
    member_scores: Sequence[float] | np.ndarray,
    nonmember_scores: Sequence[float] | np.ndarray,
    fpr: float,
) -> tuple[float, int, int]:
    """Compute member TPR at the tightest threshold obeying empirical ``fpr``.

    Uses a strict ``>`` comparison against the empirical threshold (ties are
    not flagged so empirical false-positive rate stays conservatively bounded).

    Args:
        member_scores: Non-empty attack scores for training members.
        nonmember_scores: Non-empty attack scores for held-out non-members.
        fpr: Maximum allowed empirical false-positive rate in ``[0, 1]``.

    Returns:
        Tuple ``(tpr, k_members_flagged, n_members)``.

    Raises:
        ValueError: If ``fpr`` is outside ``[0, 1]`` or either score array
            is empty.
    """
    if not (0.0 <= fpr <= 1.0):
        raise ValueError(f"fpr must lie in [0, 1], got {fpr}")
    ms = np.asarray(member_scores, dtype=np.float64)
    nm = np.asarray(nonmember_scores, dtype=np.float64)
    if ms.size == 0 or nm.size == 0:
        raise ValueError("member_scores and nonmember_scores must be non-empty")
    nm_sorted = np.sort(nm)
    n_nm = len(nm_sorted)
    n_fp = int(np.floor(fpr * n_nm + 1e-12))
    thr = nm_sorted[n_nm - n_fp - 1] if n_fp < n_nm else -np.inf
    k_flagged = int((ms > thr).sum())
    return k_flagged / len(ms), k_flagged, len(ms)


def lora_leak_score(
    logp_ft: Sequence[Sequence[float] | np.ndarray],
    logp_ref: Sequence[Sequence[float] | np.ndarray],
) -> np.ndarray:
    """Compute reference-calibrated LoRA-Leak token log-likelihood ratio.

    Args:
        logp_ft: Per-sequence token log-probabilities under fine-tuned model.
        logp_ref: Per-sequence token log-probabilities under reference model.

    Returns:
        1D array of mean ``log P_ft - log P_ref`` scores (higher = member-like).

    Raises:
        ValueError: If sequence counts or per-sequence shapes mismatch, or any
            sequence is empty.
    """
    if len(logp_ft) != len(logp_ref):
        raise ValueError(
            f"logp_ft length ({len(logp_ft)}) != logp_ref ({len(logp_ref)})"
        )
    scores: list[float] = []
    for idx, (a_raw, b_raw) in enumerate(zip(logp_ft, logp_ref)):
        a_arr = np.asarray(a_raw, dtype=np.float64)
        b_arr = np.asarray(b_raw, dtype=np.float64)
        if a_arr.size == 0 or a_arr.shape != b_arr.shape:
            raise ValueError(
                f"Mismatched or empty token logp shape at index {idx}: "
                f"{a_arr.shape} vs {b_arr.shape}"
            )
        scores.append(float(np.mean(a_arr - b_arr)))
    return np.array(scores, dtype=np.float64)


def _lira_offline_scores_py(
    target_loss: np.ndarray,
    shadow_loss: np.ndarray,
    shadow_in: np.ndarray,
    min_out: int = 2,
    sigma_floor: float = 1e-6,
) -> np.ndarray:
    """Pure-NumPy offline LiRA scoring using only out-of-sample shadows."""
    t_loss = np.asarray(target_loss, dtype=np.float64)
    s_loss = np.asarray(shadow_loss, dtype=np.float64)
    s_in = np.asarray(shadow_in, dtype=bool)
    n_items = len(t_loss)
    out = np.empty(n_items, dtype=np.float64)
    glob_sd = float(np.std(s_loss[~s_in])) if (~s_in).any() else 1.0
    for j in range(n_items):
        out_losses = s_loss[~s_in[:, j], j]
        if len(out_losses) < min_out:
            raise ValueError(
                f"household {j} has fewer than {min_out} out-shadows"
            )
        sd = max(float(np.std(out_losses)), sigma_floor, 0.25 * glob_sd)
        out[j] = (float(np.mean(out_losses)) - t_loss[j]) / sd
    return out


def lira_offline_scores(
    target_loss: np.ndarray,
    shadow_loss: np.ndarray,
    shadow_in: np.ndarray,
    min_out: int = 2,
    sigma_floor: float = 1e-6,
) -> np.ndarray:
    """Compute offline LiRA membership scores across shadow models.

    Args:
        target_loss: Audited model losses of shape ``[N]``.
        shadow_loss: Shadow model losses of shape ``[S, N]``.
        shadow_in: Boolean inclusion matrix ``[S, N]``.
        min_out: Minimum required out-shadow count per sample.
        sigma_floor: Numerical stability lower bound for standard deviation.

    Returns:
        1D array of standardized membership scores ``[N]``.
    """
    mode = _occ_backend()
    if mode == "python":
        return _lira_offline_scores_py(
            target_loss,
            shadow_loss,
            shadow_in,
            min_out=min_out,
            sigma_floor=sigma_floor,
        )
    rs = _OCC_RS.rlvr.lira_offline_scores(
        target_loss,
        shadow_loss,
        shadow_in,
        min_out=min_out,
        sigma_floor=sigma_floor,
    )
    if mode == "shadow":
        py = _lira_offline_scores_py(
            target_loss,
            shadow_loss,
            shadow_in,
            min_out=min_out,
            sigma_floor=sigma_floor,
        )
        if py.shape != rs.shape or (
            py.size and float(np.max(np.abs(py - rs))) > 1e-11
        ):
            raise AssertionError("lira_offline_scores shadow mismatch")
    return rs


def shadow_membership(
    n_hh: int,
    n_shadows: int = 16,
    frac: float = 0.5,
    first_seed: int = 201,
) -> np.ndarray:
    """Sample deterministic boolean shadow-training membership masks.

    Args:
        n_hh: Number of candidate training households.
        n_shadows: Number of shadow models.
        frac: Fraction of households included in each shadow model.
        first_seed: Starting random seed across shadows.

    Returns:
        Boolean matrix of shape ``[n_shadows, n_hh]``.
    """
    masks = np.zeros((n_shadows, n_hh), dtype=bool)
    for idx in range(n_shadows):
        rng = np.random.RandomState(first_seed + idx)
        picked = rng.choice(n_hh, int(round(frac * n_hh)), replace=False)
        masks[idx, picked] = True
    return masks


def diba_features(
    rew_ft: Sequence[float] | np.ndarray,
    rew_ref: Sequence[float] | np.ndarray,
    tokenlp_ft_on_ft: Sequence[Sequence[float] | np.ndarray],
    tokenlp_ref_on_ft: Sequence[Sequence[float] | np.ndarray],
    texts_ft: Sequence[str],
) -> np.ndarray:
    """Extract prompt-level 5D DIBA membership-inference feature vector.

    Args:
        rew_ft: Rewards of ``N`` rollouts from the audited fine-tuned policy.
        rew_ref: Rewards of ``N`` rollouts from the reference policy.
        tokenlp_ft_on_ft: Token log-probabilities of ``pi_ft`` rollouts under
            ``pi_ft``.
        tokenlp_ref_on_ft: Token log-probabilities of ``pi_ft`` rollouts under
            ``pi_ref``.
        texts_ft: Raw completion strings generated by ``pi_ft``.

    Returns:
        5-element array ``[s_adv_ft, s_adv_ref, s_div, s_likelihood, s_zlib]``.

    Raises:
        ValueError: If any input sequence is empty or rollout lengths mismatch.
    """
    if len(rew_ft) == 0 or len(rew_ref) == 0:
        raise ValueError("rew_ft and rew_ref must be non-empty")
    if not (
        len(tokenlp_ft_on_ft) == len(tokenlp_ref_on_ft) == len(texts_ft) > 0
    ):
        raise ValueError(
            "tokenlp_ft_on_ft, tokenlp_ref_on_ft, and texts_ft must have "
            "equal non-zero length"
        )
    s_ft = float(np.mean(rew_ft))
    s_ref = float(np.mean(rew_ref))
    k3_vals: list[float] = []
    lik_vals: list[float] = []
    zlib_vals: list[float] = []
    for idx, (lf_raw, lr_raw, txt) in enumerate(
        zip(tokenlp_ft_on_ft, tokenlp_ref_on_ft, texts_ft)
    ):
        lf = np.asarray(lf_raw, dtype=np.float64)
        lr = np.asarray(lr_raw, dtype=np.float64)
        if lf.size == 0 or lf.shape != lr.shape:
            raise ValueError(
                f"Mismatched or empty token logp shape at index {idx}: "
                f"{lf.shape} vs {lr.shape}"
            )
        log_rho = np.clip(lr - lf, -50.0, 50.0)
        k3_vals.append(float(np.mean(np.exp(log_rho) - log_rho - 1.0)))
        diff = float(lf.sum() - lr.sum())
        lik_vals.append(diff)
        comp_len = max(1, len(zlib.compress(txt.encode("utf-8"))))
        zlib_vals.append(diff / comp_len)
    return np.array(
        [
            s_ft,
            s_ref,
            float(np.mean(k3_vals)),
            float(np.mean(lik_vals)),
            float(np.mean(zlib_vals)),
        ],
        dtype=np.float64,
    )


def _diba_model(seed: int, cv: int = 5) -> StackingClassifier:
    """Build deterministic RF + regularized logistic DIBA stacking classifier."""
    lr_pipe = Pipeline(
        [
            ("imp", SimpleImputer(strategy="median", add_indicator=True)),
            ("sc", StandardScaler()),
            ("lr", LogisticRegression(max_iter=1000)),
        ]
    )
    rf = RandomForestClassifier(
        n_estimators=100, random_state=seed, n_jobs=1
    )
    return StackingClassifier(
        estimators=[("rf", rf), ("lr", lr_pipe)],
        final_estimator=LogisticRegression(max_iter=1000),
        stack_method="predict_proba",
        cv=cv,
    )


def diba_auc(
    features: np.ndarray | Sequence[Sequence[float]],
    labels: np.ndarray | Sequence[int],
    seeds: Sequence[int] = (9001, 9002, 9003, 9004, 9005),
) -> tuple[float, list[float]]:
    """Evaluate held-out DIBA stacking ROC-AUC across stratified 50/50 splits.

    Adapts inner stacking cross-validation splits (``min(5, min_class // 2)``)
    when sample counts are small while requiring at least 4 samples per class.

    Args:
        features: Feature matrix ``[N, D]``.
        labels: Binary membership labels ``[N]`` in ``{0, 1}``.
        seeds: Random seeds defining stratified 50/50 evaluation splits.

    Returns:
        Tuple ``(mean_auc, per_seed_aucs)``.

    Raises:
        ValueError: If shapes mismatch, labels are non-binary, or any class has
            fewer than 4 samples.
    """
    x_mat = np.asarray(features, dtype=np.float64)
    y_vec = np.asarray(labels, dtype=int)
    if x_mat.ndim != 2 or len(x_mat) != len(y_vec):
        raise ValueError(
            f"Expected aligned [N, D] features and [N] labels, "
            f"got {x_mat.shape} and {y_vec.shape}"
        )
    if not set(np.unique(y_vec).tolist()).issubset({0, 1}):
        raise ValueError("labels must contain only binary values 0 and 1")
    min_class = int(min((y_vec == 0).sum(), (y_vec == 1).sum()))
    if min_class < 4:
        raise ValueError(
            "diba_auc requires at least 4 samples per class for 50/50 "
            "stratified stacking evaluation"
        )
    cv_eff = min(5, min_class // 2)
    aucs: list[float] = []
    for seed in seeds:
        x_a, x_b, y_a, y_b = train_test_split(
            x_mat,
            y_vec,
            test_size=0.5,
            stratify=y_vec,
            random_state=seed,
        )
        clf = _diba_model(seed, cv=cv_eff).fit(x_a, y_a)
        aucs.append(float(roc_auc_score(y_b, clf.predict_proba(x_b)[:, 1])))
    return float(np.mean(aucs)), aucs


def drop_overlapping_prompts(
    member_prompts: Sequence[str],
    nonmember_prompts: Sequence[str],
) -> tuple[np.ndarray, np.ndarray, int]:
    """Filter out any prompt strings shared across member and non-member pools.

    Args:
        member_prompts: Prompt strings for member records.
        nonmember_prompts: Prompt strings for non-member records.

    Returns:
        Tuple ``(keep_member_mask, keep_nonmember_mask, n_dropped_strings)``.
    """
    common = set(member_prompts) & set(nonmember_prompts)
    keep_m = np.array([p not in common for p in member_prompts], dtype=bool)
    keep_nm = np.array(
        [p not in common for p in nonmember_prompts], dtype=bool
    )
    return keep_m, keep_nm, len(common)


def _hash_hh(states: np.ndarray) -> tuple[int, bytes]:
    """Hash a ``[K, 144]`` state array by member count and byte content."""
    arr = np.ascontiguousarray(np.asarray(states, dtype=np.int8))
    return (int(arr.shape[0]), arr.tobytes())


def _copy_excess_py(
    syn_states: Sequence[np.ndarray],
    train_states: Sequence[np.ndarray],
    test_states: Sequence[np.ndarray],
) -> tuple[float, float, float]:
    """Pure-Python exact household copy excess against training set."""
    train = {_hash_hh(s) for s in train_states}
    frac_syn = (
        float(np.mean([_hash_hh(s) in train for s in syn_states]))
        if len(syn_states)
        else 0.0
    )
    frac_test = (
        float(np.mean([_hash_hh(s) in train for s in test_states]))
        if len(test_states)
        else 0.0
    )
    return frac_syn - frac_test, frac_syn, frac_test


def copy_excess(
    syn_states: Sequence[np.ndarray],
    train_states: Sequence[np.ndarray],
    test_states: Sequence[np.ndarray],
) -> tuple[float, float, float]:
    """Compute exact household memorization excess over held-out baseline.

    Args:
        syn_states: Generated synthetic ``[K, 144]`` arrays.
        train_states: Training ``[K, 144]`` arrays.
        test_states: Held-out test ``[K, 144]`` arrays.

    Returns:
        Tuple ``(excess, frac_syn_in_train, frac_test_in_train)``.
    """
    mode = _occ_backend()
    if mode == "python":
        return _copy_excess_py(syn_states, train_states, test_states)
    rs = _OCC_RS.rlvr.copy_excess(syn_states, train_states, test_states)
    if mode == "shadow":
        py = _copy_excess_py(syn_states, train_states, test_states)
        if any(abs(a - b) > 1e-12 for a, b in zip(py, rs)):
            raise AssertionError("copy_excess shadow mismatch")
    return rs


def _near_copy_count_py(
    syn_states: Sequence[np.ndarray],
    syn_stratum: Sequence[Any],
    train_states: Sequence[np.ndarray],
    train_stratum: Sequence[Any],
    thr: float = 0.85,
) -> int:
    """Count synthetic schedules within Hamming similarity ``>= thr``."""
    by_pool: dict[tuple[int, Any], list[np.ndarray]] = {}
    for st, stratum in zip(train_states, train_stratum):
        arr = np.asarray(st)
        by_pool.setdefault((int(arr.shape[0]), stratum), []).append(
            arr.reshape(-1)
        )
    count = 0
    for st, stratum in zip(syn_states, syn_stratum):
        arr = np.asarray(st)
        flat = arr.reshape(-1)
        pool = by_pool.get((int(arr.shape[0]), stratum))
        if not pool:
            continue
        pool_mat = np.stack(pool)
        cos = (pool_mat == flat[None, :]).sum(1) / float(flat.size)
        if (cos >= thr).any():
            count += 1
    return count


def near_copy_count(
    syn_states: Sequence[np.ndarray],
    syn_stratum: Sequence[Any],
    train_states: Sequence[np.ndarray],
    train_stratum: Sequence[Any],
    thr: float = 0.85,
) -> int:
    """Count synthetic schedules with same-stratum Hamming similarity >= ``thr``.

    Args:
        syn_states: Generated synthetic ``[K, 144]`` arrays.
        syn_stratum: Stratum keys aligned with ``syn_states``.
        train_states: Training ``[K, 144]`` arrays.
        train_stratum: Stratum keys aligned with ``train_states``.
        thr: Similarity threshold in ``(0, 1]``.

    Returns:
        Integer count of near-duplicate synthetic households.

    Raises:
        ValueError: If stratum lengths mismatch state counts or ``thr`` is
            outside ``(0, 1]``.
    """
    if len(syn_states) != len(syn_stratum):
        raise ValueError("syn_states length must match syn_stratum")
    if len(train_states) != len(train_stratum):
        raise ValueError("train_states length must match train_stratum")
    if not (0.0 < thr <= 1.0):
        raise ValueError(f"thr must lie in (0, 1], got {thr}")
    mode = _occ_backend()
    if mode == "python":
        return _near_copy_count_py(
            syn_states, syn_stratum, train_states, train_stratum, thr=thr
        )
    rs = _OCC_RS.rlvr.near_copy_count(
        syn_states, syn_stratum, train_states, train_stratum, thr=thr
    )
    if mode == "shadow":
        py = _near_copy_count_py(
            syn_states, syn_stratum, train_states, train_stratum, thr=thr
        )
        if py != rs:
            raise AssertionError("near_copy_count shadow mismatch")
    return rs


class ToyNGram:
    """Count-based order-``n`` integer sequence model for privacy audit tests."""

    def __init__(self, order: int = 3, alpha: float = 0.01, v_size: int = 8) -> None:
        """Initialize the n-gram model.

        Args:
            order: Positive context window length.
            alpha: Positive additive Laplace smoothing constant.
            v_size: Positive vocabulary size.

        Raises:
            ValueError: If ``order < 1``, ``alpha <= 0``, or ``v_size < 1``.
        """
        if int(order) < 1:
            raise ValueError(f"order must be >= 1, got {order}")
        if alpha <= 0.0:
            raise ValueError(f"alpha must be > 0, got {alpha}")
        if int(v_size) < 1:
            raise ValueError(f"v_size must be >= 1, got {v_size}")
        self.order = int(order)
        self.alpha = float(alpha)
        self.v_size = int(v_size)
        self.ctx: dict[tuple[int, ...], np.ndarray] = {}

    def fit(self, seqs: Sequence[Sequence[int] | np.ndarray]) -> "ToyNGram":
        """Fit n-gram counts over integer token sequences.

        Args:
            seqs: Sequence of 1D integer sequences with tokens in
                ``[0, v_size - 1]``.

        Returns:
            Fitted ``ToyNGram`` instance.

        Raises:
            ValueError: If any token falls outside ``[0, v_size - 1]``.
        """
        for seq in seqs:
            tokens = [int(x) for x in seq]
            for pos, tok in enumerate(tokens):
                if tok < 0 or tok >= self.v_size:
                    raise ValueError(
                        f"Token {tok} out of range [0, {self.v_size - 1}]"
                    )
                ctx_key = tuple(tokens[max(0, pos - self.order) : pos])
                counts = self.ctx.setdefault(
                    ctx_key, np.zeros(self.v_size, dtype=np.float64)
                )
                counts[tok] += 1.0
        return self

    def token_logp(self, seq: Sequence[int] | np.ndarray) -> np.ndarray:
        """Compute per-token log-probabilities for a sequence.

        Args:
            seq: 1D integer token sequence with tokens in ``[0, v_size - 1]``.

        Returns:
            Float64 array of token log-probabilities.

        Raises:
            ValueError: If any token falls outside ``[0, v_size - 1]``.
        """
        tokens = [int(x) for x in seq]
        out = np.empty(len(tokens), dtype=np.float64)
        for pos, tok in enumerate(tokens):
            if tok < 0 or tok >= self.v_size:
                raise ValueError(
                    f"Token {tok} out of range [0, {self.v_size - 1}]"
                )
            ctx_key = tuple(tokens[max(0, pos - self.order) : pos])
            counts = self.ctx.get(ctx_key)
            if counts is None:
                out[pos] = -np.log(self.v_size)
            else:
                denom = counts.sum() + self.alpha * self.v_size
                out[pos] = np.log((counts[tok] + self.alpha) / denom)
        return out


def main(argv: Sequence[str] | None = None) -> int:
    """Run synthetic planted-member privacy audit demonstration."""
    parser = argparse.ArgumentParser(
        description="Run synthetic membership-inference & memorization audit demo."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run ToyNGram planted-member LoRA-Leak & copy audit demo.",
    )
    args = parser.parse_args(argv)
    if not args.demo:
        parser.print_help()
        return 0

    rng = np.random.RandomState(123)
    members = rng.randint(0, 8, size=(32, 48))
    nonmembers = rng.randint(0, 8, size=(32, 48))
    ref_corpus = rng.randint(0, 8, size=(128, 48))

    ft_model = ToyNGram(order=4, alpha=0.005, v_size=8).fit(members)
    ref_model = ToyNGram(order=4, alpha=1.0, v_size=8).fit(ref_corpus)

    m_scores = lora_leak_score(
        [ft_model.token_logp(s) for s in members],
        [ref_model.token_logp(s) for s in members],
    )
    nm_scores = lora_leak_score(
        [ft_model.token_logp(s) for s in nonmembers],
        [ref_model.token_logp(s) for s in nonmembers],
    )
    auc = roc_auc(m_scores, nm_scores)
    tpr, k_hit, n_m = tpr_at_fpr(m_scores, nm_scores, fpr=0.05)
    cp_hi = cp_upper_one_sided(k_hit, n_m, conf=0.95)
    excess, f_syn, f_test = copy_excess(
        list(members[:4]) + list(nonmembers[:4]),
        list(members),
        list(nonmembers),
    )
    print(
        f"[OK] toy_ngram_roc_auc={auc:.3f} tpr@5%fpr={tpr:.3f} "
        f"cp95_upper={cp_hi:.3f} copy_excess={excess:.3f} "
        f"(syn={f_syn:.3f}, test={f_test:.3f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
