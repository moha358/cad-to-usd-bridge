"""Shape fingerprint of a part definition: a short hash of rounded global properties.

Used only as ONE matching signal, never alone (docs/design/identity-matching.md). Equal
fingerprints mean "same size, mass distribution and topology counts in the part's own
coordinates", not "same part".
"""
from __future__ import annotations

import hashlib

from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS_Shape
from OCP.TopTools import TopTools_IndexedMapOfShape


def _g(v: float) -> str:
    """6 significant digits; tiny values collapse to 0 so float noise does not change the hash."""
    return "0" if abs(v) < 1e-6 else f"{v:.6g}"


def _count(shape: TopoDS_Shape, kind) -> int:
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, m)
    return m.Extent()


def shape_fingerprint(shape: TopoDS_Shape) -> str:
    vp, sp = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, vp)
    BRepGProp.SurfaceProperties_s(shape, sp)
    com = vp.CentreOfMass()
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    x0, y0, z0, x1, y1, z1 = box.Get() if not box.IsVoid() else (0, 0, 0, 0, 0, 0)
    parts = [
        _g(vp.Mass()), _g(sp.Mass()),
        _g(com.X()), _g(com.Y()), _g(com.Z()),
        _g(x1 - x0), _g(y1 - y0), _g(z1 - z0),
        str(_count(shape, TopAbs_FACE)), str(_count(shape, TopAbs_EDGE)), str(_count(shape, TopAbs_VERTEX)),
    ]
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]
