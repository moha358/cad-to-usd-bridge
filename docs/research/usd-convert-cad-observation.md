# Observation: prim path stability of usd-convert-cad 0.4.0 across a STEP revision

Date: 2026-12-11 / Status: hands-on observation (one environment, one assembly; do not generalise)

## Purpose
Does NVIDIA's `usd-convert-cad` keep **part prim paths stable** when a revised STEP file is converted again? If not, edit retention keyed by prim path mis-inherits or loses edits — the premise of this project.

## Environment
- Run in Docker `python:3.12-slim` (`linux/arm64`, on Apple Silicon). `usd-convert-cad` 0.4.0 on PyPI has **no macOS wheel** (Linux x86_64/aarch64 and Windows only).
- Checking side (native macOS): pixi (osx-arm64) + conda-forge `cadquery` + PyPI `usd-core` 26.11, to generate STEP files, read the USD back and extract prim paths.
- Command: `usd-convert-cad -i X.step -o X.usda --convert-metadata --instancing-style instanceable-reference` (otherwise defaults).
- License: NVIDIA proprietary. **Local observation only**; no output is included or redistributed.

## Test data (synthetic; `testdata/pair_v0/`, generator `scripts/gen_step_pair.py`)
Rev A: Housing, Shaft, Bearing ×2 (same name), Bolt ×4 (same name). Rev B changes (ground truth in `ground_truth.json`):

| Kind | Change |
|---|---|
| Shape | Housing hole Ø16 → Ø18 |
| Rename | Shaft → Shaft_Main |
| Move | second Bearing z −25 → −20 |
| Delete | Bolt at (−30, −20) |
| Add | Washer |
| Ambiguity | same-name Bearing ×2, Bolt ×4/3 |

Variant `gearbox_revB_deleteMiddle.step`: delete the Bolt in the **middle**, at (30, −20) (`scripts/gen_variant_delete_middle.py`).

## Results
### 1. Conversion
Rev A and B convert (each < 0.1 s). Hierarchy, names, positions and colours are kept; units mm (`metersPerUnit = 0.001`), up axis Z. Colours become materials `Color_<RGB>`.

### 2. Same-name parts get order suffixes
Rev A: `Bolt`, `Bolt_1`, `Bolt_2`, `Bolt_3` = (30,20), (30,−20), (−30,20), (−30,−20); likewise `Bearing`, `Bearing_1`. The metadata of same-name parts (`omni:hoops:metadata:__STEP:ProductID/ProductName`) is **identical** (`Bolt`): **no per-occurrence ID in the output** (with these settings).

### 3. Path changes across the revision
| Case | Prim path Rev A → Rev B | Edit retention keyed by path |
|---|---|---|
| Rename Shaft → Shaft_Main | `/…/Shaft` disappears, `/…/Shaft_Main` appears | edits of the same part **lost** |
| Delete the last Bolt | only `Bolt_3` disappears | works, by luck of the order |
| **Delete the middle Bolt (30,−20)** | A: `Bolt_1` = (30,−20) → variant: `Bolt_1` = **(−30,20)**, `Bolt_2` = (−30,−20) | edits of `Bolt_1` **land on a different part** |
| Shape change (Housing) / move (Bearing) | paths unchanged | kept, but the path does not tell that the part changed |
| Add Washer | new path; others unchanged | fine |

### 4. Conclusion (within this observation)
Prim paths of same-name parts depend on file order, so a change of order moves them onto other parts; a rename changes the path. Edit retention keyed by prim path alone can mis-inherit and lose edits. This is a reason the part map and safe matching are needed — **not** a claim of a defect in that tool, which does not aim at edit retention on re-import (as far as its documentation says).

## Limits
- One assembly, one version, one setting. STEP files from other exporters (with UUIDs / PDM IDs) may behave differently.
- Not checked in a DCC.

## Addendum (2026-12-12): why `instanceable` did not appear
- `--instancing-style instanceable-reference` produced `instanceable=False` and an empty `Prototypes` scope. Cause: in `pair_v0`, identical Bolts and Bearings each had **their own `PRODUCT`** (CadQuery writes a new definition per `add()`), so nothing was shared.
- With a STEP file where one Bolt definition is used four times (one `PRODUCT`, four NAUOs), the same settings gave four `instanceable=True` occurrences referencing one prototype. **Instancing follows definition sharing in the STEP file** (no automatic de-duplication by shape with these settings).
- Prim names were then `Bolt_1`, `Bolt_1_1`, `Bolt_1_2`, `Bolt_1_3`: the **definition (PRODUCT) name + order suffix**, not the occurrence names — the same order rule as in §2.
- `testdata/assets/small_assembly.step` uses this shared-definition form.
