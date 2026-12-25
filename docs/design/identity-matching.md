# Design: part identity and matching (v1, v0.2)

Status: **implemented**. The rules run in [geometric-ir](https://github.com/moha358/geometric-ir) (`geometric_ir.matching`); `src/cad_to_usd_bridge/matching.py` rebuilds the previous import from the part map for it, and `project.py` assigns prim paths ([ADR 0008](../adr/0008-read-and-match-through-geometric-ir.md)). Replaces Draft v0
(hypotheses before implementation). Measured on synthetic pairs only: [evaluation/results.md](../evaluation/results.md).

## Problem
When a revised STEP file is re-imported, decide for each occurrence of the previous import which occurrence
of the new file is the same physical part, so that production edits (USD overrides addressed by prim path)
apply **only to the right part**. Prim paths built from "name + order" are not enough: deleting or reordering
same-name siblings shifts the names onto other parts ([observation](../research/usd-convert-cad-observation.md)).

Priority: **no mis-inheritance** (an edit on a different part) over retention. Holding everything is not a
success either ([metrics.md](../evaluation/metrics.md)), so unambiguous cases must be kept.

## Terms
- **Definition**: a part shape (STEP product). **Occurrence**: one placement of a definition or sub-assembly
  (STEP `NEXT_ASSEMBLY_USAGE_OCCURRENCE`, NAUO). Matching is per occurrence.
- **Prim path**: the identity this tool keeps across revisions. A matched occurrence keeps its prim path; an
  unmatched one's path is retired and never reused ([layers.md](layers.md)).

## Signals
| Signal | Source | Notes |
|---|---|---|
| Occurrence UUID | AP242 `V4/V5_UUID_ATTRIBUTE` attached to a NAUO ([research](../research/step-persistent-ids.md)) | Read from the file text (OCCT 7.9 has no class for it) and linked by the NAUO id (must be unique in the file) to the NAUO entities, which OCCT maps to XDE components (`STEPCAFControl_Reader::FindInstance`) |
| Parent | the already-matched parent occurrence | matching is done per parent, top-down; no cross-parent moves |
| Name | NAUO name; if empty, the product name | OCCT falls back to the NAUO *id* for an empty name (CadQuery writes empty names for sub-assemblies); the reader uses the product name instead |
| Shape fingerprint | hash of volume, area, centre of mass, bounding-box size (6 significant digits) and face/edge/vertex counts of the definition, in its own coordinates | "same size and topology counts", not "same part". Assemblies use a constant |
| Placement | 4×4 transform relative to the parent, tolerance 1e-4 (mm / unitless) | |
| Sibling order | — | **never used** |

## Rules
Per parent, in this order; each rule only sees what earlier rules left.

1. **uuid** — if any new sibling has a UUID: an old occurrence matches the new one with the same UUID and kind,
   if that UUID is unique among the new siblings. An old occurrence whose UUID is gone is **removed**; with IDs
   present, weaker signals are not tried for it.
2. **exact** — same kind, name, fingerprint and placement, and the pair is unique both ways.
3. **unique_name** — the name occurs exactly once among all old siblings and once among all new siblings, same
   kind, **and** at least one of fingerprint / placement is unchanged. (Name alone is not enough: a different part
   at a different place under the same name is a replacement.) **Among identical parts** (the fingerprint is
   shared by two or more part siblings, old or new) the placement must be unchanged: CAD systems number
   duplicate labels (`Bolt`, `Bolt001`, …) and FreeCAD gives a new part a deleted part's label
   ([ADR 0009](../adr/0009-unique-names-among-identical-parts.md)). Not used for solids an assembly carries
   itself (below).
4. **renamed** — parts only: same fingerprint and placement, unique both ways, the old name does not occur among
   the new siblings and the new name does not occur among the old siblings.

Leftover old occurrences: **ambiguous** if a new sibling of the same kind has the same name or (parts) the same
fingerprint, otherwise **removed**. Leftover new occurrences are **added**. Descendants of an unmatched
occurrence are removed with it.

**Solids an assembly carries itself** (not components of it) are read as separate parts with `origin`
`assembly_geometry` ([ADR 0011](../adr/0011-solids-written-directly-in-an-assembly.md)). They have no placement of
their own, so an unchanged placement is not evidence: only `exact` and `renamed` match them. Occurrences of
different `origin` are never matched to each other.

| Result | Edits on the old prim path |
|---|---|
| matched | stay (same prim path). Listed for review if the part was renamed, moved or changed shape |
| ambiguous / removed | **moved to the quarantine layer** with the reason and candidates; path retired |
| added | new prim path (never a retired one) |

### Consequences (deliberate)
- A member of a same-name group that **moved** (e.g. one of two `Bearing`s) is ambiguous without IDs, even if a
  human would pair it: name and shape are shared by the group, and the placement changed. Its edits are held
  (over-hold). With UUIDs it is matched.
- The same holds for one of several **identical parts with unique, numbered names** (FreeCAD's `Bolt002` among
  `Bolt`, `Bolt001`, `Bolt003`) that moved: held without IDs (`fc_bolt_moved`). Otherwise a new bolt that got a
  deleted bolt's label would inherit its edits (`fc_bolt_reuse_last`).
- A part replaced by a new part with the same name, shape and place, but a new UUID (`uuid_replaced`), is held:
  with IDs, the ID wins over geometry.
- Sub-assemblies match by name (fingerprint is a constant), so a moved sub-assembly with a unique name keeps its
  path; its children are then matched by their own rules.
- A part moved to another parent is removed + added (its edits are held).

## Not covered
- Faces and edges (topological naming) — out of scope ([scope.md](../scope.md)).
- Fingerprint normalisation beyond rounding: a re-modelled but identical-looking part may get a different
  fingerprint (then it is matched by name/place or held, never mis-matched by fingerprint alone).
- PDM IDs and product-level UUIDs; UUIDs in real CAD exports (only synthetic files with UUIDs were tested).
- Scoring / tie-breaking between candidates: there is none; anything not decided by the rules above is held.
