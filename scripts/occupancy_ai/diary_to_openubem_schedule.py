"""Bridge 10-minute synthetic household diaries to OpenUBEM 8,760h schedules.

Converts ``[K, 144]`` 04:00->04:00 household activity matrices into matched 24h
and 8,760h presence, appliance, and heating-setpoint trajectories, then feeds
OpenUBEM's conserved internal-gain schedule builder
(``openubem.semantic.european_schedules.build_step8_gain_series``).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import Any, Sequence

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.occupancy_ai.household_codecs import (  # noqa: E402
    IS_HOME,
    N_SLOTS,
    make_synthetic_household,
)

HOURS_PER_YEAR: int = 8760
BASE_GAIN_W_M2: float = 3.0
VALID_REGIMES: tuple[str, ...] = ("const20", "setback18")
SETBACK_EMPTY_C: float = 18.0
SETBACK_OCC_C: float = 20.0
APPLIANCE_FRAC: np.ndarray = np.array(
    [0.05, 0.30, 0.70, 1.00, 0.50, 0.00, 0.00, 0.00],
    dtype=np.float64,
)
_EU_SCHEDULES_MOD: Any = None


def _load_european_schedules() -> Any:
    """Load ``openubem.semantic.european_schedules`` without ``eppy`` side effects."""
    global _EU_SCHEDULES_MOD
    existing = sys.modules.get("openubem.semantic.european_schedules")
    if existing is not None:
        return existing
    if _EU_SCHEDULES_MOD is not None:
        return _EU_SCHEDULES_MOD
    mod_path = _REPO_ROOT / "openubem" / "semantic" / "european_schedules.py"
    spec = importlib.util.spec_from_file_location(
        "openubem.semantic.european_schedules",
        mod_path,
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load european_schedules from {mod_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _EU_SCHEDULES_MOD = module
    return module


def diary_to_8760(
    states: np.ndarray,
    regime: str = "setback18",
) -> dict[str, np.ndarray]:
    """Convert ``[K, 144]`` 04:00->04:00 states into 24h and tiled 8,760h schedules.

    ``setback18`` applies away-hour setback only: ``18.0 C`` when all members
    are away during an hour, and ``20.0 C`` whenever any member is home
    (including sleeping). The 8,760h series repeats the 24h profile 365 times.

    Args:
        states: Integer activity array of shape ``[K, 144]`` on the 04:00 grid
            with state indices in ``[0, 7]``.
        regime: Heating setpoint regime (``"const20"`` or ``"setback18"``).

    Returns:
        Dictionary containing 24h (``presence_24``, ``appliance_24``,
        ``setpoint_24``) and 365-day tiled 8,760h (``presence``,
        ``appliance``, ``setpoint``) NumPy arrays.

    Raises:
        ValueError: If ``regime`` is invalid, ``states`` lacks shape
            ``[K, 144]``, or any state index falls outside ``[0, 7]``.
    """
    if regime not in VALID_REGIMES:
        raise ValueError(
            f"Unsupported regime={regime!r}; expected {VALID_REGIMES}"
        )
    st = np.asarray(states, dtype=np.int8)
    if st.ndim != 2 or st.shape[0] < 1 or st.shape[1] != N_SLOTS:
        raise ValueError(f"Expected [K, 144] states, got {st.shape}")
    if int(st.min()) < 0 or int(st.max()) >= len(IS_HOME):
        raise ValueError(
            "State indices must lie in [0, 7]; mask unobserved -1 rows "
            "before scheduling"
        )

    clock = np.roll(st, 24, axis=1).reshape(st.shape[0], 24, 6)
    home = IS_HOME[clock]
    presence_24 = home.mean(axis=(0, 2)).astype(np.float64)
    empty_hour = (~home).all(axis=(0, 2))
    if regime == "const20":
        setpoint_24 = np.full(24, SETBACK_OCC_C, dtype=np.float64)
    else:
        setpoint_24 = np.where(
            empty_hour, SETBACK_EMPTY_C, SETBACK_OCC_C
        ).astype(np.float64)
    app_slot = APPLIANCE_FRAC[clock].max(axis=0)
    appliance_24 = app_slot.mean(axis=1).astype(np.float64)
    return {
        "presence_24": presence_24,
        "appliance_24": appliance_24,
        "setpoint_24": setpoint_24,
        "presence": np.tile(presence_24, 365),
        "appliance": np.tile(appliance_24, 365),
        "setpoint": np.tile(setpoint_24, 365),
    }


def build_openubem_internal_gain_schedule(
    states: np.ndarray,
    sensitivity_f: float = 0.50,
    chaining_rule: str = "synthetic_diary_repeat_365d",
    regime: str = "setback18",
) -> dict[str, Any]:
    """Derive conserved OpenUBEM internal-gain W/m^2 series from a diary.

    Args:
        states: Integer activity array of shape ``[K, 144]``.
        sensitivity_f: Occupancy sensitivity factor in
            ``(0.00, 0.15, 0.30, 0.50, 1.00)``.
        chaining_rule: Named annual chaining rule recorded for provenance.
        regime: Heating setpoint regime (``"const20"`` or ``"setback18"``).

    Returns:
        Dictionary merging 24h/8,760h schedules with conserved ``phi_int_w_m2``,
        ``mean_phi_int_w_m2``, ``zero_presence_days``, ``sensitivity_f``,
        ``chaining_rule``, and ``regime``.
    """
    sched = diary_to_8760(states, regime=regime)
    eu_sched = _load_european_schedules()
    phi_int, zero_days = eu_sched.build_step8_gain_series(
        sched["presence"],
        sensitivity_f,
        chaining_rule=chaining_rule,
    )
    return {
        **sched,
        "phi_int_w_m2": phi_int,
        "mean_phi_int_w_m2": float(phi_int.mean()),
        "zero_presence_days": zero_days,
        "sensitivity_f": float(sensitivity_f),
        "chaining_rule": chaining_rule,
        "regime": regime,
    }


def _write_csv_atomic(values: np.ndarray, path: Path) -> tuple[Path, str]:
    """Atomically persist a 1D float series and return its SHA-256 hex digest."""
    arr = np.asarray(values, dtype=np.float64)
    if arr.shape != (HOURS_PER_YEAR,):
        raise ValueError(f"Expected {HOURS_PER_YEAR} hourly values, got {arr.shape}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    np.savetxt(tmp_path, arr, fmt="%.12g", delimiter=",")
    os.replace(tmp_path, path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, digest


def export_openubem_schedule_bundle(
    states: np.ndarray,
    out_dir: Path | str,
    household_id: str,
    regime: str = "setback18",
    sensitivity_f: float = 0.50,
    chaining_rule: str = "synthetic_diary_repeat_365d",
) -> dict[str, Any]:
    """Write conserved OpenUBEM schedule CSV artifacts and a SHA-256 manifest.

    Args:
        states: Integer activity array of shape ``[K, 144]``.
        out_dir: Destination directory for exported CSV and JSON artifacts.
        household_id: Identifier prefix for output filenames.
        regime: Heating setpoint regime (``"const20"`` or ``"setback18"``).
        sensitivity_f: Occupancy sensitivity factor.
        chaining_rule: Named annual chaining convention.

    Returns:
        Manifest dictionary with file paths, SHA-256 checksums, and provenance.
    """
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    bundle = build_openubem_internal_gain_schedule(
        states,
        sensitivity_f=sensitivity_f,
        chaining_rule=chaining_rule,
        regime=regime,
    )
    eu_sched = _load_european_schedules()
    gain_path, gain_sha = eu_sched.write_gain_csv_atomic(
        bundle["phi_int_w_m2"],
        out_path / f"{household_id}_gain_wm2.csv",
    )
    pres_path, pres_sha = _write_csv_atomic(
        bundle["presence"],
        out_path / f"{household_id}_presence_8760.csv",
    )
    app_path, app_sha = _write_csv_atomic(
        bundle["appliance"],
        out_path / f"{household_id}_appliance_8760.csv",
    )
    sp_path, sp_sha = _write_csv_atomic(
        bundle["setpoint"],
        out_path / f"{household_id}_setpoint_8760.csv",
    )
    manifest: dict[str, Any] = {
        "household_id": household_id,
        "provenance": "standard_default",
        "source": "synthetic_diary",
        "regime": regime,
        "sensitivity_f": float(sensitivity_f),
        "chaining_rule": chaining_rule,
        "base_gain_w_m2": BASE_GAIN_W_M2,
        "mean_phi_int_w_m2": bundle["mean_phi_int_w_m2"],
        "zero_presence_days": bundle["zero_presence_days"],
        "files": {
            "gain_wm2": {"path": str(gain_path), "sha256": gain_sha},
            "presence_8760": {"path": str(pres_path), "sha256": pres_sha},
            "appliance_8760": {"path": str(app_path), "sha256": app_sha},
            "setpoint_8760": {"path": str(sp_path), "sha256": sp_sha},
        },
    }
    manifest_path = out_path / f"{household_id}_manifest.json"
    tmp_manifest = manifest_path.with_name(manifest_path.name + ".tmp")
    tmp_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(tmp_manifest, manifest_path)
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    """Run CLI demonstration converting a synthetic household diary to OpenUBEM."""
    parser = argparse.ArgumentParser(
        description="Convert a synthetic [K, 144] diary to OpenUBEM 8,760h schedules."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in-memory synthetic schedule conversion demo.",
    )
    parser.add_argument(
        "--regime",
        default="setback18",
        choices=VALID_REGIMES,
        help="Heating setpoint regime.",
    )
    parser.add_argument(
        "--sensitivity-f",
        type=float,
        default=0.50,
        help="OpenUBEM occupancy sensitivity factor.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Optional output directory to persist CSV and manifest artifacts.",
    )
    args = parser.parse_args(argv)
    if not args.demo:
        parser.print_help()
        return 0

    hh = make_synthetic_household(k_members=2, day="Wkday", seed=42)
    bundle = build_openubem_internal_gain_schedule(
        hh["states"],
        sensitivity_f=args.sensitivity_f,
        regime=args.regime,
    )
    print(
        f"[OK] regime={bundle['regime']} f={bundle['sensitivity_f']:.2f} "
        f"mean_phi_int={bundle['mean_phi_int_w_m2']:.6f} W/m2 "
        f"presence_mean={bundle['presence'].mean():.3f} "
        f"setpoint_min={bundle['setpoint'].min():.1f}C"
    )
    if args.out_dir is not None:
        manifest = export_openubem_schedule_bundle(
            hh["states"],
            out_dir=args.out_dir,
            household_id="demo_hh",
            regime=args.regime,
            sensitivity_f=args.sensitivity_f,
        )
        print(f"[OK] exported manifest={manifest['manifest_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
