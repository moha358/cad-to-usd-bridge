# ADR 0009: FreeCAD revision pairs, and a unique name is not enough among identical parts

- Status: Accepted (2026-12-15)
- Date: 2026-12-15

## Context
All edit-retention measurements used CadQuery-generated pairs. Revisions from real CAD systems are the most important missing evidence. FreeCAD 26.3 can be scripted headless (`freecadcmd`). A script can build a document, export it, save it, reopen it, edit it and export again, as a user would. The CAD system's own behaviour then shows up in the files:
- **Numbered labels.** Duplicate labels are numbered (`Bolt`, `Bolt001`, …), and a new object continues from the highest suffix still in use.
- **Shared definitions.** `App::Link`s are exported as shared definitions.
- **No UUIDs.** No AP242 occurrence UUIDs are written, even with the AP242 schema.

Evaluated with the matching of v0.3 (geometric-ir 0.1.1), one of six FreeCAD pairs mis-inherited edits. In `fc_bolt_reuse_last`, the last bolt `Bolt003` is deleted and a bolt is added in another hole. FreeCAD labels the new bolt `Bolt003`. The name was unique on both sides and the shape unchanged, so rule 3 (`unique_name`) matched it to the deleted bolt.

## Options considered
1. Change rule 3 in geometric-ir: among identical parts (a fingerprint shared by two or more part siblings), require an unchanged placement. Pin the release that has it.
2. Keep the rule and document the case.
3. Handle FreeCAD's numbering in this project (strip suffixes). This is specific to one CAD system and cannot be told apart from names that end in digits.

## Decision
- **Option 1**, decided in geometric-ir [ADR 0007](https://github.com/moha358/geometric-ir/blob/main/docs/adr/0007-unique-names-among-identical-parts.md) and released as geometric-ir 0.1.2, which `pixi.toml` now pins.
- The FreeCAD pairs, together with their generator `scripts/gen_freecad_pairs.py`, are part of the test data (`testdata/freecad_pairs/`).
  - They are evaluated by `pixi run eval` into their own results file, `docs/evaluation/results-freecad.{md,json}`, so the CadQuery figures stay comparable.
  - CI checks them on every push. `tests/test_reimport.py` requires zero mis-inheritance on them.
  - FreeCAD itself is not part of the pixi environment. The pairs are committed, and regenerating them needs a FreeCAD installation.

## Consequences
- The FreeCAD pairs show 0 mis-inherited, 61/62 kept, and 1 over-held: in `fc_bolt_moved`, one of four identical bolts really moved and is now held.
- The CadQuery pairs are unchanged: `results.md` and `results.json` are byte-identical.
- Without UUIDs, a moved member of a set of identical, uniquely numbered parts is held. AP242 occurrence UUIDs are the way to keep such edits.
- The FreeCAD pairs still come from an OCCT-based exporter. Commercial CAD systems remain untested.

## Verification (tests and research the decision rests on)
- `pixi run test`: 73 passed, including three FreeCAD tests: no mis-inheritance, the reused label is held, the moved bolt is the measured over-hold. `pixi run eval -- --check`: up to date. The README figures for both sets are checked.
- Before/after on all 15 pairs: only `fc_bolt_reuse_last` (mis-inherited → held correctly) and `fc_bolt_moved` (kept → over-held) change.
- `scripts/gen_freecad_pairs.py` produces identical files when run twice. The header timestamp is fixed.
