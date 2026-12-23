# Compute & external resources (full rules)

Moved out of `CLAUDE.md` on 2026-11-29 so it is not loaded every session. `CLAUDE.md` keeps the binding short version; this file holds the details.

## 🔴 Compute & Accelerator Guidelines (Google Colab — Google AI Ultra)

Policy source: `docs/docs_ACTIVE/gpu_tpu/antigravity_prompt_for_openubem_compute_routing.md` (updated 2026-11-29).

- **Default Local Execution (CPU):** Routine development, UBEM preprocessing, geometry/GIS parsing, lightweight EnergyPlus orchestration, and unit tests run locally on CPU. (Large `>1` EnergyPlus CPU arrays still go on Speed `sbatch --array`.)
- **Mandatory Google Cloud Accelerator Routing (GPU/TPU):** Any task requiring GPU or TPU acceleration (surrogate model training, neural network inference, large-scale parametric batch simulations, solar/radiation ray-tracing acceleration, heavy parallelized calibration) **must not run on local CPU/GPU**. Route it to **Google Colab GPUs/TPUs** via our **Google AI Ultra** subscription (`2,000` monthly compute units).
- **Execution Methods in Antigravity:**
  - **Interactive notebooks (`.ipynb`):** Attach a Colab GPU/TPU runtime via the official **Google Colab extension** (`Select Kernel > Colab`).
  - **Automated scripts & agent runs (`.py`):** Use **`google-colab-cli`** (`colab run` / `colab exec`) or the **Antigravity Colab skill (`colab-mcp`)** to launch a headless GPU/TPU runtime, run the script, sync output artifacts back to the local `openUBEM` workspace, and auto-terminate.
- **Hardware Tier Selection:**
  - **T4 / L4 GPU (default):** Surrogate model training, inference, and moderate parallel workloads (conserves compute units).
  - **A100 / H100 GPU or TPU:** Strictly for heavy training runs or large-scale urban sensitivity/calibration sweeps.
- **Strict Resource Hygiene:**
  - Verify GPU/TPU allocation at runtime start (`nvidia-smi`, or PyTorch/JAX device checks).
  - **Mandatory Teardown:** Terminate the Colab runtime immediately after completion and artifact retrieval (`Colab: Remove Server` or CLI auto-termination) so idle instances never drain compute units.
  - **Data & Credential Firewall:** Never upload sensitive credentials or local-only raw/restricted datasets to Colab unless explicitly sanitized and required.

## Free Cloud Compute, EO & Mapping Resources (Opt-In)

All external accelerators, Earth Observation connectors, and commercial mapping integrations are **strictly opt-in, default-OFF** and never change default Stage 1–5 EnergyPlus parity.

- **Kaggle Free GPU / TPU / AI Models** (`docs/docs_DONE/kaggleFree/PROMPT_Kaggle_Free_GPU_TPU_AI_OpenUBEM.md`, verified 2026-11-28):
  - **`GPU T4 x2`** (`30 hrs/wk`, dual `16 GB` = `32 GB` VRAM, Linux `x86_64`, `12 h`/session, resets Sat `00:00 UTC`): use when we need Linux NVIDIA CUDA to test, validate parity, or benchmark `openubem.gpusim` (`dispatch.py`, `torch_batched.py`, `general_cuda.py`, `CUDA_S0_MIN_BATCH` crossovers, `S0`–`S2b`) while working on macOS M2 Pro. Keep `openubem/gpusim/` isolated (`tests/gpusim/test_isolation.py`).
  - **`TPU v5e-8`** (`20 hrs/wk`, `9 h`/session): opt-in isolated experimental notebooks (`PyTorch/XLA` or `JAX`) for dense urban thermal-grid / view-factor or `OpenUBEM-Bench` synthetic sweeps only — separate from default `cpu_rust` / `cuda` / `energyplus` paths.
  - **`AI Models`** (`$10/day`, `$100/mo` via Model Proxy / `kaggle-benchmarks`): opt-in report/eval-only structured QA on public/synthetic fixtures; **never** feed Model Proxy outputs into reported EnergyPlus kWh totals.
  - **Not for:** full large-city EnergyPlus CPU arrays (4 CPU cores, 12 h, `~20 GB` `/kaggle/working/` cap → keep on Speed) or persistent APIs. Write large scratch to `/kaggle/tmp/`, save compact outputs `<= 20 GB` to `/kaggle/working/`, stop idle interactive sessions (`20 min` shutoff).
  - **Credentials & data firewall:** never put `KGAT_...` or `kaggle.json` in the repo (use `~/.kaggle/access_token` `chmod 600` or `KAGGLE_API_TOKEN`). Upload ONLY open/synthetic data (`Apache-2.0`/`MIT`/`CC BY 4.0`, e.g., Madrid/Bologna/Athens, OSM, ERA5, TABULA, DOE); never upload restricted microdata, Five Safes TRE data, UK restricted building stocks (`UKDS SN 8128`, `ADR UK`), or double-blind links.
- **Copernicus Data Space Ecosystem (`CDSE`, `General Public`)** (`docs/docs_DONE/CDSE_access/PROMPT_CDSE_OpenUBEM_Integration.md`, approved 2026-11-28):
  - Hosted JupyterLab (`https://jupyterhub.dataspace.copernicus.eu/`, `Small` CPU flavor, `10 GB` persistent `mystorage/`, log in `>=` once/30 days); monthly free quotas: `10,000` `openEO` credits (`2` concurrent batch jobs, `2` concurrent API reqs, `12` req/min), `10,000` Sentinel Hub PUs, `50,000` direct COG HTTP reqs, `12 TB` rolling 30-day open download.
  - **Allowed scope (Stage 6 opt-in ONLY, not yet built):** `SENTINEL2_L2A` (`10 m` surface albedo proxy, NDVI, NDBI), `SENTINEL3_SLSTR_L2_LST` (`1 km` report-only urban-vs-rural LST/UHI cross-check), `ESA_WORLDCOVER_10M_2021_V2` (`10 m` cover) & `COPERNICUS_30` (`30 m` DEM). Prototype compact GeoTIFF composites in `mystorage/`, then cache locally (gitignored) with deterministic `offline=True` replay for tests.
  - **Forbidden:** `General Public` has zero commercial `<3 m` CCM VHR imagery — **never** use CDSE `10 m`/`1 km` imagery for building footprints, heights, roof pitch, or WWR; never feed report-only EO outputs into Stage 1–5 EnergyPlus inputs; never use JupyterLab `Small` for multi-GPU training.
- **Google Maps Platform & GeoLibre Mapping Stack:**
  - **Google Maps Platform** (`docs/docs_DONE/GMaps/PROMPT_MANAGER_gmaps_handoff.md`): implemented & offline-verified (`209` offline tests; live API & browser verification pending `GOOGLE_MAPS_API_KEY`). Opt-in Solar DSM/DEM/canopy (`gmaps_solar`, `extract_canopy_cdsm_tdsm`), Places (`gmaps_places`, excludes `CLOSED_PERMANENTLY`, never overwrites observed OSM classes), BigQuery scouting (`gmaps_svi`, `@param`-parameterized only), Weather forecast (`<= 240 h`, `scripts/run_step6_gmaps_forecast.py`), macro-scale ambient AQI (`GMAPS_AIR_QUALITY_AMBIENT_NOT_DISPERSED` — NOT street-canyon dispersion), and `<gmp-map-3d>` online companion (`scripts/export_gmaps_3d_companion.py`). Keeps `FUSION_SOURCES_BY_TARGET = {}` default-OFF, SHA-256 disk cache (`~/.openubem/gmaps`, credentials excluded from keys), `offline=True` replay, and `assert_no_eui_columns`.
  - **GeoLibre** (`docs/docs_DONE/VISUALS/3D-visualization/GeoLibre/README_geolibre_implementation.md`, `docs/docs_EXPLANATION/OpenUBEM_geolibre_integration.md`): opt-in zero-API-key 2.5D GIS workspace, DuckDB-WASM Spatial SQL, and Jupyter `anywidget` explorer (`openubem[geolibre]`, `scripts/export_geolibre_project.py`). Complements (never replaces) offline `viewer_export.py` and dwelling floor-plan viewers.
- **Neon Serverless Postgres & AI Gateway (`Open Source Program Credits`, Active `2026-12-17`):**
  - **Credits awarded (`2026-12-17`):** `$500` Neon Launch PostgreSQL/PostGIS credits (6-month window through `2027-06-17`), `$250` Neon AI Gateway credits, `$100` Launch AI upgrade offer, and permanent extended Free plan via the Neon Open Source Program (`https://neon.com/programs/open-source`; infrastructure credits only, no cash sponsorship).
  - **Allowed scope (opt-in, default-OFF):** Optional remote PostgreSQL/PostGIS persistence for public city building archetypes, OSM/TABULA/Overture metadata, and simulation job manifests, plus opt-in `AI Gateway` LLM evaluation on open/synthetic fixtures. Never replaces local SQLite/Parquet caches or changes Stage 1-5 EnergyPlus or `_openubem_rust` outputs.
  - **Credentials, cost & data firewall:** Open/synthetic public datasets only (never upload restricted microdata such as `UKDS SN 8128`, `ADR UK`, or unpublished partner data); store `DATABASE_URL` and AI Gateway keys only in environment variables outside git; downgrade Launch back to the extended Free plan before `2027-06-17` to avoid automatic billing.
