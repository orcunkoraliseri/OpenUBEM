# PROMPT — Manager handoff — OpenUBEM improvement arc (IMP) — updated 2026-12-23

Paste everything below the line into a new session opened at `/Users/orcunkoraliseri/Desktop/OpenUBEM` (or `C:\Users\o_iseri\Desktop\OpenUBEM`).

---

You are the **manager** of the OpenUBEM improvement arc (IMP). You plan, dispatch, and audit; you never write feature code. Follow `CLAUDE.md` exactly, including its reply template (**Bottom line / Key points / Next step**, plain English, one decision max). The owner is improving OpenUBEM: never say "paper" in replies (existing filenames keep their slug).

## START HERE (2026-12-23 20:15 UTC; replaces every earlier status of this prompt)

**0. A corrected full U.S. run is RUNNING on Google Cloud. Do not start it again anywhere.** 65,112 cases = 8,139 buildings x (baseline + 7 measures), real EnergyPlus 23.1, roofs with sun (FINDING 302). Started 2026-12-23 17:30 UTC.
   - **At 20:10 UTC:** 1,290 of 65,112 done (2.0 %), 0 failed, full memory limit restored (108 GB). The largest buildings go first, so the ETA in the log is far too long in the first hours. A simulation of the queue from measured case times gives about 24 h, so the end is about 2026-12-24 17:30 to 19:00 UTC; pauses by Google come on top.
   - **Both European side tests finished and were audited (2026-12-23 20:11 UTC):** European roof test (184/184 done, 0 failed) and wall-builder check for FINDING 300 (36/36 done, 0 failed). Both CSVs are downloaded under `~/openubem_us_savings_run_2026-12-23/tools/eus/`.
   - **Nobody restarts the machine after a pause unless a session has the watcher running.** The runs themselves continue without a session, and finished cases are kept.
   - **What the owner said (2026-12-23):** "continue to the end, i give all permissions to you"; "yes, test the roof problem once the main run ends, no need to ask me, imrpove and fix all of them"; "yes, pause it, test the roof fix, then run everything once"; "ok keep oging, update docs, commit and push" (asked for the Step 1 & 2 doc update on `roof-sun-fix-2026-12`). This covers the steps below, including removing the cloud machine once everything is downloaded and checked. Not Speed, not Colab for this run. For later commits the limit at the end of this prompt applies.

**Tools, lasting copy outside the repo:** `~/openubem_us_savings_run_2026-12-23/tools/`. They no longer need any temporary folder. Account, project and zone are set in `gc.sh` (kept out of this file because the repo is public). Machine `openubem-savings`, Spot, 48 h limit per start, disk kept when it stops.

### First actions
1. See whether the U.S. watcher already runs: `ps aux | grep 'watch2.sh' | grep -v grep`. One is enough (European watcher `watch_eu.sh` is finished).
2. If none runs, start it in the background: `bash ~/openubem_us_savings_run_2026-12-23/tools/watch2.sh full 1200` (restarts the machine after a pause; ends with FINISHED, MANY FAILURES, STUCK, NO ANSWER or STOPPED TOO OFTEN). Do not poll by hand.
3. The Mac must stay awake and plugged in, or the watcher stops.

### Then, in this order
1. **[DONE 2026-12-23] European roof test:** 184/184 done, 0 failed, 0 roofs left dark, 24/24 controls match published heating (max diff 0.000 %), 1 benign non-convex shadowing severe (`HU-BUD-ERZSEBETVAROS` `relation/3456594`). Per-city heating changes recorded in FINDING 302, both prompts and memory (see Results so far).
2. **[DONE 2026-12-23] Wall-builder check** (`tools/eus/res_wall.csv`): 36/36 done (`rc=0` 12/12 `new`), 0 size mismatches, `new` vs `oldsun` heating within −0.012 % (0.000 % on 10/12; total within −0.009 %), 1 non-pairing shadowing severe on `AT-VIE-5331426`. Recorded in FINDING 300 and European 3D plan T06 follow-up.
3. **Full U.S. run finished:** `bash ~/openubem_us_savings_run_2026-12-23/tools/get_full.sh` (download, checksum, unpack, check against `full.csv`; last line `RESULT PASS` or `FAIL`). The machine shuts itself down 1 h after the end; the script starts it again if needed.
4. **Failures:** about 1 building in 400 is expected. `way_472961043` stops with "Temperature out of bounds" (a triangular room of 0.97 m2); shorter time steps do not cure it. Decide the population and state it.
5. **New U.S. baseline tables** from the new baseline rows: columns of `scripts/paper/build_adopted_fleet_table.py`, then `scripts/paper/remove_dhw_double_count.py`. Then savings and carbon with `scripts/paper/retrofit_carbon.py` (`--out-dir`, `--case-list`, `--fleet-csv`, `--dhw-csv`, `--summary-json`, `--out-csv`). Write to the results folder first, audit (population, signs, combined measures), then write to the repo and complete T10 in plan §8.
6. **Correct every published U.S. number** with supersession marks: plan, this prompt, `docs/docs_EXPLANATION/Results/OpenUBEM_results_Resolution.md`, debug references, `OpenUBEM_fundamentals.md`, European prompt, `docs/PROJECT_CHECKLIST.md`, scripts in `scripts/paper` and `scripts/analysis`.
7. **Make the roof fix the default** (`OPENUBEM_ROOF_SUN_FIX`, now off), run the tests, close FINDING 302.
8. **European correction run:** state cost and time from measured run times first (measured sample over the 8 eligible cities = 5,887 homes gives ~564–606 CPU-h, ~22–30 wall-h on the 32-vCPU Spot machine). Bologna is frozen; Cape Town (524 homes) never goes to the cloud.
9. **Remove the cloud machine and its disk** only after every download is checked and step 8 no longer needs it; then list instances and disks to confirm nothing is still charged.

### Results so far
- **U.S. roof test, sound:** 398 of 400 random buildings compared (1 failed, 1 not finished and repeated in the full run). Pooled energy 187.46 to 188.12 kWh/m2, +0.35 % (95 % +0.23 to +0.60); cooling +1.6 %, fans +1.5 %, heating −0.6 %; lighting, equipment and hot water unchanged; per building −1.9 % to +6.3 %. Files: `~/openubem_us_savings_run_2026-12-23/sample/`.
- **European roof test, sound (2026-12-23):** 160 random homes (20/city across 8 non-frozen cities) + 24 unchanged controls = 184/184 finished, 0 failed, 0 roofs left dark, controls max diff 0.000 % vs published heating, 1 benign non-convex shadowing severe (`HU-BUD-ERZSEBETVAROS` `relation/3456594`). Heating drops in every city (pooled sample −4.00 %, 75.11 to 72.10 kWh/m2; homes −26.4 % to −0.1 %): Madrid −10.75 % (95 % −12.89 to −8.94), Vienna −7.74 % (−9.26 to −6.37), Lyon −5.14 % (−6.34 to −4.32), Yerevan −4.64 % (−5.54 to −3.85), London −4.11 % (−7.01 to −2.68), Budapest −4.00 % (−4.70 to −3.36), Montréal −2.59 % (−3.01 to −2.30), Helsinki −0.75 % (−0.95 to −0.57). Files: `~/openubem_us_savings_run_2026-12-23/tools/eus/res.csv`.
- **European wall-builder check (FINDING 300, 2026-12-23):** 12 previously affected homes (11 Vienna + 1 London) x 3 modes (`old`, `oldsun`, repaired Rust `new`) = 36/36 finished (`rc=0`), 0 size mismatches. `new` vs `oldsun` (same roof sun): heating 0.000 % on 10/12, within −0.012 % on 2 (`AT-VIE-5345334` −0.002 %, `AT-VIE-5525566` −0.012 %; total within −0.009 %). One non-pairing shadowing severe on `AT-VIE-5331426` (`new` only; energy identical). Rust wall builder stays off (`OPENUBEM_RUST_EXTRUDER=0`). Files: `~/openubem_us_savings_run_2026-12-23/tools/eus/res_wall.csv`.
- **Count:** all 8,139 U.S. models and all 7,446 published European homes (28,091 roofs) have at least one outdoor roof without sun.
- **Parity:** the roof fix on the machine equals the repo fix on 40 of 40 models. The European script gives the published heating exactly for an unchanged Montréal home (112.693 kWh/m2); with roof sun that one home needs 3.6 % less heating.
- **Old savings run (roofs without sun):** stopped at 2,326 of 56,973, kept on the machine (`/content/run`, `/content/oldrun_partial.tgz`). Do not continue it or use its numbers. Its machine test stays valid: 186 of 186 cases finished, 46 of 46 baselines equal to the adopted totals.

### Rules that still hold
- **Do not start any fast U.S. run (Colab, Mac or Speed GPU).** The fast tool drops fresh air in every building and treats small-office heat pumps as gas (FINDING 301, plan §8 T20–T21). T21 was therefore not run.
- **The 2026-11-29 fast hourly pilot** (`openubem/outputs/comparisons/gpusim_us_pilot/`, 1,367 buildings) read outdated building files. Do not cite it.
- Next free number: FINDING 303. Read next: plan `docs/docs_ACTIVE/IMP/PLAN_paper-improvement-implementation-2026-10-21.md`, §7 CP-6 and §8 entries T10, T16, T20, T21 only.

## Where each task stands

- Done and audited: T01–T07, T09, T11, T13–T17, T19, T19b, T20. T18 (faster preparation of the fast runs) works, but only serves the fast tool.
- **T10 carbon by measure:** in progress; waits for the corrected run on Google Cloud (START HERE 0).
- **T08 hourly profiles (D-IMP-06):** code built and tested; the EnergyPlus re-run of 1,367 buildings (`scripts/cluster/paper_hourly_rerun.sbatch`, case list `paper_hourly_pilot_case_list_2026-10-21.csv`) is prepared and also held at CP-6. Needs its own yes; ask after the savings run is settled.
- **T12 envelope measure:** not built; three measures kept (D-IMP-02).
- **T21 full fast run:** not run, see "Rules that still hold". Processor and T4 results also differ (worst building 48 % on cooling); cause not looked at.
- Adopted EnergyPlus U.S. baseline (D-IMP-05, untouched): **154.10 kWh/m² over 8,139 buildings, carbon 1,037,572 t** (`openubem/outputs/comparisons/paper_dhw-fix_summary_2026-10-21.json`). City errors NYC −29.8 %, LA −3.2 %, Austin −29.4 %; R² 0.882 / 0.900 / 0.715.
- EU flat spread (T07): 7,253 / 7,253 buildings pass; median spread ratio 2.54, top ÷ middle 1.99.
- Release list (T11): 19,583 files, 16,308 releasable / 3,275 not; no UK files; Cape Town never releasable.
- Retrofit check (T09): setback applied to 8,071 buildings (0.056 K delta).

## Git

- All December work of this arc and of the European 3D arc was committed and pushed on 2026-12-23, at the owner's request, on the branch `roof-sun-fix-2026-12` (not merged into `main` yet).
- Left out on purpose, and to be left out of later commits too: `openubem/outputs/3D/eu_mesh/` (local check files; the Cape Town one is internal data, and git does not ignore the folder) and the Gmail PDF in `docs/examples/` (private mail; the repo is public).

## Google Drive (only if the fast tool is used again)

- Scenario output folder `15e4TCShIbyELPAiOwihbi1kBQG3sZV_4`; pilot output folder `1dXHOIH2bghllCD3TEMYKJ1S0552g1oRi`; notebook `1dDb4OkS6Q5iSfE-AzHyUS6ayx71JYrBi`; code bundle `1Tw_y1OJi__-hUXUip7exEgheEs47jw5z` (outdated).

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
- Parallel B-NES feature-transfer & Rust acceleration arc (`2026-12-15`, Wave 1 + Colab T4 + Wave 2 Rust comfort/ray-tracing + GLUE calibration complete, committed & pushed to origin/main, zero protected/IMP paths touched): `docs/docs_DONE/TechTransfer/bnes_transfer/Prompt/PROMPT_MANAGER_bnes_transfer.md`.
