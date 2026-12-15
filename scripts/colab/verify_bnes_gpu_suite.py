"""Google Colab T4 GPU parity and speedup verification for OpenUBEM Tracks 1-2."""
from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import torch
from scipy.stats import qmc

EMBEDDED_PKG_B64: str = ""


def _prepare_package() -> Path:
    """Extract uploaded or embedded package archive and add stub root init."""
    pkg_root = Path("/content/pkg")
    pkg_root.mkdir(parents=True, exist_ok=True)
    archive = Path("/content/openubem_bnes_pkg.tar.gz")
    if EMBEDDED_PKG_B64:
        raw_bytes = base64.b64decode(EMBEDDED_PKG_B64.encode("ascii"))
        with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz") as tf:
            tf.extractall(pkg_root)
    elif archive.is_file():
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(pkg_root)
    else:
        raise FileNotFoundError(
            f"Missing package archive {archive} and EMBEDDED_PKG_B64 is empty"
        )
    init_file = pkg_root / "openubem" / "__init__.py"
    init_file.write_text('"""Minimal Colab package stub."""\n', encoding="utf-8")
    if str(pkg_root) not in sys.path:
        sys.path.insert(0, str(pkg_root))
    return pkg_root


def _check_gpu() -> dict[str, Any]:
    """Verify CUDA GPU allocation and record device metadata."""
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU unavailable; verify Colab runtime uses --gpu T4")
    smi = subprocess.run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return {
        "cuda_available": True,
        "device_name": str(torch.cuda.get_device_name(0)),
        "nvidia_smi": smi.stdout.strip(),
        "torch_version": str(torch.__version__),
    }


def _benchmark_comfort() -> dict[str, Any]:
    """Benchmark Fanger PMV/PPD and VTT mould batch parity on CPU vs CUDA."""
    from openubem.comfort.metrics import fanger_pmv_ppd, vtt_mould_index_batch

    rng = np.random.default_rng(2026)
    n_h, n_z = 8760, 500
    ta = rng.uniform(16.0, 29.0, size=(n_h, n_z))
    tr = ta + rng.uniform(-1.5, 1.5, size=(n_h, n_z))
    rh = rng.uniform(35.0, 80.0, size=(n_h, n_z))

    # Warm up CUDA context before timing.
    fanger_pmv_ppd(ta[:10, :10], tr[:10, :10], rh[:10, :10], 69.8, 0.7, device="cuda")
    torch.cuda.synchronize()

    t0 = time.perf_counter()
    pmv_cpu, ppd_cpu = fanger_pmv_ppd(ta, tr, rh, 69.8, 0.7, device="cpu")
    pmv_cpu_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    pmv_gpu, ppd_gpu = fanger_pmv_ppd(ta, tr, rh, 69.8, 0.7, device="cuda")
    torch.cuda.synchronize()
    pmv_gpu_s = time.perf_counter() - t1

    max_d_pmv = float(np.max(np.abs(pmv_cpu - pmv_gpu)))
    max_d_ppd = float(np.max(np.abs(ppd_cpu - ppd_gpu)))
    assert max_d_pmv < 1e-5, f"PMV parity failed: {max_d_pmv}"
    assert max_d_ppd < 1e-4, f"PPD parity failed: {max_d_ppd}"

    t_surf = rng.uniform(9.0, 21.0, size=(n_h, n_z))
    rh_surf = rng.uniform(60.0, 97.0, size=(n_h, n_z))

    t2 = time.perf_counter()
    vtt_cpu = vtt_mould_index_batch(t_surf, rh_surf, "sensitive", device="cpu")
    vtt_cpu_s = time.perf_counter() - t2

    t3 = time.perf_counter()
    vtt_gpu = vtt_mould_index_batch(t_surf, rh_surf, "sensitive", device="cuda")
    torch.cuda.synchronize()
    vtt_gpu_s = time.perf_counter() - t3

    max_d_vtt = float(np.max(np.abs(vtt_cpu - vtt_gpu)))
    assert max_d_vtt < 1e-4, f"VTT parity failed: {max_d_vtt}"

    return {
        "shape": [n_h, n_z],
        "pmv_cpu_s": round(pmv_cpu_s, 4),
        "pmv_gpu_s": round(pmv_gpu_s, 4),
        "pmv_speedup": round(pmv_cpu_s / max(1e-6, pmv_gpu_s), 2),
        "max_abs_diff_pmv": max_d_pmv,
        "max_abs_diff_ppd": max_d_ppd,
        "vtt_cpu_s": round(vtt_cpu_s, 4),
        "vtt_gpu_s": round(vtt_gpu_s, 4),
        "vtt_speedup": round(vtt_cpu_s / max(1e-6, vtt_gpu_s), 2),
        "max_abs_diff_vtt": max_d_vtt,
    }


def _benchmark_sa_uq() -> dict[str, Any]:
    """Benchmark Morris, PCE+GP surrogate, CUDA Jansen Sobol, CRN, and Shapley."""
    from openubem.analysis.morris import (
        ParameterSpec,
        analyze_morris,
        sample_morris_optimal,
    )
    from openubem.analysis.surrogate_uq import (
        BlendedSurrogate,
        jansen_sobol_linear_pce_gpu,
        paired_crn_compare,
        shapley_attribution,
        true_range_coverage,
    )

    k = 12
    params = [
        ParameterSpec(f"p_{i:02d}", 0.5, 2.5, scale="linear") for i in range(k)
    ]
    x_u, _ = sample_morris_optimal(
        params, r_final=20, num_levels=4, r_candidates=80, seed=42
    )
    y_m = 6.0 * x_u[:, 0] + 3.0 * (x_u[:, 1] ** 2) + 2.0 * x_u[:, 2] * x_u[:, 3]
    morris_cpu = analyze_morris(x_u, y_m, params, n_boot=500, seed=42, device="cpu")
    morris_gpu = analyze_morris(x_u, y_m, params, n_boot=500, seed=42, device="cuda")
    assert morris_cpu["active_names"] == morris_gpu["active_names"]

    x_sobol = qmc.Sobol(d=k, scramble=True, seed=17).random_base2(7)
    y_sobol = (
        6.0 * x_sobol[:, 0]
        + 3.0 * (x_sobol[:, 1] ** 2)
        + 2.0 * x_sobol[:, 2] * x_sobol[:, 3]
    )
    surr = BlendedSurrogate(k=k, q2_threshold=0.95, seed=17).fit(x_sobol, y_sobol)
    assert surr.method == "surrogate", f"Expected surrogate, got {surr.method}"

    m_qmc = 16384
    t0 = time.perf_counter()
    s1_cpu, st_cpu = jansen_sobol_linear_pce_gpu(
        surr.pce.intercept_,
        surr.pce.weights_,
        surr.pce.term_specs_,
        k=k,
        m_qmc=m_qmc,
        seed=17,
        device="cpu",
    )
    sobol_cpu_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    s1_gpu, st_gpu = jansen_sobol_linear_pce_gpu(
        surr.pce.intercept_,
        surr.pce.weights_,
        surr.pce.term_specs_,
        k=k,
        m_qmc=m_qmc,
        seed=17,
        device="cuda",
    )
    torch.cuda.synchronize()
    sobol_gpu_s = time.perf_counter() - t1

    max_d_s1 = float(np.max(np.abs(s1_cpu - s1_gpu)))
    max_d_st = float(np.max(np.abs(st_cpu - st_gpu)))
    assert max_d_s1 < 1e-5, f"Sobol S1 parity failed: {max_d_s1}"
    assert max_d_st < 1e-5, f"Sobol ST parity failed: {max_d_st}"

    rng = np.random.default_rng(99)
    base = 120.0 + rng.normal(0.0, 12.0, size=400)
    crn = paired_crn_compare(
        {
            "BASE": base,
            "CTL": base * 0.80,
            "HP": base * 0.45,
            "GLZ": base * 0.88,
            "HP_GLZ_PPL": base * 0.38,
        },
        baseline_key="BASE",
    )
    assert crn["pairwise_dominance"]["HP"]["CTL"] == 1.0

    shp = shapley_attribution(
        {
            frozenset(): 100.0,
            frozenset({"HP"}): 50.0,
            frozenset({"GLZ"}): 85.0,
            frozenset({"PPL"}): 90.0,
            frozenset({"HP", "GLZ"}): 42.0,
            frozenset({"HP", "PPL"}): 44.0,
            frozenset({"GLZ", "PPL"}): 77.0,
            frozenset({"HP", "GLZ", "PPL"}): 36.0,
        },
        ["HP", "GLZ", "PPL"],
    )
    assert shp["additivity_error"] < 1e-9

    cov = true_range_coverage(
        np.linspace(1.0, 10.0, 20), np.full(20, 1.5), np.full(20, 9.5)
    )
    assert cov["within_target_band"] is True

    return {
        "morris_active_count": len(morris_gpu["active_names"]),
        "surrogate_q2_best": round(float(surr.q2_best), 6),
        "sobol_m_qmc": m_qmc,
        "sobol_cpu_s": round(sobol_cpu_s, 4),
        "sobol_gpu_s": round(sobol_gpu_s, 4),
        "sobol_speedup": round(sobol_cpu_s / max(1e-6, sobol_gpu_s), 2),
        "max_abs_diff_s1": max_d_s1,
        "max_abs_diff_st": max_d_st,
        "shapley_additivity_error": shp["additivity_error"],
        "picp_90": cov["picp_90"],
    }


def main() -> None:
    """Run all GPU verification checks and write JSON artifact."""
    gpu_info = _check_gpu()
    _prepare_package()
    comfort = _benchmark_comfort()
    sa_uq = _benchmark_sa_uq()
    report = {
        "status": "PASS",
        "gpu": gpu_info,
        "comfort": comfort,
        "sa_uq": sa_uq,
    }
    out_path = Path("/content/bnes_gpu_verification.json")
    payload = json.dumps(report, indent=2)
    out_path.write_text(payload, encoding="utf-8")
    print("===JSON_BEGIN===")
    print(payload)
    print("===JSON_END===")


if __name__ == "__main__":
    main()
