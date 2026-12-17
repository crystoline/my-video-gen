"""Runs inside Blender (videogen/scene3d.py starts it): one character out of files that each hold it moving one way.

    blender --background --factory-startup --python join_clips.py -- <out.glb> <Name>=<clip.glb> [<Name>=<clip.glb> ...]

A picture-to-3D service answers with the same character in several files, one for each movement (walking, running),
each with its skin and its skeleton (TASK-125). The first file is kept whole and its movement gets its name; from
each of the others only the movement is taken, under its name, for the first one's skeleton (the bones have the
same names, since it is the same character). The result is a .glb with every clip, as the app reads one. Only
Blender's own Python is used here.
"""

import sys

import bpy

FPS = 30   # the app's frame rate (as inspect_model.py): a clip is written out at whole frames of it
out, *clips = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene, rig = bpy.context.scene, None
scene.render.fps = FPS   # (Blender's own 24 would cut a clip made at 30 short by its last part of a frame)

for clip in clips:
    name, path = clip.split("=", 1)
    before, had = set(scene.objects), set(bpy.data.actions)
    bpy.ops.import_scene.gltf(filepath=path, guess_original_bind_pose=False)   # (as build_scene.py imports it)
    new = [o for o in scene.objects if o not in before]
    moved = next((o for o in new if o.type == "ARMATURE"), None)
    action = (moved.animation_data.action if moved and moved.animation_data else None) or \
        max((a for a in bpy.data.actions if a not in had), key=lambda a: a.frame_range[1], default=None)
    if moved is None or action is None:
        sys.exit(f"MVG {name}: the file has no skeleton that moves")
    for other in [a for a in bpy.data.actions if a not in had and a != action]:
        bpy.data.actions.remove(other)   # (one file, one movement: any other clip in it is not what was asked for)
    action.name = name
    if rig is None:
        rig = moved
        for own in list(rig.animation_data.nla_tracks):   # (the importer's own track of this clip: with it the clip is written twice)
            rig.animation_data.nla_tracks.remove(own)
    else:   # only its movement is taken: its skeleton and skin go
        for o in new:
            bpy.data.objects.remove(o, do_unlink=True)
    # Each clip waits on a muted track of its own, which is how the exporter writes them all (as make_model.py)
    rig.animation_data.action = None
    track = rig.animation_data.nla_tracks.new()
    track.name = name
    strip = track.strips.new(name, int(action.frame_range[0]), action)
    if hasattr(strip, "action_slot") and strip.action_slot is None and action.slots:   # (Blender 4.4 on: an action moves what its slot names)
        strip.action_slot = action.slots[0]
    track.mute = True

bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=True, export_yup=True)
print(f"MVG joined {len(clips)} clips")
