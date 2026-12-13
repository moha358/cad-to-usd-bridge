# Dependency license audit

Date: 2026-12-11 (updated 2026-12-12: Linux packages, OCP#234 re-check, OpenUSD NOTICE) / Status: **done for source-only distribution. Not legal advice; re-check before changing the distribution form.**

Approach: check per distributed artifact. Do not assume that dynamic linking or packaging in Docker removes obligations. **Source + locked environment only; no binary redistribution.**

## Versions in use (pinned by `pixi.lock`, checked 2026-12-12)

| Dependency | Version | osx-arm64 | linux-64 | linux-aarch64 |
|---|---|---|---|---|
| python | 3.12.16 | conda-forge | conda-forge | conda-forge |
| occt | 7.9.3 (build 203) | ✅ | ✅ | ✅ |
| ocp | 7.9.3.1 (build 4) | ✅ | ✅ | ✅ |
| cadquery | 2.8.0 | noarch | noarch | noarch |
| usd-core | 26.11 | PyPI universal2 wheel | PyPI manylinux_2_28 x86_64 | PyPI manylinux_2_28 aarch64 |

License fields in conda metadata are the same on linux-64 and osx-arm64: occt `LGPL-2.1-only`, ocp `Apache-2.0`, cadquery `Apache-2.0`.

| Dependency | Source | License (as declared) |
|---|---|---|
| OCCT 7.9.3 | conda-forge `occt` | LGPL-2.1-only (+ Open CASCADE Exception 1.0, per OCCT) |
| OCP 7.9.3.1 | conda-forge `ocp` | Apache-2.0 (declared) |
| CadQuery 2.8.0 | conda-forge | Apache-2.0 |
| OpenUSD (usd-core) 26.11 | PyPI | LicenseRef-TOST-1.0 (Tomorrow Open Source Technology License 1.0) |
| for reference: pythonocc-core | — | LGPL-3.0 (not used) |

`usd-convert-cad` (NVIDIA proprietary + HOOPS Exchange) is neither a dependency nor bundled; it was only observed.

## Points
### 1. OCP cannot be treated as "Apache-2.0 only" (issue #234)
[CadQuery/OCP#234](https://github.com/CadQuery/OCP/issues/234) (opened 2026-11-12) by the OCCT rights holder points out that:
- the copies of OCCT headers in OCP's `opencascade/` directory come without OCCT's license texts (LGPL-2.1, exception);
- generated bindings (.cpp / .pyi) copy OCCT documentation comments and need per-file notices;
- the reporter states that OCP's own code may stay Apache-2.0.

The OCP maintainers agreed to address it (2026-11-13): a build-side fix ([ocp-build-system#72](https://github.com/CadQuery/ocp-build-system/pull/72), "Licensing Cleanup") and a release with copyright notices in docstrings. **Re-checked 2026-12-12: the issue and the PR are still open.** The version in use (conda-forge 7.9.3.1) is taken not to contain the fix. The report does not establish a violation.

### 2. OCCT: LGPL-2.1 + exception
The exception covers **object code only**, not source (per the rights holder in the issue). So: no source here copies or bundles OCCT material; any binary redistribution must check notices, full license texts and relinking conditions per artifact.

### 3. OpenUSD: TOST 1.0
The official LICENSE states it differs from Apache-2.0 only in section 6 (trademarks) — permissive. Mind the trademark clause. OpenUSD has a `NOTICE.txt`; distributing OpenUSD (or a derivative) requires carrying it. This project does not redistribute usd-core, so source distribution creates no such obligation. (Observed: the PyPI `usd-core` 26.11 wheel contains `LICENSE.txt` but no `NOTICE.txt`.)

### 4. This project's code
With source distribution and each user running `pixi install`, OCCT, OCP and OpenUSD are not redistributed ([ADR 0001](../adr/0001-distribution-and-environment.md)). This code is Apache-2.0 ([ADR 0002](../adr/0002-code-license.md)). Using OCCT (LGPL) dynamically is generally understood not to extend copyleft to this code; **re-audit before any Docker image or binary distribution**.

## Package contents checked
License files inside the conda packages (2026-12-11): `occt-7.9.3` contains `LICENSE_LGPL_21.txt` (no Open CASCADE Exception file); `ocp-7.9.3.1` contains only its own Apache-2.0 license, no OCCT notices — consistent with issue #234 and a further reason not to redistribute binaries.

## Open
- Follow OCP#234 / ocp-build-system#72; re-audit when OCP is updated.
- Legal review would be needed before binary or Docker distribution.

## Conclusion
- Code: Apache-2.0; `LICENSE` and `NOTICE` included.
- Distribution: source + `pixi.lock` only. **No binary, Docker or wheel distribution** while OCP#234 is open and OCCT's notice and source conditions need per-artifact checks.
- Test data: all self-made and synthetic ([testdata/README.md](../../testdata/README.md)); no third-party assets.

## Sources (retrieved 2026-12-11; #234, NOTICE and Linux packages 2026-12-12)
- https://github.com/CadQuery/OCP/issues/234
- https://github.com/PixarAnimationStudios/OpenUSD/blob/dev/LICENSE.txt
- package license fields via GitHub API, conda-meta and importlib.metadata
