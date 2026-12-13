"""Run inside Blender: import a USD file and print, for every part mesh, its world position and material.

    blender --background --factory-startup --python scripts/blender_check.py -- MODEL.usda [--no-scene-instancing]

Uses Blender's default USD import options (Scene Instancing on) unless --no-scene-instancing is given.
Instanced parts are listed through their collection instances. Used by docs/guides/reimport-walkthrough.md.
Prints lines like
    MESH <name> at (x, y, z) mm  material=<name>
    INSTANCE <name> at (x, y, z) mm  material=<name>
"""
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
path = args[0]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.usd_import(filepath=path, support_scene_instancing="--no-scene-instancing" not in args)
bpy.context.view_layer.update()


def materials(ob) -> str:
    return ",".join(sorted({s.material.name for s in ob.material_slots if s.material})) or "-"


def centre_mm(matrix, mesh) -> tuple:
    # the stage is in mm (metersPerUnit 0.001); Blender imports in metres
    verts = [matrix @ v.co for v in mesh.vertices]
    return tuple(round(sum(v[i] for v in verts) / len(verts) * 1000.0) for i in range(3))


prototype_objects = {o for c in bpy.data.collections if c.users_dupli_group for o in c.all_objects}
rows = []
for ob in bpy.context.scene.objects:
    if ob.type == "EMPTY" and ob.instance_type == "COLLECTION" and ob.instance_collection:
        for o in ob.instance_collection.all_objects:
            if o.type == "MESH":
                rows.append((centre_mm(ob.matrix_world @ o.matrix_world, o.data), "INSTANCE", ob.name, materials(o)))
    elif ob.type == "MESH" and ob not in prototype_objects:
        rows.append((centre_mm(ob.matrix_world, ob.data), "MESH", ob.name, materials(ob)))
for (x, y, z), kind, name, mats in sorted(rows):
    print(f"{kind} {name} at ({x}, {y}, {z}) mm  material={mats}")
