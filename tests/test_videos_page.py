"""The Videos page's filters (TASK-147): the page's own logic in webui/videos.js, run in Node, and the list of videos
giving each one what the filters go by (its kind, channel, stage, audience and language) for a video made from a
script and for one that is only an edit."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import pipeline as pl
from helpers import H, new_project
from test_editor import animation

ROOT = Path(pl.__file__).resolve().parent
KIDS = {"id": "new-1", "name": "Fav Science Kids", "about": "science for children", "voice": "Warm and simple.",
        "accuracy": "Prefer textbooks.", "visuals": "Prefer cartoons.", "category": "27", "language": "en",
        "voice_id": "", "music": "none", "minutes": 3, "age": "4-7"}


@pytest.fixture
def two_channels():
    pl.channels_path().unlink(missing_ok=True)
    pl.save_channels({"default": "science", "channels": [dict(pl.DEFAULT_CHANNEL), pl.clean_channel(dict(KIDS, id=None))]})
    yield pl.load_channels()["channels"][1]["id"]
    pl.channels_path().unlink(missing_ok=True)


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_page_s_filters_pass_their_own_tests_in_node():
    r = subprocess.run(["node", "--test", str(ROOT / "webui" / "tests" / "videos.test.mjs")], capture_output=True, text=True,
                       cwd=ROOT, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_filters_module_is_served_to_the_page(client):
    r = client.get("/static/videos.js")
    assert r.status_code == 200 and "javascript" in r.headers["Content-Type"]
    assert "export function filterVideos" in r.get_data(as_text=True)
    page = client.get("/static/app.js").get_data(as_text=True)
    assert 'import("/static/videos.js")' in page and 'id: "video-filters"' in page


def test_the_list_of_videos_gives_each_what_the_filters_go_by(client, fakes, two_channels):
    scripted, _ = new_project(client, "Filters: a video from a script")
    r = client.post("/api/projects", json={"kind": "animation", "title": "Filters: an animation for children", "canvas": "16:9",
                                           "channel": two_channels}, headers=H)
    assert r.status_code == 200, r.get_json()
    drawn = r.get_json()["slug"]
    listed = {p["slug"]: p for p in client.get("/api/projects").get_json()}
    a, b = listed[scripted], listed[drawn]
    assert (a["kind"], a["channel"], a["step"], a["age"], a["language"]) == (
        "video", {"id": "science", "name": pl.DEFAULT_CHANNEL["name"]}, "review", "18+", "en")
    assert (b["kind"], b["channel"], b["step"], b["age"], b["language"]) == (
        "animation", {"id": two_channels, "name": "Fav Science Kids"}, "edit", "4-7", "en")
    assert a["title"] and a["topic"] == "Filters: a video from a script" and b["title"] == "Filters: an animation for children"
    assert a["job"] is None and a["failure"] is None and b["job"] is None and b["failure"] is None


def test_an_animation_started_before_is_still_listed_with_its_kind(client):
    slug, _ = animation(client, "Filters: a second animation")
    listed = {p["slug"]: p for p in client.get("/api/projects").get_json()}
    assert listed[slug]["kind"] == "animation" and listed[slug]["step"] == "edit"
