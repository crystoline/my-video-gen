# The sample 3D character

`RobotExpressive.glb` is the built-in sample character of 3D scenes and the character the tests use.

- **Model:** RobotExpressive, by Tomás Laulhé (Quaternius), with changes by Don McCurdy.
- **Licence:** CC0 1.0 (public domain): free to use, change and share, with no credit owed.
- **From:** the three.js examples (`examples/models/gltf/RobotExpressive/`).
- **What it holds:** a skeleton of 43 bones, 14 movement clips (Dance, Death, Idle, Jump, No, Punch, Running,
  Sitting, Standing, ThumbsUp, Walking, WalkJump, Wave, Yes) and three expressions (Angry, Surprised, Sad). It has
  no mouth that moves, so it nods while it speaks.

`RobotExpressive.json` is what Blender read from it (`videogen/blender/inspect_model.py`), kept so the app knows
the sample's clips without starting Blender.
