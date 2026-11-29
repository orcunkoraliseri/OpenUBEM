# OpenUBEM x Kaggle Free GPU, TPU & AI Models Integration Prompt

**Date:** `2026-11-28`  
**OpenUBEM Repo Root:** `/Users/orcunkoraliseri/Desktop/OpenUBEM`  
**Target Folder:** `/Users/orcunkoraliseri/Desktop/OpenUBEM/docs/docs_DONE/kaggleFree/`  
**Python Environment:** `/Users/orcunkoraliseri/Desktop/OpenUBEM/.venv/bin/python3`  
**Grants & Quota Reference:** `/Users/orcunkoraliseri/Desktop/GrantApplications/IMP-OpenGrants/DomainAligned_Docs/07_AI_API_GPU_Compute_DeepResearch/Kaggle_GPU_TPU_2026/00_START_HERE_Kaggle_Setup_and_Grant_Gate.md`

---

## COPY-PASTE PROMPT FOR AN OPENUBEM SESSION

> Open a fresh session in `/Users/orcunkoraliseri/Desktop/OpenUBEM` and paste the block below.

```markdown
You are continuing work on OpenUBEM (`/Users/orcunkoraliseri/Desktop/OpenUBEM`) using our newly verified and unlocked Kaggle account (`orcunkoraliseri`, Account `#1898245`, `https://www.kaggle.com/orcunkoraliseri`, `orcunkoraliseri@gmail.com`).

First read:
1. `/Users/orcunkoraliseri/Desktop/OpenUBEM/CLAUDE.md`
2. `/Users/orcunkoraliseri/Desktop/OpenUBEM/docs/docs_DONE/kaggleFree/PROMPT_Kaggle_Free_GPU_TPU_AI_OpenUBEM.md`
3. `/Users/orcunkoraliseri/Desktop/OpenUBEM/openubem/gpusim/dispatch.py`
4. `/Users/orcunkoraliseri/Desktop/OpenUBEM/openubem/gpusim/backends/torch_batched.py` (first 80 lines) and `/Users/orcunkoraliseri/Desktop/OpenUBEM/openubem/gpusim/backends/general_cuda.py` (first 80 lines)

Verified live Kaggle account quotas (`2026-11-28`, Phone + Persona Identity Verified):
- `Kaggle GPU`: `30 hrs/week` (`GPU T4 x2`, dual NVIDIA T4 `16 GB` VRAM each = `32 GB` total VRAM on Linux x86_64; max `12h` per session; resets Saturday `00:00 UTC`).
- `Kaggle TPU`: `20 hrs/week` (`TPU v5e-8`; max `9h` per session; resets Saturday `00:00 UTC`).
- `Daily AI Models` / `Monthly AI Models`: `$10.00/day` and `$100.00/month` free spend via Kaggle Model Proxy / Community Benchmarks (`kaggle-benchmarks` SDK).
- `Private Datasets` / `Private Models`: `214.75 GB` each (`/kaggle/working/` persisted output cap `~20 GB` per notebook commit; `20` min interactive idle shutoff).

HIGH-VALUE SCIENTIFIC & ENGINEERING ROLES IN OPENUBEM:
Use Kaggle's free Linux accelerators ONLY where they complement OpenUBEM cleanly without touching default EnergyPlus parity or frozen modules:
1. **Linux NVIDIA CUDA Test & Benchmark Harness (`GPU T4 x2`, `30` hrs/wk):**
   - Run and validate `openubem.gpusim` CUDA paths (`cuda` backend in `dispatch.py`, `torch_batched.py`, `general_cuda.py`) on real Linux `NVIDIA T4` hardware (impossible locally on Apple Silicon M2 Pro), checking CUDA vs. `numpy_ref.py` / `EnergyPlus` numerical parity, `CUDA_S0_MIN_BATCH` crossover timings, and multi-building batch scaling across synthetic `Madrid` / `Bologna` / `Athens` test cases.
   - Keep `tests/gpusim/test_isolation.py` strictly satisfied (zero non-`gpusim` `openubem.*` imports inside `openubem/gpusim/`).
2. **TPU Dense Matrix & Synthetic Benchmark Prototyping (`TPU v5e-8`, `20` hrs/wk):**
   - Strictly opt-in experimental notebooks (`PyTorch/XLA` or `JAX`) for dense urban thermal-grid / view-factor or open benchmark (`OpenUBEM-Bench`) validation sweeps, completely separate from `openubem.gpusim` default `cpu_rust` / `cuda` / `energyplus` execution paths.
3. **Free AI Models Quota (`$10/day`, `$100/mo` Model Proxy):**
   - Strictly opt-in, report-only / benchmark-only usage (for example, evaluating synthetic building-archetype extraction or structured metadata/QA tasks via `kaggle-benchmarks` on synthetic fixtures). NEVER feed Model Proxy outputs into reported `EnergyPlus` kWh totals ("Every reported kWh comes from EnergyPlus meters, no fitted multipliers"), and NEVER send private/restricted microdata.

HARD GUARDRAILS:
- Keep ALL existing `openubem` default behavior IDENTICAL (strictly opt-in scripts/notebooks; zero changes to default `dispatch.py` routing without explicit benchmark evidence and manager approval).
- Do NOT touch frozen `docs/docs_VALIDATION/`, `openubem/semantic/building_classifier.py`, `openubem/viz/viewer_export.py`, `openubem/viz/basemap_raster.py`, or `openubem/data/fixtures/fusion/`.
- **NEVER hardcode or commit any Kaggle API token (`KGAT_...` or `kaggle.json`) inside `/Users/orcunkoraliseri/Desktop/OpenUBEM`.** Always read from `~/.kaggle/access_token` (`chmod 600`) or the `KAGGLE_API_TOKEN` environment variable outside the repository, and verify `.gitignore` excludes any local Kaggle artifact/output caches.
- **Data & Identity Firewalls:** Use ONLY `Apache-2.0`/`MIT`/`CC BY 4.0` synthetic or open European test data (`Madrid`, `Bologna`, `Athens`, `OpenStreetMap`, `ERA5`, `TABULA/EPISCOPE`, `DOE/ASHRAE 90.1`). NEVER upload restricted national survey microdata, Five Safes trusted-research-environment datasets, UK building stocks, or double-blind review links. Never claim active University of Bath affiliation before `2026-12-14`.
- Follow `CLAUDE.md` strictly: never run bare `git status` across the repo root (always pass explicit paths), follow PEP 8 / type hints / Google docstrings, keep `openubem/gpusim` isolated, and reply in `CLAUDE.md` format (`<= 80` words, plain language, `Evidence:` + `Next:`).

Before editing code or writing notebooks, inspect `openubem/gpusim/dispatch.py` and `tests/gpusim/` and present a concise Phase 1 plan (for example: a clean Kaggle `T4 x2` notebook runner / wheel-or-source bootstrap script + `gpusim` CUDA parity benchmark on synthetic cases, plus optional `TPU v5e-8` / `AI Models` starter template), and wait for approval.
```

---

## 1. Honest Fit Matrix: Kaggle Free Quotas vs. OpenUBEM Tasks

| OpenUBEM Workload | Best Kaggle Quota | Useful? | Technical Reason & Guardrail |
|---|---|---|---|
| Verify `openubem.gpusim` `cuda` backend (`torch_batched.py`, `general_cuda.py`) on Linux NVIDIA GPU | `GPU T4 x2` (`30` hrs/wk) | **YES** | Real `x86_64` Linux CUDA + `16 GB x 2` VRAM lets you run `tests/gpusim/` parity and batch-crossover checks unavailable on macOS M2 Pro. |
| Large multi-zone synthetic `S0`/`S1` thermal surrogate or view-factor matrix sweeps | `TPU v5e-8` (`20` hrs/wk) | **YES (Opt-In)** | High matrix throughput via `PyTorch/XLA` or `JAX` for `OpenUBEM-Bench` synthetic sweeps; keep strictly separate from core `EnergyPlus` kWh outputs. |
| Synthetic metadata/archetype benchmark evaluation (`kaggle-benchmarks`) | `AI Models` (`$10/d`, `$100/mo`) | **YES (Eval Only)** | Free Model Proxy spend for structured benchmark testing on public/synthetic fixtures; zero microdata, zero fitted kWh multipliers. |
| Full `EnergyPlus` large-city (`10,000+` buildings) CPU array campaigns | N/A | **NO** | Keep full `EnergyPlus` arrays on Concordia `Speed` (`sbatch --array`) or local multi-core; Kaggle notebooks cap at `4` CPU cores, `12h` wall-clock, `20 GB` `/kaggle/working/`. |
| Persistent web APIs or heavy `>20 GB` raster storage | N/A | **NO** | Kaggle AUP forbids persistent servers; keep `>20 GB` EO/release artifacts on `CDSE` `mystorage/` or Cloudflare `R2` once provisioned. |

---

## 2. Operational & Security Checklist Before Running Any Kaggle Job

1. **Rotate & Store Token Outside Repo:** If an API token (`KGAT_...`) was pasted in chat, revoke/regenerate it in `https://www.kaggle.com/settings/account`, then store the fresh token ONLY in `~/.kaggle/access_token` (`chmod 600`) or `export KAGGLE_API_TOKEN=...` in your shell environment -- never inside `/Users/orcunkoraliseri/Desktop/OpenUBEM`.
2. **Checkpoint Discipline (`<= 20 GB` `/kaggle/working/`):** Write large temporary caches to `/kaggle/tmp/` (auto-wiped on exit), save final compact Parquet/JSON parity summaries to `/kaggle/working/` before `9h` (TPU) or `12h` (GPU), and manually stop idle interactive sessions (`20` min auto-shutoff).
3. **Grant Non-Overlap Boundary:** Keep Kaggle prototyping/notebooks strictly separated from `NLnet OpenUBEM` (`2027-01-07e`, `580 h` deterministic CLI milestones), `fal` (*OpenFacade-Vision* street-view VLM), `Prime Intellect` (*ThermoEnv-RL*), `ARIA` (*PhysGuard-Trace*), and `Yotta Labs` (held post-`2026-12-14` GNN surrogate pods).
