"""List part prims (under the assembly) with world position (mm) and instancing flags. Usage: dump_prims.py file.usda"""
import sys
from pxr import Usd, UsdGeom
st = Usd.Stage.Open(sys.argv[1])
mpu = UsdGeom.GetStageMetersPerUnit(st)
print("upAxis", UsdGeom.GetStageUpAxis(st), "metersPerUnit", mpu)
cache = UsdGeom.XformCache()
for p in st.Traverse():
    if p.GetTypeName() != "Xform" or p.GetPath().pathElementCount < 3: continue
    m = cache.GetLocalToWorldTransform(p)
    t = tuple(round(v * mpu * 1000, 3) for v in m.ExtractTranslation())
    kids = [c.GetName() for c in p.GetChildren()]
    print(f"{p.GetPath()}  world_mm={t} instanceable={p.IsInstanceable()} refs={p.HasAuthoredReferences()} children={kids}")
