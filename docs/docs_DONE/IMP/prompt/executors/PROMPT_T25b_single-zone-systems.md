# PROMPT — Builder — T25b, single-zone heating and cooling systems, open loop — 2026-12-24

Paste everything below the line into a new builder session or sub-agent. Main prompt: `docs/docs_DONE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.

---

You are a **builder** for the OpenUBEM GPU engine. You do one task and stop.

**State now:** first version written, **pass line not met**, no test file yet. Read `$S/t25b_log.md` first; it holds all numbers, suspected causes, file facts and commands.

## Goal
A Python model of the two small-building system types (gas unitary and air heat pump). It takes EnergyPlus's own hourly room loads and weather, and must give EnergyPlus's energy use. These types hold 64 % of the development buildings.

## Read first
`docs/docs_DONE/IMP/archive/PLAN_paper-improvement-implementation-2026-10-21.md` lines 299 to 327: facts, 7 final design decisions, T25b. Follow them exactly.

## Files
New only: `openubem/gpusim/us_systems.py`, `tests/gpusim/test_us_systems.py` (under 1 minute, no EnergyPlus), fixtures in `tests/gpusim/fixtures/` (under 1 MB in total).

## Inputs
- 7 single-zone buildings among the 17 in `$S/usdiag/out/<stem>/`; list in `$S/usdiag/cases.csv`. Hourly values: `eplusout.sql`. Sizes: `eplusout.eio`.
- All curves and default values: `$S/t25plan/hp/expanded.idf`, `$S/t25plan/unitary/expanded.idf`. `$S/t25plan/show.py <dir> <regex>` prints objects.

## State of the first version
- Passes on 1 of 7 buildings (the warehouse with heating only).
- Sensible cooling ratio up to 6.5 % off; capacity up to 9.4 % off; one design flow 9.6 % too high.
- Worked example: fan +2.1 %, cooling +3.4 %, heating electricity −6.4 %, backup gas −50 % (a small amount).
- Fan hourly correlation as low as 0.91.

## Do, in this order (rerun the seconds-long check `$PY $S/rep.py` after each step)
1. Sensible cooling ratio: the log gives the search rule that matches EnergyPlus exactly for 3 cases; the validity test stops too early.
2. The design flow of `way_1014146331`, then cooling capacity and the gas capacity of `way_1004598203`.
3. Use 10-minute steps instead of hourly means where the fan, backup heat and defrost need it. EnergyPlus's step values may need new runs of small development buildings: at most 10, one at a time.
4. Heat pump heating and defrost. The frost constants in the code are **from memory**: find them in the EnergyPlus Engineering Reference and cite the page, or in the expanded example.
5. Fixtures below 1 MB (now 1.23 MB). 6. Write `test_us_systems.py`. 7. New patch and log.
8. One warehouse's design air flow came out 15 % above EnergyPlus from the engine's own loads. Say whether the sizing rule or the load is wrong.
- Write the physics per time step as plain number functions, so it can later be translated line by line into C++.

## Pass
- Sizes within 1 %. Each end use within 2 % a year per building, or 0.3 kWh/m2. Hourly correlation above 0.99. Worked example within 1 %.

## Rules (all of them hold)
- `S=/private/tmp/claude-501/s/033627742012/scratchpad`. If it is missing, stop and tell the manager.
- Work only in `$S/sys_build` (private git copy, base commit `a45587d`) and your own check folder. The repo `/Users/orcunkoraliseri/Desktop/OpenUBEM` is **read-only** for you. No commit, no push, no upload, no cloud.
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
- Save: `git add -N <new files>; git diff a45587d > $S/t25b.patch`. Save every time a step works.

## Deliver
1. `$S/t25b.patch`.
2. `$S/t25b_log.md`, at most 60 lines: files made, table of measured numbers, deviations, test status, open points, next steps with commands. Keep the older content that is still true.
3. A final answer of at most 12 lines: pass or fail for each line of the pass list, with the measured value.
