"""One action builds the preview (voiceover, missing visuals, render), reports its step and resumes after a failure."""
from __future__ import annotations

import os

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, project, run_job


@needs_ffmpeg
def test_one_build_goes_from_the_script_to_a_rendered_video(client, fakes):
    slug, P = new_project(client)
    estimate = client.post(f"/api/projects/{slug}/estimate", json={"action": "build"}, headers=H).get_json()
    assert estimate["elevenlabs_chars"] > 0, "the build's estimate includes the narration"
    j = run_job(client, slug, action="build")
    assert [line.split("] ", 1)[1] for line in j["lines"] if "Step " in line] == [
        "Step 1 of 3: Voiceover", "Step 2 of 3: Visuals", "Step 3 of 3: Render"]
    assert j["stage"] == {"name": "Render", "step": 3, "of": 3}
    p = project(client, slug)
    assert p["approved"] and p["video"] == "ready" and p["step"] == "upload" and len(fakes.tts_calls) == 4
    assert wu.job_history(slug)[-1]["stage"]["name"] == "Render"


@needs_ffmpeg
def test_a_failed_build_resumes_from_the_step_that_failed(client, fakes, monkeypatch):
    slug, P = new_project(client)
    failing = {"on": True}
    real = pl.gather_visuals

    def flaky(*a, **kw):
        if failing["on"]:
            raise RuntimeError("No visual found for scene: query 1")
        return real(*a, **kw)

    monkeypatch.setattr(pl, "gather_visuals", flaky)
    run_job(client, slug, want="failed", action="build")
    f = project(client, slug)["failure"]
    assert (f["stage"], f["tab"], f["retry"]) == ("Visuals", "visuals", {"action": "build"})
    assert f["label"] == "Build the preview (step 2 of 3)" and len(fakes.tts_calls) == 4

    failing["on"] = False
    run_job(client, slug, action="build")
    p = project(client, slug)
    assert p["failure"] is None and p["video"] == "ready"
    assert len(fakes.tts_calls) == 4, "the narration from the failed build was reused"


@needs_ffmpeg
def test_a_build_needs_elevenlabs_only_while_narration_is_missing(client, fakes):
    slug, P = new_project(client)
    key = os.environ["ELEVENLABS_API_KEY"]
    os.environ["ELEVENLABS_API_KEY"] = ""
    pl.configure()
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "build"}, headers=H)
    assert r.status_code == 409 and "ELEVENLABS_API_KEY" in r.get_json()["error"]

    os.environ["ELEVENLABS_API_KEY"] = key
    pl.configure()
    run_job(client, slug, action="voiceover")
    os.environ["ELEVENLABS_API_KEY"] = ""
    pl.configure()
    assert project(client, slug)["setup"]["build"] == [], "with the narration done, a build only fetches and renders"
