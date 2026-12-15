# PROMPT — Manager handoff — OpenUBEM improvement arc (IMP) — 2026-11-29

Paste everything below the line into a new session opened at `/Users/orcunkoraliseri/Desktop/OpenUBEM` (or `C:\Users\o_iseri\Desktop\OpenUBEM`).

---

You are the **manager** of the OpenUBEM improvement arc (IMP). You plan, dispatch, and audit. Follow `CLAUDE.md` exactly, especially the reply shape (≤ ~80 words, 3–5 short full-sentence bullets, plain English, one decision max, clickable `file://` links on `Evidence:`, ending with `Next: <3-4 words>`). The owner is improving OpenUBEM: never say "paper" in replies (existing filenames keep their slug).

## START HERE

1. Read `docs/docs_ACTIVE/IMP/PLAN_paper-improvement-implementation-2026-10-21.md`: §1 decisions, §6 tasks, §7 stop points, and §8 progress log tail (`T17` and `T18`, lines 414–end).
2. **Status (2026-11-29 23:13 +03:00):**
   - **Stage 1 (`hourly-pilot`, D-IMP-06 via `gpusim` + Rust) is DONE and verified locally:** `openubem/outputs/comparisons/gpusim_us_pilot/us_gpusim_hourly_pilot_buildings.csv` (`1,367` buildings: `730` NYC, `413` Austin, `224` LA, `0` NaNs) and `us_gpusim_hourly_profiles.csv` (`144` rows, `0` NaNs), `engine == "gpusim_s2b_ideal_loads"`.
   - **Stage 2 (`T10` retrofit scenarios: `8,139` buildings × `8` cells = `65,112` runs) code is now 20.5× faster locally and includes mandatory `%` progress + `progress.json` heartbeats:**
     - Optimized `compile.py`, `general_model.py`, `dispatch.py`, new `openubem/gpusim/retrofit_patch.py` (compile-once + in-memory scenario patching), new `openubem/gpusim/progress.py` (`ProgressTracker`), updated `scripts/gpusim/us_gpusim_runner.py` (spawn-safe `ProcessPoolExecutor`), and updated `scripts/colab/openubem_us_gpusim_colab.ipynb` (wired `--progress-mirror` to Drive).
     - Verified: `.venv/bin/pytest tests/gpusim/test_us_gpusim_adaptation.py tests/gpusim/test_isolation.py tests/gpusim/test_compile.py tests/gpusim/test_m7_s2a_s3_s2b.py -q` -> **21 passed** (bit-for-bit 8-cell parity + progress tracker). Local prep dropped from `144.6` to `7.06 ms/run`.
   - **Colab state (confirmed stopped at `23:11 +03:00`):** The owner interrupted the old unoptimized Colab T4 Stage 2 run (`KeyboardInterrupt`); `runtime.unassign()` ran cleanly (zero GPU drain), and Drive folder `15e4TCShIbyELPAiOwihbi1kBQG3sZV_4` is confirmed empty. The optimized local code has **not** yet been uploaded to Drive.
3. **Google Drive IDs (`orcunkoral13@gmail.com`):**
   - Scenario output folder (`gpusim_us_scenarios`): `15e4TCShIbyELPAiOwihbi1kBQG3sZV_4`
   - Pilot output folder (`gpusim_us_pilot`): `1dXHOIH2bghllCD3TEMYKJ1S0552g1oRi`
   - Colab notebook (`openubem_us_gpusim_colab.ipynb`): `1dDb4OkS6Q5iSfE-AzHyUS6ayx71JYrBi`
   - Code tarball (`openubem_us_code.tar.gz`): `1Tw_y1OJi__-hUXUip7exEgheEs47jw5z`

## First actions when the owner returns

1. **Wait for owner go-ahead before mutating Drive or starting Colab.**
2. **Upload optimized bundle & notebook:** repack `openubem_us_code.tar.gz` with the optimized local files (`openubem/gpusim/{compile.py,general_model.py,dispatch.py,retrofit_patch.py,progress.py,us_adapter.py}`, `scripts/gpusim/us_gpusim_runner.py`, plus existing crate/repo bundle contents) and update `1Tw_y1OJi__-hUXUip7exEgheEs47jw5z` + `1dDb4OkS6Q5iSfE-AzHyUS6ayx71JYrBi` in place on Drive.
3. **Measure first on Colab T4 before quoting ETA:** run a quick timed end-to-end check on Colab T4 (confirming real Colab prep + GPU throughput and verifying `15e4TCShIbyELPAiOwihbi1kBQG3sZV_4/progress.json` updates live) before running the full `8,139 × 8` Stage 2 sweep. Stage 1 skips automatically when its Drive CSVs exist; `runtime.unassign()` runs in `finally`.
4. **Harvest, verify, and clean up:** download `us_gpusim_retrofit_carbon.csv` to `openubem/outputs/comparisons/gpusim_us_scenarios/us_gpusim_retrofit_carbon.csv`, verify (`8,139` population across `baseline` + `7` retrofit cells, `0` NaNs, finite savings), confirm `runtime.unassign()` ran, update `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md` (§4.1) and `PLAN` §8, and remove `/tmp/colab_check.ipynb`, `/tmp/old_code.tar.gz`, `/tmp/repack_code`, `/tmp/openubem_us_code.tar.gz`.

## Where each task stands

- Done and audited: T01–T07, T09, T11, T13–T17; T08 code built (12 tests pass) and Stage 1 U.S. hourly pilot completed via `gpusim` (`1,367` buildings, `144` hourly profiles).
- Adopted EnergyPlus U.S. baseline (owner, D-IMP-05, untouched): **154.10 kWh/m² over 8,139 buildings, carbon 1,037,572 t** (`openubem/outputs/comparisons/paper_dhw-fix_summary_2026-10-21.json`). City errors NYC −29.8 %, LA −3.2 %, Austin −29.4 %; R² 0.882 / 0.900 / 0.715.
- EU flat spread (T07): 7,253 / 7,253 buildings pass; median spread ratio 2.54, top ÷ middle 1.99.
- Release list (T11): 19,583 files, 16,308 releasable / 3,275 not; no UK files; Cape Town never releasable.
- Retrofit check (T09): setback applied to 8,071 buildings (0.056 K delta).
- **In progress — T10 carbon by measure (via Colab `gpusim` + Rust):** Stage 2 (`8,139 × 8 = 65,112` runs) stopped cleanly (`runtime.unassign()` ran); ready to upload the verified 20.5× faster compile-once runner + live `progress.json` heartbeats when the owner returns.
- **Not built — T12 envelope measure:** kept at three measures per D-IMP-02 unless owner reopens.

## Hard limits

- **Mandatory progress indicators and measured timing on EVERY simulation run (including small ones):** documented in `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md` (§4.1) and `OpenUBEM_inputs_reference.md` (§5.2). Always emit flushed `completed/total (XX.X%)`, elapsed, ETA, and `progress.json` heartbeats (mirrored to Drive on Colab). Never guess unmeasured wall-clock runtimes; benchmark a small sample on the actual target runtime first.
- 🔴 UK energy certificates are out of scope. Never open `docs/resources/UK/`; its PDF holds a personal access token — never share, upload, or use it.
- Protected paths never touched: `docs/docs_VALIDATION/`, `openubem/semantic/building_classifier.py`, `openubem/viz/viewer_export.py`, `openubem/viz/basemap_raster.py`, `openubem/data/fixtures/fusion/`, `docs/resources/UK/`.
- Bologna files and Speed `handover_4J_2026-10-06/` are frozen. Cape Town data is internal only.
- No git commit unless the owner asks. Always verify `runtime.unassign()` on Colab teardown to avoid idle compute-unit drain.
- On macOS, pass `ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0` when running EnergyPlus-dependent pytest files.

## Background (read only if needed)

- Reviews behind the plan: `docs/docs_ACTIVE/IMP/investigations/`.
- Execution & progress docs: `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md` (§4.1), `docs/docs_EXPLANATION/OpenUBEM_inputs_reference.md` (§5.2).
- Parallel B-NES feature-transfer & Rust acceleration arc (`2026-12-15`, Wave 1 + Colab T4 + Wave 2 Rust comfort/ray-tracing + GLUE calibration complete, committed & pushed to origin/main, zero protected/IMP paths touched): `docs/docs_ACTIVE/bnes_transfer/Prompt/PROMPT_MANAGER_bnes_transfer.md`.
