# ADR 0005: Re-import layering and matching policy (v0.2)

- Status: **Accepted** (2026-12-13)
- Date: 2026-12-13

## Context
Goals for v0.2: zero mis-inheritance on generated revision pairs (checked in CI), every maintainable edit kept when explicit IDs exist, ambiguous cases quarantined. We had to decide where edits live and what evidence carries them across a revision.

## Options considered
| Question | Options | Assessment |
|---|---|---|
| Where edits live | (a) in the generated USD (b) in a separate sublayer, as `over`s | (a) is lost on regeneration. **(b)** |
| How edits are carried | (a) rewrite paths in the edits layer after matching (b) keep the prim path of matched occurrences | **(b)**: the user's file is not rewritten, so it is harder to damage |
| Edits that cannot be placed | (a) leave them (b) delete them (c) move them to a hold layer and report | (a) attaches them to another part later, or creates orphan prims now; (b) loses them silently. **(c)** |
| Matching method | (a) ordered rules, a match only when the evidence is unique (b) scoring, best candidate wins | (b) mis-inherits depending on thresholds. Zero mis-inheritance comes first: **(a)** |
| A member of a same-name group moved (no IDs) | (a) pair by nearest position (b) hold | (a) cannot tell a swap apart. **(b)**, counted as over-hold |

## Decision
1. A project is a root `model.usda` (subLayers = [edits, geom]), a generated `model.geom.usda`, a user-owned `model.edits.usda`, a hold layer `model.quarantine.usda` (not composed), `model.partmap.json`, `model.report.json` and `model.backups/NNN/` ([design/layers.md](../design/layers.md)).
2. Matched occurrences keep their prim path. Paths of unmatched occurrences are retired and never reused.
3. Rules in order: uuid → exact → unique_name → renamed. Explicit IDs win; an occurrence whose ID is gone is not matched by weaker evidence. Sibling order is never evidence ([design/identity-matching.md](../design/identity-matching.md)).
4. Edits on ambiguous or removed occurrences are **moved** to the hold layer with the reason and candidates.
5. Before a re-import, user-owned files are backed up; `--dry-run` shows the plan only.
6. The one-shot `cad2usd INPUT -o OUT` (v0.1) stays; re-import is `cad2usd update`.

## Consequences
- Without IDs, a moved member of a same-name group is held (over-hold 1 of 7 in the `gearbox` pair). Deliberate: hold rather than mis-inherit.
- A part moved to another parent is removed + added; its edits are held.
- Blender's default USD import does not show materials bound on instance prims; see [ADR 0006](0006-instancing-and-blender-materials.md).

## Verification
- `tests/test_reimport.py`: zero mis-inheritance and no unreported loss on every revision pair, every maintainable edit kept with explicit IDs, dry run writes nothing, backups, retired paths not reused, the walkthrough guide reproduced.
- [evaluation/results.md](../evaluation/results.md) (`pixi run eval`; CI checks it is current).
- Checked in Blender 5.3.0 ([walkthrough](../guides/reimport-walkthrough.md)).
