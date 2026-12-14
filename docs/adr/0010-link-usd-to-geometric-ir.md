# ADR 0010: Write the geometric-ir document with the USD and link prims to it

- Status: Accepted (2026-12-15)
- Date: 2026-12-15

## Context
Since ADR 0008 this project reads STEP files through geometric-ir and matches occurrences with it. It then discarded the IR document, and nothing in the USD said which IR occurrence, definition or face a prim or triangle came from.

geometric-ir can analyse a document and check propositions on it without a CAD kernel: face relations, and numerical checks with evidence-typed reports. That is not usable on a converted model unless the document of the same read is kept and the USD can be traced back to it. geometric-ir's purpose is to keep this correspondence between CAD B-Rep, OpenUSD and checkers.

## Options considered
1. **Write the IR document next to the USD on every import, and author IR ids on the generated prims.** These are the occurrence ids, definition ids, and a per-triangle face index primvar. The root records the document's file name and SHA-256.
2. Store the correspondence only in the part map or the report. The USD then stays unaware of it, and DCC tools or scripts working on the stage cannot see it.
3. Write the IR ids into the edits layer. That layer is user-owned, and the ids change on every import.

## Decision
**Option 1.**
- **The document.** `cad2usd INPUT -o OUT.usda` writes `OUT.ir.json`, and `cad2usd update` writes `model.ir.json`, rewritten on every import like the generated layer (not on `--dry-run`). The document is validated before writing.
  - The meshes in the USD are described by it. geometric-ir meshes each definition with the converter's tessellation settings and records the result face by face. The converter then reads the same triangulation, which OCCT keeps on the shape.
- **The links** are written in the generated layer:
  - root: `cadBridge:irDocument` and `cadBridge:irSha256`;
  - occurrences (root included): `cadBridge:irOccurrence`;
  - prototypes: `cadBridge:irDefinition`;
  - meshes: `primvars:cadBridge:irFace`, a uniform int per triangle, giving the B-Rep face index of geometric-ir's face id `f<i>`.
- **The reports** gain `ir` (file name, SHA-256).
- **`cad2usd locate USD IR REPORT`** maps each result of a geometric-ir verification report to prims and triangles. `IR` is the document with propositions added, and `REPORT` is the output of `geometric-ir check` on it. The command refuses the mapping unless all three hold:
  - the linked document still has the recorded SHA-256;
  - the checked document's `observed` section equals the linked one's;
  - the report names the checked document's SHA-256.

## Consequences
- The meshes are unchanged. A USD written before and after this change differs only by the added attributes and primvars; this was checked on three inputs, including a FreeCAD file. Decisions, part maps and evaluation results are unchanged.
- A project has one more tool-owned file (`model.ir.json`). It is not backed up: it is regenerated from the STEP file on every import, like the generated layer.
- IR ids belong to one read. Propositions are written against one document, and after a re-import they must be re-targeted. Faces have no identity across revisions; persistent naming is out of scope.
- `primvars:cadBridge:irFace` adds one integer per triangle.

## Verification (tests and research the decision rests on)
`tests/test_ir_links.py` checks:
- The document is valid and its SHA-256 is recorded in the USD and the report.
- Every occurrence prim has its IR occurrence's name and placement.
- Every prototype mesh has exactly the triangles the IR counts, face by face.
- A faces-parallel and a planar-distance proposition on the plate of `small_assembly` are located on its prototype, its occurrence and its face triangles.
- Locating refuses a different document, a report of another document, and a linked document that changed.
- After a re-import, the links point to the new document.
- The `cad2usd locate` CLI works.
- The determinism test covers `.ir.json`.

`pixi run test`: 79 passed. `pixi run eval -- --check`: unchanged.
