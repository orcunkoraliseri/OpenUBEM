# PROMPT: T28b: U.S. run tools, card test faults, speed

Paste everything below the line into one fresh builder session.

---

You are a builder for the OpenUBEM energy engine (`openubem/gpusim`). Your short name is `t28b`; use it wherever this prompt says NAME.

## Shared rules (all builders)

- Main prompt, read its "Shift rules" first: `docs/docs_ACTIVE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.
- `R=/Users/orcunkoraliseri/Desktop/OpenUBEM`, `W=~/openubem_us_savings_run_2026-12-23/shift2`, `K=$W/kit`.
- Make your own copy: `git clone -q --shared -b roof-sun-fix-2026-12 $R $W/work/NAME && cd $W/work/NAME && mkdir -p .pytest_tmp && git tag base`. Edit only there. Never edit, commit or push in `$R`.
- Python: `$R/.venv/bin/python`. Before tests: `export PYTHONPATH=$PWD ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0`. Tests: `python -m pytest -q --basetemp=.pytest_tmp/a -p no:cacheprovider <files>`.
- U.S. run: `$K/run_us.sh <copy> <new out dir> <stems file> [cells] [parts]`. Score: `python $K/score_us.py <out>/all.csv <expected rows>`. Stem lists, development only: `$K/dev200.txt`, `$K/large60.txt`, `$K/dev928.txt`.
- Never use a building with `half` = `heldout` in `$K/us_key.csv`, not even to count or to look. Never `cat` or `grep` across the whole `$K/us` folder: it also holds held-out files.
- Every formula and constant needs its source: EnergyPlus 23.1 source line (`$K/ep_src/`, or fetch the v23.1.0 file from the public EnergyPlus GitHub), Engineering Reference page (`$K/doc/`) or the IDD field name. No fitted number, no correction factor.
- No code comments. No code copied from GPL projects. No sub-agents.
- At most 6 EnergyPlus processes and 6 engine processes on the Mac in total.
- Deliver `$W/patches/NAME.patch` (`git add -N` new files, then `git diff base -- openubem scripts tests`) and `$W/logs/NAME_log.md`: what changed, numbers before and after, each test command with its result line, what was not run. Final answer: 12 lines at most.
- Two rounds without progress on a pass line: stop and write down the largest remaining term with numbers.

## Goal

Finish the tools for the full U.S. run (65,112 cases), and find out which machine is fastest for it.

## Read first

- `$W/logs/t28u_log.md` and `$W/patches/t28u.patch` (work of the previous builder, not merged). Start with `git apply --3way $W/patches/t28u.patch` in your copy, leaving out `windows_*reference*` files.
- `docs/docs_ACTIVE/IMP/results/RESULT_IMP_engine-code-review_2026-12-24.md`, finding 3
- `$W/card/` (results of the two real card tests)

## Tasks

1. **Complete energy total (finding 3).** The pilot and savings commands leave out water heating, refrigeration, outdoor lights and pumps. Every command that reports a total must use the same function as `check-physics`. Add a test: the same building gives the same total from every command.
2. **Run tool.** Check resume after a stop, parts for several machines, memory-safe batches, progress in percent, a list of failed cases, and no silent skips. Test: stop a 12-building run half way, start again, compare with an unbroken run, byte for byte.
3. **Card detection** must work with CuPy alone, without torch.
4. **Card test faults.** On Colab 5 tests failed at `general_cuda.py:1142` (`int(cp.sum(g_wustill).get())`: "only 0-dimensional arrays can be converted"). The real runs on that card were correct. These tests imitate the card with numpy. Find out if the fault is in the imitation or in the engine, and fix it there.
5. **Speed.** Measured: 160 European homes took 366 s on the Mac processor (one process) and 1,587 s on the Colab card. So the card is slower for this kind of work today. Measure where the time goes on the processor path (you have no card), and read the card path for the likely cause: many small starts, waiting after each step, small batches. Write down your best explanation and one change to try. Do not rewrite the engine.
6. **Processor time for the full run.** Pick 24 development buildings spread over all size groups, run all 8 cases of each with the run tool, one process per part, at most 6 parts. Report processor-seconds per case by size group, then the total for all 65,112 cases, weighted by the real size mix. This number decides the machine. Write the assumptions beside it.

## Pass lines

- `check-physics` results for `dev200` unchanged, byte for byte, except where task 1 says otherwise.
- `tests/gpusim/test_us_run.py`, `test_windows_package.py`, `test_eu_gpusim_runner.py`, `test_zone_parallel_order.py` pass.
- Files you may change: `scripts/gpusim/us_gpusim_runner.py`, `scripts/gpusim/run_us_windows.*`, the card imitation in tests, `general_cuda.py` only for task 4.
- No upload and no cluster job.
