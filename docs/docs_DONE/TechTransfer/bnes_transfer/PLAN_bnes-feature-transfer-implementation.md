# PLAN: B-NES Feature Transfer into OpenUBEM (Tracks 1-5)

**Slug:** `bnes_transfer`
**Date:** `2026-12-15`
**Scope:** Wave 1 (Tracks 1-5 + Colab T4 GPU verification) and Wave 2 (Rust comfort & urban ray-tracing accelerators + GLUE calibration) — COMPLETE

---

## 1. Hard Rules for Executor

1. **Protected / frozen paths (NEVER modify):** `docs/docs_VALIDATION/`, `openubem/semantic/building_classifier.py`, `openubem/viz/viewer_export.py`, `openubem/viz/basemap_raster.py`, `openubem/data/fixtures/fusion/`, `main.py`, `openubem/data/scenarios/measures.json`, `openubem/scenarios/campaign.py`.
2. **Keep `openubem/gpusim/` isolated:** Do not modify or import across `openubem/gpusim/`; `tests/gpusim/test_isolation.py` must pass.
3. **Default parity (opt-in hooks):** Any hooks into `openubem/idf/outputs.py`, `openubem/simulation/runner.py`, and `openubem/simulation/parallel.py` must be opt-in and default-OFF so existing Stage 1-5 outputs stay byte-identical.
4. **Coding standards:** PEP 8 (`<= 88` chars/line), Python type hints on all parameters and return types, grouped/sorted imports (`stdlib -> third-party -> local`), Google-style docstrings on all classes/functions/methods, parameterized SQL (`?` placeholders only), zero `eval`/`exec`/`pickle`, zero hardcoded credentials.
5. **License & IP hygiene:** Apache-2.0 OR MIT clean-room implementations grounded in peer-reviewed standards and literature. Zero site-specific private data, council identifiers, or room names.
6. **Offline test hygiene:** Zero live network calls in `tests/`. All tests run via `.venv/bin/pytest`.
7. **Colab GPU hygiene (`docs/COMPUTE_RESOURCES.md`):** Use `colab` CLI with `--gpu T4`, upload only open-source package code (`openubem/comfort`, `openubem/analysis`), verify `nvidia-smi` + `torch.cuda.is_available()`, download result JSON, and immediately terminate via `colab stop` + verify `Active assignments: 0`.

---

## 2. File Layout

### New Modules
- `openubem/comfort/__init__.py`
- `openubem/comfort/metrics.py`
- `openubem/comfort/sql_reader.py`
- `openubem/analysis/__init__.py`
- `openubem/analysis/morris.py`
- `openubem/analysis/surrogate_uq.py`
- `openubem/scenarios/diff_check.py`
- `openubem/scenarios/ashp_retrofit.py`
- `openubem/results/dynamic_carbon.py`
- `openubem/acquisition/open_meteo_epw.py`
- `openubem/microclimate/bem_handoff.py`
- `openubem/simulation/cache_guard.py`
- `openubem/viz/explorer_bundle.py`
- `openubem/microclimate/urban_raytrace.py`
- `openubem/analysis/glue_calibration.py`
- `scripts/colab/verify_bnes_gpu_suite.py`

### Rust Crates & PyO3 Bindings (Wave 2, Zero New Dependencies)
- `crates/openubem-microclimate/src/comfort.rs`
- `crates/openubem-microclimate/src/lib.rs`
- `crates/openubem-shading/src/bvh.rs`
- `crates/openubem-shading/src/env_raytrace.rs`
- `crates/openubem-shading/src/lib.rs`
- `crates/openubem-py/src/microclimate_ffi.rs`
- `crates/openubem-py/src/shading_ffi.rs`
- `crates/openubem-py/src/lib.rs`
- `openubem/_rust.py`

### Opt-In Hooks & Exports in Existing Modules
- `openubem/idf/outputs.py` (`include_hygrothermal: bool = False`)
- `openubem/simulation/runner.py` (`max_err_bytes: int | None = None`)
- `openubem/simulation/parallel.py` (`verify_fingerprint: bool = False`, `max_err_bytes: int | None = None`)
- `openubem/comfort/metrics.py` (`use_rust: bool | None = None`, auto-dispatch)
- `openubem/analysis/__init__.py` (GLUE calibration exports)

### New Offline Test Suites & Handoff Prompt
- `tests/test_comfort_metrics.py`
- `tests/test_analysis_sa_uq.py`
- `tests/test_scenarios_bnes_extensions.py`
- `tests/test_dynamic_carbon.py`
- `tests/test_open_meteo_and_handoff.py`
- `tests/test_cache_guard_and_explorer.py`
- `tests/test_rust_bnes_wave2.py`
- `tests/test_glue_calibration.py`
- `docs/docs_DONE/TechTransfer/bnes_transfer/Prompt/PROMPT_MANAGER_bnes_transfer.md`

---

## 3. Pinned Dependencies

Core runtime: `numpy`, `scipy`, `pandas`, `scikit-learn`, `torch` (optional GPU/CUDA/MPS acceleration with pure-NumPy CPU fallback), Python standard library (`sqlite3`, `hashlib`, `gzip`, `base64`, `json`, `html`, `re`).

---

## 4. Design Facts & Standards Citations

- **Track 1 (Indoor Comfort & Mould Screening):**
  - `ISO 7730:2005` Annex D: Fanger PMV/PPD (30-step iterative clothing surface temperature).
  - `CIBSE TM52:2013` & `BS EN 16798-1:2019`: exponentially weighted running mean outdoor temperature (`0.2 * T_prev + 0.8 * T_rm,prev`), adaptive upper limit `T_max = 0.33 * T_rm + 18.8 + delta_cat`, three overheating criteria (`>= 2 of 3` fails), and winter operative temperature thresholds (`18.0 C`, `19.0 C`, `20.0 C`).
  - `Viitanen & Ojanen (2007)` VTT Mould Index (`0..6` scale) and `BS EN ISO 13788` `f_Rsi` 2D corner thermal bridge surface humidity (screening only; never fabric clearance).
- **Track 2 (Sensitivity, Surrogate UQ, Paired CRN, Shapley & Retrofits):**
  - `Campolongo et al. (2007, 2011)` & `Ruano et al. (2012)`: optimal Morris trajectories via Euclidean spread + 1-swap search; `Sarrazin et al. (2016)` `mu*` / `sigma` active-factor cutoff with `Spearman` and `Savage` rank correlation convergence checks.
  - `Saltelli et al. (2010)` / `Jansen (1999)`: Owen-scrambled QMC Sobol `S1` and `ST` on `SparsePCEModel` (degree-2 Legendre + `LassoCV`) and `DetrendedARDGPModel` (Ridge + ARD Matern-5/2 GP) with `Q^2 >= 0.95` gate and Kolmogorov-Smirnov PAWN fallback.
  - `Shapley (1953)`: exact order-independent coalition attribution (`2^K`) and non-additive interaction ratio `R_int`.
  - Air-to-water ASHP retrofit sizing (`15-25 L/kW` buffer rule, mandatory non-blank defrost control, SPF plausibility bounds `2.0..4.0`) and programmatic IDF diff verification.
- **Track 3 (Multi-Basis Dynamic Carbon & Winter Peak Demand):**
  - Snapshot intensity, multi-year decarbonisation trajectory, and hourly time-varying intensity covariance (`peak_covariance_ratio`) plus winter evening peak (`16:00-19:00`).
- **Track 4 (Key-Free ERA5/Open-Meteo Weather & Env-to-BEM Handoff):**
  - `Ridley, Boland & Lauret (2010)` BRL and `Engerer (2015)` GHI-to-DNI/DHI split with `zenith > 85 deg` DNI cutoff; `Walton (1983)` horizontal IR; `BS EN ISO 15927-3` Wind-Driven Rain index; non-destructive EPW air-temp morphing preserving radiation byte-identity via SHA-256.
- **Track 5 (Safe Caching, Log Caps & Offline Explorer Bundle):**
  - SHA-256 input fingerprinting (`idf + epw + ep_version`), atomic `eplusout.err` head+tail truncation cap, and single-file gzip+base64 `DecompressionStream("gzip")` + `iframe.srcdoc` offline `WCAG 2.2 AA` explorer builder.

---

## 5. Tasks

- **T01:** Write this master implementation plan.
- **T02:** Implement `openubem/comfort/` (`metrics.py`, `sql_reader.py`), opt-in `include_hygrothermal` in `openubem/idf/outputs.py`, and `tests/test_comfort_metrics.py`.
- **T03:** Implement `openubem/analysis/` (`morris.py`, `surrogate_uq.py`), `openubem/scenarios/diff_check.py`, `openubem/scenarios/ashp_retrofit.py`, and unit tests.
- **T04:** Implement `openubem/results/dynamic_carbon.py` and `tests/test_dynamic_carbon.py`.
- **T05:** Implement `openubem/acquisition/open_meteo_epw.py`, `openubem/microclimate/bem_handoff.py`, and `tests/test_open_meteo_and_handoff.py`.
- **T06:** Implement `openubem/simulation/cache_guard.py`, opt-in hooks in `runner.py`/`parallel.py`, `openubem/viz/explorer_bundle.py`, and `tests/test_cache_guard_and_explorer.py`.
- **T07:** Run full local offline pytest regression suite (new + existing tests + `gpusim` isolation).
- **T08:** Run `scripts/colab/verify_bnes_gpu_suite.py` on Google Colab T4 GPU via `colab` CLI, verify CPU-vs-GPU parity & speedup, download JSON artifact, and verify zero active Colab sessions.
- **T09:** Populate Section 7 Progress Log, run scoped git status audit, and deliver final summary.
- **T10:** Pure-Rust comfort/mould kernels (`crates/openubem-microclimate/src/comfort.rs`) + PyO3 FFI + `openubem/comfort/metrics.py` Rust auto-dispatch.
- **T11:** Pure-Rust urban ray-tracing (`crates/openubem-shading/src/bvh.rs` `closest_hit` + `env_raytrace.rs`: BRE BR 209:2022 VSC, 1-bounce Lambertian reflection, BS EN ISO 15927-3 WDR obstruction) + PyO3 FFI + `openubem/microclimate/urban_raytrace.py`.
- **T12:** Opt-in fail-closed GLUE sensor calibration (`openubem/analysis/glue_calibration.py`).
- **T13:** Release `maturin develop --release --locked` build into `.venv` + Cargo tests.
- **T14:** Wave 2 offline parity & calibration test suites + PEP 8 (`<= 88` chars) verification.
- **T15:** Measured local M2 Pro Rust vs NumPy benchmarks.
- **T16:** Full offline Cargo + pytest regression suite and scoped git audit.
- **T17:** Update plan progress log and create/update manager handoff prompts.

---

## 6. Stop-and-Report Checkpoints

1. After T06 + T07: All unit & regression tests pass locally with zero protected-path edits.
2. After T08: Colab T4 GPU parity (`max |dPMV| < 1e-5`, `max |dVTT| < 1e-4`, `max |dSobol| < 1e-5`) and clean session teardown (`Active assignments: 0`).

---

## 7. Progress Log

#### T01 - Master Plan Document - completed 2026-12-15
- **Artifacts:** `docs/docs_DONE/TechTransfer/bnes_transfer/PLAN_bnes-feature-transfer-implementation.md`.
- **Test status:** N/A (documentation).

#### T02 - Track 1: Indoor Comfort, Overheating & Mould Risk - completed 2026-12-15
- **Artifacts:** `openubem/comfort/__init__.py`, `openubem/comfort/metrics.py`, `openubem/comfort/sql_reader.py`, opt-in `include_hygrothermal: bool = False` in `openubem/idf/outputs.py`, `tests/test_comfort_metrics.py`.
- **Deviations:** None; ISO 7730, TM52, EN 16798-1, and VTT batch kernels implemented in both NumPy CPU and PyTorch GPU paths.
- **Test status:** `6 passed` in `tests/test_comfort_metrics.py` (including golden SQL `r1_single_zone.sql`, synthetic RH SQL, empty-SQL error guard, and default-OFF `outputs.py` parity).

#### T03 - Track 2: Sensitivity Analysis, Surrogate UQ, Paired-CRN, Shapley & Retrofit Guards - completed 2026-12-15
- **Artifacts:** `openubem/analysis/__init__.py`, `openubem/analysis/morris.py`, `openubem/analysis/surrogate_uq.py`, `openubem/scenarios/diff_check.py`, `openubem/scenarios/ashp_retrofit.py`, `tests/test_analysis_sa_uq.py`, `tests/test_scenarios_bnes_extensions.py`.
- **Test status:** `7 passed` across `tests/test_analysis_sa_uq.py` and `tests/test_scenarios_bnes_extensions.py`.

#### T04 - Track 3: Multi-Basis Dynamic Carbon & Winter Peak Demand - completed 2026-12-15
- **Artifacts:** `openubem/results/dynamic_carbon.py`, `tests/test_dynamic_carbon.py`.
- **Test status:** `3 passed` in `tests/test_dynamic_carbon.py`; `tests/test_results_carbon.py` unchanged and passing.

#### T05 - Track 4: Key-Free ERA5/Open-Meteo Weather & Env-to-BEM Handoff - completed 2026-12-15
- **Artifacts:** `openubem/acquisition/open_meteo_epw.py`, `openubem/microclimate/bem_handoff.py`, `tests/test_open_meteo_and_handoff.py`.
- **Test status:** `2 passed` (100% offline, including zenith>85 DNI=0 guard, SHA-256 EPW radiation byte-identity, ISO 15927-3 WDR, and offline cache fail-closed test).

#### T06 - Track 5: Safe Runner Caching, Log Caps & Offline Explorer Bundle - completed 2026-12-15
- **Artifacts:** `openubem/simulation/cache_guard.py`, opt-in `max_err_bytes` in `openubem/simulation/runner.py`, opt-in `verify_fingerprint`/`max_err_bytes` in `openubem/simulation/parallel.py`, `openubem/viz/explorer_bundle.py`, `tests/test_cache_guard_and_explorer.py`.
- **Test status:** `3 passed` in `tests/test_cache_guard_and_explorer.py` (re-verified after `cache_guard.py` line-134 wrap).

#### T07 - Full Offline Regression Suite - completed 2026-12-15
- **Test status:** `183 passed, 0 failed` (`67.18s`) with `ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0` across all 6 new suites (`test_comfort_metrics.py`, `test_analysis_sa_uq.py`, `test_scenarios_bnes_extensions.py`, `test_dynamic_carbon.py`, `test_open_meteo_and_handoff.py`, `test_cache_guard_and_explorer.py`) plus 8 existing regression suites (`test_results_carbon.py`, `test_sim_runner.py`, `test_sim_parallel.py`, `test_scenario_campaign.py`, `test_scenario_measures.py`, `test_microclimate_epw_hourly.py`, `test_microclimate_scenarios.py`, `tests/gpusim/test_isolation.py`).
- **Scope note:** `tests/test_scenario_campaign_wiring.py` requires Windows `OPENUBEM_BASELINE_IDF_DIR` (`ASHRAE901_OfficeMedium_STD2022_Buffalo.idf`) and was excluded from Mac local run.

#### T08 - Google Colab T4 GPU Verification - completed 2026-12-15
- **Artifacts:** `scripts/colab/verify_bnes_gpu_suite.py`, `openubem/outputs/bnes_gpu_verification.json`.
- **Hardware verified:** `Tesla T4` (`15360 MiB`, driver `580.82.07`, PyTorch `2.14.1+cu130`, `cuda_available: true`, `status: "PASS"`).
- **Comfort parity & timing (`8760 x 500` zone-hours):**
  - Fanger PMV/PPD: `8.0059s` CPU vs `0.6084s` T4 GPU (**`13.16x` speedup**), `max_abs_diff_pmv = 8.33e-14`, `max_abs_diff_ppd = 4.45e-12` (passes `< 1e-5` / `< 1e-4`).
  - VTT mould batch: `1.0586s` CPU vs `8.6646s` T4 GPU (`0.12x`), `max_abs_diff_vtt = 0.0` (bit-exact parity; passes `< 1e-4`). Engineering note: keep VTT on CPU for `<= 500`-zone batches because the 8,760-hour sequential loop is dominated by kernel-launch overhead at small widths; use GPU for PMV/PPD and Sobol.
- **Sensitivity & UQ parity & timing (`m_qmc = 16384`):**
  - `morris_active_count = 4`, `surrogate_q2_best = 0.999994` (`>= 0.95`), `shapley_additivity_error = 1.42e-14` (`< 1e-9`), `picp_90 = 0.80`.
  - Jansen Sobol linear PCE: `0.6274s` CPU vs `0.2029s` T4 GPU (**`3.09x` speedup**), `max_abs_diff_s1 = 1.11e-16`, `max_abs_diff_st = 2.78e-17` (passes `< 1e-5`).
- **Session teardown verified:** `colab sessions` -> `No active sessions found on server.`; `colab usage` -> `Active assignments: 0`, `Usage rate: 0.00/hr`, balance `1777.44` compute units.

#### T09 - Final Scoped Audit & Sign-Off - completed 2026-12-15
- **Scoped git audit:** Only the 3 planned opt-in files modified (`openubem/idf/outputs.py`, `openubem/simulation/runner.py`, `openubem/simulation/parallel.py`) plus new Track 1-5 modules, test suites, Colab verifier, and this plan. Zero protected/frozen paths (`docs/docs_VALIDATION/`, `openubem/semantic/building_classifier.py`, `openubem/viz/viewer_export.py`, `openubem/viz/basemap_raster.py`, `openubem/data/fixtures/fusion/`, `main.py`, `openubem/data/scenarios/measures.json`, `openubem/scenarios/campaign.py`, `openubem/gpusim/`) touched.
- **Overall Wave 1 status:** All 5 tracks implemented, locally verified (`183 passed, 0 failed`), and GPU-verified (`PASS` on Tesla T4 with clean teardown).

#### T10 - Pure-Rust Comfort & Mould Accelerators - completed 2026-12-15
- **Artifacts:** `crates/openubem-microclimate/src/comfort.rs`, `crates/openubem-microclimate/src/lib.rs`, `crates/openubem-py/src/microclimate_ffi.rs`, `crates/openubem-py/src/lib.rs`, `openubem/_rust.py`, `openubem/comfort/metrics.py`.
- **Details:** Added Rayon-parallel ISO 7730 `fanger_pmv_ppd_batch` and Viitanen & Ojanen (2007) `vtt_mould_index_batch` kernels (`OPENUBEM_RUST_BACKEND` auto/on/shadow/off + `use_rust` override); `vtt_mould_index_batch(device="auto")` routes to CPU/Rust instead of slow Python-loop GPU.

#### T11 - Pure-Rust Urban Ray-Tracing Extensions - completed 2026-12-15
- **Artifacts:** `crates/openubem-shading/src/bvh.rs` (`orig_tri_indices`, `closest_hit`), `crates/openubem-shading/src/env_raytrace.rs` (`build_reinhart_sky`, `compute_bre_vsc`, `compute_one_bounce_reflection`, `iso15927_obstruction_factor`, `compute_wdr_obstruction`), `crates/openubem-shading/src/lib.rs`, `crates/openubem-py/src/shading_ffi.rs`, `openubem/microclimate/urban_raytrace.py`.
- **Details:** Clean-room dual-licensed Rust/CWBVH8 kernels with transparent pure-NumPy fallbacks when `OPENUBEM_RUST_BACKEND="off"` or `_openubem_rust` is absent.

#### T12 - Opt-In Fail-Closed GLUE Sensor Calibration - completed 2026-12-15
- **Artifacts:** `openubem/analysis/glue_calibration.py` (`GlueThresholds`, `compute_ashrae14_metrics`, `load_hourly_sensor_table`, `evaluate_sensor_residuals`, `evaluate_glue_acceptance`), `openubem/analysis/__init__.py`.
- **Details:** Enforces exact `(n - p)` ASHRAE 14 DOF, CSV/Parquet sensor loading with `"observed"` provenance, train/holdout residual stratification, and fail-closed rejection (never relaxes thresholds or promotes diagnostic min-loss on failure).

#### T13 - Rust Release Build & Cargo Unit Tests - completed 2026-12-15
- **Build:** `maturin develop --release --locked -m crates/openubem-py/Cargo.toml` built `openubem-rust-0.1.0` (`cp310-abi3-macosx_11_0_arm64`, `1m 41s`, `Cargo.toml`/`Cargo.lock` untouched).
- **Test status:** `12 passed, 0 failed` (`openubem-microclimate`: 4, `openubem-py`: 3, `openubem-shading`: 5); all 5 new `_openubem_rust` FFI symbols verified importable.

#### T14 - Wave 2 Parity Tests & Style Verification - completed 2026-12-15
- **Artifacts:** `tests/test_rust_bnes_wave2.py`, `tests/test_glue_calibration.py`.
- **Test status:** `9 passed` (`test_rust_bnes_wave2.py` re-verified `5 passed` after dead-ternary cleanup); `OVER_88: []` across all 7 Wave 2 `.py` files.

#### T15 - Measured Local Rust vs NumPy Benchmarks (Apple M2 Pro) - completed 2026-12-15
- **VTT mould (`8760 x 500`):** `0.5304s` NumPy vs `0.025s` Rust (**`21.21x` speedup**, `max_abs_diff = 0.0`, `~346x` faster than T4 Python-loop GPU `8.6646s`).
- **Fanger PMV/PPD (`8760 x 500`):** `4.7321s` NumPy vs `0.836s` Rust (**`5.66x` speedup**, `max |dPMV| = 8.02e-14`, `max |dPPD| = 4.37e-12`).
- **Urban ray-tracing (64-building / 256-facade block, Rust):** BRE VSC (`MF=4`, 2,305 patches) `7.77 ms` (mean `30.03%`); 1-bounce reflection (`MF=2`, 577 patches, 4,380 h) `17.38 ms` (mean `42.46 kWh/m2`); ISO 15927-3 WDR obstruction `0.46 ms` (mean `O_k = 0.448`).

#### T16 - Full Offline Regression & Scoped Git Audit - completed 2026-12-15
- **Python regression:** `218 passed, 0 failed` (`69.17s`) across 18 offline suites + `8 passed` (`0.92s`) in `tests/test_auto_dispatch.py` (**`226 passed, 0 failed`** total).
- **Pre-existing untouched failure note:** `tests/test_microclimate_svf.py` and `tests/test_microclimate_shadow.py` hit `8` pre-existing `IndexError` failures (`rasterio 1.4.1` returning `np.float64` from `rowcol()` under `numpy 2.3.5`); neither file was modified (outside Wave 2 scope).
- **Scoped git audit:** Zero protected/frozen paths modified; `Cargo.toml` and `Cargo.lock` unchanged; all changes staged, committed, and pushed to `origin/main` via explicit scoped `git add`.

#### T17 - Plan & Manager Prompt Handoff Update - completed 2026-12-15
- **Artifacts:** `docs/docs_DONE/TechTransfer/bnes_transfer/PLAN_bnes-feature-transfer-implementation.md`, `docs/docs_DONE/TechTransfer/bnes_transfer/Prompt/PROMPT_MANAGER_bnes_transfer.md`, `docs/docs_ACTIVE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-10-21.md`.
- **Git delivery:** Committed and pushed to `origin/main` on `2026-12-15` with zero protected paths or `Cargo.toml`/`Cargo.lock` modified.
