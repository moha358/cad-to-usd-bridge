"""Read a STEP file into a small scene model for USD writing, through geometric-ir (ADR 0008).

geometric-ir's OCCT adapter does the reading (OCCT XDE, AP242 occurrence UUIDs, NAUO names) and
returns an IR document plus the exact shape of each part definition. This module turns that into
the tree the USD writer and the re-import walk over, and keeps the document for provenance and
fingerprints.

Lengths are always millimetres: the adapter sets the XDE length unit to 1 mm before transfer, so
files written in other units (metres, inches) are converted on read. Colours are returned as OCCT
gives them: linear RGB (OCCT converts STEP's sRGB values).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from geometric_ir import Document, Occurrence
from geometric_ir import dumps as ir_dumps
from geometric_ir.adapters.occt import StepReadError, read_step_with_shapes
from geometric_ir.adapters.occt import TessellationSettings as IRTessellation
from geometric_ir.matching import UUID_SCHEME
from OCP.TopoDS import TopoDS_Shape

from .tessellate import TessellationSettings

RGB = tuple[float, float, float]
Matrix = tuple[tuple[float, ...], ...]  # 4x4, row-major, row-vector convention (USD's)

IDENTITY: Matrix = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))

__all__ = ["IDENTITY", "RGB", "Definition", "Matrix", "Node", "StepReadError", "StepScene", "provenance", "read_step", "write_ir"]


@dataclass
class Definition:
    """A part shape that one or more occurrences place (a STEP product with geometry)."""

    key: str  # IR definition_id, e.g. "def_3". Unique within one read; NOT stable across revisions.
    name: str
    shape: TopoDS_Shape
    color: RGB | None
    fingerprint: str  # shape fingerprint: one matching signal, never identity on its own


@dataclass
class Node:
    """An occurrence in the assembly tree. Parts reference a Definition; assemblies have children."""

    name: str
    transform: Matrix  # relative to the parent node, millimetres
    definition: str | None = None  # Definition.key for parts, None for assemblies
    color: RGB | None = None  # occurrence-level colour override, if the STEP file has one
    source_label: str = ""
    uuid: str | None = None  # AP242 persistent ID of this occurrence (NAUO), if the file has one
    children: list["Node"] = field(default_factory=list)
    occ_id: str = ""  # the IR occurrence this node was built from
    origin: str = "component"  # "assembly_geometry": geometry the parent assembly carries itself

    @property
    def is_part(self) -> bool:
        return self.definition is not None


@dataclass
class StepScene:
    root: Node
    definitions: dict[str, Definition]
    warnings: list[str] = field(default_factory=list)
    ir: Document | None = None  # what was read, as a geometric-ir document (ADR 0010)


def provenance(scene: StepScene) -> dict | None:
    """Where the scene came from, as geometric-ir records it: source file and SHA-256, format,
    length unit of the file, and the extractor (adapter and OCCT versions). Warnings are reported
    separately."""
    if scene.ir is None:
        return None
    return {k: v for k, v in scene.ir.provenance.to_dict().items() if k != "warnings"}


def _rows(flat: tuple[float, ...]) -> Matrix:
    return tuple(tuple(float(v) for v in flat[r * 4:r * 4 + 4]) for r in range(4))


def _node(occ: Occurrence) -> Node:
    pid = occ.persistent_id
    return Node(
        name=occ.name,
        transform=_rows(occ.transform),
        definition=occ.definition_id if occ.kind == "part" else None,
        color=tuple(occ.color) if occ.color is not None else None,
        source_label=occ.source_label,
        uuid=pid.value if pid is not None and pid.scheme == UUID_SCHEME else None,
        children=[_node(c) for c in occ.children],
        occ_id=occ.occ_id,
        origin=getattr(occ, "origin", "component"),  # not in geometric-ir up to 0.1.2
    )


def read_step(path: str | Path, tessellation: TessellationSettings | None = None) -> StepScene:
    """Read ``path``. With ``tessellation``, geometric-ir meshes every definition with those settings
    and records the approximation per face in ``scene.ir.discretisation``; ``tessellate.tessellate``
    then reads the same triangulation (OCCT keeps it on the shape), so the IR describes the meshes
    written to USD (ADR 0010)."""
    settings = None if tessellation is None else IRTessellation(tessellation.linear_deflection,
                                                                 tessellation.angular_deflection)
    doc, shapes = read_step_with_shapes(path, tessellation=settings)
    definitions = {
        k: Definition(k, d.name, shapes[k], tuple(d.color) if d.color is not None else None, d.fingerprint)
        for k, d in doc.observed.definitions.items()
    }
    return StepScene(root=_node(doc.observed.root), definitions=definitions,
                     warnings=list(doc.provenance.warnings), ir=doc)


def write_ir(scene: StepScene, path: str | Path) -> str:
    """Write ``scene.ir`` as a validated ``.ir.json`` file; returns the SHA-256 of the bytes written."""
    if scene.ir is None:
        raise ValueError("the scene was not read through geometric-ir")
    data = ir_dumps(scene.ir).encode()
    Path(path).write_bytes(data)
    return hashlib.sha256(data).hexdigest()
