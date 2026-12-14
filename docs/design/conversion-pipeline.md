# Design: conversion pipeline (v0.1)

Status: **Implemented in v0.1** (`src/cad_to_usd_bridge/`). Output layout decision: [ADR 0004](../adr/0004-usd-output-layout.md) (Accepted).

```
STEP ──geometric-ir (OCCT XDE)──▶ scene model ──BRepMesh──▶ meshes ──pxr──▶ USD layer + report.json
     step_reader.py           tessellate.py          usd_writer.py      convert.py
```

## 1. Read (`step_reader.py`)
Since [ADR 0008](../adr/0008-read-and-match-through-geometric-ir.md) the reading is done by [geometric-ir](https://github.com/moha358/geometric-ir)'s OCCT adapter, which returns an IR document plus each definition's shape; `step_reader.py` turns that into the model below. The rules are unchanged:
- `STEPCAFControl_Reader` with names and colours on, into an XDE document whose **length unit is set to 1 mm** before transfer. OCCT converts files in other units (metres, inches) while reading. Tested with a metre-unit variant of `plate.step`.
- The XDE tree becomes a small model:
  - `Definition`: a shape referenced by one or more occurrences (STEP product with geometry). Key = IR `definition_id` (unique within one read; **not** stable across revisions). Carries the shape fingerprint used in matching.
  - `Node`: an occurrence. Assemblies have children; parts point to a `Definition`. Transform = component location relative to the parent (4×4, mm).
- Colours: occurrence-level colour if the file has one, otherwise the definition's. OCCT returns **linear RGB** (it converts STEP's sRGB values); USD wants linear, so values pass through unchanged.
- One free assembly → it becomes the root. A single part, or several free shapes → wrapped in a root named after the file.

## 2. Tessellate (`tessellate.py`)
- `BRepMesh_IncrementalMesh(shape, linear, relative=False, angular, parallel=True)`, once per **definition** (instances reuse it).
- Defaults: linear deflection **0.1 mm** (absolute), angular deflection **0.5 rad**. Both on the CLI.
- Each B-Rep face is a separate vertex patch (no welding across faces), so CAD edges stay sharp. Normals come from the surface (`BRepLib_ToolTriangulatedShape::ComputeNormals`); reversed faces flip normal and winding.
- Faces that produce no triangulation are counted and reported as warnings.

## 3. Write USD (`usd_writer.py`)
Layout (ADR 0004):

```
/<Root>                     Xform, defaultPrim, kind=assembly, cadBridge:sourceFile, cadBridge:irDocument, cadBridge:irSha256, cadBridge:irOccurrence
    /Prototypes             class Scope (abstract, not rendered)
        /<Def>              Xform, cadBridge:definitionName, cadBridge:irDefinition
            /Mesh           Mesh: points (mm, definition coordinates), normals (vertex), subdivisionScheme=none, primvars:cadBridge:irFace (uniform int: IR face index per triangle)
    /Looks                  Scope: one UsdPreviewSurface Material per distinct colour
    /<Occurrence>           Xform, xformOp:transform (always, identity included; ADR 0007), cadBridge:sourceName, cadBridge:irOccurrence
        (part)              references </Root/Prototypes/<Def>>, instanceable if the definition is shared (ADR 0006), material:binding, primvars:displayColor
        (assembly)          children occurrences
```

- Stage metadata: `metersPerUnit = 0.001`, `upAxis = Z` (CAD convention). `--up-axis Y` sets `upAxis = Y` **and** rotates the root −90° about X, so the model is upright in Y-up tools (metadata alone does not move geometry).
- Prim names: the source name (NFC-normalised) with each character that cannot appear in a prim name replaced by `_`, and a leading `_` if the name cannot start as it is. Non-ASCII letters are kept (`球体` stays `球体`; USD 24.03+ allows UTF-8 prim names); for ASCII names this equals `Tf.MakeValidIdentifier`. Duplicate siblings get `_1`, `_2`… in file order. **Not stable across revisions** in the one-shot conversion; `cad2usd update` assigns names through matching and keeps them ([identity-matching.md](identity-matching.md)).
- Material and displayColor live on the **occurrence**, not inside the prototype: they can differ per occurrence and can be overridden per occurrence from a stronger layer ([layers.md](layers.md)).
- Output is deterministic: same input and settings → byte-identical `.usda` and `.ir.json` (tested).
- **Links to geometric-ir** ([ADR 0010](../adr/0010-link-usd-to-geometric-ir.md)): the IR document of the same read is written next to the USD (`<output>.ir.json`; `model.ir.json` in a project). `cadBridge:ir*` attributes give each prim its IR id, and `primvars:cadBridge:irFace` gives each triangle its B-Rep face, so a geometric-ir result on a definition or face can be found in the USD (`cad2usd locate`). The ids belong to that document only; they are rewritten on every import.

## 4. Report (`<output>.report.json`)
Settings, units, source provenance (file SHA-256, the file's length unit, extractor and OCCT versions), the IR document written (`ir`: file name and SHA-256), counts (part occurrences, assemblies, definitions, triangles), per-part records (prim path, source name, XDE label, prototype, colour) and per-definition approximation figures (triangles, OCCT-reported max deflection, B-Rep vs mesh area), warnings, timing. The per-part records are the v0.1 part map; they are not yet revision-stable.

## 5. Checks (CI: `pixi run test`)
Expected values come from `testdata/assets/manifest.json` and `testdata/pair_v0`, not from the converter.

| Check | How |
|---|---|
| USD reload | `Usd.Stage.Open` on `.usda` and `.usdc` output |
| Units | `metersPerUnit`; part bounding boxes in mm; metre-unit STEP comes out ×1000 |
| Up axis | `Z` default; `Y` swaps the bounding box axes |
| Hierarchy | occurrence names under the root = manifest |
| Placement | world translation of each occurrence = manifest |
| Instancing | the 4 bolts are instances of one prototype; `--no-instancing` turns it off |
| Colour | displayColor and material diffuse = linearised STEP colour |
| Shape approximation | per definition, mesh read back from USD vs B-Rep: every triangle centroid within the linear deflection of the surface; area and enclosed volume within 1 % (volume also checks outward winding) |
| Reproducibility | two runs → identical bytes |

The tests were checked to fail when winding or placement is deliberately broken.
