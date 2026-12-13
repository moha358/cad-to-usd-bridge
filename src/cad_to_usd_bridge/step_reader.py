"""Read a STEP file through OCCT XDE into a small, tool-independent scene model.

Lengths are always millimetres: the XDE document length unit is set to 1 mm before transfer,
so OCCT converts files written in other units (metres, inches) on read.
Colours are returned as OCCT gives them: linear RGB (OCCT converts STEP's sRGB values).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from OCP.IFSelect import IFSelect_RetDone
from OCP.Quantity import Quantity_Color
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.STEPConstruct import STEPConstruct_Tool
from OCP.StepRepr import StepRepr_NextAssemblyUsageOccurrence
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_LabelSequence, TDF_Tool
from OCP.TDocStd import TDocStd_Document
from OCP.TopoDS import TopoDS_Shape
from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

RGB = tuple[float, float, float]
Matrix = tuple[tuple[float, ...], ...]  # 4x4, row-major, row-vector convention (USD's)

IDENTITY: Matrix = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


class StepReadError(RuntimeError):
    pass


@dataclass
class Definition:
    """A part shape that one or more occurrences place (a STEP product with geometry)."""

    key: str  # XDE label entry, e.g. "0:1:1:3". Unique within one read; NOT stable across revisions.
    name: str
    shape: TopoDS_Shape
    color: RGB | None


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

    @property
    def is_part(self) -> bool:
        return self.definition is not None


@dataclass
class StepScene:
    root: Node
    definitions: dict[str, Definition]
    warnings: list[str] = field(default_factory=list)


_UUID_RE = re.compile(r"V[45]_UUID_ATTRIBUTE\s*\(\s*'([0-9a-fA-F-]{36})'\s*,\s*\(\s*\(\s*#(\d+)\s*\)", re.I)
_NAUO_RE = re.compile(r"#(\d+)\s*=\s*NEXT_ASSEMBLY_USAGE_OCCURRENCE\s*\(\s*'([^']*)'\s*,\s*'([^']*)'", re.I)


def _occurrence_uuids(path: Path, warnings: list[str]) -> dict[str, str]:
    """NAUO id attribute -> UUID, from V4/V5_UUID_ATTRIBUTE entities that point at a NAUO.

    OCCT 7.9 has no classes for these AP242 entities (they are read as undefined entities), so they
    are taken from the file text. Only NAUO ids that are unique in the file are used: the id is the
    link between the text and the NAUO entities OCCT maps to XDE components.
    """
    text = path.read_text(errors="replace")
    if "UUID_ATTRIBUTE" not in text.upper():
        return {}
    nauo_ids = {int(n): i for n, i, _ in _NAUO_RE.findall(text)}
    counts: dict[str, int] = {}
    for i in nauo_ids.values():
        counts[i] = counts.get(i, 0) + 1
    result: dict[str, str] = {}
    for uuid, ent in _UUID_RE.findall(text):
        nid = nauo_ids.get(int(ent))
        if nid is None:
            continue  # UUID on something other than an occurrence (product, face...): not used yet
        if counts[nid] > 1:
            warnings.append(f"UUID {uuid} ignored: NAUO id '{nid}' is not unique in the file")
            continue
        result[nid] = uuid.lower()
    return result


def _nauo_by_component(reader: STEPCAFControl_Reader, shapes) -> dict[str, tuple[str, str]]:
    """XDE component label entry -> (NAUO id, NAUO name), through OCCT's own NAUO -> label mapping
    (STEPCAFControl_Reader::FindInstance), for leaf and sub-assembly components alike."""
    ws = reader.Reader().WS()
    model = reader.Reader().StepModel()
    tool = STEPConstruct_Tool(ws)
    label_map = reader.GetShapeLabelMap()
    out: dict[str, tuple[str, str]] = {}
    for i in range(1, model.NbEntities() + 1):
        ent = model.Entity(i)
        if not isinstance(ent, StepRepr_NextAssemblyUsageOccurrence):
            continue
        label = STEPCAFControl_Reader.FindInstance_s(ent, shapes, tool, label_map)
        if not label.IsNull():
            out[_entry(label)] = (ent.Id().ToCString(), ent.Name().ToCString() if ent.Name() else "")
    return out


def _entry(label: TDF_Label) -> str:
    s = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, s)
    return s.ToCString()


def _name(label: TDF_Label) -> str:
    attr = TDataStd_Name()
    return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), attr) else ""


def _color(color_tool, label: TDF_Label) -> RGB | None:
    c = Quantity_Color()
    for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
        if color_tool.GetColor_s(label, kind, c):
            return (c.Red(), c.Green(), c.Blue())
    return None


def _matrix(location) -> Matrix:
    """TopLoc_Location -> 4x4 row-major matrix in USD's row-vector convention (translation in row 3)."""
    t = location.Transformation()
    rows = [[t.Value(r, c) for c in (1, 2, 3)] for r in (1, 2, 3)]  # OCCT: column-vector, rows of R
    tr = t.TranslationPart()
    # Transpose the rotation for the row-vector convention.
    return (
        (rows[0][0], rows[1][0], rows[2][0], 0.0),
        (rows[0][1], rows[1][1], rows[2][1], 0.0),
        (rows[0][2], rows[1][2], rows[2][2], 0.0),
        (tr.X(), tr.Y(), tr.Z(), 1.0),
    )


def read_step(path: str | Path) -> StepScene:
    path = Path(path)
    if not path.is_file():
        raise StepReadError(f"file not found: {path}")

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    XCAFDoc_DocumentTool.SetLengthUnit_s(doc, 0.001)  # 1 document unit = 1 mm
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise StepReadError(f"cannot read STEP file: {path}")
    if not reader.Transfer(doc):
        raise StepReadError(f"cannot transfer STEP file: {path}")

    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colors = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    definitions: dict[str, Definition] = {}
    warnings: list[str] = []
    uuids = _occurrence_uuids(path, warnings)
    nauos = _nauo_by_component(reader, shapes)

    def occurrence_name(comp: TDF_Label, ref: TDF_Label) -> str:
        """The NAUO name; if it is empty, the definition (product) name. (OCCT itself falls back to the
        NAUO *id*, e.g. '87', which is not a name; CadQuery writes empty names for sub-assemblies.)"""
        nauo = nauos.get(_entry(comp))
        if nauo is not None:
            return nauo[1] or _name(ref) or "Part"
        return _name(comp) or _name(ref) or "Part"

    def definition_for(ref: TDF_Label) -> str:
        key = _entry(ref)
        if key not in definitions:
            definitions[key] = Definition(key, _name(ref) or "Part", shapes.GetShape_s(ref), _color(colors, ref))
        return key

    def build(label: TDF_Label, name: str, transform: Matrix, occ_color: RGB | None, source: str,
              uuid: str | None = None) -> Node:
        if shapes.IsAssembly_s(label):
            node = Node(name=name, transform=transform, color=occ_color, source_label=source, uuid=uuid)
            comps = TDF_LabelSequence()
            shapes.GetComponents_s(label, comps, False)
            for i in range(1, comps.Length() + 1):
                comp = comps.Value(i)
                ref = TDF_Label()
                shapes.GetReferredShape_s(comp, ref)
                nauo = nauos.get(_entry(comp))
                uuid = uuids.get(nauo[0]) if nauo is not None else None
                node.children.append(
                    build(ref, occurrence_name(comp, ref), _matrix(shapes.GetLocation_s(comp)),
                          _color(colors, comp), _entry(comp), uuid)
                )
            return node
        return Node(name=name, transform=transform, definition=definition_for(label), color=occ_color,
                    source_label=source, uuid=uuid)

    roots = TDF_LabelSequence()
    shapes.GetFreeShapes(roots)
    if roots.Length() == 0:
        raise StepReadError(f"no shapes in STEP file: {path}")

    if roots.Length() == 1 and shapes.IsAssembly_s(roots.Value(1)):
        r = roots.Value(1)
        root = build(r, _name(r) or path.stem, IDENTITY, None, _entry(r))
    else:
        # A single part, or several free shapes: wrap them in a root named after the file.
        root = Node(name=path.stem, transform=IDENTITY, source_label="")
        # The free shape's own location (if any) stays in the shape and ends up in its mesh.
        for i in range(1, roots.Length() + 1):
            r = roots.Value(i)
            root.children.append(build(r, _name(r) or path.stem, IDENTITY, None, _entry(r)))
    return StepScene(root=root, definitions=definitions, warnings=warnings)
