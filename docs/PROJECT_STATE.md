# Project State

**Project:** MyVideoGen · **Type:** BROWNFIELD · **Mode:** EXTEND · **Phase:** TESTING

**Milestone:** PRD creator-workflow priorities (P0, then P1), the roadmap's module split and cost tracking, then shaping each scene — see [BACKLOG.md](BACKLOG.md). TASK-001 to TASK-007 and TASK-009 to TASK-027 are DONE; TASK-008 is DEFERRED. **Next milestone:** the Editor ([EDITOR_PRD.md](EDITOR_PRD.md), [EDITOR_PLAN.md](EDITOR_PLAN.md)): TASK-028 to TASK-041 are the first release, TASK-042 to TASK-046 later. Milestone 1 (TASK-028 to TASK-036) is DONE; the decisions were taken on 2026-12-02 (numpy, `library/`, Geist, every addition kept). Milestone 2 is under way: TASK-037 (the shared library), TASK-038 (styles and generation from the editor) and TASK-039 (a render saved as a reusable clip) are DONE; next TASK-040 (the publish screen and uploading an export), then TASK-041.

**Last completed:** TASK-016 to TASK-024 (Automatic visuals that fill each scene, pauses and a fading ending, animating any picture with a choice of motions, reusing AI visuals across videos, silent scenes, Claude's transitions and motion, the Visuals card's main view and strip, Claude's silent scenes, trimming clips) and TASK-027 (prepare the whole video with Claude); then TASK-028 to TASK-036 (the Editor's milestone 1: the document, the compositor spike at 30 s of 1080p in under a minute, the sound mix, the import of prepared scenes, the interface with its Inspector, the painted preview with sound, captions, the export job and dialog) and TASK-037 (the shared library: a character saved from one video's edit with its thumbnail and provenance, added to another video as its own copy, removed without touching the videos that use it) and TASK-038 (stills, clips and animated pictures generated from the editor in a style, estimated first, kept as takes to tick and insert) and TASK-039 (a finished export saved to the library as a rendered clip with its credits, added to another video as its picture and its sound) · **Suite:** 251 passed (2026-12-02)

**Verification:** server behaviour is covered by automated tests with faked paid services and real FFmpeg renders. The browser changes of TASK-001 to TASK-007 were syntax-checked only: no session exercised them in a browser, and the YouTube channel lookup has not run against the real API.

## Working agreements

- One commit per finished task (one per module for the split) on `improvements`, after its tests pass; nothing is pushed.
- Tests run in WSL: `.venv/bin/python -m pytest` with FFmpeg 7 on PATH. Paid services are faked; none are called for real.
- Pipeline code lives in `videogen/`; modules reach each other as `module.name`. `pipeline.<name>` still works for every name and is what `webui.py` and the tests use.

## Blockers

- None

## Open questions

- From the PRD: YouTube API compliance audit timing; first-run time and cost targets after a baseline.
- Claude estimates now use the average of recorded calls; the per-call guesses in `CLAUDE_COST` (`webui.py`) apply only until a kind of call has been recorded with the model in use.
- Claude list prices are kept by hand in `CLAUDE_PRICES` (`videogen/claude.py`); update them when Anthropic changes prices or a new model is used.

## Next recommended action

Restart the web UI and open the **Editor** tab on a prepared video (and **New animation** on the Videos page): the Start screen, Use prepared scenes, dragging and trimming clips, the Inspector's sliders and presets, the keys, the revision label, Revisions…, Import media with a PNG and a sound. None of it has been seen in a browser; note what is off for the next session (the sessions test the module in Node on a stand-in DOM only). Press Play: the sound plays through Web Audio and clips play along. Then **Export**, watch the progress, play the file in the dialog and compare it with the preview (the plan's agreement check). Select a character, press **Save to library** in the Inspector, then open the bin's **Library** tab (and in a second video, add it from there with **+**); the library folder is `library/` beside `projects/`. Press **Generate with AI** in the bin to see the dialog and its estimate (confirming spends real money on fal.ai; none of this was called for real). On a finished export, press **Save as reusable clip**; the Library tab then lists the render and **+** adds it at the playhead with its sound on Sound effects. Publishing arrives with TASK-040. Separately, walk through the web interface on a real project: a failure and retry, the build preview, the estimate confirmations, the Visuals tab filters, the upload panel's channel name, and the "Spent so far" panel after a paid job. On the Visuals tab, try the new per-scene controls (Visuals, Transition in, Music from here) and listen to a render with a music cue. Set `ELEVENLABS_COST_PER_1K` in Settings to include narration in the totals. Then try AI visuals for real (none of this was called against fal.ai or Claude): set the image model to `fal-ai/flux-2-pro` and its price to 0.045 in Settings if `.env` still names `fal-ai/flux/dev`, set one or two scenes to AI-generated, fetch, and judge the pictures; then animate one. Re-render a video to hear the new pauses and see the ending (every scene re-renders once, since each scene's length changes); if a scene's clip loops, its Visuals card now says so, and Automatic fills it at the next fetch. In Settings, "Automatic visuals: the longest one picture stays on screen" is "No limit" in this `.env`; 8 or 10 s gives long scenes of pictures more than one. Try **Animate…** on a stock photo (and its motion choices), **All my videos** in the AI picker, a silent scene (⏸ on the Script tab), the Visuals card's thumbnail strip, and **Trim…** on a clip. For an existing script, **Suggest transitions and motion** on the Script tab fills them in (none of these Claude or fal.ai calls has been made for real). Candidate next items: a per-scene pause; Claude suggesting silent scenes after big moments; let Claude look at two or three generated options per scene and pick, like it already does for stock results.

Last updated: 2026-12-02
