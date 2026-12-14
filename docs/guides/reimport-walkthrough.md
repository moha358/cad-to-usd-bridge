# Walkthrough: edits survive a STEP revision (checked in Blender)

This is the reproducible procedure behind the v0.2 claim "production edits survive re-import, and
are never attached to the wrong part". Everything uses files in this repository.

- Pair: [`testdata/pairs/delete_middle`](../../testdata/pairs/) — Rev B deletes the **second of four
  same-name bolts**. This is the case where prim paths built from "name + order" shift onto other bolts.
- Edits: a material assignment per bolt, written by hand into the production layer
  ([`files/edits-example.usda`](files/edits-example.usda)).
- DCC: Blender, used as a viewer of the composed stage.

## 1. First import (Rev A)

```sh
pixi run cad2usd update testdata/pairs/delete_middle/revA.step -p out/demo/model.usda
```

This creates the project next to `model.usda` (layout: [design/layers.md](../design/layers.md)):

```
out/demo/model.usda             root layer: subLayers = [model.edits.usda, model.geom.usda]
out/demo/model.edits.usda       production layer, yours (empty after the first import)
out/demo/model.geom.usda        generated layer, rewritten on every import
out/demo/model.partmap.json     prim path <-> STEP occurrence signals
out/demo/model.report.json
```

The four bolts are
`/Gearbox/Bolt`, `/Gearbox/Bolt_1`, `/Gearbox/Bolt_2`, `/Gearbox/Bolt_3` at (x, y) = (30, 20), (30, −20),
(−30, 20), (−30, −20) mm.

## 2. Make production edits

Author edits **only in `model.edits.usda`** — in a DCC that can target a sublayer (Houdini Solaris,
Maya USD, Omniverse, `usdview` + Python), or by hand. Here, by hand:

```sh
cp docs/guides/files/edits-example.usda out/demo/model.edits.usda
```

It defines four materials under `/Gearbox/UserLooks` and binds Red / Yellow / Blue / Green to the four
bolts with `over` prims.

## 3. Check in the DCC (Rev A)

Open `out/demo/model.usda` in Blender (File → Import → Universal Scene Description, default options), or headless:

```sh
blender --background --factory-startup --python scripts/blender_check.py -- out/demo/model.usda
```

```
MESH Mesh.005 at (-30, -20, 25) mm  material=Green
MESH Mesh.004 at (-30, 20, 25) mm  material=Blue
MESH Mesh.003 at (30, -20, 25) mm  material=Yellow
MESH Mesh.002 at (30, 20, 25) mm  material=Red
...
```

## 4. Preview the re-import (dry run), then re-import Rev B

```sh
pixi run cad2usd update testdata/pairs/delete_middle/revB.step -p out/demo/model.usda --dry-run
```

```
reimport of revB.step (previous: revA.step, revision 1) -- DRY RUN, nothing written
  matched 8 (exact 7, root 1), added 0, removed 1, ambiguous 0
  edits to quarantine: 1, kept edits on changed parts to review: 0
  - removed   /Gearbox/Bolt_1  [no candidate in the new revision]
  ! hold edits of /Gearbox/Bolt_1 (removed): material:binding
```

Nothing is written. Run it again without `--dry-run` to apply; the previous production layer and part map
are copied to `out/demo/model.backups/001/` first.

## 5. Check in the DCC (Rev B)

```
MESH Mesh.004 at (-30, -20, 25) mm  material=Green
MESH Mesh.003 at (-30, 20, 25) mm  material=Blue
MESH Mesh.002 at (30, 20, 25) mm  material=Red
...
```

Every remaining bolt keeps its own material. The deleted bolt's edit is not attached to anything; it was
**moved** to `out/demo/model.quarantine.usda` (not composed into the model) with the reason:

```usda
over "Bolt_1" (
    customData = { dictionary cadBridgeQuarantine = { string status = "removed"  string reason = "no candidate in the new revision" ... } }
)
{
    rel material:binding = </Gearbox/UserLooks/Yellow>
}
```

`/Gearbox/Bolt_1` is retired: later imports never give that path to another part.

For comparison, a path-based re-import (the v0.1 one-shot output, edits addressed by `Bolt_1`, `Bolt_2`…)
puts Yellow and Blue on the wrong bolts and drops Green without a report — see the
[README demo](../../README.md) and [evaluation results](../evaluation/results.md).

## Result of this check

| Date | Blender | OS | Result |
|---|---|---|---|
| 2026-12-13 | 5.3.0 (headless, `scripts/blender_check.py`) | macOS (Apple Silicon) | Steps 3 and 5 as shown: materials on the expected bolts before and after re-import; deleted bolt's edit held. First run with `--no-instancing` and *Scene Instancing* off; re-run with default output and default import options after ADR 0006 |
| 2026-12-13 | 5.3.0 (headless) | macOS (Apple Silicon) | Transform and visibility edits (not part of the steps above): `gearbox_uuid` pair, an offset op after `xformOp:transform` on `Bearing_1` (moved by the CAD in Rev B) and `visibility = invisible` on `Housing`, re-imported to Rev B. `Bearing_1` is at the Rev B CAD placement plus the offset, as in USD. `Housing` is not imported with the default *Visible Primitives Only*; with that option off it is imported and shown (Blender does not map USD visibility to its hide flags) |

The same steps without the DCC run in CI as `tests/test_reimport.py::test_walkthrough_guide`.

## Notes
- **Blender and shared parts.** Only parts whose STEP definition is shared by several occurrences are
  instanceable ([ADR 0006](../adr/0006-instancing-and-blender-materials.md)); the bolts in this pair are
  separate definitions, so everything shows. For shared parts, Blender 5.3's default import (*Scene
  Instancing* on) shows **no material**, neither the CAD colour nor your edit: materials are bound per
  occurrence, and Blender's collection instances cannot have per-instance materials. Use `--no-instancing`,
  or turn *Scene Instancing* off (`scripts/blender_check.py ... --no-scene-instancing`). Observed on 5.3.0 only.
- Blender is used as a viewer here. Its USD export writes a new file, not an override layer, so it is not
  a way to author `model.edits.usda`.
- Not yet checked in Houdini, Maya, Omniverse or `usdview` (untested).
