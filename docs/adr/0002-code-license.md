# ADR 0002: License of this project's code

- Status: **Accepted** (2026-12-12)
- Date: 2026-12-11

## Context
Apache-2.0 was the first candidate (explicit patent grant), MIT the alternative. Dependencies ([license audit](../research/license-audit.md)):
- OpenUSD: TOST 1.0 (Apache-2.0 with a different trademark section)
- OCP, CadQuery: Apache-2.0
- OCCT: LGPL-2.1 with exception (used dynamically, not redistributed)

## Options considered
| Option | For | Against |
|---|---|---|
| Apache-2.0 | explicit patent grant; consistent with OpenUSD, OCP, CadQuery | NOTICE obligations |
| MIT | simplest | no patent clause |
| LGPL / GPL | — | not required to use OCCT; narrows adoption |

## Decision
**Apache-2.0.** With source-only distribution and no redistributed dependencies, OCCT's copyleft is generally understood not to extend to this code. **This is not legal advice.** Re-audit before changing the distribution form (Docker, binaries).

## Consequences
`LICENSE` (Apache-2.0) and `NOTICE` are in the repository root.
