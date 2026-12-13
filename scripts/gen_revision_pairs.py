"""Generate revision pairs (Rev A -> Rev B) with a ground-truth correspondence table.

Purely synthetic (CadQuery primitives). Units: mm. Output: testdata/pairs/<case>/{revA.step, revB.step, truth.json}
Usage: pixi run gen-pairs [outdir]

Each occurrence has a LOGICAL id that is the ground truth of "which physical part is this".
Same id in Rev A and Rev B = the same part (edits should be kept). The converter never sees ids,
except in cases with `explicit_ids`, where the id is written to the STEP file as an AP242
`V5_UUID_ATTRIBUTE` on the occurrence (NAUO), as the CAx-IF persistent-ID practice describes.
Note: the files keep CadQuery's AP214 header; the UUID entities are not schema-valid there,
OCCT keeps them as unknown entities (docs/research/step-persistent-ids.md).
"""
from __future__ import annotations

import json
import re
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import cadquery as cq

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "testdata/pairs")
UUID_NS = uuid.UUID("6f1c2a4e-3b7d-5e0f-9a8b-1c2d3e4f5a6b")  # fixed namespace for this generator


# ------------------------------------------------------------------ shapes
def box(x, y, z): return cq.Workplane("XY").box(x, y, z)
def cyl(r, h): return cq.Workplane("XY").circle(r).extrude(h)
def ring(ro, ri, h): return cq.Workplane("XY").circle(ro).circle(ri).extrude(h)
def housing(hole): return box(80, 60, 30).faces(">Z").workplane().hole(hole)


SHAPES = {
    "housing16": lambda: housing(16), "housing18": lambda: housing(18),
    "shaft": lambda: cyl(8, 100), "bearing": lambda: ring(14, 8, 10), "bolt": lambda: cyl(3, 20),
    "washer": lambda: ring(6, 3.2, 1.5), "base": lambda: box(120, 80, 10),
    "cover_plate": lambda: box(40, 40, 2), "cover_dome": lambda: cyl(22, 12),
    "bracket": lambda: box(10, 30, 20), "link": lambda: box(20, 20, 80), "link_long": lambda: box(20, 20, 100),
    "screw": lambda: cyl(2, 12), "gripper": lambda: box(30, 10, 25), "sensor": lambda: cyl(5, 8),
}
COLORS = {"housing": (0.6, 0.6, 0.65), "metal": (0.8, 0.8, 0.8), "dark": (0.2, 0.2, 0.2),
          "accent": (0.85, 0.45, 0.1), "blue": (0.2, 0.35, 0.7), "green": (0.3, 0.6, 0.3)}


@dataclass
class P:
    """A part occurrence (or a sub-assembly when `children` is given)."""
    id: str
    name: str
    shape: str | None
    pos: tuple[float, float, float]
    color: str = "metal"
    children: list["P"] = field(default_factory=list)
    shared: bool = False  # all occurrences with shared=True and the same shape reuse ONE STEP definition


@dataclass
class Case:
    name: str
    description: str
    root: str
    rev_a: list[P]
    rev_b: list[P]
    explicit_ids: bool = False


def gearbox_a():
    return [P("housing", "Housing", "housing16", (0, 0, 0), "housing"),
            P("shaft", "Shaft", "shaft", (0, 0, -35)),
            P("bearing_top", "Bearing", "bearing", (0, 0, 15), "dark"),
            P("bearing_bottom", "Bearing", "bearing", (0, 0, -25), "dark"),
            P("bolt_1", "Bolt", "bolt", (30, 20, 15), "dark"), P("bolt_2", "Bolt", "bolt", (30, -20, 15), "dark"),
            P("bolt_3", "Bolt", "bolt", (-30, 20, 15), "dark"), P("bolt_4", "Bolt", "bolt", (-30, -20, 15), "dark")]


def gearbox_b():
    return [P("housing", "Housing", "housing18", (0, 0, 0), "housing"),                 # shape changed
            P("shaft", "Shaft_Main", "shaft", (0, 0, -35)),                            # renamed
            P("bearing_top", "Bearing", "bearing", (0, 0, 15), "dark"),
            P("bearing_bottom", "Bearing", "bearing", (0, 0, -20), "dark"),            # moved (same-name group)
            P("bolt_1", "Bolt", "bolt", (30, 20, 15), "dark"), P("bolt_2", "Bolt", "bolt", (30, -20, 15), "dark"),
            P("bolt_3", "Bolt", "bolt", (-30, 20, 15), "dark"),                        # bolt_4 deleted
            P("washer", "Washer", "washer", (30, 20, 16.5), "accent")]                 # added


def robot(rev: str):
    arm_z = 50 if rev == "A" else 60
    screws = [P("screw_1", "Screw", "screw", (8, 8, 80), "dark"), P("screw_2", "Screw", "screw", (-8, 8, 80), "dark"),
              P("screw_3", "Screw", "screw", (0, -8, 80), "dark")]
    if rev == "B":
        screws.pop(1)                                                                   # middle screw deleted
    arm = P("arm", "Arm", None, (0, 0, arm_z), children=[
        P("link", "Link", "link" if rev == "A" else "link_long", (0, 0, 0), "blue"),   # shape changed
        *screws])
    grip = P("gripper", "Gripper" if rev == "A" else "EndEffector", "gripper", (0, 0, 150), "accent")  # renamed
    return [P("base", "Base", "base", (0, 0, 0), "housing"), arm, grip]


CASES = [
    Case("gearbox", "Shape change, rename, move inside a same-name group, delete, add.", "Gearbox",
         gearbox_a(), gearbox_b()),
    Case("gearbox_uuid", "Same changes as `gearbox`, with explicit occurrence UUIDs.", "Gearbox",
         gearbox_a(), gearbox_b(), explicit_ids=True),
    Case("delete_middle", "Delete a bolt in the MIDDLE of a same-name group (order-based names shift).", "Gearbox",
         gearbox_a(), [p for p in gearbox_a() if p.id != "bolt_2"]),
    Case("reorder", "Same parts, different order in the file.", "Gearbox",
         gearbox_a(), list(reversed(gearbox_a()))),
    Case("instances", "Shared bolt definition, 4 -> 6 instances.", "Plate",
         [P("base", "Base", "base", (0, 0, 0), "housing")] +
         [P(f"bolt_{i}", "Bolt", "bolt", (x, 30, 5), "dark", shared=True) for i, x in enumerate([-45, -15, 15, 45], 1)],
         [P("base", "Base", "base", (0, 0, 0), "housing")] +
         [P(f"bolt_{i}", "Bolt", "bolt", (x, 30, 5), "dark", shared=True) for i, x in enumerate([-45, -15, 15, 45], 1)] +
         [P(f"bolt_{i}", "Bolt", "bolt", (x, -30, 5), "dark", shared=True) for i, x in ((5, -45), (6, 45))]),
    Case("replaced", "A part is replaced by a DIFFERENT part with the same unique name; another part moves.", "Box",
         [P("base", "Base", "base", (0, 0, 0), "housing"), P("cover_a", "Cover", "cover_plate", (0, 0, 20), "blue"),
          P("bracket", "Bracket", "bracket", (30, 0, 10), "green")],
         [P("base", "Base", "base", (0, 0, 0), "housing"), P("cover_b", "Cover", "cover_dome", (0, 0, 40), "accent"),
          P("bracket", "Bracket", "bracket", (35, 0, 10), "green")]),
    Case("nested", "Sub-assembly moved; inside it a part changes shape and a middle screw is deleted; a part is renamed.",
         "Robot", robot("A"), robot("B")),
    Case("nested_uuid", "Same changes as `nested`, with explicit occurrence UUIDs (sub-assembly included).",
         "Robot", robot("A"), robot("B"), explicit_ids=True),
    Case("uuid_replaced", "Explicit UUIDs: a part is replaced by a new part (new UUID) of the same name, shape and place.",
         "Device", [P("base", "Base", "base", (0, 0, 0), "housing"), P("sensor_a", "Sensor", "sensor", (0, 0, 5), "accent")],
         [P("base", "Base", "base", (0, 0, 0), "housing"), P("sensor_b", "Sensor", "sensor", (0, 0, 5), "accent")],
         explicit_ids=True),
]


# ------------------------------------------------------------------ build + export
def build(case: Case, parts: list[P], path: Path) -> None:
    counter = iter(range(1, 10_000))
    tagged: dict[str, str] = {}  # unique cadquery name -> logical id
    shared_defs: dict[str, cq.Assembly] = {}

    def add(parent: cq.Assembly, p: P) -> None:
        uname = f"{p.name}__{next(counter)}"
        tagged[uname] = p.id
        loc = cq.Location(cq.Vector(*p.pos))
        if p.children:
            sub = cq.Assembly(name=uname)
            for c in p.children:
                add(sub, c)
            parent.add(sub, name=uname, loc=loc)
        elif p.shared:
            d = shared_defs.setdefault(p.shape, cq.Assembly(SHAPES[p.shape](), name=f"{p.name}__def{len(shared_defs)}",
                                                            color=cq.Color(*COLORS[p.color])))
            parent.add(d, name=uname, loc=loc)
        else:
            parent.add(SHAPES[p.shape](), name=uname, loc=loc, color=cq.Color(*COLORS[p.color]))

    asm = cq.Assembly(name=case.root)
    for p in parts:
        add(asm, p)
    asm.export(str(path))
    text = path.read_text()
    if case.explicit_ids:
        extra = []
        # An empty NAUO name (CadQuery writes one for sub-assemblies) is resolved through the
        # related PRODUCT_DEFINITION -> FORMATION -> PRODUCT name.
        ents = dict(re.findall(r"^#(\d+) = (.*);$", text, re.M))
        def product_name(pd: str) -> str:
            form = re.search(r"#(\d+),#\d+\)$", ents[pd]).group(1)
            prod = re.search(r"#(\d+)\)$", ents[form]).group(1)
            return re.match(r"PRODUCT\('([^']*)'", ents[prod]).group(1)
        for n, nm, related in re.findall(
                r"#(\d+) = NEXT_ASSEMBLY_USAGE_OCCURRENCE\('[^']*','([^']*)','[^']*',#\d+,#(\d+)", text):
            nm = nm or product_name(related)
            if nm in tagged:
                u = uuid.uuid5(UUID_NS, tagged[nm])
                extra.append(f"#{900000 + int(n)} = V5_UUID_ATTRIBUTE('{u}',((#{n})));")
        text = text.replace("ENDSEC;\nEND-ISO-10303-21;", "\n".join(extra) + "\nENDSEC;\nEND-ISO-10303-21;")
    text = re.sub(r"'([A-Za-z_]+?)__(?:def)?\d+'", r"'\1'", text)  # duplicate names on purpose
    # Fixed header timestamp, so regenerating does not change files for no reason. (OCCT may still
    # write STYLED_ITEM entities in a different order between runs; the geometry and names do not change.)
    text = re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2026-01-01T00:00:00'", text, count=1)
    path.write_text(text)


def flatten(parts: list[P], parent: str | None = None) -> list[dict]:
    out = []
    for p in parts:
        out.append({"id": p.id, "name": p.name, "parent": parent, "pos": list(p.pos),
                    "kind": "assembly" if p.children else "part"})
        out += flatten(p.children, p.id)
    return out


def main() -> None:
    for case in CASES:
        d = OUT / case.name
        d.mkdir(parents=True, exist_ok=True)
        build(case, case.rev_a, d / "revA.step")
        build(case, case.rev_b, d / "revB.step")
        a, b = flatten(case.rev_a), flatten(case.rev_b)
        ids_a, ids_b = {x["id"] for x in a}, {x["id"] for x in b}
        truth = {
            "case": case.name, "description": case.description, "root": case.root,
            "explicit_ids": case.explicit_ids,
            "note": "Ground truth by construction. Same id = same physical part. pos is relative to the parent.",
            "revA": a, "revB": b,
            "kept": sorted(ids_a & ids_b), "deleted": sorted(ids_a - ids_b), "added": sorted(ids_b - ids_a),
        }
        (d / "truth.json").write_text(json.dumps(truth, indent=2) + "\n")
        print("wrote", d)


if __name__ == "__main__":
    main()
