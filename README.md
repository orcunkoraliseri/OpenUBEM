# OpenUBEM: Open-Source Urban Building Energy Modeling

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?style=flat-square&logo=python" alt="Python Version" />
  <img src="https://img.shields.io/badge/EnergyPlus-23.1%2B-green?style=flat-square" alt="EnergyPlus" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0_%7C_MIT-yellow?style=flat-square" alt="License: Apache 2.0 or MIT" /></a>
  <img src="https://img.shields.io/badge/Coverage-US%20%2B%2010%20Global%20Sites-orange?style=flat-square" alt="Global Coverage" />
  <img src="https://img.shields.io/badge/Status-Validated-brightgreen?style=flat-square" alt="Validation" />
</p>

Give OpenUBEM a neighbourhood (address, coordinate bounding box, or GIS footprint export) and it estimates the **annual energy consumption**, **hourly load profiles**, and **operational carbon emissions** of every building within it. OpenUBEM also anchors a unified urban energy and human-behavior research ecosystem with its private companion repository (owned and maintained by the same author, Orcun Koraliseri), **[GSSCanada (`occModeling`)](https://github.com/orcunkoraliseri/GSSCanada)**, extending pure-physics UBEM with empirical occupancy modeling, deep learning surrogates, and LLM/RLVR household schedule synthesis (with clean-room, data-free modules shared publicly in [`scripts/occupancy_ai/`](scripts/occupancy_ai/)).

Each building is assigned an archetype, resolved into multi-dwelling thermal zones, extruded to true footprint geometry with 20 m context solar shading, and simulated through **whole-building EnergyPlus physics** — scaling from single urban blocks to city districts without requiring per-building private utility audits.

---

<p align="center">
  <img src="docs/images/openubem_graphical_abstract_3d.jpg" alt="OpenUBEM 3D Pipeline Graphical Abstract" width="100%" />
  <br>
  <em><b>Figure 1: The OpenUBEM 5-Stage Pipeline</b> — from GIS data acquisition, semantic enrichment, and ruled dwelling zoning to EnergyPlus physics simulation, urban carbon accounting, and pedestrian microclimate.</em>
</p>

---

## Key Highlights

- **Pure Physics, Zero Fitted Multipliers**: Every reported kWh originates from native EnergyPlus meters across 10 HVAC system families (central VAV, hydronic fan coils, heat pumps, etc.). No regression shortcuts.
- **GPU & Rust Hardware Acceleration**: Auto-fastest cross-platform execution via native `openubem.gpusim` thermal kernels (NVIDIA CUDA / Apple Metal MPS) and an 8-crate Rust core (`_openubem_rust`), failing closed to EnergyPlus 23.1 with automatic 5% spot-checks — with **Google Colab GPUs/TPUs (Google AI Ultra)** as the primary cloud accelerator route and optional Kaggle free GPU/TPU validation.
- **True Footprint Geometry & Context Shading**: Buildings are extruded from real footprint polygons (not simplified shoebox proxies) with full 360° solar obstructions and adiabatic shared party walls within 20 m.
- **Dwelling-Level Ruled Stratification**: Automatically divides residential floor plates into individual dwelling zones (apartments) with unconditioned stair cores and corridor spines.
- **Global & European Archetype Support**: Out-of-the-box support for US archetypes (DOE/ASHRAE 90.1) and European building stocks (TABULA/EPISCOPE + ERA5 reanalysis weather).
- **Interactive 3D Digital Twins & Opt-In Mapping Ecosystem**: Zero-dependency offline WebGL/HTML5 3D viewers, companion zero-API-key **GeoLibre** GIS workspaces (with DuckDB-WASM Spatial SQL), opt-in **Google Maps Platform** connectors (Solar DSM/canopy, Places, BigQuery scouting, 240 h Weather forecast, ambient AQI, `<gmp-map-3d>` 3D companion), and planned opt-in **Copernicus CDSE** Earth Observation context for Stage 6 microclimate.
- **Occupancy, Deep Learning Surrogates & LLM Synthesis (`GSSCanada` Companion)**: Couples OpenUBEM urban building stocks with the same-owner private companion [`GSSCanada`](https://github.com/orcunkoraliseri/GSSCanada) (kept private for statistical-agency microdata compliance) for empirical time-use occupancy injection, PyTorch TCN/ResNet/Transformer EnergyPlus surrogates, block-interleaved LLM household codecs (`SyncBlock-24`), physics-coupled RLVR reward-hacking defenses, and formal privacy auditing — with data-free runnable modules in [`scripts/occupancy_ai/`](scripts/occupancy_ai/).
- **Auditable Data Provenance**: Every input field carries an explicit data provenance token (`observed`, `imputed`, or `standard_default`).

---

## Pipeline Overview

OpenUBEM operates as a modular, resume-capable 5-stage pipeline with an optional outdoor microclimate extension:

| Stage | Process | Primary Input | Key Output Artifact |
|---|---|---|---|
| **Step 1** | **Data Acquisition** | OSM Overpass / Cadastre / 3D Bags | `01_buildings_clean.gpkg` |
| **Step 2** | **Semantic Enrichment** | Archetype taxonomies (DOE/TABULA) + ERA5 | `02_classified.gpkg`, `02a_climate.gpkg`, `02b_enriched.gpkg` |
| **Step 3** | **IDF Generation** | Dwelling layouts & 20m shading envelope | `03_idf_manifest.parquet` + `idfs/*.idf` |
| **Step 4** | **EnergyPlus Simulation** | Multi-process EnergyPlus 23.1+ runner | `04_simulation_manifest.parquet` |
| **Step 5** | **Results & Carbon** | eGRID / European grid emissions factors | `05_results.gpkg`, `05_summary.json`, `viewer.html` |
| *Step 6* | *Outdoor Microclimate (Opt-in)* | Building massings & solar radiation | `06_mc_*.tif` / `06_mc_comfort.gpkg` (UTCI/PET) |

---

## 3D Architectural & Engineering Methodology

<p align="center">
  <img src="docs/images/eu15_floor_zoning_axonometric.jpg" alt="Dwelling Floor Zoning Axonometric" width="49%" />
  <img src="docs/images/eu16_context_simulation_axonometric.jpg" alt="Context Simulation Axonometric" width="49%" />
</p>

* **Left (Step 3: Ruled Dwelling Zoning):** Floor plates are classified by morphology (point block, corridor slab, courtyard, multi-wing), regularized, and bisected into equal-area conditioned dwelling zones (cyan) surrounding an unconditioned core or spine (amber).
* **Right (Step 4: Context Shading & Solar Exchange):** The target building (green) is simulated with surrounding context buildings (translucent grey) within a 20 m radius acting as real geometric shading surfaces, accounting for adiabatic boundary conditions and solar reflections.

---

## European & International Neighbourhood Showcase

OpenUBEM has been executed and verified across **10 residential districts in 10 countries across 4 continents**, mapping national cadastre registers and local building archetypes:

<p align="center">
  <img src="docs/images/neighbourhoods/madrid_heating_eui_3d.png" alt="Madrid 3D Heating EUI" width="32%" />
  <img src="docs/images/neighbourhoods/london_heating_eui_3d.png" alt="London 3D Heating EUI" width="32%" />
  <img src="docs/images/neighbourhoods/bologna_heating_eui_3d.png" alt="Bologna 3D Heating EUI" width="32%" />
</p>
<p align="center">
  <img src="docs/images/neighbourhoods/vienna_heating_eui_3d.png" alt="Vienna 3D Heating EUI" width="32%" />
  <img src="docs/images/neighbourhoods/lyon_heating_eui_3d.png" alt="Lyon 3D Heating EUI" width="32%" />
  <img src="docs/images/neighbourhoods/helsinki_heating_eui_3d.png" alt="Helsinki 3D Heating EUI" width="32%" />
</p>
<p align="center">
  <img src="docs/images/neighbourhoods/budapest_heating_eui_3d.png" alt="Budapest 3D Heating EUI" width="32%" />
  <img src="docs/images/neighbourhoods/montreal_heating_eui_3d.png" alt="Montreal 3D Heating EUI" width="32%" />
  <img src="docs/images/neighbourhoods/yerevan_heating_eui_3d.png" alt="Yerevan 3D Heating EUI" width="32%" />
</p>

### District Performance Benchmarks

| District | Location | Buildings Simulated | Heating EUI (kWh/m²·a) | Weather Dataset | Interactive 3D Viewer |
|---|---|---|---|---|:---:|
| `ES-MAD-BERRUGUETE` | Madrid, Spain | 1,119 | **62.45** | ERA5 2010 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_ES-MAD-BERRUGUETE_viewer.html) |
| `FR-LYO-HAUTCOEURPENTES` | Lyon, France | 501 | **54.32** | ERA5 2023 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_FR-LYO-HAUTCOEURPENTES_viewer.html) |
| `GB-LDN-STDUNSTANS` | London, UK | 1,215 | **65.18** | ERA5 2015 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_GB-LDN-STDUNSTANS_viewer.html) |
| `IT-BOL-GALVANI2` | Bologna, Italy | 1,035 | **58.16** | ERA5 2014 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_IT-BOL-GALVANI2_viewer.html) |
| `AT-VIE-RUDOLFSHEIM` | Vienna, Austria | 517 | **70.68** | ERA5 2008 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_AT-VIE-RUDOLFSHEIM_viewer.html) |
| `FI-HEL-KALLIO` | Helsinki, Finland | 542 | **95.75** | TMYx 2009-2023 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_FI-HEL-KALLIO_viewer.html) |
| `HU-BUD-ERZSEBETVAROS` | Budapest, Hungary | 757 | **60.87** | TMYx 2009-2023 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_HU-BUD-ERZSEBETVAROS_viewer.html) |
| `CA-MTL-PLATEAU` | Montréal, Canada | 701 | **137.44** | TMYx 2009-2023 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_CA-MTL-PLATEAU_viewer.html) |
| `AM-EVN-NORNORK` | Yerevan, Armenia | 535 | **46.39** | TMYx 2009-2023 | [Launch 3D](docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_AM-EVN-NORNORK_viewer.html) |
| `ZA-CPT-WOODSTOCK` | Cape Town, South Africa | 524 | **54.15** | TMYx 2009-2023 | *Internal Only (Licence)* |

Heating values updated 2026-12-30: eight districts were re-run with sunlit roofs on the OpenUBEM GPU engine (`openubem/gpusim`), with total heating within 0.3 % of EnergyPlus on a 160-home sample. Bologna and Cape Town keep their EnergyPlus values from before this fix. The images above and the 3D viewers still show the earlier values.

---

## Quick Start

### 1. Prerequisites
- Python 3.10 or higher
- [EnergyPlus 23.1.0+](https://energyplus.net/) installed on PATH
- Geospatial dependencies (`geopandas`, `shapely`, `pyarrow`)

### 2. Installation
```bash
git clone https://github.com/orcunkoraliseri/OpenUBEM.git
cd OpenUBEM
pip install -e .
```

### 3. Run a Simulation Campaign
Run an end-to-end simulation on a specified district or bounding box:
```bash
# 1. Acquire GIS Footprints
python scripts/run_c4_regen.py --city madrid --step 1

# 2. Enrich Semantics & Climate
python scripts/run_c4_regen.py --city madrid --step 2

# 3. Generate Multi-Dwelling IDFs
python scripts/run_c4_regen.py --city madrid --step 3

# 4. Run EnergyPlus Parallel Fleet Simulation
python scripts/run_eu_s2_district_campaign.py --site ES-MAD-BERRUGUETE --jobs 8

# 5. Compile Results & Launch 3D Viewer
python scripts/generate_eu_3d_viewers.py --site ES-MAD-BERRUGUETE
open docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_ES-MAD-BERRUGUETE_viewer.html
```

---

## Interactive 3D Digital Twin Viewer

Every completed simulation automatically compiles a standalone WebGL 3D viewer (such as `docs/docs_ACTIVE/europeanLocations/outputs_3D/eu_ES-MAD-BERRUGUETE_viewer.html`):
- **Inspect Attributes**: Color by building height, vintage era, height provenance, or heating EUI.
- **Dwelling Floor Plan Modal**: Click any building to inspect its exact multi-dwelling floor partition and zoning geometry.
- **Zero Server Setup**: Runs entirely in modern browsers without backend servers or proprietary tokens.

### Opt-in GeoLibre GIS Workspace & Notebook Explorer

Whenever the Step-5 pipeline runs with viewer export enabled (`aggregate_results(..., export_html=True)` or `OPENUBEM_EXPORT_HTML=1`), or when you run [scripts/generate_eu_3d_viewers.py](scripts/generate_eu_3d_viewers.py) / [scripts/update_eu_outputs_3d.py](scripts/update_eu_outputs_3d.py), OpenUBEM now automatically emits **both** the self-contained 3D viewer and a companion GeoLibre GIS bundle (pass `export_geolibre=False` or `--no-geolibre` to skip).

For standalone export or two-way Jupyter inspection without any API keys:

```bash
# Install optional GeoLibre integration (Python 3.11+)
pip install -e ".[geolibre]"

# Export a district run to .geolibre.json, WGS84 GeoJSON, and web viewer HTML
python scripts/export_geolibre_project.py \
  --run-dir openubem/outputs/eu02/ES-MAD-BERRUGUETE \
  --results-csv docs/docs_ACTIVE/europeanLocations/results/EU11_results_2026-10-08_per_home.csv \
  --district ES-MAD-BERRUGUETE
```

Or open an interactive `geolibre.Map` widget directly in a Jupyter notebook:

```python
from openubem.viz.geolibre_export import create_geolibre_map

m = create_geolibre_map("openubem/outputs/eu02/ES-MAD-BERRUGUETE")
m
```

### Opt-in Google Maps Platform Extensions & 3D Companion

All Google Maps Platform integrations are **strictly opt-in and default-OFF** (`FUSION_SOURCES_BY_TARGET = {}`), with SHA-256 disk caching (`~/.openubem/gmaps`, credentials excluded from cache keys) and deterministic `offline=True` replay:

- **Stage 2 Semantic Fusion (`openubem/semantic/gmaps_fusion.py`)**: Opt-in `gmaps_solar` (DSM−DEM height & roof-pitch `> 5°`), `gmaps_places` (active POIs; never overwrites observed OSM classes), and `gmaps_svi` (BigQuery Street View & Places Insights via `@param`-parameterized scouting).
- **Stage 6 Forecast, Canopy & Ambient AQI (`scripts/run_step6_gmaps_forecast.py`)**: Up to 240 h hourly forecast meteorology (`window_mode="forecast"`), Solar-derived canopy `CDSM`/`TDSM`, and macro-scale ambient AQI context (`06_mc_risk_alerts.json`, explicitly tagged `GMAPS_AIR_QUALITY_AMBIENT_NOT_DISPERSED` — regional context, not street-canyon dispersion).
- **Online `<gmp-map-3d>` Companion (`scripts/export_gmaps_3d_companion.py`)**: Exports WGS 84 footprints, source manifest, a standalone Photorealistic 3D Tiles HTML app (`companion_3d_app.html`), and an AI Studio prompt without modifying the offline `viewer_export.py` pipeline.

---

## Compute Acceleration, Cloud GPU/TPU & Earth Observation Resources

OpenUBEM pairs local/HPC execution with optional free cloud compute and open Earth Observation resources while keeping default Stage 1–5 EnergyPlus runs offline-reproducible:

| Resource | Role in OpenUBEM | Status & Guardrails |
|---|---|---|
| **Local `gpusim` + Rust (`_openubem_rust`)** | Auto-fastest backend dispatch (`OPENUBEM_SIM_ENGINE="auto"`) across `cpu_rust`, NVIDIA CUDA, and Apple Metal MPS, failing closed to EnergyPlus 23.1 (+ 5% spot-checks) | Active by default for routine CPU development, preprocessing, GIS parsing, and unit tests; pure-Python & EnergyPlus fallbacks preserved |
| **Google Colab GPUs/TPUs (`Google AI Ultra`, `2,000` compute units/mo)** | Primary cloud accelerator for GPU/TPU workloads: surrogate model training, neural network inference, large-scale parametric batch simulations, solar/radiation ray-tracing acceleration, and heavy parallelized calibration | Mandatory route for GPU/TPU tasks (do not run heavy GPU/TPU workloads locally); default to **T4 / L4**, reserve **A100 / H100 / TPU** for heavy sweeps; mandatory teardown after artifact sync |
| **HPC SLURM (`sbatch --array`)** | Large-city EnergyPlus fleet campaigns (`10,000+` buildings) and multi-GPU batch runs | Primary engine for large CPU/EnergyPlus arrays |
| **Kaggle Free Cloud (`GPU T4 x2` / `TPU v5e-8` / AI Models)** | `GPU T4 x2` (`30 hrs/wk`, `32 GB` VRAM) for Linux `x86_64` CUDA testing & `openubem.gpusim` parity/crossover benchmarks; `TPU v5e-8` (`20 hrs/wk`) for isolated experimental `PyTorch/XLA` or `JAX` dense-matrix sweeps; AI Models (`$10/d`, `$100/mo`) strictly for report/eval-only synthetic QA | Opt-in, non-default; open/synthetic data only; tokens stored outside repo (`~/.kaggle/access_token` / `KAGGLE_API_TOKEN`); never replaces EnergyPlus kWh meters or HPC CPU arrays |
| **Copernicus Data Space Ecosystem (`CDSE`, `General Public`)** | Planned opt-in Stage 6 microclimate context via `openEO` / hosted JupyterLab (`10,000` credits/mo, `10 GB` `mystorage/`): `SENTINEL2_L2A` (`10 m` albedo/NDVI/NDBI), `SENTINEL3_SLSTR_L2_LST` (`1 km` report-only UHI/LST cross-check), `ESA_WORLDCOVER_10M_2021_V2` (`10 m`), `COPERNICUS_30` (`30 m`) | Available account; connector planned (default-OFF, offline-cached GeoTIFFs); **zero `<3 m` VHR imagery** — never used for building footprints, heights, or WWR |
| **Neon Serverless Postgres & AI Gateway (`OSS Credits`)** | Optional opt-in PostgreSQL/PostGIS storage for public city archetypes & job manifests plus `AI Gateway` evals on open fixtures (`$500` DB credits to `2027-06-17` + `$250` AI Gateway credits + permanent extended Free tier) | Credits active (`2026-12-17`); opt-in, default-OFF (`OpenUBEM` remains 100% offline/local by default); open/synthetic data only; credentials kept outside git; downgrade Launch before `2027-06-17` |

### Compute & Accelerator Guidelines

- **Default Local Execution (CPU):** Run routine development, UBEM preprocessing, geometry/GIS parsing, lightweight EnergyPlus orchestration, and unit tests locally on CPU.
- **Mandatory Google Cloud Accelerator Routing (GPU/TPU):** Whenever a task requires GPU or TPU acceleration (surrogate model training, neural network inference, large-scale parametric batch simulations, solar/radiation ray-tracing acceleration, or heavy parallelized calibration), **do not run it on local CPU/GPU**. Route execution to **Google Colab GPUs/TPUs** via our **Google AI Ultra** subscription (`2,000` monthly compute units).
- **Execution Methods in Antigravity:**
  - **Interactive Analysis & Prototyping (`.ipynb`):** Attach a GPU/TPU runtime directly in Antigravity via the official **Google Colab extension** (`Select Kernel > Colab`).
  - **Automated Scripts & Agent Runs (`.py`):** Use **`google-colab-cli`** (`colab run` / `colab exec`) or the **Antigravity Colab skill (`colab-mcp`)** to launch a headless Colab GPU/TPU instance, run the script, sync output artifacts back to the local `openUBEM` workspace, and automatically terminate the runtime.
- **Hardware Tier Selection:**
  - **T4 / L4 GPU (default):** Use for surrogate model training, inference, and moderate parallel workloads to conserve monthly compute units.
  - **A100 / H100 GPU or TPU:** Reserve strictly for heavy training runs or large-scale urban sensitivity/calibration sweeps.
- **Strict Resource Hygiene:**
  - Verify GPU/TPU allocation at runtime start (`nvidia-smi` or PyTorch/JAX device checks).
  - **Mandatory Teardown:** Explicitly terminate the Colab runtime immediately after job completion and artifact retrieval (`Colab: Remove Server` or CLI auto-termination) to prevent idle compute-unit drain.
  - Keep sensitive credentials and local-only raw datasets out of remote Colab environments unless explicitly sanitized and required.

---

## Validation & Empirical Grounding

OpenUBEM does not tune parameters to pass targets; all physics thresholds are cited directly from ASHRAE 90.1, CBECS, and TABULA standards.
The model is systematically validated against empirical benchmarks:
- **NYC Local Law 84**: Validated against reported commercial and multifamily benchmark records.
- **CBECS 2018**: Checked across national archetype distributions.
- **LA EBEWE**: Verified against warm-climate cooling and plug-load profiles.

---

## Standards-Based Physics, UQ & Rust Accelerators (December 2026)

Commit `4e5dd66b7` (`2026-12-15`) adds clean-room `Apache-2.0 OR MIT` modules grounded in published building-physics and uncertainty standards, with opt-in default-OFF hooks that keep Stage 1-5 EnergyPlus outputs byte-identical:

- **Indoor Comfort & Mould Screening** (`openubem/comfort/`, `crates/openubem-microclimate/src/comfort.rs`): ISO 7730:2005 Annex D Fanger PMV/PPD, CIBSE TM52:2013 and BS EN 16798-1:2019 adaptive overheating, Viitanen & Ojanen (2007) VTT mould index, and BS EN ISO 13788 `f_Rsi` 2D corner screening (`include_hygrothermal=False` default).
- **Pure-Rust CWBVH8 Urban Ray-Tracing** (`crates/openubem-shading/src/bvh.rs`, `crates/openubem-shading/src/env_raytrace.rs`, `openubem/microclimate/urban_raytrace.py`): BRE BR 209:2022 Vertical Sky Component (`MF=4`, 2,305 patches), 1-bounce Lambertian reflection (`MF=2`, 577 patches), and BS EN ISO 15927-3 Wind-Driven Rain obstruction, with transparent pure-NumPy fallback.
- **Global SA/UQ & Fail-Closed GLUE Calibration** (`openubem/analysis/`): optimal Morris trajectories (Campolongo et al.), Owen-scrambled QMC Sobol (Saltelli/Jansen) on Sparse PCE (`LassoCV`) and Detrended ARD Matern-5/2 GP (`Q^2 >= 0.95` gate + PAWN fallback), exact Shapley (`2^K`) attribution, and fail-closed ASHRAE Guideline 14 GLUE hourly sensor calibration (`(n - p)` DOF, train/holdout stratification).
- **Dynamic Carbon, Retrofits, Key-Free Weather & Offline Explorer** (`openubem/results/dynamic_carbon.py`, `openubem/scenarios/ashp_retrofit.py`, `openubem/scenarios/diff_check.py`, `openubem/acquisition/open_meteo_epw.py`, `openubem/microclimate/bem_handoff.py`, `openubem/simulation/cache_guard.py`, `openubem/viz/explorer_bundle.py`): dynamic hourly carbon intensity and winter evening peak (`16:00-19:00`), ASHP sizing (`15-25 L/kW` buffer, defrost/SPF checks) and IDF diff verification, key-free Open-Meteo/ERA5 EPW acquisition (BRL/Engerer split with `zenith > 85 deg` DNI cutoff, SHA-256 radiation-preserving morphing), SHA-256 simulation cache guard and `eplusout.err` size caps, and single-file gzip offline WCAG 2.2 AA explorer bundles.

### Codebase Scale & Verified Benchmarks

- **Codebase Scale:** `205` Python modules (`openubem/`) + `5` clean-room occupancy/AI bridge modules (`scripts/occupancy_ai/`), `8` Rust crates (`49` `.rs` files with PyO3 `abi3-py310` bindings and Rayon parallelism), `2,992` pytest functions across `258` test files, and `28` Rust unit tests.
- **Local Rust vs. NumPy Benchmarks (Apple M2 Pro, `8760 x 500` zone-hours):** VTT mould `0.5304s` NumPy vs. `0.025s` Rust (`21.21x` speedup, `max |diff| = 0.0`); Fanger PMV/PPD `4.7321s` NumPy vs. `0.836s` Rust (`5.66x` speedup, `max |dPMV| = 8.02e-14`, `max |dPPD| = 4.37e-12`). Urban ray-tracing (64 buildings / 256 facades, Rust): BRE VSC `7.77 ms` (mean `30.03%`), 1-bounce reflection `17.38 ms` (mean `42.46 kWh/m2`), ISO 15927-3 WDR obstruction `0.46 ms` (mean `O_k = 0.448`).
- **GPU Parity Benchmarks (Tesla T4, `8760 x 500` zone-hours):** Fanger PMV/PPD `8.0059s` CPU vs. `0.6084s` T4 GPU (`13.16x` speedup, `max |dPMV| = 8.33e-14`); Jansen Sobol (`m_qmc = 16,384`) `0.6274s` CPU vs. `0.2029s` T4 GPU (`3.09x` speedup, `max |dS1| = 1.11e-16`, `max |dST| = 2.78e-17`, `surrogate Q^2 = 0.999994`).

---

## Occupancy Modeling, Deep Learning Surrogates & LLM Synthesis (`GSSCanada` Companion)

Both **OpenUBEM** and **[GSSCanada (`occModeling`)](https://github.com/orcunkoraliseri/GSSCanada)** are owned and maintained by **Orcun Koraliseri** as complementary halves of a unified urban building energy and human-behavior research platform. While **OpenUBEM** is fully public (`Apache-2.0 OR MIT`) for urban geometry, building physics, microclimate, and UQ, **`GSSCanada` remains a private repository** because it processes licensed national time-use and census microdata subject to statistical-agency data-sharing agreements (Statistics Canada GSS/Census, raw ISTAT Italy HETUS, IPUMS MTUS, and UK diaries). **Zero restricted survey rows or trained weights are stored in OpenUBEM.**

| Research Capability | Joint OpenUBEM ↔ GSSCanada Workflow | Public OpenUBEM Interface / Ported Script |
|---|---|---|
| **Empirical & Multi-National Occupancy** | Injects conserved 8,760 h household & mixed-use occupancy schedules (StatCan GSS, HETUS, MTUS, BLS ATUS) into OpenUBEM city stocks without breaking base-gain conservation (standalone bridge tiles a 24 h diary 365x and records `chaining_rule`) | [`openubem/semantic/european_schedules.py`](openubem/semantic/european_schedules.py), [`openubem/campaign/eu_cell_runner.py`](openubem/campaign/eu_cell_runner.py), [`scripts/occupancy_ai/diary_to_openubem_schedule.py`](scripts/occupancy_ai/diary_to_openubem_schedule.py) |
| **Deep Learning Energy Surrogates** | Trains PyTorch causal TCN, 1D ResNet, and Transformer sequence surrogates (`M=5` ensembles) on `17,403` OpenUBEM Madrid/Bologna EnergyPlus simulations plus full-year 365-day surrogate runs | [`scripts/occupancy_ai/surrogate_models.py`](scripts/occupancy_ai/surrogate_models.py) |
| **LLM Synthesis, RLVR & Privacy Auditing** | 10-minute household codecs (4 fully reversible + ATUS respondent/co-presence: `SyncBlock-24`, `Slot-144`, `SyncBlock-24-ATUS`), leave-one-out gradient estimators of strictly proper Energy Score and linear Hamming MMD² with `(eps, delta)`-DP / zCDP calibration, `Dr. GRPO` anti-hacking (`I_gate`, LCB, `PAR`), and Clopper-Pearson / LoRA-Leak / LiRA / DIBA audits | [`scripts/occupancy_ai/household_codecs.py`](scripts/occupancy_ai/household_codecs.py), [`scripts/occupancy_ai/rlvr_rewards.py`](scripts/occupancy_ai/rlvr_rewards.py), [`scripts/occupancy_ai/privacy_audit.py`](scripts/occupancy_ai/privacy_audit.py) |
| **Shared Rust + GPU Acceleration** | Co-designed 8-crate Rust cores (`_openubem_rust` + `occ_rs`) and CUDA/MPS kernels (`gpusim`) with fail-closed EnergyPlus 23.1 parity | [`crates/`](crates/), [`openubem/gpusim/`](openubem/gpusim/) |

> **Evidence boundary:** The [`scripts/occupancy_ai/`](scripts/occupancy_ai/) modules, 5 synthetic demonstrations, and offline unit tests in [`tests/test_occupancy_ai.py`](tests/test_occupancy_ai.py) are verified directly inside this public repository. Private `GSSCanada` counts (`17,403` simulation runs, 365-day surrogates, and `1J`–`10J` publication statuses as of `2026-12-15`) are author-reported from the companion repository and are not independently reproducible from `OpenUBEM` alone.

Run the clean-room, synthetic-data demonstrations and offline test suite directly inside OpenUBEM:

```bash
.venv/bin/python scripts/occupancy_ai/household_codecs.py --demo
.venv/bin/python scripts/occupancy_ai/diary_to_openubem_schedule.py --demo
.venv/bin/python scripts/occupancy_ai/surrogate_models.py --demo
.venv/bin/python scripts/occupancy_ai/rlvr_rewards.py --demo
.venv/bin/python scripts/occupancy_ai/privacy_audit.py --demo
.venv/bin/pytest tests/test_occupancy_ai.py -v
```

See **[Occupancy, Deep Learning & LLM Collaboration Architecture](docs/docs_EXPLANATION/OpenUBEM_occupancy_ai_collaboration.md)** for the full cross-repository integration map and research portfolio.

---

## Related Open-Source Ecosystem & Publications

- **Companion Repositories (Same Owner):**
  - **[GSSCanada (`occModeling`)](https://github.com/orcunkoraliseri/GSSCanada)** *(Private companion)* -- Empirical occupancy modeling, PyTorch building-energy surrogates, block-interleaved household LLMs, physics-coupled RLVR, and privacy auditing; kept private for statistical-agency microdata compliance, with clean-room modules shared in [`scripts/occupancy_ai/`](scripts/occupancy_ai/).
  - [BEMsetupOCC](https://github.com/orcunkoraliseri/BEMsetupOCC) -- BEM/UBEM simulation setup for occupancy integration and validation.
  - [OpenTus](https://github.com/orcunkoraliseri/OpenTus) -- Open provenance, license, and SBOM metadata tooling for datasets and software.
- **Joint OpenUBEM & Occupancy/AI Research Portfolio:**
  - Accepted/published foundation plus ten collaborative journal tracks (`1J`–`10J`; author-reported as of `2026-12-15`: `1J` accepted, `2J`–`7J` and `9J` under peer review, `8J` abstract submitted / manuscript ready, `10J` in preparation) spanning national time-use occupancy schedules, 2030 WFH load shapes, mixed-use towers, TCN/Transformer EnergyPlus surrogates, LLM household schedule synthesis, differential privacy auditing, and surrogate-in-the-loop RLVR.
- **Selected Peer-Reviewed Publications:**
  - *Automation in Construction* (2020): https://doi.org/10.1016/j.autcon.2020.103231
  - *Advanced Engineering Informatics* (2022): https://doi.org/10.1016/j.aei.2022.101662
  - *Energy and Buildings* (2025): https://doi.org/10.1016/j.enbuild.2025.115620
  - *Energy and Buildings* (2026): https://doi.org/10.1016/j.enbuild.2026.117155
  - *Energies* (2026): https://doi.org/10.3390/en19051198
  - *Journal of Building Performance Simulation* (accepted 2026): https://doi.org/10.1080/19401493.2026.2747903

---

## Repository Documentation Map

> [!NOTE]
> **Looking for the exhaustive 64 KB technical reference?**
> The original unabridged engineering documentation with complete schemas, constant tables, HPC cluster SLURM scripts, and step-by-step diagnostic procedures is preserved intact:
> 👉 **[Full Technical Reference & Architecture Manual (v1)](docs/docs_DONE/GENERAL/README_progress/README_v1.md)**

Other essential resources:
- [OpenUBEM Fundamentals](docs/docs_EXPLANATION/OpenUBEM_fundamentals.md): Plain-language pipeline, `gpusim`/Rust acceleration, 3D viewers, and Stage 6 overview.
- [Occupancy, Deep Learning & LLM Collaboration (`GSSCanada`)](docs/docs_EXPLANATION/OpenUBEM_occupancy_ai_collaboration.md): Architecture, privacy firewall, 4 technical pillars, and ported [`scripts/occupancy_ai/`](scripts/occupancy_ai/README.md) guide.
- [Inputs & External Connectors Reference](docs/docs_EXPLANATION/OpenUBEM_inputs_reference.md): Bundled datasets, runtime flags, Google Maps Platform, Kaggle compute targets, and Copernicus CDSE scope.
- [Outdoor Microclimate & Earth Observation Reference](docs/docs_EXPLANATION/OpenUBEM_outdoor_analysis_reference.md): Stage 6 UTCI physics, forecast/AQI extensions, and planned CDSE EO context.
- [Missing-Input Imputation Methods](docs/docs_EXPLANATION/OpenUBEM_imputation_methods.md): Four-tier imputation cascade, fusion adapters, and variance-collapse analysis.
- [European & International Project Hub](docs/docs_ACTIVE/europeanLocations/BRIEF_european_locations_v5.md): Comprehensive methodology for European locations.
- [Graphical Abstract Image Prompts](docs/docs_DONE/GENERAL/README_progress/prompt_graphical_abstract_3d.md): Full prompt suite (§2.1, §2.2, §2.3) for generating OpenUBEM imagery.
- [Graphic Summary Prompt Styles Guide](docs/docs_EXPLANATION/OpenUBEM_graphic_summary_prompt_styles.md): General principles for scientific illustration in UBEM.
- [Dwelling Layout Rules](docs/docs_ACTIVE/europeanLocations/rules/): Architectural subdivision specifications.
- [GeoLibre Implementation & CLI Hub](docs/docs_DONE/VISUALS/3D-visualization/GeoLibre/README_geolibre_implementation.md): Architecture, CLI options, spatial SQL recipes, and district verification for the GeoLibre companion.
- [GeoLibre Integration Guide](docs/docs_EXPLANATION/OpenUBEM_geolibre_integration.md): Design boundaries, provenance caveats, and Jupyter exploration guide.
- [Google Maps Platform Integration Brief](docs/docs_DONE/GMaps/PROMPT_MANAGER_gmaps_handoff.md): Opt-in Solar, Places, BigQuery, Weather, AQI, and `<gmp-map-3d>` architecture and verification record.
- [Copernicus CDSE Stage-6 EO Integration Brief](docs/docs_DONE/CDSE_access/PROMPT_CDSE_OpenUBEM_Integration.md): Verified `General Public` quotas, collection scope, and cloud-to-offline Stage 6 workflow.
- [Compute & Accelerator Routing Policy (Google Colab / Google AI Ultra)](docs/docs_ACTIVE/gpu_tpu/antigravity_prompt_for_openubem_compute_routing.md): Default local CPU vs. mandatory Google Colab GPU/TPU routing, tier selection, and teardown hygiene.
- [Kaggle Free GPU/TPU/AI Integration Brief](docs/docs_DONE/kaggleFree/PROMPT_Kaggle_Free_GPU_TPU_AI_OpenUBEM.md): Verified `T4 x2` / `TPU v5e-8` / AI Models fit matrix and security guardrails.
- Governance & Release Docs: [SECURITY.md](SECURITY.md) | [CONTRIBUTING.md](CONTRIBUTING.md) | [CHANGELOG.md](CHANGELOG.md) | [NOTICE](NOTICE)

---

## License

OpenUBEM is dual-licensed under either:

* **[Apache License, Version 2.0](LICENSE-APACHE)** ([http://www.apache.org/licenses/LICENSE-2.0](http://www.apache.org/licenses/LICENSE-2.0))
* **[MIT License](LICENSE-MIT)** ([http://opensource.org/licenses/MIT](http://opensource.org/licenses/MIT))

at your option. See [LICENSE](LICENSE) for the dual-license summary (referencing canonical texts in [LICENSE-APACHE](LICENSE-APACHE) and [LICENSE-MIT](LICENSE-MIT)) and [NOTICE](NOTICE) for the contribution policy and third-party geographic data attributions.

All external geographic data (OpenStreetMap, Cadastre registers, European regional portals) respect their respective attribution and licensing rules.
