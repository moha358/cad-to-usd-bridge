# Known limitations (v0.2 development)

Two ways to convert:
- `cad2usd INPUT -o OUT` — one-shot conversion (v0.1). No edit retention.
- `cad2usd update INPUT -p MODEL.usda` — layered project with re-import and edit retention (v0.2).

## Re-import and edit retention (`cad2usd update`)
- **Measured only on generated revision pairs**: 9 made with CadQuery ([results](evaluation/results.md)) and 6 exported by FreeCAD 26.3 from documents edited by a script ([results](evaluation/results-freecad.md)). Both write STEP through OCCT. Revisions from commercial CAD systems, their naming and real AP242 UUIDs are untested; FreeCAD writes no occurrence UUIDs.
- "No mis-inheritance" is a result on that finite test set, not a general guarantee.
- Without persistent IDs, a member of a same-name group that **moved** is held, not kept (over-hold). The same applies to one of several identical parts with unique numbered names (FreeCAD's `Bolt001`, `Bolt002`, …), because a CAD system may give a new part a deleted part's label. A part moved to another parent is treated as removed + added (its edits are held).
- Matching uses names, shape fingerprints (rounded global properties) and placements; a re-modelled part with the same look may not be recognised (then it is held, not mis-matched).
- Persistent IDs: only AP242 `V4/V5_UUID_ATTRIBUTE` on occurrences (NAUO), read from the file text. Product-level UUIDs and PDM IDs are not used. A NAUO id that is not unique in the file is ignored (warning).
- Edits are retained per occurrence prim. Edits inside instance prototypes, on faces, or on the generated `Prototypes`/`Looks` prims are not tracked.
- Measured edit types: material, visibility and transform offsets, on part occurrences. Attribute edits are carried the same way but unmeasured.
- A transform edit that sets `xformOp:transform` itself (rather than an op after it) freezes the part's CAD placement: later CAD moves of that part are hidden. It is listed for review when the CAD moves the part ([layers.md](design/layers.md#transform-edits)).
- Held edits are restored only where you say (`cad2usd held restore SRC --to DEST`); the tool does not suggest a target beyond the candidates in the report. Backup restore needs the STEP file the backup was made from.
- Settings (`--up-axis`, `--no-instancing`, deflections) are not stored in the project; pass the same ones on every update.
- Only the edits on part occurrences were measured by the evaluation; edits on assemblies follow the same rules but are unmeasured (visibility on an assembly also hides its children).

## Links to geometric-ir (`<output>.ir.json`, `cad2usd locate`)
- IR ids (`occ_*`, `def_*`, face `f<i>`) are those of one read. They are rewritten with the IR document on every import, so propositions written against one revision must be re-targeted after a re-import. Occurrences keep their prim paths through matching, but faces have no identity across revisions (persistent naming is out of scope).
- `primvars:cadBridge:irFace` adds one integer per triangle to every prototype mesh.
- `cad2usd locate` maps a result to the prototype, the part occurrences that place it, and the number of triangles of a face. Results on assemblies, and per-occurrence results, are not mapped.

## Identity and naming (one-shot `cad2usd INPUT -o OUT`)
- Prim names keep non-ASCII letters (e.g. Japanese part names). Reading such files needs USD 24.03 or later (checked: usd-core 26.11, Blender 5.3.0). Projects created before this change keep their earlier ASCII-only paths for parts already imported (matched parts keep their path); only new parts get the new names.
- Prim names are the source names made USD-valid, with `_1`, `_2`… appended to duplicate siblings **in file order**. Deleting or reordering parts in a revised STEP can shift these names onto other parts. Use `cad2usd update` when edits must survive revisions.
- The part records in `*.report.json` use XDE label entries, which are not stable across revisions either.

## Geometry
- Instancing follows **shared definitions in the STEP file** only. Identical parts that the file stores as separate products are not merged.
- Sub-assemblies are expanded per occurrence (only leaf parts are instanced).
- Empty occurrence names (CadQuery writes them for sub-assemblies) are replaced by the product name.
- One mesh per part; faces are not split into subsets, and per-face colours are ignored (only part/occurrence colours are used).
- No UVs, no LODs, no mesh repair. Tessellation is controlled only by linear and angular deflection.
- B-Rep faces that fail to triangulate are skipped and reported as warnings.

## Input and output
- Input: STEP only (read by OCCT 7.9.3 through geometric-ir's adapter). AP242 PMI, metadata properties, layers and validation properties are not converted.
- Units: output is always millimetres (`metersPerUnit = 0.001`).
- Colours are converted to linear RGB (UsdPreviewSurface and `displayColor`); materials are simple colours only.
- Large models are untested (performance is measured only on the small synthetic assets). Reading also builds geometric-ir's B-Rep summary, which made reading the synthetic assets about 2–10× slower (0.1–0.2 s each); its cost on large models is unmeasured.

## Platforms
- Tested in CI on linux-64, linux-aarch64 and macOS arm64 with the locked pixi environment. Windows is untested.
- DCC checks: (1) the maintainer opened a v0.1 output in Blender (2026-12-13; version not recorded): load check only. (2) Re-import walkthrough in Blender 5.3.0 headless on macOS (2026-12-13): materials authored in the edits layer stay on the right parts after re-import ([guide](guides/reimport-walkthrough.md)). (3) Transform offsets and visibility in Blender 5.3.0 after a re-import (2026-12-13): offset applied on top of the moved CAD placement; an invisible part is skipped by the default import and shown if *Visible Primitives Only* is off. Houdini, Maya, Omniverse and usdview are untested.
- **Blender 5.3 and shared parts**: only occurrences of a definition shared in the STEP file are instanceable (ADR 0006). With Blender's default import (*Scene Instancing* on) those shared parts show **no material** (neither CAD colour nor edits): materials are bound per occurrence, which Blender's collection instances do not support. Use `--no-instancing`, or turn *Scene Instancing* off when importing. Parts used once are not affected.
- A third-party STEP file (not public) produced one B-Rep face without triangulation (`1 of 256 faces`); cause not investigated.
- **Solids written directly in an assembly are held when they change.** Their name alone is not accepted as evidence, so editing the shape or position of such a solid holds its edits ([ADR 0011](adr/0011-solids-written-directly-in-an-assembly.md)).
