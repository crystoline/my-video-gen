# Project State

**Project:** MyVideoGen · **Type:** BROWNFIELD · **Mode:** EXTEND · **Phase:** TESTING

**Milestone:** PRD creator-workflow priorities (P0, then P1), then the roadmap's module split — see [BACKLOG.md](BACKLOG.md). TASK-001 to TASK-007 and TASK-009 are DONE; TASK-008 is DEFERRED.

**Last completed:** TASK-009 (split `pipeline.py` into the `videogen` package) · **Suite:** 135 passed (2026-11-24)

**Verification:** server behaviour is covered by automated tests with faked paid services and real FFmpeg renders. The browser changes of TASK-001 to TASK-007 were syntax-checked only: no session exercised them in a browser, and the YouTube channel lookup has not run against the real API.

## Working agreements

- One commit per finished task (one per module for the split) on `improvements`, after its tests pass; nothing is pushed.
- Tests run in WSL: `.venv/bin/python -m pytest` with FFmpeg 7 on PATH. Paid services are faked; none are called for real.
- Pipeline code lives in `videogen/`; modules reach each other as `module.name`. `pipeline.<name>` still works for every name and is what `webui.py` and the tests use.

## Blockers

- None

## Open questions

- From the PRD: YouTube API compliance audit timing; first-run time and cost targets after a baseline.
- Claude cost figures in estimates are rough per-call guesses (`CLAUDE_COST` in `webui.py`); tune them once real usage is measured.

## Next recommended action

Walk through the web interface on a real project: a failure and retry, the build preview, the estimate confirmations, the Visuals tab filters and the upload panel's channel name. Then the next roadmap item: total cost per video (Claude, ElevenLabs, fal.ai), recorded where each paid call is made.

Last updated: 2026-11-24
