# ADR 0004: USD output layout (v0.1)

- Status: **Accepted** (2026-12-13). Decision 3 is refined by [ADR 0006](0006-instancing-and-blender-materials.md).
- Date: 2026-12-12

## Context
Basic conversion (v0.1) comes first, and layered re-import with edit retention (v0.2) builds on its USD layout, so the layout had to be fixed first. The existing converter observed (`usd-convert-cad`) uses `Prototypes` with instanceable references.

## Decision
1. **Units are millimetres, `metersPerUnit = 0.001`.** CAD coordinates are kept as they are, avoiding rounding and conversion mistakes.
2. **Up axis Z by default** (CAD convention). `--up-axis Y` rotates the root by −90° in addition to the metadata (metadata alone does not move the geometry).
3. **Definitions and occurrences are separate**: one mesh per definition under `/<Root>/Prototypes/<Def>` (`class`, not rendered); part occurrences reference it internally and are `instanceable = true`. Only definitions shared in the STEP file are shared (no automatic de-duplication by shape).
4. **Materials and `displayColor` are on the occurrence prim** (not inside prototypes), so that the production layer can override them per occurrence.
5. **Tracking attributes** `cadBridge:sourceName`, `cadBridge:definitionName`, `cadBridge:sourceFile`.
6. Output is deterministic (same input and settings → same bytes).

## Options considered
| Option | Why not |
|---|---|
| Convert to metres (`metersPerUnit = 1`) | changes the values; harder to compare with CAD. USD carries unit metadata |
| Y-up declared by metadata only (as `usd-convert-cad` does) | the model lies on its side; confusing |
| Duplicate the mesh per occurrence | heavy with many identical parts; loses the shared-definition information |
| Bind materials inside the prototype | cannot vary per occurrence inside an instance; not a target for production overrides |
| Point instancer | no prim per part, so no per-part editing or matching — the purpose of this project |

## Consequences
- In v0.1, prim names are "name + order suffix" (a known limitation). v0.2 assigns names through matching and keeps them across revisions ([ADR 0005](0005-reimport-layering-and-matching.md)), keeping decisions 3–5.
- Details: [design/conversion-pipeline.md](../design/conversion-pipeline.md).
