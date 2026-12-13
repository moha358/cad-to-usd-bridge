"""Render the README demo GIF: production edits through a STEP revision, path-based vs. this tool.

    pixi run demo   ->  docs/media/reimport-demo.gif

Pair: testdata/pairs/delete_middle (Rev B deletes the second of four same-name bolts).
Edits: each bolt gets its own colour in Rev A.
  frame 1  Rev A with the edits
  frame 2  Rev B, edits re-applied by prim path with order-suffixed names (the v0.1 one-shot output)
  frame 3  Rev B through `cad2usd update`: edits stay on their bolts; the deleted bolt's edit is held

Rendering is a small numpy/Pillow z-buffer rasteriser (no GPU, no extra dependency), reading
the composed USD stage, so what is drawn is what USD composition produces.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pxr import Gf, Sdf, Usd, UsdGeom, Vt

from cad_to_usd_bridge.convert import convert
from cad_to_usd_bridge.evaluation import _ids_from_partmap, _order_paths
from cad_to_usd_bridge.project import ProjectFiles, update
from cad_to_usd_bridge.step_reader import read_step
from cad_to_usd_bridge.usd_writer import _identifier

ROOT = Path(__file__).resolve().parent.parent
PAIR = ROOT / "testdata" / "pairs" / "delete_middle"
OUT = ROOT / "docs" / "media" / "reimport-demo.gif"

EDITS = {"bolt_1": (0.85, 0.15, 0.15), "bolt_2": (0.95, 0.75, 0.1), "bolt_3": (0.15, 0.35, 0.9),
         "bolt_4": (0.15, 0.7, 0.3), "shaft": (0.65, 0.3, 0.8)}
W, H = 960, 600


# ------------------------------------------------------------------ rendering
def _color_of(prim: Usd.Prim):
    p = prim
    while p and not p.IsPseudoRoot():
        a = UsdGeom.PrimvarsAPI(p).GetPrimvar("displayColor")
        if a and a.HasAuthoredValue():
            v = a.Get()
            if v is not None and len(v):
                return np.array(v[0], dtype=float)
        p = p.GetParent()
    return np.array([0.7, 0.7, 0.7])


def triangles(stage_path: Path):
    stage = Usd.Stage.Open(str(stage_path))
    cache = UsdGeom.XformCache()
    tris, cols = [], []
    for prim in Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        pts = np.array(mesh.GetPointsAttr().Get(), dtype=float)
        idx = np.array(mesh.GetFaceVertexIndicesAttr().Get(), dtype=int).reshape(-1, 3)
        m = np.array(cache.GetLocalToWorldTransform(prim), dtype=float)
        world = np.c_[pts, np.ones(len(pts))] @ m
        tris.append(world[:, :3][idx])
        cols.append(np.repeat(_color_of(prim)[None], len(idx), axis=0))
    return np.concatenate(tris), np.concatenate(cols)


def view(az=-35.0, el=35.0):
    a, e = np.radians(az), np.radians(el)
    rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, np.cos(e), -np.sin(e)], [0, np.sin(e), np.cos(e)]])
    return rx @ rz  # applied to column vectors; camera looks along +y after rotation, z up


def render(tri: np.ndarray, col: np.ndarray, fit, size=(W, H - 140), ss=2) -> Image.Image:
    """Z-buffered flat-shaded rasterisation at `ss`x supersampling, then downsampled."""
    rot = view()
    p = tri @ rot.T  # (n,3,3); after rotation: x right, z up, y = depth (away from camera)
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = np.array([-0.4, -0.8, 0.6]); light /= np.linalg.norm(light)
    shade = 0.35 + 0.65 * np.abs(n @ light)
    rgb = np.clip(col * shade[:, None], 0, 1) ** (1 / 2.2)  # linear -> display
    (x0, _), (z0, _), s = fit
    w, h = size[0] * ss, size[1] * ss
    sx = (p[:, :, 0] - x0) * s * ss + 20 * ss
    sy = h - ((p[:, :, 2] - z0) * s * ss + 20 * ss)
    dep = p[:, :, 1]
    zbuf = np.full((h, w), np.inf)
    img = np.empty((h, w, 3)); img[:] = np.array([250, 250, 248]) / 255
    for i in range(len(p)):
        xs, ys, ds = sx[i], sy[i], dep[i]
        a = (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])
        if abs(a) < 1e-9:
            continue
        bx0, bx1 = max(int(np.floor(xs.min())), 0), min(int(np.ceil(xs.max())), w - 1)
        by0, by1 = max(int(np.floor(ys.min())), 0), min(int(np.ceil(ys.max())), h - 1)
        if bx0 > bx1 or by0 > by1:
            continue
        gx, gy = np.meshgrid(np.arange(bx0, bx1 + 1) + 0.5, np.arange(by0, by1 + 1) + 0.5)
        w0 = ((xs[1] - gx) * (ys[2] - gy) - (xs[2] - gx) * (ys[1] - gy)) / a
        w1 = ((xs[2] - gx) * (ys[0] - gy) - (xs[0] - gx) * (ys[2] - gy)) / a
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        z = w0 * ds[0] + w1 * ds[1] + w2 * ds[2]
        sub = zbuf[by0:by1 + 1, bx0:bx1 + 1]
        hit = inside & (z < sub)
        sub[hit] = z[hit]
        img[by0:by1 + 1, bx0:bx1 + 1][hit] = rgb[i]
    out = Image.fromarray((img * 255).astype(np.uint8))
    return out.resize(size, Image.LANCZOS)


def fit_for(tri: np.ndarray, size=(W, H - 140)):
    p = tri.reshape(-1, 3) @ view().T
    x0, x1, z0, z1 = p[:, 0].min(), p[:, 0].max(), p[:, 2].min(), p[:, 2].max()
    s = min((size[0] - 40) / (x1 - x0), (size[1] - 40) / (z1 - z0))
    cx = (size[0] - 40) / s - (x1 - x0)
    return (x0 - cx / 2, x1), (z0, z1), s


def frame(img: Image.Image, title: str, lines: list[tuple[str, tuple]]) -> Image.Image:
    out = Image.new("RGB", (W, H), (250, 250, 248))
    out.paste(img, (0, 70))
    d = ImageDraw.Draw(out)
    big, small = ImageFont.load_default(size=28), ImageFont.load_default(size=20)
    d.text((24, 20), title, fill=(30, 30, 30), font=big)
    y = H - 64
    for text, color in lines:
        d.text((24, y), text, fill=color, font=small)
        y += 28
    return out


# ------------------------------------------------------------------ scenes
def _author(layer_path: Path, path_colors: dict[str, tuple]) -> None:
    layer = Sdf.Layer.FindOrOpen(str(layer_path)) if layer_path.is_file() else Sdf.Layer.CreateNew(str(layer_path))
    for path, c in path_colors.items():
        spec = Sdf.CreatePrimInLayer(layer, path)
        spec.specifier = Sdf.SpecifierOver
        a = Sdf.AttributeSpec(spec, "primvars:displayColor", Sdf.ValueTypeNames.Color3fArray)
        a.default = Vt.Vec3fArray([Gf.Vec3f(*c)])
    layer.Save()


def _logical_order_paths(step: Path, truth_entries: list[dict]) -> dict[str, str]:
    """logical id -> order-suffixed prim path (the one-shot converter's naming)."""
    scene = read_step(step)
    paths: dict = {}
    _order_paths(scene.root, "/" + _identifier(scene.root.name), paths)
    pos = {(e["name"], tuple(float(v) for v in e["pos"])): e["id"] for e in truth_entries if e["parent"] is None}
    return {pos[(n.name, tuple(round(n.transform[3][i], 3) + 0.0 for i in range(3)))]: p for p, n in paths.items()}


def build(tmp: Path) -> list[Image.Image]:
    truth = json.loads((PAIR / "truth.json").read_text())

    # path-based baseline: one-shot convert, edits addressed by prim path
    convert(PAIR / "revA.step", tmp / "base_a.usda")
    convert(PAIR / "revB.step", tmp / "base_b.usda")
    a_paths = _logical_order_paths(PAIR / "revA.step", truth["revA"])
    _author(tmp / "base_edits.usda", {a_paths[i]: c for i, c in EDITS.items()})
    for name, geom in (("base_view_a.usda", "base_a.usda"), ("base_view_b.usda", "base_b.usda")):
        layer = Sdf.Layer.CreateNew(str(tmp / name))
        layer.subLayerPaths = ["./base_edits.usda", f"./{geom}"]
        layer.Save()

    # this tool: layered project
    files = ProjectFiles(tmp / "proj" / "model.usda")
    update(PAIR / "revA.step", files.root)
    ids = _ids_from_partmap(json.loads(files.partmap.read_text()), truth["revA"])
    by_id = {v: k for k, v in ids.items()}
    _author(files.edits, {by_id[i]: c for i, c in EDITS.items()})
    report = update(PAIR / "revB.step", files.root)
    held = [q["path"] for q in report["quarantined_edits"]]

    ta, ca = triangles(tmp / "base_view_a.usda")
    fit = fit_for(ta)
    grey, red, green = (90, 90, 90), (190, 30, 30), (20, 130, 50)
    f1 = frame(render(ta, ca, fit), "Rev A: a colour edit on each bolt (and the shaft)",
               [("Next revision: the 2nd bolt (yellow) is deleted; nothing else changes.", grey)])
    tb, cb = triangles(tmp / "base_view_b.usda")
    f2 = frame(render(tb, cb, fit), "Rev B, edits re-applied by prim path (name + order)",
               [("Bolt_1/Bolt_2 now name different bolts: 2 edits land on the WRONG part,", red),
                ("and the green edit is gone without a report.", red)])
    tc, cc = triangles(files.root)
    f3 = frame(render(tc, cc, fit), "Rev B, cad2usd update",
               [("Every edit stays on its own bolt. 0 mis-inherited.", green),
                (f"The deleted bolt's edit is held for review: {', '.join(held)} (quarantine layer).", grey)])
    return [f1, f2, f3]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        frames = build(Path(tmp))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(OUT, save_all=True, append_images=frames[1:], duration=[2600, 3400, 3800], loop=0, optimize=True)
    for i, f in enumerate(frames, 1):
        f.save(OUT.with_name(f"reimport-demo-{i}.png"), optimize=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
