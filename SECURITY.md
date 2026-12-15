# Security Policy

## Supported Versions

Security fixes are applied to the active `main` branch and the `0.1.x` release line:

| Version | Supported |
|---|---|
| `0.1.x` / `main` | Yes |
| `< 0.1.0` | No |

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security vulnerabilities.

1. Report privately via [GitHub Security Advisories](https://github.com/orcunkoraliseri/OpenUBEM/security/advisories/new) (preferred), or
2. Email the primary maintainer at `orcunkoraliseri@gmail.com` with subject `[SECURITY] OpenUBEM: <short summary>`.

Include reproduction steps, affected module or crate paths, and any relevant configuration or log snippets. You should receive an initial acknowledgement within **72 hours**, and we ask for coordinated disclosure until a fix and advisory are prepared.

## Security Posture & Audit Scope

OpenUBEM maintains strict boundaries across its Python, Rust, SQLite, and simulation pipelines:

- **SQLite Query Safety:** EnergyPlus `.sql` result and comfort readers (`openubem/comfort/sql_reader.py` and result parsers) use parameterized queries (`?` placeholders only) and never construct SQL queries by string concatenation.
- **No Dynamic Code Execution:** Core modules prohibit `eval()`, `exec()`, and unsafe `pickle` deserialization.
- **Fail-Closed EnergyPlus Runner & Cache Guard:** Subprocess execution (`openubem/simulation/runner.py`, `openubem/simulation/parallel.py`) validates inputs, enforces SHA-256 input fingerprinting (`openubem/simulation/cache_guard.py`), and caps `eplusout.err` log sizes atomically.
- **Rust Workspace & PyO3 FFI Boundary:** The 8-crate Rust workspace (`crates/openubem-py`, `abi3-py310`) is checked in CI (`.github/workflows/rust-wheels.yml`) with `cargo deny --locked check` (`deny.toml`) and `cargo audit` to enforce license compatibility and flag known vulnerable or banned crates.
- **Offline Explorer & Credential Isolation:** Standalone offline HTML/WebGL bundles (`openubem/viz/explorer_bundle.py`) escape rendered content and run without external servers. API keys and OAuth tokens are never committed to the repository or included in disk cache keys.
