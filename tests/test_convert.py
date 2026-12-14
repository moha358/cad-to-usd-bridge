"""Converter regression tests: reload, hierarchy, placement, units, instancing, colour, approximation.

Expected values come from testdata/assets/manifest.json and testdata/pair_v0 (ground truth by
construction), never from the converter's own output.
"""
from pathlib import Path

import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_SHELL
from OCP.TopExp import TopExp_Explorer
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade

from cad_to_usd_bridge.convert import ConvertSettings
from cad_to_usd_bridge.step_reader import read_step
from cad_to_usd_bridge.tessellate import TessellationSettings
from cad_to_usd_bridge.usd_writer import WriteSettings

from conftest import ASSETS, PAIR

LIN = TessellationSettings().linear_deflection  # 0.1 mm default


def occurrences(stage: Usd.Stage) -> dict[str, Usd.Prim]:
    root = stage.GetDefaultPrim()
    return {p.GetName(): p for p in root.GetChildren() if p.GetName() not in ("Prototypes", "Looks")}


def world_bbox(stage: Usd.Stage, prim: Usd.Prim) -> Gf.Range3d:
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_])
    return cache.ComputeWorldBound(prim).ComputeAlignedRange()


def srgb_to_linear(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


# ---------------------------------------------------------------- reload, units, hierarchy

def test_reload_and_stage_metadata(convert_to):
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))
    assert stage is not None
    assert UsdGeom.GetStageMetersPerUnit(stage) == pytest.approx(0.001)
    assert UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z
    assert stage.GetDefaultPrim().GetName() == "SmallAssembly"


def test_hierarchy_matches_manifest(convert_to, manifest):
    spec = manifest["files"]["small_assembly.step"]
    out, report = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))
    assert stage.GetDefaultPrim().GetName() == spec["root"]
    assert sorted(occurrences(stage)) == sorted(spec["leaf_occurrences"])
    assert report["counts"]["part_occurrences"] == sum(spec["leaf_occurrences"].values())


def test_placements_match_manifest(convert_to, manifest):
    spec = manifest["files"]["small_assembly.step"]
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))
    cache = UsdGeom.XformCache()
    for name, prim in occurrences(stage).items():
        t = cache.GetLocalToWorldTransform(prim).ExtractTranslation()
        assert tuple(t) == pytest.approx(tuple(spec["placements_mm"][name]), abs=1e-9), name


@pytest.mark.parametrize("fname", ["plate.step", "flange.step", "shaft.step"])
def test_part_bbox_in_mm(convert_to, manifest, fname):
    out, _ = convert_to(ASSETS / fname, fname.replace(".step", ".usda"))
    stage = Usd.Stage.Open(str(out))
    size = world_bbox(stage, stage.GetDefaultPrim()).GetSize()
    assert tuple(size) == pytest.approx(tuple(manifest["files"][fname]["bbox_mm"]), abs=LIN)


def test_metre_step_is_scaled_to_mm(convert_to, manifest, tmp_path):
    """A STEP file in metres must come out 1000x larger in mm (OCCT converts on read)."""
    text = (ASSETS / "plate.step").read_text()
    assert "SI_UNIT(.MILLI.,.METRE.)" in text
    metre = tmp_path / "plate_m.step"
    metre.write_text(text.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT($,.METRE.)"))
    out, _ = convert_to(metre, "plate_m.usda")
    stage = Usd.Stage.Open(str(out))
    size = world_bbox(stage, stage.GetDefaultPrim()).GetSize()
    expected = [v * 1000 for v in manifest["files"]["plate.step"]["bbox_mm"]]
    assert tuple(size) == pytest.approx(tuple(expected), rel=1e-6)


def test_up_axis_y_rotates_root(convert_to, manifest):
    s = ConvertSettings(write=WriteSettings(up_axis="Y"))
    out, _ = convert_to(ASSETS / "plate.step", "plate_y.usda", s)
    stage = Usd.Stage.Open(str(out))
    assert UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.y
    x, y, z = manifest["files"]["plate.step"]["bbox_mm"]
    assert tuple(world_bbox(stage, stage.GetDefaultPrim()).GetSize()) == pytest.approx((x, z, y), abs=LIN)


# ---------------------------------------------------------------- instancing and colour

def test_shared_definition_is_instanced(convert_to, manifest):
    shared = manifest["files"]["small_assembly.step"]["shared_definitions"][0]
    out, report = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))
    occ = occurrences(stage)
    prims = [occ[n] for n in shared["occurrences"]]
    assert all(p.IsInstance() for p in prims)
    assert len({p.GetPrototype().GetPath() for p in prims}) == 1
    assert report["counts"]["definitions"] == 4  # plate, flange, shaft, bolt


def test_single_use_definition_is_not_instanced(convert_to, manifest):
    """ADR 0006: only shared definitions are instanceable; a single-use prototype gains nothing."""
    shared = set(manifest["files"]["small_assembly.step"]["shared_definitions"][0]["occurrences"])
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))  # keep the stage alive while reading its prims
    assert {n for n, p in occurrences(stage).items() if p.IsInstance()} == shared


def test_no_material_inside_prototypes(convert_to):
    """ADR 0006: no binding inside prototypes. A binding on a descendant beats the occurrence binding
    unless that one is strongerThanDescendants, and UsdShadeMaterialBindingAPI.Bind() (what DCCs use)
    authors weakerThanDescendants: a fallback material there would hide users' material edits."""
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))
    protos = stage.GetPrimAtPath(stage.GetDefaultPrim().GetPath().AppendChild("Prototypes")).GetAllChildren()
    assert protos
    for proto in protos:
        for prim in Usd.PrimRange(proto):
            assert not prim.HasRelationship("material:binding"), prim.GetPath()


def test_occurrence_edit_wins_over_prototype_material(convert_to, tmp_path):
    """An edit made with the standard API (Bind(), which authors weakerThanDescendants) on an instanced
    occurrence is what USD resolves for its mesh."""
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    edits = Sdf.Layer.CreateAnonymous()
    root = Usd.Stage.Open(str(out)).GetDefaultPrim().GetPath()
    stage = Usd.Stage.Open(Sdf.Layer.CreateAnonymous())
    stage.GetRootLayer().subLayerPaths = [edits.identifier, str(out)]
    stage.SetEditTarget(edits)
    user = UsdShade.Material.Define(stage, root.AppendPath("UserLooks/Red"))
    bolt = next(p for p in stage.GetPrimAtPath(root).GetChildren() if p.IsInstance())
    UsdShade.MaterialBindingAPI.Apply(bolt).Bind(user)
    mesh = bolt.GetChild("Mesh")
    assert mesh.IsInstanceProxy()
    mat, _ = UsdShade.MaterialBindingAPI(mesh).ComputeBoundMaterial()
    assert mat.GetPath() == user.GetPath()


def test_no_instancing_option(convert_to):
    s = ConvertSettings(write=WriteSettings(instancing=False))
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly_noinst.usda", s)
    stage = Usd.Stage.Open(str(out))
    assert not any(p.IsInstance() for p in occurrences(stage).values())


def test_colours(convert_to, manifest):
    """STEP colours are sRGB; USD gets linear values (OCCT converts) for displayColor and the material."""
    spec = manifest["files"]["small_assembly.step"]
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usda")
    stage = Usd.Stage.Open(str(out))
    for name, prim in occurrences(stage).items():
        expected = tuple(srgb_to_linear(v) for v in spec["colors_step_srgb"][name])
        dc = UsdGeom.PrimvarsAPI(prim).GetPrimvar("displayColor").Get()[0]
        assert tuple(dc) == pytest.approx(expected, abs=1e-4), name
        mat, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
        shader = UsdShade.Shader(stage.GetPrimAtPath(mat.GetPath().AppendChild("PreviewSurface")))
        assert tuple(shader.GetInput("diffuseColor").Get()) == pytest.approx(expected, abs=1e-4), name


# ---------------------------------------------------------------- shape approximation

@pytest.mark.parametrize("fname", ["plate.step", "flange.step", "shaft.step", "small_assembly.step"])
def test_mesh_approximates_brep(convert_to, fname):
    """Read meshes back from USD and compare with the B-Rep from the STEP file, per definition:
    triangle centroids lie within the linear deflection of the surface, and area / enclosed
    volume (which also checks outward winding) agree within 1 %."""
    out, report = convert_to(ASSETS / fname, fname.replace(".step", ".usda"))
    stage = Usd.Stage.Open(str(out))
    scene = read_step(ASSETS / fname)
    by_name = {d.name: d for d in scene.definitions.values()}
    for rec in report["definitions"]:
        mesh = UsdGeom.Mesh(stage.GetPrimAtPath(rec["prototype"] + "/Mesh"))
        pts = mesh.GetPointsAttr().Get()
        idx = list(mesh.GetFaceVertexIndicesAttr().Get())
        shape = by_name[rec["name"]].shape
        shell = TopExp_Explorer(shape, TopAbs_SHELL).Current()

        area = volume = worst = 0.0
        for k in range(0, len(idx), 3):
            a, b, c = (Gf.Vec3d(pts[idx[k + i]]) for i in range(3))
            cross = Gf.Cross(b - a, c - a)
            area += 0.5 * cross.GetLength()
            volume += Gf.Dot(a, Gf.Cross(b, c)) / 6.0
            g = (a + b + c) / 3.0
            d = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(g[0], g[1], g[2])).Vertex(), shell)
            worst = max(worst, d.Value())

        sp, vp = GProp_GProps(), GProp_GProps()
        BRepGProp.SurfaceProperties_s(shape, sp)
        BRepGProp.VolumeProperties_s(shape, vp)
        assert worst <= LIN + 1e-6, (rec["name"], worst)
        assert area == pytest.approx(sp.Mass(), rel=0.01), rec["name"]
        assert volume == pytest.approx(vp.Mass(), rel=0.01), rec["name"]
        assert rec["faces_missing"] == 0


def test_finer_deflection_gives_more_triangles(convert_to):
    coarse, _ = convert_to(ASSETS / "flange.step", "flange_coarse.usda",
                           ConvertSettings(tessellation=TessellationSettings(1.0, 0.8)))
    fine, _ = convert_to(ASSETS / "flange.step", "flange_fine.usda",
                         ConvertSettings(tessellation=TessellationSettings(0.02, 0.2)))

    def tris(p: Path) -> int:
        st = Usd.Stage.Open(str(p))
        return sum(len(UsdGeom.Mesh(x).GetFaceVertexCountsAttr().Get()) for x in st.TraverseAll() if x.IsA(UsdGeom.Mesh))

    assert tris(fine) > tris(coarse)


# ---------------------------------------------------------------- reproducibility, other inputs

def test_output_is_deterministic(tmp_path):
    from cad_to_usd_bridge.convert import convert

    a, b = tmp_path / "a" / "m.usda", tmp_path / "b" / "m.usda"  # same name: the USD names its IR file
    convert(ASSETS / "small_assembly.step", a)
    convert(ASSETS / "small_assembly.step", b)
    assert a.read_bytes() == b.read_bytes()
    assert a.with_suffix(".ir.json").read_bytes() == b.with_suffix(".ir.json").read_bytes()


def test_usdc_output(convert_to):
    out, _ = convert_to(ASSETS / "small_assembly.step", "small_assembly.usdc")
    stage = Usd.Stage.Open(str(out))
    assert len(occurrences(stage)) == 7


def test_same_name_siblings_pair_v0(convert_to):
    """Same-name parts get order-based suffixes in v0.1 (known limitation, see docs/known-limitations.md)."""
    out, report = convert_to(PAIR / "gearbox_revA.step", "gearbox_revA.usda")
    stage = Usd.Stage.Open(str(out))
    occ = occurrences(stage)
    assert sorted(occ) == sorted(["Housing", "Shaft", "Bearing", "Bearing_1", "Bolt", "Bolt_1", "Bolt_2", "Bolt_3"])
    cache = UsdGeom.XformCache()
    bolts = sorted(tuple(round(v, 6) for v in cache.GetLocalToWorldTransform(occ[n]).ExtractTranslation())
                   for n in occ if n.startswith("Bolt"))
    assert bolts == sorted([(30, 20, 15), (30, -20, 15), (-30, 20, 15), (-30, -20, 15)])
    # every occurrence has its own STEP product here, so nothing is shared
    assert report["counts"]["definitions"] == report["counts"]["part_occurrences"] == 8


def test_cli(tmp_path):
    from cad_to_usd_bridge.cli import main

    out = tmp_path / "cli.usda"
    assert main([str(ASSETS / "shaft.step"), "-o", str(out), "--linear-deflection", "0.05"]) == 0
    assert out.is_file() and out.with_suffix(".report.json").is_file()
    assert main([str(tmp_path / "missing.step"), "-o", str(out)]) == 2


# ------------------------------------------------------------------ prim names
@pytest.mark.parametrize("source, expected", [
    ("球体", "球体"), ("X軸", "X軸"), ("XY平面001", "XY平面001"), ("名前 空白", "名前_空白"), ("Ünïcode", "Ünïcode"),
    ("３番", "_３番"), ("①", "_"), ("Bolt M6", "Bolt_M6"), ("1abc", "_abc"), ("Part (1)", "Part__1_"), ("", "Part"),
])
def test_prim_names_keep_non_ascii_letters(source, expected):
    from cad_to_usd_bridge.usd_writer import _identifier
    assert _identifier(source) == expected and Sdf.Path.IsValidIdentifier(expected)


def test_ascii_prim_names_are_unchanged():
    """ASCII names convert exactly as before (Tf.MakeValidIdentifier), so existing outputs keep their paths."""
    import random
    import string

    from pxr import Tf

    from cad_to_usd_bridge.usd_writer import _identifier
    rng = random.Random(0)
    for _ in range(2000):
        name = "".join(rng.choice(string.printable) for _ in range(rng.randint(1, 10)))
        assert _identifier(name) == Tf.MakeValidIdentifier(name), name


def test_japanese_part_names_in_output(tmp_path):
    import cadquery as cq

    from cad_to_usd_bridge.convert import convert
    asm = cq.Assembly(name="組立")
    asm.add(cq.Workplane().sphere(5), name="球体")
    asm.add(cq.Workplane().box(10, 10, 2), name="ベース板", loc=cq.Location((0, 0, -10)))
    step = tmp_path / "jp.step"
    asm.export(str(step))
    # CadQuery 2.8 writes non-ASCII names UTF-8-encoded twice; undo that to get what FreeCAD writes
    # (names as plain UTF-8 bytes, which OCCT reads correctly)
    step.write_bytes(step.read_text(encoding="utf-8").encode("latin-1"))
    out = tmp_path / "jp.usda"
    convert(step, out)
    stage = Usd.Stage.Open(str(out))
    for path, source in (("/組立/球体", "球体"), ("/組立/ベース板", "ベース板")):
        prim = stage.GetPrimAtPath(path)
        assert prim and prim.GetAttribute("cadBridge:sourceName").Get() == source, path


def test_report_records_source_provenance(tmp_path):
    """The source is identified by content (SHA-256) and the extractor by name and version, as
    geometric-ir records them (ADR 0008)."""
    import hashlib

    from cad_to_usd_bridge.convert import convert

    step = ASSETS / "small_assembly.step"
    prov = convert(step, tmp_path / "m.usda")["provenance"]
    assert prov["source_sha256"] == hashlib.sha256(step.read_bytes()).hexdigest()
    assert prov["source_format"] == "STEP" and prov["source_length_unit"] == "mm"
    assert prov["extractor"]["name"] == "geometric-ir-occt" and prov["extractor"]["version"]
