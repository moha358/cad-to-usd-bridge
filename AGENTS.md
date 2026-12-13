# AGENTS.md — guide for contributors and coding agents

## What this project is
A STEP → OpenUSD converter whose purpose is **safe re-import**: when a revised STEP file is re-imported,
production edits stay on the right part, and edits whose part cannot be identified with certainty are held
and reported, never attached to another part. Persistent naming of faces and edges is out of scope.
Read [README.md](README.md), [docs/scope.md](docs/scope.md) and [docs/adr/](docs/adr/README.md) first.

## Environment
`pixi install`, then `pixi run test` (all tests), `pixi run eval` (edit-retention evaluation),
`pixi run smoke` (environment check). Supported: linux-64, linux-aarch64, osx-arm64.

## Rules
- **Zero mis-inheritance comes first.** After any change to reading, naming or matching, run `pixi run test`
  and `pixi run eval`; commit the updated `docs/evaluation/results.*`. A single mis-inherited edit blocks the change.
  Holding more is acceptable only if it is measured and explained; holding everything is a failure.
- Never use sibling order as identity evidence.
- Decisions that change behaviour or layout get an ADR in `docs/adr/` (copy `0000-template.md`).
- Test data is synthetic and self-made only (`scripts/gen_*.py`). No customer data, no third-party models.
- Do not overstate: write "untested" for what was not measured. Claims in the README must be backed by
  tests, the evaluation, or a documented check.
- Keep changes to the scope of the task; no unrelated refactoring.
- Documentation is in English.
