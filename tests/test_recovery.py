"""Failed and interrupted jobs are kept in the project's jobs.json, explained, and offered again after a restart."""
from __future__ import annotations

import time

import pipeline as pl
import webui as wu
from helpers import H, new_project, project, run_job


def history_entry(job_id, action, status, retry=None, **extra):
    now = time.time()
    return dict({"id": job_id, "action": action, "label": action, "status": status, "error": None,
                 "created": now, "started": now, "finished": now if status in ("done", "failed") else None,
                 "retry": retry}, **extra)


def test_a_failed_stage_survives_a_restart_and_clears_when_it_succeeds(client, fakes, monkeypatch):
    slug, P = new_project(client)
    assert [(e["action"], e["status"]) for e in wu.job_history(slug)] == [("create", "done")]
    failing = {"on": True}
    real = pl.gather_visuals

    def flaky(*a, **kw):
        if failing["on"]:
            raise RuntimeError("No visual found for scene: query 0")
        return real(*a, **kw)

    monkeypatch.setattr(pl, "gather_visuals", flaky)
    j = run_job(client, slug, want="failed", action="visuals")
    f = project(client, slug)["failure"]
    assert (f["id"], f["stage"], f["tab"], f["status"]) == (j["id"], "Visuals", "visuals", "failed")
    assert "search words" in f["hint"] and f["error"].startswith("No visual found")
    assert f["retry"] == {"action": "visuals"} and f["retry_confirm"] is None

    wu.JOBS.pop(j["id"])   # the web UI restarted: only the project files remember the job
    card = next(c for c in client.get("/api/projects").get_json() if c["slug"] == slug)
    assert card["failure"]["id"] == j["id"] and card["failure"]["status"] == "failed"

    failing["on"] = False
    run_job(client, slug, action="visuals")
    assert project(client, slug)["failure"] is None


def test_a_job_cut_off_by_a_restart_is_interrupted_and_can_be_dismissed(client, fakes):
    slug, P = new_project(client)
    pl.save_json(P / "jobs.json", wu.job_history(slug) + [
        history_entry("gone123", "render", "running", {"action": "render"})])
    f = project(client, slug)["failure"]
    assert (f["status"], f["stage"], f["retry"]) == ("interrupted", "Render", {"action": "render"})
    assert "stopped" in f["hint"] and "stopped" in f["error"]
    assert client.post(f"/api/projects/{slug}/failure/dismiss", json={"id": "nope"}, headers=H).status_code == 404
    r = client.post(f"/api/projects/{slug}/failure/dismiss", json={"id": "gone123"}, headers=H)
    assert r.status_code == 200 and r.get_json()["failure"] is None
    assert wu.job_history(slug)[-1]["dismissed"] is True


def test_only_a_matching_success_settles_a_failure(client, fakes):
    slug, P = new_project(client)
    base = wu.job_history(slug)

    def failure_after(*entries):
        pl.save_json(P / "jobs.json", base + list(entries))
        return project(client, slug)["failure"]

    failed_scene_1 = history_entry("f1", "find_visual", "failed", {"action": "find_visual", "scene": 1},
                                   error="ElevenLabs error 401: bad key")
    assert failure_after(failed_scene_1)["retry"] == {"action": "find_visual", "scene": 1}
    other_scene = history_entry("d2", "find_visual", "done", {"action": "find_visual", "scene": 2})
    assert failure_after(failed_scene_1, other_scene)["id"] == "f1", "another scene's success settles nothing"
    picked = history_entry("d3", "pick_visual", "done", {"action": "pick_visual", "scene": 1})
    assert failure_after(failed_scene_1, picked) is None, "picking a visual for that scene settles it"
    render_failed = history_entry("f4", "visuals", "failed", {"action": "visuals"})
    rendered = history_entry("d5", "render", "done", {"action": "render"})
    assert failure_after(render_failed, rendered) is None, "a render fetches missing visuals too"

    upload = failure_after(history_entry("f6", "upload", "failed", {"action": "upload", "privacy": "private"},
                                         error="quotaExceeded"))
    assert "YouTube Studio" in upload["retry_confirm"] and "quota" in upload["hint"]
    revoice = failure_after(history_entry("f7", "revoice", "failed", {"action": "revoice", "scene": 0},
                                          error="ElevenLabs error 401: invalid api key"))
    assert "ELEVENLABS_API_KEY" in revoice["hint"] and revoice["retry_confirm"] is None, \
        "paid retries are confirmed with an estimate when the job starts"
    assert failure_after(history_entry("f8", "create", "failed", error="boom")) is None, \
        "a failed script write is settled once the project has a script"


def test_hints_name_the_fix_for_common_errors():
    hint = wu.failure_hint
    assert "ANTHROPIC_API_KEY" in hint("create", "Error code: 401 - {'error': {'type': 'authentication_error'}}", "failed")
    assert "FFmpeg" in hint("render", "[Errno 2] No such file or directory: 'ffmpeg'", "failed")
    assert "--login" in hint("upload", "YouTube login is missing or expired. Sign in again with: python pipeline.py --login", "failed")
    assert "network" in hint("visuals", "HTTPSConnectionPool: Max retries exceeded with url", "failed")
    assert "Log tab" in hint("render", "something unexpected", "failed")
