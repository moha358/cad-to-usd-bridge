"""From geometric-ir results back to USD prims (ADR 0010).

Every import writes the geometric-ir document of what was read (``model.ir.json``, or
``<output>.ir.json`` for a one-shot conversion) and links the generated USD to it:

    root          cadBridge:irDocument, cadBridge:irSha256
    occurrences   cadBridge:irOccurrence     IR occ_id
    prototypes    cadBridge:irDefinition     IR definition_id
    meshes        primvars:cadBridge:irFace  per triangle: IR face index (face_id ``f<i>``)

Propositions are written into a copy of that document (its ``assertions``) and checked with
geometric-ir (``geometric-ir check``). ``locate_report`` maps each result back to the prims and
triangles it is about. It refuses results whose document does not describe this USD: the
copy's ``observed`` section must equal the linked document's, which must still have the SHA-256
recorded in the USD, and the report must name the copy's SHA-256.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from geometric_ir import load as ir_load
from geometric_ir.verification import load_report
from pxr import Usd, UsdGeom

ATTR = "cadBridge:"


class IRLinkError(RuntimeError):
    pass


@dataclass
class Located:
    """The USD side of one IR subject."""

    definition_id: str
    face_id: str | None
    prototype: str | None  # prototype prim of the definition
    occurrences: list[str] = field(default_factory=list)  # part occurrence prims placing it
    triangles: int | None = None  # triangles of the face in the prototype's mesh (face subjects only)

    def to_dict(self) -> dict:
        return {"definition_id": self.definition_id, "face_id": self.face_id, "prototype": self.prototype,
                "occurrences": self.occurrences, "triangles": self.triangles}


@dataclass
class LinkIndex:
    """IR ids -> prims, read from one composed stage."""

    ir_document: Path
    ir_sha256: str
    occurrence: dict[str, str]  # occ_id -> prim path
    prototype: dict[str, str]  # definition_id -> prototype prim path
    mesh: dict[str, str]  # definition_id -> mesh prim path
    placements: dict[str, list[str]]  # definition_id -> part occurrence prim paths


def _str(prim: Usd.Prim, name: str) -> str | None:
    attr = prim.GetAttribute(ATTR + name)
    return attr.Get() if attr and attr.HasAuthoredValue() else None


def index(stage: Usd.Stage) -> LinkIndex:
    root = stage.GetDefaultPrim()
    doc, sha = (_str(root, "irDocument"), _str(root, "irSha256")) if root else (None, None)
    if not doc or not sha:
        raise IRLinkError("this USD is not linked to a geometric-ir document (written before ADR 0010?)")
    base = Path(stage.GetRootLayer().realPath).parent
    occ, proto, mesh, places = {}, {}, {}, {}
    for prim in Usd.PrimRange(root, Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)):
        if prim.IsInstanceProxy():
            continue
        occ_id, def_id = _str(prim, "irOccurrence"), _str(prim, "irDefinition")
        if def_id and prim.GetPath().GetParentPath().name == "Prototypes":
            proto[def_id] = str(prim.GetPath())
            child = prim.GetChild("Mesh")
            if child:
                mesh[def_id] = str(child.GetPath())
        elif occ_id:
            occ[occ_id] = str(prim.GetPath())
    # part occurrences: prims that reference a prototype
    by_proto = {p: d for d, p in proto.items()}
    for prim in Usd.PrimRange(root):
        if not _str(prim, "irOccurrence"):
            continue
        for spec in prim.GetPrimStack():
            for ref in spec.referenceList.GetAddedOrExplicitItems():
                d = by_proto.get(str(ref.primPath))
                if d:
                    places.setdefault(d, [])
                    if str(prim.GetPath()) not in places[d]:
                        places[d].append(str(prim.GetPath()))
    return LinkIndex(base / doc, sha, occ, proto, mesh, places)


def locate(stage: Usd.Stage, links: LinkIndex, definition_id: str, face_id: str | None = None) -> Located:
    out = Located(definition_id, face_id, links.prototype.get(definition_id),
                  sorted(links.placements.get(definition_id, [])))
    if face_id is not None and definition_id in links.mesh:
        pv = UsdGeom.PrimvarsAPI(stage.GetPrimAtPath(links.mesh[definition_id])).GetPrimvar(ATTR + "irFace")
        faces = list(pv.Get()) if pv else []
        out.triangles = sum(1 for f in faces if f"f{f}" == face_id)
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def locate_report(usd: str | Path, ir: str | Path, report: str | Path) -> list[dict]:
    """Each result of ``report`` with its proposition's subjects located in ``usd``."""
    stage = Usd.Stage.Open(str(usd))
    links = index(stage)
    if not links.ir_document.is_file():
        raise IRLinkError(f"linked IR document not found: {links.ir_document}")
    if _sha(links.ir_document) != links.ir_sha256:
        raise IRLinkError(f"{links.ir_document.name} changed since the USD was written (SHA-256 differs)")
    ir, report = Path(ir), Path(report)
    checked = ir_load(ir)
    if checked.observed.to_dict() != ir_load(links.ir_document).observed.to_dict():
        raise IRLinkError(f"{ir.name} does not describe this USD: its observed section differs from "
                          f"{links.ir_document.name}")
    rep = load_report(report)
    if rep.ir_sha256 != _sha(ir):
        raise IRLinkError(f"{report.name} was not made from {ir.name} (ir_sha256 differs)")
    props = {p.proposition_id: p for p in (checked.assertions or [])}
    out = []
    for r in rep.results:
        p = props.get(r.proposition_id)
        subjects = [locate(stage, links, s.definition_id, s.face_id).to_dict() for s in (p.subjects if p else [])]
        out.append({"proposition_id": r.proposition_id, "verdict": r.verdict, "evidence_kind": r.evidence_kind,
                    "subjects": subjects})
    return out


def format_located(results: list[dict]) -> str:
    lines = []
    for r in results:
        lines.append(f"{r['verdict']:<8} {r['proposition_id']}  ({r['evidence_kind']})")
        for s in r["subjects"]:
            face = f" face {s['face_id']} ({s['triangles']} triangles)" if s["face_id"] else ""
            lines.append(f"    {s['definition_id']}{face} -> {s['prototype']}")
            for o in s["occurrences"]:
                lines.append(f"        placed at {o}")
    return "\n".join(lines)


def dumps(results: list[dict]) -> str:
    return json.dumps(results, indent=2, ensure_ascii=False) + "\n"
