# Shift 2 build review: result

Reviewed `shift2/work/joined` (21 files on top of `3cef25f13`). Only `half=dev` rows were used. No EnergyPlus was run and no existing project or `shift2` file was changed. One test script wrote four `*_gas.npy` files into `work/joined` by mistake; they were removed. Test scripts and patched kernel copies are in `/private/tmp/imp_shift2_review`.

`READ` = read in the code or measured here. `INFERRED` = reasoned, not proven.

## 1. Verdict

**Fix before merge.** The Shift 2 patch mostly does what it says, but it made apartment fan energy worse (Finding 4). Both live failures have a proven cause in older code that the joined tree still carries (Findings 1 to 3), and small trial fixes remove most of each error.

## 2. Prior 15 findings: what is still open

- **Finding 10 (defrost): refutation is right.** `DXCoils.cc:11102` and `:11222` never subtract the defrost load from delivered heat; it only raises run time (`:11163`). By the same source, `us_single_zone.h:287` (`cap - q_defrost` when `!met`) is wrong in the other direction. Effect is tiny: heating 13.492 to 13.489 on `way_516286387`, 54.67 to 54.52 on `way_241854782`.
- **Finding 13 `dt_sec`: refutation is right.** `WaterUse.cc` uses `TimeStepSys`.
- **Finding 11(b) (fan-coil fans): refutation accepted.** `us_other.h` returns early when `!has_hvac`. I did not re-trace the schedule gate at `:204`.
- **Finding 8 (zero design load): only partly fixed.** The crash is gone, but a zero load now gives a 0 W heater. See Finding 2.
- **Finding 14(a) (`Zone` multiplier): partly fixed.** `us_other_energy.py` is right, but `general_model.py` still ignores the multiplier. All dev files use 1, so there is no effect today.
- **Finding 15 (weak tests): three of five still open.** `test_us_interior_walls.py`, `test_us_other_systems.py:86` (20 kWh tolerance on a 15 kWh fan) and `test_us_single_zone_kernel.py:74` are unchanged.

## 3. Findings

### Finding 1. Inside-surface solver does not settle in hot rooms, then turns the whole building invalid (failure A)

- **Where:** `openubem/gpusim/backends/kernel/general_common.h:1249-1262` (same formula at `:1942-1946` for the card path)
- **Code:**
  ```c
  num = temp_term + GEN_ITER_DAMP * t_surf_in_old[s] + cy0 * t_surf_out[s];
  den = ci0 + hc + GEN_ITER_DAMP;
  ...
  if (max_del_t <= GEN_MAX_DEL_T) break;
  ```
- **Why wrong:** radiation between surfaces uses the previous pass, with a fixed damping of 5. With light (no-mass) floors and ceilings facing each other at about 50 °C and above, each pass overshoots the last. After 500 passes the code carries on with an unsettled answer and no warning. A NaN also ends the loop as if it had settled.
- **Trigger:** `way_402215469`, baseline. See section 4A.
- **Effect:** heating 0.42 instead of 0.71 kWh/m2, blank hot water and total. Between 2,000 and 3,999 unsettled steps occur before the overflow. Two of four other buildings sampled (`way_472961164`, `way_428015178`) also had at least one unsettled step, without visible damage.
- **Severity / confidence:** `Blocker` / high / `READ`. Already in `base`, not added by Shift 2.

### Finding 2. A zone with zero design heating load gets a 0 W reheat coil, and the boiler and pump are undersized (main part of failure B)

- **Where:** `openubem/gpusim/us_vav.py:1433`; same pattern for single-zone systems through `general_model.py:832` and `us_systems.py:517`
- **Code:**
  ```python
  q_rh_load = q_h + rho_std * v_rh * cp_h * max(0.0, zone_heat_t_c[i] - t_rh_in)
  ```
- **Why wrong:** with no heating peak, the recorded zone temperature stays at 0 °C, so the coil load becomes 0. EnergyPlus still sizes that coil. In the saved run of `way_161849936`, floor `F0` has 0 W design heating load and a 64,426 W reheat coil. Minimum airflow heated from 10 to about 21 °C gives 63,700 W.
- **Trigger:** `relation_11171765`, where 4 of 5 zones have zero heating load.
- **Effect:** boiler and pump 1.35 times too small there; heating 6.19 against 11.23 kWh/m2 together with Finding 3. In single-zone systems the Shift 2 change replaced the crash with a 0 W heater: 6 of 7 zones of `relation_6363660` and 1 of 5 of `relation_6365236`. Energy effect there is small.
- **Severity / confidence:** `Blocker` / high / `READ`.

### Finding 3. Hot-water reheat has no capacity limit (rest of failure B)

- **Where:** `openubem/gpusim/general_model.py:806`, used at `us_vav.h:696`
- **Code:**
  ```python
  zone_sys[z, 6] = sizes.zone_reheat_cap_w[k] if electric else 0.0
  ```
- **Why wrong:** 0 means "no limit" in the kernel. EnergyPlus gives each hot-water coil a finite size. Without it, rooms warm up in one step each morning. With it, the fan runs at higher flow for longer and more cool supply air must be reheated.
- **Trigger:** any VAV or PackagedVAV building with hot-water reheat and large rooms.
- **Effect:** heating against the key:

  | Building | Today | With coil limit |
  |---|---|---|
  | `way_161849936` (EnergyPlus coil sizes) | -7.7% | -1.2% |
  | `way_161849936` (engine coil sizes) | -7.7% | -1.5% |
  | `way_1307601688` (Courthouse) | -24.6% | -7.3% |
  | `relation_11171793` | -20% | -12% |

- **Severity / confidence:** `Blocker` / high / `READ`.

### Finding 4. The new sizing rule makes apartment fan energy worse

- **Where:** `openubem/gpusim/general_model.py:837-840` and `general_common.h:457-472`
- **Code:**
  ```python
  design["heat_flow"] = float(peaks[14]) * info["sf_heat"]
  ```
- **Why wrong:** the averaged-flow rule was derived from one heat-pump building (`way_495110356`) and then applied to all single-zone systems.
- **Trigger:** `way_1108091536`: fans +1.6% before, +10.3% after.
- **Effect (`dev200`, 60 `MidriseApartment`):** median fan error 0.9% to 4.0%; buildings more than 5% off went from 4 to 23. `SmallOffice` improved (1.0% to 0.1%). The averaged flow explains 0.31 of the 0.74 kWh/m2 rise on `way_1108091536`; the switch to the instantaneous zone temperature is the likely rest (`INFERRED`).
- **Severity / confidence:** `High` / high on the regression (`READ`), medium on the exact split.

### Finding 5. `--resume` can mix results from two engine versions

- **Where:** `scripts/gpusim/us_gpusim_runner.py:2769` and `:2805`, stamps at `:74-75`
- **Code:**
  ```python
  "engine": ENGINE_STAMP,
  "vintage": VINTAGE_STAMP,
  ...
  done = {k: r for k, r in saved.items() if r["status"] in ("ok", "uncovered")}
  ```
- **Why wrong:** both stamps are fixed text (`gpusim-adapted-2026-11-29`) that Shift 2 did not change, although the physics changed. No hash of the kernel, model code or measures file is stored. `uncovered` also counts as finished, so a system type validated later is never re-run.
- **Trigger:** start a run, apply the fix for Finding 1, 2 or 3, then run again. The Windows script always passes `--resume`.
- **Effect:** old and new physics in one `results.csv`, with identical stamps.
- **Severity / confidence:** `High` / high / `READ`.

### Finding 6. The kit scorer counts a blank result as zero

- **Where:** `shift2/kit/score_us.py`, function `show` (not one of the 21 files, but it produced the numbers in the brief)
- **Code:** `a=(q[c]*w).sum()/w.sum()`
- **Why wrong:** pandas skips the blank in the top sum but keeps the building's area below. The median skips it too.
- **Trigger:** `way_402215469`.
- **Effect:** Warehouse total shows 14.82 against 19.80 (-25.2%). Without the blank row it is 20.31 against 20.46 (-0.7%). The repo scorer `score_physics_against_key` is safe: it returns NaN and fails.
- **Severity / confidence:** `Medium` / high / `READ`.

### Finding 7. Invalid room temperatures give a normal-looking heating number

- **Where:** `scripts/gpusim/us_gpusim_runner.py`, `_case_energy_from_sim` and `_finish_case`
- **Code:** `elif not np.isfinite(values["total_eui_kwh_m2"]):`
- **Why wrong:** after the overflow, heating and fans are added as 0, not NaN. The only alarm is the hot-water tank, which reads the room temperature. `check-physics`, `hourly-pilot` and `retrofit-scenarios` have no check at all.
- **Trigger:** `way_402215469` today. A building without a room-placed tank would pass as `ok` in `run`.
- **Effect:** silent under-count. All 928 dev files have a room-placed tank, so `run` catches it for now.
- **Fix:** fail the case when any zone temperature is not finite, and report the number of unsettled steps.
- **Severity / confidence:** `Medium` / high / `READ`.

### Finding 8. Hot water is 9 to 14 kWh/m2 too high in the four largest towers

- **Where:** `openubem/gpusim/us_other_energy.py:774-785` (`can_closed_form`)
- **Code:** `q_heat_hr = np.maximum(q_ss_net, 0.0) / 1000.0`
- **Why wrong:** the engine scales tank heat with floor area without limit. In the key, tank gas stops at the same 9.61 GWh/year for all four towers above 259,000 m2. The saved EnergyPlus run warns that this heater type cycles "more than once per second", so a time-step limit on the 0.38 m3 tank is the likely reason (`INFERRED`; `WaterThermalTanks.cc` was not available).
- **Trigger:** `way_42496314`: 83.3 against 68.9 kWh/m2. Also `way_1240348353`, `way_265875648`, `way_163465869`.
- **Effect:** total +4.0% to +7.1%, including the two worst totals in `dev928`. The `t26g` log passed this to `t25f`, which did not handle it. It also hides part of the heating gap in the pooled total.
- **Decision needed:** the key value looks like an EnergyPlus limit, not real demand. Documenting the difference may be better than copying it.
- **Severity / confidence:** `Medium` / high on the numbers (`READ`), low on the cause.

### Finding 9. The repair tool delivers files it marks as failed

- **Where:** `scripts/gpusim/repair_us_idfs.py:357` and `:434`
- **Code:**
  ```python
  os.replace(tmp_path, target_path)
  ...
  "status": "ok" if not metrics["errors"] else "error",
  ```
- **Why wrong:** the file is moved into place before the status is decided, and nothing downstream reads `repair_summary.csv`. If a later re-run fails with an exception, the older output also stays.
- **Trigger:** `way_381805699` has status `error` (3 inward walls), and its `.idf` is in `out/t28c_dev928/` beside the good ones.
- **Effect:** a known-bad file enters the run unnoticed. One in 928 on the dev set.
- **Severity / confidence:** `Medium` / high / `READ`.

### Finding 10. A run where every case fails still reports success

- **Where:** `scripts/gpusim/us_gpusim_runner.py:3125`, `scripts/gpusim/run_us_windows.ps1:107` and `:124`
- **Code:** `if ($script:RunCode -ne 0) { Stop-Run 'the sample did not finish. ...' }`
- **Why wrong:** `run` returns 0 even when cases failed, so the 40-building sample cannot stop a bad full run.
- **Trigger:** a wrong `-IdfRoot` folder that exists but holds no matching files. Every case is `failed`, and the script still offers the full run.
- **Effect:** lost time; failures are listed only in `not_ok.csv`.
- **Severity / confidence:** `Medium` / high / `READ` (not run on Windows).

### Finding 11. Two new tests do not protect the behaviour they name

- **Where:** `tests/gpusim/test_us_t26g_moisture_sizing.py:288` and `:303`
- **Code:** `assert row_c[21] == 0.0` and `assert "if (is_sz) sz_state[...] = mass_prev_save;" in header[idx : idx + 200]`
- **Why wrong:** the first locks in the 0 W heater from Finding 2. The second searches the source text and then checks only that cooling is finite, so it never measures the effect.
- **Effect:** a correct fix for Finding 2 in single-zone systems will fail the first test.
- **Severity / confidence:** `Low` / high / `READ`.

**Checked, no fault found:** processor and card code pass the new moisture and water arrays the same way (read only, no card run). The seven retrofit cells combine lighting, infiltration and setback, so they do not touch the new moisture fields. The gross-wall-area fix in `retrofit_patch.py` is right. The refrigeration field numbers match the 23.1 dictionary. The repair tool does not turn any wall twice. The 2.0 m2 tiny-room merge is reasonable, but it changes room count and loads, so it needs its own before/after check.

## 4. Diagnosis of the two live failures

### A. `way_402215469` (blank hot water)

Hot water is only where it shows. The path is:

1. This uncooled warehouse reaches 56 °C indoors, with light floors and ceilings.
2. On hour 6206 (mid-September) the surface solver swings by about 30 °C per pass and overflows (Finding 1).
3. All 6 rooms become NaN for the rest of the year (15,322 of 52,560 steps).
4. Heating and fans are added as 0 from then on.
5. The tank reads the NaN room temperature, so hot water and total are blank.

`base` fails at the same step.

**Fix:** raise the damping when a step has not settled. The settled answer does not change, because the damping term cancels there. Trial: damping 5 for the first 100 passes, then 20.

| | Today | Trial | Key |
|---|---|---|---|
| NaN values | 91,932 | 0 | |
| Unsettled steps | over 2,000 | 0 | |
| Heating (kWh/m2) | 0.42 | 0.63 | 0.71 |

Apply it to both solver copies and the card path. Then repeat `eu160`, because any home that needs more than 100 passes would change. Do not replace the NaN with a default room temperature: that would hide the lost heating.

### B. `relation_11171765` (6.19 against 11.23 kWh/m2)

Findings 2 and 3 together. Trial results:

| Trial | Heating | Fans | Pumps |
|---|---|---|---|
| Today | 6.19 | 17.31 | 0.15 |
| Larger boiler and pump only | 6.32 | 17.31 | 0.20 |
| Coil limits only | 10.61 | 17.86 | 0.16 |
| **Both** | **10.95** | **17.86** | **0.21** |
| Key | 11.23 | 17.97 | 0.21 |

The gap falls from -45% to -2.5%, with no fitted factor.

**Does it explain the wider gap?** Mostly. The gap follows floor area per room: about -11% to -26% for Courthouses above 2,000 m2 per room, and 0% to -5% below about 500 m2 (one LA Courthouse with 336 rooms is at -10%). `Courthouse` and tall `VAV` buildings have the same missing coil limit. About -7% remains on `way_1307601688`, so there is a smaller third cause that I did not find.

**Fix:**
1. When a zone has no heating peak, size its reheat coil from minimum airflow and the heating setpoint, as EnergyPlus does. Boiler and pump sizes then follow.
2. Pass the coil size to the kernel for hot-water reheat too.
3. Do not let 0 mean "no limit".

The trial used 21.1 °C as the room temperature for zones without a peak. The final code should read the zone's own setpoint.

## 5. Not checked

- `dev200_measures` was still running (no `all.csv`, no `t27dev_log.md`), so retrofit savings are not reviewed.
- No card, Windows or EnergyPlus run was made.
- The trial fixes were run on single buildings only. `dev200`, `large60`, `eu160` and `dev928` must be repeated after the real fixes.
