# Hi-def implementation plan

Last updated: 2026-12-23 · Status: approved by the creator on 2026-12-23, every question as assumed; TASK-140 to TASK-146 are DONE: every task of the plan is built (the creator has yet to choose the soft look's finish) · Tasks TASK-140 to TASK-146 for [BACKLOG.md](BACKLOG.md)

Asked for by the creator on 2026-12-22, after their first 3D video: "I interest in more high quality, hi-def animation/output". Today every video is 1920×1080 at 30 frames a second, whatever it is made of. This plan lets a video be made at 2560×1440 or 3840×2160, makes what the app draws itself sharp at that size, says what will not be sharp before the wait, and gives the 3D picture itself a pass, because more pixels alone do not make a plain picture rich. It works as the Editor's and the 3D scenes' plans did: one task, one commit on `improvements`, the full suite passing first, the task's section written into BACKLOG.md when it is done. Points are the backlog's.

## What the creator gets

| The creator | Gets |
| --- | --- |
| exports an edit | a choice of size beside the layout: 1080p, 1440p or 4K, with what it will cost in time said first |
| chooses a larger size | titles, captions, charts, drawings and drawn characters drawn at that size, and the 3D scenes rendered at it when asked for, with the time said first |
| has pictures and clips that are smaller than the size | a list of them before the export starts ("5 pictures and 2 clips will be scaled up") |
| goes back to 1080p | nothing made again: each size keeps what it made |
| uploads a larger file | an upload that shows how far it is and goes on after a break |
| wants a richer 3D picture | a cleaner soft look (no grain in the shading), a High level for a final, and a richer look chosen from frames rendered side by side |
| makes a video from a script (the scene workflow) | the same choice of size as a setting |

## What was measured

On the creator's Windows computer (Xeon Silver 4114, 20 threads, 31 GB; Quadro K4200), the app in WSL, Windows' Blender 5.3, on 2026-12-23. One 3D shot: a farm, two of the reworked characters, one skipping to a mark, the camera pushing in, the soft look, 16 passes.

| Size | A 3D frame | A minute of 3D (1800 frames) | The file (H.264, CRF 20, as today) | Encoding |
| --- | --- | --- | --- | --- |
| 1920×1080 | 1.7 s | 51 min | 1 (2.4 Mbit/s in this clip) | 26 frames a second |
| 2560×1440 | 3.2 s | 1 h 36 min | 1.5 times | 15 frames a second |
| 3840×2160 | 7.3 s | 3 h 39 min | 2.9 times | 8 frames a second |

- **4K renders work on this graphics card**, at 4.3 times the time of 1080p. 1440p costs 1.9 times.
- **More pixels sharpen edges and add nothing else.** The same area of the same frame at the three sizes, side by side as a 4K screen shows them: eyelashes and fence posts are crisper at 4K, a little at 1440p; everything else is the same picture, because the models are smooth shapes in plain colours. The shading has a fine grain at all three sizes (16 passes). What makes the picture look simple is its surfaces and its light, not its size.
- **A file grows more slowly than its pixels**: 1.5 times at 1440p, 2.9 times at 4K. The creator's twelve finished videos are 2.3 to 6.8 Mbit/s at 1080p (38 to 543 MB).
- **1080p frames scaled up** to 1440p or 4K make a file of the same size as frames rendered at that size, in the time of an encode alone.
- **H.265** made the same clip in about 0.4 of the size (CRF 22 against H.264's CRF 20; whether the two look the same was not judged).
- YouTube's own recommended upload settings (read 2026-12-23): H.264 High, BT.709, and 8, 16 and 35 to 45 Mbit/s for 1080p, 1440p and 4K at 30 frames a second. The app's files are far below these because a cartoon needs less; that is fine for a quality-based encode.
- **The Editor's compositor at these sizes** (measured for TASK-140 on 2026-12-23: a 20-second edit with a fade, a clip, two characters, a title and a caption, four workers, while other work shared the processor): 10.6 frames a second at 1080p, 5.6 at 1440p and 2.0 at 4K, so a minute of such an edit takes about 3, 5 and 15 minutes. Its files are 2.2, 3.0 and 5.6 Mbit/s. The memory is in the encoders, not in the compositor: four of them held 5.3 GB at 1080p, 8.0 GB at 1440p and 16.5 GB at 4K, and with their threads limited at a larger size 4.5 GB and 9.1 GB, in the same time (BACKLOG.md, TASK-140).
- **An enlarged picture stays soft.** A 1080p picture enlarged to 1440p keeps about two thirds of the sharpness of the same scene drawn at 1440p, and enlarged to 4K under a half, whichever filter scales it (bilinear 57 % and 37 %, bicubic 68 % and 46 %, Lanczos 72 % and 49 %). A title drawn at the size has an edge 1.9 times as sharp at 1440p and 1.6 times at 4K as the 1080p export scaled up.
- **The Editor's exports already say what YouTube asks for**: H.264 High, BT.709 and limited range in the file, level 4.0, 5.0 and 5.1 at the three sizes (read with `ffprobe` from TASK-140's exports). TASK-143 has that to do only for the scene workflow, if it lacks it there.
- Not measured: how long an upload of such a file takes from here (in November 2026 an upload ran at 10 to 25 KB/s to two other services), and what YouTube does with a 1440p upload. Creators widely report that YouTube gives an upload of 1440p or more its better codec (VP9 or AV1) at every size it is watched at, where a small channel's 1080p upload gets the older one; YouTube does not document this. Q5 below finds out.

## Summary

| Milestone | Tasks | Points | What works at the end |
| --- | --- | --- | --- |
| 1. A larger export (the first release) | TASK-140, TASK-141 | 10 | An edit is exported at 1440p or 4K; what the app draws is drawn at that size, the 3D scenes are rendered at it when asked, and the rest is scaled up and named first |
| 2. A richer picture | TASK-142 | 5 | The soft look has no grain, a final has a High level, and the look is the one the creator chose from rendered frames |
| 3. Larger files | TASK-143, TASK-144 | 6 | The encode fits the size, a smaller file is offered, and an upload shows its progress and goes on after a break |
| 4. The rest of the app | TASK-145, TASK-146 | 8 | The scene workflow has the same choice of size; stock and AI pictures are asked for at the size the video needs |

Total: 29 points.

## Questions for the creator

Each has the answer this plan assumed; the creator approved them all on 2026-12-23 ("assumptions stand").

1. **Which size is "hi-def" when nothing else is said?** Assumed: **1440p**. It costs 1.9 times the 3D render time and 1.5 times the file; 4K costs 4.3 times and 2.9 times, for edges that are a little crisper on a 4K screen. 4K is offered beside it. (TASK-140)
2. **The Editor first?** Assumed: yes. The 3D cartoons are made there; the scene workflow follows in TASK-145.
3. **30 frames a second stays?** Assumed: yes. Every time an edit stores is a frame at 30 a second; 60 would double every render and is not what makes a cartoon look better. Not planned.
4. **An upright video (9:16) stays 1080×1920?** Assumed: yes. Shorts and Reels are made for that size.
5. **Will the creator upload two short unlisted test clips** (the same 20 seconds at 1080p and at 1440p) so that the codec YouTube gives each can be read in its "Stats for nerds"? Assumed: yes, once TASK-140 can make them. If the 1440p upload gets the better codec, a 1440p export of 1080p material is worth making even without rendering anything again.
6. **Is a richer 3D picture part of this?** Assumed: yes, as TASK-142, and the creator chooses the look from frames rendered side by side. It is a matter of taste, so nothing is changed without that choice.
7. **A smaller file with H.265?** Assumed: offered as a choice for an export, H.264 stays the default. (TASK-143, after checking that YouTube takes it.)
8. **Larger AI pictures may cost more.** Assumed: nothing changes by itself; the price is said before each, as today. (TASK-146)

## Design decisions

**D1. A size belongs to an export, not to an edit.** An edit stores poses as percentages and times as frames, and its canvas as a name ("16:9"). That stays. A size level multiplies the canvas: 1080p by 1 (1920×1080), 1440p by 4/3 (2560×1440), 4K by 2 (3840×2160). The Editor's preview, its proxies and a 3D draft stay as small as they are, so the Editor is as fast as today. The last size chosen is remembered with the edit.

**D2. Thirty frames a second.** Nothing in this plan changes it.

**D3. Made again, or scaled up.** What the app makes from data is made again at the export's size: titles and captions (they already are), charts, drawings, drawn characters, 3D scenes. What came as pixels is scaled up: photos, AI pictures, AI clips, stock footage. The export says which before it starts.

**D4. Time is the price, and it is said first.** The export's dialog says what a size costs before anything starts: the 3D scenes to render at that size, with the time from this computer's own recorded renders (as 3D scenes already estimate), and the pictures and clips that will be scaled up. Rendering the 3D scenes at the size is a choice; without it the 1080p clips are scaled up, in the time of an export alone.

**D5. Each size keeps what it made.** A 3D render's key already holds its size; a chart, a drawing and an export's chunks are kept by size too. Going back to 1080p, or to 4K a second time, makes nothing again. A key also holds the encoder's settings, so changing them makes a clip anew instead of reusing an old one.

**D6. One table of sizes.** Python has one (`editor.CANVASES`), the browser a copy (`pose.js`), the scene workflow a third (`config.W`, `config.H`), and the Editor's stylesheet knows two sizes by their text. There is one, in Python, sent to the browser with the edit.

**D7. The record says what was made.** An export's record gains its width, height, frames a second and codec, so an export found again later (TASK-135) says what it is.

**D8. H.264 stays the default.** It plays everywhere and every service takes it. The encode gains what YouTube asks for and the app lacks (the High profile and BT.709 said in the file). A size level may have its own quality number.

**D9. An upload can be gone on with.** Today a video goes to YouTube in one piece and a break loses it. Larger files go in pieces, with their progress shown, and an upload that broke goes on from where it was.

**D10. Tests.** Sizes are a parameter of the tests that hold 1920 and 1080 today (about a hundred places). A small edit is exported for real at 2560×1440 and its frames are measured; a 3D scene is rendered at a larger size with the stand-in Blender, and one test does it with the real one at a small size of the same proportion.

## Tasks

### TASK-140: An edit exported at 1440p or 4K (5 points)

DONE on 2026-12-23: what was built, measured and left is in [BACKLOG.md](BACKLOG.md), TASK-140.

- The export's dialog has a size beside the layout for 16:9: 1080p, 1440p, 4K. It shows the pixels and the estimate (D4), and remembers the choice with the edit.
- The compositor works at the export's size. Titles, captions and shadows are drawn at it; every picture and clip is laid out by its percentages and scaled with a good filter.
- One table of sizes (D6); the Editor's canvas on screen keeps its proportion for any size; the preview and the proxies do not change.
- An export's record holds width, height, frames a second and codec (D7); an export's thumbnail is 1280×720 whatever the size.
- A chunk's key holds the encoder's settings (D5).
- Verification: a one-second edit with a title, a caption and a picture, exported for real at 2560×1440 and 3840×2160: the file's size as asked, the title's edge sharper than the same export scaled up from 1080p (measured), the picture where its percentages say. An edit made before this task exports as before, byte for byte in its frames. The whole suite.

### TASK-141: What the app makes, made at the export's size (5 points)

DONE on 2026-12-23: what was built, measured and left is in [BACKLOG.md](BACKLOG.md), TASK-141.

- A 3D scene has a render for each size it was asked at. The export's dialog offers "Render the 3D scenes at this size first", with their number and the time; they go through the 3D queue, with its Stop, and the export follows.
- A chart and a drawing are drawn again at the export's size; a drawn character's parts are drawn larger in the same proportion.
- The dialog lists what will be scaled up: each picture and clip smaller than the export needs, with its own size.
- Verification: with the stand-in Blender, an export at 1440p renders its scenes at 2560×1440 and uses them, and a second export renders nothing; a chart's lettering at 4K has a sharper edge than the 1080p chart scaled up (drawn, not scaled; measured as in TASK-140); the list names an AI clip of 1280×720 and not a chart. With the real Blender, one scene at a small size of the same proportion. Looked at: the creator's own 3D video exported at 1440p.

### TASK-142: A cleaner and richer 3D picture (5 points)

DONE on 2026-12-23: what was built, measured and left is in [BACKLOG.md](BACKLOG.md), TASK-142. High is 32 passes. The finishes are Classic (as it was, the default), Soft light, Soft light and surfaces, and these with deeper colour; the creator chooses from a page of frames on their computer, in Settings → 3D scenes.

- The soft look's shading has no visible grain at the passes a final uses, by the renderer's own settings where they do it without more passes; what it costs in time is measured and written down.
- A final has two levels: Standard (16 passes, as today) and High (more passes, measured first).
- A richer soft look, chosen by the creator from the same three shots rendered each way, side by side: softer and fuller light, surfaces that are not perfectly even (cloth, skin, ground, walls), and a gentler finish to highlights. Each way says what it costs in time. Nothing changes for an existing scene until the creator chooses.
- Verification: the frames, looked at and shown to the creator; the time of each. A test that a level's passes reach the builder and that a scene rendered before is out of date only when its look changed.

### TASK-143: An encode that fits the size (3 points)

DONE on 2026-12-23: what was measured, built and left is in [BACKLOG.md](BACKLOG.md), TASK-143. The files already said the High profile and BT.709. The quality number stayed 20 at each size, because a larger size is as near to its picture with it as 1080p is. H.265 is a choice of the Export dialog (**Format**), after YouTube's and Instagram's lists were read: about half the file for film and the soft look's 3D, little or nothing for the toon look and flat pictures. A scene workflow's clip keeps the encoder's settings and the frames a second in its record.

- The encode says the High profile and BT.709 in the file. A size level has its own quality number, chosen from measured clips.
- An export may be made as H.265 for a smaller file, when YouTube's list of what it takes has been read and has it.
- A clip's key in the scene workflow holds the encoder's settings and the frames a second (D5).
- Verification: files read back with `ffprobe`; an export made before is not made again by this task alone except where its settings changed, and then the reason is said.

### TASK-144: An upload that shows its progress and goes on (3 points)

DONE on 2026-12-23: what was built, verified and left is in [BACKLOG.md](BACKLOG.md), TASK-144. A video, a Short or an export goes in pieces of about 15 seconds each, the job says how far it is, a break is tried again by the job itself, and an upload that stays broken is kept and gone on with by the next upload of the same file with the same details. Only an upload YouTube no longer knows, whose last piece was on its way, is uncertain. Verified against a stand-in for YouTube on this computer, with the break after the second piece that this plan asks for; nothing was uploaded.

- A video goes to YouTube in pieces; the job shows how far it is; after a break it goes on from where it was, and only an upload that cannot be gone on with is "uncertain" as today.
- Before a large upload, about how long it will take, from the last upload's own speed.
- Verification: with a stand-in for YouTube that breaks after the second piece, the upload goes on and ends with one video; nothing is uploaded for real in a test.

### TASK-145: The scene workflow at a larger size (5 points)

DONE on 2026-12-23: what was built, verified and left is in [BACKLOG.md](BACKLOG.md), TASK-145. **Settings → Video → Output size** (1080p, 1440p, 4K) is the size a video made from a script is made at, from the one table of sizes; a video made at another size is out of date with "Output size changed (made at 1920×1080, now 2560×1440)" and its scenes are made again; on-screen text keeps its share of the frame; a still's zoom works in a frame of 3840×2160 at the least and one and a half times the video where that is more; a scene's chart or drawing is drawn again at the video's size. Added on the way: at a larger size the scenes' encoders share the processor's threads (the same time, half the memory). Left: the scenes' clips are kept for one size at a time, and a 3D shot rendered smaller is scaled up until the creator renders it again.

- Settings, Video: Output size (1080p, 1440p, 4K). The width, height and encode are worked out when settings are read, not once at start.
- A video made at another size is out of date, and says why; its scenes are made again at the new size.
- A callout's text and margins keep their share of the frame at any size; a still's zoom does not make frames larger than it needs.
- The Short stays 1080×1920.
- Verification: a two-scene video rendered for real at 2560×1440; a callout's height as a share of the frame the same at both sizes; the final of a 1080p video shown as out of date after the setting changed.

### TASK-146: Pictures asked for at the size the video needs (3 points)

DONE on 2026-12-23: what was built, verified and left is in [BACKLOG.md](BACKLOG.md), TASK-146. A picture is asked for as wide as the video (Wikimedia Commons, the Smithsonian and Unsplash asked for 1920 whatever the video; NASA's original and Pixabay's larger copies are taken where the video needs them), and a clip comes as the file as wide as the video. A scene's AI picture is asked for in the model's larger size (FLUX.2 [pro] 2560×1440 at about $0.075 in place of $0.045, Seedream 4.5 3840×2160 at the same price, Nano Banana Pro 4K at twice the price), with that price in every estimate and in the log first; at 1080p nothing changes (Q8). A picture or clip smaller than the video says so on the picker's results, in the log and on the scene's card. Found and fixed on the way: Commons' previews did not load, a Commons search that failed read as one that found nothing, and half a cent was said rounded down. Left: no AI picture was asked of the real fal.ai, and a larger AI picture follows the Output size with no switch of its own. Since TASK-150 it has one: **Settings → AI visuals**, `AI_IMAGE_SIZE` (as large as the video, or the model's usual size and price).

- A stock picture is asked for as wide as the output where the source has it (three sources ask for 1920 today).
- An AI picture is asked for in the model's larger size where it has one, with the price said first (Q8).
- A source that cannot be larger is said so where it is picked, not only at the export.
- Verification: the requests, read in tests with stand-ins; nothing paid.

## What this plan does not do

- 60 frames a second, or any rate but 30.
- A larger upright video.
- Making an AI clip or a photo sharper than it came (an upscaler). A clip of 1280×720 is scaled up and looks soft at 4K; the export says so.
- HDR, or any colour but today's.
- More detail in the characters themselves (hair, clothes, eyelids). They are made by the creator's generator outside this repository; a shut eyelid's bulge is known there.

## Risks

- **Time.** A minute of 3D at 4K is 3 h 39 min on this graphics card, and High passes multiply it. 1440p is the size this plan recommends for that reason, and the estimate is always said first.
- **Taste.** A richer look is judged by eye. TASK-142 shows frames before it changes anything, and may end with "as it was".
- **Memory.** The compositor holds whole frames as numbers; a 4K frame is four times a 1080p one, for each worker. TASK-140 measures it first and lowers the number of workers for a large size if it must. *Measured (TASK-140): the compositor is small; the encoders held 16.5 GB at 4K. Their threads are limited at a larger size (9.1 GB), and fewer chunks are made at once where that would not fit in half of the computer's memory.*
- **Disk.** A rendered 4K frame is 7.4 MB before it is joined into its clip: 13 GB for a minute of 3D while it renders. The frames are removed when the clip is made, as today.
- **YouTube.** Whether a 1440p upload gets the better codec is reported, not documented (Q5). The plan is worth doing without it, for the sharper edges; with it, more so.
- **The upload.** A larger file on a slow line: TASK-144 comes before larger files are uploaded as a habit.
