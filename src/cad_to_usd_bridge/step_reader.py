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


@dataclass
class _NauoText:
    """NAUO facts read from the file text, for components OCCT cannot map back to their NAUO."""

    names: dict[str, str]  # NAUO id -> NAUO name ('' if empty)
    uuids: dict[str, str]  # NAUO id -> UUID


def _nauo_text(path: Path, warnings: list[str]) -> _NauoText:
    """NAUO ids/names, and UUIDs from V4/V5_UUID_ATTRIBUTE entities that point at a NAUO.

    OCCT 7.9 has no classes for these AP242 entities, so they are read from the file text.
    Only NAUO ids that are unique in the file are used (otherwise the link to an XDE component
    would be ambiguous).
    """
    text = path.read_text(errors="replace")
    found = _NAUO_RE.findall(text)
    names: dict[str, str] = {}
    counts: dict[str, int] = {}
    for _, nid, nname in found:
        counts[nid] = counts.get(nid, 0) + 1
        names[nid] = nname
    names = {i: n for i, n in names.items() if counts[i] == 1}
    if "UUID_ATTRIBUTE" not in text.upper():
        return _NauoText(names, {})
    nauo_ids = {int(n): i for n, i, _ in found}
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
    return _NauoText(names, result)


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
    nauo = _nauo_text(path, warnings)
    transfer = reader.Reader().WS().TransferReader()
    by_name: dict[str, list[str]] = {}
    for nid, nname in nauo.names.items():
        by_name.setdefault(nname or nid, []).append(nid)  # OCCT names a component by NAUO name, else id

    def nauo_id(comp: TDF_Label) -> str | None:
        """The id of the component's NAUO.

        Leaf components map back through the transfer result. OCCT keeps no such link for
        sub-assembly components, so those are found by the name OCCT gave them (the NAUO name,
        or the NAUO id when the name is empty), and only when that name is unique in the file."""
        ent = transfer.EntityFromShapeResult(shapes.GetShape_s(comp), 1)
        if ent is not None and hasattr(ent, "Id"):
            return ent.Id().ToCString()
        ids = by_name.get(_name(comp), [])
        return ids[0] if len(ids) == 1 else None

    def occurrence_name(comp: TDF_Label, ref: TDF_Label, nid: str | None) -> str:
        """The NAUO name; if it is empty, the definition (product) name, not OCCT's fallback (the id)."""
        if nid is not None and nid in nauo.names:
            return nauo.names[nid] or _name(ref) or "Part"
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
                nid = nauo_id(comp)
                uuid = nauo.uuids.get(nid) if nid is not None else None
                if nauo.uuids and uuid is None and shapes.IsAssembly_s(ref):
                    warnings.append(f"no persistent ID found for sub-assembly occurrence '{_name(comp)}'")
                node.children.append(
                    build(ref, occurrence_name(comp, ref, nid), _matrix(shapes.GetLocation_s(comp)),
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
