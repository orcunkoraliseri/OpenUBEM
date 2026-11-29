# OpenUBEM x Copernicus Data Space Ecosystem (CDSE) Opt-In Integration Prompt

**Date:** `2026-11-28`  
**OpenUBEM Repo Root:** `/Users/orcunkoraliseri/Desktop/OpenUBEM`  
**Target Folder:** `/Users/orcunkoraliseri/Desktop/OpenUBEM/docs/docs_DONE/CDSE_access/`  
**Python Environment:** `/Users/orcunkoraliseri/Desktop/OpenUBEM/.venv/bin/python3`  
**Grants Ledger Reference:** `/Users/orcunkoraliseri/Desktop/GrantApplications/IMP-OpenGrants/DomainAligned_Docs/07_AI_API_GPU_Compute_DeepResearch/ESA_NoR_Sponsorship_2026/00_START_HERE_Submission_Guide.md`

---

## COPY-PASTE PROMPT FOR AN OPENUBEM SESSION

> Open a fresh session in `/Users/orcunkoraliseri/Desktop/OpenUBEM` and paste the block below.

```markdown
You are continuing work on OpenUBEM (`/Users/orcunkoraliseri/Desktop/OpenUBEM`) using our newly approved Copernicus Data Space Ecosystem (`CDSE`) + hosted JupyterLab account (`orcunkoraliseri@gmail.com`).

First read:
1. `/Users/orcunkoraliseri/Desktop/OpenUBEM/CLAUDE.md`
2. `/Users/orcunkoraliseri/Desktop/OpenUBEM/docs/docs_DONE/CDSE_access/PROMPT_CDSE_OpenUBEM_Integration.md`
3. `/Users/orcunkoraliseri/Desktop/OpenUBEM/openubem/microclimate/__init__.py`
4. `/Users/orcunkoraliseri/Desktop/OpenUBEM/docs/docs_DONE/GMaps/PROMPT_MANAGER_gmaps_handoff.md` (follow its exact opt-in default-OFF, offline cache/replay, and provenance discipline)

Verified live CDSE account state (`2026-11-28`):
- Hosted CDSE JupyterLab (`https://jupyterhub.dataspace.copernicus.eu/`) is APPROVED and ACTIVE (`10 GB` persistent `mystorage/`, preserved `30` days per login).
- Verified free monthly General Public quotas: `10,000` `openEO` credits/mo (`https://openeo.dataspace.copernicus.eu/` / federated `https://openeofed.dataspace.copernicus.eu/`), `10,000` Sentinel Hub PUs/mo, `50,000` direct COG HTTP req/mo, and `12` TB rolling 30-day open download.
- Commercial Copernicus Contributing Missions (`CCM`) VHR category ("Union Research Projects space (EU funded)") was declined and assigned to `General Public`.

CRITICAL SCIENTIFIC & ENGINEERING SCOPE RULE:
- `CDSE` General Public gives ZERO commercial `<3 m` VHR satellite imagery. NEVER propose or build building-footprint extrusion, building-height inference, or window-to-wall ratio extraction from `CDSE` Sentinel imagery (`10 m` / `1 km` is physically too coarse for individual building geometry).
- Use `CDSE` ONLY where `10 m - 1 km` Earth Observation rasters legitimately strengthen OpenUBEM's strictly opt-in, default-OFF **Stage 6 outdoor microclimate** (`openubem/microclimate/`) and spatial boundary-condition context:
  1. `SENTINEL2_L2A` (`10 m`): District surface albedo proxy, NDVI green/cooling fraction, NDBI impervious built-up fraction per `10 m` grid cell (`20 m` optional bands) as an optional opt-in land-surface parameterization layer.
  2. `SENTINEL3_SLSTR_L2_LST` (`1 km`): Urban vs. rural Land Surface Temperature (`LST`) radiative cross-check / urban heat-island intensity spatial benchmark alongside simulated `06_mc_*` (`UTCI`/`PET`) outputs (strictly report-only / never mixed into Stage 1-5 EnergyPlus inputs).
  3. `ESA_WORLDCOVER_10M_2021_V2` (`10 m`) & `COPERNICUS_30` (`30 m`): Open canopy/grass/water/impervious cover fractions and terrain elevation context where CAD/LiDAR/GMaps canopy rasters are unavailable.

HARD GUARDRAILS:
- Keep ALL existing Stage 1-6 default behavior IDENTICAL (strictly opt-in, default-OFF config flags; `import openubem.microclimate` remains lazy and never imports heavy geospatial/network stacks unless requested).
- Do NOT touch frozen `docs/docs_VALIDATION/`, `openubem/semantic/building_classifier.py`, `openubem/viz/viewer_export.py`, `openubem/viz/basemap_raster.py`, or `openubem/data/fixtures/fusion/`.
- Never hardcode CDSE OAuth tokens, client secrets, or user credentials; cache fetched openEO/STAC GeoTIFFs/Parquet summaries locally under a gitignored cache path with deterministic `offline=True` replay for unit tests.
- Follow `CLAUDE.md` strictly: never run bare `git status` across the repo root (always pass explicit paths), follow PEP 8 / type hints / Google docstrings, keep UK building stocks / restricted datasets (`UKDS SN 8128`, `ADR UK`) out, and follow `CLAUDE.md` communication rules (`<= 80` words, plain language, `Evidence:` + `Next:`).

Before editing code, present the exact Phase 1 minimal implementation plan (e.g. an opt-in `cdse_eo.py` helper + JupyterLab `mystorage/` openEO extractor script targeting an open non-UK test AOI such as Madrid or Bologna, writing cached GeoTIFF/Parquet outputs plus offline `pytest` fixtures) and wait for approval.
```

---

## 1. Honest Value Assessment of CDSE Under `General Public`

| Task in OpenUBEM | Useful via CDSE `General Public`? | Exact Technical Reason | Better Alternative When Needed |
|---|---|---|---|
| District `NDVI`, imperviousness, & surface albedo (`10 m`) | **YES** | `SENTINEL2_L2A` L2A surface reflectance bands (`B02/B03/B04/B08/B11/B12` + `SCL` cloud mask) available free at `10-20 m`. | Local municipal orthophotos if sub-meter albedo needed |
| City-scale UHI delta / `LST` cross-check (`1 km`) | **YES** | `SENTINEL3_SLSTR_L2_LST` gives cloud-screened thermal infrared LST over city-vs-rural buffers for report-only Stage 6 sanity checks. | `MODIS` / `ECOSTRESS` (`70 m`) via GEE / NASA AppEEARS |
| Open `10 m` tree/grass/water/built cover | **YES** | `ESA_WORLDCOVER_10M_2021_V2` gives standardized global `10 m` cover classes for rough pervious/vegetated surface priors. | Municipal LiDAR / tree cadastres (`GMaps` Canopy where funded) |
| Building footprints, heights, roof pitch, or WWR | **NO** | `General Public` excludes commercial CCM (`<3 m` VHR); `10 m` Sentinel cannot resolve individual walls, facades, or roofs. | Open regional cadastres, PNOA (`0.25 m`), `OSM`, `Overture`, `Mapillary` (`OpenFacade-Vision`) |
| Heavy multi-GPU ML/RL training | **NO** | CDSE JupyterLab `Small` flavor provides hosted EO Python CPU/memory, not `H100`/`A100` training nodes. | Dedicated GPU clusters / Speed / funded GPU credits |

---

## 2. Verified Account & Technical Endpoints (`2026-11-28`)

- **Hosted JupyterLab URL:** `https://jupyterhub.dataspace.copernicus.eu/` (`Approved 2026-11-28 11:03 GMT+3`; use `Small` flavor, `OpenEO` / `Geo Science` / `Sentinel Hub` kernels).
- **Storage Rule:** Save persistent scripts and small sample datacubes inside `mystorage/` (`10 GB` cap); log into JupyterLab at least once every `30` days to prevent purge.
- **Disregard Automated Monday Email:** CDSE Support noted an automated notification may arrive on Monday `2026-11-30`; no action is needed.
- **Verified Free Monthly Quotas:**
  - `openEO`: `10,000` credits/month (resets 1st of month), `2` concurrent batch jobs, `2` concurrent API requests, `12` req/min. Endpoints: `https://openeo.dataspace.copernicus.eu/` or `https://openeofed.dataspace.copernicus.eu/`.
  - `Sentinel Hub`: `10,000` Processing Units/month (`300` PU/min), `10,000` req/month.
  - `Direct HTTP COG`: `50,000` req/month; `S3/OData/STAC`: `12` TB rolling 30-day download.
- **Verified CDSE Collection IDs:**
  - `SENTINEL2_L2A`
  - `SENTINEL3_SLSTR_L2_LST`
  - `COPERNICUS_30`
  - `ESA_WORLDCOVER_10M_2021_V2`

---

## 3. Clean Separation From External Grants & Affiliation Rules

- **Standalone `OpenUBEM` OSS scope vs. `UrbanHeat-EO` (`ESA_NoR_Sponsorship_2026`):** OpenUBEM code using open `CDSE` data is an optional open-source `Apache-2.0`/`MIT` Stage 6 microclimate connector; it makes zero claims to commercial CCM VHR data, zero claims to `ESA NoR` paid vouchers (currently on hard hold), zero overlap with `fal` street-level facade VLM work, and zero overlap with `Yotta Labs` GNN surrogate / `Prime Intellect` RLVR tasks.
- **Pre-`2026-12-14` Affiliation & Dataset Firewalls:** Use `Independent researcher` attribution only before `2026-12-14` (never pre-claim University of Bath). Never add restricted UK microdata (`UKDS SN 8128`, `ADR UK`) or UK building stocks to starter examples; test on open European AOIs (`Madrid`, `Bologna`, `Athens`).
- **Two-Stage Execution Pattern (Zero Wasted Effort):**
  1. **Minimal Cloud Prototype (10-15 min in CDSE JupyterLab):** Pull a single seasonal summer `SENTINEL2_L2A` (`NDVI` / broadband albedo median composite) + `SENTINEL3_SLSTR_L2_LST` (`LST` composite) + `ESA_WORLDCOVER_10M_2021_V2` GeoTIFF bundle over a small Madrid or Bologna OpenUBEM test block and export compact GeoTIFFs to `mystorage/` (spending minimal openEO credits cleanly).
  2. **Local Offline Integration (Opt-In Only):** In `OpenUBEM`, ingest pre-downloaded cached GeoTIFFs (`offline=True` deterministic test replay) as optional Stage 6 surface-albedo/vegetative-fraction overrides (`openubem/microclimate/`) or report-only spatial LST benchmark summaries (`06_mc_eo_context.json`), leaving Stage 1-5 simulation inputs completely untouched.
