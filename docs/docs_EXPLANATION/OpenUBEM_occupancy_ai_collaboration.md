# OpenUBEM & GSSCanada (`occModeling`): Unified Occupancy, Deep Learning & LLM Research Ecosystem

OpenUBEM (`https://github.com/orcunkoraliseri/OpenUBEM`, public, `Apache-2.0 OR MIT`) and **[GSSCanada (`occModeling`)](https://github.com/orcunkoraliseri/GSSCanada)** (private companion repository) are **both owned and maintained by Orcun Koraliseri**, alongside public ecosystem companions **[BEMsetupOCC](https://github.com/orcunkoraliseri/BEMsetupOCC)** and **[OpenTus](https://github.com/orcunkoraliseri/OpenTus)**.

Together, the two repositories form a single end-to-end research platform: **OpenUBEM** provides the open-source geospatial-to-EnergyPlus urban building physics, multi-dwelling zoning, comfort, sensitivity/uncertainty, and GPU/Rust acceleration backbone, while **GSSCanada** supplies the human-behavior, empirical time-use, deep learning surrogate, and Large Language Model (LLM) / RLVR layers.

---

## 1. Why `GSSCanada` Is Private (Data-Sharing & Privacy Firewall)

`GSSCanada` cannot be mirrored publicly because it ingests and processes **licensed national time-use and census microdata** governed by strict statistical-agency data-sharing agreements:

- **Canada:** Statistics Canada General Social Survey (GSS Time Use cycles 2005, 2010, 2015, 2022) and Census PUMF microdata.
- **Europe & Global:** Raw ISTAT Italy HETUS diaries, harmonized IPUMS Multinational Time Use Study (MTUS, 9 countries), and UK time-use samples.
- **Public-Safe Baseline:** U.S. BLS American Time Use Survey (ATUS, `2003–2025`, public-domain `17 U.S.C. 105`) and Spain INE HETUS (`2009–2010`, `CC BY 4.0`).

Under these agreements, **zero raw diary rows, restricted microdata codebooks, or survey-trained model weights are ever committed to `OpenUBEM`**. Within `GSSCanada`, all published/shared survey summary tables enforce an `n >= 30` cell-size floor; the clean-room modules ported into [`scripts/occupancy_ai/`](../../scripts/occupancy_ai/) operate strictly on synthetic or caller-supplied arrays.

---

## 2. How the Two Repositories Collaborate

```mermaid
flowchart LR
  subgraph OpenUBEM["OpenUBEM (Public · Apache-2.0 OR MIT)"]
    GIS["Step 1–3: GIS Footprints, Archetypes & Dwelling Zoning"]
    EP["Step 4–5: EnergyPlus 23.1, gpusim (CUDA/MPS) & _openubem_rust"]
    SCHED["External Schedule Contract (european_schedules.py & eu_cell_runner.py)"]
  end

  subgraph Bridge["Clean-Room Public Bridge (scripts/occupancy_ai/)"]
    CODEC["household_codecs.py (4 Full + ATUS Codecs)"]
    D2O["diary_to_openubem_schedule.py (24h->8,760h Conserved W/m2)"]
    SURR["surrogate_models.py (PyTorch TCN / ResNet1D / Transformer)"]
    RLVR["rlvr_rewards.py (Energy Score, zCDP, I_gate, PAR)"]
    PRIV["privacy_audit.py (Clopper-Pearson, LoRA-Leak, LiRA, DIBA)"]
  end

  subgraph GSS["GSSCanada / occModeling (Private · Data-Sharing Firewall)"]
    DATA["Licensed Time-Use Microdata (StatCan GSS, HETUS, MTUS, ATUS)"]
    DL["Deep Learning Sequence & Surrogate Training (17,403 Stock Runs)"]
    LLM["7B/8B Household LLMs & Surrogate-in-the-Loop Dr. GRPO RLVR"]
    OCCRS["occ_rs Rust Engine (Co-designed with _openubem_rust)"]
  end

  DATA --> DL --> LLM
  LLM -->|"Conserved Hourly Series & Synthetic Households"| SCHED
  GIS --> EP -->|"Real Building Stocks & 8,760h Training Labels"| DL
  SCHED --> EP
  Bridge -.->|"Clean-Room Data-Free Algorithms"| OpenUBEM
  GSS -.->|"Ported Algorithms (Zero Microdata)"| Bridge
  OCCRS -.->|"Shared Rust/GPU Design Patterns"| EP
```

---

## 3. Four Technical Collaboration Pillars

### 3.1 Empirical & Multi-National Occupancy Integration
- **Longitudinal & Projection Schedules:** Empirical Canadian residential occupancy cycles (`2005–2022`), hindcast-tested `2025` projections, and `2030` work-from-home persistence scenarios coupled to OpenUBEM/PNNL stocks.
- **Mixed-Use & Multi-National Coverage:** Four-channel mixed-use towers (residential, office, retail, hotel), cross-national HETUS transfers (Spain & Italy), harmonized 9-country MTUS diaries across 6 OpenUBEM urban districts (Vienna, Montréal, Helsinki, Budapest, Cape Town, Yerevan), and 20-year U.S. BLS ATUS validation across 13 U.S. climates.
- **OpenUBEM Coupling Contract:** External-file `Schedule:File` hourly `W/m²` injection via [`openubem/semantic/european_schedules.py`](../../openubem/semantic/european_schedules.py) and [`openubem/campaign/eu_cell_runner.py`](../../openubem/campaign/eu_cell_runner.py) preserves exact annual internal-gain conservation (`mean = 3.0 W/m²`) across sensitivity factors `f in {0.00, 0.15, 0.30, 0.50, 1.00}` (`emit_step8_gain_schedule` writes a `Schedule:File` plus an `OtherEquipment` object at `1 W/m²` design level without creating a `People` object). In standalone demos, `diary_to_openubem_schedule.py` tiles a 24 h diary 365× and records its `chaining_rule` before calling `build_step8_gain_series`.

### 3.2 Deep Learning Occupancy Synthesis & Building-Energy Surrogates
- **Generative Occupancy Models:** Conditional Transformers, Hierarchical sequence models, Mamba, Masked-Diffusion (MDLM/SEDD), and Conditional VAEs trained to synthesize realistic household occupancy and load profiles.
- **Occupancy-Aware Thermal Surrogates:** Causal dilated Temporal Convolutional Networks (`TCN`), 1D ResNets, and pre-norm Transformer encoders trained on `17,403` real OpenUBEM Madrid and Bologna EnergyPlus simulations plus full-year `365`-day (`M = 5` ensemble) setpoint-aware thermal surrogates scored directly on household behavioral effects.
- **Public Port:** [`scripts/occupancy_ai/surrogate_models.py`](../../scripts/occupancy_ai/surrogate_models.py) provides the PyTorch `OccupancyTCNSurrogate`, `OccupancyResNet1DSurrogate`, `OccupancyTransformerSurrogate`, and `SurrogateEnsemble` uncertainty LCB interface.

### 3.3 LLMs, Distributional Post-Training, Privacy Auditing & RLVR
- **Structured Household Codecs:** Four fully reversible 10-minute household representations (`SyncBlock-24`, `Slot-144`, `SeqMember-144`, `IndepMember-144`) plus an ATUS respondent-and-co-presence codec (`SyncBlock-24-ATUS`, where unobserved partner states decode as `-1`) over an 8-state activity ontology (`SLP`, `ACT_PC`, `EAT_HOME`, `DOM`, `HOME_ACT`, `TRAVEL`, `WORK_EDU`, `OUT_LEIS`) with strict non-raising parsers.
- **Distributional RLVR & Differential Privacy:** Leave-one-out (LOO) negative-gradient estimators of the strictly proper Energy Score (`r_E`) and linear Hamming slot-marginal MMD² (`r_M`) rewards calibrated against `(epsilon, delta)`-DP / zCDP stratum statistics so RL post-training preserves household diversity without collapsing to mean behavior (properness holds in the gradient field under group-centered advantages).
- **Surrogate-in-the-Loop RLVR Anti-Hacking (`Dr. GRPO`):** Couples `Qwen3-8B-Base` and `OLMo-3-1025-7B` rollouts directly to EnergyPlus 23.1 and `M=5` thermal surrogates under a 48-dim joint-support gate (`I_gate`), ensemble lower-confidence-bound penalties (`lambda_u`), sigmoidal `PAR` shaping, and strict invalid/gated advantage flooring.
- **Formal Privacy Auditing:** Quantitative memorization and membership-inference gates combining exact one-sided Clopper-Pearson bounds, reference-calibrated LoRA-Leak likelihood ratios, offline LiRA over shadow models, prompt-level DIBA stacking audits, and `copy_excess` / `near_copy_count` duplicate detectors.

### 3.4 Shared High-Performance Rust & GPU Simulation Runtime
- Both projects share compatible **Rust + GPU** acceleration architectures: OpenUBEM's 8-crate [`_openubem_rust`](../../crates/) + [`openubem/gpusim/`](../../openubem/gpusim/) (CUDA/Metal thermal ODE + CWBVH8 ray-tracing) and `GSSCanada`'s 8-crate `occ_rs` engine (zero-regex codec parsing, vectorized Energy Score / Hamming deduplication, `faer` view-factor prep, and parallel EnergyPlus SQLite harvesting), always failing closed to EnergyPlus 23.1.

---

## 4. Joint Research Portfolio (Status Overview)

The combined OpenUBEM–GSSCanada program spans ten journal research tracks (`1J`–`10J`) and conference benchmarks (author-reported status-only snapshot as of `2026-12-15`; private `GSSCanada` runs and unpublished manuscripts are not independently verifiable from `OpenUBEM`):

| Track | Research Scope | Status |
|---|---|---|
| **eSim 2026** | Longitudinal GSS residential occupancy to EnergyPlus proof of concept | Published |
| **1J** | Canadian residential occupancy schedules (`2005–2022`), hindcast-tested `2025` projection & 6 neighbourhood typologies | Accepted — *J. Building Performance Simulation*, DOI [`10.1080/19401493.2026.2747903`](https://doi.org/10.1080/19401493.2026.2747903) |
| **2J** | Residential electricity load shapes (`2005–2030`) via Conditional Transformer & WFH scenarios | Under Peer Review |
| **3J** | Four-channel mixed-use occupancy (residential, office, retail, hotel) in high-rise towers | Under Peer Review |
| **4J** | Cross-national HETUS occupancy generation (Spain & Italy) on OpenUBEM stocks (7B LLM vs. reweighting) | Under Peer Review |
| **5J** | Occupancy-aware TCN EnergyPlus surrogate across `17,403` Madrid & Bologna OpenUBEM runs | Under Peer Review |
| **6J** | Harmonized 9-country MTUS diaries across 6 global OpenUBEM city districts | Under Peer Review |
| **7J** | Twenty years of U.S. time use (BLS ATUS `2003–2025`) with year-conditioned LLM & 13-climate validation | Under Peer Review |
| **8J** | Energy & emissions of hybrid work days in Canadian mixed-use towers (CISBAT 2027 track) | Abstract Submitted / Manuscript Ready |
| **9J** | Block-interleaved LLMs for household schedule synthesis, distributional post-training & privacy auditing | Under Peer Review |
| **10J** | Surrogate-in-the-loop RLVR reward hacking (`Dr. GRPO`) against EnergyPlus 23.1 | Active Compute / Pre-Submission |

---

## 5. Runnable Clean-Room Scripts in `OpenUBEM`

All ported utilities live in [`scripts/occupancy_ai/`](../../scripts/occupancy_ai/) and are verified offline by 16 unit tests in [`tests/test_occupancy_ai.py`](../../tests/test_occupancy_ai.py) (35 tests passing together with `tests/test_eu_external_schedules.py` and `tests/test_schedules.py`):

```bash
.venv/bin/python scripts/occupancy_ai/household_codecs.py --demo
.venv/bin/python scripts/occupancy_ai/diary_to_openubem_schedule.py --demo
.venv/bin/python scripts/occupancy_ai/surrogate_models.py --demo
.venv/bin/python scripts/occupancy_ai/rlvr_rewards.py --demo
.venv/bin/python scripts/occupancy_ai/privacy_audit.py --demo
.venv/bin/pytest tests/test_occupancy_ai.py -v
```
