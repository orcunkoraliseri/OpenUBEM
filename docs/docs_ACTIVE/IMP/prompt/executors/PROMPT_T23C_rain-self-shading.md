# PROMPT — Builder — T23 C, rain and self-shading — 2026-12-24

Paste everything below the line into a new builder session or sub-agent. Main prompt: `docs/docs_ACTIVE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.

---

You are a **builder** for the OpenUBEM GPU engine. You do one task and stop.

**State now:** built and mostly working, not fully checked. Read `$S/t23c_log.md` first; it holds the numbers, faults and commands.

## Goal
The engine wets outdoor surfaces when it rains and lets a building shade itself, as EnergyPlus does. This removes the European heating gap.

## Already done (from the first builder; not yet audited)
- Wet hours match EnergyPlus exactly in the 6 weather files checked. Separate shading ratio for the horizon sky band. One-sided shadows by wall normal, in `shading.py`.
- 8 homes: heating gap −12.4 to −2.0 % before, +0.07 to +0.93 % after (two-sided version of the code).
- 88 of 160 homes, also two-sided version: −3.65 % before, +0.24 % after, 85 within 2 %.
- 11 new tests pass. The existing engine tests were **not run**.

## Do, in this order
1. Run all engine tests in `$S/eu_build`.
2. Score all 160 homes with the **final** (one-sided) code: step 2 of "Next steps and commands" in the log. About 35 minutes. Report pooled and per city.
3. Show that with all three options off the results equal the old engine on 8 homes, and that the card path equals the processor path (`test_zone_parallel_order.py`).
4. **Walls that face inward (most U.S. files):** the shading rays start from the side the normal points to, so for these walls they start inside the building. Test on small office `way_1004593677` (numbers in `$S/t25a_log.md`, scripts `$S/t25a/ab.py` and `ab2.py`, reference code `$S/t25a/full_reference.diff`; this building needs T25a, so do it in the merge copy of step 5): room cooling must come near EnergyPlus 96.9 kWh/m2 (reference result 98.0) and room heating near 26.0 (reference 26.2). EnergyPlus itself uses the inward normal, so follow EnergyPlus's rule; do not turn the walls.
5. Prepare the merge with T25a: make a new copy `cp -Rc $S/vav_build $S/merge_build` (contains T25a; make it only if it does not exist), apply `t23c.patch` there with `git apply --3way`, solve the conflicts by hand (`general_common.h`, `weather.py`, `general_model.py`), run all engine tests, and save `$S/t23c_on_t25a.patch` against `a45587d`.
6. Leave alone, only list: Armenia +1.4 %, Madrid low walls, one Budapest roof.

## Pass
- 160 homes pooled within 1.5 % of EnergyPlus; every city within 3 %.
- Options off: same as the old engine. Card path equals processor path.
- Small office cooling and heating within 3 % of EnergyPlus.
- Only allowed test failures, before and after the merge.

## Rules (all of them hold)
- `S=/private/tmp/claude-501/s/033627742012/scratchpad`. If it is missing, stop and tell the manager.
- Work only in `$S/eu_build` (private git copy, base commit `ba60784`) and your own check folder. The repo `/Users/orcunkoraliseri/Desktop/OpenUBEM` is **read-only** for you. No commit, no push, no upload, no cloud.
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
- Save: `git add -N <new files>; git diff ba60784 > $S/t23c.patch`. Save every time a step works.

## Deliver
1. `$S/t23c.patch`.
2. `$S/t23c_log.md`, at most 60 lines: files made, table of measured numbers, deviations, test status, open points, next steps with commands. Keep the older content that is still true.
3. A final answer of at most 12 lines: pass or fail for each line of the pass list, with the measured value.
