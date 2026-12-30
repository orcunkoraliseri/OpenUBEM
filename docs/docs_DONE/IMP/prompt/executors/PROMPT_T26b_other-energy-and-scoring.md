# PROMPT — Builder — T26b, other energy and the scoring tool — 2026-12-24

Paste everything below the line into a new builder session or sub-agent. Main prompt: `docs/docs_DONE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.

---

You are a **builder** for the OpenUBEM GPU engine. You do one task and stop.

**State now:** not started. The copy is ready.

## Goal
Everything in the energy total that is not room heating, cooling, fans or pumps, plus one command that scores the engine against the EnergyPlus answer key.

## Read first
`docs/docs_DONE/IMP/archive/PLAN_paper-improvement-implementation-2026-10-21.md` lines 299 to 319, 336 to 339 and 352 to 354. Follow them exactly.

## Part 1, remaining energy
- Hot water from `WaterHeater:Mixed` (draw schedule, set temperature, mains temperature, efficiency or COP, losses), lifts, cooking, refrigeration, exterior lights, and every other end use counted by `openubem/results/parser.py`, split by fuel.
- Reference: the 17 runs in `$S/usdiag/out/<stem>/` (`eplusout.sql`); list in `$S/usdiag/cases.csv`.
- **Question to answer with evidence:** is the cooling tower's energy inside the key's total? The key shows 0.0 for every VAV building. If EnergyPlus reports tower energy that the key leaves out, keep the engine's total equal to the key's definition, write tower energy in its own column, and report it.

## Part 2, scoring
- Command `check-physics` in `scripts/gpusim/us_gpusim_runner.py`: takes a list of buildings and cells, writes one row per case with the key's end-use names, prints the T27 table (pooled, by building type, by system type, median building error, saving per measure).
- `--half dev` is the default. `--half heldout` works only together with `--final`. **Do not run the held-out half.**

## Files
New module and tests in `openubem/gpusim/` and `tests/gpusim/test_us_other_energy.py`; change `us_gpusim_runner.py` only to add the command.

## Pass
- Each item within 1 % on the 17 runs. Lighting and equipment checks unchanged. The scoring table is right on a small hand-made example. Without `--final`, asking for the held-out half stops with an error.

## Rules (all of them hold)
- `S=/private/tmp/claude-501/s/033627742012/scratchpad`. If it is missing, stop and tell the manager.
- Work only in `$S/misc_build` (private git copy, base commit `a45587d`) and your own check folder. The repo `/Users/orcunkoraliseri/Desktop/OpenUBEM` is **read-only** for you. No commit, no push, no upload, no cloud.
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
- Save: `git add -N <new files>; git diff a45587d > $S/t26b.patch`. Save every time a step works.

## Deliver
1. `$S/t26b.patch`.
2. `$S/t26b_log.md`, at most 60 lines: files made, table of measured numbers, deviations, test status, open points, next steps with commands. Keep the older content that is still true.
3. A final answer of at most 12 lines: pass or fail for each line of the pass list, with the measured value.
