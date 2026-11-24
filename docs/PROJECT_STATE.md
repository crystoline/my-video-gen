# Project State

**Project:** MyVideoGen · **Type:** BROWNFIELD · **Mode:** EXTEND · **Phase:** IMPLEMENTING

**Milestone:** PRD creator-workflow priorities (P0, then P1) — see [BACKLOG.md](BACKLOG.md)

**Current task:** TASK-007 · **Last completed:** TASK-006 (build job VERIFIED; browser not exercised) · **Suite:** 128 passed

## Working agreements

- One commit per finished task on `improvements`, after its tests pass; nothing is pushed.
- Tests run in WSL: `.venv/bin/python -m pytest` with FFmpeg 7 on PATH. Paid services are faked; none are called for real.

## Blockers

- None

## Open questions

- From the PRD: YouTube API compliance audit timing; first-run time and cost targets after a baseline.

## Next recommended action

Implement TASK-007 (visual provenance: provider, licence and how each shot was chosen).

Last updated: 2026-11-24
