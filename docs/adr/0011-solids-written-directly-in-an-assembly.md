# ADR 0011: Solids written directly in an assembly are separate parts

- Status: Accepted (2026-12-25)
- Date: 2026-12-25

## Context
A STEP assembly can carry solids in its own shape representation, next to its component occurrences. A commercial export does this with its main parts. Up to geometric-ir 0.1.2 they were read as one compound part, so deleting one of them reported the whole compound as removed and added.

## Options considered
1. Pin geometric-ir 0.1.3, which reads each such solid as a part ([its ADR 0009](https://github.com/moha358/geometric-ir/blob/main/docs/adr/0009-assembly-level-solids-as-parts.md)), and store the occurrence's `origin` in the part map.
2. Stay on 0.1.2 and keep the compound.

## Decision
**Option 1.**
- The part map stores `origin` only when it is `assembly_geometry`. It is needed because the previous revision is rebuilt from the part map, and the matching rules depend on it.
- The part map version stays 1. Maps written earlier have no `origin` and are read as `component`.

## Consequences
- Each such solid is its own prim and can hold its own edits.
- A solid of this kind whose shape or position changed is held, even when its name is unique.
- A project imported earlier holds the compound: its first re-import reports the compound as removed (its edits are quarantined) and the solids as added.
- A part map that records `assembly_geometry` cannot be read by earlier versions of this tool.
- Files without such solids give the same part maps as before. Their IR documents have `schema_version` `"0.2"` and an `origin` on each occurrence.

## Verification (tests and research the decision rests on)
- `pixi run test` and `pixi run eval`: see the results committed with this change.
- `tests/test_reimport.py`: the part map records `origin` only for assembly geometry, and a moved solid of that kind is not matched by its name.
- Re-import of a synthetic STEP file with solids in its root assembly (generator in geometric-ir `tests/assembly_solids.py`), run by hand, not in this repository's CI: the unchanged solid is `exact`, the reshaped one is held.
