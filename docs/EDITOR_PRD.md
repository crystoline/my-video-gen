# MyVideoGen Editor — Product Requirements Document

Last updated: 2026-12-02 · Status: draft for review · Source: [VIDEO_EDITOR_PROPOSAL.md](VIDEO_EDITOR_PROPOSAL.md) and the Claude Design prototype in [design/](design/) ("Video Editor.dc.html": Start, Editor, Generate, Save character, Export and Publish) · Implementation: [EDITOR_PLAN.md](EDITOR_PLAN.md)

Where this document goes beyond the design it says so with "(addition)". Where the proposal and the design differ, the design wins.

## Overview

The Editor adds a layered timeline to MyVideoGen. Inside a project, the creator opens **Editor** next to the existing scene tabs and either imports the prepared shots, narration and captions as editable tracks or starts on a blank canvas. Seven fixed tracks hold titles, characters, backgrounds, captions, narration, sound effects and music. A drawing becomes a reusable character, moves with keyframes or a motion preset, and plays over footage, a generated background or a title. Sound lines up on waveforms. The result previews in the browser, exports with FFmpeg as a 1080p MP4 in 9:16 or 16:9, and publishes through the existing YouTube sign-in or downloads for Reels and TikTok. Finished renders and drawings go into a library the next project can use.

**Problem.** The scene workflow edits at the level of scenes and shots: one visual (or a run of them) under one narration clip, no overlap, no second layer, no sound effect timed to a frame, no character that persists between videos. Making an animated short, or adding a pointer, a title card or a footstep to an explainer, means another tool and a re-import.

**What stays the same.** The script, fact-check, narration, visual search, scene render, Short and upload workflows continue unchanged ("Scene builds: unaffected" on the Start screen). The Editor takes a snapshot of a prepared project, or starts empty. It never narrates or changes the script.

**Status.** Proposed. No code exists yet; the plan starts with a spike that proves the render approach before the interface is built.

## Goals and non-goals

The Editor optimises for a finished, publishable cut from prepared scenes or a drawing in one workspace, with the same cost discipline and human approval as the rest of the app.

**Goals**

1. **From prepared scenes to an edited cut in the app.** Import a project's shots, narration, music and captions as editable tracks, change them, and export without leaving the browser.
2. **A reusable character.** Save a drawing once with a name and a thumbnail; place and animate the same drawing in any project. This is the dependable way to keep a character consistent; AI motion is an extra take to audition.
3. **The preview is the export.** One timing model (integer frames at 30 fps), one layer order and one set of effect semantics for the browser preview and the FFmpeg export; a numeric agreement test keeps the two implementations identical.
4. **Edits are recoverable.** Autosaved revisions, project-local copies of library media, and exports as immutable snapshots ("Later edits do not change this file"), so a project reopens after the library entry or the source project is gone.
5. **Provenance travels.** Each asset keeps its source, licence, credit and AI settings, every clip derived from it inherits them, and the publish screen lists them for the media in the export.
6. **Spend is shown first.** Every paid request shows the provider, source, expected output and estimated cost, with what the project has spent so far, before "Confirm $0.12 and generate"; the cost is recorded afterwards through the existing ledger.
7. **Publish a specific revision.** A publish is tied to one completed export ("Export r12"). Private stays the default; Public and Scheduled need a ticked confirmation.

**Non-goals (first release)**

- Layered character rigs, poses, lip sync, in-app drawing and background removal. These are the third milestone.
- Several people editing at once, or a hosted editor. The Editor runs on the creator's machine like the rest of the app.
- Direct posting to TikTok (its Direct Post guidelines exclude tools for the developer's own accounts). Direct Instagram Reels posting, once "evaluated in milestone 3, not promised", shipped in TASK-045 with the account's eligibility checked in the app (FR-E51).
- Recording audio in the app, AI-generated sound effects. (Automatic ducking in the editor's mix, once a non-goal, shipped in TASK-048.)
- Free-form tracks ("Add track"), nested sequences, speed changes, masks, chroma key, transparent video sources, 4K, frame rates other than 30. (Keyframe easing curves, once listed here, shipped in TASK-049.)
- Multi-shot AI consistency (the same generated character in several takes).

## Target users and use cases

The primary user is the same solo faceless-channel creator. The Editor adds the animator's use cases to the explainer's.

| Use case | Entry point | Where the person steps in |
| --- | --- | --- |
| Polish a prepared explainer: a title card, a pointer, a sound effect, a character over the footage | Project → **Editor** → **Use prepared scenes** → **Open editor** | Edits the imported tracks, previews, exports, publishes the export |
| Make an animated short from scratch | Videos → **New animation** (addition), or any project → **Editor** → **Blank canvas** | Places a generated background, drops a drawing, keyframes it, aligns sound, exports |
| Reuse a character across episodes | Inspector → **Save to library**; media bin → **Library** | Saves a drawing once; adds it from the library in the next project |
| Generate a background or a motion take in a style | **Generate with AI** in the media bin, or **Animate with AI** on a selected layer | Confirms the estimate, ticks the takes to insert |
| Cut a picture out of its background, or fix a spot on it | **Remove background…** or **Touch up…** on a selected picture | Confirms the estimate; or erases and paints, then saves |
| Post the vertical export as a Reel | **Post to Instagram** in the Export dialog | Confirms the account, the caption, the Feed and the AI label |
| A vertical cut for Reels or TikTok | **Export** → **9:16 vertical** | Checks the vertical layout, **Download MP4**, **Copy post text** (addition) |
| Publish the approved cut | **Export** → **Publish to YouTube** | Confirms channel, render, title, description, visibility and disclosure |

## Screens

The copy below is the design's. Measurements and colours come from the design file.

**Start** (the Editor tab of a project with no editor document yet, or **MyVideoGen** in the editor's bar). Header: **MyVideoGen · Scenes · Editor**, with Editor as the active pill; in the app, Scenes is the existing tab bar and Editor its sixth tab (`#/p/<slug>/editor`). The topic above the heading **Start a new edit**. Two cards:

- **Use prepared scenes** — "Import this project's shots, narration and captions as editable tracks." Facts: Shots · *n*, Narration clips · *n*, Captions · Linked to narration. Hidden when the project has no scenes.
- **Blank canvas** — "Start an animation from scratch with empty tracks." Facts: Project media · Available in the bin, Asset library · Available in the bin, Scene builds · Unaffected.
- **From a template** (milestone 3; shown when the library holds a template) — "Start from an edit saved as a template: its clips and media become this video’s own." Facts: Templates · *n*, Canvas · The template’s, Media · Copied into this video. Under the cards, the templates to pick from (thumbnail, name, "Template · 8 clips · 0:20 · 16:9 · from …", ×); the canvas picker gives way to the template’s canvas.

**Canvas**: **9:16 vertical** / **16:9 landscape**. **Open editor**.

**Editor**: a full-height screen in three rows. In a narrow workspace, Media and Inspector open on demand. **Project details** holds the source project's controls and progress. The timeline keeps its scroll position when edited, and **Fit** scales the timeline to the available width.

- **Bar.** The project title and autosave status sit beside **Undo**, **Redo**, **More**, **Ask Assistant** and **Export**. **More** opens revisions, template saving and starting a new edit. **Ask Assistant** opens chat with the selected clip and playhead visible. **Save as template…** opens a dialog with a name, a note and a summary of what goes into the library.
- **Media bin** (left, 244 px). Tabs **Project media** / **Library**. Each item: a thumbnail, its name, a meta line ("Transparent PNG · your drawing", "AI still · Cartoon", "Prepared shot · NASA", "Imported audio · 0:04", "Music · 0:30", "Text layer") and **+** ("Add at playhead"). Below: **Generate with AI**, **Import media**, **Assemble character** (milestone 3: a rig from the ticked pictures).
- **Preview** (centre). The canvas at the chosen ratio, scaled to fit. The Background clip under the playhead fills it; Character and Title layers draw on top and can be dragged; the selected layer shows an outline; the current caption shows at the bottom in the caption style (dark box, white bold text). Under the canvas: **Play** / **Pause**, **To start**, the timecode `00:02:00` (minutes, seconds, frames), "**/ 00:30:00 · frame 60 · 30 fps**", and the **9:16** / **16:9** switch.
- **Inspector** (right, 284 px). Nothing selected: "Select a clip on the timeline or a layer on the canvas to edit its properties." Selected: the track's colour dot and name, the clip name, "**Starts 00:01:00 · 240 frames**", its provenance line ("Your drawing · original", "AI-generated · fal.ai · Cartoon style", "NASA image library", "Pexels · free to use", "ElevenLabs narration · AI voice", "YouTube Audio Library"). Then by kind:
  - Caption: **Caption text**, "Linked to its narration clip. Moving or trimming the narration moves this caption."
  - Title: **Title text**.
  - Visual (title, character, background): **Transform** with "*n* keyframes" and sliders **X** (−50 to 150 %), **Y** (−50 to 150 %), **Scale** (10 to 300 %), **Rotation** (−180 to 180°), **Opacity** (0 to 100 %); **Add keyframe at 00:02:00** (or "Move playhead onto clip"); **Clear keyframes**; **Motion presets**: **Slide in**, **Bounce**, **Fade**; **Effects**: **Tint**, **Drop shadow**. (Addition: **Transition in** for a Background clip that starts where the previous one ends.)
  - Audio: **Audio** with **Volume** (0 to 100 %), **Fade in** (0 to 60 frames), **Fade out** (0 to 60 frames).
  - Below, for a character: **Save to library** / **Saved in library**; for a character or background: **Animate with AI**; for a picture on either (milestone 3): **Remove background…** (disabled when it is already transparent) and **Touch up…**.
  - Character rig (milestone 3): **Parts** (the parts as buttons, back to front; **Width**, **Centre X**, **Centre Y**, **Pivot X**, **Pivot Y**; **Follows**; **Further back**, **Further front**) and **Poses** (**Rest (parts as placed)** or a saved pose; **New pose**; **Turn**, **Move X**, **Move Y** for the picked part; **Set <pose> at 00:02:00**; **Delete pose**; the clip's pose keys as chips). Each part also offers its mouth pictures (**Small**, **Open**, **Round**); **Speech** (**Mouth**: **Does not speak** or a part with shapes; **Follows**: **The narration playing** or a narration clip).
- **Timeline** (bottom, at most 42 % of the height). Toolbar: **Split at playhead**, **Delete**, **Snap**, the hint "Drag a clip to move, its right edge to trim, the ruler to scrub", **Zoom**. Seven tracks with colour dots: **Titles**, **Characters**, **Background**, **Captions**, **Narration**, **Sound effects**, **Music**; audio tracks have an **M** mute button and dim when muted. Clips show their name (captions show their text), a waveform on audio tracks, keyframe diamonds and a right-edge trim handle; the ruler shows seconds; the playhead is a purple line with a handle. (Addition: Space plays and pauses, Delete deletes, S splits, Ctrl+Z and Ctrl+Shift+Z undo and redo.)

**Generate with AI** (modal; **Animate Rover drawing.png** when started from a layer). **Style**: **Cartoon**, **Anime**, **Realistic**, **Custom**. **Output** (text prompts only): **Still image** / **Short clip**. **Prompt**, under it "Project style adds: flat colours, bold outlines, simple shapes." (Anime: "cel shading, expressive lighting"; Realistic: "photographic detail, natural light"; Custom: "your own style guidance"). Facts: Provider "fal.ai · project default model", Source "Text prompt" or "*name* (still)", Expected output "3 stills · 1920×1080" or "3 takes · 5 s each · 1080×1920", **Estimated cost** and "Spent in this project: $0.42". (Addition: **Takes** 1 / 2 / 3, since a clip take costs about $0.35.) **Confirm $0.12 and generate**. While running: "Generation job running. Takes appear here when it completes." Done: "Preview the takes and tick the ones to insert at the playhead. Every take is kept in project media with its settings.", the takes with tick boxes, **Change prompt**, **Insert 2 at playhead** / "Select a take to insert".

**Save character to library** (modal). The thumbnail, **Name**, "Saved with its source, licence and credit. Each project keeps its own copy, so edits reopen even if the library entry is removed." **Cancel**, **Save to library**.

**Export** (modal). **Layout**: **9:16 vertical** / **16:9 landscape**. **Range**: **Whole timeline** / **Selected clip range** (disabled without a selection). **Burn in captions**. The summary "1920×1080 MP4 · 30 fps · 00:30:00 · captions burned in". **Render revision 12**. While rendering: a progress bar and "Rendering a snapshot of revision 12 · 45%". Done, headed **Export r12 is ready**: "…. Later edits do not change this file.", **Publish to YouTube**, **Download MP4**, **Save as reusable clip** / **Saved to library**. (Addition: the finished export plays here, and **Copy post text** for Reels and TikTok.)

**Publish** (a screen). Header: **MyVideoGen · Why is Mars red? · Publish**, **Back to editor**. Left: **Publish to YouTube**; the render card with its thumbnail ("export r12") and facts Render "Export r12 · 1920×1080 MP4", Duration, Captions "Burned in" / "Off", Format "YouTube Short" (9:16) or "YouTube video"; **Credits and provenance for media in this export**, one row per asset. Right: **Channel** (the signed-in channel · Connected), **Title**, **Description**, **Visibility**: **Private**, **Unlisted**, **Public**, **Scheduled**; for Public "I confirm this video will be visible to everyone as soon as it uploads." and for Scheduled "I confirm this video will go public at the scheduled time." (addition: a date and time for Scheduled); "Disclose altered or synthetic content. This export uses AI-generated media." (locked on when the export uses AI media); **Upload as private**. Uploading: "Uploading export r12" and "The provider response is recorded so a retry can be reconciled before another post is attempted." Done: "Uploaded as private", "Export r12 is on *channel*. The editable project stays available for revisions.", **Back to editor**. (Addition, milestone 3: opened from **Post to Instagram**, the same screen is headed **Post to Instagram as a Reel** and its form shows the account the token belongs to with its posting quota, the caption with its count, **Also show it in the Feed**, **Label it as AI-generated**, how the video reaches Meta and **Post the Reel**; done: "Posted as a Reel" with the link; unknown: the link field with **Not on Instagram** / **Mark as posted**.)

**Videos page** (addition). A **New animation** form (title, canvas, channel) beside the two script forms creates a project with no script and opens its Editor on the Start screen with Blank canvas chosen. Cards for such projects show **Editor** as their stage.

## Creator workflow and priorities

**Start → Build the scene → Animate and add effects → Build the soundtrack → Preview → Export → Publish or reuse.**

| Priority | Requirement | Acceptance criteria | Status |
| --- | --- | --- | --- |
| P0 | A versioned timeline document with autosave | Edits autosave as numbered revisions ("Autosaved · revision 12"); the project reopens where it was; a second tab cannot silently overwrite the first; an earlier revision can be restored. | Planned: TASK-028, TASK-032 |
| P0 | Export matches preview | A test timeline with an overlapping transparent character, keyframes, a title, captions and a sound cue exports with picture, captions and sound aligned, and the shared pose vectors pass in Python and JavaScript. | Planned: TASK-029, TASK-033 |
| P0 | Import prepared scenes | A prepared project's shots, narration, music cues, callouts and captions appear on the seven tracks with the pipeline's timing, and the scene workflow still renders unchanged. | Planned: TASK-031 |
| P0 | Edit on a timeline | Move, trim, split, delete, snap, zoom and scrub; add from the bin at the playhead; drag layers on the canvas; undo and redo. | Planned: TASK-032 |
| P0 | Animate layers | Keyframes for X, Y, scale, rotation and opacity; Slide in, Bounce and Fade; Tint and Drop shadow; titles. | Planned: TASK-034 |
| P0 | Captions follow their narration | Imported cues move and trim with their narration clip; text edits stay; the export writes an SRT and can burn captions in. | Planned: TASK-035 |
| P0 | Export a 1080p MP4 in either layout | An immutable snapshot per export, resumable after a failure, with the download and the Video tab listing it. | Planned: TASK-036 |
| P1 | A shared asset library | Save a character, save a rendered clip, and add either to another project through a project-local copy with provenance. | Planned: TASK-037, TASK-039 |
| P1 | Generate in a style from the editor | Cartoon, Anime, Realistic and Custom guide a still, a clip or an animated still from the existing provider; the estimate shows first; takes keep their settings and cost. | Planned: TASK-038 |
| P1 | Publish a specific export | The publish screen names channel, export, title, description, visibility and disclosure, lists credits, defaults to private, and records the provider response so an ambiguous failure is reconciled before another attempt. Reels and TikTok get the vertical MP4 and post text. | Planned: TASK-040 |
| P1 | Cost, setup and settings at the point of use | Estimates for generation; setup checks for fal.ai and YouTube before queuing; an Editor section in Settings. | Planned: TASK-041 |
| P2 | Character and distribution tools | Layered rigs, poses, lip sync, editable templates, direct Reels posting where eligible. | Done: TASK-042 (rigs and poses), TASK-043 (lip sync), TASK-044 (templates), TASK-046 (background removal and touch-ups), TASK-045 (Reels posting, the account checked in the app) |

## Functional requirements

FR-E1 to FR-E64 are new. Where an existing FR applies (FR-15 AI visuals, FR-19 captions, FR-23 upload), the Editor reuses the implementation behind it.

### Timeline document

- **FR-E1** Each project may hold one editor document, `editor/timeline.json`: a schema version, a revision number, the canvas ratio, the assets, the clips, which tracks are muted, and the project's AI style. The schema is in [EDITOR_PLAN.md](EDITOR_PLAN.md).
- **FR-E2** Time is integer frames at 30 fps everywhere: clip starts and lengths, source offsets, keyframe frames. The interface shows `mm:ss:ff`.
- **FR-E3** A layer's pose is X and Y as a percentage of the canvas (the layer's centre; 50/50 is the middle), scale in percent, rotation in degrees and opacity in percent, so one document renders on a 9:16 or a 16:9 canvas. A character at scale 100 is 36 % of the canvas width; a title's text is 6.5 % of the canvas's smaller side; a background fills the canvas (cover) and scales about its centre.
- **FR-E4** Saving sends the revision it was based on; a stale save is refused and the current document returned, so a second tab cannot overwrite the first unnoticed. Autosave runs about 1.5 s after the last change and increments the revision; a revision file is kept at most every two minutes, on import, on export and when the editor is left, the last `EDITOR_REVISIONS` (default 50) plus every export's snapshot. Any kept revision can be restored (addition: a **Revisions** list reached from the revision label).
- **FR-E5** Assets are files in the project folder: its own `assets/`, `ai/`, `audio/` and `charts/`, and `editor/media/` for files added in the editor, which are copied there from an upload or the library. Each asset records kind, pixel size, length in frames, whether it has transparency, and its provenance (provider, licence, credit, how it was chosen, AI model, style and prompt, library item and source project).
- **FR-E6** A project of kind `animation` has no script; the Videos page creates it with a title, canvas and channel, and its card and stage reflect the editor's state (edit, exported, published). (Addition.)

### Editing

- **FR-E7** Seven fixed tracks: Titles, Characters, Background (picture, drawn in that order from top to bottom), Captions, Narration, Sound effects, Music. Clips on one track may overlap in time; a later clip in the list draws over an earlier one. Audio tracks can be muted. Free-form tracks are later work.
- **FR-E8** Clips move by dragging, trim at the right edge within their source, split at the playhead (the second half loses any caption link), delete (with linked captions), snap to clip edges, the playhead and the start and end, and the timeline zooms and scrubs by frame. Items from the bin are added at the playhead; layers drag on the canvas, which sets a keyframe when the clip has keyframes.
- **FR-E9** Undo and redo cover every document change in the session, at least 50 steps (the design) and up to 200; slider drags coalesce.
- **FR-E10** The document's length is the end of its last clip; the ruler shows at least 30 s; the export runs to the end of the chosen range.

### Characters and media

- **FR-E11** **Import media** accepts PNG, JPEG and WebP images (a PNG with transparency becomes a character layer), MP4, MOV and WebM clips, MP3, WAV, M4A and OGG audio, and SRT captions. Files are checked (image opens, media has a duration) before they join the project, and a video gets a 540p proxy and an audio file a waveform in the background.
- **FR-E12** **Save to library** on a character: name, generated thumbnail, the PNG and its provenance. A PNG without transparency saves with a note that background removal is later work. The clip then shows **Saved in library**.
- **FR-E13** The media bin lists **Project media** (the project's visuals, narration clips, music, charts, imported files and AI takes, newest first) and **Library** (characters and rendered clips). Each item adds at the playhead on its track: pictures on Background, characters on Characters, titles on Titles, narration on Narration, imported audio on Sound effects, music on Music. (Addition: a sound's **♪** adds it on Music instead, and the Inspector's **Track** moves any sound between Narration, Sound effects and Music.)

### Animation and effects

- **FR-E14** A keyframe is a full pose (X, Y, scale, rotation, opacity) at a frame relative to the clip's start. Between keyframes every value interpolates linearly; before the first and after the last the pose holds. A clip without keyframes uses its own pose. Easing curves are later work.
- **FR-E15** Motion presets write keyframes when applied and replace the clip's existing ones: **Slide in** (from off-screen left over 20 frames), **Bounce** (a drop with two smaller bounces over 28 frames) and **Fade** (15 frames in and 15 out).
- **FR-E16** Effects are toggles with fixed settings: **Tint** (a warm sepia tint) and **Drop shadow** (a soft shadow below the layer). Both render identically in preview and export.
- **FR-E17** Titles are clips without a file: text, drawn bold in the bundled font with a soft shadow, at 6.5 % of the canvas's smaller side, centred on the pose. They transform and animate like any layer.
- **FR-E18** (Addition.) A Background clip that starts where the previous Background clip ends can have a transition in: cross-fade, dip to black, dip to white, a wipe or a slide, over a chosen number of frames. The import maps the pipeline's other effects (circle, zoom, blur, pixelate, radial) to a cross-fade and says so.
- **FR-E19** Pictures on Background fit the canvas by cover; characters keep their aspect ratio at 36 % of the canvas width; scale multiplies either.

### AI generation

- **FR-E20** Styles: Cartoon, Anime, Realistic and Custom. A style is prompt guidance added to the prompt; the project keeps its style, each request can change it, and the channel can carry a default later. The style never changes the script or the channel profile.
- **FR-E21** Generate stills or short clips from a prompt, or animate a selected character or background still, through the existing fal.ai models and `generate_ai_visual`. Takes default to 3 (the design) and can be 1 or 2 (addition). A **Character** is made from its description, named, drawn on a plain background, cut out of it, cropped to the figure and kept in the library with its voice; it defaults to 1 take ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A56, TASK-092). Its note says that it is one picture, whose mouth does not move, and that the Assistant draws a character that talks (FR-A60, TASK-096).
- **FR-E22** Before a paid request show the provider and model, the source, the expected output and size, the estimated cost (`AI_IMAGE_COST`, `AI_VIDEO_COST`, `AI_ANIMATE_COST` times the takes) and the project's spend so far; record the spend in `costs.json`; keep every take in the project's `ai/` with its style, prompt, model and settings, so it appears in Project media and in other projects' AI picker.
- **FR-E23** Only ticked takes reach the timeline, at the playhead one after another; the rest stay in Project media.

### Audio

- **FR-E24** Audio clips have volume (0 to 100 %, linear), fade in and fade out (0 to 60 frames); tracks can be muted. (Solo is later work.)
- **FR-E25** The server computes a peak waveform per audio asset (one value per frame) for the timeline, cached in `editor/waveforms/`.
- **FR-E26** The export mix sums the clips with FFmpeg at their volumes and fades and normalises the whole to the pipeline's −14 LUFS; the preview mix applies the same volumes and fades in the browser.
- **FR-E27** Imported narration keeps its word timings for captions; imported music takes a volume matching the pipeline's loudness-matched level. Ducking was not applied in the editor's mix in the first release; since TASK-048 the music dips under the narration by the edit's depth (`EDITOR_DUCK_DB` for an import with `MUSIC_DUCKING` on, set per edit in a music clip's Inspector), in the preview and the export alike.

### Captions

- **FR-E28** A caption is a clip on Captions with text and a start and length in frames. A caption linked to a narration clip keeps its offset from that clip's start: it moves with the clip, and the part beyond the clip's trimmed end is hidden, not deleted. Deleting the narration deletes its captions; splitting it unlinks the captions after the cut.
- **FR-E29** Import narration captions from the pipeline's word timings with the existing cue limits (8 words, 42 characters), linked to each narration clip; import an SRT as unlinked captions; edit text in the Inspector.
- **FR-E30** The export writes `captions.srt` beside the video; **Burn in captions** draws them in the picture in the caption style the preview shows (a dark rounded box, bold white text, near the bottom).

### Preview

- **FR-E31** The browser draws the playhead's frame on the canvas from the same document: the Background clip under the playhead (the latest in the list when several overlap), then Characters, then Titles, each with its pose, opacity, effects and transition, and the current caption; sound plays through Web Audio with clip volumes and fades and track mutes, clocked by the audio context.
- **FR-E32** Video assets get a 540p proxy (`EDITOR_PROXY_HEIGHT`) made in the background when they join the project; the preview uses it when present and the original until then. The export always uses originals.
- **FR-E33** (Addition.) A finished export plays in the Export dialog and on the Video tab, which is the frame-accurate check of what the browser approximates. An edit that has a finished export shows **Last export** in the Editor's bar, which opens the newest one in that dialog at once, and each export on the Video tab has **Play** beside its downloads (TASK-135): until then an export made earlier was found only under the Export dialog's render button, and the Video tab could only download it.

### Export

- **FR-E34** Layouts 9:16 vertical (1080×1920) and 16:9 landscape (1920×1080), H.264 at the pipeline's encoder settings, AAC 192 kb/s, the whole timeline or the selected clip's range, optional burned-in captions. Each export is a folder `editor/exports/<id>/` with the document snapshot, the settings and status, `video.mp4`, `captions.srt` and a thumbnail frame; its name is "Export r*N*" after the revision rendered.
- **FR-E35** The picture renders in chunks of about 5 s, each cached by the hash of what it shows, so a change re-renders only the chunks it touches and an interrupted export resumes. Chunks are joined without re-encoding; the mix is added last. Progress shows as a percentage.
- **FR-E36** **Save as reusable clip** puts the finished export (picture and sound) into the library with provenance from the clips it contains; the button then reads **Saved to library**.
- **FR-E37** The Video tab lists the project's exports with downloads and publishes; an export never overwrites the scene workflow's `final.mp4`.
- **FR-E84** An export has a size (TASK-140; [HIDEF_PLAN.md](HIDEF_PLAN.md)). A 16:9 export is made at 1080p (1920×1080), 1440p (2560×1440) or 4K (3840×2160), chosen beside the layout in the Export dialog; a 9:16 export is 1080×1920. The dialog says the pixels and, before anything starts, about how long the export takes on this computer, from its own earlier exports ("A rough guess" where none was timed at that size), less what an earlier export at that size left; it opens on the size of the edit's last export of that layout. The size belongs to the export, not to the edit: poses stay percentages, the preview and the proxies do not change. The compositor works at the export's size: titles, captions and shadows are drawn at it, and a picture enlarged on a larger canvas is scaled with a sharper filter; what the app can make again is made at the size (FR-E85), and pictures and clips are scaled up from the size they were made at. At 1080p an export's frames are byte for byte what they were. There is one table of sizes, in Python, sent to the browser with the edit. An export's record holds its size, width, height, frames a second and codec; its thumbnail is at most 1280 pixels on its longer side; each size keeps its own chunks, whose key holds the encoder's settings. At a larger size each encoder gets its share of the processor's threads and fewer chunks are made at once where memory is short. An export wider than 1920 pixels is refused as an Instagram Reel, with what to do.
- **FR-E85** At a larger size, what the app makes is made at that size (TASK-141; [HIDEF_PLAN.md](HIDEF_PLAN.md)). A chart and a drawing are drawn again from their data, and a drawn character's parts and mouth shapes are drawn larger in the same proportion; the larger files are kept beside the edit by their keys, and the edit, its preview and its proxies do not change. The data is used only where it draws the very picture the edit shows: a picture changed after it was made is scaled up instead. A 3D scene keeps a render for each size it was asked at. The Export dialog says what is drawn at the size, and offers **Render the 3D scenes at this size first** with their number and their time: one job on the renders' queue, with its frames counted and Stop, that leaves the video free, keeps its frames when stopped and goes on from them, and queues the export by itself when the scenes are rendered. Without it, and for a scene that is out of date in the edit, the scene's clip is scaled up. The dialog lists what will be scaled up, at any size: each picture, clip and 3D scene shown larger than it is, with its own size and by how much. The export that follows a render is of the edit as it is then. An export's record says how many things were drawn at its size and how many 3D scenes were rendered at it.

### Publishing

- **FR-E38** Publish a completed export to YouTube through the existing sign-in: title and description from the script when there is one (editable; a description Claude wrote for this export takes the script's place, FR-E66), tags and category from the script and channel, the channel's language, visibility (private default; Public and Scheduled need the ticked confirmation and Scheduled a date and time), captions from the export, the export's thumbnail frame, and the synthetic-media disclosure locked on when any clip is AI-generated. Credits come from the export's media. A 9:16 export is described as a YouTube Short.
- **FR-E39** The export folder records the publish: request, status (`uploading`, `uploaded`, `unknown`, `failed`), video id and URL. After a failure where the file may have reached YouTube, the status is `unknown` and another attempt is refused until the creator confirms in YouTube Studio or pastes the video URL.
- **FR-E40** (Addition.) Instagram Reels and TikTok: the vertical export's **Download MP4** and **Copy post text** (title, the description's first paragraph, credits, the AI disclosure, hashtags). Direct Reels posting is FR-E51 (milestone 3); TikTok stays download-only.

### Direct Reels posting (milestone 3)

- **FR-E51** **Post to Instagram** in the Export dialog posts a finished export as a Reel through Meta's Instagram Platform with the token in `.env` (`INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_USER_ID`; `INSTAGRAM_API` names the login, Instagram Login or Facebook Login for Business). The Publish screen shows the account the token belongs to and its posting quota (the eligibility check, also made from Settings with **Check the account**), the caption (the post text, 2,200 characters and 30 hashtags at most), whether the Reel also shows in the Feed, and the AI label, locked on when the export uses AI media. The video reaches Meta as a resumable upload from this computer or, with Instagram Login, from a public link on fal.ai's storage (`INSTAGRAM_UPLOAD`). The export folder records the post (`instagram.json`: `uploading`, `processing`, `posted` with the media id and link, `failed`, `unknown`); after an unknown answer another attempt is refused until the creator confirms in the Instagram app or pastes the Reel's link. What Meta would refuse (under 3 seconds, over 15 minutes, over 300 MB) is said before anything is sent. Posting costs nothing; Meta allows 100 API posts per account in 24 hours.

### Character rigs (milestone 3)

- **FR-E41** **Assemble character** in the bin makes a character rig from the ticked pictures of the edit (its transparent PNGs ticked first): each becomes a part with a centre, a width, a pivot and, optionally, a parent part it follows. Parts draw back to front in their order, which **Further back** and **Further front** change. A rig goes on Characters, is laid out like a character picture (its box at 36 % of the canvas width) and moves, animates and takes effects like one.
- **FR-E42** A pose turns parts about their pivots and moves them, in their parent's frame; a part that follows another turns and moves with it. Poses are saved on the rig by name; **Rest** is every part as placed. The Inspector's **Poses** section makes, edits and deletes poses for the picked part.
- **FR-E43** A rig's clip holds pose keys (**Set <pose> at <time>**), shown as orange markers on the clip: the character blends linearly from one pose to the next, holds before the first and after the last, and splitting or trimming keeps the keys in range. Preview and export compute the same part layout, specified by shared test vectors like the pose maths.
- **FR-E44** **Save to library** on a rig saves its parts' files, its poses and a thumbnail at rest; adding it to another video copies the parts as that video's pictures and the rig as its own asset, with provenance. Credits and the AI disclosure count a rig's parts.
- **FR-E45** A part can be a mouth: beside its own picture (the closed mouth) it takes a picture for **Small**, **Open** and **Round**. A rig's clip speaks through one mouth part and follows the narration playing or one chosen narration clip. The mouth shape at a frame comes from the narration's word timings (the pipeline's per-character alignment): a, e, i, y open; o, u, w round; m, b, p and silence closed; other letters small. No timings, no narration playing, or Narration muted means closed. Preview and export agree, specified by shared vectors.
- **FR-E46** Mouth shapes travel with a rig through the library and are credited with it; new word timings or a muted Narration re-render the affected chunks.
- **FR-E65** A character can be drawn from a description in simple shapes (the Assistant's `draw_character`, [ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A42): each part is drawn smooth, at four times the size and then shrunk, and cropped to its own shapes, so the rig's parts line up as drawn, with their pivots, parents, mouth shapes and poses. Its pictures are `CHARACTER_SIZE` pixels along the drawing's longer side (1024; 256 to 2048, Settings → Editor), say "drawn by Claude", and count as AI-made in the credits and the disclosure. It is saved to the library as well. The bin shows a rig by its widest part.
- **FR-E66** A character (a rig, or a picture on Characters) has a voice of its own ([PRD.md](PRD.md) FR-7c). The Inspector's **Voice** section shows it, **Choose…** opens the voice picker, **Narrate as …** opens Narrate with it speaking, a voice the narrator or another character already speaks in is pointed out, and for a character from the library **Keep this voice in the library** keeps it for the next video; the library gives a character's voice to each copy. **Narrate with AI** asks **Who says it**: the narrator, or one of the characters, each with its voice; the estimate and the job are in that voice. A character without one is given a voice from Settings' character voices when it first speaks, never the narrator's or another character's, and keeps it. The narration names its speaker, and a mouth can follow **Its own lines**: only the narrations its clip's character speaks move it. A mouth that follows the narration playing never moves with another character's line, only with the narrator's and its own ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A57, TASK-093). Preview and export agree, specified by shared vectors.

### Templates (milestone 3)

- **FR-E47** **Save as template…** saves the edit into the library as a template: its clips, canvas, style and muting, the media files its clips use (a rig's parts and mouth pictures, a narration's word timings), a name, a note and a thumbnail of the middle frame. The library lists templates with the other items; a template is removed like them, and the videos made from it keep their copies.
- **FR-E48** A video starts from a template on the Start screen (**From a template**) or from the Videos page's **New animation** form (**Template**): the template's clips and media become the video's own copies on the template's canvas, with the template and its source video in each asset's provenance. An edit that already has clips is replaced only after a confirmation and is kept as a revision.

### Background removal and touch-ups (milestone 3)

- **FR-E49** **Remove background…** on a picture of the edit shows the provider and model (`AI_REMOVE_BG_MODEL`), the source, the expected output and the estimate (`AI_REMOVE_BG_COST`) before anything is sent, then has fal.ai cut the picture out of its background. The cut-out joins Project media as a new transparent picture that keeps the original's credit, licence and AI status and records the model and the job; the clip shows it instead; the original stays. The spend is recorded; a failed job says why.
- **FR-E50** **Touch up…** opens the picture on a canvas with an eraser and a brush (size, colour), **Undo** and **Save as new picture**: the drawing joins Project media as a new picture in the clip's place, with the original's credit. Nothing leaves the machine.
- **FR-E52** **Cut out characters…** (✂ in Project media, or the Inspector of a picture) finds the figures on a sheet of characters (transparent, or on one plain colour) and boxes them in reading order; the creator adds, removes or lays a grid of boxes, and **Add N pictures** makes each box a picture of its own in Project media, numbered after the sheet and credited like it, optionally with the plain background around each figure made transparent (enclosed spots of that colour stay). One revision; the sheet stays.
- **FR-E53** In **Cut out characters…**, **Remove with AI** cuts each box out of its background with fal.ai's matting model (`AI_REMOVE_BG_MODEL`), for characters on a busy background. The dialog shows the model and the estimate (one `AI_REMOVE_BG_COST` per box) before anything is sent, and the job's stage while it runs. The cut-outs join Project media as transparent pictures numbered after the sheet, credited like it, recording the model and the job; each request is recorded as spent. A failure part-way keeps the pictures already paid for and says which box failed; trying again sends only the boxes not yet cut out.
- **FR-E54** On a busy sheet, **Find with AI** has fal.ai cut the whole sheet out of its background once (one `AI_REMOVE_BG_COST`, shown on the button); the transparent sheet joins Project media and the dialog moves to it with the figures found, so each becomes a picture for free.
- **FR-E55** A **flip-book** is a picture made of pictures of the edit shown in turn at a rate (pictures a second, up to the frame rate) from the clip's start: **Make a flip-book** in the bin ticks them in the order they play and names it; the Inspector sets the rate; the preview and the export show the same picture at every frame.
- **FR-E56** **Narrate with AI** in the bin has ElevenLabs read typed text in the channel's voice (or the default), estimated first in characters (priced when `ELEVENLABS_COST_PER_1K` is set) and started only when ElevenLabs is set up; the sound and its word timings join Project media as a narration and land on Narration at the playhead, so a speaking character and linked captions follow it like the pipeline's narration.
- **FR-E57** A sound on Narration without word timings offers **Find the word timings…**: ElevenLabs speech-to-text (`ELEVENLABS_STT_MODEL`) times every character, estimated first in minutes of sound (priced when `ELEVENLABS_STT_COST_PER_HOUR` is set) and only when ElevenLabs is set up; the timings move a speaking character's mouth, and the words can become captions linked to the clip.
- **FR-E58** Each sound track has **Solo** beside Mute: pressed, that track is heard alone and the other sound tracks are muted; pressed on the track already alone, every track is heard again. It is one undo step and part of the document, so the export plays what the preview played.
- **FR-E59** A Character or Background clip has **Flip horizontal**: the picture is mirrored about its centre before the clip's rotation; a character rig's parts are mirrored across its box, their poses turning and moving the other way; the preview and the export agree.
- **FR-E60** Clips that overlap in time are told apart: a track grows into lanes that read front to back from the top; every clip with a file carries a strip in a colour stable for its asset, a picture clip a thumbnail; a layer on the canvas shows its name in that colour on hover and when selected; a click on the layer already selected reaches the one beneath it.
- **FR-E61** A picture clip's **Layer order** lists the layers of its track at the playhead front to back and moves the clip past the next one with **Bring forward** or **Send back**, in the preview and the export alike; **Dim the other layers** fades every other character and title in the preview while one is edited, and is never saved.
- **FR-E62** With a picture clip selected, the line through its keyframe positions is drawn over the canvas with a dot at each keyframe: a dot dragged moves that keyframe (one undo step), a dot clicked moves the playhead to it. **Draw a path…** takes points on the canvas, a click each or a freehand stroke reduced to its corners (at most 24), and **Finish** writes them as the clip's keyframes spread evenly over its length at its current scale, rotation and opacity, replacing the ones it had; **Cancel**, Esc or choosing another clip drops them.
- **FR-E63** **Walk across** (a motion preset) sends a layer from off the canvas on the side it is nearer to across to the other over the whole clip and, on a character or a background, ticks **Face the way it moves**: the layer is mirrored while its keyframes carry it to the left. **Turn along the path** turns a layer to its direction of travel; with **Face the way it moves** the turn is measured from the way it faces, so a walker leans into a slope. The preview and the export agree through shared vectors.
- **FR-E64** A picture uploaded to fal.ai to animate is fitted to the video model first: transparency on white, enlarged to at least 300 px a side, white margins when it is more than 2.5 times as tall as wide or the reverse, at most 1920 wide otherwise; the Animate dialog says so before the paid request.

### Charts (TASK-109)

- **FR-E65** **Chart** in the bin makes a chart for the edit, drawn by the app from its numbers, exactly and free, in the edit's own size (16:9 or 9:16).
  - **The dialog** is the chart's dialog of the Visuals tab (PRD FR-17): a title, a unit, 2 to 8 values, the kind (bars, columns, a line, a pie, a ring), the look, what is behind it, and whether it builds up, with the preview drawn as the edit will show it. In the Editor it also has **Its clip is N seconds long** (2 to 60, 8 to start with; never shorter than the build and half a second of the whole chart), and for the background **A picture of the edit…** (up to 40 of the edit's pictures, never a chart; kept softened and dimmed, as a scene's picture is; the route behind it also takes a clip, which the Assistant may give).
  - **What it becomes:** a still chart is a picture asset ("Chart · Ring · 1920×1080"); a chart that builds up is a video asset ("Chart · Columns · builds up · 0:05") in which it builds up and then stays whole. Its provenance is "Your chart · made from your numbers". **Add to the edit** saves the edit first, adds the asset to Project media and places it at the playhead on the Background track.
  - **Kept, and changed:** the chart is kept beside the edit (`editor/charts/<asset id>.json`: the chart and its clip's length). **✎** on its bin item and **Edit chart…** in the Inspector open it again with its numbers; **Save changes** draws it again in place: the same asset, a new file, so every clip of it shows the new chart and an earlier revision keeps the earlier file. A chart stays the kind it was made as (the tick for building up is fixed when it is opened again), since its clips on the timeline are of that kind. An item that was not made as a chart here is refused: "That item was not made as a chart here, so it cannot be changed as one".
  - **The preview follows:** a clip's small copy for the preview (`editor/proxies/`) is made again when its chart is drawn again; a copy still being made is waited for first (`editor.forget_proxy`).
  - **Routes:** `POST /api/projects/<slug>/editor/chart` (`chart`, `length`, `replace`; refused while a job runs, and when the video has no edit yet), `GET /api/projects/<slug>/editor/chart/<asset id>`, and `POST /api/projects/<slug>/chart/background` with `{"asset": id}` for a picture or a clip of the edit. The Editor's payload lists the charts made here (`charts`).

  *Added on 2026-12-11: the creator asked "Can we also add chart in the editor mode". Found on the way: a chart's clip drawn again kept its old preview (the bin said "Line" while the frame showed the columns), and in an upright edit a bar chart used a third of the width, a line's first number ran into the axis, and a pie left the lower part of the frame empty. All were fixed in this task.*

### A description for an export (TASK-110)

- **FR-E66** **Write with Claude** on the Publish screen writes a finished export's YouTube description from the export itself.
  - **What it is written from:** what the export says, in order: its captions, or the texts its Editor-made narrations were read from, whichever holds more; the script's narration when it has neither. And the words it shows: its titles. Only clips inside the export's range count (`editor.export_said`).
  - **What is written** is the description of PRD FR-20: Claude's parts put together by the app with the creator's closing line and hashtags, in the channel's language and for its audience.
  - **Kept with the export** (`description.txt` in its folder); the script's description is not changed. From then on the Publish screen starts with it, followed by the export's credits and the AI note, the hashtags last and whole within 4,900 characters; the export's `defaults.written` says so and the button reads **Write again with Claude**.
  - **Paid, and asked first:** job `editor_describe` with `export`; its estimate is "Claude: write the description (about $0.01)". The page shows the estimate in a confirmation, which also says that the text in the box is replaced when there is one. While it is written the button reads **Writing…** and the upload button is off. Done, the box takes the new text and a note says to read it before uploading. A failure is shown on the form ("The description could not be written: …") and the box keeps its text.
  - **Refused, nothing started:** an unknown export; one that is not finished ("Only a finished export can get a description"); one with no narration, captions or titles and no script to fall back on; no Claude key.
  - **The box** is as tall as its text, counting lines as they wrap in the form's column (6 to 24 rows), so the hashtags on the last line are in sight.

  *Added on 2026-12-11: the creator asked "Gemerating youtube kind of description should also be available". An animation made in the Editor has no script, so its Publish screen opened with the credits only.*

### An edit's own details and thumbnail (TASK-149)

- **FR-E90** An edit keeps its own title, description and tags, as a script keeps a scripted video's.
  - **Kept with the edit** (`editor/details.json`), not with one export: every export's Publish screen starts with them, and so does the text for a Reel or a TikTok (its title and its hashtags). A details file that cannot be read is kept under another name beside it, never written over.
  - **Kept as they change:** the Publish screen's Title, Description and Tags are kept when a field is left. Nothing is drawn again, so typing elsewhere goes on; a refusal is said in a toast and the field stays as typed. When the form is drawn again before a field is left (the channel's answer arrives, a thumbnail is made), what was typed in it is kept first. **Tags** is a new field: words with commas between them, read back as they were kept (tidied, none twice). A Short also gets the tag Shorts by itself, which the field does not show.
  - **A kept description and the credits:** the box holds the whole description, the credits and disclosures included (FR-E66). The text is kept with the credits of the export it was typed on. On another export those lines give way to that export's own: taken out when it credits nothing, put before the hashtags when the kept text had none (`editor.with_credits`). Credits the creator rewrote by hand are no longer found, and stay as typed on every export.
  - **Claude's description** of an export (FR-E66) becomes the edit's: the next export starts with it, with its own credits. Claude is told the edit's own title.
  - **Emptied, each goes back** to what every export starts with: the video's name, FR-E66's description, the script's tags.
  - **Limits, refused in words:** a title of 100 characters, a description of 4,900, thumbnail text of 60, tags that are not words, a moment that is not a number of seconds. A refused change keeps nothing of what came with it. A video with no edit yet is refused.
  - **The upload** sends the form's title, description and tags; started without them, it sends the edit's kept ones.
  - **An episode of a series** (PRD FR-35) is offered on the form as it is on the Script tab: **Add to the title** and **Add to the description**, added to the fields as they stand and kept like any other change.
  - **Routes:** `PUT /api/projects/<slug>/editor/details` (any of `title`, `description`, `tags`, `thumbnail_text`, `thumbnail_at`; `export` names the export whose screen the change was made on, and the answer is then that export as the screen shows it). An export's `GET` carries `details` beside `defaults`. Job `editor_publish` takes `tags`.
- **FR-E91** An export's thumbnail is made and changed as a scripted video's is. Whatever the export's size (FR-E84), it is at most 1280 pixels on its longer side, with words and without.
  - **The words:** the edit's thumbnail text is drawn on the frame as a scripted video's thumbnail carries its words (`render.thumbnail_words`, which both use: yellow capitals with a black outline over a dark fade, three lines at most), and the picture is 1280 pixels on its longer side. On an upright export the fade comes from the bottom and the words stand in the lower part, smaller when wide letters would not fit the width. Without text the thumbnail stays the export's own frame, at the export's size.
  - **The moment:** a slider on the Publish screen chooses the second of the export the frame is read at. Without one it is a third of the way in, where an export takes its frame, and **A third of the way in** goes back to that. A moment past the end is read just before the end, and the screen names the export's end for it; what the edit keeps stays until the slider moves.
  - **Kept with the edit:** the words and the moment are the edit's. When an export finishes, its thumbnail is made with them by itself and the log says so; a failure there is logged and leaves the export's own frame, and the export is finished all the same.
  - **Save and update** on the Publish screen's **Thumbnail** card keeps the words and the moment and makes this export's thumbnail again. It is free and needs no job: FFmpeg reads one frame. The card shows the picture large enough to read the words.
  - **Out of date:** `thumbnail.json` beside an export's thumbnail records the words and the moment it was made from. When the edit's differ, the card says "Update the thumbnail to include: Thumbnail text changed" or "The moment it is taken from changed", as a scripted video's thumbnail is marked. An export from before this task reads as made without words, a third of the way in, which it was.
  - **Used:** the picture is the export's `thumbnail.jpg`: what the upload sets as the video's thumbnail, and what the library shows for a saved render. After an upload the card shows the picture and nothing to change, since YouTube has its copy.
  - **Route:** `POST /api/projects/<slug>/editor/exports/<id>/thumbnail` (`text`, `at`; refused for an unknown or unfinished export, for one that is on YouTube or whose upload is not settled, and without FFmpeg). An export's `GET` carries `thumbnail` (`text`, `at`, `second`, `length`, `outdated`, `changes`).
- **FR-E92** A video without a rendered thumbnail of its own shows its newest finished export's. An animation's card on the Videos page, its row on a series' page and a series' card have a picture from its first export on; a scripted video's own thumbnail still comes first, and the Video tab's Thumbnail panel shows only that one (`thumbnail_of_export` says when the picture is an export's).

  *Added on 2026-12-23: the creator asked "In the editor mode, I want it to description and thumbnail like the creator mode video". An edit's title and description were typed anew on every export's Publish screen and were gone when the screen was left; it had no tags; its thumbnail was a bare frame with no words and no choice of moment; and an animation's card had no picture.*

### 3D scenes (TASK-115 onwards)

Shots in 3D that Blender renders on the creator's computer and the Editor places as clips, planned in [SCENES_3D_PLAN.md](SCENES_3D_PLAN.md).

- **FR-E67** Blender is an optional program on the creator's computer, found and checked by the app (TASK-115).
  - **Found:** where `BLENDER_PATH` says and nowhere else when it is set (a Mac's Blender.app stands for the program inside it); else `blender` on the PATH, then the usual places for the system. Blender 4.2 or later is needed; on an Intel Mac that is 4.5 LTS, the last one made for it.
  - **From WSL** (TASK-129): when the app runs in WSL, a Linux Blender is looked for first, then Windows' own in its Program Files (`/mnt/c/Program Files/Blender Foundation`, the newest version first); `BLENDER_PATH` may be written as Windows writes it (`C:\...\blender.exe`) or as WSL does. Windows' Blender is a Windows program and cannot read a Linux path, so the app gives it every path in Windows' form (`wslpath -w`: `C:\...` on a Windows drive, `\\wsl.localhost\<distro>\...` for WSL's own files): its script, the files it is given, and every path inside a job (each model, each frame to write, a scene's Blender file). Open in Blender opens Windows' Blender on the scene's file the same way. While it renders, Windows' Blender keeps Windows and its display awake. Not yet tried on a Windows computer.
  - **Said:** Settings → **3D scenes** has the switch (`SCENES_3D`, off to start with), where Blender is, and what was found: the version and its place, or one sentence about what is wrong with what to install and from where, and **Check again**. Settings → Setup has a Blender row.
  - **In nobody's way:** a missing, old or wrong Blender refuses only the jobs that need it (`editor_scene3d`, `editor_model`), each with what to do. It never refuses a Settings save and never stops another job or the command line.
  - **Checked for real:** `python pipeline.py --smoke --only blender --yes` renders one small frame and names the graphics card; it is free.
  - **Run safely:** Blender is started without its window, without the creator's add-ons and start-up file and without the network, on one of the app's own scripts; nothing the Assistant or a file says becomes code or a path for it.

  *Added on 2026-12-16: the creator asked for "3D scenes to the Assistant using Blender and all related feature" after a test render on their Mac.*

- **FR-E68** A 3D shot is written as data and rendered by one fixed script (TASK-116; no screen yet: the render job and the Assistant's tools use it from TASK-118).
  - **The data:** a set (`stage`: a kit of `park`, `beach`, `snow`, `room` or `plain`, a seed, items at marks, optional ground and sky colours), a `cast` of up to 6 characters (a name, a 3D character by its id, a colour, the mark it starts on, the way it faces), `seconds` (1 to 20), a `camera` as a framing (`frame` wide, medium or close; `on` names, or nobody for the whole stage; `angle` front, left, right, high or low; `move` none, push_in, pull_back, pan_left, pan_right or follow), up to 24 `acts` (who, at which second, and a clip of its model, a mark to go `to`, a way it `faces`, a feeling it `feels`, `for` how long), and a `look` (soft).
  - **Places are marks:** `far_left`, `left`, `centre`, `right`, `far_right` across and `front`, `middle`, `back` in depth, with `off_left` and `off_right` out of the frame for entrances and exits. Every mark is inside a wide shot of the stage in 16:9 and in 9:16; an upright stage is narrower. Nothing in the data is a coordinate, a path or code.
  - **Refused before anything is built,** each with where it is ("acts.2.clip: 'Moonwalk' is not a clip of Pip's model (Dance, Idle, …)"): an unknown character, clip, expression, mark, kit, item, look or field; a name cast twice; two characters starting on one mark; an act at or after the shot's end, or with nothing to do; a camera that follows nobody; a value out of its limits.
  - **Worked out by the app:** a walk is a straight line at the model's pace that ends before the character's next act, facing its way, then the way asked; a clip loops, holds or plays once by its name unless `for` says how long; an expression comes and goes over a fifth of a second; the camera stands where what it frames fits with a margin, for the frame's shape.
  - **The report, without a render:** each character at the start, the middle and the end (its box in the frame, how much is inside), each walk's times, and what is worth fixing in words: a character partly outside or small in the frame, hidden behind another, two in the same place at the same time, a walk that must hurry or is cut off by the shot's end, a model with no walking clip.
  - **Rendered** as a draft (640 px on the longer side, 4 passes) or a final (the frame's size, `SCENE3D_SAMPLES` passes): Blender writes each frame as a picture, the app encodes them once as the Editor's other clips are encoded. A shot whose clip exists is not rendered again; a render that was stopped or failed goes on from its last whole frame; `SCENE3D_STEP` 2 renders every second frame and shows each twice; a render that prints nothing for `SCENE3D_STALL` minutes is ended.
  - **Free, and recorded:** each render is an entry of "This computer" in the costs with its frames and seconds, which the next estimate is worked out from (until one is recorded: a second a frame at 1920×1080 and 16 passes).
  - **A sample character** comes with the app: a robot with 14 clips and 3 expressions (CC0; its credit is in `videogen/blender/assets/README.md`).

- **FR-E69** A 3D character joins an edit from a `.glb` file, or as the sample robot (TASK-117).
  - **Added** with **3D character** in the bin (shown while 3D scenes are on) or by importing a `.glb` (up to 50 MB). It is a job: Blender reads the model's movement clips with their lengths, its expressions and its size, and draws its portrait. The sample robot needs no reading.
  - **How it may be used is asked first:** I made it or own it; free to use without credit (CC0); or free to use with credit, with the credit's line as the model's page asks for it. The answer is kept with the character, and a credit reaches the description of a video that shows it.
  - **In Project media** it shows its portrait and what was read ("3D character · 14 clips · 3 expressions"). **…** opens its dialog: each clip with its seconds and how it plays, its expressions, the clips it walks and stands about with, its voice (**Choose…**, as for any character; **Narrate as …**), and **Save to library**. It is never placed on a track; it is cast in 3D scenes.
  - **A character like the others:** it has a voice of its own, may be the speaker of a line, and is in the library as "3D character" with its clips, portrait and voice; added to another video it is that video's own copy.
  - **Refused, with the reason:** a file that is not a `.glb` or not glTF inside, one Blender cannot read or that has no shape, one over the limit, a missing licence or credit line; and, with what to do, 3D scenes switched off or Blender missing.

- **FR-E70** A 3D scene is a clip of the edit that Blender renders on this computer, and renders again in place (TASK-118).
  - **What it is:** a shot's data kept beside the edit, and, once rendered, an ordinary clip in the edit's own size in Project media and on Background. Lines, captions, music, titles and transitions stay the Editor's. Its provenance says it was rendered on this computer, and carries the credit lines its characters' models ask for, so they reach a post's text and a description.
  - **A render has a queue of its own:** one render at a time, beside every other job. It does not make its video busy: the edit is changed and saved, narrations are made and exports run while it renders. A scene is rendered by one job at a time.
  - **Time is its price:** before a render the app says how many frames it will render and about how long that takes here, from this computer's own recorded renders at that size (a second a frame at 1920×1080 until one is recorded). A render estimated longer than `SCENE3D_CARD_MINUTES` (2; Settings → 3D scenes; 0 = every render) waits for **Confirm**, as paid work does; drafts and short renders start at once.
  - **Stop** ends Blender and keeps the frames it finished. A stopped render is not a failure. **Render again** goes on from those frames, and so does a render that the web interface's stopping cut off (offered again with **Try again**).
  - **Draft and final:** a draft is 640 pixels on its longer side at 4 passes, to see the shot move in under a minute; the final is the edit's size at the passes set in Settings. The clip says which it is.
  - **Rendered again in place:** the clip on the timeline stays where it is and shows the new render (cut short when the shot got shorter); the preview's small copy is made again. A render that would change nothing renders nothing.
  - **The Inspector** of a 3D scene's clip says who is in it, how it was rendered and how long that took, and, when it is out of date, why (its camera was changed after it was rendered; its character is no longer in the edit). Its buttons are **Draft**, **Render again**, **Stop** with the frames counted while it renders, and **Ask Assistant**.

- **FR-E71** A 3D character shows that it speaks, and its scene follows its lines (TASK-121).
  - **The lines** are the narration clips under the scene's clip whose speaker is one of the shot's 3D characters. They are read when a render starts. A narrator's line moves nothing.
  - **As the model allows:** a mouth with shape keys opens and rounds by the line's letters; else a jaw bone opens; else the model's talk clip plays; else its head nods while it speaks. The sample robot nods. A 3D character's dialog says which ("In a 3D shot, it has no mouth, so it nods while it speaks.").
  - **The shot lasts until its last line** (half a second after it) when that is longer than the shot asks, up to 20 seconds. A clip that showed the whole shot grows with it, up to the next clip on its track.
  - **Out of date by its lines:** a line voiced again, moved, trimmed or removed after the render makes the scene out of date, and the Inspector says why. **Render again** brings it up to date in place.

  *Added on 2026-12-17. Seen with the sample robot's nod only: a mouth, a jaw and a talk clip are tested as data, without a model that has one.*
- **FR-E72** A 3D character acts smoothly, and may hold a thing (TASK-122).
  - **Walking:** a character walks at the pace of its clip's steps, read when it is added. With less time it steps faster, up to twice; past that the shot's warning says its feet slide.
  - **From one clip to the next:** a clip eases into the next over 0.2 seconds. After a clip that plays once, its last pose is kept: sat down, a character stays sat until it gets up.
  - **A turn** takes as long as its angle, 0.3 seconds a quarter turn.
  - **A thing in a hand:** a ball, a balloon, a flower, a flag or a cup, in the left or right hand, for the whole shot. It stays upright and goes where the hand goes.
  - **Its dialog** says which clips sit it down and get it up, and which hands can hold a thing. The two are found by their names; a clip named for getting up is one even when its name says where it sat (`Sit_Chair_StandUp`), and of several the one named most like the sit clip is taken (TASK-132). A character added before this task says nothing of hands, and holds nothing until it is added again.

  *Added on 2026-12-17. Measured in Blender and looked at as frames of a rendered shot; nobody watched one play. Tried with the sample robot only.*
- **FR-E74** A 3D character can be built from basic shapes (the Assistant's `build_character`, [ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A69; TASK-124).
- **FR-E75** **Add a 3D character** has a third way, **From a picture, with AI** (TASK-125): a picture of the edit is sent to fal.ai's picture-to-3D model (`AI_MODEL3D_MODEL`) and the answer joins Project media as a 3D character. The dialog shows the provider and model, what to expect and the estimate (`AI_MODEL3D_COST`) before anything is sent, and the button names the price. The character is AI-generated, and so is a shot that casts it. With a model that gives a skeleton (Meshy) it has a walk and a run; without one it stands, and slides when it moves. It needs fal.ai and 3D scenes. If a step after fal.ai's answer fails, what was downloaded is kept in the video's folder and the error says where.
- **FR-E76** A 3D shot with no place is a **3D layer** (TASK-126): its clip is clear around its cast and keeps that transparency (VP9 in a `.webm`; the asset says `alpha`). It is added to **Characters** at the size of the canvas, over what is on Background, and can be moved, scaled, faded and trimmed like any clip there. The export draws it over what is under it, and so does the preview, which plays the clip itself (no small copy); Safari shows black where it is clear. With nothing on Background under it, it shows on black. A `.webm` with transparency added by the creator is treated the same way. A scene on Background that becomes a layer moves to Characters when it is rendered again.
- **FR-E77** A 3D scene can be **opened in Blender** (TASK-127). The Inspector's **Open in Blender** writes the scene as a Blender file of its own (beside its data, its pictures inside it) when it has none, and opens it in Blender's own window on this computer; the app does not wait. A scene with a file is rendered **from the file** as the creator left it (the tick **Render from the Blender file**, on by default; Draft and Render again follow it), and says so ("from its Blender file"). It is out of date when the file was changed after the render, or is gone. **Write it again** replaces the file from the shot's data after asking, since what was changed by hand is lost. The clip keeps the shot's length and the edit's size. Refused while the scene is being rendered.
- **FR-E80** A 3D place has depth (TASK-136). Seven more kits (city, school, classroom, playground, space_station, farm, bedroom), each laid out as its place, and twenty more items, beside those of FR-E73. Outdoors the sky pales to the horizon, a sunset has a sun and a night a moon, what is far takes the horizon's colour, and the ground near the camera has grass, flowers and stones. The soft look has a rim light and shade where surfaces meet. What a seed scattered in the older kits stands where it stood. *Added on 2026-12-23; looked at as frames.*
- **FR-E81** A 3D shot's camera can show the place (TASK-137). `camera.frame` has `far` beside wide, medium and close: who it frames is about a third of the frame tall, in its lower part, with the place around. `camera.move` has `fly_in` (from 1.9 times as far and 14 degrees higher, never above the `high` angle, straight in to where a still camera stands) and `fly_out` (the same, leaving). *Added on 2026-12-23; looked at as frames.*
- **FR-E82** A 3D model stands in a set (TASK-139). An item of a shot's set is a kind from the list or a `model`, the id of a 3D model of the edit, with `size` (0.1 to 8 units tall) and `turn`: it stands still behind its mark, its foot on the ground. A thing built from basic shapes (the Assistant's `build_object`, [ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A77) is such a model: one piece with no clips, a 3D item in Project media, AI-generated, and so is a rendered scene that shows it. A scene whose item's model left the edit is out of date and says so. *Added on 2026-12-23; looked at as frames.*
- **FR-E83** A 3D character's postures, talk and face (TASK-138). When a model is read, a clip that gets into a pose is paired with the clip that goes on in it (`then`: sat, it sits about) and with the clip that gets up from it (`up`); a character off its feet that walks or plays another clip is warned of, with that clip. A model with a mouth that opens and a talk clip plays the clip while it speaks and stands about. Clips named skip, march, sneak or tiptoe go to a mark at their own pace. A clip's own face is played (a laugh), the shot's feelings and speech are added to it, and while a clip whose own expression is strong plays, that much of the shot's feeling makes way. A sofa's and a bed's tops are at a seat's height. A model read earlier is paired by its clips' names at once; what its clips do to the face is known when it is read again (Replace file). *Added on 2026-12-23; looked at as frames, on trial builds of the creator's reworked characters.*
- **FR-E78** A 3D shot's camera goes around what it frames, rises over it, and may have a shallow focus (TASK-131). `camera.move` has `orbit_left` and `orbit_right` (40 degrees around the middle of what it frames, level and at one distance) and `crane_up` and `crane_down` (22 degrees up over it, or down to it), beside the moves of FR-E68; neither goes further round or higher than the still angles, and what is framed stays inside the frame all the way. `camera.focus` is `deep` (everything sharp, the default) or `shallow`: the lens is sharp on what the camera frames, through a move too, and what is behind it and in front of it is soft. The app works out the lens's opening: as wide as keeps all of what is framed sharp, so a close shot of one character has the softest set behind it. A draft shows both. A scene saved earlier keeps a deep focus.
  - **What it is:** a body, a head, and an arm, a hand, a leg and a foot on each side, each a few balls, boxes, tubes and cones in plain colours, on a skeleton the app lays through its joints. Blender on this computer writes it as a `.glb` in some seconds; it costs nothing.
  - **In the Editor** it is a 3D character like any other: in Project media with its picture, with its clips, its voice and **Save to library** in its dialog, cast in 3D scenes and never placed on a track.
  - **Its clips** are made by the app: Idle, Walking, Talk, Yes and, with an arm, Wave. Its feet do not slide as it walks. A mouth it was given opens with its own lines.
  - **Its size:** it stands on the stage as tall as it was built (0.5 to 4 units; a grown character is 2). Any other model stands 2 units tall.
  - **Its provenance** says "3D character · built from shapes by Claude · AI-generated". A rendered 3D scene that casts it is AI media, so an export that shows it is labelled.
- **FR-E73** A 3D scene has a place, a time of day and a look (TASK-123).
  - **Places:** nine kits (park, beach, snow, room, plain, forest, desert, street, space) and fifteen items that stand at marks.
  - **The time of day:** day, sunset or night, which sets the light, the sky's colour and the stars.
  - **A backdrop:** a still picture of the edit stands behind the stage in place of the kit's scenery, and fills the view for the whole shot in its own shape. When the picture is taken out of the edit, the scene says it is out of date.
  - **Looks:** soft, or toon: flat colours with a dark line around each shape. The toon look takes no longer to render.
  - **The Inspector** says a scene's set after its cast: "Pip, Mo · street at night, toon look".

  *Added on 2026-12-17. Every kit, time and look was rendered and looked at as pictures; nobody watched a shot play.*

- **FR-E79** The library has a page of its own, **Library** (`#/library`), beside Videos, Topic queue and Settings (TASK-133). What the Editor's Library tab does stays as it is; the page manages the library with no video open.
  - **The list:** every item with its picture, name, kind, voice and where it came from; shown by kind (All, Characters, 3D, Rendered, Templates, each with its count) and searched by name, note or source. The page says which folder the library is kept in.
  - **Add pictures…** (or drop them on the page) keeps each picture as a character with no video behind it: its size, whether it has transparency, and a thumbnail. A file that is not a picture is refused by its name.
  - **Add 3D characters…** takes `.glb` files: a name for each, one answer to how they may be used (FR-E69) and a credit line when the answer asks for one. Blender reads each in a job that belongs to no video (its clips, expressions, size and a portrait), one file after another, and the dialog says where each is. The button is refused with what to do while 3D scenes are off or Blender is not found. A scene of a script can cast the character in its 3D shot at once ([PRD.md](PRD.md) FR-17c): those shots cast from the library.
  - **An item's dialog:** its name and note (**Save the name and note**), its facts (kind, size or clips and expressions, source, dates, how it may be used), its voice (**Choose…**, as for any character), and **Used in**: each video whose edit holds a copy of it, and each video whose script has a scene that casts it in a 3D shot, with the scenes' numbers.
  - **Replace the file…** puts a new picture, or a new `.glb` read by Blender, in the item's place. The item keeps its id, name, note, voice and how it may be used, so a scene that casts a 3D character shows the new file the next time it is rendered. A video that added the item keeps the copy it has. When the new file cannot be read, the old one stays. A character in parts, a rendered clip and a template have no file to replace here: they are saved again from their video.
  - **Add to a video…** lists the videos that have an edit and adds the item to one as its own copy (FR-E13), with a link to its editor; for a template it is **Start a video from it…**, which asks for a title and starts the video (FR-E48).
  - **Remove from the library** asks first and names the videos whose scenes cast the item, since those scenes cannot be rendered again without it; the copies in videos' edits stay.

  *Added on 2026-12-18. Walked through in a headless browser on copies, with the real Blender reading the 3D characters.*

## Non-functional requirements

| Area | Requirement | How it is met |
| --- | --- | --- |
| Resumability | Nothing edited is lost; an export resumes | Autosaved revisions; the chunk cache keyed by content; the export job records its chunks and resumes from the first missing one |
| Agreement | Preview and export compute the same frame | One pose function (keyframe interpolation, fit and transform) specified by shared JSON test vectors that both the Python and the JavaScript implementation pass; pixel agreement is checked by eye on the early cut and by playing the export |
| Cost control | No surprise spend | Generation goes through the existing estimate endpoint and cost ledger; export and publish cost nothing beyond the YouTube quota |
| Render speed | A 30 s, three-layer 1080p export in about a minute on the creator's machine; a changed 5 s re-renders in seconds | Chunked parallel compositing (`RENDER_JOBS`), the cache, and a direct FFmpeg path for chunks that are one full-frame clip without layers |
| Preview performance | Scrubbing a 30 s timeline with three layers feels immediate; playback keeps picture and sound together | Proxies at 540p, images decoded once, one decoded frame per video per paint, Web Audio as the clock |
| Security | Same rules as the rest of the app | Localhost only, the `X-Requested-By` header on changes, uploads checked by type and size, file paths resolved inside the project or library folder |
| Concurrency | No two jobs touch one project; saves never race | One job per project as today; the editor's saves are revisioned and a stale save is refused |
| Observability | Every export and publish can be traced | Exports keep their snapshot and settings; publishes keep the provider response; jobs log as today |
| Testability | The suite still costs nothing | fal.ai, Claude and YouTube faked; compositor tests use synthetic layers and check pixel colours and positions; FFmpeg tests skip without it; the JavaScript pose math runs in Node against the shared vectors |
| Portability | Same as the app | Python 3.10+, FFmpeg 4.3+; numpy added for the compositor |

## System architecture

The Editor follows the module layout: three new modules in `videogen/`, routes in `webui.py`, and its own browser files, loaded only when the Editor tab opens.

| Module | What it holds |
| --- | --- |
| `videogen/editor.py` | Document schema and validation, load and save with revisions, scriptless projects, media import with proxies and waveforms, the import of prepared scenes, export snapshots and records |
| `videogen/compose.py` | Pose math, the frame compositor (numpy), FFmpeg decoding and encoding, chunked export with its cache, the audio mix, caption and title drawing, the post text |
| `videogen/library.py` | The shared library: index, save, list, copy into a project, thumbnails, provenance |
| `webui/editor.js`, `webui/pose.js`, `webui/editor.css` | The Editor tab as an ES module; `pose.js` is the JavaScript twin of the compositor's pose math and runs in Node for the vector tests |

New routes: the document (`GET`/`PUT /api/projects/<slug>/editor`, revisions, restore), media (`POST …/editor/media`, waveforms, proxies), the import, exports (`GET`, the export job, downloads), the publish job, generation from the editor, and the library (`GET`/`POST`/`DELETE /api/library`, files at `/library/<path>`). New job actions `editor_export`, `editor_generate`, `editor_publish` (and later `editor_remove_bg` and `editor_instagram`), each in `STAGES` and `NEEDS` so failures recover like the others.

**Project folder additions**

| File or folder | Holds |
| --- | --- |
| `editor/timeline.json` | The document |
| `editor/revisions/<rev>.json` | Kept revisions and export snapshots |
| `editor/media/`, `editor/proxies/`, `editor/waveforms/` | Files added in the editor, their 540p proxies, peak waveforms |
| `editor/cache/chunks/<hash>.mp4` | Rendered chunks, reused across exports |
| `editor/exports/<id>/` | `snapshot.json`, `export.json`, `video.mp4`, `captions.srt`, `thumbnail.jpg`, `publish.json`, `instagram.json` |

**Library folder** (`LIBRARY_DIR`, default `library/` beside `projects/`): `index.json` with one entry per item (id, kind: character or render; name; file; thumbnail; length; source project; provenance; created), the files, and `thumbs/`.

**Settings**: `LIBRARY_DIR`, `EDITOR_PROXY_HEIGHT` (540), `EDITOR_REVISIONS` (50), `EDITOR_CHUNK_SECONDS` (5), the style guidance texts `AI_STYLE_CARTOON`, `AI_STYLE_ANIME` and `AI_STYLE_REALISTIC` (Custom is per project), all in Settings and `.env.example`.

**Font.** Titles and burned-in captions use one bundled open-licence font in both preview and export. The design uses Geist, which is published under the SIL Open Font License; confirm the licence file before bundling it in `webui/fonts/`.

## Success measures

Measure the first few real projects before setting targets, as the main PRD does.

| Metric | What to record | Where it comes from |
| --- | --- | --- |
| Time from first edit to a usable export | First save to first completed export, per project | Revision and export times |
| Asset reuse | Library items used in a second project | Library provenance on project assets |
| AI spend per exported minute | fal.ai cost in `costs.json` over exported length | Cost ledger and export records |
| Render and upload success | Exports and publishes that complete, and retries | Job history and `publish.json` |
| Preview trust | Mismatches the creator notices between preview and export | The creator's notes on the first projects |

## Risks and open questions

| Risk | Impact | Mitigation |
| --- | --- | --- |
| The browser preview and the export drift | The creator cannot trust what they see | One specification, shared vectors tested in both languages, the early cut in milestone 1, the export playing in the dialog |
| Compositing in Python is too slow for long timelines | Explainers of several minutes export slowly | The first release targets 30–60 s shorts; chunk cache and parallel chunks; a direct FFmpeg path for plain full-frame chunks; a measured spike before the interface is built |
| Browser video decoding limits | Several clips at once stutter | Proxies, a single decoded frame per video per paint |
| `webui.py` and `app.js` grow further | Slower iteration | The Editor lives in its own files; shared pieces move to modules only when both sides need them |
| YouTube policy and API changes | Uploads fail or stay private | The existing preflight and private default. Checked on 2026-12-02 with TASK-040: the API revision history's entry of 2026-11-02 lifts the private-only restriction on uploads from unverified API projects (reversing the rule of 2020-07-28) and makes public the default when no privacy is set, so every upload sets one; the README's "API audit" note says so |
| Instagram or TikTok eligibility | A promised integration cannot ship | Download and post text at launch; direct Reels posting ships with the account's eligibility checked in the app (Settings → Check the account), so an ineligible account is told before anything is sent; TikTok stays download-only |

**Open questions and decisions needed**

1. Numpy becomes a dependency for the compositor. Acceptable?
2. Where the library lives: `library/` beside `projects/` by default, configurable.
3. The first end-to-end test: a 30–60 s cartoon in the Cartoon style with one drawn character, as the proposal suggests. Which drawing and which topic?
4. Whether to bundle Geist (after confirming its licence file) or another OFL font for titles and captions.
5. The additions marked above (New animation, Takes 1–3, Transition in, Revisions, keyboard shortcuts, Copy post text, the scheduled date): keep, or trim to the design?
