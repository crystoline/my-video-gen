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

import bmesh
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


def solid(kind: str, scale, more: dict):
    """The mesh of one basic shape, its size in it: a ball, tube, cone, box, flat, stone, ring (lying flat, `thick`
    its tube's share of its radius) or roof (a ridge along x over a base). A box's edges are rounded a little, so
    that they catch the light (`bevel`: by how much, 0 for none); a tube may narrow to `top` times its foot."""
    bm = bmesh.new()
    if kind == "ball":
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=1)
    elif kind in ("tube", "cone"):
        bmesh.ops.create_cone(bm, cap_ends=True, segments=more.get("sides", 16 if kind == "tube" else 20), radius1=1,
                              radius2=0 if kind == "cone" else more.get("top", 1), depth=2)
    elif kind == "box":
        bmesh.ops.create_cube(bm, size=1)
    elif kind == "flat":
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
        for face in bm.faces:
            if face.normal.z < 0:
                face.normal_flip()
    elif kind == "stone":
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1)
    elif kind == "ring":
        around, across, thick = 28, 8, more.get("thick", 0.12)
        rows = [[bm.verts.new(((1 + thick * math.cos(b)) * math.cos(a), (1 + thick * math.cos(b)) * math.sin(a), thick * math.sin(b)))
                 for b in (2 * math.pi * j / across for j in range(across))] for a in (2 * math.pi * i / around for i in range(around))]
        for i in range(around):
            for j in range(across):
                bm.faces.new((rows[i][j], rows[(i + 1) % around][j], rows[(i + 1) % around][(j + 1) % across], rows[i][(j + 1) % across]))
    elif kind == "roof":
        v = [bm.verts.new(p) for p in ((-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0), (-0.5, 0, 1), (0.5, 0, 1))]
        for face in ((0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4), (3, 2, 1, 0)):
            bm.faces.new([v[i] for i in face])
    bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
    bevel = more.get("bevel", min(0.035, 0.14 * min(scale)) if kind == "box" else 0)
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=2, affect="EDGES", profile=0.5)
    mesh = bpy.data.meshes.new(kind)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def shape(kind: str, colour: str, at, scale=(1, 1, 1), parent=None, turn=(0, 0, 0), rough=0.7, glow=0.0, smooth=True,
          **more):
    """One basic shape of a set's piece (solid). Its size is in its mesh, so that a line drawn around it (the toon
    look) is as thick all round."""
    mesh = solid(kind, scale, more)
    obj = bpy.data.objects.new(kind, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location, obj.rotation_euler = at, turn
    obj["plain"] = kind == "flat" or bool(more.get("plain"))   # (no line around the ground, the sea or a star)
    mesh.materials.append(material(colour, rough, glow))
    if smooth and kind in ("ball", "tube", "cone", "ring"):   # (a tube's ends stay flat)
        mesh.polygons.foreach_set("use_smooth", [len(p.vertices) <= 4 or kind == "ball" for p in mesh.polygons])
    obj.parent = parent
    return obj


# ---------------------------------------------------------------------------- the set
WALLS = ("#f2d6b3", "#e8b7a0", "#c9d7e8", "#f4e3a1", "#d5c1e6", "#bfe0cf", "#f1e2c4")
ROOFS = ("#b5482f", "#8d5a3c", "#5d6f8a", "#a8443a", "#6b7d5a")
PAINTS = ("#e8463c", "#3a7bd5", "#f2c230", "#3fa55b", "#f08a3c", "#8e6fd8", "#f06aa8", "#38b8b0")
GLASS, WOOD, DARK_WOOD, METAL, WHITE = "#bfe3ff", "#a8703a", "#8a5a2b", "#8d9199", "#f4efe6"
DEG = math.radians


def pick(options: tuple, v: int, skip: int = 0):
    """One of the options, by a piece's number (the same piece is the same every time it is built)."""
    return options[(v // (7 ** skip)) % len(options)]


def pane(root, x: float, y: float, z: float, w: float, h: float, lit: float, sky: str | None = None) -> None:
    """A window in a wall that faces the camera: its frame and its glass, which glows at night."""
    shape("box", WHITE, (x, y, z), (w + 0.14, 0.07, h + 0.14), root)
    shape("box", "#ffe7a8" if lit else sky or GLASS, (x, y - 0.03, z), (w, 0.06, h), root, rough=0.2, glow=lit, plain=True, bevel=0)


def tree(root, v: int, kit: str) -> None:
    snowy = kit == "snow"
    kind = "pine" if kit in ("snow", "forest") and v % 4 else pick(("round", "pine", "round", "tall"), v)
    if kind == "pine":
        shape("tube", "#6b4423", (0, 0, 0.7), (0.17, 0.17, 0.7), root, top=0.7)
        for z, r, h, colour in ((1.85, 1.05, 0.95, "#2f7d32"), (2.75, 0.82, 0.85, "#37893a"), (3.55, 0.56, 0.75, "#3c9440")):
            shape("cone", ("#eef4fa", "#f6fafd", "#ffffff")[int(z > 2) + int(z > 3)] if snowy else colour, (0, 0, z), (r, r, h), root)
    elif kind == "tall":
        shape("tube", "#6b4423", (0, 0, 0.8), (0.15, 0.15, 0.8), root, top=0.7)
        shape("ball", "#dfe9f2" if snowy else "#3f9b46", (0, 0, 2.7), (0.78, 0.78, 1.7), root)
        shape("ball", "#eef4fa" if snowy else "#4aa850", (0.12, -0.1, 3.3), (0.55, 0.55, 1.05), root)
    else:
        shape("tube", "#6b4423", (0, 0, 0.8), (0.19, 0.19, 0.8), root, top=0.65)
        for dx, dy, dz, s, colour in ((0, 0, 2.35, 1.15, "#3c9440"), (-0.75, 0.1, 2.0, 0.78, "#37893a"), (0.72, -0.05, 2.1, 0.82, "#3f9b46"),
                                      (0.1, -0.15, 3.1, 0.8, "#4aa850")):
            shape("ball", "#e6eef8" if snowy else colour, (dx, dy, dz), (s, s * 0.95, s * 0.85), root)


def building(root, v: int, lit: float, far: bool = False) -> None:
    """A town's building of a few floors with a shop under it; far away, a plain tall one of a skyline."""
    if far:
        w, d, h = 3.6 + v % 3, 3.4, 9 + v % 11
        colour = pick(("#8fa3bf", "#9aa9c4", "#a7b4cc", "#8799b5"), v)
        shape("box", colour, (0, 0, h / 2), (w, d, h), root, bevel=0)
        if v % 2:
            shape("box", colour, (0, 0, h + 0.9), (w * 0.6, d * 0.6, 1.8), root, bevel=0)
        if v % 3 == 0:
            shape("tube", METAL, (0, 0, h + 2.6), (0.05, 0.05, 1.6), root, sides=6)
        for row in range(int(h // 2.2)):
            shape("box", "#ffe7a8" if lit else "#c9dcf2", (0, -d / 2 - 0.02, 1.6 + row * 2.2), (w * 0.82, 0.04, 0.7), root, rough=0.3,
                  glow=lit * 0.8, plain=True, bevel=0)
        return
    floors = 3 + v % 3
    w, d, h = 4.0, 3.6, 1.6 + (3 + v % 3) * 1.5
    wall, trim = pick(WALLS, v), pick(ROOFS, v, 1)
    shape("box", wall, (0, 0, h / 2), (w, d, h), root)
    shape("box", trim, (0, 0, h + 0.1), (w + 0.3, d + 0.3, 0.22), root)
    front = -d / 2
    shape("box", DARK_WOOD, (-1.25, front - 0.02, 1.05), (0.9, 0.06, 2.1), root)
    pane(root, 0.65, front - 0.02, 1.3, 1.9, 1.3, lit)
    awning = pick(PAINTS, v, 2)
    shape("box", awning, (0, front - 0.42, 2.45), (w * 0.92, 0.85, 0.1), root, turn=(DEG(18), 0, 0))
    for k in range(4):   # (its stripes)
        shape("box", WHITE, (-w * 0.345 + k * w * 0.23, front - 0.43, 2.47), (w * 0.115, 0.86, 0.1), root, turn=(DEG(18), 0, 0), bevel=0)
    for floor in range(1, floors):
        for x in (-1.3, 0.0, 1.3):
            pane(root, x, front - 0.02, 1.95 + floor * 1.5, 0.7, 0.9, lit if (v + floor + int(x * 2)) % 3 else 0)
            shape("box", trim, (x, front - 0.08, 1.4 + floor * 1.5), (0.9, 0.16, 0.07), root)
    if v % 3 == 0:
        shape("tube", "#9c6b45", (0.9, 0.4, h + 0.75), (0.5, 0.5, 0.55), root)
        shape("cone", "#7b5234", (0.9, 0.4, h + 1.5), (0.56, 0.56, 0.22), root)
    elif v % 3 == 1:
        shape("box", "#b8bcc4", (-0.8, 0.3, h + 0.55), (1.2, 1.0, 0.7), root)
        shape("tube", METAL, (-0.8, 0.3, h + 1.7), (0.04, 0.04, 0.8), root, sides=6)


def prop(item: dict) -> None:
    """A 3D model as a piece of the set (TASK-139): its file imported under a root that stands it on the ground at
    its place, as tall as the plan says and turned. It plays none of its clips: it stands as its file gives it."""
    had = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=item["file"], guess_original_bind_pose=False)
    new = [o for o in bpy.data.objects if o not in had]
    root = empty("model", (item["x"], item["y"], item.get("z", 0)))
    lo, hi = item["box"]["min"], item["box"]["max"]
    for o in new:
        if o.animation_data:
            o.animation_data_clear()
        if helper(o):
            o.hide_render = True
        elif o.parent is None:   # (the model's own middle over the root, its foot on the ground)
            o.parent = root
            o.location = Vector(o.location) - Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))
    root.scale = (item["height"] / (hi[2] - lo[2]),) * 3
    root.rotation_euler = (0, 0, DEG(item.get("turn", 0)))


def piece(item: dict, kit: str, dim: float = 1.0, sky: str = "#7dbcff") -> None:
    """One piece of the set, built from basic shapes under a root that places, turns and sizes it. `dim` is how
    much of a day's light there is: at night a window is lit and a cloud is dull."""
    if item["kind"] == "model":
        return prop(item)
    root = empty(item["kind"], (item["x"], item["y"], item.get("z", 0)))
    root.rotation_euler = (0, 0, DEG(item.get("turn", 0)))
    root.scale = (item.get("size", 1),) * 3
    snowy, sandy = kit == "snow", kit == "desert"
    kind = item["kind"]
    # (which of its kinds a piece is, a tree's shape or a car's paint, is by where it stands: the same in every build)
    v = int(abs(item["x"]) * 131 + abs(item["y"]) * 71 + (7 if item["x"] < 0 else 0)) % 997
    lit = 1.8 if dim < 0.5 else 0.0   # (a window's own light at night)
    if kind == "tree":
        tree(root, v, kit)
    elif kind == "bush":
        for dx, s in ((-0.45, 0.5), (0.0, 0.65), (0.5, 0.48)):
            shape("ball", "#dfe9f2" if snowy else "#3f9b46", (dx, 0, s * 0.75), (s, s * 0.9, s * 0.8), root)
        if v % 3 == 0 and not snowy:   # (one in three is in flower)
            for k in range(6):
                a = 1.05 * k + v
                shape("ball", pick(("#f06aa8", "#ffffff", "#f2c230"), v), (0.5 * math.cos(a), -0.42 - 0.1 * math.sin(a * 2), 0.55 + 0.3 * math.sin(a * 1.7)),
                      (0.07, 0.07, 0.07), root, plain=True)
    elif kind == "rock":
        shape("stone", "#8d9199", (0, 0, 0.28), (0.6, 0.5, 0.38), root, smooth=False)
        shape("stone", "#7b8088", (0.5, 0.15, 0.17), (0.32, 0.3, 0.22), root, smooth=False)
    elif kind == "cloud":
        for dx, s in ((-1.0, 0.8), (0.0, 1.15), (1.05, 0.75)):
            shape("ball", "#ffffff", (dx, 0, 0), (s * 1.25, s * 0.8, s * 0.6), root, rough=1.0, glow=round(0.35 * dim, 3))   # (dim at night)
    elif kind == "house":
        wall, roof = (pick(WALLS, v), pick(ROOFS, v, 1)) if v else ("#f1e2c4", "#b5482f")
        shape("box", wall, (0, 0, 1.2), (3.2, 2.6, 2.4), root)
        shape("cone", roof, (0, 0, 3.2), (2.6, 2.2, 0.8), root, turn=(0, 0, DEG(45)), sides=4, smooth=False)
        shape("box", "#9c6b45", (0.95, 0.5, 3.35), (0.4, 0.4, 0.9), root)
        shape("box", "#6b4423", (0, -1.31, 0.75), (0.7, 0.05, 1.5), root)
        shape("ball", "#f2c230", (0.22, -1.36, 0.75), (0.05, 0.05, 0.05), root, plain=True)
        for dx in (-1.0, 1.0):
            pane(root, dx, -1.31, 1.5, 0.6, 0.6, lit)
    elif kind == "fence":
        for dx in (-1.5, -0.5, 0.5, 1.5):
            shape("box", "#f4efe6", (dx, 0, 0.45), (0.1, 0.1, 0.9), root)
            shape("cone", "#f4efe6", (dx, 0, 0.97), (0.075, 0.075, 0.07), root, sides=4, turn=(0, 0, DEG(45)), smooth=False)
        for z in (0.35, 0.7):
            shape("box", "#f4efe6", (0, 0, z), (3.1, 0.05, 0.1), root)
    elif kind == "bench":
        shape("box", "#8a5a2b", (0, 0, 0.5), (1.8, 0.5, 0.08), root)
        shape("box", "#8a5a2b", (0, 0.22, 0.85), (1.8, 0.08, 0.5), root)
        for dx in (-0.8, 0.8):
            shape("box", "#4a4a4f", (dx, 0, 0.25), (0.08, 0.45, 0.5), root)
            shape("box", "#4a4a4f", (dx, 0.24, 0.8), (0.08, 0.08, 0.65), root)
    elif kind == "lamp":
        shape("tube", "#3a3d45", (0, 0, 0.12), (0.16, 0.16, 0.12), root, top=0.6)
        shape("tube", "#3a3d45", (0, 0, 1.5), (0.06, 0.06, 1.5), root)
        shape("cone", "#3a3d45", (0, 0, 3.42), (0.3, 0.3, 0.1), root)
        shape("ball", "#ffe9a6", (0, 0, 3.15), (0.24, 0.24, 0.24), root, glow=2.5)
    elif kind == "cactus":
        green = "#e4efe6" if snowy else "#3f9b46"
        shape("tube", green, (0, 0, 0.9), (0.22, 0.22, 0.9), root)
        shape("ball", green, (0, 0, 1.8), (0.22, 0.22, 0.22), root)
        for side, low, high in ((-1, 0.85, 1.5), (1, 1.15, 1.75)):   # an arm each side: out, then up
            shape("tube", green, (side * 0.3, 0, low), (0.11, 0.11, 0.3), root, turn=(0, DEG(90), 0))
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
        paint = pick(PAINTS, v) if v else "#e8463c"
        shape("box", paint, (0, 0, 0.55), (2.5, 1.15, 0.5), root, bevel=0.1)
        shape("box", "#bfe3ff", (-0.15, 0, 1.02), (1.35, 1.05, 0.45), root, rough=0.2, bevel=0.12)
        shape("box", paint, (-0.15, 0, 1.25), (1.2, 1.07, 0.06), root)
        for dx in (-0.8, 0.8):
            for dy in (-0.58, 0.58):
                shape("tube", "#2a2a2e", (dx, dy, 0.3), (0.3, 0.3, 0.1), root, turn=(DEG(90), 0, 0))
                shape("tube", "#c9ccd2", (dx, dy * 1.14, 0.3), (0.14, 0.14, 0.03), root, turn=(DEG(90), 0, 0), plain=True)
        for dy in (-0.4, 0.4):
            shape("ball", "#fff3c4", (1.25, dy, 0.6), (0.05, 0.12, 0.1), root, glow=lit, plain=True)
            shape("ball", "#c0392b", (-1.25, dy, 0.6), (0.05, 0.12, 0.08), root, plain=True)
    elif kind == "mountain":
        shape("cone", "#c48a56" if sandy else "#8d93a3", (0, 0, 5.0), (8.0, 6.0, 5.0), root, sides=7, smooth=False)
        shape("cone", "#e3b784" if sandy else "#ffffff", (0, 0, 8.4), (2.62, 1.97, 1.6), root, sides=7, smooth=False)
    elif kind == "star":
        shape("stone", "#fff6d8", (0, 0, 0), (0.18, 0.18, 0.18), root, glow=4.0, plain=True)
    # ---- what stands in the sky by the time of day, and small things on the ground (TASK-136)
    elif kind == "sun":   # a setting sun, low and far behind the stage
        shape("ball", "#ffe9a8", (0, 0, 0), (11, 2, 11), root, glow=2.6, plain=True)
        shape("ball", "#ffd27a", (0, 1.0, 0), (15, 1, 15), root, glow=0.9, plain=True)
    elif kind == "moon":
        shape("ball", "#f6f3df", (0, 0, 0), (5, 5, 5), root, glow=2.0, plain=True)
        for dx, dz, r in ((-1.6, 1.2, 1.0), (1.4, -0.6, 0.75), (0.3, 2.3, 0.5), (-0.6, -2.2, 0.6)):
            shape("ball", "#dcd8c0", (dx, -4.55 + 0.16 * (abs(dx) + abs(dz)), dz), (r, 0.35, r), root, glow=1.5, plain=True)
    elif kind == "planet":   # the Earth, as it is seen from space
        shape("ball", "#2f7fd6", (0, 0, 0), (14, 14, 14), root, rough=0.6, glow=0.25, plain=True)
        for a, b, r in ((0.3, 0.5, 5.2), (1.5, -0.3, 4.2), (2.6, 0.9, 3.4), (-1.0, -0.6, 4.6), (-2.2, 0.4, 3.0), (0.9, -1.1, 3.2)):
            shape("ball", "#49a35a", (13.1 * math.cos(b) * math.sin(a), -13.1 * math.cos(b) * math.cos(a), 13.1 * math.sin(b)),
                  (r, r, r), root, rough=0.8, glow=0.2, plain=True)
        for a, b, r in ((0.0, 1.15, 4.4), (-0.4, -1.2, 4.0), (1.2, 0.2, 2.2), (-1.5, 0.3, 2.6)):
            shape("ball", "#ffffff", (13.6 * math.cos(b) * math.sin(a), -13.6 * math.cos(b) * math.cos(a), 13.6 * math.sin(b)),
                  (r, r * 0.5, r * 0.55), root, rough=1.0, glow=0.3, plain=True)
    elif kind == "grass":
        blade = "#e9efd0" if snowy else "#c9b36a" if sandy or kit == "beach" else pick(("#3f9b46", "#4aa850", "#37893a"), v)
        for k in range(4):
            a = 1.6 * k + v
            shape("cone", blade, (0.09 * math.cos(a), 0.09 * math.sin(a), 0.11 + 0.02 * k), (0.035, 0.035, 0.12 + 0.03 * k), root,
                  turn=(DEG(16) * math.sin(a), DEG(16) * math.cos(a), 0), sides=5, plain=True)
    elif kind == "pebble":
        shape("stone", pick(("#9a9ea6", "#8d9199", "#a9a59c"), v), (0, 0, 0.05), (0.14, 0.11, 0.07), root, smooth=False, plain=True)
        if v % 2:
            shape("stone", "#7b8088", (0.2, 0.08, 0.035), (0.08, 0.07, 0.05), root, smooth=False, plain=True)
    elif kind == "shell":
        shape("ball", pick(("#ffd9cf", "#fff3e2", "#f6c1b3"), v), (0, 0, 0.035), (0.11, 0.09, 0.045), root, plain=True)
        if v % 3 == 0:   # (and now and then a starfish)
            for k in range(5):
                a = 2 * math.pi * k / 5 + v
                shape("cone", "#f08a3c", (0.35 + 0.1 * math.cos(a), 0.1 * math.sin(a), 0.03), (0.05, 0.05, 0.11), root,
                      turn=(DEG(90) * math.sin(a), -DEG(90) * math.cos(a), 0), sides=6, plain=True)
    elif kind == "patch":   # a blot of another tone of the ground, flat on it
        shape("tube", item["colour"], (0, 0, 0.004), (1.5, 0.95, 0.004), root, sides=28, rough=0.9, plain=True)
        shape("tube", item["colour"], (0.95, 0.5, 0.004), (0.9, 0.62, 0.004), root, sides=20, rough=0.9, plain=True)
        shape("tube", item["colour"], (-0.9, -0.42, 0.004), (0.7, 0.5, 0.004), root, sides=20, rough=0.9, plain=True)
    elif kind == "floor":   # lines on the ground: boards that run away from the camera, or slabs
        wide, near, far = item.get("wide", 30.0), -14.0, item["until"]
        for k in range(-int(wide / item["gap"]), int(wide / item["gap"]) + 1):
            shape("flat", item["colour"], ((k + 0.5) * item["gap"], (near + far) / 2, 0.004), (0.035, far - near, 1), root, rough=0.9)
        for k in range(int((far - near) / item["gap"]) + 1 if item.get("both") else 0):
            shape("flat", item["colour"], (0, far - k * item["gap"], 0.004), (2 * wide, 0.035, 1), root, rough=0.9)
    elif kind == "rug":
        colour = pick(PAINTS, v)
        shape("tube", colour, (0, 0, 0.012), (2.5, 1.9, 0.012), root, sides=40, plain=True)
        shape("tube", WHITE, (0, 0, 0.016), (2.0, 1.5, 0.012), root, sides=40, plain=True)
        shape("tube", colour, (0, 0, 0.02), (1.5, 1.1, 0.012), root, sides=40, plain=True)
    # ---- a town
    elif kind in ("building", "tower"):
        building(root, v, lit, far=kind == "tower")
    elif kind == "traffic_light":
        shape("tube", "#3a3d45", (0, 0, 1.4), (0.07, 0.07, 1.4), root)
        shape("box", "#2a2c33", (0, -0.03, 3.2), (0.42, 0.34, 1.1), root)
        for z, colour, on in ((3.55, "#e8463c", 0), (3.2, "#f2c230", 0), (2.85, "#3fd06a", 1)):
            shape("ball", colour if on else "#5b3a3a" if z > 3.4 else "#5b5334", (0, -0.2, z), (0.13, 0.06, 0.13), root, glow=2.2 * on, plain=True)
    elif kind == "bus_stop":
        for dx in (-1.3, 1.3):
            shape("tube", METAL, (dx, 0.6, 1.25), (0.05, 0.05, 1.25), root, sides=8)
        shape("box", "#3a7bd5", (0, 0.25, 2.56), (3.0, 1.4, 0.1), root)
        shape("box", GLASS, (0, 0.62, 1.45), (2.5, 0.05, 1.7), root, rough=0.2)
        shape("box", WOOD, (0, 0.38, 0.5), (2.0, 0.4, 0.08), root)
        for dx in (-0.85, 0.85):
            shape("box", METAL, (dx, 0.38, 0.25), (0.07, 0.36, 0.5), root)
        shape("tube", METAL, (1.95, 0, 1.3), (0.04, 0.04, 1.3), root, sides=8)
        shape("tube", "#e8463c", (1.95, -0.02, 2.75), (0.3, 0.3, 0.03), root, turn=(DEG(90), 0, 0))
        shape("box", WHITE, (1.95, -0.06, 2.75), (0.36, 0.02, 0.1), root, plain=True, bevel=0)
    # ---- a school
    elif kind == "desk":
        shape("box", "#d9b071", (0, 0, 0.74), (1.15, 0.62, 0.06), root)
        shape("box", "#c79a5b", (0, 0.03, 0.58), (1.05, 0.5, 0.04), root)
        for dx in (-0.5, 0.5):
            for dy in (-0.25, 0.25):
                shape("tube", METAL, (dx, dy, 0.36), (0.025, 0.025, 0.36), root, sides=8)
        if v % 2:   # (a book and a pencil left on it)
            shape("box", pick(PAINTS, v), (0.2, -0.05, 0.795), (0.32, 0.24, 0.04), root, turn=(0, 0, DEG(12)))
            shape("tube", "#f2c230", (-0.25, -0.1, 0.785), (0.015, 0.015, 0.11), root, turn=(DEG(90), 0, DEG(40)), sides=6, plain=True)
    elif kind == "big_desk":   # a teacher's
        shape("box", WOOD, (0, 0, 0.4), (2.2, 0.9, 0.8), root)
        shape("box", "#bf8447", (0, 0, 0.84), (2.4, 1.0, 0.07), root)
        shape("ball", "#e8463c", (0.75, -0.2, 1.0), (0.11, 0.11, 0.1), root)
        shape("tube", "#6b4423", (0.75, -0.2, 1.12), (0.012, 0.012, 0.04), root, sides=5, plain=True)
        for k, colour in enumerate(("#3a7bd5", "#f2c230", "#3fa55b")):
            shape("box", colour, (-0.6, 0.05, 0.91 + 0.065 * k), (0.5 - 0.04 * k, 0.36, 0.06), root, turn=(0, 0, DEG(6 * k)))
    elif kind in ("blackboard", "board"):   # on a stand of its own, or on the wall
        low = 1.25
        if kind == "blackboard":
            for dx in (-1.9, 1.9):
                shape("box", DARK_WOOD, (dx, 0.1, 1.2), (0.1, 0.1, 2.4), root)
                shape("box", DARK_WOOD, (dx, 0.1, 0.05), (0.14, 1.0, 0.1), root)
        w = 4.4 if kind == "blackboard" else 6.6
        shape("box", DARK_WOOD, (0, 0, low + 1.1), (w + 0.3, 0.12, 2.5), root)
        shape("box", "#2f6b4f", (0, -0.05, low + 1.1), (w, 0.06, 2.2), root, rough=0.9, plain=True, bevel=0)
        shape("box", DARK_WOOD, (0, -0.16, low - 0.1), (w * 0.9, 0.22, 0.06), root)
        chalk = dict(rough=1.0, plain=True, bevel=0)
        shape("ring", WHITE, (-w * 0.3, -0.09, low + 1.5), (0.36, 0.36, 0.36), root, turn=(DEG(90), 0, 0), thick=0.05, plain=True)   # a sun
        for k in range(8):
            a = 2 * math.pi * k / 8
            shape("box", WHITE, (-w * 0.3 + 0.6 * math.cos(a), -0.09, low + 1.5 + 0.6 * math.sin(a)), (0.2, 0.02, 0.03), root, turn=(0, -a, 0), **chalk)
        for k in range(3):   # a sum
            shape("box", WHITE, (w * 0.08 + k * 0.62, -0.09, low + 1.55), (0.3, 0.02, 0.04), root, **chalk)
        shape("box", WHITE, (w * 0.08 + 0.31, -0.09, low + 1.55), (0.04, 0.02, 0.3), root, **chalk)
        for k in range(2):   # and two lines of writing
            shape("box", WHITE, (w * 0.18, -0.09, low + 0.85 - 0.3 * k), (w * 0.36 - 0.5 * k, 0.02, 0.035), root, **chalk)
        shape("box", WHITE, (w * 0.3, -0.2, low - 0.05), (0.14, 0.05, 0.04), root, plain=True)
        shape("box", "#f06aa8", (w * 0.2, -0.2, low - 0.05), (0.14, 0.05, 0.04), root, plain=True)
    elif kind == "bookshelf":
        shape("box", DARK_WOOD, (0, 0.22, 1.4), (2.2, 0.06, 2.8), root)
        for dx in (-1.07, 1.07):
            shape("box", DARK_WOOD, (dx, 0, 1.4), (0.07, 0.5, 2.8), root)
        for k, z in enumerate((0.05, 0.95, 1.85, 2.76)):
            shape("box", DARK_WOOD, (0, 0, z), (2.2, 0.5, 0.07), root)
            x = -0.95
            while k < 3 and x < 0.85:   # its books, each as wide, as tall and as coloured as its place makes it
                n = int(x * 37 + k * 11 + v) % 97
                wide, tall = 0.1 + 0.02 * (n % 4), 0.5 + 0.05 * (n % 6)
                lean = DEG(14) if n % 9 == 0 else 0
                shape("box", pick(PAINTS, n), (x + wide / 2, -0.02, z + 0.04 + tall / 2), (wide, 0.36, tall), root, turn=(0, lean, 0), bevel=0.012)
                x += wide + (0.14 if lean else 0.012)
    elif kind == "globe":
        shape("tube", DARK_WOOD, (0, 0, 0.03), (0.26, 0.26, 0.03), root)
        shape("tube", DARK_WOOD, (0, 0, 0.5), (0.035, 0.035, 0.5), root, sides=8)
        shape("ball", "#3f8fd6", (0, 0, 1.3), (0.34, 0.34, 0.34), root, rough=0.4)
        for a, b, r in ((0.2, 0.4, 0.14), (1.4, -0.2, 0.12), (-1.2, 0.1, 0.15), (2.6, 0.5, 0.1), (-2.4, -0.4, 0.11)):
            shape("ball", "#49a35a", (0.3 * math.cos(b) * math.sin(a), -0.3 * math.cos(b) * math.cos(a), 1.3 + 0.3 * math.sin(b)),
                  (r, r, r), root, plain=True)
        shape("ring", "#c9a24a", (0, 0, 1.3), (0.39, 0.39, 0.39), root, turn=(DEG(90), DEG(20), 0), thick=0.04)
    elif kind == "clock":
        shape("tube", WHITE, (0, 0, 0), (0.45, 0.45, 0.04), root, turn=(DEG(90), 0, 0), sides=32)
        shape("ring", "#2a2c33", (0, 0, 0), (0.45, 0.45, 0.45), root, turn=(DEG(90), 0, 0), thick=0.08)
        shape("box", "#2a2c33", (0.09, -0.06, 0.1), (0.04, 0.02, 0.3), root, turn=(0, DEG(40), 0), plain=True, bevel=0)
        shape("box", "#2a2c33", (-0.1, -0.06, 0.03), (0.03, 0.02, 0.24), root, turn=(0, DEG(-75), 0), plain=True, bevel=0)
    elif kind == "poster":
        shape("box", pick(("#fff3c4", "#dff2e1", "#e3ecfb", "#fde2ee"), v), (0, 0, 0), (1.3, 0.03, 1.7), root, plain=True, bevel=0)
        colour = pick(PAINTS, v)
        if v % 3 == 0:
            shape("tube", colour, (0, -0.03, 0.2), (0.4, 0.4, 0.01), root, turn=(DEG(90), 0, 0), sides=32, plain=True)
        elif v % 3 == 1:
            shape("cone", colour, (0, -0.03, 0.15), (0.45, 0.01, 0.45), root, sides=3, plain=True)
        else:
            shape("box", colour, (0, -0.03, 0.2), (0.75, 0.01, 0.75), root, turn=(0, DEG(45), 0), plain=True, bevel=0)
        for k in range(2):
            shape("box", "#5b5e66", (0, -0.03, -0.45 - 0.18 * k), (0.85 - 0.25 * k, 0.01, 0.05), root, plain=True, bevel=0)
    elif kind == "banner":   # a row of coloured cards over the board
        for k in range(10):
            shape("box", pick(PAINTS, k + v), (-2.7 + k * 0.6, 0, 0), (0.5, 0.03, 0.5), root, plain=True, bevel=0)
            shape("tube", WHITE, (-2.7 + k * 0.6, -0.03, 0), (0.14, 0.14, 0.01), root, turn=(DEG(90), 0, 0), sides=5 + k % 3, plain=True)
    elif kind == "window":   # in a wall, the day or the night outside it; with curtains at home
        shape("box", WHITE, (0, 0, 0), (2.9, 0.1, 2.4), root)
        shape("box", item.get("colour") or sky, (0, -0.04, 0), (2.6, 0.06, 2.1), root, glow=0.9 * max(0.25, dim), plain=True, bevel=0)
        shape("box", WHITE, (0, -0.08, 0), (0.08, 0.04, 2.1), root, plain=True, bevel=0)
        shape("box", WHITE, (0, -0.08, 0), (2.6, 0.04, 0.08), root, plain=True, bevel=0)
        shape("box", WHITE, (0, -0.14, -1.25), (3.1, 0.3, 0.09), root)
        if kit == "bedroom":
            colour = pick(PAINTS, v)
            shape("tube", DARK_WOOD, (0, -0.22, 1.35), (0.035, 0.035, 1.75), root, turn=(0, DEG(90), 0), sides=8)
            for side in (-1, 1):
                shape("box", colour, (side * 1.35, -0.2, 0.05), (0.75, 0.1, 2.7), root, bevel=0.04)
    elif kind == "school":
        wall, roof = "#f3d9a4", "#b5482f"
        shape("box", wall, (0, 0, 2.7), (17, 5, 5.4), root)
        shape("roof", roof, (0, 0, 5.4), (17.6, 5.8, 1.9), root)
        shape("box", "#f7e6bf", (0, -2.8, 3.3), (4.4, 0.9, 6.6), root)
        shape("roof", roof, (0, -2.8, 6.6), (1.5, 4.9, 1.6), root, turn=(0, 0, DEG(90)))
        shape("box", DARK_WOOD, (0, -3.28, 1.3), (2.0, 0.08, 2.6), root)
        shape("box", "#6b4423", (0, -3.3, 1.3), (0.05, 0.06, 2.6), root, plain=True, bevel=0)
        for k in range(2):
            shape("box", "#d9d2c4", (0, -3.7 - 0.4 * k, 0.21 - 0.14 * k), (3.2, 0.5, 0.14), root)
        shape("tube", WHITE, (0, -3.28, 5.2), (0.55, 0.55, 0.04), root, turn=(DEG(90), 0, 0), sides=32)
        shape("ring", "#2a2c33", (0, -3.28, 5.2), (0.55, 0.55, 0.55), root, turn=(DEG(90), 0, 0), thick=0.07)
        shape("box", "#2a2c33", (0.1, -3.33, 5.32), (0.05, 0.02, 0.36), root, turn=(0, DEG(40), 0), plain=True, bevel=0)
        shape("box", "#2a2c33", (-0.12, -3.33, 5.22), (0.04, 0.02, 0.28), root, turn=(0, DEG(-80), 0), plain=True, bevel=0)
        for floor in range(2):
            for k in range(3):
                for side in (-1, 1):
                    pane(root, side * (3.5 + k * 2.1), -2.52, 1.7 + floor * 2.3, 1.3, 1.3, lit)
        shape("box", "#d9c59a", (0, -2.56, 0.25), (17.1, 0.1, 0.5), root)
    elif kind == "flagpole":
        shape("tube", METAL, (0, 0, 0.08), (0.2, 0.2, 0.08), root)
        shape("tube", "#c9ccd2", (0, 0, 2.7), (0.05, 0.05, 2.7), root, sides=10)
        shape("ball", "#f2c230", (0, 0, 5.45), (0.1, 0.1, 0.1), root)
        shape("box", pick(PAINTS, v), (0.72, 0, 4.85), (1.3, 0.03, 0.8), root, bevel=0)
        shape("tube", WHITE, (0.72, -0.02, 4.85), (0.22, 0.22, 0.01), root, turn=(DEG(90), 0, 0), sides=5, plain=True)
    # ---- a playground
    elif kind == "slide":
        for dx in (0.6, 1.6):
            for dy in (-0.5, 0.5):
                shape("tube", "#e8463c", (dx, dy, 0.85), (0.06, 0.06, 0.85), root, sides=10)
        shape("box", "#3a7bd5", (1.1, 0, 1.7), (1.2, 1.15, 0.1), root)
        for dy in (-0.5, 0.5):   # its ladder, behind
            shape("tube", "#e8463c", (2.05, dy, 0.85), (0.045, 0.045, 0.98), root, turn=(0, DEG(-25), 0), sides=8)
            shape("tube", "#e8463c", (1.1, dy, 2.15), (0.04, 0.04, 0.45), root, sides=8)
            shape("tube", "#e8463c", (1.1, dy, 2.6), (0.04, 0.04, 0.55), root, turn=(0, DEG(90), 0), sides=8)
        for k in range(5):
            shape("tube", METAL, (2.42 - 0.16 * k, 0, 0.25 + 0.3 * k), (0.03, 0.03, 0.5), root, turn=(DEG(90), 0, 0), sides=8)
        long = math.hypot(3.3, 1.6)
        slope = math.atan2(1.6, 3.3)
        shape("box", "#f2c230", (-1.1, 0, 0.88), (long, 0.9, 0.08), root, turn=(0, -slope, 0))
        for dy in (-0.47, 0.47):
            shape("box", "#f08a3c", (-1.1, dy, 1.0), (long, 0.07, 0.26), root, turn=(0, -slope, 0))
    elif kind == "swing":
        for dx in (-1.9, 1.9):
            for lean in (-1, 1):
                shape("tube", "#3a7bd5", (dx, lean * 0.55, 1.4), (0.06, 0.06, 1.5), root, turn=(DEG(-21) * lean, 0, 0), sides=10)
        shape("tube", "#3a7bd5", (0, 0, 2.78), (0.07, 0.07, 2.0), root, turn=(0, DEG(90), 0), sides=10)
        for dx, swung in ((-0.85, DEG(10)), (0.85, DEG(-16))):
            for side in (-0.26, 0.26):
                shape("tube", "#c9ccd2", (dx + side, 0.98 * math.sin(swung), 2.78 - 0.98 * math.cos(swung)), (0.015, 0.015, 0.98), root,
                      turn=(swung, 0, 0), sides=6, plain=True)
            shape("box", "#e8463c", (dx, 1.96 * math.sin(swung), 2.78 - 1.96 * math.cos(swung)), (0.66, 0.26, 0.06), root, turn=(swung, 0, 0))
    elif kind == "seesaw":
        shape("cone", "#3a7bd5", (0, 0, 0.3), (0.34, 0.3, 0.3), root, sides=4, turn=(0, 0, DEG(45)), smooth=False)
        tilt = DEG(12)
        shape("box", "#f2c230", (0, 0, 0.62), (3.8, 0.36, 0.08), root, turn=(0, tilt, 0))
        for side in (-1, 1):
            x, z = side * 1.55 * math.cos(tilt), 0.62 - side * 1.55 * math.sin(tilt)
            shape("box", "#e8463c", (x, 0, z + 0.06), (0.5, 0.4, 0.06), root, turn=(0, tilt, 0))
            shape("tube", METAL, (x - side * 0.32, 0, z + 0.24), (0.025, 0.025, 0.2), root, sides=8)
            shape("tube", METAL, (x - side * 0.32, 0, z + 0.44), (0.025, 0.025, 0.2), root, turn=(DEG(90), 0, 0), sides=8)
    elif kind == "sandbox":
        for dx, dy, w, d in ((0, -1.3, 2.8, 0.2), (0, 1.3, 2.8, 0.2), (-1.3, 0, 0.2, 2.8), (1.3, 0, 0.2, 2.8)):
            shape("box", WOOD, (dx, dy, 0.14), (w, d, 0.28), root)
        shape("box", "#efd9a3", (0, 0, 0.09), (2.5, 2.5, 0.16), root, plain=True, bevel=0)
        shape("ball", "#f3e2b3", (0.45, 0.35, 0.2), (0.55, 0.5, 0.26), root)
        shape("tube", "#e8463c", (-0.55, -0.4, 0.33), (0.17, 0.17, 0.17), root, top=1.25)
        shape("box", "#3a7bd5", (-0.1, -0.75, 0.22), (0.1, 0.5, 0.04), root, turn=(DEG(-20), 0, DEG(30)))
    elif kind == "climber":   # a frame to climb, of bars
        bars = dict(sides=8)
        for x in (-1, 0, 1):
            for y in (-1, 1):
                shape("tube", pick(PAINTS, x + y + 3), (x * 1.1, y * 0.9, 1.1), (0.05, 0.05, 1.1), root, **bars)
        for z in (0.75, 1.5, 2.2):
            for y in (-1, 1):
                shape("tube", "#f2c230", (0, y * 0.9, z), (0.045, 0.045, 1.1), root, turn=(0, DEG(90), 0), **bars)
            for x in (-1, 0, 1):
                shape("tube", "#3a7bd5", (x * 1.1, 0, z), (0.045, 0.045, 0.9), root, turn=(DEG(90), 0, 0), **bars)
    # ---- a farm
    elif kind == "barn":
        shape("box", "#c0392b", (0, 0, 1.7), (5.2, 4.2, 3.4), root)
        shape("roof", "#6b4a3a", (0, 0, 3.4), (5.6, 4.6, 1.9), root)
        shape("box", WHITE, (0, -2.12, 1.25), (2.3, 0.06, 2.5), root)
        shape("box", "#c0392b", (0, -2.14, 1.25), (2.0, 0.06, 2.2), root, bevel=0)
        for lean in (-1, 1):
            shape("box", WHITE, (0, -2.18, 1.25), (0.12, 0.04, 2.9), root, turn=(0, DEG(42) * lean, 0), plain=True, bevel=0)
        shape("box", WHITE, (0, -2.12, 4.0), (0.9, 0.06, 0.9), root)
        shape("box", "#3a2a22", (0, -2.14, 4.0), (0.66, 0.06, 0.66), root, plain=True, bevel=0)
        for dx in (-2.6, 2.6):
            shape("box", WHITE, (dx, -2.1, 1.7), (0.14, 0.1, 3.4), root)
    elif kind == "silo":
        shape("tube", "#c9ccd2", (0, 0, 3.0), (1.3, 1.3, 3.0), root, sides=24)
        shape("ball", "#a9343a", (0, 0, 6.0), (1.34, 1.34, 1.0), root)
        for z in (1.2, 2.8, 4.4):
            shape("ring", "#9da1a8", (0, 0, z), (1.32, 1.32, 1.32), root, thick=0.04)
    elif kind == "hay":
        shape("tube", "#e3c565", (0, 0, 0.62), (0.62, 0.62, 0.55), root, turn=(0, DEG(90), 0), sides=20)
        for dx in (-0.56, 0.56):
            shape("ring", "#cda94a", (dx, 0, 0.62), (0.4, 0.4, 0.4), root, turn=(0, DEG(90), 0), thick=0.08, plain=True)
            shape("ring", "#cda94a", (dx, 0, 0.62), (0.2, 0.2, 0.2), root, turn=(0, DEG(90), 0), thick=0.12, plain=True)
    elif kind == "field":   # rows of a crop, flat on the ground
        for k in range(7):
            shape("box", "#7a5a3a" if k % 2 else pick(("#8fbf4a", "#d9b84a", "#6aa84f"), v), (0, -3 + k, 0.03), (11, 0.94, 0.06), root,
                  plain=True, bevel=0)
    # ---- a home
    elif kind == "bed":
        cover = pick(PAINTS, v)   # (its top is half a unit up: where one who sits back onto it sits, as on a chair)
        shape("box", WOOD, (0, 0, 0.2), (3.4, 1.75, 0.24), root)
        shape("box", WHITE, (0, 0, 0.4), (3.25, 1.62, 0.22), root, bevel=0.08)
        shape("box", cover, (0.55, 0, 0.42), (2.2, 1.68, 0.24), root, bevel=0.08)
        shape("box", WHITE, (-0.5, 0, 0.535), (0.24, 1.68, 0.05), root, bevel=0.02)
        shape("ball", WHITE, (-1.15, 0, 0.6), (0.38, 0.6, 0.15), root)
        shape("box", WOOD, (-1.72, 0, 0.7), (0.16, 1.8, 1.2), root, bevel=0.06)
        shape("box", WOOD, (1.72, 0, 0.4), (0.14, 1.8, 0.6), root, bevel=0.06)
    elif kind == "sofa":
        colour = pick(("#4f9bd9", "#e2725b", "#5fb37c", "#c59ad8"), v)
        shape("box", colour, (0, 0, 0.26), (2.7, 1.0, 0.32), root, bevel=0.1)   # (its cushions' top half a unit up, as a chair's seat)
        shape("box", colour, (0, 0.42, 0.8), (2.7, 0.3, 0.95), root, bevel=0.12)
        for dx in (-1.3, 1.3):
            shape("box", colour, (dx, 0, 0.48), (0.32, 1.05, 0.72), root, bevel=0.12)
        for dx in (-0.6, 0.6):
            shape("box", WHITE, (dx, -0.02, 0.45), (1.1, 0.78, 0.12), root, bevel=0.05)
        shape("box", pick(PAINTS, v, 1), (0.85, 0.2, 0.74), (0.5, 0.16, 0.44), root, turn=(DEG(-14), 0, DEG(8)), bevel=0.07)
        for dx in (-1.2, 1.2):
            for dy in (-0.38, 0.38):
                shape("tube", DARK_WOOD, (dx, dy, 0.05), (0.05, 0.05, 0.05), root, sides=8)
    elif kind == "wardrobe":
        shape("box", WOOD, (0, 0, 1.7), (2.1, 0.8, 3.4), root)
        for dx in (-0.52, 0.52):
            shape("box", "#bf8447", (dx, -0.41, 1.75), (0.96, 0.04, 3.1), root)
            shape("ball", "#f2c230", (dx * 0.17, -0.46, 1.7), (0.045, 0.045, 0.045), root, plain=True)
    elif kind == "toybox":
        colour = pick(PAINTS, v)
        shape("box", colour, (0, 0, 0.36), (1.4, 0.85, 0.72), root, bevel=0.06)
        shape("box", WHITE, (0, -0.435, 0.36), (0.5, 0.02, 0.3), root, plain=True, bevel=0)
        shape("box", colour, (0, 0.5, 0.95), (1.4, 0.08, 0.8), root, turn=(DEG(-16), 0, 0), bevel=0.03)
        shape("ball", "#f2c230", (-0.35, 0.05, 0.85), (0.24, 0.24, 0.24), root)
        shape("box", "#3fa55b", (0.3, 0.1, 0.84), (0.3, 0.3, 0.3), root, turn=(0, 0, DEG(25)))
        shape("box", "#e8463c", (1.05, -0.3, 0.15), (0.3, 0.3, 0.3), root, turn=(0, 0, DEG(15)))
        shape("box", "#3a7bd5", (1.3, 0.05, 0.15), (0.3, 0.3, 0.3), root, turn=(0, 0, DEG(-20)))
        shape("box", "#f2c230", (1.15, -0.12, 0.45), (0.3, 0.3, 0.3), root, turn=(0, 0, DEG(40)))
    elif kind == "plant":
        shape("tube", "#c4703f", (0, 0, 0.3), (0.26, 0.26, 0.3), root, top=1.3)
        shape("tube", "#5a3a22", (0, 0, 0.6), (0.31, 0.31, 0.02), root, plain=True)
        for k in range(7):
            a, up = 0.9 * k + v, 0.55 + 0.12 * (k % 3)
            shape("ball", pick(("#3f9b46", "#4aa850", "#37893a"), k), (0.25 * math.cos(a), 0.25 * math.sin(a), 0.62 + up * 0.8),
                  (0.1, 0.2, up * 0.55), root, turn=(DEG(24) * math.sin(a), -DEG(24) * math.cos(a), 0))
    # ---- a space station
    elif kind == "console":
        shape("box", "#aab2c2", (0, 0, 0.45), (1.9, 0.8, 0.9), root, bevel=0.06)
        shape("box", "#5b6474", (0, -0.12, 1.02), (1.9, 0.9, 0.1), root, turn=(DEG(24), 0, 0), bevel=0.03)
        shape("box", "#39d3e6", (-0.4, -0.2, 1.1), (0.9, 0.5, 0.02), root, turn=(DEG(24), 0, 0), glow=1.6, plain=True, bevel=0)
        for k in range(6):
            shape("ball", pick(("#e8463c", "#f2c230", "#3fd06a"), k), (0.35 + 0.2 * (k % 3), -0.32 + 0.22 * (k // 3), 1.11 - 0.1 * (k // 3) + 0.2 * (k // 3)),
                  (0.05, 0.05, 0.03), root, glow=1.4, plain=True)
        shape("box", "#39d3e6", (0, -0.41, 0.5), (1.5, 0.02, 0.08), root, glow=1.2, plain=True, bevel=0)
    elif kind == "crate":
        shape("box", "#8aa0b8", (0, 0, 0.45), (0.9, 0.9, 0.9), root, bevel=0.05)
        for dx in (-0.36, 0.36):
            shape("box", "#5f7388", (dx, -0.455, 0.45), (0.08, 0.02, 0.84), root, plain=True, bevel=0)
        shape("box", "#f2c230", (0, -0.455, 0.45), (0.4, 0.02, 0.16), root, plain=True, bevel=0)
        if v % 2:
            shape("box", "#a7b8cc", (0.08, 0.05, 1.2), (0.6, 0.6, 0.6), root, turn=(0, 0, DEG(20)), bevel=0.04)
    elif kind == "rocket":
        shape("tube", WHITE, (0, 0, 2.3), (0.75, 0.75, 1.5), root, sides=24)
        shape("tube", WHITE, (0, 0, 0.6), (0.52, 0.52, 0.22), root, top=1.44, sides=24)
        shape("cone", "#e8463c", (0, 0, 4.55), (0.75, 0.75, 0.75), root, sides=24)
        shape("ring", "#e8463c", (0, 0, 3.1), (0.76, 0.76, 0.76), root, thick=0.07)
        shape("ball", "#39a3e6", (0, -0.7, 2.75), (0.3, 0.1, 0.3), root, rough=0.2)
        shape("ring", "#c9ccd2", (0, -0.74, 2.75), (0.3, 0.3, 0.3), root, turn=(DEG(90), 0, 0), thick=0.14)
        for k in range(3):
            a = 2 * math.pi * k / 3 + math.pi / 2
            shape("box", "#e8463c", (0.95 * math.cos(a), 0.95 * math.sin(a), 0.75), (0.9, 0.1, 1.5), root, turn=(0, DEG(-22), a), bevel=0.04)
        shape("cone", "#5b6474", (0, 0, 0.2), (0.45, 0.45, 0.22), root, turn=(DEG(180), 0, 0))
    elif kind == "viewport":   # a wide window on space, in the wall
        shape("box", "#5b6474", (0, 0, 0), (9.4, 0.24, 3.9), root, bevel=0.1)
        shape("box", "#050814", (0, -0.1, 0), (8.8, 0.08, 3.3), root, glow=0.02, plain=True, bevel=0)
        for k in range(46):   # the stars in it, where their number puts each
            n = (k * 7919 + v * 31) % 10007
            shape("stone", "#fff6d8", (-4.2 + 8.4 * (n % 97) / 96, -0.15, -1.5 + 3.0 * (n % 53) / 52), (0.03,) * 3, root, glow=4.0, plain=True)
        shape("tube", "#2f7fd6", (2.5, -0.16, -0.2), (1.15, 1.15, 0.01), root, turn=(DEG(90), 0, 0), sides=40, glow=0.9, plain=True)
        for dx, dz, r in ((-0.35, 0.3, 0.42), (0.4, -0.25, 0.36), (0.15, 0.62, 0.22), (-0.5, -0.55, 0.26)):
            shape("tube", "#49a35a", (2.5 + dx, -0.17, -0.2 + dz), (r, r * 0.8, 0.01), root, turn=(DEG(90), 0, 0), sides=14, glow=0.8, plain=True)
        shape("tube", "#dcd8c0", (-2.8, -0.16, 0.9), (0.3, 0.3, 0.01), root, turn=(DEG(90), 0, 0), sides=24, glow=1.0, plain=True)
        for dx in (-2.2, 2.2):
            shape("box", "#5b6474", (dx, -0.14, 0), (0.12, 0.1, 3.3), root, bevel=0)
    elif kind == "hatch":
        shape("tube", "#8d95a6", (0, 0, 0), (1.35, 1.35, 0.1), root, turn=(DEG(90), 0, 0), sides=32)
        shape("ring", "#5b6474", (0, -0.02, 0), (1.35, 1.35, 1.35), root, turn=(DEG(90), 0, 0), thick=0.08)
        shape("ring", "#e8463c", (0, -0.18, 0), (0.42, 0.42, 0.42), root, turn=(DEG(90), 0, 0), thick=0.12)
        for a in (0, DEG(60), DEG(120)):
            shape("box", "#e8463c", (0, -0.18, 0), (0.84, 0.05, 0.07), root, turn=(0, a, 0), bevel=0)
        shape("tube", "#5b6474", (0, -0.12, 0), (0.1, 0.1, 0.1), root, turn=(DEG(90), 0, 0), sides=12)
    elif kind == "pipes":   # along the wall, with a strip of light under them
        for z, colour, r in ((0.0, "#f08a3c", 0.13), (0.42, "#8d95a6", 0.1), (0.75, "#8d95a6", 0.07)):
            shape("tube", colour, (0, 0, z), (r, r, 20), root, turn=(0, DEG(90), 0), sides=12)
            for k in range(-4, 5):
                shape("ring", "#5b6474", (k * 4.4, 0, z), (r * 1.25,) * 3, root, turn=(0, DEG(90), 0), thick=0.3)
        shape("box", "#dff6ff", (0, 0.05, -0.6), (40, 0.06, 0.16), root, glow=2.2, plain=True, bevel=0)
    elif kind == "panel":   # an upright rib of the wall
        shape("box", "#98a1b3", (0, 0, 5), (0.3, 0.18, 10), root, bevel=0.05)
        shape("box", "#39d3e6", (0, -0.1, 2.4), (0.1, 0.02, 0.8), root, glow=1.3, plain=True, bevel=0)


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
        shape("box", stage["walls"], (0, 7.6, 5), (44, 0.2, 10), bevel=0)   # (high enough for a far frame from a low angle)
        shape("box", stage.get("skirting") or "#8a6a48", (0, 7.48, 0.12), (44, 0.06, 0.24), bevel=0)
        for side in (-1, 1):
            shape("box", stage["walls"], (side * 15, -2.4, 5), (0.2, 20, 10), bevel=0)
    if stage.get("road"):   # a street's road behind the acting area, with its middle line
        shape("flat", stage["road"], (0, 7.3, 0.02), (400, 3.4, 1), rough=0.8)
        for k in range(-14, 15):
            shape("flat", "#f4efe6", (k * 3.0, 7.3, 0.03), (1.4, 0.14, 1), rough=0.8)
    behind = stage.get("backdrop")
    if behind:   # a picture of the edit standing behind the stage: seen as it is, whatever the light, and casting no shadow
        flat = shape("flat", "#ffffff", (behind["x"], behind["y"], behind["z"]), (behind["w"], behind["h"], 1), turn=(DEG(90), 0, 0))
        flat.visible_shadow = False
        m = bpy.data.materials.new("backdrop")
        m.use_nodes = True
        m["as_it_is"] = True
        m.node_tree.nodes.clear()
        picture, seen, out = (m.node_tree.nodes.new(n) for n in ("ShaderNodeTexImage", "ShaderNodeEmission", "ShaderNodeOutputMaterial"))
        picture.image = bpy.data.images.load(behind["file"])
        m.node_tree.links.new(picture.outputs["Color"], seen.inputs["Color"])
        m.node_tree.links.new(seen.outputs[0], out.inputs["Surface"])
        flat.data.materials.clear()
        flat.data.materials.append(m)
        uv = flat.data.uv_layers.new(name="UVMap")   # the whole picture over the whole of it, upright
        for loop in flat.data.loops:
            co = flat.data.vertices[loop.vertex_index].co
            uv.data[loop.index].uv = (co.x / behind["w"] + 0.5, co.y / behind["h"] + 0.5)
    light = stage["light"]   # (its time of day: scene3d.LIGHTS)
    for item in stage["items"]:
        piece(item, kit, min(1.0, light["sun"] / 3.4), stage["sky"])
    # The sky is seen as its colours are written (paler at the horizon, deeper overhead), and lights the set with
    # less of it; with the sun, a lit surface then comes out about as its own colour is written, and a shadow darker
    world = bpy.data.worlds.new("sky")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    seen, lights = nodes["Background"], nodes.new("ShaderNodeBackground")
    seen.inputs[0].default_value = linear(stage["sky"])
    low, top = stage.get("horizon") or stage["sky"], stage.get("zenith") or stage["sky"]
    if (low, top) != (stage["sky"], stage["sky"]):
        way, parts, ramp = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ"), nodes.new("ShaderNodeValToRGB")
        first, last = ramp.color_ramp.elements
        first.position, first.color, last.position, last.color = 0.0, linear(low), 1.0, linear(top)
        ramp.color_ramp.elements.new(stage.get("sky_at", 0.18)).color = linear(stage["sky"])
        links.new(way.outputs["Generated"], parts.inputs[0])
        links.new(parts.outputs["Z"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], seen.inputs[0])
    lights.inputs[0].default_value = linear(light.get("ambient") or stage["sky"])
    lights.inputs[1].default_value = light["fill"]
    lights.name = "fill"   # (a finish of the soft look may ask for more of it: soften)
    path, mix = nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMixShader")
    links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(lights.outputs[0], mix.inputs[1])
    links.new(seen.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], nodes["World Output"].inputs["Surface"])
    bpy.context.scene.world = world
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy, sun.data.angle, sun.data.color = light["sun"], DEG(8), linear(light["colour"])[:3]   # (a wide sun: soft shadows)
    sun.rotation_euler = (DEG(light["lean"]), 0, DEG(light["turn"]))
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
    def lay_clips(ad) -> None:
        """The clips in turn on two tracks, so that each eases into the next: the pose the one before ended in is
        kept for the strip's "ease" frames, and the upper of the two fades (in when it is the new clip, out when
        it is the kept pose)."""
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

    for o in new:
        if o.type == "MESH" and o.data.shape_keys:
            # The face. A clip may move it too (a laugh opens the mouth: TASK-138): the clips' own faces are laid
            # as the clips are, and the shot's (its feelings, its speech) are added to them, up to a shape's whole
            key = o.data.shape_keys
            key.animation_data_clear()
            blocks = key.key_blocks
            for block in blocks[1:]:
                block.value = 0
            for frame, name, value in member["feels"]:
                if name in blocks:
                    blocks[name].value = value
                    blocks[name].keyframe_insert("value", frame=frame)
            straight(key)
            for block in blocks[1:]:
                block.value = 0
            # (Blender 4.4 on: a clip is one action whose bones and whose face each have a part of it, a slot)
            if any(s.target_id_type == "KEY" for a in clips.values() for s in getattr(a, "slots", ())):
                kd = key.animation_data or key.animation_data_create()
                kd.action_blend_type = "ADD"
                lay_clips(kd)
    rig = next((o for o in new if o.type == "ARMATURE"), None) or next((o for o in new if o.animation_data), None)
    if rig and rig.animation_data:
        ad = rig.animation_data
        ad.action = None
        for track in list(ad.nla_tracks):
            ad.nla_tracks.remove(track)
        lay_clips(ad)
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
    m["as_it_is"] = True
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
    ink["as_it_is"] = True   # (a line is too thin, far away, for the air to show on it)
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


def haze(air: dict) -> None:
    """The air between the camera and what is far away: every surface takes on the horizon's colour with its
    distance (none up to `from`, `most` of it at `to` and beyond), so the far scenery is paler than the near and a
    set has depth. It is the last thing done to a material, in either look."""
    for mat in list(bpy.data.materials):
        if not mat.use_nodes or mat.get("as_it_is"):
            continue
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
        if not out or not out.inputs["Surface"].is_linked:
            continue
        surface = out.inputs["Surface"].links[0].from_socket
        far, share, tint, mix = (nodes.new(n) for n in ("ShaderNodeCameraData", "ShaderNodeMapRange", "ShaderNodeEmission", "ShaderNodeMixShader"))
        for name, value in (("From Min", air["from"]), ("From Max", air["to"]), ("To Min", 0.0), ("To Max", air["most"])):
            share.inputs[name].default_value = value
        share.clamp = True
        tint.inputs["Color"].default_value = linear(air["colour"])
        links.new(far.outputs["View Distance"], share.inputs["Value"])
        links.new(share.outputs["Result"], mix.inputs[0])
        links.new(surface, mix.inputs[1])
        links.new(tint.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], out.inputs["Surface"])


def settle(owner, values: dict) -> None:
    """Set what this Blender has of `values` on `owner`, each by the renderer's own name (the names are EEVEE
    Next's; one that an older Blender lacks is left out, and said)."""
    for name, value in values.items():
        try:
            setattr(owner, name, value)
        except (AttributeError, TypeError) as e:
            print(f"MVG unset {type(owner).__name__}.{name}: {e}", flush=True)


def soften(light: dict, finish: dict) -> None:
    """The soft look's own light: a second, weaker light from behind that draws a bright edge around a shape (it
    casts no shadow), and the dimness where two surfaces meet (under a chin, where feet stand), which this renderer
    works out from what the frame shows. A `finish` (scene3d.FINISHES) changes it: the renderer's own settings by
    their names ("eevee", "tracing", the "sun"'s, its angle in degrees), and how much of each light there is
    ("light": the sun's, the sky's fill and the rim's, each as a share of what the set gives)."""
    scene = bpy.context.scene
    share = finish.get("light") or {}
    rim = bpy.data.objects.new("rim", bpy.data.lights.new("rim", "SUN"))
    rim.data.energy, rim.data.angle, rim.data.color = 0.28 * light["sun"] * share.get("rim", 1.0), DEG(20), linear(light["colour"])[:3]
    rim.data.use_shadow = False
    rim.rotation_euler = (DEG(74), 0, DEG(light["turn"] + 180))
    scene.collection.objects.link(rim)
    eevee = scene.eevee
    # (4 rays for each shadow, the most there are: a quarter less grain in a soft shadow than with 2, and the same
    # shadow; measured for TASK-142, docs/HIDEF_PLAN.md)
    settle(eevee, {"use_raytracing": True, "ray_tracing_method": "SCREEN", "fast_gi_method": "AMBIENT_OCCLUSION_ONLY",
                   "fast_gi_distance": 1.5, "shadow_ray_count": 4} | (finish.get("eevee") or {}))
    options = getattr(eevee, "ray_tracing_options", None)
    if options is not None and hasattr(options, "trace_max_roughness"):
        options.trace_max_roughness = 0.0   # (no mirror-like surface is traced: every one is lit by the quick way)
    if options is not None:
        settle(options, finish.get("tracing") or {})
    # (the set's own sun: the light that is not the rim; a sunset's set has a disc called "sun" too)
    sun = next(o.data for o in scene.objects if o.type == "LIGHT" and o is not rim)
    settle(sun, {k: DEG(v) if k == "angle" else v for k, v in (finish.get("sun") or {}).items()})
    sun.energy *= share.get("sun", 1.0)
    fill = scene.world.node_tree.nodes.get("fill")
    if fill:
        fill.inputs[1].default_value *= share.get("fill", 1.0)


def surfaces(spec: dict) -> None:
    """Surfaces that are not perfectly even (a finish's "surface"): every matte one (as rough as `from` or
    rougher: cloth, fur, hair, ground, a wall) gets fine bumps that catch the light (`bump`: how far they turn the
    way the surface faces; `fine`: how many to a metre on a small thing, a character or a prop; `coarse`: on one
    longer than `large` metres, the ground or a wall) and patches a little lighter and darker than its colour
    (`vary`: by what share; `wide`: how many to a metre), and may give back less of a light's own glint (`glint`)
    and more of a soft edge (`sheen`). Skin stays smooth (`skin_bump`: what share of the bumps it has, none unless
    given) and lets light a little way in (`skin`). What shines stays as it is: an eye, a nose, glass, water. The
    bumps and patches lie on a shape as it was made, so they go with a limb that bends. (The bumps turn the facing
    by a fine pattern's own three values, not by a height's slope: Blender's Bump node works that slope out from
    the mesh's flat faces, and a round shape of few faces, a head of hair, then shows every face.)"""
    bpy.context.view_layer.update()
    longest = {}   # each material's largest shape, by the material's name
    for obj in bpy.context.scene.objects:   # each shape's own lengths, as it stands on the stage (a bump is as large on each)
        if obj.type == "MESH":
            box = [Vector(c) for c in obj.bound_box]
            grown = obj.matrix_world.to_scale()
            lengths = [(max(c[k] for c in box) - min(c[k] for c in box)) * abs(grown[k]) for k in range(3)]
            obj["mvg_lengths"] = lengths
            for slot in obj.material_slots:
                if slot.material:
                    longest[slot.material.name] = max(longest.get(slot.material.name, 0.0), *lengths)
    for mat in list(bpy.data.materials):
        if mat.name not in longest or not mat.use_nodes or mat.get("as_it_is"):
            continue
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bsdf or bsdf.inputs["Emission Strength"].default_value > 0:
            continue
        rough = bsdf.inputs["Roughness"]
        if rough.is_linked or rough.default_value < spec.get("from", 0.4):
            continue
        skin = bool(re.match(r"skin", mat.name, re.I))
        many = spec.get("coarse", 40.0) if longest[mat.name] > spec.get("large", 3.0) else spec.get("fine", 200.0)
        strength = spec.get("bump", 0.0) * (spec.get("skin_bump", 0.0) if skin else 1.0)
        # (where a point is on its shape before anything bends it, in metres: its place in the shape's box, by the box's lengths)
        where, lengths, at = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeAttribute"), nodes.new("ShaderNodeVectorMath")
        lengths.attribute_type, lengths.attribute_name, at.operation = "OBJECT", "mvg_lengths", "MULTIPLY"
        links.new(where.outputs["Generated"], at.inputs[0])
        links.new(lengths.outputs["Vector"], at.inputs[1])
        if strength:
            fine = nodes.new("ShaderNodeTexNoise")
            fine.inputs["Scale"].default_value, fine.inputs["Detail"].default_value = many, 2.0
            off, by, add, unit = (nodes.new("ShaderNodeVectorMath") for _ in range(4))
            off.operation, by.operation, add.operation, unit.operation = "SUBTRACT", "SCALE", "ADD", "NORMALIZE"
            off.inputs[1].default_value, by.inputs["Scale"].default_value = (0.5, 0.5, 0.5), strength
            normal = bsdf.inputs["Normal"]
            facing = normal.links[0].from_socket if normal.is_linked else nodes.new("ShaderNodeNewGeometry").outputs["Normal"]
            links.new(at.outputs["Vector"], fine.inputs["Vector"])
            links.new(fine.outputs[1], off.inputs[0])   # (its three values, the output after its grey one)
            links.new(off.outputs[0], by.inputs[0])
            links.new(facing, add.inputs[0])
            links.new(by.outputs[0], add.inputs[1])
            links.new(add.outputs[0], unit.inputs[0])
            links.new(unit.outputs[0], normal)
        if spec.get("vary"):
            patch, by, mix = nodes.new("ShaderNodeTexNoise"), nodes.new("ShaderNodeMapRange"), nodes.new("ShaderNodeMixRGB")
            patch.inputs["Scale"].default_value, patch.inputs["Detail"].default_value = spec.get("wide", 3.0), 1.0
            by.inputs["To Min"].default_value, by.inputs["To Max"].default_value = 1 - 2 * spec["vary"], 1 + 2 * spec["vary"]
            mix.blend_type, mix.inputs["Fac"].default_value = "MULTIPLY", 1.0
            base = bsdf.inputs["Base Color"]
            if base.is_linked:
                links.new(base.links[0].from_socket, mix.inputs["Color1"])
            else:
                mix.inputs["Color1"].default_value = base.default_value
            links.new(at.outputs["Vector"], patch.inputs["Vector"])
            links.new(patch.outputs[0], by.inputs["Value"])
            links.new(by.outputs["Result"], mix.inputs["Color2"])
            links.new(mix.outputs["Color"], base)
        for key, name in (("glint", "Specular IOR Level"), ("sheen", "Sheen Weight")):
            if key in spec and name in bsdf.inputs and not bsdf.inputs[name].is_linked:
                bsdf.inputs[name].default_value = spec[key]
        if spec.get("skin") and skin and "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = spec["skin"]
            bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.35, 0.2)
            bsdf.inputs["Subsurface Scale"].default_value = spec.get("skin_deep", 0.02)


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
    finish = plan.get("finish") or {}   # (the soft look's, when the creator chose another than it had: scene3d.FINISHES)
    if plan.get("look") == "toon":
        toon(plan["stage"]["light"])
    else:
        soften(plan["stage"]["light"], finish)
        if finish.get("surface"):
            surfaces(finish["surface"])
    if plan["stage"].get("haze"):
        haze(plan["stage"]["haze"])
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):   # (its name in Blender 4.2 to 4.5, then from 5.0)
        try:
            r.engine = engine
            break
        except TypeError:
            continue
    scene.view_settings.view_transform = "Standard"   # cartoon colours as given
    settle(scene.view_settings, finish.get("view") or {})   # (a finish may bring bright parts down more gently)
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
