"""Match occurrences of a previous import (part map records) to a newly read STEP tree.

The rules are geometric-ir's occurrence matching (ADR 0008), applied per matched parent
(docs/design/identity-matching.md):

1. uuid          explicit AP242 occurrence UUID, 1:1. If the new file carries UUIDs, an old
                 occurrence whose UUID is gone is REMOVED (no fallback to weaker signals).
2. exact         same name, same shape fingerprint, same placement; unique both ways.
3. unique_name   the name occurs once among the old siblings and once among the new siblings,
                 and at least one of shape / placement is unchanged.
4. renamed       parts only: same shape and same placement, unique both ways, and neither name
                 survives on the other side.

Everything else is not matched. An old occurrence that still has plausible candidates (same
name or same shape) is AMBIGUOUS; one without candidates is REMOVED. Both are quarantined by
the caller, never attached to another part. Sibling order is never used as evidence.

The previous import is kept as part map records, not as an IR document: this module rebuilds the
old occurrence tree from them, with prim paths as occurrence ids, so decisions name old prims
directly.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from geometric_ir import Occurrence, PersistentId
from geometric_ir.matching import ASSEMBLY_FINGERPRINT, UUID_SCHEME
from geometric_ir.matching import Decision as IRDecision
from geometric_ir.matching import match_occurrences

from .step_reader import StepScene

ASSEMBLY_FP = ASSEMBLY_FINGERPRINT


@dataclass
class OccRecord:
    """One occurrence of a previous import, as stored in the part map."""

    path: str
    parent: str | None
    kind: str  # "part" | "assembly"
    name: str
    definition: str | None
    fingerprint: str
    transform: list[float]  # 16 values, row-major
    uuid: str | None = None
    # "component" | "assembly_geometry" (geometric-ir ADR 0009). Left out of the part map when
    # "component", so maps of files without assembly-level solids are unchanged.
    origin: str = "component"

    @property
    def leaf(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass
class Decision:
    status: str  # matched | ambiguous | removed | added
    name: str
    old_path: str | None = None
    new_path: str | None = None
    rule: str | None = None
    changes: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)  # names of the candidates for ambiguous
    reason: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [])}


def old_tree(records: list[OccRecord]) -> tuple[Occurrence, dict[str, str]]:
    """The previous import as an occurrence tree whose occ_ids are prim paths, and the part
    fingerprints keyed by the same paths (the tree's definition ids)."""
    nodes: dict[str, Occurrence] = {}
    root: Occurrence | None = None
    for r in records:  # parents are recorded before their children
        pid = PersistentId(UUID_SCHEME, r.uuid) if r.uuid else None
        occ = Occurrence(r.path, r.name, r.kind, r.path if r.kind == "part" else None,
                         tuple(float(v) for v in r.transform), None, "", pid)
        if r.origin != "component":  # geometric-ir up to 0.1.2 has no origin and never records one
            occ.origin = r.origin
        nodes[r.path] = occ
        if r.parent is None:
            if root is not None:
                raise ValueError("part map has more than one root")
            root = occ
        else:
            nodes[r.parent].children.append(occ)
    if root is None:
        raise ValueError("part map has no root")
    return root, {r.path: r.fingerprint for r in records if r.kind == "part"}


def match(records: list[OccRecord], scene: StepScene) -> list[IRDecision]:
    """Match the previous import against a new read. ``old`` in each decision is a prim path of
    the previous import, ``new`` an occ_id of ``scene.ir``."""
    if scene.ir is None:
        raise ValueError("the scene was not read through geometric-ir")
    root, old_fps = old_tree(records)
    new_fps = {k: d.fingerprint for k, d in scene.definitions.items()}
    return match_occurrences(root, scene.ir.observed.root, old_fps, new_fps)
