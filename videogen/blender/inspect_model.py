"""Runs inside Blender (videogen/scene3d.py starts it): says what a .glb model holds, as JSON.

    blender --background --factory-startup --python inspect_model.py -- <model.glb> <details.json> [<portrait.png>]

The details: its movement clips with their seconds, its expressions (shape keys), its size, its triangles and
bones, its materials, the bones a head, a jaw and each hand could be, and how fast its walking and running clips
step. With a third path, a picture of the model on a
transparent background (its thumbnail). Only Blender's own Python is used here.
"""

import json
import math
import re
import sys

import bpy
from mathutils import Vector

FPS = 30   # the app's frame rate: clips are imported at it, so a clip's frames are the app's frames
model, out = sys.argv[sys.argv.index("--") + 1:][:2]
portrait = (sys.argv[sys.argv.index("--") + 1:] + [""])[2]

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = FPS
bpy.ops.import_scene.gltf(filepath=model, guess_original_bind_pose=False)   # (as build_scene.py imports it)
dg = bpy.context.evaluated_depsgraph_get()

lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
triangles, materials, expressions, bones, rig = 0, {}, [], [], None
for o in scene.objects:
    if o.name.startswith("Icosphere") and o.type == "MESH" and not o.data.materials:
        o.hide_render = True   # the importer's shape for showing bones, not part of the model
        continue
    if o.type == "ARMATURE":
        bones += [b.name for b in o.data.bones]
        rig = rig or o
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


def side(name: str) -> str:
    """"left" or "right" for a bone named for one side ("Hand.L", "LeftHand", "hand_r"), else ""."""
    low = name.lower()
    return next((word for word, letter in (("left", "l"), ("right", "r"))
                 if word in low or re.search(rf"(^|[._\- ]){letter}($|[._\- ])", low)), "")


# the clips a character goes somewhere with (scene3d.ROLES: walk and run, and others an act may name for a walk)
MOVING = ("walk", "run", "jog", "sprint", "skip", "march", "sneak", "tiptoe")


def paces() -> dict:
    """How fast each walking or running clip steps, in the model's own units a second: the speed at which a foot
    goes backwards while it is on the ground (its lowest tenth says which way that is). A model without feet, or a
    clip whose feet stay where they are, has none."""
    feet = [b for b in bones if "foot" in b.lower() or "ankle" in b.lower()]
    ad = rig.animation_data if rig else None
    if not feet or not ad:
        return {}
    had, muted, frame, out = ad.action, [t.mute for t in ad.nla_tracks], scene.frame_current, {}
    for t in ad.nla_tracks:
        t.mute = True
    for action in bpy.data.actions:
        if not any(w in action.name.lower() for w in MOVING) or action.frame_range[1] <= action.frame_range[0]:
            continue
        ad.action = action
        if getattr(ad, "action_slot", True) is None and ad.action_suitable_slots:   # (Blender 4.4 on)
            ad.action_slot = ad.action_suitable_slots[0]
        places = {name: [] for name in feet}
        for f in range(int(action.frame_range[0]), int(action.frame_range[1]) + 1):
            scene.frame_set(f)
            for name in feet:
                places[name].append(rig.matrix_world @ rig.pose.bones[name].head)
        speeds = []
        for ps in places.values():
            zs = [p.z for p in ps]
            low, tall = min(zs), max(zs) - min(zs)
            steps = [(zs[i], (ps[i + 1] - ps[i]).to_2d()) for i in range(len(ps) - 1)]
            back = sum((v for z, v in steps if z <= low + 0.1 * tall), Vector((0, 0)))
            if back.length < 1e-6:
                continue
            back.normalize()
            # (a foot swinging forwards close to the ground is not on it)
            down = [v.dot(back) * FPS for z, v in steps if z <= low + 0.2 * tall and v.dot(back) > 0]
            if down:
                speeds.append(sum(down) / len(down))
        if speeds:
            out[action.name] = round(sum(speeds) / len(speeds), 3)
    ad.action = had
    for t, was in zip(ad.nla_tracks, muted):
        t.mute = was
    scene.frame_set(frame)
    return out


def face_of(action) -> dict:
    """What a clip does to the face (a laugh): how far it takes each shape key at its most, for those it moves."""
    curves = []
    try:
        for slot in action.slots:   # (Blender 4.4 on: one action, a slot for the bones and one for the shape keys)
            if slot.target_id_type == "KEY":
                for layer in action.layers:
                    for strip in layer.strips:
                        bag = strip.channelbag(slot)
                        curves += list(bag.fcurves) if bag else []
    except AttributeError:   # (before: the shape keys' curves are an action of their own, which is no clip of the bones)
        curves = []
    most = {}
    for c in curves:
        name = re.match(r'key_blocks\["(.+)"\]\.value$', c.data_path)
        peak = max((abs(k.co[1]) for k in c.keyframe_points), default=0.0)
        if name and peak > 0.01:
            most[name.group(1)] = round(max(peak, most.get(name.group(1), 0.0)), 3)
    return most


pace = paces()
clips = [{"name": a.name, "seconds": round((a.frame_range[1] - a.frame_range[0]) / FPS, 3)}
         | ({"pace": pace[a.name]} if a.name in pace else {}) | ({"face": face_of(a)} if face_of(a) else {})
         for a in bpy.data.actions if a.frame_range[1] > a.frame_range[0]]
details = {
    "clips": sorted(clips, key=lambda c: c["name"].lower()), "expressions": expressions,
    "box": {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi]} if triangles else None,
    "triangles": triangles, "bones": len(bones), "head": named(("head",)), "jaw": named(("jaw", "chin")),
    "hands": {s: next((b for w in ("hand", "palm", "wrist", "lowerarm", "forearm") for b in bones
                       if w in b.lower() and side(b) == s), "") for s in ("left", "right")},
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
