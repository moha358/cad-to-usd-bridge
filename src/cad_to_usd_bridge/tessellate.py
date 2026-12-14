"""B-Rep → triangle mesh with OCCT BRepMesh.

Each B-Rep face becomes its own patch of vertices (no welding across faces), so CAD edges stay
sharp. Normals come from the surface (BRepLib_ToolTriangulatedShape.ComputeNormals), not from
the triangles.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from OCP.BRep import BRep_Tool
from OCP.BRepGProp import BRepGProp
from OCP.BRepLib import BRepLib_ToolTriangulatedShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.TopTools import TopTools_IndexedMapOfShape


@dataclass(frozen=True)
class TessellationSettings:
    linear_deflection: float = 0.1  # mm, absolute
    angular_deflection: float = 0.5  # radians


@dataclass
class MeshData:
    points: list[tuple[float, float, float]] = field(default_factory=list)
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    face_vertex_indices: list[int] = field(default_factory=list)
    triangle_faces: list[int] = field(default_factory=list)  # per triangle: B-Rep face index (IR face_id f<i>)
    faces_total: int = 0
    faces_missing: int = 0  # B-Rep faces that produced no triangulation
    max_deflection: float = 0.0  # largest deflection OCCT reports for the triangulated faces (mm)
    brep_area: float = 0.0  # mm^2

    @property
    def triangle_count(self) -> int:
        return len(self.face_vertex_indices) // 3

    def mesh_area(self) -> float:
        p, idx, total = self.points, self.face_vertex_indices, 0.0
        for k in range(0, len(idx), 3):
            a, b, c = p[idx[k]], p[idx[k + 1]], p[idx[k + 2]]
            u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            cx, cy, cz = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
            total += 0.5 * (cx * cx + cy * cy + cz * cz) ** 0.5
        return total


def tessellate(shape: TopoDS_Shape, settings: TessellationSettings) -> MeshData:
    BRepMesh_IncrementalMesh(shape, settings.linear_deflection, False, settings.angular_deflection, True)
    mesh = MeshData()

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    mesh.brep_area = props.Mass()

    face_index = TopTools_IndexedMapOfShape()  # the numbering geometric-ir uses for face ids
    TopExp.MapShapes_s(shape, TopAbs_FACE, face_index)
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        exp.Next()
        mesh.faces_total += 1
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None or tri.NbTriangles() == 0:
            mesh.faces_missing += 1
            continue
        if not tri.HasNormals():
            BRepLib_ToolTriangulatedShape.ComputeNormals_s(face, tri)
        mesh.max_deflection = max(mesh.max_deflection, tri.Deflection())
        trsf = loc.Transformation()
        reversed_ = face.Orientation() == TopAbs_REVERSED
        sign = -1.0 if reversed_ else 1.0
        base = len(mesh.points)
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            n = tri.Normal(i).Transformed(trsf)
            mesh.points.append((p.X(), p.Y(), p.Z()))
            mesh.normals.append((sign * n.X(), sign * n.Y(), sign * n.Z()))
        for j in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(j).Get()
            if reversed_:
                b, c = c, b
            mesh.face_vertex_indices.extend((base + a - 1, base + b - 1, base + c - 1))
        mesh.triangle_faces.extend([face_index.FindIndex(face) - 1] * tri.NbTriangles())
    return mesh
