"""Runs inside Blender (videogen/scene3d.py starts it): makes a character out of basic shapes, as a .glb.

    blender --background --factory-startup --python make_model.py -- <plan.json> <character.glb>

The plan (scene3d.plan_shaped) says everything, in the character's own axes (x to its left, y behind it, z up):
each shape with the bone it follows, the bones from joint to joint, and every clip as a pose for each frame. The
shapes become one skinned mesh with a material for each colour; a shape that is a mouth gets the shape keys "open"
and "round". Only Blender's own Python is used here.
"""

import json
import math
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

plan_path, out = sys.argv[sys.argv.index("--") + 1:][:2]
with open(plan_path, encoding="utf-8") as f:
    plan = json.load(f)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = plan["fps"]

armature = bpy.data.armatures.new("rig")
rig = bpy.data.objects.new(plan["name"], armature)
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for name, b in plan["bones"].items():   # (a parent comes before its children in the plan)
    bone = armature.edit_bones.new(name)
    bone.head, bone.tail = b["head"], b["tail"]
    if b["parent"]:
        bone.parent = armature.edit_bones[b["parent"]]
bpy.ops.object.mode_set(mode="OBJECT")

mesh = bpy.data.meshes.new("shapes")
body = bpy.data.objects.new(plan["name"] + " shapes", mesh)
scene.collection.objects.link(body)
groups = {name: body.vertex_groups.new(name=name).index for name in plan["bones"]}
bm = bmesh.new()
deform = bm.verts.layers.deform.verify()
colours, mouths = {}, []   # a material's place by its colour; (its vertices, its placing, how it grows) of each mouth


def linear(colour: str) -> tuple:
    """#rrggbb as Blender takes a colour."""
    return tuple((c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
                 for c in (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))) + (1.0,)


for s in plan["shapes"]:
    if s["colour"] not in colours:
        m = bpy.data.materials.new(s["colour"])
        m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = linear(s["colour"])
        m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.6
        mesh.materials.append(m)
        colours[s["colour"]] = len(mesh.materials) - 1
    placing = Matrix.Translation(s["at"]) @ Euler([math.radians(a) for a in s["turn"]], "XZY").to_matrix().to_4x4()
    M = placing @ Matrix.Diagonal((*s["size"], 1))
    if s["shape"] == "ball":
        made = bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=1, matrix=M)
    elif s["shape"] == "box":
        made = bmesh.ops.create_cube(bm, size=2, matrix=M)
    else:   # a tube, or a cone with its point up
        made = bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=1, radius2=0 if s["shape"] == "cone" else 1,
                                     depth=2, matrix=M)
    for v in made["verts"]:
        v[deform][groups[s["bone"]]] = 1.0
    for face in {f for v in made["verts"] for f in v.link_faces}:
        face.material_index = colours[s["colour"]]
        face.smooth = s["shape"] == "ball" or s["shape"] != "box" and len(face.verts) <= 4   # (a tube's ends stay flat)
    if s.get("mouth"):
        mouths.append((made["verts"], M, s["mouth"]))
bm.verts.index_update()   # (Blender fills the places of vertices it dropped, so a shape's are not in a row)
mouths = [([v.index for v in verts], M, grows) for verts, M, grows in mouths]
bm.to_mesh(mesh)
bm.free()
body.parent = rig
body.modifiers.new("rig", "ARMATURE").object = rig

if mouths:   # the mouth's own shape is the closed one; the keys grow it in its own axes
    body.shape_key_add(name="Basis")
    for key in ("open", "round"):
        block = body.shape_key_add(name=key)
        for verts, M, grows in mouths:
            grown = M @ Matrix.Diagonal((*grows[key], 1)) @ M.inverted()
            for i in verts:
                block.data[i].co = grown @ mesh.vertices[i].co

# A pose is given in the character's axes, about each bone's joint; a bone takes it in its own
rest = {b.name: armature.bones[b.name].matrix_local.to_3x3() for b in rig.pose.bones}
for b in rig.pose.bones:
    b.rotation_mode = "QUATERNION"
ad = rig.animation_data_create()
for clip in plan["clips"]:
    action = bpy.data.actions.new(clip["name"])
    ad.action = action
    for frame, pose in enumerate(clip["poses"]):
        for b in rig.pose.bones:   # (every bone in every clip: one a clip does not key would keep the clip before's)
            turn, move = (pose.get(b.name) or [0] * 6)[:3], (pose.get(b.name) or [0] * 6)[3:]
            R = rest[b.name]
            b.rotation_quaternion = (R.inverted() @ Euler([math.radians(a) for a in turn]).to_matrix() @ R).to_quaternion()
            b.location = R.inverted() @ Vector(move)
            b.keyframe_insert("rotation_quaternion", frame=frame)
            b.keyframe_insert("location", frame=frame)
    track = ad.nla_tracks.new()   # (kept on a track of its own, so the file holds every clip)
    track.name = clip["name"]
    track.strips.new(clip["name"], 0, action)
    track.mute = True
    ad.action = None
for b in rig.pose.bones:
    b.rotation_quaternion, b.location = (1, 0, 0, 0), (0, 0, 0)

bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=True, export_yup=True)
print("MVG made", len(plan["shapes"]), "shapes,", len(plan["bones"]), "bones,", len(plan["clips"]), "clips", flush=True)
