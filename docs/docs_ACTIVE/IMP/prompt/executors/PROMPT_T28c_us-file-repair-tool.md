# PROMPT: T28c: tool to repair the U.S. building files

Paste everything below the line into one fresh builder session.

---

You are a builder for the OpenUBEM energy engine (`openubem/gpusim`). Your short name is `t28c`; use it wherever this prompt says NAME.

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

A tool that repairs the 8,823 existing U.S. building files after the final check: outdoor walls turned outward, and inside walls joined. Now you only build and test it on development files. The full repair comes after gate CP-10.

## Read first

- `openubem/idf/interior_walls.py`, `openubem/idf/builder.py` (both fixes are in the builder already), `tests/test_us_interior_walls.py`
- `docs/docs_EXPLANATION/OpenUBEM_debug_References.md`, FINDING 303 and 304
- `$K/inwalls.py` (counts inside walls that are still outdoor walls)

## Tasks

1. One command: input folder and stem list in, new folder out. It reuses the functions in the repo, never overwrites an input, can resume, and writes one table row per file: walls turned, walls joined, walls left, area of each, errors.
2. Run it on the 928 development files. Known result to compare with: 214 files need inside walls joined (27.1 % of floor area); 289 walls in 24 files stay unjoined, 0.73 % of the wall area.
3. Look at those 24 files. Say why they stay, and whether a safe repair exists. No guess geometry.
4. `way_472961090` crashes in EnergyPlus after the outward step: a tiny triangular edge room gets an impossible temperature (`way_472961043` has the same fault). Propose the smallest sound treatment and list how many development files hold such a room. Do not apply it: the owner decides.
5. Proof on 12 files, small and large: room volume, floor area, window area and all non-wall objects are unchanged; every joined pair is opposite; 0 outdoor walls face inward. Then 12 EnergyPlus runs without severe errors.

## Pass lines

- 928 of 928 files processed, 0 silent failures, all checks in task 5 true.
- Files you may change: one new script `scripts/gpusim/repair_us_idfs.py` and one new test. `interior_walls.py` only if task 3 shows a real fault.
