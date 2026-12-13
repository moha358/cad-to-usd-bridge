# ADR 0003: What this project claims (in view of Datasmith and existing converters)

- Status: **Accepted** (2026-12-12)
- Date: 2026-12-11

## Context
Starting hypothesis: "When a revised STEP file is re-imported, production edits are kept per part, and when a part cannot be identified, its edits are detected and reported instead of being attached to the wrong part."

Research findings ([research](../research/)):
1. Unreal Datasmith already keeps production edits (overrides such as material assignments and actor transforms) on re-import, and handles deletions, additions and re-parenting. **"Edits survive re-import" is not new by itself.**
2. Datasmith's matching method could not be read from its documentation at first (see the addendum).
3. `usd-convert-cad` was observed to name same-name parts by file order, so deleting a part in the middle moves names onto other parts (mis-inheritance) and renaming changes paths (lost edits) — one environment ([observation](../research/usd-convert-cad-observation.md)). Its documentation describes no edit retention on re-import.
4. None of the three open converters examined documents a part-ID ↔ prim-path map.

## Decision
Narrow the claim to something measurable:

> On re-import of a revised STEP file, decide part correspondence **with recorded evidence**, independently of any particular DCC; edits whose part is uncertain are **quarantined and reported, never attached to another part**; and this behaviour is **measured and published** on revision pairs with ground truth, as mis-inherited, lost and over-held edits.

- The core is "**never left on the wrong part**" and "**measured and published**", not "edits survive".
- Do not claim existing tools such as Datasmith are worse.
- Persistent identification of faces and edges stays out of scope.

## Consequences
- The metrics ([evaluation/metrics.md](../evaluation/metrics.md)) put zero mis-inheritance first.
- The README leads with safe re-import, not conversion.

## Addendum (2026-12-12)
Datasmith's matching was confirmed in its official documentation: elements are tracked by a **persistent unique ID supplied by the exporter** (the element name; a GUID is recommended), and changes are detected by hashes; relying on names is explicitly discouraged ([competitor comparison](../research/competitor-comparison.md) §2). The decision stands: the comparison is limited to inputs **without** stable IDs (evidence-based decisions, quarantine, published measurements), and Datasmith is not claimed to be worse.
