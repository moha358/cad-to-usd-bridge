# Environment smoke test

Date: 2026-12-12 / Status: proven locally and on GitHub Actions

## What is checked
`scripts/smoke_test.py` (`pixi run smoke`) checks the locked environment, not the converter:
1. `OCP` (OCCT), `cadquery` and `pxr` (OpenUSD) import.
2. `testdata/pair_v0/gearbox_revA.step` is read with OCCT XDE and the leaf part counts match the ground truth (Housing 1 / Shaft 1 / Bearing 2 / Bolt 4).
3. The test assets in `testdata/assets/` match `manifest.json` (valid shapes, bounding boxes, leaf occurrence names, four bolts sharing one definition).
4. A USD stage with `metersPerUnit=0.001`, `upAxis=Z`, `defaultPrim` and a translation is written, read back and compared.

## Results
| Platform | How | `pixi run --locked smoke` |
|---|---|---|
| osx-arm64 | native macOS | PASSED |
| linux-aarch64 | Docker `ghcr.io/prefix-dev/pixi:latest` (linux/arm64), clean checkout | PASSED |
| linux-64 | same (linux/amd64, emulated on Apple Silicon) | PASSED |

Common: Python 3.12.16, cadquery 2.8.0, usd-core 26.11. Passing with `--locked` means `pixi.lock` matches `pixi.toml`.

## CI
`.github/workflows/ci.yml` runs on ubuntu-24.04 (linux-64), ubuntu-24.04-arm (linux-aarch64) and macos-latest (osx-arm64), all PASSED on 2026-12-12. Supported platforms: osx-arm64, linux-64, linux-aarch64. (The `macos-14` runner did not start — "configuration not supported" — so `macos-latest` is used.)

## Other checks
- Headless: passes on CI runners and in Docker without a display.
- OCP (OCCT) and pxr (OpenUSD) are imported and used in the same Python process without problems; no process split needed.
- All native dependencies are prebuilt conda-forge / PyPI binaries.

## Limits
- Windows untested (not in `pixi.toml`).
- In Docker, pixi reported skipping some post-link scripts (gdk-pixbuf etc.). No effect on the smoke test; re-check if rendering libraries are used.
