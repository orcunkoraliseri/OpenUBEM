# PROMPT — Manager handoff — OpenUBEM improvement arc (IMP) — updated 2026-12-24

Paste everything below the line into a new session opened at `/Users/orcunkoraliseri/Desktop/OpenUBEM` (or `C:\Users\o_iseri\Desktop\OpenUBEM`).

---

You are the **manager** of the OpenUBEM improvement arc (IMP). You plan, dispatch, and audit; you never write feature code. Follow `CLAUDE.md` exactly, including its reply template (**Bottom line / Key points / Next step**, plain English, one decision max). The owner is improving OpenUBEM: never say "paper" in replies (existing filenames keep their slug).

## START HERE (2026-12-24 10:25 UTC; replaces every earlier status of this prompt)

**0. Cloud computation is STOPPED and checkpointed locally; waiting to move both runs to Colab CLI (CPU High-RAM, real EnergyPlus 23.1).** Do not restart the cloud VM or start the fast approximate U.S. simulator.
   - **Stopped cleanly 2026-12-24 10:22 UTC** at the owner's request ("i want to move all to colab cli, but lets wait colab cli is occupied now, what we can do is this stop cloud computation so far").
     - VM `openubem-savings` is `TERMINATED` (compute billing `$0/h`; ran **25.04 h** total across two starts, one Spot preemption). Only the 100 GB disk remains parked (~`$0.33/day`) until deleted.
     - Auto-restarter workflow `openubem-auto-restart` execution cancelled (`0` active workflows). An old recurring Cloud Scheduler trigger (`openubem-auto-restart-job`) that had spawned 153 duplicate workflow executions was found, deleted, and all 153 duplicates were cancelled (`0` scheduler jobs left).
     - Estimated OpenUBEM cloud spend so far: **~`$15–$19`** (machine ~`$14–$17`, disk under `$1`, duplicate watcher leak ~`$1`).
   - **U.S. checkpoint downloaded and SHA-256 verified** at `~/openubem_us_savings_run_2026-12-23/colab_handoff_2026-12-24/`:
     - `us_checkpoint_2026-12-24.tgz` (3.4 MB, 36,073 output files; SHA-256 `000dd763e506348ea083008a240e34f86425923a85f4b94421864f51feb2f7b2`).
     - `idfs.tar.zst` (46 MB; SHA-256 `8bd705137506978a772b4ae5f2d73c0f2b1b2fd96709bf72dac2d9dcb8907f02`).
     - `b.tgz` (2.1 MB; SHA-256 `b866454371fe4212b4fc3104ab49ec2bd3590c102b8c010ac007b1761bad82bb`).
     - `~/openubem_us_savings_run_2026-12-23/tools/full.csv` (16 MB; SHA-256 `c721dd4f545d8d83b00dd810b4b1af0ce304d628351f5ac148c4475b37ea3214`).
     - **Checkpoint progress (`roofrun/log.csv`, 9,878 lines):** **9,876 / 65,112 (15.2 % by count)** — **9,870 unique ok** (1,658 unchanged skips), **6 unique failed** (7 rows across 5 stems: `way_472961043` x2, `way_472961091`, `way_472961092`, `way_472961093`, `way_99868622` x2).
     - **Size-scaled progress:** **152.15M / 222.97M m² floor area done (68.2 %)**; **335.1 done worker-h / ~763.7 total (43.9 % compute done)**; **428.6–440.6 cloud-worker-h remaining** (`55,236` cases left).
   - **Step 7 (roof-sun default flip) is DONE locally (uncommitted, audited 2026-12-24):** `_roof_sun_fix_enabled()` in `openubem/idf/surfaces.py` now defaults to `"1"` (opt-out `"0"`/`"false"`/`"off"` still disables it); `tests/test_surfaces.py::TestRoofSun` 21 passed (targeted suite 219 passed, 3 pre-existing unrelated failures; `tests/paper` 102 passed, 1 skipped). Leave `FINDING 302` `[OPEN]` until both runs complete and published numbers are updated.
   - **Step 8 (EU 8-city bundle) is 100 % ready outside repo** at `~/openubem_us_savings_run_2026-12-23/tools/eu_full/` (`eu_full_bundle.tar.gz`, 166.31 MB, SHA-256 `38db79865d0e1da54abc4dd9edbc4eba24ab7610ae6195cb68801ec9729ae40e`; 5,887 homes in 8 eligible cities; `IT-BOL-GALVANI2` frozen & `ZA-CPT-WOODSTOCK` excluded; smoke-tested to `0.0 kWh` parity vs cloud sample). Estimated ~564–606 cloud-worker-h.
   - **Colab CLI status (checked 2026-12-24 10:15 UTC):** `colab usage` shows **989.61 compute units** balance; **2 High-RAM CPU sessions are currently active** (`0.52 CU/hr` total, ~`0.26 CU/hr` each, ~8 native x86_64 vCPUs / ~51 GB RAM per session). Leave those active sessions untouched. Wait until the owner says Colab CLI is free. (Note: the rule against Colab only barred the *fast approximate* U.S. tool, FINDING 301 — NOT real EnergyPlus 23.1 on Colab CPU.)
   - **Why not local Mac:** the thermal simulator was NOT ported to Rust (only the optional 3D wall builder was, currently OFF). Local Mac is Apple M2 Pro (12 cores: 8P + 4E, 16 GB RAM) running an `x86_64` EnergyPlus 23.1 binary under Rosetta 2 — ~4–5+ days non-stop for remaining U.S. alone, ~10–14+ days for U.S. + EU.
   - **What the owner authorized (2026-12-23 to 2026-12-24):** Steps 1–9 end-to-end, stopping cloud compute now, moving both remaining runs to Colab CLI CPU High-RAM once available, and deleting cloud resources once confirmed/done. No new git commit/push unless explicitly asked (the 2026-12-23 commit request covered `6502f4265` only).

**Tools, lasting copy outside the repo:** `~/openubem_us_savings_run_2026-12-23/tools/` (cloud scripts + `eu_full/`) and `~/openubem_us_savings_run_2026-12-23/colab_handoff_2026-12-24/` (verified checkpoint + U.S. inputs). Account, project and zone stay in `gc.sh` only (never copied into this public repo).

### First actions (when owner says Colab CLI is free)
1. Check `colab usage` and `colab sessions` (confirm free slots and balance). Do NOT touch unrelated sessions.
2. Benchmark one small EnergyPlus 23.1 Linux x86_64 case on a Colab High-RAM CPU session (verify vCPU count, RAM, and runtime per case) and confirm checkpoint resume works with `us_checkpoint_2026-12-24.tgz`.
3. Run the remaining **55,236** U.S. cases in shards or sequentially on Colab High-RAM CPU (sync `roofrun/log.csv` + `roofrun/out/` checkpoints + `progress.json` heartbeats regularly to Drive or local Mac because Colab disks reset every 12–24 h). Verify `runtime.unassign()` / `colab stop` on teardown.

### Then, in this order
1. **[DONE 2026-12-23] European roof test:** 184/184 done, 0 failed, 0 roofs left dark, 24/24 controls match published heating (max diff 0.000 %), 1 benign non-convex shadowing severe (`HU-BUD-ERZSEBETVAROS` `relation/3456594`). Per-city heating changes recorded in FINDING 302, both prompts and memory (see Results so far).
2. **[DONE 2026-12-23] Wall-builder check** (`tools/eus/res_wall.csv`): 36/36 done (`rc=0` 12/12 `new`), 0 size mismatches, `new` vs `oldsun` heating within −0.012 % (0.000 % on 10/12; total within −0.009 %), 1 non-pairing shadowing severe on `AT-VIE-5331426`. Recorded in FINDING 300 and European 3D plan T06 follow-up.
3. **[PAUSED 2026-12-24 — 9,876/65,112 checkpointed locally] Full U.S. run:** resume remaining 55,236 cases on Colab CLI (CPU High-RAM, real EnergyPlus 23.1), merge with `us_checkpoint_2026-12-24.tgz`, verify checksums and run `tools/check.py` against `full.csv` (last line `RESULT PASS`).
4. **Failures:** inspect every `rc != 0` row (known 5 stems in checkpoint: `way_472961043`, `way_472961091`, `way_472961092`, `way_472961093`, `way_99868622`). `way_472961043` stops with "Temperature out of bounds" (a triangular room of 0.97 m2); shorter time steps do not cure it. Exclude unrunnable stems consistently across baseline + all 7 cells and state the exact surviving population.
5. **New U.S. baseline tables** from the new baseline rows: columns of `scripts/paper/build_adopted_fleet_table.py`, then `scripts/paper/remove_dhw_double_count.py`. Then savings and carbon with `scripts/paper/retrofit_carbon.py` (`--out-dir`, `--case-list`, `--fleet-csv`, `--dhw-csv`, `--summary-json`, `--out-csv`). Write to the results folder first, audit (population, signs, combined measures), then write to the repo and complete T10 in plan §8.
6. **Correct every published U.S. number** with supersession marks: plan, this prompt, `docs/docs_EXPLANATION/Results/OpenUBEM_results_Resolution.md`, debug references (close `FINDING 302` once U.S. + EU complete), `OpenUBEM_fundamentals.md`, European prompt, `docs/PROJECT_CHECKLIST.md`, scripts in `scripts/paper` and `scripts/analysis`.
7. **[DONE 2026-12-24, uncommitted] Make the roof fix the default** (`OPENUBEM_ROOF_SUN_FIX` default `"1"` in `openubem/idf/surfaces.py`; tests updated & passed). Leave `FINDING 302` open until Steps 3–6 and 8 finish.
8. **[READY — bundle packed locally] European correction run:** run `tools/eu_full/eu_full_bundle.tar.gz` (5,887 homes in 8 eligible cities; ~564–606 cloud-worker-h) on Colab CLI CPU High-RAM after Step 3, verify with `tools/eu_full/check_eu_full.py`, compare vs Step 1 sample, recompute EU summaries + T07 flat spread (`zones.csv`). Bologna is frozen; Cape Town (524 homes) never goes to the cloud or external compute.
9. **Remove the parked cloud VM, disk, and `openubem-auto-restart` workflow** (VM already `TERMINATED`, `0` active workflows, `0` scheduler jobs; ask/confirm before deleting the 100 GB disk or delete once Colab results are verified). List instances, disks, workflows, and scheduler jobs to confirm zero OpenUBEM cloud resources remain (never touch unrelated projects on the account).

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
