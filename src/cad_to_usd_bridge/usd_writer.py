"""Write the scene model to a USD layer.

Layout (see docs/design/conversion-pipeline.md):

    /<Root>                      Xform, defaultPrim, kind=assembly
        /<Occurrence>            Xform (assembly) or Xform referencing a prototype (part)
        /Prototypes              class Scope: one prototype per Definition (not rendered itself)
            /<Def>/Mesh          Mesh in the definition's own coordinates (mm)
        /Looks                   UsdPreviewSurface materials, one per distinct colour

Part occurrences reference their prototype and are instanceable (unless instancing is off).
Material bindings and displayColor are authored on the occurrence prim, so later layers can
override them per occurrence.

Links to the geometric-ir document of the same read (ADR 0010), when one was written:

    root          cadBridge:irDocument, cadBridge:irSha256   the .ir.json file and its SHA-256
    occurrences   cadBridge:irOccurrence                     IR occ_id (root included)
    prototypes    cadBridge:irDefinition                     IR definition_id
    meshes        primvars:cadBridge:irFace (uniform int)    per triangle: IR face index (face_id f<i>)

IR ids are scoped to that document: they are rewritten with it on every import, and are not
stable across revisions (prim paths are, for matched occurrences).
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from pxr import Gf, Kind, Sdf, Usd, UsdGeom, UsdShade, Vt

from .step_reader import RGB, Node, StepScene
from .tessellate import MeshData

ATTR_PREFIX = "cadBridge:"


@dataclass(frozen=True)
class WriteSettings:
    up_axis: str = "Z"  # "Z" keeps CAD coordinates; "Y" rotates the root by -90° about X
    instancing: bool = True


@dataclass
class PartRecord:
    prim_path: str
    source_name: str
    source_label: str
    prototype: str
    definition_name: str
    color: RGB | None


def _identifier(name: str) -> str:
    """A valid prim name for a source name, keeping non-ASCII letters (USD 24.03+ allows UTF-8 names).

    The name is NFC-normalised; each character that cannot appear in a prim name becomes `_` (one per
    character); a name that cannot start as it is gets a leading `_`. ASCII names give the same result as
    `Tf.MakeValidIdentifier`.
    """
    name = unicodedata.normalize("NFC", name or "Part")
    if Sdf.Path.IsValidIdentifier(name):
        return name
    out = "".join(c if Sdf.Path.IsValidIdentifier("_" + c) else "_" for c in name)
    if not Sdf.Path.IsValidIdentifier(out[0]):
        # an ASCII digit is replaced, as Tf.MakeValidIdentifier does; other characters (e.g. "３") are kept
        out = "_" + (out[1:] if out[0].isascii() else out)
    return out


def _unique(name: str, used: set[str]) -> str:
    """Make a sibling name unique by appending _1, _2… in encounter order.

    NOTE (known limitation of the one-shot conversion): order-based suffixes are not stable across revisions.
    `cad2usd update` assigns stable names through matching (docs/design/identity-matching.md).
    """
    candidate, i = name, 1
    while candidate in used:
        candidate = f"{name}_{i}"
        i += 1
    used.add(candidate)
    return candidate


def new_layer(path: str) -> Sdf.Layer:
    """An empty layer at `path`. Reuses (and clears) a layer already open in this process,
    because Sdf.Layer.CreateNew refuses identifiers that are still registered."""
    layer = Sdf.Layer.Find(path)
    if layer:
        layer.Clear()
        return layer
    return Sdf.Layer.CreateNew(path)


def _color_key(c: RGB) -> tuple[int, int, int]:
    return tuple(int(round(v * 1e6)) for v in c)  # type: ignore[return-value]


def write_usd(scene: StepScene, meshes: dict[str, MeshData], out_path: str, settings: WriteSettings,
              source_file: str = "", names: dict[int, str] | None = None,
              ir_file: tuple[str, str] | None = None) -> list[PartRecord]:
    """Write the scene. `names` optionally maps id(node) -> prim name (stable names from matching);
    nodes without an entry get the v0.1 name: source name + order-based suffix. `ir_file` is the
    (file name, SHA-256) of the IR document written for this read; with it, IR ids are authored."""
    layer = new_layer(out_path)
    stage = Usd.Stage.Open(layer)
    UsdGeom.SetStageMetersPerUnit(stage, UsdGeom.LinearUnits.millimeters)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y if settings.up_axis == "Y" else UsdGeom.Tokens.z)

    root_name = names.get(id(scene.root)) if names else None
    root_name = root_name or _identifier(scene.root.name)
    root_path = Sdf.Path("/" + root_name)
    root = UsdGeom.Xform.Define(stage, root_path)
    stage.SetDefaultPrim(root.GetPrim())
    Usd.ModelAPI(root.GetPrim()).SetKind(Kind.Tokens.assembly)
    if settings.up_axis == "Y":
        root.AddRotateXOp().Set(-90.0)
    if source_file:
        root.GetPrim().CreateAttribute(ATTR_PREFIX + "sourceFile", Sdf.ValueTypeNames.String).Set(source_file)
    if ir_file:
        root.GetPrim().CreateAttribute(ATTR_PREFIX + "irDocument", Sdf.ValueTypeNames.String).Set(ir_file[0])
        root.GetPrim().CreateAttribute(ATTR_PREFIX + "irSha256", Sdf.ValueTypeNames.String).Set(ir_file[1])
        root.GetPrim().CreateAttribute(ATTR_PREFIX + "irOccurrence", Sdf.ValueTypeNames.String).Set(scene.root.occ_id)

    reserved = {"Prototypes", "Looks"}

    # Prototypes: one per definition, in a stable order (definition encounter order).
    protos_scope = stage.CreateClassPrim(root_path.AppendChild("Prototypes"))
    protos_scope.SetTypeName("Scope")
    proto_path: dict[str, Sdf.Path] = {}
    used_proto: set[str] = set()
    for key, d in scene.definitions.items():
        p = root_path.AppendChild("Prototypes").AppendChild(_unique(_identifier(d.name), used_proto))
        proto_path[key] = p
        xf = UsdGeom.Xform.Define(stage, p)
        xf.GetPrim().CreateAttribute(ATTR_PREFIX + "definitionName", Sdf.ValueTypeNames.String).Set(d.name)
        if ir_file:
            xf.GetPrim().CreateAttribute(ATTR_PREFIX + "irDefinition", Sdf.ValueTypeNames.String).Set(key)
        _write_mesh(stage, p.AppendChild("Mesh"), meshes[key], with_ir_faces=bool(ir_file))

    # Materials: one per distinct colour.
    looks_path = root_path.AppendChild("Looks")
    materials: dict[tuple[int, int, int], UsdShade.Material] = {}
    used_mat: set[str] = set()

    def material_for(c: RGB) -> UsdShade.Material:
        k = _color_key(c)
        if k not in materials:
            srgb = tuple(_linear_to_srgb(v) for v in c)
            name = _unique("Color_%02X%02X%02X" % tuple(int(round(v * 255)) for v in srgb), used_mat)
            mat = UsdShade.Material.Define(stage, looks_path.AppendChild(name))
            shader = UsdShade.Shader.Define(stage, mat.GetPath().AppendChild("PreviewSurface"))
            shader.CreateIdAttr("UsdPreviewSurface")
            shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*c))
            shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(0.5)
            mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
            materials[k] = mat
        return materials[k]

    def any_color(n: Node) -> bool:
        return n.color is not None or any(any_color(c) for c in n.children)

    if any_color(scene.root) or any(d.color is not None for d in scene.definitions.values()):
        UsdGeom.Scope.Define(stage, looks_path)  # defined before the occurrences, for a stable prim order

    # Occurrences per definition: only shared definitions are made instanceable (ADR 0006).
    uses: dict[str, int] = {}

    def count(n: Node) -> None:
        if n.definition is not None:
            uses[n.definition] = uses.get(n.definition, 0) + 1
        for ch in n.children:
            count(ch)

    count(scene.root)

    records: list[PartRecord] = []

    def emit(node: Node, parent: Sdf.Path, used: set[str], inherited_color: RGB | None) -> None:
        assigned = names.get(id(node)) if names else None
        name = assigned if assigned else _unique(_identifier(node.name), used)
        used.add(name)
        path = parent.AppendChild(name)
        xf = UsdGeom.Xform.Define(stage, path)
        # Always authored, identity included: an edit layer can then append its own ops after
        # `xformOp:transform` and the CAD placement keeps applying (docs/design/layers.md).
        xf.AddTransformOp().Set(Gf.Matrix4d(*[v for row in node.transform for v in row]))
        prim = xf.GetPrim()
        prim.CreateAttribute(ATTR_PREFIX + "sourceName", Sdf.ValueTypeNames.String).Set(node.name)
        if ir_file:
            prim.CreateAttribute(ATTR_PREFIX + "irOccurrence", Sdf.ValueTypeNames.String).Set(node.occ_id)
        color = node.color or inherited_color
        if node.definition is None:
            child_used: set[str] = set()
            for child in node.children:
                emit(child, path, child_used, color)
            return
        d = scene.definitions[node.definition]
        prim.GetReferences().AddInternalReference(proto_path[node.definition])
        if settings.instancing and uses[node.definition] > 1:  # a single-use prototype gains nothing (ADR 0006)
            prim.SetInstanceable(True)
        part_color = color or d.color
        if part_color is not None:
            UsdShade.MaterialBindingAPI.Apply(prim).Bind(material_for(part_color))
            UsdGeom.PrimvarsAPI(prim).CreatePrimvar(
                "displayColor", Sdf.ValueTypeNames.Color3fArray, UsdGeom.Tokens.constant
            ).Set(Vt.Vec3fArray([Gf.Vec3f(*part_color)]))
        records.append(PartRecord(str(path), node.name, node.source_label, str(proto_path[node.definition]),
                                  d.name, part_color))

    top_used: set[str] = set(reserved)
    for child in scene.root.children:
        emit(child, root_path, top_used, scene.root.color)

    layer.Save()
    return records


def _write_mesh(stage: Usd.Stage, path: Sdf.Path, m: MeshData, with_ir_faces: bool = False) -> None:
    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    mesh.CreateOrientationAttr(UsdGeom.Tokens.rightHanded)
    mesh.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*p) for p in m.points]))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray([3] * m.triangle_count))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(m.face_vertex_indices))
    mesh.CreateNormalsAttr(Vt.Vec3fArray([Gf.Vec3f(*n) for n in m.normals]))
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    if with_ir_faces:
        UsdGeom.PrimvarsAPI(mesh.GetPrim()).CreatePrimvar(
            ATTR_PREFIX + "irFace", Sdf.ValueTypeNames.IntArray, UsdGeom.Tokens.uniform
        ).Set(Vt.IntArray(m.triangle_faces))
    if m.points:
        xs, ys, zs = zip(*m.points)
        mesh.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(min(xs), min(ys), min(zs)), Gf.Vec3f(max(xs), max(ys), max(zs))]))


def _linear_to_srgb(v: float) -> float:
    v = min(max(v, 0.0), 1.0)
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
