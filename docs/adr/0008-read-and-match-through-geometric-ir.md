# ADR 0008: Read STEP and match occurrences through geometric-ir

- Status: Accepted (2026-12-15)
- Date: 2026-12-15

## Context
[geometric-ir](https://github.com/moha358/geometric-ir) is a producer-independent geometric intermediate representation extracted from this project. Its STEP adapter and its occurrence matching started as copies of this project's `step_reader.py`, `fingerprint.py` and `matching.py`. On the nine generated revision pairs, its matching decisions were checked to be identical to this project's, recorded at commit `ff8ad87`. geometric-ir v0.1 is public and tagged, so the plan in its [ADR 0004](https://github.com/moha358/geometric-ir/blob/main/docs/adr/0004-staged-integration-with-cad-to-usd-bridge.md) can go ahead: this project consumes geometric-ir instead of keeping its own copies.

Two things this project needs were not in geometric-ir v0.1.0:
- **The exact shapes.** The IR holds no mesh buffers and no B-Rep geometry. This project meshes each part definition for USD itself.
- **Matching against a part map.** The previous import is kept as `model.partmap.json` records, not as an IR document, and existing projects must keep re-importing.

## Options considered
1. **Read through geometric-ir, and match the part map through geometric-ir.** geometric-ir adds `read_step_with_shapes` (the IR document plus each definition's OCCT shape) and `match_occurrences` (matching on two occurrence trees with fingerprints, instead of two documents). This project rebuilds the old tree from part map records, using prim paths as occurrence ids. The part map format does not change.
2. Store the IR document of each import (`model.ir.json`) and match document against document. This changes the project layout, and projects made by v0.2 would need a migration.
3. Use geometric-ir for matching only and keep this project's own reader. The duplication stays, and two readers would have to agree on every name, placement and UUID.

## Decision
**Option 1.**
- `step_reader.read_step` calls `geometric_ir.adapters.occt.read_step_with_shapes` without tessellation, and turns the document into the scene tree the USD writer uses. Part definitions are keyed by IR `definition_id`. Each one carries its shape fingerprint from the IR. `fingerprint.py` is removed.
- `matching.match` rebuilds the previous import from part map records and calls `geometric_ir.matching.match_occurrences`. `project.update` then gives each new occurrence its prim path. A matched occurrence keeps its old path. An added one gets a new path, chosen by the same rules as before: reserved names, retired paths and existing edits are never reused. Quarantine and retirement are unchanged.
- The conversion and re-import reports gain a `provenance` block, as geometric-ir records it: source file, SHA-256, format, the file's length unit, and the extractor (name, version, OCCT version).
- geometric-ir is pinned to a release tag in `pixi.toml` (v0.1.1; the lock file records its commit) and installed by pixi like the other dependencies.

## Consequences
- **One implementation.** The STEP reading rules (XDE, NAUO names, AP242 occurrence UUIDs) and the matching rules live in geometric-ir and are tested there. A fix there reaches this project when the pin is updated.
- **Existing projects keep working.** The part map format and the shape fingerprint are unchanged, so a project imported by v0.2 re-imports as before.
- **Report wording.** The `reason` of unmatched occurrences changes from "… in the new file" to "… in the new revision", for example "no candidate in the new revision". The statuses, rules, candidates and paths are unchanged. The sample output in the README and in the re-import walkthrough is updated to match. CI checks the README sample.
- **Unit warning.** A warning is added when a file's length unit is not a single known unit. Conversion to millimetres is unchanged.
- **Slower reading.** geometric-ir also builds its B-Rep summary: mass properties, topology counts, and analytic face parameters. On the synthetic assets, reading takes about 0.1–0.2 s instead of 0.01–0.08 s. On large real models the cost is unmeasured.

## Verification (tests and research the decision rests on)
- `pixi run test`: 70 passed. `pixi run eval -- --check`: results unchanged (zero mis-inherited edits, retention as before).
- Each of the nine revision pairs was imported (Rev A) and re-imported (Rev B) by `main` and by this change, and the outputs were compared. Rev B was also converted on its own. Generated USD layers, part maps and import reports are byte-identical. Re-import reports differ only in the `reason` wording above. Conversion reports differ only in timing (and, after this change, the new `provenance` block).
- Matching unit tests (`tests/test_reimport.py`) go through the part map → occurrence tree conversion: prim paths as old ids, fingerprints and UUIDs carried over. The rule-level tests live in geometric-ir.
