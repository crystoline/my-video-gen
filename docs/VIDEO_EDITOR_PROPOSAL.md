# MyVideoGen video editor proposal

**Draft · December 2, 2026**

Add an **Editor** tab to MyVideoGen where a creator can make an animated video from scratch or start with scenes the app already prepared. The creator can turn a drawing into a reusable character, animate it over a background, mix dialogue and sound effects, and preview the result. A finished video can be published to YouTube, downloaded, or saved in an asset library for the next project.

## What the app already provides

MyVideoGen can turn a topic or script into narrated scenes, fetch stock footage, generate AI images or short clips through fal.ai, animate a still image, trim a clip, and reuse AI visuals from another project. It renders MP4s and vertical Shorts with FFmpeg, adds captions and music, and uploads to YouTube with private as the app default. These are the building blocks for an editor. The current scene and shot controls give creators a way to pick and sequence visuals, but they offer no shared timeline for overlapping characters, effects, dialogue, and sound. [Product requirements](PRD.md) · [Project state](PROJECT_STATE.md)

## Creator workflow

1. **Start with scenes or a blank canvas.** Open **Editor** inside an existing project and import its prepared shots, narration, and captions as editable tracks. A new animation can also start empty. Choose a 9:16 vertical or 16:9 landscape canvas.
2. **Build the scene.** Drag in footage, a background, or a character drawing. A transparent PNG can go straight onto a character layer. Save the drawing with a name and thumbnail so it can be used again. Add multiple characters or a title by stacking layers.
3. **Animate and add effects.** Drag, trim, split, and reorder clips. Set keyframes for position, scale, rotation, and opacity, or apply simple presets such as slide in, bounce, and fade. Add transitions and use the playhead to preview the composition. For more complex motion, send a still or a prompt to the AI generator and insert the resulting clip where it fits.
4. **Build the soundtrack.** Place imported dialogue, existing ElevenLabs narration, music, and sound effects on separate tracks. Use waveforms to line up a footstep or impact with a frame, then adjust volume and fades. Preview the mix with the picture.
5. **Finish and reuse.** Review the rendered video and captions. Publish the approved render to YouTube, download it, or save the finished video or a selected range as a reusable clip. The editable project stays available for revisions.

For example, a creator making a cartoon about Mars could generate a landscape in the Cartoon style, overlay a hand-drawn rover, keyframe it rolling into view, and align a motor sound with its entrance. The creator could publish the short and reuse the same rover drawing in the next episode.

## Proposed feature scope

| Area | First release | Later expansion |
| --- | --- | --- |
| Timeline and preview | Visual and audio tracks, drag and drop, overlap, trim, split, snap, scrubbing, zoom, undo and redo, and autosave. Show a preview canvas, media bin, and properties for the selected clip. | Nested scenes, reusable timeline templates, and more advanced editing tools. |
| Characters and animation | Import flat drawings, select from the asset library, arrange layers on the canvas, and animate transforms with keyframes and motion presets. Support titles, fades, transitions, and simple effects such as tint and drop shadow. | Background removal, simple in-app drawing, layered characters with movable body parts, reusable poses, and lip sync. |
| AI generation | Offer **Cartoon**, **Anime**, **Realistic**, and **Custom** styles. Generate a still or short clip from text or animate a supplied still using the existing provider. Preview outputs and insert only the takes the creator selects. | Multi-shot generation using character references, plus model-specific controls and additional styles where supported. |
| Audio and captions | Import audio and SRT files, reuse generated narration and captions, and place music and effects with independent volume, mute, and fades. Keep captions tied to their narration when clips move or are trimmed, and allow text corrections in the editor. | In-app recording, automatic ducking in the editor, and AI-generated sound effects. |
| Assets and output | Reopen editable projects, save source media and rendered clips in the shared library, and export 1080p MP4 in vertical or landscape layouts with optional burned-in captions. Connect the approved export to the existing YouTube upload flow. | Save editable scene templates with their source media, add more export presets, and integrate additional platforms where the app is eligible. |

### AI styles and reusable characters

A **style** controls how a video looks. The existing channel profile continues to hold channel settings such as topic, voice, and language. A project style supplies default prompt guidance for new generations, with per-shot overrides and a reference image when the selected model accepts one. Show the prompt, model, expected output, and estimated cost before a paid request. Keep completed takes with their generation settings and record spending through the existing cost tracker.

The same saved drawing is the dependable way to keep a character consistent across scenes. Offer AI-generated motion as another take that the creator can audition. A style preset or reference image can guide generation, and character appearance can still vary between generated takes.

### Publishing

- **YouTube and Shorts.** Reuse the existing account connection. Show the selected channel, exact render, title, description, visibility, credits, and AI disclosure before upload. Keep private as the default and require explicit confirmation for public or scheduled posts. YouTube removed its former private-only restriction for uploads from unverified API projects on November 2, 2026, so the older audit note in the project documentation needs revisiting when this work begins. [YouTube Data API revision history](https://developers.google.com/youtube/data/revision_history)
- **Instagram Reels.** Provide a vertical MP4 and copyable post text at launch. Evaluate direct publishing with an eligible professional account and the required permissions. [Meta content publishing documentation](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
- **TikTok.** Provide the same download workflow. TikTok’s Direct Post guidelines exclude utilities for accounts managed by the developer or their team, so keep direct posting off the roadmap for the current solo-creator app. Reassess if the product serves a wider creator audience. [TikTok content sharing guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines)

## Technical approach

- **Extend the current app.** Use the existing Flask API, JavaScript web UI, and project folders. Give the editor a versioned timeline document with track order, stable asset IDs, source trims, clip positions, keyframes, caption links, and canvas settings. The existing `timeline.json` is generated by the narration pipeline. Import it as a snapshot so timeline edits and subsequent scene builds can proceed independently. Keep the existing scene and CLI workflows available.
- **Make edits recoverable.** Autosave complete revisions. Use project-local copies of library media so a project can reopen after the source project or library entry is removed. Keep source, licence, credit, and AI provenance with each asset and carry those fields into clips derived from it. Show them on the publish screen for the media used in the selected export.
- **Use one timing model.** Use integer frame positions at 30 fps for timeline edit points and keep embedded audio in sync while mixing. Use the same timing, layer order, and effect settings for interactive browser preview and FFmpeg export. Validate an early cut with overlapping transparency, keyframes, captions, and a sound cue to check that preview and render agree.
- **Render and publish a specific revision.** Reuse the app’s job queue for generation, preview renders, exports, and uploads. Export an immutable snapshot and associate publishing with that completed export. Adapt the existing YouTube helper to accept the editor export and its metadata, since the current uploader reads fixed project outputs such as `final.mp4`. Track the provider response so a retry after an ambiguous upload can be reconciled before attempting another post.

## Delivery and release criteria

| Milestone | Deliverable | Acceptance check |
| --- | --- | --- |
| 1. Timeline and export | Editor entry points, import from prepared scenes, layer and audio controls, autosave, and FFmpeg export. | Open a prepared project and a blank project. Import a character, animate it above a background, align a sound effect, reopen the edit, and export in both aspect ratios with picture, captions, and sound aligned. The existing scene and CLI builds still pass their regression tests. |
| 2. AI, asset library, and YouTube | Style presets, generation from the editor, reusable media and rendered ranges, and the publish screen. Together with milestone 1, this is the first release. | Use the same drawing in a second project, generate a clip after confirming its estimate, save a rendered range, and upload an approved test render privately to the intended YouTube channel. Verify credits, disclosure, and recovery from a failed job. |
| 3. Character and distribution tools | Layered rigs, poses, lip sync, editable templates, and an Instagram Reels integration if eligible. | Reuse an editable character setup across episodes and verify any new publishing integration against a real eligible account before release. |

**Working assumptions.** Design for the current local, single-creator setup. Use a 30–60 second animated short as the first end-to-end test, with landscape output available in the same release. Start with the existing AI provider and price-estimate flow. Treat layered character rigs and multi-shot AI consistency as follow-up work.

**Success measures.** Track time from first timeline edit to a usable export, asset reuse across projects, AI spend per exported minute, and render and upload success rates. Measure the first few real projects before setting targets.
