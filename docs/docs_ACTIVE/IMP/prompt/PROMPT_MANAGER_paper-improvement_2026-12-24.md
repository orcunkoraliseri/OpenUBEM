# PROMPT — Manager handoff — OpenUBEM improvement arc (IMP) — updated 2026-12-24

Paste everything below the line into a new session opened at `/Users/orcunkoraliseri/Desktop/OpenUBEM` (or `C:\Users\o_iseri\Desktop\OpenUBEM`).

---

You are the **manager** of the OpenUBEM improvement arc (IMP). You plan, dispatch, and audit; you never write feature code. Follow `CLAUDE.md` exactly, including its reply template (**Bottom line / Key points / Next step**, plain English, one decision max). The owner is improving OpenUBEM: never say "paper" in replies (existing filenames keep their slug).

## START HERE (2026-12-24, late evening: second Gemini shift; replaces every earlier status of this prompt)

**Owner decision 2026-12-24:** every remaining run, U.S. and European, goes on our own engine (`openubem/gpusim`), not EnergyPlus. EnergyPlus is only the answer key and for small checks. The plan to follow is `docs/docs_ACTIVE/IMP/PLAN_paper-improvement-implementation-2026-10-21.md`, section 6 Part G (T22 to T28) and the newest entries of its log.

The Claude manager stopped because its usage limit is almost used. You, the Gemini manager, take over. The first shift's text and log are in git (`git show 3dac29e00:docs/docs_ACTIVE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`).

### Shift rules
1. `R=/Users/orcunkoraliseri/Desktop/OpenUBEM`, `W=~/openubem_us_savings_run_2026-12-23/shift2`, `K=$W/kit`. Everything needed is in `$K`; nothing depends on `/private/tmp`.
2. **Do not change code in this repo.** Builders work in their own clone under `$W/work/`. You join finished patches in one more clone, `$W/work/joined`. The Claude manager checks and merges later. In the repo you edit only the "Shift log" below.
3. No commit, no push, no upload, no cluster or cloud job.
4. At most 3 builders at once, one clone each. If your tool has sub-agents, give each one builder prompt. If not, do them one after the other.
5. Never use the held-out buildings (`half` = `heldout` in `$K/us_key.csv`), not even to look. Never read all of `$K/us` in one command: held-out files are in there too. **Never run `--final`**: the held-out check runs once, by the Claude manager.
6. No fitted number, no correction factor, no code comments, no code from GPL projects.
7. Report what you measured. Failed or skipped is written as failed or skipped, with the command and its result line.
8. On the Mac at most 6 EnergyPlus and 6 engine processes in total.
9. Never run bare `git status` or `git diff` at the repo root. Never read `~/.ssh` or `docs/resources/UK/`. Cape Town files never leave the Mac. Bologna files stay as they are.
10. Before replacing or deleting a file you did not make, look at it and keep a copy.

### Builder prompts, in `docs/docs_ACTIVE/IMP/prompt/executors/`
| Order | Prompt file | Task | Start when |
|---|---|---|---|
| 1 | `PROMPT_T26g_room-moisture-and-sizing.md` | missing room moisture, sizing, heat pumps. **Most important.** Strong model | now |
| 2 | `PROMPT_T25f_measures-and-other-energy.md` | air-sealing measure, water heating, refrigeration, scoring tool. Strong model | now |
| 3 | `PROMPT_T28b_us-run-tools-and-card.md` | U.S. run tools, card test faults, which machine is fastest | now |
| 4 | `PROMPT_T28c_us-file-repair-tool.md` | tool to repair the building files. Cheaper model is enough | when a place is free |
| 5 | `PROMPT_T27_development-check.md` | full check on 928 development buildings | after 1 and 2 are joined |

The other files in that folder belong to finished tasks. Do not run them.

### When a builder ends, check it yourself
1. The patch holds only the files its prompt allows; no comments; no new constant without a source; nothing about held-out buildings.
2. Recompute its numbers from the raw output with `$K/score_us.py`. Do not copy them from its report.
3. Run its tests yourself, and look that new tests fail on the old code.
4. Apply it in `$W/work/joined` (clone of the branch, made like the builders' clones). Then run: all `tests/gpusim/test_us_*.py`, `test_zone_parallel_order.py`, `test_rain_and_self_shading.py`, `test_eu_gpusim_runner.py`; `dev200`; `large60`; the 160 European homes against `$K/ref160/res.csv` (must be identical).
5. Write pass or fail for each line in the shift log. Save the joined result as `$W/patches/joined_shift2.patch`.

### Known test failures on the Mac (not new)
`test_m5` 2, `test_m6` 2, `test_stage_c_cuda` 2, `test_m8` 1, `test_stage_b` float64 1. `test_windows_setup.py` needs `cupy`: leave it out. `test_stage_c_p1` can fail when the Mac is busy; run it alone.

### State of each task
| Task | State |
|---|---|
| European runner, rain and self-shading, Windows start package | merged; 160 homes +0.24 % against EnergyPlus; **real card test on Colab: same heating as the processor, difference -0.0001 %** |
| Small-building systems (T25c to T25e), roof sun, inside and outside walls in the builder | merged |
| Large-building systems (T26c), cooling-plant start rule (T26f, FINDING 306), water heat pump (T26e) | merged 2026-12-24 late evening; tests pass; **cooling and pumps of large buildings still miss the pass line** |
| Fan coil, PTAC | in the engine but switched off: 8 and 1 development buildings miss a pass line |
| Room moisture (FINDING 307) | not started, T26g |
| Code review by Gemini, 15 findings | `docs/docs_ACTIVE/IMP/results/RESULT_IMP_engine-code-review_2026-12-24.md`; 1, 2, 3 and 5 confirmed in the code, 4 confirmed by a second builder; the others are claims to reproduce |
| U.S. run tools (T28) | first version built, not merged: `$W/patches/t28u.patch`. 96 cases on 12 buildings, 0 failed, 121 tests pass; nothing run on a card or on Windows. T28b continues it |
| T27 development check, held-out check (CP-10), file repair, full U.S. run | not started, in this order |

### Numbers to beat (current merged code, development buildings, against EnergyPlus)
- `large60`: heating -3.3 %, **cooling -5.7 % (fail)**, fans -0.5 %, **pumps -8.9 % (fail)**, total +0.1 %, median 0.5 %. The packaged systems (35) pass; the chilled-water systems (25) have cooling -8.0 % and pumps -8.7 %.
- `dev200` (small buildings, run before the last join): heating -1.3 %, cooling -3.0 %, fans +0.8 %, total -0.3 %, median 0.3 %. Restaurants: cooling -6.8 % (9 buildings). One supermarket: heating -53 %.
- Water heat pump, 17 buildings: pass. Fan coil, 8 buildings: pumps -5.9 % (fail). PTAC, 1 building: cooling -5.4 % (fail).

### Next actions, in order
1. Builders 1, 2 and 3, then 4.
2. Join, check, then builder 5 (T27 development check).
3. If a pass line fails: name the largest term with numbers, one more round of physics, no tuning. Then stop and write it down.
4. Leave for the Claude manager: merge and commit, freeze the code, the held-out check once (CP-10), then the repair of all 8,823 files into a **new** archive, the refresh of the small branch `gpu-runs`, and the full run.
5. For the owner: which machine to use for the full run, from task 6 of builder 3. The first measurements say the Mac processor is about 4 times faster than the Colab card on 160 European homes, so many processors may beat one graphics card.

### Shift log (append here: time, task, what was measured, where the files are, what is left)
- 2026-12-24, late evening, Claude: shift prepared. All Claude helpers have stopped.

### Kit (`$K`)
- `us_key.csv` answer key; `us/` building files (unchanged, walls inward: right for all checks against the key); `dev200.txt`, `large60.txt`, `dev928.txt`; `run_us.sh`, `score_us.py`.
- `eu160/` (160 homes) and `ref160/` for the European check; `now_200.csv` (current), `before_t25e_200.csv` (older).
- `ep_vav/` hourly EnergyPlus runs of two large buildings; `ep_src/` EnergyPlus 23.1 source files; `doc/` Engineering Reference.
- `$W/patches/`, `$W/logs/`: work of all earlier builders. `$W/card/`: results from the real card.

> Everything below this line is background from before the second Gemini shift. Where it differs from START HERE, START HERE is right. `$S` was a temporary folder; use `$K` and `$W` instead. The U.S. wall findings (303, 304) are fixed in the model builder; the existing files are repaired after CP-10.

### Findings that matter
- **European heating gap explained and confirmed by EnergyPlus (32 of 32 cases, 8 homes):** the engine ignores rain and does not let a building shade itself. Today −2.0 to −12.4 % heating; with both added +0.3 to −3.0 %. On 160 homes: −3.96 % now, −0.87 % with both (137 within 2 %). `$S/t23c_on_t25a.patch` is built and audited PASS on Mac (160 homes pooled −3.96 % -> +0.24 %, 156/160 within 2 %, all 8 cities pass).
- 🔴 **U.S. outdoor walls face inward (FINDING 303, `[OPEN]`):** in 8 of 8 reference files, 40 of 40 sampled published files, and 3,245 of 3,487 walls in 60 dev buildings (<=45 zones, baseline only), turning them outward changes total +3.23 % (+5.53 kWh/m2), cooling +10.30 %, fans +16.76 %, heating −1.09 % (`$S/wind/wall_result.md`). Same family as FINDING 284/285 (Europe, already fixed). **Owner decision (2026-12-24): FIX U.S. outdoor walls outward before the full U.S. run** (keep unchanged `idfs.tar.zst` for T27/CP-10 vs `us_key.csv`, enable fix in `builder.py`, and build a separate repaired outward-wall archive for the 65,112-case run).
- **Small office cooling:** EnergyPlus 96.9, engine 118.8, engine with rain and self-shading 98.0 kWh/m2; T23C `merge_build` verified `way_1004593677` cool 95.89 vs E+ 96.87 (−1.02 %), heat 26.16 vs E+ 26.04 (+0.45 %). So U.S. scores are not meaningful before T23 C is merged.
- Earlier card results through the zone path (M8, T20, T21) are suspect because of the T24b fault.
- **Cooling tower energy — Resolved in T26b:** across all 5 chiller+tower `usdiag` runs (0.149–0.858 kWh/m2), `us_key.csv` records `heat_rejection_eui_kwh_m2 = 0.0` and excludes `HeatRejection:Electricity` from `total_eui_kwh_m2` (<= 0.0042 kWh/m2 vs ABUPS End Uses minus Heat Rejection); engine keeps tower in `heat_rejection_eui_kwh_m2` and excludes from `total_eui_kwh_m2`.

### Where things are
- Scratch: `/private/tmp/claude-501/s/033627742012/scratchpad/` (a reboot can clear it). Lasting copy of the patches, logs, answer key and reference runs: `~/openubem_us_savings_run_2026-12-23/gpu_work_2026-12-24/`.
- Answer key: `us_key.csv`, 9,841 finished EnergyPlus rows (development baseline 928, held-out 935). The held-out half is never used in development.
- U.S. checkpoint, checksums verified: `~/openubem_us_savings_run_2026-12-23/colab_handoff_2026-12-24/` (`us_checkpoint_2026-12-24.tgz` SHA-256 `000dd763e506348ea083008a240e34f86425923a85f4b94421864f51feb2f7b2`; `idfs.tar.zst` `8bd705137506978a772b4ae5f2d73c0f2b1b2fd96709bf72dac2d9dcb8907f02`; `b.tgz` `b866454371fe4212b4fc3104ab49ec2bd3590c102b8c010ac007b1761bad82bb`) and `tools/full.csv` (`c721dd4f545d8d83b00dd810b4b1af0ce304d628351f5ac148c4475b37ea3214`). 9,876 of 65,112 cases, 9,870 good. It is the answer key and is never mixed into the engine's table.
- European files: `~/openubem_us_savings_run_2026-12-23/tools/eu_full/eu_full_bundle.tar.gz` (166 MB, SHA-256 `38db79865d0e1da54abc4dd9edbc4eba24ab7610ae6195cb68801ec9729ae40e`, 5,887 homes in 8 cities; Bologna frozen, Cape Town never leaves the Mac).

### After the full runs
1. New U.S. baseline tables (`scripts/paper/build_adopted_fleet_table.py` columns, `remove_dhw_double_count.py`), then savings and carbon (`scripts/paper/retrofit_carbon.py`). Results folder first, audit, then the repo; closes T10.
2. European summaries and the flat spread (T07) from the corrected European run.
3. Correct every published number with supersession marks: plan, this prompt, `docs/docs_EXPLANATION/Results/OpenUBEM_results_Resolution.md`, debug references (close FINDING 302), `OpenUBEM_fundamentals.md`, European prompt, `docs/PROJECT_CHECKLIST.md`, `scripts/paper`, `scripts/analysis`.
4. Known buildings that failed in EnergyPlus: `way_472961043` (0.97 m2 triangular room), `way_472961091`, `way_472961092`, `way_472961093`, `way_99868622`. Treat them the same way in baseline and all 7 measures, and state the population.
5. The cloud server is off. Its 100 GB disk is still parked (about $0.33 a day): ask the owner before deleting it.

### Results so far
- **U.S. roof test, sound:** 398 of 400 random buildings compared (1 failed, 1 not finished and repeated in the full run). Pooled energy 187.46 to 188.12 kWh/m2, +0.35 % (95 % +0.23 to +0.60); cooling +1.6 %, fans +1.5 %, heating −0.6 %; lighting, equipment and hot water unchanged; per building −1.9 % to +6.3 %. Files: `~/openubem_us_savings_run_2026-12-23/sample/`.
- **European roof test, sound (2026-12-23):** 160 random homes (20/city across 8 non-frozen cities) + 24 unchanged controls = 184/184 finished, 0 failed, 0 roofs left dark, controls max diff 0.000 % vs published heating, 1 benign non-convex shadowing severe (`HU-BUD-ERZSEBETVAROS` `relation/3456594`). Heating drops in every city (pooled sample −4.00 %, 75.11 to 72.10 kWh/m2; homes −26.4 % to −0.1 %): Madrid −10.75 % (95 % −12.89 to −8.94), Vienna −7.74 % (−9.26 to −6.37), Lyon −5.14 % (−6.34 to −4.32), Yerevan −4.64 % (−5.54 to −3.85), London −4.11 % (−7.01 to −2.68), Budapest −4.00 % (−4.70 to −3.36), Montréal −2.59 % (−3.01 to −2.30), Helsinki −0.75 % (−0.95 to −0.57). Files: `~/openubem_us_savings_run_2026-12-23/tools/eus/res.csv`.
- **European wall-builder check (FINDING 300, 2026-12-23):** 12 previously affected homes (11 Vienna + 1 London) x 3 modes (`old`, `oldsun`, repaired Rust `new`) = 36/36 finished (`rc=0`), 0 size mismatches. `new` vs `oldsun` (same roof sun): heating 0.000 % on 10/12, within −0.012 % on 2 (`AT-VIE-5345334` −0.002 %, `AT-VIE-5525566` −0.012 %; total within −0.009 %). One non-pairing shadowing severe on `AT-VIE-5331426` (`new` only; energy identical). Rust wall builder stays off (`OPENUBEM_RUST_EXTRUDER=0`). Files: `~/openubem_us_savings_run_2026-12-23/tools/eus/res_wall.csv`.
- **Count:** all 8,139 U.S. models and all 7,446 published European homes (28,091 roofs) have at least one outdoor roof without sun.
- **Parity:** the roof fix on the machine equals the repo fix on 40 of 40 models. The European script gives the published heating exactly for an unchanged Montréal home (112.693 kWh/m2); with roof sun that one home needs 3.6 % less heating.
- **Old savings run (roofs without sun):** stopped at 2,326 of 56,973, kept on the machine (`/content/run`, `/content/oldrun_partial.tgz`). Do not continue it or use its numbers. Its machine test stays valid: 186 of 186 cases finished, 46 of 46 baselines equal to the adopted totals.

### Rules that still hold
- **Do not start any fast U.S. run until CP-10 passes (owner decision 2026-12-24, plan Part G).** The fast tool drops fresh air in every building and treats small-office heat pumps as gas (FINDING 301, plan §8 T20–T21). T21 was therefore not run.
- **The 2026-11-29 fast hourly pilot** (`openubem/outputs/comparisons/gpusim_us_pilot/`, 1,367 buildings) read outdated building files. Do not cite it.
- Next free number: FINDING 308. Read next: plan §6 Part G, §7 CP-9 and CP-10, and the newest §8 entries (T22 to T25a) only.

## Where each task stands

- Done and audited: T01–T07, T09, T11, T13–T17, T19, T19b, T20. T18 (faster preparation of the fast runs) works, but only serves the fast tool.
- **T10 carbon by measure:** waits for the full U.S. run on the GPU engine.
- **T08 hourly profiles (D-IMP-06):** code built and tested; the EnergyPlus re-run of 1,367 buildings (`scripts/cluster/paper_hourly_rerun.sbatch`, case list `paper_hourly_pilot_case_list_2026-10-21.csv`) is prepared and also held at CP-6. Needs its own yes; ask after the savings run is settled.
- **T12 envelope measure:** not built; three measures kept (D-IMP-02).
- **T21 full fast run:** not run, see "Rules that still hold". Processor and T4 results also differ (worst building 48 % on cooling); cause not looked at.
- Adopted EnergyPlus U.S. baseline (D-IMP-05, untouched): **154.10 kWh/m² over 8,139 buildings, carbon 1,037,572 t** (`openubem/outputs/comparisons/paper_dhw-fix_summary_2026-10-21.json`). City errors NYC −29.8 %, LA −3.2 %, Austin −29.4 %; R² 0.882 / 0.900 / 0.715.
- EU flat spread (T07): 7,253 / 7,253 buildings pass; median spread ratio 2.54, top ÷ middle 1.99.
- Release list (T11): 19,583 files, 16,308 releasable / 3,275 not; no UK files; Cape Town never releasable.
- Retrofit check (T09): setback applied to 8,071 buildings (0.056 K delta).

## Git

- **Part G work of 2026-12-24 is not committed.** When the owner confirms, commit by explicit path only: `openubem/gpusim`, `scripts/gpusim`, `tests/gpusim`, the plan, this prompt, the debug references. Not ours, leave out: `openubem/outputs/gpusim_m1_cells.csv`, `gpusim_m2_stage_b.csv`, `gpusim_m3_cells.csv`, `s3_campaign` outputs, and the European manager prompt. Never bare `git status` or `git diff` at the repo root.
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
