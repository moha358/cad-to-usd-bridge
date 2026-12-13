"""Held-edit tools (`cad2usd held`, `cad2usd backups`) and transform/visibility edits across a re-import."""
import json

import pytest
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt

from cad_to_usd_bridge.cli import main
from cad_to_usd_bridge.held import HeldEditError, drop_held, list_backups, list_held, restore_backup, restore_held
from cad_to_usd_bridge.project import ProjectFiles, update

from conftest import ROOT

GEARBOX = ROOT / "testdata" / "pairs" / "gearbox"
EDITS = """#usda 1.0
over "Gearbox"
{
    def Scope "UserLooks"
    {
        def Material "Red"
        {
        }
    }

    over "Bearing_1" (
        prepend apiSchemas = ["MaterialBindingAPI"]
    )
    {
        rel material:binding = </Gearbox/UserLooks/Red>
        token visibility = "invisible"
        custom string test:note = "bearing top"
    }

    over "Bolt_3"
    {
        custom string test:note = "bolt 3"
    }

    over "Bearing"
    {
        token visibility = "invisible"
    }
}
"""


@pytest.fixture
def held(tmp_path):
    """Gearbox Rev A with edits, re-imported to Rev B: Bearing_1 (ambiguous) and Bolt_3 (removed) are held."""
    files = ProjectFiles(tmp_path / "model.usda")
    update(GEARBOX / "revA.step", files.root)
    files.edits.write_text(EDITS)
    update(GEARBOX / "revB.step", files.root)
    return files


def _stage(files):
    return Usd.Stage.Open(str(files.root))


def test_list_held(held):
    h = {x["path"]: x for x in list_held(held)}
    assert set(h) == {"/Gearbox/Bearing_1", "/Gearbox/Bolt_3"}
    assert h["/Gearbox/Bearing_1"]["status"] == "ambiguous" and h["/Gearbox/Bearing_1"]["candidates"] == ["Bearing"]
    assert h["/Gearbox/Bolt_3"]["status"] == "removed" and h["/Gearbox/Bolt_3"]["revision"] == 2
    assert sorted(h["/Gearbox/Bearing_1"]["properties"]) == ["material:binding", "test:note", "visibility"]


def test_restore_to_a_new_path(held):
    plan = restore_held(held, "/Gearbox/Bearing_1", "/Gearbox/Bearing_2")
    assert not plan["merged"] and (held.root.parent / plan["backup"] / held.quarantine.name).is_file()
    stage = _stage(held)
    prim = stage.GetPrimAtPath("/Gearbox/Bearing_2")
    assert UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0].GetPath() == "/Gearbox/UserLooks/Red"
    assert prim.GetAttribute("visibility").Get() == UsdGeom.Tokens.invisible
    edits = Sdf.Layer.FindOrOpen(str(held.edits))
    assert "cadBridgeQuarantine" not in edits.GetPrimAtPath("/Gearbox/Bearing_2").customData
    assert [x["path"] for x in list_held(held)] == ["/Gearbox/Bolt_3"]


def test_restore_merges_and_stops_on_conflict(held):
    before = (held.edits.read_bytes(), held.quarantine.read_bytes())
    with pytest.raises(HeldEditError, match="visibility"):
        restore_held(held, "/Gearbox/Bearing_1", "/Gearbox/Bearing")
    assert (held.edits.read_bytes(), held.quarantine.read_bytes()) == before
    assert not list(held.backups.glob("*-held*"))
    # remove the conflict: the merge adds what the target does not have and keeps the rest
    e = Sdf.Layer.FindOrOpen(str(held.edits))
    e.Reload()
    e.GetPrimAtPath("/Gearbox/Bearing").RemoveProperty(e.GetPrimAtPath("/Gearbox/Bearing").properties["visibility"])
    Sdf.AttributeSpec(e.GetPrimAtPath("/Gearbox/Bearing"), "test:mine", Sdf.ValueTypeNames.String).default = "kept"
    e.Save()
    plan = restore_held(held, "/Gearbox/Bearing_1", "/Gearbox/Bearing")
    assert plan["merged"] and plan["overwritten"] == []
    stage = _stage(held)
    prim = stage.GetPrimAtPath("/Gearbox/Bearing")
    assert prim.GetAttribute("test:mine").Get() == "kept"
    assert prim.GetAttribute("test:note").Get() == "bearing top"
    assert "MaterialBindingAPI" in prim.GetAppliedSchemas()


def test_restore_overwrite(held):
    plan = restore_held(held, "/Gearbox/Bearing_1", "/Gearbox/Bearing", overwrite=True)
    assert plan["overwritten"] == ["visibility"]
    stage = _stage(held)
    assert stage.GetPrimAtPath("/Gearbox/Bearing").GetAttribute("test:note").Get() == "bearing top"


def test_restore_refuses_retired_or_unknown_targets(held):
    for target in ("/Gearbox/Bolt_3", "/Gearbox/Nope"):  # retired, never existed
        with pytest.raises(HeldEditError, match="not an occurrence"):
            restore_held(held, "/Gearbox/Bearing_1", target)
    with pytest.raises(HeldEditError, match="not a held edit"):
        restore_held(held, "/Gearbox/Housing", "/Gearbox/Bearing_2")


def test_dry_run_writes_nothing(held):
    before = sorted(p.name for p in held.root.parent.rglob("*"))
    data = held.edits.read_bytes(), held.quarantine.read_bytes()
    restore_held(held, "/Gearbox/Bearing_1", "/Gearbox/Bearing_2", dry_run=True)
    drop_held(held, "/Gearbox/Bolt_3", dry_run=True)
    assert sorted(p.name for p in held.root.parent.rglob("*")) == before
    assert (held.edits.read_bytes(), held.quarantine.read_bytes()) == data


def test_drop(held):
    drop_held(held, "/Gearbox/Bolt_3")
    assert [x["path"] for x in list_held(held)] == ["/Gearbox/Bearing_1"]
    drop_held(held, "/Gearbox/Bearing_1")
    assert list_held(held) == []
    q = Sdf.Layer.FindOrOpen(str(held.quarantine))
    assert list(q.pseudoRoot.nameChildren.keys()) == []


def test_child_overs_must_land_on_occurrences(tmp_path):
    """A held edit whose child `over`s have no counterpart under the target is refused (orphan prims)."""
    files = ProjectFiles(tmp_path / "model.usda")
    update(GEARBOX / "revA.step", files.root)
    child = '        custom string test:note = "bearing top"\n\n        over "Extra"\n        {\n        }\n'
    files.edits.write_text(EDITS.replace('        custom string test:note = "bearing top"\n', child))
    update(GEARBOX / "revB.step", files.root)
    with pytest.raises(HeldEditError, match="Bearing_2/Extra"):
        restore_held(files, "/Gearbox/Bearing_1", "/Gearbox/Bearing_2")
    drop_held(files, "/Gearbox/Bearing_1/Extra")  # a prim below a held edit can be handled on its own
    restore_held(files, "/Gearbox/Bearing_1", "/Gearbox/Bearing_2")
    stage = _stage(files)
    assert stage.GetPrimAtPath("/Gearbox/Bearing_2").GetAttribute("test:note").Get() == "bearing top"
    assert not stage.GetPrimAtPath("/Gearbox/Bearing_2/Extra")


def test_backup_restore(held):
    names = [b["name"] for b in list_backups(held)]
    assert names == ["001"]
    with pytest.raises(HeldEditError, match="not the file"):
        restore_backup(held, "001", GEARBOX / "revB.step")
    report = restore_backup(held, "001", GEARBOX / "revA.step")
    assert report["revision"] == 3 and report["restored_from_backup"] == "001"
    assert report["summary"].get("ambiguous", 0) == 0 and report["summary"]["edits_quarantined"] == 0
    stage = _stage(held)
    assert stage.GetPrimAtPath("/Gearbox/Bearing_1").GetAttribute("test:note").Get() == "bearing top"
    assert stage.GetPrimAtPath("/Gearbox/Bolt_3").GetAttribute("test:note").Get() == "bolt 3"
    assert not held.quarantine.exists()
    saved = held.root.parent / report["saved_before_restore"]
    assert (saved / held.quarantine.name).is_file() and saved.name == "002-before-restore"


# ------------------------------------------------------------------ transform edits and CAD moves
def _offset(files, path, absolute=False):
    e = Sdf.Layer.FindOrOpen(str(files.edits))
    e.Reload()
    spec = Sdf.CreatePrimInLayer(e, path)
    spec.specifier = Sdf.SpecifierOver
    if absolute:
        Sdf.AttributeSpec(spec, "xformOp:transform", Sdf.ValueTypeNames.Matrix4d).default = Gf.Matrix4d(1.0)
    else:
        Sdf.AttributeSpec(spec, "xformOp:translate:edit", Sdf.ValueTypeNames.Double3).default = Gf.Vec3d(0, 0, 5)
        Sdf.AttributeSpec(spec, "xformOpOrder", Sdf.ValueTypeNames.TokenArray,
                          variability=Sdf.VariabilityUniform).default = Vt.TokenArray(["xformOp:transform", "xformOp:translate:edit"])
    e.Save()


def test_identity_placements_are_authored(tmp_path):
    files = ProjectFiles(tmp_path / "model.usda")
    update(GEARBOX / "revA.step", files.root)
    stage = _stage(files)
    for r in json.loads(files.partmap.read_text())["occurrences"]:
        if r["parent"]:
            ops = UsdGeom.Xformable(stage.GetPrimAtPath(r["path"])).GetOrderedXformOps()
            assert [o.GetOpName() for o in ops] == ["xformOp:transform"], r["path"]


def test_offset_edit_keeps_cad_moves_and_absolute_edit_is_flagged(tmp_path):
    case = ROOT / "testdata" / "pairs" / "gearbox_uuid"  # a part moved by the CAD, matched by UUID
    files = ProjectFiles(tmp_path / "model.usda")
    update(case / "revA.step", files.root)
    paths = [r["path"] for r in json.loads(files.partmap.read_text())["occurrences"] if r["kind"] == "part"]
    probe = update(case / "revB.step", files.root, dry_run=True)
    moved = [d["new_path"] for d in probe["decisions"] if d["status"] == "matched" and "moved" in (d.get("changes") or [])]
    assert moved, "the pair has a part moved by the CAD"
    other = next(p for p in paths if p not in moved)
    _offset(files, moved[0])
    _offset(files, other, absolute=True)
    report = update(case / "revB.step", files.root)
    review = {r["path"]: r for r in report["kept_edits_on_changed_parts"]}
    assert review[moved[0]]["edit_overrides_cad_change"] == []
    # absolute edit, but the CAD did not move this part: listed only for its other changes, nothing hidden
    assert review.get(other, {}).get("edit_overrides_cad_change", []) == []
    # composed placement = Rev B CAD placement with the offset on top
    rec = next(r for r in json.loads(files.partmap.read_text())["occurrences"] if r["path"] == moved[0])
    expected = Gf.Matrix4d().SetTranslate(Gf.Vec3d(0, 0, 5)) * Gf.Matrix4d(*rec["transform"])
    assert Gf.IsClose(UsdGeom.Xformable(_stage(files).GetPrimAtPath(moved[0])).GetLocalTransformation(), expected, 1e-9)
    # the same part with an absolute edit is flagged
    _offset(files, moved[0], absolute=True)
    report = update(case / "revA.step", files.root)
    review = {r["path"]: r for r in report["kept_edits_on_changed_parts"]}
    assert review[moved[0]]["edit_overrides_cad_change"] == ["xformOp:transform"]


# ------------------------------------------------------------------ CLI
def test_cli_held_and_backups(held, capsys):
    p = str(held.root)
    assert main(["held", "-p", p]) == 0
    assert "/Gearbox/Bearing_1  [ambiguous" in capsys.readouterr().out
    assert main(["held", "restore", "/Gearbox/Bearing_1", "--to", "/Gearbox/Bearing", "-p", p]) == 2
    assert "already has edits for: visibility" in capsys.readouterr().err
    assert main(["held", "-p", p, "restore", "/Gearbox/Bearing_1", "--to", "/Gearbox/Bearing_2", "-n"]) == 0
    assert "would restore" in capsys.readouterr().out
    assert main(["held", "drop", "/Gearbox/Bolt_3", "-p", p]) == 0
    assert "dropped /Gearbox/Bolt_3" in capsys.readouterr().out
    assert main(["backups", "-p", p]) == 0
    out = capsys.readouterr().out
    assert out.startswith("001  revision 1 (revA.step)") and "002-held" in out
    assert main(["backups", "restore", "001", "--step", str(GEARBOX / "revA.step"), "-p", p]) == 0
    assert "restored backup 001 as revision 3" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["held"])
