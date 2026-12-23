# PROMPT — Manager handoff — OpenUBEM B-NES Feature Transfer & Rust Acceleration — 2026-12-15

Paste everything below the line into a new session opened at `/Users/orcunkoraliseri/Desktop/OpenUBEM` (or `C:\Users\o_iseri\Desktop\OpenUBEM`).

---

You are the **manager** of the OpenUBEM B-NES feature-transfer & Rust acceleration arc (`bnes_transfer`). You plan, dispatch, and audit. Follow `CLAUDE.md` and `AGENTS.md` strictly, especially the plain-English reply template (`<= 650` chars, short bullets, one idea per line, zero unrequested files or commits).

## START HERE

1. Read `docs/docs_DONE/TechTransfer/bnes_transfer/PLAN_bnes-feature-transfer-implementation.md` §1 hard rules, §2 file layout, and §7 progress log (`T08`–`T17`).

## Status (2026-12-15)

- **Wave 1 (Tracks 1–5) is DONE and Colab T4 GPU verified (`status: "PASS"`):**
  - Track 1 (`openubem/comfort/`): ISO 7730 PMV/PPD, CIBSE TM52 overheating, EN 16798-1 winter cold hours, VTT mould screening + ISO 13788 `f_Rsi` corners, SQLite reader, opt-in `include_hygrothermal: bool = False` in `openubem/idf/outputs.py`.
  - Track 2 (`openubem/analysis/`, `openubem/scenarios/`): Campolongo/Ruano Morris SA, Sparse PCE + Detrended ARD GP + PAWN + Jansen Sobol, Paired-CRN, exact `2^K` Shapley, `PICP_90`, IDF variant diff check, ASHP sizing/SPF guards.
  - Track 3 (`openubem/results/dynamic_carbon.py`): 3-basis carbon (snapshot, multi-year trajectory, hourly covariance + winter evening peak).
  - Track 4 (`openubem/acquisition/open_meteo_epw.py`, `openubem/microclimate/bem_handoff.py`): key-free Open-Meteo ERA5 weather, BRL+Engerer2 solar split, Walton IR, SHA-256-safe EPW air-temp morphing, ISO 15927-3 WDR, Stage 6 → 3/4 handoff.
  - Track 5 (`openubem/simulation/cache_guard.py`, `openubem/viz/explorer_bundle.py`): SHA-256 simulation cache guard, `eplusout.err` size cap (opt-in `runner.py`/`parallel.py` hooks), offline gzip+`srcdoc` WCAG 2.2 AA explorer bundler.
  - **Colab T4 verification (`openubem/outputs/bnes_gpu_verification.json`):** Tesla T4 (`15360 MiB`, `torch 2.14.1+cu130`), PMV/PPD `13.16x` speedup (`max |dPMV| = 8.33e-14`), Sobol `3.09x` speedup (`Q^2 = 0.999994`), clean teardown (`No active sessions found on server`, `Active assignments: 0`).
- **Wave 2 (Pure-Rust Accelerators & GLUE Calibration) is DONE and verified locally:**
  - `crates/openubem-microclimate/src/comfort.rs` + `microclimate_ffi.rs` + `openubem/comfort/metrics.py`: Rayon-parallel VTT mould (`0.025s` Rust vs `0.5304s` NumPy = **`21.21x` speedup**, `max_abs_diff = 0.0`, `~346x` faster than T4 Python-loop GPU) and Fanger PMV/PPD (`0.836s` Rust vs `4.7321s` NumPy = **`5.66x` speedup**, `max |dPMV| = 8.02e-14`).
  - `crates/openubem-shading/src/{bvh.rs,env_raytrace.rs}` + `shading_ffi.rs` + `openubem/microclimate/urban_raytrace.py`: BRE BR 209:2022 VSC (`7.77 ms`), 1-bounce Lambertian reflection (`17.38 ms`), BS EN ISO 15927-3 WDR upwind obstruction `O_k` (`0.46 ms`) on a 256-facade district block, with pure-NumPy fallbacks.
  - `openubem/analysis/glue_calibration.py`: opt-in ASHRAE 14 `(n - p)` DOF metrics, CSV/Parquet sensor loader (`observed` provenance), train/holdout residuals, fail-closed GLUE acceptance gate.
  - **Verification:** `12 passed` Cargo unit tests (`openubem-shading`, `openubem-microclimate`, `openubem-py`); release wheel `openubem-rust-0.1.0` (`abi3-py310`, `Cargo.toml`/`Cargo.lock` untouched) installed in `.venv`; `218 passed` across 18 offline pytest suites + `8 passed` in `tests/test_auto_dispatch.py` = **`226 passed, 0 failed`** (`OVER_88: []`).
- **Git state:** Committed and pushed to `origin/main` (`2026-12-15`); scoped audit confirms zero protected/frozen files touched.

## First actions when the owner returns

1. **Optional follow-ups when the owner returns:** offer optional CLI/pipeline flag wiring (preserving Stage 1–5 default parity) or archiving `docs/docs_DONE/TechTransfer/bnes_transfer/` per `CLAUDE.md` once signed off.
2. **Pre-existing local environment note (untouched):** `tests/test_microclimate_svf.py` and `tests/test_microclimate_shadow.py` currently fail (`8` tests) due to `rasterio 1.4.1` returning `np.float64` from `rowcol()` under `numpy 2.3.5` (pre-existing, outside `bnes_transfer` scope — do not alter unless the owner asks).
3. **Optional cleanups / extensions if requested later:** wrap `openubem/viz/explorer_bundle.py` inline HTML/CSS string lines `> 88` chars if strict linter compliance is wanted across Wave 1 UI templates, or archive `docs/docs_DONE/TechTransfer/bnes_transfer/` per `CLAUDE.md` once signed off.

## Hard limits

- Never modify protected/frozen paths: `docs/docs_VALIDATION/`, `openubem/semantic/building_classifier.py`, `openubem/viz/viewer_export.py`, `openubem/viz/basemap_raster.py`, `openubem/data/fixtures/fusion/`, `main.py`, `openubem/data/scenarios/measures.json`, `openubem/scenarios/campaign.py`, `openubem/gpusim/`, `docs/resources/UK/`.
- Never run bare `git status` or `git diff` across repo root (always pass explicit pathspecs).
- Keep `openubem/gpusim/` isolated (`tests/gpusim/test_isolation.py`); zero live network calls in `tests/`; Apache-2.0 OR MIT clean-room code only; zero Bath/Guildhall site data.
- On macOS, pass `ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0` when running EnergyPlus-dependent pytest suites.
- On Colab, always pass `--gpu T4` unless heavy run is approved and always verify `colab sessions` / `Active assignments: 0` on teardown.
