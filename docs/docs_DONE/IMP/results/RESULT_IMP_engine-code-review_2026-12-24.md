# Code and Test Review of the U.S. `gpusim` Engine

Reviewed branch `roof-sun-fix-2026-12` at commit `3dac29e00` against EnergyPlus 23.1 IDD, Engineering Reference, and Input Output Reference (`us_vav.py` out of scope; all real-building checks strictly filtered to `half=dev` in `us_key.csv`; no EnergyPlus executed).

**CPU vs. GPU path note:** After T24b (`gen_zone_block_kernel`), `general_host.py` and `general_cuda.py` (`zone_parallel=True` and `False`) share the same solver sequence and synchronization; the only remaining kernel-build difference is CUDA compiling with `--use_fast_math` (`general_cuda.py:794`) versus strict IEEE-754 `-O3` on CPU (`general_host.py:557`).

---

## Finding 1 — Wrong `BuildingSurface:Detailed` vertex index silently disables `infiltration_tightening` on all U.S. buildings (and breaks `LightingLevel` retrofits)

1. `openubem/gpusim/us_adapter.py:651-652` (callers at `722-727`, `757`, `766-767`)
2. Quoted code:
```python
n_verts_raw = _to_float(fields[9], default=None) if len(fields) > 9 else None
coord_tokens = fields[10:] if len(fields) > 10 else []
```
3. EnergyPlus 23.1 `BuildingSurface:Detailed` (Input Output Reference, *Group – Thermal Zones and Surfaces*, `BuildingSurface:Detailed`) includes `Space Name` at field 4, so `View Factor to Ground` is field 9, `Number of Vertices` is field 10 (`autocalculate` in U.S. IDFs), and vertex coordinates begin at field 11 (`general_model.py:1210` and `us_other_energy.py:488` correctly start at field 11). Slicing `fields[10:]` reads `"autocalculate"` as `x0`, `_to_float` returns `None`, `_surface_polygon_area` returns `0.0` for every surface, `_apply_infiltration_measure` exits at `if env_s <= 0.0: return False` (`us_adapter.py:766-767`), and `_zone_floor_areas` returns `0.0` (disabling `LightingLevel` retrofits at `722-727`).
4. Calling `apply_retrofit_measures_to_idf_text(idf, ("infiltration_tightening",), "LargeOffice", load_measures())` on `half=dev` building `way_1025013853` (`austin`, `LargeOffice`) — and across all 928 `half=dev` baseline IDFs. Every surface returns area `0.0` (`0` of `9,917` nonzero on the first 100 dev IDFs), and `0` of `928` buildings change (`changed=False`). In `us_key.csv` (`half=dev`, `cell=infiltration`), EnergyPlus changed 337 of 622 buildings (e.g., `way_1025013853` target flow `0.000218` vs current `0.000285`, `-23.5%`, EnergyPlus saving `1.41 kWh/m2`).
5. 100% of `infiltration_tightening` energy and carbon savings are lost across all infiltration retrofit cells (`0.00%` predicted vs EnergyPlus `-3.54%` heating EUI / `-0.66 kWh/m2` total across the 337 changed dev buildings, up to `8.58 kWh/m2` on a single building). All `LightingLevel` lighting retrofits are also silently skipped.
6. Confidence: **high** — **saw**.

---

## Finding 2 — Zone-name prefix mismatch gives 0% match rate in `compute_other_energy`, silently falling back to 22.0 °C for every water heater and refrigeration case

1. `scripts/gpusim/us_gpusim_runner.py:1625`, `openubem/gpusim/general_model.py:1860`, and `openubem/gpusim/us_other_energy.py:601-604` (same lookup at `943-946`, `960-963`)
2. Quoted code:
```python
# openubem/gpusim/general_model.py:1860
zone_names.append(f"{item['building_id']}::{zd['name']}")

# scripts/gpusim/us_gpusim_runner.py:1625
out[res.zone_names[zi]] = hr

# openubem/gpusim/us_other_energy.py:601-604
zkey = _field(wh, 21).casefold()
t_amb_hr = zone_temps_c.get(
    zkey, np.full(8760, DEFAULT_ZONE_AMBIENT_C, dtype=np.float64)
)
```
3. `pack_compiled_general_buildings` keys `res.zone_names` as `f"{building_id}::{zone}"` (preserving case), and `_zone_hourly_temps` copies those keys verbatim. `compute_other_energy` looks up the lowercase bare IDF zone name (e.g., `"way/381805540_f0_core"` vs `"way_381805540::WAY/381805540_F0_CORE"`). No key ever matches, so every zone-ambient `WaterHeater:Mixed` (present in all 928 `half=dev` buildings) and every `Refrigeration:Case` / `Refrigeration:CompressorRack` silently uses a constant 22.0 °C instead of simulated zone air temperatures.
4. Running `run_general_host(..., record_zone_temp=True)` -> `_zone_hourly_temps` -> `compute_other_energy` on `half=dev` buildings `way_381805540` (`SuperMarket`, mean simulated zone temp `23.25 °C`), `relation_6356862` (`MidriseApartment`, `25.60 °C`), `way_1135532954` (`QuickServiceRestaurant`, `23.99 °C`), and `way_1004593677` (`SmallOffice`, `21.60 °C`): 0 of 4 matched any zone key.
5. On `SuperMarket` `way_381805540`, falling back to 22.0 °C understates refrigeration rack electricity by `5,821 kWh/yr` (`341,951` vs `347,772 kWh`, `-1.7%`, `-1.96 kWh/m2`). On the other three buildings, DHW tank losses shift by `-7` to `+139 kWh/yr` (`+63 kWh` on `relation_6356862`, `+139 kWh` on `way_1135532954`), with larger errors in buildings with deep setbacks or warm/unconditioned mechanical spaces.
6. Confidence: **high** — **saw**.

---

## Finding 3 — `hourly-pilot` and `retrofit-scenarios` omit DHW, refrigeration racks, exterior lighting/fuel, and pumps from total energy, savings %, and carbon

1. `scripts/gpusim/us_gpusim_runner.py:920-932` (compare `run_check_physics` at `1658-1673`)
2. Quoted code:
```python
elec_hr = lights_hr + equip_hr + fan_hr + cool_elec_hr + heat_elec_hr
gas_hr = gas_eq_hr + heat_gas_hr
...
elec_kwh = float(np.sum(elec_hr))
gas_kwh = float(np.sum(gas_hr))
total_kwh = elec_kwh + gas_kwh
```
3. `_convert_building_hourly_and_annual` (used by `run_hourly_pilot` and `run_retrofit_scenarios`) never calls `compute_other_energy`, unlike `_case_row_from_sim` (`check-physics`, lines `1658-1673`). Domestic hot water (`WaterHeater:Mixed` and district `WaterUse`), `Refrigeration:CompressorRack`, `Exterior:Lights`, `Exterior:FuelEquipment`, and pumps are silently dropped from `total_kwh`, `total_eui_kwh_m2`, `gwp_total_kgco2`, and the baseline denominator of `saving_pct`.
4. Running `compute_other_energy` on `half=dev` baseline IDFs and summing the omitted end uses (`dhw + refrigeration_rack + exterior_lights + exterior_equip`) against full EUI: `relation_6356862` (`MidriseApartment`), `way_381805540` (`SuperMarket`), `way_265301854` (`LargeHotel`), `way_266170669` (`FullServiceRestaurant`), `way_1135532954` (`QuickServiceRestaurant`), and `way_1004593677` (`SmallOffice`).
5. Understates total building energy and carbon by `47.6%` (`56.3 / 118.1 kWh/m2`) on `MidriseApartment`, `30.3%` (`120.3 / 397.4 kWh/m2`) on `SuperMarket`, `24.1%` (`111.2 / 461.8 kWh/m2`) on `LargeHotel`, `12.8%` (`140.6 / 1095.9 kWh/m2`) on `FullServiceRestaurant`, `9.7%` (`141.2 / 1455.7 kWh/m2`) on `QuickServiceRestaurant`, and `4.1%` (`4.6 / 111.8 kWh/m2`) on `SmallOffice`. Also inflates retrofit `saving_pct` by shrinking the baseline denominator (nearly 2x inflation on `MidriseApartment`).
6. Confidence: **high** — **saw**.

---

## Finding 4 — All internal latent moisture gains (`People`, `ElectricEquipment`, `GasEquipment`, `OtherEquipment`) are dropped from the zone humidity balance

1. `openubem/gpusim/general_model.py:1343-1349` and `openubem/gpusim/backends/kernel/general_common.h:499-501`
2. Quoted code:
```python
# openubem/gpusim/general_model.py:1343-1349
f_lat = _float_field(obj, lat_f, 0.0)
f_rad = _float_field(obj, rad_f, 0.0)
f_lost = _float_field(obj, lost_f, 0.0)
f_conv = max(0.0, 1.0 - f_lat - f_rad - f_lost)
q_tot = design_w * sched
zd["gain_conv_hr"] += q_tot * f_conv
zd["gain_rad_hr"] += q_tot * f_rad
```
```c
// openubem/gpusim/backends/kernel/general_common.h:499-501
float m_water = GPUSIM_FMIN(water[2] * cap / dt_sec, water[3]);
q_gain_conv += q_water + water[5] * gen_people_sensible(t_mat, water[6]);
w_hist4[0] += m_water * dt_sec / (3.0f * m_zone);
```
3. EnergyPlus 23.1 Engineering Reference §2.4 (*Zone Air Moisture Balance*, Eq. 2.13) and §17.1.3 (*People*, Eq. 17.5) inject occupant latent heat (`M - S`) and equipment latent heat (`q_tot * f_lat`) into the zone air moisture balance as moisture mass rate `Q_lat / h_fg`. Here `_add_equip_gain` subtracts `f_lat` from `f_conv` and discards it, and `gen_zone_sys_step` adds only occupant sensible heat from `gen_people_sensible` while dropping `(M - S) / h_fg`. Only `WaterUse:Equipment` (`m_water`) enters `w_hist4[0]`, making zone air too dry and understating DX coil entering wet-bulb and latent cooling load.
4. `half=dev` baseline IDFs in Austin with large occupant/cooking latent loads: `way_55932517` (`FullServiceRestaurant`, `83.9 kWh/m2·yr` dropped latent gain), `way_1135532954` (`QuickServiceRestaurant`, `121.2 kWh/m2·yr` dropped), `way_381810571` (`MidriseApartment`, `14.4 kWh/m2·yr` dropped), and `way_1004593677` (`SmallOffice`, `6.2 kWh/m2·yr` dropped).
5. Injecting those dropped internal latent moisture rates into `gpusim`'s zone moisture balance increases Austin cooling electricity by `+9.54 kWh/m2` (`+8.6%`, `111.49` -> `121.03 kWh/m2`) on `FullServiceRestaurant` `way_55932517`, `+11.92 kWh/m2` (`+9.4%`, `127.20` -> `139.12 kWh/m2`) on `QuickServiceRestaurant` `way_1135532954`, `+1.20 kWh/m2` (`+6.0%`, `20.00` -> `21.20 kWh/m2`) on `MidriseApartment` `way_381810571`, and `+1.7%` on `SmallOffice` `way_1004593677`.
6. Confidence: **high** — **saw**.

---

## Finding 5 — Three EnergyPlus 23.1 IDD field-index errors in `_compute_refrigeration_rack_kwh`, plus an unsourced constant pump power that runs at zero load

1. `openubem/gpusim/us_other_energy.py:34, 943, 992, 1021-1022, 1152-1155`
2. Quoted code:
```python
EVAP_COND_PUMP_W_PER_W: float = 0.004266             # line 34
...
zkey = _field(rk, 23).casefold()                      # line 943
...
f_as = _float_field(ca, 19, 0.0)                      # line 992
...
cc_sched = _resolve_hourly_schedule(                  # lines 1021-1022
    _field(ca, 33),
...
if cond_type == "evaporativelycooled":                # lines 1152-1155
    evap_pump_kwh_hr = np.full(
        8760, (EVAP_COND_PUMP_W_PER_W * q_rated_sum) / 1000.0, dtype=np.float64
    )
```
3. Against the EnergyPlus 23.1 IDD (Input Output Reference, `Refrigeration:Case` and `Refrigeration:CompressorRack`; Engineering Reference §18.2.3.3.6 Eq. 18.132):
   - `Refrigeration:Case` field 19 is `Minimum Anti-Sweat Heater Power per Unit Length` (W/m); `Fraction of Anti-Sweat Heater Energy to Case` (dimensionless) is field 23.
   - `Refrigeration:Case` field 33 is `Design Evaporator Temperature or Brine Inlet Temperature` (°C); `Case Credit Fraction Schedule Name` is field 32.
   - `Refrigeration:CompressorRack` field 23 is `End-Use Subcategory`; `Heat Rejection Zone Name` is field 25.
   - `EVAP_COND_PUMP_W_PER_W = 0.004266` has no documented source, ignores field 20 (`Design Evaporative Condenser Water Pump Power`), and charges pump power for all 8,760 hours even when `q_evap_hr == 0`.
4. (a) On `half=dev` `SuperMarket` `way_381805540`, all 5 `Refrigeration:Case` objects set field 19 = `0` and field 23 = `1` (with `3,606 W` of anti-sweat heaters), so `f_as` is read as `0.0` instead of `1.0`. (b) A synthetic `Refrigeration:Case` with field 19 = `20 W/m` and field 23 = `0.2` treats `20` as a dimensionless fraction. (c) Any `Refrigeration:Case` setting field 33 = `-10.0` (`Design Evaporator Temperature`) crashes with `ValueError: Unknown schedule '-10.0'`.
5. Crashes whenever `Design Evaporator Temperature` (field 33) is populated; inflates electricity by `+1,285 kWh` (`+9.7%`) in our synthetic case with `ca[19]=20 W/m, ca[23]=0.2`; drops `f_as` to `0.0` on real supermarkets; always misses zone-rejected condenser lookups; charges constant pump energy at zero load on evaporative racks.
6. Confidence: **high** — **saw**.

---

## Finding 6 — `WaterHeater:Mixed` cycling ODE always sets `plr = 1.0` (disabling the PLF curve) and runs full-hour burner runaway when `deadband == 0`

1. `openubem/gpusim/us_other_energy.py:691-694, 707-711, 761-764`
2. Quoted code:
```python
if t_tank <= t_cut_in:
    heater_on = True
elif t_tank >= t_set:
    heater_on = False
...
crossed = (
    is_on and t_end >= t_target_val and t_start < t_target_val
) or (
    (not is_on) and t_end <= t_target_val and t_start > t_target_val
)
...
if q_kwh > 0.0:
    plr = (q_tot_j / max(on_time, 1.0e-9)) / max(cap_max, 1.0e-9)
    plf = max(0.1, float(_eval_curve_1d(plf_curve, plr)))
    _add_fuel(fuel_heater, h, q_kwh / (eff * plf))
```
3. (a) EnergyPlus 23.1 Engineering Reference §19.3.1 (*WaterHeater:Mixed*, Part Load Factor Curve) defines `PLR = Q_heater / (Q_max * dt)` over the full timestep `dt` (`on_time / dt` in cycling mode). Because `q_tot_j = cap_max * on_time` (`line 735`), dividing `q_tot_j` by `on_time` always yields `plr = 1.0`, completely disabling `plf_curve` for cycling water heaters. (b) When `deadband == 0.0` (`t_cut_in == t_set`), starting at `t_tank == t_set` sets `heater_on = True`, and `_step_segment_time` checks strict `t_start < t_target_val` (`t_set < t_set`, `False`), so the burner never cuts off and fires at full `cap_max` for the whole hour up to `t_max` (`82.22 °C`).
4. 50 kW cycling gas `WaterHeater:Mixed` (`eff=0.8`, ~4% load): (a) with `deadband = 2 °C` and `Curve:Quadratic` `0.5 + 0.5*PLR`, `dhw_gas_kwh = 23,278.59 kWh` both with and without the PLF curve (ratio `1.000000`); (b) with `deadband = 0.0 °C` and `10 W` parasitic rate (`Cycle`), `dhw_gas_kwh = 81,294.5 kWh` vs `27,265.5 kWh` at `0 W` parasitic.
5. Removes 100% of part-load fuel penalties on cycling water heaters (~`92%` fuel error at 4% PLR for `PLF = 0.5 + 0.5*PLR`); causes `+54,029 kWh` (`+198.2%`) runaway gas use whenever `deadband == 0` in cycling mode.
6. Confidence: **high** — **saw**.

---

## Finding 7 — `score_physics_against_key` silently drops missing and uncovered buildings via an inner join and still returns `overall_pass = True`

1. `openubem/gpusim/us_other_energy.py:1508-1511, 1524-1529, 1698-1704`
2. Quoted code:
```python
if "hvac_covered" in pred.columns:
    flags = pred["hvac_covered"].astype(str).str.casefold()
    not_covered = set(pred.loc[flags != "true", "stem"].astype(str))
    pred = pred[~pred["stem"].astype(str).isin(not_covered)]
...
joined = pred.merge(
    key,
    on=["cell", "stem"],
    suffixes=("_pred", "_key"),
    how="inner",
)
...
overall_pass = (
    all(pooled[u]["passed"] for u in T27_END_USES)
    and all(r["passed"] for r in by_building_type)
    and all(r["passed"] for r in by_system_type)
    and median_passed
    and all(s["passed"] for s in savings)
)
```
3. Merging `pred` and `key` with `how="inner"` silently discards every `key_df` building missing from `pred_df` (due to skipped/failed runs or mismatched stems) without raising, warning, or even reporting how many key buildings were missed. Similarly, buildings with `hvac_covered != True` are removed from all metrics and never fail `overall_pass`.
4. Passing `key_df = dev.head(100)` (100 `half=dev` baseline buildings) and a 1-row `pred_df` matching only the first building into `score_physics_against_key(pred_one, dev_sub)` returns `n_eval_buildings = 1` and `overall_pass = True` with no error or warning.
5. Up to 99% of expected buildings can vanish from a physics-check run while the gate still reports `PASS`. On `half=dev`, 337 of 928 buildings (`36%`, covering 100% of `LargeOffice`, `MediumOffice`, `Hospital`, `LargeHotel`, `SecondarySchool`, `Courthouse`, `HighriseApartment`, `TallBuilding`, `SuperTallBuilding`) are excluded via `hvac_covered=False` before scoring.
6. Confidence: **high** — **saw**.

---

## Finding 8 — Single-zone sizing averages zone temperature across setback recovery (with an off-by-one lag on cooling) and crashes on zero heating or cooling load

1. `openubem/gpusim/backends/kernel/general_common.h:452-465` and `openubem/gpusim/general_model.py:707-708`
2. Quoted code:
```c
if (avg_h > state[GEN_SZ_HEAT_PEAK]) {
    state[GEN_SZ_HEAT_PEAK] = avg_h;
    state[GEN_SZ_HEAT_PEAK + 1] = (sum_t - state[GEN_SZ_RING_T + old]) * inv;
    state[GEN_SZ_HEAT_PEAK + 2] = (sum_w - state[GEN_SZ_RING_W + old]) * inv;
    state[GEN_SZ_HEAT_PEAK + 3] = t_out;
    state[GEN_SZ_HEAT_PEAK + 4] = w_out;
}
if (avg_c > state[GEN_SZ_COOL_PEAK]) {
    state[GEN_SZ_COOL_PEAK] = avg_c;
    state[GEN_SZ_COOL_PEAK + 1] = (sum_t - t_z) * inv;
    state[GEN_SZ_COOL_PEAK + 2] = (sum_w - w_z) * inv;
    state[GEN_SZ_COOL_PEAK + 3] = t_out;
    state[GEN_SZ_COOL_PEAK + 4] = w_out;
}
```
```python
# openubem/gpusim/general_model.py:707-708
if heat[0] <= 0.0 or cool[0] <= 0.0:
    raise ValueError(f"System {spec['name']!r}: a design load is zero, cannot size it")
```
3. EnergyPlus 23.1 Engineering Reference §21.2 (*Zone Sizing*) pairs the rolling-window peak load with the occupied zone temperature at the peak step, not a backward average contaminated by night-setback recovery steps. Worse, lines `461-462` subtract the current step `t_z`/`w_z` instead of `state[GEN_SZ_RING_T + old]`, shifting the cooling zone temperature and humidity average one step earlier (prior to recovery). Meanwhile `t_out` (`456, 463`) stores instantaneous site temperature without altitude lapse. Finally, `general_model.py:707-708` crashes on any cooling-only or heating-only zone with zero load on one side.
4. (a) On `t25b_ep` `in.idf` with shading ON: `way_1005410330` (`SmallOffice`, Austin) gets `heat_t_zone = 16.56 °C` vs EnergyPlus `21.10 °C`; `way_1014146331` (`MidriseApartment`, NYC) gets `heat_t_zone = 18.43 °C` vs `21.10 °C` and `cool_t_zone = 24.81 °C` vs `23.90 °C` (from subtracting `t_z` at cooling recovery). (b) A single-zone box at constant 16 °C outdoors with 3 kW internal gain (zero heating load) raises `ValueError: System 'Sys1': a design load is zero, cannot size it`.
5. Distorts the `T_sup - T_z` denominator of heating design airflow by up to `13.6%` (`50 - 16.56` vs `50 - 21.10 °C`) and cooling `T_z` by `+0.9 °C` (`~8%` of `T_z - T_sup`); causes a hard crash on any zero-heating or zero-cooling single-zone building.
6. Confidence: **high** — **saw**.

---

## Finding 9 — `adapt_us_idf_for_gpusim` adds `IdealLoadsAirSystem` to unconditioned zones, artificially heating them and flipping `bldg_hvac_covered` to `False`

1. `openubem/gpusim/us_adapter.py:609-630` and `openubem/gpusim/general_model.py:781-784, 1510-1512`
2. Quoted code:
```python
# openubem/gpusim/us_adapter.py:609-616, 627-629
for zname in zone_names:
    zkey = zname.casefold()
    tstat = thermostat_names.get(f"{zkey}_thermostat")
    if tstat is None:
        tstat = zone_to_stripped_tstat.get(zkey, sole_tstat)
    fields = [zname, tstat, ...]
    kept_blocks.append(
        _format_idf_object("HVACTemplate:Zone:IdealLoadsAirSystem", fields)
    )

# openubem/gpusim/general_model.py:781-784
for z, info in enumerate(batch.zone_sys_info):
    if batch.zone_has_hvac[z] and (info is None or "single_zone" not in info):
        covered[batch.zone_bldg_idx[z]] = False
```
3. In EnergyPlus 23.1 (Input Output Reference, `Zone`), a zone with no `HVACTemplate:Zone:*` or `ZoneHVAC:EquipmentConnections` floats unconditioned. Emitting `IdealLoadsAirSystem` for every `Zone` binds unconditioned spaces (attics, plenums, garages, stairwells) to `sole_tstat` or `general_model.py:1511`'s fallback 20 °C heating setpoint all year, and sets `zone_has_hvac[z] = 1` with `info is None`, which forces `bldg_hvac_covered = False` for the entire building.
4. Appending a 100 m² unconditioned attic (`Uncond_Attic`, no HVAC template) to `half=dev` `SmallOffice` `way_1108091103` (`nyc`) and running `adapt_us_idf_for_gpusim` + `run_general_host`.
5. `ideal_loads_emitted` rises from `1` to `2`, annual heating rises from `5,435.17` to `6,799.21 kWh` (`+1,364.04 kWh`, `+25.1%`) from conditioning the attic, and `bldg_hvac_covered` flips from `True` to `False` (excluding the building from physics scoring or reverting it to fixed-COP fallback). Latent on the current 928 `half=dev` baseline IDFs (all current zones have templates), active on any IDF with an unconditioned zone.
6. Confidence: **high** — **saw**.

---

## Finding 10 — Heat-pump defrost heating penalty is dropped when `met == 1` and `plr + q_defrost/cap > 1.0`, omitting backup fuel

1. `openubem/gpusim/backends/kernel/us_single_zone.h:280-287` and `openubem/gpusim/us_systems.py:413-415`
2. Quoted code:
```c
if (met && plr + extra <= 1.0f) {
    o->frt = frt;
    o->coil_heat_w = cap * plr;
    o->net = load;
    o->oa_mass = frt * mass * oa_frac;
    return;
}
cap_delivered = met ? cap : cap - q_defrost;
```
3. EnergyPlus 23.1 Engineering Reference §15.2.11.5–15.2.11.6 (Eq. 15.320, *Reverse Cycle Defrost*) adds the defrost heating load `q_defrost` to the coil load before clamping `PLR <= 1.0`. Line 287 runs only when `!(met && plr + extra <= 1.0f)`. If `met == 1` (the heat pump could meet `load` without defrost) but `plr + q_defrost/cap > 1.0`, the heat pump runs at `100%` (`plr_eff = 1.0`) and delivers only `cap - q_defrost` net to the airstream — not `cap`. Setting `cap_delivered = cap` makes `backup = clip(load - net - cap, 0, top)` evaluate to `0.0` (since `met == 1` implies `load <= net + cap`) and reports `o->net = load` without paying for backup fuel.
4. `half=dev` heat-pump fixture `way_610017101` (`SmallOffice`, NYC) in `tests/gpusim/fixtures/us_systems_cases.json` hits this exact branch 24 timesteps (e.g., step 443: `t_o = -7.0 °C`, `q_h = 7,845 W`, `cap = 9,934 W`, `q_defrost = 159.1 W`, `plr = 0.9880`, `plr + extra = 1.0040`, returning `gas = 0.0 W` instead of `99.6 W`); `way_1005410330` hits it 2 timesteps.
5. Drops `0.65 kWh` of backup gas on `way_610017101` over the year; larger in colder, more humid climates where frosting loads spend more hours between `cap - q_defrost` and `cap`.
6. Confidence: **high** — **saw**.

---

## Finding 11 — PTAC sizing double-counts `fan_power`, fan-coil fans run 24/7, and WSHP reader hardcodes sea-level pressure and parses loop setpoints from schedule names

1. `openubem/gpusim/us_other_systems.py:249-250, 420, 525-526, 555`
2. Quoted code:
```python
# lines 249-250 (size_ptac_zone)
t_sup = spec["supply_t"] - fan_power / (rho * flow * cp_air(w_in))
load = rho * flow * (enthalpy(t_in, w_in) - enthalpy(t_sup, w_sup)) + fan_power

# line 420 (simulate_fancoil)
fan = sum(z["fan_power"] for z in zones)

# lines 525-526, 555 (read_wshp)
high = float(setpoint[2].split()[-1])
low = float(setpoint[3].split()[-1])
...
"std_baro": 101325.0,
```
3. (a) In `size_ptac_zone`, subtracting `fan_power / (rho * flow * cp_air(w_in))` from `t_sup` already puts `+fan_power` inside `rho * flow * (enthalpy(t_in, w_in) - enthalpy(t_sup, w_sup))`; adding `+ fan_power` again double-counts fan heat (EnergyPlus 23.1 Engineering Reference §21.2). (b) `simulate_fancoil` runs all zone fans continuously regardless of availability or occupancy schedules. (c) `read_wshp` extracts loop setpoints by taking the last space-delimited token of the schedule *name* instead of reading the `Schedule:*` object, and hardcodes sea-level `101325.0 Pa` instead of site barometric pressure from elevation (Engineering Reference §2.2).
4. On `tests/gpusim/fixtures/us_other_ptac.json` zone 0 (`fan_power = 147.6 W`), `size_ptac_zone` gives `cool_cap = 31,378.5 W` (`+0.46%` vs EnergyPlus `31,234.8 W`); removing the second `+ fan_power` gives `31,224.3 W` (`-0.03%` vs EnergyPlus). At 1,600 m elevation (e.g., Denver, `83,430 Pa`), `101,325 Pa` introduces a `-17.7%` error in air volume ratio `vl`. Any WSHP IDF with a schedule name like `"CondLoop_High_SP"` raises `ValueError` in `read_wshp`.
5. `+0.5%` to `+2%` PTAC coil oversizing; up to `~18%` WSHP coil sizing/rating error at high-elevation cities; hard crash on non-numeric schedule names in `read_wshp`; full fan-power overcount during scheduled-off hours in `simulate_fancoil`.
6. Confidence: **high** — **saw** (PTAC sizing), **infer** (`read_wshp` crash/elevation and `simulate_fancoil` off-hours).

---

## Finding 12 — Substepping re-runs `gen_zone_sys_step` after the discarded full-step trial has already overwritten `state[GEN_SZ_STATE_MASS]`

1. `openubem/gpusim/backends/kernel/general_common.h:406, 1122-1171, 1787-1839`
2. Quoted code:
```c
// line 406 (inside gen_zone_sz_step)
state[GEN_SZ_STATE_MASS] = o.mass_run;

// lines 1122-1142, 1163-1168 (gen_step_building; identical in gen_step_zone 1787-1839)
gen_zone_sys_step(..., sz_state, pw, ...);
...
float t_chg = GPUSIM_FABS(zt_new - xm[0]);
if (t_chg > GEN_MAX_ZONE_TEMP_DIFF) {
    ...
    for (int ss = 0; ss < n_sub; ++ss) {
        gen_zone_sys_step(..., sz_state, pws_sub, ...);
```
3. When a full zone timestep changes air temperature by more than `0.3 °C`, both `gen_step_building` and `gen_step_zone` discard the trial step and re-run the timestep in `n_sub` substeps. Because the discarded trial already overwrote `sz_state[GEN_SZ_STATE_MASS]` (`mass_prev`) with `o.mass_run`, the first substep (`ss == 0`) computes the economizer supply setpoint `t_sp = t_z - load / (mass_prev * cp)` (`us_single_zone.h:188`) using the discarded trial's mass flow instead of the previous step's mass flow.
4. Any single-zone building with an economizer during setpoint transitions (`|dT| > 0.3 °C` occurs on `3,599` steps/yr on `half=dev` `way_1005410330`, `5,816` steps/yr on `way_1014146331`, and `6,730` steps/yr on `way_427942809`).
5. Small to moderate error in economizer outdoor-air fraction on the first substep of every setback-recovery cooling step (`mass_prev` jumps prematurely from `0` to full mass flow on `ss == 0`, raising `t_sp` above `t_sp_min` and reducing free cooling).
6. Confidence: **high** on the state overwrite (**saw** code path and trigger counts), **medium** on annual energy impact (**infer**).

---

## Finding 13 — `WaterUse:Equipment` zone moisture model sums `latent_fraction` across fixtures (can exceed `1.0`), allows negative evaporation when supersaturated, and divides by substep `dt_sec`

1. `openubem/gpusim/general_model.py:1556-1564` and `openubem/gpusim/backends/kernel/general_common.h:498-499`
2. Quoted code:
```python
# openubem/gpusim/general_model.py:1556-1564
zd["water_hr"] += np.stack(
    [
        heat_capacity_rate * t_mixed,
        heat_capacity_rate,
        latent_fraction,
        latent_fraction * mass_flow,
    ],
    axis=1,
)
```
```c
// openubem/gpusim/backends/kernel/general_common.h:498-499
float cap = (0.621945f * pws_z / (pb - pws_z) - w_z) * m_zone;
float m_water = GPUSIM_FMIN(water[2] * cap / dt_sec, water[3]);
```
3. EnergyPlus 23.1 Engineering Reference §19.4.4 (Eq. 19.174–19.178, *Zone Sensible and Latent Gains*) evaluates `m_evap = f_lat * min(max(0, W_sat - W_z) * m_zone / dt_zone, m_dot)` independently per `WaterUse:Equipment` object. Summing `latent_fraction` into `water[2]` lets two fixtures in one zone produce `water[2] > 1.0`, violating saturation bounds; leaving `cap` unclamped causes negative `m_water` (water *removing* moisture) if `w_z > w_sat`; and dividing `cap` by `dt_sub_sec` during substepping inflates the saturation-rate cap by `n_sub`.
4. Two `OpenUBEM:ZoneWaterUse` fixtures in zone `Z1`, each with `flow = 0.0001 m3/s` and `latent_fraction = 0.6`: compiled `water_hr[0]` is `[0.0, 0.0, 1.2, 0.12]`, giving `water[2] = 1.2 > 1.0`.
5. Overstates zone evaporation whenever multiple latent water fixtures occupy one zone (up to `N`x the saturation cap for `N` fixtures) and injects unphysical negative moisture if air briefly supersaturates. Latent on the current 928 `half=dev` baseline IDFs (at most one latent `WaterUse:Equipment` per zone).
6. Confidence: **high** — **saw** (`water_hr[0]` sum), **infer** (supersaturation and substep scaling).

---

## Finding 14 — `Zone` multiplier reads field 5 (`Type`) instead of field 6 (`Multiplier`), and `expose_us_roofs` can rewrite comments instead of `NoSun`/`NoWind`

1. `openubem/gpusim/us_other_energy.py:477` and `openubem/gpusim/us_adapter.py:521-522`
2. Quoted code:
```python
# openubem/gpusim/us_other_energy.py:477
mult = max(1.0, _float_field(obj, 5, 1.0))

# openubem/gpusim/us_adapter.py:521-522
piece = re.sub(r"\bNoSun\b", "SunExposed", piece, count=1, flags=re.I)
pieces[i] = re.sub(r"\bNoWind\b", "WindExposed", piece, count=1, flags=re.I)
```
3. (a) In EnergyPlus 23.1 IDD, `Zone` field 5 is `Type` (`1`), while `Multiplier` is field 6 (and `general_model.py` ignores `Zone` `Multiplier` altogether). (b) `expose_us_roofs` runs `re.sub(..., count=1)` on raw `piece` with `!` comments still present, so any comment or surface name mentioning `NoSun`/`NoWind` before the exposure fields gets rewritten while leaving the actual `NoSun`/`NoWind` fields untouched and still incrementing `changed += 1`.
4. (a) A synthetic zone with `Type=2, Multiplier=5` and 1 kW continuous lighting: `compute_other_energy` returns `17,520 kWh` (`2x`) instead of `43,800 kWh` (`5x`). (b) A `BuildingSurface:Detailed` roof whose line 1 comment reads `Roof_1, !- Name (formerly NoSun / NoWind)` followed by `NoSun,` and `NoWind,`: `expose_us_roofs` returns `changed = 1`, rewrites the comment to `!- Name (formerly SunExposed / WindExposed)`, and leaves `NoSun,` and `NoWind,` unchanged.
5. Wrong scaling (`Type/Multiplier` ratio) on any multi-storey IDF using `Zone` multipliers (latent on current `half=dev` IDFs, which all have `Type=1, Multiplier=1`); silently leaves roofs unexposed while reporting them fixed if an IDF comment contains `NoSun`/`NoWind`.
6. Confidence: **high** — **saw**.

---

## Finding 15 — Five U.S. tests pass even when the code they test is broken

1. `tests/gpusim/test_us_gpusim_adaptation.py:174-180` (and `216-354`), `tests/gpusim/test_us_other_energy.py:116-136, 500-504`, `tests/test_us_interior_walls.py:131-152`, `tests/gpusim/test_us_other_systems.py:80-86`, and `tests/gpusim/test_us_single_zone_kernel.py:69-82`
2. Quoted code:
```python
# tests/gpusim/test_us_gpusim_adaptation.py:174-180
mod_text, changed = apply_retrofit_measures_to_idf_text(
    adapted, ("lighting_led", "infiltration_airtightness"), "SmallOffice", specs,
)
assert changed is True

# tests/gpusim/test_us_other_energy.py:500-504 (and line 136: assert res.refrigeration_rack_elec_kwh > 0.0)
fake_res = SimpleNamespace(zone_names=["Z1"], zone_mean_air_temp_c=temps)
out = us_gpusim_runner._zone_hourly_temps(fake_res, 0, 1, passed_sph)

# tests/test_us_interior_walls.py:132-143
monkeypatch.setenv(SWITCH, "0")
idf, text = _build(name)
...
report = repair_idf_file(source, tmp_path / "after.idf")

# tests/gpusim/test_us_other_systems.py:86
assert_close(got, ref, ("fan", "cooling", "gas"), 0.04, 20.0)

# tests/gpusim/test_us_single_zone_kernel.py:74-82
U.size = lambda *a, **k: sized
G._size_single_zone(row, info, peaks)
kernel(row.ctypes.data, float(sized["oa_fraction"]), x.ctypes.data, n, out.ctypes.data)
```
3. Each test misses the real failure mode of the code it guards:
   - `test_retrofit_measures_reduce_loads_on_adapted_idf` bundles `lighting_led` with `infiltration_airtightness` (`lighting_led` alone makes `changed=True`), and `test_retrofit_patch_matches_full_recompile` compares two paths that both call the broken `_apply_infiltration_measure`, so both pass while Finding 1 disables infiltration on 100% of buildings.
   - `test_zone_hourly_temps_averages_subhourly_without_truncation` mocks `zone_names=["Z1"]` without `building_id::`, hiding Finding 2; and `test_other_energy_...` sets anti-sweat power to `0`, omits fields 30–35, uses `Outdoors`, and only checks `> 0.0`, hiding all four bugs in Finding 5.
   - `test_switch_off_shows_the_fault_and_file_repair_removes_it` leaves `OPENUBEM_WALL_ORIENTATION_FIX` at its default (`"1"`), so `before.idf` already has outward-facing walls and `report["reversed_walls"] == 0`; the entire vertex-reversal code (`openubem/idf/interior_walls.py:162-168`), which reverses half the paired walls on existing U.S. IDFs, is never executed.
   - `test_ptac` uses an absolute tolerance floor of `20.0 kWh` when `ref["fan"] = 14.96 kWh`, so a broken fan model returning `0.0 kWh` (`-100%`) or `34.9 kWh` (`+133%`) still passes; and `read_wshp`, `read_fancoil`, `read_ptac` have zero test coverage.
   - `test_kernel_matches_python_model` monkey-patches `U.size` over dummy `peaks = 1.0` (never checking peak-unpacking indices in `G._size_single_zone`) and invokes `us_sz_step` via an isolated C wrapper instead of `gen_zone_sz_step` (never exercising `gen_zone_sz_sizing`, substepping, or humidity integration in `general_common.h`).
4. Running the full scoped test suite (`PYTHONDONTWRITEBYTECODE=1 ENERGYPLUS_PATH=/Applications/EnergyPlus-23-1-0 .venv/bin/pytest ...`): all five tests pass today despite Findings 1, 2, 5, 8, 11, and 12; `repair_idf_file` inside `test_us_interior_walls.py` prints `{'paired_walls': 36, 'reversed_walls': 0, 'removed_windows': 36, 'unpaired': 0}`; `test_ptac` has `ref['fan'] = 14.959 kWh < 20.0 kWh`.
5. Critical regressions in infiltration retrofits (`100%` broken), zone-temp coupling (`0%` matched), refrigeration parsing, wall reversal on legacy IDFs, PTAC fan power (`±100%`), and single-zone kernel integration slip straight through CI undetected.
6. Confidence: **high** — **saw**.
