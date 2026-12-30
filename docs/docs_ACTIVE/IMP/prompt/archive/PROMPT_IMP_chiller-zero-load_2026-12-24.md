# Why does EnergyPlus 23.1 run the chiller when the cooling coil load is zero?

You are an external evaluator. You have read access to /Users/orcunkoraliseri/Desktop/OpenUBEM (branch roof-sun-fix-2026-12), on this Mac.

## Rules
- Read-only: change no project file, no commit.
- Write the result only to docs/docs_ACTIVE/IMP/results/RESULT_IMP_chiller-zero-load_2026-12-24.md.
- Never open docs/resources/UK/ or ~/.ssh.
- Never open or use buildings with half=heldout in us_key.csv (/private/tmp/claude-501/s/033627742012/scratchpad/us_key.csv). Filter on half=dev before reading anything else.
- Nothing about Cape Town leaves this Mac.
- At most 2 EnergyPlus runs, in a new folder under /private/tmp. Copy inputs there.
- Copy no GPL code.
- The manager checks every claim. Nothing is merged directly.

## Facts
- We wrote our own engine and compare it with EnergyPlus 23.1 on 60 U.S. development buildings (VAV and PackagedVAV).
- Pooled difference: cooling -8.7 %, pumps -13.6 %. Heating -2.4 %, fans -0.3 %, total -0.3 %.
- PackagedVAV passes. The gap is only in chilled-water VAV (cooling -12.5 %, pumps -13.5 %), mostly tall New York offices.
- EnergyPlus runs the chiller and its pumps in hours where the reported cooling coil load is zero.
- In those hours the economizer holds the coil inlet at setpoint. The chiller sits at minimum unloading, loaded by pump heat.
- way_161849936: EnergyPlus chiller 3,055 MWh, of which 554 MWh in zero-coil hours. Engine 2,449 MWh. Loaded hours: 2,501 vs 2,449 (-2 %).
- way_265424435: EnergyPlus 255.6 MWh, of which 17.6 MWh in zero-coil hours. Engine 230 MWh. Loaded bins agree within 0-3 %; monthly coil and room loads agree.
- It happens in only part of the modulating hours. At way_265424435: January 125 of 378, April 44 of 372.

## What our engine does (not committed; copy in the scratchpad)
Folder: /private/tmp/claude-501/s/289949097096/scratchpad/t26c/openubem/gpusim/
- us_vav.py: chw_cooling_coil_step (line 1677) returns zero if air flow is tiny or inlet temperature <= setpoint plus a small tolerance.
- backends/kernel/us_vav.h: us_vav_chw_coil (line 359) does the same.
- us_vav.h, us_vav_system_step (line 536): plant is on only if coil total load > 1 W. Then both chilled-water and condenser pumps draw their fixed power.
- Chiller load = coil load + chilled-water pump power x motor efficiency. Function us_vav_chiller (line 411).
- Tower: us_vav_tower (line 473). Pumps in Python: pump_constant_speed_step (us_vav.py line 1257).
- Economizer: outdoor_air_and_mixed_air_step (us_vav.py line 925).

## Plant in one development model
File: /private/tmp/claude-501/s/289949097096/scratchpad/t26c_tmp/idf/way_265424435.idf (weather: USA_NY_New.York-Central.Park.Obs-Belvedere.Castle.725053_TMYx.2011-2025.epw). Raw objects:
```
HVACTEMPLATE:ZONE:VAV, way/265424435_F0_whole, way/265424435_VAV_Sys, way/265424435_F0_whole_Thermostat, autosize, , , Constant, 0.3, , , Flow/Person, 0.01, 0.0, 0, HotWater, , Reverse, , , , , , , None, , autosize, SystemSupplyAirTemperature, 12.8, 11.11, SupplyAirTemperature, 50, 30;
HVACTEMPLATE:SYSTEM:VAV, way/265424435_VAV_Sys, , autosize, autosize, 0.6084, 1389.42, 0.9, 1.0, ChilledWater, , , 12.8, HotWater, , , 10.0, 0.8, 0.0, None, , , 7.2, 0.8, 0.0, autosize, autosize, ProportionalMinimum, , DifferentialDryBulb, NoLockout, , , , , , , DrawThrough, InletVaneDampers, StayOff, , None, 0.70, 0.65, Warmest, None, None, , 60, None, , 1e-06, autosize, , 30, NonCoincident, No, 0.7, 500, 0.9, 1.0, InletVaneDampers;
HVACTEMPLATE:PLANT:CHILLEDWATERLOOP, OpenUBEM_CHW_Loop, , Intermittent, Default, , , 6.67, ConstantPrimaryNoSecondary, 179352, 179352, Default, , , , 29.4, 179352, None, 12.2, 15.6, 6.7, 26.7, SinglePump, SinglePump, SinglePump, Yes, Yes, Yes, Yes, Water, 8.33, , SequentialLoad, SequentialLoad;
HVACTEMPLATE:PLANT:CHILLER, OpenUBEM_Chiller, ElectricCentrifugalChiller, autosize, 6.908, WaterCooled, 1, 1, 0, 1, 1, 0.25, 5;
HVACTEMPLATE:PLANT:TOWER, OpenUBEM_Tower, TwoSpeed, autosize, autosize, autosize, autosize, autosize, 1, 1, ChilledWater;
HVACTEMPLATE:PLANT:HOTWATERLOOP, OpenUBEM_HW_Loop, , Intermittent, Default, , , 60, ConstantFlow, 179352, None, 82.2, -6.7, 65.6, 10.0, SinglePump, Yes, Yes, Water, 11.0, , SequentialLoad;
HVACTEMPLATE:PLANT:BOILER, OpenUBEM_HW_Boiler, CondensingHotWaterBoiler, autosize, 0.945, NaturalGas, 1, 1, 0, 1.1, 1, 100, HotWater;
```
In short: chilled water 6.67 C, loop operation Intermittent, constant primary with no secondary pump (heads 179,352 Pa), loop delta T 8.33 K. One electric centrifugal water-cooled chiller, COP 6.908, minimum part load 0, minimum unloading 0.25, two-speed tower at 29.4 C. Cooling coil setpoint 12.8 C with "Warmest" reset, differential dry-bulb economizer, no lockout, zone minimum flow 0.3 (constant).
HVACTemplate objects are expanded by ExpandObjects; read the expanded file for the real pumps, setpoint managers, coil controller and branches.

## Question
Which documented EnergyPlus 23.1 rule in the source (file, routine, condition) makes the plant run in these hours, and only in part of them?

## Wanted
1. Hypotheses, ranked by likelihood.
2. For each: exact source location (file, routine, line, the condition quoted briefly). EnergyPlus install: /Applications/EnergyPlus-23-1-0. For source, use tag v23.1.0 and say how you read it.
3. For each: a test with ONE EnergyPlus run, the output variables to request (hourly or timestep), and what result would confirm or reject it.
4. The physics form to implement in our engine, with no fitted factor or fitted share.

Mark every statement as READ (in the source or a run), RECALLED, or GUESSED. "Not found" is an acceptable answer.
Keep it short and in plain English.
