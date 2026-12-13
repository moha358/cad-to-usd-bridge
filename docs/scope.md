# Scope

Status: decided 2026-12-12. Changes require an ADR.

## What this project is for
Re-importing a **revised STEP assembly** into OpenUSD so that production-side edits (materials, visibility, transforms, attributes) stay on the **right part**, and edits whose target is uncertain are **quarantined and reported instead of being inherited by the wrong part**. See [ADR 0003](adr/0003-positioning.md).

## Use cases (film and visualisation production)
| # | Situation | Pain today | What the bridge should do |
|---|---|---|---|
| U1 | Design sends Rev B of an assembly after look-dev on Rev A has started | Materials/visibility set per part must be redone by hand, or are silently attached to the wrong part when prim paths shift | Keep edits for parts matched with evidence; quarantine the rest with a report |
| U2 | Several identical parts (bolts, bearings) share one name | Converters disambiguate by order (`Bolt_1`, `Bolt_2`…); deleting one renumbers the others (observed: `docs/research/usd-convert-cad-observation.md`) | Never decide identity by sibling order alone |
| U3 | A part is renamed in CAD | Path changes, edit is lost | Treat as a candidate match only with other evidence (shape, placement); otherwise quarantine |
| U4 | Geometry changes (hole size) but the part is the same | Edit kept, but nobody is told the shape changed | Keep the edit and report the shape change |
| U5 | Large assembly, repeated parts | Heavy scenes | Instancing from shared STEP definitions |

Comparison axes for converters: hierarchy, names, normals, units/up-axis, polygon density (tessellation control), re-editability (layering), **re-import edit retention** ([competitor comparison](research/competitor-comparison.md)).

## In scope (v0.1–v0.2)
STEP (AP203/214/242) read via OCCT XDE · hierarchy, names, placement, colour · tessellation settings · explicit units and up axis · definition/instance separation · generated layer vs. production layer · part-ID ↔ prim-path map · CLI, config, log, quality report · re-import with evidence-based matching and quarantine · metrics from [evaluation/metrics.md](evaluation/metrics.md).

## Out of scope
| Item | Why |
|---|---|
| Persistent naming of faces/edges/vertices (topological naming) | Unsolved in general; matching is per **part occurrence** only |
| Formats other than STEP as input (IGES, JT, native CAD, IFC…) | Focus. STEP is open and readable with OCCT |
| Writing back to CAD / USD→STEP export | One-way bridge |
| A DCC plug-in or GUI | USD/DCC-agnostic by design; DCCs are used only to verify |
| PBR material authoring / look-dev | The bridge keeps edits made elsewhere; it does not make them |
| Physics, simulation, SimReady conformance | Different problem; may be revisited later |
| Mesh repair, decimation, LOD generation beyond tessellation settings | Use DCC tools |
| Formal geometric verification, CAD datasets and benchmarks | Separate concerns; this repository does not depend on them |
| Binary/Docker/wheel distribution of OCCT/OCP/OpenUSD | Source + lock file only until a new licence audit ([ADR 0001](adr/0001-distribution-and-environment.md)) |
| Windows support | Not tested; not declared |
| Guarantees about real customer data | Tests use synthetic public assets; results are stated for that set only |
