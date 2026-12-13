# ADR 0001: Distribution and development environment

- Status: **Accepted** (2026-12-12)
- Date: 2026-12-11

## Context
The environment, distribution and license had to be decided on evidence before writing the converter. Findings:
- On macOS arm64, pixi with conda-forge (`cadquery`, `ocp`, `occt`) plus PyPI `usd-core` converted a STEP file to USD and read it back ([observation](../research/usd-convert-cad-observation.md)).
- `usd-core` is not on conda-forge; it has to come from PyPI.
- There is an open report about license notices in OCP/OCCT distributions ([license audit](../research/license-audit.md) §1, CadQuery/OCP#234).
- Some alternatives (`usd-convert-cad`) ship no macOS wheel.

## Options considered
1. **pixi + conda-forge (+ PyPI `usd-core`), source distribution**
2. PyPI wheels only (`cadquery-ocp` + `usd-core`)
3. Docker / devcontainer as the main deliverable
4. pythonocc-core (LGPL-3.0)

## Decision
**Option 1.** Publish source only; users get the dependencies with `pixi install`, pinned by `pixi.lock`.
- Lockable, covers macOS arm64 and Linux, and this repository redistributes none of OCCT, OCP or OpenUSD.
- **No binaries, Docker images or wheels for now** (OCP#234 is unresolved; re-audit before any redistribution).
- Supported platforms are those proven in CI: linux-64, linux-aarch64, osx-arm64 ([environment smoke test](../research/environment-smoke.md)). Windows is untested and not claimed.

## Consequences
- Almost no redistribution obligations; high reproducibility.
- Users need pixi; `pip install` alone does not work. Mixed conda / PyPI (`usd-core`).
- `usd-core` 26.11 and `ocp` run in the same process (checked on macOS and in CI). If an ABI conflict appears, split into separate processes.
