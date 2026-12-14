# cad-to-usd-bridge

Convert STEP assemblies to OpenUSD so that **production-side edits survive design revisions**.
[日本語の概要](README.ja.md)

![A STEP revision deletes the second of four same-name bolts. Edits re-applied by prim path land on the wrong bolts; cad2usd update keeps each edit on its own bolt and holds the deleted bolt's edit.](docs/media/reimport-demo.gif)

*Rev A has a colour edit on each bolt; Rev B deletes the 2nd bolt. Re-applying edits by order-based prim path puts them on the wrong bolts; `cad2usd update` keeps each on its own bolt and holds the deleted bolt's edit for review. Reproduce: `pixi run demo`.*

> Status: **v0.2 in development** — layered re-import with edit retention works on the synthetic revision pairs in this repository: **0 mis-inherited edits, 46/47 edits kept, 13/13 with explicit IDs** ([results](docs/evaluation/results.md)). On six revision pairs exported by FreeCAD: **0 mis-inherited, 61/62 kept, 1 over-held** ([results](docs/evaluation/results-freecad.md)). Not yet tested on revisions from commercial CAD systems. See [known limitations](docs/known-limitations.md).

## Motivation
Many CAD-to-USD converters exist. The goal here is not conversion itself but safe re-import:
when a revised STEP is re-imported, edits made in a DCC (materials, visibility, placement, attributes)
are kept per part when the correspondence is certain, and **quarantined and reported — never wrongly inherited —** when it is not.

## Quick Start
Requirements: [pixi](https://pixi.sh) and git. Tested on Linux (x86_64, aarch64) and macOS (Apple Silicon); Windows is untested.

```sh
git clone https://github.com/moha358/cad-to-usd-bridge.git
cd cad-to-usd-bridge
pixi install
pixi run convert testdata/assets/small_assembly.step -o out/small_assembly.usda
```

This writes `out/small_assembly.usda` and `out/small_assembly.report.json`, and prints:

```
wrote out/small_assembly.usda: 7 part occurrences, 4 definitions, 2320 triangles
```

Open the result in any USD viewer (e.g. `usdview`, which is not included). Other sample files are in [testdata/](testdata/README.md).

## Re-import with edit retention
`cad2usd update` keeps a layered project: a generated layer the tool rewrites, and a production layer that is
yours. On re-import, occurrences are matched to the previous revision; matched parts keep their prim path (so
your edits keep applying), and edits on parts that cannot be identified with certainty are **moved to a
quarantine layer and reported — never attached to another part.**

```sh
pixi run cad2usd update testdata/pairs/delete_middle/revA.step -p out/demo/model.usda
cp docs/guides/files/edits-example.usda out/demo/model.edits.usda     # stand-in for edits made in a DCC
pixi run cad2usd update testdata/pairs/delete_middle/revB.step -p out/demo/model.usda --dry-run
```

The last command prints the plan and writes nothing:

```
reimport of revB.step (previous: revA.step, revision 1) -- DRY RUN, nothing written
  matched 8 (exact 7, root 1), added 0, removed 1, ambiguous 0
  edits to quarantine: 1, kept edits on changed parts to review: 0
  - removed   /Gearbox/Bolt_1  [no candidate in the new revision]
  ! hold edits of /Gearbox/Bolt_1 (removed): material:binding
```

Run it without `--dry-run` to apply (the previous production layer is backed up to `out/demo/model.backups/001/`).
Open `out/demo/model.usda`; edit only `out/demo/model.edits.usda`. (Blender: see the guide's note on instancing.)

Held edits are not applied until you decide: `cad2usd held` lists them, `cad2usd held restore SRC --to DEST`
puts one on the part you name (merging with edits already there), `cad2usd held drop SRC` discards it.
`cad2usd backups restore NNN --step FILE` undoes a re-import. For placement edits, add an op after the
generated `xformOp:transform` so CAD moves keep applying ([layers.md](docs/design/layers.md#transform-edits)).

- Step-by-step, with the check in Blender: [docs/guides/reimport-walkthrough.md](docs/guides/reimport-walkthrough.md)
- Files and ownership: [docs/design/layers.md](docs/design/layers.md) · matching rules: [docs/design/identity-matching.md](docs/design/identity-matching.md)
- Persistent IDs: AP242 occurrence UUIDs (`V5_UUID_ATTRIBUTE`) are used when present and take precedence.

### Options
```
pixi run cad2usd update INPUT.step -p MODEL.usda [--dry-run] [--verbose] [mesh options below]
pixi run cad2usd held [restore SRC --to DEST [--overwrite] | drop SRC] [--dry-run] -p MODEL.usda
pixi run cad2usd backups [restore NAME --step FILE [--force]] -p MODEL.usda
pixi run convert INPUT.step -o OUTPUT.usda|.usdc
    --linear-deflection MM    max chordal deviation of the mesh, mm (default 0.1)
    --angular-deflection RAD  max angle between adjacent mesh segments (default 0.5)
    --up-axis Z|Y             Z keeps CAD coordinates (default); Y rotates the model upright for Y-up tools
    --no-instancing           do not make shared parts instanceable
    --report PATH             report JSON path (default: <output>.report.json)
```

### What you get
- Units in millimetres (`metersPerUnit = 0.001`), `upAxis = Z` unless `--up-axis Y`.
- The STEP assembly hierarchy, part names and placements.
- One mesh per part definition under `/<Root>/Prototypes`; occurrences reference it, and are instanceable when the STEP file shares the definition between several occurrences.
- Part colours as `UsdPreviewSurface` materials and `displayColor`, bound per occurrence.
- A JSON report with counts, per-part prim paths and per-part approximation figures.
- A [geometric-ir](https://github.com/moha358/geometric-ir) document of what was read (`<output>.ir.json`), linked from the USD prims (see below).

Layout and rationale: [docs/design/conversion-pipeline.md](docs/design/conversion-pipeline.md), [ADR 0004](docs/adr/0004-usd-output-layout.md).

## Geometric checks on the converted model
Every conversion and import writes the [geometric-ir](https://github.com/moha358/geometric-ir) document of the STEP file next to the USD.
It holds the assembly, the exact analytic faces of each part, and how each face was meshed. Every prim carries its IR id, and every
triangle its B-Rep face ([ADR 0010](docs/adr/0010-link-usd-to-geometric-ir.md)). So geometry checks run on the IR, without a CAD kernel,
and their results point back to prims and triangles:

```sh
pixi run cad2usd update testdata/assets/small_assembly.step -p out/m/model.usda
pixi run geometric-ir analyse out/m/model.ir.json -o out/m/checked.ir.json   # infer parallel / coaxial / ... faces
# add propositions to "assertions" in out/m/checked.ir.json (geometric-ir verification contract), then:
pixi run geometric-ir check out/m/checked.ir.json -o out/m/report.json
pixi run cad2usd locate out/m/model.usda out/m/checked.ir.json out/m/report.json
```

`cad2usd locate` refuses a report whose document does not describe that USD. Face and definition ids are valid for one import
only, so propositions written for one revision have to be re-targeted after a re-import.

## Tests and evaluation
```sh
pixi run test    # conversion and re-import tests, incl. 0 mis-inheritance on every revision pair
pixi run eval    # edit-retention evaluation -> docs/evaluation/results.md
pixi run smoke   # environment check
```
All run in CI on linux-64, linux-aarch64 and macOS arm64, together with the README commands above (CI also checks that
`docs/evaluation/results.md` matches a fresh run). Expected values come from the synthetic test data's ground truth
([testdata/](testdata/README.md)); metrics are defined in [docs/evaluation/metrics.md](docs/evaluation/metrics.md).

## Roadmap
[ROADMAP.md](ROADMAP.md) · scope and non-goals: [docs/scope.md](docs/scope.md)

## Docs
Index: [docs/README.md](docs/README.md)

## License
Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)). Third-party dependencies (OCCT, OCP, CadQuery, OpenUSD, and [geometric-ir](https://github.com/moha358/geometric-ir) for STEP reading and occurrence matching) are installed by pixi and not redistributed; see [ADR 0002](docs/adr/0002-code-license.md).
