"""Measure edit retention on a revision pair with ground truth (docs/evaluation/metrics.md).

Procedure for one case (testdata/pairs/<case>/{revA.step, revB.step, truth.json}):
1. Import Rev A into a fresh project.
2. Simulate production edits: on every part occurrence, author in the edits layer an `over` with
   `eval:token` = the part's logical id (ground truth) and a displayColor override.
3. Re-import Rev B.
4. On the composed stage, read the token on every Rev B part, and read the quarantine layer.
   Classify each Rev A edit against the ground truth.

Baseline: the same edits keyed by "source name + order-based suffix" prim paths (the v0.1 naming,
and what usd-convert-cad was observed to do), with no quarantine.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, Vt

from .convert import ConvertSettings
from .project import ProjectFiles, update
from .step_reader import Node, read_step
from .usd_writer import _identifier, _unique

TOKEN = "eval:token"
POS_DIGITS = 3


def _key(parent_id: str | None, name: str, pos) -> tuple:
    return (parent_id, name, tuple(round(float(v), POS_DIGITS) + 0.0 for v in pos))


def _truth_index(entries: list[dict]) -> dict[tuple, str]:
    idx = {}
    for e in entries:
        k = _key(e["parent"], e["name"], e["pos"])
        if k in idx:
            raise ValueError(f"ground truth is not identifiable: {k}")
        idx[k] = e["id"]
    return idx


def _ids_from_partmap(partmap: dict, truth_entries: list[dict]) -> dict[str, str]:
    """prim path -> logical id, for every non-root occurrence of a part map."""
    idx = _truth_index(truth_entries)
    recs = {r["path"]: r for r in partmap["occurrences"]}
    out: dict[str, str] = {}

    def resolve(path: str) -> str | None:
        r = recs[path]
        if r["parent"] is None:
            return None
        if path not in out:
            pid = resolve(r["parent"])
            k = _key(pid, r["name"], r["transform"][12:15])
            if k not in idx:
                raise ValueError(f"occurrence {path} {k} not in ground truth")
            out[path] = idx[k]
        return out[path]

    for p in recs:
        resolve(p)
    return out


def _classify(edits_by_id: dict[str, str], seen: dict[str, str], quarantined: set[str], truth: dict) -> dict:
    """edits_by_id: logical id -> token; seen: Rev B logical id -> token found on it."""
    kept = set(truth["kept"])
    a_parts = {e["id"] for e in truth["revA"] if e["kind"] == "part"}
    b_parts = {e["id"] for e in truth["revB"] if e["kind"] == "part"}
    maintainable = sorted(a_parts & kept & b_parts)
    deleted_parts = sorted(a_parts - b_parts)
    mis = sorted(f"{tok} -> {bid}" for bid, tok in seen.items() if tok != bid)
    maintained = sorted(bid for bid, tok in seen.items() if tok == bid)
    on_some_prim = set(seen.values())
    over_hold = sorted(i for i in maintainable if i not in maintained and i in quarantined)
    lost = sorted(i for i in maintainable if i not in maintained and i not in quarantined)
    held_correct = sorted(i for i in deleted_parts if i in quarantined)
    dropped = sorted(i for i in deleted_parts if i not in quarantined and i not in on_some_prim)
    n = len(maintainable)
    return {
        "edits": len(edits_by_id),
        "maintainable": n,
        "maintained": len(maintained),
        "retention": (len(maintained) / n) if n else None,
        "mis_inherited": len(mis),
        "lost": len(lost),
        "held": len(quarantined),
        "held_correct": len(held_correct),
        "over_held": len(over_hold),
        "over_hold_rate": (len(over_hold) / n) if n else None,
        "dropped_unreported": len(dropped),
        "details": {"mis_inherited": mis, "lost": lost, "over_held": over_hold,
                    "held_correct": held_correct, "dropped_unreported": dropped},
    }


def evaluate_case(case_dir: str | Path, work_dir: str | Path, settings: ConvertSettings = ConvertSettings()) -> dict:
    case_dir, work_dir = Path(case_dir), Path(work_dir)
    truth = json.loads((case_dir / "truth.json").read_text())
    if work_dir.exists():
        shutil.rmtree(work_dir)
    files = ProjectFiles(work_dir / f"{case_dir.name}.usda")

    update(case_dir / "revA.step", files.root, settings)
    ids_a = _ids_from_partmap(json.loads(files.partmap.read_text()), truth["revA"])
    part_paths_a = {r["path"] for r in json.loads(files.partmap.read_text())["occurrences"] if r["kind"] == "part"}
    edits = Sdf.Layer.FindOrOpen(str(files.edits))
    edits_by_id = {}
    for path in sorted(part_paths_a):
        spec = Sdf.CreatePrimInLayer(edits, path)
        spec.specifier = Sdf.SpecifierOver
        Sdf.AttributeSpec(spec, TOKEN, Sdf.ValueTypeNames.String).default = ids_a[path]
        dc = Sdf.AttributeSpec(spec, "primvars:displayColor", Sdf.ValueTypeNames.Color3fArray)
        dc.default = Vt.Vec3fArray([Gf.Vec3f(0.9, 0.1, 0.6)])
        edits_by_id[ids_a[path]] = ids_a[path]
    edits.Save()

    report = update(case_dir / "revB.step", files.root, settings)
    pm_b = json.loads(files.partmap.read_text())
    ids_b = _ids_from_partmap(pm_b, truth["revB"])
    stage = Usd.Stage.Open(str(files.root))
    seen = {}
    for r in pm_b["occurrences"]:
        if r["kind"] != "part":
            continue
        attr = stage.GetPrimAtPath(r["path"]).GetAttribute(TOKEN)
        if attr and attr.HasAuthoredValue():
            seen[ids_b[r["path"]]] = attr.Get()
    quarantined: set[str] = set()
    if files.quarantine.is_file():
        q = Sdf.Layer.FindOrOpen(str(files.quarantine))
        q.Reload()

        def walk(spec):
            a = spec.attributes.get(TOKEN) if spec.attributes else None
            if a is not None:
                quarantined.add(a.default)
            for c in spec.nameChildren:
                walk(c)
        for c in q.pseudoRoot.nameChildren:
            walk(c)

    result = _classify(edits_by_id, seen, quarantined, truth)
    result.update({"case": truth["case"], "explicit_ids": truth["explicit_ids"],
                   "description": truth["description"], "summary": report["summary"],
                   "baseline": baseline_case(case_dir, truth)})
    return result


def _order_paths(node: Node, path: str, out: dict[str, Node]) -> None:
    used: set[str] = {"Prototypes", "Looks"}
    for c in node.children:
        p = f"{path}/{_unique(_identifier(c.name), used)}"
        out[p] = c
        _order_paths(c, p, out)


def baseline_case(case_dir: Path, truth: dict) -> dict:
    """Edits keyed by order-suffixed prim paths, re-applied by path to Rev B. No quarantine."""
    def logical(step: Path, entries: list[dict]) -> dict[str, str]:
        scene = read_step(step)
        paths: dict[str, Node] = {}
        _order_paths(scene.root, "/" + _identifier(scene.root.name), paths)
        idx = _truth_index(entries)
        ids: dict[int, str] = {}
        out = {}
        for p, n in paths.items():  # parents come before children
            parent = p.rsplit("/", 1)[0]
            pid = next((ids[id(m)] for q, m in paths.items() if q == parent), None)
            ids[id(n)] = idx[_key(pid, n.name, [n.transform[3][0], n.transform[3][1], n.transform[3][2]])]
            if n.is_part:
                out[p] = ids[id(n)]
        return out

    a = logical(case_dir / "revA.step", truth["revA"])
    b = logical(case_dir / "revB.step", truth["revB"])
    seen = {b[p]: a[p] for p in b if p in a}
    return _classify({v: v for v in a.values()}, seen, set(), truth)


def evaluate_all(pairs_dir: str | Path, work_dir: str | Path) -> list[dict]:
    pairs_dir = Path(pairs_dir)
    return [evaluate_case(d, Path(work_dir) / d.name) for d in sorted(pairs_dir.iterdir()) if (d / "truth.json").is_file()]
