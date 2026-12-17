"""Runs inside Blender (videogen/scene3d.py starts it): builds each shot of a job and renders the frames asked for.

    blender --background --factory-startup --python build_scene.py -- <job.json>

The job is the app's own arithmetic carried out, never a model's code: {"plans": [plan, ...]}. A plan says where
everything is and when (videogen/scene3d.plan_shot): the set's pieces, each character's model file, its places and
turns as keyframes, its clips as strips, its expressions, what it holds, the camera's places, and the frames to render as
[frame, file] pairs. The app asks only for the frames it does not have yet, so a run that was stopped goes on
where it was; each frame is written under another name and takes its file's name when it is whole. Progress is
printed as lines starting with "MVG".

Only Blender's own Python is used here (the standard library, bpy and mathutils), nothing from the app's packages.
"""

import json
import math
import os
import re
import sys
import time

import bpy
from mathutils import Matrix, Quaternion, Vector

if os.name == "nt":   # Windows and its display stay awake while this renders, as a Mac does with caffeinate (TASK-129)
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)   # continuous, system, display
    except Exception:   # (a render without it is only slower when Windows dozes)
        pass


def linear(hex_colour: str) -> tuple:
    """A "#rrggbb" colour as Blender's materials take one (linear light), so it comes out as written."""
    out = []
    for i in (1, 3, 5):
        c = int(hex_colour[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (*out, 1.0)


_materials: dict = {}


def material(colour: str, rough: float = 0.7, glow: float = 0.0):
    key = (colour, rough, glow)
    if key not in _materials:
        m = bpy.data.materials.new(f"mvg {colour} {rough} {glow}")
        m.use_nodes = True
        bsdf = m.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = linear(colour)
        bsdf.inputs["Roughness"].default_value = rough
        if glow:
            bsdf.inputs["Emission Color"].default_value = linear(colour)
            bsdf.inputs["Emission Strength"].default_value = glow
        _materials[key] = m
    return _materials[key]


def straight(owner, soft: tuple = ()) -> None:
    """Make what was keyed on `owner` move in straight lines between its keys, as the app's arithmetic does (a new
    key eases in and out, whatever the preferences say). What is named in `soft` starts and ends gently instead (a
    turn)."""
    action = owner.animation_data.action if owner.animation_data else None
    if not action:
        return
    if hasattr(action, "layers"):   # Blender 4.4 on: an action keeps its curves per slot
        curves = [c for layer in action.layers for strip in layer.strips for bag in strip.channelbags for c in bag.fcurves]
    else:
        curves = list(action.fcurves)
    for curve in curves:
        for key in curve.keyframe_points:
            key.interpolation, key.easing = ("SINE", "EASE_IN_OUT") if curve.data_path in soft else ("LINEAR", "AUTO")


def empty(name: str, at=(0, 0, 0), parent=None):
    obj = bpy.data.objects.new(name, None)
    obj.location = at
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent
    return obj


def shape(kind: str, colour: str, at, scale=(1, 1, 1), parent=None, turn=(0, 0, 0), rough=0.7, glow=0.0, smooth=True,
          **more):
    """One basic shape of a set's piece: a ball, tube, cone, box, flat or stone. Its size is in its mesh, so that a
    line drawn around it (the toon look) is as thick all round."""
    add = {"ball": lambda: bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12),
           "tube": lambda: bpy.ops.mesh.primitive_cylinder_add(vertices=more.get("sides", 16)),
           "cone": lambda: bpy.ops.mesh.primitive_cone_add(vertices=more.get("sides", 20)),
           "box": lambda: bpy.ops.mesh.primitive_cube_add(size=1),
           "flat": lambda: bpy.ops.mesh.primitive_plane_add(size=1),
           "stone": lambda: bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1)}[kind]
    add()
    obj = bpy.context.object
    obj.data.transform(Matrix.Diagonal((*scale, 1)))
    obj.location, obj.rotation_euler = at, turn
    obj["plain"] = kind == "flat" or bool(more.get("plain"))   # (no line around the ground, the sea or a star)
    obj.data.materials.append(material(colour, rough, glow))
    if smooth and kind in ("ball", "tube", "cone"):
        obj.data.polygons.foreach_set("use_smooth", [True] * len(obj.data.polygons))
    obj.parent = parent
    return obj


# ---------------------------------------------------------------------------- the set
def piece(item: dict, kit: str, dim: float = 1.0) -> None:
    """One piece of the set, built from basic shapes under a root that places, turns and sizes it."""
    root = empty(item["kind"], (item["x"], item["y"], item.get("z", 0)))
    root.rotation_euler = (0, 0, math.radians(item.get("turn", 0)))
    root.scale = (item.get("size", 1),) * 3
    snowy, sandy = kit == "snow", kit == "desert"
    kind = item["kind"]
    if kind == "tree":
        shape("tube", "#6b4423", (0, 0, 0.7), (0.17, 0.17, 0.7), root)
        shape("cone", "#eef4fa" if snowy else "#2f7d32", (0, 0, 2.3), (1.0, 1.0, 1.15), root)
        shape("cone", "#ffffff" if snowy else "#3c9440", (0, 0, 3.2), (0.72, 0.72, 0.85), root)
    elif kind == "bush":
        for dx, s in ((-0.45, 0.5), (0.0, 0.65), (0.5, 0.48)):
            shape("ball", "#dfe9f2" if snowy else "#3f9b46", (dx, 0, s * 0.75), (s, s * 0.9, s * 0.8), root)
    elif kind == "rock":
        shape("stone", "#8d9199", (0, 0, 0.28), (0.6, 0.5, 0.38), root, smooth=False)
        shape("stone", "#7b8088", (0.5, 0.15, 0.17), (0.32, 0.3, 0.22), root, smooth=False)
    elif kind == "cloud":
        for dx, s in ((-1.0, 0.8), (0.0, 1.15), (1.05, 0.75)):
            shape("ball", "#ffffff", (dx, 0, 0), (s * 1.25, s * 0.8, s * 0.6), root, rough=1.0, glow=round(0.35 * dim, 3))   # (dim at night)
    elif kind == "house":
        shape("box", "#f1e2c4", (0, 0, 1.2), (3.2, 2.6, 2.4), root)
        shape("cone", "#b5482f", (0, 0, 3.2), (2.6, 2.2, 0.8), root, turn=(0, 0, math.radians(45)), sides=4, smooth=False)
        shape("box", "#6b4423", (0, -1.31, 0.75), (0.7, 0.05, 1.5), root)
        for dx in (-1.0, 1.0):
            shape("box", "#bfe3ff", (dx, -1.31, 1.5), (0.6, 0.05, 0.6), root, rough=0.2)
    elif kind == "fence":
        for dx in (-1.5, -0.5, 0.5, 1.5):
            shape("box", "#f4efe6", (dx, 0, 0.45), (0.1, 0.1, 0.9), root)
        for z in (0.35, 0.7):
            shape("box", "#f4efe6", (0, 0, z), (3.1, 0.05, 0.1), root)
    elif kind == "bench":
        shape("box", "#8a5a2b", (0, 0, 0.5), (1.8, 0.5, 0.08), root)
        shape("box", "#8a5a2b", (0, 0.22, 0.85), (1.8, 0.08, 0.5), root)
        for dx in (-0.8, 0.8):
            shape("box", "#4a4a4f", (dx, 0, 0.25), (0.08, 0.45, 0.5), root)
    elif kind == "lamp":
        shape("tube", "#3a3d45", (0, 0, 1.5), (0.06, 0.06, 1.5), root)
        shape("ball", "#ffe9a6", (0, 0, 3.15), (0.24, 0.24, 0.24), root, glow=2.5)
    elif kind == "cactus":
        green = "#e4efe6" if snowy else "#3f9b46"
        shape("tube", green, (0, 0, 0.9), (0.22, 0.22, 0.9), root)
        shape("ball", green, (0, 0, 1.8), (0.22, 0.22, 0.22), root)
        for side, low, high in ((-1, 0.85, 1.5), (1, 1.15, 1.75)):   # an arm each side: out, then up
            shape("tube", green, (side * 0.3, 0, low), (0.11, 0.11, 0.3), root, turn=(0, math.radians(90), 0))
            shape("tube", green, (side * 0.5, 0, (low + high) / 2), (0.11, 0.11, (high - low) / 2), root)
            shape("ball", green, (side * 0.5, 0, high), (0.11, 0.11, 0.11), root)
    elif kind == "flowers":
        for k, (dx, dy) in enumerate(((-0.4, 0.1), (-0.15, -0.2), (0.1, 0.15), (0.35, -0.1), (0.5, 0.2))):
            shape("tube", "#3c9440", (dx, dy, 0.2), (0.02, 0.02, 0.2), root, sides=6)
            shape("ball", ("#f06aa8", "#f2c230", "#ffffff", "#e8463c", "#b07cf0")[k], (dx, dy, 0.43), (0.1, 0.1, 0.07), root)
    elif kind == "table":
        shape("box", "#a8703a", (0, 0, 0.78), (1.5, 0.85, 0.08), root)
        for dx in (-0.65, 0.65):
            for dy in (-0.32, 0.32):
                shape("box", "#8a5a2b", (dx, dy, 0.37), (0.08, 0.08, 0.74), root)
    elif kind == "chair":
        shape("box", "#a8703a", (0, 0, 0.46), (0.5, 0.5, 0.06), root)
        shape("box", "#a8703a", (0, 0.22, 0.85), (0.5, 0.06, 0.7), root)
        for dx in (-0.2, 0.2):
            for dy in (-0.2, 0.2):
                shape("box", "#8a5a2b", (dx, dy, 0.22), (0.05, 0.05, 0.44), root)
    elif kind == "sign":   # (a blank board: the app writes no words in 3D)
        shape("tube", "#8a5a2b", (0, 0, 0.8), (0.05, 0.05, 0.8), root, sides=8)
        shape("box", "#f4efe6", (0, -0.03, 1.55), (1.2, 0.06, 0.65), root)
    elif kind == "car":
        shape("box", "#e8463c", (0, 0, 0.55), (2.5, 1.15, 0.5), root)
        shape("box", "#bfe3ff", (-0.15, 0, 1.02), (1.35, 1.05, 0.45), root, rough=0.2)
        for dx in (-0.8, 0.8):
            for dy in (-0.58, 0.58):
                shape("tube", "#2a2a2e", (dx, dy, 0.3), (0.3, 0.3, 0.1), root, turn=(math.radians(90), 0, 0))
    elif kind == "mountain":
        shape("cone", "#c48a56" if sandy else "#8d93a3", (0, 0, 5.0), (8.0, 6.0, 5.0), root, sides=7, smooth=False)
        shape("cone", "#e3b784" if sandy else "#ffffff", (0, 0, 8.4), (2.62, 1.97, 1.6), root, sides=7, smooth=False)
    elif kind == "star":
        shape("stone", "#fff6d8", (0, 0, 0), (0.18, 0.18, 0.18), root, glow=4.0, plain=True)


def build_set(stage: dict) -> None:
    kit = stage["kit"]
    if not stage.get("clear"):   # (a layer has no ground: the edit's own background is behind its cast)
        shape("flat", stage["ground"], (0, 60, 0), (400, 400, 1), rough=0.9)
    if stage.get("hills"):
        for x, y, s in ((-22, 34, 9.0), (4, 40, 12.0), (27, 33, 8.0)):
            shape("ball", stage["hills"], (x, y, -s * 0.25), (s * 1.9, s, s * 0.62), rough=0.95)
    if stage.get("sea"):
        shape("flat", stage["sea"], (0, 112, 0.02), (400, 200, 1), rough=0.25)
    if stage.get("walls"):   # a room: a back wall and two side walls, a darker strip along the floor
        shape("box", stage["walls"], (0, 7.6, 3.5), (44, 0.2, 7))
        shape("box", "#8a6a48", (0, 7.48, 0.12), (44, 0.06, 0.24))
        for side in (-1, 1):
            shape("box", stage["walls"], (side * 15, -2.4, 3.5), (0.2, 20, 7))
    if stage.get("road"):   # a street's road behind the acting area, with its middle line
        shape("flat", stage["road"], (0, 7.3, 0.02), (400, 3.4, 1), rough=0.8)
        for k in range(-14, 15):
            shape("flat", "#f4efe6", (k * 3.0, 7.3, 0.03), (1.4, 0.14, 1), rough=0.8)
    behind = stage.get("backdrop")
    if behind:   # a picture of the edit standing behind the stage: seen as it is, whatever the light, and casting no shadow
        bpy.ops.mesh.primitive_plane_add(size=1)
        flat = bpy.context.object
        flat.data.transform(Matrix.Diagonal((behind["w"], behind["h"], 1, 1)))
        flat.location, flat.rotation_euler = (behind["x"], behind["y"], behind["z"]), (math.radians(90), 0, 0)
        flat["plain"], flat.visible_shadow = True, False
        m = bpy.data.materials.new("backdrop")
        m.use_nodes = True
        m.node_tree.nodes.clear()
        picture, seen, out = (m.node_tree.nodes.new(n) for n in ("ShaderNodeTexImage", "ShaderNodeEmission", "ShaderNodeOutputMaterial"))
        picture.image = bpy.data.images.load(behind["file"])
        m.node_tree.links.new(picture.outputs["Color"], seen.inputs["Color"])
        m.node_tree.links.new(seen.outputs[0], out.inputs["Surface"])
        flat.data.materials.append(m)
    light = stage["light"]   # (its time of day: scene3d.LIGHTS)
    for item in stage["items"]:
        piece(item, kit, min(1.0, light["sun"] / 3.4))
    # The sky is seen as its colour is written, and lights the set with less of it; with the sun, a lit surface
    # then comes out about as its own colour is written, and a shadow darker
    world = bpy.data.worlds.new("sky")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    seen, lights = nodes["Background"], nodes.new("ShaderNodeBackground")
    seen.inputs[0].default_value = linear(stage["sky"])
    lights.inputs[0].default_value = linear(light.get("ambient") or stage["sky"])
    lights.inputs[1].default_value = light["fill"]
    path, mix = nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMixShader")
    links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(lights.outputs[0], mix.inputs[1])
    links.new(seen.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], nodes["World Output"].inputs["Surface"])
    bpy.context.scene.world = world
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy, sun.data.angle, sun.data.color = light["sun"], math.radians(8), linear(light["colour"])[:3]   # (a wide sun: soft shadows)
    sun.rotation_euler = (math.radians(light["lean"]), 0, math.radians(light["turn"]))
    bpy.context.scene.collection.objects.link(sun)


def thing(name: str, kind: str, colour: str | None):
    """A small thing to hold, built from basic shapes about one unit in size, its grip at its root."""
    root = empty(name)
    if kind == "ball":
        shape("ball", colour or "#e8463c", (0, 0, 0), (0.5, 0.5, 0.5), root, rough=0.4)
    elif kind == "balloon":   # (on a string long enough to float over its holder's head)
        shape("tube", "#f4efe6", (0, 0, 2.3), (0.03, 0.03, 2.3), root, sides=6)
        shape("ball", colour or "#e8463c", (0, 0, 5.6), (1.0, 1.0, 1.25), root, rough=0.25)
    elif kind == "flower":
        shape("tube", "#3c9440", (0, 0, 0.7), (0.035, 0.035, 0.7), root, sides=8)
        shape("ball", "#f2c230", (0, 0, 1.45), (0.16, 0.16, 0.16), root)
        for k in range(5):
            a = math.radians(72 * k)
            shape("ball", colour or "#f06aa8", (0.26 * math.cos(a), 0, 1.45 + 0.26 * math.sin(a)), (0.17, 0.08, 0.17), root)
    elif kind == "flag":
        shape("tube", "#8d9199", (0, 0, 1.3), (0.03, 0.03, 1.3), root, sides=8)
        shape("box", colour or "#e8463c", (0.48, 0, 2.25), (0.9, 0.03, 0.6), root)
    elif kind == "cup":
        shape("tube", colour or "#f4efe6", (0, 0, 0.3), (0.3, 0.3, 0.3), root, rough=0.3)
        shape("box", colour or "#f4efe6", (0.36, 0, 0.3), (0.14, 0.06, 0.3), root, rough=0.3)
    return root


# ---------------------------------------------------------------------------- the characters
def helper(obj) -> bool:
    """The glTF importer's own shape for showing bones (not part of a model)."""
    return obj.type == "MESH" and obj.name.startswith("Icosphere") and not obj.data.materials


def lay(track, action, start: int, length: float, rate: float = 1.0, once: bool = False, hold: float | None = None):
    """A strip of `length` frames from `start`: the clip played at `rate` (again and again, or `once` and no
    further), or with `hold` its pose at that frame of the clip, kept. The strip, and the frame of the clip it
    ends on."""
    strip = track.strips.new(action.name, int(start), action)
    if getattr(strip, "action_slot", True) is None and strip.action_suitable_slots:   # (Blender 4.4 on)
        strip.action_slot = strip.action_suitable_slots[0]
    strip.extrapolation = "NOTHING"   # (a pose held past its strip would stay in the bones the next clip does not move)
    first, last = action.frame_range
    whole = last - first
    if hold is not None:   # a sliver of the clip that ends in that pose, stretched over the strip (a strip cannot stand still)
        span = min(whole, max(0.05, length / 900))   # (a strip is stretched a thousand times at most)
        low = min(max(first, hold - span), last - span)
        strip.action_frame_start, strip.action_frame_end = low, low + span
        # By the sliver as Blender keeps it (32-bit), and a hair short: stretched, its end must not reach into the
        # frames of the strip that follows it on this track, which Blender then refuses to add
        strip.scale = max(length, 1) / (strip.action_frame_end - strip.action_frame_start) * (1 - 1e-6)
        return strip, low + span
    played = length * rate
    if once or 0 < played < whole:   # the clip's start only (a repeat cannot go below a tenth of a clip)
        strip.action_frame_end = first + min(played, whole)
        ends = strip.action_frame_end
    else:
        ends = first + (played % whole or whole) if whole > 0 else first
    if rate != 1:
        strip.scale = 1 / rate
    if whole > 0 and not once and played >= whole:   # (a hair short: a 32-bit end must not reach into the next strip's frames)
        strip.repeat = played / whole * (1 - 1e-6)
    return strip, ends


def character(member: dict) -> None:
    """One cast member: its model imported under a root that stands on the ground at its place, scaled to its
    height and tinted; its clips laid out as strips; its places, turns and expressions keyed; a thing in its
    hand."""
    had_objects, had_actions = set(bpy.data.objects), set(bpy.data.actions)
    # (its pose as the file gives it is the rest pose: Blender puts a bone no clip is moving back to its rest pose,
    # and the importer's guess at one, from the skin, has the sample robot's arms straight out)
    bpy.ops.import_scene.gltf(filepath=member["file"], guess_original_bind_pose=False)
    new = [o for o in bpy.data.objects if o not in had_objects]
    clips = {}
    for action in (a for a in bpy.data.actions if a not in had_actions):
        base = re.sub(r"\.\d{3}$", "", action.name)   # (a second copy of a model gets "Walking.001")
        clips[base if base in member["clips"] else action.name] = action
    named = bpy.data.objects.get(member["name"])
    if named:   # (an object of a model has this member's name, and a member's root is found by it)
        named.name = member["name"] + " (model)"
    root = empty(member["name"])
    lo, hi = member["box"]["min"], member["box"]["max"]
    grow = member["height"] / (hi[2] - lo[2])
    for o in new:
        if helper(o):
            o.hide_render = True
        elif o.parent is None:   # (the model's own middle over the root, its feet on the ground)
            o.parent = root
            o.location = Vector(o.location) - Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))
    root.scale = (grow,) * 3
    if member.get("colour"):
        for o in new:
            for m in (o.data.materials if o.type == "MESH" else ()):
                if m and m.use_nodes and re.sub(r"\.\d{3}$", "", m.name) in member["tint"]:
                    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = linear(member["colour"])
    for o in new:
        if o.type == "MESH" and o.data.shape_keys:   # the face: the clips' own expressions make way for the shot's
            o.data.shape_keys.animation_data_clear()
            blocks = o.data.shape_keys.key_blocks
            for block in blocks[1:]:
                block.value = 0
            for frame, name, value in member["feels"]:
                if name in blocks:
                    blocks[name].value = value
                    blocks[name].keyframe_insert("value", frame=frame)
            straight(o.data.shape_keys)
    rig = next((o for o in new if o.type == "ARMATURE"), None) or next((o for o in new if o.animation_data), None)
    if rig and rig.animation_data:
        ad = rig.animation_data
        ad.action = None
        for track in list(ad.nla_tracks):
            ad.nla_tracks.remove(track)
        # The clips in turn on two tracks, so that each eases into the next: the pose the one before ended in is
        # kept for the strip's "ease" frames, and the upper of the two fades (in when it is the new clip, out when
        # it is the kept pose)
        tracks, before, k = (ad.nla_tracks.new(), ad.nla_tracks.new()), None, 0
        for s in member["strips"]:
            action = clips.get(s["clip"])
            if not action:
                continue
            length, ease = s["end"] - s["start"], s.get("ease", 0)
            strip, ends = lay(tracks[k % 2], action, s["start"], length, s.get("rate", 1), bool(s.get("once")),
                              before[1] if s.get("hold") and before else None)
            if ease and before:
                kept, _ = lay(tracks[(k + 1) % 2], before[0], s["start"], ease, hold=before[1])
                if k % 2:
                    strip.blend_in = ease
                else:
                    kept.blend_out = ease
            before, k = (action, ends), k + 1
    turned = member.get("bone") or {}
    bone = rig.pose.bones.get(turned.get("name", "")) if rig and rig.type == "ARMATURE" and rig.animation_data else None
    if bone:   # a jaw that opens or a head that nods while it speaks: keyed in an action of its own, over the clips
        # shortcut: about the bone's own x axis, right for the sample robot's head; a model whose jaw opens the other way needs its sign, with TASK-125's first such model
        ad, quat = rig.animation_data, bone.rotation_mode == "QUATERNION"
        ad.action = bpy.data.actions.new(member["name"] + " speaks")
        for frame, degrees in [[1, 0.0], *turned["keys"]]:
            if quat:
                bone.rotation_quaternion = Quaternion((1, 0, 0), math.radians(degrees))
            else:
                bone.rotation_euler = (math.radians(degrees), 0, 0)
            bone.keyframe_insert("rotation_quaternion" if quat else "rotation_euler", frame=frame)
        speaks, ad.action = ad.action, None
        strip = ad.nla_tracks.new().strips.new("speaks", 1, speaks)   # (a track above: combined with what the clips give)
        if getattr(strip, "action_slot", True) is None and strip.action_suitable_slots:
            strip.action_slot = strip.action_suitable_slots[0]
        strip.blend_type = "COMBINE"
        bone.rotation_quaternion, bone.rotation_euler = Quaternion(), (0, 0, 0)
    holds = member.get("holds") or {}
    hand = rig.pose.bones.get(holds.get("bone", "")) if rig and rig.type == "ARMATURE" else None
    if hand:   # a thing in its hand: it goes where the hand goes and turns with its holder, and stays upright
        # shortcut: it never tips with the hand (fixed to the hand, a flag pointed at the ground when the arm went up); a thing that must tip (a sword, a wand) needs the hand's turn too, with the first such thing
        held = thing(member["name"] + " holds", holds["thing"], holds.get("colour"))
        held.parent, held.scale = root, (holds["size"] / grow,) * 3
        follow = held.constraints.new("COPY_LOCATION")
        follow.target, follow.subtarget, follow.head_tail = rig, hand.name, 1.0
    for frame, x, y in member["pos"]:
        root.location = (x, y, 0)
        root.keyframe_insert("location", frame=frame)
    for frame, degrees in member["yaw"]:
        root.rotation_euler = (0, 0, math.radians(degrees))
        root.keyframe_insert("rotation_euler", frame=frame)
    straight(root, soft=("rotation_euler",))


# ---------------------------------------------------------------------------- the toon look
INK = 0.022   # how thick the line around a shape is, in the stage's units (a character is two tall)


def shade(member: dict) -> None:
    """A soft dark patch on the ground under a cast member, where its shadow would lie. A layer has no ground to
    take a shadow (and this renderer has none that takes a shadow and nothing else), and without one a character
    floats over the picture behind it. It goes where the character goes."""
    root = bpy.data.objects[member["name"]]
    lo, hi = member["box"]["min"], member["box"]["max"]
    wide, n = 0.6 * max(hi[0] - lo[0], hi[1] - lo[1]), 32   # (in the model's own units: its root gives it its size)
    ring = [(math.cos(2 * math.pi * k / n), math.sin(2 * math.pi * k / n)) for k in range(n)]
    mesh = bpy.data.meshes.new("shade")
    mesh.from_pydata([(0, 0, 0)] + [(x * wide * r, y * wide * r, 0) for r in (0.5, 1.0) for x, y in ring], [],
                     [(0, 1 + k, 1 + (k + 1) % n) for k in range(n)]
                     + [(1 + k, 1 + n + k, 1 + n + (k + 1) % n, 1 + (k + 1) % n) for k in range(n)])
    dark = mesh.attributes.new("shade", "FLOAT", "POINT")   # how dark: most in the middle, nothing at its edge
    for i, value in enumerate([0.5] + [0.34] * n + [0.0] * n):
        dark.data[i].value = value
    m = bpy.data.materials.new("shade")
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    out, black, clear, mix, how = (nodes.new(k) for k in ("ShaderNodeOutputMaterial", "ShaderNodeEmission", "ShaderNodeBsdfTransparent",
                                                          "ShaderNodeMixShader", "ShaderNodeAttribute"))
    how.attribute_name = "shade"
    black.inputs["Color"].default_value = (0, 0, 0, 1)
    links.new(how.outputs["Fac"], mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(black.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs["Surface"])
    if hasattr(m, "surface_render_method"):   # (Blender 4.2 on; before it, blend_method)
        m.surface_render_method = "BLENDED"
    else:
        m.blend_method = "BLEND"
    mesh.materials.append(m)
    patch = bpy.data.objects.new(member["name"] + " shade", mesh)
    bpy.context.scene.collection.objects.link(patch)
    patch.parent, patch.location = root, (0, 0, 0.01)
    patch["plain"], patch.visible_shadow = True, False   # (no line around it, and it shades nothing itself)


def toon(light: dict) -> None:
    """The toon look: every surface in two flat tones of its own colour, the brighter where the sun reaches it, and
    a dark line around each shape. The line is a shell around the shape, turned inside out and seen only from
    within (the graphics card draws it for nothing, where Blender's own line drawing took a second a frame)."""
    scene = bpy.context.scene
    sun = linear(light["colour"])
    level = min(1.0, max(0.45, light["sun"] / 3.4))   # (a night's picture is darker, a day's as its colours are written)
    bright = [(1 + c) / 2 * level for c in sun[:3]]   # (half the light's own tint: a blue robot stays blue at sunset)
    for mat in list(bpy.data.materials):
        nodes, links = (mat.node_tree.nodes, mat.node_tree.links) if mat.use_nodes else ([], None)
        out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
        bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not out or not bsdf or bsdf.inputs["Emission Strength"].default_value > 0:
            continue   # (a lamp, a cloud and a star glow as they did; a backdrop is a picture already)
        lit, seen, ramp = nodes.new("ShaderNodeBsdfDiffuse"), nodes.new("ShaderNodeShaderToRGB"), nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.interpolation = "CONSTANT"
        shade, sunny = ramp.color_ramp.elements
        shade.position, shade.color = 0.0, (bright[0] * 0.6, bright[1] * 0.6, bright[2] * 0.68, 1)
        # (lit where the sun meets the surface at more than a glancing angle: what a white surface gives back there)
        sunny.position = min(0.95, 0.132 * light["sun"] * (0.2126 * sun[0] + 0.7152 * sun[1] + 0.0722 * sun[2]))
        sunny.color = (*bright, 1)
        mix, flat = nodes.new("ShaderNodeMixRGB"), nodes.new("ShaderNodeEmission")
        mix.blend_type, mix.inputs["Fac"].default_value = "MULTIPLY", 1.0
        base = bsdf.inputs["Base Color"]
        # shortcut: a texture's see-through parts are drawn solid (its alpha is not carried into the flat tones); carry it with the first model that has one
        if base.is_linked:
            links.new(base.links[0].from_socket, mix.inputs["Color1"])
        else:
            mix.inputs["Color1"].default_value = base.default_value
        links.new(lit.outputs[0], seen.inputs[0])
        links.new(seen.outputs["Color"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], mix.inputs["Color2"])
        links.new(mix.outputs["Color"], flat.inputs["Color"])
        links.new(flat.outputs[0], out.inputs["Surface"])
    ink = bpy.data.materials.new("ink")
    ink.use_nodes = True
    nodes, links = ink.node_tree.nodes, ink.node_tree.links
    nodes.clear()
    out, dark, path, clear, mix = (nodes.new(n) for n in ("ShaderNodeOutputMaterial", "ShaderNodeEmission", "ShaderNodeLightPath",
                                                          "ShaderNodeBsdfTransparent", "ShaderNodeMixShader"))
    dark.inputs["Color"].default_value = (0.004, 0.004, 0.008, 1)
    links.new(path.outputs["Is Shadow Ray"], mix.inputs[0])   # (the shell casts no shadow on the shape inside it)
    links.new(dark.outputs[0], mix.inputs[1])
    links.new(clear.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs["Surface"])
    ink.use_backface_culling = True
    for setting in ("use_transparent_shadow", "use_backface_culling_shadow"):
        if hasattr(ink, setting):
            setattr(ink, setting, True)
    bpy.context.view_layer.update()
    for obj in list(scene.objects):
        if obj.type != "MESH" or obj.get("plain") or obj.hide_render or not obj.data.polygons:
            continue
        grown = sum(abs(v) for v in obj.matrix_world.to_scale()) / 3 or 1.0
        obj.data.materials.append(ink)
        shell = obj.modifiers.new("ink", "SOLIDIFY")
        shell.thickness, shell.offset, shell.use_flip_normals, shell.use_rim = INK / grown, 1.0, True, False
        shell.material_offset = len(obj.data.materials) - 1   # (every face of the shell takes the last material)


# ---------------------------------------------------------------------------- the camera and the render
def camera(cam: dict):
    aim = empty("aim")
    obj = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    obj.data.lens, obj.data.sensor_width, obj.data.sensor_fit = cam["lens"], 36, "AUTO"
    obj.data.clip_end = 1000
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.scene.camera = obj
    follow = obj.constraints.new("TRACK_TO")
    follow.target, follow.track_axis, follow.up_axis = aim, "TRACK_NEGATIVE_Z", "UP_Y"
    for frame, at, to in cam["keys"]:
        obj.location, aim.location = at, to
        obj.keyframe_insert("location", frame=frame)
        aim.keyframe_insert("location", frame=frame)
    straight(obj)
    straight(aim)
    if cam.get("fstop"):   # a shallow focus: sharp where it looks, soft before and behind that
        obj.data.dof.use_dof, obj.data.dof.focus_object, obj.data.dof.aperture_fstop = True, aim, cam["fstop"]
    return obj


def check(plan: dict, cam) -> None:
    """Where Blender's own camera puts each character's box, for the app's arithmetic to be compared with."""
    from bpy_extras.object_utils import world_to_camera_view
    scene, seen, first = bpy.context.scene, [], {}
    for frame in plan["check"]:
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        for member in plan["cast"]:
            root = bpy.data.objects[member["name"]]
            x, y, _ = root.matrix_world.translation
            w, d, h = member["size"]
            xs, ys = [], []
            for dx in (-w / 2, w / 2):
                for dy in (-d / 2, d / 2):
                    for z in (0, h):
                        p = world_to_camera_view(scene, cam, Vector((x + dx, y + dy, z)))
                        xs.append(p.x)
                        ys.append(1 - p.y)
            seen.append({"frame": frame, "name": member["name"], "at": [round(x, 3), round(y, 3)],
                         "box": [round(v, 4) for v in (min(xs), min(ys), max(xs), max(ys))]})
            rig = next((o for o in root.children_recursive if o.type == "ARMATURE"), None)
            bone = rig.pose.bones.get((member.get("bone") or {}).get("name", "")) if rig else None
            if bone:   # (how far its speaking bone is turned from where it was at the first frame checked)
                q = (rig.matrix_world @ bone.matrix).to_quaternion()
                seen[-1]["turned"] = round(math.degrees(first.setdefault(member["name"], q).rotation_difference(q).angle), 2)
            if rig and plan.get("watch"):   # (where some of its bones are, for a test to follow a foot or a hand)
                seen[-1]["bones"] = {name: [round(v, 4) for v in rig.matrix_world @ rig.pose.bones[name].head]
                                     for name in plan["watch"] if name in rig.pose.bones}
                if frame == plan["check"][0]:   # (and its strips as Blender has them: track, frames, the clip's frames)
                    seen[-1]["laid"] = [[t, s.action.name, round(s.frame_start, 2), round(s.frame_end, 2),
                                         round(s.action_frame_start, 2), round(s.action_frame_end, 2), s.extrapolation,
                                         s.blend_in, s.blend_out]
                                        for t, track in enumerate(rig.animation_data.nla_tracks) for s in track.strips]
            held = bpy.data.objects.get(member["name"] + " holds")
            if rig and held:   # (how far the thing it holds is from its hand, and how high the hand is)
                hand = rig.matrix_world @ rig.pose.bones[member["holds"]["bone"]].tail
                seen[-1]["held"] = [round((held.matrix_world.translation - hand).length, 4), round(hand.z, 3)]
    print("MVG check " + json.dumps(seen), flush=True)


def build(plan: dict):
    """The scene of a planned shot, built from nothing: its set, its cast and what they do, its camera (which is
    returned) and its look."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _materials.clear()
    scene = bpy.context.scene
    r = scene.render
    r.fps = plan["fps"]   # (before a model is imported: its clips then come in the app's frames)
    scene.frame_start, scene.frame_end = 1, plan["frames"]
    build_set(plan["stage"])
    clear = bool(plan["stage"].get("clear"))   # a layer: its cast on nothing, in frames that are transparent around them
    for member in plan["cast"]:
        character(member)
        if clear:
            shade(member)
    cam = camera(plan["camera"])
    if plan.get("look") == "toon":
        toon(plan["stage"]["light"])
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):   # (its name in Blender 4.2 to 4.5, then from 5.0)
        try:
            r.engine = engine
            break
        except TypeError:
            continue
    scene.view_settings.view_transform = "Standard"   # cartoon colours as given
    r.film_transparent = clear
    return cam


def output(plan: dict) -> None:
    """What the app sets on any scene it renders, one it built or one opened from a shot's own Blender file
    (TASK-127): the frames' size, the passes over each, and how a frame is written. All else is the scene's own."""
    scene = bpy.context.scene
    r = scene.render
    scene.eevee.taa_render_samples = plan["samples"]
    r.resolution_x, r.resolution_y, r.resolution_percentage = plan["size"][0], plan["size"][1], 100
    r.image_settings.file_format, r.image_settings.compression = "PNG", 15
    r.image_settings.color_mode = "RGBA" if plan["stage"].get("clear") else "RGB"
    r.use_file_extension = False


def runs(frames: list) -> list:
    """Frames as runs that each have one step between their frames: [(first, last, step)]."""
    out, k = [], 0
    while k < len(frames):
        step, end = (frames[k + 1] - frames[k] if k + 1 < len(frames) else 1), k
        while end + 1 < len(frames) and frames[end + 1] - frames[end] == step:
            end += 1
        out.append((frames[k], frames[end], max(1, step)))
        k = end + 1
    return out


def render_frames(plan: dict) -> None:
    """Render the frames asked for. Each run of frames is one animation render (Blender keeps its renderer between
    the frames, which a draft feels); a frame is written under a name of its own and takes its file's name when it
    is whole, so a file with a frame's name is always a whole picture."""
    if not plan["render"]:
        return
    scene, files = bpy.context.scene, {int(frame): path for frame, path in plan["render"]}
    had, state = plan.get("had", 0), {"done": 0, "since": time.time()}   # (had: frames an earlier run rendered)
    scene.render.filepath = os.path.join(os.path.dirname(plan["render"][0][1]), "frame#####.part")

    def wrote(scene, *_):
        frame = scene.frame_current
        os.replace(scene.render.frame_path(frame=frame), files[frame])
        state["done"] += 1
        print(f"MVG frame {had + state['done']} {had + len(files)} {time.time() - state['since']:.2f}", flush=True)
        state["since"] = time.time()

    bpy.app.handlers.render_write.append(wrote)
    try:
        for first, last, step in runs(sorted(files)):
            scene.frame_start, scene.frame_end, scene.frame_step = first, last, step
            bpy.ops.render.render(animation=True)
    finally:
        bpy.app.handlers.render_write.remove(wrote)


with open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8") as f:
    job = json.load(f)
for number, one in enumerate(job["plans"], 1):
    print(f"MVG plan {number} {len(job['plans'])}", flush=True)
    if one.get("open"):   # a shot's own Blender file, as the creator left it
        bpy.ops.wm.open_mainfile(filepath=one["open"])
        cam = None
    else:
        cam = build(one)
    output(one)
    if cam is not None and one.get("check"):
        check(one, cam)
    if one.get("save"):   # the scene as a file of its own, its pictures inside it, to open in Blender
        bpy.ops.file.pack_all()
        bpy.ops.wm.save_as_mainfile(filepath=one["save"], compress=True)
        print("MVG saved", flush=True)
    render_frames(one)
try:
    import gpu
    print("MVG renderer:", f"{gpu.platform.vendor_get()} ({gpu.platform.renderer_get()})", flush=True)
except Exception as e:   # (no graphics card to ask)
    print("MVG renderer:", f"unknown ({type(e).__name__})", flush=True)
