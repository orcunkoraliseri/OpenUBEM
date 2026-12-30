# PROMPT — Builder — T26a, large-building air systems with plant, open loop — 2026-12-24

Paste everything below the line into a new builder session or sub-agent. Main prompt: `docs/docs_DONE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.

---

You are a **builder** for the OpenUBEM GPU engine. You do one task and stop.

**State now:** not started. The copy is ready.

## Goal
A Python model of the two variable-air-volume system types with fans, coils, boiler, chiller, tower and pumps. It takes EnergyPlus's own hourly room loads and weather, and must give EnergyPlus's energy use. These types hold 84 % of the U.S. floor area: this is the most valuable U.S. task.

## Read first
`docs/docs_DONE/IMP/archive/PLAN_paper-improvement-implementation-2026-10-21.md` lines 299 to 319 and 329 to 334: facts, 7 final design decisions, T26a. Follow them exactly.

## Files
New only: `openubem/gpusim/us_vav.py`, `tests/gpusim/test_us_vav.py` (under 1 minute, no EnergyPlus), fixtures in `tests/gpusim/fixtures/` (under 1 MB in total).

## Inputs
- 4 PackagedVAV and 3 VAV buildings among the 17 in `$S/usdiag/out/<stem>/`; list in `$S/usdiag/cases.csv`. Hourly loads, nodes, fans, coils, boiler, chiller, tower and pumps: `eplusout.sql`. Sizes: `eplusout.eio`.
- All curves and default values: `$S/t25plan/pvav/expanded.idf`, `$S/t25plan/vav/expanded.idf`. `$S/t25plan/show.py <dir> <regex>` prints objects.

## Do, in this order (each step fed with EnergyPlus's values and passed before the next)
1. Reader for objects and curves. 2. Zone air flows and dampers. 3. Supply temperature. 4. Fresh air, economizer, mixed air. 5. Fan. 6. Two-speed cooling coil (PackagedVAV). 7. Reheat and central heating coil. 8. Boiler and hot water pump. 9. Chilled water coil, chiller, tower and pumps (VAV). 10. Sizes. 11. The whole chain together.
- Finish PackagedVAV completely before the chilled water part. If time runs out, PackagedVAV alone is a useful delivery.
- Write the physics per time step as plain number functions, so it can later be translated line by line into C++.

## Pass
- Zone flows, supply temperature (mean error below 0.3 K) and sizes within 2 %. Each end use within 3 % a year per building, or 0.5 kWh/m2.

## Rules (all of them hold)
- `S=/private/tmp/claude-501/s/033627742012/scratchpad`. If it is missing, stop and tell the manager.
- Work only in `$S/vav_build` (private git copy, base commit `a45587d`) and your own check folder. The repo `/Users/orcunkoraliseri/Desktop/OpenUBEM` is **read-only** for you. No commit, no push, no upload, no cloud.
- NO sub-agents. Do not write plans. If the plan is unclear, stop and quote the unclear sentence.
- No fitted numbers, no correction factors. Every constant comes from the building file, the expanded example or the EnergyPlus reference text (`$S/t23/doc/`). No code copied from GPL projects. No code comments.
- Never use held-out buildings (`half` = `heldout` in `$S/us_key.csv`), not even to look. Exclude them by the `half` column before reading any result.
- EnergyPlus: at most 6 processes on this Mac in total (`pgrep -x energyplus | wc -l`). The wall test uses 5, so start at most one more.
- Never run bare `git status` or `git diff` in the repo. Never read `~/.ssh` or `docs/resources/UK/`.
- A missed pass line: name the largest remaining term with numbers and fix its physics. After two rounds without progress, stop and report.
- Report failures as failures and untested things as untested. Every "pass" needs the command and its output line.
- Print at most about 20 lines per command. Never print whole data files. Split slow checks into parts that run side by side.

## Commands
- `PY=/Users/orcunkoraliseri/Desktop/OpenUBEM/.venv/bin/python`; run inside the copy with `PYTHONPATH=$PWD OMP_NUM_THREADS=1 RAYON_NUM_THREADS=1`.
- Tests: `$PY -m pytest -q -p no:cacheprovider tests/gpusim/<file>`. Full set: all files except `test_windows_setup`, in 4 parts side by side.
- Failures allowed on this Mac (no card): `test_m6_solar_s1` (2), `test_stage_c_cuda` (2), `test_m8_eu_neighbourhoods` zone-parallel cuda test (1), `test_m5_router_integration` (2), `test_stage_b_cpu_float64_equals_stage_a` (1). Any other failure is yours to explain.
- Save: `git add -N <new files>; git diff a45587d > $S/t26a.patch`. Save every time a step works.

## Deliver
1. `$S/t26a.patch`.
2. `$S/t26a_log.md`, at most 60 lines: files made, table of measured numbers, deviations, test status, open points, next steps with commands. Keep the older content that is still true.
3. A final answer of at most 12 lines: pass or fail for each line of the pass list, with the measured value.
