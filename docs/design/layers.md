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
| `model.ir.json` | tool | every import (rewritten) | the [geometric-ir](https://github.com/moha358/geometric-ir) document of the STEP file as read: assembly, B-Rep summary per definition, and the approximation of the meshes in `model.geom.usda`, face by face. The generated layer links to it ([ADR 0010](../adr/0010-link-usd-to-geometric-ir.md)) |
| `model.partmap.json` | tool | every import | per occurrence: prim path, parent, kind, name, definition name, shape fingerprint, placement, UUID, and `origin` for geometry an assembly carries itself (geometric-ir 0.2); retired paths; revision |
| `model.report.json` | tool | every import | decisions, held edits, kept edits on changed parts, warnings |
| `model.backups/NNN/` | tool | before every re-import | edits, quarantine and part map as they were before revision NNN+1 |
| `model.backups/NNN-held/`, `NNN-before-restore/` | tool | before `cad2usd held restore/drop`, `cad2usd backups restore` | the same files, before that change (`.2`, `.3`… if the name is taken) |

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
5. Kept edits on changed parts (renamed, moved, shape changed) are listed for review. On a part the CAD
   moved, an edit that replaces the CAD placement is flagged (`edit_overrides_cad_change`): see
   [Transform edits](#transform-edits).

`--dry-run` does steps 1–5 as a plan and writes nothing (the report is printed, not saved).

## Transform edits
The generated layer authors each occurrence's CAD placement as `xformOp:transform` (identity included) with
`xformOpOrder = ["xformOp:transform"]`. Author a placement edit as an op **after** it:

```usda
over "Bolt_2"
{
    double3 xformOp:translate:edit = (0, 0, 5)
    uniform token[] xformOpOrder = ["xformOp:transform", "xformOp:translate:edit"]
}
```

The CAD placement keeps applying, so when a revision moves the part, the part moves and your offset stays
on top. Setting `xformOp:transform` itself (what many DCCs do), or an op order without it or with
`!resetXformStack!`, replaces the CAD placement: the edit is kept with its part, but later CAD moves of that
part are hidden, and the re-import lists it for review. ([ADR 0007](../adr/0007-transform-edits-and-held-edit-tools.md))

## Held edits
`cad2usd held -p model.usda` lists held edits with their status, reason and candidates. The tool does not
decide where they belong; you do:

```sh
cad2usd held restore /Gearbox/Bearing_1 --to /Gearbox/Bearing_2 -p model.usda [--dry-run]
cad2usd held drop /Gearbox/Bolt_3 -p model.usda
```

- `--to` must be an occurrence of the current revision (not a retired path).
- If the edits layer already has a spec there, the held spec is merged: properties and metadata it lacks
  are added, applied schemas are combined; a conflicting property stops the restore unless `--overwrite`
  (held values win).
- Child `over`s of the held spec must land on current occurrences under `--to`; otherwise the restore
  stops. A prim below a held edit can be restored or dropped on its own.
- Relationship targets and connections that pointed inside the held spec are re-pointed to `--to`.

## Backup and recovery
Before writing anything, a re-import copies `model.edits.usda`, `model.quarantine.usda` and
`model.partmap.json` to `model.backups/NNN/` (NNN = the previous revision); `held restore/drop` back up the
same files first. The geometry layer is not backed up: it is regenerated from the STEP file.

```sh
cad2usd backups -p model.usda                                        # list
cad2usd backups restore 001 --step revA.step -p model.usda           # undo back to revision 1's state
```

`backups restore` saves the current state to `NNN-before-restore/`, puts the backup back, and regenerates
the geometry from `--step`, which must be the file the backup was made from (checked by SHA-256 when the
part map records it, otherwise by file name; `--force` skips the check). The restore is recorded as a new
revision; numbers keep counting up.

## Rules for users
- Edit `model.edits.usda` only. The tool rewrites `model.usda` and `model.geom.usda` on every import.
- Address parts by the prim paths in the generated layer; do not rename or delete prims of the generated
  layer from the edits layer.
- Keep the files together; the root layer uses relative paths.

## Not done yet
- Edits on assemblies are carried the same way but were not measured by the evaluation.
- Instancing setting is not stored in the project: use the same `--no-instancing` / `--up-axis` on every update.
