# `scripts/occupancy_ai/` — Occupancy, Deep Learning Surrogates & LLM/RLVR Bridge

Clean-room, data-free Python modules ported from the same-owner private companion repository (owned and maintained by Orcun Koraliseri), **[GSSCanada (`occModeling`)](https://github.com/orcunkoraliseri/GSSCanada)**, under `Apache-2.0 OR MIT`.

Because `GSSCanada` processes licensed national time-use microdata subject to statistical-agency data-sharing agreements (Statistics Canada GSS/Census, ISTAT Italy HETUS, IPUMS MTUS, UK diaries), raw survey rows, codebooks, and trained weights remain strictly inside the private repository. These standalone modules expose the **reusable algorithms, codecs, PyTorch surrogate architectures, RLVR rewards, privacy audits, and OpenUBEM schedule bridge** on synthetic or caller-supplied inputs directly from a repository checkout (packaging into an installable `openubem.occupancy` subpackage is planned separately).

## Modules

| Script | Purpose | OpenUBEM / Research Role |
|---|---|---|
| [`household_codecs.py`](household_codecs.py) | 8-state activity ontology + 4 fully reversible codecs (`SyncBlock-24`, `Slot-144`, `SeqMember-144`, `IndepMember-144`) + ATUS respondent/co-presence codec (`SyncBlock-24-ATUS`) + strict parsers | LLM household activity synthesis & structured validation |
| [`diary_to_openubem_schedule.py`](diary_to_openubem_schedule.py) | Tiles `[K, 144]` 04:00->04:00 24h diaries 365x into conserved 8,760h presence, appliance, setpoint, and OpenUBEM `W/m²` gains (`build_step8_gain_series`) | Direct behavioral coupling to `openubem/semantic/european_schedules.py` |
| [`surrogate_models.py`](surrogate_models.py) | PyTorch `OccupancyTCNSurrogate`, `OccupancyResNet1DSurrogate`, `OccupancyTransformerSurrogate`, and `SurrogateEnsemble` uncertainty LCB | Fast multi-architecture EnergyPlus building-energy surrogates |
| [`rlvr_rewards.py`](rlvr_rewards.py) | LOO gradient estimators of strictly proper Energy Score + linear Hamming MMD² rewards, analytic zCDP accounting, `JointSupportGate` (`I_gate`), and `PAR`-shaped physics RLVR advantages | Distributional post-training & reward-hacking prevention |
| [`privacy_audit.py`](privacy_audit.py) | Clopper-Pearson bounds, LoRA-Leak, offline LiRA, DIBA stacking audit, `copy_excess`, `near_copy_count`, and `ToyNGram` | Formal membership-inference & memorization auditing |

## Quick Verification

Run every standalone demonstration CLI (100% offline, synthetic data only):

```bash
.venv/bin/python scripts/occupancy_ai/household_codecs.py --demo
.venv/bin/python scripts/occupancy_ai/diary_to_openubem_schedule.py --demo
.venv/bin/python scripts/occupancy_ai/surrogate_models.py --demo
.venv/bin/python scripts/occupancy_ai/rlvr_rewards.py --demo
.venv/bin/python scripts/occupancy_ai/privacy_audit.py --demo
```

Run the dedicated 16-test offline unit test suite:

```bash
.venv/bin/pytest tests/test_occupancy_ai.py -v
```
