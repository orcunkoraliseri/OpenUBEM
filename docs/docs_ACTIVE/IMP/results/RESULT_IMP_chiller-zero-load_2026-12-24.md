# Why EnergyPlus 23.1 Runs the Chiller When Cooling Coil Load Is Zero

**Provenance tags:** Every statement below is marked `[READ]` (read directly in EnergyPlus v23.1.0 source, expanded IDF, existing dev-only `way_265424435`/`way_161849936` outputs, engine files in `t26c`, or our two diagnostic EnergyPlus runs), `[RECALLED]`, or `[GUESSED]`.
**How source was read `[READ]`:** EnergyPlus tag `v23.1.0` C++ source files were downloaded via `curl -sL` from `https://raw.githubusercontent.com/NREL/EnergyPlus/v23.1.0/src/EnergyPlus/...` (following GitHub's redirect to `NatLabRockies/EnergyPlus` at tag `v23.1.0`) to `/private/tmp/imp_ep_src/` and cross-checked against `/Applications/EnergyPlus-23-1-0` (`EnergyPlus, Version 23.1.0-87ed9199d4`).
**Dev-only check `[READ]`:** Filtered `/private/tmp/claude-501/s/033627742012/scratchpad/us_key.csv` on `half=dev` first; both `way_265424435` (TallBuilding, NYC) and `way_161849936` (SuperTallBuilding, NYC) are `half=dev`.

---

## Short Answer

It is a **numerical tolerance mismatch inside EnergyPlus 23.1** between the economizer solver (`Controller:OutdoorAir`, tolerance `1e-4 °C`) and the autosized cooling-coil water valve controller (`Controller:WaterCoil`, tolerance inversely proportional to coil design water flow: `1.665e-5 °C` on `way_265424435` and `1.749e-6 °C` on `way_161849936`) `[READ]`.

During modulating economizer hours when return air is moister than outdoor air, the economizer's Regula Falsi solver stops slightly warm (`0 < T_mix - T_sp < 1e-4 °C`) `[READ]`. Whenever that warm residual exceeds the coil controller's tighter autosized tolerance, the valve cracks open to `~8e-6 kg/s` (`~0.3 W` coil load) `[READ]`. Because `8e-6 kg/s` exceeds the plant loop's `1e-9 kg/s` turn-on threshold, the intermittent constant-speed CHW pump starts at full flow, injects `6.58 kW` (`way_265424435`) or `62.6 kW` (`way_161849936`) of pump heat into the loop, and turns on the condenser pump and chiller `[READ]`. Because the chiller has `Minimum Part Load Ratio = 0` and `Minimum Unloading Ratio = 0.25`, it runs continuously (`CyclingRatio = 1.0`) at `PLR = 0.25` to remove its own pump heat (`47.9 kW` on `way_265424435`; `456 kW` on `way_161849936`) `[READ]`.

Changing **only** `Controller Convergence Tolerance` on `way_265424435`'s cooling coil controller from `autosize` (`1.66510e-5 °C`) to `0.001 °C` in our diagnostic Run 2 cut `<= 1 W` zero-coil chiller hours from **723 h (17.01 MWh) to 0 h (0.00 MWh)**, cut `<= 10 W` zero-coil timesteps from **2,462 (18.32 MWh) to 2 (0.002 MWh)**, lowered annual chiller electricity from **255.56 to 237.21 MWh (-18.35 MWh)** and pumps from **102.10 to 94.52 MWh (-7.58 MWh)**, while changing annual cooling coil load by only **0.002%** (`1,044.44` vs `1,044.42 MWh`) `[READ]`.

---

## 1. Hypotheses, Ranked by Likelihood

### Rank 1 (Primary — Confirmed, 99.99% of `<= 10 W` zero-coil chiller energy)
**Economizer vs. autosized coil-controller tolerance mismatch, amplified by constant-speed pump heat and zero minimum-PLR chiller unloading `[READ]`.**

- **Why mixed air lands slightly warm (`T_mix > T_sp`):** When modulating (`OutAirMinFrac < OutAirSignal < 1`), `Controller:OutdoorAir` solves `T_sp - T_mix(x) = 0` using enthalpy-moisture mixing (`PsyTdbFnHW`) and Regula Falsi with accuracy `Acc = 1e-4 °C` `[READ]`. Because moist warm return air has higher specific heat than dry cold outdoor air (`c_p(W) = 1004.84 + 1858.95 W`), `T_mix(x)` is strictly concave in outdoor-air fraction `x`, so `f(x) = T_sp - T_mix(x)` is strictly convex `[READ]`. Regula Falsi therefore converges monotonically from the warm side (`T_mix > T_sp`), stopping as soon as `0 < T_mix - T_sp < 1e-4 °C` `[READ]`.
- **Why it happens in only part of modulating hours:**
  - When outdoor air is moister than return air (`w_oa >= w_ret`, 1,564 of 18,707 modulating timesteps on `way_265424435`), curvature flips, `T_mix <= T_sp`, and the valve stays closed (`0` chiller-on timesteps) `[READ]`.
  - When `w_ret > w_oa`, the valve stays closed whenever the Regula Falsi residual falls at or below `Offset` (`|T_mix - T_sp| <= 1.66510e-5 °C` on `way_265424435`) `[READ]`. On `n = 1` or `n = 2` Regula Falsi steps, the residual scales with `(w_ret - w_oa)` and `(T_ret - T_oa)`: only when it lands inside the window **`Offset < T_mix - T_sp < 1e-4 °C`** does the coil valve open `[READ]`. Across all 18,707 clean modulating timesteps of `way_265424435`, this exact Regula Falsi rule classifies chiller ON vs OFF with **99.43% accuracy** (`2,250` TP, `16,351` TN, `2` FP, `104` boundary sub-timestep FN) `[READ]`.
  - Sub-hourly transition hours (e.g., `H07` morning warm-up, `H19–H20` evening; 192 of 2,462 zero-coil timesteps = `0.386 MWh` on `way_265424435`) are the same mechanism firing on 1–5 one-minute HVAC sub-timesteps inside a 10-minute zone timestep; all 192 disappeared when `Offset` was raised to `0.001 °C` `[READ]`.
- **Why tall NY offices dominate and PackagedVAV passes:** `SizeController` autosizes `Offset = min(0.001, 0.001 / (2100 * V_w_max))` `[READ]`. Small coils cap at `0.001 °C > 1e-4 °C` and never trigger `[READ]`. `way_265424435` (`V_w_max = 0.02860 m³/s`) gets `Offset = 1.66510e-5 °C` (`18.3 MWh/yr` chiller + `7.6 MWh/yr` pumps) `[READ]`. `way_161849936` (`V_w_max = 0.27230 m³/s`, ~10× larger) gets `Offset = 1.74879e-6 °C` (~10× tighter), catching almost every dry-OA modulating hour (`554 MWh/yr` chiller; 346 zero-coil hours in January vs 154 on `way_265424435`) `[READ]`. PackagedVAV uses a DX coil with no `Controller:WaterCoil` or CHW loop `[READ]`.
- **Why a `0.3 W` coil leak runs the whole plant at 25% unloading:** Right at `Offset`, coil load is `~0.3 W` (`way_265424435`) to `~1–9 W` (`way_161849936`), requiring `m_cc_w ~ 8e-6 kg/s` (almost size-invariant because `m_air * Offset` cancels `V_w_max`) `[READ]`. Because `m_cc_w >= 1e-9 kg/s` (`MassFlowTolerance`), the intermittent constant-speed CHW pump starts at full rated flow (`28.60 kg/s`), bypassing 99.97% of water while adding `ShaftPower = 7,306.5 * 0.9 = 6,576 W` of fluid heat `[READ]`. That raises chiller entering water from `6.67 °C` to `6.725 °C`, creating a `6,576 W` chiller load `[READ]`. With `MinPartLoadRat = 0` and `MinUnloadRat = 0.25`, `ChillerCyclingRatio` stays `1.0` and `PartLoadRat` clamps to `0.25` (`47.9 kW` chiller + `7.3 kW` CHW pump + `12.5 kW` condenser pump) `[READ]`.

### Rank 2 (Minor Secondary — Confirmed, ~0.4% of `<= 100 W` zero-coil energy)
**Linear dry-bulb pre-check skipping `SolveRoot` at the minimum-OA boundary `[READ]`.**

- Before calling `SolveRoot`, `CalcOAEconomizer` computes a dry-bulb-only `OutAirSignal = (RetTemp - MixSetTemp) / (RetTemp - InletTemp)` and clamps it to `[OutAirMinFrac, 1.0]` `[READ]`. Only if `OutAirSignal > OutAirMinFrac && OutAirSignal < 1.0` does it enter `SolveRoot` (and if `SolFla < 0`, it falls back to linear `OutAirSignal`) `[READ]`. Right at the `OutAirMinFrac` boundary, linear `OutAirSignal <= OutAirMinFrac` skips `SolveRoot`, yet enthalpy mixing in `CalcOAMixer` (`c_p,ret > c_p,oa`) produces `T_mix - T_sp ≈ +0.002 to +0.005 °C` (`24–91 W` coil load) `[READ]`. In Run 2 (`Offset = 0.001 °C`), this left only 13 timesteps (`0.083 MWh` chiller, e.g., `4/07 21:30`: `oaF = oaMin = 0.1795`, `T_mix - T_sp = +3.02e-3 °C`, `coil = 51 W`, `chiller = 47.9 kW`) `[READ]`.

### Rank 3 (Ruled Out)
**Plant loop self-latching from pump heat or loop thermal capacitance with zero coil flow (`m_cc_w = 0`) `[READ]`.**

- On `OpenUBEM_CHW_Loop`, supply-side `Chiller:Electric:EIR` has `FlowPriority = TakesWhatGets` and `Intermittent` `Pump:ConstantSpeed` has `FlowPriority = NeedyIfLoopOn`; only `Coil:Cooling:Water` has `NeedyAndTurnsLoopOn` `[READ]`. When `m_cc_w < 1e-9 kg/s`, `SetupLoopFlowRequest` forces `flowRequestFinal = 0.0` regardless of loop water temperature `[READ]`. Confirmed in Run 1: `0` of `2,462` zero-coil chiller-ON timesteps had `m_cc_w < 1e-9 kg/s` `[READ]`.

### Rank 4 (Ruled Out)
**Setpoint mismatch between `Mixed Air Outlet` and `Cooling Coil Outlet` (`SetpointManager:MixedAir` fan-rise lag) `[READ]`.**

- In `expanded.idf`, `SetpointManager:MixedAir` targets `NodeList: way/265424435_VAV_Sys Mixed Air Nodes`, which writes the exact same `SetPt` to both `Cooling Coil Outlet` and `Mixed Air Outlet` `[READ]`. Confirmed in Run 1: `T_mix_sp == T_cc_sp` identically at all 52,560 timesteps `[READ]`.

---

## 2. Exact EnergyPlus `v23.1.0` Source Locations `[READ]`

### Rank 1 (full causal chain, 6 links)
1. **Economizer solver accuracy `1e-4 °C` & convex Regula Falsi:**
   - `src/EnergyPlus/MixedAir.cc`, `OAControllerProps::CalcOAEconomizer`, L4231: `Real64 constexpr Acc(0.0001);`
   - `MixedAir.cc`, L4408–4429: when `OutAirSignal > OutAirMinFrac && OutAirSignal < 1.0` and `OASys.NumComponents == 1` (confirmed in `expanded.idf`: only `OutdoorAir:Mixer`), calls `General::SolveRoot(state, Acc, MaxIte, SolFla, OASignal, f, OutAirMinFrac, 1.0);` with residual `Node(this->MixNode).TempSetPoint - Psychrometrics::PsyTdbFnHW(MixEnth, MixHumRat)` (L4425–4426).
   - `src/EnergyPlus/General.cc`, `SolveRoot`, L218 & L261: Regula Falsi update `XTemp = (Y0 * X1 - Y1 * X0) / DY;` stops as soon as `if (std::abs(YTemp) < Eps)` (`Eps = 1e-4 °C`).
   - `src/EnergyPlus/Psychrometrics.hh`, `PsyTdbFnHW`, L752–753: `return (H - 2.50094e6 * W) / (1.00484e3 + 1.85895e3 * W);` (makes `T_mix(x)` concave when `w_ret > w_oa`).
2. **Cooling coil controller autosized tolerance (`Offset` shrinks inversely with design water flow):**
   - `src/EnergyPlus/HVACControllers.cc`, `SizeController`, L1272–1283:
     `ControllerProps.Offset = (0.001 / (2100.0 * max(ControllerProps.MaxVolFlowActuated, SmallWaterVolFlow))) * (DataConvergParams::HVACEnergyToler / 10.0);`
     `ControllerProps.Offset = min(0.1 * DataConvergParams::HVACTemperatureToler, ControllerProps.Offset);`
   - `src/EnergyPlus/DataConvergParams.hh`, L74 & L77: `HVACTemperatureToler(0.01);`, `HVACEnergyToler(10.0);` → `Offset = min(0.001, 4.7619e-7 / V_w_max)`.
   - `HVACControllers.cc`, `InitController`, L1076–1082 & L1231: configures reverse-action controller with `Slope::Decreasing`, `ATolY = ControllerProps(ControlNum).Offset`, and `DeltaSensed = SensedValue - SetPointValue`.
3. **Valve opens whenever `T_mix - T_sp > Offset`:**
   - `src/EnergyPlus/RootFinder.cc`, `CheckMinConstraint`, L915–916: for `Slope::Decreasing`, `if (RootFinderData.MinPoint.Y <= 0.0)` returns `true` (fails whenever `T_mix > T_sp`).
   - `RootFinder.cc`, `CheckRootFinderConvergence`, L1000: `if (std::abs(Y) <= RootFinderData.Controls.ATolY)` (fails whenever `T_mix - T_sp > Offset`, forcing Brent root-finder to open the water valve).
   - `src/EnergyPlus/WaterCoils.cc`, `CoolingCoil`, L4001–4002: runs for any `InletWaterMassFlowRate > 0.0` (no minimum water flow fraction cutoff for `Coil:Cooling:Water` `DetailedAnalysis`).
   - `src/EnergyPlus/PlantUtilities.cc`, `SetActuatedBranchFlowRate`, L320: writes `a_node.MassFlowRateRequest = CompFlow;`.
4. **Plant loop turns ON at `>= 1e-9 kg/s` and starts constant-speed pump at full flow:**
   - `src/EnergyPlus/Plant/PlantManager.cc`, L3918–3920: `CoilWaterCooling` gets `FlowPriority = LoopFlowStatus::NeedyAndTurnsLoopOn`.
   - `src/EnergyPlus/DataBranchAirLoopPlant.hh`, L64: `constexpr Real64 MassFlowTolerance(0.000000001);` (`1e-9 kg/s`).
   - `src/EnergyPlus/Plant/LoopSide.cc`, `HalfLoopData::SetupLoopFlowRequest`, L945–946, L1019–1020, L1081–1086, L1095: inlet `PumpConstantSpeed` sets `ThisBranchFlowRequestNeedIfOn = max(..., this_pump.MassFlowRateMax)`; whenever `(this_loop_side.flowRequestNeedAndTurnOn + other_loop_side.flowRequestNeedAndTurnOn) >= MassFlowTolerance`, `flowRequestFinal = max(flowRequestNeedAndTurnOn, flowRequestNeedIfOn)`, driving `LoopFlow` to full pump rated flow (`28.60 kg/s`).
5. **Pump shaft heat loads the chiller:**
   - `src/EnergyPlus/Pumps.cc`, `CalcPumps`, L1814, L1994–1995: `ShaftPower = Power * MotorEffic;` and `PumpHeattoFluid = ShaftPower + (Power - ShaftPower) * FracMotorLossToFluid;`.
   - `src/EnergyPlus/HVACInterfaceManager.cc`, `UpdateHalfLoopInletTemp`, L585 & L591/L610–615: adds `PumpHeat = PlantLoop(LoopNum).LoopSide(TankOutletLoopSide).TotalPumpHeat` to the supply-side inlet water temperature.
   - `src/EnergyPlus/Plant/LoopSide.cc`, `HalfLoopData::EvaluateLoopSetPointLoad`, L747–755 & L844 (`DataPlant.hh:83`, `LoopDemandTol = 0.1 W`): `LoadToLoopSetPoint = SumMdot * Cp * (LoopSetPointTemperature - WeightedInletTemp)`.
6. **Chiller runs continuously at minimum unloading (`PLR = 0.25`) and starts the condenser pump:**
   - `src/EnergyPlus/ChillerElectricEIR.cc`, `ElectricEIRChillerSpecs::calculate`, L2170–2177:
     `if (PartLoadRat < this->MinPartLoadRat) FRAC = min(1.0, (PartLoadRat / this->MinPartLoadRat));`
     `this->ChillerCyclingRatio = FRAC;`
     `PartLoadRat = max(PartLoadRat, this->MinUnloadRat);`
     With `MinPartLoadRat = 0` and `MinUnloadRat = 0.25` (from `HVACTEMPLATE:PLANT:CHILLER`), `FRAC = 1.0` and `PartLoadRat = 0.25` for any positive evaporator load.
   - `PlantManager.cc`, L3664–3667: condenser-side `Chiller_ElectricEIR` has `FlowPriority = NeedyAndTurnsLoopOn`, starting `OpenUBEM_CHW_Loop CndW Supply Pump` (`12.5 kW`) whenever the chiller runs.

### Rank 2
- `MixedAir.cc`, `OAControllerProps::CalcOAEconomizer`, L4279, L4299, L4408, L4430–4431: `OutAirSignal = (RetTemp - MixSetTemp) / (RetTemp - InletTemp)` clamped to `[OutAirMinFrac, 1.0]`; `if (OutAirSignal > OutAirMinFrac && OutAirSignal < 1.0 ...)` skips `SolveRoot` when linear `OutAirSignal <= OutAirMinFrac`, or falls back `if (SolFla < 0) OASignal = OutAirSignal;`.
- `MixedAir.cc`, `CalcOAMixer`, L4666–4667: `MixTemp = PsyTdbFnHW(MixEnthalpy, MixHumRat)`.

### Rank 3
- `PlantManager.cc`, L3670 (`Chiller_ElectricEIR` supply side: `TakesWhatGets`), L3895 (`PumpConstantSpeed` default: `NeedyIfLoopOn`), `Pumps.cc`, L1492–1494 (only `PumpControlType::Continuous` upgrades pump to `NeedyAndTurnsLoopOn`), `LoopSide.cc`, L1081–1083 (`flowRequestFinal = 0.0` when `NeedAndTurnOn < 1e-9 kg/s`).

### Rank 4
- `SetPointManager.cc`, `DefineMixedAirSetPointManager::calculate`, L6657: computes one `this->SetPt = Node(RefNode).TempSetPoint - (Node(FanOutNode).Temp - Node(FanInNode).Temp)` and applies it to every node in `way/265424435_VAV_Sys Mixed Air Nodes` (`expanded.idf`).

---

## 3. One-Run EnergyPlus Tests & Our Observed Results `[READ]`

### Test for Rank 1 (and Rank 2 / 3 / 4 simultaneously)
- **Single-run intervention test:** Take `expanded.idf` of `way_265424435` (or any affected CHW VAV building), change **only** `Controller:WaterCoil` field `Controller Convergence Tolerance` from `autosize` to `0.001` (`> Acc = 1e-4 °C`), and request at `Timestep` frequency:
  - `Cooling Coil Total Cooling Rate` (cooling coil)
  - `Chiller Electricity Rate`, `Chiller Evaporator Cooling Rate`, `Chiller Part Load Ratio`, `Chiller Cycling Ratio` (chiller)
  - `Pump Electricity Rate`, `Pump Fluid Heat Gain Rate` (CHW and condenser pumps)
  - `System Node Temperature`, `System Node Setpoint Temperature`, `System Node Mass Flow Rate`, `System Node Humidity Ratio` (Mixed Air Outlet, Cooling Coil Outlet, Air Loop Inlet, Outside Air Inlet, Cooling Coil ChW Inlet, Chiller ChW Inlet)
  - `Air System Outdoor Air Flow Fraction`, `Air System Outdoor Air Minimum Flow Fraction` (air loop)
- **Confirm / reject rules:**
  - **Rank 1 confirmed** if (a) baseline zero-coil chiller-ON timesteps satisfy `m_cc_w >= 1e-9 kg/s` and `Offset < T_mix - T_sp < 1e-4 °C` while modulating chiller-OFF timesteps have `T_mix - T_sp <= Offset`, AND (b) setting `Controller Convergence Tolerance = 0.001` eliminates `~99%+` of `<= 10 W` zero-coil chiller and pump energy while leaving total cooling coil load unchanged (`< 0.1%`). Rejected if zero-coil chiller energy stays substantial with `Offset = 0.001`.
  - **Rank 2 confirmed** if the few remaining `<= 100 W` chiller-ON timesteps under `Offset = 0.001` sit at `oa_frac ≈ oa_min` with `T_mix - T_sp ~ +1e-3 to +5e-3 °C`; rejected if none occur at `oa_frac ≈ oa_min`.
  - **Rank 3 confirmed** if any zero-coil chiller-ON timestep has `m_cc_w < 1e-9 kg/s` (rejected if 0).
  - **Rank 4 confirmed** if `T_mix_sp != T_cc_sp` on zero-coil chiller-ON timesteps (rejected if identically equal).

### Actual results from our two runs on `way_265424435` (`/private/tmp/imp_chiller_zero_load/`) `[READ]`
- **Run 1 (`run1_baseline`, exact `expanded.idf`, `Offset = autosize = 1.66510e-5 °C`):**
  - Annual meters: `Cooling:Electricity = 255.557 MWh`, `Pumps:Electricity = 102.104 MWh` (CHW `32.676`, CndW `55.882`), `Coil Total Cooling = 1,044.439 MWh`, `Fans = 445.201 MWh`, `Heating Gas = 342.739 MWh`.
  - Zero-coil timesteps (`coil <= 10 W`, `chiller > 1 W`): **2,462 timesteps** (`18.317 MWh` chiller, `2.793 MWh` CHW pump, `4.776 MWh` condenser pump). **100% (2,462/2,462)** had `m_cc_w >= 1e-9 kg/s`; **0/2,462** had `T_mix - T_cc_sp > 1e-4 °C`; **2,270/2,462** (`17.931 MWh`, 97.9%) had zone-timestep `T_mix - T_cc_sp > 1.66510e-5 °C` (the remaining 192 = `0.386 MWh` were 1-minute HVAC sub-timestep crossings).
  - Modulating chiller-OFF timesteps (`16,591`): `0/16,591` had `m_cc_w > 0`; `max(T_mix - T_cc_sp) = +1.664692e-5 °C` (`0/16,591` above `1.66510e-5 °C`).
  - `T_mix_sp == T_cc_sp` at all 52,560 timesteps.
- **Run 2 (`run2_tol_0p001`, 1 line changed: `Controller Convergence Tolerance = 0.001`):**
  - Annual meters: `Cooling:Electricity = 237.211 MWh` (**-18.346 MWh / -7.18%**), `Pumps:Electricity = 94.524 MWh` (**-7.580 MWh / -7.42%**: CHW `-2.797 MWh`, CndW `-4.783 MWh`), `Coil Total Cooling = 1,044.418 MWh` (**-0.002%**), `Fans = 445.195 MWh` (**-0.001%**), `Heating Gas = 342.740 MWh` (**+0.0003%**).
  - Zero-coil `<= 1 W` chiller hours dropped from **723 h (`17.009 MWh`) → 0 h (`0.000 MWh`)** (`-100%`).
  - Zero-coil `<= 10 W` timesteps dropped from **2,462 (`18.317 MWh`) → 2 (`0.002 MWh`)** (`-99.99%`).
  - Remaining `<= 100 W` timesteps: **13 (`0.083 MWh`)**, all Rank 2 min-OA boundary enthalpy steps (`T_mix - T_sp ≈ +1.8e-3 to +5.3e-3 °C`, `24–91 W`).

---

## 4. Exact Physics / Solver Form to Implement (Zero Fitted Factors)

**Important caveat `[READ]`:** This gap is an EnergyPlus 23.1 numerical tolerance mismatch (`~0.3 W` coil load triggering `47.9 kW` chiller false-loading + `19.8 kW` pumps), not physical space cooling. If the goal is **exact EnergyPlus 23.1 parity** on untouched `HVACTemplate` IDFs with zero fitted parameters, implement the exact three equations below in `us_vav.py` (`outdoor_air_and_mixed_air_step`, `chw_cooling_coil_step`, `simulate_vav_step`) and `backends/kernel/us_vav.h` (`us_vav_chw_coil`, `us_vav_system_step`). (Alternatively, if reference IDFs may be fixed, setting `Controller Convergence Tolerance = 0.001` removes the artifact at its source, as Run 2 proved.)

### A. Autosized coil-controller tolerance (`HVACControllers.cc:1280-1283`) `[READ]`
Compute once per CHW system from design coil water flow `V_w_max = sizes.chw_flow_m3_s` (store in `us_vav.h` parameter array `p[]`):
$$\Delta T_{\text{tol}} = \min\!\left(0.001,\; \frac{0.001}{2100.0 \cdot \max(V_{w,\max},\, 10^{-9})}\right)\;[\text{K}]$$

### B. Exact `float32`-safe Regula Falsi mixed-air residual (`MixedAir.cc:4231,4279,4408-4432`, `General.cc:218,261`, `Psychrometrics.hh:753`) `[READ]`
Do **not** compute `PsyTdbFnHW(MixEnth, MixHumRat) - t_cc_sp` directly in `float32` (`us_vav.h`): at `15.5 °C`, `float32` subtraction ULP is `~2–4e-6 K`, comparable to `way_161849936`'s `1.75e-6 K` tolerance. Because `T_mix(x)` is a Möbius (linear-fractional) function of OA fraction `x`, Regula Falsi contracts in exact closed form with **zero cancellation error even in `float32`** (verified against EnergyPlus `float64` to `~1e-5` relative error):

Given `t_ret`, `w_ret`, `t_oa`, `w_oa`, `t_cc_sp`, `x0 = m_oa_min / m_sys`:
1. Moist-air specific heats:
   `c_r = 1004.84 + 1858.95 * max(w_ret, 1e-5)`, `c_o = 1004.84 + 1858.95 * max(w_oa, 1e-5)`.
2. When economizer is active (`diff_dry_bulb_econ && t_oa < t_ret && t_ret - t_oa > 1e-4`), compute linear pre-check `f_lin = (t_ret - t_cc_sp) / (t_ret - t_oa)`:
   - **If `f_lin <= x0` (clamped at min OA — captures Rank 2):**
     `x = x0`, `dt_res = ((1 - x)*c_r*(t_ret - t_cc_sp) + x*c_o*(t_oa - t_cc_sp)) / ((1 - x)*c_r + x*c_o)`.
   - **If `f_lin >= 1.0` (100% OA, loaded cooling):**
     `x = 1.0`, `dt_res = t_oa - t_cc_sp`.
   - **If `x0 < f_lin < 1.0` (modulating — captures Rank 1):**
     Compute exact root `K = c_r*(t_ret - t_cc_sp) + c_o*(t_cc_sp - t_oa)`, `x_star = c_r*(t_ret - t_cc_sp) / K`.
     - If `x_star <= x0` or `x_star >= 1.0` (matches `SolFla == -2` fallback to `f_lin`): use `x = f_lin` and the formula in the `f_lin <= x0` branch.
     - Else if `c_r <= c_o` (`w_ret <= w_oa`): Regula Falsi approaches from the cold side (`T_mix <= T_cc_sp`), so set `x = x_star`, `dt_res = 0.0`.
     - Else (`c_r > c_o`): set `D_star = (1 - x_star)*c_r + x_star*c_o`, `dc = c_r - c_o`, `rho = (1 - x_star)*dc / D_star`, `delta = x_star - x0`. Iterate up to 8 times (exits in 1–2 steps):
       `delta *= rho; dt_res = (K * delta) / (D_star + dc * delta); if (dt_res < 1.0e-4) break;`
       and `x = x_star - delta`.
   - Set `w_mix = x*w_oa + (1 - x)*w_ret` and `t_mix = t_cc_sp + dt_res`.
3. When economizer is inactive (`!econ || t_oa >= t_ret`): use `x = x0` and exact enthalpy `dt_res` above.

### C. Coil threshold and plant turn-on (`RootFinder.cc:916,1000`, `LoopSide.cc:1081-1087`, `DataBranchAirLoopPlant.hh:64`) `[READ]`
- In `chw_cooling_coil_step` (`us_vav.py:1689`) and `us_vav_chw_coil` (`us_vav.h:367`): for CHW coils, replace `t_in <= t_sp + 1.0e-4` with `dt_res <= offset_k` (keep `1.0e-4` for DX coils). When `0 < dt_res` and `dt_res > offset_k` (including tiny `dt_res < 1e-4`), compute `q_tot` (sensible `m_sys * cp_in * dt_res` when `t_cond >= t_dp`, or full wet/dry coil balance when loaded).
- Estimate coil water mass flow `m_cc_w = q_tot / (4186.0 * max(t_mix - t_chw, 0.5))`.
- In `simulate_vav_step` (`us_vav.py:1897`) and `us_vav_system_step` (`us_vav.h:593`): replace the arbitrary `q_tot > 1.0` plant switch with EnergyPlus's exact turn-on condition:
  `cool_on = (m_cc_w >= 1.0e-9)` (i.e., `dt_res > offset_k` and coil requests `>= MassFlowTolerance`).
- Once `cool_on` is true, the engine's existing pump heat (`chw_w * motor_eff`), condenser pump (`cnd_w`), and chiller unloading (`min_plr = 0`, `min_unload = 0.25` → `cyc = 1.0`, `plr = 0.25`) already match EnergyPlus with no extra parameters `[READ]`.

**Hourly validation check `[READ]`:** Evaluated on Run 1's hourly-mean air states for `way_265424435` with zero fitted parameters, this exact form predicts **17.44 MWh** of zero-coil chiller electricity vs **17.56 MWh** actual in EnergyPlus (within **0.7%**). (Note: `general_common.h:678` already tracks zone `w_avg` into `w_ret`; accuracy across other buildings depends on the engine's zone latent balance reproducing `w_ret - w_oa` `[GUESSED]`.)
