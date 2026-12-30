# Code and test review of the U.S. engine

You are an external evaluator. You have read access to /Users/orcunkoraliseri/Desktop/OpenUBEM (branch roof-sun-fix-2026-12), on this Mac.

## Rules
- Read-only: change no project file, no commit.
- Write the result only to docs/docs_DONE/IMP/results/RESULT_IMP_engine-code-review_2026-12-24.md.
- Never open docs/resources/UK/ or ~/.ssh.
- Never open or use buildings with half=heldout in us_key.csv (/private/tmp/claude-501/s/033627742012/scratchpad/us_key.csv). Filter on half=dev before reading anything else.
- Nothing about Cape Town leaves this Mac.
- Run no EnergyPlus.
- Copy no GPL code.
- The manager checks every claim. Nothing is merged directly.
- If you run anything else, do it in a new folder under /private/tmp.

## Scope
- openubem/gpusim/: general_model.py, us_adapter.py, us_systems.py, us_other_systems.py, us_other_energy.py, shading.py
- openubem/gpusim/backends/: kernel/general_common.h, kernel/us_single_zone.h, general_cuda.py, general_host.py
- openubem/idf/interior_walls.py
- scripts/gpusim/us_gpusim_runner.py
- tests/gpusim/ (the U.S. files, test_us_*.py), and tests/test_us_interior_walls.py for interior_walls.py

The reference is EnergyPlus 23.1 and its documentation. us_vav.py is not in scope.

## Look for
- Physics that differs from the EnergyPlus 23.1 documentation.
- Unit or index errors.
- Differences between the processor path and the graphics card path.
- Silent fallbacks or defaults.
- Constants without a source.
- Tests that would pass even if the code were wrong.
- Buildings silently left out.

## Each finding
1. file:line
2. The code, quoted
3. Why it is wrong (cite the documentation section if physics)
4. A concrete input that shows it
5. Size of effect
6. Confidence (high, medium, low), and whether you saw it or infer it

At most 15 findings, most severe first. No style remarks. Fewer is fine.

## Known, do not report
Sources: docs/docs_DONE/IMP/archive/PLAN_paper-improvement-implementation-2026-10-21.md (read from the "T25c/T25d" entry to the end) and FINDING 300-305 in docs/docs_EXPLANATION/OpenUBEM_debug_References.md. Do not report anything listed there. Main items:
- Rust wall builder paired floors and walls wrongly (300, fixed).
- Older fast U.S. path used ideal loads, dropped fresh air and economizer, wrong heating fuel by building type (301).
- Roofs marked NoSun in most models (302).
- U.S. outdoor walls facing inward (303).
- Core-to-perimeter walls modelled as outdoor walls (304); U.S. files not yet repaired, some walls left over.
- Engine cooling gap from raw roofs against an exposed-roof answer key (305).
- Midrise apartments heating +9.0 % and fans +5.0 %; quick-service restaurant cooling -6.5 %.
- Water heat pump electric backup 0.54 vs 0.34 kWh/m2 in New York; tower fan energy not computed.
- Water heat pump, fan coil and PTAC code not yet connected to the engine (check the latest log entry).
- Chilled-water VAV cooling and pump gap (handled separately).
- Known test failures; test_windows_setup.py needs cupy and cannot run on the Mac; no real card run yet.

Keep it short and in plain English.
