# PROMPT — Builder — T28 European part, Windows start package — 2026-12-24

Paste everything below the line into a new builder session or sub-agent. Main prompt: `docs/docs_DONE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.

---

You are a **builder** for the OpenUBEM GPU engine. You do one task and stop.

**State now:** built and tested on the Mac with an imitated card; not audited. 36 tests pass (builder's number). Read `$S/t28_log.md` first: steps, known faults, copy list. Never run on Windows or a real card; the PowerShell file was never run or syntax-checked.

## Goal
At Bath University the owner opens one folder on a Windows computer with an NVIDIA card (model unknown), runs one check, then one start command. Read `docs/docs_DONE/IMP/archive/PLAN_paper-improvement-implementation-2026-10-21.md` lines 382 to 386.

## What must work
- **Check command:** prints card, memory, driver, CUDA package and Rust state, runs one small home on the card. No NVIDIA card or too old a driver: stop with one plain sentence. Never fall back to the processor silently.
- **Start command** (`scripts/gpusim/run_eu_windows.ps1`): installs what is missing, runs a sample first, then the full European run of 5,887 homes.
- **Run:** finished homes are saved safely; the same command continues after a stop; batch size from free card memory (4 GB must work); a batch that runs out of memory is split; very large buildings get their own batch; percent, elapsed, remaining time and `progress.json`.
- **On the card at Bath, as part of the check:** the zone-order test and a small European sample compared with stored processor results; difference above 1 % is reported.

## Do, in this order
1. Finish the open points in the log. Known: the patch loses the Windows line ends of `scripts/gpusim/run_eu_windows.bat`; make this safe (for example a `.gitattributes` line for `*.bat` only, inside the copy). The two stored reference files must be remade after T23 C is merged, because T23 C changes the results: write the exact command for that in the log.
2. Run the tests of the runner and all engine tests.
3. Rerun the 40 homes on the processor and compare with `$S/chkb/p0` and `$S/chkb/p1`: `$PY -I scripts/gpusim/eu_gpusim_runner.py --bundle $S/eu_full --device cpu --names $S/chkb/n0 --workers 2 --roof-sun 1 --out <new dir>` (same with `n1`), then `cmp` on `res.csv` and `zones.csv`.
4. Read the PowerShell file line by line for paths with spaces, missing admin rights and no internet. It cannot be run on this Mac: write "not run on Windows".
5. In the log, write the exact list of files to copy by OneDrive with sizes and checksums, and at most 8 plain steps for the owner. No account names, keys or private paths.

## Pass
- Tests for resume, batch split, missing card, old driver and full disk pass with a fake card.
- 40 homes identical.
- Only allowed test failures.
- Real card and Windows: "not tested", never "works".

## Rules (all of them hold)
- `S=/private/tmp/claude-501/s/033627742012/scratchpad`. If it is missing, stop and tell the manager.
- Work only in `$S/win_build` (private git copy, base commit `ba60784`) and your own check folder. The repo `/Users/orcunkoraliseri/Desktop/OpenUBEM` is **read-only** for you. No commit, no push, no upload, no cloud.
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
- Save: `git add -N <new files>; git diff ba60784 > $S/t28.patch`. Save every time a step works.

## Deliver
1. `$S/t28.patch`.
2. `$S/t28_log.md`, at most 60 lines: files made, table of measured numbers, deviations, test status, open points, next steps with commands. Keep the older content that is still true.
3. A final answer of at most 12 lines: pass or fail for each line of the pass list, with the measured value.
