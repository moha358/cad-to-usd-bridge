# Metrics

## Converter metrics
Assembly structure, part and instance counts, placements, units, shape approximation error, missing parts, conversion time, output size, reproducibility of a re-run. Checked by reading the USD back (`pixi run test`), and by viewing and editing in at least one DCC.

## Re-import metrics (the purpose of this project)
Prepare revision pairs of STEP files and production edits on the USD of the first revision; after re-importing the second revision, classify each edit:

| Class | Meaning |
|---|---|
| maintained | the corresponding part exists and the edit is on it |
| held correctly | no corresponding part; the edit was not applied and was reported |
| mis-inherited | the edit is on a different part |
| lost | the corresponding part exists but the edit is gone |

- First priority: **zero mis-inheritance** — a target on a finite, public test set, not a general guarantee.
- Retention = maintained ÷ maintainable edits. With explicit IDs, every maintainable edit must be kept.
- Also reported: hold accuracy on ambiguous cases, over-hold rate, lost edits.
- Holding everything is a failure, not a success.
- Change types: add, delete, move, rename, shape change, change in instance count (pairs generated with ground truth).

## Implementation
`src/cad_to_usd_bridge/evaluation.py`, run by `pixi run eval` → [results.md](results.md) / `results.json`, and by
`pixi run test` (CI). Pairs and ground truth: [testdata/pairs](../../testdata/pairs/).

Per case: import Rev A; author edits on **every part occurrence** in the edits layer; re-import Rev B; read
each edit type's evidence on each Rev B part of the composed stage and in the quarantine layer.

| Edit type | Authored on Rev A | Evidence on Rev B | Mis-inheritance |
|---|---|---|---|
| material | `eval:token` = the part's ground-truth id, and a `displayColor` | the token | another part's token |
| visibility | `visibility = invisible`, on every other part (sorted ids) | the part is invisible | an unedited part became invisible |
| transform | `xformOp:translate:edit` after `xformOp:transform`; its value encodes the id | the decoded id | another part's offset |

For kept transform offsets, the composed local transform must also equal the Rev B CAD placement with the
offset on top (the CAD placement is not hidden by the edit).

| Measure | Definition |
|---|---|
| maintainable | Rev A parts that exist in Rev B (same ground-truth id) |
| maintained | Rev B parts carrying their own token |
| retention | maintained / maintainable |
| mis-inherited | Rev B parts carrying another part's token (target: 0) |
| held | tokens in the quarantine layer |
| held correct | held tokens of parts that are gone in Rev B (deleted or replaced) |
| over-held | held tokens of parts that still exist (over-hold rate = over-held / maintainable) |
| lost | maintainable tokens neither on their part nor held |
| dropped unreported | tokens of gone parts neither held nor anywhere (should be 0) |

Baseline: the same edits addressed by order-suffixed prim paths (v0.1 one-shot naming), re-applied by path,
no quarantine (material edits only). Edits on assemblies are not measured.
