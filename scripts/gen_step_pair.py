"""Generate a synthetic STEP revision pair (Rev A / Rev B) with a ground-truth change table.

Purely synthetic (no third-party assets). Units: mm.
Usage: pixi run python scripts/gen_step_pair.py [outdir]
"""
import json
import re
import sys
from pathlib import Path

import cadquery as cq

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "testdata/pair_v0")


def housing(hole_dia: float, hole_x: float) -> cq.Workplane:
    return (
        cq.Workplane("XY").box(80, 60, 30)
        .faces(">Z").workplane().center(hole_x, 0).hole(hole_dia)
    )


def shaft() -> cq.Workplane:
    return cq.Workplane("XY").circle(8).extrude(100)


def bearing() -> cq.Workplane:
    return cq.Workplane("XY").circle(14).circle(8).extrude(10)


def bolt() -> cq.Workplane:
    return cq.Workplane("XY").circle(3).extrude(20)


def washer() -> cq.Workplane:
    return cq.Workplane("XY").circle(6).circle(3.2).extrude(1.5)


def loc(x, y, z) -> cq.Location:
    return cq.Location(cq.Vector(x, y, z))


def build_rev_a() -> cq.Assembly:
    a = cq.Assembly(name="Gearbox")
    a.add(housing(16, 0), name="Housing", color=cq.Color(0.6, 0.6, 0.65))
    a.add(shaft(), name="Shaft", loc=loc(0, 0, -35), color=cq.Color(0.8, 0.8, 0.8))
    a.add(bearing(), name="Bearing__1", loc=loc(0, 0, 15), color=cq.Color(0.3, 0.3, 0.3))
    a.add(bearing(), name="Bearing__2", loc=loc(0, 0, -25), color=cq.Color(0.3, 0.3, 0.3))
    # Four bolts that share ONE name on purpose (ambiguity case).
    for i, (x, y) in enumerate([(30, 20), (30, -20), (-30, 20), (-30, -20)], 1):
        a.add(bolt(), name=f"Bolt__{i}", loc=loc(x, y, 15), color=cq.Color(0.2, 0.2, 0.2))
    return a


def build_rev_b() -> cq.Assembly:
    a = cq.Assembly(name="Gearbox")
    a.add(housing(18, 0), name="Housing", color=cq.Color(0.6, 0.6, 0.65))  # M: shape change (hole 16->18)
    a.add(shaft(), name="Shaft_Main", loc=loc(0, 0, -35), color=cq.Color(0.8, 0.8, 0.8))  # R: rename
    a.add(bearing(), name="Bearing__1", loc=loc(0, 0, 15), color=cq.Color(0.3, 0.3, 0.3))  # unchanged
    a.add(bearing(), name="Bearing__2", loc=loc(0, 0, -20), color=cq.Color(0.3, 0.3, 0.3))  # V: moved z -25 -> -20
    for i, (x, y) in enumerate([(30, 20), (30, -20), (-30, 20)], 1):  # D: bolt at (-30,-20) deleted
        a.add(bolt(), name=f"Bolt__{i}", loc=loc(x, y, 15), color=cq.Color(0.2, 0.2, 0.2))
    a.add(washer(), name="Washer", loc=loc(30, 20, 16.5), color=cq.Color(0.7, 0.7, 0.2))  # A: added
    return a


GROUND_TRUTH = {
    "note": "Ground truth by construction. Part identity across revisions is defined here, not by STEP ids.",
    "unchanged": ["Gearbox", "Bearing@z=15", "Bolt@(30,20)", "Bolt@(30,-20)", "Bolt@(-30,20)"],
    "shape_changed": [{"Housing": "hole dia 16 -> 18"}],
    "renamed": [{"Shaft": "Shaft_Main"}],
    "moved": [{"Bearing@z=-25": "Bearing@z=-20"}],
    "deleted": ["Bolt@(-30,-20)"],
    "added": ["Washer@(30,20,16.5)"],
    "ambiguous_same_name": ["Bearing (x2)", "Bolt (x4 in A, x3 in B)"],
}


def export_with_duplicate_names(a: cq.Assembly, path: Path) -> None:
    """cadquery forbids duplicate sibling names, so build with 'Name__N' and strip the suffix in the STEP.

    This deliberately yields several occurrences sharing one name (an ambiguity test case).
    """
    a.export(str(path))
    text = path.read_text()
    path.write_text(re.sub(r"'(Bolt|Bearing)__\d+'", r"'\1'", text))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    export_with_duplicate_names(build_rev_a(), OUT / "gearbox_revA.step")
    export_with_duplicate_names(build_rev_b(), OUT / "gearbox_revB.step")
    (OUT / "ground_truth.json").write_text(json.dumps(GROUND_TRUTH, indent=2, ensure_ascii=False))
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
