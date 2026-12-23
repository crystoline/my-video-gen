# 3D scenes implementation plan

Last updated: 2026-12-17 · Status: approved by the creator on 2026-12-16, every question as assumed; TASK-115 to TASK-121 (the first release) and TASK-122 to TASK-129 are done (TASK-125 with one real request to fal.ai, confirmed by the creator, which worked and showed two defects, both fixed; TASK-129 written and tested with a stand-in, and not tried on a Windows computer: there was none); TASK-131, asked for by the creator on 2026-12-17, is done too, and TASK-136 (places with depth) TASK-137 (a far frame, a camera that flies in), TASK-138 (postures and a livelier cast) and TASK-139 (things in a set), after the creator's first 3D video on 2026-12-22 · Tasks TASK-115 to TASK-121 (the first release), TASK-122 to TASK-129 (later) and TASK-131 (asked for afterwards) for [BACKLOG.md](BACKLOG.md)

3D scenes let the Assistant make a shot in 3D: a set, ready-made characters with skeletons that walk, wave and speak, and a camera. The Assistant writes the shot as data, Blender renders it on this computer, and the clip lands on the Editor's Background track at its beat, under the lines, captions and music the Editor already handles. This plan works as the Editor's and the Assistant's did: one task, one commit on `improvements`, the full suite passing first, the task's section written into BACKLOG.md (and its requirements into [ASSISTANT_PRD.md](ASSISTANT_PRD.md) and [EDITOR_PRD.md](EDITOR_PRD.md)) when it is done. Points are the backlog's (1 is a small change; 8 is the size of TASK-027).

## What the creator gets

| The creator | Gets |
| --- | --- |
| asks the Assistant for a cartoon in 3D | a storyboard whose beats are 3D shots, laid out in the Editor, each character saying its own lines |
| wants to check before waiting | a small draft of a shot in about 20 seconds; the Assistant looks at it too, and fixes what is off the frame before the long render |
| adds a character | a `.glb` file dropped into the Editor: its movement clips and expressions are read, and it gets a name, a voice and a place in the library |
| changes a line or a move | that shot rendered again in place; shots that did not change are not rendered again |
| starts a long render | its time said first, progress while it runs, a Stop, and the app's other jobs not held up |

## What was measured

On 2026-12-16, on the creator's MacBook Pro (2018, 6-core Intel i7, Radeon Pro 560X with 4 GB, macOS 15), with Blender 4.5.18 LTS and its fast renderer (EEVEE) on the graphics card: a park of trees and bushes with soft shadows, two characters and a moving camera. *Samples* are the passes Blender makes over each frame to smooth edges and shadows.

| Render | Seconds a frame | A minute of video takes |
| --- | --- | --- |
| 1920×1080, 16 samples, two characters with skeletons (150 frames) | 0.86 | 26 min |
| the same with twenty characters (12 frames) | 1.00 | 30 min |
| 1080×1920 upright, 16 samples (10 frames) | 0.82 | 25 min |
| 1280×720, 16 samples (10 frames) | 0.53 | 16 min |
| 1920×1080, 4 samples (10 frames) | 0.37 | 11 min |
| 1920×1080, 64 samples (10 frames) | 3.25 | 98 min |
| 640×360, 4 samples: the draft (30 frames) | 0.10 | 3 min |

Starting Blender and loading a scene adds about 6 s to each run, and the first frame takes 3 to 6 s (26 s once, right after Blender was installed). A look of three draft frames takes about 10 s in all. The picture's size and the samples set the time; the number of characters barely does. At 16 samples the frames looked clean.

Not measured: a detailed, textured character; a render long enough to heat the computer (the processor's speed limit dipped to 88 % after a 2-minute run, and it had dropped to 23 % during FFmpeg renders on 2026-12-12).

## Summary

| Milestone | Tasks | Points | What it proves |
| --- | --- | --- | --- |
| 1. A 3D clip in the edit | TASK-115 to TASK-118 | 21 | Blender is found and checked without getting in any other job's way; a shot written as data renders to a clip in either layout; a `.glb` character is imported, named, voiced and kept in the library; a render says its time, shows progress, stops, goes on where it stopped, and is rendered again in place |
| 2. The Assistant directs (the first release, with milestone 1) | TASK-119 to TASK-121 | 15 | The Assistant writes a shot, looks at its draft and corrects it; a storyboard with 3D beats and lines becomes one plan whose renders are placed at their beats; mouths follow their own lines, and a shot says when its lines changed after it was rendered |
| 3. Later | TASK-122 to TASK-129 | about 40 | Smoother acting, more sets and a toon look, characters Claude builds in 3D, a character from a picture with AI, 3D characters over 2D backgrounds, a scene opened in Blender, 3D in the scene workflow, Windows with WSL |
| 4. Asked for afterwards | TASK-131 | 3 | The camera goes around what it frames, rises over it, and may have a shallow focus |
| 5. After the first 3D video | TASK-136 | 5 | Seven more places with layouts of their own, a sky, air, ground near the camera, rounder shapes and a rim light: details in [BACKLOG.md](BACKLOG.md) |
| 5. After the first 3D video | TASK-137 | 3 | A far frame that shows the place, a camera that flies in and out, and the Assistant told how to stage a shot as a place |
| 5. After the first 3D video | TASK-138 | 3 | A posture goes on in its own clip and knows its way up, a talk clip plays beside a mouth, more clips go to a mark at their own pace, a clip's own face plays and the shot's feeling makes way for it, a sofa and a bed are seats |
| 5. After the first 3D video | TASK-139 | 3 | Any 3D model stands in a set as an item, and the Assistant builds a thing out of basic shapes (`build_object`) |

The first release is milestones 1 and 2, 36 points.

**Order.** TASK-115 (Blender found) → TASK-116 (the data and the builder: the spike) → TASK-117 (3D characters) → TASK-118 (the render job) → TASK-119 (the Assistant's tools) → TASK-120 (storyboards) → TASK-121 (speech). TASK-117 needs only TASK-115; TASK-119 needs TASK-118; TASK-120 and TASK-121 need TASK-119.

## Questions for the creator

Decided on 2026-12-16: the creator took every answer as assumed ("all as assumed"), and asked for TASK-115 to TASK-129 in order.

1. **Where 3D starts.** Assumed: in the Editor, through the Assistant's storyboards. A 3D shot as a scene's visual in the scene workflow (beside drawings and charts) is TASK-128, later.
2. **A long render and its card.** Today a free action starts at once and only paid work waits for Confirm. Assumed: a render estimated at more than `SCENE3D_CARD_MINUTES` (2) waits on a card that says its time; drafts and shorter renders start at once.
3. **Every frame, or every second one.** Rendering every second frame and showing each twice halves the time (about 13 min for a minute of video). Characters then move as in classic cartoons, but camera moves are less smooth. Assumed: every frame, with `SCENE3D_STEP` to change it.
4. **The sample character.** RobotExpressive (464 KB; by Tomás Laulhé, changed by Don McCurdy; CC0, so no credit is owed) kept in the repository as the built-in sample and the tests' character. Assumed: yes.
5. **Which computers.** The plan covers a Blender the app can start itself, on macOS, Linux or Windows. The app has also run in WSL with a Windows browser, where Blender is another matter (TASK-129). Assumed: 3D is made on the Mac.
6. **The look.** Assumed: soft shading with soft shadows, as in the test. A toon look with outlines is TASK-123.

## Design decisions

**D1. Blender is an optional local program, like FFmpeg.** It is looked for at `BLENDER_PATH`, then as `blender` on the PATH, then in the usual places (`/Applications/Blender.app/Contents/MacOS/Blender`, `C:\Program Files\Blender Foundation\Blender *\blender.exe`, `/usr/bin`, `/snap/bin`). `scene3d.blender_status()` answers in the shape of `voice.kokoro_local_status()`: `{found, path, version, ready, problem, steps}`. It needs Blender 4.2 or later. The builder supports 4.5 and 5.x, because 4.5 LTS is the last Blender for Intel Macs (supported to about mid-2027) and the creator's Mac is one. A missing Blender is a setup problem of the jobs that need it (`NEEDS` in `webui.py`), never a line of `settings_problems()`: that list refuses every Settings save and stops the command line, as `KOKORO_ENGINE=local` did on the creator's Mac on 2026-12-12.

**D2. Claude writes data; one fixed script builds.** `videogen/blender/build_scene.py` runs inside Blender, on Blender's own Python (the standard library and `bpy` only, so nothing from the app's packages). The app checks the shot first with pydantic models in `videogen/scene3d.py`, as `writer.py` and `drawing.py` check Claude's answers, and refuses a mistake with where it is. No tool sends Python, a path or a file name to Blender: a character is named by its asset id. Blender is started with `--background --factory-startup --offline-mode --python-exit-code 1 -noaudio`, so the creator's own Blender set-up (add-ons, start-up file) takes no part and a failure in the script fails the run. *Considered and not chosen:* Claude writing Blender Python for each scene, as the `blender-mcp` connector does in an open Blender. It can do anything Blender can, but a scene cannot be checked before a 20-minute render, two runs need not agree, and it runs a model's code on the creator's computer, against the Assistant's rule of least authority (no shell, file or code tool).

**D3. Places are marks, not coordinates.** A stage has marks across (`far_left`, `left`, `centre`, `right`, `far_right`) and in depth (`front`, `middle`, `back`), and `off_left` and `off_right` outside the frame for entrances and exits. The builder turns marks into positions for the frame's shape, so every mark is inside a wide shot in 16:9 and in 9:16 (an upright stage is narrower, its marks closer). Claude places by name reliably; coordinates invite a character off the frame or inside another.

**D4. The camera is a framing, not a position.** `frame` (wide, medium, close), `on` (names, or the stage), `angle` (front, left, right, high, low) and `move` (none, push_in, pull_back, pan_left, pan_right, follow). *Added in TASK-137:* the frame `far` and the moves `fly_in` and `fly_out`. The builder works out where the camera stands from the boxes of what it frames, with a margin, for the canvas's shape. *Added in TASK-131:* the moves `orbit_left`, `orbit_right`, `crane_up` and `crane_down`, which stay within the angles a still camera has, and `focus` (deep, or shallow: what it frames is sharp and what is behind is soft). The lens's opening is the app's arithmetic too, never a number the Assistant writes.

**D5. A character is a model with clips.** A `.glb` file (glTF, the open format most free character packs offer) holds a body, a skeleton and named movement clips. It is imported once and inspected by Blender: its clips with their seconds, its expressions (shape keys), its height, its triangles, and whether it has a mouth that can move. That is kept in `editor/models/<aid>.json`, as a drawing keeps `editor/drawings/<aid>.json`. In the document it is an asset of a new kind, `model`, the one addition to the schema: it has a name and a voice, can be a narration's speaker (`CHARACTER_KINDS`), and is never placed on a track. A shot plays a clip by its own name. The model's note says which clips are its idle, walk, run and talk (guessed from their names at import, and changeable), so `to: right` walks there with the walk clip, facing its way, and idles on arrival.

**D6. One beat, one shot, one clip.** A 3D scene in the edit is an ordinary video asset in the edit's own size on Background, with its data kept in `editor/scenes3d/<aid>.json`, as a chart keeps `editor/charts/<aid>.json`. Everything else stays the Editor's: lines on Narration with their captions, music, titles, and the transitions between beats. When it is rendered again the file gets a new name, so its preview proxy and the export's chunks are made again, as `chart.py` does. A set is shared between beats by its key (`stages`), as backgrounds share a picture by key. A video clip cannot run past its source, so a shot that must last longer is rendered again at its new length. An export in the other layout crops the clip to fill the frame, as it does any video.

**D7. Lines first, then the render.** A mouth needs its line's timings, so a storyboard's plan voices a beat's lines and then renders its shot. When the render starts, it reads the narration clips in the shot's time whose speaker is one of its characters. From each it takes the mouth letters for every frame (`editor.mouth_track`: closed, small, open, round, the letters drawn characters use) and its end; a shot lasts until 0.5 s after its last line (`LINE_TAIL`) when that is longer than asked. The scene keeps a signature of the lines it was rendered with, so when one is voiced again or moved the scene is stale and says why.

*Settled in TASK-121:* the lines counted are those that start within the length the shot asks for (a later one belongs to what comes next). A scene that is not on the timeline yet is told where its clip will go (`at`). Two cast names on one 3D character are told apart by the narration's name ("Beat 2 · Pip"). A lengthened shot does not move the beats after it: the next shot's clip ends it. The scene is stale by its lines only while its clip is on Background.

**D8. A mouth as the model allows.** Shape keys for open and round when the model has them; else a jaw bone; else the model's talk clip, or a nod, while it speaks. The sample robot has no mouth, so it nods.

*Built in TASK-121,* in that order. The jaw or head is turned on a track above the clips and combined with them. Only the nod has been built in Blender (the robot has no mouth): shape keys, a jaw and a talk clip are tested as data, and which way a jaw opens is a guess until a model with one is tried.

**D9. A draft, a report, then the final.** A draft is 640 px on the longer side at 4 samples: a 5-second shot in under 30 s, three frames in under 10 s. The final is the edit's size at `SCENE3D_SAMPLES`. The report needs no render: the app itself works out where everything is and when (marks into places, walks into straight lines at a pace, facings into turns, the framing into where the camera stands), and Blender only carries that out. So `scene3d.shot_report` is arithmetic, answered at once: for each character at the shot's start, middle and end, its box in the frame and how much of it is inside, its walks with their times, who is hidden behind whom and who walks through whom. The app turns the numbers into warnings, by the health check's rule: the checks are Python's, the judgement is Claude's. *Changed in TASK-116:* the plan had the builder write the report after building the scene; with the arithmetic in the app it costs nothing, is tested without Blender, and a test with the real Blender compares the two (they agree to half a percent of the frame).

**D10. Renders have a queue of their own, and a Stop.** The app's one worker runs every job of every video in turn, and no job can be stopped. A render is a `Job` on a second queue with its own worker (one render at a time: the graphics card is the limit). It does not make its video busy for other jobs. `POST /api/jobs/<id>/stop` ends Blender and keeps what is finished. A render is made frame by frame as pictures, each written under another name and renamed when whole (the app's convention), all in one run of Blender so its start is paid once; the app asks only for the frames it does not have, so a run that was stopped or failed goes on from its last finished frame. Blender is run with `Popen` and its progress read line by line, because `common.run` waits for the end and has no time limit; when no frame arrives for `SCENE3D_STALL` minutes the run is ended and the job fails saying so. FFmpeg then encodes the pictures once with `config.ENCODE` and the BT.709 tags of the scene renderer; with `SCENE3D_STEP` 2 it shows each rendered frame twice. *Changed in TASK-116:* frames, not parts of 60 frames: a stop loses one frame at most, and Blender's own video writer and its settings take no part.

**D11. A shot is rendered once.** Its key is the sha256 of `[the builder script's contents, the plan as worked out (the set's pieces, each character's places, turns, clips and expressions, the camera's places), each model file's contents, the frames, the size, samples and step, Blender's version to the minor]`, and its files are in a folder named by the key (`editor/cache/scenes3d/<key>/` from TASK-118). A shot whose clip is there is not rendered. The frames are removed once the clip is made, and the frames of a stopped render go when its scene is rendered as something else. *Changed in TASK-116:* the builder's own contents stand in for a version number, so a changed builder renders anew without anyone remembering to raise a number.

**D12. Time is the price.** A render's estimate is its frames times the seconds a frame of this computer's recorded renders at that size and samples (as `claude_cost()` averages recorded calls); until one is recorded, 1 s a frame at 1080p and 16 samples, scaled by pixels and samples. Each render is recorded in `costs.json` as "This computer", $0, with its frames and seconds, as local Kokoro records its characters. The estimate's item says minutes, and the card follows question 2.

**D13. Tests.** Most tests replace the run of Blender with a fake that writes a small clip with FFmpeg and a report, so the suite needs no Blender. A `needs_blender` marker (like `needs_ffmpeg`) skips the few that run the real one, at 320×180 for a dozen frames. Claude is `FakeAnthropic`, as in `tests/test_assistant.py`. No test makes a paid call.

**Notes from the test before this plan** (its script was a throwaway outside the repository; TASK-116 writes the builder):

- EEVEE is `BLENDER_EEVEE_NEXT` in Blender 4.2 to 4.5 and `BLENDER_EEVEE` from 5.0.
- The glTF importer (`bpy.ops.import_scene.gltf`) is on with `--factory-startup`. It brings each clip as an action stashed on a muted NLA track, and adds an object named `Icosphere` (its shape for showing bones) that must be hidden from the render.
- The robot's clips were made at 24 frames a second, so an NLA strip is scaled by 30/24. From Blender 4.4 an action has slots, and a new strip may need its `action_slot` set from `action_suitable_slots`.
- Blender writes H.264 itself in the background, and `gpu.platform` names the card it rendered on.
- The clips do not move the character across the ground; the builder moves it, and its speed must match the walk or the feet slide (TASK-122). *Done in TASK-122:* the pace is read from the clip's feet when a model is added.

## The shot's data

What `scene3d` takes, and what a storyboard beat's `scene3d` holds with its stage:

```json
{"name": "Pip arrives",
 "stage": {"kit": "park", "seed": 3, "items": [{"kind": "bench", "at": ["right", "back"]}]},
 "cast": [{"name": "Pip", "model": "m1a2b3", "colour": "#ff6b14", "at": ["off_left", "front"]},
          {"name": "Mo", "model": "m1a2b3", "colour": "#3380ff", "at": ["right", "middle"]}],
 "seconds": 5,
 "camera": {"frame": "wide", "on": ["Pip", "Mo"], "angle": "front", "move": "push_in"},
 "acts": [{"who": "Mo", "at": 0, "clip": "Dance"},
          {"who": "Pip", "at": 0, "to": ["left", "front"]},
          {"who": "Pip", "at": 3, "clip": "Wave", "faces": "camera"},
          {"who": "Mo", "at": 2.8, "feels": "Surprised", "for": 1.2},
          {"who": "Mo", "at": 3.4, "clip": "ThumbsUp"}],
 "look": "soft"}
```

- **Limits:** up to 6 characters (a storyboard beat's limit), 1 to 20 seconds (a 20-second shot is about 9 minutes of rendering), up to 24 acts and 40 items. A value out of bounds is refused with what is wrong, never cut short.
- **Sets in the first release:** the kits `park`, `beach`, `snow`, `room` and `plain` (a floor and a backdrop in two colours), each built from basic shapes with a `seed` and a `palette`, and the items tree, bush, rock, cloud, house, fence, bench and lamp at marks. More come with TASK-123.
- **Refused before anything is rendered:** an unknown model, clip, expression, mark, kit or item; two characters starting on one mark; an act after the shot's end; a character named twice.
- **More sets and looks (TASK-123):** the kits `forest`, `desert`, `street` and `space`; the items cactus, flowers, table, chair, sign, car and mountain; `"time": "sunset"` or `"night"` in the stage; `"backdrop": "<a picture's asset id>"` in the stage, for a still picture of the edit that stands behind it; and `"look": "toon"`.
- **A character built from shapes (TASK-124):** the Assistant writes a character as parts, each a few basic shapes about a joint, and the app makes it a 3D character with its own clips (see TASK-124 below). It is cast like any other.
- **A character from a picture (TASK-125):** a picture of the edit goes to fal.ai's picture-to-3D model, behind its price, and the answer joins the edit as a 3D character (see TASK-125 below). It is the one paid thing in 3D.
- **No place (TASK-126):** `"kit": "none"` in the stage makes the shot a layer: only its cast and the items placed, on nothing, in frames that are clear around them. Its clip goes on Characters, over what the edit has on Background (see TASK-126 below). A `backdrop` is refused with it.
- **A thing in a hand (TASK-122):** a cast member may hold one small thing for the whole shot: `"holds": {"thing": "balloon", "hand": "left", "colour": "#e23c3c"}`. The things are ball, balloon, flower, flag and cup; the hand is left or right (right when not said). It is refused when the model has no such hand.

## Tools

| Tool | Kind | What it does |
| --- | --- | --- |
| `library_items`, `editor_summary` (more in each) | read | list the 3D characters with their clips and expressions (and how each shows that it speaks: a mouth, a jaw, its talk clip or a nod); list the 3D scenes with their state (data only, rendered, stale and why) |
| `scene3d(project, asset, name, stage, cast, seconds, camera, acts, look)` | edit | saves a shot's data, new or by its id, runs the builder's report and answers with its warnings; free, with Undo; nothing is rendered |
| `look_at_scene3d(project, asset, seconds)` | read | up to 3 draft frames of a shot at 400 px, as `look_at_edit` shows frames; allowed by `ASSISTANT_LOOK` |
| `run_action editor_scene3d` (`asset`, `place_at`, `quality`) | job | the estimate in minutes, a card when it is long, the render, and the clip placed on Background |
| `storyboard` (`stages`, and a beat's `scene3d`) | edit | a beat as a 3D shot, its set shared by key; the shots written with the layout as one change; `to_make` lists a beat's lines, then its render with `place_at` |

## Settings

| Setting | Kind | Default | Meaning |
| --- | --- | --- | --- |
| `SCENES_3D` | bool | `false` | `true` shows 3D scenes and 3D characters in the Editor and gives the Assistant its 3D tools |
| `BLENDER_PATH` | program | empty | where Blender is (its program, or Blender.app on a Mac), and the only place looked in when set; empty looks on the PATH and in the usual places |
| `SCENE3D_SAMPLES` | float | 16 | passes per frame of a final render, 4 to 64 (TASK-116) |
| `SCENE3D_LEVEL` | choice | `standard` | a final render's level: `standard` has the passes above, `high` has 32, never fewer (TASK-142) |
| `SCENE3D_FINISH` | choice | `classic` | the soft look's finish: `classic`, `soft`, `rich` or `deep`; a soft scene rendered before a change is out of date (TASK-142) |
| `SCENE3D_STEP` | float | 1 | 1 renders every frame; 2 every second frame, shown twice (TASK-116) |
| `SCENE3D_LOOK` | choice | `soft` | the look of a shot that names none (with TASK-123, when there is a second look) |
| `SCENE3D_CARD_MINUTES` | float | 2 | a render estimated longer waits for Confirm, 0 to 120; 0 makes every render wait (TASK-118) |
| `SCENE3D_STALL` | float | 5 | minutes without a new frame before a render is ended, 1 to 60 (TASK-116) |
| `AI_MODEL3D_MODEL` | text | `meshy/v7.1/image-to-3d` | the fal.ai model that makes a 3D character from a picture (TASK-125); in Settings → AI-generated visuals |
| `AI_MODEL3D_COST` | float | 1.40 | what one such character costs in USD, shown before it is made (TASK-125) |

Settings gets a **3D scenes** section (`#/settings/scenes3d`) with Blender's status (the version found, or what to install and from where; 4.5 LTS on an Intel Mac), and Settings → Setup gets a Blender row beside FFmpeg's.

## Tasks

### TASK-115: Blender found, checked and set (3 points)

- [x] `videogen/scene3d.py`: finding Blender and reading its version (D1), `blender_status()`; `SCENES_3D` and `BLENDER_PATH` in `config.configure`, `.env.example` and `SETTINGS`; nothing added to `settings_problems()`.
- [x] `webui.py`: a `blender` need in `NEEDS` with its sentence ("Install Blender 4.2 or later (4.5 LTS on an Intel Mac), or say where it is in Settings → 3D scenes."); `api_status`; a `failure_hint` for a Blender failure. `app.js`: the 3D scenes section and the Setup row.
- [x] `videogen/smoke.py`: "Blender renders one frame", free, blocked while Blender is missing.
- [x] README: installing Blender, with the Intel Mac's version.
- [x] Tests: the status with a stand-in program that prints a version, with none, and with one too old; a job that needs Blender refused with the fix while other jobs start; a Settings save that passes with Blender missing; the smoke plan listing the check.

Verification: `python pipeline.py --smoke --only blender --yes` renders a frame on the creator's Mac. **Done on 2026-12-16** (Blender 4.5.18 LTS, 3.4 s, on the Radeon Pro 560X); what was built, and what differs, is in [BACKLOG.md](BACKLOG.md), TASK-115.

### TASK-116: The shot's data and the builder (8 points)

The spike: it settles whether the builder's shots look right and render in the measured time.

- [x] `scene3d.py`: the pydantic models of a shot (stage, cast, camera, acts) and their refusals.
- [x] `videogen/blender/build_scene.py`: the kits and items; marks for both canvases (D3); a model imported, scaled to its height and coloured; clips on NLA strips, looped or once; a walk to a mark; `faces`; `feels`; the camera's framing and moves (D4); the soft look; draft and final; frames (D10). The report is the app's arithmetic (D9).
- [x] Running Blender (D10): progress lines, the stall limit, Stop, frames encoded, the key (D11), the render recorded (D12).
- [x] The sample robot in `videogen/blender/assets/` (not a folder named `models`, which `.gitignore` leaves out).
- [x] Tests: each refusal; the fake run from data to clip; an unchanged shot not rendered again; a stopped run going on from its last frame. With Blender: 12 frames at 320×180 give a clip of 12 frames and a report with both characters inside the frame, in 16:9 and in 9:16.

Verification, and the spike's exit: the test's two-robot 5-second shot renders at 1080p in under 3 minutes and its draft in under 30 s on the creator's Mac (measured before the plan: 131 s, and about 20 s); the creator watches the clip.

### TASK-117: 3D characters in the edit and the library (5 points)

- [x] `editor.py`: the asset kind `model` (never on a track; a voice and lines of its own, through `CHARACTER_KINDS`).
- [x] Import of a `.glb` (up to 50 MB) as an `editor_model` job: Blender inspects it (D5) and renders its portrait, a transparent picture that is its thumbnail. A model without clips is kept and said to stand still (as an item of a set: TASK-123).
- [x] The licence, asked at import: my own, free without credit (CC0), or free with credit (with the credit's line). It is kept in the asset's provenance. (A credit joins the description through the 3D scene that shows the character: TASK-118.)
- [x] The bin: 3D characters with their clips listed, a voice chosen as for any character, and **Add the sample robot**. The library: a `model` kind saved, added to another video as its own copy, and removed.
- [x] Tests: the schema's rules; an import with the inspection faked; the library round trip (a credit in a description: TASK-118). With Blender: the robot's 14 clips and 3 expressions are read.

Verification: in a browser, the robot is dropped in, shows its clips, is given a voice, saved to the library and added to a second video. **Done on 2026-12-16** in a headless browser (the sample robot; [BACKLOG.md](BACKLOG.md), TASK-117).

### TASK-118: The render job, and a 3D scene in the edit (5 points)

- [x] `webui.py`: the second queue and its worker; a render that does not make its video busy; `POST /api/jobs/<id>/stop`; a render cut off by a restart goes on from its frames when started again (D10). A stopped job ends as `stopped`, which is not a failure; one still waiting its turn never starts.
- [x] The `editor_scene3d` job: the shot rendered, the clip added as a video asset with its data kept, or made again in place (D6), with the credits of its cast's models in its provenance; the estimate in minutes and the card rule (D12) in the Editor's own Confirm too. *Changed in TASK-118:* the lines are read in TASK-121, where a mouth first uses them: until then a line changes nothing in the picture, and a scene made stale by one would be rendered again for nothing. A new scene's clip is placed at a time by the Assistant's tool (`place_at`, TASK-119); in the Editor it is in Project media and is placed with **+**.
- [x] The Inspector for a 3D scene's clip: what it is, how long it took, why it is stale, **Draft**, **Render again**, **Stop**, and **Ask Assistant**.
- [x] Tests: a render running while a narration job of the same video starts; Stop, then going on; rendered again in place with its clip on the timeline kept; the estimate from recorded renders; a stale scene named with its reason.

Verification: on the creator's Mac a 10-second shot is rendered, stopped halfway, started again and finishes without rendering the first half twice.

### TASK-119: Assistant: a shot written, looked at and rendered (5 points)

- [x] `scene3d`, `look_at_scene3d` and `run_action editor_scene3d` with `place_at` (the table above; `scene3d.save_scene3d`, `scene3d_state` and the job are there since TASK-118); `library_items` and `editor_summary` extended.
- [x] The system prompt: when to make a shot in 3D (the creator asks for 3D), marks and framings, look at the draft before rendering and fix what the report warns of, say a render's time before it, and never render again a shot that did not change.
- [x] Tests with `FakeAnthropic`: a shot saved and undone; each refusal answered with what is wrong; the look's request carrying the frames; a long render stopping at its card and a short one starting at once; the result placed at its time.

Verification: a browser walkthrough against the fake Claude endpoint writes a shot, shows its draft frames and its card; **Not now** only. Done: see BACKLOG.md.

*Changed in TASK-119:* the tools and their instructions are sent only while `SCENES_3D` is on. A render's stage is "Rendering" with its step and total, so a turn that waits logs it once. The Editor's page follows a render it did not start. Found on the creator's Mac, which sleeps after a minute without input: Blender's runs keep the Mac and its display awake (`scene3d.keep_awake`; the same draft took 177 s with the display asleep and 34 s awake), and a render's seconds are counted without the time the computer slept (D12).

### TASK-120: Storyboards with 3D beats (5 points)

- [x] `storyboard`: `stages` shared by key, and a beat's `scene3d` (its stage, cast, camera and acts) in place of a background and 2D characters; a line's speaker may be a 3D character, voiced in its own voice; a character that ends one beat on a mark and starts the next on another is warned about.
- [x] `to_make`: after each beat's narration steps, its render step with `place_at`; the plan card says each render's minutes and the total.
- [x] Tests: a storyboard of 2D and 3D beats laid out as one change with one Undo; the plan's order; each result placed at its beat with the services and Blender faked; a 3D beat refused while 3D scenes are off, with the reason.

Verification: a walkthrough lays out a three-beat 3D cartoon on a copy and shows its plan; **Not now** only. Then the creator runs one for real. **Done on 2026-12-17** in a headless browser against a local stand-in for Claude ([BACKLOG.md](BACKLOG.md), TASK-120); the creator's own run is still to come.

*Changed in TASK-120:* a jump is warned about only between two beats in a row on the same set (another set is another place). A 3D beat takes no transition (one is set in the Editor on its clip). One 3D character cast under two names has one voice (D5), which the result says. The walkthrough found that Blender could not lay clips of most lengths one after another; `build_scene.py` now cuts a short strip from its clip and repeats a long one a hair short.

### TASK-121: Speech and feelings (5 points)

- [x] The lines read when a render starts (D7; moved here from TASK-118); the mouth (D8) from each line's letters; expressions by `feels`; the shot's length from its lines (D7).
- [x] A scene made stale by a changed line: named by `editor_summary`, the Inspector and the Assistant's health check, with **Render again** as its fix.
- [x] Tests: the letters reaching the builder's data frame by frame; another character's line moving no mouth; a line voiced again making its scene stale and no other; a shot lengthened to its last line.

Verification: the creator watches a two-character 3D conversation with sound in the Editor's preview and in an export.

*Done on 2026-12-17 as far as is free:* two robots' lines (the Mac's `say` in place of the paid voice) rendered by the real Blender and exported with sound; each head nods over its own line and no other. The creator's own watch, with a real voice, is still to come ([BACKLOG.md](BACKLOG.md), TASK-121).

### TASK-122: Acting (5 points)

The first of the later tasks, detailed when it was reached.

- [x] A walk at the pace of its clip's steps. The pace is read from the feet when a model is added (`inspect_model.py`). A walk with less time plays its clip faster, and one with more time slower, between half and twice; a hurry past 1.6 times is said, and past the limits the warning says the feet slide.
- [x] A clip eases into the next over 0.2 seconds, and a gap after a clip keeps its last pose: sat down, a character stays sat.
- [x] A turn takes as long as its angle (0.3 seconds a quarter turn), and starts and ends gently.
- [x] Sitting down and getting up: the roles `sit` and `stand`, read from the clips' names, and a warning when a sitting character walks or plays another clip without getting up first.
- [x] A thing held in a hand: `holds` on a cast member. The hands are read when a model is added.
- [x] Tests: the arithmetic of paces, rates, eases, kept poses and turns; with the real Blender, a foot on the ground that stays where it is on average, a sit that stays sat, a wave that comes in gently and a thing that stays in the hand.

Verification: a shot with a walk, a wave, a sit and a held thing is rendered by the app and looked at.

*Done on 2026-12-17:* that shot was rendered as a draft through the app's own job and its frames looked at; nobody watched it play. Two older faults were found and fixed on the way: a sit that did not stay sat, and an arm held straight out before and after every wave ([BACKLOG.md](BACKLOG.md), TASK-122).

### TASK-123: Sets and looks (5 points)

- [x] More kits: forest, desert, street (a road and a row of houses) and space. The five older kits lay out as before for every seed.
- [x] More items at marks: cactus, flowers, table, chair, sign, car and mountain.
- [x] The time of day (`stage.time`): day, sunset or night. It sets the sun, the sky's colour and, at night, the stars.
- [x] A picture of the edit as a backdrop (`stage.backdrop`): it stands behind the stage in place of the kit's scenery and fills the view at every moment of the shot, in its own shape.
- [x] A toon look (`look: "toon"`): every surface in two flat tones of its own colour, with a dark line around each shape. It renders as fast as the soft look.
- [x] Tests: the sets and the light as arithmetic; no edge of a backdrop inside the frame for nine cameras; the app's flow with a stand-in Blender; with the real Blender, the sky's colour by time of day, a backdrop seen as it is, the toon look's flat ground and its lines.

Verification: every kit, time of day and look is rendered and looked at, and a shot with a backdrop.

*Done on 2026-12-17:* 37 frames of sets were rendered and looked at as pictures, and two shots were rendered as drafts through the app's own job; nobody watched one play. Blender's own line drawing (Freestyle) was tried first and left out: it took most of a second more for every frame, whatever its size, which makes a draft eight times as slow ([BACKLOG.md](BACKLOG.md), TASK-123).

### TASK-124: Characters Claude builds in 3D (8 points)

- [x] A character as data: a body, a head, and one arm, hand, leg and foot, each a few basic shapes (ball, box, tube, cone) with a colour, a place, a size and a turn. The app makes each limb for both sides.
- [x] Joints: each part turns about its joint (the neck, a shoulder, a wrist, a hip, an ankle). A joint that is not given is the middle of the part's top (a head: of its bottom). The app lays a skeleton from joint to joint.
- [x] Clips made by the app: Idle, Walking, Talk, Yes (a nod) and, with an arm, Wave. A walking foot stays where it is on the ground, so the walk has a pace of its own. Without legs the feet step; without either the character rocks.
- [x] A mouth: a shape marked as the mouth opens and rounds with the character's own lines.
- [x] Blender writes the character as a `.glb` (`videogen/blender/make_model.py`), and from there it is a 3D character like any other: read back, given a picture, cast, voiced, saved to the library. It stands as tall as it was built.
- [x] The Assistant's `build_character`, an edit with Undo, which answers with the character's clips and its picture. The instructions say when to build one.
- [x] It is AI-generated: the character says so, and so does a shot that casts it.
- [x] Tests: the data's refusals; the skeleton, both sides and the walk as arithmetic; the app's flow with a stand-in Blender; with the real Blender, one built, read back, walked, waved, spoken and holding a thing.

Verification: a character is built through the Assistant's tool, and a shot with it is rendered and looked at.

*Done on 2026-12-17:* two characters were built through the Assistant's own tool (7 to 8 s each) and a shot with both was rendered as a draft through the app's job; its frames were looked at, and nobody watched it play. The real Claude has not written a character yet. Left out: knees and elbows, four legs, a limb that differs from its mirror, clips beyond the five, and changing a character in place ([BACKLOG.md](BACKLOG.md), TASK-124).

### TASK-125: A character from a picture with AI (5 points)

- [x] A picture of the edit (a character alone, whole, facing the viewer) is sent to fal.ai's picture-to-3D model, and its answer joins Project media as a 3D character. The model and its price are settings: `AI_MODEL3D_MODEL` (Meshy 7.1, the one that gives a skeleton) and `AI_MODEL3D_COST` (1.40 USD: 1.20 with textures and 0.20 for the skeleton).
- [x] Each model family is asked in its own words: Meshy for a picture, an A-pose and a skeleton; Hunyuan3D by its own name for the picture; any other for a picture.
- [x] A skeleton where the service gives one. Meshy answers with the character and, in files of their own, the same character walking and running; Blender joins them into one `.glb` with the clips Walking and Running (`videogen/blender/join_clips.py`). A model without a skeleton stands, and slides when it moves.
- [x] The Editor: **From a picture, with AI** in Add a 3D character, with the picture, the name, the provider, the model and the price on the Confirm button.
- [x] The Assistant: `run_action editor_model_ai` on a card with its price, in a plan too. The outcome says the character's id and its clips.
- [x] It is AI-generated: the character says so, and so does a shot that casts it. The spend is recorded.
- [x] What was paid for is not lost: when a step after fal.ai's answer fails, the downloaded files stay in the video's folder and the error says where.
- [x] Tests: what each family is asked and what is read from its answer; the job with stand-ins for fal.ai and Blender; the Assistant's card; the settings; with the real Blender, two files joined into one character.

Verification: it is paid, so a real character needs the creator's word. Everything else is tried without it. The creator confirmed one on 2026-12-17.

*Done on 2026-12-17, first without a real request, then with one (1.40 USD, confirmed by the creator):* the request and the reading of the answer follow fal.ai's published description of each model, and the real answer matched it. A drawn cartoon character came back in 3 minutes as a rounded 3D character with a skeleton, a walk and a run; its head and hands were found, its walk steps on the spot, and it walks, runs and turns in a shot (frames looked at, not watched). It has no clip to stand about in, so it stands in the pose it stopped in. Two defects showed and are fixed: a render that failed for a character that stops between two clips, and a joined file that held its first clip twice ([BACKLOG.md](BACKLOG.md), TASK-125).

### TASK-126: 3D characters over 2D backgrounds (8 points)

- [x] A shot with no place (`"kit": "none"`) is a layer: no ground, no scenery and no sky are drawn, and Blender renders its frames with a clear background. The kit's light still falls on the cast.
- [x] A soft dark patch lies under each character, where its shadow would fall, and goes where the character goes. (The renderer has no ground that takes a shadow and nothing else, and without a patch a character floats over the picture behind it.)
- [x] The clip keeps its transparency: VP9 in a `.webm`, and the asset says `alpha`. A video added to the edit that has such transparency is recognised too.
- [x] The export draws it over what is under it: the compositor reads the clip's transparency.
- [x] The preview draws it too: it plays the `.webm` itself (no small H.264 copy, which would lose what is clear). Chrome, Brave, Edge and Firefox show it; Safari shows black where it is clear.
- [x] It goes on **Characters** at the size of the canvas, as its camera framed it: from the bin, by the Assistant's `place_at`, and by a storyboard. A scene on Background that becomes a layer is moved there when it is rendered again.
- [x] The Assistant: the kit in `scene3d` and in a storyboard's `stages`; a layer beat keeps its `background`, `transition` and `camera`, in place of its `characters` only; cards and outcomes say Characters; a look says that white is where the layer is clear.
- [x] Tests: the plan of a layer; the frames to the export with a stand-in Blender and the real FFmpeg; the Assistant's look, render and placing; a storyboard beat; with the real Blender, one layer rendered and its pixels read.

Verification: a layer is rendered with the real Blender, placed over a picture in the Editor in a browser, the preview's pixels are read, and the edit is exported and looked at.

*Done on 2026-12-17:* a three-second layer (the robot walks in and waves) was rendered as a draft through the app's job (14 s), added from the bin over a drawn meadow in headless Chromium, and the preview showed the meadow around the robot; the export was looked at as frames, and nobody watched it play. Left out: a shade under the set's items (a bench on a layer has none), a layer beside 2D characters in one storyboard beat, and Safari's preview ([BACKLOG.md](BACKLOG.md), TASK-126).

### TASK-127: A scene opened in Blender (3 points)

- [x] A scene has a Blender file of its own, beside its data (`editor/scenes3d/<id>.blend`): the shot as the app builds it, at the edit's size, with its pictures inside the file. Writing it renders nothing and takes some seconds.
- [x] **Open in Blender**, in the scene's Inspector, writes the file when there is none and opens it in Blender's own window, with the creator's own Blender set-up. The app does not wait: the creator works there, saves, and comes back.
- [x] A scene with a file is rendered **from the file**, as the creator left it: Blender opens the file in place of building the shot. The app sets only the frames' size, the passes over each and how a frame is written; the rest is the file's own. Draft and final both.
- [x] The scene says what it shows: "from its Blender file"; out of date when the file was changed after the render, or is gone. A render from the scene's data is still there (untick **Render from the Blender file**).
- [x] **Write it again** replaces the file with the shot as its data is now, after asking: what was changed by hand is lost.
- [x] The Assistant is told: `editor_summary` says a scene has a Blender file, whether it was changed by hand and whether its data is newer; `run_action editor_scene3d` takes `options.source: blend`; its health check renders such a scene from its file; it is told to ask before it changes or renders such a shot from its data. It cannot open Blender.
- [x] Tests: the whole flow with a stand-in Blender; the Assistant's part; with the real Blender, a file written, changed there and rendered from.

Verification: a file is written and opened in Blender's window, changed there, and rendered from through the app.

*Done on 2026-12-17:* with the real Blender a file was written (5 s, 0.4 MB), a render from it matched a render from the shot's data pixel for pixel, and a ball added to the file showed in the next render, through the app's job and in the Editor's preview. Blender's window was opened on a scene's file by the app's own command, in a small window that took no focus and closed itself; nobody has changed a shot there by hand yet. Left out: a longer or shorter shot made in Blender (the clip keeps the shot's length), lines voiced after the file was written (its mouths show the lines as they were), and writing the file as a background job ([BACKLOG.md](BACKLOG.md), TASK-127).

### TASK-128: 3D in the scene workflow (3 points)

- [x] A scene of the script keeps a 3D shot (`scene3d`, beside its chart and its drawing): the Editor's shot data. It is checked when the script is saved, and a shot that did not change is kept as it is.
- [x] Its cast is the library's 3D characters, by their library ids, and the built-in robot (`robot`): such a video has no edit to keep characters in. It needs a place (a layer and a backdrop picture belong to an edit), and nobody speaks in it: the scene's narration is its sound.
- [x] The job `use_scene3d` (free) renders it with Blender in the video's size and makes its clip the scene's main visual, or an extra shot. It runs in the video's own queue, counts its frames, can be stopped, and goes on from the frames it has. A clip shorter than its scene plays again, as any clip does.
- [x] Its estimate says the time as a 3D scene's does, and a render longer than `SCENE3D_CARD_MINUTES` is asked first: by the page's question, and by the Assistant's card.
- [x] The Visuals tab: a scene with a 3D shot has a row under Scene settings (its name and length, **Use 3D shot as visual** or **Render 3D shot again**, **Remove 3D shot**); the bar at the top has **Stop** while it renders.
- [x] The Assistant: `set_scene3d` writes a scene's shot (answered with what it will show, how it fills its scene and how long its render takes), `look_at_scene3d` takes a scene's number, `run_action use_scene3d` renders it, a plan's step says its time, `project_brief` names it.
- [x] The clip says where it is from ("3D shot · rendered on this computer with Blender"), carries its characters' credits, and marks the video as showing AI media when a character in it was built by Claude or made with AI.
- [x] Tests: the flow with a stand-in Blender (script, estimate, job, extra shot, stop and go on, a library character, an AI-made one, one that left the library), the Assistant's part with a fake Claude, and one scene's shot rendered with the real Blender.

Verification: a scene's 3D shot is written, rendered from the Visuals tab and shown as the scene's visual.

*Done on 2026-12-17:* a video from a typed script got a two-second shot on its second scene (the robot waves in the park at sunset, toon look). From the Visuals tab in a browser, with the real Blender: the page asked first with the render's time, the bar counted the frames, Stop kept 7 of 60, the next render made the other 53 in 57 s, and the scene's card then played the clip at 1920×1080. Left out: writing a shot by hand on the Visuals tab (the Assistant writes it), mouths that move with the narration, and a queue of its own for the render ([BACKLOG.md](BACKLOG.md), TASK-128).

### TASK-129: Windows and WSL (3 points)

The app has run in WSL (Linux inside Windows) with a Windows browser. Blender for Windows is the one such a creator has; a Linux Blender inside WSL needs its own graphics set-up. WSL can start a Windows program, but that program reads Windows' paths, not Linux's.

- [x] In WSL, Blender is looked for as on Linux first (`blender` on the PATH, the usual places), then Windows' own: `/mnt/c/Program Files/Blender Foundation/Blender*/blender.exe`, the newest version's folder first.
- [x] `BLENDER_PATH` may be written as Windows writes it (`C:\Program Files\...\blender.exe`, copied from the Explorer) or as WSL does (`/mnt/c/...`).
- [x] Windows' Blender is given every path as Windows reads it (`scene3d.for_blender`): the script it runs, each file it is told about, and each path inside a job (the models, a backdrop picture, the frames to write, a scene's Blender file). WSL's own `wslpath -w` translates; a file that is not there yet (a frame) is translated by its folder. The plan itself keeps this computer's paths, so a shot's render key does not change. Any other Blender gets its paths as before.
- [x] Open in Blender starts Windows' Blender on the scene's file, with its path translated.
- [x] Windows' Blender keeps Windows and its display awake while it renders (as `caffeinate` does on a Mac).
- [x] Settings → 3D scenes says, in WSL, that Blender for Windows is enough and where it is looked for.
- [x] Tests with a stand-in for WSL, its `wslpath` and a `blender.exe`: found, a Windows path understood, a job's paths translated and nothing else in it, the program started with translated paths, a shot rendered through it and its frames found.
- [ ] Tried on a Windows computer with WSL. Not done: this was written on a Mac.

Verification: on a Windows computer with WSL, `python pipeline.py --smoke --only blender --yes` renders a frame with Windows' Blender, and a draft of a 3D scene renders from the Editor.

*Written on 2026-12-17, not tried where it is meant to run.* The tests pass with a stand-in for WSL, and every 3D test passes on the Mac as before (its Blender gets the same paths as before). What is not known until it runs on Windows: whether Blender reads and writes WSL's files through `\\wsl.localhost` at a usable speed, whether Stop ends Windows' Blender (the app ends the program it started, which in WSL is a go-between), and whether Blender's window opens from the app (Open in Blender). A project kept on a Windows drive (`/mnt/c/...`) gives Blender plain `C:\` paths ([BACKLOG.md](BACKLOG.md), TASK-129).

### TASK-131: A camera that goes around, rises, and has a shallow focus (3 points)

Asked for by the creator on 2026-12-17. A camera could push in, pull back, slide across and follow; it could not go around a character or rise over one, and nothing in a frame was softer than the rest.

- [x] `scene3d.py`: the moves `orbit_left`, `orbit_right` (40 degrees around what is framed, level, at one distance), `crane_up` and `crane_down` (22 degrees up over it, or down to it), in `camera_keys`. Neither goes further round or higher than the still angles (28 degrees each way), for which the sets are built. The camera stands far enough for what it frames to be inside the frame all the way.
- [x] `scene3d.py`: `camera.focus` (deep or shallow). With shallow, the plan's camera has an `fstop`: the widest opening that keeps every corner of what is framed sharp at every moment (`SHARP`), and never blurs what is far behind by more than `SOFT` (`soft`, a thin lens's rule).
- [x] `build_scene.py`: the camera's depth of field from the plan's `fstop`, sharp on the point the camera looks at.
- [x] `assistant.py`: the `scene3d` tool's `camera` says the four moves in words and has `focus`.
- [x] Tests: the moves and the opening as arithmetic in both layouts; with the real Blender, an orbit whose boxes agree with the arithmetic, and a striped picture that blurs behind a character whose face does not change.

Verification: a draft of a close shot with `"move": "orbit_right", "focus": "shallow"` shows the character sharp from three places around it, and its set soft behind it.

*Done on 2026-12-17.* The frames were looked at (drafts of each move in four sets, and full-size frames deep beside shallow); nobody watched a move play, and the Assistant was not asked for one with the real Claude. Details in [BACKLOG.md](BACKLOG.md), TASK-131.

## What the first release does not do

- Claude does not write Blender code. (A thing it builds, TASK-139, is data: shapes the app's own script makes.) The app opens Blender's window only when the creator asks for it (Open in Blender, TASK-127).
- There is no 3D editor in the browser: a shot is changed by asking the Assistant, or by rendering it again from the Inspector.
- A 3D character stays inside its 3D shot. (Since TASK-126 a shot with no place is a layer over a 2D background; a 3D character still does not act beside a drawn one as one cast.)
- Models are `.glb` only; no FBX and no `.blend`.
- No realistic renderer (Cycles), no rendering on another computer, no physics, hair, cloth or particles.
- (3D in the scene workflow came later, with TASK-128; Windows' Blender from WSL with TASK-129, which is not yet tried on Windows.)

## Risks

- *A render takes too long, or the computer slows itself down.* Drafts first; every estimate comes from this computer's own renders; parts make a stopped render cheap to go on with; `SCENE3D_STEP` halves the time.
- *Blender 4.5 LTS is the last for this Mac* and is supported to about mid-2027. The builder is written for 4.5 and 5.x, so a newer computer needs no change.
- *Models differ.* One may have no walk, no mouth or oddly named clips. The inspection says what a model has, the Assistant is told, and a missing clip is refused before a render.
- *Claude places things badly.* Marks and framings leave little to place; the report and the draft show what went wrong in seconds, not after a long render.
- *A model's licence.* It is asked at import and kept with the asset, and credits reach the description.
- *Nothing here has run with the real Claude.* The measurements above are Blender's; the tools are designed from how the Assistant's storyboards work today.
