"""Runs inside Blender (videogen/scene3d.py starts it): says what a .glb model holds, as JSON.

    blender --background --factory-startup --python inspect_model.py -- <model.glb> <details.json> [<portrait.png>]

The details: its movement clips with their seconds, its expressions (shape keys), its size, its triangles and
bones, its materials, and the bones a head or a jaw could be. With a third path, a picture of the model on a
transparent background (its thumbnail). Only Blender's own Python is used here.
"""

import json
import math
import sys

import bpy
from mathutils import Vector

FPS = 30   # the app's frame rate: clips are imported at it, so a clip's frames are the app's frames
model, out = sys.argv[sys.argv.index("--") + 1:][:2]
portrait = (sys.argv[sys.argv.index("--") + 1:] + [""])[2]

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = FPS
bpy.ops.import_scene.gltf(filepath=model)
dg = bpy.context.evaluated_depsgraph_get()

lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
triangles, materials, expressions, bones = 0, {}, [], []
for o in scene.objects:
    if o.name.startswith("Icosphere") and o.type == "MESH" and not o.data.materials:
        o.hide_render = True   # the importer's shape for showing bones, not part of the model
        continue
    if o.type == "ARMATURE":
        bones += [b.name for b in o.data.bones]
    if o.type != "MESH":
        continue
    e = o.evaluated_get(dg)
    mesh = e.to_mesh()
    mesh.calc_loop_triangles()
    triangles += len(mesh.loop_triangles)
    for t in mesh.loop_triangles:
        slot = o.material_slots[t.material_index].material if t.material_index < len(o.material_slots) else None
        if slot:
            entry = materials.setdefault(slot.name, {"name": slot.name, "triangles": 0, "textured": bool(
                slot.use_nodes and any(n.type == "TEX_IMAGE" for n in slot.node_tree.nodes))})
            entry["triangles"] += 1
    e.to_mesh_clear()
    for c in o.bound_box:
        w = o.matrix_world @ Vector(c)
        lo, hi = Vector(map(min, lo, w)), Vector(map(max, hi, w))
    if o.data.shape_keys:
        expressions += [k.name for k in o.data.shape_keys.key_blocks[1:] if k.name not in expressions]


def named(words: tuple) -> str:
    """The first bone whose name has one of the words (a head to nod, a jaw to open)."""
    return next((b for w in words for b in bones if w in b.lower()), "")


clips = [{"name": a.name, "seconds": round((a.frame_range[1] - a.frame_range[0]) / FPS, 3)}
         for a in bpy.data.actions if a.frame_range[1] > a.frame_range[0]]
details = {
    "clips": sorted(clips, key=lambda c: c["name"].lower()), "expressions": expressions,
    "box": {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi]} if triangles else None,
    "triangles": triangles, "bones": len(bones), "head": named(("head",)), "jaw": named(("jaw", "chin")),
    "materials": sorted(materials.values(), key=lambda m: -m["triangles"]),
}

if portrait and triangles:   # the model alone, from the front and a little above, on nothing
    size = hi - lo
    centre = (lo + hi) / 2
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    cam.data.lens = 50
    scene.collection.objects.link(cam)
    scene.camera = cam
    reach = max(size.z, size.x) * 0.62 / math.tan(math.atan(18 / 50))
    cam.location = centre + Vector((0.35 * reach, -reach, 0.12 * reach))
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy = 3.5
    sun.rotation_euler = (math.radians(55), 0, math.radians(25))
    scene.collection.objects.link(sun)
    world = bpy.data.worlds.new("light")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.85, 0.88, 0.95, 1)
    scene.world = world
    r = scene.render
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            r.engine = engine
            break
        except TypeError:
            continue
    scene.eevee.taa_render_samples = 16
    scene.view_settings.view_transform = "Standard"
    r.film_transparent = True
    r.resolution_x, r.resolution_y, r.resolution_percentage = 512, 512, 100
    r.image_settings.file_format, r.image_settings.color_mode = "PNG", "RGBA"
    r.filepath, r.use_file_extension = portrait, False
    bpy.ops.render.render(write_still=True)

with open(out, "w", encoding="utf-8") as f:
    json.dump(details, f, indent=1)
print("MVG inspected", len(clips), "clips,", triangles, "triangles")
