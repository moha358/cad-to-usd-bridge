"""Variant of Rev B: delete a MIDDLE bolt (30,-20) instead of the last one, to expose order-dependent naming."""
import sys, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import gen_step_pair as g
import cadquery as cq

a = cq.Assembly(name="Gearbox")
a.add(g.housing(16, 0), name="Housing", color=cq.Color(0.6, 0.6, 0.65))
a.add(g.shaft(), name="Shaft", loc=g.loc(0, 0, -35), color=cq.Color(0.8, 0.8, 0.8))
a.add(g.bearing(), name="Bearing__1", loc=g.loc(0, 0, 15), color=cq.Color(0.3, 0.3, 0.3))
a.add(g.bearing(), name="Bearing__2", loc=g.loc(0, 0, -25), color=cq.Color(0.3, 0.3, 0.3))
for i, (x, y) in enumerate([(30, 20), (-30, 20), (-30, -20)], 1):   # (30,-20) deleted
    a.add(g.bolt(), name=f"Bolt__{i}", loc=g.loc(x, y, 15), color=cq.Color(0.2, 0.2, 0.2))
out = Path("testdata/pair_v0/gearbox_revB_deleteMiddle.step")
g.export_with_duplicate_names(a, out)
print("wrote", out)
