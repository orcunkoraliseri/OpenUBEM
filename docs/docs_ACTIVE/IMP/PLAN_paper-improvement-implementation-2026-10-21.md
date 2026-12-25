# PLAN — paper-driven improvements and new features for OpenUBEM — 2026-10-21

## 1. Header

- **Slug:** `paper-improvement-implementation` · **Date:** 2026-10-21 · **Author:** manager session.
- **Design pointers (no DESIGN doc exists for this arc; these three reviews are the design input):**
  - `docs/docs_ACTIVE/IMP/investigations/INVESTIGATION_paper-improvement_2026-10-21.md` §3 (12 ranked items).
  - `docs/docs_ACTIVE/IMP/investigations/RESULT_gemini-antigravity_paper-review_2026-10-21.md` §2–§3, §8 (local Gemini, read the repo).
  - `docs/docs_ACTIVE/IMP/investigations/openubem_paper_review.md` §2–§3, §7, §9 (web Gemini; it did not receive the investigation, so its §2 rows do not map to ours).
- **Scope:** only items that change code, results or figures. Pure writing items (gaps section, related-work table, intended-users paragraph, limitations) are out of this plan; they wait for the paper draft.
- **Owner decisions needed (manager asks one at a time, in this order):**
  - **D-IMP-01** retrofit results: (a) reuse the existing 2026-09-26 scenario campaign with its own population stated, after the setback check in T09; (b) re-run all scenarios on the adopted baseline. Manager recommends (a). **Answered (a), owner 2026-10-21 ("yes lets go")**: T10 reuses the 2026-09-26 campaign with its own population (8,129) and baseline stated; no simulation. If the per-building scenario results are not on disk (T09 found the IDFs and measure records deleted 2026-09-28), T10 STOPS and reports what exists. T10 stopped 2026-10-21 (local harvest folders empty, §8). Manager submitted read-only Speed check job 1490960 on `/speed-scratch/o_iseri/openubem/fleets/fleet07_2026-09-26/` (output `/speed-scratch/o_iseri/imp_t10_probe_2026-10-21/probe.txt`); T10 resumes only if per-building results survive there. Job 1490960 COMPLETED (00:00:20): `fleet07_2026-09-26/out/` holds 0 `.sql` (cleanup job 1400796, 2026-09-27); the 40,746 scenario IDFs survive in `idfs/<cell>/` (infiltration 2,247, lighting 2,798, lighting+infiltration 3,359, setback 8,071, lighting+setback 8,071, setback+infiltration 8,100, all three 8,100) but carry the pre-fix double hot water; `fleet06b_2026-09-18/out/` has `.sql` but no measure was ever written into its scenario IDFs (block 7 plan line 17), so it is unusable. No per-building scenario result exists anywhere. **D-IMP-07**: (a) park T10 with the held simulations and, when the owner releases them, re-run the scenarios on the adopted baseline (D-IMP-01 option b); (b) compute fleet-level carbon from the 8-row summary with one fleet-average emission factor, no city split. Manager recommends (a). **Answered (a), owner 2026-10-21 ("yes progress as you recommend no need to ask anything")**: T10 PARKED with the D-IMP-06 re-run; nothing submitted.
  - **D-IMP-02** a corrected envelope retrofit measure (T12): build it, or keep three measures. **Decided by the manager 2026-10-21 under the owner's delegation ("no need to ask anything"): keep three measures; T12 not built.** Reason: the withdrawn measure failed because no verified public target beyond the code baseline OpenUBEM already applies could be found (`openubem/data/scenarios/measures.json:21-34`, `withdrawn_reason`); a new target would be invented, and it could not be tested while simulations are on hold. The owner can reopen it.
  - **D-IMP-03** flat-level `.sql` files for T07: **answered (a), owner 2026-10-21** ("ok keep going"): check Speed with one small read-only job (job 1490540, output `/speed-scratch/o_iseri/imp_t07_probe_2026-10-21/probe.txt`), submitted by the manager.
  - **D-IMP-04** hot water counted twice (CP-1): **answered (a), owner 2026-10-21** ("that is great no new simulations. lets go continue as you recommend"): remove the copy from the saved results, fix the model builder for future runs, no new simulations. → T13.
  - **D-IMP-05** adopt the T13 corrected figure: **answered (a), owner 2026-10-21** ("yes lets go"): 154.10 kWh/m² over 8,139 buildings, carbon 1,037,572 t, becomes the adopted U.S. fleet figure; every reader of 171.38 / 1,146,454 is updated in one pass. → T14.
  - **D-IMP-06** hourly profiles for the U.S. fleet: **answered (a) and put on hold, owner 2026-10-21** ("yes i am okay with that, but please preserve these simulations at side currently, progress other tasks that do not require new simulations"). The re-run is approved but not submitted until the owner says go; T09 and T11 run first. F10 was wrong (manager error, confirmed at `openubem/idf/outputs.py:63-78`): U.S. runs keep heating, cooling, gas and facility electricity as yearly totals only; hourly exists only for zone lights and equipment. EU runs (ideal loads) do carry hourly heating and cooling. Options: (a) re-run one neighbourhood per U.S. city on Speed with hourly facility and end-use meters added (outputs only; physics unchanged, current builder already counts hot water once), yearly sums checked against T01 within 0.1 %; (b) re-run all 8,139 the same way; (c) no new runs: U.S. hourly profiles show lights and equipment only, full profiles for EU sites. Manager recommends (a).
- **Manager amendment 2026-10-21 (owner: "can you handle every task without the need of simulations … you do not need to ask me anything just keep going"):** both held runs are prepared now so they can be submitted the day the owner says Speed is ready: T15 (D-IMP-06) and T16 (T10). No simulation, no ssh, no Speed in either. Two manager readings, recorded here: (1) D-IMP-06 "physics unchanged" = re-run the adopted IDFs themselves with hourly meters appended, not a rebuild; a rebuild with the fixed builder would also drop the copy's room heat gains, which are still inside the adopted heating and cooling (F14), and the 0.1 % check against T01 would fail by construction. The adopted view is reached as in T13: the district hot-water series is reported apart and left out. (2) T10 "on the adopted baseline" = scenario IDFs built from the adopted IDFs with the existing measure code; the baseline cell is not re-run, it is the T01 row of each building, proved reproducible by the T15 pilot; T13's correction is applied to baseline and scenarios alike.
- **Out of scope (owner, 2026-10-21):** anything using UK energy certificates (EPC / DEC). We cannot build it; no task reads, fetches or compares them.

## 2. Hard rules for the executor

1. Execute tasks in order. Do not propose alternatives. If a fact below is wrong or a path is missing, STOP and quote the conflict.
2. Never restate a published number in any doc. New numbers go only into the new output files named per task; the manager decides what is restated (CLAUDE.md "Done only after the audit").
3. Every new number names its population (building count) and its source vintage, in the file itself.
4. 🔴 More than one EnergyPlus run, or any batch over many `.sql` files → write the case list and the array script, then STOP. The manager submits on Speed (`sbatch --array`, `%32`, `--time=7-00:00:00` on the CLI). No local loops, no login-node compute.
5. Frozen: Bologna (`IT-BOL-GALVANI2`) files and the Speed `handover_4J_2026-10-06/` package. Read only. Bologna results may be read from `EU11_results_2026-10-08_*`.
6. Cape Town (`ZA-CPT-WOODSTOCK`) is internal only: may appear in internal tables, never in a release package or a published figure.
7. UK energy certificates are out of scope (owner, 2026-10-21): do not open `docs/resources/UK/`, and no task uses certificate data. No live HTTP fetches (CLAUDE.md: no live-network tests until §5.3 is unblocked).
8. Python is `.venv\Scripts\python.exe`. No code comments. Figures go to `openubem/outputs/` (flat), never under `docs/`. No `.py` under `docs/`.
9. Before debugging any error, search `docs/docs_EXPLANATION/OpenUBEM_debug_References.md`; register every solved error there.
10. Append one progress-log entry per task under §8. Do not edit §1–§7.

## 3. File layout

| Path | Task | New / changed |
|---|---|---|
| `scripts/paper/build_adopted_fleet_table.py` | T01 | new |
| `openubem/outputs/comparisons/paper_adopted_fleet_per_building_2026-10-21.csv` | T01 | new |
| `scripts/validation/phaseE_rescore.py` | T02 | changed: add `--input`, `--out-dir`, `--report` arguments; defaults unchanged |
| `openubem/outputs/comparisons/paper_rescore_adopted_2026-10-21.{csv,json,md}` | T02 | new |
| `openubem/outputs/paper_error_by_density_cell.png` | T02 | new |
| `scripts/paper/exclusion_census.py`, `openubem/outputs/comparisons/paper_exclusion_census_2026-10-21.csv` | T03 | new |
| `scripts/paper/provenance_breakdown.py`, `openubem/outputs/comparisons/paper_provenance_breakdown_2026-10-21.csv`, `openubem/outputs/paper_provenance_breakdown.png` | T04 | new |
| `scripts/paper/eu_climate_normalisation.py`, `openubem/outputs/comparisons/paper_eu_hdd_2026-10-21.csv`, `openubem/outputs/paper_eu_eui_vs_hdd.png` | T05 | new |
| `scripts/paper/compute_benchmark.py`, `openubem/outputs/comparisons/paper_compute_benchmark_2026-10-21.csv` | T06 | new |
| `scripts/paper/eu_flat_spread.py`, `openubem/outputs/comparisons/paper_eu_flat_spread_2026-10-21.csv` | T07 | new |
| `openubem/results/hourly.py` | T08 | new module |
| `scripts/cluster/paper_hourly_extract.sbatch`, `scripts/paper/hourly_case_list.py` | T08 | new |
| `openubem/outputs/comparisons/paper_hourly_profiles_2026-10-21.csv`, `openubem/outputs/paper_hourly_profiles.png` | T08 | new |
| `scripts/paper/retrofit_check.py`, `openubem/outputs/comparisons/paper_retrofit_check_2026-10-21.csv` | T09 | new |
| `openubem/outputs/comparisons/paper_retrofit_carbon_2026-10-21.csv` | T10 | new |
| `scripts/paper/build_release_manifest.py`, `openubem/outputs/comparisons/paper_release_manifest_2026-10-21.csv` | T11 | new |
| `openubem/idf/outputs.py` | T15 | changed: `HOURLY_METERS`, `write_outputs(..., hourly_meters=False)`; default output unchanged |
| `openubem/results/hourly.py` | T15 | changed: district hot-water series reported apart |
| `scripts/paper/add_hourly_meters.py`, `scripts/paper/hourly_pilot_cases.py`, `scripts/paper/hourly_pilot_merge.py`, `scripts/cluster/paper_hourly_rerun.sbatch` | T15 | new |
| `openubem/outputs/comparisons/paper_hourly_pilot_case_list_2026-10-21.csv` | T15 | new |
| `openubem/outputs/comparisons/paper_hourly_check_2026-10-21.csv` | T15 | new, written after the Speed run (manager) |
| `scripts/paper/scenario_build.py`, `scripts/paper/scenario_cases.py`, `scripts/paper/retrofit_carbon.py`, `scripts/cluster/paper_scenario_rerun.sbatch` | T16 | new |
| `openubem/outputs/comparisons/paper_scenario_case_list_2026-10-21.csv` | T16 | new |
| `tests/paper/test_*.py` | all | new, one module per script |

## 4. Pinned dependencies

Use what is already in `.venv`; install nothing. Needed: `pandas`, `numpy`, `matplotlib`, `sqlite3` (stdlib). If a task seems to need a new package, STOP.

## 5. Facts with citations

- F01 Adopted U.S. fleet: 171.383 kWh/m² over 8,139 buildings, carbon 1,146,454.12 t — `openubem/outputs/comparisons/open38_fix_summary_2026-09-30.json` keys `pooled_eui_c2`, `n_c2`, `carbon_t_c2`; adoption ruling `docs/docs_DONE/openings/prompts/DIRECTOR_PROMPT_openings.md:28-35`.
- F02 The adopted set is a base fleet plus two overlays: 488 typical-floor targets (`open35_resim_fleet_eui_2026-09-30.csv`) and the cooking/OPEN-38 re-run (`open38_fix_rerun_2026-09-30.csv`) — `docs/docs_DONE/openings/implemenation/previous/PLAN_three-rulings-2026-09-30.md:322`, `:343-348`.
- F03 The city re-score script reads `05_results.csv` per cell from `docs/docs_VALIDATION/validations/overAll/results/phaseE/` and writes its report to `docs/docs_ACTIVE/hvac-ServiceLoads/REPORT_phaseE_final.md`, a folder that no longer exists — `scripts/validation/phaseE_rescore.py:33-37`, `:107-118`. Benchmarks: CBECS regional files at `:46-48`.
- F04 Current city comparisons (NYC −31.3 %, LA −3.6 %, Austin −30.5 %; R² 0.877 / 0.902 / 0.723) are on the 2026-08-19 baseline, not the adopted one — `README.md` "Status & Validation" table.
- F05 21 of 8,160 U.S. buildings are outside the figure, each with a reason — `README.md` "Status & Validation"; EU left-out counts per district — `README.md` "European & International Locations" table.
- F06 EU refusal reasons: the stored `fallback_reason` is not always the true cause; the deep census replays the layout to get it — `scripts/eu17_refusal_census.py:1-15`.
- F07 Provenance token format `{METHOD}_{SOURCE}_{TIER}`, tiers HIGH / MEDIUM / LOW — `openubem/semantic/provenance.py:11`, `:30-43`.
- F08 EU results per building: `docs/docs_ACTIVE/europeanLocations/results/EU11_results_2026-10-08_per_home.csv` (3,870 rows + header; columns include `floor_area_m2`, `heating_kwh`, `has_result`) and `EU22_results_<SITE>_<date>_per_home.csv`.
- F09 EU weather files per district sit in `openubem/outputs/eu_evidence/EU-11/<SITE>_<variant>_<date>/weather/*.epw` (e.g. `AM-EVN-NORNORK_dw_2026-10-09/weather/am_yerevan_tmyx_2009_2023.epw`; Vienna `at_vienna_2007_2008_y2008.epw`).
- F10 Hourly outputs are written by default: zone heating/cooling, lights, equipment, temperatures, outdoor dry-bulb — `openubem/idf/outputs.py:12-22`; facility meters `:63`; trimming is off unless asked (`openubem/idf/builder.py:261`, `:568`).
- F11 Retrofit measures: `envelope_u_upgrade` is **withdrawn** (it equals the code baseline already applied), three are active — `openubem/data/scenarios/measures.json:21-34`; campaign builder `openubem/scenarios/campaign.py:42-64`.
- F12 Existing scenario campaign (2026-09-26): baseline 172.23 kWh/m² over 8,129 buildings, i.e. a pre-adoption vintage; savings: lighting −2.62 %, setback −0.03 %, airtightness −0.24 %, all three −2.89 % — `openubem/outputs/comparisons/fleet07_scenario_summary_2026-09-26.csv`.
- F14 Hot water is built twice in every U.S. model: a standalone water heater with its own draw (`openubem/idf/dhw.py:116-131`) and a second draw of the same size and schedule with no heater connected (`dhw.py:133-149`), which EnergyPlus bills as district heating. The results keep that second part as its own column `dhw_district_eui_kwh_m2`, already folded into `dhw_eui_kwh_m2` and `total_eui_kwh_m2` (`openubem/results/parser.py:598-599`, `:694-696`) and charged at the district carbon factor (`openubem/results/carbon.py:129`). The column exists in all three source files of T01 (F02). The second draw also gives room heat gains (`dhw.py:102-108`, `:142-143`), which stay in the saved heating and cooling.
- F13 Licences: Cape Town no redistribution (`README.md` EU notes 🔒); Armenia census "all rights reserved" (`investigations/INVESTIGATION_paper-improvement_2026-10-21.md` §3 row 11).

## 6. Tasks

### Part A — analyses on existing results (no simulation)

#### T01 — Build the adopted per-building fleet table

- **What:** one CSV with one row per building in the adopted 8,139 set: cell, building id, archetype, floor area, total energy, EUI, carbon, source (base / open35 / open38).
- **Why:** every later U.S. task needs the adopted numbers per building; today they exist only as a base plus two overlays (F02).
- **How:** read the base per-cell results named in the three-rulings plan, replace rows from the two overlay files (F02), keep the 8,139 population. Quote the exact base path from that plan with its line number in the progress log.
- **How to test:** pooled EUI = 171.383 (±0.001) and carbon = 1,146,454.12 (±1) and rows = 8,139, all compared with F01; unit test on a 3-row synthetic overlay.

#### T02 — Re-score the city and archetype comparisons on the adopted figure

- **What:** city-overall error and archetype R² per city on T01, plus error per density cell (centre / urban / suburban / rural) as a box plot.
- **Why:** both reviews say the paper cannot ship with comparisons scored on a superseded baseline (F04); the web review asks where the model works best (its §3 item 2).
- **How:** add `--input`, `--out-dir`, `--report` to `phaseE_rescore.py` (F03) without changing defaults; run it on T01, outputs to the T02 paths.
- **How to test:** with default arguments the script still reproduces the 2026-08-19 values (−31.3 / −3.6 / −30.5 %, R² 0.877 / 0.902 / 0.723) on the old inputs; new outputs state population 8,139.

#### T03 — Exclusion census, U.S. and international

- **What:** one table: site, buildings in, buildings left out, true reason, left-out floor area and its share.
- **Why:** both reviews name "we never hide what we cannot model" as a contribution; it needs one table (web §3 item 5).
- **How:** U.S. 21 from the reasons recorded with T01; EU from the deep census logic (F06), the 10-08 and EU22 result files (F08).
- **How to test:** U.S. in + out = 8,160; EU left-out counts equal the README table (Montréal 9, Yerevan 16, Cape Town 1, Helsinki 38, Vienna 19, Budapest 48; four-district total 232).

#### T04 — Input provenance breakdown

- **What:** share of inputs that are observed / fused / spatial / statistical default, per attribute and per city or district; one stacked-bar figure.
- **Why:** both reviews list it as a strength reviewers have not seen in the examples.
- **How:** parse the provenance tokens (F07) from the per-building enriched records of each site.
- **How to test:** shares sum to 100 % per attribute and site; every token parses with the F07 rules; unknown tokens counted, not dropped.

#### T05 — Climate normalisation of the ten districts

- **What:** heating degree days (base 18 °C) per district from its own weather file; heating EUI against degree days, one figure.
- **Why:** web review §3 item 6: raw heating numbers mix climate and building quality.
- **How:** read the `.epw` named in each district's weather folder (F09); one value per district; Cape Town internal only (hard rule 6).
- **How to test:** degree-day function checked on a synthetic constant-temperature year (exact answer known); 10 rows.

#### T06 — Compute benchmark

- **What:** CPU time per building, peak memory and wall-clock per resolution mode, from recorded cluster accounting.
- **Why:** web review §3 item 7: platform papers report cost.
- **How:** only from already saved records (harvest manifests, saved `sacct` outputs). If none exist for a mode, write "not recorded" for it. No new cluster queries.
- **How to test:** row counts equal the number of cases in each source file.

#### T07 — Spread of heating between flats of one building (international districts)

- **What:** per-flat heating per m² inside each divided building: spread (top-floor corner vs. middle flat), per district.
- **Why:** web review §3 item 4: proves why dwelling-level zoning matters.
- **How:** read zone-level heating from the simulated `.sql` files of the 10-08 and EU22 sets. First locate them; if they are not kept, STOP and report (no re-simulation in this plan).
- **Manager amendment 2026-10-21 (after the Speed check, job 1490540 COMPLETED 01:32:14):** the `.sql` files ARE kept on Speed: `/speed-scratch/o_iseri/fleets/EU22_<SITE>_win_2026-10-09|10/out/<stem>/eplusout.sql` (Yerevan 551, Montreal 710, Cape Town 525, Helsinki 580, Vienna 536, Budapest 805) and `/speed-scratch/o_iseri/fleets/EU11_<SITE>_win_2026-10-06/out/<stem>/eplusout.sql` (Madrid 1172, Lyon 522, London 1240, Bologna 1179). Probe output: scratchpad `probe/probe.txt`. Scope: these ten folders only, read-only; the fixed homes in the frozen `handover_4J_2026-10-06/` stay out. The executor (1) finds which zone heating variable and frequency the EU runs write (`openubem/idf/outputs.py`, EU / ideal-loads branch; cite file:line), (2) writes `scripts/paper/eu_flat_spread.py` (one `.sql` in → one row per zone: site, stem, zone, floor area m², heating kWh; plus a `--merge` mode that builds the per-building spread CSV), (3) writes `scripts/cluster/paper_eu_flat_extract.sbatch` (one array task per folder chunk, no `--time` inside, writes into `/speed-scratch/o_iseri/openubem/fleets/paper_eu_flat_2026-10-21/`) and the case list, (4) tests the script on one real `.sql` if any exists locally, else on a synthetic one, and STOPS. The manager submits. Spread = (max − min) flat heating per m² within a building, plus top-floor-corner vs middle where floor and position can be read from the zone name. Cape Town rows are internal only.
- **How to test:** sum of flats = building heating in F08 within 0.1 %.

**→ CP-1 after T07** (see §7).

### Part B — new features

#### T08 — Hourly and peak post-processor

- **What:** new module `openubem/results/hourly.py`: from a `.sql`, hourly heating, cooling and facility electricity and gas; per site, an average winter and summer day profile and the annual peak hour.
- **Why:** both reviews and both examples (CityEL Figs. 12, 14) show hourly profiles; we already write the data (F10).
- **How:** module + unit tests; then a case list of all `.sql` files and an array script for Speed (hard rule 4). Pilot one cell first.
- **How to test:** on one building, annual sum of hourly heating = the annual value in T01 within 0.1 %.

#### T09 — Retrofit check before any retrofit result is used

- **What:** for the setback measure, count buildings where it changed the setpoint schedule, and the mean change in heating hours; compare with lighting and airtightness.
- **Why:** setback saves only 0.03 % in the existing campaign (F12), which may mean it rarely applies; diagnose before reporting or re-running.
- **How:** read the scenario-campaign IDFs and the measure application records (F11); no simulation.
- **How to test:** counts per archetype add up to 8,129.

**→ CP-2 after T09.** Then the manager asks D-IMP-01.

#### T10 — Carbon by measure and grid region

- **What:** carbon saved per measure per city, using each city's grid factors, on the population chosen in D-IMP-01.
- **Why:** web review §3 item 8: grid carbon changes which measure matters most.
- **How:** from the scenario per-building outputs and the existing emission-factor tables used for the fleet carbon.
- **How to test:** baseline carbon equals the campaign's own baseline carbon for the same population.

#### T11 — Open-data release manifest

- **What:** a list of every file that could go into a public data release (per-building results, IDFs, provenance), with its licence and a yes/no.
- **Why:** AutoBEM releases its data; both reviews ask for it.
- **How:** licence from each site's evidence sidecars; Cape Town and Armenia census-derived files = no (F13). Build the list only; publish nothing.
- **How to test:** no Cape Town path marked yes; every row has a licence value.

#### T12 — Corrected envelope retrofit measure (only if D-IMP-02 = build)

Not to be started without the decision. Manager will add the task text after T09.

### Part C — hot water counted twice (D-IMP-04 = a). Run T13 next, before T08.

#### T13 — Remove the double-counted hot water from saved results, and fix the model builder

- **What:** (A) a corrected per-building table and fleet summary with the district hot-water part removed, and the city re-score on it; (B) the model builder builds hot water once.
- **Why:** F14; owner D-IMP-04 = (a), no new simulations.
- **How (A):** new script `scripts/paper/remove_dhw_double_count.py`. Rebuild the T01 population (same 8,139 rows, same overlays, reuse `build_adopted_fleet_table.py` functions) but keep `dhw_district_eui_kwh_m2` from the source files. Per building: subtract it from `dhw_eui_kwh_m2` and `total_eui_kwh_m2`, subtract `dhw_district × floor_area` from `total_kwh`, and recompute carbon with `openubem/results/carbon.py` on the corrected row (district hot water = 0), never by a hand formula. Write `openubem/outputs/comparisons/paper_adopted_fleet_dhw-fix_per_building_2026-10-21.csv` (T01 columns plus `dhw_district_removed_eui_kwh_m2`) and `paper_dhw-fix_summary_2026-10-21.json` (pooled EUI, carbon t, rows, pooled share removed per city, population, source vintage, and the note that the copy's room heat gains are still inside heating and cooling). Then run `scripts/validation/phaseE_rescore.py --input` on the new table → `paper_rescore_dhw-fix_2026-10-21.{csv,json,md}` and figure `openubem/outputs/paper_error_by_density_cell_dhw-fix.png`.
- **How (B):** in `openubem/idf/dhw.py` stop creating the `WaterUse:Equipment` and `WaterUse:Connections` objects (`:133-149`) and the two zone-gain schedules used only by them (`:102-108`); keep the water heater exactly as it is (`:111-131`). Leave `openubem/geometry/layout_assigner.py:777` as it is. Update the tests that pin the old objects to the new contract (one water heater, no water-use objects): `tests/test_dhw.py:203-204`, `tests/test_step3_orchestrator.py:404-419`, `:515`. Run no EnergyPlus simulation.
- **How to test:** (1) rows = 8,139, `osm_id` unique; (2) with the district part put back, pooled EUI = 171.383 ± 0.001 and carbon = 1,146,454.12 ± 1 t (F01); (3) every row's EUI drop equals its `dhw_district_removed_eui_kwh_m2` within 1e-9; (4) every unchanged carbon term matches T01 within 1e-6; (5) unit test on a 3-row synthetic table in `tests/paper/`; (6) `tests/test_dhw.py`, `tests/test_step3_orchestrator.py` and `tests/paper/` pass; paste counts; (7) the `[OPEN]` hot-water entry in `docs/docs_EXPLANATION/OpenUBEM_debug_References.md` is rewritten as fixed with both fixes and file:line.
- **Stop:** CP-1b. Do not edit README, the openings register, memory, boards or any other doc; the manager restates after the owner sees the numbers.

### Part D — adopt the corrected figure (D-IMP-05 = a). Run T14 next, before T08.

#### T14 — Restate the adopted U.S. fleet figure in every live reader

- **What:** every live document that states the adopted U.S. fleet figure or the city errors as current now states the T13 values; every dated history entry that states the old value as current carries a supersession marker. No number is computed in this task.
- **Why:** owner D-IMP-05 = (a); CLAUDE.md "A restated number invalidates everything downstream; repoint all readers in the same pass". This task overrides §2 rule 2 for the values below only.
- **New values (copy exactly, source `openubem/outputs/comparisons/paper_dhw-fix_summary_2026-10-21.json` and `paper_rescore_dhw-fix_2026-10-21.json`):** fleet 154.10 kWh/m² pooled over 8,139 buildings (154.0969); carbon 1,037,572 t CO₂e (1,037,571.75); city Overall error NYC −29.8 % (n 3,738), LA −3.2 % (n 2,309), Austin −29.4 % (n 1,442); archetype R² NYC 0.882 (n 3,260), LA 0.900 (n 553), Austin 0.715 (n 1,476). Vintage label: "adopted 2026-10-21 (2026-09-30 three-rulings set, hot water counted once, D-IMP-05)". Verify each value against the two JSON files before writing; any mismatch → STOP.
- **Old values to find:** `171.38`, `171.383`, `171.4 kWh`, `1,146,454`, `1146454`, and, in README only, the city errors `−31.3 / −3.6 / −30.5 %` and R² `0.877 / 0.902 / 0.723`.
- **Marker text (one per paragraph, table row or list item, never two):** `⚠ superseded 2026-10-21: restated at 154.10 kWh/m² / 1,037,572 t over 8,139 buildings (hot water counted once, D-IMP-05; see docs/docs_ACTIVE/IMP/PLAN_paper-improvement-implementation-2026-10-21.md T13).` Matches the existing marker style in `docs/PROJECT_CHECKLIST.md:87`.
- **How — files in scope and the rule for each:**
  1. `README.md` "Status & Validation" (`:787-814`): restate the fleet, carbon, city-error and R² rows to the new values with the new vintage label; add one row `2026-10-21 | 154.10 | 8,139 | hot water counted once (D-IMP-05) — adopted` to the history table after the `2026-09-30` row and drop "adopted" from the `2026-09-30` row; rewrite `:814` to say the city comparisons are now scored on the adopted figure. Any other current-tense README mention of the old values: restate.
  2. `docs/PROJECT_CHECKLIST.md`: every line that states 171.38 / 1,146,454 as the current or adopted figure gets the marker appended; text is not rewritten. Add one line at the top of the current-status area stating the new adopted figure with the vintage label.
  3. `docs/docs_EXPLANATION/Results/OpenUBEM_results_Resolution.md:327`, `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md:148`, `docs/docs_TODO/wider_validation_matrix.md:39`: current-tense statement → restate with the vintage label; dated history → marker.
  4. `docs/docs_EXPLANATION/OpenUBEM_debug_References.md` (`:80`, `:84`, `:1316`, `:1341`, `:1355`, `:1879`, `:2384`): existing entries are history → marker only. `:1318` (the hot-water entry T13 rewrote) → add one sentence that the corrected figure was adopted 2026-10-21 (D-IMP-05).
  5. `docs/docs_ACTIVE/europeanLocations/prompts/PROMPT_MANAGER_handoff_2026-09-09.md` (`:777`, `:873`, `:960`, `:1006`): marker only; it is the EU manager's file, so text is not rewritten.
  6. `docs/docs_DONE/openings/prompts/DIRECTOR_PROMPT_openings.md`: one marker line directly under the adoption statement at `:32`; nothing else in `docs/docs_DONE/` is edited.
  7. `docs/docs_DONE/openings/reporting/board_published-numbers.html`: add the 2026-10-21 figure as the current adopted value, the 2026-09-30 value shown as superseded; do not publish it (the manager publishes).
  8. HTML viewers and plan pages under `docs/docs_ACTIVE/europeanLocations/` and `openubem/outputs/`: for each file matching the old values, check whether the match is the fleet figure or an unrelated number (coordinates, sizes). Edit nothing; list each file with "fleet figure" or "unrelated" in the progress log.
  9. Out of scope, do not edit: everything else under `docs/docs_DONE/`, `docs/docs_ACTIVE/IMP/` (plan §1–§7, investigations, prompt), Bologna files, `openubem/outputs/comparisons/*` (dated outputs keep their vintage), memory, artifacts.
- **How to test:** (1) re-run the grep for the old values over the files of items 1–7; every remaining match is either inside a line carrying the marker, a dated history row, or the vintage label's "was" text; paste per-file counts (matches / marked). (2) README fleet, carbon, city and R² values equal the two JSON files (paste both side by side). (3) Board HTML shows 154.10 / 1,037,572 / 8,139. (4) `git status --short` lists only the files of items 1–7 plus this plan; paste it. (5) No marker appears twice in one paragraph (`grep -c "superseded 2026-10-21"` per file, paste counts).
- **Stop:** CP-1c.

### Part E — prepare the held runs (manager amendment 2026-10-21, §1). No simulation, no ssh, no Speed.

Common rules for T15 and T16: no EnergyPlus run of any kind, local or remote; no `ssh`, `scp`, `sbatch`; every Speed path written into a case list or sbatch comes from a dated plan or progress-log line, cited file:line in the progress log, and is marked "not checked on Speed" (the manager lists the folders at go time). If the source folder of a run cannot be found in any plan or log, STOP and quote what was searched. The sbatch files carry no `--time`, no `--array` and no throttle; the manager sets them on the CLI.

#### T15 — Prepare the hourly re-run of one neighbourhood per U.S. city (D-IMP-06)

- **What:** everything needed to re-run the adopted IDFs of three neighbourhoods (one per city) with hourly meters added, then check and plot them, except the run itself.
- **Why:** D-IMP-06 (a), held; U.S. runs keep heating, cooling and gas as yearly totals only (T08 progress log, conflict with F10).
- **How:**
  1. `openubem/idf/outputs.py`: add `HOURLY_METERS` = `Electricity:Facility`, `NaturalGas:Facility`, every name in `HVAC_METERS` (`:27-43`), and the district hot-water meter. The district meter name is the one the adopted runs bill the copy under (parser key `WaterSystems:DistrictHeating`, `openubem/results/parser.py:62`); confirm every name in `HOURLY_METERS` exists in the meter dictionary (`ReportMeterDataDictionary` or the `.mdd`/`.mtd`) of at least one local U.S. prototype-HVAC `.sql` (T08 found 14, e.g. `docs/docs_DONE/SETUP/layoutAssigner/debug/storey-Matching/results/b01b_diag_noshrink/eplusout.sql`) or a local EnergyPlus `.idd`/docs of the same version as the adopted runs; quote where each name was found. Any name not found → STOP. Add `hourly_meters: bool = False` to `write_outputs` (`:46`): when True, one `OUTPUT:METER` per name at `Hourly`, after the RunPeriod meters. With the default, the IDF text is byte-identical to today (test).
  2. `scripts/paper/add_hourly_meters.py`: stdlib only (it runs on Speed). `python add_hourly_meters.py <in.idf> <out.idf>` appends `Output:Meter,<name>,Hourly;` for every name not already present at Hourly; every original byte is kept (the input text is a prefix of the output). Its own name tuple must equal `outputs.HOURLY_METERS` (test).
  3. `openubem/results/hourly.py`: add series `district_hot_water_kwh` from the hourly district hot-water meter (source recorded in the sidecar, `absent` if missing). `heating_kwh`, `cooling_kwh`, `electricity_kwh`, `gas_kwh` keep their meaning; the adopted view (T13) is these four with the district series left out. Existing 10 tests still pass.
  4. `scripts/paper/hourly_pilot_cases.py` → `paper_hourly_pilot_case_list_2026-10-21.csv`. Read the pre-fix T01 table (`paper_adopted_fleet_per_building_2026-10-21.csv`; its runs are the ones being re-run). Per city, among cells with at least 50 buildings, pick the cell whose pooled EUI is closest to the city's pooled EUI; ties → fewer buildings. One row per building of the three cells: task (1…N), city, cell, osm_id, stem, source (base / open35 / open38), `idf_path` on Speed, `epw_name`, `floor_area_m2`, and the reference yearly kWh the T01 table gives for heating, cooling, electricity, gas and district hot water (EUI column × floor area; name the columns used). Row for each building = the same stem and source as `paper_hourly_case_list_2026-10-21.csv` (T08). The `idf_path` and weather of each source come from the plans that staged those runs (T08 log names them: `PLAN_accuracy-restatement-2026-09-09.md:917-919`, `PLAN_three-rulings-2026-09-30.md:321`, `:347`). Print per city: cell, buildings, pooled EUI vs city EUI.
  5. `scripts/cluster/paper_hourly_rerun.sbatch`: one array task = one case-list row: copy the IDF into `out/<stem>/`, run `add_hourly_meters.py`, run EnergyPlus with the same binary, weather and command as `scripts/cluster/submit_fleet06b.sbatch:42-72`, then `hourly.py` `extract` to `out/<stem>.csv.gz` + `.json`; keep `eplusout.sql`, `eplusout.err`. Root default `/speed-scratch/o_iseri/openubem/fleets/paper_hourly_rerun_2026-10-21`, staged files listed in the progress log.
  6. `scripts/paper/hourly_pilot_merge.py`: reads the `out/` folder and the case list; writes `paper_hourly_check_2026-10-21.csv` (one row per building: yearly hourly sum vs the same run's RunPeriod meter, and vs the T01 reference, for the five series; pass = both within 0.1 %), and, only if every building passes, `paper_hourly_profiles_2026-10-21.csv` (per city: winter and summer average day per hour, annual peak hour and value, for the four adopted-view series; columns `population`, `vintage`) and `openubem/outputs/paper_hourly_profiles.png`. Any failing building → no profiles, exit non-zero, list printed.
- **How to test:** unit tests in `tests/paper/` (one module per new script, plus `test_outputs_hourly_meters.py`): default `write_outputs` byte-identical; flag adds exactly `len(HOURLY_METERS)` hourly meters; prefix test of `add_hourly_meters.py` on a real local U.S. IDF if one exists (else on `tests/fixtures`), and run twice = no duplicates; case list on a synthetic table picks the right cell and tie; merge pass and fail on synthetic sidecars at the 0.1 % edge. `pytest tests/paper tests/test_dhw.py tests/test_step3_orchestrator.py` and any test module that imports `openubem.idf.outputs` pass; paste counts. Case list: rows = sum of the three cells' buildings in T01, `stem` unique, every reference value non-null.
- **Stop:** CP-5.

#### T16 — Prepare the scenario re-run on the adopted baseline (T10)

- **What:** everything needed to build and run the seven measure cells on the adopted 8,139 IDFs on Speed, and to turn the results into carbon saved per measure and city, except the run itself.
- **Why:** D-IMP-07 (a): no per-building scenario result survives (§1 D-IMP-01); the 40,746 old scenario IDFs are a pre-adoption vintage.
- **How:**
  1. `scripts/paper/scenario_build.py`: `python scenario_build.py <adopted.idf> <archetype> <cell> <out.idf> <status.csv>` applies the cell's measures with `openubem.scenarios.campaign.apply_cell` (`openubem/scenarios/campaign.py:64-70`) exactly as `scripts/analysis/fleet07_campaign_2026-09-26.py` did (cite its lines: IDD, archetype, save), writes the IDF and one status row (cell, stem, per measure: applied / unchanged / not in scope, and `changed` = output text differs from input).
  2. `scripts/paper/scenario_cases.py` → `paper_scenario_case_list_2026-10-21.csv`: 7 measure cells (`build_full_factorial_campaign` minus `baseline`) × the 8,139 buildings of T01 = 56,973 rows: task, cell, osm_id, stem, source, archetype, city, `idf_path` (same as T15 step 4 / T08), `epw_name`, wave (≤ 10,000 tasks per wave, `docs/docs_DONE/TechTransfer/implementation/PLAN_techtransfer-block7-fleet07-2026-09-26.md:39`), task index inside its wave.
  3. `scripts/cluster/paper_scenario_rerun.sbatch`: one task = one row of one wave: run `scenario_build.py`; if `changed` is false, write `out/<cell>/<stem>/UNCHANGED` and stop (no EnergyPlus); else run EnergyPlus as in T15 step 5, then parse the `.sql` with `openubem/results/parser.py` into one-row `out/<cell>/<stem>/row.csv` with the same columns the T01 sources carry (including `dhw_district_eui_kwh_m2`); delete `eplusout.sql` only after `row.csv` is written. Name what must be staged (the `openubem` package, interpreter `/speed-scratch/o_iseri/envs/openubem_eu22/bin/python` from `eu22_sidecar_array.sbatch`, IDD) and mark it "not checked on Speed".
  4. `scripts/paper/retrofit_carbon.py`: merge `row.csv` / `UNCHANGED` per cell; an unchanged building takes its T01 row; the baseline cell is the T01 table. Apply the T13 correction to every row by reusing `scripts/paper/remove_dhw_double_count.py` functions (no second formula), carbon by `openubem/results/carbon.py` `compute_gwp` with the state of each city (NY / CA / TX, as `remove_dhw_double_count.py:55`). Write `openubem/outputs/comparisons/paper_retrofit_carbon_2026-10-21.csv`: per city × cell (and fleet × cell): population, buildings changed, pooled EUI, carbon t, saving vs baseline in kWh/m², %, and t CO₂e; columns `population`, `vintage`. Missing case (neither `row.csv` nor `UNCHANGED`) → exit non-zero, list printed, nothing written.
- **How to test:** unit tests per new script on synthetic inputs (a 3-building, 2-cell set with one unchanged case; a missing case fails). Baseline rows of the output equal `paper_dhw-fix_summary_2026-10-21.json` (154.0969 kWh/m², 1,037,571.75 t, 8,139) within 1e-6 relative, computed now from the T01 table alone. `scenario_build.py` on a real local U.S. IDF if one exists (else a fixture): setback cell changes the thermostat schedule by the T09 amount (0.0556 K), baseline text untouched. Case list 56,973 rows, (cell, stem) unique, waves ≤ 10,000. `pytest tests/paper` passes; paste counts.
- **Stop:** CP-6.

### Part F — correct building files for the fast U.S. runs (manager, 2026-12-22). Run T19 before any Colab run.

**Finding (manager check, 2026-12-22, pilot CSV against `paper_adopted_fleet_dhw-fix_per_building_2026-10-21.csv`, 1,367 of 1,367 matched).** Lighting comes from schedules only, so it must equal the adopted EnergyPlus value. It does for 914 of 961 `base` buildings, 0 of 345 `open35` and 11 of 61 `open38`. Cause: `scripts/gpusim/us_gpusim_runner.py:188` always opens the old Step-3 archive and never reads the `source` / `idf_path` columns of `paper_scenario_case_list_2026-10-21.csv`. Fleet effect: 542 of 8,139 buildings, 18.4 % of floor area, 20.6 % of energy. `base` files differ too: equipment is off by more than 1 % on 297 of 961 (249 SmallOffice), pooled heating 0.864 and cooling 0.942 of adopted. **The Stage 1 pilot (T18) is therefore not usable as it stands.** The adopted 154.10 kWh/m2 is EnergyPlus and is not affected.

**What the fast runs can and cannot answer.** They model heating, cooling, lighting and equipment only. Fans, pumps, hot water, cooking and refrigeration are absent (52.1 of 158.2 kWh/m2 in the three pilot cells). They can give the *change* caused by a measure on the modelled uses. They cannot restate the fleet total, and no fast-run kWh replaces an EnergyPlus kWh (`CLAUDE.md`, hard rules).

#### T19 — Read the right file for every building, and refuse to run otherwise
- **What:** in `scripts/gpusim/us_gpusim_runner.py`, new required option `--idf-root <folder>` holding the three Speed folders `t07_resim_2026-09-09/idfs`, `open35_resim_2026-09-30_full/idfs`, `open38_fix_rerun_2026-09-30_full/idfs`. The file of each building is `idf_path` of the case list with the prefix `/speed-scratch/o_iseri/openubem/fleets/` replaced by `--idf-root`. `--idf-source legacy-archive` keeps the old behaviour for tests only and writes `idf_source=legacy-archive` in every output row.
- **Fail closed:** a missing file, a duplicate, or a building absent from the case list stops the run before any simulation and lists the ids.
- **Gate before simulation:** new sub-command `check-inputs`: for every building, yearly lighting and equipment from the compiled gains against the adopted table. Pass = within 1 % on both for at least 99 % of buildings, and every exception listed with its reason. `hourly-pilot` and `retrofit-scenarios` run the gate on their own selection first and stop when it fails (`--skip-input-gate` does not exist).
- **Outputs:** add columns `idf_source`, `idf_sha256`, `idf_file`.
- **Tests:** `tests/gpusim/test_us_idf_source.py`: right file per source; missing file stops; wrong file (one-fifth lighting) fails the gate; legacy flag labels rows. Existing `tests/gpusim/test_us_gpusim_adaptation.py` and `test_isolation.py` still pass.
- **Also:** register the error in `docs/docs_EXPLANATION/OpenUBEM_debug_References.md` in the house format.

#### T19b — Read the last 542 buildings, compare like with like, keep per-building results
- **Measured (manager, 2026-12-22, corrected Speed files in `~/Desktop/openubem_idfs`, all 8,139):** lighting equals the adopted value on every building that compiles. Gate 4,271 pass. Two causes only. (1) 542 do not compile: `GENERATOR:PVWATTS` in all 457 `open35` and 85 `open38`; the 85 also carry one `ZONELIST`, used in field 2 of `ELECTRICEQUIPMENT` / `GASEQUIPMENT` (end-use `Cooking`, method Watts/Area). (2) The other failures are lifts: the adopted `equipment_eui_kwh_m2` holds all electric equipment except lifts (`General`, electric `Cooking`, `Refrigeration`); `Elevators` is a separate end use (corrected 2026-12-22). 120 of 120 sampled failures have a lift, 0 of 120 passes do.
- **Do, `openubem/gpusim/us_adapter.py`:** add `GENERATOR:` and `ELECTRICLOADCENTER:` to `_STRIP_PREFIXES` (generation does not change a load). Expand every object that names a `ZONELIST` into one copy per zone with unique names and the same numbers (EnergyPlus rule: Watts/Area uses each zone's own area; EquipmentLevel applies to each zone), then drop the list. A list that names an unknown zone, or a `ZONELIST` used by a type that is not `LIGHTS`, `PEOPLE`, `ELECTRICEQUIPMENT`, `GASEQUIPMENT`, `ZONEINFILTRATION:DESIGNFLOWRATE` or `ZONEVENTILATION:DESIGNFLOWRATE`, raises.
- **Do, gate:** compare `equipment` as all electric equipment except lifts: `General`, electric `Cooking` and other electric plug loads such as `Refrigeration` (corrected 2026-12-22). Gas is not compared. Write lifts, electric cooking and other electric in their own columns as information. No tolerance change.
- **Do, `retrofit-scenarios`:** also write `us_gpusim_retrofit_buildings.csv`, one row per building and scenario (all energy columns, `changed` true/false, `idf_source`, `idf_file`, `idf_sha256`, `engine`, `vintage`), appended and flushed after each batch, with a `.partial` name until the run ends. `--resume` skips batches already complete in the partial file and refuses when the building list, scenarios or file hashes differ. `buildings_changed` in a city row counts that city only (today it repeats the fleet count).
- **Pass line:** `check-inputs` on all 8,139 with the real files: at least 99 % pass, every exception explained. Pooled summary recomputed from the per-building file equals `us_gpusim_retrofit_carbon.csv`.
- **Tests:** solar objects stripped with identical loads; zone list expanded (two zones, both methods); unknown zone raises; lift excluded from the gate; resume gives the same file as one uninterrupted run; city changed-count.

#### T20 — Bring the building files from Speed and pass the gate
- **What:** manager or owner copies the three folders (login node: `tar` and copy only). Then `check-inputs` on all 8,139, then the pilot cells again locally or on Colab, and compare heating and cooling with the adopted values per building type.

#### T21 — The Colab run
- **What:** repack the code, a timed sample first (200 buildings x 8 cells on a T4), then the full 8,139 x 8. Report the measured time, never a guess. Stop the runtime right after.

### Part G — all remaining runs on GPU + Rust (owner decision, 2026-12-24)

**Owner's decision (2026-12-24):** all simulations, U.S. and European, run on our own GPU + Rust engine (`openubem/gpusim`), developed on macOS and run on a Windows NVIDIA workstation. This replaces the Colab EnergyPlus route (T10) and lifts the ban on the fast U.S. run once CP-10 passes. It is an owner exception to the rule "every reported kWh comes from EnergyPlus meters": every table made this way must name the engine and carry its measured error against EnergyPlus. Fitted multipliers stay forbidden.

**Facts measured 2026-12-24 (manager):**
- European homes: subset check accepts 61 of 61 sampled bundle files (60 `S2b`, 1 `S3`). 24 homes (3 per city, files under 1.5 MB) through `run_general_host` against EnergyPlus: heating pooled -3.09 % (roofs without sun), -3.38 % (roofs with sun); median absolute error 2.7 %; worst -7.7 %. Weakest cities Budapest (-5.8 to -7.7 %) and Montréal (-4.4 to -5.7 %). Roof change: EnergyPlus -4.43 %, engine -4.72 %. The older M8 figure (-6.88 %) rebuilt geometry from layouts, did not read the IDF files, and is not comparable.
- U.S. systems, 8,811 files: Unitary 3,965; UnitaryHeatPump:AirToAir 3,702; PackagedVAV 647; VAV 383; FanCoil 67; WaterToAirHeatPump 32; PTAC 8; no template 7. The first four cover 98.7 %. 8,804 files ask for fresh air per person; 8,640 mention a dry-bulb economizer.
- The kernel already reads an hourly ventilation flow per zone (`zone_vent_flow_hr`, `general_common.h:350`, `:781`, `:1380`). It has no economizer.
- Answer key: `us_checkpoint_2026-12-24.tgz` holds 9,870 good EnergyPlus cases with roof sun (1,020 buildings with all 8 cells, 849 with some). The adopted table holds all 8,139 baselines without roof sun. European key: 160 homes in `tools/eus/res.csv`.
- Left to run: 55,236 of 65,112 U.S. cases (median 268 m2) and 5,887 European homes.

**Rules for Part G:** never mix engines inside one published table: the GPU run covers all 65,112 U.S. cases, and the EnergyPlus cases are used only to check it. Split the U.S. answer key once, by a hash of the building name, into a development half and a held-out half; tune and debug on the first only. New physics is off by default and must leave European results byte-identical. Copy no GPL code. Read EnergyPlus behaviour from its public documentation and source, and cite it. Cape Town and Bologna are excluded. Data bundles never enter git (public repo).

#### T22 — European runner that reads the packed files
- **What:** `scripts/gpusim/eu_gpusim_runner.py`, new. Reads the unpacked `eu_full` bundle (`cases.csv`, `idf/`, `schedules/`, `weather/`), exposes the roofs with the same rule as `eu_full_driver.py::expose_roofs` (lines 71-101), compiles, runs CUDA (`run_general_cuda`, `zone_parallel=True`) or `--device cpu` (`run_general_host`), and writes `res.csv` and `zones.csv` (heating kWh per zone).
- **How:** options `--bundle`, `--out`, `--device auto|cuda|cpu`, `--names`, `--limit`, `--workers`, `--resume`, `--roof-sun 1|0`. Batches grouped by floor size, sized from free GPU memory (a 4 GB card must work). A home that does not compile is written with its reason, never skipped silently. Flushed `completed/total (XX.X%)`, elapsed, ETA and `progress.json`. Schedule paths such as `../../schedules/<stem>/x.csv` must resolve, on Windows too (`openubem/gpusim/schedules.py:28-47` finds only the file name in the given folders today). No absolute path in the code.
- **Test:** `tests/gpusim/test_eu_gpusim_runner.py` on small synthetic input: resume gives the same file as an uninterrupted run; a failed home is listed; schedule lookup. Then `--device cpu` on the 160 answer-key homes, with and without roof sun, split into parts that run side by side (8 processor threads at most in total).

#### T23 — Find the European -3 % 
- **What:** on 6 homes (2 Budapest, 2 Montréal, 1 Madrid, 1 London) compare the heat flows of both tools one by one: fresh air and leakage, windows, walls, roof, ground, sun, inner gains, sky radiation, neighbour shade. Name the cause with numbers, then fix it in the physics. No correction factor.
- **Amended after the T22 audit (2026-12-24):** 160 homes give -3.96 % pooled with roof sun. The gap is not the same everywhere: London -0.6 %, Lyon -1.5 %, Vienna -1.9 %, Budapest -9.2 %, Montréal -4.9 %. Budapest's worst homes are blocks of 24 to 72 zones; Montréal's are small detached homes, so expect more than one cause. **Step A:** read the code and test the engine alone, then write the EnergyPlus diagnostic files and stop. **Step B:** the manager runs them on Speed as one array. **Step C:** name the causes and fix them, after T24b is merged (same kernel file).
- **Step A result (2026-12-24, engine only, not yet confirmed by EnergyPlus):** two causes. Rain is read but never used (`general_common.h:607-608`), and a building does not shade itself (`general_model.py:1310-1312`). With both, 160 homes go from -3.96 % to -0.87 % (Budapest -9.17 to -2.15, Montréal -4.92 to -1.46); homes within 2 % go from 61 to 137. Windows in rain are uncertain. Left over: Yerevan worst home -5.2 %, no cause yet. **Step B change:** Speed was unreachable (university VPN off), so the 32 deciding runs (8 homes: base, no rain, no exterior shadows, both) run on the Mac, 6 at a time; the other 48 cases of the 80 stay ready in case these do not settle it.

#### T24 — Fresh air and economizer for the U.S. files
- **What:** read the outdoor-air method and rates of every `HVACTemplate:Zone:*`, and the economizer and availability of its system, in `us_adapter.py` (lines 128-228 drop them today). Pass them to the engine; add the dry-bulb economizer to `general_common.h` so GPU and processor share one code path. Latent load of outdoor air included in cooling.
- **Test:** one-zone hand calculation; no-fresh-air input byte-identical to today; European golden results unchanged.

#### T24b — Keep zones in step on the graphics card (manager audit of T24, 2026-12-24). Blocks CP-9.
- **Why:** `gen_run_zone_chunk_kernel` and `gen_warmup_zone_day_kernel` (`general_cuda.py`) let every zone run a full day (288 steps) alone, while `gen_step_zone` (`general_common.h`, `t_surf_out[s] = t_surf_in_prev[p]`) reads the neighbour zone's last inside temperature, which that zone overwrites at the end of each of its own steps. The result depends on which zone runs first. Older than T24. Used by the European and the U.S. runner (`zone_parallel=True`). The processor path is not affected, so all accuracy figures measured on the Mac stand; earlier card runs (M8, T20, T21) may carry it.
- **What:** every zone reads its neighbours' values of the previous solver round, the same rule as the processor path, whatever the order (*corrected by the manager 2026-12-24; the first wording said "previous step", which differs from the processor path by up to 0.33 % a year*). Warm-up must also match the processor path for buildings with several zones. No change to the processor path or to results of single-zone buildings.
- **Test (no card needed):** emulated kernels with zones run forward, backward and shuffled give the same result, equal to `run_general_host` within single-precision rounding, on multi-zone European and U.S. buildings. The same test fails on the code before the fix. Repeat on the real card in T28.

#### T25 to T27 — U.S. heating and cooling systems: detailed plan (manager, 2026-12-24)

This block replaces the short T25, T26 and T27 texts of the same day. Workers follow it exactly and stop on anything it leaves open.

**Facts, measured 2026-12-24**
- The files are almost uniform. Profile of 900 of 8,811 files: inside one system type every setting has one value, except cooling COP, heating efficiency, boiler type and reheat type. Capacities and flows are all `autosize`. Heat recovery, humidity control, return fans and baseboards are never used. Night cycle is always `StayOff`.
- Development half, baseline, share of floor area: VAV 58 % (146 buildings), PackagedVAV 26 % (165), Unitary 7 % (290), WaterToAirHeatPump 6 % (17), UnitaryHeatPump 2 % (301), FanCoil 0.6 % (8), no template 0.04 % (1). **By energy the two VAV types decide the pooled result; by building count the two single-zone types do. Both must pass.**
- EnergyPlus end uses, kWh/m² (heating / cooling / fans / pumps): VAV 13.5 / 20.0 / 27.2 / 7.4; PackagedVAV 16.7 / 16.9 / 26.4 / 0.3; Unitary 9.7 / 14.7 / 9.7 / 0; heat pump 25.0 / 19.7 / 11.5 / 0; water heat pump 0.3 / 20.3 / 4.3 / 4.1; fan coil 27.5 / 47.9 / 16.9 / 9.3. Hot water, lifts, cooking and refrigeration are further parts of the total (about 23 kWh/m² over the adopted fleet).
- Expanded example per type (output of `ExpandObjects`, all curves and default values): scratch `t25plan/<hp|unitary|pvav|vav|fcu|wshp>/expanded.idf`; `t25plan/show.py <dir> <regex>` prints objects on one line.
- **Reference runs:** scratch `usdiag/` holds 17 detailed EnergyPlus runs of development buildings (3 heat pump, 4 unitary of which 1 without cooling coil, 4 PackagedVAV, 3 VAV, 1 fan coil, 1 water heat pump, 1 without template), roofs exposed as in the key, hourly values of loads, nodes, fans, coils, boiler, chiller, tower, pumps and hot water in `out/<stem>/eplusout.sql`, autosized values in `eplusout.eio` (`Component Sizing Information`). Small buildings take about 6 s, so a worker may add up to 10 more development runs of buildings below 10 zones (`usdiag/one.sh`, 4 at a time). Never held-out buildings.
- Worked example, `way_1005410330` (heat pump, Austin): fan 1.01857 m³/s x 622.5 Pa / 0.55575 = 1,141 W, runtime 0.2323, 2,321 kWh. Cooling coil 24,082 kWh of which 20,352 sensible, 5,243 kWh bought. Heating coil 5,176 kWh for 2,543 kWh plus 246 kWh defrost. Gas backup 301 kWh of heat. Cooling capacity 19,584 W, sensible ratio 0.7925, backup 14,666 W. A model that cannot reproduce these numbers is wrong.

**Design decisions (final; do not reopen)**
1. **Two stages.** First an *open-loop* Python model per system type: input is EnergyPlus's own hourly zone load, zone temperature and humidity, and weather; output is energy per end use. That tests the system alone, without errors from the rooms. Only a model that passes goes into the engine.
2. **Then one shared C++ source** for card and processor: new headers `openubem/gpusim/backends/kernel/us_single_zone.h` and `us_vav.h`, called from `gen_step_building` and from the zone step of T24b. All energy is computed per time step in the kernel, not from hourly means afterwards. Python (`openubem/gpusim/us_systems.py`, `us_vav.py`) reads the files, holds curves, sizes the equipment.
3. **Single-zone systems** (unitary, heat pump): solved inside the zone's own step. The fan cycles with the load (fan mode schedule is constant 0), fresh air enters only while it runs.
4. **VAV systems:** a zone's step uses the building's supply temperature and humidity of the previous step (10 minutes before). The minimum flow (30 % of the zone design flow, always on) enters the zone air balance at that supply temperature, so a zone without load drifts down to its heating setpoint and then needs reheat. After the zones' end phase and its barrier, the block leader (host: the building loop) sums flows, sets the new supply temperature (`Warmest`, 12.8 to 18 °C, maximum temperature), and solves mixed air, economizer, coil, fan and plant.
5. **Sizing** follows the EnergyPlus method: `SizingPeriod:WeatherFileDays` 1 January to 31 December, start day Monday, **no daylight saving and no rain from the weather file**, zone supply 12.8 and 50 °C, sizing factors of the file or the EnergyPlus default, non-coincident sum of zones for systems. Each measure cell is sized again, as EnergyPlus does.
6. No fitted number anywhere. Every constant is read from the file or the expanded example, or cites the Engineering Reference (scratch `t23/doc/`). No GPL code.
7. With no system objects the engine stays byte-identical (Europe).

**T25a — room loads** (merged 2026-12-24, see §8).
- **Split (2026-12-24):** *T25a* = room-load check first: explain the small-office cooling gap, treat a None cooling coil as no cooling, and stop with a clear error when weather and building use different steps per hour (a mismatch reads past the weather arrays and gave 0 to 2,438 kWh on one input). The systems follow in T25b to T26d below; T25b, T26a and T26b need not wait for T25a.
- **From the T24 audit:** a system with `Cooling Coil Type` None gives no cooling (warehouses: EnergyPlus 0, engine 37 kWh/m2 today). One small office showed room cooling 115 against 97 kWh/m2 in EnergyPlus, with or without fresh air: find the cause on development buildings before fitting systems on top; no correction factor.

**T25b — single-zone systems, open loop** (worker A)
- *What:* `us_systems.py`: file reader, curves, sizing and an hourly/time-step model for `HVACTemplate:System:Unitary` and `UnitaryHeatPump:AirToAir`.
- *How:* mixed air from fresh-air flow at the on-cycle flow; blow-through fan heat before the coil (motor fully in the air stream). Cooling: capacity and power curves at entering wet bulb and outdoor temperature, flow curves, sensible ratio by the apparatus-dew-point and bypass-factor method, part-load fraction curve 0.85 + 0.15 PLR, runtime = PLR / PLF; the coil goes dry when the inlet is dry. Heating with gas: efficiency and part-load curve 0.8 + 0.2 PLR. Heat pump: capacity and power curves, timed reverse-cycle defrost (fraction 0.058333, below 5 °C, frost adjustment of capacity and power), off below -8 °C, gas backup to 50 °C supply and only below 21 °C outdoors. Economizer differential dry bulb, supply target from the zone load. `Cooling Coil Type` None: no cooling, no economizer. Load above capacity stays unmet.
- *Test:* on the 7 single-zone reference runs. **Pass:** sizes (flow, capacity, sensible ratio, backup) within 1 % when fed EnergyPlus's design loads; each end use within 2 % a year per building (or 0.3 kWh/m²), hourly correlation above 0.99; the worked example within 1 %. New `tests/gpusim/test_us_systems.py`, under 1 minute.

**T26a — VAV and PackagedVAV with plant, open loop** (worker B, at the same time)
- *What:* `us_vav.py`: air side and plant.
- *How, air side:* zone flow between 30 % and design flow; damper action `Reverse` when heating; reheat to 50 °C at most, electric or hot water; supply temperature `Warmest`; fan draw-through, power from the inlet-vane curve 0.35071223 / 0.30850535 / -0.54137364 / 0.87198823 with minimum fraction 0.25, fan heat into the supply; outdoor air proportional minimum, differential dry-bulb economizer to the mixed-air setpoint; central heating coil holding 10 °C.
- *How, cooling:* PackagedVAV two-speed DX with its high- and low-speed curves and autosized low-speed flow and power; VAV chilled water coil (coil size from the EnergyPlus method; if the full wet-coil model costs too much, an effectiveness model is allowed only when it meets the pass line).
- *How, plant:* chiller EIR curves with part-load curve and unloading limit 0.25, condenser inlet from the two-speed tower; constant-flow chilled and hot water pumps, intermittent (off when there is no load), head 179,352 Pa, motor 0.9; condenser pump variable; boiler with its own efficiency curve, plain (0.8, 0.8505) or condensing (0.945, uses the entering water temperature); pump heat into the loop.
- *Test:* on the 7 VAV reference runs. **Pass:** zone flows, supply temperature (mean error below 0.3 K) and sizes within 2 %; each end use within 3 % a year per building (or 0.5 kWh/m²). New `tests/gpusim/test_us_vav.py`, under 1 minute.

**T26b — remaining energy and the scoring tool** (worker C, at the same time)
- *What:* (1) hot water from `WaterHeater:Mixed` (draw schedule, setpoint, mains temperature, efficiency or COP, losses), lifts, cooking, refrigeration, exterior lights and any other end use the adopted parser counts (`openubem/results/parser.py`), split by fuel. (2) `check-physics` command in `us_gpusim_runner.py`: runs a list of buildings and cells, writes one row per case with the same end-use names as the key, prints the T27 table; `--half dev` default, `--half heldout` only with `--final`.
- *Decide by evidence:* which end uses are inside the key's total. The key shows heat rejection 0.0 for every VAV building; check the tower fan meter in the reference runs. If EnergyPlus reports tower energy that the total leaves out, keep the engine's total equal to the key's definition, write the tower energy in its own column, and report it to the manager.
- *Test:* each item within 1 % on the 17 reference runs; lighting and equipment gate unchanged.

**T25c — single-zone systems in the engine** (after T25a, T25b and T23 are merged)
- *What:* `us_single_zone.h`, hooks in both step functions, hourly output per building for fans, cooling electricity, heating electricity, heating gas; `us_gpusim_runner.py:835-856` (fixed table) replaced. The coil's own latent removal replaces the saturation rule of T24 in the zone moisture balance.
- *Pass:* kernel and Python model agree within 0.1 % on the same input; card path equals processor path (`test_zone_parallel_order.py` extended with a system case); 160 European homes byte-identical; 7 reference runs closed loop within 5 % per end use or 1 kWh/m²; then 200 development buildings scored with `check-physics`.

**T26c — VAV in the engine** (after T26a and T25c)
- *What and pass:* as T25c for `us_vav.h`: leader step after the end phase, supply state carried to the next step; 7 VAV reference runs closed loop within 5 % per end use or 1 kWh/m²; result independent of zone order and of block packing; buildings above 256 zones included.

**T26d — small remainder** (after T26a, at the same time as T25c)
- *What:* fan coil (constant fan, variable water, always on), water heat pump (equation-fit curves, loop held between 20 and 33 °C by boiler and tower, electric backup), PTAC, and the 7 files without template. Open loop first, then engine after T26c. Water heat pumps matter most (6 % of area).
- *If a type does not pass:* it is listed as not covered with its count and floor area, and never estimated silently.

**T27 — accuracy gate**
- *Order:* development half first, as often as needed, baseline then the 7 measure cells on 200 buildings drawn by system type and city. The held-out half once, after the manager freezes the code (hash written here). A held-out failure means: find the cause on development buildings, fix it, and report both held-out scores.
- *Pass:* heating, cooling, fans, pumps and total each within 5 % pooled; within 10 % for every building type and every system type with 30 or more buildings; median building error of the total within 5 %; saving of each of the 7 measure cells within 1 percentage point pooled, right sign for every type. An end use below 1 kWh/m² is judged in kWh/m² (within 0.5), not in percent.

**T28, U.S. part** (after T26c)
- *What:* `us_gpusim_runner.py` gets the same resume, memory-based batches, heartbeat and start command as the European runner; two passes (sizing, run) counted in the batch size; all 65,112 cases on one engine; memory per zone measured.

**Order and workers (at most 3 live, owner 2026-12-24)**
1. Merged: T25a. Now running (2026-12-24, 17:00 UTC): T23 step C, T28 European part, T25b.
2. As each ends: T26a, then T26b start (separate new files, no conflict). New workers are Sonnet at low effort (owner 2026-12-24).
3. T25c, with T26d open loop beside it.
4. T26c, then T26d into the engine.
5. T27 development rounds, freeze, held-out once. T28 U.S. part beside it.

**Manager checklist for every delivery (do not skip a line)**
1. `git apply --stat` shows only planned files; `git apply --check` is clean on the repo.
2. The pass line of the task is recomputed by the manager from the raw output files, not copied from the report.
3. New tests pass in the repo; for a fault fix, the new test fails on the old code.
4. All `tests/gpusim` files run, in parts side by side. Known failures without a card: `test_m6_solar_s1` (2), `test_stage_c_cuda` (2), `test_m8…zone_parallel_cuda…` (1), `test_m5_router_integration` (2, Windows path), `test_windows_setup` (not collected); `test_stage_b_cpu_float64_equals_stage_a` fails at 2.9e-05, older than Part G. Anything else is new and blocks the merge.
5. `test_zone_parallel_order.py` passes (card path equals processor path).
6. 40 European homes rerun: identical, unless the task is meant to change them.
7. No correction factor: search the patch for new numeric constants and check each source.
8. Log entry appended here with the manager's own numbers; faults registered in the debug references; working copies synced.

**Decision rules**
- Pass line missed by a small amount: no tuning. The worker names the largest remaining term with numbers and fixes its physics; after two rounds without progress the manager stops the task and reports to the owner.
- Two patches touch the same lines: merge the one that is audited first; the other worker rebases and reruns its tests.
- Any result that would change an already published number: stop and report before merging.
- European part ready = T23 step C and T28 European part both audited, 160 homes scored (CP-9). Then commit and push only the Part G files by explicit path (`openubem/gpusim`, `scripts/gpusim`, `tests/gpusim`, this plan, the manager prompt, the debug references). Never the European mesh folder, the mail PDF in `docs/examples/`, the `s3_campaign` outputs or the older changed CSV files. Then give the owner the copy list with sizes.

#### T28 — Windows package and speed
- **Owner, 2026-12-24:** the Speed cluster is not used for Part G. The owner moves the files to the workstation; the manager makes sure the implementation is right. EnergyPlus check runs stay small and run on the Mac, 6 at a time.
- **Card unknown (owner, 2026-12-24: "most probably nvidia"):** nothing may depend on a card model. The check command detects the card, its memory and driver, sets the batch size from free memory (4 GB must work), and stops with a plain message when there is no NVIDIA card or the driver is too old for the pinned CuPy/CUDA 12 package. It must not fall back to the processor silently.
- **What:** a check command that prints graphics card, memory, Rust and CUDA state and runs one small case; one start command per run; batches grouped by building size, very large buildings in their own batches (T21 showed the largest one holds up the rest). Measure the run time on the real workstation with a sample before giving any ETA. Compare GPU and processor results on 200 buildings and explain any difference above 1 % (T21: 10 of 200).
- **Windows scope (owner, 2026-12-24):** only the NVIDIA workstation must run the engine. The laptop (Intel graphics) only carries the files; no Windows processor path is built (`openubem/gpusim/backends/general_host.py:529-568` stays Mac/Linux). On the workstation run the card-only tests, T24b's order test and the small European sample; the 200-building comparison above uses card results from the workstation against processor results from the Mac.

#### T28e — Windows start scripts for the owner's flow (owner request 2026-12-25)
**Flow.** The owner downloads the small branch `gpu-runs` on the Windows laptop, adds the transfer folder (repaired U.S. files, European homes, Rust wheel), then moves both to the University of Bath workstation, which has the NVIDIA card.

**What.**
1. `run_us_windows.ps1` and `run_eu_windows.ps1`: `uv sync` removes packages that are not in the lock file, so after it install the wheel `wheels\openubem_rust-*.whl` with `uv pip install --no-deps` into the same environment, then test `import _openubem_rust`. Wheel present but install or import fails: stop with a plain message. Wheel absent: plain warning that shading will be much slower, continue.
2. `run_us_windows.ps1`: default case list is `us_idfs\cases.csv` when it exists, else the present default. Weather is found under `us_idfs` without an option.
3. `run_us_windows.ps1`: after the 40-building sample, compare its `results.csv` with `us_idfs\sample40_reference.csv` (processor results from the Mac) when the file exists: per building and case, total within 1 %; print the worst case and a warning in plain words like the European script. A small compare command in `check_windows.py`, tested in Python.

**How to test.** Tests in `tests/gpusim/test_windows_package.py` and `test_windows_setup.py` extended for each point; European compare unchanged; a sample run on the Mac (processor) compared with itself passes and with one changed row fails.

#### T26h — Cold from refrigerated cases reaches the room (owner decision 2026-12-25)

**What.** The engine computes the electricity of refrigerated cases after the run, from the room temperatures (`openubem/gpusim/us_other_energy.py`, `_compute_refrigeration_rack_kwh`), but the cases never cool or dry the room. Add the sensible and latent case credits to the room heat and moisture balance, at every time step, as EnergyPlus 23.1 `RefrigeratedCase.cc` does.

**Why.** `way_381805540` (the only development supermarket): heating 24.04 against 51.22, cooling 72.20 against 63.99, fans 20.06 against 18.17, total 392.49 against 397.42 kWh/m2. The likely cause is not proven: prove it first.

**How.**
1. Diagnosis before code: one hourly EnergyPlus run of this building on the Mac, with the case credit outputs. Compare the yearly credit with the heating and cooling gap. If it does not explain most of the gap, stop and report.
2. Credits follow the current room temperature and humidity, the case schedules, the credit fraction schedule, the return air fraction, and the defrost rules of the source. Every formula cites its place in the source. No fitted number.
3. Follow the source on whether case credits enter the sizing runs.
4. The electricity of the cases must use the same room state and stay within 0.5 % of its present error or better.
5. Processor and graphics-card code get the same change (one shared kernel). The card code cannot be tested here: say so.
6. A building without refrigerated cases must give byte-identical results. This is the condition that keeps the held-out check (CP-10) valid for those buildings.

**How to test.** Unit tests of the credits against hand-computed values and against the hourly EnergyPlus outputs; `way_381805540` in all 8 cells: heating, cooling, fans within 10 %, total within 5 %, savings within 1 point; `dev200` and `large60` byte-identical apart from this building; 20 European homes of `eu160` byte-identical; new tests fail on the old code.

#### T28d — Join tiny triangular rooms (owner decision 2026-12-25)

**What.** New option `--join-tiny-rooms` (default off) in `scripts/gpusim/repair_us_idfs.py`. Every zone whose floor is a triangle (after dropping points on a straight line) with floor area under 2.0 m2 is joined to the zone on the same storey with which it shares the longest wall.

**Why.** `WAY/472961090_F1_PERIM5` (0.84 m2) crashes EnergyPlus. 15 of 928 development buildings have such a room.

**How.** Work on the text of the file, after the inside walls are joined and before walls are turned.
1. Longest shared wall = longest horizontal length among the tiny zone's walls with boundary condition `Surface`. No such wall: leave the zone, write a warning, never guess.
2. Delete every wall pair between the two zones, with any window on it. Give all other surfaces of the tiny zone to the neighbour; keep their names, so pairs with other zones and storeys stay valid.
3. Delete the tiny zone, its people, lights, equipment, infiltration, thermostat and HVAC objects. Loads given per floor area or per outside area then follow the larger zone. A load given as an absolute value must be added to the neighbour's; if this cannot be done exactly (other method, other schedule, other density), report it, do not guess.
4. A system that serves only the tiny zone is deleted. If it serves other zones too and the tiny zone is its control zone, the neighbour becomes the control zone. No object may still name the deleted zone. Zone multipliers must be equal, otherwise leave and warn.
5. Two tiny rooms side by side: join the smallest first, then look again.
6. New summary columns: rooms joined, area joined, rooms left. Option off: output byte-identical to today.

**How to test.**
- Per file, before and after: total floor area, volume, outside wall area, roof area and window area on outside walls equal within 1e-6 relative; total people, lighting and equipment equal; no name of a deleted zone left; every `Surface` pair points both ways.
- Unit tests for: one tiny room, room on several storeys, two tiny rooms side by side, no shared wall, shared system, absolute load, option off.
- All 928 development files: only the files with such a room change (expected 15); the others byte-identical with the option on and off.
- The 15 files with the option off and on: engine run on both; EnergyPlus run on both by the manager on Speed. Pass: the EnergyPlus runs with the option on finish with no fatal error; engine total within 5 % of EnergyPlus per building; before/after change reported per building.

## 7. Stop-and-report points

- **CP-1 (after T07):** report the re-scored city errors and R² (T02) next to the old ones, the exclusion totals, and whether flat-level `.sql` files exist. The manager also explains the LA hot-water jump found in T02 (median 33.6 → 65.8 kWh/m² for LA apartments, LA error −3.6 % → +23.8 %) before any LA number is shown as final. *Explained by the manager 2026-10-21:* the older run predates the district-heating fix (`docs/docs_DONE/openings/extra/FIX_open-61_district-heating.md:6-27`), which added the district hot water that used to be dropped; apartment hot water roughly doubles in all three cities (LA 33.6 → 65.8, NYC 43.2 → 80.5, Austin 31.4 → 61.4 kWh/m², medians), not only in LA. *Amended 2026-10-21 after a read-only check:* the district part is a second copy of the same hot-water draw (`openubem/idf/dhw.py:116-149`), so it is likely a double count in every building; without it the adopted pooled figure would be about 154.1 instead of 171.38 kWh/m². Logged `[OPEN]` in `docs/docs_EXPLANATION/OpenUBEM_debug_References.md`; owner ruling needed before any U.S. number is restated. Manager decides what, if anything, is restated. No doc is edited before this.
- **CP-1b (after T13):** report the corrected fleet figure, carbon, city errors and R² next to the adopted ones. The owner sees them before any doc restates the 171.38 figure; then the manager sweeps every reader in one pass.
- **CP-1c (after T14):** report the per-file sweep counts, the README-vs-JSON check and the viewer list. The manager audits, publishes the board, updates memory, then dispatches T08.
- **CP-2 (after T09):** report how often each retrofit measure really applied. Manager asks D-IMP-01.
- **CP-3 (after the T08 pilot):** report the pilot cell's profiles and the check against T01; manager submits the full array on Speed.
- **CP-4 (after T11):** all tests, all artifacts, manager audit.
- **CP-5 (after T15):** report the three chosen cells (buildings, EUI vs city), the meter names and where each was confirmed, test counts, staged-file list. Manager audits, then dispatches T16.
- **CP-6 (after T16):** report case-list size per wave, the baseline check against the JSON, test counts. Manager audits. Both runs then wait for the owner's go; at go the manager lists the Speed source folders first.
- **CP-7** (Part F, after T19): tests and a small real sample, before T20. **CP-8** (after T20): the gate result on 8,139 and the pilot comparison, before any Colab spend.
- **CP-9** (after T22, again after T23): 160 European homes against EnergyPlus, per city, and the roof change. Then the European run may start on Windows. **CP-10** (after T27): the held-out gate table. No full U.S. run before it passes.

## 8. Progress log

<!-- executor appends here: #### TXX — <title> — completed YYYY-MM-DD, then Artifacts / Deviations / Test status / Notes -->

#### T01 — Build the adopted per-building fleet table — completed 2026-10-21

- **Artifacts:** `scripts/paper/build_adopted_fleet_table.py`; `openubem/outputs/comparisons/paper_adopted_fleet_per_building_2026-10-21.csv` (8,139 rows, one per building; columns: cell, city, osm_id, archetype_id, parse_status, floor_area_m2, total_kwh, total_eui_kwh_m2, gwp_total_kgco2, nine end-use EUIs, data_quality_flag, source); `tests/paper/test_build_adopted_fleet_table.py` (3 tests).
- **Base path (quoted):** `PLAN_three-rulings-2026-09-30.md:81` (decision D4, the adopted run, Speed job 1315099, 8,139 buildings) names `openubem/outputs/comparisons/open65_reparse_fleet_eui_2026-09-29.csv`; the plan cites `:322` and `:343-348` for the overlays: `open35_resim_fleet_eui_2026-09-30.csv` (rows `role == target` and `parse_status == success`, 488) and `open38_fix_rerun_2026-09-30.csv` (rows `parse_status == success`, `terminal == completed`, `group` contains `cooking`, `mode == auto`, 85). Overlay rule copied from `scripts/analysis/open38_fix_rerun_2026-09-30.py:372-384` (the code that produced the adopted figure).
- **Deviations:** none. The `source` column counts: base 7,597, open35 457, open38 85 (31 of the 488 open35 rows are replaced again by the cooking overlay, so they carry `open38`).
- **Test status:** PASS rows 8,139, `osm_id` unique. PASS pooled EUI 171.383 (reference 171.383, `pooled_eui_c2`). PASS carbon 1,146,454.12 t (reference 1,146,454.12, `carbon_t_c2`). PASS unit test on a 3-row synthetic overlay: 3 of 3.
- **Notes:** population is the adopted 8,139; source vintage is the three-rulings adoption of 2026-09-30.

#### T02 — Re-score the city and archetype comparisons on the adopted figure — completed 2026-10-21

- **Artifacts:** `scripts/validation/phaseE_rescore.py` changed (new `--input` accepting a per-cell directory or one per-building CSV, `--out-dir`, `--report`; new `load_input`, `density_errors`, `density_table`, `fig_error_by_density`, `run_paper`; import of `_load_pba_map`; all defaults unchanged); `openubem/outputs/comparisons/paper_rescore_adopted_2026-10-21.{csv,json,md}`; `openubem/outputs/paper_error_by_density_cell.png`; `tests/paper/test_phaseE_rescore.py` (6 tests).
- **New values, population 8,139 (T01 table), city Overall excludes OpenUBEMUnknown:** city Overall error NYC -28.6 % (n 3,738), LA +23.8 % (n 2,309), Austin -28.3 % (n 1,442); archetype R2 NYC 0.8741, LA 0.9016, Austin 0.7021. Density-cell medians and quartiles are in the JSON.
- **Deviations:** (1) The plan says default arguments reproduce -31.3 / -3.6 / -30.5 % and R2 0.877 / 0.902 / 0.723. The script default input (`docs/docs_VALIDATION/validations/overAll/results/phaseE`, 2026-06-27 vintage) gives -31.9 / -6.2 / -30.7 % and R2 0.888 / 0.920 / 0.720 (the "was" values of `PLAN_elevator_loads_implementation.md:255`). The quoted values come from the elevator re-run `.../results/phaseE_elevrb`, which the new `--input <dir>` reads: -31.3 / -3.6 / -30.5 % and R2 0.8765 / 0.9018 / 0.7229. Default constants were not changed. (2) "Error per density cell" has no measured per-cell anchor, so it is the per-building deviation of simulated EUI from the CBECS 2018 weighted mean of its type in the city's census region (same reference and exclusions as the archetype R2); stated in the md and JSON; figure draws no outliers. (3) With a CSV input the script writes only the paper files; it does not write the three `phaseE_*.png` figures or the old report.
- **Test status:** PASS reproduction on `phaseE_elevrb` (both CLI run to scratchpad and unit test). PASS default-input run writes nothing under the repo (outputs sent to scratchpad). PASS md/json state population 8,139 of 8,139. PASS figure exists. `tests/paper`: 9 passed (3 + 6).
- **Notes:** LA moved from about -3.6 % to +23.8 %: for LA apartments the median domestic-hot-water EUI is 65.8 kWh/m2 on the adopted table against 33.6 on `phaseE_elevrb`, while heating, equipment and lighting are unchanged; NYC and Austin buildings moved about +2 % each. The cause of the hot-water change is not investigated here.

#### T03 — Exclusion census, U.S. and international — completed 2026-10-21

- **Artifacts:** `scripts/paper/exclusion_census.py`; `openubem/outputs/comparisons/paper_exclusion_census_2026-10-21.csv` (44 rows: per site one `site_total` row plus one row per reason; columns include buildings in, in result, left out, reason, left-out floor area, share of site floor area, estimated-area count, source, vintage); `tests/paper/test_exclusion_census.py` (4 tests).
- **Measured, population stated per row:** U.S. 8,160 in = 8,139 + 21 left out (1.683 % of floor area). Four districts (2026-10-08) in / result / left out: Madrid 1,172 / 1,119 / 48; Lyon 522 / 501 / 21; London 1,240 / 1,215 / 25; Bologna 1,179 / 1,035 / 138 (total 232; 11 correctly divided homes have no run, 5 Madrid and 6 Bologna). Other six: Montreal 710 / 701 / 9; Yerevan 551 / 535 / 16; Cape Town 525 / 524 / 1; Helsinki 580 / 542 / 38; Vienna 536 / 517 / 19; Budapest 805 / 757 / 48. Left-out floor-area share: Madrid 7.96 %, Lyon 9.64 %, London 29.12 %, Bologna 41.76 %, Montreal 10.12 %, Yerevan 8.21 %, Cape Town 1.33 %, Helsinki 9.61 %, Vienna 17.33 %, Budapest 14.01 %.
- **Sources:** U.S. universe `open61_census_fleet.csv` (8,160) minus the T01 table; reasons from `open66_zoneless_diagnosis_2026-09-29.csv` (8 zone-less), `open38_diagnosis_2026-09-30.csv` auto mode (4 sizing divergence, 1 non-convex shading, 2 hot core zone with huge gas load, 1 out-of-memory) and `open61_census_fleet.csv` (4 zone-count mismatch, 1 not simulated upstream). Four districts: `rulebook_2026-09-30/partner_fixed_homes_2026-10-08/exclude_all_232.csv`, in-counts `baseline_1006.csv`, areas from the 10-06 per-home file or the district `prepared_buildings.csv`. Six districts: `<SITE>_win_<tag>/left_out.csv` and `division_classes.csv`, results from `EU22_*_summary.json`.
- **Deviations:** (1) The plan says EU reasons come from the deep census logic (F06, `eu17_refusal_census.py`). That census replays the 2026-08-31 refusals and does not cover the 10-08 / EU22 left-out homes, which are divided buildings that fail a shape rule; the reason used is the recorded division class (`floor_plan_class` / `cls`: V1 shape rule broken, V2 unbalanced, V3 wrapped flat, U3, U4, U1). (2) The U.S. plan text says "reasons recorded with T01"; T01 records none, so reasons come from the open-item files above. Five U.S. left-out areas are estimated as footprint x levels (the 4 `la_rural` warehouses and 1 `nyc_centre` hotel, never simulated); the count is in column `left_out_floor_area_estimated_n`. (3) The README says 2 `nyc_centre` buildings complete but are not counted; the recorded reasons for the 7 `nyc_centre` buildings are 2 hot-core fatals, 4 zone mismatches, 1 not simulated, 1 zone-less, so that README sentence does not match the files one to one. (4) Left-out areas for the four districts come from the 10-06 vintage, result areas from 10-08.
- **Test status:** PASS U.S. in + out = 8,160. PASS EU left-out counts equal README (9 / 16 / 1 / 38 / 19 / 48, four-district total 232). PASS reason rows sum to the site total for all 11 sites. PASS synthetic row test. 4 of 4.
- **Notes:** Cape Town appears in the CSV only (internal).

#### T04 — Input provenance breakdown — completed 2026-10-21

- **Artifacts:** `scripts/paper/provenance_breakdown.py`; `openubem/outputs/comparisons/paper_provenance_breakdown_2026-10-21.csv` (270 rows = 13 sites x attributes x 6 categories); `openubem/outputs/paper_provenance_breakdown.png` (Cape Town omitted, internal only); `tests/paper/test_provenance_breakdown.py` (4 tests).
- **Populations:** U.S. 8,139 adopted buildings by city (NYC / LA / Austin), attributes levels, height, year built, function tag, building tag; international homes in the result files (3,870 four districts + 3,052 others = 6,922 in the figure, plus Cape Town 524 in the CSV), attributes construction period, storeys, dwellings.
- **Mapping used (closed set):** observed (blank, `*_OBSERVED`, observed / observed_split / single); fused (`FUSED_*`, `*_DERIVED`, `EPC_*`, `SAP_*`); spatial (`IMPUTED_NEIGHBOUR_*`, `INFERRED_TERRACE_NEIGHBOUR_*`, `HOTDECK_NEIGHBOR_*`); statistical default (`IMPUTED_DISTRICT_MODE`, `IMPUTED_CENSUS_*`, `GROUPMODE_*`, `VINTAGE_NAN_PERMISSIVE_DEFAULT`, `area_imputed`); missing_not_tokenised (`*_MISSING`, `*_GENERIC`); unknown_token (counted).
- **Deviations / limits:** (1) The per-building enriched U.S. records with imputation tokens are not kept (only `01_buildings.gpkg` with `OSM_OBSERVED / OSM_MISSING / OSM_GENERIC` and the final `data_quality_flag`). U.S. year built therefore gets spatial / statistical treatment from the flag tokens (`HOTDECK_NEIGHBOR_*`, `GROUPMODE_MED`, `VINTAGE_NAN_PERMISSIVE_DEFAULT`); for the other four U.S. attributes a missing value has no per-attribute treatment token, so it is reported as `missing_not_tokenised` (levels 89-97 % of buildings, function tag 87-97 %), not as a statistical default. (2) U.S. inputs are `01_buildings.gpkg` of `phaseE`; the fleet was re-run but Step 1 inputs are the same 8,160 osm ids (8,139 join). (3) `fused` arises only in London (EPC / SAP-derived tokens already stored in the per-building columns; no certificate data was opened); no U.S. attribute and no other district is fused.
- **Test status:** PASS shares sum to 100 % for every site x attribute (min 99.9999, max 100.0). PASS 0 unknown tokens in the data (unknown tokens are counted in a test case, not dropped). PASS 13 sites. 4 of 4.
- **Notes:** none.

#### T05 — Climate normalisation of the ten districts — completed 2026-10-21

- **Artifacts:** `scripts/paper/eu_climate_normalisation.py`; `openubem/outputs/comparisons/paper_eu_hdd_2026-10-21.csv` (10 rows); `openubem/outputs/paper_eu_eui_vs_hdd.png` (9 districts, Cape Town omitted); `tests/paper/test_eu_climate_normalisation.py` (4 tests).
- **Measured (heating degree days base 18 C from daily means, kWh/m2 pooled heating, homes in result):** Madrid 2145.07 / 68.774 / 1,119; Lyon 2040.16 / 57.810 / 501; London 2551.53 / 68.307 / 1,215; Bologna 1550.00 / 58.164 / 1,035; Montreal 4044.11 / 140.903 / 701; Yerevan 2726.09 / 48.517 / 535; Cape Town 714.91 / 54.152 / 524 (internal); Helsinki 4188.98 / 96.417 / 542; Vienna 2675.10 / 77.578 / 517; Budapest 2715.23 / 63.358 / 757. Vintage: four districts 2026-10-08, others 2026-10-09 / 10.
- **Deviations:** the weather file read is the one in each district's own `weather/` folder of the tree that produced the result (`<SITE>_win_<tag>`). Madrid, Lyon, London, Bologna use single-year files (`es_madrid_2009_2010_y2010`, `fr_lyon_bron_2023_era5`, `uk_london_2014_2015_y2015`, `it_bologna_2013_2014_y2014`), and Vienna `at_vienna_2007_2008_y2008`; only Montreal, Yerevan, Cape Town, Helsinki and Budapest use `TMYx.2009-2023`. The README sentence "Weather is TMYx.2009-2023 for every district" does not match the four 10-08 trees; not edited here.
- **Test status:** PASS constant 10 C year gives exactly 365 x 8 = 2,920 degree days; PASS 18 C and 25 C years give 0; PASS daily-mean rule; PASS synthetic EPW read; PASS 10 rows, 1 internal-only, all 8,760 hours. 4 of 4.
- **Notes:** none.

#### T06 — Compute benchmark — completed 2026-10-21

- **Artifacts:** `scripts/paper/compute_benchmark.py`; `openubem/outputs/comparisons/paper_compute_benchmark_2026-10-21.csv` (25 rows: 10 cell x mode, 5 mode totals, 10 EU districts); `tests/paper/test_compute_benchmark.py` (3 tests).
- **Source:** the only saved accounting is `docs/docs_DONE/openings/extra/r05_sacct_raw.txt` (`sacct -P -n`, 10 arrays, 1,735 tasks, 2026-08-09, `la_rural` 149 and `nyc_rural` 198 buildings per mode; rural cells only). No new cluster query. Per mode over 347 tasks: wall-clock mean / CPU mean (core-s) / peak memory max (MB): auto 15.64 / 13.80 / 2,812; building 8.79 / 7.27 / 46; floor 9.87 / 8.17 / 436; layout_assign 36.45 / 34.00 / 376; fast_zone 16.80 / 15.14 / 2,810. Completed tasks: auto 340, building 347, floor 340, layout_assign 344, fast_zone 337 (the rest FAILED). The per-mode figures agree with the CP-R2 readout `MEASUREMENT_speed-probe-cost.md`.
- **International:** wall-clock `run_seconds` from the harvest manifests where kept (Budapest 805 of 805, Helsinki 580 of 580, Vienna 536 of 536, Montreal 710 of 710, Cape Town 525 of 525, Yerevan 0 of 551, Madrid 243 of 1,163, Lyon 32 of 520, London 1,037 of 1,240, Bologna 184 of 1,164); CPU and memory "not recorded" (empty, with a note). The merged four-district manifests mix harvests, so those means are not a clean per-run figure.
- **Deviations:** (1) the median MaxRSS is not reported: it is a sampler artifact on short tasks (sub-1 MB), as stated in the CP-R2 readout; the maximum is the ceiling. (2) There is no accounting for the full 8,139 fleet or for any non-rural cell; a fleet-wide cost needs a new record.
- **Test status:** PASS parsers; PASS synthetic `sacct` parse; PASS row counts: tasks in source 1,735 = sum of `n_cases` over the five modes = sum over 10 cell x mode rows (149 x 5, 198 x 5); PASS each EU `n_cases` = rows of its manifest. 3 of 3.
- **Notes:** none.

#### T07 — Spread of heating between flats of one building — STOPPED 2026-10-21 (no `.sql` kept)

- **Artifacts:** none (no script, no CSV, by the plan's own instruction "if they are not kept, STOP and report").
- **Finding:** zone-level `.sql` files of the 2026-10-08 and EU22 result sets are not on this machine. All 282 `.sql` under `openubem/outputs/eu_evidence/` sit in dry-run scratch folders (`division_residual_2026-09-29/scratch/ep|epc` 57; `rulebook_2026-09-30/sim_local_2026-10-07/j12g|j12h|j12r_*` 225), which are not the result runs; none of the 10 district `*_win_*` trees holds one, and `%TEMP%` holds none for these sets. The harvest kept only per-building heating in the manifests. The runs were on Speed in `/speed-scratch/o_iseri/fleets/EU22_<SITE>_<tag>` (e.g. `EU22_HU-BUD-ERZSEBETVAROS_win_2026-10-10`, job 1451908, from `speed_jobs.txt`); whether those folders still exist was not checked (no cluster query here). The four-district fixed homes were run elsewhere (partners, Speed `handover_4J_2026-10-06/`, frozen, not touched).
- **Test status:** not run (no code).
- **Notes:** manager decides: check the Speed folders and, if present, extract zone heating with one array (hard rule 4); otherwise drop T07 or re-simulate a sample.

#### T13 — Remove the double-counted hot water from saved results, and fix the model builder — completed 2026-10-21

- **Artifacts:** (A) `scripts/paper/remove_dhw_double_count.py`; `openubem/outputs/comparisons/paper_adopted_fleet_dhw-fix_per_building_2026-10-21.csv` (8,139 rows, T01 columns plus `dhw_district_removed_eui_kwh_m2`); `paper_dhw-fix_summary_2026-10-21.json`; `paper_rescore_dhw-fix_2026-10-21.{csv,json,md}`; `openubem/outputs/paper_error_by_density_cell_dhw-fix.png`; `tests/paper/test_remove_dhw_double_count.py` (3 tests). (B) `openubem/idf/dhw.py` (WaterUse objects and the two zone-gain schedules removed; one water heater only); tests re-pinned: `tests/test_dhw.py` (`test_one_water_heater_no_water_use_objects`), `tests/test_step3_orchestrator.py` (wu count and `Peak_Use_Flow_Rate` read). Debug-reference entry rewritten as fixed.
- **Measured, population 8,139 (nyc 4,296 / la 2,328 / austin 1,515), vintage adopted 2026-09-30 with the district hot-water part removed:** pooled EUI 171.383 -> 154.097 kWh/m2 (-17.286); carbon 1,146,454.12 -> 1,037,571.75 t (-108,882.37). Pooled share of total energy removed: NYC 10.95 %, LA 9.77 %, Austin 8.47 %. City Overall error NYC -28.6 -> -29.8 %, LA +23.8 -> -3.2 %, Austin -28.3 -> -29.4 %; archetype R2 NYC 0.8741 -> 0.8818, LA 0.9016 -> 0.9003, Austin 0.7021 -> 0.7150 (n 3,260 / 553 / 1,476).
- **Deviations:** (1) `scripts/paper/build_adopted_fleet_table.py`: `_prep` and `apply_overlays` gained an optional `keep` argument (default unchanged) so the carbon input columns survive the overlays; T01 output not regenerated. (2) `scripts/validation/phaseE_rescore.py`: two more optional arguments, `--figure-name` and `--vintage` (defaults unchanged), needed for the `_dhw-fix` figure name and vintage line.
- **Test status:** PASS rows 8,139, `osm_id` unique. PASS district part put back: pooled EUI 171.383, carbon 1,146,454.12 t (reference 171.383 / 1,146,454.12). PASS max |EUI drop - removed part| 1.1e-13. PASS unchanged carbon terms max diff 0.0 kg/m2; recomputed carbon vs stored max diff 3.7e-9 kg; put-back vs T01 carbon max diff 7.5e-9 kg. PASS synthetic 3-row unit test. `tests/test_dhw.py` 23 passed; `tests/test_step3_orchestrator.py` 18 passed; `tests/paper` 27 passed. No EnergyPlus run.
- **Notes:** the removed copy's room heat gains stay inside the saved heating and cooling. README, register, memory and boards not touched (manager restates after the owner sees the numbers).

#### T14 — Restate the adopted U.S. fleet figure in every live reader — completed 2026-10-21

- **Artifacts:** edited `README.md` (Status & Validation: fleet 154.10, carbon 1,037,572, city errors -29.8 / -3.2 / -29.4 % with n 3,738 / 2,309 / 1,442, R2 0.882 / 0.900 / 0.715 with n 3,260 / 553 / 1,476, new history row `2026-10-21 | 154.10`, `2026-09-30` row no longer "adopted", limitations line rewritten); `docs/PROJECT_CHECKLIST.md` (23 markers, one top line with the new figure after the legend); `docs/docs_EXPLANATION/Results/OpenUBEM_results_Resolution.md` (1), `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md` (1), `docs/docs_TODO/wider_validation_matrix.md` (1); `docs/docs_EXPLANATION/OpenUBEM_debug_References.md` (7 markers, plus one sentence on the hot-water entry); `docs/docs_ACTIVE/europeanLocations/prompts/PROMPT_MANAGER_handoff_2026-09-09.md` (4); `docs/docs_DONE/openings/prompts/DIRECTOR_PROMPT_openings.md` (1 marker line under the adoption statement); `docs/docs_DONE/openings/reporting/board_published-numbers.html` (new 2026-10-21 stamp with 154.10 / 1,037,572 / 8,139; marker beside the 2026-09-30 adopted values in two stamps; not published).
- **Values verified against the two JSON files before writing:** 154.0969 / 1,037,571.75 / 8,139; city Overall -29.8 (n 3,738), -3.2 (n 2,309), -29.4 (n 1,442); R2 0.8818 (n 3,260), 0.9003 (n 553), 0.7150 (n 1,476). No mismatch.
- **Per-file counts (old-value lines / lines marked):** README 1 / 0 (the one left is the dated `2026-09-30` history row); PROJECT_CHECKLIST 24 / 23 (the left one is the new top line's "was" text); results_Resolution 1 / 1; fundamentals 1 / 1; wider_validation_matrix 1 / 1; debug_References 8 / 7 (the left one is the 1318 hot-water entry, a "was" text, with the adoption sentence added); PROMPT_MANAGER_handoff 4 / 4; DIRECTOR_PROMPT 41 / 0 (one marker line added under `:32`; the 41 are dated history and earlier supersession markers, nothing else in `docs_DONE/` edited per item 6); board 21 / 2 (the two 2026-09-30 stamps that state the adopted value carry the marker; the other 19 are earlier supersession chains). `grep -c "superseded 2026-10-21"`: README 0, CHECKLIST 23, results_Resolution 1, fundamentals 1, wider_validation_matrix 1, debug_References 7, handoff 4, DIRECTOR 1, board 2; no line holds two.
- **Viewer / plan-page list (item 8), edited nothing:** 36 HTML files match `171.38` and every one is "unrelated" (UTM or plan coordinates, a UTM centroid `...4507171.388...`, a table cell `2171.38`): `openubem/outputs/3D/eu_*_viewer.html` x8 (AT-VIE, ES-MAD, FI-HEL, FR-LYO, GB-LDN, HU-BUD, IT-BOL, ZA-CPT), `openubem/outputs/3D/nyc_suburban_viewer.html`, `openubem/outputs/nyc_suburban_real_auto_viewer.html`, `openubem/outputs/open03_elasticity/{0.7,1.3}/nyc_centre/sim/way_265424467/eplustbl.htm`, `docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_*_viewer.html` x8, `outputs_3D/archive/*_viewer_*.html` x6, `plans3D/PLANS_CA-MTL-PLATEAU_2026-10-09.html`, `plans3D/PLANS_FR-LYO-HAUTCOEURPENTES_2026-10-08.html`, `plans3D/archive/PLANS_FR-LYO-HAUTCOEURPENTES_*.html` x8. Verdict counts: fleet figure 0, unrelated 36. No HTML file holds `1,146,454`, `171.38 kWh` or `171.383`.
- **Deviations:** (1) Items 2 to 5 list the matched lines as the ones to mark; they are the existing 2026-09-30 "three rulings" supersession markers, which state 171.38 as adopted, so the new marker is appended to the end of each of those lines (inside the last cell for the two table rows at CHECKLIST `:1147`, `:1760` and debug_References `:2384`). (2) The "top of the current-status area" of PROJECT_CHECKLIST: its section 0 is dated 2026-07-26, so the new line sits at the top of the file under the legend. (3) The board has no headline block, so the new figure is a new dated stamp at the end of the history, plus markers on the two 2026-09-30 stamps. (4) Two `.md` files under `europeanLocations/` outside items 1 to 8 state 171.38 and were not edited: `debugs/docs/DONE-docs/DECISION_REQUEST_D-EU-27_finding181_stability_2026-08-28.md` (an earlier 2026-09-30 marker, fleet figure) and `implementation/DONE/PLAN_eu-floor-division-residual-2026-09-29.md` ("adopted North American fleet (171.38)", fleet figure). The IMP investigations, prompts and this plan also state it and are out of scope (item 9).
- **Test status:** (1) PASS, counts above; every remaining match is a dated history row, a "was" text, or a 2026-09-30 chain marker. (2) PASS, README equals the JSON files: EUI 154.10 / 154.0969, carbon 1,037,572 / 1,037,571.75, city -29.8 / -3.2 / -29.4 % (n 3,738 / 2,309 / 1,442), R2 0.882 / 0.900 / 0.715 (n 3,260 / 553 / 1,476). (3) PASS, board shows 154.10 / 1,037,572 / 8,139 in the new stamp. (4) PASS, `git status --short` lists the nine files of items 1 to 7 as modified, plus the T13 and T02 files already modified before this task (`openubem/idf/dhw.py`, `scripts/validation/phaseE_rescore.py`, `tests/test_dhw.py`, `tests/test_step3_orchestrator.py`), and the untracked IMP folder. (5) PASS, no line holds the marker twice.
- **Notes:** no number computed; no artifact published; memory, boards and Speed untouched; no commit. The board file is ready for the manager to publish.

#### T08 — Hourly and peak post-processor — completed 2026-10-21

- **Artifacts:** `openubem/results/hourly.py` (reads one `.sql`; hourly `heating_kwh`, `cooling_kwh`, `electricity_kwh`, `gas_kwh`; `winter_profile` Dec-Feb and `summer_profile` Jun-Aug as mean per hour of day; `peak_hour` / `peaks`; `aggregate_site` sums buildings by timestamp; `extract` writes `<stem>.csv.gz` plus a `<stem>.json` sidecar with sources, annual sums and peaks; runs on its own with sqlite3, numpy, pandas); `scripts/paper/hourly_case_list.py`; `openubem/outputs/comparisons/paper_hourly_case_list_2026-10-21.csv` (8,139 rows: task, cell, osm_id, source, stem, sql_path); `scripts/cluster/paper_hourly_extract.sbatch`; `tests/paper/test_hourly.py` (10 tests), `tests/paper/test_hourly_case_list.py` (2 tests).
- **Conflict with F10 (quoted):** F10 says hourly "zone heating/cooling ... facility meters `:63`" are written by default. They are not for the U.S. fleet. `openubem/idf/outputs.py:11-23` asks hourly for `Zone Ideal Loads Zone Total Heating/Cooling Energy`, but those exist only in runs that use ideal-loads HVAC (the EU runs). U.S. runs use the DOE prototype HVAC, so no ideal-loads variable exists; heating, cooling and gas are RunPeriod meters only (`outputs.py:63-78`, `Electricity:Facility` and `NaturalGas:Facility` are `RunPeriod`). Checked on the 17 local `.sql` with hourly data and a heating meter: the 14 without ideal loads (e.g. `docs/docs_DONE/SETUP/layoutAssigner/debug/storey-Matching/results/b01b_diag_noshrink/eplusout.sql`) hold hourly only for zone lights, zone equipment, infiltration, temperatures, wind, occupants. Consequence: on the adopted U.S. fleet `.sql`, the module gives hourly electricity as zone lights plus zone equipment (source `zone_lights_equipment`, not facility electricity: no fans, pumps, cooling, hot water) and heating, cooling, gas as empty (source `absent`). Full hourly heating, cooling and gas for the U.S. fleet needs new runs with hourly meters added to `outputs.py`; not done (decision for the manager).
- **Deviations:** (1) Priority per series: hourly meter, then ideal-loads zone variable, then zone lights plus equipment (electricity only), else `absent`; each building's source is recorded in its sidecar. (2) Zone variables are scaled by zone multiplier times list multiplier inside the SQL query (meters are not), as `parser.py:654-660`. (3) "Site" is the caller's grouping: `aggregate_site` takes the list of building frames of one cell or city; the site profile and peak CSV and figure (plan §3 `paper_hourly_profiles_2026-10-21.csv`, `.png`) are not built (they need the Speed output). (4) Case list sources: base 7,597 from `/speed-scratch/o_iseri/openubem/fleets/t07_resim_2026-09-09/out/<stem>/` (adopted job 1315099, `PLAN_accuracy-restatement-2026-09-09.md:917-919`, `PLAN_ten-items-close-2026-09-29.md:82-83`); open35 457 from `.../open35_resim_2026-09-30_full/out/auto__<cell>__<stem>/` and open38 85 from `.../open38_fix_rerun_2026-09-30_full/out/auto__<cell>__<stem>/` (`PLAN_three-rulings-2026-09-30.md:321`, `:347`; `case_name` in the two scripts). Whether those Speed folders and `.sql` files still exist was not checked (no ssh). (5) The array script reads `$ROOT/case_list.csv` and `$ROOT/hourly.py`; defaults `HOURLY_ROOT=/speed-scratch/o_iseri/openubem/fleets/paper_hourly_2026-10-21`, `HOURLY_PY=/speed-scratch/o_iseri/envs/openubem_eu22/bin/python` (the interpreter named in `eu22_sidecar_array.sbatch`; not checked on Speed). Manager stages the case list as `$ROOT/case_list.csv` and `openubem/results/hourly.py` as `$ROOT/hourly.py`, creates `$ROOT/logs` and `$ROOT/out`, then submits with `--array=1-8139%32 --time=7-00:00:00`; for the pilot, one cell's index range.
- **Test status:** PASS `tests/paper/test_hourly.py` 10 of 10 and `test_hourly_case_list.py` 2 of 2 (`tests/paper` 39 passed). PASS case list: 8,139 rows, `sql_path` unique, base stems equal the `stem` column of `open65_reparse_fleet_eui_2026-09-29.csv` (0 mismatches). PASS real-file check on `tests/fixtures/golden_sql/r1_single_zone.sql` (one real EnergyPlus run, not in the T01 table): hourly heating 24,619.92 kWh against RunPeriod `Heating:NaturalGas` 24,619.92 kWh and cooling 30,994.65 against 30,994.67 kWh, both inside 0.1 %. NOT RUN: the plan's check against the T01 annual value; no `.sql` of a T01 building is on this machine (353 `.sql` searched; 40 sit under ids that are T01 osm ids, all RunPeriod-only trimmed runs of the storey-matching debug, with no hourly data; `%TEMP%/ubem_validation` holds none). The pilot check waits for the manager's Speed pilot, and for the U.S. fleet it can only be run for electricity (zone lights plus equipment against T01 `lighting_eui_kwh_m2` plus `equipment_eui_kwh_m2` times `floor_area_m2`, not against heating).
- **Notes:** no ssh, scp, sbatch, simulation or commit. CP-3 reached; manager decides whether to add hourly meters and re-simulate a pilot cell before the full array.

#### T11 — Open-data release manifest — completed 2026-10-21

- **Artifacts:** `scripts/paper/build_release_manifest.py`; `openubem/outputs/comparisons/paper_release_manifest_2026-10-21.csv` (19,583 rows; columns path, site, region, category, n_files, bytes, licence, licence_source, release, reason, conditions, vintage); `tests/paper/test_build_release_manifest.py` (3 tests).
- **Scope and licence source:** per-building results (manifests, per-home files, summaries), IDFs, layouts, schedules (one row per building folder with its file count, 100k+ files), provenance and support tables, for the adopted trees of nine districts plus the U.S. files. Licence of each EU district is the `licence` field of `openubem/outputs/eu02/<SITE>/01_source.json` (the evidence sidecar named in `sources.json` of the viewers). Yes / no counts: 16,308 yes, 3,275 no. Licence values: ODbL 1.0 (Madrid, 3,583 rows); ODbL 1.0 + CC BY 4.0 KSH (Budapest, 2,384); Licence Ouverte 2.0 Etalab (Lyon, 1,074); CC BY 4.0 Comune di Bologna (3,804); CC BY 4.0 Ville de Montreal + Open Government Licence Canada (2,138); CC BY 4.0 City of Helsinki (1,719); CC BY 4.0 Stadt Wien (1,606); Armenia ODbL + Armstat (1,654, all no); Cape Town no named licence, use limitation (1,591, all no); four-district result files, three licences joined (4, no); U.S. not found (26, no).
- **Deviations:** (1) UK is out of scope (owner, 2026-10-21): no UK path, no UK tree, no certificate data and nothing under `docs/resources/UK/` is read or listed. The four-district result files `EU11_results_2026-10-08_*` hold rows of all four districts, so they are listed as one group (4 rows) marked no ("split by district first"); Madrid, Lyon and Bologna per-building results are listed through their merged-tree manifests. The top-level lists of the fixed-homes folder (`manifest_*.csv`, `exclude_*.csv`) mix the four districts and are not listed. (2) Schedules and layouts: schedules are one row per building folder (`n_files`, `bytes`), not one per file. (3) Not listed as release content: raw source downloads, weather files, logs, run lists, the older trees of each district. (4) U.S.: no licence is recorded in any sidecar of the U.S. cells (the `01_buildings.gpkg` files carry `OSM_*` tokens only), so the 26 U.S. rows (2 per-building tables, 12 `01_buildings.gpkg`, 12 Step-3 IDF zips of the 2026-06-27 run) carry `NOT_FOUND_IN_SIDECARS` and release = no; the adopted U.S. IDFs are on Speed only and are not listed. (5) The Madrid year and dwelling attributes may come from the Spanish cadastre (INSPIRE) while the sidecar names only ODbL; the Bologna construction period is census-section imputed (`IMPUTED_CENSUS_SECTION_CONSTRUCTION_PERIOD`) while the sidecar names only the Comune di Bologna licence. Both stay "yes" on the sidecar value; the manager decides if a second licence check is needed. TABULA archetype attribution (`DR09`, permitted with attribution) is not in the licence column.
- **Test status:** PASS Cape Town rows 1,591, marked yes 0. PASS Armenia rows 1,654, marked yes 0. PASS rows with empty licence 0. PASS paths unique; 0 paths under `resources/UK`, 0 London paths. PASS `tests/paper/test_build_release_manifest.py` 3 of 3. No simulation, ssh, upload or commit.
- **Notes:** Bologna and the fixed-homes folder were only listed (frozen); nothing published. Yes rows under ODbL (Madrid, Budapest) carry the share-alike condition in the `conditions` column. `bytes` yes / no totals: 7.72 GB / 1.60 GB.

#### T09 — Retrofit check before any retrofit result is used — completed 2026-10-21

- **Artifacts:** `scripts/paper/retrofit_check.py`; `openubem/outputs/comparisons/paper_retrofit_check_2026-10-21.csv` (77 rows: per archetype population, lighting scope and setback result; setback summary; cross-check; population check; the logged FLEET-07b counts; the logged savings); `tests/paper/test_retrofit_check.py` (3 tests).
- **Conflict with the plan (quoted):** "How: read the scenario-campaign IDFs and the measure application records (F11)". Neither exists any more. The 56,973 campaign IDFs, `measure_status.csv` and `manifest_changed.csv` sat in `%TEMP%\ubem_validation\fleet07_campaign_2026-09-26\` and the simulation folders in `fleet07_out_2026-09-26\`; all were deleted by the CLEANUP of 2026-09-28 (`PLAN_techtransfer-block7-fleet07-2026-09-26.md:424-429`). Checked: `fleet07_campaign_*` and `fleet07_out_*` hold empty folders; no `.idf` is left under `%TEMP%\ubem_validation`; no copy of either CSV is in the repo. Rebuilding the IDFs would be a new Step 1-3 run on 8,139 buildings with the corrected hot-water builder (T13), so it was not done.
- **What was measured instead (no simulation, no ssh):** (1) Per-measure counts of buildings changed are the ones logged in the FLEET-07b entry (`PLAN_techtransfer-block7-fleet07-2026-09-26.md:274-285`, population 8,139, per-cell values divided by the four cells that carry the measure): setback 8,071 changed (33 already compliant, 35 no setback block); lighting 2,798 changed (4,140 in scope, 1,342 of them with nothing to lower, 3,999 out of scope); airtightness 2,247 changed (5,892 already at or below the target). (2) Per-archetype setback result: `apply_measure("thermostat_setback")` run on each archetype's own schedule library (`openubem/data/schedules/doe_schedules.json`) inside a minimal IDF with the thermostat object the builder writes (`openubem/idf/builder.py:462-465`), saved and re-read as the campaign did. (3) Heating-hours change from the schedule before and after.
- **Measured (population 8,129 = T01 table 8,139 minus the 10 buildings the 2026-09-26 table excluded; archetype counts sum to 8,129):** setback changes the model in 8,061 buildings (99.2 %); in each one, 2,860 / 2,600 / 1,040 weekday setback hours per year (by archetype) are lowered from 15.6 to 15.5444 C, a change of 0.0556 K; mean 2,721.67 hours per year over all 8,129 buildings, 2,744.63 over the 8,061 changed; weekend and cooling schedules are untouched (cooling already above the required setup in every archetype). Warehouse (33) is already compliant; SmallHotel and LargeHotel (35) have a constant 18.3 C schedule and no setback block. Cross-check: the rule predicts 8,071 changed over 8,139, equal to the logged 8,071; gate 35 and already-compliant 33 also equal the log.
- **Why setback saves only 0.03 %:** it applies almost everywhere but moves almost nothing. The baseline schedules already carry a 15.6 C heating setback under a 21.1 C setpoint, a 5.5 K gap (`openubem/data/loads/openstudio_loads.json:8-11`), about equal to the required 10 F = 5.5556 K (`measures.json:40`); the measure only lowers it to 21.1 - 5.5556 = 15.5444 (`measures.py:481-484`), and only on weekday entries (`measures.py:456-458`, `:478`); the cooling setup 29.4 C is above the required 26.68 C so it stays (`measures.py:485-487`). The logged saving is -0.0438 kWh/m2, -0.025 % on the 8,129 table (`fleet07_scenario_summary_2026-09-26.csv`; plan F12 quotes -0.03 %).
- **Deviations:** (1) per-archetype counts of lighting "changed" and airtightness "changed" are not available (they depend on each building's LIGHTS objects and infiltration objects, which are in the deleted IDFs); the CSV gives lighting scope per archetype and the logged totals only. (2) The plan test says counts per archetype add up to 8,129: they do (8,129), but the logged changed counts are over 8,139; the 10 excluded buildings are all in setback-applied archetypes (8,071 - 8,061 = 10). (3) "Heating hours" is read as hours per year in which the heating setpoint is lowered (260 weekdays per year); hours with heating demand need a simulation and were not measured.
- **Test status:** PASS archetype counts sum to 8,129 (8,139 - 10). PASS rule equals the log: changed 8,071, no-block 35, compliant 33. PASS SmallOffice case (0.0556 K, 2,860 h, cooling compliant). `tests/paper/test_retrofit_check.py` 3 passed. No EnergyPlus run.
- **Notes:** D-IMP-01: option (a) reuses a campaign whose setback measure is a near no-op by construction (0.056 K on weekday setback hours), and whose lighting measure reaches 2,798 buildings (34.4 %) and airtightness 2,247 (27.6 %), on the pre-adoption 172.23 baseline with the double-counted hot water. CP-2 reached; nothing restated.

#### T07 — Spread of heating between flats of one building — built 2026-10-21 (steps 1 to 4 of the manager amendment; not submitted)

- **Artifacts:** `scripts/paper/eu_flat_spread.py` (modes `zones` one `.sql` in, one row per zone: site, stem, zone, floor, dwelling, floor_area_m2, heating_kwh; `chunk` one folder chunk to a part CSV plus `_bad.csv`; `cases` writes the case list; `merge` builds the per-building spread CSV and a per-site check CSV, outputs `paper_eu_flat_spread_2026-10-21.csv` and `paper_eu_flat_check_2026-10-21.csv`, not yet produced); `scripts/cluster/paper_eu_flat_extract.sbatch`; `openubem/outputs/comparisons/paper_eu_flat_case_list_2026-10-21.csv` (10 rows: site, folder, n_sql, internal_only; 7,820 `.sql` in all; Cape Town `internal_only` 1); `tests/paper/test_eu_flat_spread.py` (11 tests).
- **Step 1, variable and frequency:** `Zone Ideal Loads Zone Total Heating Energy`, `Hourly`, key `<ZONE> IDEAL LOADS AIR SYSTEM`: `openubem/idf/outputs.py:12` (written by `write_outputs`, `:54-61`, called at `openubem/idf/builder.py:568` and `:708`); the campaign runner adds the same variable at `openubem/campaign/eu_cell_runner.py:396-400`. Confirmed on a real local EU `.sql` (`division_residual_2026-09-29/scratch/ep/02f186e541967f24/eplusout.sql`: 40 zones, all hourly, zone names `<STEM>_F<floor>_DWELLING_<k>`). Hourly values are summed outside warm-up and multiplied by zone and list multipliers; floor area is `Zones.FloorArea` times the same multipliers.
- **Step 3, array:** 84 tasks, 100 `.sql` per task (`FLAT_CHUNK` default 100; task to folder by cumulative `ceil(n_sql / chunk)` in the sbatch). Task ranges: AM-EVN 1-6, CA-MTL 7-14, ZA-CPT 15-20 (internal), FI-HEL 21-26, AT-VIE 27-32, HU-BUD 33-41, ES-MAD 42-53, FR-LYO 54-59, GB-LDN 60-72, IT-BOL 73-84 (Bologna read-only; array 1-72 leaves it out). The sbatch has no `--time`. Manager stages `case_list.csv`, `eu_flat_spread.py`, `logs/` and `parts/` under `/speed-scratch/o_iseri/openubem/fleets/paper_eu_flat_2026-10-21/`; the script needs only the stdlib on Speed.
- **Deviations:** (1) Corner position cannot be read from a zone name (`_F<floor>_DWELLING_<k>`), so the top-floor-corner comparison is top floor against middle floors (all floors strictly between the lowest and highest floor, needs at least 3 floors); no corner column. (2) The Speed stem is a hash, not the building id; `merge` maps stem to building id through `prepared_buildings.csv` of the matching local tree (`<SITE>_win_<tag>`, read only; Bologna's is read, not changed) and compares with the per-home result file only for rows whose `tag` is `win_<tag>` (the 10-08 four-district file also holds rule-based rows from another tree: Madrid 39, Lyon 9, London 9, Bologna 136; those have no reference and show `no_reference`). (3) The per-building spread CSV and the F08 check cannot be produced until the array has run.
- **Test status:** PASS 11 of 11 (`tests/paper/test_eu_flat_spread.py`), `tests/paper` 56 passed. Real `.sql`: sum of zone heating equals an independent query within 1e-9, zone floor area equals `SUM(Zones.FloorArea)`, 40 zones. Synthetic: multipliers and warm-up, wrong frequency raises, spread and top-vs-middle values, chunks cover every stem once, bad `.sql` goes to `_bad.csv`, case list 10 rows and 7,820 `.sql`, array size 84, merge check pass and fail at the 0.1 % tolerance. The task-to-folder `awk` was checked for tasks 1, 6, 7, 84, 85 (85 returns nothing, so the sbatch stops with an error).
- **Notes:** no ssh, scp, sbatch, EnergyPlus run or commit. Manager submission: stage the files, then `sbatch --array=1-84%32 --time=7-00:00:00 paper_eu_flat_extract.sbatch` (use `1-72%32` to leave Bologna out), then run `merge --parts <parts dir>`.

#### T07 — Spread of heating between flats of one building — completed 2026-10-21 (manager: submission, merge, audit)

- **Artifacts:** Speed job 1490739, 84/84 COMPLETED (17:15–17:23 EDT), 0 ERROR logs, 0 bad `.sql`; parts copied to scratchpad `flat/parts/` (84 files); `openubem/outputs/comparisons/paper_eu_flat_spread_2026-10-21.csv` (7,820 buildings), `openubem/outputs/comparisons/paper_eu_flat_check_2026-10-21.csv` (10 rows).
- **Deviations:** Bologna `win_2026-10-06` read-only included (sqlite `mode=ro`, `eu_flat_spread.py:80`; outputs written only under `paper_eu_flat_2026-10-21/`); "never touch" read as "never change". Corner position not in zone names: top floor vs middle floors only.
- **Test status:** sum of flats = building heating: 7,253 buildings with a reference, 7,253 pass, 0 fail, max relative difference 1.9e-10 (London). 567 buildings have no reference (outside the restated per-home results, e.g. Bologna 1,179 vs 899).
- **Notes:** on 7,076 passing buildings with ≥ 2 flats, the median spread ratio (highest ÷ lowest flat heating per m²) is 2.54 and median top-floor ÷ middle-floor is 1.99 (5,152 buildings with ≥ 3 floors). Per district: ratio 1.27 (Montreal, median 2 flats) to 5.26 (Yerevan, median 55 flats); top/middle 1.29 (Montreal) to 2.80 (Bologna). Cape Town rows internal only (`internal_only` = 1). CP-1 closed.

#### T10 — Carbon by measure and grid region — STOPPED 2026-10-21 (not completed)

- **Conflict (quoted):** §1 D-IMP-01: "If the per-building scenario results are not on disk (T09 found the IDFs and measure records deleted 2026-09-28), T10 STOPS and reports what exists." They are not on disk. The per-building harvest `05_results.csv` of the 2026-09-26 campaign (84 files in `%TEMP%\ubem_validation\fleet07_harvest_2026-09-26\<cell>\<geo_cell>\`, `PLAN_techtransfer-block7-fleet07-2026-09-26.md:386-388`) are gone: the 7 scenario folders and `fleet06c_harvest_2026-09-24` hold empty directories only (0 files under `fleet07_campaign_*`, `fleet07_out_*`, `fleet07_harvest_*`, `fleet06c_harvest_*`; no scenario CSV, JSON or parquet elsewhere in `%TEMP%\ubem_validation`). The CLEANUP note (`:434-435`) said the harvest dirs were untouched on 2026-09-28; they have since been emptied.
- **What exists:** only `openubem/outputs/comparisons/fleet07_scenario_summary_2026-09-26.csv` (8 rows, one per scenario cell; population 8,129 in every row; baseline EUI 172.234 incl. district hot water, 152.409 excl.; delta per measure in kWh/m2 and %). It has no per-building and no per-city rows, no fuel split, and no carbon. Carbon by measure and city cannot be computed from it without inventing a split.
- **Artifacts:** none. No script, CSV or test created; no simulation, ssh, Speed or commit.
- **Notes:** the harvest may still exist on Speed or in a backup (not checked: ssh is outside this task); if the manager wants it, the plan's options are a Speed lookup or a re-run (D-IMP-01 option b). Waiting on the manager.

#### CP-4 — Full audit of every artifact — completed 2026-10-21 (manager)

- **Decisions:** D-IMP-07 = (a) (owner): T10 parked with the held D-IMP-06 re-run; Speed check job 1490960 found no per-building scenario result anywhere. D-IMP-02 = keep three measures (manager, owner delegation): T12 not built.
- **Tests:** PASS — `pytest tests/paper tests/test_dhw.py tests/test_step3_orchestrator.py`: 97 passed, 0 failed (84.7 s). A faulthandler "invalid frame" stack dump is printed mid-run on Windows; it does not fail any test.
- **Artifacts:** PASS — every §3 artifact of T01–T09, T11, T13, T14 exists and is non-empty; 12 test modules in `tests/paper/`. Not expected: T08 profiles CSV/PNG (D-IMP-06 held), T10 carbon file (parked), T12 (not built).
- **Summary:** PASS — `paper_dhw-fix_summary_2026-10-21.json`: population 8,139, `osm_id` unique; 154.0969 kWh/m², 1,037,571.75 t; with the removed hot water put back 171.383 / 1,146,454.12; check differences ≈ 1e-9 or 0.
- **Manifest (per-building table):** PASS — dhw-fix CSV 8,139 rows, `total_kwh` and `floor_area_m2` non-null on all; pooled 154.09688; `gwp_total_kgco2` sum 1,037,571,754 kg = summary.
- **Readers:** PASS — README lines 787/788/802/815 show 154.10 / 1,037,572 / 8,139; openings numbers board has 3 matches each for "154.10" and "1,037,572".
- **Release manifest:** PASS — 19,583 rows (16,308 yes / 3,275 no); UK paths 0; Cape Town rows marked yes 0; the 26 `NOT_FOUND_IN_SIDECARS` rows are all U.S. and marked no; the 4 mixed-licence rows (EU11 four-district set) are marked no.
- **Files touched:** PASS — `git status --short` shows only the T13/T14 planned edits plus the new IMP files (`scripts/paper/`, `tests/paper/`, `openubem/results/hourly.py`, two `scripts/cluster/paper_*.sbatch`, `openubem/outputs/paper_*.png`, `openubem/outputs/comparisons/paper_*`, `docs/docs_ACTIVE/IMP/`). Non-IMP untracked files (EU `messages_GSSCanada/`, `docs/examples/main.pdf`) predate the arc.
- **Notes:** all work that needs no new simulation is done. Held until the owner releases simulations: D-IMP-06 hourly re-run (T08 profiles) and a scenario re-run for T10.

#### T15 — Prepare the hourly re-run of one neighbourhood per U.S. city (D-IMP-06) — completed 2026-10-21

- **Artifacts:** `openubem/idf/outputs.py` (new `HOURLY_METERS` = 17 names, `DISTRICT_HOT_WATER_METER`, `write_outputs(..., hourly_meters=False)`); `openubem/results/hourly.py` (new series `district_hot_water_kwh`, constants `DISTRICT_COLUMN` / `ALL_COLUMNS`, new `run_period_kwh()`; the sidecar gains `run_period_kwh`; `COLUMNS` is still the four adopted series); `scripts/paper/add_hourly_meters.py`; `scripts/paper/hourly_pilot_cases.py`; `scripts/paper/hourly_pilot_merge.py`; `scripts/cluster/paper_hourly_rerun.sbatch` (no `--time`, `--array` or throttle); `openubem/outputs/comparisons/paper_hourly_pilot_case_list_2026-10-21.csv` (1,367 rows); tests `tests/paper/test_outputs_hourly_meters.py` (4), `test_add_hourly_meters.py` (5), `test_hourly_pilot_cases.py` (7), `test_hourly_pilot_merge.py` (6), plus 3 new tests in `test_hourly.py` (13 in all); two small snapshot fixtures `tests/paper/fixtures/outputs_default_snapshot.txt` and `outputs_default_trim_snapshot.txt` (the output objects of the default `write_outputs`, taken from the pre-change code).
- **Chosen cells (T01 table, pre-fix, pooled `total_kwh` / `floor_area_m2`, cells with at least 50 buildings):** austin_centre 413 buildings, 187.663 vs Austin 181.835 kWh/m2 (gap 5.828); la_centre 224, 141.338 vs LA 143.603 (gap 2.265); nyc_centre 730, 181.700 vs NYC 180.308 (gap 1.391). 1,367 rows = 413 + 224 + 730; sources base 961 / open35 345 / open38 61; `stem` and `idf_path` unique; reference columns non-null.
- **Meter names, where each was confirmed (local, no run):** (a) found in the meter dictionary (`ReportDataDictionary`, `Run Period`) of a local U.S. prototype-HVAC `.sql` (scan of the 353 local `.sql`): `Electricity:Facility`, `NaturalGas:Facility`, `Cooling:Electricity`, `Heating:Electricity`, `Heating:NaturalGas`, `Fans:Electricity`, `WaterSystems:NaturalGas`, `InteriorEquipment:NaturalGas`, `Cooking:InteriorEquipment:Electricity`, `Refrigeration:InteriorEquipment:Electricity` in `openubem/outputs/extra/cpb_fixtures/FullServiceRestaurant/eplusout.sql`; `Pumps:Electricity` in `.../cpb_fixtures/HighriseApartment/eplusout.sql`; `WaterSystems:Electricity` and `Refrigeration:Electricity` in `.../cpb_fixtures/SuperMarket/eplusout.sql`; `InteriorLights:Electricity` and `InteriorEquipment:Electricity` in `docs/docs_DONE/SETUP/layoutAssigner/debug/storey-Matching/results/b01b_diag_noshrink/eplusout.sql`. (b) in no local `.sql`, confirmed in the local EnergyPlus 23.1.0 documentation `C:/EnergyPlusV23-1-0/Documentation/InputOutputReference.pdf` (same version as the adopted runs, `EnergyPlus-23.1.0` on Speed): `WaterSystems:DistrictHeating` is End Use Key `WaterSystems` plus Resource Type `DistrictHeating`; p. 2393 (1.55.1.2.17 Water Use Equipment Heating Energy): "added to a meter with End Use Key = WaterSystems ... If the WaterUse:Equipment object is not included in WaterUse:Connections or modeled as stand-alone, then this output is reported with Resource Type = DistrictHeating"; the `<End Use>:<Resource>` composition is shown by `WaterSystems:Electricity` and `WaterSystems:NaturalGas` on pp. 2836-2840. `Elevators:InteriorEquipment:Electricity` follows the pattern `<End-Use Subcategory>:InteriorEquipment:Electricity` (p. 547) with subcategory `Elevators` set at `openubem/idf/elevators.py:65`, the same pattern as the confirmed `Cooking:` and `Refrigeration:InteriorEquipment:Electricity`. (c) `parser.py:59-62` says `WaterSystems:DistrictHeating` is a pseudo-key read from the ABUPS table and that no such meter exists in any `.sql` on disk; that is true on disk (the adopted runs never requested it), and the documentation above is the confirmation that EnergyPlus itself defines it. Not proven by a run: a requested meter that does not exist in a building (`Elevators:`, `Cooking:` without them) is assumed to give a warning only, as the already-used `Cooking:` and `Refrigeration:` meters do in every archetype without them.
- **Deviations / conflicts (plan text quoted):** (1) Step 4 says "the reference yearly kWh the T01 table gives for heating, cooling, electricity, gas and district hot water". T01 has no fuel split: heating and cooling are not split by fuel, and electricity and gas exist nowhere separately (only nine end uses plus other items in the total). The case list therefore carries four references, not five: `ref_heating_kwh` = `heating_eui_kwh_m2` x `floor_area_m2`; `ref_cooling_kwh` = `cooling_eui_kwh_m2` x `floor_area_m2`; `ref_district_hot_water_kwh` = `dhw_district_removed_eui_kwh_m2` (dhw-fix table of T13, equal to the source column `dhw_district_eui_kwh_m2`) x `floor_area_m2`; `ref_electricity_gas_kwh` = `total_kwh` - `ref_district_hot_water_kwh` (electricity plus gas together; no other district column is non-zero for these 1,367 buildings in the three source files). Electricity and gas are each also checked against the same run's Run Period meter. The 0.1 % check against T01 is therefore on four quantities; the check CSV columns are named `electricity_gas_*` accordingly. (2) The dhw-fix CSV is read only for `dhw_district_removed_eui_kwh_m2`; everything else is the pre-fix T01 table, as the plan says. (3) `epw_name`: the local weather folders of the 2026-09-09 rebuild are empty and no `fleet.lst` of the runs is kept on this machine, so the names come from `epw_path` in each cell's manifest `docs/docs_VALIDATION/validations/overAll/results/phaseE/<cell>/04_simulation_manifest.parquet` (one file per cell; 12 cells, 9 distinct names, equal to the "9 epws" of `PLAN_techtransfer-block6-2026-09-18.md:905`; the t07 resim took the one `.epw` of each cell, `scripts/cluster/t07_submit_resim.py:60-76`; open35 and open38 matched the same station by id, `open35_resim_2026-09-30.py:170-172`). Marked not checked on Speed: the manager lists `t07_resim_2026-09-09/weather/` at go time and compares the names. (4) Merge logic: a series absent in both the hourly sum and the Run Period meter counts as zero consumption (a building with no gas); an absolute floor of 1e-6 kWh sits under the relative test; a pass is inclusive at 0.1 %.
- **Speed paths (from dated plan or log lines; none checked on Speed):** `idf_path` for base `/speed-scratch/o_iseri/openubem/fleets/t07_resim_2026-09-09/idfs/<stem>.idf` (IDF line of `submit_fleet_t07.sbatch`; fleet dir `PLAN_accuracy-restatement-2026-09-09.md:917-919`); open35 `.../open35_resim_2026-09-30_full/idfs/auto__<cell>__<stem>.idf` (`PLAN_three-rulings-2026-09-30.md:321`, `open35_resim_2026-09-30.py:29`, `:174-175`); open38 `.../open38_fix_rerun_2026-09-30_full/idfs/auto__<cell>__<stem>.idf` (`PLAN_three-rulings-2026-09-30.md:347`, `open38_fix_rerun_2026-09-30.py:34`, `:62-63`). Weather is read in place from `<fleet dir>/weather/<epw_name>`. EnergyPlus command as `submit_fleet06b.sbatch:42-72` (EP 23.1.0 under `/speed-scratch/o_iseri/openubem/tools/`, `ExpandObjects`, `energyplus -w EPW -d OUTDIR`).
- **Staged-file list for the manager** (root `/speed-scratch/o_iseri/openubem/fleets/paper_hourly_rerun_2026-10-21/`, the default of `HOURLY_ROOT`): `case_list.csv` = `paper_hourly_pilot_case_list_2026-10-21.csv`; `add_hourly_meters.py` = `scripts/paper/add_hourly_meters.py`; `hourly.py` = `openubem/results/hourly.py`; empty `logs/` and `out/`; interpreter `HOURLY_PY` default `/speed-scratch/o_iseri/envs/openubem_eu22/bin/python` with pandas and numpy (named in `eu22_sidecar_array.sbatch`; not checked on Speed). Submit: `sbatch --array=1-1367%32 --time=7-00:00:00 scripts/cluster/paper_hourly_rerun.sbatch` (default `--mem=8G`; the nyc_centre LargeOffice cases that ran out of memory in the open35 run needed `--mem=32G`, `PLAN_three-rulings-2026-09-30.md:316`, `:322`; the manager lists any such task from `out/*/task.rc` after the first pass). After the run: `python scripts/paper/hourly_pilot_merge.py --out-dir <local copy of out/>` (reads `out/<stem>.csv.gz` and `.json`; writes `paper_hourly_check_2026-10-21.csv`; only if all 1,367 pass writes `paper_hourly_profiles_2026-10-21.csv` and `openubem/outputs/paper_hourly_profiles.png`; otherwise non-zero exit and a printed list).
- **Test status:** PASS default `write_outputs` (full and `trim_hourly=True`) byte-identical to the pre-change code (compared directly against `git show HEAD:openubem/idf/outputs.py` for both modes, then frozen as the two snapshots). PASS the flag adds exactly 17 hourly `OUTPUT:METER` in `HOURLY_METERS` order and changes no other object. PASS `add_hourly_meters.py` on the real U.S. prototype IDF `tests/fixtures/viz/Restaurant_QuickServiceRestaurant_90.1-2013.idf`: input is a byte prefix of the output, a second run adds nothing, the name tuple equals `outputs.HOURLY_METERS`. PASS case list picks the closest cell, breaks ties to fewer buildings, ignores cells under 50 (synthetic). PASS merge at the 0.1 % edge (0.099 % pass, exactly 0.1 % pass, 0.101 % fail); a failing building gives no profiles and a non-zero exit; a missing output fails. `pytest tests/paper tests/test_dhw.py tests/test_step3_orchestrator.py tests/test_outputs.py tests/test_parser_elevators.py tests/test_layout_assigner.py` (the last three are every other test module importing `openubem.idf.outputs`): 273 passed, 0 failed, 124 s (`tests/paper` 81, dhw + orchestrator 41, the other three 151). The 10 earlier `test_hourly.py` tests still pass. PASS case list rows 1,367 = 413 + 224 + 730, `stem` unique, 0 null references.
- **Notes:** no EnergyPlus run, ssh, scp, sbatch or commit. `paper_hourly_check_2026-10-21.csv` and the profiles file are not produced (they need the Speed run). Hourly meters leave the physics unchanged; the district copy stays in the adopted IDFs by design (manager reading (1) of the §1 amendment), so heating and cooling in the re-run still contain the copy's room heat gains, as the saved T01 values do. CP-5 reached.

#### T16 — Prepare the scenario re-run on the adopted baseline (T10) — completed 2026-10-21

- **Artifacts:** `scripts/paper/scenario_build.py` (build mode: `<adopted.idf> <archetype> <cell> <out.idf> <status.csv>`; `parse` mode: `parse <eplusout.sql> <osm_id> <floor_area_m2> <data_quality_flag> <row.csv>`); `scripts/paper/scenario_cases.py`; `scripts/paper/retrofit_carbon.py` (`--out-dir <local copy of out/>`, or `--baseline-check`); `scripts/cluster/paper_scenario_rerun.sbatch` (no `--time`, `--array` or throttle; needs `WAVE`); `openubem/outputs/comparisons/paper_scenario_case_list_2026-10-21.csv` (56,973 rows); tests `tests/paper/test_scenario_build.py` (9), `test_scenario_cases.py` (6), `test_retrofit_carbon.py` (7). `paper_retrofit_carbon_2026-10-21.csv` is not produced (needs the Speed run).
- **Build logic cites (`scripts/analysis/fleet07_campaign_2026-09-26.py`):** IDD set in `_init_worker` `:86-95` (`GeomIDF.setiddname(config.ENERGYPLUS_IDD_PATH)`; on Speed `OPENUBEM_ENERGYPLUS_IDD_PATH` points at the IDD copied from the EnergyPlus folder, `openubem/config.py:10`); archetype passed at `:109` (`apply_cell(idf, cell, enabled=True, archetype=archetype)`); save at `:119` (`idf.saveas`); cells = `build_full_factorial_campaign()` minus `baseline` (`:127-129`); archetype here = `archetype_id` of the T01 table.
- **Case list (T01 table, 8,139 buildings x 7 cells = 56,973 rows):** rows per wave 1..6 = 9,496 / 9,496 / 9,496 / 9,495 / 9,495 / 9,495 (limit 10,000); every wave holds all 7 cells; 8,139 rows per cell; (cell, stem) unique; 0 nulls; sources base 53,179 / open35 3,199 / open38 595 (= 7 x 7,597 / 457 / 85). Waves are dealt round-robin with MediumOffice and LargeOffice first, so each wave gets the same share of large buildings (the 2026-09-26 rule, `PLAN_techtransfer-block7-fleet07-2026-09-26.md:318-323`). Columns: `task, cell, osm_id, stem, source, archetype, city, idf_path, epw_name, wave, wave_task, geo_cell, floor_area_m2` (`cell` = measure cell; `geo_cell` = neighbourhood cell). `idf_path` and `epw_name` come from the same functions as T15 step 4 (`hourly_pilot_cases.py`: `remote_idf_path`, `epw_by_cell`), so they carry the T15 citations (`PLAN_accuracy-restatement-2026-09-09.md:917-919`, `PLAN_three-rulings-2026-09-30.md:321`, `:347`; weather names from the phaseE manifests).
- **Speed (all NOT CHECKED ON SPEED; the manager lists the folders at go time):** root `/speed-scratch/o_iseri/openubem/fleets/paper_scenario_rerun_2026-10-21/` (default of `SCENARIO_ROOT`). To stage: `case_list.csv` = `paper_scenario_case_list_2026-10-21.csv`; `scenario_build.py` = `scripts/paper/scenario_build.py`; the `openubem/` package folder (`PYTHONPATH=$ROOT`; the sbatch checks `openubem/__init__.py`); empty `logs/` and `out/`. Interpreter `SCENARIO_PY` default `/speed-scratch/o_iseri/envs/openubem_eu22/bin/python` (named in `eu22_sidecar_array.sbatch`); whether that environment holds `geomeppy`, `eppy`, `pandas` and what `openubem.results.parser` imports is not checked. IDD = `Energy+.idd` of `/speed-scratch/o_iseri/openubem/tools/EnergyPlus-23.1.0-*` (same selection as `submit_fleet06b.sbatch:42-72`). The three source IDF folders and the weather folders are the T15 ones, not checked. Submit, one array per wave: `sbatch --array=1-9496%32 --time=7-00:00:00 --export=ALL,WAVE=1 scripts/cluster/paper_scenario_rerun.sbatch`, the same with `WAVE=2` and `WAVE=3`; waves 4 to 6 `--array=1-9495%32`. Account rule: stay under ~20k submitted tasks (`reference_speed_maxjobcount`), so two waves at a time at most. After the run: `python scripts/paper/retrofit_carbon.py --out-dir <local copy of out/>`.
- **Expected number of EnergyPlus runs (from the old log, not measured here):** the 2026-09-26 campaign ran 40,746 changed scenario IDFs out of the same 7 x 8,139 (plan §1 D-IMP-01 and the T09 entry); the same measure code is applied to the adopted IDFs, so a similar number is expected and the rest end as `UNCHANGED` with no EnergyPlus run. The real count is known only after the first wave. No ETA is given (CLAUDE.md: ETAs are measured).
- **Deviations / conflicts (plan text quoted):** (1) Step 1: "`changed` = output text differs from input". Read literally, the saved text always differs, because geomeppy rewrites the whole file. `changed` is therefore the text of the loaded IDF before and after `apply_cell` (same writer on both sides); the status row also carries `n_applied_total` and `agree` (= changed matches n_applied > 0, as the 2026-09-26 manifest used); `agree` was 1 in every test case. (2) Step 3, "parse the `.sql` with `parser.py`": `parse_building` needs a manifest row that the case list does not hold (zone count, resolution mode, footprint, levels). The `parse` mode passes `num_zones` 1, `resolution_mode` `layout_assign` (this only switches off the foreign-osm_id name check, which cannot trip in a folder holding one building), `footprint_area_m2` = T01 floor area with `levels` 1 (used only if the `.eio` and `.sql` floor-area routes both fail; `floor_area_provenance` is in `row.csv`), and an empty `data_quality_flag` (the T01 flag contains commas and would break the case list). `row.csv` also carries `completed` (`eplusout.end` says "Successfully") and `total_kwh`; `retrofit_carbon.py` treats a row with `parse_status` not `success` or `completed` not 1 as a missing case. Not proven by a run. (3) Step 4, "the baseline cell is the T01 table" and "computed now from the T01 table alone": the T01 table is the pre-fix 171.38 table and has no district column, so the baseline cell is the T13 dhw-fix table; the script checks that T01 `total_kwh` minus `dhw_district_removed_eui_kwh_m2` x floor area equals the dhw-fix `total_kwh` (max relative difference 4.8e-16), which ties the two tables without a second carbon formula. Scenario `row.csv` rows go through `remove_dhw_double_count.correct_table` (carbon by `compute_gwp`, state by city); an `UNCHANGED` building takes its baseline row. The output also holds `max_floor_area_rel_diff_changed` (changed rows against the T01 floor area) so a denominator shift cannot hide inside a saving. (4) How to test, "setback cell changes the thermostat schedule by 0.0556 K on a real local U.S. IDF": the only local builder-made IDFs with a thermostat are Warehouse ones (setback already compliant by T09, so no change; tested as `unchanged`). The one local IDF with an active setback is a DOE-vintage Small Office (`docs/validations/overAll/evidence/open48_runs/open07_ab_sim/nyc_rural/way_965718402/B_SmallOffice_as_recorded_in_t19.idf`), whose own setback is 15.56 C, so the cell changes it by 0.0056 K (tested as such). The 0.0556 K is tested on the schedule the builder writes (`write_schedules_to_idf`, SmallOffice, with the `HVACTEMPLATE:THERMOSTAT` the builder writes), as in T09: delta {0.0556}, input file unchanged byte for byte. (5) The sbatch picks its row by `wave` and `wave_task` with `awk` from one staged `case_list.csv`, so the manager needs no per-wave list files.
- **Test status:** PASS baseline check from the T01 and dhw-fix tables, computed now: 8,139 rows, `osm_id` unique, 154.0969 kWh/m2, 1,037,571.75 t, equal to `paper_dhw-fix_summary_2026-10-21.json` within 1e-6 relative (`retrofit_carbon.py --baseline-check` prints PASS). PASS case list 56,973 rows, waves at most 10,000, (cell, stem) unique. PASS setback 0.0556 K on the builder schedule (SmallOffice), input file unchanged; PASS real DOE-vintage Small Office setback 0.0056 K, lighting and lighting+setback applied; PASS real Warehouse setback unchanged; PASS baseline is refused as a buildable cell; PASS `parse` on `tests/fixtures/golden_sql/r1_single_zone.sql` gives one row with the T01 columns including `dhw_district_eui_kwh_m2` and no `gwp_` column, and no `eplusout.end` gives `completed` 0. PASS retrofit carbon on a 3-building, 2-cell synthetic set with one unchanged case (saving 10 x 1,000 / 3,500 kWh/m2 fleet-wide, 10 kWh/m2 in the city of the changed building, 0 in the all-unchanged cell, changed rows get the T13 correction); a missing case exits 2 and writes nothing; a failed-parse row exits 2; a baseline that disagrees with the summary exits 1. `bash -n` on the sbatch passes and its `awk` row pick was checked on the real case list. `pytest tests/paper`: 103 passed, 0 failed (22 new: 9 + 6 + 7).
- **Notes:** no EnergyPlus run, ssh, scp, sbatch or commit; `docs/resources/UK/` not opened. Plan §1-§7 unchanged. CP-6 reached.

#### T17 — Adapt U.S. models and gpusim/Rust stack for GPU+Rust simulation — completed 2026-11-29

- **Owner pivot (2026-11-29):** Skip Speed HPC cluster on macOS; rebuild and adapt U.S. simulation tasks (`D-IMP-06` hourly pilot and `T10` retrofit scenarios) to run on the Rust (`_openubem_rust`) + `openubem.gpusim` stack (Google Colab NVIDIA CUDA T4/L4 via Google AI Ultra, plus native multi-threaded C++17 host backend on macOS/CPU).
- **Artifacts:**
  - Modified: `openubem/gpusim/backends/kernel/general_common.h` (hourly and zone annual cooling accumulation alongside heating; heating and zone temperature physics unchanged), `openubem/gpusim/backends/general_cuda.py` (`GeneralSimResult` optional `hourly_cooling_j`, `annual_cooling_kwh`, `zone_annual_cool_kwh` wired through all four CUDA kernels), `openubem/gpusim/general_model.py` (`GASEQUIPMENT` support, optional hourly `bldg_lights_w_hr`/`bldg_equip_w_hr`/`bldg_gas_equip_w_hr` arrays, `Flow/ExteriorWallArea` and `Flow/ExteriorArea` infiltration modes, `autocalculate`/`autosize` numeric fallback).
  - New: `openubem/gpusim/backends/general_host.py` (multi-threaded C++17 host backend sharing `general_common.h` with `-DGPUSIM_HOST`, strictly isolated to `openubem.gpusim.*`), `openubem/gpusim/us_adapter.py` (strips packaged/plant HVAC/DHW/refrigeration, inserts `HVACTemplate:Zone:IdealLoadsAirSystem` per zone wired to `HVACTEMPLATE:THERMOSTAT`, and applies text-level `lighting_led`, `thermostat_setback`, and `infiltration_airtightness` retrofits matching `openubem/data/scenarios/measures.json` without `geomeppy`), `scripts/gpusim/us_gpusim_runner.py` (`hourly-pilot` and `retrofit-scenarios` CLI dispatching to CUDA or host C++17 and computing electricity/gas/carbon via `hvac_cop_by_archetype.json` and `compute_gwp`, stamped `engine="gpusim_s2b_ideal_loads"` and `vintage="gpusim-adapted-2026-11-29"`), `scripts/colab/openubem_us_gpusim_colab.ipynb` (Colab GPU notebook with `nvidia-smi`/CuPy check, `maturin` Rust build, campaign execution, and mandatory `google.colab.runtime.unassign()` teardown), `tests/gpusim/test_us_gpusim_adaptation.py` (7 tests).
- **Smoke checks (local macOS Rust + C++17 host, outputs in `scratchpad/gpusim_us_smoke/`):**
  - `hourly-pilot --cells nyc_centre --max-buildings 10`: PASS (28.30 s, 10 buildings, 0 NaNs, finite non-zero heating/cooling/electricity/gas/carbon, 48 profile rows, peak hour 3903 = 21,839.37 kWh).
  - `retrofit-scenarios --cells nyc_centre --max-buildings 5 --scenario-cells baseline lighting infiltration`: PASS (10.84 s, 0 NaNs; baseline 35.6690 kWh/m2 / 12,766.10 t, `lighting` changed 3/5 buildings to 35.3016 kWh/m2 / 12,632.39 t = -1.03% / 133.71 t saved; `infiltration` changed 0/5 already compliant).
- **Test status:**
  - `clang++ -std=c++17 -fsyntax-only -x c++ -DGPUSIM_HOST openubem/gpusim/backends/kernel/general_common.h`: PASS (exit 0).
  - `.venv/bin/pytest tests/gpusim/test_us_gpusim_adaptation.py -v`: 7 passed, 0 failed (9.59 s).
  - `.venv/bin/pytest tests/gpusim/test_isolation.py tests/test_auto_dispatch.py -v`: 11 passed, 0 failed (1.41 s).
  - `ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0 .venv/bin/pytest tests/gpusim/test_m5_router_integration.py -q`: 7 passed, 0 failed (19.90 s).
  - `ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0 .venv/bin/pytest tests/paper/test_outputs_hourly_meters.py -q`: 4 passed, 0 failed (1.25 s); rest of `tests/paper` + `tests/test_auto_dispatch.py`: 108 passed, 1 skipped.
  - Broad `tests/gpusim` (excluding CUDA-only `test_windows_setup.py` and `test_stage_c_cuda.py`): 64 passed, 6 failed — 2 in `test_m5_router_integration.py` (fixed above with `ENERGYPLUS_PATH`), 3 CUDA/CuPy-only on macOS (`test_m6_solar_s1.py` x2, `test_m8_eu_neighbourhoods.py` x1), and 1 pre-existing Apple Silicon float64 tolerance failure in untouched `test_stage_b.py::test_stage_b_cpu_float64_equals_stage_a` (`2.879e-05 > 1e-9`). Zero regressions from T17 changes.
- **Notes:** All 12 U.S. Step-3 IDF archives (8,160 IDFs) exist locally and were read read-only (`docs/docs_VALIDATION/` untouched). Adopted EnergyPlus 154.10 kWh/m2 outputs are untouched. Only NYC's EPW exists locally (`scratchpad/t11cc_work/phaseC/fleet_pkg/weather/`); LA, Austin, and non-centre cell EPWs must be supplied in `--weather-dir` on Google Colab before launching the full 1,367-building hourly pilot and 56,973-case retrofit campaign. No git commit made. Plan §1-§7 unchanged.

#### T18 — Stage 1 U.S. hourly pilot completed, Stage 2 prep 20.5× optimization & mandatory progress indicators — 2026-11-29

- **Stage 1 (`hourly-pilot`) completed & verified locally:**
  - `openubem/outputs/comparisons/gpusim_us_pilot/us_gpusim_hourly_pilot_buildings.csv` (`433.2 KB`, `1,367` rows: `730` NYC, `413` Austin, `224` LA, `0` NaNs, `engine == "gpusim_s2b_ideal_loads"`).
  - `openubem/outputs/comparisons/gpusim_us_pilot/us_gpusim_hourly_profiles.csv` (`24.1 KB`, `144` rows, `0` NaNs).
- **Stage 2 `CURVE:*` bug fixed:** added `"CURVE:"` to `_STRIP_PREFIXES` in `openubem/gpusim/us_adapter.py` with regression test `test_us_adapter_strips_hvac_curve_objects`.
- **End-to-end preparation optimization & mandatory `%` progress indicators:**
  - Profiled full 4-phase U.S. pipeline (`N=20` / `N=50` `nyc_centre` buildings): reading (`5.1 ms/bldg`) and results (`0.2 ms/bldg`) were fast, while preparation took `144.6 ms/run` (`55%` in NumPy `np.cross`/`norm` overhead in `compile.py`, `0%` multi-thread speedup due to Python GIL under `ThreadPoolExecutor`, and up to `8×` full IDF re-compilation + re-shading across retrofit cells).
  - Modified: `openubem/gpusim/compile.py` (scalar 3D geometry math), `openubem/gpusim/general_model.py` (per-material glazing optics cache, zero-copy modal assignment, vectorized per-building `sunlit_u8` packing), `openubem/gpusim/dispatch.py` (fast `"cpu_rust"` shading short-circuit avoiding worker `torch` import), `scripts/gpusim/us_gpusim_runner.py` (spawn-safe persistent `ProcessPoolExecutor`, compile-once + in-memory retrofit sweep, flushed `%` progress + `progress.json` heartbeat), `scripts/colab/openubem_us_gpusim_colab.ipynb` (wired `--progress-mirror` to Drive).
  - New: `openubem/gpusim/retrofit_patch.py` (compile-once orthogonal array deltas for `M_LED`, `M_AIR`, `M_SETBACK` with `apply_scenario_patch_to_batch`), `openubem/gpusim/progress.py` (`ProgressTracker` emitting flushed `XX.X%`, elapsed, ETA, and atomic JSON heartbeat + optional Drive mirror).
  - Docs updated: `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md` (§4.1, §10) and `docs/docs_EXPLANATION/OpenUBEM_inputs_reference.md` (§5.2, §6) now document U.S. `gpusim` adaptation and mandate flushed percentage progress + `progress.json` heartbeats on every simulation run, including small ones.
- **Verification & benchmark:**
  - `.venv/bin/pytest tests/gpusim/test_us_gpusim_adaptation.py tests/gpusim/test_isolation.py tests/gpusim/test_compile.py tests/gpusim/test_m7_s2a_s3_s2b.py -q`: **21 passed** (18.49 s), including `test_retrofit_patch_matches_full_recompile` (bit-for-bit array & physics parity across all 8 cells) and `test_progress_tracker_emits_percent_and_heartbeat`.
  - Steady-state local benchmark (`100 nyc_centre buildings × 8 cells = 800 runs`): preparation dropped from `144.6 ms/run` to **`7.06 ms/run`** (**20.5× speedup**; `4.61 s` parallel compile+shade+deltas + `0.83 s` pack once + `0.205 s` patch all 7 cells).
  - CLI smoke test (`4 buildings × 8 cells = 32 runs`): passed (`0.0%` -> `100.0%`, valid `progress.json` and `us_gpusim_retrofit_carbon.csv`).
- **Handoff state (2026-11-29 23:13 +03:00):** Owner interrupted the old unoptimized Colab Pro+ T4 Stage 2 run (`KeyboardInterrupt`), `runtime.unassign()` ran cleanly (zero GPU drain), and Drive folder `15e4TCShIbyELPAiOwihbi1kBQG3sZV_4` is confirmed empty. Optimized local code has not yet been uploaded to Drive. Next session (on owner go-ahead) repacks `openubem_us_code.tar.gz` (`1Tw_y1OJi__-hUXUip7exEgheEs47jw5z`) + updates notebook (`1dDb4OkS6Q5iSfE-AzHyUS6ayx71JYrBi`), measures real end-to-end Colab T4 throughput on a small sample before quoting ETA, and runs the 20.5× faster Stage 2 with live Drive `progress.json` heartbeats. No git commit made.

#### T19 — Read the right file for every building, and refuse to run otherwise — completed 2026-12-22

- **Artifacts:**
  - `scripts/gpusim/us_gpusim_runner.py`: `--idf-root`, `--idf-source` (`case-list` default, `legacy-archive` for tests), fail-closed file resolution (lines 175-244), input gate (lines 504-683), `check-inputs` (lines 686-719), columns `idf_source`, `idf_sha256`, `idf_file`.
  - New `tests/gpusim/test_us_idf_source.py` (8 tests).
  - One entry in §13 of `docs/docs_EXPLANATION/OpenUBEM_debug_References.md`.
  - Gate outputs per run: `us_gpusim_input_gate_buildings.csv` (all buildings) and `us_gpusim_input_gate_exceptions.csv`.
- **Deviations / readings of the plan:**
  - The gate also runs with `legacy-archive`, because no skip path exists.
  - `--idf-root` is required except with `legacy-archive`.
  - "Duplicate" covers: a building twice in the selection, two different case-list files for one building, one file shared by two buildings.
  - `idf_sha256` and `idf_file` are only in per-building files (pilot buildings, gate). The pooled files (hourly profiles, retrofit carbon) carry `idf_source` only, joined with `|` when mixed. `retrofit-scenarios` has no per-building output apart from the gate CSV.
  - CP-7 sample: no Austin weather file on this Mac, so the New York file was copied under the Austin name in a temp folder. Lighting and equipment come from schedules; the gate values match the 2026-11 pilot (real Austin weather) within 0.00003 kWh/m2 on 30 of 30.
- **Test status:** `test_us_idf_source.py` 8 passed; `test_us_gpusim_adaptation.py` + `test_isolation.py` 13 passed.
- **CP-7 sample (old Step-3 archive, `austin_centre`, first 20 `base` and first 10 `open35` of the adopted table, population 30):** `base` 15 pass / 5 fail; `open35` 0 pass / 10 fail. Gate verdict FAIL on all 30 (50.0 %) and also on the 20 `base` alone (75.0 %, 99 % required). This proves the gate, not the corrected files, which are not on this Mac.
- **Notes:**
  - Base exceptions: two HighriseApartment at -97.8 % (the old file has one zone, multiplier 1), one SmallOffice equipment +58.7 %, two others up to +813.8 % on equipment. Cause on the corrected files is not checked (T20).
  - T20 needs the three Austin / Los Angeles / New York weather files where `check-inputs` runs (`--weather-dir`); only New York is here.
  - `scripts/colab/openubem_us_gpusim_colab.ipynb` still calls the runner without `--idf-root` and will now stop; to be updated with T21 (not in T19).
  - The process-pool path of the gate was exercised with an in-process stand-in only (`--workers 1` for real runs here).

#### T19b — Read the last 542 buildings, compare like with like, keep per-building results — completed 2026-12-22, pass line met after the manager's ruling (below)

- **Artifacts:**
  - `openubem/gpusim/us_adapter.py`: `GENERATOR:` / `ELECTRICLOADCENTER:` stripped; `ZONELIST` expanded per zone, raises on unknown zone or other user type (lines 47-59, 105-189). No kernel, physics or packing change.
  - `scripts/gpusim/us_gpusim_runner.py`: gate on end use `General` with `compiled_lift_`, `compiled_electric_cooking_` and `compiled_other_electric_eui_kwh_m2` columns (lines 538-710); `us_gpusim_retrofit_buildings.csv`, `.partial`, `--resume`, per-city `buildings_changed` (lines 1086-1467, 1514).
  - `tests/gpusim/test_us_idf_source.py` (lines 270-476, 7 new tests); three entries in `docs/docs_EXPLANATION/OpenUBEM_debug_References.md` §13.
- **[SUPERSEDED 2026-12-22 by the ruling below] Gate on all 8,139 buildings (corrected files, `gpusim-adapted-2026-11-29`, adopted table `paper_adopted_fleet_dhw-fix_per_building_2026-10-21.csv`):** FAIL, 8,010 pass (98.4 %, 99 % required). `base` 7,553 / 44 fail, `open35` 457 / 0, `open38` 0 / 85. No compile failure, no lighting exception. All 129 exceptions are equipment.
- **[RESOLVED 2026-12-22] CONFLICT, manager to decide:** T19b says "compare `equipment` on end-use `General` only" and "Measured ... the adopted `equipment_eui_kwh_m2` holds end-use `General` only; `Elevators` and `Cooking` are separate end uses." The files say otherwise. The adopted column also holds electric cooking and `Refrigeration` electric equipment:
  - 16 exceptions (3 `base`, 13 `open38`) have electric cooking only; `General + Cooking` matches 16 of 16 within 1 %.
  - 113 exceptions (41 `base`, 72 `open38`) have both; `General + Cooking + Refrigeration` matches 113 of 113 within 1 %.
  - `openubem/results/parser.py` docstring: "elec cooking in equipment".
  - The rule was left as written; no tolerance change.
- **Resume:** on 4 `nyc_urban` buildings (`base` 2, `open35` 2; 2 scenarios; CPU; 6 workers), a run killed after batch 1 of 2 and resumed gave the per-building file and the carbon file byte-identical to the uninterrupted run. Pooled values recomputed from the per-building file equal the carbon CSV (difference 0, 4 rows).
- **Deviations / readings of the plan:**
  - Third column `compiled_other_electric_eui_kwh_m2` (113 buildings with `Refrigeration` electric equipment, not named in T19b).
  - Gate compiles a building once more per extra end use; `general_model.py` unchanged.
  - `--resume` also refuses when weather files, measure settings, engine, vintage, device backend or shading differ. A sidecar `us_gpusim_retrofit_buildings.csv.partial.json` holds these and is removed at the end.
  - Per-building file also has a `population` column.
  - Without `--resume`, an existing partial file is overwritten.
- **Test status:** `test_us_idf_source.py` 15 passed; `test_us_gpusim_adaptation.py` 10; `test_isolation.py` 3; `test_compile.py` 4; `test_m7_s2a_s3_s2b.py` 4.
- **Notes:** `--resume` on Colab needs the output folder to survive the runtime; not handled here (T21). CUDA path of the per-building file not run.
- **Manager ruling and final gate (2026-12-22):** `equipment` is all electric equipment except lifts (`General`, electric `Cooking`, other electric such as `Refrigeration`); gas not compared; tolerance and 99 % line unchanged. T19b plan text corrected; debug-reference entry closed.
  - `check-inputs` on all 8,139 (corrected files, `gpusim-adapted-2026-11-29`, adopted table `paper_adopted_fleet_dhw-fix_per_building_2026-10-21.csv`): PASS, 8,139 of 8,139 (100 %), 0 exceptions. `base` 7,597 / 7,597, `open35` 457 / 457, `open38` 85 / 85. Worst difference 0.071 % on lighting and on equipment.
  - Code: `scripts/gpusim/us_gpusim_runner.py` lines 577, 585-586, 609-611; test `test_electric_cooking_counts_in_the_gate_and_lift_does_not` (`tests/gpusim/test_us_idf_source.py` from line 359).
  - Tests: `test_us_idf_source.py` 15 passed; `test_us_gpusim_adaptation.py` 10; `test_isolation.py` 3.

#### T20 — Files, gate and pilot comparison — completed 2026-12-23 (manager); gate PASS, comparison NOT good enough for savings (FINDING 301)
- **Gate:** 8,139 of 8,139 (T19b); again 200 of 200 on Colab for the sample.
- **Sample:** 200 buildings, 12 cells, 3 cities, Colab T4 (`backend=cuda`), engine `gpusim_s2b_ideal_loads`; session closed after the download. Fast / adopted EnergyPlus, kWh/m2, area-weighted: heating 30.2 / 31.7, cooling 20.4 / 19.0, lighting 25.3 / 25.3.
- **By type (heating; cooling):** SmallOffice 48.0 / 28.4; 22.8 / 18.4. MidriseApartment 19.9 / 21.2; 8.9 / 5.3. OpenUBEMUnknown 19.8 / 22.6; 26.4 / 16.3. MediumOffice 45.7 / 49.1; 27.8 / 18.0. LargeOffice 33.1 / 38.1; 19.1 / 21.8. Per building, median ratio: heating 1.21, cooling 1.44.
- **Why (FINDING 301), read in the 200 building files:** (1) the fast tool has no fresh air: all 200 files ask for 0.01 m3/s per person (`HVACTemplate:Zone:*`, `Flow/Person`), and `openubem/gpusim/us_adapter.py:211-228` replaces the zone template by ideal loads without it. (2) All 80 SmallOffice files hold a heat pump (rated COP 2.75, gas backup 0.84, off below -8 C); `scripts/gpusim/us_gpusim_runner.py:835-856` takes "Gas, 0.84" from `hvac_cop_by_archetype.json`. SmallOffice is 3,495 of 8,139 buildings, 6.2 % of floor area. The two errors pull in opposite directions: with the rated COP the SmallOffice heating would be 14.7, not 48.0, against 28.4. The close pooled total is therefore partly chance. (3) Not proven, likely: cooling is too high because the outside-air economizer of the files is also dropped.
- **Consequence:** a savings run would carry a wrong heating response in every building and a wrong fuel (so wrong carbon) in 43 % of them.

#### T21 — The full fast run — NOT RUN (manager decision, 2026-12-23)
- **Reason 1, accuracy:** FINDING 301.
- **Reason 2, time (measured):** 832 s for 200 buildings x 1 scenario on a T4, so about 75 h for 8,139 x 8. Each building is one GPU thread, and every day waits for the largest building (221 zones).
- **Same sample on the Mac processor (`--device cpu --workers 8`, lowest priority, other jobs running):** 426 s, half the T4 time, so about 39 h for the full run at that pace. Here too one core waits for the largest building at the end. Processor and T4 results are not identical: pooled heating load +0.04 %, pooled cooling load +0.79 %; 10 of 200 buildings differ by more than 1 % on cooling and 9 on heating, worst cooling 48 %. Cause not looked at; check it before any use of the fast tool.
- **Better route, already prepared (T16, D-IMP-07 a):** 56,973 EnergyPlus cases on Speed. The same 8,139 buildings took 42 s each on average (`sacct` job 1315099, 8,139 completed, longest 5,390 s): 56,973 x 42 / 32 = 74,800 s, about 21 h with 32 at a time, less if unchanged cases are skipped, more when other projects use the 32 places. ~~Waits for the owner's go (CP-6); nothing submitted.~~ **Superseded 2026-12-23: owner chose Google Cloud instead of Speed; see T10 below.**
- **If the fast tool is wanted later:** first add fresh air, the economizer and the heat pump read from each building file, then compare savings (not only totals) with a small EnergyPlus set.

#### T10 — Savings run on the adopted baseline — PAUSED 2026-12-24 10:22 UTC (checkpointed locally; moving to Colab CLI)

- **Owner's go (CP-6, savings run only):** 2026-12-23 (Google Cloud run with roof-sun fix, 65,112 cases = 8,139 × [baseline + 7 measures]). On 2026-12-24 the owner stopped cloud computation to move both the remaining U.S. cases and the EU 8-city correction run to **Colab CLI (CPU High-RAM, real EnergyPlus 23.1)** once currently occupied Colab sessions free up. The hourly run (T08) still needs its own yes.
- **2026-12-24 checkpoint (SHA-256 verified locally under `~/openubem_us_savings_run_2026-12-23/colab_handoff_2026-12-24/`):** `us_checkpoint_2026-12-24.tgz` (3.4 MB, 36,073 output files), `idfs.tar.zst` (46 MB), `b.tgz` (2.1 MB), `tools/full.csv` (16 MB). **9,876 / 65,112 (15.2 % by count)** — **9,870 unique ok** (1,658 unchanged skips), **6 unique failed** (7 rows across 5 stems: `way_472961043` x2, `way_472961091`, `way_472961092`, `way_472961093`, `way_99868622` x2). Size-scaled progress: **152.15M / 222.97M m² floor area (68.2 %)**; **335.1 done worker-h / ~763.7 total (43.9 % compute)**; **428.6–440.6 cloud-worker-h remaining** (`55,236` cases left).
- **Cloud status (2026-12-24 10:22 UTC):** VM `openubem-savings` `TERMINATED` (25.04 VM hours total, compute `$0/h`; ~`$15–$19` estimated spend so far incl. ~`$1` from a duplicate Cloud Scheduler trigger `openubem-auto-restart-job` that was deleted along with 153 duplicate workflow executions). Active workflows `0`, scheduler jobs `0`. 100 GB disk still parked (~`$0.33/day`) until deleted.
- **Roof-sun default flipped ON locally (2026-12-24, uncommitted, Step 7):** `_roof_sun_fix_enabled()` defaults to `"1"` in `openubem/idf/surfaces.py` (opt-out `"0"`/`"false"`/`"off"`); `tests/test_surfaces.py::TestRoofSun` 21 passed. `FINDING 302` stays open until U.S. + EU runs finish.
- **Earlier 2026-12-23 pre-roof-fix run record:** started 09:51 UTC on `c2d-standard-32` Spot (56,973 cases, roofs without sun); stopped at 2,326 / 56,973 and superseded by the roof-sun run (do not use its numbers). Machine test (186/186 rc 0, 46/46 baselines equal to adopted totals, pooled diff −3.2e-10, max 1.1e-08) remains valid.
- **Local Mac note (2026-12-24):** EnergyPlus thermal simulation is NOT ported to Rust (only the optional 3D wall builder was, currently OFF). Apple M2 Pro (8P + 4E cores, 16 GB RAM) runs `x86_64` EnergyPlus 23.1 under Rosetta 2 (~4–5+ days non-stop for remaining U.S. alone, ~10–14+ days for U.S. + EU).
- **Still to do:** wait for Colab CLI CPU High-RAM slot(s), resume remaining 55,236 U.S. cases from `us_checkpoint_2026-12-24.tgz` (sync checkpoints regularly), verify with `check.py`, resolve failed stems, run baseline/DHW/`retrofit_carbon.py`, audit, update published numbers, run Step 8 EU 8-city bundle (`5,887` homes, packed locally), delete parked cloud VM/disk/workflow. Steps are in the manager prompt.

#### T22 — European runner that reads the packed files — completed 2026-12-24

**Artifacts**
- `scripts/gpusim/eu_gpusim_runner.py` (new): options as listed in T22; writes `res.csv`, `zones.csv`, `run.json`, `progress.json`.
- `tests/gpusim/test_eu_gpusim_runner.py` (new, 15 tests, synthetic one-zone homes).
- `openubem/gpusim/schedules.py` (path lookup only): a relative path such as `../../schedules/<stem>/x.csv` is now looked up under the search folders before the file-name fallback.

**CP-9 result.** Population: the 160 homes of `tools/eus/res.csv` (version `sun`, rc 0, 20 per city), bundle `eu_full_bundle.tar.gz` (sha256 `38db7986…`), timestep 12. Engine: `openubem.gpusim` general kernel, ideal loads, CPU host path on the Mac. Reference: EnergyPlus annual heating from the same file (`heat_kwh` with roof sun; `heat_pub` x area without). Error = engine / EnergyPlus - 1. "Worst" = largest absolute error. All 160 ran, 0 failed, both ways.

| City | Homes | Pooled, no sun | Median abs, no sun | Worst, no sun | Pooled, sun | Median abs, sun | Worst, sun | Roof change EnergyPlus | Roof change engine |
|---|---|---|---|---|---|---|---|---|---|
| AM-EVN-NORNORK | 20 | -3.50 % | 2.50 % | -8.7 % | -3.68 % | 2.64 % | -8.9 % | -4.64 % | -4.83 % |
| AT-VIE-RUDOLFSHEIM | 20 | -1.85 % | 1.58 % | -4.7 % | -1.92 % | 1.66 % | -4.7 % | -7.74 % | -7.81 % |
| CA-MTL-PLATEAU | 20 | -4.21 % | 4.22 % | -5.7 % | -4.92 % | 5.04 % | -6.8 % | -2.59 % | -3.32 % |
| ES-MAD-BERRUGUETE | 20 | -2.70 % | 2.58 % | -10.8 % | -2.75 % | 2.62 % | -10.6 % | -10.75 % | -10.80 % |
| FI-HEL-KALLIO | 20 | -3.43 % | 3.33 % | -6.0 % | -3.64 % | 3.59 % | -6.0 % | -0.75 % | -0.96 % |
| FR-LYO-HAUTCOEURPENTES | 20 | -1.44 % | 1.67 % | -3.5 % | -1.52 % | 1.74 % | -3.8 % | -5.14 % | -5.21 % |
| GB-LDN-STDUNSTANS | 20 | -0.46 % | 0.52 % | -1.9 % | -0.59 % | 0.29 % | -2.0 % | -4.11 % | -4.22 % |
| HU-BUD-ERZSEBETVAROS | 20 | -8.37 % | 6.79 % | -12.7 % | -9.17 % | 7.78 % | -13.3 % | -4.00 % | -4.84 % |
| All | 160 | -3.68 % | 2.73 % | -12.7 % | -3.96 % | 2.91 % | -13.3 % | -4.00 % | -4.28 % |

The 160-home figures are weaker than the 24-home sample in Part G (that sample took files under 1.5 MB); Budapest is the largest gap.

**Deviations**
- Ran on the Mac with `uv run --no-sync python` (task instruction), not `.venv\Scripts\python.exe`.
- The roof rule is copied into the runner (the driver lives outside the repo, so the workstation cannot import it).
- `--names` takes names or one file with a name per line. `--workers` sets compile processes and CPU kernel threads.
- Batch limits: CPU 16 homes or 1 GB; CUDA 256 homes or 60 % of free GPU memory (at most 4 GB). A batch that hits a memory or value error is split; a single home that still fails is listed with its reason.
- `--resume` refuses a changed home list, `cases.csv`, roof option, engine or backend, and tries failed homes again.
- `res.csv` names the engine but carries no error figure; a published table must add it (Part G rule).

**Test status**
- New file: 15 passed (resume equals uninterrupted run, failed home listed, schedule lookup, process pool, batch split, memory estimate, CUDA budget with a stand-in for CuPy).
- 160 homes: rerun with the final code gave the same heating values as the first run; the 24 homes of the manager's throwaway script match to 6e-11; zone rows add up to each home's total.
- Run time, 160 homes, Apple M2 Pro, four parts side by side, 8 threads: 165 s with roof sun, 153 s without (first run, before the batch size was lowered: 145 s and 144 s). A one-core `test_stage_b.py` process not started by this task was running during the rerun.
- Other `tests/gpusim` files: 82 passed, 8 failed, 1 not collected. Seven failures and the uncollected file need CuPy, a CUDA card or EnergyPlus. The eighth, `test_stage_b_cpu_float64_equals_stage_a` (annual difference 2.879e-05 against a 1e-9 limit), gives the same value with the old `schedules.py`, so it predates this task.

**Notes**
- **CUDA was NOT run** (no card on this Mac), and nothing was tried on Windows. The 4 GB card case is untested on hardware.
- The full 5,887 homes were not run. All 5,887 files have timestep 12 and no zone multiplier, zone list or zone group.
- Importing the helpers from `us_gpusim_runner.py` prints an "EnergyPlus 23.1 IDD not found" warning at start and once per compile process; the runner reads files with its own parser.

#### T24 — Fresh air and economizer for the U.S. files — completed 2026-12-24

**Artifacts**
- Patch against the working-copy baseline: `/private/tmp/claude-501/s/033627742012/scratchpad/t24.patch` (applied to the repo by the manager on 2026-12-24).
- `openubem/gpusim/us_adapter.py`: reads every `HVACTemplate:Zone:*` (Unitary, VAV, PTAC, PTHP, WaterToAirHeatPump, FanCoil) and its system; emits one `OpenUBEM:ZoneOutdoorAir` object per zone that has outdoor air, an economizer or an availability schedule.
- `openubem/gpusim/general_model.py`: design people, outdoor-air methods (Flow/Person, Flow/Area, Flow/Zone, Sum, Maximum, DetailedSpecification), fan and availability schedules, sizing of design supply flow, coil-load outputs.
- `openubem/gpusim/backends/kernel/general_common.h` (`gen_zone_sys_step`, used by both the building and the zone path), `general_host.py`, `general_cuda.py`. `compile.py` not changed.
- `tests/gpusim/test_us_fresh_air.py` (new, 23 tests).
- New result fields: hourly and per-zone coil heating, coil cooling (latent included), latent; design and peak supply flow. `hourly_heating_j` / `hourly_cooling_j` remain room loads.

**Rules followed, with sources (EnergyPlus 23.1 documentation and IDD in `/Applications/EnergyPlus-23-1-0`)**
- Blank supply-fan operating mode = cycling fan (Input Output Reference, HVACTemplate systems); `ExpandObjects` shows `HVACTemplate-Always 0` for Unitary, HeatPump, PTAC, WaterToAirHeatPump; FanCoil defaults to ConstantFanVariableFlow.
- Outdoor air = minimum fraction of design flow × current mixed flow; the minimum flow is enforced only for continuous-flow systems (Engineering Reference eq. 16.102–16.108).
- VAV minimum outdoor air defaults to ProportionalMinimum (Input Output Reference, Controller:OutdoorAir); fraction taken at system level.
- Design people, not the occupancy schedule, for Flow/Person (Input Output Reference, demand control "None"). Standard air density at 20 °C for volume to mass.
- Design supply flow = peak room load of an annual pass without outdoor air (the files size on `SizingPeriod:WeatherFileDays`, sizing factors 1).
- Saturation pressure: ASHRAE Fundamentals ch. 1 (Hyland–Wexler). No fitted factors.

**Deviations**
- Autosizing needs a sizing pass, so buildings with systems are simulated twice (24 buildings: 43.9 s against 21.9 s, one thread, compile included).
- For constant-fan systems (VAV, fan coil) the outdoor air sits in the zone balance; room load = total minus the outdoor-air part.
- Latent: air leaves an active cooling coil no wetter than saturation at the design supply temperature. No coil bypass factor or sensible heat ratio (T25), so latent is on the low side.
- The economizer acts only when the room has a cooling load, VAV included (as tasked).
- One local EnergyPlus run (one building, `way_1004593677`) to check the outdoor-air rule.

**Test status**
- 100 passed, 3 failed of 103 (13 gpusim test files). The 3 failures need a CUDA card and failed the same way before the change. The 32 baseline tests pass; `test_m8_eu_neighbourhoods.py` 2 pass, 1 is one of the 3.
- No fresh air: byte-identical to the baseline (9 U.S. development buildings, 2 European inputs; adapted text differs only by the new objects).
- Hand calculations: heating for unitary, fan coil and VAV; autosized flow; economizer at 5, 18, 30 °C; latent; schedule off; six outdoor-air methods.
- All development baseline files (928 rows) adapt without error.
- CUDA not run. The CUDA kernels were emulated on the processor: building-parallel matches the host path; zone-parallel matches it on single-zone buildings.

**Notes**
- EnergyPlus check, SmallOffice heat pump, 295 m2, Austin area, roofs exposed (EnergyPlus / engine): design flow 1.389 / 1.358 m3/s; minimum outdoor air 0.1588 / 0.159 m3/s; coil heating 27.2 / 24.7; coil cooling 118.1 / 123.0; latent 19.1 / 15.7; room heating 26.0 / 23.7; room cooling 96.9 / 115.2 kWh/m2. The room-cooling gap is there without fresh air too.
- 24 development buildings, baseline cell, area-weighted kWh/m2. Coil loads are heat; EnergyPlus columns are energy bought, so they are information only (fuel is T25).

| Type | n | Heating before → after | EnergyPlus | Cooling before → after | EnergyPlus |
|---|---|---|---|---|---|
| SmallOffice | 11 | 23.5 → 24.2 | 14.0 | 111.2 → 104.2 | 19.9 |
| MidriseApartment | 7 | 4.2 → 4.4 | 5.8 | 48.7 → 44.6 | 8.7 |
| MediumOffice | 2 | 32.0 → 37.2 | 43.1 | 71.0 → 75.8 | 18.6 |
| OpenUBEMUnknown | 1 | 5.9 → 7.8 | 8.3 | 103.2 → 86.5 | 25.1 |
| RetailStandalone | 1 | 21.8 → 21.9 | 26.2 | 183.9 → 183.6 | 43.3 |
| QuickServiceRestaurant | 1 | 11.2 → 11.6 | 13.2 | 424.5 → 481.7 | 127.5 |
| Warehouse | 1 | 1.9 → 1.9 | 1.8 | 37.2 → 37.8 | 0.0 |
| All | 24 | 13.0 → 14.2 | 14.5 | 90.7 → 91.6 | 20.4 |

- Fan coil, PTAC, water-to-air heat pump and VAV were each run on one building (finite results), not compared with EnergyPlus coil loads.
- Not covered: fan heat; VAV reheat of the minimum flow and supply-temperature reset (T26); coil capacity and performance (T25); demand-controlled ventilation, heat recovery, other economizer types, humidity control, dedicated outdoor air, air distribution effectiveness, night cycle other than StayOff, other zone templates (all refused with an error where a file asks for them).
- Memory: about 175 KB more per zone when a batch has systems (T28 batch sizing).
- Found, not fixed, present before this task: the zone-parallel CUDA path (the one `us_gpusim_runner.py` uses) reads neighbour-zone surface temperatures without keeping zones in step. In the emulation a 3-zone building differed by -33 % heating from the processor, identically before and after the change. The emulation runs zones one after another, which likely exaggerates it; on a real T4 (T20) 10 of 200 buildings differed by more than 1 %. Needs its own task before T28.

#### T24b — Keep zones in step on the graphics card — completed 2026-12-24
**Artifacts**
- `general_common.h`: `gen_step_zone` split into begin / save / sweep / end phases; wrong comment removed.
- `general_cuda.py`: one `gen_zone_block_kernel` replaces the two zone kernels. A building's zones share a block (max 256 threads) and wait at barriers each solver round. Stop decision, warm-up and hourly sums are per building, as on the processor path. Result assembly is now shared with the building path.
- `tests/gpusim/test_zone_parallel_order.py`: card-free emulator (CUDA source built as C++20, threads as coroutines) plus 2 tests. Patch: `scratchpad/t24b.patch`.

**Deviations (manager to confirm)**
- §6 T24b "neighbours' values of the previous step only" conflicts with its own test "equal to `run_general_host`". The processor path reads the neighbour's value of the current solver round (`general_common.h`, "Update interzone Surface outside temps", and `to = t_surf_in[p]` in step 5).
- A previous-step-only variant of the processor path differed from it by up to 0.33 % a year and 11 % of peak in one hour (8 buildings). So the patch uses round-by-round lockstep, not a previous-step buffer.
- No per-step launches and no buffer swap. All batches keep whole-day launches.

**Test status**
- New test: 2 pass (under 3 s). Zone orders forward / backward / shuffled: bit-identical. Against processor: annual 3e-6 (limit 2e-5), hour 1.7e-5 of peak (limit 1e-4).
- New test on the T24 code: 2 fail; orders differ in 358 of 26,280 hourly heating values (max 817,084 J); cooling 32–43 % low, heating 4–16 % high against processor.
- Full year, 4 US (development half) + 4 EU multi-zone buildings, emulated. Old zone path against processor: heating −0.3 % to +19.1 %, cooling −5.4 % to −18.5 %. New: annual within 0.001 %, single hours up to 0.48 % of peak (coil cooling).
- Scratch copy with matching T^4 multiplication order and no fused maths: card path bit-identical to processor, full year, all 8.
- One-zone boxes (Case 600, 2 variants), full year: old and new bit-identical.
- Processor path before/after: byte-identical on the 8. Building-parallel kernels: source unchanged.
- fresh_air 23, idf_source 15, us_adaptation 10, m7 4, isolation 3 pass. m8: 2 pass, 1 fails (no `cupy`); that card test passes on the emulator.

**Notes**
- Launches per year: 368 per pass (365 run days + 3 warm-up); 735 measured for a US batch that sizes systems.
- Not checked: real card (CuPy compile, speed, Windows launch time limit, 256-thread block), the test on Windows/Linux. Do at T28.
- Earlier card runs through the zone path (M8, T20, T21) are suspect; their card numbers should be re-run.
- Found, not fixed: no runner checks that weather steps/hour equals the building's. A mismatch reads past the weather arrays with no error (same input gave 0 to 2,438 kWh). Suggested debug-reference entry (docs are read-only in this copy): "**Processor/card heating changes between identical runs, sometimes 0** — weather loaded at a different steps-per-hour than the IDF `Timestep`. Fix: [OPEN] add a check in `run_general_host` / `run_general_cuda`."
- **Manager audit 2026-12-24: pass, lockstep deviation accepted.** Only the 3 planned files changed; applied to the repo. New test passes on the new code (40 passed with T22/T24 tests) and fails on the T24 code (2 failed). Other engine tests 59 passed, 1 failed (needs a card). 40 European homes re-run on the processor: every result field identical. Real card still to be tested (T28).

#### T25a — Room cooling check for the U.S. files — completed 2026-12-24

**Artifacts**
- `S/t25a.patch` (vs ba60784): EnergyPlus window angular data (13 U.S. glazings, `physics/glazing.py`), water-heater tank loss to its zone, gross wall area for infiltration per wall area, no cooling for a `None` cooling coil, error on steps-per-hour mismatch, `tests/gpusim/test_us_room_load.py`.
- Reference only, NOT in the patch: `S/t25a/full_reference.diff` (also has EnergyPlus-rule self-shading, horizon-band shading, rain).

**Small office, kWh/m2 a year** (E+ / before / patch / patch + rain + self-shading)

| term | E+ | before | patch | combined |
|---|---|---|---|---|
| room cooling | 96.87 | 115.21 | 118.80 | 97.97 |
| room heating | 26.04 | 23.69 | 24.45 | 26.22 |
| surfaces to air | 35.46 | 57.07 | 58.82 | 36.18 |
| transmitted solar | 34.03 | 42.44 | 40.80 | 34.78 |
| infiltration | -2.82 | -1.62 | -2.81 | -2.82 |

Radiant gains 27.93/27.94 and convective 36.07/36.09 already matched; tank loss (2.5) was missing. Combined face temperatures match within about 0.2 K.

**Cause sizes**
- Rain not applied: -13.5 (EnergyPlus rule); other worker's switch -16.9.
- Own-wall sun and sky shading: -6.9 after rain; -7.8 alone.
- Window curves +1.9 to +3.4; tank loss +1.1; gross wall area +0.2.

**For the rain/shading patch (measured)**
- Two-sided self-shading with roofs (current switch) gives 76.7, both switches 65.2: U.S. walls are wound inward. EnergyPlus rule: walls only, shading only from the side the normal points to.
- Horizon band needs its own sky ratio; worth 4.8 once own walls cast.
- Engine rain flag: 11,264 wet steps, E+ about 8,214. Recorded depth decides (0.8 mm), else weather codes; gives 8,161. Affects Europe too.

**30 development buildings** (19 archetypes, 3 cities; before / patch / combined)
- Room cooling, area mean: 90.8 / 91.3 / 70.9.
- Coil cooling over key cooling electricity, pooled: 3.29 / 3.33 / 2.72; median 3.61 / 3.81 / 3.07.
- The key holds electricity, not room loads: it cannot say which is right.

**Deviations (manager to confirm)**
- 4 of 4 EnergyPlus runs used. Run 4 (about 9 s) overlapped another worker's EnergyPlus run: rule breach.
- `OpenUBEM:SolarMethod` (emitted when the file has glazing) switches the glazing data, so Europe is unchanged. An unlisted glazing now raises.
- Tank assumed at setpoint.

**Test status**
- Zone-order, fresh-air, new tests: 32 passed.
- All gpusim: 8 fail, all also fail on ba60784 (no card, no E+ path, fixtures); `test_windows_setup` not collected (no cupy).
- Europe, 6 homes, `--device cpu`: identical.
- Fake card vs processor, 3 U.S. buildings: identical by building; zone-parallel within 5e-5. No real card.

**Notes**
- Second check, small LA warehouse (combined): heating 6.51 vs 6.48, cooling 0 vs 0. Patch alone: heating 7.46.
- Owner: U.S. walls face inward in all 928 development files, so EnergyPlus itself puts sun on the wrong side.
- Open: beam sun 2-6 % high; refrigeration and zone ventilation not modelled properly; warehouse design flow 15 % above E+ (T25b).
- **Manager audit 2026-12-24: pass, merged.** The patch holds only planned files and applies cleanly. In the repo the room-load, fresh-air and zone-order tests pass (32). Full engine test set in the worker's copy: all four parts finished, only the known failures (8). 40-home European rerun in the repo: home and zone tables byte-identical to the run before the merge. All three deviations accepted.
- **U.S. walls face inward (FINDING 303, `[OPEN]`):** manager count 8 of 8 reference files and 40 of 40 sampled published files. 60 further development buildings: 3,245 of 3,487 outdoor walls inward, all 3,487 outward after the repair. EnergyPlus test on these 60 started 2026-12-24 (66 runs with 6 unchanged controls); owner decision after it.

#### T23 — Step A, cause of the European heating gap — completed 2026-12-24 (step C running)

- Cause: the engine ignores rain on outdoor surfaces and does not let a building shade itself.
- EnergyPlus check, 8 homes, 32 of 32 cases completed (48 further planned cases not run): engine today −2.0 to −12.4 %; with rain and self-shading +0.3 to −3.0 %; both effects switched off in EnergyPlus, engine +0.3 to +2.2 %.
- 160 homes, engine only: −3.96 % now, −0.87 % with both, 137 homes within 2 %.
- Left over: the rain effect in Budapest stays slightly too small.
- Rules for step C, from the T25a and T23 checks: one-sided shading by wall normal; own ratio for the horizon sky band; wet when recorded rain depth is at least 0.8 mm, weather codes only when no depth is recorded (about 8,200 wet steps instead of 11,264).

#### T23 step C, T28 (European part), T25b, T26a, T26b — merged 2026-12-24 (manager audit after the Gemini shift)

- **Merge:** the five patches stack cleanly on the T25a state; repo files equal to that base before the copy, equal to the audited copy after it. Only planned files.
- **CP-9, European accuracy, recomputed by the manager on the combined code:** the 160 answer-key homes (`tools/eus/res.csv`, version `sun`), 160 finished, 0 failed: pooled heating +0.24 %, median home error 0.27 %, worst 4.2 %, 156 within 2 %. Cities: AM-EVN +1.43, AT-VIE −0.26, CA-MTL +0.25, ES-MAD +0.19, FI-HEL +0.14, FR-LYO +0.01, GB-LDN +0.66, HU-BUD +0.17 %. Equal to the builder's run within 8e-11. **Pass on the Mac processor path; no real NVIDIA card and no Windows machine tested.**
- **Start-package references remade on the merged code:** `windows_check_reference.json` (9 homes, sha256 `e2136c85…`), `windows_sample160_reference.csv` (sha256 `18d6d7ad…`). The package's `--sample 160` is a different set of homes from the 160 answer-key homes (1 home in common), so it checks the installation, not the accuracy.
- **Full `tests/gpusim`, five parts, in the combined copy:** only the 8 known failures, plus one new one: `test_us_systems.py::test_fixtures_under_one_mb` counted the fixtures of T26a too. Changed to count its own files only (limit unchanged); passes. In the repo after the merge: 124 passed (new and touched test files).
- **Manager edits to delivered code:** the test scope above, and one comment line removed from `general_common.h`.
- **Partial, carried on:** T25b (10-minute heat-pump gas, fan correlation, 1-hour sizing window) to T25c; T26a (`way_241862139` boiler and hot-water pump over 2 %, test limit 3 % for that building; `relation_3263310` supply temperature; 4 buildings without 10-minute check) to T26c. These modules are not connected to the engine yet.
- **Not in git:** `tests/gpusim/fixtures/us_vav_samples.npz` (ignored by the `*.npz` rule). `test_us_vav.py` needs it; it is on the Mac and in the lasting copy.
- **Wall test (FINDING 303):** 60 development buildings, baseline, 45 zones or fewer: total +3.23 %, cooling +10.30 %, fans +16.76 %, heating −1.09 %. Owner decision 2026-12-24: turn the walls outward before the full U.S. run.

#### U.S. outdoor wall fix in the model builder (FINDING 303) — completed 2026-12-24

- **Artifacts:** `openubem/idf/builder.py`, `tests/test_us_wall_orientation.py`. Switch `OPENUBEM_WALL_ORIENTATION_FIX`, on by default; off gives the old files byte for byte (builder's check, 5 cases).
- **Test status:** in the repo, 10 passed (new) and 8 passed (European orientation). Worker's run of the 20 other builder test files: 308 passed, 74 skipped, 3 failed; the same 3 fail with the switch off (`test_fresh_run_matches_golden_per_archetype_per_end_use`, `test_results_dir_resolves_correctly`, `test_dsm_equals_height_inside_footprint_and_dem_outside`). `ENERGYPLUS_PATH` must point to 23.1.
- **Not done:** repair of the 8,823 existing U.S. files (after CP-10).
- 🔴 **New fault, FINDING 304 `[OPEN]`:** in 139 of 928 development files (18.9 % of floor area) the walls between core and perimeter rooms are outdoor walls with sun and windows. Not repaired by this fix. Owner decision needed before the full U.S. run; T27 on the unchanged files is not affected.
- **Branch `gpu-runs`:** small copy of the engine, start scripts and tests for the workstation (about 10 MB; no outputs, docs, data). Refresh it from this branch after each merge.

#### T25c/T25d — single-zone systems in the engine, water-use room heat — audited and merged 2026-12-24
- **Artifacts:** `us_single_zone.h`, `general_common.h`, `general_host.py`, `general_cuda.py`, `general_model.py`, `us_adapter.py`, `shading.py`, `us_gpusim_runner.py`, new tests `test_us_single_zone_kernel.py`, `test_us_zone_water.py`.
- **200 development buildings, pooled, raw files (roof `NoSun`):** heating +1.6 %, cooling -6.3 % (fails), fans -1.9 %, total -0.6 %.
- **Cause of the cooling gap (FINDING 305):** the key was made with outdoor roofs exposed at run time (`roof_driver.py`); the engine read raw files. Same 200 with exposed roofs: heating +0.4 %, cooling -2.8 %, fans +2.1 %, total -0.1 %, median building total error 0.6 %, 1 building above 5 % (`way_1215099171`, -5.2 %).
- **Open:** midrise apartments heating +9.0 %, fans +5.0 % (n=60); quick-service restaurants cooling -6.5 % (n=9). Runner does not expose roofs by itself yet (T25e, running). Earlier U.S. comparisons on raw files (T25a to T25d) carry the same roof difference.
- **Deviations:** the patch would have put back older `windows_*reference*` files; left out by the manager.
- **Test status:** all `tests/gpusim` on the merged copy: 8 known failures only; `test_windows_setup.py` needs `cupy` and cannot run on the Mac. 160 European homes: `res.csv` and `zones.csv` byte-identical. No real card run.

#### T26d — water heat pump, fan coil, PTAC, open loop — audited and merged 2026-12-24
- **Artifacts:** `us_other_systems.py`, `test_us_other_systems.py`, 3 fixtures (0.5 MB). Not connected to the engine yet (after T26c).
- **Result (worker's 5 EnergyPlus runs, development only):** all three types within the pass lines. Largest open term: water heat pump electric backup 0.54 against 0.34 kWh/m2 in New York.
- **Notes:** the worker's Los Angeles reruns differ from the key by up to about 6 %; the roof difference of FINDING 305 is the likely cause, not checked. Tower fan energy not computed.

#### FINDING 304 — walls between core and perimeter rooms, builder and file repair — audited and merged 2026-12-24
- **Artifacts:** `openubem/idf/interior_walls.py` (new: `pair_interior_walls`, `repair_idf_file`), `builder.py` (switch `OPENUBEM_INTERIOR_WALL_FIX`, default on), `tests/test_us_interior_walls.py`.
- **Cause:** clockwise footprints; the core ring is always counterclockwise, the perimeter wedges follow the footprint, so geomeppy never pairs the shared walls.
- **Count corrected:** 214 of 928 development buildings (27.1 % of floor area), not 139; the first count read another copy of the file for 133 buildings.
- **File repair, development files:** 16,244 walls paired, 16,244 windows removed. Manager probe on the 214 repaired files: 289 faulty walls left in 24 buildings, 0.73 % of outdoor wall area (292 by the worker's count).
- **Energy, EnergyPlus 23.1, 29 affected buildings (smallest files, recomputed from SQL, 174 values, 0 mismatches), floor-area pooled:** inside walls only: total -15.3 %, heating -53.2 %, cooling -14.0 %, fans -18.5 %. With outward walls too: total -13.8 %, heating -53.5 %, cooling -9.9 %, fans -14.0 %. Rough figure for the whole development baseline, not simulated: total about -4 %, heating about -30 %.
- **Test status:** 6 new tests pass; the 20 builder test files show the same 3 failures as before.
- **Not done:** repair of the 8,823 U.S. files (after CP-10); the 24 buildings with left-over walls; no published result regenerated. T27/CP-10 stays on the unchanged files.

#### T25e — roof sun in the runner, midrise heating — audited and merged 2026-12-24
- **Artifacts:** `us_gpusim_runner.py` (roof step on by default, `--no-expose-roofs`), `general_model.py`, `general_common.h`, `general_host.py`, `general_cuda.py`, new tests `test_us_roof_exposure.py`, `test_us_sizing_and_people.py`.
- **Causes fixed:** the sizing pass used the wrong weekdays; people heat used a fixed 0.6 sensible share where EnergyPlus `autocalculate` depends on zone air temperature.
- **200 development buildings, manager rescored:** heating -1.3 %, cooling -3.0 %, fans +0.8 %, total -0.3 %, median 0.3 %. Midrise (60): heating +2.4 %, fans +0.6 %, cooling -3.0 %.
- **Open:** the people-heat constants were written from memory and match one EnergyPlus run (0.2 %); not found by search in our copy of the Engineering Reference, source line still to be cited. Quick-service restaurant cooling -6.8 % (n=9). One supermarket heating -53 %. PEOPLE with a numeric sensible fraction still use 0.6.
- **Test status:** 8 known failures only; 160 European homes byte-identical. Card path not run yet for this change.
- **Resources, owner 2026-12-24 evening:** Colab and Speed NVIDIA cards allowed for this work (replaces the earlier "not used" ruling). Account limit on Speed: 4 cards in total, shared with the other projects.
- **Held-out rule slip (T25e, 2026-12-24, reported by the worker):** one command read all U.S. input files with `cat`, held-out ones included, to count people settings. By the worker's report it printed no building content, names or counts, returned nothing for the U.S. files, and nothing from it was used. No held-out result or score was opened. The manager repeated the count on development files only.

#### T26c, T26e, T26f: large-building systems, water heat pump, cooling-plant start rule, completed 2026-12-24 (pass lines partly missed)
- **Merged:** `t26c.patch`, `t26f.patch`, `t26e.patch` joined; one call in `us_other.h` adapted by the manager to the new coil function (tolerance 0 for fan coils, as before). Test data file `us_vav_samples.npz` added to git: it was ignored, so the tests failed in a clean copy.
- **60 large development buildings, manager rescored:** heating -3.3 %, cooling -5.7 % (FAIL), fans -0.5 %, pumps -8.9 % (FAIL), total +0.1 %. Before T26f: cooling -9.0 %, pumps -13.7 %. Median total 0.5 %, worst 4.2 %.
- **Water heat pump (builder numbers, 17 buildings):** pass. Fan coil (8) and PTAC (1) miss a line and stay switched off.
- **Remaining cause:** no moisture from people and equipment in the room balance (FINDING 307). Task T26g.
- **Test status on the joined copy:** 27 + 41 + 62 + 70 passed, 0 failed. Slow known-failure files (`test_m5`, `test_m6`, `test_m8`, `test_stage_*`) not repeated on it. 160 European homes: byte-identical.
- **Real card (Colab L4, code `45ce9d2cd`):** 160 European homes, pooled heating -0.0001 % against the processor; 200 U.S. buildings, largest total difference 0.005 kWh/m2. 5 card tests failed at `general_cuda.py:1142`, not yet explained. Time for the 160 homes: 1,587 s on the card, 366 s on the Mac processor. The Speed card finished the 200 U.S. buildings in 722 s; numbers not compared yet.
- **Code review (Gemini, 15 findings):** 1, 2, 3 and 5 confirmed in the code by the manager; 4 found separately by the T26f builder; the others to be reproduced.
- **T28 U.S. run tools:** first version, not merged (`shift2/patches/t28u.patch`).
- **Handoff:** second Gemini shift prepared; five builder prompts (T26g, T25f, T28b, T28c, T27) linked from the manager prompt. The work folder and all test material are in `~/openubem_us_savings_run_2026-12-23/shift2/`.

#### T26g, T25f, T28b, T28c, T27 development, fix round — audited by the manager and merged 2026-12-25 (not committed)
- **Artifacts:** `shift2/patches/joined_shift2.patch` (29 files) merged into `roof-sun-fix-2026-12`; 29 of 29 files identical to the tested copy. Manager addition after the merge: the unsettled-step count is saved for finished cases too, with one new test (`scripts/gpusim/us_gpusim_runner.py`, `tests/gpusim/test_us_run.py`). Physics not touched.
- **Development, 928 buildings, manager's own recount from the raw rows:** heating -1.2 %, cooling +0.8 %, fans -0.2 %, pumps +0.4 %, total -0.0 %; worst building 5.1 %; 0 blank, 0 warnings. 7 measures on 200 buildings: pooled saving within 0.007 percentage points.
- **Repeat with the merged code:** 10 buildings, difference 0.0 from the saved run.
- **Tests:** all 39 files run one by one. Failures: `test_m5` 2, `test_m6` 2, `test_m8` 1, `test_stage_c_cuda` 2, `test_stage_b` 1 (all known); `test_stage_c` 1 under load, passes alone (known); `test_repair_us_idfs` 6 and `test_us_interior_walls` 8 without an EnergyPlus path, pass with it.
- **Corrections to the shift report:** (1) the lighting difference concerns 8 of the 200 buildings (31 of 147 small offices), not 3, and comes from a scope rule, not from an old answer key; (2) supermarket heating is half of EnergyPlus and hidden in the total; (3) `db2a6dab…` for `run_us_windows.bat` is the git blob id, the file SHA-1 is `ee75c1ae…`. (1) and (2) are in the debug references.
- **Not tested:** the graphics-card code (no NVIDIA card here).

#### T27 / CP-10 — freeze before the held-out run — 2026-12-25
- **Frozen code:** `_engine_code_sha256` = `2ac774e2c64c1f2135f497d9835d0e65e1deca68e15d630b4a8b057132aaecd7` (same in the repo and in `shift2/work/joined`, where it runs).
- **Buildings:** 935 held-out baselines; 200 of them (of 500 with all 7 measures; seed 42, by type and size, chosen without looking at any result) for the 7 measures. Lists and SHA-256 `76c73a84…` and `8b91eacd…` in `shift2/out/heldout_cp10/`. Answer key SHA-256 `e411e060…`.
- **Pass lines:** the T27 lines of section 6, unchanged. Input files: unrepaired, as in the key.

#### T27 / CP-10 — held-out result: PASS (first and only run) — 2026-12-25
- **Code:** hash after the run `2ac774e2…`, same as at the freeze. Run 11:18 to 13:41 GMT, 6 processes, Mac processor. Files: `shift2/out/heldout_cp10/` (`baseline.csv`, `measures.csv`, `score_baseline.txt`, `score_measures.txt`).
- **Baselines, 935 of 935, 0 blank, 0 not covered, 0 warnings (engine / EnergyPlus, kWh/m2):** heating 14.17/14.31 (-1.0 %), cooling 20.81/20.60 (+1.0 %), fans 25.35/25.40 (-0.2 %), pumps 5.31/5.26 (+0.8 %), total 177.93/177.85 (+0.0 %). PASS.
- **Building error of the total:** median 0.19 %, worst 5.34 % (`way_947439653`), 1 building over 5 %. PASS.
- **Types and systems with 30 or more buildings:** all PASS; largest gap OpenUBEMUnknown heating -3.6 %.
- **Measures:** 1,400 of 1,400 rows (200 buildings x 7 measures), 0 blank, 0 not covered, 0 warnings. Pooled saving, engine / EnergyPlus, %: infiltration 0.224/0.223, lighting 3.196/3.198, lighting+infiltration 3.422/3.423, lighting+setback 3.212/3.219, lighting+setback+infiltration 3.438/3.443, setback 0.016/0.019, setback+infiltration 0.240/0.242. Largest gap 0.006 percentage points (limit 1). No building type has a wrong sign, checked without tolerance. **PASS**.
- **Outside 10 %, too few buildings to be judged:** supermarket (1) heating 0.19/7.94, cooling +21.1 %, fans +31.6 %, total +4.5 % (open item); small hotel, PTAC (2) heating 13.27/11.74 (+13.1 %), total +1.2 % (cause not looked at); warehouse (5) heating 0.88/1.01 (-12.5 %), total -0.7 %.
- **Lighting:** 8 of the 200 buildings, all small offices with `LightingLevel` lights, are more than 1 point off in the four lighting cells: EnergyPlus key 0 %, engine 5.6 to 14.4 %. This is the known scope rule. Small offices together: lighting saving 11.33 % against 10.70 %. Owner decision pending.
- **Limits:** processor code only; the graphics-card code was not part of this check. The setback saving is only 0.02 %, so the 1-point line says little about it.
- **Left:** commit (owner), tiny-room and lighting decisions (owner), repair of the 8,823 files into a new archive, `gpu-runs`, Windows smoke test, full runs.

#### Owner decisions — 2026-12-25
- No Concordia VPN, so no Speed cluster: EnergyPlus checks run on the Mac within the local process limits. This replaces every "on Speed" instruction in T28d and T26h.
- Full runs: on the owner's University of Bath Windows workstation. The owner transfers the files once T28d, T26h and the file repair are complete. Colab CLI only if the Mac is not enough (open data only).
- Tiny triangular rooms under 2.0 m2: join to the neighbour (T28d). If T28d passes: commit, push, and repair all 8,823 files into a new archive without asking again.
- Lighting measure in the full U.S. run: all offices, also those with `LightingLevel` lights. The engine already does this. State that these offices differ from the EnergyPlus key.
- Supermarket heating: fix before the full U.S. run (T26h). CP-10 is not run again without a new owner decision.
- 2026-12-25, supermarket: the owner approved one held-out run of the only other supermarket (`way_376149058`), then commit and push of T26h if it passes. The rest of CP-10 is not repeated.

#### T26h — Refrigerated case credits (FINDING 308) — completed 2026-12-25
- **Artifacts:** new `openubem/gpusim/us_case_credit.py`, `tests/gpusim/test_us_case_credit.py`; changed `general_common.h`, `general_host.py`, `general_cuda.py`, `general_model.py`, `us_adapter.py`, `us_gpusim_runner.py`. Patch `$W/patches/t26h.patch`, log `$W/logs/t26h_log.md`.
- **Cause:** the cold and dry air that open refrigerated cases give to the room was missing. EnergyPlus gives 142,752 kWh sensible and 32,529 kWh latent per year in `way_381805540`.
- **Development supermarket `way_381805540`, before / after / EnergyPlus, kWh/m2:** heating 24.04/50.76/51.22, cooling 72.20/63.90/63.99, fans 20.06/18.40/18.17, total 392.49/397.62/397.42.
- **Held-out supermarket `way_376149058` (one run, owner-approved, code equal to the patch), before / after / EnergyPlus:** heating 0.19/7.74/7.94, cooling 38.65/30.52/31.91, fans 12.30/9.71/9.35, total 320.66/306.03/306.81. Saving in the four setback cells 0.034 % against -0.009 %. PASS. Files: `$W/out/heldout_supermarket_t26h`.
- **Other buildings:** 199 of 199 (`dev200`) and 60 of 60 (`large60`) result rows unchanged, recounted by the manager; 20 of 20 European homes unchanged (builder). Files without refrigerated cases do not enter the new code, so CP-10 stays valid for them.
- **Graphics card:** Colab T4, 8 buildings with the supermarket: card and processor agree within 0.0003 kWh/m2 on every end use shown.
- **Test status:** `tests/gpusim/test_us_*.py` 193 passed (manager rerun). The unit tests did not start on Colab (test fixtures were not in the package).
- **Limits:** walk-in coolers give no credit; the return-air share of the credit is not passed to the air system (zero in the development supermarket); only two supermarkets exist in the key.
- **Correction:** the original archive holds 8,811 building files. The figure 8,823 used above also counted 9 weather files and 3 folders.

#### T28d — Join tiny triangular rooms — completed 2026-12-25
- **Artifacts:** `--join-tiny-rooms` (default off) in `scripts/gpusim/repair_us_idfs.py`, tests in `tests/gpusim/test_repair_us_idfs.py`. Patch `$W/patches/t28d.patch`, log `$W/logs/t28d_log.md`.
- **Deviation (manager decision):** the join runs after the walls are turned, not before. In `way_419971891` two rooms overlap in the source file, and joining first turned one 13.09 m2 outside wall the wrong way.
- **Development files:** 15 of 927 changed, 78 rooms joined (91.5 m2), 0 left; the other 912 identical; option off identical to the old script. `way_381805699` has no output (known error `inward_after=3`).
- **Conservation (manager's own script):** floor, roof, outside wall and window area and volume unchanged; people, lighting and equipment within 1e-15 relative; no deleted room still named; kept surfaces unchanged.
- **EnergyPlus 23.1 on the Mac, 31 runs:** `way_472961090` ends with a fatal error with the option off and completes with it on. All 15 files complete with the option on. Engine total against EnergyPlus: -2.22 % to +1.26 %, limit 5 %. PASS. Files `$W/out/t28d_ep`.
- **Test status:** 15 passed (manager rerun).
- **Limits:** 5 files have floor/ceiling pairs that point one way only; this was so before the join and is not fixed.

#### T28 — Repair of all U.S. files — completed 2026-12-25
- **Artifacts:** `$W/full_repaired_2026-12-25` (`--join-tiny-rooms`), transfer folder `~/openubem_windows_transfer_2026-12-25`. The original archive is unchanged (SHA-256 checked).
- **Result:** 8,811 files, 8,808 repaired, 3 refused (`way_381805699`, `way_241836866`, `way_423024468`: 3, 1 and 1 outside walls still face inward). 393 tiny rooms joined in 70 files (505.7 m2), 0 left. The 927 development files are identical to the audited ones.
- **Population of the full run:** 65,088 of 65,112 cases (8,136 of 8,139 buildings). The 24 missing cases are in `us_idfs/left_out.csv`.

#### T28e — Windows start scripts for the owner's flow — completed 2026-12-25
- **Artifacts:** `run_us_windows.ps1`, `run_eu_windows.ps1`, `check_windows.py --compare-us`, tests. Patch `$W/patches/t28e.patch`, log `$W/logs/t28e_log.md`. Windows Rust wheel cross-built on the Mac from `crates/` (abi3, win_amd64, imports only system DLLs).
- **Test status:** `test_windows_package.py` 27 passed (manager rerun); both scripts parse in PowerShell 7.7.1. `test_windows_setup.py` needs a card.
- **Not tested:** nothing has run on Windows yet, and the wheel has not been loaded. The 40-building sample on the workstation is the first real test.
- **Open:** the U.S. `run` command uses `run_chunk_days=1` on the card; compare the speed with 365 on the workstation.

#### T28e addition — Download script for the Windows laptop — completed 2026-12-25 (owner request)
- **Artifacts (outside the repo):** `~/openubem_windows_transfer_2026-12-25/OpenUBEM/` with `get_openubem.py` and `FIX_PROMPT.md`; the same folder zipped as `~/Desktop/OpenUBEM_download.zip`, which the owner mails to the laptop.
- **What it does:** downloads the branch `gpu-runs` (3.8 MB) from GitHub with standard Python only and unpacks it into its own folder (376 files, about 13 MB). That folder is then copied to the workstation as `C:\OpenUBEM`. `--again` downloads and replaces it. `FIX_PROMPT.md` is a repair prompt for an AI assistant on the laptop, with a manual PowerShell route.
- **Test status (Mac, real download):** first run, repeat run, `--again` and a folder name with a space work; a wrong address stops with a clear message after 3 tries. Files are identical to the branch clone.
- **Not in the branch:** `tests/gpusim/fixtures/us_vav_samples.npz` (ignored by `*.npz`), so `test_us_vav.py` cannot read it there. No run script uses it.
- **Data stays off GitHub:** `openubem_transfer.zip` (344 MB) goes from the Mac to the workstation by OneDrive or USB.
- **Not tested:** the script on Windows.

#### T28f — Laptop test and one combined zip — completed 2026-12-25 (owner request)
- **Artifacts (outside the repo):** `~/Desktop/OU.zip` (7 MB) = `OpenUBEM/` (`get_openubem.py`, `FIX_PROMPT.md`) + `OpenUBEM_laptop_test/` (`test_laptop.py`, `TEST_PROMPT.md`, `data/`). Sources in `~/openubem_windows_transfer_2026-12-25/`. It replaces `OpenUBEM_download.zip` and `OpenUBEM_laptop_test.zip`.
- **Owner flow:** extract to `C:\OU`, run `py test_laptop.py` (downloads the program if missing), send `test_log.txt`. After a pass, copy only `C:\OU\OpenUBEM` to the workstation as `C:\OpenUBEM`; add `openubem_transfer.zip` (344 MB) from the Mac by OneDrive or USB. Then the 40-building sample, then the full run.
- **What the test does:** installs Python 3.11 and the packages without the card files into its own `work` folder (about 0.8 GB), loads the Rust wheel, runs 3 buildings (24 cases: `way_280618582`, `way_1014148332`, `way_382027249`) on the processor, compares with the Mac within 1 %. `--card` also runs `run_us_windows.ps1 -SampleSize 3 -SampleOnly` (needs an NVIDIA card and 12 GB free).
- **No compiler needed on Windows:** the processor library was cross-built with Zig 0.17.1 and is copied to `%USERPROFILE%\.cache\openubem\gpusim_host` as `libgeneral_host_3ce217ed4fe7738d.so`. The name is a hash of the kernel source: rebuild the library whenever the kernel in `gpu-runs` changes.
- **Test status (Mac):** from a fresh extract of `OU.zip`, download and simulation pass, 24 of 24 cases, worst difference 0.000 %. The installation step was replaced by the Mac's own `.venv` (see the error reference: `pyproj`). Windows packages: all install for win_amd64 in a dry folder on the Mac.
- **Not tested:** anything on Windows, including the wheel, the library and `--card`.

#### T28 workflow for the full runs — owner decision 2026-12-25 (replaces "send the log / window text before going on")
The owner runs the laptop test and the workstation runs alone, and sends only the final results to Claude.
1. **Laptop:** extract `OU.zip` to `C:\OU`, run `py test_laptop.py`. Go on only with "ALL TESTS PASSED". Otherwise use `TEST_PROMPT.md`.
2. **Transfer:** copy `C:\OU\OpenUBEM` to the workstation as `C:\OpenUBEM`; bring `openubem_transfer.zip` (344 MB) from the Mac by OneDrive or USB and unpack it there (`START_HERE.txt`).
3. **Workstation, U.S.:** `run_us_windows.bat`. It runs 40 buildings and compares them with the Mac. Type "yes" only with "Verdict: good". Otherwise do not start the full run and send Claude the window text. Full run: 65,088 cases, 8,136 buildings.
4. **Workstation, Europe:** `run_eu_windows.bat`, same rule after its sample. Full run: 5,887 homes.
5. **If a run stops:** start the same file again; it continues.
6. **Results to Claude:** `C:\OpenUBEM\us_results` and `C:\OpenUBEM\eu_results`, zipped, by OneDrive or USB.
- **Claude's check on arrival:** case and building counts against `cases.csv` and the 24 left-out cases; every line of `not_ok.csv`; the 40-building sample against `us_idfs/sample40_reference.csv`; card speed (the U.S. run uses `run_chunk_days=1`; 365 was not compared before the run). Only then use any number.
