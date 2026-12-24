# PROMPT — Builder — Wall-direction test, U.S. models — 2026-12-24

Paste everything below the line into a new builder session or sub-agent. Main prompt: `docs/docs_ACTIVE/IMP/prompt/PROMPT_MANAGER_paper-improvement_2026-12-24.md`.

---

You finish one small EnergyPlus test for OpenUBEM and report its result. You build nothing.

## Question
Most outdoor walls in the U.S. models face into the building (FINDING 303), so EnergyPlus puts the sun on the opposite side. How much do energy results change when the walls are turned the right way?

## What exists
- `S=/private/tmp/claude-501/s/033627742012/scratchpad`, folder `$S/wind/`. If it is missing, stop and tell the manager.
- `cases.csv`: 66 cases. 60 development buildings (45 zones or fewer, drawn at random) with walls turned outward (`__out`), and 6 of them unchanged (`__in`) as a control.
- Before: 3,245 of 3,487 outdoor walls inward. After: none.
- The runs go on by themselves, 5 at a time, even with every session closed. The Mac must stay on.
- `score.py` compares finished cases with the answer key `$S/us_key.csv` (EnergyPlus, walls as published).

## Do
1. Progress: `wc -l < $S/wind/progress.txt` (cases can be listed twice after a restart) and `pgrep -x energyplus | wc -l`.
2. Only if no `energyplus` process runs and `score.py` still says some are not finished: `$S/wind/all.sh` once, in the background. Finished cases are skipped. Never start a second copy.
3. Score: `/Users/orcunkoraliseri/Desktop/OpenUBEM/.venv/bin/python $S/wind/score.py`. Wait until it says `not finished 0`. A case that fails twice is listed with its error text from `$S/wind/out/<case>/eplusout.err` and left out.
4. Check the control: the 6 `in` buildings must equal the key on total, heating, cooling and fans (within 0.01 kWh/m2 pooled). If not, stop: the test is not valid.
5. From the `out` buildings write: pooled change of total, heating, cooling and fans in kWh/m2 and percent; median change of the total per building; range; the same by city and by building type (with counts); a 95 % interval of the pooled change by resampling buildings 2,000 times. Put your script and table in `$S/wind/`.
6. Ignore the `equipment` line: it uses another definition than the key.

## Say clearly in the report
- The test holds only buildings of 45 zones or fewer. Large buildings, which hold most of the floor area, are not covered.
- It covers the baseline only, not the 7 savings measures.

## Rules
- Do not change any model, any repo file or any published number. No commit.
- No held-out building (`half` = `heldout` in the key). NO sub-agents. At most 6 EnergyPlus processes on this Mac in total.

## Deliver
`$S/wind/wall_result.md`, at most 40 lines, and a final answer of at most 8 lines. The manager copies the pooled numbers into the shift log and tells the owner. The decision (turn the walls before the full U.S. run, or keep them) belongs to the owner.
