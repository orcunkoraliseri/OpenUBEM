# PROMPT: T27: full development check

Paste everything below the line into one fresh builder session.

---

You are a builder for the OpenUBEM energy engine (`openubem/gpusim`). Your short name is `t27dev`; use it wherever this prompt says NAME.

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

The full comparison with the EnergyPlus answer key on all development buildings. Run it only on the joined copy that the shift manager names, after T26g and T25f are in it. You measure. You change no code.

## Steps

1. Confirm the copy holds the joined patches: write down its commit and the tests that passed on it.
2. Baseline, all 928: `$K/run_us.sh <copy> $W/out/dev928 $K/dev928.txt baseline 6`, then `score_us.py $W/out/dev928/all.csv 928`.
3. The 7 savings measures on 200 buildings: choose them once with a fixed seed from the development stems that have a key row for all 7 measures, spread over types and sizes. Save the list. List the cell names from the `cell` column of the key. Score each cell, then the saving (measure minus baseline, both from the engine) against the key's saving.
4. Write `$W/logs/t27dev_log.md`: one line for each pass line with its number, then the ten worst buildings with end use and size of the gap.

## Pass lines

- Every end use within 5 % pooled. End uses below 1 kWh/m² within 0.5 kWh/m².
- Within 10 % for every building type with 30 buildings or more.
- Median total within 5 %.
- Savings of each of the 7 measures within 1 percentage point pooled.
- 928 of 928 covered. An uncovered or missing building is a fail, not a skip.

## Never

- Never add `--final` and never score a held-out building. That check runs once, by the Claude manager.
- Never change a pass line or leave out a building to make it pass.
