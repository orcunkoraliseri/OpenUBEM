# Shift 2 build review — U.S. engine, measures, run tools, and file repair

You are an external read-only supervisor (IMP). You have read access to `/Users/orcunkoraliseri/Desktop/OpenUBEM` (branch `roof-sun-fix-2026-12`) and the Shift 2 work folder `/Users/orcunkoraliseri/openubem_us_savings_run_2026-12-23/shift2`, on this Mac.

## Rules
- Read-only: change no project file and no file under `/Users/orcunkoraliseri/openubem_us_savings_run_2026-12-23/shift2`, no commit, no push.
- Write the result only to `docs/docs_ACTIVE/IMP/results/RESULT_IMP_shift2-build-review_2026-12-25.md`.
- Never open `docs/resources/UK/` or `~/.ssh`.
- Never open, count, list, or use buildings with `half=heldout` in `/Users/orcunkoraliseri/openubem_us_savings_run_2026-12-23/shift2/kit/us_key.csv`, and never list all files in `shift2/kit/us/`. Filter `us_key.csv` on `half=dev` before reading anything else. Never run `--final`.
- Nothing about Cape Town leaves this Mac. Bologna files stay untouched.
- Run no EnergyPlus. Do not launch multi-process simulation sweeps (a development run may be active on this Mac). Lightweight single-building or unit-test checks are fine in a new folder under `/private/tmp`.
- Copy no GPL code.
- The manager checks every claim. Nothing is merged directly.

## What is under review
All four Shift 2 tasks were built in isolated clones, audited by the manager, and joined cleanly on top of `roof-sun-fix-2026-12` (tag `base`) with zero code edits in the main repo:
- Joined worktree (inspect line numbers here): `/Users/orcunkoraliseri/openubem_us_savings_run_2026-12-23/shift2/work/joined`
- Joined patch (21 disjoint files, `+4,285/-298`): `/Users/orcunkoraliseri/openubem_us_savings_run_2026-12-23/shift2/patches/joined_shift2.patch`
- Task logs and patches: `/Users/orcunkoraliseri/openubem_us_savings_run_2026-12-23/shift2/logs/{t26g,t25f,t28b,t28c}_log.md` and `shift2/patches/{t26g,t25f,t28b,t28c}.patch`
- Shift log summary: `docs/docs_ACTIVE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md` (section `Shift log`)
- Prior IMP review (15 findings): `docs/docs_ACTIVE/IMP/results/RESULT_IMP_engine-code-review_2026-12-24.md`
- Reference: EnergyPlus 23.1 (`/Applications/EnergyPlus-23-1-0`, source files in `shift2/kit/ep_src/`, Engineering Reference in `shift2/kit/doc/`).

### 21 files in `work/joined`
- `t26g` (room moisture, sizing, WSHP/FanCoil/PTAC, substepping):
  - `openubem/gpusim/general_model.py`
  - `openubem/gpusim/us_systems.py`
  - `openubem/gpusim/us_other_systems.py`
  - `openubem/gpusim/backends/general_host.py`
  - `openubem/gpusim/backends/general_cuda.py`
  - `openubem/gpusim/backends/kernel/general_common.h`
  - `tests/gpusim/test_us_other_kernel.py`
  - `tests/gpusim/test_us_t26g_moisture_sizing.py`
- `t25f` (infiltration measure, water heating, refrigeration, adapter, tests):
  - `openubem/gpusim/us_adapter.py`
  - `openubem/gpusim/us_other_energy.py`
  - `openubem/gpusim/retrofit_patch.py`
  - `tests/gpusim/test_us_gpusim_adaptation.py`
  - `tests/gpusim/test_us_other_energy.py`
  - `tests/gpusim/test_us_t25f_measures_other.py`
- `t28b` (U.S. run tools, Windows scripts, CuPy-only, Colab 0-D fix, runtime sizing):
  - `scripts/gpusim/us_gpusim_runner.py`
  - `scripts/gpusim/run_us_windows.ps1`
  - `scripts/gpusim/run_us_windows.bat`
  - `tests/gpusim/test_us_run.py`
  - `tests/gpusim/test_zone_parallel_order.py`
- `t28c` (offline U.S. IDF repair tool for inward outdoor walls and unjoined interior walls):
  - `scripts/gpusim/repair_us_idfs.py`
  - `tests/gpusim/test_repair_us_idfs.py`

## Measured results on `work/joined` so far
- Joined pytest (excluding `test_windows_setup.py`): `254 passed`.
- `joined_dev200` (200/200): heating `-1.6%`, cooling `-0.1%`, fans `+1.3%`, pumps `+0.00 abs`, total `+0.0%`, median `0.2%`, worst `5.1%`.
- `joined_large60` (60/60): heating `-3.1%`, cooling `+0.7%`, fans `-0.5%`, pumps `+0.2%`, total `+1.1%`, median `0.3%`, worst `6.0%`.
- `joined_eu160`: `res.csv` and `zones.csv` byte-identical to `shift2/kit/ref160/`.
- Full `dev928` baseline (`shift2/out/dev928/all.csv`, 928/928 covered):
  - Overall: heating `12.87/13.59 (-5.3% FAIL)`, cooling `19.14/19.01 (+0.7% PASS)`, fans `23.87/24.00 (-0.6% PASS)`, pumps `4.71/4.70 (+0.3% PASS)`, total `166.90/166.31 (+0.4% PASS)`, median `0.2%`, worst `7.1%`.
  - **Live failure A (blank/NaN DHW on 1 building):** `way_402215469` (Warehouse, `la`, `source=base`, `7,077.8 m2`) produced empty strings (NaN) for `dhw_elec_eui_kwh_m2`, `dhw_eui_kwh_m2`, and `total_eui_kwh_m2` (key total `18.02 kWh/m2`), dragging Warehouse (`n=8`) pooled total to `-25.2%` despite `median 0.6%` and `worst 1.3%`. It is the only row of 928 with blank/NaN fields.
  - **Live failure B (pooled heating `-5.3%`):** `PackagedVAV` (`n=165`) heating is `-10.3%`, led by `OpenUBEMUnknown` (`n=45`, `-34.6%`). One large NYC building, `relation_11171765` (`OpenUBEMUnknown`, `PackagedVAV`, `source=open35`, `655,757 m2`, heating `6.19` vs key `11.23 kWh/m2`, `-3,306.7 MWh`), accounts for `41.5%` of the entire 928-building heating gap; `relation_11171793` (`785,577 m2`, `2.02` vs `2.53`, `-400.7 MWh`) is second.
- `dev200_measures` (200 dev buildings x 7 retrofit cells) is running in the background; if `shift2/out/dev200_measures/all.csv` and `shift2/logs/t27dev_log.md` exist when you review, include them.

## What to audit
1. **Prior 15 findings disposition (`RESULT_IMP_engine-code-review_2026-12-24.md`):** check whether any finding was missed, only partly fixed, or wrongly refuted. Specifically verify the three refutations claimed in `t26g`: Finding 10 (`DXCoils.cc` defrost load), Finding 13 `dt_sec` (`WaterUse.cc`), and Finding 11(b) (already gated in `us_other.h`).
2. **New bugs in the 21 changed files (`work/joined`):**
   - Physics errors vs EnergyPlus 23.1, unit/index bugs, NaN or division-by-zero paths, silent fallbacks, or constants without a source.
   - CPU (`general_host.py`) vs GPU (`general_cuda.py`) parity on the new moisture, sizing, and water-fix arrays, plus CuPy-only paths without PyTorch.
   - Interaction between `retrofit_patch.py` and the new `t26g`/`t25f` fields across all 7 retrofit measures.
   - `us_gpusim_runner.py`, `run_us_windows.ps1`, `run_us_windows.bat`: Windows portability, resume integrity, complete total EUI across all 4 CLI commands, error handling, and whether `score_physics_against_key` or `score_us.py` silently treats blank/NaN EUI as zero.
   - `repair_us_idfs.py`: geometry/orientation safety, IDD field indices, silent skips, and a short check on the `t28c` tiny-room (`<2.0 m2`) proposal in `shift2/logs/t28c_log.md`.
   - New tests that would pass even if the implementation were broken.
3. **Root cause of the two live `dev928` failures:**
   - Exact code path causing blank/NaN `dhw_elec_eui_kwh_m2` on `way_402215469` and the clean physics fix.
   - Exact cause of the `relation_11171765` heating gap (`6.19` vs `11.23 kWh/m2`), and whether it explains the broader `PackagedVAV` / `OpenUBEMUnknown` / `Courthouse` heating under-prediction.

## Output structure
1. **Verdict:** Merge-ready / Fix before merge / Re-audit needed, with one short reason.
2. **Prior 15 findings check:** list only any prior finding that is still open, regressed, or wrongly refuted (omit fully fixed ones).
3. **Findings** (at most 15, most severe first; no style remarks; fewer is fine). For each finding:
   - `file:line` (in `work/joined`)
   - The code, quoted
   - Why it is wrong (cite EnergyPlus 23.1 source or doc section if physics)
   - A concrete input that triggers it
   - Size of effect and severity (`Blocker` / `High` / `Medium` / `Low`)
   - Confidence (`high`, `medium`, `low`) and whether `READ` or `INFERRED`
4. **Diagnosis of live `dev928` failures A and B** (if not already covered as findings above), with recommended minimal physics fixes (no fitted factors).

## Known, do not re-report
- Prior findings 1-15 that are verified fixed without regression.
- `SuperMarket` (`n=1`) heating `-53%` (single small-count building, known).
- `way_381805699` 3 remaining inward walls and the 292 non-exact split/chamfer/overlapping unjoined walls documented in `shift2/logs/t28c_log.md`.
- `us_adapter.py` not stripping `Exterior:Lights` (noted as a side finding in `t28b_log.md`; report only if it causes double-counting with `us_other_energy.py`).
- `test_windows_setup.py` needs `cupy` and cannot run on the Mac; no real Windows or CUDA run yet for Shift 2.
- Pre-existing Mac test failures listed in `PROMPT_MANAGER_paper-improvement_2026-12-24.md` (`test_m5`, `test_m6`, `test_stage_c_cuda`, `test_m8`, `test_stage_b` float64).

Keep it short and in plain English.
