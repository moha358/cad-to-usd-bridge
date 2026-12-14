"""Generate revision pairs with FreeCAD, edited the way a user edits a document.

Run with FreeCAD's own interpreter, not the pixi environment:

    /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd scripts/gen_freecad_pairs.py

(set OUT_DIR to write somewhere other than testdata/freecad_pairs). For each case:
build an assembly, export Rev A, save and reopen the document, apply the case's edits,
export Rev B. Ground truth comes from FreeCAD's internal object names, which survive edits and
are NOT written to the STEP file; labels (what the STEP file carries as names) are whatever
FreeCAD makes of them, including its automatic suffixes for duplicate labels.

Geometry is made from primitives here: synthetic and self-made, like the rest of testdata.
"""
import json
import os
import re
from pathlib import Path

import FreeCAD as App
import Import
import Part

HERE = Path(os.environ.get("REPO", Path(__file__).resolve().parents[1]))
OUT = Path(os.environ.get("OUT_DIR", HERE / "testdata" / "freecad_pairs"))
SCHEMES = {"ap214": "AP214IS", "ap242": "AP242DIS"}


def set_scheme(scheme: str) -> None:
    """The STEP schema OCCT writes (FreeCAD's preference is read only at start-up)."""
    Part.setStaticValue("write.step.schema", SCHEMES[scheme])


def at(x, y, z):
    return App.Placement(App.Vector(x, y, z), App.Rotation())


def solid(doc, container, name, label, shape, pos):
    o = doc.addObject("Part::Feature", name)
    o.Shape = shape
    o.Label = label
    o.Placement = at(*pos)
    container.addObject(o)
    return o


def link(doc, container, name, label, target, pos):
    o = doc.addObject("App::Link", name)
    o.LinkedObject = target
    o.Label = label
    o.Placement = at(*pos)
    container.addObject(o)
    return o


def gearbox(doc):
    """Root 'Gearbox' (App::Part) with a Motor sub-assembly and four linked bolts."""
    root = doc.addObject("App::Part", "Gearbox")
    root.Label = "Gearbox"
    lib = doc.addObject("App::DocumentObjectGroup", "Library")  # link targets, not exported
    bolt = doc.addObject("Part::Feature", "BoltShape")
    bolt.Shape = Part.makeCylinder(3, 20)
    bolt.Label = "BoltShape"
    screw = doc.addObject("Part::Feature", "ScrewShape")
    screw.Shape = Part.makeCylinder(1.5, 8)
    screw.Label = "ScrewShape"
    lib.addObjects([bolt, screw])

    solid(doc, root, "Housing", "Housing", Part.makeBox(120, 60, 10), (0, 0, 0))
    solid(doc, root, "Shaft", "Shaft", Part.makeCylinder(5, 80), (60, 30, 10))
    solid(doc, root, "Cover", "Cover", Part.makeBox(40, 60, 4), (0, 0, 40))
    solid(doc, root, "Bracket", "Bracket", Part.makeBox(10, 30, 30), (110, 15, 10))
    for i, x in enumerate((15, 40, 80, 105)):
        link(doc, root, f"Bolt{i + 1}", "Bolt", bolt, (x, 5, 10))
    motor = doc.addObject("App::Part", "Motor")
    motor.Label = "Motor"
    motor.Placement = at(20, 30, 10)
    root.addObject(motor)
    solid(doc, motor, "Stator", "Stator", Part.makeCylinder(12, 25), (0, 0, 0))
    for i, x in enumerate((-8, 8)):
        link(doc, motor, f"MotorScrew{i + 1}", "Screw", screw, (x, 0, 25))
    return root


def edits_gearbox(doc):
    """Delete the 2nd bolt, rename Cover, move Shaft, change Bracket's shape, add a Washer."""
    doc.removeObject("Bolt2")
    doc.getObject("Cover").Label = "Lid"
    doc.getObject("Shaft").Placement = at(60, 30, 15)
    bracket = doc.getObject("Bracket")
    keep = bracket.Placement
    bracket.Shape = Part.makeBox(10, 30, 45)  # assigning a shape also resets the placement in FreeCAD
    bracket.Placement = keep
    solid(doc, doc.getObject("Gearbox"), "Washer", "Washer", Part.makeCylinder(6, 1), (60, 30, 9))


def edits_bolt_reuse(doc):
    """Delete the 2nd bolt and add a new bolt elsewhere, labelled 'Bolt' like the others (FreeCAD makes it Bolt004)."""
    doc.removeObject("Bolt2")
    link(doc, doc.getObject("Gearbox"), "Bolt5", "Bolt", doc.getObject("BoltShape"), (60, 55, 10))


def edits_bolt_reuse_last(doc):
    """Delete the last bolt and add a new bolt elsewhere: FreeCAD gives the new one the deleted
    bolt's label, because it continues from the highest suffix still in use."""
    doc.removeObject("Bolt4")
    link(doc, doc.getObject("Gearbox"), "Bolt5", "Bolt", doc.getObject("BoltShape"), (60, 55, 10))


def edits_move_one_bolt(doc):
    """Move one bolt (the same physical part) to a new hole; nothing else changes."""
    doc.getObject("Bolt3").Placement = at(80, 55, 10)


def edits_relabel_all(doc):
    """Rename every bolt, as a user might when tidying the tree; nothing moves."""
    for i, name in enumerate(("Bolt1", "Bolt2", "Bolt3", "Bolt4")):
        doc.getObject(name).Label = f"M6 Bolt {i + 1}"


CASES = {
    "fc_gearbox": (gearbox, edits_gearbox, "ap214",
                   "FreeCAD: delete the 2nd of four linked bolts, rename, move, shape change, add (AP214)."),
    "fc_gearbox_ap242": (gearbox, edits_gearbox, "ap242",
                         "FreeCAD: as fc_gearbox, exported with the AP242 scheme."),
    "fc_bolt_reuse": (gearbox, edits_bolt_reuse, "ap214",
                      "FreeCAD: delete the 2nd bolt, add a new bolt elsewhere (FreeCAD labels it Bolt004)."),
    "fc_bolt_reuse_last": (gearbox, edits_bolt_reuse_last, "ap214",
                           "FreeCAD: delete the last bolt, add a new bolt elsewhere; it gets the deleted bolt's label."),
    "fc_bolt_moved": (gearbox, edits_move_one_bolt, "ap214",
                      "FreeCAD: move one of four linked bolts to a new hole; it is the same part."),
    "fc_relabel": (gearbox, edits_relabel_all, "ap214",
                   "FreeCAD: rename every bolt; nothing moves."),
}


def entries(doc, root):
    """Ground truth: every exported occurrence below the root, keyed by FreeCAD's internal name."""
    out = []

    def walk(container, parent_id):
        for o in container.Group:
            if o.TypeId == "App::Part":
                kind = "assembly"
            elif o.TypeId in ("App::Link", "Part::Feature"):
                kind = "part"
            else:
                continue
            p = o.Placement.Base
            out.append({"id": o.Name, "name": o.Label, "parent": parent_id,
                        "pos": [round(p.x, 6), round(p.y, 6), round(p.z, 6)], "kind": kind})
            if kind == "assembly":
                walk(o, o.Name)

    walk(root, None)
    return out


def export(doc, root, path):
    Import.export([root], str(path))
    # Fixed header timestamp, as in gen_revision_pairs.py, so regenerating changes nothing needlessly.
    text = Path(path).read_text()
    Path(path).write_text(re.sub(r"(FILE_NAME\('[^']*',)'[^']*'", r"\1'2026-01-01T00:00:00'", text, count=1))


def build(case, make, edit, scheme, description):
    d = OUT / case
    d.mkdir(parents=True, exist_ok=True)
    set_scheme(scheme)
    doc = App.newDocument(case)
    root = make(doc)
    doc.recompute()
    export(doc, root, d / "revA.step")
    a = entries(doc, root)
    fcstd = d / "_work.FCStd"
    doc.saveAs(str(fcstd))
    App.closeDocument(doc.Name)

    doc = App.openDocument(str(fcstd))  # a later editing session
    edit(doc)
    doc.recompute()
    root = doc.getObject("Gearbox")
    export(doc, root, d / "revB.step")
    b = entries(doc, root)
    App.closeDocument(doc.Name)
    fcstd.unlink()

    ids_a, ids_b = {e["id"] for e in a}, {e["id"] for e in b}
    truth = {
        "case": case, "description": description, "root": "Gearbox", "explicit_ids": False,
        "note": "Ground truth from FreeCAD internal object names (stable across edits, not exported). "
                "Same id = same physical part. pos is relative to the parent.",
        "generator": f"FreeCAD {'.'.join(App.Version()[:3])}, OCCT {Part.OCC_VERSION}, scheme {SCHEMES[scheme]}",
        "revA": a, "revB": b,
        "kept": sorted(ids_a & ids_b), "deleted": sorted(ids_a - ids_b), "added": sorted(ids_b - ids_a),
    }
    (d / "truth.json").write_text(json.dumps(truth, indent=2) + "\n")


for case, spec in CASES.items():
    build(case, *spec)
print("wrote", ", ".join(CASES), "to", OUT)
