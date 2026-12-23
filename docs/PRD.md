# MyVideoGen — Product Requirements Document

Last updated: 2026-12-06

## Overview

MyVideoGen helps a solo creator turn a topic or their own script into a narrated, captioned faceless video. The creator reviews the script, can refine visuals scene by scene, and gets a 1080p MP4, captions and a thumbnail. They can download the result or upload to YouTube with private as the default.

**Problem.** A faceless explainer normally means separate tools for research, writing, voice recording, footage search, editing, captions, thumbnails and upload. Each step costs time, and the riskiest ones (factual errors, unlicensed footage, AI-generated filler) can get a channel penalised.

**What it does.** Claude writes the script and a shot list, a second Claude pass fact-checks it against web sources, ElevenLabs narrates it, licensed stock, archive or AI visuals fill each scene, FFmpeg renders it, and the YouTube APIs upload it and report how it performs.

**Status.** The local browser studio and command line share project folders and the same production pipeline. The main usability gaps are provider setup, understanding how to recover after a failure, and seeing what will be uploaded together.

## Goals and non-goals

The product optimises for publishable, accurate videos at a low cost per video, with a human approving every upload.

**Goals**

1. **Topic to export in one workspace.** Guide the creator through script, narration, visuals and final review. Reuse completed work when an interrupted stage is retried.
2. **Accuracy before narration.** Fact-check topic-generated scripts by default and offer fact-checking for pasted narration. Let the creator inspect findings, verify claims and edit scenes before voicing them.
3. **A human in the loop where it counts.** Uploads default to private so the creator can review the result before publication.
4. **Predictable spending.** Before a paid action, show what will be generated, the estimated spend or provider units, and how much work can be reused.
5. **Visual provenance.** Prefer sources that permit commercial use, keep attribution with each visual, and support review of source, licence and synthetic-media disclosure.
6. **Cheap iteration.** Editing a scene regenerates only that scene's narration and render; music and voice-tone changes re-mix without re-rendering.
7. **One tool, many channels.** Each channel carries its own topic area, writing voice, accuracy rules, voice, music and language.
8. **Learn from results.** Views, watch time and per-scene audience retention feed back into topic suggestions.

**Non-goals (current scope)**

- Hosting for several users or teams. The web interface runs locally and answers only on localhost today; hosting for a team or a single remote user is on the roadmap.
- Publishing to public without review. Unattended runs still upload as private.
- Presenter, avatar or talking-head video. Videos are narration over visuals.
- Full-length publishing outside YouTube. Cross-platform Short publishing is a later priority.
- A full editing timeline in the scene workflow. Editing works at the level of scenes and shots; the layered Editor is specified separately in [EDITOR_PRD.md](EDITOR_PRD.md) and planned in [EDITOR_PLAN.md](EDITOR_PLAN.md).

## Target users and use cases

The primary user is a solo creator running faceless explainer channels who wants to work in a browser after initial setup. The creator also reviews, edits and manages the channel. Power users can batch topics and resume projects from the command line.

| Use case | Entry point | Where the person steps in |
| --- | --- | --- |
| Topic to video, Claude writes the script | `pipeline.py "Why is Mars red?"` or Web: Start with a topic | Reads `review.md`, applies or ignores fact-check fixes, approves |
| Own script to video | `--script-file speech.txt --title …` or Web: Paste a script | Starts with their original narration and reviews optional fact-check notes and visuals |
| Scheduled batch from a topic queue | cron or Task Scheduler with `--topics-file topics.txt --yes` | Watches each private upload in YouTube Studio before making it public |
| Rework a video | Web: Script, Visuals and Video tabs | Edits scenes, swaps visuals, re-renders only what changed |
| Repurpose a video | Web: Short tab, Other languages | Approves the Short's scene range or the translated script before voicing |
| Plan the next topics | Web: statistics, Where viewers leave, Suggest topics | Picks which ideas go into the queue |

## Creator workflow and priorities

**Start → Review script → Generate voiceover → Review visuals → Render → Review and export.** The Videos page is the entry point for new and returning projects. Each project shows the current stage and the task that advances it. The creator can finish and download a video without connecting YouTube. Shorts and dubbed versions extend a finished workflow.

| Priority | Requirement | Acceptance criteria | Status |
| --- | --- | --- | --- |
| P0 | Start and resume from Videos | Create from a labeled topic or pasted-script form. Switching modes preserves entries while the page is open. Project cards show the stage and open its relevant section. | Shipped |
| P0 | See setup and cost at the point of use | Give stage-specific fixes for missing prerequisites. Check a channel's effective voice and upload credentials before enqueuing those stages. Show usage or estimated spend for every paid action, including optional work triggered by another stage. | Shipped. The server refuses a job before queuing it when its stage is not set up (Claude key; ElevenLabs key and the channel's effective voice; FFmpeg; YouTube sign-in, including a recently detected expiry), and the browser shows the same fix at that stage. Every job start shows the server's estimate, including work it triggers: ElevenLabs characters against the allowance, fal.ai images for AI scenes, Claude's picks, chapters at render, translations at upload. Claude amounts are the average of the creator's recent recorded calls of that kind, or rough per-call figures until there are some; narration is priced too once the ElevenLabs price per 1,000 characters is set. The project page, the Videos cards and each job's log show what was actually spent. |
| P0 | Recover a failed stage | Show the failed stage, what to fix and a retry action when retrying is safe. Preserve the original project inputs and reuse completed outputs. Keep the failure visible after a restart. | Shipped. Each project keeps its job history in `jobs.json`, so a failed or interrupted stage stays visible after a restart, on the project and its Videos card, with a fix hint, a retry of the original request and a dismiss action. |
| P0 | Review and export the finished video | Open the latest render alongside the thumbnail, downloads and visual credits. Flag render and thumbnail staleness after changes to scene order, overlays, media or mix settings. Keep local export available without an upload connection. For upload, confirm the authenticated channel, privacy, schedule and disclosure. | Shipped. Video shows the preview, MP4 and caption downloads, thumbnail and selected visual credits. The render and thumbnail record their inputs in `render.json` and list what changed since (scene order, narration, visuals, on-screen text, sound and render settings, thumbnail text and scene). Upload defaults to private, names the signed-in YouTube channel, locks the disclosure on when AI visuals are used, and confirms channel, privacy, schedule and disclosure. |
| P1 | Build a preview after script approval | Offer one browser action to generate narration, find missing visuals and render a local MP4. Show the estimated usage up front, report the current stage, and resume a failed stage with completed outputs reused. | Shipped. "Approve and build preview" (also offered at the voiceover and visuals steps) runs voiceover, missing visuals and render as one job, after the combined estimate. The job reports its step, and a failed build names the step and resumes from it with finished work reused. |
| P1 | Review visuals quickly | Show missing, fallback and creator-selected shots by scene with preview, source and licence. Fetch missing shots while preserving creator selections. | Shipped. Each visual records its provider, licence and how it was chosen (automatic, fallback search, Claude's pick, your pick, your file, AI-generated, chart). The Visuals tab counts and filters shots by status. Each scene card shows its coverage and a selectable filmstrip, with provenance and edit actions for the selected shot. Fetching missing visuals keeps creator selections. Visuals saved earlier show "not recorded". |
| P1 | Reuse a channel workflow | Apply the channel's length, voice, language and music defaults on creation. Add reusable visual and output preferences when repeated overrides show a need. | Partial. Several channel defaults ship today. |
| P1 | Shape each scene's look and sound | Per scene, set how many visuals it shows, the transition into it (a default from Settings when unset) and a music cue that changes the track or silences it from that scene on. Changes mark the render outdated and re-render only what they affect. | Shipped. Each Visuals card sets the scene's number of visuals (1 to 6, or automatic), its transition (a cut or one of 15 effects; the default is in Settings) and a music cue; the render record names each change, and only the affected scenes, transitions or the mix are redone (TASK-011 to TASK-013). |

![Video pipeline: 9 steps, 2 human checkpoints](images/pipeline.png)

## Functional requirements

FR-1 through FR-32 describe existing pipeline capabilities.

### Script

- **FR-1** Write a script from a topic and a target length (channel default 6 minutes): title of at most 90 characters, 2–3 paragraph description, 10–15 tags, thumbnail text, and scenes of 1–3 sentences, each with a visual source and a 2–5 word search query.
- **FR-1a** Know who each video is for: an age range (4 to 7, 8 to 12, 13 to 17, 18+, or all ages), chosen when the video is made and changeable on its page; the channel's range (18+ unless set) by default. The writer and the fact-checker write for it; under 13 the visual plans prefer cartoons and the AI images are cartoon illustrations; YouTube's "made for kids" starts ticked under 13 and is confirmed at upload. (Addition, TASK-077.)
- **FR-2** Avoid repeating the channel's earlier videos by passing up to 40 previous titles to the writer.
- **FR-3** Accept the person's own script. A blank line or `Scene 3:` starts a scene; unbroken text splits into scenes of about two sentences; `Visual: …` lines set a scene's search. The narration is never changed.
- **FR-4** Fact-check with a second model and up to `FACTCHECK_SEARCHES` web searches (default 8). Each issue carries the problem, a corrected narration and a source; claims to verify are listed separately.
- **FR-5** Write `review.md` with the narration's character count, the issues and the claims, then pause for approval. `--yes` skips the pause and applies the fixes.
- **FR-6** Use the scene outline to jump to narration and its current voice status. Edit video details or scene visuals and overlays, apply a fact-check fix to its scene, and move, add, delete, split or join scenes. Narration clips and visuals follow their scene.

### Narration and sound

- **FR-7** Narrate each scene with ElevenLabs in the channel's voice, keeping word timings for captions. Only scenes whose text changed are re-voiced.
- **FR-7a** Choose the voice per channel and per video from the provider's list, with a sample to hear, or a pasted ID. A video keeps the voice it was first narrated in; changing it marks the scenes narrated in another voice for narration again, with the cost shown first. (Addition, TASK-078.)
- **FR-7b** Narrate in MiniMax Speech (recommended) or Kokoro voices through fal.ai as well as ElevenLabs', with word timings heard by speech-to-text and put on the narration's own words (or spread evenly, free), their costs estimated and recorded, and samples made on request at the creator's confirmation. (Addition, TASK-079.) Kokoro's voices can instead be read on the creator's own computer by the `kokoro-onnx` package (`KOKORO_ENGINE=local`, model files in `KOKORO_LOCAL_DIR`): free, with no key and nothing sent, timed sentence by sentence by the app; Settings → Voice generation says what is installed, gives the commands for what is missing and reads a test sentence. (Addition, TASK-099.)
- **FR-7c** Narrate a video for children (ages 4 to 7 or 8 to 12) in a soft children's narrator (`KIDS_VOICE`, MiniMax's Calm Woman through fal.ai by default) at a gentler speed (`KIDS_VOICE_SPEED`, 0.9), unless the video has a voice of its own or its children's channel has one. A cartoon character speaks its own lines in a voice of its own, chosen in the Editor or given from `CHARACTER_VOICES` when it first speaks, and never the narrator's or another character's. All three are in Settings → Voice generation. (Addition, TASK-081.)
- **FR-7d** A pause inside a narration: `[pause]`, or `[pause 0.8]` for a length in seconds (0.1 to 3; `VOICE_PAUSE`, 0.5 by default, for a mark without a number), where the voice should stop for a moment inside a line. The voice reads the words between the marks and the app joins the readings with exactly that quiet, so a pause is as long as it says in every voice; the mark is never read aloud, shown in captions, counted as a word or billed. A scene's read parts are kept, so changing only a pause narrates nothing again and costs nothing; **Regenerate voice** reads every part anew. A narration of only pauses is refused. It is typed on the Script tab (**Add a pause at cursor**), in the Editor's **Narrate with AI** and by the Assistant; with its scene direction Claude places a few (after a question, before a reveal; at most two in a scene, in at most one narrated scene in four; `CLAUDE_VOICE_PAUSES`). (Addition, TASK-113.)
- **FR-7e** Notice a scene that was read too fast. Each narrated scene's reading is measured from its timings in words a minute, first word to last (a pause inside the line counts), and compared with the video's usual pace (the median of its scenes of eight words or more, when there are at least four). A scene more than `VOICE_PACE_LIMIT` percent faster (25 by default; 0 switches the check off) is named in the narration's log, on its card in the Script tab (**Read fast**, with both paces and what helps) and by the Assistant's health check, with the two fixes: **Regenerate voice** for another take, or a `[pause]` after a short sentence. Nothing is narrated again without the creator starting it. (Addition, TASK-114.)
- **FR-8** Apply ElevenLabs voice settings (stability, similarity, style, speaker boost, speed 0.7–1.2) to new narration, and a voice tone (`natural`, `soft`, `warm`) at mix time.
- **FR-9** Mix music from one track or a library folder (each new video gets the least-used track), with a per-video override, a loudness-matched level (`MUSIC_VOLUME` 0.10 = 20 dB under the voice) and ducking of about 6 dB under speech. A scene can cue another track or silence from that scene on, cross-fading over 2 seconds; each track is levelled on its own.
- **FR-10** Normalise narration to -14 LUFS, YouTube's reference level.

### Visuals

- **FR-11** Search visual providers in a configurable order: Pexels, Pixabay, Unsplash, Wikimedia Commons, Openverse, Smithsonian, NASA.
- **FR-11a** Offer cartoons and animation as a source of their own (`cartoon`): Pixabay's animated clips, illustrations and vector drawings, and Openverse's illustrations. It is searched only when a scene asks for it, never as another source's fallback, and a drawing on a transparent background is laid on white. Claude chooses it for a video aimed at children or a simple, playful explanation. (Addition, TASK-076.)
- **FR-11b** Ask for a picture as wide as the video (FR-18a), and 1920 pixels at the least: Wikimedia Commons, the Smithsonian and Unsplash by the width asked, NASA by its original in place of its 1920-pixel copy where that is a JPEG or PNG of 25 MB at the most, Pixabay by the larger copies a key with full access is given. Fetch a clip as the file at least as wide as the video, the narrowest such, else the widest there is. Each result says how wide the file it brings is; one that the video would show at more than 1.05 times its size is marked with its width in the picker, noted in the log when it is put into a scene ("Note: scene 1's picture is 1280×960, smaller than the video (2560×1440): it is shown at 2.0 times its size and looks softer") and marked "scaled up" on the scene's card. A Commons search that fails is said as a failure, not as no results. (Addition, TASK-146.)
- **FR-12** Filter archive results by licence, including public domain, CC0 and CC BY. Offer CC BY-SA when `ALLOW_SHARE_ALIKE` is on. Generate description credits from the selected assets.
- **FR-13** Show a picker of about a dozen results with previews; download only the one chosen. Support next result, upload your own image or clip, and reject a result.
- **FR-13a** Keep every picture or clip uploaded for a scene in the video's `mine` folder (`KEEP_UPLOADS`, on), and list it in the picker's **My own** with the other videos' uploads, filtered by name. One from another video is copied in when used, and one can be removed. (Addition, TASK-075.)
- **FR-14** Let Claude rank up to 12 previews against the narration (`AUTO_PICK`: off, rank in the picker, or auto for every fetch).
- **FR-15** Generate AI images or clips through fal.ai (`AI_VISUALS`), show the price first, keep results in the project's `ai` folder, and mark the upload as synthetic media. Each model family gets the input it understands (16:9, at least 1080p, clips without sound), and an AI image can be animated into a clip (`AI_ANIMATE_MODEL`). Claude writes each AI scene's image prompt from the narration, with one style for the whole video (`CLAUDE_IMAGE_PROMPTS`), and with `AI_TAKES` above 1 looks at that many takes of a scene's image and keeps the best. A prompt shows things as they are really used (held by a hand, standing on something), shows a demonstration at its first moment with its result in the frame, and composes the still as the first frame of the scene's move. The picker's Generate has Claude describe the picture first while its prompt is only the search words (`describe`, TASK-097). Before a picture is animated, Claude looks at it (`CLAUDE_MOTION_CHECK`): it writes the move for what is really in the picture, or the clip is not made and the picture that would work becomes the scene's image prompt (TASK-098).
- **FR-15a** Ask for a scene's AI picture in the model's larger size where the video is larger than 1080p and the model has one: FLUX.2 the video's size up to four megapixels (2560×1440), Seedream 4.5 up to 3840×2160, Nano Banana Pro in 4K for a 4K video. The price said first, in every estimate and in the log, is that size's: the price in Settings times what the model charges for the size (FLUX.2 [pro] by the megapixel, about $0.075 in place of $0.045; Nano Banana Pro twice for 4K; Seedream 4.5 the same), and the cost kept is that price. Settings says under the price what a scene's picture costs at the Output size chosen. Where fal.ai does not take the size, the picture is made at the usual size and price and the log says so. At 1080p nothing changes, and the Editor's own stills keep their size and price. (Addition, TASK-146.) The creator can keep a scene's AI pictures at the model's usual size and price whatever the Output size (`AI_IMAGE_SIZE=usual`; **Settings → AI visuals → A scene's AI picture in a video larger than 1080p**): the requests, the estimates and the cost kept are then a 1080p video's, the video scales the picture up, and it is marked as any smaller visual is (FR-11b). (Addition, TASK-150.)
- **FR-16** Give long scenes extra shots, one about every `SHOT_SECONDS`, at most 3 per scene. A scene can instead set its own number of visuals, 1 to 6, shown one after another and split evenly.
- **FR-16a** Pause after each scene's narration for `SCENE_PAUSE`, or for the scene's own `pause` (0 to 3 s); Claude's scene direction gives a few striking lines a longer one (1 to 2.5 s) and adds a few silent scenes after big moments.
- **FR-17** Show a per-scene callout timed to a chosen word, and suggest charts where narration compares amounts (`CALLOUTS`). A chart is drawn by the app from its numbers, exactly and free: bars, columns, a line, a pie or a ring, in a dark or a light look, filling the frame or as a card over a colour or a picture (what the scene shows now, or a picture of the creator's own). It builds up when it appears, as a clip (bars and columns grow, a line is drawn, a pie fills, the numbers count up), or is a still picture. It becomes the scene's main visual, or an extra shot beside the scene's other visuals. Its dialog shows it as the video will and plays the build (`CHART_ANIMATE`, `CHART_SECONDS`, `CHART_THEME`). (TASK-107.) In an upright frame the chart is laid out for it: each bar's label over its bar, a pie or a ring centred with its key beneath; a line's first and last numbers stay clear of the axis and the edge; the labels along an axis share one size. The Editor makes charts too (EDITOR_PRD FR-E65), and the Assistant makes them there (ASSISTANT_PRD FR-A61). (TASK-109.)
- **FR-17a** A scene can have a drawing: flat shapes, text and arrows in the scene's own JSON, which the app renders exactly as a picture, or as a clip when shapes move (`to`, over 1 to 12 seconds, there and back or held at the end). Claude draws one from the narration and the creator's hint (**Claude draws it**, one paid call, shown first; `DRAWING_MODEL`, `DRAWING_STYLE`, `DRAWING_SECONDS`), the Assistant draws one itself (`set_drawing`), and rendering is free. For what AI images and clips get wrong: exact geometry, labels and one specific movement. (Addition, TASK-100.)
- **FR-17b** The creator can draw by hand in the app (`webui/draw.js`): a pen, closed shapes, lines, arrows, rectangles, ellipses and text, with fills, outlines, opacity, order, undo and one move from a start to an end. **Draw it yourself** on a scene's card makes or edits the scene's drawing (Claude's too); **Draw** in the Editor's media bin makes a picture (cut out and see-through, or a backdrop) or a character in parts (a part it follows, where it turns, a mouth the app opens with the voice) that lands on the timeline. What is drawn is kept as JSON and opens in the tool again (**Edit drawing…**); saving draws it again in place. A hand drawing is the creator's own, not AI media. Free: nothing is sent anywhere. (`DRAW_COLOURS`, `DRAW_STEADY`; addition, TASK-101.) The **Eraser** rubs out the part of a line it is dragged over (a pen line, a line, an arrow, and the outline of a shape that has no fill: what is left are lines) and takes a text, or a shape that moves, whole by a click. What it leaves lies exactly where it was drawn: a piece of a curve keeps the curve's own points and is cut at the eraser's edge, and the eraser clears its whole way between two pointer positions, so a quick rub leaves nothing standing (TASK-105). The **Shapes** list names every shape, the one in front first: it picks a shape that another covers, moves it one place forward or back, locks it, or hides it while the creator draws. **Trace** puts a picture under the canvas as a guide (the scene's picture, the edit's pictures, or a file that stays in the browser); a lock, a hide and the traced picture are never part of what is saved. (TASK-103.) A character drawn by hand starts with poses found from its parts' names (wave, cheer, step_a and step_b, nod, jump; `DRAW_STARTER_POSES`); the tool opens a character as the Inspector has placed its parts, so drawing it again keeps a part's width and centre; and a drawing saved to the library, or carried by a template, opens in the tool in the video it is added to. (TASK-104.) On a touch screen one pointer draws at a time: a second touch while a finger draws is left out, a drag ends however its pointer is lost, and the canvas keeps a finger's stroke from the browser's own gestures, so that a tap on a tool or on Undo right after a quick stroke is answered. In the Editor's Inspector a part that is moved or made wider takes along the parts that follow it, through their parents (a head its mouth, a body the whole figure), unless **Take along the parts that follow it** is unticked. (TASK-106.) The Eraser also rubs part of a **filled shape** out (a rectangle, an ellipse or a freehand shape with a fill, also one whose fill was taken away after a rub). The shape stays one shape and keeps the eraser's ways as `cuts`: each `{points, width, box}`, the way in the shape's own frame (before its turn), how wide the eraser was, and the shape's own box at that time. The tool and the app's renderer leave those ways unpainted, so what is left is painted exactly where it was, outline included. A cut lies in its box as the shape lies in its own: moved, resized (also one way only), turned, flipped, moving in a scene, or placed anew by the Inspector, the shape takes its cuts along. One rub takes what is on top (what a filled shape covers stays for that rub; the next rub reaches it); what is locked or hidden is left alone. **Shift** held while rubbing or clicking, or the tick box **Remove whole shapes**, removes whole whatever the eraser touches, and the eraser's ring is red meanwhile. A shape of which nothing is left leaves the drawing; a rub that takes away nothing new is not kept; one shape keeps up to 40 rubs in the tool (the app accepts up to 64 cuts of up to 200 points each, and names a mistake by shape and cut). Claude's drawings have no cuts. (TASK-111.)
- **FR-17c** A scene can have a 3D shot (while 3D scenes are on, `SCENES_3D`): the same data as a 3D scene of the Editor (a set, a cast, a camera and acts in time; [SCENES_3D_PLAN.md](SCENES_3D_PLAN.md)), kept in the scene's own JSON. Its cast is the library's 3D characters and the built-in robot. It needs a place (no layer, no backdrop picture), and nobody speaks in it: the scene's narration is its sound. The Assistant writes it (`set_scene3d`). The scene's card on the Visuals tab then shows it, with **Use 3D shot as visual** (**Render 3D shot again** once the scene shows it) and **Remove 3D shot**. Blender renders it on this computer in the video's size: free, some minutes, said and asked first when longer than `SCENE3D_CARD_MINUTES`, with its frames counted while it runs and a **Stop** that keeps what is finished. The clip becomes the scene's main visual or an extra shot; shorter than its scene, it plays again. A shot that casts an AI-made character marks the video as showing AI media. (Addition, TASK-128.)

### Render and outputs

- **FR-18** Render at the Output size (FR-18a; 1920×1080 unless another is chosen) at 30 fps (H.264, CRF 20), with slow zooms on stills and transitions of `CROSSFADE` seconds (default 0.5 s): a cut or one of 15 FFmpeg effects, chosen per scene or taken from `TRANSITION` (default cross-fade). Scenes render in parallel (`RENDER_JOBS`); a change re-renders only that scene and its transitions.
- **FR-18a** Let the creator choose the size a video made from a script is made at (`OUTPUT_SIZE`; **Settings → Video → Output size**): 1080p (1920×1080), 1440p (2560×1440) or 4K (3840×2160), from the one table of sizes the Editor's exports use. A video made at another size is out of date with the reason said ("Output size changed (made at 1920×1080, now 2560×1440)"), and rendering it makes its scenes again at the new size. On-screen text keeps its share of the frame. A still's zoom is cut from a working frame of 3840×2160 at the least and one and a half times the video where that is more. A scene's chart or drawing is drawn again at the video's size from what the scene keeps; photos and clips are scaled up; a 3D shot rendered smaller is scaled up and the log says so. At a larger size the scenes' encoders share the processor's threads. The Short stays 1080×1920 and the thumbnail 1280×720. (Addition, TASK-145.)
- **FR-19** Write word-accurate captions, at most 8 words or 42 characters per cue.
- **FR-20** Suggest chapters (`AUTO_CHAPTERS`) and add them to the description only when they meet YouTube's rules: at least 3, the first at 0:00, each at least 10 seconds. **Write with Claude** (the Script tab's **Video details**) writes the description as YouTube shows one, from the narration: an opening whose first sentence is at most 100 characters, one or two paragraphs on what the video covers, 3 to 6 points under a heading, the creator's closing line (`DESCRIPTION_CLOSING`, at most 200 characters) and a last line of hashtags (`DESCRIPTION_HASHTAGS`, 0 to 15, default 3). Claude writes the parts, saying only what the video says, in the channel's language; the app puts them together, so the closing line and the number of hashtags are the creator's. It is paid (about $0.01), asks first, and names that a description already there is replaced. At upload a last line of hashtags stays last, after the chapters, the credits and the AI note, within 4,900 characters. The Editor writes one for an export (EDITOR_PRD FR-E66); the Assistant starts both (ASSISTANT_PRD FR-A62). (TASK-110.)
- **FR-21** Make a thumbnail from a chosen frame and the thumbnail text.
- **FR-22** Make a vertical Short from a run of scenes (default the opening scenes up to about 58 s, at most 180 s), with large captions and the title on top, at no extra cost.

### Publishing and languages

- **FR-23** Upload through the YouTube Data API as private (default), unlisted or public, with an optional schedule, captions, thumbnail, category and language.
- **FR-23a** Send a video to YouTube in pieces: say the file's size and about how long the upload takes before it starts (from the last upload's own speed), show how far it is while it runs, try again by itself after a break and go on from where it was, and keep an upload that stays broken, so that the next upload of the same file with the same details sends only the rest. Only an upload YouTube no longer knows, whose last piece was on its way, has to be checked in YouTube Studio. (Addition, TASK-144.)
- **FR-24** Add translated captions, titles and descriptions for each `CAPTION_LANGUAGES` code, at upload or later.
- **FR-25** Make a dubbed version: translated script for review, its own voiceover and upload, same visuals and music.
- **FR-26** Upload the Short, linking the full video when it is already uploaded.

### Channels, queue and insights

- **FR-27** Keep channels in `channels.json`: topic area, writing voice, accuracy rules, visual tips, YouTube category, language, ElevenLabs voice, music and default length. "Science & space" is built in; `--channel` picks one.
- **FR-28** Run a topic queue from `topics.txt`: take the top topic, move it to `topics_done.txt` on success, retry failures up to `MAX_ATTEMPTS` (default 3), then move it to `topics_failed.txt` with the error.
- **FR-29** Show views, watch time, average view duration and likes per video, plus its Short's views.
- **FR-30** Show the share of viewers still watching at each scene's start and end, and the three scenes that lose the most.
- **FR-31** Suggest new topics from the channel's subject, past performance and the current queue.
- **FR-32** Group settings by task, make fields searchable, and preserve unsaved edits while navigating between sections. Save changed settings from the web interface to `.env` so the command line uses them too. Channel profiles are saved separately to `channels.json`. Show the remaining ElevenLabs characters when requested in Setup. The ElevenLabs voice and speech-to-text models are configured in `.env`. (Fixed in TASK-102.) A value `.env` would read wrongly (a `#` after a space starts a comment there; a quote or a `#` at its start) is written in double quotes, so it comes back whole. (Fixed in TASK-110.)
- **FR-33** Check the services live from the command line (`--smoke`): the plan of one smallest call to each service with its price first, the calls only with `--yes`, each recorded, a failure never stopping the others; the tests never make them.
- **FR-34** Filter the Videos page: by kind (from a script, or an animation made in the Editor), channel, stage (working now, failed, or its step), audience and language, and by a search of the title, topic and folder name. A list is offered only when the videos differ in it, and each value says how many videos it would show. Show "3 of 12 videos", clear all filters in one click, and keep the choice in the browser across reloads.
- **FR-35** Group videos into series: a named group in an order, each video an episode with its number. A limited series plans its number of episodes ("Episode 3 of 8", complete when all are there); a full series has no set end ("Episode 3"). A video made from a script and an animation can both be episodes; a video is in one series at a time. A Series page makes, renames, reorders and deletes series, and deleting one never deletes a video. A video's card and page name its series, the Videos page filters by it, a new video can start as a series' next episode, and the episode's place is offered for the title and the description, never added unasked. A new video is in no series unless asked, even when it gets the folder name of a removed episode. A file of the series that cannot be read is kept under another name, never written over, and the Series page says so. No YouTube playlist is made.

## Non-functional requirements

Preserve project work across failures, make paid usage visible and keep credentials local.

| Area | Requirement | How it is met today |
| --- | --- | --- |
| Resumability | A retry reuses current work | Project files hold the script and outputs. Voiceover, visuals and render reuse scene artifacts when current. |
| Cost control | Explain paid usage before starting work, and what it cost after | Every job start shows an estimate of its paid work, including triggered work, with ElevenLabs characters against the allowance and fal.ai at the configured prices. Claude amounts are the average of recent recorded calls of the same kind and model, or rough per-call figures (`CLAUDE_COST` in `webui.py`) until there are some. Every paid call is recorded in the project's `costs.json` (Claude at list prices from its token usage, fal.ai at the configured prices, ElevenLabs in characters, priced with `ELEVENLABS_COST_PER_1K` when set); totals appear per video, per job and for all videos. |
| Reliability | Transient API errors do not fail a run | Automatic retries on rate limits and server errors for ElevenLabs, Pexels, Pixabay and NASA |
| Setup | Identify missing dependencies before the affected stage | The CLI has preflight checks. The web server checks each job's prerequisites before queuing it, and the browser shows the same per-stage fixes. |
| Render speed | Small edits re-render in seconds | Scenes render in parallel (a quarter of CPU cores, 1 to 4); keyframes at fade points let the join copy scenes and encode only the 0.5 s fades |
| Security | Only the local person can drive the web interface | Binds to 127.0.0.1; rejects any other Host header (DNS rebinding); every change needs an `X-Requested-By` header (cross-site requests); keys and tokens are git-ignored |
| Publication review | Support review of privacy, rights, credits and disclosure | Private by default, licence filters on archive searches, credits generated from asset metadata and synthetic-media disclosure for AI visuals. |
| Concurrency | No two jobs corrupt one project | The web interface runs one job at a time and refuses a new job on a busy project |
| Observability | Every run can be traced afterwards | Each project keeps an `activity.log`; the web interface shows live job logs |
| Testability | The suite costs nothing to run | Tests replace Claude, ElevenLabs, stock search and YouTube with fakes; FFmpeg tests skip when it is missing; a full run takes 1–2 minutes |
| Portability | Runs on the creator's own machine | Python 3.10+, FFmpeg 4.3+ for cross-fades (older versions fall back to hard cuts); Linux, macOS, Windows and WSL |

## System architecture

MyVideoGen is a single Python codebase with no server or database of its own: the web interface imports `pipeline.py` and runs the pipeline's functions as queued jobs, and all state lives in files on the creator's machine.

![System architecture: 2 interfaces, 1 pipeline, local files and external APIs](images/architecture.png)

The web interface adds a job queue, the visual picker and the editors; everything that touches a video happens in the `videogen` package, one module per stage. `pipeline.py` is the command line and runs the stages in order.

| Module | What it holds |
| --- | --- |
| `videogen/writer.py` | Script writing, visual plans for your own script, fact-check and review notes, chapters, the YouTube description, on-screen text and charts, translations and dubbed versions |
| `videogen/voice.py` | ElevenLabs narration per scene, the narration timeline, remaining characters |
| `videogen/visuals.py` | Stock and archive providers, Claude's picks, AI visuals, `assets.json` with provider, licence and choice |
| `videogen/render.py` | FFmpeg render and joins, music and mix, captions, callouts, thumbnail, Short, `render.json` |
| `videogen/chart.py` | Charts drawn from numbers: their kinds and looks, what is behind them, the build-up as a clip |
| `videogen/youtube.py` | Sign-in, uploads, captions and translations, statistics, retention, topic ideas |
| `videogen/config.py`, `common.py`, `costs.py`, `claude.py`, `channels.py` | Settings, shared helpers, what each video has cost, Claude calls and their prices, channels |

Modules reach each other's names as `module.name`, never by importing the name, so `configure()` and test fakes are seen everywhere. The old names still work as `pipeline.<name>`, which reads and sets them on the module that defines them; `webui.py` and the tests use that.

| Service | Used for | Key needed | Cost |
| --- | --- | --- | --- |
| Anthropic Claude | Script, fact-check with web search, visual ranking, chapters, descriptions, callouts, translations, topic ideas | Yes | Model and search usage. Model selection and search limits are configurable. |
| ElevenLabs | Narration with word timings (`eleven_multilingual_v2`), remaining characters | Yes | Main cost: about 5,000–6,000 characters per 6-minute video |
| Pexels, Pixabay | Stock video and photos | Yes (free) | Free |
| Unsplash, Smithsonian Open Access | Photos and museum images | Yes (free) | Free |
| Wikimedia Commons, Openverse, NASA Image Library | Archive images and footage | No | Free |
| fal.ai | Optional AI images and clips | Yes | Per-generation estimates are configurable. |
| YouTube Data API v3 | Upload, captions, thumbnails, views and likes | OAuth client | Free within the daily quota |
| YouTube Analytics API | Watch time, average view duration, audience retention | OAuth client | Free; data lags 1–2 days |
| FFmpeg (local) | Render, join, mix, loudness | No | Free |

The Python dependencies are `anthropic`, `pydantic`, `requests`, `python-dotenv`, `Pillow`, the Google API client and OAuth libraries, and `flask`; tests add `pytest`.

## Configuration, setup and operations

Setup takes three keys at minimum (Anthropic, ElevenLabs key and voice ID) plus FFmpeg; everything else is optional and switchable in Settings. The README holds the full walkthrough and `.env.example` documents every setting.

**Setup**

1. Install Python 3.10+ and FFmpeg (4.3+ for cross-fades).
2. Create a virtual environment and install `requirements.txt`.
3. Copy `.env.example` to `.env` and add `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`.
4. Optionally add visual-source keys (Pixabay, Pexels, Unsplash, Smithsonian) and `FAL_KEY` for AI visuals.
5. For upload, create a Google Cloud OAuth desktop client with YouTube Data API v3 (and YouTube Analytics API for watch time), save it as `client_secret.json`, then run `python pipeline.py --login`.
6. Run `python pipeline.py --smoke` to see which services are set up and what one smallest call to each costs, then `--smoke --yes` to make them (about a cent in all).

**Ways to run it**

| Mode | Command | Notes |
| --- | --- | --- |
| Build only | `python pipeline.py "Why is Mars red?" --no-upload` | Pauses for script review |
| Build and upload | `python pipeline.py "How do auroras form?" --minutes 8` | Private by default; `--privacy`, `--publish-at`, `--synthetic` |
| Own script | `python pipeline.py --script-file speech.txt --title "…"` | Narration used as written |
| Unattended | `python pipeline.py --topics-file topics.txt --yes` | For cron or Task Scheduler; still uploads private |
| Resume | `python pipeline.py --project projects/<folder>` | Picks up where the last run stopped |
| Web interface | `python webui.py` then open http://localhost:8765 | Same project folders as the command line |

**Project folder.** Each video lives in `projects/<slug>/`, which is the single source of truth for both interfaces.

| File or folder | Holds |
| --- | --- |
| `project.json` | Topic, channel and per-video choices (music, Short range) |
| `script.json`, `factcheck.json`, `factcheck_notes.md`, `review.md` | Script, fact-check result and review notes |
| `.approved` | Marks the script as approved, so narration may start |
| `audio/`, `timeline.json`, `narration.wav` | Per-scene narration clips, word timings and scene lengths |
| `assets/`, `assets.json`, `rejected_assets.json`, `ai/`, `charts/`, `drawings/` | Visuals, their credits, rejected results, AI generations, the pictures kept to go behind charts, and rendered drawings |
| `segments/`, `video_only.mp4`, `final.mp4` | Rendered scenes, the joined picture and the final mix |
| `render.json` | What the final video and thumbnail were made from, to name what changed since |
| `captions.srt`, `thumbnail.jpg`, `short/`, `translations/` | Captions, thumbnail, the Short and translated versions |
| `youtube.json`, `stats.json`, `attempts.json`, `activity.log` | Upload record, statistics, failed-run count and job log |
| `jobs.json` | Recent web jobs with their status, times and request, for failure recovery after a restart |
| `editor/` | The Editor's timeline (`timeline.json`), its kept revisions, imported media and proxies, the drawings made in the app (`drawings/<asset id>.json`, so the drawing tool opens them again), and `exports/<id>/` with each export's snapshot, MP4, captions, thumbnail and publish record ([EDITOR_PRD.md](EDITOR_PRD.md)); what is saved for every video lives in `library/` beside `projects/` (`LIBRARY_DIR`) |
| `costs.json` | Every paid call made for the video: Claude tokens and web searches with their price, fal.ai generations, ElevenLabs characters (`costs.json` in the projects folder holds calls made outside a video, such as topic ideas) |

**Operations to know**

- An OAuth app left in Testing mode loses its login about every 7 days; set it to In production, or re-run `--login`.
- Until 2 November 2026, videos uploaded from an unverified API project were locked to private until the YouTube API compliance audit passed; the API's revision history records that this restriction was lifted on that date and that an upload without a privacy setting now defaults to public. MyVideoGen always sets one, private unless chosen otherwise; the audit still matters for a higher quota.
- Custom thumbnails need a verified channel; the default daily API quota allows a few uploads a day.
- Inside WSL, cron fires only while the distro and the cron service are running.

## Success metrics

The primary measure is **active creator minutes to a reviewable MP4**, tracked separately from generation and render time. Baseline five workflows before setting time and cost targets: starting with a topic, pasting a script, resuming an existing project, recovering from a failed stage and exporting with YouTube disconnected. In a configured workspace, the creator should find the next task and finish each workflow without consulting terminal commands.

| Metric | What to record | Available today |
| --- | --- | --- |
| First local export completion | Successful MP4 exports and where people stop | Local render artifacts. |
| Active creator minutes and waiting time | Time entering, reviewing or editing inputs versus time waiting for jobs | Job timestamps within the server session and activity logs. |
| Recovery and reuse | Failed stages that reach completion after a retry, plus reused assets and repeat provider calls | Job and activity logs. |
| Cost per video | Claude model and search usage, ElevenLabs characters and fal.ai generations | Character counts and some generation estimates. |
| Upload throughput | Full videos and Shorts uploaded per week | Upload records. Public publication is a separate measure. |
| Queue completion | Successful and terminally failed topics | Done and failed topic files for unattended runs. |
| Audience and quality | Views, watch time, retention and post-publication corrections | YouTube statistics and scene retention. |

## Risks, open questions and roadmap

The largest risks sit outside the code: YouTube policy and API access, and the stock providers the visuals depend on.

| Risk | Impact | Mitigation today |
| --- | --- | --- |
| YouTube flags the channel as inauthentic or repetitive content | Demonetisation or strikes | Private by default, human review, fact-check, varied music, previous titles passed to the writer |
| A factual error reaches a published video | Lost credibility, corrections | Two-model fact-check with web sources, claims-to-verify list, human review |
| A visual's licence or credit is wrong | Copyright claims | Licence filter and automatic credits; NASA partner images (ESA, universities) still need a manual check |
| Stock providers shrink | Fewer or weaker visuals | Pexels paused new API keys in 2026 and Pixabay serves stills at most 1280 px wide; seven providers plus AI visuals spread the risk |
| YouTube API access breaks | Uploads fail or stay private | Preflight login check; unverified projects stay private until the compliance audit; Testing-mode logins expire about every 7 days |
| Narration cost grows with length | Budget overrun | A 6-minute video is about 5,000–6,000 ElevenLabs characters, shown before committing; only changed scenes are re-voiced |
| UI responsibilities are concentrated in large files | Slower iteration on the creator workflow | The pipeline is split into stage modules (`videogen/`). `webui.py` and `webui/app.js` are still single files of about 2,000 lines each; split them as those areas change. |

**Open questions**

- When should the Google Cloud project go through the YouTube API compliance audit?
- What should the first-run time and cost targets be after measuring the baseline? (`costs.json` now records each video's spend, so the cost baseline can be read from the first real videos.)

### Later roadmap

From the README's ideas for later:

- NASA and ESA video clips, and maps for history and geography topics.
- Claude writes the pinned comment and community posts.
- Storyblocks as a paid stock library once there is an API contract. Coverr stays out because its terms exclude commercial use.

Proposed from the gaps in this document:

- Track total cost per video (Claude, ElevenLabs, fal.ai, web searches) next to the ElevenLabs count. Done: `costs.json` per project, shown on the project page, the Videos cards and in each job's log.
- Log corrections made after publishing, to measure how well the fact-check works.
- Hosted mode for a team or a single remote user: sign-in with per-user roles (creator, reviewer), each channel's YouTube login and API keys kept on the server, several jobs running at once, and project storage off the local disk. Real authentication would replace today's localhost-only safeguards.

Proposed in December 2026:

- A layered Editor (timeline, characters, keyframes, sound, AI styles, a shared library, publishing a specific export): [VIDEO_EDITOR_PROPOSAL.md](VIDEO_EDITOR_PROPOSAL.md), requirements in [EDITOR_PRD.md](EDITOR_PRD.md), tasks TASK-028 to TASK-046 in [EDITOR_PLAN.md](EDITOR_PLAN.md).
- An Assistant: a chat dock that stays open across pages, answers from the project's state, edits the script and the Editor with Undo, starts any action behind its cost card, reviews a video and plans a new one: requirements in [ASSISTANT_PRD.md](ASSISTANT_PRD.md), tasks TASK-066 to TASK-073 in [ASSISTANT_PLAN.md](ASSISTANT_PLAN.md).

Decided in review of the open questions:

- Publish Shorts to TikTok and Instagram Reels as well as YouTube. The Editor plan narrows this: a vertical MP4 and post text for both at launch, direct Reels posting through Meta's API once the Settings page's account check passes for your professional account (TASK-045), and no direct TikTok posting for a solo-creator tool.
- Split `pipeline.py` into modules (script, voice, visuals, render, YouTube) before the next round of features. Done: see System architecture.
