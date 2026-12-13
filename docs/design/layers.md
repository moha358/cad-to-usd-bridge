# Design: layers, ownership, quarantine (v0.2)

Status: **implemented** (`src/cad_to_usd_bridge/project.py`, `cad2usd update`). Matching rules:
[identity-matching.md](identity-matching.md).

## Files of a project

`cad2usd update INPUT.step -p model.usda` creates or updates these files next to `model.usda`:

| File | Owner | Written | Content |
|---|---|---|---|
| `model.usda` | tool | every import | root layer: `subLayers = [./model.edits.usda, ./model.geom.usda]`, `defaultPrim`, `metersPerUnit`, `upAxis`. Open this one |
| `model.geom.usda` | tool | every import (rewritten) | the converted STEP, same layout as v0.1 ([ADR 0004](../adr/0004-usd-output-layout.md)), with prim names assigned by matching |
| `model.edits.usda` | **user** | created empty on first import; afterwards the tool only **removes** quarantined prim specs from it | production overrides (`over` prims, your own materials, …) |
| `model.quarantine.usda` | tool, for the user | when edits are held | held edits, with reason (`customData.cadBridgeQuarantine`). **Not** a sublayer: not composed |
| `model.partmap.json` | tool | every import | per occurrence: prim path, parent, kind, name, definition name, shape fingerprint, placement, UUID; retired paths; revision |
| `model.report.json` | tool | every import | decisions, held edits, kept edits on changed parts, warnings |
| `model.backups/NNN/` | tool | before every re-import | edits, quarantine and part map as they were before revision NNN+1 |

The edits layer is stronger than the geometry layer, so an `over` in it wins over the generated values.

## Re-import

1. Read the STEP file, fingerprint each definition, load the previous part map.
2. Match occurrences parent by parent ([identity-matching.md](identity-matching.md)). A matched occurrence
   **keeps its prim path**, so its edits keep applying through composition, with no rewrite of the edits layer.
3. Added occurrences get new names that avoid: names of the previous siblings, retired paths, prim names
   already used in the edits layer at that level (e.g. your `UserLooks` scope), and `Prototypes`/`Looks`.
4. Unmatched previous occurrences (`ambiguous` or `removed`), and everything below them, are retired. If the
   edits layer has a prim spec at such a path, the spec (with its children) is **moved** to the quarantine
   layer. Moving, not leaving it: a left-over `over` would attach to whatever gets that path later, and would
   make an orphan prim now.
5. Kept edits on changed parts (renamed, moved, shape changed) are listed for review. An edit that authors
   `xformOp*` on a part the CAD moved is flagged: the edit hides the CAD change.

`--dry-run` does steps 1–5 as a plan and writes nothing (the report is printed, not saved).

## Backup and recovery
Before writing anything, a re-import copies `model.edits.usda`, `model.quarantine.usda` and
`model.partmap.json` to `model.backups/NNN/` (NNN = the previous revision). To undo a re-import, copy them
back and run `cad2usd update` with the previous STEP file. The geometry layer is not backed up: it is
regenerated from the STEP file.

To restore a held edit after review, copy the spec from `model.quarantine.usda` into `model.edits.usda` at
the right prim path (by hand or with `Sdf.CopySpec`). There is no command for it yet.

## Rules for users
- Edit `model.edits.usda` only. The tool rewrites `model.usda` and `model.geom.usda` on every import.
- Address parts by the prim paths in the generated layer; do not rename or delete prims of the generated
  layer from the edits layer.
- Keep the files together; the root layer uses relative paths.

## Not done yet
- Edits on assemblies are carried the same way but were not measured by the evaluation.
- No merge tool for held edits; no command to list or restore backups.
- Instancing setting is not stored in the project: use the same `--no-instancing` / `--up-axis` on every update.
