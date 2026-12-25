"""Layered import / re-import, edit retention and quarantine.

The headline guarantee is tested on every generated revision pair (testdata/pairs):
no edit is ever attached to a different part (mis-inheritance 0), and with explicit
occurrence IDs every maintainable edit is kept.
"""
import json
import shutil
from pathlib import Path

import pytest
from pxr import Sdf, Usd, UsdGeom

from cad_to_usd_bridge.cli import main
from cad_to_usd_bridge.evaluation import evaluate_all
from geometric_ir import Occurrence, PersistentId
from geometric_ir.matching import match_occurrences

from cad_to_usd_bridge.matching import ASSEMBLY_FP, OccRecord, old_tree
from cad_to_usd_bridge.project import ProjectFiles, update
from cad_to_usd_bridge.step_reader import Node, read_step

from conftest import ROOT

PAIRS = ROOT / "testdata" / "pairs"
GEARBOX = PAIRS / "gearbox"


# ------------------------------------------------------------------ evaluation on all pairs
@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return {r["case"]: r for r in evaluate_all(PAIRS, tmp_path_factory.mktemp("eval"))}


def test_all_pairs_are_evaluated(results):
    expected = {d.name for d in PAIRS.iterdir() if (d / "truth.json").is_file()}
    assert set(results) == expected and len(expected) >= 9


def test_no_mis_inheritance(results):
    """No edit ends up on a part it was not made for, in any case."""
    bad = {c: r["details"]["mis_inherited"] for c, r in results.items() if r["mis_inherited"]}
    assert bad == {}


# ------------------------------------------------------------------ pairs exported by FreeCAD
FREECAD_PAIRS = ROOT / "testdata" / "freecad_pairs"


@pytest.fixture(scope="module")
def freecad_results(tmp_path_factory):
    return {r["case"]: r for r in evaluate_all(FREECAD_PAIRS, tmp_path_factory.mktemp("eval_fc"))}


def test_freecad_no_mis_inheritance(freecad_results):
    expected = {d.name for d in FREECAD_PAIRS.iterdir() if (d / "truth.json").is_file()}
    assert set(freecad_results) == expected and len(expected) >= 6
    bad = {c: r["details"]["mis_inherited"] for c, r in freecad_results.items() if r["mis_inherited"]}
    assert bad == {}


def test_freecad_reused_label_is_held(freecad_results):
    """FreeCAD gives a new bolt the deleted last bolt's label; its edits are held, not inherited
    (geometric-ir ADR 0007)."""
    r = freecad_results["fc_bolt_reuse_last"]
    assert r["details"]["held_correct"] == ["Bolt4"] and r["maintained"] == r["maintainable"]


def test_freecad_moved_identical_bolt_is_the_measured_over_hold(freecad_results):
    """The cost of the same rule: a bolt that really moved among identical bolts is held."""
    r = freecad_results["fc_bolt_moved"]
    assert r["details"]["over_held"] == ["Bolt3"] and r["mis_inherited"] == 0


def test_no_edit_silently_dropped(results):
    """Every edit is either on its part, or in the quarantine layer (reported). Nothing vanishes."""
    for c, r in results.items():
        assert r["dropped_unreported"] == 0, (c, r["details"]["dropped_unreported"])
        assert r["lost"] == 0, (c, r["details"]["lost"])


def test_explicit_ids_keep_every_maintainable_edit(results):
    with_ids = [r for r in results.values() if r["explicit_ids"]]
    assert len(with_ids) >= 3
    for r in with_ids:
        assert r["maintained"] == r["maintainable"], (r["case"], r["details"])
        assert r["over_held"] == 0, (r["case"], r["details"]["over_held"])


def test_deleted_or_replaced_parts_are_held_not_reattached(results):
    """A part that is gone (deleted, or replaced by a different part) has its edits held."""
    for case in ("delete_middle", "replaced", "uuid_replaced", "nested", "nested_uuid", "gearbox", "gearbox_uuid"):
        r = results[case]
        assert r["held_correct"] >= 1, (case, r["details"])


def test_baseline_mis_inherits(results):
    """The order-suffixed path baseline does attach edits to wrong parts on these pairs: the
    pairs exercise the failure the matching is meant to prevent."""
    for case in ("delete_middle", "reorder", "nested", "replaced", "uuid_replaced"):
        assert results[case]["baseline"]["mis_inherited"] > 0, case


def test_unchanged_reorder_keeps_everything(results):
    r = results["reorder"]
    assert r["maintained"] == r["maintainable"] and r["held"] == 0


# ------------------------------------------------------------------ reader: nested names and IDs
def _find(node: Node, name: str) -> Node:
    if node.name == name:
        return node
    for c in node.children:
        try:
            return _find(c, name)
        except LookupError:
            pass
    raise LookupError(name)


def test_sub_assembly_name_is_product_name_not_nauo_id():
    """CadQuery writes an empty NAUO name for sub-assemblies; OCCT then names the component by
    the NAUO id ('87'). The reader uses the product name instead."""
    scene = read_step(PAIRS / "nested" / "revA.step")
    assert [c.name for c in scene.root.children] == ["Base", "Arm", "Gripper"]
    assert [c.name for c in _find(scene.root, "Arm").children] == ["Link", "Screw", "Screw", "Screw"]


def test_sub_assembly_uuid_is_read():
    scene = read_step(PAIRS / "nested_uuid" / "revA.step")
    arm = _find(scene.root, "Arm")
    assert arm.uuid is not None and all(c.uuid for c in arm.children)
    uuids = [n.uuid for n in [*scene.root.children, *arm.children]]
    assert len(set(uuids)) == len(uuids)
    assert scene.warnings == []


# ------------------------------------------------------------------ matching rules (unit)
# The rules are geometric-ir's (and tested there); these check the part map -> occurrence tree
# wiring: prim paths as old ids, fingerprints and UUIDs carried over.
def _t(x):
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, x, 0, 0, 1.0]


def _rec(name, fp="f", x=0.0, kind="part", uuid=None, path=None):
    return OccRecord(path or f"/R/{name}_{x:g}", "/R", kind, name, name, fp, _t(x), uuid)


def _new(name, fp="f", x=0.0, uuid=None):
    return name, fp, x, uuid


def _match(old, new):
    """[(old path, status, new x, rule)] for the children of /R."""
    tree, old_fps = old_tree([OccRecord("/R", None, "assembly", "R", None, ASSEMBLY_FP, _t(0)), *old])
    kids = [Occurrence(f"n{i}", name, "part", f"d{i}", tuple(_t(x)), None, "",
                       PersistentId("ap242_uuid", uuid) if uuid else None)
            for i, (name, _, x, uuid) in enumerate(new)]
    new_root = Occurrence("nR", "R", "assembly", None, tuple(_t(0)), None, "", None, kids)
    xs = {f"n{i}": x for i, (_, _, x, _) in enumerate(new)}
    fps = {f"d{i}": fp for i, (_, fp, _, _) in enumerate(new)}
    return [(d.old, d.status, xs.get(d.new), d.rule)
            for d in match_occurrences(tree, new_root, old_fps, fps) if d.rule != "root"]


def test_order_is_not_evidence():
    old = [_rec("Bolt", x=1), _rec("Bolt", x=2), _rec("Bolt", x=3)]
    new = [_new("Bolt", x=3), _new("Bolt", x=1)]  # middle one deleted, order reversed
    got = _match(old, new)
    assert {(o, x) for o, s, x, _ in got if s == "matched"} == {("/R/Bolt_1", 1), ("/R/Bolt_3", 3)}
    assert [(o, s) for o, s, _, _ in got if s != "matched"] == [("/R/Bolt_2", "removed")]


def test_moved_member_of_same_name_group_is_ambiguous():
    got = _match([_rec("Bolt", x=1), _rec("Bolt", x=2)], [_new("Bolt", x=1), _new("Bolt", x=5)])
    assert [o for o, s, _, _ in got if s == "matched"] == ["/R/Bolt_1"]
    assert [(o, s) for o, s, _, _ in got if s not in ("matched", "added")] == [("/R/Bolt_2", "ambiguous")]


def test_unique_name_needs_shape_or_place():
    """Same unique name, but different shape AND different place: a replacement, not a match."""
    got = _match([_rec("Cover", fp="a", x=0)], [_new("Cover", fp="b", x=9)])
    assert [s for _, s, _, _ in got] == ["ambiguous", "added"]


def test_uuid_overrides_everything():
    """With IDs, a new UUID at the same name, shape and place is a different part."""
    got = _match([_rec("Sensor", uuid="u1")], [_new("Sensor", uuid="u2")])
    assert [s for _, s, _, _ in got] == ["removed", "added"]
    got = _match([_rec("Sensor", uuid="u1")], [_new("Renamed", fp="z", x=7, uuid="u1")])
    assert [r for _, s, _, r in got if s == "matched"] == ["uuid"]


# ------------------------------------------------------------------ project files
def _edit(files: ProjectFiles, path: str, value: str) -> None:
    layer = Sdf.Layer.FindOrOpen(str(files.edits))
    spec = Sdf.CreatePrimInLayer(layer, path)
    spec.specifier = Sdf.SpecifierOver
    Sdf.AttributeSpec(spec, "test:note", Sdf.ValueTypeNames.String).default = value
    layer.Save()


def _note(files: ProjectFiles, path: str):
    stage = Usd.Stage.Open(str(files.root))  # keep the stage alive while reading its prims
    attr = stage.GetPrimAtPath(path).GetAttribute("test:note") if stage.GetPrimAtPath(path) else None
    return attr.Get() if attr else None


@pytest.fixture
def project(tmp_path):
    files = ProjectFiles(tmp_path / "model.usda")
    update(GEARBOX / "revA.step", files.root)
    for p in ("/Gearbox/Housing", "/Gearbox/Shaft", "/Gearbox/Bearing_1", "/Gearbox/Bolt_3"):
        _edit(files, p, p)
    return files


def _snapshot(d: Path) -> dict:
    return {p.relative_to(d): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def test_first_import_layout(project):
    layer = Sdf.Layer.FindOrOpen(str(project.root))
    assert list(layer.subLayerPaths) == ["./model.edits.usda", "./model.geom.usda"]
    assert layer.defaultPrim == "Gearbox"
    pm = json.loads(project.partmap.read_text())
    assert pm["revision"] == 1 and pm["retired_paths"] == []
    assert not project.quarantine.exists() and not project.backups.exists()


def test_dry_run_writes_nothing(project):
    before = _snapshot(project.root.parent)
    report = update(GEARBOX / "revB.step", project.root, dry_run=True)
    assert report["dry_run"] and report["summary"]["edits_quarantined"] == 2
    assert _snapshot(project.root.parent) == before


def test_reimport_keeps_moves_and_backs_up(project):
    edits_before = project.edits.read_bytes()
    report = update(GEARBOX / "revB.step", project.root)
    assert _note(project, "/Gearbox/Housing") == "/Gearbox/Housing"   # shape changed, kept (and listed for review)
    assert _note(project, "/Gearbox/Shaft") == "/Gearbox/Shaft"       # renamed to Shaft_Main, kept
    assert [r["path"] for r in report["kept_edits_on_changed_parts"]] == ["/Gearbox/Housing", "/Gearbox/Shaft"]
    # held: ambiguous bearing and deleted bolt; moved out of the edits layer into quarantine
    edits = Sdf.Layer.FindOrOpen(str(project.edits))
    quarantine = Sdf.Layer.FindOrOpen(str(project.quarantine))
    for p in ("/Gearbox/Bearing_1", "/Gearbox/Bolt_3"):
        assert not edits.GetPrimAtPath(p)
        assert quarantine.GetPrimAtPath(p).attributes["test:note"].default == p
    assert quarantine.GetPrimAtPath("/Gearbox/Bearing_1").customData["cadBridgeQuarantine"]["status"] == "ambiguous"
    # backup of the user-owned layer as it was before
    assert (project.backups / "001" / "model.edits.usda").read_bytes() == edits_before
    assert report["backup"] == "model.backups/001"


def test_retired_paths_are_never_reused(project):
    update(GEARBOX / "revB.step", project.root)
    retired = set(json.loads(project.partmap.read_text())["retired_paths"])
    assert retired == {"/Gearbox/Bearing_1", "/Gearbox/Bolt_3"}
    update(GEARBOX / "revA.step", project.root)  # the deleted bolt comes back
    pm = json.loads(project.partmap.read_text())
    paths = {r["path"] for r in pm["occurrences"]}
    assert not paths & retired
    assert set(pm["retired_paths"]) >= retired
    # nothing new appears at the retired paths, so held edits can't come back attached to them
    assert _note(project, "/Gearbox/Bolt_3") is None
    assert (project.backups / "002").is_dir()


def test_same_input_twice_changes_nothing(project):
    update(GEARBOX / "revA.step", project.root)
    s = json.loads(project.report.read_text())["summary"]
    assert s.get("added", 0) == s.get("removed", 0) == s.get("ambiguous", 0) == 0
    assert s["matched"] == 9 and s["edits_quarantined"] == 0
    for p in ("/Gearbox/Housing", "/Gearbox/Bearing_1", "/Gearbox/Bolt_3"):
        assert _note(project, p) == p


def test_cli_update(tmp_path, capsys):
    root = tmp_path / "m.usda"
    assert main(["update", str(GEARBOX / "revA.step"), "-p", str(root)]) == 0
    assert main(["update", str(GEARBOX / "revB.step"), "-p", str(root), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN, nothing written" in out
    assert "? ambiguous /Gearbox/Bearing_1" in out and "- removed   /Gearbox/Bolt_3" in out
    assert json.loads(ProjectFiles(root).partmap.read_text())["revision"] == 1


def test_cli_update_rejects_non_usda(tmp_path):
    with pytest.raises(SystemExit):
        main(["update", str(GEARBOX / "revA.step"), "-p", str(tmp_path / "m.usdc")])


def test_walkthrough_guide(tmp_path):
    """docs/guides/reimport-walkthrough.md, without the DCC: the example edits survive Rev A -> Rev B."""
    from pxr import UsdShade

    pair = PAIRS / "delete_middle"
    files = ProjectFiles(tmp_path / "model.usda")
    update(pair / "revA.step", files.root)
    shutil.copy(ROOT / "docs" / "guides" / "files" / "edits-example.usda", files.edits)
    Sdf.Layer.FindOrOpen(str(files.edits)).Reload()
    update(pair / "revB.step", files.root)

    stage = Usd.Stage.Open(str(files.root))
    found = {}
    for prim in stage.GetPseudoRoot().GetChildren()[0].GetChildren():
        mat, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
        if prim.GetName().startswith("Bolt"):
            t = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()
            found[(round(t[0]), round(t[1]))] = mat.GetPrim().GetName()
    assert found == {(30, 20): "Red", (-30, 20): "Blue", (-30, -20): "Green"}
    quarantine = Sdf.Layer.FindOrOpen(str(files.quarantine))  # keep the layer alive while reading its specs
    held = quarantine.GetPrimAtPath("/Gearbox/Bolt_1")
    assert list(held.relationships["material:binding"].targetPathList.explicitItems) == [Sdf.Path("/Gearbox/UserLooks/Yellow")]


# ------------------------------------------------------------------ assembly-level solids
def test_part_map_origin_reaches_matching():
    """A moved solid of the assembly itself is held: its name alone is not evidence (geometric-ir ADR 0009)."""
    identity = [float(i % 5 == 0) for i in range(16)]

    def records(fingerprint: str) -> list[OccRecord]:
        return [OccRecord("/A", None, "assembly", "A", None, ASSEMBLY_FP, identity),
                OccRecord("/A/Bolt", "/A", "part", "Bolt", "Bolt", fingerprint, identity,
                          origin="assembly_geometry")]

    old_root, old_fps = old_tree(records("here"))
    new_root, new_fps = old_tree(records("elsewhere"))
    bolt = [d for d in match_occurrences(old_root, new_root, old_fps, new_fps) if d.name == "Bolt"]
    assert "matched" not in {d.status for d in bolt}


def test_part_map_records_only_non_component_origin(tmp_path, monkeypatch):
    def read_with_one_solid(*args):
        scene = read_step(*args)
        next(c for c in scene.root.children if c.is_part).origin = "assembly_geometry"
        return scene

    monkeypatch.setattr("cad_to_usd_bridge.project.read_step", read_with_one_solid)
    update(GEARBOX / "revA.step", tmp_path / "model.usda")
    recs = json.loads(ProjectFiles(tmp_path / "model.usda").partmap.read_text())["occurrences"]
    assert [r["origin"] for r in recs if "origin" in r] == ["assembly_geometry"]
