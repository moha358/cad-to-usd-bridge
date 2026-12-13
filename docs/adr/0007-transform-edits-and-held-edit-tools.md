# ADR 0007: Transform edits, and tools for held edits and backups

- Status: **Accepted** (2026-12-13)
- Date: 2026-12-13

## Context
v0.2 measured only material edits. Visibility and transform edits travel the same way (all of a part's
edits are one prim spec in the edits layer, kept or held as a whole), but transform edits also interact
with the CAD placement: the generated layer authors the placement as `xformOp:transform`, and a stronger
layer that sets the same attribute hides every later CAD move of that part. Separately, held edits and
backups could only be handled by hand (copying specs between layers).

## Options considered
| Question | Options | Assessment |
|---|---|---|
| How a transform edit should be authored | (a) override `xformOp:transform` (b) append an op after it, e.g. `xformOpOrder = ["xformOp:transform", "xformOp:translate:edit"]` | (a) is what a DCC does by default but freezes the CAD placement. **(b)** keeps CAD moves applying; recommended and measured. (a) is still accepted and flagged |
| Parts at the identity placement | (a) no op, as in v0.1 (b) always author `xformOp:transform`, identity included | With (a), an edit op order naming `xformOp:transform` refers to a missing attribute, and a later CAD move of that part would not be in the user's order. **(b)** |
| Where a held edit goes back | (a) the tool picks the candidate (b) the user names the target | (a) is a match decision the matcher already refused to make. **(b)**; the target must be an occurrence of the current revision |
| Target already has edits | (a) replace (b) merge, stop on conflicts, `--overwrite` to let held values win | (a) can destroy edits silently. **(b)** |
| Restoring a backup | (a) copy files back by hand and re-import (b) a command that saves the current state first, restores, and regenerates from the matching STEP file (checked by SHA-256) | **(b)**; the revision number keeps counting up |

## Decision
1. Every occurrence carries `xformOp:transform`, identity included (changes v0.1 output: identity parts gain the op).
2. Recommended transform edit: an op after `xformOp:transform`. An edit that authors `xformOp:transform`,
   or an op order without it or with `!resetXformStack!`, is reported as hiding the CAD change when the
   CAD moved the part (`edit_overrides_cad_change`).
3. `cad2usd held` lists held edits; `held restore SRC --to DEST` moves one (or a prim below one) into the
   edits layer at an occurrence the user names, merging and stopping on conflicts; `held drop` discards one.
   Child `over`s that would not land on a current occurrence stop the restore. Relationship targets and
   connections inside the moved subtree are re-pointed to the new path.
4. `cad2usd backups` lists backups; `backups restore NAME --step FILE` saves the current state, restores
   the backup and regenerates the geometry from `FILE`, which must match the backup's source (SHA-256,
   recorded in the part map from now on; name only for older part maps), unless `--force`.
5. Every change to the edits or quarantine layer is preceded by a backup (`NNN-held`, `NNN-before-restore`).

## Consequences
- One-shot output (v0.1) changes: parts at the identity placement gain an identity `xformOp:transform`.
- Absolute transform edits still work; they are kept with their part but freeze its placement, and are
  listed for review when the CAD moves that part.
- Visibility on assemblies hides their children; edits on assemblies remain unmeasured.

## Verification
- [evaluation/results.md](../evaluation/results.md), "By edit type": material, visibility and transform
  edits on every generated pair; CAD placement under kept offsets.
- `tests/test_held.py`: list, restore (new path, merge, conflict, overwrite), refusal of retired or
  unknown targets and of orphan child edits, drop, dry run, backup restore with source check, transform
  offset vs absolute edit across a CAD move, CLI.
