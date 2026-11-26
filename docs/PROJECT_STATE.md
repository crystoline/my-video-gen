# Project State

**Project:** MyVideoGen · **Type:** BROWNFIELD · **Mode:** EXTEND · **Phase:** TESTING

**Milestone:** PRD creator-workflow priorities (P0, then P1), the roadmap's module split and cost tracking, then shaping each scene — see [BACKLOG.md](BACKLOG.md). TASK-001 to TASK-007 and TASK-009 to TASK-015 are DONE; TASK-008 is DEFERRED.

**Last completed:** TASK-014 and TASK-015 (fal.ai inputs per model, animating stills, Claude-written image prompts) · **Suite:** 166 passed (2026-11-26)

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

Walk through the web interface on a real project: a failure and retry, the build preview, the estimate confirmations, the Visuals tab filters, the upload panel's channel name, and the "Spent so far" panel after a paid job. On the Visuals tab, try the new per-scene controls (Visuals, Transition in, Music from here) and listen to a render with a music cue. Set `ELEVENLABS_COST_PER_1K` in Settings to include narration in the totals. Then try AI visuals for real (none of this was called against fal.ai or Claude): set the image model to `fal-ai/flux-2-pro` and its price to 0.045 in Settings if `.env` still names `fal-ai/flux/dev`, set one or two scenes to AI-generated, fetch, and judge the pictures; then animate one. Candidate next item: let Claude look at two or three generated options per scene and pick, like it already does for stock results.

Last updated: 2026-11-26
