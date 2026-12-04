# Editor implementation plan

Last updated: 2026-12-02 · For [EDITOR_PRD.md](EDITOR_PRD.md) · Tasks TASK-028 to TASK-046 in [BACKLOG.md](BACKLOG.md)

This plan turns the Editor PRD into tasks the way the rest of the backlog works: one task, one commit on `improvements`, tests passing first, the task's section written into BACKLOG.md when it is done. The estimates use the backlog's points (1 is a small change; 8 is the size of TASK-027, the largest so far).

## Summary

| Milestone | Tasks | Points | What it proves |
| --- | --- | --- | --- |
| 1. Timeline and export | TASK-028 to TASK-036 | 43 | A prepared project and a blank one open in the editor; a character animates over a background with a sound cue; the edit reopens; both layouts export with picture, captions and sound aligned; the scene workflow's tests still pass |
| 2. AI, library and YouTube (first release with milestone 1) | TASK-037 to TASK-041 | 20 | The same drawing in a second project; a generated take after its estimate; a saved render; a private upload of a test export to the intended channel with credits and disclosure; recovery from a failed job |
| 3. Character and distribution tools (later) | TASK-042 to TASK-046 | about 26 | Rigs, poses, lip sync, templates, direct Reels posting if eligible |

The first release is milestones 1 and 2, about 63 points: roughly eight to ten working sessions at the pace of TASK-016 to TASK-027.

**Before TASK-028 starts**, the creator decides the open questions at the end of the PRD: numpy, the library folder, the test cartoon, the font, and which additions to keep. The plan below assumes yes to numpy, `library/` beside `projects/`, Geist if its licence allows, and all additions kept.

**Order.** TASK-028 (document) → TASK-029 (the spike: compositor and export) → TASK-030 (sound) → TASK-031 (import) → TASK-032 (the interface) → TASK-033 (preview) → TASK-034 (animation) → TASK-035 (captions) → TASK-036 (export job and dialog), then milestone 2 in number order. TASK-032 can start once TASK-028 exists, in parallel with TASK-029 to TASK-031, since it only needs the document and the pose vectors; everything in milestone 2 needs TASK-036.

## Design decisions

**D1. One document, frames at 30 fps, percentages for poses.** The document is JSON (schema below), validated with pydantic models in `videogen/editor.py` the way `writer.py` validates Claude's answers. Every time is an integer frame at `config.FPS`; every pose value is the design's unit (X and Y in percent of the canvas, scale in percent, rotation in degrees, opacity in percent). Seconds exist only in the interface. The canvas ratio is in the document; the export's layout can override it, since poses are relative.

**D2. The compositor is Python (numpy) fed and encoded by FFmpeg.** Each export chunk is rendered frame by frame: FFmpeg decodes the source clips to raw RGBA frames over a pipe, numpy composites the layers (cover-fit background, scaled and rotated characters with alpha, titles and captions drawn with Pillow, tint and shadow, transitions), and FFmpeg encodes the raw frames with the pipeline's encoder settings. One implementation of the frame means the browser preview has only one thing to agree with, and effects need no FFmpeg expression tricks. The cost is speed: a frame costs about 10 to 20 ms per layer plus encoding, so a 30 s three-layer short takes about a minute, and a six-minute explainer imported into the editor would take ten minutes or more. Three things keep that acceptable: chunks render in parallel (`RENDER_JOBS`, as scenes do), a chunk whose only content is one full-frame Background clip with no keyframes, effects or layers goes through FFmpeg directly (the scene renderer's path), and chunks are cached by content so a change re-renders only what it touches.

*Considered and not chosen:* an FFmpeg-only filter graph (overlay, zoompan, rotate, fade, xfade with per-frame expressions). It is faster, but keyframed opacity and rotation, drop shadows and two implementations of every effect (one in filter expressions, one in JavaScript) make preview agreement hard to keep. *Exit criterion for the spike (TASK-029):* the 30 s test timeline exports in under 2 minutes on the creator's machine with three layers at 1080p; if it does not, the fallback is FFmpeg filter graphs for Background clips and numpy only for the layers above them.

**D3. The pose function is specified by test vectors.** `videogen/compose.py` and `webui/pose.js` both implement `pose_at(clip, frame)` (keyframe interpolation and hold), `layout(pose, asset, canvas)` (the placed rectangle, in pixels, for cover-fit backgrounds, 36 %-width characters and titles) and the preset expansions. `tests/vectors/pose.json` holds inputs and expected outputs; `tests/test_compose.py` runs them in Python and `webui/tests/pose.test.mjs` runs them in Node (`node --test`). A change to either side without the other fails a test.

**D4. The browser preview is a 2D canvas and Web Audio.** `editor.js` paints the playhead's frame with `drawImage` (images decoded once; one hidden `<video>` per video asset, seeking the proxy to the frame's time) and the pose maths from `pose.js`; titles and captions are drawn with the bundled font; tint and shadow use canvas filters chosen to match the compositor. Sound is Web Audio: one decoded buffer per audio asset, a gain node per clip with the fades scheduled, the audio context's clock driving the frame counter during playback. Playback is best effort; the export is the truth, and it plays in the Export dialog when done.

**D5. Storage, revisions and concurrency.** The document lives at `editor/timeline.json` with `rev`; a save sends the `rev` it started from and gets 409 with the live document when stale. Revision files go to `editor/revisions/<rev>.json` at most every two minutes, on import, export and leaving, keeping `EDITOR_REVISIONS` plus export snapshots. Saves are not jobs (they must be fast), so they take a per-project lock in `webui.py` and never run while a job that writes the document (import, generation insert, export snapshot) is running: the API refuses with 409 as `require_idle` does.

**D6. Media stays in the project.** Everything the document references is a file under the project folder. Library items and uploads are copied into `editor/media/` with provenance; pipeline assets are referenced where they are (`assets/`, `ai/`, `audio/`, `charts/`). Proxies (`editor/proxies/`) and waveforms (`editor/waveforms/`) are derived and rebuilt when missing. AI takes are ordinary `ai/` items (`ai_items`) with extra fields, so **All my videos** in the scene picker sees them too.

**D7. The import is a snapshot.** `editor.import_scenes(project)` builds a document from `script.json`, `timeline.json`, `assets.json`, the narration files, the music track and cues, callouts and captions. It runs on request, never automatically, and **Re-import** replaces the document after a confirmation (the old one is kept as a revision). The scene workflow is never written to by the editor.

**D8. Exports are snapshots; publishing is per export.** `editor/exports/<id>/` holds `snapshot.json` (the document as rendered), `export.json` (layout, range, captions, status, chunk list, started and finished), the files and `publish.json`. `youtube.upload` is refactored into `upload_media(youtube, media, meta, status)` that both the scene uploader and the editor call, so one upload path is tested. An editor publish writes `publish.json` with status `uploading` before the call and `uploaded` or `failed` after; an exception after the upload request started leaves `unknown`, and the job refuses another attempt for that export until the creator resolves it.

**D9. The interface is its own module.** `webui/editor.js` (an ES module, imported by `app.js` with a dynamic import when the Editor tab opens), `webui/pose.js`, `webui/editor.css`. `app.js` only adds the tab, the Start screen's route, the **New animation** form and the exports list on the Video tab. `webui.py` gets the routes and jobs; the logic lives in the three modules so the CLI could reach it later (`pipeline.<name>` forwarding, `MODULES` updated).

**D10. Tests.** `tests/test_editor.py` (document, validation, revisions, 409, scriptless projects, media import, import of prepared scenes), `tests/test_compose.py` (vectors, layouts, synthetic-layer pixel checks, chunking and the cache, an FFmpeg export, the mix, captions, post text), `tests/test_library.py`, `tests/test_editor_ui.py` (routes and jobs with fakes, estimates, setup checks, publish and `unknown`). Synthetic layers are solid-colour PNGs and lavfi clips, as `tests/test_render.py` does, so a pixel at a known place has a known colour. No real fal.ai, Claude or YouTube call in any test.

## The document (schema version 1)

```json
{
  "version": 1,
  "rev": 12,
  "saved": "2026-12-02T12:00:00",
  "canvas": "9:16",
  "style": {"preset": "cartoon", "custom": ""},
  "muted": {"mus": false, "sfx": false, "nar": false},
  "assets": {
    "a1": {"kind": "image", "file": "editor/media/rover.png", "name": "Rover drawing.png", "width": 800, "height": 600,
           "alpha": true, "frames": null, "meta": "Transparent PNG · your drawing",
           "prov": {"provider": "Your file", "license": "", "credit": "", "chosen": "upload", "text": "Your drawing · original",
                    "library": "lib-7f3a", "from_project": null, "ai": null}},
    "a2": {"kind": "video", "file": "assets/scene_01.mp4", "name": "Olympus Mons", "width": 1920, "height": 1080,
           "alpha": false, "frames": 420, "audio": false, "proxy": "editor/proxies/a2.mp4", "meta": "Prepared shot · NASA",
           "prov": {"provider": "NASA", "license": "Public domain", "credit": "NASA/JPL", "chosen": "auto", "text": "NASA image library"}},
    "a3": {"kind": "audio", "file": "audio/scene_00.mp3", "name": "Narration · scene 1", "frames": 264,
           "waveform": "editor/waveforms/a3.json", "align": "audio/scene_00.json", "meta": "Narration · 0:09",
           "prov": {"provider": "ElevenLabs", "text": "ElevenLabs narration · AI voice"}},
    "a4": {"kind": "image", "file": "ai/img_0003.png", "name": "Mars landscape", "width": 1920, "height": 1080, "alpha": false,
           "meta": "AI still · Cartoon",
           "prov": {"provider": "fal.ai", "chosen": "ai", "text": "AI-generated · fal.ai · Cartoon style",
                    "ai": {"model": "fal-ai/flux-2-pro", "style": "cartoon", "prompt": "A wide Martian plain at dusk", "item": "img_0003"}}}
  },
  "clips": [
    {"id": "title1", "track": "title", "text": "Why is Mars red?", "start": 0, "len": 75,
     "x": 50, "y": 22, "scale": 100, "rot": 0, "op": 100, "kfs": [], "tint": false, "shadow": true},
    {"id": "rover", "track": "char", "asset": "a1", "name": "Rover drawing.png", "start": 30, "len": 240, "in": 0,
     "x": 50, "y": 66, "scale": 100, "rot": 0, "op": 100, "preset": "slide_in",
     "kfs": [{"f": 0, "x": -25, "y": 66, "scale": 100, "rot": 0, "op": 100},
             {"f": 20, "x": 50, "y": 66, "scale": 100, "rot": 0, "op": 100}],
     "tint": false, "shadow": false, "saved": "lib-7f3a"},
    {"id": "bg1", "track": "bg", "asset": "a4", "name": "Mars landscape", "start": 0, "len": 300, "in": 0,
     "x": 50, "y": 50, "scale": 100, "rot": 0, "op": 100,
     "kfs": [{"f": 0, "x": 50, "y": 50, "scale": 100, "rot": 0, "op": 100},
             {"f": 299, "x": 50, "y": 50, "scale": 120, "rot": 0, "op": 100}]},
    {"id": "bg2", "track": "bg", "asset": "a2", "name": "Olympus Mons", "start": 300, "len": 300, "in": 0,
     "x": 50, "y": 50, "scale": 100, "rot": 0, "op": 100, "kfs": [], "transition": {"effect": "fade", "frames": 15}},
    {"id": "cap1", "track": "cap", "link": "nar1", "text": "Mars looks red from Earth.", "start": 6, "len": 60},
    {"id": "nar1", "track": "nar", "asset": "a3", "name": "Narration · scene 1", "start": 6, "len": 264, "in": 0,
     "vol": 80, "fade_in": 0, "fade_out": 0},
    {"id": "mus1", "track": "mus", "asset": "a9", "name": "Ambient theme", "start": 0, "len": 900, "in": 0,
     "vol": 35, "fade_in": 0, "fade_out": 30}
  ]
}
```

| Field | Rules |
| --- | --- |
| `canvas` | `"9:16"` or `"16:9"`; sizes 1080×1920 and 1920×1080 |
| `assets.<id>.file` | A path inside the project folder; `frames` is `null` for images; `alpha` says whether a PNG has transparency; `prov.text` is the one line the Inspector and the publish screen show |
| `clips[].track` | `title`, `char`, `bg`, `cap`, `nar`, `sfx`, `mus`. Picture order on the canvas: `bg`, then `char`, then `title`; within a track, list order |
| `start`, `len`, `in` | Frames; `in` is the offset into the source (0 for images and titles); `start + len` ends the clip; `in + len` never exceeds the source's frames for video and audio |
| `x`, `y`, `scale`, `rot`, `op` | The design's units: percent of the canvas for the centre, percent scale, degrees, percent opacity. Present on `title`, `char` and `bg` clips only |
| `kfs` | Sorted by `f` (frames from the clip's start, unique); each a full pose. The pose at a frame: hold before the first and after the last, linear between neighbours; no keyframes means the clip's own pose |
| `preset` | The last preset applied (`slide_in`, `bounce`, `fade`, `walk`) or absent; informational |
| `tint`, `shadow` | Booleans; absent means off |
| `face`, `orient` | Booleans (TASK-064): mirrored while heading left (`face`, Characters and Background); turned to the direction of travel (`orient`, any picture) |
| `transition` | `bg` clips only: `{"effect": "fade"|"fadeblack"|"fadewhite"|"wipeleft"|"wiperight"|"slideleft"|"slideright", "frames": n}`; drawn only when the previous `bg` clip in the list ends at this clip's `start`, else ignored |
| `link` | `cap` clips: the id of a `nar` clip. A linked caption's `start` is kept relative to the clip (`offset = start - clip.start` on save); frames past the clip's end are hidden |
| `vol`, `fade_in`, `fade_out` | Audio clips: 0–100 (linear gain `vol / 100`), frames 0–60 |
| `saved` | A `char` clip saved to the library: the library id |
| `assets.<id>.kind = "rig"` | A character made of parts (milestone 3): `file` is empty, `width` and `height` size its box (laid out like a character picture), `parts` is a list drawn back to front, `poses` maps a pose name to each part's turn and move. The parts are image assets of the same document |
| `parts[]` | `id`, `asset` (an image asset), `name`, `x`, `y` (the part's centre in percent of the box), `w` (its width in percent of the box's width; the height keeps the picture's ratio), `px`, `py` (its pivot in percent of the picture), `parent` (a part id or `null`; no loops). At most 32 parts |
| `poses` | `{"<name>": {"<part id>": {"rot", "dx", "dy"}}}`: degrees about the pivot and a move in percent of the box, in the parent's frame; a part left out stays as placed. `"rest"` is reserved for every part as placed. At most 32 poses |
| `clips[].poses` | A rig's clip only (on `char`): `[{"f", "pose"}]` sorted by `f`, unique, inside the clip; `pose` is a saved pose or `rest`. Blended like keyframes: hold before the first and after the last, linear between neighbours; none means rest |
| `parts[].shapes` | A mouth (milestone 3): `{"small" \| "open" \| "round": <image asset id>}`, the part's other pictures; its own picture is the closed mouth. Absent on parts that are no mouth |
| `clips[].mouth` | A rig's clip only: `{"part": <part id>, "nar": <narration clip id> \| null}`, the part that speaks and the narration clip it follows (`null`: whatever narration is playing) |
| `muted` | Audio tracks only |

Pose to pixels (`layout`), for a canvas of `W × H` pixels and the pose `(x, y, scale, rot, op)`:

- Background (`bg`): the source is scaled to cover `W × H` (the larger of `W / w` and `H / h`), then by `scale / 100`, rotated by `rot` about its centre, centred on `(x / 100 · W, y / 100 · H)` and cropped to the canvas. A scale of 100 to 120 over the clip is the pipeline's Ken Burns zoom.
- Character (`char`): the source is scaled so its width is `0.36 · W · scale / 100`, keeping its aspect ratio, rotated, centred on `(x, y)`.
- Title: the text is set at `0.065 · min(W, H) · scale / 100` pixels in the bundled bold font with a soft shadow, rotated, centred on `(x, y)`.
- Opacity multiplies the layer's alpha. Tint applies a fixed warm sepia (the design's `sepia(1) saturate(2.2) hue-rotate(-18deg)`, reproduced as a colour matrix). Drop shadow draws the layer's alpha, blurred by `0.015 · min(W, H)` and offset down by the same, at 70 % black, under the layer.
- Captions: the current caption's text in the bold font at `0.034 · min(W, H)` on a rounded box of 85 % `#0f1012`, centred horizontally, its bottom at 93 % of `H`.

A rig (`rig_layouts`, the same in `videogen/compose.py` and `webui/pose.js`): the box is `layout("char", pose, W, H, rig.width, rig.height)`, so a rig sits where a character picture of its box's size would. Inside the box each part at rest has its centre at `(x, y)` percent of the box, its width at `w` percent of the box's width (the height from the picture's ratio) and its pivot at `(px, py)` percent of the picture. The pose at the frame (`part_pose_at`: the clip's pose keys blended like keyframes, `rest` being all zeros) turns each part by `rot` about its pivot and moves its pivot by `(dx, dy)` percent of the box; a part that follows a parent is carried along: its pivot is the parent's pivot plus the parent's turn applied to (its rest pivot + its move - the parent's rest pivot), and its angle adds to the parent's, up the whole chain. The box is then scaled, turned and placed by the clip's pose, and each part draws in list order at the clip's opacity, with its tint and shadow.

A mouth (`mouth_shape_at`, the same in both): a narration asset with word timings (`align`, the voice module's per-character file) has a mouth track, one letter per frame of the asset (`visemes`: the character spoken at the middle of the frame; a, e, i, y open; o, u, w round; m, b, p and anything unspoken closed; other letters and digits small). At a frame, a speaking rig's clip looks for the narration clip it follows, or else the first Narration clip in list order with a track, playing at that frame; the letter at `in + frame - start` into its track names the shape, closed past the track's end, closed when nothing plays or Narration is muted. The mouth part then draws the picture for that shape (its own picture when closed, or when the shape has none) in the part's own layout. The server computes the tracks (`mouth_tracks`, carried in the editor payload as `mouths`) and the compositor reads them once per chunk.

Presets (applied at the clip's current base pose `b`, replacing `kfs`; `end` is the clip's last frame):

- `slide_in`: `[(0, x: −30), (min(20, end), b)]`
- `bounce`: `[(0, y: b.y − 40), (8, b), (14, y: b.y − 14), (20, b), (24, y: b.y − 4), (28, b)]`
- `fade`: `[(0, op: 0), (min(15, end), b), (max(16, end − 15), b), (end, op: 0)]`
- `walk`: `[(0, x: 125), (end, x: −25)]` when `b.x > 50`, else `[(0, x: −25), (end, x: 125)]`; the Editor ticks `face` with it on a character or a background

## Rendering

**Chunks.** The export range is cut into chunks of `EDITOR_CHUNK_SECONDS` (default 5 s, 150 frames); the last may be shorter. A chunk's key is the SHA-256 of: the layout, the chunk's frame range, every clip that overlaps it (its fields and its asset's file signature as `_file_sig` computes it), the caption setting, the compositor version. The chunk is rendered to `editor/cache/chunks/<key>.mp4` (video only, the pipeline's encoder settings, a keyframe at frame 0) when missing; chunks are joined with the concat demuxer and `-c copy`; the sound is mixed onto the joined picture with the existing `mix_final` pattern (`-c:v copy`, AAC, `loudnorm` to −14 LUFS, `-shortest`). Chunks render in parallel with a thread pool of `render_jobs()` workers, each running its own FFmpeg decoders and encoder. Progress is chunks done over chunks wanted.

**A frame.** For frame `n` of the export: start from the canvas background (black), draw the active `bg` clips in list order (each cover-fit and posed; a clip with a `transition` whose predecessor ends at its start blends the two over the transition's frames), then the active `char` clips, then the active `title` clips, then the caption if captions are burned in. Each layer is an RGBA array placed into the canvas by its layout rectangle (Pillow handles the resize and rotation; numpy does the alpha composite). Video frames come from a per-asset FFmpeg decoder started at the chunk's first needed source frame (`-ss` to the keyframe before, then dropped frames, so a chunk never decodes more than it needs); image assets are decoded once per worker.

**The direct path.** A chunk whose content is exactly one `bg` clip with no keyframes, pose `(50, 50, 100, 0, 100)`, no effects, no transition, nothing above it and no burned captions is rendered by FFmpeg alone with the scene renderer's scale-and-crop filter. This covers most of an imported explainer's chunks.

**Sound.** One FFmpeg command: for each audio clip an input with `-ss in/fps -t len/fps`, then `volume=vol/100`, `afade=t=in:d=…` and `afade=t=out:st=…:d=…`, `adelay=start_ms|start_ms`, muted tracks left out, then `amix=inputs=N:normalize=0`, then `loudnorm` as `audio_filter` does, resampled and formatted with `AUDIO_FORMAT`. An export without audio clips gets `anullsrc` for its length.

**The pose vectors** (`tests/vectors/pose.json`): about 40 cases covering no keyframes, hold before and after, linear midpoints, duplicate frames rejected, each preset at several clip lengths, `layout` for both canvases and each track kind with scale and rotation, and cover-fit for portrait and landscape sources; `part_pose_at` (five cases) and `rig_layouts` (six: a part at rest, a turn about a pivot, a child following its parent's turn, the clip's pose on the whole rig, a move in the parent's frame, a blend midway on 16:9); `mouth_shape_at` (nine: no mouth, the letter at the offset, before and past the narration, a narration without timings skipped, following one clip while another plays and when it plays, muted).

## Interface

`app.js` adds the **Editor** tab to the project page (the sixth tab), routes `#/p/<slug>/editor` to `showEditor()`, which imports `editor.js` once and hands it the project and the mount point, and adds the **New animation** form on the Videos page and an **Exports** panel on the Video tab. `editor.js` keeps its own state (document, selection, playhead, zoom, snap, undo and redo stacks, dirty flag, save timer) and renders the Start screen or the Editor from it with the same `h()` helper (exported from `app.js` or copied into a small `dom.js`). The Editor replaces the project page's body below the app's top bar; **Scenes** in the editor's bar returns to the Script tab.

Autosave: a change marks the document dirty and starts a 1.5 s timer; the save sends `{"rev", "doc"}`; success updates `rev` and the label "Autosaved · revision N"; a 409 shows "Changed elsewhere" with **Reload** and **Overwrite**. Leaving the tab with a pending save flushes it; `beforeunload` warns while dirty.

The design's prototype logic (`docs/design/Video Editor.dc.html`, the `Component` class) is the reference for drag, trim, snap, scrub, split, keyframe editing on slider change, layer drag on the canvas and preset expansion; `editor.js` reimplements it against the document schema above, with `pose.js` for the maths.

## Tasks

Each task below lists what it delivers, what it depends on, its estimate and how it is verified. The section headings are the ones to copy into BACKLOG.md when the task is done.

### TASK-028: Editor document, revisions and scriptless projects (5)

- [ ] `videogen/editor.py`: pydantic models for the schema above; `load(project)`, `save(project, doc, rev)` with the stale-revision check, `new_document(canvas)`, `revisions(project)`, `keep_revision`, `restore(project, rev)`; `EDITOR_REVISIONS`.
- [ ] Projects of kind `animation` (`project.json`): `project_state` and `list_projects` tolerate a project without a script (stage `edit`, `exported` or `published`; no words or scenes); `POST /api/projects` with `{"kind": "animation", "title", "canvas", "channel"}` creates one.
- [ ] Media import: `add_media(project, path, name)` copies the file into `editor/media/`, checks it (Pillow for images, `media_duration` for media), fills the asset record (size, frames, alpha, provenance), makes a proxy with FFmpeg for video (`EDITOR_PROXY_HEIGHT`) and a waveform JSON for audio (one peak per frame, from a mono 8 kHz decode); `POST /api/projects/<slug>/editor/media`; SRT import to unlinked captions.
- [ ] Routes: `GET`/`PUT /api/projects/<slug>/editor` (the PUT with `rev`; 409 with the live document when stale; refused while a job runs on the project), `GET …/editor/revisions`, `POST …/editor/restore`.
- [ ] `pipeline.py` `MODULES` includes `editor`; settings `EDITOR_REVISIONS`, `EDITOR_PROXY_HEIGHT` in `config.py`, `.env.example` and `settings_problems`.

Depends on: nothing. Verification: `tests/test_editor.py` covers validation errors, save and reload, the stale save, revision keeping and restoring, a scriptless project on the Videos list, media import of an image with and without alpha, a clip with its proxy and an audio file with its waveform (FFmpeg), SRT import.

### TASK-029: Compositor spike and chunked export (8)

- [ ] `videogen/compose.py`: `pose_at`, `layout`, the presets, `tests/vectors/pose.json`; `webui/pose.js` with the same functions and `webui/tests/pose.test.mjs`.
- [ ] The frame compositor: `render_frame(doc, assets, n, size, captions)` returning an RGBA array; layers as described under Rendering (cover-fit, 36 % characters, titles with the bundled font, opacity, tint, shadow, transitions, captions).
- [ ] Decoders (`FrameSource` per asset over an FFmpeg pipe, image cache), the encoder (raw RGB frames to FFmpeg stdin with `config.ENCODE`), chunk keys, `render_chunk`, the direct path, `render_picture(project, doc, layout, range, captions, progress)` with the thread pool and the cache, `join_chunks`.
- [ ] The bundled font under `webui/fonts/` with its licence file; `load_font` in `render.py` falls back to it when `THUMB_FONT` is unset.
- [ ] A measured run: the 30 s three-layer test timeline at 1080p, time and peak memory recorded in the task's BACKLOG section. If over 2 minutes, D2's fallback is adopted before TASK-032.

Depends on: TASK-028. Verification: `tests/test_compose.py` runs the vectors; pixel tests on synthetic layers (a red 100×100 PNG at `(25, 75)` lands centred at the expected pixel on both canvases; a rotated square's corners; opacity 50 over white; the shadow below a square; a title's bounding box); chunk keys change only with the content they cover; a cached chunk is reused and a changed clip re-renders only its chunks; a real FFmpeg export of the test timeline has the right frame count and a sampled frame's colours (`needs_ffmpeg`); `node --test webui/tests` passes.

### TASK-030: The sound mix (3)

- [ ] `compose.mix(project, doc, picture, out, range, muted)` builds the FFmpeg command under Rendering (volume, fades, delay, mix, `loudnorm`), with `anullsrc` when there is nothing to mix; `export_video` = picture, join, mix, thumbnail frame.
- [ ] Waveform endpoint `GET …/editor/waveform/<asset>` (built on request when missing).

Depends on: TASK-029. Verification: an export with two overlapping clips at different volumes measures the expected loudness ratio in `integrated_loudness`-style checks (FFmpeg); fades change the first and last seconds' loudness; a muted track is absent; a silent timeline still exports with an audio stream; a waveform has one value per frame.

### TASK-031: Import prepared scenes (5)

- [ ] `editor.import_scenes(project)`: Background clips per scene and shot from `shot_plan` and `split_frames` with the trims of TASK-026 as `in`, Ken Burns keyframes for stills (alternating in and out as `render_segments` does), the scene's transition as `transition` (unsupported effects become `fade` with a log line); narration clips from each scene's speech file at the scene's start (`voice.current_timeline`); the music track as Music clips per `music_sections` section at a volume matching `music_gain_db` (ducked by the editor's mix since TASK-048); callouts as Title clips at `callout_timing`; captions from `build_cues` linked to their narration clips; silent scenes with no narration; the ending as opacity keyframes and an audio fade out.
- [ ] The Start screen facts (shots, narration clips, captions) from `editor.import_preview(project)`.
- [ ] `POST …/editor/import` (refused while a job runs; keeps the old document as a revision); `Re-import` is the same call.

Depends on: TASK-028, TASK-030. Verification: `tests/test_editor.py` imports the fixture project (narration faked as sine tones, as `test_render.py` does) and checks clip starts against `timeline.json`, shot splits, trims, transitions, the music sections, the callout timing, the number and linkage of captions, the silent scene and the ending; the scene workflow's render test still passes on the same project.

### TASK-032: The Editor interface (8)

- [ ] `webui/editor.js`, `webui/editor.css`: the Start screen (cards, canvas, Open editor), the Editor bar, media bin (Project media, Library placeholder, Import media), the timeline (ruler, seven tracks, clips with names, waveforms from the endpoint, keyframe diamonds, trim handle, playhead, zoom, snap, split, delete), the Inspector's header and the audio and text sections, autosave with the revision label and the 409 flow, undo and redo, keyboard shortcuts, **Revisions**.
- [ ] `app.js`: the Editor tab and route, **New animation** on the Videos page, the stage of scriptless projects on cards, `RESUME` and `STAGES` entries.
- [ ] The preview area shows the Background clip's poster frame and the layers as outlined boxes until TASK-033 (so the timeline is usable on its own).

Depends on: TASK-028, TASK-031 (for the Start facts). Verification: `node --check` on the files; `tests/test_editor_ui.py` for the routes it calls; the creator exercises it in a browser (the sessions cannot), noting what to fix in BACKLOG.md.

### TASK-033: The browser preview (5)

- [ ] Painting the frame on a canvas from the document with `pose.js`: images, proxies through hidden video elements, titles and captions in the bundled font (`@font-face` from `/static/fonts/`), opacity, tint and shadow through canvas filters, transitions.
- [ ] Play and pause, To start, scrubbing the ruler, the timecode; Web Audio playback of clips with volume, fades and mutes, the audio clock driving the frame.
- [ ] Layer drag on the canvas and the selection outline.

Depends on: TASK-029, TASK-032. Verification: the vectors in Node; the creator compares the preview with an export of the test timeline in the browser (the agreement check), and the first mismatches are fixed in this task.

### TASK-034: Transform, keyframes, presets and effects in the Inspector (3)

- [ ] The Transform sliders with keyframe insertion at the playhead when the clip has keyframes, **Add keyframe at**, **Clear keyframes**, the three presets, **Tint**, **Drop shadow**, and **Transition in** for Background clips; Title text.

Depends on: TASK-033. Verification: `pose.test.mjs` covers the preset expansion through the same functions; the creator checks the sliders and presets in the browser.

### TASK-035: Captions (3)

- [ ] Caption clips with `link`, kept relative to the narration clip on move and trim, hidden past the trimmed end, unlinked after a split, deleted with the narration; **Caption text** in the Inspector; SRT writing in `compose.write_srt(doc, range)` and burned-in captions in the compositor (already drawn in TASK-029, now wired to the export setting).

Depends on: TASK-032. Verification: `tests/test_editor.py` moves and trims a narration clip and checks its captions; `tests/test_compose.py` writes an SRT and checks cue times after a move; an FFmpeg export with burned captions shows the caption box's colour at the expected place.

### TASK-036: The export job and dialog (3)

- [ ] `job_editor_export(slug, layout, range, captions)`: the snapshot, `export.json`, progress through `set_stage`, resume from the first missing chunk, `thumbnail.jpg`; `GET …/editor/exports`; downloads through `/files/`.
- [ ] The Export dialog (layout, range, captions, the summary, **Render revision N**, progress, **Export rN is ready** with the export playing, **Download MP4**, **Copy post text**); the Video tab's **Exports** panel; `STAGES`, `NEEDS` and `failure_hint` entries; the open failure on the project.

Depends on: TASK-030, TASK-035. Verification: `tests/test_editor_ui.py` runs an export through the job queue with FFmpeg, checks the folder, the record, the resume after a cancelled run (a chunk deleted) and that `final.mp4` is untouched.

### TASK-037: The shared library (5)

- [ ] `videogen/library.py`: `LIBRARY_DIR`, `index.json`, `save_character(project, asset, name)` (thumbnail with Pillow, the alpha note), `save_render(project, export_id, name)`, `items(kind)`, `add_to_project(project, item_id)` (copy into `editor/media/` with provenance), `remove(item_id)`.
- [ ] Routes `GET`/`POST`/`DELETE /api/library`, `/library/<path>`; the **Library** tab in the bin, **Save to library** and the Save character dialog, **Saved in library** on the clip (`saved`).

Depends on: TASK-032. Verification: `tests/test_library.py` saves a character from one project, adds it to another, deletes the library item and reopens the second project; thumbnails exist; a PNG without alpha saves with the note.

### TASK-038: Styles and generation from the editor (5)

- [ ] Styles in `config.py` (`AI_STYLE_*` guidance texts, Custom per project in the document's `style`); `editor.generate(project, kind, style, prompt, takes, source_asset)` calling `generate_ai_visual` (stills, clips, or animate with `picture=`) and recording style, prompt, model and settings on the `ai/` item; takes become assets in the document.
- [ ] `job_editor_generate`; the estimate items (`AI_IMAGE_COST` or `AI_VIDEO_COST` or `AI_ANIMATE_COST` times takes); `NEEDS` fal; the Generate dialog in both forms (from text, animate a layer) with the facts, the spend line, the busy and done states, tick boxes, **Insert N at playhead**.

Depends on: TASK-036. Verification: `tests/test_editor_ui.py` with the fal fake from `tests/test_ai.py`: a still request records the estimate and the cost, the takes appear in Project media and in the scene picker's **All my videos**, inserting two places them one after another at the playhead, an animate request passes the source picture.

### TASK-039: Save a render as a reusable clip (2)

- [ ] **Save as reusable clip** on a finished export: `library.save_render` with provenance from the snapshot's clips; **Saved to library**; a render from the library adds as a Background clip with sound on Sound effects (one asset, two clips).

Depends on: TASK-037. Verification: `tests/test_library.py` saves an export and adds it to another project; the clips' lengths match the export.

### TASK-040: The publish screen and uploading an export (5)

- [ ] `youtube.upload_media(youtube, media, meta, status)` shared by `upload`, `upload_short` and the editor; `editor.publish(project, export_id, meta, args)` writing `publish.json` through `uploading`, `uploaded`, `failed` and `unknown`, and refusing a second attempt on `unknown` until `resolve(export_id, url)`.
- [ ] `job_editor_publish`; the Publish screen (channel from `/api/youtube/channel`, title and description from the script, visibility with the confirmations, the scheduled date and time, the locked disclosure, credits from the snapshot, the states); the Video tab shows the publish; `STAGES`, `NEEDS` youtube, a failure hint for `unknown`.
- [ ] Check the YouTube API revision history for the change the proposal cites (private-only uploads from unverified projects, 2026-11-02) and update the README's and PRD's operations notes accordingly.

Depends on: TASK-036. Verification: `tests/test_editor_ui.py` with the YouTube fake from `tests/test_publish.py`: a private upload records the id and URL; Public without the confirmation is refused by the server too; a fake that raises after `insert` leaves `unknown` and the next attempt is refused; `resolve` with a URL marks it uploaded; the scene uploader's tests still pass through `upload_media`.

### TASK-041: Estimates, setup checks, settings and docs (3)

- [ ] `estimate_costs` items for `editor_generate`; `setup_problems` for the editor actions (fal.ai key and model, YouTube login, FFmpeg); the Settings page's **Editor** section (`LIBRARY_DIR`, `EDITOR_PROXY_HEIGHT`, `EDITOR_REVISIONS`, `EDITOR_CHUNK_SECONDS`, the three style texts); README section "Editor", `.env.example`, `docs/PRD.md` pointers, `docs/PROJECT_STATE.md`.

Depends on: TASK-038, TASK-040. Verification: `tests/test_estimates.py` and `tests/test_setup_checks.py` gain cases; `tests/test_webui.py` saves the new settings.

### TASK-042: Layered characters and poses (8)

- [x] Document: the `rig` asset kind (parts with a centre, a width, a pivot and a parent; saved poses; the box's size), `clips[].poses` on Characters, the checks (a part is a picture of this edit, no loops, known parents and parts, `rest` reserved, keys in order and inside the clip), `make_rig` from the ticked pictures, `range_assets` so credits and the AI disclosure see a rig's parts.
- [x] Compositor and preview: `part_pose_at` and `rig_layouts` in `videogen/compose.py` and `webui/pose.js`, both against `tests/vectors/pose.json`; `draw_clip` and `drawClip` draw the parts back to front with the clip's tint and shadow; the chunk key hashes the rig (parts, poses, box, each part's file).
- [x] Interface: **Assemble character** in the bin (the transparent pictures ticked); the Inspector's **Parts** (pick a part; Width, Centre, Pivot; Follows; Further back / Further front) and **Poses** (Rest or a saved pose; New pose; Turn and Move for the picked part; set the pose at the playhead; Delete pose; the keys as chips) sections; pose keys as orange markers on the clip; split and trim keep the keys in range.
- [x] Library: a rig saves as kind `rig` with its parts' files, its poses and a thumbnail at rest; adding it to another video copies the parts in as that video's pictures and the rig as its own asset.

Depends on: TASK-037. Verification: `tests/test_editor.py` (a rig validates; sixteen refusals), `tests/test_compose.py` (the vectors in Python and Node; a two-part rig's pixels at rest, midway and in its pose; a changed pose changes the chunk key), `tests/test_library.py` (assembled through the route, saved, added to another video with its poses, removed), `webui/tests/editor.test.mjs` (assemble, a parent, the order, poses and keys, undo, the save dialog).

### TASK-043: Lip sync from word timings (5)

- [x] Document: `parts[].shapes` (small, open, round pictures of this edit; the part's own picture is closed) and `clips[].mouth` (the part that speaks, the narration clip it follows or none); the checks (a shape name, a picture, a part of the rig, a narration clip; a mouth on a rig's clip only); `range_assets` credits a mouth's pictures.
- [x] Mouth tracks: `viseme`, `visemes`, `mouth_track` and `mouth_tracks` in `videogen/editor.py` turn a narration's word timings into one letter per frame; the editor payload carries them as `mouths`; the compositor's `Sources` reads them once per chunk; the chunk key takes in the narration clips playing, their timings files and whether Narration is muted when a rig speaks.
- [x] Compositor and preview: `mouth_shape_at` in `videogen/compose.py` and `webui/pose.js` against nine new vectors; `draw_clip` and `drawClip` draw the mouth part's picture for the shape in the part's own layout.
- [x] Interface: in the Inspector's **Parts** section each part offers **Small**, **Open** and **Round** pictures; a new **Speech** section sets which mouth part the clip speaks through (**Does not speak**) and what it follows (**The narration playing** or one narration clip), and says when no narration has word timings.
- [x] Library: a rig's mouth shapes travel with it (`<item>-<part>-<shape>.png`, `files` keys `<part>.<shape>`) and come back as the other video's own pictures.

Depends on: TASK-042. Verification: `tests/test_editor.py` (a speaking rig validates; six refusals; mouth letters from timings and from a file), `tests/test_compose.py` (the vectors in Python and Node; a speaking rig's pixels before, during and after its narration, muted, and after new timings; the chunk key), `tests/test_library.py` (the payload's `mouths`; a rig with a mouth saved, added to another video and removed), `webui/tests/editor.test.mjs` (shapes, the Speech section, following a clip, the paint, no shapes no mouth).

### TASK-044: Editable scene templates (3)

- [x] Library: `save_template` writes the edit as a library item of kind `template`: the document (clips, canvas, style, muting; only the assets the clips use, a rig's parts and mouth pictures included) as `<item>.json`, each asset's file as `<item>-<asset id>.<ext>`, a narration's word timings as `<item>-<asset id>-align.json`, a thumbnail of the middle frame drawn by the compositor; `apply_template` copies them into a video's `editor/media/` as its own (`<asset id>.<ext>`, `<asset id>.align.json`), stamps each asset's provenance with the library id and the source video, keeps an edit already there as a revision, saves the template as the new revision (`keep="template"`) and starts the proxies and waveforms. Removing the item deletes every file.
- [x] Routes: `POST /api/library` with `template: true` (name, note) saves; `POST /api/projects/<slug>/editor/template` (item, replace) starts the video's edit from one, refusing with 409 when the edit has clips and `replace` is not set; `POST /api/projects` for an animation takes `template` and applies it after creating the video (the template's canvas wins). A template's `file_url` is `None`.
- [x] Interface: the bar's **Save as template…** (a name, a note, what goes in); the Start screen's third card **From a template** with the templates to pick from, their meta and canvas (the canvas picker gives way to the template's), and × to remove one; the Videos page's **New animation** form gains a **Template** select when the library has any; the bin's Library tab lists templates with a Start over… hint instead of +.

Depends on: TASK-037. Verification: `tests/test_library.py` (an empty edit refused; the saved item, its files, document and thumbnail; a new video from the Videos page with its own copies, the template's canvas and the word timings; the Start screen's route with and without replace and the revision kept; a blank edit without asking; wrong items; removal), `webui/tests/editor.test.mjs` (the Start screen's card and list, opening from a template, the bar's dialog and request, the Library tab's hint).

### TASK-046: Background removal and simple drawing (5)

- [x] Settings: `AI_REMOVE_BG_MODEL` (default `fal-ai/birefnet`, a fal.ai matting model that takes `image_url` and answers `image.url`) and `AI_REMOVE_BG_COST` (USD per picture, default 0.01) in `videogen/config.py`, the web UI's Settings (the fal.ai panel) and `.env.example`; the model id and a non-negative price are checked like the other AI settings.
- [x] Server: the job `editor_remove_bg` (needs fal.ai like generating; `POST /api/projects/<slug>/estimate` prices it at one picture; `start_editor_remove_bg` checks the picture and the clip that shows it) runs `editor_remove_bg` in `videogen/editor.py`: the picture uploaded once as a JPEG, the model run, the spend recorded, the answer downloaded and added by `add_picture_from` as a new transparent picture (`<name> · cut out`, meta `Transparent PNG · background removed`, provenance `cutout` with the model, the source and the job; the original's credit, licence and AI status kept) in one revision, with the clip showing it instead (and no longer the library's copy). The original stays. `POST /api/projects/<slug>/editor/touchup` (multipart: file, source, clip, name) adds a PNG drawn in the browser the same way (`add_touchup`: meta `Touched up · with the brush`, provenance `touched`).
- [x] Interface: the Inspector of a picture on Characters or Background gains **Remove background…** (disabled on a picture that is already transparent) and **Touch up…**. The first opens a dialog with the provider and model, the source, the expected output and the estimate, the setup note when fal.ai is not set up, and **Confirm $x and remove the background**; the job runs with its stage shown; the dialog closes once the clip shows the cut-out, and stays open with the reason when the job fails. The second opens the brush dialog: the picture on a canvas over a checkerboard, **Erase** or **Paint** (with a colour), a size, **Undo** (20 steps) and **Save as new picture**, which uploads the canvas as a PNG. The Save-character dialog's note points to Remove background.

Depends on: TASK-038. Verification: `tests/test_editor_ui.py` (the estimate; wrong requests refused before anything is sent; the upload, the request and the stage; the cut-out's record, file and provenance, the clip swapped and the original kept; the spend; a model answering without a picture; AI visuals off; the touch-up route, its refusals, and an AI still staying AI media), `tests/test_estimates.py`, `tests/test_ai.py` (the settings validated and shown), `tests/test_setup_checks.py`, `webui/tests/editor.test.mjs` (the Inspector's buttons, the dialog's facts and estimate, the request and the swap, a failed job, the setup note; the brush: loading, strokes kept across renders, Undo, Paint's colour, the upload's fields and the swap).

### TASK-045: Instagram Reels direct posting (5)

The plan gated this on verifying an eligible professional account, its Facebook Page link and the permissions on a real account. That verification is now a feature: the Settings page's **Check the account** asks Meta which account the token belongs to and whether it may publish (the posting quota answers only with the publish permission), so the creator verifies eligibility in the app, and the Publish screen makes the same check before a post. Meta's API is faked in the tests; no session has posted for real.

- [x] Settings and set-up: `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID` (keys, `.env` only), `INSTAGRAM_API` (`instagram`: Instagram Login on graph.instagram.com, no Facebook Page needed; `facebook`: Facebook Login for Business on graph.facebook.com, the account linked to a Page), `INSTAGRAM_UPLOAD` (`auto`, `resumable` from this computer, `link` through fal.ai's storage) and `INSTAGRAM_API_VERSION` (default v27.0) in `videogen/config.py`, `.env.example`, `settings_problems`, the web UI's Settings (an **Instagram Reels (Editor)** panel with **Check the account**) and its Setup panel. `GET /api/instagram/account` (cached 5 minutes, or until the token changes; `?refresh=1`) answers the account, its name and its quota, or `missing`, `invalid` (an expired token, with the fix) or `error`. `setup_problems` for `editor_instagram` names the missing token, a link upload without `FAL_KEY`, or a recent check that found the token invalid.
- [x] Server: `videogen/instagram.py`. `post_reel` writes `instagram.json` beside the export through `uploading`, `processing`, then `posted` (the media id and permalink), `failed`, or `unknown` when `media_publish`'s answer never came (settled by `resolve_reel` with the Reel's link, or as not on Instagram). The container is made with `media_type=REELS`, the caption, `is_ai_generated` (on whenever the export uses AI media) and `share_to_feed`; the video goes up as a resumable session (`upload_type=resumable`, the bytes to rupload.facebook.com with `Authorization: OAuth`, `offset` and `file_size`, its progress a stage) or as `video_url` after `fal_upload`; the container's `status_code` is polled until `FINISHED` (`ERROR` and `EXPIRED` fail, 20 minutes at most), then `media_publish`, then the permalink. `reel_problems` refuses what Meta would (under 3 s, over 15 min, over 300 MB); a caption is 2,200 characters and 30 hashtags at most. `editor_instagram` is an Editor job (`STAGES`, `NEEDS`, hints for an unknown answer, an expired token, the daily limit, a refused resumable upload and a failed fal.ai upload); `GET …/exports/<id>` adds `reel` (the caption from the post text, `ai_locked`, the upload mode, the format, the problems) and every export payload `instagram`; `POST …/exports/<id>/instagram/resolve` settles an unknown answer. Graph calls skip the shared session's retries, so a repeated `media_publish` cannot post twice.
- [x] Interface: the Export dialog's **Post to Instagram** (or **On Instagram** once posted) opens the Publish screen for Instagram: the account (`@name · Connected · n of m API posts used today`, or the check's message), the caption with its count, **Also show it in the Feed**, **Label it as AI-generated** (locked when the export uses AI media), how the video reaches Meta, Meta's objections, and **Post the Reel**; while posting, the stage (the upload's percentage, then Meta's processing); done, the link; unknown, the link field with **Not on Instagram** / **Mark as posted**. The Video tab's exports list shows **on Instagram**, **post unsettled** or **post failed**.

Depends on: TASK-040. Verification: `tests/test_instagram.py` (the account check, its cache and a changed login; a bad token's message and the Editor's set-up note; a Reel through a link on fal.ai with the request, the statuses, the publish, the record and the AI label; the resumable upload with its headers and bytes; an answer that never came, settled either way; Meta failing to process, the daily limit, a refused resumable upload and an expired token with their hints; what is refused before anything is sent; one Graph call's token and error handling; the settings validated, saved and shown), `tests/test_setup_checks.py`, `webui/tests/editor.test.mjs` (the button, the screen's account, caption and options, the request, the done, unknown and settled states, a locked label, a refused export, the setup note).

### TASK-047: Sounds on any audio track (1)

Reported from use after TASK-045: a sound imported in the Editor always landed on Sound effects and could not be moved to Music.

- [x] The Inspector's **Audio** section gains **Track** (Narration, Sound effects, Music): one undo step, the level and fades kept; held while captions or a character's mouth follow the clip. The bin's sounds gain **♪** (Add as music) beside **+**, whose tooltip names the track it adds to.

Depends on: TASK-032. Verification: `webui/tests/editor.test.mjs` (the bin's buttons, the select, a move, undo, a held narration), `tests/test_editor.py` (a sound on each audio track; one saved on Music through the route).

### TASK-048: Music ducking in the Editor's mix (3)

The first release's non-goal, done: the music dips under the narration in the preview and the export alike.

- [x] `duck` on the document (dB, 0 to 24); new edits take `EDITOR_DUCK_DB` (Settings, default 6), imports only with `MUSIC_DUCKING` on. `compose.duck_envelope` and `pose.js duckEnvelope` (shared vectors) give the gain per frame from the narration's waveform peaks: speech at a tenth of the sound's loudest peak, 3 frames of lead, 10 of hold, 4 down, 15 up. The export multiplies the Music track's sum by it (`amultiply`); the preview routes the Music clips through one gain following it. A music clip's Inspector sets **Duck under narration** for the whole edit.

Depends on: TASK-030, TASK-033. Verification: `tests/test_compose.py` (vectors; a measured 9 dB dip and recovery in an export; off and muted; a range), `webui/tests/pose.test.mjs`, `tests/test_editor.py`, `tests/test_editor_import.py`, `webui/tests/editor.test.mjs`.

### TASK-049: Keyframe easing curves (2)

- [x] `ease` on a keyframe and on a pose key (`linear`, `ease_in`, `ease_out`, `ease_in_out`, `overshoot`, `hold`): the curve to the next key, in `compose.ease` and `pose.js ease` (shared vectors) through `pose_at` and `part_pose_at`. Slide in and Bounce write curves. The Inspector's **Easing** and **Pose easing** pick the curve between the two keys around the playhead; eased keyframes are marked on the timeline.

Depends on: TASK-034, TASK-042. Verification: `tests/test_compose.py`, `webui/tests/pose.test.mjs`, `tests/test_editor.py`, `webui/tests/editor.test.mjs`.

### TASK-052: Cut out characters from a sheet (3)

- [x] ✂ in Project media and **Cut out characters…** in the Inspector: the figures on a transparent or plain sheet are boxed (`editor.sheet_boxes`), the creator draws, removes or lays a grid of boxes, and each box becomes a picture of its own with the sheet's credit (`editor.cut_sheet`, one revision), optionally with the plain background around each figure made transparent.

Depends on: TASK-031, TASK-046. Verification: `tests/test_editor_sheet.py`, `webui/tests/editor.test.mjs`.

### TASK-053: Remove the background of each character cut from a busy sheet with AI (2)

- [x] **Remove with AI** in the Cut out characters dialog: each box goes to fal.ai's matting model (`editor.cut_sheet_ai`, the `editor_cut_sheet` job, one request per box), priced first (n × `AI_REMOVE_BG_COST`). The cut-outs join Project media in one revision with the sheet's credit; a failure keeps what was paid for, and a retry skips the boxes already cut out.

Depends on: TASK-046, TASK-052. Verification: `tests/test_editor_sheet.py`, `webui/tests/editor.test.mjs`.

### TASK-054: First browser walkthrough of the Editor, and its fixes (2)

- [x] The Editor driven in headless Edge against copies of three projects, every screen and dialog of the plan seen; the fixes: a batch import into the bin, the bin newest first (`added`), Assemble ticking one size, the first Play decoding ahead, finished exports reopened from the Export dialog, a favicon.

Depends on: TASK-028 to TASK-053. Verification: the browser run, `webui/tests/editor.test.mjs`, `tests/test_editor_sheet.py`.

### TASK-055: Find the characters of a busy sheet with AI (1)

- [x] **Find with AI** on a busy sheet: one Remove background of the whole sheet (priced on the button), then the figures found on the transparent result and cut out for free.

Depends on: TASK-046, TASK-052. Verification: `webui/tests/editor.test.mjs`.

### TASK-056: Flip-book clips: pictures shown in turn (2)

- [x] **Make a flip-book** in the bin: pictures ticked in order, a name, a rate; a picture asset with `pictures` and `rate`, its file a copy of the first.
- [x] The compositor and the preview pick the picture per frame with one function (`flip_picture` / `flipPicture`); the Inspector's **Flip-book** section sets the rate.

Depends on: TASK-032, TASK-052. Verification: `tests/test_editor_flip.py`, `webui/tests/editor.test.mjs`.

### TASK-057: Narration made in the Editor with ElevenLabs (2)

- [x] **Narrate with AI** in the bin: the text, a name, the estimate in characters (priced when the price is set), Confirm starting the `editor_narrate` job.
- [x] `editor_narrate`: the MP3 and word timings in `editor/media/`, a "Narration · …" asset with `align`, the spend recorded; the browser adds it on Narration at the playhead.

Depends on: TASK-038, TASK-043. Verification: `tests/test_editor_narrate.py`, `webui/tests/editor.test.mjs`.

### TASK-058: Word timings for an imported sound (2)

- [x] **Find the word timings…** on a Narration clip without them: ElevenLabs speech-to-text, estimated in minutes first, the timings file and optional captions from the words.
- [x] `voice.stt`, `stt_alignment`, `stt_cues`; `editor_align`; the `ELEVENLABS_STT_COST_PER_HOUR` setting.

Depends on: TASK-043, TASK-057. Verification: `tests/test_editor_align.py`, `webui/tests/editor.test.mjs`.

### TASK-060: Solo on the sound tracks, and Flip horizontal (1)

- [x] **S** on each sound track's head: that track alone, or every track again; one undo step; the export reads the same `muted`.
- [x] **Flip horizontal** in a picture clip's Effects: `Clip.flip`, mirrored by the compositor (`warp`, `rig_layouts`) and the preview (`pose.js`, `drawClip`) alike.

Depends on: TASK-033, TASK-042. Verification: `tests/test_compose.py`, `tests/vectors/pose.json`, `webui/tests/editor.test.mjs`.

### TASK-061: Overlapping clips told apart (2)

- [x] Lanes on every track (front to back from the top), a strip in the asset's colour and a thumbnail on picture clips, name tags on the canvas, the selected outline in the asset's colour.
- [x] A click on the layer already selected reaches the one beneath it.

Depends on: TASK-032, TASK-034. Verification: `webui/tests/editor.test.mjs`.

### TASK-062: Layer order (1)

- [x] **Bring forward** / **Send back** past the layers at the playhead, the stack listed front to back, **Dim the other layers** in the preview.
- [x] `chunk_key` in draw order.

Depends on: TASK-061. Verification: `tests/test_compose.py`, `webui/tests/editor.test.mjs`.

### TASK-063: Motion path (2)

- [x] The selected clip's keyframe positions traced on the canvas, a draggable dot each (drag moves the key, click goes to it).
- [x] **Draw a path…**: clicks or a freehand stroke (corners kept) become keyframes spread over the clip; Finish / Enter, Cancel / Esc.

Depends on: TASK-061. Verification: `webui/tests/editor.test.mjs`.

### TASK-064: Walk across, Face the way it moves, Turn along the path (2)

- [x] `heading_at` / `facing_at` in both languages with shared vectors; `face` and `orient` on picture clips; the preview and the export (rigs too) drawing with the effective flip and turn.
- [x] The **Walk across** preset; the two checkboxes under Motion path.

Depends on: TASK-063. Verification: `tests/test_compose.py`, `webui/tests/editor.test.mjs`.

## Milestone acceptance checks

| Check (from the proposal) | Done by |
| --- | --- |
| Open a prepared project and a blank project | TASK-031, TASK-032 |
| Import a character, animate it above a background, align a sound effect | TASK-032, TASK-033, TASK-034 |
| Reopen the edit | TASK-028, TASK-032 |
| Export in both aspect ratios with picture, captions and sound aligned | TASK-029, TASK-030, TASK-035, TASK-036 |
| The existing scene and CLI builds still pass their regression tests | Every task runs the whole suite |
| Use the same drawing in a second project | TASK-037 |
| Generate a clip after confirming its estimate | TASK-038 |
| Save a rendered range | TASK-039 |
| Upload an approved test render privately to the intended YouTube channel; verify credits, disclosure and recovery from a failed job | TASK-040, TASK-041 |

## Risks to delivery

- **The spike fails its time budget.** Decided inside TASK-029 by the fallback in D2, before any interface work depends on the compositor.
- **Browser work cannot be verified by the sessions.** TASK-032 to TASK-034 end with a short list of what the creator should click, and the fixes are folded into the next task's commit.
- **The design's prototype uses one caption per narration clip.** Real narration has several cues per clip; the linked-offset rule in the schema handles that, and the import test checks it.
- **Long imported explainers export slowly.** Stated in the PRD; the direct path and the cache are the mitigation, and the first release is judged on 30–60 s shorts.
- **Dependencies.** numpy is new. Geist's licence must be confirmed before it is bundled; otherwise Noto Sans (OFL) is the fallback.
