"""Match occurrences of a previous import (part map records) to a newly read STEP tree.

Rules are applied per parent, in this order (docs/design/identity-matching.md):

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
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

from .step_reader import Node

TOL = 1e-4  # placement comparison, mm (and unitless for the rotation entries)
ASSEMBLY_FP = "assembly"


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

    @property
    def leaf(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass
class NewOcc:
    """A node of the new STEP tree with the signals used for matching."""

    node: Node
    fingerprint: str

    @property
    def kind(self) -> str:
        return "part" if self.node.is_part else "assembly"

    @property
    def name(self) -> str:
        return self.node.name

    @property
    def uuid(self) -> str | None:
        return self.node.uuid

    @property
    def transform(self) -> list[float]:
        return [v for row in self.node.transform for v in row]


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


def same_place(a: list[float], b: list[float]) -> bool:
    return all(abs(x - y) <= TOL for x, y in zip(a, b))


def changes_between(o: OccRecord, n: NewOcc) -> list[str]:
    out = []
    if o.name != n.name:
        out.append("renamed")
    if not same_place(o.transform, n.transform):
        out.append("moved")
    if o.kind == "part" and o.fingerprint != n.fingerprint:
        out.append("shape_changed")
    return out


def match_siblings(old: list[OccRecord], new: list[NewOcc]) -> tuple[list[tuple[OccRecord, NewOcc, str]],
                                                                       list[tuple[OccRecord, str, list[str], str]]]:
    """Returns (pairs as (old, new, rule), unmatched old as (old, status, candidate names, reason)).
    New occurrences not in a pair are additions."""
    rem_old = list(old)
    rem_new = list(new)
    pairs: list[tuple[OccRecord, NewOcc, str]] = []
    unmatched: list[tuple[OccRecord, str, list[str], str]] = []

    def take(o: OccRecord, n: NewOcc, rule: str) -> None:
        pairs.append((o, n, rule))
        rem_old.remove(o)
        rem_new.remove(n)

    # 1. explicit UUIDs
    if any(n.uuid for n in new):
        by_uuid = Counter(n.uuid for n in new if n.uuid)
        for o in [o for o in rem_old if o.uuid]:
            cands = [n for n in rem_new if n.uuid == o.uuid and n.kind == o.kind]
            if len(cands) == 1 and by_uuid[o.uuid] == 1:
                take(o, cands[0], "uuid")
            else:
                rem_old.remove(o)
                reason = "UUID not present in the new file" if not cands else "UUID is not unique in the new file"
                unmatched.append((o, "removed" if not cands else "ambiguous", [n.name for n in cands], reason))

    # 2. exact: same name, shape and placement, unique both ways
    def exact(o: OccRecord, n: NewOcc) -> bool:
        return (o.kind == n.kind and o.name == n.name and o.fingerprint == n.fingerprint
                and same_place(o.transform, n.transform))

    for o in list(rem_old):
        cands = [n for n in rem_new if exact(o, n)]
        if len(cands) == 1 and sum(exact(x, cands[0]) for x in rem_old) == 1:
            take(o, cands[0], "exact")

    # 3. name unique on both sides (counted over the full sibling sets), plus shape or placement unchanged
    old_names = Counter(o.name for o in old)
    new_names = Counter(n.name for n in new)
    for o in list(rem_old):
        if old_names[o.name] != 1 or new_names[o.name] != 1:
            continue
        cands = [n for n in rem_new if n.name == o.name and n.kind == o.kind]
        if len(cands) != 1:
            continue
        n = cands[0]
        if o.fingerprint == n.fingerprint or same_place(o.transform, n.transform):
            take(o, n, "unique_name")

    # 4. renamed part: same shape and placement, unique both ways, names do not survive
    def same_body(o: OccRecord, n: NewOcc) -> bool:
        return (o.kind == n.kind == "part" and o.fingerprint == n.fingerprint
                and same_place(o.transform, n.transform))

    for o in [o for o in rem_old if o.kind == "part"]:
        if new_names[o.name]:
            continue
        cands = [n for n in rem_new if same_body(o, n) and not old_names[n.name]]
        if len(cands) == 1 and sum(same_body(x, cands[0]) for x in rem_old) == 1:
            take(o, cands[0], "renamed")

    # leftovers
    for o in rem_old:
        cands = [n for n in rem_new if n.kind == o.kind and (n.name == o.name or
                                                              (o.kind == "part" and n.fingerprint == o.fingerprint))]
        if cands:
            unmatched.append((o, "ambiguous", sorted(n.name for n in cands),
                              "candidates exist but no rule identifies one with enough evidence"))
        else:
            unmatched.append((o, "removed", [], "no candidate in the new file"))
    return pairs, unmatched
