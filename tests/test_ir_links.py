"""USD <-> geometric-ir links (ADR 0010): the IR document written with every import, the ids
authored on prims, and geometric-ir results mapped back to prims and triangles."""
import copy
import hashlib
import json
import shutil

import pytest
from geometric_ir import Document, Proposition, Subject
from geometric_ir import dump as ir_dump
from geometric_ir import load as ir_load
from geometric_ir.verification import check_document, dumps_report
from pxr import Usd, UsdGeom

from cad_to_usd_bridge.cli import main
from cad_to_usd_bridge.convert import convert
from cad_to_usd_bridge.ir_links import IRLinkError, index, locate_report
from cad_to_usd_bridge.project import ProjectFiles, update

from conftest import ASSETS, ROOT

PAIRS = ROOT / "testdata" / "pairs"


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def converted(tmp_path):
    out = tmp_path / "small.usda"
    report = convert(ASSETS / "small_assembly.step", out)
    return out, report


def test_ir_document_is_written_and_linked(converted):
    out, report = converted
    ir_path = out.with_suffix(".ir.json")
    doc = ir_load(ir_path)  # validated
    assert report["ir"] == {"file": ir_path.name, "sha256": _sha(ir_path)}
    stage = Usd.Stage.Open(str(out))
    root = stage.GetDefaultPrim()
    assert root.GetAttribute("cadBridge:irDocument").Get() == ir_path.name
    assert root.GetAttribute("cadBridge:irSha256").Get() == _sha(ir_path)
    assert doc.provenance.source_sha256 == report["provenance"]["source_sha256"]


def test_every_prim_links_to_the_ir_it_was_written_from(converted):
    """Occurrences: same name and placement as their IR occurrence. Prototypes: the mesh has exactly
    the triangles the IR discretisation counts, face by face."""
    out, _ = converted
    stage = Usd.Stage.Open(str(out))
    doc = ir_load(out.with_suffix(".ir.json"))
    links = index(stage)
    occs = {o.occ_id: o for o in doc.occurrences()}
    assert set(links.occurrence) == set(occs)
    for occ_id, path in links.occurrence.items():
        prim, occ = stage.GetPrimAtPath(path), occs[occ_id]
        if occ is not doc.observed.root:  # the root prim is named after the file, not the source
            assert prim.GetAttribute("cadBridge:sourceName").Get() == occ.name
            m = UsdGeom.Xformable(prim).GetLocalTransformation()
            assert [m[r][c] for r in range(4) for c in range(4)] == pytest.approx(list(occ.transform))
    assert set(links.prototype) == set(doc.observed.definitions)
    for def_id, mesh_path in links.mesh.items():
        faces = list(UsdGeom.PrimvarsAPI(stage.GetPrimAtPath(mesh_path)).GetPrimvar("cadBridge:irFace").Get())
        disc = doc.discretisation.definitions[def_id]
        assert len(faces) == disc.triangles_total
        assert {p.face_id: p.triangles for p in disc.face_patches if p.triangles} == \
            {f"f{i}": faces.count(i) for i in set(faces)}


def _plate_check(tmp_path, ir_path):
    """Assertions on the plate of small_assembly: its two large planes are parallel and 5 mm apart."""
    doc = ir_load(ir_path)
    def_id, d = next((k, d) for k, d in doc.observed.definitions.items() if d.name == "Plate")
    planes = sorted((f for f in d.brep.faces if f.surface_type == "plane"), key=lambda f: -f.area_mm2)[:2]
    subjects = [Subject(def_id, f.face_id) for f in planes]
    doc.assertions = [
        Proposition("plate_faces_parallel", "faces_parallel", subjects, {"tolerance_rad": 1e-9}, []),
        Proposition("plate_is_6mm", "planar_distance_within", subjects,
                    {"target_distance_mm": 6.0, "tolerance_mm": 0.01, "angle_tolerance_rad": 1e-6}, []),
    ]
    checked = tmp_path / "checked.ir.json"
    ir_dump(doc, checked)
    report = tmp_path / "report.json"
    report.write_text(dumps_report(check_document(doc, _sha(checked))))
    return checked, report, def_id, planes


def test_results_are_located_on_prims_and_triangles(converted, tmp_path):
    out, _ = converted
    checked, report, def_id, planes = _plate_check(tmp_path, out.with_suffix(".ir.json"))
    res = {r["proposition_id"]: r for r in locate_report(out, checked, report)}
    assert res["plate_faces_parallel"]["verdict"] == "holds"
    assert res["plate_is_6mm"]["verdict"] == "violated"  # the plate is 5 mm thick
    s = res["plate_is_6mm"]["subjects"][0]
    assert s["definition_id"] == def_id and s["prototype"].endswith("/Prototypes/Plate")
    assert s["occurrences"] == ["/SmallAssembly/Plate"] and s["triangles"] > 0


def test_locate_refuses_a_document_that_does_not_describe_the_usd(converted, tmp_path):
    out, _ = converted
    checked, report, _, _ = _plate_check(tmp_path, out.with_suffix(".ir.json"))
    other = tmp_path / "other.ir.json"
    d = json.loads(checked.read_text())
    d["observed"]["root"]["name"] = "Something else"
    other.write_text(json.dumps(d))
    with pytest.raises(IRLinkError, match="observed section differs"):
        locate_report(out, other, report)
    with pytest.raises(IRLinkError, match="ir_sha256 differs"):
        tampered = tmp_path / "t.ir.json"
        tampered.write_text(checked.read_text() + " ")
        locate_report(out, tampered, report)
    out.with_suffix(".ir.json").write_text(out.with_suffix(".ir.json").read_text() + " ")
    with pytest.raises(IRLinkError, match="changed since the USD was written"):
        locate_report(out, checked, report)


def test_layered_project_links_survive_reimport(tmp_path):
    """After a re-import the generated layer links to the new IR document; matched prims keep their
    paths and get the new occ_ids; results on Rev B locate on the composed stage."""
    files = ProjectFiles(tmp_path / "model.usda")
    update(PAIRS / "gearbox" / "revA.step", files.root)
    sha_a = _sha(files.ir)
    update(PAIRS / "gearbox" / "revB.step", files.root)
    assert _sha(files.ir) != sha_a
    stage = Usd.Stage.Open(str(files.root))
    links = index(stage)
    doc = ir_load(files.ir)
    assert links.ir_sha256 == _sha(files.ir) and set(links.occurrence) == {o.occ_id for o in doc.occurrences()}
    shaft = next(o for o in doc.occurrences() if o.name.startswith("Shaft"))
    assert stage.GetPrimAtPath(links.occurrence[shaft.occ_id]).GetAttribute("cadBridge:sourceName").Get() == shaft.name


def test_cli_locate(converted, tmp_path, capsys):
    out, _ = converted
    checked, report, _, _ = _plate_check(tmp_path, out.with_suffix(".ir.json"))
    assert main(["locate", str(out), str(checked), str(report)]) == 0
    text = capsys.readouterr().out
    assert "violated plate_is_6mm" in " ".join(text.split())
    assert "placed at /SmallAssembly/Plate" in text
    assert main(["locate", str(out), str(checked), str(report), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["subjects"]
