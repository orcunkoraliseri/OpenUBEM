# Changelog

All notable changes to OpenUBEM are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] - 2026-12-15

### Added
- **Standards-Based Physics, SA/UQ, Carbon & Ray-Tracing Modules (commit `4e5dd66b7`):**
  - Indoor comfort and mould screening (`openubem/comfort/`, `crates/openubem-microclimate/src/comfort.rs`): ISO 7730:2005 Annex D Fanger PMV/PPD, CIBSE TM52:2013 and BS EN 16798-1:2019 adaptive overheating, Viitanen & Ojanen (2007) VTT mould index, and BS EN ISO 13788 `f_Rsi` 2D corner screening (`include_hygrothermal=False` opt-in).
  - Pure-Rust CWBVH8 urban ray-tracing (`crates/openubem-shading/src/bvh.rs`, `crates/openubem-shading/src/env_raytrace.rs`, `openubem/microclimate/urban_raytrace.py`): BRE BR 209:2022 Vertical Sky Component (`MF=4`), 1-bounce Lambertian reflection (`MF=2`), and BS EN ISO 15927-3 Wind-Driven Rain obstruction with pure-NumPy fallback.
  - Global sensitivity analysis, uncertainty quantification, and calibration (`openubem/analysis/`): optimal Morris trajectories, Owen-scrambled QMC Sobol on Sparse PCE (`LassoCV`) and Detrended ARD Matern-5/2 GP (`Q^2 >= 0.95` gate + PAWN fallback), exact Shapley (`2^K`) attribution, and fail-closed ASHRAE Guideline 14 GLUE hourly sensor calibration.
  - Dynamic hourly carbon intensity and winter evening peak accounting (`openubem/results/dynamic_carbon.py`), ASHP retrofit sizing and IDF diff checks (`openubem/scenarios/ashp_retrofit.py`, `diff_check.py`), key-free Open-Meteo/ERA5 EPW acquisition and radiation-preserving morphing (`openubem/acquisition/open_meteo_epw.py`, `openubem/microclimate/bem_handoff.py`), SHA-256 simulation cache guard and `eplusout.err` log caps (`openubem/simulation/cache_guard.py`), and offline WCAG 2.2 AA explorer bundles (`openubem/viz/explorer_bundle.py`).
- **Governance & Repository Metadata (`2026-12-15`):**
  - Added `NOTICE` (dual-license policy, contribution terms, and third-party geographic data attributions), `SECURITY.md`, `CONTRIBUTING.md`, and `CHANGELOG.md`.
- **Occupancy, Deep Learning Surrogates & LLM/RLVR Companion Bridge (`2026-12-15`):**
  - Added clean-room, data-free modules ported from same-owner private companion `GSSCanada` (`scripts/occupancy_ai/`): household codecs (4 fully reversible + ATUS respondent/co-presence, `household_codecs.py`), OpenUBEM 8,760h schedule bridge (`diary_to_openubem_schedule.py`), PyTorch TCN/ResNet1D/Transformer energy surrogates (`surrogate_models.py`), RLVR distributional rewards & `JointSupportGate` (`rlvr_rewards.py`), and membership-inference privacy auditing (`privacy_audit.py`).
  - Added 16-test offline unit test suite (`tests/test_occupancy_ai.py`) covering household codecs, fail-closed `occ_rs` guards, conserved 8,760h schedules, PyTorch surrogates, zCDP/RLVR/`JointSupportGate` edge cases, DIBA/LiRA/LoRA-Leak privacy audits, and clean CLI demos, plus architectural overview (`docs/docs_EXPLANATION/OpenUBEM_occupancy_ai_collaboration.md`).

### Changed
- Aligned root `LICENSE` with `LICENSE-APACHE`, `LICENSE-MIT`, `NOTICE`, `pyproject.toml`, and `Cargo.toml` under an explicit `Apache-2.0 OR MIT` dual-license notice.
- Refreshed `README.md`, `NOTICE`, `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md`, and `docs/docs_EXPLANATION/OpenUBEM_inputs_reference.md` to document the unified OpenUBEM–`GSSCanada` research ecosystem, privacy/data-sharing firewall, and ported occupancy/DL/LLM capabilities.

## [0.1.0] - 2026-11

### Added
- 5-stage geospatial-to-EnergyPlus 23.1+ urban building energy modeling pipeline validated across 10 residential districts in 10 countries on 4 continents (`ES`, `FR`, `GB`, `IT`, `AT`, `FI`, `HU`, `CA`, `AM`, `ZA`).
- 8-crate Rust workspace (`openubem-schema`, `openubem-results`, `openubem-shading`, `openubem-idf`, `openubem-sim`, `openubem-microclimate`, `openubem-extrude`, `openubem-py`) with `abi3-py310` PyO3 bindings, Rayon parallelism, `cargo-deny` policy (`deny.toml`), and cross-platform wheel CI (`.github/workflows/rust-wheels.yml`).
- Cross-platform `openubem.gpusim` CUDA/Metal acceleration with automatic backend dispatch (`OPENUBEM_SIM_ENGINE="auto"`) and fail-closed EnergyPlus spot checks.
- Offline WebGL 3D digital twin viewer, opt-in GeoLibre GIS workspace export, and opt-in Google Maps Platform connectors.
