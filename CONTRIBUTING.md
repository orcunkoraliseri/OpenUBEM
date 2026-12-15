# Contributing to OpenUBEM

Thank you for your interest in contributing to OpenUBEM! OpenUBEM is a clean-room dual-licensed (`Apache-2.0 OR MIT`) urban building energy modeling platform combining Python geospatial/EnergyPlus workflows with an 8-crate Rust core.

## Local Development Setup

### Python Environment

Python `>= 3.10` is required. With `uv` (recommended, locked via `uv.lock`):

```bash
uv sync --extra dev
```

Or with `pip`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Optional Rust Companion Build

Rust `>= 1.85` (edition `2024`) and `maturin` are required to build `_openubem_rust` locally:

```bash
maturin develop --release --locked -m crates/openubem-py/Cargo.toml
```

When `_openubem_rust` is not compiled, pure-Python/NumPy fallbacks remain available.

## Running Offline Tests & Audits

Default unit tests must run **100% offline** with zero live-network requests:

```bash
# Python offline unit tests (exclude slow live-network and EnergyPlus binary tests if absent)
.venv/bin/pytest -m "not slow and not energyplus"

# Full Rust workspace unit & property tests
PYO3_PYTHON="$PWD/.venv/bin/python" cargo test --workspace --locked

# Supply-chain license, ban & advisory check (matches CI)
cargo deny --locked check
```

## Coding & Architecture Standards

- **PEP 8 & Formatting:** Maximum `88` characters per line, Python type hints (`list[str]`, `str | None`) on all parameters and return types, grouped/sorted imports (`stdlib -> third-party -> local`), and Google-style docstrings on all classes, functions, and methods.
- **Provenance & Physics Integrity:** Every reported kWh originates from EnergyPlus meters or verified physical equations; every new input field carries an explicit provenance token (`observed`, `imputed`, or `standard_default`).
- **Default Stage 1-5 Parity:** New features and hooks in `openubem/idf/`, `openubem/simulation/`, or `openubem/viz/` must be opt-in and default-OFF unless a full parity check passes.
- **Protected Validation Baselines:** Do not modify `docs/docs_VALIDATION/` or frozen validation fixtures/exporters without explicit maintainer review.

## Licensing & Clean-Room Policy

By submitting a pull request, you agree that your contribution is clean-room original work (or permissively compatible with `Apache-2.0 OR MIT`) and is dual-licensed under `Apache-2.0 OR MIT` as stated in [NOTICE](NOTICE), [LICENSE](LICENSE), and [LICENSE-MIT](LICENSE-MIT).

- **No Copyleft Code:** Do not copy GPL, AGPL, or LGPL source code (enforced in Rust by `deny.toml`).
- **Open & Clean Data Only:** Never commit proprietary datasets, restricted survey microdata, credentials, or API tokens.
