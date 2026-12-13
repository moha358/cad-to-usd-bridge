# ADR 0006: Instance only shared definitions; no materials inside prototypes

- Status: **Accepted** (2026-12-13). Refines decisions 3 and 4 of [ADR 0004](0004-usd-output-layout.md).
- Date: 2026-12-13

## Context
Blender 5.3's USD import (default option *Scene Instancing* on) turns instanceable prims into collection instances and does not apply a `material:binding` authored on the instance root. ADR 0004 made every part occurrence instanceable and bound materials there, so in Blender every part showed no material. A Blender collection instance shares its materials with all instances of the same shape, so per-instance materials (per-occurrence edits) cannot be represented in Blender at all.

## Options considered
| Option | Result |
|---|---|
| (a) Do not make single-use definitions instanceable | Affects only parts that gain nothing from instancing (memory). Blender then shows their colours and edits. USD meaning unchanged |
| (b) Also bind the definition colour inside the prototype mesh, occurrence binding `strongerThanDescendants` | Blender would show the CAD colour on shared parts. **But** `UsdShadeMaterialBindingAPI::Bind()`, the standard API DCCs use to assign materials, explicitly authors `bindMaterialAs = weakerThanDescendants`, so a material edit made in a DCC would lose to the prototype's material and **be hidden even in USD-conformant tools** (verified 2026-12-13; `tests/test_convert.py::test_occurrence_edit_wins_over_prototype_material`). Rejected |
| (c) No instancing by default | Always visible in Blender, but loses memory efficiency on large models with many shared parts. Available as `--no-instancing`, so not the default |

## Decision
1. Only occurrences of a definition shared by two or more occurrences in the STEP file are instanceable (a).
2. No materials inside prototypes (keeps ADR 0004 decision 4, with the reason above).
3. Document the Blender limitation for shared parts and the workarounds (`--no-instancing`, or *Scene Instancing* off).

## Consequences
- Shared parts (e.g. bolts of one definition) show no material in Blender's default import. USD-conformant tools show the CAD colours and edits correctly.
- If a re-import changes how many occurrences share a definition (1 ↔ 2+), `instanceable` flips; prim paths and edits are unaffected.

## Verification
- `tests/test_convert.py`: `test_single_use_definition_is_not_instanced`, `test_no_material_inside_prototypes`, `test_occurrence_edit_wins_over_prototype_material`, `test_shared_definition_is_instanced`.
- Blender 5.3.0 headless (`scripts/blender_check.py`, default import): single-use parts show CAD colours and edits; the shared bolts of `small_assembly` show no material ([walkthrough](../guides/reimport-walkthrough.md)).
