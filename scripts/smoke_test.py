"""Environment smoke test. Not a converter.

Checks that the pinned environment can:
  1. import OCP (OCCT), cadquery and pxr (OpenUSD);
  2. read a committed STEP file through OCCT XDE and see the expected part names;
  3. read the public test assets (testdata/assets) and match them against manifest.json
     (bounding boxes, leaf occurrences, shared definitions);
  4. write a USD stage with explicit units / up axis, reopen it, and read the values back.

Exit code 0 on success, 1 on any failed check.
Usage: pixi run smoke   (or: pixi run python scripts/smoke_test.py [step_file])
"""
import json
import platform
import sys
import tempfile
from collections import Counter
from pathlib import Path

STEP = Path(sys.argv[1] if len(sys.argv) > 1 else "testdata/pair_v0/gearbox_revA.step")
ASSETS = Path("testdata/assets")
# Ground truth for gearbox_revA.step (scripts/gen_step_pair.py).
EXPECTED_NAMES = Counter({"Housing": 1, "Shaft": 1, "Bearing": 2, "Bolt": 4})

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def read_part_names(path: Path) -> Counter:
    """Names of leaf component occurrences in the STEP assembly, via XDE."""
    return Counter(name for name, _ in read_leaf_occurrences(path))


def read_leaf_occurrences(path: Path) -> list:
    """(occurrence name, referred definition label entry) for each leaf occurrence, via XDE."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence, TDF_Tool
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.Transfer(doc):
        raise RuntimeError(f"STEP read failed: {path}")

    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def name_of(label) -> str:
        attr = TDataStd_Name()
        return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), attr) else ""

    def entry(label) -> str:
        s = TCollection_AsciiString()
        TDF_Tool.Entry_s(label, s)
        return s.ToCString()

    leaves: list = []

    def walk(label) -> None:
        comps = TDF_LabelSequence()
        tool.GetComponents_s(label, comps, False)
        for i in range(1, comps.Length() + 1):
            comp = comps.Value(i)
            ref = TDF_Label()
            tool.GetReferredShape_s(comp, ref)
            if tool.IsAssembly_s(ref):
                walk(ref)
            else:
                leaves.append((name_of(comp) or name_of(ref), entry(ref)))

    roots = TDF_LabelSequence()
    tool.GetFreeShapes(roots)
    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i))
    return leaves


def check_assets() -> None:
    import cadquery as cq

    manifest = json.loads((ASSETS / "manifest.json").read_text())
    for fname, spec in manifest["files"].items():
        path = ASSETS / fname
        if spec["kind"] == "part":
            shape = cq.importers.importStep(str(path)).val()
            bb = shape.BoundingBox()
            got = [round(bb.xlen, 3), round(bb.ylen, 3), round(bb.zlen, 3)]
            check(shape.isValid() and got == spec["bbox_mm"], f"{fname}: valid, bbox {spec['bbox_mm']} (got {got})")
        else:
            leaves = read_leaf_occurrences(path)
            names = Counter(n for n, _ in leaves)
            check(names == Counter(spec["leaf_occurrences"]), f"{fname}: leaf occurrences match manifest (got {dict(names)})")
            for shared in spec["shared_definitions"]:
                refs = {ref for n, ref in leaves if n in shared["occurrences"]}
                check(len(refs) == 1, f"{fname}: {len(shared['occurrences'])} occurrences share one definition (got {len(refs)})")


def usd_roundtrip() -> tuple:
    from pxr import Sdf, Usd, UsdGeom

    with tempfile.TemporaryDirectory() as d:
        path = str(Path(d) / "smoke.usda")
        st = Usd.Stage.CreateNew(path)
        UsdGeom.SetStageMetersPerUnit(st, UsdGeom.LinearUnits.millimeters)
        UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
        root = UsdGeom.Xform.Define(st, "/Root")
        st.SetDefaultPrim(root.GetPrim())
        UsdGeom.Xform.Define(st, "/Root/Part").AddTranslateOp().Set((1.0, 2.0, 3.0))
        st.GetRootLayer().Save()

        st2 = Usd.Stage.Open(path)
        part = st2.GetPrimAtPath(Sdf.Path("/Root/Part"))
        t = UsdGeom.XformCache().GetLocalToWorldTransform(part).ExtractTranslation() if part else None
        return (
            UsdGeom.GetStageMetersPerUnit(st2),
            UsdGeom.GetStageUpAxis(st2),
            st2.GetDefaultPrim().GetPath().pathString,
            tuple(t) if t is not None else None,
        )


def main() -> int:
    import cadquery
    import OCP  # noqa: F401
    from pxr import Usd

    print(f"platform {platform.system()} {platform.machine()} python {platform.python_version()}")
    print(f"cadquery {cadquery.__version__}  usd {'.'.join(map(str, Usd.GetVersion()))}")

    check(STEP.is_file(), f"STEP file exists: {STEP}")
    if STEP.is_file():
        names = read_part_names(STEP)
        print(f"     parts read: {dict(names)}")
        if STEP.name == "gearbox_revA.step":
            check(names == EXPECTED_NAMES, f"part names match ground truth {dict(EXPECTED_NAMES)}")
        else:
            check(sum(names.values()) > 0, "at least one part read")

    check((ASSETS / "manifest.json").is_file(), f"asset manifest exists: {ASSETS / 'manifest.json'}")
    if (ASSETS / "manifest.json").is_file():
        check_assets()

    mpu, up, default_prim, t = usd_roundtrip()
    check(mpu == 0.001, f"metersPerUnit round-trips as 0.001 (got {mpu})")
    check(up == "Z", f"upAxis round-trips as Z (got {up})")
    check(default_prim == "/Root", f"defaultPrim is /Root (got {default_prim})")
    check(t == (1.0, 2.0, 3.0), f"translate round-trips (got {t})")

    print("SMOKE " + ("FAILED: " + "; ".join(failures) if failures else "PASSED"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
