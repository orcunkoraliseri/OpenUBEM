# PLAN — European 3D models rebuilt with Rust — 2026-12-22

## 1. Header

- **Slug:** `eu-rust-3d-models` · **Date:** 2026-12-22 · **Author:** manager session.
- **Owner request (2026-12-22):** observe the European locations, improve them, use a Rust-based transformation, and learn from the owner's Pascal flat model (`@pascal-app/core` + three.js).
- **Design pointers:** no DESIGN doc for this arc. Facts are in §5.
- **Goal:** one new 3D page per city, built from the real EnergyPlus building models (windows, inner walls, flats, roofs), with a Rust mesh builder. The current pages draw plan rings on a 2D canvas and show no window.
- **What this plan cannot answer:** it changes no energy result. It reads the models that were simulated. T06 measures whether a rebuild with the Rust wall builder would differ, and stops for the owner.

## 2. Hard rules for the executor

1. **Read only:** every tree under `openubem/outputs/eu_evidence/` (Bologna is frozen for 4J), `docs/docs_ACTIVE/europeanLocations/results/`, the current `outputs_3D/` and `plans3D/` pages, and `openubem/outputs/3D/`.
2. **Never modify** the protected paths of `CLAUDE.md`, `openubem/geometry/`, `openubem/idf/`, `openubem/gpusim/`, `scripts/generate_eu_3d_viewers.py`.
3. **Never touch** `/Users/orcunkoraliseri/Desktop/Personal/`. It holds private photos and an address. No file, text, photo or texture from it enters this repo. Its lessons are written in §5; do not open it.
4. **Invent nothing.** Draw only what the building model holds. Roofs are flat in the models, so they are flat here. Frame and reveal sizes are drawing constants, named as such in the page's notes.
5. No simulation, ssh, Speed, commit, or push. No sub-agents. No code comments. Licence Apache-2.0 OR MIT: MIT/Apache/BSD/ISC dependencies only.
6. Never run bare `git status` or `git diff`; pass paths.
7. Cape Town pages stay local only (D-EU-160).
8. Any script that measures or checks finishes in about a minute; print flushed `%` progress when it runs longer than 10 s. At most 6 processes.

## 3. File layout

| Path | Action |
|---|---|
| `crates/openubem-mesh/` (`Cargo.toml`, `src/lib.rs`, `src/collect.rs`, `src/openings.rs`, `src/pack.rs`) | new |
| `Cargo.toml` (workspace member), `Cargo.lock` | one member line; lock updated offline |
| `crates/openubem-py/Cargo.toml`, `crates/openubem-py/src/lib.rs`, `crates/openubem-py/src/mesh_ffi.rs` | dependency, registration, new bindings |
| `openubem/viz/eu_mesh.py` | new, Python side: city inputs, call to Rust, reconciliation table |
| `openubem/viz/eu_mesh_page.py`, `openubem/viz/assets/eu_mesh_viewer.js`, `openubem/viz/assets/three.module.min.js` + its licence file | new (T03) |
| `scripts/build_eu_mesh_viewers.py` | new, command line |
| `tests/viz/test_eu_mesh.py` | new |
| `openubem/outputs/3D/eu_mesh/` | new output folder: `eu_<SITE>_mesh.html`, `eu_<SITE>_mesh_check.json` |

## 4. Pinned dependencies

- Rust: `openubem-idf` (path), `geo = "0.33.1"`, `rayon`, `thiserror` (workspace). All are already in the local cargo cache; build with `--offline`.
- `three` 0.187.0 (MIT), fetched with `npm pack three@0.187.0` into a new empty temp folder; only `build/three.module.min.js` (and `build/three.core.min.js` if it is imported) and `LICENSE` are copied.
- `@pascal-app/core` 1.1.6 (MIT): T05 only, in a temp folder, never in the repo.

## 5. Facts with citations

- **F1** The current page is a hand-written 2D canvas painter (`scripts/generate_eu_3d_viewers.py:108` template). No WebGL, no windows, no shadows.
- **F2** The models simulated for the published results are local. Current trees under `openubem/outputs/eu_evidence/EU-11/`: `ES-MAD-BERRUGUETE_win_2026-10-06a` (1,172), `FR-LYO-HAUTCOEURPENTES_win_2026-10-06a` (522), `GB-LDN-STDUNSTANS_win_2026-10-06a` (1,240), `IT-BOL-GALVANI2_win_2026-10-06a` (1,179), `CA-MTL-PLATEAU_win_2026-10-09` (710), `AM-EVN-NORNORK_win_2026-10-09` (551), `ZA-CPT-WOODSTOCK_win_2026-10-09` (525), `FI-HEL-KALLIO_win_2026-10-10` (580), `AT-VIE-RUDOLFSHEIM_win_2026-10-10` (536), `HU-BUD-ERZSEBETVAROS_win_2026-10-10` (805). **For the four older cities the 2026-10-08 results may use another tree for the fixed homes: T04 confirms the tree per home before drawing them.**
- **F3** Example `AT-VIE-RUDOLFSHEIM_win_2026-10-10/idfs/a2871996afa6f449.idf`: 208 `BuildingSurface:Detailed` (160 walls), 72 windows, one zone per flat named `<id>_F<storey>_dwelling_<n>`.
- **F4** Windows lie in the same plane as their wall, with no hole in the wall. Inner walls and floor/ceiling pairs appear twice (outside boundary `Surface`), once per side.
- **F5** `idf_parse_objects` (Rust, already installed) reads 60 Vienna models, 39.7 MB, in 0.14 s on this Mac.
- **F6** Results per home: `docs/docs_ACTIVE/europeanLocations/results/EU11_results_2026-10-08_per_home.csv` and `EU22_results_<SITE>_<date>_per_home.csv`.
- **F7 — lessons from the owner's Pascal flat model:** (a) one data tree: site → building → level → zone / wall / slab, with doors and windows attached to their wall; (b) openings are cut by splitting the wall into pieces: left, below, above, right; (c) glass sits inside the wall depth, with a frame; (d) sky light plus one sun with soft shadows, filmic tone mapping; (e) three looks: photo, solid, see-through; (f) camera flies to the clicked item; (g) one self-contained file that opens offline by double-click.
- **F8** This session's sandbox cannot start a browser. Visual checks use preview images drawn by our own code, then the owner's eyes.

## 6. Tasks

#### T01 — Rust mesh builder
- **What:** crate `openubem-mesh`. Input: model paths, a city origin. Output per building: six groups of triangles — outer walls, inner walls, floors, roofs, glass, frames — plus one record per zone (name, storey, flat number, floor area, triangle range per group).
- **Why:** F1, F3, F5.
- **How:** parse with `openubem_idf::parser::parse_idf_bytes`. Keep one surface of every `Surface` pair (F4), chosen by the smaller name, and remember both zones. Rectangular window in a vertical four-corner wall: split the wall as in F7(b); otherwise triangulate with holes (`geo` earcut). Glass moves 0.10 m inward, frame 0.06 m wide (drawing constants). Outward winding must agree with the Newell normal. Pack positions as `i16` centimetres from the building's own origin (`f64` offset kept apart); fail loudly if a building is wider than 327 m. Buildings run in parallel with `rayon`. A building that cannot be meshed is returned with its reason, never dropped silently.
- **Bindings:** `mesh_build_buildings(paths: list[str]) -> list[...]`, GIL released while computing. Rebuild the wheel the way `docs/docs_DONE/TechTransfer/bnes_transfer/PLAN_bnes-feature-transfer-implementation.md` T13 records; every existing `_rust` function must still import.
- **Test:** `cargo test -p openubem-mesh --offline`; cases: wall with 0, 1 and 3 windows, L-shaped floor, courtyard, paired wall kept once, non-rectangular window.

#### T02 — Vienna, checked against the model
- **What:** `openubem/viz/eu_mesh.py` + `scripts/build_eu_mesh_viewers.py --site AT-VIE-RUDOLFSHEIM --check-only`.
- **How:** build all 536 Vienna models and write `eu_AT-VIE-RUDOLFSHEIM_mesh_check.json`. Per building compare mesh with model: outer wall area net of windows, glass area, roof area, floor area per zone, number of flats, number of windows.
- **Pass line:** every building within 0.5 % on each area and exact on each count; 536 of 536 present; failures listed by id. Report the measured time.
- **Preview:** one image of the whole district and one of a single building with inner walls, drawn with a small NumPy depth-buffer from the packed mesh, saved in the session temp folder (not in the repo). Look at both and say what is wrong, if anything.
- **Test:** `tests/viz/test_eu_mesh.py` on two small models written inside the test (no file from `eu_evidence` needed).

#### T02b — Finer packing (manager ruling at SP1, 2026-12-22)
- **Ruling:** the preview images are accepted. The six Vienna misses (glass 5, floor 1) come from the 1 cm rounding of T01, not from the geometry. The 1 cm rule is withdrawn; the 0.5 % pass line stays.
- **Do:** keep `i16`, but give each building its own step: `step_mm = max(1, ceil(half_width_mm / 32767))`, origin at the middle of the building's box, `step_mm` returned with the building. No width limit is needed any more; still fail loudly on overflow.
- **Pass line:** Vienna 536 of 536 on every quantity. The specks along roof seams seen in the preview are checked again; if they come from T-junctions between storeys or neighbours, say so and leave them.

#### T03 — The page, Vienna
- **What:** one offline HTML file with three.js and the packed mesh inside (gzip + base64, opened with `DecompressionStream`).
- **How:** follow F7: sun with soft shadows, filmic tone mapping, looks *solid / see-through / heating use*, a storey slider that hides the floors above, click a building → fly to it and list its flats, click a flat → area, storey, windows, heating use of the home. Merge by group so the whole city is under about 30 draw calls. Phone width works. Plain words on every label. Notes state the drawing constants (rule 4) and the data sources and licences of `eu_<SITE>_data/sources.json`.
- **Do not lose anything the current page shows:** buildings that were not simulated (left out, non-residential) are drawn as plain grey blocks from the same manifests the current page uses (`eu_<SITE>_data/sources.json`, `buildings.csv`), labelled "not simulated" with the reason in plain words. Their count matches the current page.
- **Look at it (F8 no longer holds: the sandbox is off since 2026-12-22):** headless Chrome pictures of the whole district, one building see-through with its flats, the storey slider in use, the heating-use look, and a phone-width view. Fix what is visibly wrong before reporting.
- **Test:** `node --check` on the script; the packed data decoded in Node gives the same counts as T02; no external URL is loaded; file under 25 MB.

#### T04 — All ten cities
- **What:** confirm the tree per home (F2), then T02 + T03 for each city, one index page.
- **Manager ruling at SP2 (2026-12-22, look delegated by the owner for the night):** the Vienna page is accepted. T03 deviations 1–8 are accepted. One change for every city, Vienna included: when a building is chosen, all other buildings and grey blocks fade (all looks), so a neighbour cannot hide it.
- **Tree per home, not guessed:** for each home in the results file, find the run that produced its published number (merged results, harvest manifests, campaign docs of 2026-10-08), then use the model of that run. Record the tree per home in the check JSON. A home whose run cannot be proven is listed and drawn as a grey block labelled "model not confirmed"; it is never drawn from a tree picked by date alone.
- **Order:** Helsinki and Budapest first (clean trees), then Montreal, Yerevan, Cape Town, then Madrid, Lyon, London, Bologna.
- **Index:** `openubem/outputs/3D/eu_mesh/index.html`, one card per city: name, buildings, flats, link. Cape Town is on the index only as a local page (D-EU-160); report whether git ignores its files.
- **Pass line:** homes on the page = homes in the results file, per city; T02 pass line per city; Bologna tree checksums equal before and after.

#### T05 — Open one building in Pascal
- **What:** a "Save for Pascal" button that writes the clicked building as a Pascal scene (F7a), checked with `@pascal-app/core` parsers in a temp folder.
- **Pass line:** 20 buildings per city parse with 0 errors; wall, window and flat counts equal the mesh.

#### T06 — Would a rebuild with the Rust wall builder change the models?
- **What:** rebuild 40 Vienna and 40 London homes twice in a temp folder, `OPENUBEM_RUST_EXTRUDER=0` and `=1`, same code, same inputs. Compare wall pairing, areas and volume with each other and with the simulated models (FINDING 299: wall pairing depends on the processor type).
- **Pass line:** none; it is a measurement. Report counts and the largest area difference. No re-simulation.

## 7. Stop-and-report points

- **SP1** after T02: check table and preview images, before any page work.
- **SP2** after T03: the owner opens the Vienna page and says yes or what to change.
- **SP3** after T06: owner ruling on re-simulating or not. Next free `D-EU-170` / `FINDING 300`.

## 8. Progress log


#### T01 — Rust mesh builder — completed 2026-12-22
- **Artifacts:** `crates/openubem-mesh/` (`Cargo.toml`, `src/lib.rs`, `collect.rs`, `openings.rs`, `pack.rs`); `crates/openubem-py/src/mesh_ffi.rs`; one line each in `Cargo.toml`, `crates/openubem-py/Cargo.toml`, two in `crates/openubem-py/src/lib.rs`; `Cargo.lock` updated offline; release wheel rebuilt and installed.
- **Deviations:** (1) `mesh_build_buildings(paths, city_origin=None)`: the optional second argument carries the city origin of "How". (2) Before earcut, outlines that double back lose the fold-back vertex and crossing outlines are split at the crossing (the models hold 10 invalid flat outlines in 4 Vienna buildings). (3) A floor/ceiling pair belongs to the zone whose floor it is, whichever side is kept. (4) Party (adiabatic) walls sit in `outer_walls`, marked per triangle. (5) Per triangle the output also gives the other zone, the boundary kind and the source surface or window number. (6) Building origin = lowest corner rounded down to a whole metre. (7) Frame = the four reveals plus a 6 cm band 1 cm in front of the glass, narrowed on windows under 24 cm.
- **Test status:** `cargo test -p openubem-mesh --offline` 13 passed; `openubem-py` 3 passed; `tests/test_rust_bridge.py` + `test_rust_bnes_wave2.py` 17 passed; exported functions: all previous ones present, one added.
- **Notes:** wheel replaced twice (second time for deviation 2). The previous wheel is copied in the session temp folder. Toolchain used: stable; the pinned 1.85 was not tested (not installed).

#### T02 — Vienna, checked against the model — completed 2026-12-22 (pass line NOT met: 530 of 536)
- **Artifacts:** `openubem/viz/eu_mesh.py`, `scripts/build_eu_mesh_viewers.py`, `tests/viz/test_eu_mesh.py`, `openubem/outputs/3D/eu_mesh/eu_AT-VIE-RUDOLFSHEIM_mesh_check.json`; two preview images and their script in the session temp folder.
- **Result:** 536 present, 536 built; meshing 0.25 s (first run 0.30 s), whole check 7.4 s. Within 0.5 % / worst: outer wall 536 / 0.162 %; glass 531 / 0.829 %; roof 536 / 0.063 %; floor per zone 535 / 0.634 %; flats 536 exact; windows 536 exact; party wall (extra, not in the pass line) 536 / 0.110 %.
- **Failures:** glass `AT-VIE-5453013`, `-5411574`, `-5410680`, `-5399680`, `-5539784`; floor `AT-VIE-5318510`.
- **Cause, measured:** rounding the model's own corners to whole centimetres gives the same six error values. **Conflict for the manager:** T01 "Pack positions as `i16` centimetres from the building's own origin" against T02 "every building within 0.5 % on each area". Neither was changed.
- **Deviations:** (1) Output written to `openubem/outputs/3D/eu_mesh/` (§3), although rule 1 lists `openubem/outputs/3D/` as read only; no existing file there was touched. (2) Without `--check-only` the script stops: the page is T03. (3) Three entries added to `docs/docs_EXPLANATION/OpenUBEM_debug_References.md` (`CLAUDE.md` hard rule).
- **Test status:** `tests/viz/test_eu_mesh.py` 4 passed.
- **Previews:** district and one building look right: windows on the facades, inner walls between flats, flat roofs. Seen: windows are what the model holds (one centred strip or slit per wall, no doors); a few single-pixel specks along roof seams; a thin line on one facade shows the back of a wall, likely a notch a few cm wide in the model outline (`AT-VIE-5419076`). 8,508 of 53,784 windows are narrower than 13 cm.
- **Notes:** stopped at SP1.

#### T02b — Finer packing — completed 2026-12-22
- **Artifacts:** `crates/openubem-mesh/src/pack.rs`, `lib.rs`; `crates/openubem-py/src/mesh_ffi.rs` (returns `step_mm`); `openubem/viz/eu_mesh.py`; `tests/viz/test_eu_mesh.py`; release wheel rebuilt and installed once; check JSON rewritten.
- **Result:** 536 of 536 pass, flats and windows exact. Worst: outer wall 0.017 %, glass 0.146 % (`AT-VIE-5318510`), roof 0.004 %, floor per zone 0.101 % (`AT-VIE-5318510`), party wall 0.017 %. Step 1 mm in 519 buildings, 2 mm in 17. Meshing 0.23 s, whole check 7.2 s.
- **Specks:** they come from T-junctions between neighbouring flats: 2,270 roof corners (369 buildings) sit part-way along a neighbouring roof edge. Left as is, per the ruling. Narrow roof gaps are at most 3.9 mm, and the model polygons hold the same nine gaps over 2 mm.
- **Deviations:** (1) Box middle is taken over the drawn triangles, rounded to a whole mm; the half width is rounded to 0.001 mm before the division, so an exact 32,767 mm stays at step 1. (2) `MeshError::TooWide` became `Overflow`.
- **Test status:** `cargo test -p openubem-mesh --offline` 14 passed; `openubem-py` 3 passed; `tests/viz/test_eu_mesh.py` 4 passed; exported functions unchanged.
- **Notes:** `maturin develop` stopped once with both `VIRTUAL_ENV` and `CONDA_PREFIX` set; nothing was installed by that run. The previous wheel is copied in `$TMPDIR/wheel_before_t02b/`.

#### T03 — The page, Vienna — completed 2026-12-22
- **Artifacts:** `openubem/viz/eu_mesh_page.py`; `openubem/viz/assets/eu_mesh_viewer.js`, `three.module.js`, `three.core.js`, `three.LICENSE`; `scripts/build_eu_mesh_viewers.py`; `openubem/viz/eu_mesh.py` (city name); `tests/viz/test_eu_mesh.py`; page `openubem/outputs/3D/eu_mesh/eu_AT-VIE-RUDOLFSHEIM_mesh.html`.
- **Result:** 517 simulated buildings in full and 185 grey blocks (19 left out, 166 not home buildings), the same numbers as the current page. 5.66 MB. 13 draw calls for the district, 23 at most with a building chosen. First open about 1.2 s with the Mac graphics chip, about 2.2 s with SwiftShader (headless Chrome).
- **Deviations:** (1) `three` 0.187.0 ships no `.min.js` build, so the unminified `build/three.module.js` and `three.core.js` are copied; they are gzipped inside the page. (2) The page template is a string in `eu_mesh_page.py`; no HTML asset was added. (3) Results exist per building, so "heating use of the home" is shown as the whole building's figure and the page says so. (4) 10,485 flats against 10,484 on the current page: `AT-VIE-5371515` has 30 flat zones, one without a floor surface; it is listed with "area not in the model". (5) Choosing a flat from the list in Solid or Heating use also hides the floors above it. (6) The 19 left-out buildings are grey blocks although they have models, as the task says. (7) Grey blocks are drawn flat while floors are hidden, because they have no floors. (8) Inner walls are pushed back by a small depth offset to stop them showing through roofs.
- **Test status:** `tests/viz/test_eu_mesh.py` 8 passed; `tests/test_rust_bridge.py` + `test_rust_bnes_wave2.py` 17 passed; `node --check` passes; page data decoded in Node matches the check JSON for 517 of 517 (flats, windows) and 517 + 19 = 536; no http(s) request while the page was used.
- **Screenshots:** session scratchpad `final/`. Taken with `--use-angle=metal`; SwiftShader was also run.
- **Notes:** stopped at SP2. Tested in headless Chrome only; no real phone, Safari or Firefox. On a phone the whole-district view is small. In see-through, a building with many floors is busy. T-junction hairlines can show on roofs.


#### T06 — Would a rebuild with the Rust wall builder change the models? — completed 2026-12-23 (measurement; yes, it would)
- **Artifacts:** this entry; helper scripts, rebuilt trees, `sample.json`, `results.json`, `compare.txt` in `$TMPDIR/t06_eu_rust/` (not in the repo, can be cleared); one sentence added to an existing entry of `docs/docs_EXPLANATION/OpenUBEM_debug_References.md`. No code change, no EnergyPlus, nothing under `eu_evidence/` written.
- **Sample:** 40 homes per city, seed 20261222, drawn from the published homes of each tree (Vienna 517, London 1,206). Flats per home 1 to 81 (London: 37 of 40 are one-flat homes). Vienna: 33 kept homes, 7 homes rerun on 10-10 (sweep and k-1 switches). London: 37 from `_dw_2026-10-06`, 3 older.
- **Builder used:** checked by call counters. `=1` ran the Rust extruder in 80 of 80 homes with no fallback; `=0` never called it. A second run of 9 Vienna homes gave byte-identical files for both builders.
- **Same geometry / differing** ("same" = same surfaces and windows; names, order and number writing ignored):

| | old now vs simulated | Rust now vs simulated | Rust now vs old now |
|---|---|---|---|
| Vienna | 36 / 4 | 13 / 27 | 13 / 27 |
| London | 39 / 1 | 37 / 3 | 38 / 2 |

- **Old builder against the simulated files:** no file is byte-identical (the simulated ones say "Windows Line endings"). Vienna 36: 29 same values in the same order, 3 other order or names, 4 last-digit Zone volume or internal mass (at most 0.002 %). London 39: 36 and 3. Vienna 4 differing: window area at most 0.09 m² (0.07 %), wall pairing counts equal, one home lacks a 53.8 m² adiabatic ceiling-type surface. London 1 (`way/1432575693`): another archetype (TH.06, simulated TH.01), window −3.43 m² (16 %); the London manifest files are dated after the simulated tree.
- **Rust against the simulated files, Vienna, largest difference:** outer wall +129.8 m² (12.2 %), window +13.3 m² (12.3 %), inner wall −129.7 m² (8.7 %), all in `AT-VIE-5432070` (6 inner walls become outdoor walls with windows). Roof 0.07 m², floor 0.05 m², Zone volume 0.003 %. Sample totals: outer wall +0.35 %, window +0.33 %.
- **Rust against the simulated files, London:** apart from the archetype home, areas within 0.03 m², Zone volume 0.004 %.
- **Pairing:** wall pairing counts differ in 2 Vienna homes (−4 and −6 paired walls; +6 unpaired in the second), 0 London. Floor/ceiling pairs whose two sides do not match in area or shape: simulated 0, old now 0, **Rust 13 pairs in 10 of 40 Vienna homes and 2 pairs in 1 of 40 London homes** (example `AT-VIE-5367874`: floor 112.7 m² paired with a ceiling of 55.4 m²).
- **Time per home, mean (median), up to 6 processes at once:**

| | old | Rust |
|---|---|---|
| Vienna, 40 | 18.1 s (7.0) | 16.9 s (5.4) |
| Vienna, without the 7 rerun homes | 8.1 s (5.8) | 7.1 s (4.5) |
| Vienna, model-building step only | 3.3 s | 2.1 s |
| London, 40 | 0.94 s (0.38) | 0.83 s (0.38) |

- **Energy:** the Rust builder would move results for some Vienna homes (the 12 % home above; the non-matching floor/ceiling pairs, which change heat exchange between flats and may raise EnergyPlus errors). Not run, so the size is not known. London: small, except the 1 home with non-matching pairs.
- **Cause of the old-builder differences, not proven:** the simulated files were written on Windows, this rebuild on an arm64 Mac, and the Mac repeats itself exactly; this fits FINDING 299 (pairing depends on the processor). Code changes since the trees were built are not ruled out.
- **Deviations:** (1) Sample population is the published homes, not every file in the tree. (2) Window step: the per-home function of `scripts/eu21/12_drop_degenerate.py` with the simulated tree's `origin_offset.json`; `assemble_win_source.py` only measures and was not run. London needs no step (`_10-06a` equals `_10-06`, 1,240 of 1,240 files). (3) Rerun homes ran one per process. (4) IDD path set by environment variable; the first launch failed without it and was removed. (5) Extra repeat-run check.
- **Test status:** no tests called for in T06.
- **Notes:** SP3, owner ruling. The mismatched pairs are not registered as an `[OPEN]` debug entry: no EnergyPlus message yet.
- **Manager audit (2026-12-23): accepted.** Own script over the 80 rebuilt homes: old builder 0 mismatched floor/ceiling pairs; Rust 13 pairs in 10 Vienna homes and 2 pairs in 1 London home, worst 112.7 against 55.4 m². Same counts as the entry. Registered as **FINDING 300** (`[OPEN]`, debug references). The Rust wall builder is the default (`auto`) since `c9e02c01b`, so any new model build on a machine with the wheel uses it. **Recommendation at SP3:** do not re-simulate; keep the old builder (`OPENUBEM_RUST_EXTRUDER=0`) until the pairing is fixed and passes a parity check. The default itself was not changed: owner decision.
- **Follow-up (2026-12-23, manager, on the owner's "use the old wall builder until it is fixed, or you can fix now as well"):** (1) Default set to the old builder (`openubem/config.py`, `openubem/idf/surfaces.py`). (2) FINDING 300 fixed in `crates/openubem-extrude/src/match_surfaces.rs` and installed in `.venv`. (3) Same 80 homes rebuilt, repaired Rust against old builder: outer wall and window area within 0.01 m² in every home; inner wall at most 0.26 m² (0.02 %); wall pairs 2,526 against 2,530 (Vienna), 232 against 232 (London); floor/ceiling pairs differing by more than 0.5 m²: 0; largest difference inside a pair 0.03 m² (`AT-VIE-5301735`). Vienna floor/ceiling pairs 879 against 870: faces the old builder left adiabatic are now paired. (4) Tests: Rust 5 of 5 in the crate, Python 127 passed with either builder (IDD path set). (5) The check exposed FINDING 302 (roofs marked `NoSun` by the old builder). The repaired builder is therefore not made the default: it would change energy results. (6) EnergyPlus 23.1 parity check on the 12 previously affected homes (11 mismatched homes + `AT-VIE-5432070`; 36 runs: `old`, `oldsun`, repaired Rust `new`; 2026-12-23): `rc=0` on 12 of 12 `new`, 0 size mismatches on 12 of 12; `new` vs `oldsun` heating identical (0.000 %) on 10 of 12 and within −0.012 % on 2 (`AT-VIE-5345334` −0.002 %, `AT-VIE-5525566` −0.012 %; total end uses within −0.009 % on all 12). One non-pairing `** Severe` on `AT-VIE-5331426` (`new` only: `DetermineShadowingCombinations`, 1 non-convex casting surface; heating and total identical to `oldsun`). Roof sun alone (`old` to `oldsun`) lowered heating −8.50 % to −13.33 % on those 11 Vienna homes and −1.78 % on London `way/1054785374`. Default stays `OPENUBEM_RUST_EXTRUDER=0`.

#### T04 — All ten cities — completed 2026-12-23
- **Artifacts:** `openubem/viz/eu_mesh.py` (ten cities, proof of the model per home), `eu_mesh_page.py` (pages, index), `assets/eu_mesh_viewer.js` (fade in all looks, units), `scripts/build_eu_mesh_viewers.py` (`--index`), `crates/openubem-mesh/src/openings.rs` + `lib.rs`, `tests/viz/test_eu_mesh.py`; in `openubem/outputs/3D/eu_mesh/`: 10 pages, 10 check JSON, `index.html`.
- **Result:** homes in results = homes on the page = buildings with a value on the current page, same ids, in all ten cities; grey counts equal the current pages. 7,446 of 7,446 pass, flats and windows exact, 0 not confirmed. Worst area difference 0.171 % (Montreal). Largest page 8.38 MB (Budapest). Flats 148,208.
- **Tree per home:** six newer cities `<SITE>_win_<date>` (file fingerprint, heating and floor area match the run manifest). Madrid / Lyon / London / Bologna: `<D>_win_2026-10-06` for 1,080 / 492 / 1,206 / 899 (same three checks against `<D>_merged_win_2026-10-06`), `rulebook_2026-09-30/partner_fixed_homes_2026-10-08` for 39 / 9 / 9 / 136. The tree per home is in each check JSON.
- **Bologna checksums:** 13,459 files (`IT-BOL-GALVANI2_win_2026-10-06a`, `_win_2026-10-06`, `_merged_win_2026-10-06` with `idfs/`, the fixed-home folder and the `sim_local_2026-10-07/*_IT-BOL-GALVANI2` folders), sha256 before and after equal.
- **Deviations:** (1) F2 is wrong for the four older cities: `_win_2026-10-06a` is not the simulated tree (its files differ from the run manifest for 57 Madrid homes and all Lyon and Bologna homes); `_win_2026-10-06` was used. (2) The 193 fixed homes: model file matches the run list, result floor area matches the model, run output (`eplusout.eio`) matches zones, floor areas and windows. Heating was not re-read: no `eplusout.sql` on this Mac. (3) Check JSON now covers the homes drawn; Vienna is 517, not the 536 of T02. (4) Two mesh builder fixes (2 Helsinki floors failed, up to 7.7 %); wheel rebuilt. (5) The panel shows "Height in the model" and "Height in records" when they differ by more than 1 m (Vienna too). (6) Source, licence and record labels rewritten in plain words on all pages. (7) `OpenUBEM_debug_References.md`: one entry extended, one added.
- **Test status:** `tests/viz/test_eu_mesh.py` + `tests/test_rust_bridge.py` + `test_rust_bnes_wave2.py` 28 passed; `cargo test --offline` `openubem-mesh` 16 passed, `openubem-py` 3 passed; `node --check` passes; headless Chrome: no console error and no http(s) request on any city page.
- **Notes:** Cape Town page is ignored by git; its check JSON is **not** ignored (`.gitignore:93` keeps every JSON). Screenshots: session scratchpad `cities/`. One chosen building per city inspected; see-through, heating and grey-block choice on Vienna only. No phone, Safari or Firefox test.
- **Manager audit (2026-12-23): accepted.** (a) Counts: homes in results = in check file = built = passed, in ten of ten cities (Helsinki 542, Budapest 757, Montreal 701, Yerevan 535, Cape Town 524, Madrid 1,119, Lyon 501, London 1,215, Bologna 1,035, Vienna 517; 7,446 in all); IDs match the results CSVs; 0 failures, 0 unconfirmed. (b) Tests rerun by me: `tests/viz` 11 passed. (c) Pages: 0 outside links; 0 private strings, in the page text and in the unpacked data; largest page 8.4 MB (limit 25). (d) Pictures of all ten cities looked at, district and chosen building: right, neighbours fade. **Not closed:** the 193 fixed homes keep the weaker proof of deviation 2; phone, Safari and Firefox not tested; Cape Town check JSON must be left out of any commit.

#### T05 — Open one building in Pascal — completed 2026-12-23
- **Artifacts:** `openubem/viz/assets/eu_mesh_viewer.js` (`pascalScene`, "Save for Pascal" button and its sentence); `openubem/viz/eu_mesh_page.py` (wall surface numbers and glass inset added to the page data, one "About this page" line); `tests/viz/test_eu_mesh.py` (2 tests); the 10 pages in `openubem/outputs/3D/eu_mesh/`. `eu_mesh.py`, the check JSON and `index.html` not changed. Pascal 1.1.6 and check scripts in the session temp folder only.
- **Sample rule:** per city, buildings ranked by floor area in the mesh, 20 taken at even steps `round(i·(n−1)/19)`, so smallest and largest are in.
- **Count rule:** wall, mesh side = distinct source surface numbers in the outer and inner wall triangles (an inner pair is one wall); Pascal side = `wall` nodes; model side = wall surfaces in the model file, a pair once. Window = glass window number / `window` node / model window. Flat = zone with a flat number.
- **Result, 200 buildings:** 48,399 nodes, 0 parse errors (`AnyNode` and the kind parser), 0 values changed by parsing, `validateBuildJson` ok on 200 of 200 with 0 warnings. Walls 24,210 = 24,210 = 24,210 (mesh, file, model), windows 12,794 ×3, flats 5,066 ×3; every wall and window within 8 mm of the model.
- **Result, all 7,446 buildings (counts and positions, not parsed):** windows 354,309 of 354,309, flats 148,208 of 148,208, walls 700,092 of 700,102. The 10 not written (Madrid 2, Budapest 8) are 1 cm wide three-corner slivers; the page and the file say so.
- **Pages and checks:** check figures recomputed, 7,446 of 7,446 pass, 10 check JSON untouched. Headless Chrome, button pressed on Vienna (desktop and 390 px) and Budapest: 0 console errors, 0 web requests, saved file parses. Largest page 8.64 MB.
- **Deviations:** (1) The button is at the top of the panel's flat list; in the fixed panel head it cut the list from 83 to 12 px on a 375×667 screen. (2) Roofs are not written (the task's tree has none). (3) Shared spaces are written as zones named "Shared space", not counted as flats. (4) The mesh has no window-to-wall link: the export finds the wall from the geometry (glass 10 cm behind it, hole in it). (5) Wall thickness is left out, so Pascal uses its own 0.1 m; window frame and sill are Pascal defaults; the ±15 m site square and zone colour are Pascal defaults written into the file. (6) 2 flats with no floor surface (Vienna 1, Helsinki 1) have an empty outline. (7) 137 flats have a floor in several pieces: one slab per piece, the zone outline is the largest.
- **Test status:** `tests/viz` 13 passed; `node --check` passes.
- **Notes:** (a) The models hold walls that overlap a few mm apart (`relation/3467957`, `28033`, `ZA-CPT-74598`); the first version put windows on the wrong one. Fixed, covered by a test. Not entered in `OpenUBEM_debug_References.md` (outside T05's file list). (b) Pascal's own scene loader (`useScene.setScene`, run in Node on the 200 files): no crash, no wall or window moved, no flat lost; it folds floor slabs into flats, changes the area of 61 of 5,068 flat outlines by more than 10 %, adds 105 "Room" zones in 20 files and logs polygon errors. (c) Not tested: the Pascal editor itself, a real phone, Safari, Firefox; the button was not pressed on the other 8 cities.
- **Manager audit (2026-12-23): accepted.** (a) 120 other buildings, 12 per city, picked by my own script: 25,745 nodes, 0 errors with Pascal's own parser; walls, windows and flats equal the EnergyPlus files on 120 of 120 (counted from the files, not from the mesh). (b) The button pressed in headless Chrome in all ten cities: 10 files saved, all parse, 0 page errors, 0 web requests; this closes the "other 8 cities" gap. (c) `tests/viz` 13 passed; check files 7,446 of 7,446; no private text. **Not closed:** the file was never opened in the Pascal editor; note (b) of the entry says Pascal may redraw some room outlines when it loads a file. No phone, Safari or Firefox test.
