# Independent Second-Opinion Review (IMP): OpenUBEM–GSSCanada Expansion (`2026-12-15`)

You are an **independent, skeptical external reviewer** asked to audit the recent **OpenUBEM–GSSCanada (`occModeling`) documentation, governance, and clean-room code expansion** from three lenses simultaneously:

1. **Research Grant Panelist** (NSERC / Horizon Europe / DOE / AI-for-climate funding panels) evaluating scientific credibility, reproducibility, and impact.
2. **UBEM / Deep Learning / LLM-RLVR Systems Engineer** verifying mathematical correctness, PyTorch/NumPy edge cases, EnergyPlus integration, and software packaging.
3. **Open-Source Licensing & Data-Privacy Auditor** verifying `Apache-2.0 OR MIT` cleanliness and strict separation from restricted national time-use microdata.

**Do not rubber-stamp this expansion.** Actively try to falsify claims, uncover subtle bugs or overstatements, identify weak spots a skeptical grant reviewer would challenge, and recommend the highest-ROI improvements.

---

## 1. Strict Rules & Evaluation Mode

- **Read-only audit:** Do **not** edit any repository files, do **not** run `git commit` or `git push`, and do **not** create stray files (except if you are running as a file-writing review agent instructed to save a report at `docs/docs_ACTIVE/IMP/results/REPORT_openubem_gsscanada_expansion_second_opinion_<model>_2026-12-15.md`; otherwise return your full review directly in chat).
- **Privacy & microdata firewall:** Never inspect, request, or attempt to access private `GSSCanada` survey microdata (Statistics Canada GSS/Census, raw ISTAT Italy HETUS, IPUMS MTUS, or UK time-use datasets). Evaluate only what is public and clean-room in `OpenUBEM`.
- **Dual-mode operation:**
  - *If you have repository filesystem access:* inspect the exact files listed in §3 below from the **local working copy on disk** and ground every finding in `path:line` citations.
  - *If you are running in a chat/browser window without repo access:* base your review on the self-contained snapshot in §2 rather than fetching GitHub URLs, explicitly mark any uninspected implementation details as assumptions, and state what you would verify on disk.
- **Uncommitted local state (not yet on GitHub):** All `2026-12-15` expansion additions/edits, plus the modified root `LICENSE` and untracked `NOTICE`, exist **only in the local uncommitted working tree** and are **not yet committed or pushed to GitHub** (`https://github.com/orcunkoraliseri/OpenUBEM`). Do not try to fetch the new files from GitHub URLs (they will return 404 or show stale committed versions); inspect the local working copy on disk (repo-aware) or rely on §2 (chat-only).

---

## 2. Self-Contained Context Snapshot (2026-12-15 Expansion)

### Motivation
The repository owner and principal developer (**Orcun Koraliseri**) owns and maintains both **OpenUBEM** (`https://github.com/orcunkoraliseri/OpenUBEM`, public, `Apache-2.0 OR MIT`) and its private companion repository **GSSCanada (`occModeling`)** (`https://github.com/orcunkoraliseri/GSSCanada`). While OpenUBEM provides the open-source geospatial-to-EnergyPlus physics, multi-dwelling zoning, comfort, uncertainty quantification, and GPU/Rust acceleration backbone, `GSSCanada` supplies **empirical occupancy modeling, PyTorch deep-learning surrogates, LLM household schedule synthesis, RLVR post-training, and formal privacy auditing**. Because `GSSCanada` cannot be opened publicly under statistical-agency data-sharing agreements, this update documents the unified two-repository ecosystem in `OpenUBEM` and ports **five clean-room, data-free modules** into `scripts/occupancy_ai/` with offline tests. *(Note for reviewers: several newly edited docs and module headers currently use the phrase `"co-owned"` to mean "both repositories share the same owner," which can be misread as joint ownership with another party — please flag this wording if it creates ambiguity.)*

### Files Created or Updated (`2026-12-15` — Uncommitted Local Working Tree, Not Yet on GitHub)
- **Documentation & Governance:**
  - `README.md`: Added intro ecosystem context, a `Key Highlights` bullet, a dedicated `Occupancy Modeling, Deep Learning Surrogates & LLM Synthesis (GSSCanada Companion)` section (ownership, privacy firewall, 4-pillar integration table, CLI quickstart), updated `Related Open-Source Ecosystem & Publications` (explicitly noting the private `GSSCanada` companion alongside public `BEMsetupOCC` and `OpenTus` plus status-only 10-track research portfolio), and updated `Repository Documentation Map`.
  - `docs/docs_EXPLANATION/OpenUBEM_occupancy_ai_collaboration.md`: New architectural overview with privacy firewall, `flowchart LR` Mermaid diagram, 4 technical pillars, status-only `eSim` + `1J`–`10J` research portfolio table, and runnable demo commands.
  - `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md` & `docs/docs_EXPLANATION/OpenUBEM_inputs_reference.md`: Added cross-references explaining how external hourly schedule coupling links OpenUBEM stocks with `GSSCanada` and `scripts/occupancy_ai/`.
  - `CHANGELOG.md` & `NOTICE`: Recorded the `2026-12-15` expansion and dual-license (`Apache-2.0 OR MIT`) scope for the owner's ported clean-room utilities while affirming restricted microdata exclusion.
  - `LICENSE` *(pre-existing uncommitted local modification)*: Currently contains only the canonical **Apache License, Version 2.0** text (matching `LICENSE-APACHE`), replacing the earlier custom dual-license markdown file, whereas `LICENSE-APACHE`, `LICENSE-MIT`, `pyproject.toml` (`license = { text = "Apache-2.0 OR MIT" }`), untracked `NOTICE`, and `README.md` (`L6` badge linking to `LICENSE` + `L308-315`) still declare `Apache-2.0 OR MIT` dual licensing.
  - `scripts/occupancy_ai/README.md`: Usage guide for the 5 ported modules.

- **Clean-Room Ported Modules (`scripts/occupancy_ai/`):**
  1. `household_codecs.py`: 8-state activity ontology (`SLP`, `ACT_PC`, `EAT_HOME`, `DOM`, `HOME_ACT`, `TRAVEL`, `WORK_EDU`, `OUT_LEIS`), 5 reversible 10-minute household codecs (`SyncBlock-24`, `SyncBlock-24-ATUS`, `Slot-144`, `SeqMember-144`, `IndepMember-144`), strict non-raising parsers (`parse_completion`, `parse_completions_batch` with optional `occ_rs` dispatch), `decode`, `households_equal`, `make_synthetic_household`, and `--demo`.
  2. `diary_to_openubem_schedule.py`: Converts `[K, 144]` 04:00->04:00 diaries (`+24` clock roll) to 24h and 8,760h presence, appliance, and heating-setpoint (`const20` / `setback18`) series, calls `openubem.semantic.european_schedules.build_step8_gain_series` (conserved `mean = 3.0 W/m^2`), and atomically exports CSVs + SHA-256 `manifest.json`.
  3. `surrogate_models.py`: PyTorch `OccupancyTCNSurrogate` (causal dilated 1D conv), `OccupancyResNet1DSurrogate`, `OccupancyTransformerSurrogate` (pre-norm encoder + static context token), `SurrogateEnsemble.predict_with_uncertainty` (`mean`, `std`, `lcb`), `build_surrogate_model`, and `--demo` (verifying TCN causality `diff = 0.00e+00`).
  4. `rlvr_rewards.py`: `s_q_es`, `s_q_atus`, `n_trans`, `features_4d`, `dense_format_score` / `dense_format_score_batch`, strictly proper LOO Energy Score (`r_energy_vec`), linear Hamming slot-marginal MMD (`r_linear_mmd_vec`), analytic zCDP / `(eps, delta)`-DP accounting, 48-dim `JointSupportGate` (`I_gate`), ensemble LCB + sigmoidal `PAR` physics reward (`compute_r_phys`), and centre-only `compute_group_advantages` with invalid/gated floor.
  5. `privacy_audit.py`: Exact one-sided Clopper-Pearson bounds, `roc_auc`, `tpr_at_fpr`, `lora_leak_score`, offline `lira_offline_scores`, `shadow_membership`, `diba_features` / `diba_auc`, `drop_overlapping_prompts`, `copy_excess`, `near_copy_count`, and synthetic `ToyNGram`.

- **Offline Test Suite & Verification Snapshot:**
  - `tests/test_occupancy_ai.py`: 8 deterministic offline test functions; `pytest tests/test_occupancy_ai.py tests/test_eu_external_schedules.py tests/test_schedules.py -v` passed `27/27`; all 5 `--demo` CLIs exited `0`; PEP 8 (`<= 88` chars), AST Google-docstring/safety checks, and privacy/leak checks passed.
  - *Known minor observations to evaluate:* importing `openubem.semantic.european_schedules` inside `diary_to_openubem_schedule.py --demo` triggers `openubem.config` / `eppy` IDD fallback warning on machines without default EnergyPlus IDD path; additionally, `diba_features`, `diba_auc`, and `s_q_atus` are not yet covered by dedicated tests in `tests/test_occupancy_ai.py`.

---

## 3. Repository Files to Inspect (Repo-Aware Agents)

Read relevant sections directly from the local working copy on disk (these files/edits are not yet pushed to GitHub; avoid scanning unrelated large output directories):
- `README.md`
- `CHANGELOG.md`
- `NOTICE`
- `LICENSE`
- `LICENSE-APACHE`
- `LICENSE-MIT`
- `pyproject.toml`
- `docs/docs_EXPLANATION/OpenUBEM_occupancy_ai_collaboration.md`
- `docs/docs_EXPLANATION/OpenUBEM_fundamentals.md`
- `docs/docs_EXPLANATION/OpenUBEM_inputs_reference.md`
- `scripts/occupancy_ai/README.md`
- `scripts/occupancy_ai/__init__.py`
- `scripts/occupancy_ai/household_codecs.py`
- `scripts/occupancy_ai/diary_to_openubem_schedule.py`
- `scripts/occupancy_ai/surrogate_models.py`
- `scripts/occupancy_ai/rlvr_rewards.py`
- `scripts/occupancy_ai/privacy_audit.py`
- `tests/test_occupancy_ai.py`
- `openubem/semantic/european_schedules.py`
- `openubem/campaign/eu_cell_runner.py`

---

## 4. Six Adversarial Questions to Answer

1. **Q1 — Grant-Reviewer Credibility & Claim-vs-Artifact Audit:**
   Would a skeptical grant panelist find the OpenUBEM ↔ GSSCanada story persuasive, transparent, and substantiated by public artifacts, or spot overclaiming ("vaporware risk" for private components, unclear validation scope between EnergyPlus vs. surrogates vs. LLMs)? Is the explanation of why `GSSCanada` is private (and owned/maintained by the same PI) clear and credible? Also evaluate whether the `"co-owned"` wording across the expansion docs (`README.md`, `NOTICE`, `CHANGELOG.md`, `docs/docs_EXPLANATION/`, `scripts/occupancy_ai/`) clashes with single-owner attribution and should be replaced with unambiguous phrasing (e.g., `"same-owner"` or `"companion repository owned by Orcun Koraliseri"`).
2. **Q2 — Data-Sharing, Privacy & Licensing Firewall Audit:**
   Check for any subtle microdata exposure, confidential peer-review/tracking leaks, personal/machine-specific path leaks, or licensing mismatches (`Apache-2.0 OR MIT` public ports vs. private research-only companion, optional `occ_rs` hooks, `NOTICE` wording). Specifically audit the license mismatch: root `LICENSE` now contains Apache-2.0 text only while `LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`, `pyproject.toml`, and `README.md` (`L6` badge and `L308-315`) declare `Apache-2.0 OR MIT` — assess whether this weakens or contradicts the MIT option legally or on GitHub and specify the exact pre-commit fix.
3. **Q3 — Code, Math & Test Audit (`scripts/occupancy_ai/` + `tests/test_occupancy_ai.py`):**
   Audit edge cases and mathematical fidelity:
   - Codec grammar & `SyncBlock-24-ATUS` alignment rules;
   - `+24` slot clock rotation & `build_step8_gain_series` coupling (`diary_to_openubem_schedule.py`);
   - `OccupancyTCNSurrogate` causality, `OccupancyTransformerSurrogate` sequence-length assumption (`seq_len <= WINDOW_HOURS`), and `SurrogateEnsemble` `std` / `lcb` behavior;
   - `r_energy_vec` repulsion sign/denominator, `r_linear_mmd_vec`, zCDP solver domain checks (`delta`), `JointSupportGate` small-sample / `k_members` invariance, and `compute_group_advantages` floor guarantees;
   - `privacy_audit.py` edge cases (`n=0`, ties in `tpr_at_fpr`, `diba_auc` stratification);
   - Standalone CLI UX (e.g., `eppy` IDD fallback noise) and missing test coverage (`diba_*`, `s_q_atus`, negative/error branches).
4. **Q4 — Packaging & Architecture (`scripts/occupancy_ai/` vs. `openubem/` Subpackage):**
   For long-term grant impact and software engineering quality, should these modules remain under `scripts/occupancy_ai/` or move into an optional `openubem` subpackage (e.g., `openubem/occupancy/` with optional `[ai]` extra in `pyproject.toml`) while keeping Stage 1–5 EnergyPlus parity untouched? Compare trade-offs cleanly.
5. **Q5 — High-ROI Next Expansion Steps (2–4 Concrete Upgrades):**
   What clean-room, data-free additions would most strengthen future grant applications and reviewer confidence? Evaluate candidates such as:
   - An end-to-end synthetic pipeline tutorial (codec -> conserved OpenUBEM IDF/schedule -> surrogate / EnergyPlus comparison) using only public/synthetic data;
   - A synthetic surrogate training + household-effect evaluation benchmark script;
   - `CITATION.cff`, release tagging, and Zenodo archive readiness;
   - Clearer visual/quantitative separation in `README.md` between verified public OpenUBEM benchmarks and joint OpenUBEM–GSSCanada research outputs.
6. **Q6 — Documentation Consistency & Readability:**
   Audit cross-links, relative paths, GitHub Mermaid diagram rendering, `README.md` scannability/length, and consistency of module/test counts and dates across `README.md`, `CHANGELOG.md`, and `docs/docs_EXPLANATION/`.

---

## 5. Required Output Format

Structure your response cleanly as:
1. **Overall Verdict:** One of `READY_AS_IS`, `MINOR_POLISH_BEFORE_COMMIT`, or `NEEDS_REWORK`, followed by a 3-bullet executive summary.
2. **Detailed Findings (Q1–Q6):** Concrete findings with `file:line` citations (or explicit assumptions if chat-only) and exact recommended fixes.
3. **Prioritized Action Table:** Columns `Priority (P0/P1/P2) | Item | Effort | Acceptance Criterion` (`P0` = fix before commit/grant submission; `P1` = high-ROI next expansion; `P2` = polish).
4. **Top 3 Grant-Narrative Tweaks:** Exact wording or framing refinements to maximize grant-panel clarity and trust.
