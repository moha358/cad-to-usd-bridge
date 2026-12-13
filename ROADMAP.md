# Roadmap

Milestones are defined by completion criteria, not dates. Scope and non-goals: [docs/scope.md](docs/scope.md).

## Done
**v0.1 — basic STEP → USD conversion**
Hierarchy, names, placements, colours, units and up axis, tessellation settings, prototypes with instancing.
Checked in CI by reading the USD back (hierarchy, placements, units, approximation error).
[Design](docs/design/conversion-pipeline.md) · [ADR 0004](docs/adr/0004-usd-output-layout.md)

**v0.2 (in development) — layered re-import with edit retention**
Generated and production layers, matching of part occurrences across revisions, quarantine of edits that cannot
be placed safely, backups and dry run. Generated revision pairs with ground truth.
Criteria met: zero mis-inherited edits on the generated pairs in CI; every maintainable edit kept with explicit
IDs; retention, holds and over-hold rate reported; README demo; walkthrough checked in a DCC (Blender).
Since: material, visibility and transform edits measured separately; transform offsets keep CAD moves
applying; commands to list, restore, merge and drop held edits and to restore backups
([ADR 0007](docs/adr/0007-transform-edits-and-held-edit-tools.md)).
[Results](docs/evaluation/results.md) · [Layers](docs/design/layers.md) · [Matching](docs/design/identity-matching.md) · [ADR 0005](docs/adr/0005-reimport-layering-and-matching.md)

## Next
- **Real CAD revisions.** All measurements so far use synthetic pairs. Revision pairs exported from real CAD
  systems (with and without AP242 UUIDs) are the most important missing evidence. Contributions of shareable
  pairs are welcome.
- **More edit types.** Material, visibility and transform edits are measured. Attribute edits and edits on
  assemblies next.
- **Upstream reports.** Minimal reproductions for issues found while building this (Blender: materials bound
  on instance prims are not applied on instanced import,
  [blender/blender#168120](https://projects.blender.org/blender/blender/issues/168120)).

## Not planned
Persistent naming of faces and edges, input formats other than STEP, writing back to CAD, a GUI or DCC plug-in,
binary distribution of OCCT/OCP/OpenUSD. See [docs/scope.md](docs/scope.md).
