# PROMPT: T25f: savings measures, water heating, refrigeration, scoring

Paste everything below the line into one fresh builder session.

---

You are a builder for the OpenUBEM energy engine (`openubem/gpusim`). Your short name is `t25f`; use it wherever this prompt says NAME.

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

Fix the faults the code review found in the savings measures, in the energy outside heating and cooling, and in the scoring tool. The Claude manager confirmed 1, 2 and 5 by reading the code and the EnergyPlus field list.

## Read first

- `docs/docs_ACTIVE/IMP/results/RESULT_IMP_engine-code-review_2026-12-24.md`, findings 1, 2, 5, 6, 7, 9, 14, 15

## Tasks

1. **Air-sealing measure (finding 1).** Surface corners start one field later than the code reads, so the measure changes 0 of 928 buildings. EnergyPlus changed 337 of 622. Fix it, and the same reading fault in the floor areas used for lighting per room.
2. **Room temperature for water heaters and refrigeration (finding 2).** The engine names rooms `building::ROOM`; `compute_other_energy` looks for `room`. Match the names inside `us_other_energy.py`, not in the runner. A room that is still not found must give a clear error, not a silent 22 °C.
3. **Refrigeration fields (finding 5).** Take each index from the IDD by field name. The constant 0.004266 was checked earlier against the Engineering Reference: confirm the page, keep it if right, and fix only the load dependence if the source says so.
4. **Water heater cycling (finding 6).** Confirm in `WaterThermalTanks.cc` first. The 17 reference runs were within 1 % before: they must stay within 1 %.
5. **Scoring (finding 7).** Missing or uncovered buildings must be counted, listed, and make the overall result fail.
6. **Unconditioned rooms (finding 9)**, zone multiplier and roof text replacement (finding 14). First count how many of the 928 development files are affected. If none, add only a clear error or a test.
7. **Weak tests (finding 15).** Repair the tests that touch these files so that they fail on the old code.

Findings are claims, not facts. Reproduce each one before you fix it.

## Pass lines

- The air-sealing cell on development buildings with a key row for that cell: the number of changed buildings equals the key; savings within 1 percentage point pooled.
- `dev200` total within 5 % pooled, and water heating and refrigeration no worse than before. Show before and after.
- All `tests/gpusim/test_us_*.py` pass.
- Files you may change: `openubem/gpusim/us_adapter.py`, `openubem/gpusim/us_other_energy.py`, and tests. Not the runner (T28b) and not the engine core (T26g).
