"""Runs inside Blender (videogen/scene3d.py starts it): renders the start-up scene's cube as one small picture.

    blender --background --factory-startup --python test_frame.py -- <picture.png>

Only Blender's own Python is used here (the standard library and bpy), nothing from the app's packages.
"""

import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]
scene = bpy.context.scene
for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):   # (its name in Blender 4.2 to 4.5, then from 5.0)
    try:
        scene.render.engine = engine
        break
    except TypeError:
        continue
scene.eevee.taa_render_samples = 4
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 320, 180, 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
try:
    import gpu
    print("MVG renderer:", f"{gpu.platform.vendor_get()} ({gpu.platform.renderer_get()})")   # (the card, then how it is driven)
except Exception as e:   # (no graphics card to ask: the picture is what counts)
    print("MVG renderer:", f"unknown ({type(e).__name__})")
