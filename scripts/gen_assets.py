"""Generate the public test assets (plate, flange, shaft, small assembly) with a manifest.

Purely synthetic: every shape is built here from primitives. No third-party or customer data.
Units: mm. Licensed with the repository (Apache-2.0).
Usage: pixi run gen-assets [outdir]   (default: testdata/assets)

The STEP files carry a timestamp in their header, so regenerating them changes the bytes
but not the content. The manifest is the ground truth that tests check against.
"""
import json
import sys
from pathlib import Path

import cadquery as cq

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "testdata/assets")


def plate() -> cq.Workplane:
    """100 x 60 x 5 plate with four 6.6 mm through holes."""
    return (
        cq.Workplane("XY").box(100, 60, 5)
        .faces(">Z").workplane()
        .rect(80, 40, forConstruction=True).vertices().hole(6.6)
    )


def flange() -> cq.Workplane:
    """Ø80 x 10 flange with a Ø40 x 15 hub, Ø20 bore and six Ø8 holes on a Ø60 PCD."""
    return (
        cq.Workplane("XY").circle(40).extrude(10)
        .faces(">Z").workplane().circle(20).extrude(15)
        .faces(">Z").workplane().hole(20)
        .faces("<Z").workplane().polarArray(30, 0, 360, 6).hole(8)
    )


def shaft() -> cq.Workplane:
    """Stepped shaft: Ø16 x 40, Ø20 x 60, Ø16 x 40 (total 140), with 1 mm chamfers on the ends."""
    return (
        cq.Workplane("XY").circle(8).extrude(40)
        .faces(">Z").workplane().circle(10).extrude(60)
        .faces(">Z").workplane().circle(8).extrude(40)
        .faces(">Z or <Z").edges().chamfer(1)
    )


def bolt() -> cq.Workplane:
    """Simplified M6 bolt: hex-ish head (cylinder Ø10 x 4) + shank Ø6 x 16."""
    return cq.Workplane("XY").circle(5).extrude(4).faces("<Z").workplane().circle(3).extrude(16)


# Single source of truth for the assembly layout: used to build it AND written to the manifest.
# name -> (translation mm, colour as given to CadQuery / written to STEP, i.e. sRGB-ish 0..1)
ASSEMBLY_LAYOUT = {
    "Plate": ((0, 0, 0), (0.6, 0.6, 0.65)),
    "Flange": ((0, 0, 2.5), (0.7, 0.5, 0.3)),
    "Shaft": ((0, 0, -30), (0.8, 0.8, 0.8)),
    "Bolt_1": ((40, 20, 2.5), (0.2, 0.2, 0.2)),
    "Bolt_2": ((40, -20, 2.5), (0.2, 0.2, 0.2)),
    "Bolt_3": ((-40, 20, 2.5), (0.2, 0.2, 0.2)),
    "Bolt_4": ((-40, -20, 2.5), (0.2, 0.2, 0.2)),
}


def small_assembly() -> cq.Assembly:
    """Plate + flange + shaft + four bolts.

    The bolts reuse ONE shared definition (one STEP product, four occurrences), so converters
    can instance them. Occurrence names are distinct (Bolt_1..4); cadquery names the shared
    product after the first occurrence ("Bolt_1"), not after the sub-assembly. See the manifest.
    """
    L = ASSEMBLY_LAYOUT
    bolt_def = cq.Assembly(bolt(), name="Bolt", color=cq.Color(*L["Bolt_1"][1]))
    a = cq.Assembly(name="SmallAssembly")
    for name, shape in (("Plate", plate()), ("Flange", flange()), ("Shaft", shaft())):
        a.add(shape, name=name, loc=cq.Location(cq.Vector(*L[name][0])), color=cq.Color(*L[name][1]))
    for name in ("Bolt_1", "Bolt_2", "Bolt_3", "Bolt_4"):
        a.add(bolt_def, name=name, loc=cq.Location(cq.Vector(*L[name][0])))
    return a


MANIFEST = {
    "note": "Synthetic public test assets. Ground truth by construction. Units: mm.",
    "generator": "scripts/gen_assets.py",
    "files": {
        "plate.step": {"kind": "part", "bbox_mm": [100, 60, 5], "through_holes": 4},
        "flange.step": {"kind": "part", "bbox_mm": [80, 80, 25], "through_holes": 7},
        "shaft.step": {"kind": "part", "bbox_mm": [20, 20, 140]},
        "small_assembly.step": {
            "kind": "assembly",
            "root": "SmallAssembly",
            "leaf_occurrences": {name: 1 for name in ASSEMBLY_LAYOUT},
            "placements_mm": {name: list(t) for name, (t, _) in ASSEMBLY_LAYOUT.items()},
            "colors_step_srgb": {name: list(c) for name, (_, c) in ASSEMBLY_LAYOUT.items()},
            # cadquery names the shared product after the FIRST occurrence that adds it ("Bolt_1").
            "shared_definitions": [{"product_name": "Bolt_1", "occurrences": ["Bolt_1", "Bolt_2", "Bolt_3", "Bolt_4"]}],
        },
    },
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(plate(), str(OUT / "plate.step"))
    cq.exporters.export(flange(), str(OUT / "flange.step"))
    cq.exporters.export(shaft(), str(OUT / "shaft.step"))
    small_assembly().export(str(OUT / "small_assembly.step"))
    (OUT / "manifest.json").write_text(json.dumps(MANIFEST, indent=2) + "\n")
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
