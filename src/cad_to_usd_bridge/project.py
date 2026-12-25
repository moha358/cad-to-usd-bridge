"""Layered import and re-import (v0.2). Layout and ownership: docs/design/layers.md.

    model.usda              root layer (tool-owned): subLayers = [edits, geom], stage metadata
    model.edits.usda        production layer (USER-owned): overs on occurrence prims
    model.geom.usda         generated layer (tool-owned): rewritten on every import
    model.quarantine.usda   held edits whose part could not be identified (not composed)
    model.partmap.json      prim path <-> STEP signals of the last import; retired paths
    model.report.json       last import/re-import report
    model.backups/NNN/      edits, quarantine and part map as they were before each re-import
                            (NNN-held/, NNN-before-restore/: before a held-edit or backup restore)

A matched occurrence keeps its prim path, so its edits in the edits layer keep applying through
USD composition. Edits on occurrences that are ambiguous or removed are MOVED to the quarantine
layer, never left to attach to whatever gets that path later. Retired paths are never reused.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from pxr import Sdf, UsdGeom, Vt

from . import __version__
from .convert import ConvertSettings
from .matching import ASSEMBLY_FP, Decision, OccRecord, match
from .step_reader import Node, provenance, read_step, write_ir
from .tessellate import tessellate
from .usd_writer import _identifier, _unique, new_layer, write_usd

PARTMAP_VERSION = 1
RESERVED = {"Prototypes", "Looks"}
QUARANTINE_KEY = "cadBridgeQuarantine"


@dataclass(frozen=True)
class ProjectFiles:
    root: Path

    def _sibling(self, suffix: str) -> Path:
        return self.root.with_name(self.root.stem + suffix)

    @property
    def geom(self) -> Path:
        return self._sibling(".geom.usda")

    @property
    def edits(self) -> Path:
        return self._sibling(".edits.usda")

    @property
    def quarantine(self) -> Path:
        return self._sibling(".quarantine.usda")

    @property
    def partmap(self) -> Path:
        return self._sibling(".partmap.json")

    @property
    def ir(self) -> Path:
        return self._sibling(".ir.json")

    @property
    def report(self) -> Path:
        return self._sibling(".report.json")

    @property
    def backups(self) -> Path:
        return self._sibling(".backups")


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] or "/"


def _walk(node: Node):
    """`node` and its descendants, depth first (the order decisions are reported in)."""
    yield node
    for c in node.children:
        yield from _walk(c)


def load_partmap(files: ProjectFiles) -> dict | None:
    if not files.partmap.is_file():
        return None
    data = json.loads(files.partmap.read_text())
    if data.get("version") != PARTMAP_VERSION:
        raise ValueError(f"unsupported part map version in {files.partmap}")
    data["occurrences"] = [OccRecord(**r) for r in data["occurrences"]]
    return data


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def open_layer(path: Path) -> Sdf.Layer:
    """Open a layer as it is on disk now (a layer cached by an earlier call is reloaded)."""
    layer = Sdf.Layer.FindOrOpen(str(path))
    layer.Reload()
    return layer


def backup(files: ProjectFiles, label: str | None = None) -> str:
    """Copy the user-owned files (edits, quarantine, part map) to model.backups/NNN[-label][.k]/,
    NNN = the current revision. Returns the backup directory relative to the project."""
    rev = json.loads(files.partmap.read_text())["revision"] if files.partmap.is_file() else 0
    base = f"{rev:03d}" + (f"-{label}" if label else "")
    name, k = base, 2
    while (files.backups / name).exists():
        name, k = f"{base}.{k}", k + 1
    bdir = files.backups / name
    bdir.mkdir(parents=True)
    for f in (files.edits, files.quarantine, files.partmap):
        if f.is_file():
            shutil.copy2(f, bdir / f.name)
    return str(bdir.relative_to(files.root.parent))


def _edit_children(layer: Sdf.Layer | None, path: str) -> set[str]:
    if layer is None:
        return set()
    spec = layer.GetPrimAtPath(path)
    return {c.name for c in spec.nameChildren} if spec else set()


def _authored_props(spec: Sdf.PrimSpec) -> list[str]:
    out = [p.name for p in spec.properties]
    for c in spec.nameChildren:
        out += [f"{c.name}/{n}" for n in _authored_props(c)]
    return out


GENERATED_OP = "xformOp:transform"


def _hides_cad_placement(spec: Sdf.PrimSpec) -> list[str]:
    """Properties of an edit that replace the generated CAD placement instead of adding to it.

    The generated layer authors `xformOp:transform` (the CAD placement) and `xformOpOrder`. An edit that
    appends its own ops after it (`xformOpOrder = ["xformOp:transform", "xformOp:translate:edit"]`)
    keeps the CAD placement applying; one that sets `xformOp:transform`, or an op order without it,
    or `!resetXformStack!`, hides CAD moves.
    """
    out = []
    if GENERATED_OP in spec.attributes:
        out.append(GENERATED_OP)
    order = spec.attributes.get("xformOpOrder") if spec.attributes else None
    if order is not None and order.default is not None:
        ops = list(order.default)
        if GENERATED_OP not in ops or "!resetXformStack!" in ops:
            out.append("xformOpOrder")
    return out


def update(step: str | Path, root: str | Path, settings: ConvertSettings = ConvertSettings(),
           dry_run: bool = False) -> dict:
    """Import `step` into the project whose root layer is `root` (first import or re-import)."""
    step, files = Path(step), ProjectFiles(Path(root))
    scene = read_step(step, settings.tessellation)
    fps = {k: d.fingerprint for k, d in scene.definitions.items()}

    old = load_partmap(files)
    old_recs: list[OccRecord] = old["occurrences"] if old else []
    retired: list[str] = list(old["retired_paths"]) if old else []
    rec_of = {r.path: r for r in old_recs}
    children_of: dict[str | None, list[OccRecord]] = {}
    for r in old_recs:
        children_of.setdefault(r.parent, []).append(r)
    retired_leaves: dict[str, set[str]] = {}
    for p in retired:
        retired_leaves.setdefault(_parent(p), set()).add(p.rsplit("/", 1)[-1])
    edits_layer = open_layer(files.edits) if files.edits.is_file() else None

    names: dict[int, str] = {}
    path_of: dict[int, str] = {}
    unmatched_old: list[tuple[OccRecord, Decision]] = []

    # 1. match (geometric-ir), then 2. give every new occurrence its prim path
    ir_decisions = match(old_recs, scene) if old else []
    matched_to = {d.new: d.old for d in ir_decisions if d.status == "matched"}  # new occ_id -> old path

    def place_added(node: Node, parent_path: str, used: set[str]) -> None:
        leaf = _unique(_identifier(node.name), used)
        path = f"{parent_path.rstrip('/')}/{leaf}"
        names[id(node)], path_of[id(node)] = leaf, path
        child_used = set(RESERVED) | _edit_children(edits_layer, path) | retired_leaves.get(path, set())
        for c in node.children:
            place_added(c, path, child_used)

    def visit(old_parent: OccRecord | None, node: Node, path: str) -> None:
        """`node` is matched to `old_parent` (or new, if None) and sits at `path`."""
        olds = children_of.get(old_parent.path, []) if old_parent else []
        used = set(RESERVED) | {o.leaf for o in olds} | retired_leaves.get(path, set()) | _edit_children(edits_layer, path)
        for c in node.children:
            if c.occ_id in matched_to:
                o = rec_of[matched_to[c.occ_id]]
                names[id(c)], path_of[id(c)] = o.leaf, o.path
                visit(o, c, o.path)
        for c in node.children:
            if c.occ_id not in matched_to:
                place_added(c, path, used)

    old_root = children_of.get(None, [None])[0]
    root_path = old_root.path if old_root else "/" + _identifier(scene.root.name)
    names[id(scene.root)], path_of[id(scene.root)] = root_path.lstrip("/"), root_path
    if old_root:
        matched_to[scene.root.occ_id] = old_root.path
    visit(old_root, scene.root, root_path)

    # 3. the report's decisions, in geometric-ir's order
    new_path = {n.occ_id: path_of[id(n)] for n in _walk(scene.root)}
    decisions: list[Decision] = []
    if not old:
        decisions = [Decision("added", n.name, new_path=new_path[n.occ_id]) for n in _walk(scene.root)]
    for d in ir_decisions:
        if d.status == "matched":
            decisions.append(Decision("matched", d.name, old_path=d.old, new_path=d.old, rule=d.rule,
                                      changes=list(d.changes)))
        elif d.status == "added":
            decisions.append(Decision("added", d.name, new_path=new_path[d.new]))
        else:
            dec = Decision(d.status, d.name, old_path=d.old, candidates=list(d.candidates), reason=d.reason)
            decisions.append(dec)
            if rec_of[d.old].parent in matched_to.values():  # not a descendant of an unmatched one
                unmatched_old.append((rec_of[d.old], dec))

    def descendants(rec: OccRecord) -> list[OccRecord]:
        out = []
        for c in children_of.get(rec.path, []):
            out += [c] + descendants(c)
        return out

    # edits that will be quarantined, and kept edits that may hide a CAD change
    quarantine_plan = []
    for o, d in unmatched_old:
        spec = edits_layer.GetPrimAtPath(o.path) if edits_layer else None
        if spec:
            quarantine_plan.append({"path": o.path, "status": d.status, "reason": d.reason,
                                    "candidates": d.candidates, "properties": _authored_props(spec)})
    review = []
    for d in decisions:
        if d.status != "matched" or not d.changes or not edits_layer:
            continue
        spec = edits_layer.GetPrimAtPath(d.new_path)
        if spec:
            props = _authored_props(spec)
            hides = _hides_cad_placement(spec) if "moved" in d.changes else []
            review.append({"path": d.new_path, "changes": d.changes, "edited_properties": props,
                           "edit_overrides_cad_change": hides})

    counts: dict[str, int] = {}
    for d in decisions:
        counts[d.status] = counts.get(d.status, 0) + 1
    by_rule: dict[str, int] = {}
    for d in decisions:
        if d.status == "matched" and d.rule:
            by_rule[d.rule] = by_rule.get(d.rule, 0) + 1
    report = {
        "tool": "cad-to-usd-bridge", "version": __version__,
        "mode": "reimport" if old else "import", "dry_run": dry_run,
        "input": step.name, "previous_input": old["source"] if old else None,
        "provenance": provenance(scene),
        "revision": (old["revision"] + 1) if old else 1,
        "summary": {**counts, "matched_by_rule": by_rule,
                    "edits_quarantined": len(quarantine_plan), "edits_to_review": len(review)},
        "decisions": [d.to_dict() for d in decisions],
        "quarantined_edits": quarantine_plan,
        "kept_edits_on_changed_parts": review,
        "warnings": list(scene.warnings),
    }
    if dry_run:
        return report

    files.root.parent.mkdir(parents=True, exist_ok=True)
    # 1. back up what the user owns, before touching it
    if old:
        report["backup"] = backup(files)

    # 2. generated layer
    meshes = {k: tessellate(d.shape, settings.tessellation) for k, d in scene.definitions.items()}
    ir_sha = write_ir(scene, files.ir)  # the geometric-ir document the generated layer links to (ADR 0010)
    report["ir"] = {"file": files.ir.name, "sha256": ir_sha}
    write_usd(scene, meshes, str(files.geom), settings.write, source_file=step.name, names=names,
              ir_file=(files.ir.name, ir_sha))

    # 3. quarantine edits of unmatched occurrences (move, not copy)
    if quarantine_plan:
        q = open_layer(files.quarantine) if files.quarantine.is_file() else new_layer(str(files.quarantine))
        q.comment = "Held edits (cad-to-usd-bridge). Not composed into the model. See model.report.json."
        batch = Sdf.BatchNamespaceEdit()
        for item in quarantine_plan:
            p = Sdf.Path(item["path"])
            Sdf.CreatePrimInLayer(q, p)
            Sdf.CopySpec(edits_layer, p, q, p)
            q.GetPrimAtPath(p).customData = {QUARANTINE_KEY: {
                "revision": report["revision"], "input": step.name, "status": item["status"],
                "reason": item["reason"], "candidates": Vt.StringArray(item["candidates"])}}
            batch.Add(Sdf.NamespaceEdit.Remove(p))
        if not edits_layer.Apply(batch):
            raise RuntimeError("could not remove quarantined edits from the edits layer")
        q.Save()
        edits_layer.Save()

    # 4. edits layer (created empty on first import; never rewritten otherwise)
    if not files.edits.is_file():
        e = new_layer(str(files.edits))
        e.comment = "Production edits. Author overs on occurrence prims here; the tool never regenerates this file."
        e.Save()

    # 5. root layer
    rl = new_layer(str(files.root))
    rl.subLayerPaths = [f"./{files.edits.name}", f"./{files.geom.name}"]
    rl.defaultPrim = root_path.lstrip("/")
    rl.pseudoRoot.SetInfo("metersPerUnit", 0.001)
    rl.pseudoRoot.SetInfo("upAxis", UsdGeom.Tokens.y if settings.write.up_axis == "Y" else UsdGeom.Tokens.z)
    rl.comment = "Generated by cad-to-usd-bridge. Do not edit; edit the .edits.usda layer."
    rl.Save()

    # 6. part map
    recs: list[dict] = []

    def record(node: Node, parent: str | None) -> None:
        p = path_of[id(node)]
        rec = vars(OccRecord(p, parent, "part" if node.is_part else "assembly", node.name,
                             scene.definitions[node.definition].name if node.is_part else None,
                             fps[node.definition] if node.is_part else ASSEMBLY_FP,
                             [v for row in node.transform for v in row], node.uuid, node.origin))
        if rec["origin"] == "component":
            del rec["origin"]
        recs.append(rec)
        for c in node.children:
            record(c, p)

    record(scene.root, None)
    new_retired = retired + [o.path for o, _ in unmatched_old] + [s.path for o, _ in unmatched_old for s in descendants(o)]
    files.partmap.write_text(json.dumps({
        "version": PARTMAP_VERSION, "source": step.name, "source_sha256": file_sha256(step),
        "revision": report["revision"],
        "occurrences": recs, "retired_paths": sorted(set(new_retired)),
    }, indent=2, ensure_ascii=False) + "\n")
    files.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report
