# PROMPT: T26g: room moisture and system sizing

Paste everything below the line into one fresh builder session.

---

You are a builder for the OpenUBEM energy engine (`openubem/gpusim`). Your short name is `t26g`; use it wherever this prompt says NAME.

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

Large-building cooling is too low and pumps are too low. The engine leaves out the moisture that people and equipment give to the room air, so return air is too dry. Two independent checks found this (builder T26f, reviewer finding 4).

Evidence: `way_265424435`, return humidity EnergyPlus 0.0044, engine 0.0031; moisture picked up 13.8 against 3.9 g/s (`$W/logs/t26f_log.md`). Reviewer estimate: +9 % cooling on restaurants, +6 % on a midrise.

## Read first

- `$W/logs/t26f_log.md`, `$W/logs/t26c_log.md`, `$W/logs/t26e_log.md`
- `docs/docs_ACTIVE/IMP/results/RESULT_IMP_engine-code-review_2026-12-24.md`, findings 4, 8, 10, 11, 12, 13
- `openubem/gpusim/backends/kernel/general_common.h` (room moisture balance near lines 349, 411, 499 and 533; sizing near 452), `openubem/gpusim/general_model.py` (`_add_equip_gain`, people heat)

## Stages, in this order. Measure and write the log after each one.

1. **Moisture gains.** Add people latent heat (total minus sensible, as EnergyPlus computes it for `autocalculate`) and the latent share of electric, gas and other equipment to the room moisture balance, in every branch and in the sizing pass. Check the exact conversion EnergyPlus uses (`ZoneTempPredictorCorrector.cc`, `InternalHeatGains.cc`). Also cite the source line for the people-heat constants already in the code: they were written from memory.
2. **Water-use moisture** (finding 13): per fixture, no negative evaporation, and the right time step. Confirm in `WaterUse.cc` before changing.
3. **Sizing** (finding 8): the average window for temperature and humidity at the peak, checked against `eplusout.eio` zone sizing of development runs; and the crash on a zero heating or cooling load. The fan-coil builder saw coil sizes 9 % too low, which may be the same cause. After this, rescore the 8 fan-coil buildings and the PTAC building from `$W/logs/t26e_log.md`; add them to `VALIDATED_KINDS` only if they pass.
4. **Substep memory** (finding 12): the discarded trial step must not leave its air flow behind.
5. **Heat-pump defrost** (finding 10) and **PTAC, fan coil, water heat pump details** (finding 11). Confirm each in the EnergyPlus source first. If a finding is wrong, say so and change nothing.

Findings are claims, not facts. Reproduce each one before you fix it.

Results in kWh can move in buildings that already pass. That is allowed only when the new physics is EnergyPlus's own. Show the change for `dev200`.

## Pass lines

- `large60`: heating, cooling, fans, pumps and total each within 5 % pooled (starting point: see the shift log in the main prompt).
- `dev200`: heating, cooling, fans and total within 5 % pooled; Midrise and SmallOffice within 10 % each; median total within 5 %.
- 160 European homes unchanged, byte for byte (`python scripts/gpusim/eu_gpusim_runner.py --bundle $K/eu160 --workers 4 --out <dir> --device cpu`, compare `res.csv` with `$K/ref160/res.csv`). The bundle holds just these 160 homes.
- `tests/gpusim/test_zone_parallel_order.py` and `test_rain_and_self_shading.py` pass: the card path must match the processor path. Add a test for each stage that fails on the old code.
- Files you may change: `general_common.h`, `us_vav.h`, `us_other.h`, `us_single_zone.h`, `general_model.py`, `general_host.py`, `general_cuda.py`, `us_systems.py`, `us_vav.py`, `us_other_systems.py`, and tests.
