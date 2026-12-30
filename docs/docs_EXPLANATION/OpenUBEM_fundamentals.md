# OpenUBEM — Fundamentals

**What this document is:** a plain-language explanation of what OpenUBEM does, what it
simulates, where, and at what resolution. It is the "start here" overview — no design
specs, no task lists, just the fundamentals. For the detailed reporting methodology see
[`simulated_vs_reconstructed_methodology.md`](simulated_vs_reconstructed_methodology.md);
for the full per-step specification see `docs/docs_main/` and the per-step `docs/docs_stepN/`
folders.

---

## 1. What OpenUBEM does (one paragraph)

OpenUBEM is an **Urban Building Energy Modeling (UBEM)** platform. You give it a
neighbourhood — an address, a coordinate, a bounding box, or an OpenStreetMap export — and
it estimates the **annual energy use** and **carbon emissions** of **every building** in
that neighbourhood. It does this without per-building audits or metered data: each building
is matched to a building *archetype*, turned into a physics-based EnergyPlus model, simulated
for a full year, and rolled up into neighbourhood-level numbers. The intended users are urban
planners, energy researchers, and policy makers who need building-level estimates at
district scale.

---

## 2. The core idea — archetype-based, per-building physics

OpenUBEM does not have a meter on every building. Instead it leans on two ideas:

1. **Archetypes.** Every building is classified into one of **30 standard building types**
   (DOE / OpenStudio archetypes — e.g. `MidriseApartment`, `LargeOffice`, `Hospital`,
   `Warehouse`). The archetype carries the "physics" the OSM data doesn't: envelope
   insulation, internal load densities, operating schedules, and HVAC efficiencies.

2. **Per-building physics simulation.** Each building still gets its **own** EnergyPlus
   model built from its **true footprint** (not a generic box), extruded to its real height,
   and shaded by its real neighbours. The archetype fills in the unknowns; the geometry and
   location are the building's own.

So the output is building-specific even though the inputs are archetype-generalised.

For behavioral, deep learning, and generative AI studies, OpenUBEM also pairs with its private companion repository (owned and maintained by Orcun Koraliseri), **[GSSCanada (`occModeling`)](https://github.com/orcunkoraliseri/GSSCanada)** (kept private for statistical-agency microdata compliance). While default Stage 1–5 runs stay archetype-based and byte-identical, OpenUBEM's external schedule interface (`openubem/semantic/european_schedules.py`) and the clean-room modules in `scripts/occupancy_ai/` connect real building stocks with empirical time-use occupancy, PyTorch TCN/ResNet/Transformer surrogates, and LLM/RLVR household synthesis (see [`OpenUBEM_occupancy_ai_collaboration.md`](OpenUBEM_occupancy_ai_collaboration.md)).

---

## 3. The five-stage pipeline

OpenUBEM runs as a **5-stage pipeline**. Each stage writes a versioned artifact that the
next stage reads, so any stage can be re-run on its own.

| Stage | Name | What it produces |
|---|---|---|
| **1** | Data Acquisition | Downloads + cleans building footprints from OpenStreetMap → `01_buildings_clean.gpkg` |
| **2** | Semantic Enrichment | Classifies each building into an archetype, assigns a climate zone + weather file, and attaches envelope / loads / schedules → `02b_buildings_enriched.gpkg` |
| **3** | IDF Generation | Builds one EnergyPlus input file (`.idf`) per building — geometry (accelerated by the Rust 3D extruder `openubem-extrude` when compiled, falling back to `geomeppy`), zoning, constructions, loads, schedules, HVAC, shading → `idfs/*.idf` |
| **4** | Physics Simulation | Runs the auto-selected fastest valid engine — native GPU/Rust `gpusim` (`cpu_rust`, NVIDIA CUDA, or Apple Metal) for supported subsets, failing closed to parallel EnergyPlus 23.1 for everything else (plus 5% automatic EnergyPlus spot-checks) → `04_simulation_manifest.parquet` + `04_routing_report.csv` |
| **5** | Results, Carbon & Validation | Parses SQL/CSV/EIO outputs (accelerated 11–158× by Rust `openubem-results` + `openubem-schema` when compiled) into EUI, converts to carbon, aggregates to neighbourhood level, validates against measured data → `05_results.gpkg` + figures + interactive 3D viewer (§8) |

> **A sixth stage exists, and it is deliberately not part of this spine.** **Stage 6 — Outdoor
> Microclimate & Thermal Comfort** (§11) answers a different question — *what does it feel like to
> stand outside in this neighbourhood?* — and is **invoked explicitly, never as part of a standard
> run**. It reads Stages 1–5's artifacts read-only and writes its own `06_*` artifacts. It is a
> separate analysis product, not a sixth step every run pays for; §11 explains why that separation
> is a credibility decision rather than a technical one.

---

## 4. What gets simulated

### 4.1 The engine — EnergyPlus 23.1 + GPU/Rust acceleration (`gpusim` & `_openubem_rust`)

- **EnergyPlus 23.1** — the authoritative whole-building physics engine (heat balance, solar
  gains, conduction, infiltration, internal gains, HVAC), simulated over a full **8760-hour**
  annual run period driven by a real EPW weather file.
- **Native GPU/Rust heat-balance engine (`openubem/gpusim/`)** — a validated re-implementation
  of the declared EnergyPlus 23.1 Ideal-Loads physics ladder (`S0` single-zone through `S2b`
  multi-zone, solar, modal layered walls, and 3D exterior shading), backed by a **fail-closed
  router** (`openubem/gpusim/router.py`). Any building containing unsupported HVAC or EnergyPlus
  objects routes automatically to EnergyPlus 23.1 unchanged, and `auto` mode spot-checks 5% of
  accepted buildings against EnergyPlus for ongoing parity verification.
- **8-crate Rust acceleration core (`crates/`, compiled as `_openubem_rust`)** — replaces
  CPU-bound Python bottlenecks while preserving pure-Python fallbacks and bit-exact/shadow-parity
  guarantees: BVH exterior ray shading (**460.5×** vs Python CPU, **42.9×** vs Mac Metal),
  float64 multi-core `S0` thermal solver (**221.4×**), parallel SQLite/CSV results harvesting
  (**10.9–158.3×**), zero-copy IDF/schedule/CTF/ScriptF compilation (**2.0–33.1×**), clean-room
  microclimate SVF & UTCI (**21.3–53.6×**), compile-time physical-unit/provenance schemas
  (`openubem-schema`), and 3D zone extrusion (`openubem-extrude`, **1.7×**).
- **Automatic cross-platform fastest-backend selection (`openubem/gpusim/dispatch.py`)** —
  enabled by default (`OPENUBEM_SIM_ENGINE="auto"`, `OPENUBEM_GPUSIM_DEVICE="auto"`,
  `OPENUBEM_RUST_BACKEND="auto"`, `OPENUBEM_RUST_EXTRUDER="auto"`; the last one is `"0"` since 2026-12-23, FINDING 300/302). At runtime OpenUBEM probes
  OS, CPU cores, `_openubem_rust`, PyTorch CUDA/MPS, and CuPy and chooses the empirically fastest
  valid backend automatically:
  - **1,000 single-zone (`S0`) buildings:** on macOS Apple Silicon, **Rust multi-core CPU
    (`52.40 s`, `f64`)** beats both Python CPU (`~38 min`, **43.5×**) and Mac Metal (`62.65 s`,
    `f32`); auto-dispatch uses `cpu_rust` below 1,500 buildings and switches to `mps` at
    `>= 1,500`. On Windows/Linux NVIDIA CUDA + CuPy, auto-dispatch uses `cpu_rust` below 200
    buildings (avoiding GPU launch overhead) and `cuda` at `>= 200` (`52.59 s` on an RTX A400,
    **79×** faster than 1-core EnergyPlus).
  - **1,000 complex multi-zone shaded (`S1`–`S2b`) neighbourhood buildings:** on Windows/Linux
    CUDA + CuPy, hybrid **CUDA thermal kernels + Rust CWBVH8 shading** runs ~1,000 pooled
    European neighbourhood homes in **~10.2 min** (validated across 3,832 homes / 43,989 zones in
    Madrid, Lyon, London, and Bologna, `R²_kwh = 0.9825`). On macOS or CPU-only hosts, multi-zone
    buildings fail closed to parallel EnergyPlus while keeping Rust extrusion, shading,
    microclimate, and harvesting active.
  - Any backend can still be forced explicitly via environment variables (`energyplus`, `gpusim`,
    `cpu`, `mps`, `cuda`, `off`, `shadow`, `on`). Full records:
    `docs/docs_DONE/SETUP/GPU_based_compute/` and `docs/docs_DONE/SETUP/Rust_migration/`.
- **U.S. neighbourhood `gpusim` adaptation & Colab GPU campaign (`openubem/gpusim/us_adapter.py`,
  `openubem/gpusim/backends/general_host.py`, `scripts/gpusim/us_gpusim_runner.py`,
  `scripts/colab/openubem_us_gpusim_colab.ipynb`)** — adapts U.S. EnergyPlus IDFs (stripping
  `HVACTEMPLATE:*`, `CURVE:*`, and unsupported HVAC objects to `IdealLoads` `S2b` compatibility)
  so U.S. neighbourhoods execute on CUDA + CuPy (`Tesla T4`): Stage 1 (`hourly-pilot`) has
  completed across **1,367 buildings** (`730` NYC, `413` Austin, `224` LA; `144` hourly profiles,
  `0` NaNs, `engine == 'gpusim_s2b_ideal_loads'`), and Stage 2 (`retrofit-scenarios`, `8,139`
  buildings × `8` measure cells = `65,112` runs) runs via the same Colab T4 workflow.
- **Mandatory simulation progress indicators (every run, including the smallest ones):** every
  OpenUBEM simulation runner, test campaign script, and notebook — from single-building or
  small-batch smoke runs to full-city EnergyPlus, `gpusim`, Colab, Kaggle, and HPC campaigns —
  **must emit explicit percentage progress indicators** (`completed/total`, `XX.X%`, current
  stage or scenario cell, elapsed time, and ETA) flushed continuously (`flush=True` / `tqdm`)
  at every building or batch boundary. For remote or detached sessions (Google Colab Pro+
  background execution, Kaggle, or SLURM), runners must also periodically write and sync a
  lightweight progress heartbeat file (e.g., `progress.json` in the synced output directory) so
  live completion percentage stays inspectable without disturbing the active runtime.
- **Compute & Accelerator Guidelines — Google Colab GPUs/TPUs (Google AI Ultra, primary cloud accelerator route)** (`docs/docs_DONE/SETUP/gpu_tpu/antigravity_prompt_for_openubem_compute_routing.md`, `docs/COMPUTE_RESOURCES.md`):
  - **Default local CPU execution:** routine development, UBEM preprocessing, geometry/GIS parsing,
    lightweight EnergyPlus orchestration, and unit tests run locally on CPU (large multi-case
    EnergyPlus arrays continue to run on HPC/SLURM `Speed`).
  - **Mandatory Google Cloud accelerator routing (`2,000` monthly compute units):** whenever a task
    requires GPU or TPU acceleration (surrogate model training, neural network inference, large-scale
    parametric batch simulations, solar/radiation ray-tracing acceleration, or heavy parallelized
    calibration), do not run it on local CPU/GPU — route it to **Google Colab GPUs/TPUs**.
  - **Execution methods in Antigravity:** attach a Colab runtime directly to interactive notebooks
    (`.ipynb`) via the official **Google Colab extension** (`Select Kernel > Colab`); for automated
    `.py` scripts and agent runs, use **`google-colab-cli`** (`colab run` / `colab exec`) or the
    **Antigravity Colab skill (`colab-mcp`)** to launch a headless GPU/TPU runtime, execute the job,
    sync output artifacts back to the local `openUBEM` workspace, and auto-terminate.
  - **Hardware tiers:** default to **T4 / L4 GPU** for surrogate training, inference, and moderate
    parallel workloads to conserve compute units; reserve **A100 / H100 GPU or TPU** strictly for
    heavy training runs or large-scale urban sensitivity/calibration sweeps.
  - **Strict resource hygiene:** verify GPU/TPU allocation at runtime start (`nvidia-smi` or
    PyTorch/JAX device checks), explicitly terminate the runtime immediately after artifact retrieval
    (`Colab: Remove Server` or CLI auto-termination) to avoid idle compute-unit drain, and keep
    sensitive credentials and local-only raw datasets out of Colab unless explicitly sanitized and
    required.
- **Available cloud GPU/TPU & AI evaluation targets (Kaggle free quotas — opt-in, non-default)** —
  for workloads that complement local hosts and HPC (`Speed`) without modifying default EnergyPlus
  parity (`docs/docs_DONE/kaggleFree/PROMPT_Kaggle_Free_GPU_TPU_AI_OpenUBEM.md`):
  - **Linux NVIDIA CUDA testing & benchmarking (`GPU T4 x2`, `30 hrs/wk`, `32 GB` total VRAM, `12 h`/session):**
    enables running and validating `openubem.gpusim` Linux CUDA kernels (`torch_batched.py`,
    `general_cuda.py`, `S0`–`S2b` parity and `CUDA_S0_MIN_BATCH` crossover sweeps) when working from
    non-CUDA machines such as macOS Apple Silicon.
  - **Dense matrix & synthetic benchmark sweeps (`TPU v5e-8`, `20 hrs/wk`, `9 h`/session):**
    strictly opt-in, isolated experimental notebooks (`PyTorch/XLA` or `JAX`) for synthetic
    thermal-grid / view-factor or `OpenUBEM-Bench` sweeps, never mixed into default `cpu_rust` /
    `cuda` / `energyplus` paths.
  - **Report/eval-only AI Models (`$10/day`, `$100/mo` via Model Proxy / `kaggle-benchmarks`):**
    restricted to structured QA or synthetic metadata/archetype benchmark evaluation on open/synthetic
    fixtures — never fed into reported EnergyPlus kWh totals, and never used with restricted microdata.
  - **What stays off Kaggle:** full large-city (`10,000+` buildings) EnergyPlus CPU array campaigns
    stay on HPC/SLURM (`Speed` `sbatch --array`) because Kaggle caps at 4 CPU cores, 12 h walltime,
    and ~20 GB `/kaggle/working/` output.

### 4.2 The end-uses

Each building's IDF carries packaged HVAC (**PTAC** — Packaged Terminal Air Conditioner)
per thermal zone, with a per-archetype rated cooling COP and heating-coil type. Because the
HVAC is real equipment (not an idealised abstraction), EnergyPlus reports **metered**
energy that is directly comparable to a utility bill. The simulation produces:

| End-use | Simulated? | Notes |
|---|---|---|
| Space heating | ✅ | electricity + natural gas, per archetype coil type |
| Space cooling | ✅ | DX electricity via PTAC COP |
| Lighting | ✅ | from archetype lighting power density |
| Plug / equipment | ✅ | from archetype equipment power density |
| Fans | ✅ | metered separately (not folded into the headline total) |
| Pumps / DHW / refrigeration / cooking | ❌ | not modelled — added back in reporting (§6) |

### 4.3 The outputs per building

- **EUI** (Energy Use Intensity, kWh/m²·yr) per end-use and a total.
- **Carbon** (kg CO₂e/m²) — electricity end-uses × state eGRID 2022 factor; heating gas ×
  0.181 kg CO₂e/kWh.
- **IOD** (Indoor Overheating Degree) — a summer thermal-comfort metric.

---

## 5. Simulation resolution

This is the part most people ask about. There are two resolutions: **spatial** (how the
building is divided up) and **temporal** (how time is divided up).

### 5.1 Spatial resolution — one model per building, adaptive thermal zoning

The unit of simulation is **one building = one IDF = one EnergyPlus run**. Inside each
building, the number of **thermal zones** is chosen automatically based on the building's
size and type. It is **not** always single-zone — there are three strategies
(`openubem/geometry/zoning.py`):

| Strategy | When it is used | Zones |
|---|---|---|
| **`single_zone`** | Genuine 1-floor buildings (`num_floors == 1`) | One zone for the whole building |
| **`one_zone_per_floor`** | Multi-floor **residential / tall** buildings, **small** (<500 m²) commercial, or unclassified | One zone per floor |
| **`perimeter_core`** | Multi-floor **commercial ≥ 500 m²** | Core + perimeter zones per floor (4.57 m perimeter depth) |

So a small house is one zone; a 10-storey apartment is ten zones (one per floor); a large
office tower is core+perimeter zones on every floor. The pipeline degrades gracefully —
narrow buildings or courtyard footprints that can't form a valid core fall back to
one-zone-per-floor.

**Floor area** (the denominator for EUI) is always `footprint_area_m2 × num_floors`.

#### The user-selectable resolution switch

The three strategies above are applied **automatically** in the default `auto` mode, but the
fidelity is now **user-selectable**: a `resolution_mode` parameter
(`docs/docs_DONE/SETUP/Simulation_Resolution/resolution_sets/PLAN_resolution_mode_switch.md`) lets the user fix the
zoning per study — coarse for early-design screening, finer for detailed work. Five modes:

| Mode | What it does | Zones/building | Status |
|---|---|---|---|
| **`auto`** *(default)* | adaptive — picks per building | mixed | ✅ validated (baseline) |
| **`building`** | whole building = 1 zone | 1 | ✅ validated |
| **`floor`** | each floor = 1 zone | `num_floors` | ✅ validated |
| **`fast_zone`** | generic core + perimeter on every floor, **every** archetype | ~5 × `num_floors` | ✅ validated |
| **`layout_assign`** | **archetype prototype substitution & area scaling** — assigns a validated DOE/ASHRAE 90.1 baseline IDF (E+ 23.1 library) and scales it (√S geometry, S loads) to the real building's floor area | Real DOE-prototype zone count (1–256, archetype-specific) | ⚠️ adopted for zone/HVAC-topology studies — **not certified for fleet-level EUI reporting**, see §5.1.2 |
| **`zone`** | room-level polygon layout generation (deferred; see `layoutAssigner` for standardized replacement) | many | ⏸ replaced by `layout_assign` |

`building` and `floor` reuse strategies the code already has (`single_zone`,
`one_zone_per_floor`); `fast_zone` extends the core+perimeter slicing to **all** archetypes
regardless of area. `auto` is the validated baseline that produced the 8,160-building
benchmark (§7.2).

`layout_assign` has since been run at full fleet scale, separately from the four modes below and
their 8,160-building cluster matrix: the storey-matching arc's T20 harvest (12 cells / 8,160
buildings, closed 2026-08-04) reports **8,153/8,160 = 99.914% success, median `total_eui`
122.23 kWh/m²/yr** (the prior harvest, T19, was 7,990/8,160 = 97.92%, median 103.75). ⚠ superseded 2026-09-10: restated at 153.95 kWh/m² over 8,139 buildings (different population from 8,153 — see previous/PLAN_accuracy-restatement-2026-09-09.md T08, CP-4). Do not diff the two numbers without stating both populations. **Most of ⚠ superseded 2026-09-30: adopted 172.41 kWh/m² and 981,720 t CO₂e over the same 8,139 buildings (153.95 / 881,743 missed district heating and double-counted cooking + refrigeration in 129 buildings — see docs/docs_DONE/openings/implemenation/previous/PLAN_ten-items-close-2026-09-29.md CP-1). ⚠ superseded 2026-09-30 (three rulings): adopted 171.38 kWh/m² and 1,146,454 t CO₂e over the same 8,139 buildings — see docs/docs_DONE/openings/implemenation/previous/PLAN_three-rulings-2026-09-30.md CP-B. ⚠ superseded 2026-10-21: restated at 154.10 kWh/m² / 1,037,572 t over 8,139 buildings (hot water counted once, D-IMP-05; see docs/docs_DONE/IMP/archive/PLAN_paper-improvement-implementation-2026-10-21.md T13). ⚠ superseded 2026-12-30: 151.07 kWh/m² and 1,023,620 t CO₂e over 8,138 of 8,139 U.S. buildings (roof sun and wall repairs, own GPU engine; `openubem/outputs/comparisons/us_gpu_savings_carbon_2026-12-30.csv`).
that gain is not the storey-matching arc's own work:** of the +163 additional passing buildings,
+150 come from a pre-existing convergence fix (E-LA-20, landed 2026-07-25, before this arc began)
surfacing at fleet scale for the first time; the arc's own fixes and other, uninvestigated
per-cell recoveries account for +16 more, net of 3 regressions.

The mode's standing disposition, after that arc closed: **adopted for high-fidelity zone and
HVAC-topology studies**, and **not certified for fleet-level energy-per-area (EUI) reporting**.
Four limitations are documented, not hidden. Two are updates to this document: limitation 2 (the
envelope) is now resolved in code; limitation 3 (internal loads) is new to this document as of
2026-08-05 — it existed in the underlying arc record before that, but had not previously been
surfaced here.

1. **Fixed-capacity auxiliary equipment** — transformers, DHW tanks, HVAC coils — is not yet
   scaled with the building. This produces a clean, deterministic failure mode rather than random
   noise: across a measured population of 439 buildings, transformer overload is 0% at every
   residual storey-multiplier ≤ 7 and 100% at every multiplier ≥ 8.
2. **The baseline's native Buffalo CZ 6A envelope is now climate-patched** to the real building's
   own vintage and climate zone in code — `envelope_patcher.patch_envelope()`, called at
   `openubem/idf/builder.py:481`, is reached on the `layout_assign` path for every building that
   has a DOE baseline (i.e. every building except the ~8.8% with no `ARCHETYPE_IDF_MAP` entry,
   which never enter this code path at all). This resolves the limitation as it was originally
   written; it has not been separately re-validated for physical correctness beyond the fleet run
   described above.
3. **Internal loads are modelled as 2022-code construction, regardless of the building's real
   vintage.** Lighting and equipment power densities come from the `ASHRAE901_*_STD2022`
   prototypes. This is the asymmetry to hold onto: the envelope *is* patched to the real vintage
   (limitation 2, above); the internal loads are *not*. This is a direct consequence of prototype
   substitution, not a defect — but it had never been quantified before the storey-matching arc's
   close, and it is roughly half (not precisely measured as such — the arc's own wording is
   "roughly") of a fleet-wide **−29.1%** median difference between `layout_assign` and the other
   resolution modes. Register item **OPEN-03**. ⚠ Corrected 2026-08-20 (register II, OPEN-03): the
   "roughly half" was measured at **about 8 %** of the pooled gap, and the gap is a difference in
   where the loads come from, not in their vintage — both modes ignore vintage equally.
4. **The floor area an EUI is divided by is nominal, not simulated — the most consequential open
   issue.** Every EUI this mode has reported, including the 122.23 kWh/m²/yr above, divides
   simulated energy by the building's *nominal* floor area (`footprint_area_m2 × levels`), not by
   the floor area EnergyPlus actually simulated. The file EnergyPlus writes recording the floor
   area it actually simulated, `eplusout.eio`, is deleted unconditionally by the shared cluster
   template, so no fleet-scale EUI in this mode has a verified denominator. **Measured** locally
   on 6 real buildings with `eio` retained: buildings where storey-matching actually applied hold
   to within ~0.002%; buildings it does not reach are off by exactly 4/3. **Inferred from the code
   contract, not measured:** most of the fleet — 6,939 of 7,442 evaluated buildings — falls into
   the second, unverified case.

See §5.1.2 immediately below for the substitution mechanism and why its reach is limited by
design, and §10 of the resolution results document for the full structural comparison. Full
record, real EUI numbers, and comparison figures:
[`docs/docs_DONE/SETUP/layoutAssigner/figures/OpenUBEM_results_LayoutAssigner.md`](../docs_DONE/SETUP/layoutAssigner/figures/OpenUBEM_results_LayoutAssigner.md).

All four active modes were validated across the full 12-cell / 8,160-building matrix
(2026-07-01): internal loads **conserve** across modes — the same building simulated at any
resolution accounts for the same total floor area (`footprint_area_m2 × num_floors`), so a
`building`-mode tower is not under-counted relative to its per-floor version. The **EUI a
building reports still differs by mode** — coarser zoning under-predicts annual heating ~10–26%
and shifts peak/solar behaviour — and that is **correct physics, not error**: the differences
are largest for tall, deep, resolution-sensitive buildings and **wash out to < ~2.3%** once
results are aggregated to district scale. Use `building`/`floor` for screening and stock
totals; they are **not** appropriate for peak-demand or equipment-sizing studies (that is what
the deferred `zone` mode is for).

The `zone` mode is a later, **opt-in** upgrade — it is never used by `auto`, so fleet runs and
the validated 8,160-building baseline are unaffected. Earlier deep research
(`deepResearch/layoutMapping/`) had concluded that faithfully reproducing each prototype's *exact
zone count* was not worth building for the **average rectangular** case (< 5 % EUI change, below
validation tolerance). The current work (§5.1.1) revisits that for the case the research flagged as
the real gap: **non-rectangular footprints** (L/U/T/courtyard), which the coarser strategies cannot
zone at all and silently degrade — and for the archetypes (offices, hotels, schools) where room-level
detail actually moves EUI by 10–20 %.

### 5.1.1 Room-level layout generation (`zone` mode)

`openubem/geometry/layoutGenerator.py` is the engine behind `zone` mode. It closes a real gap:
the coarser strategies can only zone rectangular plates, and **silently degrade any L / U / T /
courtyard footprint to one-zone-per-floor** — a courtyard (donut) footprint would otherwise cause
an EnergyPlus *Fatal*. The layout generator instead builds a plausible **room-level floor plan** from
the building's true footprint:

1. **Classify the footprint shape** (compact / slab / L / U / T / cross / courtyard-O / ribbon)
   from pure geometry metrics — rectangularity, convexity, reflex-corner count — no fitted thresholds.
2. **Decompose** non-rectangular shapes into rectangular wings (orthogonal cuts at reflex corners;
   courtyards split into four hole-free wings so no holed polygon is ever extruded).
3. **Pack each wing** with a **double-loaded corridor** down its spine and **DOE-standard room
   modules** on either side (for MidriseApartment: 1.68 m corridor, 7.62 m unit depth, 11.58 m bay).
4. **Conserve loads.** Per-space-type intensities (an apartment ≠ a corridor: the corridor has zero
   equipment and zero occupancy) are re-normalised so the building's total lighting / equipment /
   people **exactly match the archetype total**, regardless of how the geometry came out
   ("Space-Type-Weighted Normalization").
5. **Wire interior boundaries** correctly: unit↔unit walls = Adiabatic (same setpoint), corridor↔unit
   = matched Surface pairs, courtyard-inner walls = Outdoors (self-shaded, never merged with the outer ring).

**Every dimension traces to a cited source** (DOE prototype geometry, ASHRAE 90.1, IBC) — zero fitted
parameters — and every generated zone carries provenance. The build sequence is **MidriseApartment first**
(its DOE prototype *is* a corridor+units layout, so the generator can be validated by reproducing the DOE
standard), then expansion to offices / hotels / schools.

**Status (2026-07-02):** classifier, packing engine, per-space loads, and conservation are implemented
and pass synthetic unit tests; EnergyPlus stability across all shapes and the DOE-standard reproduction
are still being finalised. **This track is parked pending a root-level engine redesign — on
2026-08-04 the user explicitly excluded it as a direction currently being continued** (record kept,
not deleted, at `docs/docs_TODO/layoutgenerator/`; status as of 2026-08-05). It is **not** yet a
validated baseline.

### 5.1.2 Prototype substitution (`layout_assign`)

**The two names are confusingly similar and describe opposite approaches.** `layoutGenerator`
(§5.1.1) is a **tailor** who measures you and cuts the cloth to your body: right shape by
construction, but building that tailor turned out to be hard, which is why it is parked.
`layoutAssigner` (this section) takes a **beautifully made suit off the rack** and alters it: the
suit's interior is excellent — proper lining, real construction, far better than the tailor could
improvise — but it isn't your shape. Both limitations below follow from that: the wrong-floor-area
problem is being charged for the whole size-4 suit's cloth while measured against a size-1 body, and
the shape-distortion problem (Q3, OPEN-18 — closed 2026-08-21 without a fix, so the limitation stands) is an alteration that takes in the width but not the
length.

Where `zone` mode (§5.1.1) *builds* a room-level floor plan from a real footprint, `layout_assign`
takes the opposite approach: it **replaces the whole building with a validated DOE/ASHRAE 90.1
baseline prototype IDF** for the building's archetype (E+ 23.1 library), then scales that baseline
to fit — plan geometry by `√S`, internal loads by `S`, where `S` is the real building's floor area
divided by the baseline's own. The result carries the DOE prototype's real, exact zone count (1 to
256 depending on archetype) rather than a generic core/perimeter approximation.

**Storey matching.** A real building is rarely the same height as its assigned prototype. Before
this arc, every real building silently inherited the prototype's own native storey count regardless
of its real height. `match_storeys()` (`openubem/geometry/layout_assigner.py`) fixes this for one
case: it computes a residual `Zone.Multiplier` on the prototype's middle repeatable floor band so
the *total simulated storeys* equal the real building's `num_floors`.

**Its reach is narrow, and that is a design decision, not an oversight.** The mechanism only
expresses `n_proto ∈ {1, 3}`, and only when the real building is *taller* than its prototype
(`n_real > n_proto`). `SmallOffice` (2,848 fleet buildings, `n_proto == 2`) and every
`n_proto ≥ 4` archetype fall back permanently, as does any building *shorter* than its prototype —
the common case at the fleet's median size. A later correctness fix narrowed the taller case further
still: `HighriseApartment` now only matches at `n_real ∈ {10, 18, 26, …}`, `MidriseApartment` only at
even `n_real ≥ 4`. Extending the mechanism to the shorter case was considered and explicitly
declined: storeys stay invisible in the building's rendered geometry either way (a `Zone.Multiplier`
changes simulated energy, never a vertex), so extending it would perturb the thermal model of the
majority of buildings that currently run untouched, in exchange for reach rather than correctness.

**The consequence: the floor area an EUI is divided by is not always the floor area simulated.**
Every EUI this mode reports divides simulated energy by the building's *nominal* floor area
(`footprint_area_m2 × levels`), never by the floor area EnergyPlus actually simulated. Where storey
matching applies, those two areas agree (**measured**, 6 real buildings with the verifying
`eplusout.eio` file retained: within ~0.002%). Where it does not apply — most of the fleet — they can
differ sharply: a real one-storey building assigned a four-storey `MidriseApartment` prototype gets
its one storey's worth of floor area divided into *four storeys'* worth of simulated energy, giving
**a correct number for the wrong building**. (**Inferred from the code contract, not separately
measured:** this is the situation for most of the fleet — 6,939 of 7,442 evaluated buildings.) This
is why `layout_assign` is not used for fleet-level EUI reporting today (§5.1).

Full mechanism detail, the fleet-scale evidence above, and the structural comparison against the
other four modes: §10 of
[`Results/OpenUBEM_results_Resolution.md`](Results/OpenUBEM_results_Resolution.md) and the frozen
arc record,
[`docs/docs_DONE/SETUP/layoutAssigner/figures/OpenUBEM_results_LayoutAssigner.md`](../docs_DONE/SETUP/layoutAssigner/figures/OpenUBEM_results_LayoutAssigner.md).
Zone-count fidelity across all 28 mapped archetypes, T20 harvest:
![layout_assign zone-count fidelity vs. the other four modes](../docs_DONE/SETUP/layoutAssigner/figures/layout_assign_vs_modes_zone_fidelity.png)

### 5.2 Temporal resolution

- **Annual run period**, **8760 hourly timesteps**.
- Schedules (occupancy, lighting, equipment, thermostat setpoints) are hourly fractional
  profiles drawn from DOE prototype building schedules per archetype.

### 5.3 What the resolution is *not*

OpenUBEM is a **stock-level / neighbourhood** model. It is deliberately not a
detailed-design tool: it does not model individual rooms, specific duct/plant networks,
occupant behaviour per unit, or sub-hourly dynamics. The archetype + adaptive-zoning
approach is the trade-off that makes thousands of buildings tractable.

---

## 6. Reporting: simulated vs. reconstructed energy

EnergyPlus, as configured, meters four end-uses (heating, cooling, lighting, equipment;
fans separately). Real buildings also use energy for pumps, hot water, refrigeration, and
cooking. The **reporting layer** adds those missing service loads back using published
CBECS-2018 end-use fraction splits — producing a "reconstructed" whole-building EUI that is
comparable to a real utility total. This is **post-processing only**: it never re-runs the
simulation or changes the physics. Full method in
[`simulated_vs_reconstructed_methodology.md`](simulated_vs_reconstructed_methodology.md).

---

## 7. Locations

### 7.1 Where it can run

Anywhere OpenStreetMap has building footprints and a weather station exists within ~300 km
(the EPW search radius). The four input modes are address, coordinate, bounding box, or a
pre-downloaded OSM XML file.

### 7.2 Where it has been validated

OpenUBEM has been validated at neighbourhood scale across **three U.S. cities**, in a
**12-cell matrix** (four urban-density cells per city), totalling **8,160 buildings** with
100% EnergyPlus success:

| City | Density cells | Measured benchmark |
|---|---|---|
| **New York City** | centre / urban / suburban / rural | NYC Local Law 84 (LL84) |
| **Los Angeles** | centre / urban / suburban / rural | LA EBEWE |
| **Austin** | centre / urban / suburban / rural | CBECS proxy |

All buildings are also scored against the **national CBECS 2018** survey across three census
regions (mid-Atlantic, Pacific, West-South-Central). Every validation gate is **report-only
— never tuned to pass**.

**Headline result (adopted baseline):** city-overall EUI within **±9%** of measured in all
three cities (NYC +2.1% / LA −3.7% / Austin −8.6%), with national CBECS NMBE and R² passing
in all three regions — using a **zero-fitted-parameter** model.

---

## 8. Visualizing results — the interactive 3D viewer

Alongside the static 2D EUI choropleths (`openubem/outputs/comparisons/phaseE_overview_grid.png`), OpenUBEM
produces an interactive, browser-based **3D viewer** of a simulated neighbourhood — the navigable 3D analogue
of that flat grid. Each building is extruded to its real massing and colour-coded by simulated energy use; you
can orbit the neighbourhood, click a building, and drill into its surfaces. It ships as **one self-contained
HTML file** you open by double-clicking: no server, no install, no network. (Reference: `openubem/viz/`; pilot
output `openubem/outputs/nyc_centre_viewer.html`.)

### 8.1 The two constraints it never breaks

1. **Faithful-to-model.** It renders *exactly* what the pipeline produced — real IDF geometry, real
   `05_results.csv` values — and never fabricates geometry or interpolates a value. Where a fact is *absent* in
   the source (e.g. a legacy run with no confidence field), it shows **"not recorded"**, never a made-up default.
2. **Self-contained / offline / reproducible.** The 3D engine, styles, scene data, and map background are all
   inlined; the file opens from `file://` with **zero external network requests**, and rebuilding it from the
   same run gives a byte-identical file.

### 8.2 What it shows

| Layer | Detail |
|---|---|
| **Energy colouring** | Per-building `total_eui_kwh_m2` extruded + shaded on a sequential viridis/cividis ramp (quantile-5 / continuous toggle) — the same quantity as the 2D grid, in 3D. |
| **Two levels of detail** | *Neighbourhood:* buildings as masses for fast navigation. *Building:* on select, a building drills into its individual surfaces **and windows/doors**. |
| **Provenance** | Per-building lineage in the same panel — resolution-mode border, trust badge, a hatch for failed buildings, and a detail pane with the raw `data_quality_flag` tokens. (Novel — no comparable UBEM viewer ships per-building provenance.) |
| **Zone honesty** | A building's interior "zone breakdown" opens **only** when the pipeline made real zone geometry (`perimeter_core` / `room_layout`, §5.1). Synthetic zones are prohibited. |

### 8.3 Map basemap + flat-footprint clarity *(added 2026-07-03)*

- **Map basemap.** Buildings sit on a real street map (© OpenStreetMap contributors © CARTO), so each
  neighbourhood's exact location is visible — the same context as the 2D grid. Faithfulness is kept by baking
  the map **once at export time** (fetched, reprojected to the run's UTM frame, embedded as an image) rather
  than streaming live tiles, so the shipped file stays fully offline.
- **Flat-footprint clarity.** Some very large footprints render nearly flat because OpenStreetMap carries no
  above-ground height for them — the clearest case is **Grand Central Terminal** (an underground train station:
  no floors/height in OSM). These now get a distinct style and a **"Height: not in OSM — footprint only"** badge
  so they read as an honest data gap, not a broken building. Their geometry is left untouched — no height is
  invented.

### 8.4 How it's produced, and coverage

The viewer is a **Step-5 post-processor**: after a run's `05_results.*` exist, it reads the run's geometry
(`01_buildings.gpkg` + archived IDFs), values, and provenance, assembles a CityJSON scene in one shared UTM
frame (EPSG:32618), and injects it — with the vendored 3D engine — into a frozen HTML shell, writing
`openubem/outputs/<run_id>_viewer.html`. The per-run step is pure Python; the engine is built once and vendored.
It is built and validated on the **nyc_centre** pilot first, then batch-generated for all **12 phaseE cells**
(NYC / LA / Austin × Centre / Urban / Suburban / Rural). Full engineering detail:
`docs/docs_DONE/VISUALS/3D-visualization/PLAN_3dviz_implementation.md`.

### 8.5 The result-parameter model, and the European district viewers *(added 2026-08-28)*

A viewer carries **two independent things**: the *geometry channel* (always present) and one or more *result
channels* (present only when a run produced them). The four European district viewers
(`openubem/outputs/3D/eu_<neighbourhood>_viewer.html`, mirrored to
`docs/docs_ACTIVE/europeanLocations/outputs_3D/`) are the reference case for what happens when the second is
missing, and they are the model to copy for any new result parameter.

| Channel | Bound from | Behaviour when absent |
|---|---|---|
| **Geometry** | `02_residential_manifest.gpkg` + `02_excluded_manifest.gpkg` (Step-2 footprints, OSM / IGN BD TOPO / municipal cadastre) | never absent — a viewer without geometry is not built |
| **Height** | `height_m`, else `levels` × 3.0 m, else 9.0 m | never silently defaulted: every building states which of the three it used, and the panel counts them |
| **EUI** | Step-5 `05_results.csv`, or an `S2` per-building campaign manifest | **the control renders, disabled**, with the reason on the face of the panel; where only *some* buildings are bound, the rest stay grey and read `not simulated` |
| **Layout / Floor Plan** | Procedural side-car (`EU-11/<DISTRICT>/layouts/<building_id>.json`), multi-angle sweep / radial sector partition | clicking any building opens a **2D floor-plan pop-up modal** with storey selector, metric scale bar, and North arrow; fallback buildings show footprint outline with named reason (`FINDING EU-S2-01`); unsimulated/excluded show unsimulated notice |

**Rule: a result parameter is wired, not conditional.** The EUI colouring and its range filter exist in every
viewer. When no results are bound the button is disabled, the filter reads `not bound`, and the panel states
*"This district stops at Step 2 — no `05_results.csv` and no per-building EUI exist for it."* Nothing is
interpolated, defaulted, or borrowed from another district or from an archetype campaign. This is §8.1's
first constraint applied to a whole channel rather than to a single field: **an absent result is shown as
absent.** A new result parameter (peak demand, comfort hours, retrofit delta) is added the same way — one
colour mode, one range filter, one honest disabled state.

**Floor plans, dwelling layouts, and multi-storey stacking (EU-12 / EU-13).** Clicking any building opens an offline **2D floor-plan pop-up**
drawn to scale with an interactive storey selector, metric scale bar, and North arrow.
- **Multi-Storey Stacking (`FINDING EU-12-01` Resolved)**: Emitted layouts repeat the in-plane dwelling partition across every floor index ($s = 0 \dots N-1$) with explicit $Z$ bounds ($z_{\text{floor}} = s \times 3.0\text{ m}, z_{\text{ceiling}} = (s+1) \times 3.0\text{ m}$), enabling per-floor exploration in the viewer pop-up.
- **General Partitioning (`D-EU-33`)**: The geometric partition combines multi-angle sweep (equal-width and equal-area continuous cutting) and radial sector partitioning for courtyard/ring shapes, lifting coverage across non-convex and courtyard topologies without relaxing `audit_european_floor_partition` tolerances (99.08% pass rate across broad footprints).
- **Four-Tier Dwelling Imputation**: Where observed dwelling counts are absent (Lyon, London, 3 in Madrid), counts are derived via the four-tier cascade and tagged as `DWELLING_LAYOUT_EMITTED_IMPUTED_COUNT` with explicit provenance (e.g. `IMPUTED_TIER4_STATISTICAL_TABULA`), visibly badged in the UI.
- **Massing-Box Fallbacks**: Narrow footprints ($< 8.0\text{ m}$) and the 10 surviving audit failures display the footprint outline alone alongside their explicit fail-closed reason (e.g. `NARROW_FOOTPRINT_LT_8M`, `PARTITION_AUDIT_FAILED`, `INSUFFICIENT_EXTERIOR_FACADE_LT_2_50M`).

**Partial binding — the EU-11 full-district campaign.** Three of the four districts are **partly bound**,
and `IT-BOL-GALVANI2` remains unbound:
- `ES-MAD-BERRUGUETE`: bound on **957 of 1,194** residential buildings from `es_mad_berruguete_manifest.csv`
  (Catastro years, ERA5 Madrid 2010 weather, EnergyPlus 23.1 on Speed; 4 `EPLUS_FATAL` excluded),
  area-pooling to **79.0862 kWh/m² heating over 999,191.1457 m²** (geometry: 189 `FALLBACK_PENDING_LAYOUT`,
  2 `FALLBACK_PENDING_LAYOUT_MISSING_DWELLING_COUNT`, 769 `DWELLING_LAYOUT_EMITTED`, 1
  `DWELLING_LAYOUT_EMITTED_IMPUTED_COUNT`). The remaining 233 buildings render grey as `not simulated`.
- `FR-LYO-HAUTCOEURPENTES`: bound on **290 of 530** residential buildings from `fr_lyo_hautcoeurpentes_manifest.csv`
  (IGN BD TOPO years, ERA5 2023 Lyon-Bron weather, EnergyPlus 23.1 on Speed; 7 `EPLUS_FATAL` excluded),
  area-pooling to **70.0619 kWh/m² heating over 394,414.574 m²** (58 narrow massing-box fallbacks, 239
  dwelling layouts with imputed count). 🔴 **Not comparable to `s2_campaign_v3` (60.7087 kWh/m², 31-building
  Windows sample)** — per `FINDING 187`/`FINDING 190` the Speed Linux engine is a distinct binary/platform.
  The other 233 buildings render grey as `not simulated`; **226 of those 233 are excluded by the ruled
  `D-EU-04-G` typology table rather than by any missing datum** (`TYPOLOGY_SIGNALS_DISAGREE` 189,
  `TYPOLOGY_DWELLINGS_IN_REGISTRY_GAP_13_14` 37) — see `FINDING 203`.
- `GB-LDN-STDUNSTANS`: bound on **81 of 1,242** residential buildings from `gb_ldn_stdunstans_manifest.csv`
  (EPC age bands, ERA5 London 2015 weather, EnergyPlus 23.1 on Speed; 1 `EPLUS_FATAL` excluded),
  area-pooling to **74.7151 kWh/m² heating over 90,790.3794 m²** (13 massing-box fallbacks, 69 dwelling
  layouts with imputed count). The other 1,160 buildings render grey as `not simulated`.

**Bologna, and the `construction_period_provenance` field (`EU-14`, `D-EU-34`).** `IT-BOL-GALVANI2` was
bound on **1,202 of 1,220** residential buildings, area-pooling to **55.5346 kWh/m² heating over
2,520,390.9432 m²** (796 `DWELLING_LAYOUT_EMITTED_IMPUTED_COUNT`, 408
`FALLBACK_PENDING_LAYOUT_MISSING_DWELLING_COUNT`, 2 `EPLUS_FATAL` excluded, 16 excluded pre-run).

🔴 **It is bound on an imputed construction period, and the manifest says so on every row.** No
per-building observed construction year exists in any open source for Bologna — the sweep in
`docs/docs_ACTIVE/europeanLocations/implementation/EU11_Bologna_construction_year_investigation.md` stands,
and the INSPIRE Buildings WFS retry required by `PROMPT_EU-14` §1 failed again on all nine endpoints
(DNS / 404 / 500, evidence in `openubem/outputs/eu_evidence/EU-14/inspire_wfs_probe_evidence.json`).
`D-EU-34` therefore authorises a **tagged** imputation: each footprint's TABULA period is the dominant
ISTAT 2011 construction-period band of the census section containing its centroid.

This adds one field to the result-parameter model, and it is the template for any future imputed input:

| Field | Where | Values | Rule |
|---|---|---|---|
| `construction_period_provenance` | per-building campaign manifest (`MANIFEST_COLUMNS`, `scripts/cluster/harvest_eu11_district.py`) and `prepared_buildings.csv` | `IMPUTED_CENSUS_SECTION_CONSTRUCTION_PERIOD`, or empty where the period came from an observed year | **an imputed input is tagged at the row, not in a footnote** — the tag travels with every number derived from it |

**Rule: a tagged input may be used, but never untagged.** The Bologna figure may be quoted only with
`IMPUTED_CENSUS_SECTION_CONSTRUCTION_PERIOD` stated in the same sentence, and may never be merged into a
pooled figure with the three observed-year districts without it. This is §8.1's constraint applied to an
*input* rather than a result: **an imputed input is shown as imputed.** Full record:
`openubem/outputs/eu_evidence/EU-14/RESULTS_EU-14.md`.

⚠ **Bologna has no floor-plan pop-ups — 0 layout side-cars.** `scripts/emit_eu11_layout_sidecars.py` is
incompatible with the ISTAT-imputed path and must not be run against Bologna until `EU-14B` repairs it; the
pop-up correctly shows the footprint outline and a named reason instead.

**Every viewer ships with its data folder.** A generated `.html` is never the only artefact: beside it sits
`eu_<neighbourhood>_data/`, linked from the panel's **Data folder** row, holding `buildings.csv` (one row per
building: class, tag, footprint, storeys, height and *which of the three height sources produced it*, year,
EUI and its status), `results.csv` plus the untouched `results_source.csv` **only where a run exists**,
`layouts/` holding per-building side-car JSONs, `sources.json` (the repo-relative path and **sha256 of every input artefact read**, the Speed platform/engine
metadata, and the layout and EUI coverage fractions), and an `index.html` restating the binding status. The rule: **a self-contained
page for reading, an open folder for checking** — nothing in the viewer is unreachable from the files next to it,
and an absent `results.csv` is absent on purpose, not empty by accident.

**Note on the engine.** These four use a small dependency-free canvas renderer rather than the vendored
three.js shell of §8.4, because that shell builds its geometry from **per-building IDFs**, which a Step-2
district does not have. Both obey §8.1: self-contained, offline, and faithful to what exists.

### 8.6 Opt-in Google Maps 3D Web & AI Studio Companion

Alongside the offline-first `viewer_export.py` HTMLs, `openubem/viz/gmaps_web_export.py` and
`scripts/export_gmaps_3d_companion.py` provide an **opt-in online companion package** that exports
WGS84 footprints (`buildings_wgs84.geojson`), source metadata (`sources_manifest.json`), a standalone
`<gmp-map-3d>` web app (`companion_3d_app.html`), and an AI Studio prompt (`ai_studio_prompt.md`)
when a Google Maps API key is supplied in the browser. It is implemented and offline-tested (live API
and browser verification pending runtime credentials; see
`docs/docs_DONE/GMaps/PROMPT_MANAGER_gmaps_handoff.md`) and does not alter `viewer_export.py` or the
default offline viewer artifacts.

### 8.7 Opt-in GeoLibre Interactive GIS Workspace & Notebook Companion

Alongside `viewer_export.py` and `gmaps_web_export.py`, `openubem/viz/geolibre_export.py` and
`scripts/export_gmaps_3d_companion.py`'s GeoLibre counterpart `scripts/export_geolibre_project.py`
provide an **opt-in, zero-API-key GeoLibre companion** (requiring only the optional `openubem[geolibre]`
extra for Jupyter `anywidget` rendering). It reads Stage 1–6 artifacts read-only (joining optional
results CSVs and Stage 6 OSM context layers), derives a non-destructive `extrusion_height_m` column,
and emits `<cell>.geolibre.json` (with 2.5D `fill-extrusion`, graduated choropleths, click/hover
popups, STAC-aligned provenance metadata, legend, camera bookmarks, and Story Map chapters),
`buildings_wgs84.geojson` (ready for DuckDB-WASM SQL in `geolibre.app`), `geolibre_viewer.html`,
and `sources_manifest.json`. See [`OpenUBEM_geolibre_integration.md`](OpenUBEM_geolibre_integration.md).

---

## 9. Two properties worth knowing

- **Deterministic & reproducible.** All stochastic operations use a seeded RNG; artifacts
  carry provenance columns and versioned schemas. The same inputs give the same outputs.
- **Resume-capable.** Step 4 writes a manifest, so a partially-completed fleet run resumes
  without re-simulating buildings that already succeeded — important at city scale.

---

## 10. Where to go next

| You want… | Read |
|---|---|
| The full feature reference | `README.md` (root) |
| **Occupancy, DL surrogates & LLM synthesis (`GSSCanada` companion)** | [`OpenUBEM_occupancy_ai_collaboration.md`](OpenUBEM_occupancy_ai_collaboration.md) & `scripts/occupancy_ai/README.md` |
| **Outdoor analysis — UTCI, microclimate, site measurements** *(the outdoor counterpart to this document; §11 below, Stage 6 is built and live-run-verified on real geometry)* | [`OpenUBEM_outdoor_analysis_reference.md`](OpenUBEM_outdoor_analysis_reference.md) |
| The interactive 3D viewer (§8) design + tasks | `docs/docs_DONE/VISUALS/3D-visualization/PLAN_3dviz_implementation.md` |
| **GPU-accelerated simulation engine (`gpusim` M0–M8 + auto-dispatch)** | `docs/docs_DONE/SETUP/GPU_based_compute/BUILD_SPEC_gpu_heat_balance_engine.md` |
| **Selective Rust migration (8 crates, benchmarks, parity gates)** | `docs/docs_DONE/SETUP/Rust_migration/PLAN_rust_migration.md` |
| **Opt-in GeoLibre GIS workspace & notebook companion (§8.7)** | [`OpenUBEM_geolibre_integration.md`](OpenUBEM_geolibre_integration.md) |
| **Opt-in Google Maps Platform extensions & 3D companion (§8.6, §11.2)** | `docs/docs_DONE/GMaps/PROMPT_MANAGER_gmaps_handoff.md` |
| **Available Copernicus CDSE open Earth Observation scope (Stage 6)** | `docs/docs_DONE/CDSE_access/PROMPT_CDSE_OpenUBEM_Integration.md` |
| **Compute & Accelerator Routing Policy (Google Colab / Google AI Ultra, §4.1)** | `docs/docs_DONE/SETUP/gpu_tpu/antigravity_prompt_for_openubem_compute_routing.md` & `docs/COMPUTE_RESOURCES.md` |
| **Available Kaggle free GPU/TPU & AI evaluation targets (§4.1)** | `docs/docs_DONE/kaggleFree/PROMPT_Kaggle_Free_GPU_TPU_AI_OpenUBEM.md` |
| The simulated-vs-reconstructed energy method | `docs/docs_EXPLANATION/simulated_vs_reconstructed_methodology.md` |
| The binding design specs | `docs/docs_main/` (cross-cutting) + `docs/docs_stepN/` (per step) |
| The validation record | `docs/validations/` |
| Current project status | `docs/PROJECT_CHECKLIST.md` |

---

## 11. Outdoor microclimate & thermal comfort (Stage 6)

Stages 1–5 answer *"how much energy does this neighbourhood's buildings use?"* Stage 6 answers the
complementary question: **what does it feel like to stand outside in it?** It is a **separate
analysis product, not a headline OpenUBEM output alongside EUI and carbon** — EUI is validated
against measured data (LL84, EBEWE, CBECS); Stage 6's numbers are not validated against any
measurement, so they are kept out of `05_results.*` and the neighbourhood summary rather than
sitting beside validated numbers with borrowed authority. Stage 6 is invoked explicitly, by its
own runner (`scripts/run_step6_microclimate.py`); it never runs as part of a standard pipeline
run, and it reads Stage 5's outputs read-only.

Given a run's buildings, resolved weather file, and (optionally) real EnergyPlus exterior surface
temperatures, Stage 6 computes four physical driver fields at pedestrian height (1.1 m) over a
selected analysis window — air temperature, humidity, wind speed, and mean radiant temperature —
and combines them into the **Universal Thermal Climate Index (UTCI)**, an equivalent temperature
on a standard 10-class hot/cold stress scale. It also derives sky-view-factor and shadow geometry,
ground and facade surface temperatures, and two population-exposure metrics (person/area-hours of
extreme heat, cumulative thermal stress). Outputs are per-hour GeoTIFF rasters plus a
per-building GeoPackage that joins outdoor heat exposure onto each building's own energy results —
the question a plain microclimate tool cannot ask: *which buildings sit in the worst outdoor heat?*

### 11.1 What Stage 6 computes

Everything below is **built and live-run-verified on real geometry**, not designed-and-pending.

| Layer | What it is | Where it comes from |
|---|---|---|
| **Radiative geometry** | Sky view factor `Ψsky` (how much sky a point can see) and 32-azimuth horizon angles; per-hour building and vegetation shadow rasters | Computed once per site from the building massing — accelerated **53.6×** by clean-room Rust (`openubem-microclimate`) when compiled |
| **Surface temperatures** | Ground temperature and facade temperature | Empirical tier by default; an optional tier reads **real EnergyPlus exterior surface temperatures** back out of Stage 4 |
| **Four driver fields** | Air temperature `Ta`, humidity, wind speed `v`, mean radiant temperature `Tmrt` | `Tmrt` from a 6-directional radiant flux balance on a standing person; wind downscaled from the EPW's 10 m reading to pedestrian height |
| **UTCI** | The four fields synthesised into one equivalent temperature on the official 10-class cold/heat stress scale | The COST-730 Bröde 210-term operational polynomial, matched to the reference table at `1e-6` and accelerated **21.3×** by SIMD/rayon Rust (`openubem-microclimate`) |
| **Exposure metrics** | **CTSI** (cumulative thermal stress, °C·h above the comfort threshold) and **PHEH** (person-hours above 46 °C), aggregated per parcel | Joined onto each building's own energy results |
| **Mitigation scenarios** | Tree canopy, PV canopy, cool pavement, cool roof, high-albedo facade — each a *domain-layer* edit (albedo, canopy), never a physics change | Compared against published effect sizes |

Outputs are per-hour **GeoTIFF rasters**, figures on the official palette, and a per-building
GeoPackage — which lets Stage 6 ask the question a standalone microclimate tool cannot: **which
buildings sit in the worst outdoor heat, and what is their energy use?** UTCI can also be switched
on as an optional layer in the interactive 3D viewer (§8); it is **off by default**, and a run
without it rebuilds the viewer byte-identically.

### 11.2 What has actually been run, and what is honestly limited

Stage 6 has run on **all 12 validated cells** (NYC / LA / Austin × centre / urban / suburban /
rural, 8,160 buildings) and in depth on `nyc_centre` (738 buildings), producing physically
plausible results — peak UTCI **44.6 °C**, *"very strong heat stress"*, on a hot July week, with a
domain-mean CTSI of 780 °C·h. Four limitations are worth knowing before quoting any number:

- **None of it is validated against measurement.** There is no outdoor thermal-comfort measurement
  campaign for any of the twelve cells. Every gate in Stage 6 is internal-consistency or
  behavioural. This is exactly why UTCI is kept out of `05_results.*` — see above.
- **The optional `macdonald` wind tier is safe, not accurate.** After two rounds of fixes it
  produces zero physically-impossible values across 113 million checked cell-hours, but it does so
  by falling back to the default `cost730` tier for 31.6 % of cell-hours on a real mid/high-rise
  domain — outside the low-rise regime it was built for. The default tier was never affected.
- **Cool pavements can make pedestrians worse off.** Raising pavement albedo genuinely cools the
  ground and the air, but reflects the shortwave load onto the human body, so UTCI *rises*. This is
  a real, literature-backed result, not a model artifact — and it doubles as a correctness test.
- **Buildings with no known height cannot cast shade.** Cells where upstream `height_m` is missing
  compute as a flat open field rather than an urban canyon. Four cells were affected; a follow-up
  fix cleared the three worst by routing height through a multi-source fusion tier, and a residual
  remains in two rural cells (36.4 % and 19.2 % of buildings still unknown), documented and
  forwarded to a future data-acquisition arc.

**How to run it:** `scripts/run_step6_microclimate.py`, pointed at a completed run. It never runs
implicitly. For opt-in short-range forecast runs (`mode="forecast"`, up to 240 h from Google Weather),
`06_mc_risk_alerts.json`, Solar DSM/canopy height inputs, or ambient Air Quality context
(`GMAPS_AIR_QUALITY_AMBIENT_NOT_DISPERSED` — regional ambient AQ, not street-canyon dispersion), use
`scripts/run_step6_gmaps_forecast.py`. A complementary open Earth Observation resource — **Copernicus
Data Space Ecosystem (`CDSE`, `General Public` tier)** — is also available for future opt-in Stage 6
land-surface parameterization (`SENTINEL2_L2A` 10 m albedo/NDVI/NDBI, `ESA_WORLDCOVER_10M_2021_V2`,
`COPERNICUS_30`) and report-only urban-vs-rural radiative LST cross-checks (`SENTINEL3_SLSTR_L2_LST`,
1 km); because `General Public` excludes `<3 m` VHR imagery, CDSE is never used for building
footprints, heights, or WWR. Full detail, every measured range, and the current status of each field:
[`OpenUBEM_outdoor_analysis_reference.md`](OpenUBEM_outdoor_analysis_reference.md).

---

*OpenUBEM — fundamentals overview. Plain-language orientation; the design docs remain the
binding source of truth. 2026-07-01 (§8 interactive 3D viewer added 2026-07-03, §11 outdoor
microclimate added 2026-07-24, §11 expanded to the completed Stage-6 feature set 2026-07-25 on
arc closure, opt-in Google Maps Platform companion & forecast extensions documented 2026-11-13,
opt-in GeoLibre GIS workspace & notebook companion §8.7 added 2026-11-16; GPU-accelerated
`gpusim` engine, 8-crate Rust acceleration core, and cross-platform auto-fastest backend
selection documented 2026-11-27; Kaggle free cloud GPU/TPU/AI targets and Copernicus CDSE
Stage-6 Earth Observation scope documented 2026-11-28; Google Colab GPU/TPU compute routing
policy (Google AI Ultra, §4.1) added 2026-11-29).*
