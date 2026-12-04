# Backlog

Work items for the open rows of the PRD's "Creator workflow and priorities" table ([PRD.md](PRD.md)). Order follows priority, then dependency: P0 first, and the build preview reuses the recovery and estimate work. TASK-028 onwards are the Editor ([EDITOR_PRD.md](EDITOR_PRD.md)); their detail, order and verification live in [EDITOR_PLAN.md](EDITOR_PLAN.md) until each one is done and gets its section here. TASK-066 to TASK-073 are the Assistant ([ASSISTANT_PRD.md](ASSISTANT_PRD.md)), planned the same way in [ASSISTANT_PLAN.md](ASSISTANT_PLAN.md).

| ID | Task | PRD row | Priority | Estimate | Status |
| --- | --- | --- | --- | --- | --- |
| TASK-001 | Persistent job history and failure recovery | Recover a failed stage | P0 | 3 | DONE |
| TASK-002 | Render and thumbnail staleness with reasons | Review and export | P0 | 3 | DONE |
| TASK-003 | Upload confirmation: signed-in channel and disclosure | Review and export | P0 | 2 | DONE |
| TASK-004 | Setup checks before queuing voice and upload stages | See setup and cost at the point of use | P0 | 2 | DONE |
| TASK-005 | Cost estimates for every paid action, including triggered work | See setup and cost at the point of use | P0 | 5 | DONE |
| TASK-006 | One-click build preview with stage progress | Build a preview after script approval | P1 | 3 | DONE |
| TASK-007 | Visual provenance: provider, licence and how each shot was chosen | Review visuals quickly | P1 | 5 | DONE |
| TASK-008 | Reusable visual and output preferences per channel | Reuse a channel workflow | P1 | – | DEFERRED |
| TASK-009 | Split `pipeline.py` into stage modules | Roadmap: split before the next features | P2 | 5 | DONE |
| TASK-010 | Track what each video has cost | Roadmap: total cost per video | P2 | 5 | DONE |
| TASK-011 | A scene's own number of visuals | Shape each scene's look and sound | P1 | 2 | DONE |
| TASK-012 | A transition per scene, with a default | Shape each scene's look and sound | P1 | 5 | DONE |
| TASK-013 | Music cues: a scene can change the music | Shape each scene's look and sound | P1 | 5 | DONE |
| TASK-014 | fal.ai inputs per model, and animating a still | Review visuals quickly (AI visuals) | P1 | 3 | DONE |
| TASK-015 | Claude writes the prompts for AI images | Review visuals quickly (AI visuals) | P1 | 3 | DONE |
| TASK-016 | Extra shots that are clips play on the Visuals tab | Review visuals quickly | P1 | 1 | DONE |
| TASK-017 | Automatic number of visuals from the scene's length and its clips | Shape each scene's look and sound | P1 | 5 | DONE |
| TASK-018 | A pause after each scene, and an ending that fades out | Shape each scene's look and sound | P1 | 3 | DONE |
| TASK-019 | Animate a picture from any source | Review visuals quickly (AI visuals) | P1 | 3 | DONE |
| TASK-020 | Reuse AI visuals made for other videos | Review visuals quickly (AI visuals) | P1 | 3 | DONE |
| TASK-021 | Silent scenes | Shape each scene's look and sound | P1 | 5 | DONE |
| TASK-022 | Claude suggests transitions and picture motion when it writes the script | Shape each scene's look and sound | P1 | 3 | DONE |
| TASK-023 | Choices of motion when animating a picture | Review visuals quickly (AI visuals) | P1 | 2 | DONE |
| TASK-024 | Visuals card: one main view and a strip of all its visuals | Review visuals quickly | P1 | 3 | DONE |
| TASK-025 | Claude suggests silent scenes | Shape each scene's look and sound | P1 | 2 | DONE |
| TASK-026 | Use part of a clip: a start and end time | Review visuals quickly | P1 | 3 | DONE |
| TASK-027 | Prepare the whole video with Claude, up to the review | Build a preview after script approval | P0 | 8 | DONE |
| TASK-028 | Editor document, revisions and scriptless projects | Editor: a versioned timeline document | P0 | 5 | DONE |
| TASK-029 | Compositor spike and chunked export | Editor: export matches preview | P0 | 8 | DONE |
| TASK-030 | The sound mix | Editor: export matches preview | P0 | 3 | DONE |
| TASK-031 | Import prepared scenes | Editor: import prepared scenes | P0 | 5 | DONE |
| TASK-032 | The Editor interface | Editor: edit on a timeline | P0 | 8 | DONE |
| TASK-033 | The browser preview | Editor: export matches preview | P0 | 5 | DONE |
| TASK-034 | Transform, keyframes, presets and effects | Editor: animate layers | P0 | 3 | DONE |
| TASK-035 | Captions | Editor: captions follow their narration | P0 | 3 | DONE |
| TASK-036 | The export job and dialog | Editor: export a 1080p MP4 in either layout | P0 | 3 | DONE |
| TASK-037 | The shared library | Editor: a shared asset library | P1 | 5 | DONE |
| TASK-038 | Styles and generation from the editor | Editor: generate in a style | P1 | 5 | DONE |
| TASK-039 | Save a render as a reusable clip | Editor: a shared asset library | P1 | 2 | DONE |
| TASK-040 | The publish screen and uploading an export | Editor: publish a specific export | P1 | 5 | DONE |
| TASK-041 | Estimates, setup checks, settings and docs | Editor: cost, setup and settings | P1 | 3 | DONE |
| TASK-042 | Layered characters and poses | Editor: character tools | P2 | 8 | DONE |
| TASK-043 | Lip sync from word timings | Editor: character tools | P2 | 5 | DONE |
| TASK-044 | Editable scene templates | Editor: character tools | P2 | 3 | DONE |
| TASK-045 | Instagram Reels direct posting, if eligible | Editor: distribution | P2 | 5 | DONE |
| TASK-046 | Background removal and simple drawing | Editor: character tools | P2 | 5 | DONE |
| TASK-047 | Sounds on any audio track | Editor: edit on a timeline | P2 | 1 | DONE |
| TASK-048 | Music ducking in the Editor's mix | Editor: export matches preview | P2 | 3 | DONE |
| TASK-049 | Keyframe easing curves | Editor: animate layers | P2 | 2 | DONE |
| TASK-050 | Claude keeps the best of several AI takes | AI visuals | P2 | 2 | DONE |
| TASK-051 | A pause of its own after any scene, and Claude's longer pauses after striking lines | Pacing | P2 | 2 | DONE |
| TASK-052 | Cut out characters from a sheet | Editor: characters | P2 | 3 | DONE |
| TASK-053 | Remove the background of each character cut from a busy sheet with AI | Editor: characters | P2 | 2 | DONE |
| TASK-054 | First browser walkthrough of the Editor, and its fixes | Editor | P1 | 2 | DONE |
| TASK-055 | Find the characters of a busy sheet with AI | Editor: characters | P2 | 1 | DONE |
| TASK-056 | Flip-book clips: pictures shown in turn | Editor: characters | P2 | 2 | DONE |
| TASK-057 | Narration made in the Editor with ElevenLabs | Editor: sound | P2 | 2 | DONE |
| TASK-058 | Word timings for an imported sound (speech-to-text) | Editor: sound | P2 | 2 | DONE |
| TASK-059 | Live check of the services from a terminal (`--smoke`) | Setup | P2 | 1 | DONE |
| TASK-060 | Solo on the sound tracks, and Flip horizontal for pictures and characters | Editor | P2 | 1 | DONE |
| TASK-061 | Overlapping clips told apart: lanes, colours, thumbnails, name tags, click-through | Editor | P1 | 2 | DONE |
| TASK-062 | Layer order: Bring forward, Send back, the stack at the playhead, Dim the other layers | Editor | P1 | 1 | DONE |
| TASK-063 | Motion path: the keyframes traced on the canvas with a dot each, Draw a path… | Editor | P1 | 2 | DONE |
| TASK-064 | Walk across, Face the way it moves, Turn along the path | Editor | P1 | 2 | DONE |
| TASK-065 | A picture fitted to the video model before it is animated (small cut-outs were refused) | Visuals, Editor | P0 | 1 | DONE |
| TASK-066 | Assistant: the dock, threads and the first answer | Assistant | P1 | 5 | DONE |
| TASK-067 | Assistant: read tools and the health check | Assistant | P1 | 3 | DONE |
| TASK-068 | Assistant: edit tools, undo and the refresh | Assistant | P1 | 4 | DONE |
| TASK-069 | Assistant: job tools and the cards | Assistant | P1 | 5 | DONE |
| TASK-070 | Assistant: the review | Assistant | P1 | 3 | DONE |
| TASK-071 | Assistant: plans, a new project from the chat, the brief | Assistant | P1 | 5 | DONE |
| TASK-072 | Assistant: context, chips, attachments and notes | Assistant | P2 | 3 | DONE |
| TASK-073 | Assistant: composing an edit from a brief (later) | Assistant | P2 | 8 | TODO |

## TASK-001: Persistent job history and failure recovery

Web jobs live only in server memory, so a failure disappears when the server restarts and a job cut off by a restart leaves no trace.

- [x] Each project keeps a bounded job history (`jobs.json`): action, label, status, error, request, queued/started/finished times.
- [x] A job still marked queued or running in the history, but unknown to the running server, shows as interrupted.
- [x] The project reports its open failure: the newest failed or interrupted job whose action has not succeeded since, unless dismissed.
- [x] The failure names its stage, a fix hint matched to the error (missing key, ElevenLabs refusal, FFmpeg, YouTube login, network, no visual found), and a retry when retrying is safe; an upload retry asks to check YouTube Studio first.
- [x] The project page and its Videos card show the failure after a restart; the creator can retry or dismiss it.

Verification: PARTIALLY VERIFIED. `tests/test_recovery.py` covers persistence across a restart, interruption, settling, dismissal and hints; the full suite passes (110). The browser panel was syntax-checked, not exercised in a browser.

## TASK-002: Render and thumbnail staleness with reasons

The render is flagged outdated only when narration clips, visual files or the music choice change after it.

- [x] Rendering records what it was made from: scene order and narration, each scene's visual and extra shots, callouts and charts, cross-fade, voice tone, music track, level and ducking, and whether callouts are on.
- [x] The video is outdated when any of these differ, and the project lists which changed.
- [x] The thumbnail is outdated when its text, title, background scene or that scene's visual changed, with the reason.
- [x] Projects rendered before this change keep today's file-time check.

Verification: PARTIALLY VERIFIED. `tests/test_staleness.py` covers each named change and the fallback; the FFmpeg flow test in `tests/test_render.py` shows a real render and thumbnail writing the record. Full suite: 115 passed. The browser lists were syntax-checked, not exercised in a browser. Charts count through the scene's visual, since a chart is shown only when used as one.

## TASK-003: Upload confirmation: signed-in channel and disclosure

- [x] The upload panel names the YouTube channel the saved login belongs to (looked up on request and cached), or says the login is missing or expired.
- [x] A video that uses AI-generated visuals shows that the synthetic-media disclosure will be set, with the box ticked and locked.
- [x] The upload confirmation lists channel, privacy, schedule and disclosure.

Verification: PARTIALLY VERIFIED. `tests/test_publish.py` covers the lookup, its cache and error states with a faked YouTube API, and the AI flag. Not checked against the real YouTube API (needs the user's sign-in) or in a browser. An expired or missing sign-in blocks the upload button; a lookup that fails for another reason (such as no network) still allows upload, and the confirmation says the channel could not be checked.

## TASK-004: Setup checks before queuing voice and upload stages

- [x] Voiceover, re-voice and build jobs are refused before queuing, with the fix, when the ElevenLabs key or the effective voice ID (channel voice or `ELEVENLABS_VOICE_ID`) is missing.
- [x] Upload jobs are refused before queuing when `client_secret.json` or the saved login is missing.
- [x] The browser shows the same checks at the step that needs them.

Also covered: Claude steps (script creation, fact-check, rewrite, extras, chapters, translations, dubs) need `ANTHROPIC_API_KEY`; render, Short, sound preview and thumbnail need FFmpeg; an upload is also refused when a lookup in the last five minutes found the sign-in expired (no extra network call). The build action (TASK-006) will reuse these checks.

Verification: VERIFIED for the server checks (`tests/test_setup_checks.py`, full suite 121 passed). The browser's use of them was syntax-checked, not exercised in a browser.

## TASK-005: Cost estimates for every paid action

- [x] One server-side estimate per action lists each paid item: service, what, units, and an approximate amount where a price is configured.
- [x] Triggered work is included: chapters suggested at render (`AUTO_CHAPTERS`), Claude picks (`AUTO_PICK=auto`), scenes set to AI-generated, translations at upload (`CAPTION_LANGUAGES`), fact-check web searches.
- [x] The browser's confirmation for each paid action is built from that estimate.

Assumption: Claude amounts are rough per-call figures (writing $0.03, fact-check $0.04 plus $0.01 per web search, smaller calls $0.01), kept in `CLAUDE_COST` in `webui.py`, because real cost depends on model and text length. They are labelled "about". Saved translations are counted as free, since they are reused. The browser now saves unsaved edits before showing the estimate, so cancelling the confirmation keeps the edits saved. The picker's AI Generate button keeps its own confirmation at the configured price.

Verification: VERIFIED for the estimates (`tests/test_estimates.py`; full suite 125 passed). The browser confirmations were syntax-checked, not exercised in a browser.

## TASK-006: One-click build preview with stage progress

- [x] After script approval, one action runs voiceover, visuals and render in order, skipping finished work.
- [x] Its confirmation shows the combined estimate (TASK-005); the job reports its current stage.
- [x] A failed build resumes from the failed stage (TASK-001), reusing completed outputs.

A build needs ElevenLabs only while narration is missing. A failed build is shown at the step that failed (for example "Visuals", opening the Visuals tab), and a later successful render also settles it.

Verification: VERIFIED for the job (`tests/test_build.py` runs real FFmpeg renders with faked paid services; full suite 128 passed). The browser buttons and step display were syntax-checked, not exercised in a browser.

## TASK-007: Visual provenance

- [x] New visuals record provider, licence and how they were chosen: automatic, automatic fallback, Claude's pick, your pick, your upload, AI-generated, chart.
- [x] The Visuals tab summarises missing, fallback, automatic and creator-selected shots, and can filter by them.
- [x] Each card shows source, licence and how it was chosen; older visuals show "not recorded".
- [x] "Fetch missing" keeps every creator selection.

"Fallback" means any search other than the planned one: another source, the shortened query or a generic space picture. Providers with one licence for everything (Pexels, Pixabay, Unsplash, NASA, fal.ai) get that licence by name. NASA results now keep their provider too.

Verification: VERIFIED for recording and the project state (`tests/test_provenance.py`, updated expectations in `tests/test_stock.py` and `tests/test_vision.py`; full suite 131 passed). The Visuals tab summary and filter were syntax-checked, not exercised in a browser.

## TASK-008: Reusable visual and output preferences per channel (deferred)

Length, voice, language and music channel defaults already apply when a video is created. The PRD adds further preferences only when repeated overrides show a need; none is recorded yet.

## TASK-009: Split `pipeline.py` into stage modules

The PRD's roadmap splits `pipeline.py` (3,584 lines) before the next round of features.

- [x] A `videogen` package with one module per stage: `writer` (script), `voice`, `visuals`, `render`, `youtube`, on top of `config`, `common`, `claude` and `channels`.
- [x] Code moved without changes in behaviour; modules reach each other as `module.name`, so settings changes and test fakes are seen by every caller.
- [x] `pipeline.py` keeps the command line and every old name: `pipeline.<name>` reads and sets the name on its module, so `webui.py`, the tests and the commands work unchanged.
- [x] One commit per step, with the full suite passing after each.

The move was done by a script that qualified each cross-module reference from the syntax tree, so no name was retyped by hand. Two lookups by name in a string were adjusted by hand: the repository folder (`SCRIPT_DIR`) and the provider key check. `load_manifest` moved to `common` so the modules depend on each other in one direction only (settings → helpers → Claude → channels → script → voice → visuals → render → YouTube).

Verification: VERIFIED. The full suite (135, including the new `tests/test_modules.py`) passed after each of the six commits, and `pipeline.py --help` runs. `tests/test_modules.py` checks that each name is defined in one module, that modules import siblings rather than their names, and that `pipeline.<name>` reads and sets the defining module. The web interface was not opened in a browser for this change; it imports the same names through `pipeline` as before.

## TASK-010: Track what each video has cost

The PRD's roadmap: total cost per video (Claude, ElevenLabs, fal.ai, web searches) next to the ElevenLabs count. It also replaces the guessed Claude amounts in the estimates with measured ones.

- [x] Every paid call is recorded in the project's `costs.json` when it is made: Claude (tokens by kind, web searches, model, price), ElevenLabs narration (characters per scene), fal.ai (images or clips at the configured price). Calls outside a video (topic ideas) go to `costs.json` in the projects folder.
- [x] Claude is priced from each response's `usage` at Anthropic's list prices (`CLAUDE_PRICES` in `videogen/claude.py`), including cache writes and reads and $10 per 1,000 web searches; a model without a price is recorded with its tokens and named as unpriced.
- [x] A call is recorded even when Claude refuses or cuts off the answer, and a fact-check search that pauses and continues counts as one call. Recording never stops the work: a ledger that cannot be written only logs a note.
- [x] The project page shows the total with a row per kind of call; Videos cards show each video's total and the Videos page all videos together; every web job's log ends with what it spent; the command line says what the video has cost so far after each run, also when it fails.
- [x] Narration is priced when `ELEVENLABS_COST_PER_1K` is set (Settings, Voice generation), in totals and estimates; otherwise it stays in characters.
- [x] Estimates use the average of the latest 10 recorded calls of the same kind and model, and the old per-call guesses until there are some.

Assumptions: prices are list prices as of November 2026 and leave out discounts, taxes, fast mode and Batch rates (MyVideoGen uses none of them). Narration is priced when shown rather than when recorded, because the price per character is the creator's own figure from their plan; setting it later prices earlier narration too. A job's spend line counts the calls recorded in its own project during the job.

Verification: VERIFIED for recording, pricing, totals, the job line, the command-line line and the estimates (`tests/test_costs.py`, the fal.ai check in `tests/test_ai.py`; full suite 146 passed). No real Claude, ElevenLabs or fal.ai call was made: the tests use fake responses with set token counts. The project-page panel, card totals, Videos total and the new Settings field were syntax-checked, not exercised in a browser.

## TASK-011: A scene's own number of visuals

Extra shots existed, but only long scenes got them, and only through the global `SHOT_SECONDS`. The creator wants to choose per scene.

- [x] A scene can set how many visuals it shows, 1 to 6 (`"shots"` in `script.json`); without it, `SHOT_SECONDS` decides as before (at most 3).
- [x] The visuals are shown one after another, split evenly over the scene, in one rendered segment.
- [x] Missing extra shots are fetched from the scene's search with the other visuals and counted in the estimate; scenes set to AI-generated get only the shots the creator generates and picks.
- [x] Any shot up to the sixth can be picked in the Visuals tab, where each card has a **Visuals** choice (Automatic, or 1 to 6).
- [x] Changing the number marks the video outdated as "Visuals changed (scene N)"; renders from before the change stay current.

Assumption: shots beyond the chosen number are kept in `assets.json` (so going back to more shots restores them) and still appear in the description's credits, as they did when `SHOT_SECONDS` changed.

Verification: VERIFIED for the server, fetching, rendering and staleness (`tests/test_shots.py`, `tests/test_staleness.py`). The Visuals card control was syntax-checked, not exercised in a browser.

## TASK-012: A transition per scene, with a default

Every scene cross-faded into the next; only the length (`CROSSFADE`) could change, and 0 meant hard cuts everywhere.

- [x] A scene can choose how it appears after the scene before it (`"transition"` in `script.json`): a cut or one of 15 FFmpeg xfade effects (cross-fade, dip to black or white, wipes, slides, smooth slides, circles, zoom, blur, pixelate, radial).
- [x] Scenes without their own use `TRANSITION` (Settings, default cross-fade). `CROSSFADE` is every transition's length; 0 still cuts everywhere.
- [x] The quick join handles a different transition at each boundary, including cuts (no extra frames, no encoded piece); the full re-encode fallback gives the same video.
- [x] Choosing another effect of the same length re-renders no scene and re-makes only that transition; switching to or from a cut re-renders the two scenes it joins.
- [x] An effect this FFmpeg lacks falls back to a cross-fade with a note.
- [x] The render record names "Transition changed (scene N)" and "Default transition changed"; renders from before the change stay current.
- [x] The Visuals tab's cards have **Transition in** (from the second scene), and Settings has the default next to the length.

Assumptions: the transition belongs to the scene that appears (as in most editors), so the first scene has none, and neither does the first scene of a Short. All transitions share one length. "Cross-fade length changed" now reads "Transition length changed".

Verification: VERIFIED for choosing, rendering, both joins, caching, the visible effect, saving and staleness (`tests/test_transitions.py`, plus the updated `tests/test_render.py`, `tests/test_shots.py` and `tests/test_staleness.py`). The Visuals card and Settings controls were syntax-checked, not exercised in a browser.

## TASK-013: Music cues: a scene can change the music

The creator asked for separate music per scene. Scenes last 10 to 30 seconds, so a new track on every scene would sound choppy; the creator chose cues instead: a scene can start another track, or silence, which plays on until a later scene changes it.

- [x] A scene's `"music"` in `script.json` is a track in the music library or `"none"`; without it the music carries on. The video's own track (or the default) plays until the first cue, and a cue on the first scene replaces it.
- [x] The mix builds the music from these sections: each track looped and levelled on its own (so `MUSIC_VOLUME` means the same for every track), silence where there is none, a 2-second cross-fade centred on each change (shorter if a section is), and ducking under speech as before.
- [x] The Short and the 45-second sound preview hear the same cues; a Short that starts mid-video starts with the music playing there.
- [x] Saving accepts library tracks and `"none"` only, but keeps a saved cue whose track has since left the library (it then changes nothing, with a note at render).
- [x] The render record names "Music cue changed (scene N)", including a cued track's file changing; cues only re-mix the sound, never re-render scenes.
- [x] The Visuals tab's cards have **Music from here**, and the Video tab's music picker links to the scenes that change the music.

Assumptions: a track that returns at a later cue starts again from its beginning. Consecutive scenes cueing the same track play it on without restarting.

## TASK-014: fal.ai inputs per model, and animating a still

Every fal.ai model got FLUX's input (`image_size: landscape_16_9`, `num_images`), so better models either ignored the shape (square pictures), refused the size, or came out small; Kling 2.6 and 3 clips were billed for sound the render drops; and clips could only come from words.

- [x] Each model family gets the input it understands, matched on the model id: FLUX.2 at 1920×1080 (one image per request, asked again for more), Seedream 4.5 at 2560×1440, Nano Banana Pro at 16:9 2K, other models FLUX's standard 16:9 size.
- [x] Kling 2.6 and 3 are asked for silent clips; clips from words are 16:9.
- [x] An AI image of the video can be animated into a 5-second clip (`AI_ANIMATE_MODEL`, `AI_ANIMATE_COST`, in Settings), under the field name the model version uses; the prompt says how it should move, then what the picture shows. The clip records the image it came from.
- [x] The picture is passed as a URL: where fal.ai stored it when it was made (kept as `fal_url` with each generated file), while that still answers; otherwise it is uploaded once to fal.ai's storage (CDN first, older storage second, as fal.ai's own client does; up to 5 minutes) and that URL is kept. A first version sent the picture inside the request as a data URI, which timed out on the creator's slow upload (about 10-25 KB/s: an 820 KB request needed about 75 s of the 60 s allowed).
- [x] A request that cannot be sent says nothing was generated; one that gets no answer says it may have been accepted, so the creator checks fal.ai before trying again.
- [x] Requests that make one image each are recorded and saved one by one, so a failure part-way loses nothing already paid for.
- [x] The default image model is FLUX.2 [pro] at $0.045 per image (was FLUX.1 [dev] at $0.025).

Assumption: input shapes come from fal.ai's model pages (November 2026), and the storage upload follows fal.ai's Python client (`fal_client`); no billed fal.ai call was made by the tests. The creator's first real use confirmed FLUX.2 takes the 1920×1080 size (it returns 1920×1072).

Verification: VERIFIED for the inputs per model, repeated requests, animating through the API, its estimate and validation, and the settings (`tests/test_ai.py`, with fal.ai faked). The picker's **Animate…** button and the Settings fields were syntax-checked, not exercised in a browser.

## TASK-015: Claude writes the prompts for AI images

An AI scene's prompt was its 2-5 search words plus a fixed style line, so pictures were generic and looked different from one scene to the next.

- [x] Before images are made for scenes set to AI-generated, Claude reads the whole narration and writes each missing prompt (40-80 words on what the camera sees) and, once per video, a style line every image shares. One call covers all the scenes a fetch needs; "Next result" on one scene writes only that one.
- [x] Prompts are saved in `script.json` (`visual.prompt` per scene, `image_style` for the video); the image gets the prompt, then the style, then "No text, no watermark." A video's style is kept when more prompts are written.
- [x] The rules ask for concrete, period-true scenes with varied shots, no text or logos, no identifiable real person's face, and no scene passed off as an authentic photograph.
- [x] **Write with Claude** / **Rewrite with Claude** in the picker's AI panel does one scene again; the box shows the full prompt to edit before generating.
- [x] `CLAUDE_IMAGE_PROMPTS` (Settings, on by default) switches it off; without Claude, or if Claude fails, the search words are the prompt and the visuals still come.
- [x] Estimates name the Claude call; a page loaded before the prompts were written keeps them when it saves, and prompts follow their scenes when scenes move.

Assumptions: the writer model (`ANTHROPIC_MODEL`) writes the prompts. The prompt box's edits are used for that generation only; the saved prompt changes through Claude or `script.json`.

Verification: VERIFIED for the writing (with Claude faked), the prompt sent to fal.ai, the single call per fetch, the fallback, saving, moving, estimates and the setting (`tests/test_ai_prompts.py`, updated `tests/test_ai.py` and `tests/test_estimates.py`). No real Claude call was made, so the prompts' quality has not been judged on real images; the picker buttons were syntax-checked, not exercised in a browser.

Verification: VERIFIED for the sections, the music bed (which track plays where, silence, levelling, length), a full render and Short with cues, saving and staleness (`tests/test_music_cues.py`, plus the updated `tests/test_music.py`). The Visuals card control and the Video tab link were syntax-checked, not exercised in a browser; the cross-fades have not been listened to by ear.

## TASK-016: Extra shots that are clips play on the Visuals tab

A scene's main visual played on its card, but its extra shots (shot 2 and on) that are clips showed only their first frame, with no way to play them.

- [x] Extra-shot clips get the same controls as the main visual: play, scrub, full screen, looping and muted.

Verification: syntax-checked (`node --check webui/app.js`), not exercised in a browser.

## TASK-017: Automatic number of visuals from the scene's length and its clips

Automatic gave every scene one visual (or, with `SHOT_SECONDS`, one per that many seconds, at most 3), whatever it was: a 6-second clip in a 20-second scene looped three times.

- [x] Automatic gives a scene as many visuals as fill it, up to 6: a clip counts for its own length (it is never played twice while another visual can be found), a picture for at most `SHOT_SECONDS` (0, the default, lets one picture fill a scene). Visuals still to be found count as pictures.
- [x] When visuals are fetched or the video renders, each extra one is looked for as a clip long enough for the rest of the scene, and the count is worked out again once it is in, so a long clip ends the search early.
- [x] A scene's time is shared out evenly, except that a clip shorter than its share plays once, in full, and leaves the rest to the others; clips loop only when there is nothing else to fill the scene (in proportion to their length). This also applies when a scene sets its own number of visuals.
- [x] A clip's length is measured when it is stored and kept in `assets.json` (`seconds`); older clips are measured once per run.
- [x] Each Visuals card shows how long each of its visuals is on screen, and warns when a clip loops; **Automatic (n)** names the count. Settings calls `SHOT_SECONDS` "the longest one picture stays on screen".
- [x] Videos rendered before this say so ("Automatic now gives each scene as many visuals as fill it, without looping clips"), and the render cache re-renders a scene only when what it shows or how it is shared changes.

Assumption: scenes set to AI-generated still get only the extra shots you generate and pick (an automatic one would be paid), so their cards can show empty slots to fill.

Verification: VERIFIED for the counts, the sharing, fetching with clip lengths, the card's plan, the render (a 1-second clip plays once between two pictures) and staleness (`tests/test_shots.py`, `tests/test_staleness.py`). The card's chips were syntax-checked, not seen in a browser.

## TASK-018: A pause after each scene, and an ending that fades out

Each scene ended 0.35 s after its narration, so the picture changed almost as the last word ended, and the video stopped dead on the last word, music and all.

- [x] `SCENE_PAUSE` (Settings, default 0.75 s, 0 to 3) is the quiet after each scene's narration; the transition to the next scene starts after it.
- [x] `END_PAUSE` (Settings, default 2.5 s, 0 to 10) is the ending: the last picture stays that long after the narration, and over its last 2 seconds the picture fades to black and the sound (music included) fades out. 0 stops the video after the usual pause, with no fade.
- [x] Each scene's timeline entry records its pause; narration files are padded again when a scene's length changes, so a new setting takes effect at the next render without new narration.
- [x] The Short ends with the usual pause even when it includes the last scene, and does not fade.
- [x] The Visuals tab and the visual searches use the pauses now set; videos rendered before say "Pause after each scene changed" (older renders had 0.35 s and no ending) or "Ending changed".

Assumption: the new defaults lengthen every video re-rendered after this (by about 0.4 s per scene plus the ending), and that re-render redoes every scene, because each scene's length changes.

Verification: VERIFIED for the timing, the narration files, the picture fading to black and the music fading out in a real render, the Short's ending, re-timing after a settings change, validation and staleness (`tests/test_pauses.py`). The two Settings fields were syntax-checked, not exercised in a browser; the pauses have not been judged by ear.

## TASK-019: Animate a picture from any source

Only AI images could be animated, from the picker; a stock or archive photo, or your own picture, could not.

- [x] Every picture a scene shows, the main visual or an extra shot, has **Animate…** on its Visuals card: it becomes a 5-second clip (`AI_ANIMATE_MODEL`) that takes the picture's place. You say how it should move, or keep the slow push-in; the estimate shows the price first.
- [x] An AI image is animated from its own file and prompt, as before. Any other picture is uploaded to fal.ai first (a JPEG of at most 1920 px), and where fal.ai keeps it is saved with the scene's visual, so a retry does not upload it again.
- [x] The clip keeps the picture's credit, with "animated with AI" and the model added, and its licence; it records the picture it came from, and makes the video count as AI content for YouTube.
- [x] Clips, charts (the AI would redraw their numbers and words) and pictures whose licence forbids changed versions (CC "ND") cannot be animated; with video clips off, the button says how to turn them on instead of being hidden.

Assumption: the stock licences in use (Pexels, Pixabay, Unsplash) and NASA's guidelines allow changed versions; share-alike pictures stay under their licence, which the clip carries on.

Verification: VERIFIED for the estimate, the upload, the request, the clip taking the picture's place, its credit and licence, the cost record, disclosure, and each refusal (`tests/test_ai.py`, with fal.ai faked). The card buttons were syntax-checked, not exercised in a browser.

## TASK-020: Reuse AI visuals made for other videos

Images and clips generated (and paid for) for one video could only be used in that video; using the same picture elsewhere meant generating it again.

- [x] The picker's **AI-generated** source can list **All my videos**: this video's AI visuals first, then those made for the others, newest first, each marked with the video it came from. Each appears once, even when several videos have it.
- [x] Picking one, or animating one, copies its file (and a clip's thumbnail) into this video's `ai` folder and records `copied_from`; it costs nothing and is listed as this video's own from then on. The other video is untouched.
- [x] Only entries whose file is really in another video's `ai` folder are offered or copied: a file name with a path in it, or a missing file, is skipped, and a broken index does not stop the picker.

Verification: VERIFIED for the listing, the marking, copying in, listing once, the third video and the broken entries (`tests/test_ai_library.py`). The picker's scope choice was syntax-checked, not exercised in a browser.

## TASK-021: Silent scenes

Every scene had to be narrated, so there was no way to leave a moment for what was just said to sink in over a visual.

- [x] ⏸ on the Script tab adds a silent scene after a scene: no narration, its own length (3 s by default, 1 to 15), and a copy of that scene's visual search. "Add narration" turns it back into a narrated scene. It is saved as empty `narration` with `seconds`; a scene with neither is refused.
- [x] A silent scene is not narrated (nothing is billed); its narration file is silence of its length, made again when the length changes or the scene stops or starts being silent. The scene before it keeps its usual pause; the music plays unducked.
- [x] It has a visual, extra shots, a transition, a music cue and on-screen text like any other scene (the text shows from its start). Captions skip it; a Short ending on it keeps its length.
- [x] Claude is told a silent scene is a pause wherever it reads the narration (fact-check, translation, on-screen text, chapters, image prompts); a translation or fact-check fix never puts words into it.
- [x] The Script tab marks it "silent" with a dashed border and counts its seconds in the video's length; the Visuals card says it is silent; re-voicing it is refused; "Silent scene changed" names a new length.

Verification: VERIFIED for saving and validation, timing, the silent narration file, no narration billed, captions and on-screen text, a full render, Claude's prompts, translation and fixes, and staleness (`tests/test_silent.py`). The Script tab controls were syntax-checked, not exercised in a browser.

## TASK-022: Claude suggests transitions and picture motion when it writes the script

Transitions were the default unless chosen scene by scene, and animating a picture always asked for the same slow push-in unless you wrote a motion yourself.

- [x] When Claude writes a script (from a topic, for your own script when Claude may help, or a rewrite), one more call reads the whole narration and, per scene, picks a transition where the tempo, drama or a twist calls for one, and writes how its picture could move when animated (one camera move and what moves in it, at most 25 words). The command line does the same.
- [x] Claude is told what each effect suits, to keep most scenes on the default (at most about one in five, never two eye-catching ones in a row), that the first scene has no transition, and which scenes are silent; it sees what each visual shows.
- [x] Only what a scene lacks is filled: your own transitions and motions are kept, and "default" or the effect already set in Settings is left unset, so those scenes keep following Settings.
- [x] The motion is saved as the visual's `motion` in `script.json` and kept when a page that does not send it saves.
- [x] **Suggest transitions and motion** on the Script tab asks for an existing script; its estimate, and the rewrite's, show the call. `CLAUDE_DIRECTION` (Settings, on) switches it off. A failure is logged and never stops the script.

Assumption: one separate call (about a cent with the writer model) rather than a longer script-writing call, so the same suggestions can be made for scripts written before.

Verification: VERIFIED for what is filled and kept, what Claude is shown, the failure and the switch, the call at creation and on request, the estimates and saving (`tests/test_direction.py`, with Claude faked). No real Claude call was made, so the suggestions' quality has not been judged; the button and the Settings switch were syntax-checked, not exercised in a browser.

## TASK-023: Choices of motion when animating a picture

Animating asked for the motion in a plain text box, filled with the slow push-in.

- [x] **Animate…** (on a Visuals card or an AI image in the picker) opens a chooser: Claude's suggestion for the scene when it has one (TASK-022), nine camera moves (slow push-in, pull-back, pan either way, tilt up, orbit, sideways glide, a still camera with only the scene moving, dramatic push-in), or your own words. The words can be edited before animating; the price is shown, and the estimate asks once more before anything is paid.
- [x] When no motion is sent, the scene's suggested motion is used, else the slow push-in.

Verification: VERIFIED for the fallback to the scene's suggested motion (`tests/test_ai.py`, with fal.ai faked). The chooser was syntax-checked, not exercised in a browser.

## TASK-024: Visuals card: one main view and a strip of all its visuals

A card showed its main visual large and its extra shots in narrow columns underneath, each with its own small buttons, so the actions for shot 2 and on were easy to miss (the creator found **Animate…** only on the main visual), and some (upload, the visual's credit and licence) existed only for the main visual.

- [x] Each card shows the selected visual large, labelled with its place ("Main visual (1 of 3)", "Shot 2 of 3"). When the scene shows more than one, a strip of thumbnails follows: one per visual, numbered, a clip that would loop marked "loops", an empty slot as +. Clicking one selects it (only that card is drawn again); the choice is kept while the page is open.
- [x] The selected visual's kind, how long it is on screen, credit, licence and how it was chosen are shown, and the buttons act on it: **Choose…** (for that place), **Upload my own**, **Animate…** for a picture, and for the main visual **Next result** and **Use for thumbnail**.
- [x] Your own file can now be any of a scene's visuals: the upload takes the shot it is for (an extra shot needs the main visual first).
- [x] Fixed on the way: a scene whose shots had a gap (a later shot picked before an earlier one) broke the project page, because the AI-disclosure check did not skip the gap.

Verification: VERIFIED for uploading to any shot and the disclosure check with a gap (`tests/test_shots.py`, `tests/test_ai.py`). The card was syntax-checked, not exercised in a browser.

## TASK-025: Claude suggests silent scenes

Silent scenes (TASK-021) had to be placed by hand.

- [x] The direction call (TASK-022) also suggests where a short silent scene (2 to 5 s) should follow a scene, so a big reveal, a twist, an emotional line or the end of a chapter can sink in, with 2-5 search words for a calm visual that echoes it. It is inserted after that scene, searched where that scene's visual is.
- [x] At most one per eight narrated scenes, never after the last scene (the ending holds there), and none for a script that already has silent scenes, so asking again does not pile them up. Lengths are kept to 2-5 s.
- [x] Chapters and the thumbnail scene follow their scenes. On a script that is already narrated, **Suggest transitions, motion and pauses** moves the narration clips, visuals, renders and fact-check notes with their scenes (as a reorder does), so nothing is narrated again.

Verification: VERIFIED for the limits, the insertion, chapters and thumbnail, asking again, and inserting into a narrated project (`tests/test_direction.py`, with Claude faked). No real Claude call was made, so where it places pauses has not been judged.

## TASK-026: Use part of a clip: a start and end time

A clip always played from its first frame, so the part you wanted was often never shown, or a long dull opening was.

- [x] **Trim…** on a selected clip (main visual or extra shot) opens a dialog with the clip, a start and an end time (each optional), **Set to now** for either from the player's position, **Play this part**, and **Use the whole clip** to undo. Saved at once as the clip's `start` and `end` in `assets.json` (the clip's own start or end counts as none); a part shorter than half a second, or a time outside the clip, is refused.
- [x] The render cuts that part once into `assets/trims/` (named after the clip, the part and the file's version; an earlier cut of the same clip is removed) and renders from the cut, so it plays and loops like any clip; a new part re-renders the scene.
- [x] How long a clip counts for (Automatic's count, the share of the scene, "loops") is the part used; the card shows the part ("uses 1.0 to 2.5 s of 6.0 s").
- [x] A new trim is a change of the scene's visuals ("Visuals changed (scene 1)"); choosing another visual drops the trim with the old one.

Verification: VERIFIED for the part used and Automatic's count, the cut and re-cut in a real render (the right colour half of a clip is shown), the endpoint and its refusals, what the page is sent, and staleness (`tests/test_trim.py`). The dialog was syntax-checked, not exercised in a browser.

## TASK-027: Prepare the whole video with Claude, up to the review

Each Claude step (fact-check, on-screen text and charts, direction, prompts, picking from previews) was its own button, and the creator chose each scene's source, so packaging a video took many clicks and visuals that felt out of place slipped through.

- [x] One job (`videogen/auto.py`, `prepare`) does everything before the narration: the script (from a topic, or a pasted one kept as written), the fact-check with corrections applied (`AUTO_APPLY_FIXES`; each issue keeps `original_narration` and the Script tab shows "Fix applied by Claude" with **Undo fix**), on-screen text and charts, transitions, motion and silent scenes, the visual plan, music pauses, every missing visual fetched with Claude choosing from the previews (as `AUTO_PICK=auto`, for this job only), and the key stills animated. Progress shows as 7 steps.
- [x] The visual plan: Claude chooses each scene's source (stock clip or photo, archive, NASA, an AI image only where no real footage can exist, or the scene's chart only when its numbers are the point), concrete search words, 2 or 3 visuals only for a list of things, which stills are worth animating, and a priority. `AUTO_AI_IMAGES` and `AUTO_AI_CLIPS` (Settings, defaults 4 and 2) cap what it may spend; scenes over the image budget get real footage, clips and charts are never animated, and with AI visuals off or no `FAL_KEY` the budget is 0.
- [x] Music pauses: a new cue `"music"` brings the video's own track back after `"none"` (render, saving, the Visuals card's menu, staleness). Claude places at most two stop-and-return pauses, only for passages where silence serves the story; a script with cues gets none.
- [x] Available from the New video form (ticked by default; a pasted script keeps its narration and gets the fact-check and Claude's visuals regardless of the two boxes), and as **Prepare everything with Claude** on a script under review that still lacks visuals (with an estimate). On an existing video only the missing visuals are planned and fetched. Nothing is narrated: the creator reviews, then builds.
- [x] A failing Claude step (extras, direction, plan, music) is logged and skipped rather than stopping the preparation; only the script and the fact-check are required.

Assumption: the creator chose a budget of up to 4 AI images and 2 animated clips per video and automatic fixes (2026-12-01); both are Settings. One plan call for all scenes; the picks from previews stay one vision call per search.

Verification: VERIFIED for applying fixes, the plan within the budget, the music cues and their mix, a whole preparation from a topic (every step, the budget, Claude picking, the animation, nothing narrated), preparing an existing script, saving the resume cue and the settings (`tests/test_auto.py`, with Claude and fal.ai faked). No real Claude or fal.ai call was made, so the plan's judgement has not been seen on a real video; the form, the review button and the Undo were syntax-checked, not exercised in a browser.

## TASK-028: Editor document, revisions and scriptless projects

The first piece of the Editor ([EDITOR_PLAN.md](EDITOR_PLAN.md)): the timeline document the interface, the import and the compositor all share, and the projects that are only an edit.

- [x] `videogen/editor.py`: the schema (version 1) as pydantic models with the plan's rules (frames at 30 fps, the design's pose units, seven fixed tracks, keyframes as full poses in order, a transition only on Background, a caption linked only to narration, a clip never past its source, sound tracks the only ones muted), `validate_document` filling a picture clip's pose, `new_document`, `timeline_length`, `canvas_size`.
- [x] Saving as numbered revisions (`save_document` with the revision the caller started from; `StaleRevision` carries the live document; None skips the check for jobs), a per-project re-entrant lock, revision files kept at most every 2 minutes for autosaves and always on leave, import, export, restore or replace, pruned to `EDITOR_REVISIONS`; `list_revisions`, `restore_revision`.
- [x] Projects of kind `animation` (`new_animation`): no script; `project_state` reports `kind`, `editor` and the step `edit`; `POST /api/projects` with `kind: animation`, a title and a canvas creates one. The Videos page labels them "In the editor".
- [x] Media added in the editor (`add_media`): copied into `editor/media/`, checked and measured (Pillow; ffprobe), transparency detected, provenance "Your drawing · original" or "Your file"; a 540p proxy for clips (`EDITOR_PROXY_HEIGHT`) and a one-peak-per-frame waveform for sounds, made in a thread; `parse_srt` and `add_captions` for SRT files.
- [x] Routes: `GET`/`PUT /api/projects/<slug>/editor` (409 with the live document when stale; refused while a job runs), `…/editor/new` (replace only when asked, keeping the old edit), `…/editor/revisions`, `…/editor/restore`, `…/editor/media` (multipart; SRT becomes captions), `…/editor/waveform/<asset>`; `EDITOR_REVISIONS` and `EDITOR_PROXY_HEIGHT` in `config.py`, `settings_problems`, Settings and `.env.example`; `editor` in `MODULES`.

Verification: VERIFIED by `tests/test_editor.py` (22 tests: defaults, 14 refusals, revision numbering and the stale save, throttling, pruning and restoring, an animation project end to end over the API, a script project starting an edit while its workflow stays untouched and the editor refusing during a job, pictures with and without transparency, a clip with its proxy, a sound with its waveform, an SRT file, the settings). The full suite passes. No browser part exists yet (TASK-032).

## TASK-029: Compositor spike and chunked export

The Editor's render approach ([EDITOR_PLAN.md](EDITOR_PLAN.md), D2) proved before any interface depends on it: frames composited in Python, decoded and encoded by FFmpeg, in cached chunks.

- [x] `videogen/compose.py`: the pose maths (`pose_at`, `layout`, `preset_keyframes`) with `webui/pose.js` as its JavaScript twin and `tests/vectors/pose.json` (28 cases) that both must answer alike; `node --test webui/tests/pose.test.mjs` runs the JavaScript side, and `tests/test_compose.py` runs it too when Node is installed.
- [x] A frame: Background clips cover-fit and posed (a clip with a transition blends with the one ending where it starts: cross-fade, dip to black or white, wipes, slides), then Characters at 36 % of the canvas width, then Titles in the bundled font with a soft shadow, then the caption box. An unrotated layer is one Pillow resize of the part that shows; a rotated one is an affine warp; opacity, the warm tint (the design's CSS filter as one colour matrix) and the drop shadow are per layer. Compositing is Pillow's, so chunks in other threads keep running.
- [x] Sources: images decoded once; a clip's frames in order from an FFmpeg pipe started at the first frame needed (the source's colour matrix respected); frames past the end hold.
- [x] Chunks of `EDITOR_CHUNK_SECONDS` (5 s): a key from the clips that shape the chunk (captions' narration clips and transitions' outgoing clips included), their files' signatures, the canvas and the compositor version; rendered where missing, `render_jobs()` at a time, into `editor/cache/chunks/`, joined without re-encoding. A chunk that is one plain full-frame Background clip goes through FFmpeg alone with the scene renderer's chain. Frames are encoded with the pipeline's settings and bt709 tags.
- [x] Geist Bold (SIL OFL 1.1, licence file beside it) bundled in `webui/fonts/` for titles and captions in both preview and export; `load_font` falls back to it for thumbnails. numpy added to `requirements.txt`.

Measured (2026-12-02, 20-core machine, idle): the 30 s three-layer timeline (a 1080p clip with a Ken Burns zoom, a drawn character sliding in with a drop shadow, a fading title, a caption every 2 s) exports 900 frames at 1080p in 43.7 s as 9:16 and 46.8 s as 16:9 with 4 chunk workers (about 20 fps; 9 to 13 fps on one thread), peak memory 271 MB. The exit criterion was under 2 minutes, so D2 stands and its FFmpeg-only fallback is not needed. The same run made while the full test suite was running took 52 minutes (load average above 60), so the number holds only for an otherwise idle machine; the first drawing path (affine warp for every layer and float32 blending in numpy) was 3 to 4 fps on one thread and was replaced.

Verification: VERIFIED by `tests/test_compose.py` (16 tests: the vectors in Python and in Node, a character landing where the layout says, opacity over a background, rotation about the centre, the shadow below a layer, the tint, the title, the caption box and its wrapping, a linked caption ending with its narration, every transition effect, chunk keys changing only with what a chunk shows and the plain-chunk detection, a frame source against FFmpeg's own frame extraction, and a chunked export of a 15 s timeline that re-renders one chunk after a change, in both layouts). Not yet verified: how the export looks next to the browser preview (TASK-033) and a rotated phone clip's picture size (the rotation tag is read, the swap untested).

## TASK-030: The sound mix

- [x] `compose.mix_audio`: every audio clip of the range cut from its source at its offset, at its volume (0 to 100, linear), faded in and out, delayed to its frame; the clips summed; the whole brought to the pipeline's −14 LUFS with one gain, so the levels the creator set stay as they are (the pipeline's single-pass `loudnorm` would even them out), and limited at −1 dBTP; muted tracks left out; a timeline without sound gets silence, so every export has an audio stream. The picture is copied, not re-encoded.
- [x] `compose.export_video`: the picture from `render_picture`, the mix, and `thumbnail.jpg` from a third of the way in, in an export folder. The waveform endpoint was already part of TASK-028.

Verification: VERIFIED by two tests in `tests/test_compose.py` that measure the export's loudness section by section: the mix near −14 LUFS, silence between clips, a clip at volume 10 twenty dB under one at 100, a fade in, a muted track gone, a range export cut at its edges, and a silent timeline exporting with an audio stream and a thumbnail. Ducking under the narration is not part of the editor's mix (the PRD says so).

## TASK-031: Import prepared scenes

- [x] `editor.import_scenes(project, canvas)`: a document from the scene workflow, timed with `voice.current_timeline` as the next render would be: each scene's visuals as Background clips (shots split by `split_frames`, a clip's used part as its offset, a short clip repeated as the render loops it, a still with the render's slow zoom in or out alternating), the scene's transition on its first clip (`CROSSFADE` frames; effects the editor lacks become a cross-fade with a log line), the narration's speech file on Narration at the design's volume 80, the music as `music_sections` runs it, copied into `editor/media/`, repeated to fill its sections, at a volume under the narration that matches the mix (from the measured loudness of both; 35 when unmeasurable), callouts as Titles at the lower third, captions from the word timings linked to their narration clip, and the ending as a fade of the last picture and of the music. A scene without a visual leaves a gap. The existing edit is kept as a revision ("replace"); the import is kept as one ("import").
- [x] `editor.import_preview` for the Start screen's facts (scenes, shots, narration clips, captions) and `provenance_text` for the line shown per visual.
- [x] `POST /api/projects/<slug>/editor/import` (canvas; replace only when asked; refused during a job); the editor payload carries `preview`.

Assumption: the music's level is set once at import from measured loudness; ducking is not applied (logged). A video that was never narrated imports with estimated scene lengths and no narration or captions.

Verification: VERIFIED by `tests/test_editor_import.py` (3 tests on a project with fake narration and visuals: starts and lengths against the timeline, alternating zooms, transitions, narration clips and their alignment files, captions linked by scene, the ending's fade with the zoom continuing underneath; a trimmed clip repeated to fill its scene, a silent scene's gap, a callout title, a music cue stopping the music and the track copied in at a level under the narration; the API round trip with revisions kept). The browser Start screen is TASK-032.

## TASK-032: The Editor interface

The design's screens ([design/](design/)) as the sixth project tab, in the app's colours.

- [x] `webui/editor.js` (an ES module loaded when the tab opens) and `webui/editor.css`: the Start screen (Use prepared scenes with its facts, Blank canvas, the canvas choice, Open editor; replacing an existing edit asks first and keeps it as a revision), the bar (Scenes, the Editor pill, the title, "Autosaved · revision N" / Saving… / Unsaved changes / the conflict notice with Reload and Overwrite, Undo, Redo, Revisions…, Start over…, Export), the media bin (Project media listing every asset and a Title layer with "+" at the playhead on its natural track, a Library tab holding its place, Generate with AI held for TASK-038, Import media uploading to the media endpoint), the preview (the canvas at the ratio with the background, characters and titles placed by `pose.js`'s `layout`, CSS tint and drop shadow, the caption box, layers dragged on the canvas, Play/Pause, To start, the timecode and frame, the 9:16/16:9 switch; a clip's proxy seeks to the frame), the Inspector (the clip's track, name, start, length and provenance; Caption text, Title text; Transform sliders writing a keyframe at the playhead when the clip has any, Add keyframe, Clear keyframes, the three presets, Tint, Drop shadow, Transition in for a Background clip that follows another; Volume and fades for sound; Save to library and Animate with AI held for TASK-037 and TASK-038) and the timeline (the ruler that scrubs, seven tracks with their colours and mute, clips with names, waveforms from the server, keyframe diamonds, a transition mark and a trim handle, Split at playhead, Delete, Snap, Zoom, the playhead).
- [x] Edits are one undo step each (slider nudges within 0.7 s coalesce; a drag is one step at its end); a linked caption follows its narration clip and loses its link after a split past it; deleting a narration clip deletes its captions; Space, Delete, S, the arrow keys (Shift: a second), Ctrl+Z, Ctrl+Shift+Z, Ctrl+Y and Ctrl+S.
- [x] Autosave 1.5 s after the last change with the revision the edit started from; the reply for an older edit leaves the newer one waiting; a stale save shows "Changed elsewhere" with Reload (the live document) and Overwrite; leaving the tab flushes the last save (keep "leave", a keepalive request). Revisions… lists the kept revisions and restores one.
- [x] `app.js`: the Editor tab (the only tab with Log for a project of kind `animation`, which opens on it), the editor's root kept across redraws of the project page, unmounting on leaving, **New animation** on the Videos page (title, canvas, channel), cards opening the editor for `edit`, `exported` and `published`; `index.html` loads `editor.css`.

Verification: VERIFIED in Node by `webui/tests/editor.test.mjs` (run by `tests/test_editor.py` too): the module mounted on a stand-in DOM with a stand-in server, the Start screen importing, every part rendering with each kind of clip, the Inspector for each, waveform fetches, poses and keyframes, presets, transitions, text, split, delete, undo and redo, adding from the bin, the keys, autosave with a reply for an older edit, a stale save and the reload, revisions, dragging a clip and a layer, and the flush on unmount. The served files are tested. NOT VERIFIED in a browser: the look, the drag feel, video seeking, fonts and the layout at the app's widths; the creator's first run will show what to fix, and TASK-033 (sound and a canvas-painted preview) follows.

## TASK-034: Transform, keyframes, presets and effects

Delivered inside TASK-032: the Inspector needed every part of it to be usable at all. The Transform sliders (a keyframe at the playhead when the clip has keyframes, else the clip's own pose), **Add keyframe at**, **Clear keyframes**, Slide in, Bounce and Fade through `pose.js`'s `presetKeyframes`, Tint, Drop shadow, **Transition in** for a Background clip that follows another, and Title text.

Verification: the preset maths by `webui/tests/pose.test.mjs` against the shared vectors; the Inspector paths by `webui/tests/editor.test.mjs`. Not yet seen in a browser (with TASK-032).

## TASK-033: The browser preview

- [x] The preview paints the playhead's frame on a canvas with the compositor's maths (`pose.js` and the same constants as `compose.py`): the backgrounds cover-fit and posed, a transition mixed from two offscreen pictures by the same rules (fade, dips, wipes, slides), the characters, the titles and the caption box in the bundled font (loaded with `@font-face` from `/static/fonts/`), opacity, the tint and the drop shadow as canvas filters. Clips come from hidden video elements kept across redraws: they seek to the frame when scrubbing and play along during playback. Transparent overlays above the canvas give characters and titles their selection outline and their drag.
- [x] Playback: every audible clip is scheduled through Web Audio from the playhead at its volume with its fades (muted tracks left out), and the audio clock drives the frame; the picture repaints each frame and the transport, playhead and overlays follow. Without Web Audio the frames still advance. An edit, a scrub or a frame step stops playback; leaving the tab closes the audio context.

Verification: VERIFIED in Node by `webui/tests/editor.test.mjs`: what is painted at frame 0, at frame 40 (the title and the linked caption as text, the overlays) and inside a transition (the offscreen mix), the hidden video element, playback advancing the frame on the fallback clock. NOT VERIFIED in a browser: the painted picture next to an export of the same timeline (the agreement check the plan asks the creator for), Web Audio timing, video seeking and play-along, the drop-shadow and tint filters; Safari has no canvas `filter`, so there the tint and shadow are not previewed.

## TASK-035: Captions

Most of it arrived with earlier tasks: a caption linked to its narration clip follows it when it moves, is hidden past the narration's trimmed end (the compositor's `caption_at`, the preview's `captionAt`), loses its link after a split past the cut and goes with a deleted narration clip (TASK-032); SRT files become captions (TASK-028); the burned-in caption box (TASK-029).

- [x] `compose.caption_cues` (the captions of a range as cues from its start, a linked one ending with its narration) and `compose.write_export_srt`; every export writes `captions.srt` beside its video, burned in or not.

Verification: VERIFIED by `tests/test_editor_export.py` (cues over the whole timeline and over a range, the SRT of an export with its times, a clip's range cutting a cue).

## TASK-036: The export job and dialog

- [x] `editor.new_export`, `save_export`, `load_export`, `list_exports`: each export a folder under `editor/exports/<id>/` ("r12-9x16-<time>") with `snapshot.json`, `export.json` (layout, range, captions, status, times, whether AI media is used, an error), `video.mp4`, `captions.srt` and `thumbnail.jpg`; `export_credits` and `post_text` (the title, the description's first paragraph, credits, the AI disclosures, hashtags) for the publish screen and for Reels and TikTok; the editor's state counts finished exports and reports `exported` or `published`, which the Videos page shows.
- [x] `webui.py`: `job_editor_export` (the document kept as a revision "export", the picture in chunks with the stage as progress, the sound, the SRT, a thumbnail; a failure recorded on the export and shown like any job's), `start_editor_job` for the layout, the range (`all` or `clip:<id>`) and captions, refused without an edit or on an empty timeline; exporting spends nothing (the estimate is empty); `GET …/editor/exports` with URLs, credits and the post text; `STAGES`, `NEEDS` (FFmpeg) and the retry fields.
- [x] The Export dialog in `webui/editor.js`: Layout, Range (the selected clip's when there is one), Burn in captions, the summary, **Render revision N** (the edit saved first), the progress bar from the job's stage, then **Export rN is ready** with the file playing, **Download MP4**, **Download captions**, **Copy post text**; **Publish to YouTube** and **Save as reusable clip** held for TASK-040 and TASK-039. Saves wait while an export runs; the bar says "Exporting…". The Video tab lists the exports with their downloads.

Verification: VERIFIED by `tests/test_editor_export.py` (an animation project exported twice: the folder and its files, the SRT, the frame count, the thumbnail size, credits and post text, the download URL, the kept revision, the project's step, a clip's range in the other layout; refusals for a missing clip, a bad layout, an empty timeline and a project without an edit) and the Node smoke test (the dialog's states, the request sent, a job polled to done and to failed). NOT VERIFIED in a browser: the dialog, the video playing in it, the clipboard.

## TASK-037: The shared library

- [x] `videogen/library.py`: the library folder (`LIBRARY_DIR`, `library/` beside `projects/` unless `.env` says otherwise) with `index.json`, one file per item and `thumbs/`; `save_character(project, asset, name, clip)` copies the picture in with a 192 px RGBA thumbnail, its size, transparency, provenance, the video it came from and a note when the picture has no transparency (background removal is later work), and marks every Characters clip showing that picture `saved` as a new revision; `library_items(kind)` newest first, `library_item`, `library_item_path`, `library_path` (a file inside the folder for the browser, never outside it); `add_library_item(project, item)` copies the file into the video's `editor/media/` as an asset whose provenance carries the library id and the source video (`meta` "Character · from the source video"), so the video keeps working after the entry is removed; `remove_library_item` deletes the entry and its files. A damaged index is reported, never overwritten.
- [x] `webui.py`: `GET /api/library` (the folder and the items with file and thumbnail URLs), `POST /api/library` (save a character; the reply carries the item, the library and the video's new document), `DELETE /api/library/<id>`, `GET /library/<path>` (cached by version like project files), `POST /api/projects/<slug>/editor/library` (add an item to a video). `LIBRARY_DIR` in `config.py`, `.env.example` and the tests' environment; `library/` ignored by git.
- [x] `webui/editor.js`: the bin's **Library** tab (each item's thumbnail, name, "Character · from the source video", **+** adding it at the playhead as the video's own copy, **×** removing it after a confirmation; an empty state that says how to save one), the Inspector's **Save to library** on a character opening the design's **Save character to library** dialog (thumbnail, Name, the note about copies, a warning for a picture without transparency; the edit is saved first), **Saved in library** while the clip's entry (or the entry a copy came from) exists, so a removed entry makes the clip saveable again. The Settings page's `LIBRARY_DIR` field comes with TASK-041.

Verification: VERIFIED by `tests/test_library.py` (a character saved from one video with its thumbnail, index entry, URLs and the clip marked; served files and a path outside the folder refused; added to a second video as a copy with provenance; the entry removed while both videos still open and the copy stays; a picture without transparency saved with the note and every Characters clip of it marked, a big picture's thumbnail size; refusals for an unknown picture, a sound, an unknown item, an unknown video; a damaged index reported with nothing copied) and the Node smoke test (the Library tab's items, the dialog, an empty name refused, the request sent, the clip marked and the document adopted, adding an item at the playhead on Characters, removing an entry). NOT VERIFIED in a browser.

## TASK-038: Styles and generation from the editor

- [x] Styles: `AI_STYLE_CARTOON`, `AI_STYLE_ANIME` and `AI_STYLE_REALISTIC` in `config.py`, `.env.example` and Settings (text fields) are the guidance each style adds to a prompt; Custom is the video's own text in the document's `style`. `editor.style_guidance`, `style_texts` (sent with the editor payload) and `generation_prompt` (the request, the guidance, then "No text, no watermark").
- [x] `editor.editor_generate(project, kind, style, prompt, takes, source, job_id, progress)`: stills (one request for all takes), 5-second clips (one request per take, with progress) or a picture of the edit animated (an AI still of this video from where fal.ai keeps it, with its prompt saying what it shows; any other picture uploaded once as a JPEG) through `visuals.generate_ai_visual`, 1 to 3 takes. Every take stays in `ai/` with its style, guidance, request and job (Project media and the other videos' AI picker see it) and joins the document as an asset (one revision) whose provenance names the model, style, prompt, item and job; clips get their proxies.
- [x] `webui.py`: the `editor_generate` job (`STAGES`, `NEEDS` fal with a setup message naming `FAL_KEY` and `AI_VISUALS`, the retry fields), `start_editor_generate` (kind, style, prompt, takes clamped to 1–3, the picture to animate, clips only with AI video on), the estimate (`editor_generate_costs`: the price per take times the takes, with the video's spend so far), the style texts in `current_settings`.
- [x] `webui/editor.js`: **Generate with AI** in the bin and **Animate with AI** on a picture layer open the design's Generate dialog: Style (kept on the video; Custom shows its text), Output (still or clip), Prompt with "Project style adds: …", Takes 1–3 (addition), the facts (provider and model, source, expected output), the estimated cost and the project's spend, **Confirm $x and generate**; the busy state with the job's stage; the takes with previews to tick, **Change prompt**, **Insert N at playhead** placing them one after another. The bar says "Generating…" and saves wait while the job runs; edits made meanwhile keep the takes.

Verification: VERIFIED by `tests/test_editor_ui.py` with the fake fal.ai (the estimate and the clamp, the prompt with the style's guidance, the takes' records in the document and in `ai/`, visibility from another video, the spend on the video and the job; refusals for an empty prompt, an unknown kind or style, bad takes, a missing picture, clips with AI video off, AI off; the Custom style and the style settings; a picture uploaded once for two animated takes with the stage, clips one request per take, an AI still animated from fal.ai's copy) and the Node smoke test (the dialog's estimate and style, the request, the takes ticked and inserted one after another, animating a layer). NOT VERIFIED in a browser, and no fal.ai call was made for real.

## TASK-039: Save a render as a reusable clip

- [x] `videogen/library.py`: `save_render(project, export, name)` copies a finished export's `video.mp4` (picture and sound) into the library with a thumbnail from the export's frame, its layout, length, size and sound, the credits of the clips it contained (from the snapshot, joined as the item's credit line) and the video it came from; an export that used AI media says so in the item's provenance, so a video using the clip discloses it too. The export record notes the library id (`library`); saving the same export again returns its item. `add_library_item` adds a render as a video asset with `audio` on, exactly as long as the export, `meta` "Rendered clip · m:ss · from the source video", and starts its proxy.
- [x] `videogen/editor.py`: an asset's `audio` flag (a clip with its own sound; `describe_asset` measures it for imported clips too). A video with sound may go on a sound track as well as Background, so one asset makes two clips; the waveform endpoint and the editor payload's waveform URL cover such clips.
- [x] `webui.py`: `POST /api/library` with `export` saves a render (the document is untouched, so no idle video is needed) and replies with the item, the library and the export record; `export_payload` carries `in_library` (saved and still in the library) and the publish record.
- [x] `webui/editor.js`: **Save as reusable clip** on a finished export saves it, and the button then reads **Saved to library**; the Library tab lists renders with their length ("Rendered clip · 0:20 · from the source video"); adding a render (or any clip with its own sound) at the playhead makes a Background clip and a Sound effects clip of the same asset, start and length. The Video tab's exports list shows an "in library" chip (`webui/app.js`).

Verification: VERIFIED by `tests/test_library.py` (an export of 90 frames saved: the item's kind, name, length, layout, size, sound, thumbnail, credits and provenance, the served file, the export record marked and listed `in_library`, saving again returning the item; added to another video as a 90-frame clip with sound, its meta, provenance and credits, a waveform and a proxy; a document with the asset on Background and Sound effects accepted while a silent clip on Sound effects is refused; the second video exported with the render's picture and sound, crediting what the render contained; refusals for an unknown or unfinished export) and the Node smoke test (Save as reusable clip sends the export's id, the button then reads Saved to library and the library is adopted; the Library tab's render line; a render added at the playhead as two clips). NOT VERIFIED in a browser.

## TASK-040: The publish screen and uploading an export

- [x] `videogen/youtube.py`: `upload_media(youtube, path, snippet, status)` shared by the video, the Short and the Editor; `upload_file` tells a refusal (a 4xx: nothing was stored) from an answer that never came (`UploadUncertain`: the connection broke, or YouTube answered 5xx, while the file was on its way); `video_id_from` reads the id out of a YouTube link.
- [x] `videogen/editor.py`: `publish(project, export, meta)` uploads a finished export through the saved sign-in with the title, description, tags, category, the channel's language, visibility (a scheduled upload is private with `publishAt`) and the disclosure (locked on when the export uses AI media), then the export's thumbnail frame and captions; `publish.json` beside the export goes through `uploading`, `uploaded` (id, URL, time), `failed` or `unknown`, and `publish_blocked` refuses a new attempt while the export is on YouTube or its last attempt is unsettled; `resolve_publish(project, export, url)` settles an unknown attempt against YouTube Studio (the link marks it uploaded; none marks it failed, so uploading may start again); `publish_defaults` (the script's title, else the topic; the description from the script's first paragraph, the export's credits and the disclosures; the tags with `Shorts` for 9:16; the format; the lock). `post_text` shares its paragraphs with the description.
- [x] `webui.py`: the `editor_publish` job (`STAGES`, `NEEDS` youtube, the retry fields), `start_editor_publish` (the export must be finished and unblocked, 409 otherwise; the privacy; Public and Scheduled need `confirm`; the defaults fill what the form left empty), `GET /api/projects/<slug>/editor/exports/<id>` (the export with its defaults and publish record), `POST …/exports/<id>/resolve`, a failure hint for an unsettled upload that points at YouTube Studio.
- [x] `webui/editor.js`, `editor.css`: **Publish to YouTube** on a finished export opens the design's Publish screen (the header with **Back to editor**; the render card with the thumbnail, Render, Duration, Captions and Format; **Credits and provenance for media in this export**; Channel · Connected from the sign-in, Title, Description, Visibility Private / Unlisted / Public / Scheduled with the two confirmations and a date and time for Scheduled, the disclosure, **Upload as …** / **Schedule the upload**); **Uploading export rN** with the design's line; **Uploaded as …** / **Scheduled** naming the channel with the link; an unsettled upload asks for the link from YouTube Studio (**Mark as uploaded**) or **Not on YouTube**. The bar says "Publishing…" and saves wait while the job runs; the Export dialog shows **On YouTube** for a published export; the Video tab's exports list shows "on YouTube", "upload unsettled" or "upload failed" (`webui/app.js`).
- [x] The YouTube API revision history was checked on 2026-12-02: its entry of 2026-11-02 lifts the private-only restriction on uploads from unverified API projects (reversing the rule of 2020-07-28) and makes public the default when no privacy is set; the README ("API audit") and the PRD's risk table say so. MyVideoGen always sets a privacy status, private unless chosen otherwise.

Verification: VERIFIED by `tests/test_editor_ui.py` with a fake YouTube (a private upload with the edited title and description, the Short's tag, the category and language, the thumbnail and captions, the record with the id and URL, the Video tab's list; refusals for Public or Scheduled without the confirmation, an unknown export, a bad privacy or time, a second upload of the same export; a 16:9 export with AI media scheduled with the disclosure locked on and the default description with its credits; an answer that never came leaves `unknown` with the hint, blocks a new attempt and is settled with a link, or as not on YouTube so the next attempt uploads; a 4xx refusal is a plain failure that may be tried again), by `tests/test_publish.py`, `tests/test_short.py` and `tests/test_channels.py` (the scene uploader still works through `upload_media`) and by the Node smoke test (the screen's facts, credits, channel and defaults, Public and Scheduled waiting for the confirmation, the request, the done state naming the channel, an unsettled upload settled with a link, Back to editor). NOT VERIFIED in a browser, and nothing was uploaded to YouTube for real.

## TASK-041: Estimates, setup checks, settings and docs

- [x] Estimates: `editor_generate_costs` (fal.ai's price per take from Settings times the takes, for a still, a clip or an animated picture; exporting and publishing spend nothing) has answered the estimate route for `editor_generate` since TASK-038; `tests/test_estimates.py` now covers it (the clamp on takes, "no price set" when a price is 0, the free export).
- [x] Setup checks: `setup_problems` already knows the editor's jobs (`NEEDS`: FFmpeg for an export, the fal.ai key and AI visuals for a generation, the YouTube sign-in for publishing) and `start_editor_job` refuses a job with the fix before it is queued. The editor payload now carries `setup` (export, generate, publish) and the Export dialog, the Generate dialog and the Publish screen show the problem and hold their button (`setupProblems`, `setupNote` in `webui/editor.js`).
- [x] Settings: `LIBRARY_DIR` joins `SETTINGS` as a new kind, "folder" (a folder inside the MyVideoGen folder, made when it is missing; empty means `library`; what `.env` holds, perhaps a folder elsewhere, may stay); `current_settings` reports it relative to the app; `pipeline.settings_problems` refuses a file as the library; `config._path` treats an empty value as unset. The Settings page's **Editor** section (`editorPanel` in `webui/app.js`): the library folder, the preview copies' height (240-1080), the revisions kept (5-500), the export chunk (1-30 s) and the Cartoon, Anime and Realistic style texts.
- [x] Docs: README's **Editor** bullet and "The Editor" section (start, timeline and canvas, media and generation, export, publishing, settings) and the Node test in "Tests"; `.env.example`'s editor comments name the ranges and the Settings section; `docs/PRD.md` gains the `editor/` and `library/` folders in the project-folder table and the corrected note on unverified API projects; `docs/PROJECT_STATE.md`.

Verification: VERIFIED by `tests/test_setup_checks.py` (an editor job refused with the fix for a missing fal.ai key and a missing sign-in, the editor payload's `setup`, an export allowed with FFmpeg alone), `tests/test_estimates.py` (the per-take prices), `tests/test_webui.py` (the editor settings saved to `.env` and applied, the library folder made, a folder outside the app or a file refused, the unchanged value accepted, empty meaning the default) and the Node smoke test (the Generate dialog's note and held button, the Export dialog free of it).

## TASK-042: Layered characters and poses

- [x] Document: a `rig` asset is a character made of parts, each a picture of the same edit with a centre and a width in percent of the rig's box, a pivot in percent of the picture and a part it follows; `poses` saves, by name, each part's turn about its pivot and move in its parent's frame (`rest` is reserved for the parts as placed); a rig's clip, on Characters only, carries `poses` keys blended like keyframes. `_check_rig` and `Document._check` refuse a rig with a file, without parts or a box size, with a loop, an unknown parent or part, a video part, more than 32 parts or poses, a key out of order or past the clip's end, or a pose the rig lacks. `make_rig` builds one from the ticked pictures (widths relative to the first); `range_assets` lists a rig's parts after it, so `uses_ai_media` and `export_credits` see them.
- [x] Compositor and preview: `part_pose_at` and `rig_layouts` in `videogen/compose.py` and `webui/pose.js` compute the same part layouts (the box as a character picture of the rig's size; each part at its centre, turned about its pivot, carried by its parent's turn and move; the chain's angles add; then the clip's pose on the whole box), specified by eleven new cases in `tests/vectors/pose.json`. `draw_clip` and `drawClip` draw the parts back to front at the clip's opacity with its tint and shadow; the chunk key hashes the rig's parts, poses, box and each part's file through `asset_signature`.
- [x] Interface: **Assemble character** in the bin ticks the transparent pictures and posts `/editor/rig`; the rig lands on Characters at the playhead. The Inspector's **Parts** section picks a part and sets Width, Centre, Pivot, **Follows** (no loops offered) and the order; **Poses** picks Rest or a saved pose, makes one (**New pose** copies the one shown and sets it at the playhead), turns and moves the picked part, sets the pose at the playhead, deletes it (its keys go too) and lists the clip's keys as chips. Pose keys show as orange markers; split and trim keep keys in range (trim now also drops keyframes past the new end).
- [x] Library: `save_character` saves a rig as kind `rig` with its parts' files, poses and a thumbnail composited at rest; `add_library_item` copies the parts in as pictures named after the rig and the rig as an asset; removing the item unlinks every file. The Save dialog says what travels with a rig.

Verification: VERIFIED by `tests/test_editor.py` (a rig document validates and its clip holds poses; sixteen refusals), `tests/test_compose.py` (the vectors in Python and Node; a two-part rig's pixels at rest, midway between two keys and in its pose; a changed pose changes the chunk key), `tests/test_library.py` (a rig assembled through the route, saved to the library, added to a second video with its poses and removed), `webui/tests/editor.test.mjs` (assemble from the ticked pictures, a parent and the order, a new pose and its sliders, keys set and shown, one undo step, the save dialog) and the earlier editor tests unchanged. Nothing was called for real. The browser has still not been opened.

## TASK-043: Lip sync from word timings

- [x] Document: a rig part may carry `shapes`, pictures of this edit for the small, open and round mouth (its own picture is the closed mouth); a rig's clip may carry `mouth`, the part it speaks through and the narration clip it follows (none: whatever narration plays). The checks refuse an unknown shape name, a shape that is not a picture, a mouth part the rig lacks, a narration that is not one, and a mouth on anything but a rig's clip. `range_assets` lists a mouth's pictures with the rig, so credits and the AI disclosure see them.
- [x] Mouth tracks: `viseme` maps one spoken character to a letter (o open for a, e, i, y; r round for o, u, w; c closed for m, b, p and anything unspoken; s small for the rest), `visemes` makes one letter per frame from a narration's per-character timings (the voice module's align file), `mouth_track` reads an asset's file and `mouth_tracks` every narration's. The editor payload carries them as `mouths`; the compositor's `Sources` reads them once per chunk; `chunk_key` takes in the narration clips playing, their timings files (through `asset_signature`) and whether Narration is muted whenever a rig in the chunk speaks.
- [x] Compositor and preview: `mouth_shape_at` in `videogen/compose.py` and `webui/pose.js` (nine new vectors in `tests/vectors/pose.json`) names the shape at a frame; `draw_clip` and `drawClip` draw the mouth part's picture for it in the part's own layout, so the mouth keeps its place and size whatever picture shows.
- [x] Interface: the Inspector's **Parts** section offers each part its **Small**, **Open** and **Round** pictures; the new **Speech** section sets the clip's mouth (**Does not speak** or a part with shapes) and what it follows (**The narration playing** or a narration clip), and says when no narration in the edit has word timings. Taking a part's last shape away ends the clips' speech through it.
- [x] Library: `_save_rig` copies a mouth's other pictures as `<item>-<part>-<shape>.png` (`files` keys `<part>.<shape>`), `_add_rig` brings them in as the other video's own pictures named `<rig> · <part> · <shape>`, and removing the item deletes them.

Verification: VERIFIED by `tests/test_editor.py` (a speaking rig validates and its mouth's pictures are credited once; six refusals; mouth letters from timings, from a file, without a length, without a file), `tests/test_compose.py` (the vectors in Python and Node; a speaking rig's pixels before, during and after its narration, muted, and after new timings; the chunk key changes with muting and with the timings), `tests/test_library.py` (the payload's `mouths`; a rig with a mouth saved, added to a second video with the shape as its own picture, removed with its files), `webui/tests/editor.test.mjs` (shapes set and cleared, the Speech section's offers, following one clip, a paint with a mouth, no shapes no mouth). Nothing was called for real. The browser has still not been opened.

## TASK-044: Editable scene templates

- [x] Library: `save_template` writes an edit as a library item of kind `template`: the document (clips, canvas, style, muting; only the assets the clips use, a rig's parts and mouth pictures included, through `range_assets`) as `<item>.json`, each asset's file as `<item>-<asset id>.<ext>`, a narration's word timings as `<item>-<asset id>-align.json` (so lip sync works in the new video), and a thumbnail of the middle frame drawn by the compositor (the template is kept without one if the frame cannot be drawn). The item records canvas, clips, frames, assets, whether AI media is used, a name and a note. `apply_template` copies every file into the video's `editor/media/` as its own, stamps each asset's provenance with the library id and the source video, keeps an edit already there as a revision (`replace`), saves the template as the new revision (`keep="template"`) and starts the proxies and waveforms. `remove_library_item` deletes the document, the files and the thumbnail; videos keep their copies.
- [x] Routes: `POST /api/library` with `template: true` saves (no idle video needed: the document is untouched); `POST /api/projects/<slug>/editor/template` (`item`, `replace`) starts the edit from one, 409 when the edit has clips and `replace` is not set, a blank edit without asking; `POST /api/projects` for an animation takes `template` (checked before the video is made) and applies it, so the template's canvas wins. `library_item_payload` gives a template no `file_url`.
- [x] Interface: the bar's **Save as template…** opens a dialog with the name (the video's title), a note and what goes in (clips, length, media files); the Start screen gains **From a template** when the library holds any, with the templates to pick from (thumbnail, name, meta, ×) and the template's canvas in place of the picker; **Open editor** then posts to the template route. The Videos page's **New animation** form gains a **Template** select (hidden without templates; the canvas row hides when one is chosen). The bin's Library tab lists templates with a "Start over…" hint instead of +. The library reload re-renders the Start screen.

Verification: VERIFIED by `tests/test_library.py` (an empty edit refused; the saved item with its files, stored document and thumbnail; a new video from the Videos page with its own copies, the template's canvas, the provenance and the word timings; the Start screen's route refused without `replace` and kept as a revision with it; a blank edit without asking; wrong items refused and no video made; removal deletes the files and the videos keep theirs) and `webui/tests/editor.test.mjs` (the Start screen's card and list, the request to open from a template, the bar's dialog and its request, the Library tab's hint and no + on a template); `node --check` on `webui/app.js`. Nothing was called for real. The browser has still not been opened.

## TASK-046: Background removal and simple drawing

- [x] Settings: `AI_REMOVE_BG_MODEL` (default `fal-ai/birefnet`, a fal.ai matting model that takes `image_url` and answers `image.url`; `fal-ai/imageutils/rembg` works too) and `AI_REMOVE_BG_COST` (USD per picture, default 0.01) in `videogen/config.py`, the web UI's fal.ai Settings panel and `.env.example`. `settings_problems` checks the model id and refuses a negative price with the other AI costs; the tests' environment blanks both so a real `.env` cannot leak in.
- [x] Server: `editor_remove_bg` is an Editor job (needs fal.ai like generating, so it is refused with the fix when AI visuals are off; the estimate prices it at one picture; `start_editor_remove_bg` refuses a source that is not a picture of the edit and a clip that does not show it). `editor_remove_bg` in `videogen/editor.py` uploads the picture once as a JPEG (`fal_picture_url`), runs the model (`fal_run` with `image_url`), records the spend with the model and the job, downloads `image.url` (or `images[0].url`) and adds it through `add_picture_from`: a new picture in `editor/media/<id>.png` named `<name> · cut out` with meta `Transparent PNG · background removed`, the original's provider, credit, licence and `ai` record (minus its job) kept, and `prov.cutout` {model, from, job}; the clip named shows it instead and drops its library link; one revision; the original stays. A model that answers without a picture fails the job (the spend is recorded either way). `POST /api/projects/<slug>/editor/touchup` (multipart: file, source, clip, name) takes a PNG drawn in the browser through `add_touchup`: the same path with meta `Touched up · with the brush`, the original's text plus `· touched up`, and `prov.touched`. The stages are Uploading the picture, Removing the background, Saving the cut-out.
- [x] Interface: in the Inspector a picture on Characters or Background offers **Remove background…** (disabled, "already transparent", on a picture with alpha) and **Touch up…**. The Remove background dialog shows the provider and model from Settings, the source and its size, the expected output, the estimate and the spend so far, the setup note when fal.ai is not set up, and **Confirm $x and remove the background**; while the job runs the stage shows; when it is done the dialog closes, the clip is selected and a toast names the cut-out; when it fails the dialog stays with the reason. Edits made meanwhile are kept and the swap applied to them. The brush dialog keeps its canvas in the modal's state, so re-rendering keeps the strokes: the picture loads onto a canvas over a checkerboard; **Erase** (destination-out) or **Paint** with a colour; a size slider; **Undo** up to 20 strokes; **Save as new picture** (enabled once the picture is loaded and a stroke made) uploads the canvas as a PNG with the source, the clip and the name, then the clip shows the result. The Save-character dialog's no-transparency note now points to Remove background.

Verification: VERIFIED by `tests/test_editor_ui.py` (the estimate for one picture; wrong requests refused before anything is sent; one JPEG upload and one request with `image_url`; the stage; the cut-out's record, file and provenance, the clip swapped, the original kept and the spend with the job; a model answering without a picture fails and adds nothing; AI visuals off refuses with the fix; the touch-up route's new picture, provenance and swap in one revision, its refusals, and an AI still staying AI media without the still's job), `tests/test_estimates.py` (the line and the price), `tests/test_ai.py` (the two settings validated, saved and shown by the status), `tests/test_setup_checks.py` (the set-up checked before the picture), `webui/tests/editor.test.mjs` (the Inspector's buttons by transparency; the dialog's facts, model and estimate; the request, the swap, the selection and the toast; a failed job; the setup note holds the button; the brush: loading, strokes kept across renders, Undo, Paint's colour, the upload's fields and the swap). Nothing was called for real: fal.ai is faked in the tests. The browser has still not been opened.

## TASK-045: Instagram Reels direct posting, if eligible

The plan had gated this on verifying an eligible professional account, its Facebook Page link and the permissions on a real account, which no session can do. The verification became part of the product instead: **Check the account** in Settings asks Meta which account the token belongs to and whether it may publish, so the creator verifies eligibility in the app before the first post, and the Publish screen shows the same check. Meta's Graph API is faked in every test; nothing was called for real, so the first real post may find a detail of Meta's API to fix.

- [x] Settings and set-up: `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID` stay in `.env` (keys are never edited from the web UI); `INSTAGRAM_API` (`instagram`, the default: Instagram Login on graph.instagram.com, no Facebook Page needed; `facebook`: Facebook Login for Business on graph.facebook.com), `INSTAGRAM_UPLOAD` (`auto`, `resumable`, `link`) and `INSTAGRAM_API_VERSION` (`v27.0`) are in `videogen/config.py`, `.env.example`, `settings_problems` (the values and the version's form checked) and the Settings page's new **Instagram Reels (Editor)** panel, which saves and then runs the check (`GET /api/instagram/account`: the account's id, username, name, `quota_usage` and `quota_total` from `content_publishing_limit`, which answers only with the publish permission; cached 5 minutes or until the token changes; `invalid` for an expired token with how to renew it). The Setup panel has an Instagram row; `/api/status` reports `keys.instagram`. `setup_problems("editor_instagram")` names the missing token, a link upload without `FAL_KEY`, or a recent invalid check, and the Editor's payload carries it as `setup.instagram`.
- [x] Server: `videogen/instagram.py` (`pipeline.<name>` reaches it like the other modules). `post_reel` writes `instagram.json` beside the export: `uploading` → `processing` → `posted` (media id, permalink, `posted_at`), or `failed`, or `unknown` when `media_publish` was sent and the answer never came (the `PostUncertain` path); `reel_blocked` refuses a new post while one is posted or unsettled; `resolve_reel` settles an unknown answer with the Reel's link (an instagram.com link) or as not on Instagram. The container is made with `media_type=REELS`, the caption, `is_ai_generated` and `share_to_feed`; the video reaches Meta either as a resumable session (`upload_type=resumable`, then the bytes to the `uri` on rupload.facebook.com with `Authorization: OAuth`, `offset: 0` and `file_size`, streamed with the progress reported as the job's stage) or as `video_url` after `fal_upload` of the file (`link`); `status_code` is polled every 15 s for up to 20 minutes until `FINISHED`; `ERROR` and `EXPIRED` fail. `ig_call` makes one Graph request without the shared session's retries (a retried `media_publish` could post twice) and turns Meta's `error` into a message with its code and subcode. `reel_problems` says what Meta would refuse (under 3 s, over 15 min, over 300 MB); a caption is cut at 2,200 characters and refused over 30 hashtags. In `webui.py`: `editor_instagram` in `STAGES`, `EDITOR_ACTIONS` and `NEEDS`; `start_editor_instagram` (the caption as edited or the post text, `share_to_feed`, the AI label locked on with AI media, the account shown); failure hints for an unknown answer (with the reconcile text), an expired token (190), the daily limit (2207042), a refused resumable upload (switch to the link) and a failed fal.ai upload; `export_payload` adds `instagram`, `GET …/exports/<id>` adds `reel` (caption, `ai_locked`, `upload`, `api`, `format`, `problems`), and `POST …/exports/<id>/instagram/resolve`.
- [x] Interface: the Export dialog's **Post to Instagram** (or **On Instagram** when posted) opens the Publish screen with `to = "instagram"`: headed **Post to Instagram as a Reel**, the render card's Format reads `Reel · 9:16` (or `Reel · 16:9 (shown with bars above and below)`), and the form shows the account (`@name` · `Connected · n of m API posts used today`, or the check's message), the caption with a live count (no re-render while typing), **Also show it in the Feed**, **Label it as AI-generated** (locked when the export uses AI media), how the video reaches Meta, Meta's objections (which hold the button), the setup note, and **Post the Reel**; while posting, the stage with the upload's percentage, then Meta's processing; done, "Posted as a Reel" with the link (or the media id when Meta gave no link); unknown, the link field with **Not on Instagram** / **Mark as posted**, settled through the new route. The Video tab's exports list adds **on Instagram**, **post unsettled** and **post failed**.

Verification: VERIFIED by `tests/test_instagram.py` (the account check: missing, ok with its two Graph calls, cached, refreshed, a changed login looked up afresh, an invalid token's message carried into the Editor's set-up note and refusing a post; a Reel through a link on fal.ai: the refusals before anything is sent, the upload to fal.ai's storage, the container's fields, the two status polls, `media_publish`, the permalink, the record, the payloads, a second post refused, the AI label forced by AI media; the resumable upload with Facebook Login: the session, the upload host's headers and bytes, no fal.ai; an answer that never came: `unknown`, the hint, the 409, settling with a link or as not on Instagram, then posting; Meta failing to process, the daily limit, a refused resumable upload and an expired token with their hints; the set-up refusals and `reel_problems` for a short export and a big file; one Graph call's Bearer and OAuth headers, Meta's error with its codes, a non-JSON answer; the settings validated, saved to `.env` without the token, and shown), `tests/test_setup_checks.py` (the token checked before the export is looked up, and the Editor told), `webui/tests/editor.test.mjs` (the Export dialog's button; the screen's texts, caption and count, the typed caption's count without a re-render; the request; the done state; the unknown state settled with a link and as not on Instagram; a locked AI label; a refused export holding the button; the setup note). Nothing was called for real: Meta's Graph API and fal.ai are faked. The browser has still not been opened.

## TASK-047: Sounds on any audio track

Reported from use after TASK-045: every sound imported in the Editor landed on Sound effects (the bin guesses a track from the asset's label, and only the narration and music that **Use prepared scenes** brings in carry the labels it knows), and nothing moved a clip to another track, since dragging keeps a clip in its lane. Music imported for an edit could not be made music.

- [x] Interface: in the Inspector, a sound's **Audio** section starts with **Track** (Narration, Sound effects, Music); choosing one moves the clip, its level and fades kept, as one undo step. The select is held, and a note says why, while captions or a character's mouth follow the clip (the document requires what they follow to be on Narration). In the bin, a sound heading for Sound effects or Narration gains **♪** (Add as music), which adds it on Music at the music level (35 %); **+** adds on the guessed track as before, its tooltip naming the track. The document's checks already accepted a sound on any audio track, and the compositor mixes the three tracks alike, so nothing changed on the server.

Verification: VERIFIED by `webui/tests/editor.test.mjs` (an imported sound still heads for Sound effects; ♪ on a sound and not on music or a picture; ♪ adds on Music at 35 %, + on Sound effects at 80 %; the Track select's options and selection, a move that keeps the level, the Inspector re-rendered, undo, a picture track refused; the narration a caption follows is held with its note, a mouth counted too, and moves once nothing follows it) and `tests/test_editor.py` (one sound validates on each audio track; an imported sound saved on Music through the route). Nothing was called for real. The browser has still not been opened.

## TASK-048: Music ducking in the Editor's mix

The Editor's first release left ducking out (a PRD non-goal; the import logged that the music would not dip). Now the music dips under the narration in the Editor too, the same way in the preview and the export.

- [x] Document and settings: `duck` (dB the music dips while the narration speaks, 0 to 24, `editor.MAX_DUCK`; 0 never dips) on the document. A new edit (blank, new animation) takes `EDITOR_DUCK_DB` (default 6, in `videogen/config.py`, `.env.example`, `settings_problems` and the Settings page's Editor section); an edit imported from prepared scenes takes it only with `MUSIC_DUCKING` on, as the scene render ducks, and the import's note that the editor does not duck is gone. An older document without the field reads as 0, so its exports sound as before.
- [x] The envelope: `duck_envelope` in `videogen/compose.py` and its twin `duckEnvelope` in `webui/pose.js` give the music's gain per frame. A frame speaks when a narration clip's waveform peak there (the editor's `editor/waveforms/`, one peak per frame) reaches a tenth of that sound's loudest peak (-20 dB, so the narration's own level does not matter); the dip starts 3 frames before the speech, holds 10 frames after the last spoken frame (bridging the gaps between words), goes down in 4 frames and back up in 15, in straight lines. A narration whose peaks cannot be read dips for its whole length; a muted or silent (volume 0) narration never does. It is worked out from frame 0, so a range export dips exactly as the whole timeline does. Nine cases in `tests/vectors/pose.json`.
- [x] Export: `mix_audio` sums the Music track's clips, multiplies the sum by the envelope (written as raw 48 kHz float samples, joined by straight lines, and fed to FFmpeg's `amultiply`), then mixes it with the other tracks as before. Without music, with the narration muted, at depth 0 or where nothing speaks, the graph is unchanged. `waveform` takes the export's snapshot so the peaks are made from it when they were never drawn.
- [x] Preview: `startAudio` fetches the narration's peaks with the sounds and routes the Music clips through one gain node whose `setValueCurveAtTime` is the envelope from the playhead to the end; the other tracks go straight out. The Inspector of a music clip adds **Duck under narration** (0 to 24 dB, the whole edit; a drag is one undo step).

Verification: VERIFIED by `tests/test_compose.py` (the vectors; an FFmpeg export where a 220 Hz bed measures 9 dB down while a 1 kHz narration plays and back up after it, the narration at its own level, no dip with depth 0 or the narration muted, and a range export with the same balance at its first frame as the whole export), `webui/tests/pose.test.mjs` (the same vectors in JavaScript), `tests/test_editor.py` (a new edit's depth from the setting, an older document's 0, the depth refused outside 0 to 24, the setting saved and refused at 30), `tests/test_editor_import.py` (an import ducks with `MUSIC_DUCKING` on) and `webui/tests/editor.test.mjs` (the slider on a music clip only, its value, one undo step; the preview's one music bus with the envelope's curve from the playhead, the narration straight out, no bus at 0 dB). Nothing was called for real. The browser has still not been opened.

## TASK-049: Keyframe easing curves

Layers and characters moved between keys in straight lines at constant speed, which looks mechanical (the PRD listed easing curves as later work).

- [x] Document: a keyframe and a rig clip's pose key may carry `ease`, the curve from that key to the next: `linear` (the same as none), `ease_in`, `ease_out`, `ease_in_out`, `overshoot` or `hold` (`editor.EASES`). Keys without one blend as before, so existing edits look the same.
- [x] Maths: `ease` in `videogen/compose.py` and its twin in `webui/pose.js` (cubic curves written as products so both give the same numbers; overshoot swings about 10 % past the next key and settles; hold keeps the key's value until the next key's frame). `pose_at`/`poseAt` and `part_pose_at`/`partPoseAt` blend along the earlier key's curve; an overshoot keeps the opacity within 0 to 100 and the scale above 0. The presets now use curves: Slide in eases out into place, Bounce falls with ease in and rises with ease out (clips already on a timeline keep their keys). Fifteen new cases in `tests/vectors/pose.json` and the presets' expected keys updated in place.
- [x] Interface: the Inspector's Transform section shows **Easing** for the two keyframes around the playhead (with their times), and the Poses section **Pose easing** for the pose keys; a key set again keeps its curve; linear is stored as no curve; one undo step. A keyframe with a curve shows in the accent colour on the timeline (its name as the tooltip), and a pose key's chip names its curve. A change re-renders only the chunks it touches (the chunk key holds the clip).

Verification: VERIFIED by `tests/test_compose.py` and `webui/tests/pose.test.mjs` (every curve at a quarter and three quarters of the way, the overshoot's limits, hold at the next key's frame, a pose key's curve, the presets' curves), `tests/test_editor.py` (a curve kept, none left out, an unknown one refused) and `webui/tests/editor.test.mjs` (the select between two keys and its options, the move it makes, the timeline's mark, a key set again keeping its curve, one undo step, linear stored as none, the hint past the last key, a preset's curve, pose keys). Nothing was called for real. The browser has still not been opened.

## TASK-050: Claude keeps the best of several AI takes

An AI image can come out with garbled lettering, an extra finger or a warped face, and a scene set to AI-generated used whatever the first image was.

- [x] Setting: `AI_TAKES` (Settings, AI-generated visuals; 1 to 4, default 1, `settings_problems` refuses others). With 2 or more and a Claude key, a scene set to AI-generated gets that many takes of its image in one request (or one request per take for models that make one image a request), and Claude keeps the best. Without a Claude key one image is made, since no one can choose.
- [x] Choice: `visuals.pick_take` shows Claude the takes (small JPEGs read from `ai/`, numbered) with the narration and the prompt, under `AI_TAKE_SYSTEM`, which asks it to leave out garbled or invented lettering, extra or missing fingers or limbs, warped faces, melted objects and watermarks (`VisualChoice`, recorded as a `pick` call). The first take is used when Claude cannot be reached, finds none good, or no take can be read; the log says which take was chosen and why. Every take stays in the picker's AI-generated results, so another can be picked by hand at no cost. Used by Fetch visuals, Find a visual for one scene, and Prepare the whole video.
- [x] Estimates: finding visuals counts the images times the takes plus one Claude pick per AI scene; preparing the whole video counts its AI budget (`AUTO_AI_IMAGES`, now scenes) times the takes, plus the picks; the New video form's spend line says so.

Verification: VERIFIED by `tests/test_ai.py` (the takes asked for, Claude's choice used, what Claude is shown, a ranking that names no take, Claude unavailable, an unreadable take left out, none readable, no Claude key, the limit and the setting through Settings) and `tests/test_estimates.py` (finding a visual and preparing the video with 3 takes, and with 1). Claude and fal.ai were faked; nothing was called for real. The browser has still not been opened.

## TASK-051: A pause of its own after any scene, and Claude's longer pauses after striking lines

Every narrated scene paused for the same `SCENE_PAUSE`. A striking line could only land with a whole silent scene (TASK-020, or Claude's after big moments from TASK-025), which is too much for a single sentence.

- [x] Script: a narrated scene may set `"pause"` (0 to 3 s, `voice.MAX_PAUSE`), the quiet after its narration in place of `SCENE_PAUSE`. The last scene still holds for the video's ending when `END_PAUSE` is set; a Short's last scene pauses as it would without the ending (the timeline entry keeps that as `plain`; timelines saved before fall back to the other scenes' pause). A silent scene keeps only its length.
- [x] Interface: on the Script tab each narrated scene shows **Pause after** next to its word count (empty = the setting, shown as the placeholder; hidden on the last scene while the ending is set). Saving checks it (0 to 3 s; anything else is refused with the scene's number) and drops it from silent scenes.
- [x] Renders: the scene's own pause is part of the video's inputs (left out when unset, so earlier renders stay ready); a change is named "Pause after the narration changed (scene n)", and the narration file is padded again at the next render.
- [x] Claude: the scene direction (written with the script, **Suggest scene direction**, and Prepare the whole video) gains `beat`: 1 to 2.5 s of quiet after a striking fact, a question to the viewer or a turn, stored as the scene's own pause. At most one in five narrated scenes, never after the last scene, never on a scene that has its own pause, gets a silent scene after it or is followed by one. The logs count them. Claude's silent scenes after big moments already existed (TASK-025) and are unchanged.

Verification: VERIFIED by `tests/test_pauses.py` (the timing with own pauses, out-of-range and wrong values, the ending, the Short, an older timeline; saving, refusing and dropping it; the render inputs and the change named) and `tests/test_direction.py` (the beats kept, clamped, capped and refused where they do not belong, the scenes asked for; the other direction tests' fakes answer `beat`). Claude was faked. The browser has still not been opened.

## TASK-052: Cut out characters from a sheet

Suitable character pictures are hard to find online, and many come as a pack: several characters on one sheet. The Editor could only use the whole picture.

- [x] Finding the figures: `editor.sheet_boxes` (`GET /api/projects/<slug>/editor/sheet/<asset>`) looks at a reduced copy (at most 400 px): on a transparent sheet, what is not transparent; on an opaque one, what is not the plain colour around its edge (the border's median, within 40 per channel; when less than 60 % of the border is that colour the background is "busy" and no boxes are offered). The shapes are grown by about 1 % so a hat or a raised hand a few pixels off stays with its figure, specks under 0.2 % of the picture are left out, a box inside another is dropped, and the boxes come back padded, in the picture's pixels, in reading order (rows from the top, each from the left), at most 24.
- [x] Cutting: `editor.cut_sheet` (`POST /api/projects/<slug>/editor/sheet` with `source`, `boxes` and `clear_bg`) checks every box first (four numbers, at least 8 px inside the picture, at most 24), then crops each into `editor/media/` as a picture named after the sheet and numbered (on from those cut from it before), with the sheet's credit, licence and AI status (`_picture_record`, now shared with Remove background and Touch up) and `prov.cut` = the sheet and the box. One revision; the sheet stays; nothing is placed on the timeline. With `clear_bg` on an opaque sheet the plain colour around each figure becomes transparent: the colour close to the sheet's edge colour that reaches the box's edge (a flood from the edge), so enclosed spots of that colour such as the whites of the eyes stay, with soft edges; a box above 2 million pixels is flooded on a reduced copy whose blocks count as background only when all of their pixels are, so a thin outline still holds. A busy background cannot be cleared (refused with what to do instead); a transparent sheet keeps its own transparency.
- [x] Interface: ✂ on every picture in Project media and **Cut out characters…** in the Inspector of a picture clip open the dialog: the picture with a numbered box around each figure found and what was found ("Found 4 characters on the plain background", or what to do when none were), drag on the picture to add a box (a click is not a box), × on a box to remove it, **Detect again**, **Lay a grid** of rows and columns (up to 24 boxes) for characters on a busy background, **Clear boxes**, **Make the plain background around each character transparent** (ticked for an opaque sheet, absent for a transparent one, disabled for a busy one), and **Add N pictures**. The edit is saved first; the pictures join Project media and the toast says how to use them.

Verification: VERIFIED by `tests/test_editor_sheet.py` (the four figures of a white and of a transparent sheet found in reading order with the hat kept and the speck left out; a busy picture; the pictures cut with their names, sizes, metadata, credit and box; the background cleared around a figure while its white eye and its hat stay; numbering on; every refusal before anything is written; a transparent AI sheet staying transparent and AI; a thin outline holding back the flood on a large box) and `webui/tests/editor.test.mjs` (the bin's scissors on pictures only, the dialog's boxes placed as percentages, drawing a box from the screen to the picture's pixels, a click, removing, a grid and its limit, Detect again, the request with the background choice, the pictures joining Project media, the Inspector's button on a transparent sheet). The browser has still not been opened.

## TASK-053: Remove the background of each character cut from a busy sheet with AI

Character packs found online often sit on a scene, a gradient or a pattern rather than one plain colour. TASK-052 could box those characters (by hand or with a grid), but each picture kept the background around it.

- [x] Server: `editor.cut_sheet_ai` checks the boxes with the same rules as Add (`editor.sheet_cuts`: four numbers, at least 8 px inside the picture, at most 24), then crops each box, sends it to fal.ai's matting model (`AI_REMOVE_BG_MODEL`) as a JPEG, one request per box, and records `AI_REMOVE_BG_COST` for each. The cut-outs join Project media in one revision, named after the sheet and numbered on from those cut from it before, with the sheet's credit, licence and AI status, `prov.cut` (the sheet and the box) and `prov.cutout` (the model, the sheet and the job). If a box fails, the ones already paid for are still added and the job fails saying which picture and why ("Picture 2 of 3 could not be cut out (…); the 1 before it was added to Project media"). A box already cut out of that sheet by the same model, while its picture is still in the edit, is skipped, so a retry pays only for the rest. The crops in `uploads/` are removed either way.
- [x] Job and estimate: the `editor_cut_sheet` job (`POST /api/projects/<slug>/jobs` with `source` and `boxes`) needs fal.ai set up (otherwise a 409 naming `FAL_KEY`), shows "Removing the background of picture k of n" as its stage, and keeps the boxes for Retry. `POST /api/projects/<slug>/estimate` with `action: editor_cut_sheet` and `boxes` or `count` (1 to 24) prices n × `AI_REMOVE_BG_COST`.
- [x] Interface: in the Cut out characters dialog, TASK-052's checkbox became **Background around each character** with three choices: **Keep it**, **Clear the plain colour** (free; disabled on a busy background) and **Remove with AI** (disabled, with the set-up note, when fal.ai is not set up). A busy sheet starts on Remove with AI when fal.ai is set up, otherwise on Keep it; a plain sheet starts on Clear the plain colour; a transparent sheet has no choice. With AI the dialog names the model, shows the estimate for the boxes and what the project has spent, and the button reads **Confirm $0.03 and add 3 pictures**. While the job runs the dialog shows its stage and can be closed (the pictures still join Project media). A failure stays in the dialog with the reason, and the boxes already cut out are taken off, so Confirm pays only for the rest. The toast says how many pictures were added.
- [x] Settings: the model's label now names Cut out characters too.

Verification: VERIFIED by `tests/test_editor_sheet.py` (three boxes of a busy sheet: the estimate and its refusals, the job's refusals, three JPEG uploads and three matting requests, the stage, the names, metadata, provenance and three costs, the crops removed; the same boxes again sending nothing; a download failing on the second box keeping the first and naming it; the retry sending only the other two, numbered on; a first box failing adding nothing; AI switched off refused with `FAL_KEY`; a transparent AI sheet's cut-outs staying AI) and `webui/tests/editor.test.mjs` (the choice on a busy sheet with and without fal.ai, the estimate asked once per count, the price on the button, the job's request with the boxes, the dialog following it and closing, the pictures in Project media, a failure part-way kept in the dialog with the box already cut out taken off and the estimate following; Keep it and the plain colour in the TASK-052 test). fal.ai was faked; nothing was called for real. The browser has still not been opened.

## TASK-054: First browser walkthrough of the Editor, and its fixes

No session had opened the Editor in a browser: every task since TASK-028 was verified on a stand-in DOM. This one drove the web UI in headless Edge (Playwright) against a second server on copies of three projects (a prepared video and two animations made in the Editor), through: the Videos, Settings, Topic queue, Script, Visuals, Video, Short and Log pages; the Start screen and **Use prepared scenes** (30 shots, 30 narrations, 162 captions, music); the Inspector's keyframes and **Easing**; **Track** moves with Undo; ♪ onto Music; **Duck under narration**; Play; **Revisions…**; Import media; ✂ on a plain sheet (four figures found, the background cleared) and on a busy one (the grid, **Remove with AI** with its price, not confirmed); **Remove background…** (its estimate, not confirmed); **Touch up…** with a stroke saved; **Generate with AI** (its estimate); **Assemble character**; **Export** rendered and played; the Publish and Instagram screens (nothing posted); **Save as reusable clip**; the Library tab; **Save as template…** and **New animation** from it. Everything worked; what the walk found was fixed:

- [x] **Import media** takes several files at once. One file still lands on the timeline at the playhead; a batch only joins Project media (a pack of pictures is not a stack of clips), with one toast for the batch.
- [x] The bin lists the newest first. A new asset is stamped with `added` when it is made (`editor.now_stamp` in `describe_asset` and the rig records, kept by the `Asset` model), and `binItems` sorts by it; an older edit's assets have no stamp and keep their order after the stamped ones. Before, the bin followed the asset ids, so a fresh import landed anywhere in the list.
- [x] **Assemble character** ticks the largest group of transparent pictures that share one size (the layers of one drawing, exported together), and says so; with no such pair it ticks up to three transparent pictures, otherwise none. Before, every transparent picture was ticked: eighteen different characters cut from sheets.
- [x] The first **Play** stuttered (14 fps for its first seconds, then 30) while the browser decoded each picture as it appeared: the preview now decodes the pictures of the next ten seconds when Play starts and of the next five every second (`warm`, `img.decode()`).
- [x] An animation has no Video tab, so a finished export (Publish, Download, Save as reusable clip) could not be reached again once its dialog was closed: the **Export** dialog now lists the finished exports with **Open**, and the opened one shows its own length.
- [x] A favicon (an inline SVG), so every page no longer logs a 404.

Seen and left for later: an imported narration at −36 LUFS puts the imported music at **Volume 1 %** (right for the mix, which normalises the whole to −14 LUFS, but a slider whose next step is +6 dB); each single import lands on the timeline at the playhead, so several imports in a row stack there; the preview plays the raw levels, so a quiet narration is quiet in the browser.

Verification: VERIFIED in headless Edge (the scenarios above, screenshots read by the session), by `webui/tests/editor.test.mjs` (the bin's order, a batch import against a single one, the Assemble ticks and their note, the decoding ahead, the Export dialog's list and the opened export's summary) and `tests/test_editor_sheet.py` (the stamp on a cut picture, kept by the validator). No paid service was called.

## TASK-055: Find the characters of a busy sheet with AI

On a busy sheet the creator still had to draw a box around each character (or lay a grid), and Remove with AI then paid for each box.

- [x] **Find with AI** in the Cut out characters dialog, offered on a busy sheet when fal.ai is set up, with its price on the button (one `AI_REMOVE_BG_COST`): the whole sheet goes to the matting model once through the existing Remove background job (`editor_remove_bg` without a clip), the transparent sheet it answers joins Project media as "<name> · cut out", and the dialog moves to it: `sheet_boxes` finds the figures on the transparent result, and **Add N pictures** cuts them out for free. For a few large characters, Remove with AI (one request per box at full size) stays the better choice, and the dialog says so. The dialog shows the job's stage and can be closed meanwhile (the cut-out sheet still joins the bin, with a toast saying to press ✂ on it).
- [x] The dialog's two jobs share one follower (`followSheetJob`): the stage shown, the document reloaded, the assets the job added found by its id.

Verification: VERIFIED by `webui/tests/editor.test.mjs` (the price asked once and shown on the button, the job's request, the dialog following it and moving to the transparent sheet with its figures found, no offer on a transparent sheet or without fal.ai). The server side is TASK-046's job, unchanged. fal.ai was not called.

## TASK-056: Flip-book clips: pictures shown in turn

A character cut from a sheet often comes as the frames of a walk, a blink or a flame; the Editor could show one picture per clip, or a rig posed by hand.

- [x] A **flip-book** is a picture asset with `pictures` (pictures of the edit, in the order they play; a picture may come round more than once) and a `rate` (pictures a second, up to the frame rate). Its own file is a copy of the first picture, so everything that takes a picture (the bin, the thumbnail, the library's file checks, templates) works unchanged. `make_flip` and `POST /api/projects/<slug>/editor/flip` make one; the document checks that every picture is a single picture of the edit (not a flip-book), that a flip-book is not a rig's part or a mouth shape, and that the rate is usable.
- [x] `flip_picture(asset, offset)` (editor.py) and `flipPicture` (editor.js) pick the same picture for a frame; the compositor's `Sources.frame` and the preview's `drawClip` draw it at its own size. `asset_signature` covers the pictures and the rate, so a changed rate re-renders the chunk; `range_assets` carries the pictures into exports' credits and templates; the preview decodes them ahead (`warm`).
- [x] The bin's **Make a flip-book** dialog: tick pictures in the order they play (each shows its number), a name and a rate (8 a second by default); the flip-book lands at the playhead as a character. The Inspector's **Flip-book** section says which picture is at the playhead and sets the rate (undoable). What takes one picture is off for a flip-book: Save to library, Animate with AI, Remove background, Touch up, Cut out characters and the bin's ✂; Assemble character does not list flip-books.

Not yet: a flip-book saved to the library on its own (save its pictures, or save a template); a flip-book as a rig's part (a blinking eye on a rig).

Verification: VERIFIED by `tests/test_editor_flip.py` (the asset made and its file a copy of the first picture, the picture per frame, the compositor's pixel at frames of each picture, the pictures in `range_assets`, the signature changing with the rate, every refusal of the endpoint, the document, the rig and the library) and `webui/tests/editor.test.mjs` (the dialog's order and button, the request, the clip added, the preview asking for the frame's picture, the Inspector's rate and its undo, the tools that are off, Assemble not listing it).

## TASK-057: Narration made in the Editor with ElevenLabs

A video started in the Editor (an animation, a template) had no way to get a narration but importing a sound made elsewhere, and an imported sound has no word timings for a speaking character or linked captions.

- [x] **Narrate with AI** in the bin: a dialog with the text, an optional name, the provider and voice (the channel's voice, or `ELEVENLABS_VOICE_ID`), the length in characters with a rough duration, and the **estimate** (the characters, priced when `ELEVENLABS_COST_PER_1K` is set, else a note saying so), asked again as the text changes; **Confirm** starts the `editor_narrate` job, which needs ElevenLabs set up (the dialog says what to add). The dialog shows the job's stage and can be closed meanwhile.
- [x] `editor_narrate(project, text, name)` (editor.py): `voice.tts` with timestamps into `editor/media/<id>.mp3` and `<id>.align.json`, the spend recorded in characters (`costs.record_cost`), the asset described like an imported sound but named "Narration · <name or first words>" (the bin's rule for the Narration track), with `align` for the mouth track and captions, `meta` "Narration · 0:05 · ElevenLabs" and AI provenance that keeps the text (the Inspector shows "Says: …"). The text is at most `NARRATION_MAX_CHARS` (2,500). Nothing is sent when the edit does not exist or the text is empty or too long.
- [x] The browser polls the job, reloads the document, finds the asset by its job and adds it on Narration at the playhead where the dialog was opened (`addItem`), with a toast.

Verification: VERIFIED by `tests/test_editor_narrate.py` (the estimate unpriced and priced, every refusal before anything is sent, the 409 without the key and the payload's setup note, the job's label and stage, the asset's name, files, meta, provenance and word timings in the payload, the cost entry with its characters and job, the creator's name kept with the prefix) with ElevenLabs faked, and `webui/tests/editor.test.mjs` (the estimate asked with the tidied text, the request, the clip on Narration at the playhead with its mouth track, the Inspector's text, Confirm off without ElevenLabs).

## TASK-058: Word timings for an imported sound (speech-to-text)

A sound recorded or made elsewhere and imported into the Editor had no word timings, so no character could speak with it and captions had to be typed by hand.

- [x] **Find the word timings…** in the Inspector of a clip on Narration whose sound has no timings: a dialog with the sound's length, the provider (`ELEVENLABS_STT_MODEL`, scribe_v1), the **estimate** (the minutes of sound, priced when `ELEVENLABS_STT_COST_PER_HOUR` is set in Settings, else a note saying so) and a tick to add captions from the words (on by default); **Confirm** starts the `editor_align` job, which needs ElevenLabs set up.
- [x] `voice.stt(path)` posts the file to ElevenLabs speech-to-text with character timestamps; `stt_alignment` turns the answer into the per-character timings file the mouth track and captions read (a word's own character timings when given, else spread evenly over the word; spacing as a space; audio events left out); `stt_cues` groups the words into caption cues broken at sentence ends, seven words or four seconds.
- [x] `editor_align(project, source, captions)` (editor.py): the timings saved as `editor/media/<id>.align.json` and set as the asset's `align`, its meta gaining "· word timings", `prov.timings` keeping the model, the job and the text heard (the Inspector shows "Heard: …"); with captions, one caption clip per cue under every clip that plays the sound on Narration, linked to it, shifted by the clip's start and its offset into the sound and cut at its end. The spend is recorded in seconds with its price (`entry_usd` keeps a recorded price for ElevenLabs entries with seconds). A sound that already has timings is refused before anything is sent.
- [x] Settings: `ELEVENLABS_STT_COST_PER_HOUR` under Voice generation; the browser gets the models for the dialogs' facts.

Verification: VERIFIED by `tests/test_editor_align.py` (the answer to character timings and cues with every rule, the estimate unpriced and priced, the refusals before anything is sent, the job's label and stage, the asset's align, meta and provenance, the mouth track in the payload, the captions' frames under an offset clip, the cost entry in seconds, the second request refused, timings without captions, the 409 without the key, the settings) with ElevenLabs faked, and `webui/tests/editor.test.mjs` (the button only for a sound on Narration without timings, the estimate, the request, the mouth track and caption after the job, the Inspector's text).

## TASK-059: Live check of the services from a terminal

The tests fake every paid service, so nothing proved that a real key, voice, token or sign-in worked until a video spent money on it.

- [x] `python pipeline.py --smoke` prints the plan: one smallest call to each service (Claude asked for a one-word answer with `ANTHROPIC_MODEL`; fal.ai removing the background of a 16-pixel picture with `AI_REMOVE_BG_MODEL`; ElevenLabs reading "Hello." with the default channel's voice, then transcribing that sound; YouTube's signed-in channel and Instagram's account and quota, free), what each costs (Claude at list price, fal.ai at `AI_REMOVE_BG_COST`, ElevenLabs at the plan's prices when set, else in characters and seconds), what is not set up yet, and the planned spend. `--yes` makes the calls one after another, a failure never stopping the next, and exits 1 when one failed; `--only claude,narrate` picks checks; the transcription is skipped when the narration made no sound.
- [x] `videogen/smoke.py`: `smoke_checks` (the plan; nothing called), `smoke_run`, `smoke_spend`, `smoke_main`. The calls are recorded under the task `smoke` in `costs.json` in the projects folder (a refused call is not billed, so not recorded). The Settings page's setup panel points at the command.
- [x] Never in the tests or the web interface's checks: `tests/test_smoke.py` runs the command with every service faked through `pipeline.<name>`.

Verification: VERIFIED by `tests/test_smoke.py` (the plan with and without the ElevenLabs prices and without a voice; the command without `--yes` calling nothing; every service called once with `--yes` and the spend recorded; a failing service not stopping the others, and the exit code; the transcription skipped without a sound; `--only` and an unknown check; nothing runnable before setup, and checks that are not ready counted), and by running `python pipeline.py --smoke` (the plan only, no call) against this checkout's `.env`.

## TASK-060: Solo on the sound tracks, and Flip horizontal for pictures and characters

Two small things the walkthroughs kept wanting: hearing one sound track alone while placing sounds, and a character drawn facing one way walking the other.

- [x] **Solo:** each sound track's head has **S** beside **M**. Pressed, that track is heard alone (the other sound tracks muted, one undo step); pressed on the track already alone, every track is heard again. It sets the document's `muted`, which the preview and the export already read, so what plays alone exports alone.
- [x] **Flip horizontal:** a checkbox in the Effects of a Character or Background clip (`Clip.flip`; refused on titles and sounds). The compositor mirrors the picture about its centre before the clip's rotation (`warp(flip=True)`), and a rig's parts across its box (`rig_layouts`: each part's centre and pivot mirrored, its pose's turn and move the other way, its picture mirrored when drawn); `pose.js` does the same, so the preview and the export agree, and the chunk key covers it. A flip-book flips like a picture.

Verification: VERIFIED by `tests/test_compose.py` (a two-tone picture's halves swap and it stays put, the clip's rotation still applies, a rig's part lands across the box, the chunk re-renders, titles and captions refused), the shared vector `tests/vectors/pose.json` (`rig_layouts` with `flip`, answered by Python and JavaScript alike) and `webui/tests/editor.test.mjs` (the S buttons, the muted set, the lit S, undo; the Flip horizontal checkbox, the preview's mirror, undo, no checkbox on a title).

## TASK-061: Overlapping clips told apart

Several characters on screen at once were hard to tell apart: the Characters track is one row, so clips that overlap in time were painted over each other with only the top name readable, and on the canvas the character behind another could not be reached.

- [x] **Lanes.** When clips of a track overlap in time, the track grows into lanes: the clip drawn in front (later in the document) takes the lane above every overlapping clip behind it, so a track reads front to back from the top; clips that overlap nothing stay in the first lane. Every track, sounds included; the track head grows with its row. (`laneLayout` in editor.js, `--lanes` and `--lane` in the CSS.)
- [x] **A colour and a thumbnail per clip.** Each asset gets a stable hue from its id: a strip on the left of every clip that has a file, and the same colour on the layer's selection outline and name tag on the canvas, so a clip and its layer match. A picture clip wide enough shows a thumbnail of its picture (a character rig: its first part's).
- [x] **Name tags on the canvas.** Each layer's box shows its name on hover, and the selected one always, in its colour.
- [x] **Click-through.** A click (no drag) on the layer already selected selects the next layer under the pointer, round and round, so every character of a stack can be reached from the canvas; boxes turned by rotation are hit-tested turned.

Verification: VERIFIED by `webui/tests/editor.test.mjs` (two overlapping characters: the lanes front to back, the row and head growing, clips that merely meet, the strip colour and the thumbnail on a picture clip and neither on a title, the strip only on a sound, the name tags, the layer's colour, the stack under a point front to back, nothing in a corner, the click reaching beneath and round again) and in headless Edge (two characters stacked on the timeline, the hover tag).

## TASK-062: Layer order

Which character stood in front was fixed by the order the clips were added in, with no way to change it; and the chunk cache sorted the clips by id, so a changed order would not even have re-rendered.

- [x] **Bring forward** and **Send back** in the Inspector's **Layer order** section of a picture clip: the clip moves past the next layer of its track at the playhead, in front of it or behind it, by moving in the document (whose order is the draw order for the preview and the export alike); one undo step; the clips of other tracks keep their places. The buttons rest at the front, at the back, and while the playhead is off the clip.
- [x] **The stack at the playhead**, front to back, each layer with its colour and name, the selected one marked; a click selects it.
- [x] **Dim the other layers while editing this one**: every character and title but the selected one painted at a quarter of its opacity in the preview only; never saved, never exported.
- [x] `chunk_key` keeps the clips in their draw order instead of sorting them by id, so a reorder re-renders the chunk.

Verification: VERIFIED by `tests/test_compose.py` (the later clip in front, the swapped order in front, the chunk key changing) and `webui/tests/editor.test.mjs` (the stack front to back, the buttons resting at the back and the front, the move in the document and the lane it takes, one undo step, the other tracks untouched, the list selecting, the playhead off the clip, titles alone and sounds, the dimming factor and that it is never saved).

## TASK-063: Motion path

Keyframes moved a layer, but the path between them was invisible: a creator set X and Y at each key by slider, with nothing on the canvas to see the route or to take hold of.

- [x] **The path on the canvas**: with a picture clip selected, the line through its keyframe positions is drawn over the preview in the clip's colour (over a dark halo), with a **dot at each keyframe**. A dot dragged moves that keyframe's position (one undo step; the sliders' range of −50 to 150 %); a dot clicked moves the playhead to its keyframe, and the dot at the playhead is marked.
- [x] **Draw a path…** in the Inspector's **Motion path** section: the canvas takes points, a click each, or a freehand drag whose corners are kept and whose wobble is dropped (Ramer–Douglas–Peucker at 1.5 % of the canvas, coarser if the points would pass the cap of 24); the points so far show as dots on a dashed line. **Finish** (or Enter) writes them as the clip's keyframes, replacing its own, spread evenly over the clip's length at its scale, rotation and opacity at the playhead; **Cancel** (or Esc) drops them, as does choosing another clip. The layers' hit boxes step aside while a path is drawn.
- [x] The export needs no change: a path is keyframes, which `compose.py` already follows.

Verification: VERIFIED by `webui/tests/editor.test.mjs` (no dots without keyframes; the preset's two keys as dots and a line in canvas pixels; a dot dragged 10 % each way, the preset mark dropped, one undo step; `moveKeyframe` clamped and the curve kept; a click on a dot going to its frame; Draw a path from two clicks and an L-shaped stroke collapsing to three corners, dashed while drawn, the hit boxes gone, Finish writing five keyframes spread over 240 frames, undo in one step; Esc, Enter, another clip chosen; `simplifyPath` on corners and an arc; `pathKeyframes` on a short clip) and in a browser (the path and dots over the flip-book character, a dot dragged, a path drawn from clicks and a stroke, finished and played).

## TASK-064: Walk across, Face the way it moves, Turn along the path

A character sent along a path kept facing one way and standing upright whatever the path did; sending one across the canvas took two keyframes set by hand.

- [x] **Walk across** among the Motion presets: from off the canvas on the side the layer is nearer to (x −25 or 125) to off the other side over the whole clip, at its height; applied to a character or a background it also ticks **Face the way it moves**.
- [x] **Face the way it moves** (`face`, Characters and Background): the layer is mirrored, the other way round from **Flip horizontal**, while the keyframe segment it is on carries it to the left; a segment that stands still keeps the heading of the last one that moved.
- [x] **Turn along the path** (`orient`, any picture): the rotation gains the angle of the direction of travel in canvas pixels. With **Face the way it moves** the turn is measured from the way it faces, so a walker leans into a slope instead of standing on its head; alone, it follows the path round (an auto-orient).
- [x] `heading_at` and `facing_at` in `videogen/compose.py` and `webui/pose.js`, checked against shared vectors; the export (`draw_clip`, `rig_layouts`) and the preview (`drawClip`, `rigLayouts`, the hit boxes) draw with the effective flip and turn, a rig's parts with it. The chunk key changes with the flags.

Verification: VERIFIED by `tests/test_compose.py` (the heading and facing vectors; a picture mirrored while heading left and as drawn heading right; a wide picture standing tall when it heads down with Turn along the path; a rig's parts mirrored across its box; the chunk key; Walk across from the nearer side; only pictures face) and `webui/tests/editor.test.mjs` (Walk across writing the keys and ticking Face the way it moves, the checkboxes, the preview mirrored while heading left, the lean with Turn along the path on the picture and its hit box, undo, Walk across from the right, a title with no face), and in a browser (the character walking across facing its way, leaning on a drawn slope).

## TASK-065: A picture fitted to the video model before it is animated

Animating a cut-out character failed with fal.ai's 422 `image_too_small` ("Minimum dimensions are 300x300 pixels"): the upload shrank big pictures to 1920 px wide but never enlarged small ones, and a transparent cut-out went up on black, since the JPEG conversion dropped its alpha.

- [x] `visuals.fit_for_video`: transparency laid on white; a picture under 300 px a side enlarged to it (this outranks the 1920 px width cap); white margins when it is more than 2.5 times as tall as wide or the reverse (Kling's limit); a big one shrunk to 1920 wide as before; one that fits left alone. `image_jpeg` uses it for every upload (a scene's Animate…, the Editor's Animate with AI).
- [x] The Editor's Animate dialog says so among the facts before the paid request.

Verification: VERIFIED by `tests/test_ai.py` (a 120 × 200 cut-out enlarged to 300 × 500 on white with the character in it, 100 × 900 widened to 1080 × 2700, 4000 × 500 to 2400 × 960, 1280 × 720 untouched, 3840 × 2160 shrunk to 1920 × 1080).

## TASK-066: Assistant: the dock, threads and the first answer

The first slice of the Assistant ([ASSISTANT_PRD.md](ASSISTANT_PRD.md), [ASSISTANT_PLAN.md](ASSISTANT_PLAN.md)): a chat beside every page that answers about a video from its files.

- [x] `videogen/assistant.py`: threads as JSON files (a video's in its `assistant/` folder, the general ones in `ASSISTANT_DIR`), only ever appended to, every answer stored as the API returned it. `run_turn` sends the thread through `client.beta.messages.create` with the server-side fallback (`fallbacks: "default"`), strict tools, the effort from Settings, automatic prompt caching and the page the creator is on as a mid-conversation system note; it runs the tools, stops after `ASSISTANT_MAX_STEPS` tool calls with one last request that may not call tools, and records each turn's cost and how it ended (done, declined with the reason, cut off, at the limit, stopped, failed, interrupted by a restart). Compaction is asked for once a thread's prompt passes 120,000 tokens. An optional part the API refuses with a 400 (the fallback, caching, compaction, the system note) is left out from then on for that model.
- [x] `claude.record_usage` reads `usage.iterations`: a declined attempt and the fallback model's answer are each recorded at their own model's rates, under the task `assistant` ("Assistant" in the costs).
- [x] The first tools: `list_projects`, `project_brief` (each scene numbered from 1 with its start, seconds, words, narration, visual and shots; the render and what changed since; what is not set up; recent jobs; the spend), `scene_details`, `open_page` (a checked route; an animation has only the Editor and Log tabs). The tools call the web interface's own routes in-process (`AssistantHost`), so they have the buttons' checks.
- [x] `webui.py`: `/api/assistant/threads` (list, new, view, rename, delete), `.../messages` (the turn runs in a thread of its own as a job of the action `assistant`, charged to the video, kept out of the top bar's activity and the video's job history), `.../stop`; 404 while the Assistant is off; `run_job` shared by the queue's worker and the turns; `assistant` in `/api/status`; a video's `assistant/` folder does not count as a change to it.
- [x] The dock (`webui/assistant.js`, `assistant.css`): the top bar's **Assistant** button with an unread badge; a panel on the right that pushes the page (a bottom sheet on narrow screens; the Editor narrows beside it); the thread menu (switch, **New**, **Rename**, **Delete**, **Pin**); the line saying what the Assistant sees; messages in a safe Markdown subset (no HTML; links only to the app's pages and to web pages); a line per tool call, open chips, a footer per answer with its cost and model; the working row from the turn's log with **Stop**; Enter, Shift+Enter and Escape; its state kept in the browser. The thread follows the page, except while a turn runs in it, while pinned, and when the dock itself opened the page.
- [x] Settings → **Assistant** (`ASSISTANT`, `ASSISTANT_MODEL`, `ASSISTANT_EFFORT`, `ASSISTANT_MAX_STEPS`, `ASSISTANT_FRAMES`, `ASSISTANT_FALLBACK`, `ASSISTANT_DIR`) checked by `settings_problems`; `#/settings/<section>` opens a section; `.env.example`, `.gitignore` (`/assistant/`), README.

Verification: VERIFIED by `tests/test_assistant.py` (19 tests with a fake Anthropic client: the routes, a turn reading the brief with the request's shape and context note asserted, `open_page`'s checks, scenes numbered from 1, the step limit, a fallback answer priced per attempt and sent back without the declined model's thinking, a refusal and a cut-off answer, a failed request and an interrupted turn settled, a model without system notes, a refused optional part, Stop, the costs) and `webui/tests/assistant.test.mjs` (5 tests on a stand-in DOM, run from pytest), and in headless Edge (walkthrough w18 on the second server against a fake Claude endpoint: asked what a video is about and read the answer built from its brief, saw the working row, the general thread on the Videos page, the dock opening another video's Visuals tab while keeping its thread, the dock and its thread back after a reload, Escape, the Editor beside the dock, Settings → Assistant; no console errors, nothing paid).

## TASK-067: Assistant: read tools and the health check

What the Assistant can read beyond the brief, and the app's own checks of a video ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A15 to FR-A17, FR-A20, FR-A31).

- [x] Read tools, each through the web interface's routes: `editor_summary` (canvas, length, revision, each track's clips in time order with their effects, characters and poses, exports and their publishing), `costs_summary` (a video's spend per kind of call, or in a general thread all videos, per video and outside videos), `setup_status` (whether each key is set, never the key; FFmpeg, the visual sources, the models, Settings' problems, and with a video what each step still needs), `job_status` (a job by id with its log's last lines, or the jobs running now and the latest; the brief now lists job ids), `activity_tail`, `retention` (per scene: viewers at its start and end and the drop, the biggest drops, views and the average view; or why there is none yet), `search_visuals` (the picker's free search: candidates by id with a thumbnail, kept where picking one later finds them).
- [x] `settings_values`: every setting the Settings page edits, grouped by its section with the section's route and what each does (the comment above it in `.env.example`); keys and tokens never. The Settings page's sections have ids (`set-sound`, `set-voice`, `set-video`, `set-sources`, `set-ai`, `set-editor`, `set-instagram`, `set-assistant`, `set-captions`, `set-channels`, `set-music`), so `#/settings/<section>` scrolls to one, below the top bar. The system prompt has the Assistant answer a request to change a setting with what it does, its value and a link to its section.
- [x] `health_check` and `assistant.health_findings(state)`: the deterministic checks of FR-A31 on the project's state as `GET /api/projects/<slug>` gives it (so they use the numbers the pages show): a failed or interrupted job (fix: run it again, see where it stopped), a step not set up (one finding per problem, naming the steps), an unresolved fact-check issue (put the fact-checker's wording in, reword), narration more than 30% off the target length, a clip that loops because the scene outlasts its clips (one more visual, a longer clip, shorter narration), a silent scene or a scene without a visual, a fallback visual, a visual whose source was not recorded, an outdated render (render, or build when narration or visuals are missing) or thumbnail with the recorded reasons, a Short over its maximum, AI visuals on YouTube without the disclosure, caption translations missing on YouTube. Each finding is `{code, scene, text, fixes: [{tool, args, label}]}`; the system prompt has Claude report them as given.
- [x] An upload's `youtube.json` records whether the AI disclosure was set (`synthetic`), so the disclosure check can tell.

Verification: VERIFIED by `tests/test_assistant.py` (7 more tests: every finding of the catalogue on a planted state with its fixes, and each one gone when its problem is; a planted project (a 3 s clip under 12 s of narration, a silent scene without a picture, an unresolved fact-check issue, a render older than its narration, a missing translation, a voice not chosen) yielding exactly those findings through the tool, and the fact-check finding gone once the wording is in; the summaries' shapes; `search_visuals` with a stand-in search; `settings_values` covering every setting once with no key; the tools' strict schemas; the upload's disclosure record), and in headless Edge (walkthrough w19 against the fake Claude endpoint: "check this video" ran `health_check` on a copy and the dock showed its findings; a link to Settings → Sound opened the section below the top bar; every section has its id; no console errors, nothing paid).

## TASK-068: Assistant: edit tools, undo and the refresh

The Assistant changes a script or an edit when asked, and every change it makes can be undone ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A18 to FR-A22).

- [x] Script tools (FR-A18): `set_narration`, `apply_factcheck_fix` (the wording a fact-check issue suggests, which then counts as resolved), `set_visual`, `set_shots`, `set_transition`, `set_pause`, `set_music_cue`, `move_scene`, `split_scene`, `join_scenes`, `delete_scene`, `add_scene`, `set_video_details`. Each saves through `PUT /api/projects/<slug>/script` with the scenes' `origin`, so `clean_script` checks it and `remap_scenes` keeps each scene's narration, visual and shots with it (a removed scene's files go to the project's `.trash/`). What Undo needs is kept in `assistant/undo/<change>.json` (the script before and after, the `origin`, the trashed files and their manifest entries, `factcheck.json`), and the activity log gets a line ("Assistant: scene 3's narration changed"). A result names the scenes whose new narration needs voicing; voicing stays the creator's (paid).
- [x] `editor_apply(ops)` (FR-A19): typed operations (`time`, `pose`, `preset`, `effects`, `text`, `forward`, `back`, `add`, `remove`, `duck`, `transition`) applied to the current document and saved with its `rev` and `keep="assistant"`, which keeps the document before it as a revision ("before the Assistant's change") for History's Restore. A bad operation, or a document the Editor's own validation refuses, saves nothing; a 409 (the open Editor saved meanwhile) runs the operations again on the fresh document, once.
- [x] `undo(change)` (FR-A22) and the change card's **Undo** (`POST /api/assistant/threads/<id>/undo`): the change reverted through the same save path (a script's scenes and their files, trash and manifest entries back; an edit's document saved as a new revision), refused when the script or the edit has changed since. The thread is told when the creator pressed Undo.
- [x] Unsaved work first (FR-A21): an edit tool refuses while the page reports unsaved script edits (`dirty`) or unsaved Editor changes (`editor_dirty`) of that video, and Claude is told to ask the creator to save first. The running turn's thread and page context are known to the tools (`contextvars`).
- [x] Settings stay the creator's (FR-A20): the system prompt says the Assistant never changes them; a `settings_values` call for one section gets an **Open Settings → <section>** chip.
- [x] The dock: a change card per change (what changed, the scenes to voice again, **Undo**; greyed once undone); when a turn changed a video the page showing it takes the saved copy (`ctx.reload`: the project view, or the open Editor through its new `reload()`, which leaves unsaved changes alone).

Verification: VERIFIED by `tests/test_assistant.py` (6 more tests: script edits and their Undo putting scenes, voiced narration and trashed files back; each script tool doing what the Script tab does; an Editor edit as one saved revision with the document before it kept, re-run on a creator's save that raced it, a bad operation saving nothing, and Undo refused once the edit has moved on; edits refused while the page has unsaved work of that video, and allowed when the unsaved work is another video's; the change card's Undo route reverting a change and telling the thread; a request to change a setting answered with its section and `.env` untouched) and `webui/tests/assistant.test.mjs` (a change card reloads the page it changed, and its Undo posts the decision), and in headless Edge (walkthrough w20 against the fake Claude endpoint on copies: "shorten scene 2" changed the narration, the Script tab showed the saved text with nothing unsaved, the card named scene 2 to voice again, Undo put the old narration back on the page and on disk; with unsaved typing on the Script tab the edit was refused; "add a title" in the Editor added the clip to the open Editor as a new revision with "before the Assistant's change" in History, and Undo removed it; no console errors, nothing paid).

## TASK-069: Assistant: job tools and the cards

The Assistant starts the app's jobs, and paid work and publishing wait for the creator's click ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A23 to FR-A27).

- [x] `run_action(project, action, scene, options)` (FR-A23) covers every action of the job buttons and the Editor's (the script's, the visuals', render, build, thumbnail, preview, Short, translations, dub, uploads, and the Editor's export, generation, background removal, sheet cutting, narration, caption timing, publishing and Instagram). It asks the estimate route first and starts the job through `POST /api/projects/<slug>/jobs`, in-process as every tool does, so it has exactly the button's checks and refusals (the setup, one job per video, the export's state). Scene numbers are the interface's, from 1.
- [x] Cards (FR-A24, FR-A27): an action whose estimate has items, whatever the amount, or that publishes (`upload`, `upload_short`, `editor_publish`, `editor_instagram`, even when free) is not started: the turn ends with a card in the thread (`cards`, `pending`). `POST /api/assistant/threads/<id>/cards/<card>` with `confirm` starts the job through the same route (a refusal becomes the card's outcome), then a new turn waits for it and gives Claude the outcome; `decline` gives Claude "declined". A new message while a card waits declines it first. A second card in the same answer is refused ("one card at a time"); the other tool results of that answer wait with the card and are sent in their order.
- [x] Waiting for a job (FR-A25, FR-A26): a free action starts at once; either way the turn waits for the job (its stage in the working row, "Waiting for: Find another visual for scene 2"), and Claude gets its state, error and last log lines. The turn's job says which job it waits for, so the page showing that video takes it into its job bar and follows it; Stop ends the wait and leaves the job running.
- [x] The dock: an estimate card (each item with its provider, characters and price, the total, the video's spend so far, **Confirm** and **Not now**; a publishing card adds the YouTube channel as the Upload panel looks it up, the privacy or schedule and the AI disclosure, or for Instagram the Feed and the AI label); once decided it says what happened. A run_action line shows its job's outcome. A `search_visuals` result is a picker: the candidates' thumbnails, one click uses one through `POST .../pick` (only an id that search returned, through the Visuals tab's own route, free), the thread is told, and the page follows the job.
- [x] The system prompt: run_action when the creator asks for the work, the card is the question, never paid work they did not ask for, a declined action not started again unless asked; the picker for "find a visual for scene N".

Verification: VERIFIED by `tests/test_assistant.py` (6 more tests: a voiceover asked for stops at its card with the ElevenLabs estimate and no job, a wrong card id and a bad decision refused, Confirm starts the job through the route and the next request carries its outcome, the card decided once; Not now; a Claude call of a tenth of a cent still carded; a second card in one answer refused, and a new message declining the waiting card with the answer's results in order before the message; a free action started at once with its outcome returned and the wait in the turn's log; an upload carded although free, with its privacy, channel and disclosure, and Confirm meeting the button's own "not set up" refusal; the picker using only one of its search's candidates, once, through the Visuals route, with the thread told; every button's action offered) and `webui/tests/assistant.test.mjs` (2 more: an estimate card's lines, Confirm posting the decision, the page following the job once, a picker held while a card waits and then starting a pick; a publishing card's channel, privacy and disclosure, and Not now), and in headless Edge (walkthrough w21 against the fake Claude endpoint on a copy: "narrate scene 2 again" stopped at its card with the ElevenLabs characters and Confirm and Not now, no job started; Not now gave "nothing was started" and still no job; "find pictures for scene 2" showed a picker of four NASA candidates with their thumbnails loaded; no console errors, nothing paid, nothing picked).

## TASK-070: Assistant: the review

"How is this video?" gets a review: the app's own checks first, then Claude's judgement, with fix chips ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A29, FR-A30).

- [x] `review_video` (FR-A29): the brief, the health check's findings as data, the audience retention per scene when YouTube has reported it, and, with `ASSISTANT_FRAMES` on, eight stills of `final.mp4` at evenly spaced times, 320 px wide, made by FFmpeg on this machine (nothing paid besides the chat), each sent as an image after a caption with its time and the scene it falls in. Without a render, or with the setting off, it says so and sends none. A tool result can now carry pictures (content blocks); the thread keeps them for Claude, and the dock is never sent them.
- [x] The review's structure in the system prompt: **Checks** as the findings give them, then **Hook**, **Structure**, **Pacing**, **Visuals** (from the stills), **Title and thumbnail** and **Audience**, each point about named scenes, never recomputing the checks.
- [x] Fix chips (FR-A30): Claude ends a point it can fix with a link to `#fix` ("[Add a second shot to scene 1](#fix)"); the dock renders it as a chip, and a click sends that label as the creator's message, so the matching tool runs (an edit at once with its Undo, paid work through its card).

Verification: VERIFIED by `tests/test_assistant.py` (2 more tests: a review before the render sends the findings exactly as the health check computes them and no stills; after a render, eight 320 x 180 JPEG stills, each after its caption "Still 1 of 8: 0:00, scene 1", none of them in what the dock is shown; with frames off in Settings, none; the system prompt's review order and fix chips; each still's scene from the timeline) and `webui/tests/assistant.test.mjs` (a `#fix` link is a button, not a link, and a click sends its label as the next message), and in headless Edge (walkthrough w22 against the fake Claude endpoint on a copy of a rendered video: "please review this video" ran `review_video` in 6 s: the fake Claude was sent the findings and eight stills of the render, each captioned with its time and scene ("Still 1 of 8: 0:11, scene 1"); the answer listed the checks with four fix chips, and clicking "Add a second shot to scene 3" sent exactly that as the next message; no console errors, nothing paid).

## TASK-071: Assistant: plans, a new project from the chat, the brief

"Make a video for kids about gravity, then put it in the editor" works from the chat: a new video with its brief, then the rest as one plan ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A32 to FR-A35).

- [x] `create_project` (FR-A33): modes topic (written and fact-checked, or with `auto` the whole preparation up to the review), script (the creator's own words, fact-checked) and animation (an empty edit, free, made at once). Writing is paid, so the creator sees a card first with the estimate from the new `POST /api/create-estimate` (the same costs as the Videos page's) and the brief; nothing is created before Confirm, which posts to the Videos page's own route. The script is a checkpoint: Claude is told to ask the creator to read it before anything else.
- [x] The brief (addition): who the video is for, its tone and style notes, checked (each at most 160 or 300 characters) and kept in the video's `project.json` by all three ways of creating a video. It reaches the writer and the fact-checker (their system prompts: "This video's brief: …"), the image prompts (the style notes), and the Assistant's system prompt for that video's threads; the video's header shows it under the topic.
- [x] The plan card (FR-A32): `plan` proposes up to eight jobs for one video, each with its estimate now and the total; **Confirm all** runs them in order, each through its button's route and waited for, with each step's state kept on the card (✓, ✗ with its error, – not run); **Step by step** has Claude call `run_action` for each in turn, so each paid one gets its own card; **Not now** declines. A step that writes the script (`rewrite`) must be the plan's last (a checkpoint), and publishing is never part of a plan.
- [x] A failed step stops the plan (FR-A35): the steps after it do not run, and Claude is told which step failed, to say what would fix it and to offer to run it again.
- [x] `import_to_editor` (FR-A34): the prepared scenes into the Editor as the Start screen does; an edit the video already has is replaced only after the creator says so (the old one stays in the Editor's History). A plan can end with it, and `open_page` then shows the edit.

Verification: VERIFIED by `tests/test_assistant.py` (5 more tests: a new video for kids is carded with its estimate and brief, nothing exists before Confirm, then the writer and the fact-checker get the brief and the Assistant's system prompt carries it, and an animation is made at once; a plan of narration, visuals and the Editor runs its three steps in order and leaves the edit in place, and a plan whose narration fails stops before the render; a plan with the script in the middle, one with an upload, an empty one and one with an unknown scene are refused, and step by step starts nothing; `import_to_editor` asks before replacing an edit; the brief's checks, the brief kept with your own script, and the estimates for each way of creating a video) and `webui/tests/assistant.test.mjs` (a plan card's steps, prices and total, Step by step posting its decision and starting nothing, and a plan that ran with each step's mark and the error that stopped it), and in headless Edge (walkthrough w23 against the fake Claude endpoint on copies: the brief under the video's title; a plan card of three steps with Step by step answered and nothing started; a new video's card for children with its estimate and brief, declined with Not now and no video created; the console clean besides the walkthrough's own check that no video was created).

## TASK-072: Assistant: context, chips, attachments and notes

The dock knows what the creator is looking at, offers the page's usual questions, takes a picture, and keeps notes ([ASSISTANT_PRD.md](ASSISTANT_PRD.md) FR-A9, FR-A36 to FR-A38). With it, the Assistant's first release (TASK-066 to TASK-072) is complete.

- [x] The context object (FR-A9): each message carries the page, the tab, the selected scene, and in the Editor the selected clip (its id, name and track) and the playhead, with the unsaved-work flags. The context line names them ("clip “Chibi walk” selected · playhead 0:12") and is brought up to date when the pointer or focus comes to the dock; the note after the message tells Claude, and its instructions say "this scene", "this clip", "here" and "now" mean those.
- [x] Quick-action chips (FR-A36) above the input: the Videos page ("What should I make next?", "Which videos need attention?"), a video's tabs ("Review this video", "What is left before upload?", "Fix the health findings"), the Editor ("Describe this edit", "What is at the playhead?"). A chip sends its words; none show while an answer is coming, a card waits or Notes is open. `ASSISTANT_CHIPS` in Settings → Assistant switches them off.
- [x] Pictures (FR-A37): a PNG, JPG or WebP picture dropped or pasted into the dock, or chosen with 📎 (up to four, 10 MB each), waits in a tray with its ✕ and goes with the next message, or alone. The original is kept with the thread (`assistant/files/`, removed with the thread) and shown in the creator's message; Claude is sent a copy at most 1024 px a side, as JPEG on white, after a note naming it. `save_attachment` keeps it as a scene's visual (through the Visuals tab's upload route) or in the Editor's media (through the Editor's, with an Undo), its provenance reading "Your file via the Assistant"; the page showing it reloads.
- [x] Notes (FR-A38): `remember` adds a line to the video's `assistant/notes.md` (or, in a general thread, the general one), which every later turn's system prompt carries (the general notes in every thread); **Notes** in the dock's header shows them, editable and saved there (4,000 characters at most).
- [x] A narrow dock gives the thread menu a row of its own, so the thread's title can be read.

Verification: VERIFIED by `tests/test_assistant.py` (3 more tests: the context note names the Editor's clip and playhead, odd values are left out, and the chips' setting is in Settings and the status; a transparent 1600 x 900 picture is sent to Claude as a 1024 x 576 JPEG on white after its note, kept as sent, used for scene 2 and added to the Editor's media with that provenance, the Editor's change undone, a picture alone is a message, a file that is not a picture, a broken one and five at once refused, and a deleted thread taking its pictures; `remember` for a video and for all videos, both in the system prompt, the notes edited, capped and emptied through their route) and `webui/tests/assistant.test.mjs` (3 more tests: the chips of the Videos page, a video and the Editor, a chip sending its words, none while answering or when switched off, the context line with the clip and the playhead; pictures dropped and pasted, the wrong kind and a too large one refused, one removed from the tray, the rest sent with the message and shown from the server afterwards; Notes opened, edited and saved), and in headless Edge (walkthrough w24 against the fake Claude endpoint on a copy: on the Editor page, the context line names the selected clip and the playhead and the Editor's two chips show; a picture dropped onto the dock waits in the tray, goes with the message, shows in it from the server, and lands in the Editor's bin with an Undo; "remember" adds a note that Notes shows; the console and requests clean).
