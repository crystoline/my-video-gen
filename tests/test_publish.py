"""Before uploading, the creator sees which YouTube channel the sign-in belongs to and whether AI use is disclosed."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import pipeline as pl
import webui as wu
from helpers import new_project, project

CHANNEL = {"id": "UC1", "title": "My Science Channel", "url": "https://www.youtube.com/channel/UC1"}


@pytest.fixture()
def youtube_files():
    """No YouTube setup to begin with; whatever a test creates is removed afterwards."""
    files = (pl.YT_CLIENT_SECRETS, pl.YT_TOKEN)
    for f in files:
        f.unlink(missing_ok=True)
    wu._channel_cache.update(at=0.0, token=None, data=None)
    yield
    for f in files:
        f.unlink(missing_ok=True)
    wu._channel_cache.update(at=0.0, token=None, data=None)


def test_the_upload_channel_is_looked_up_once_and_a_missing_sign_in_is_explained(client, youtube_files, monkeypatch):
    channel = lambda: client.get("/api/youtube/channel").get_json()
    assert channel()["status"] == "missing"
    pl.YT_CLIENT_SECRETS.write_text("{}", encoding="utf-8")
    assert channel()["status"] == "signed_out" and "--login" in channel()["message"]

    pl.YT_TOKEN.write_text("{}", encoding="utf-8")
    calls = []
    monkeypatch.setattr(pl, "youtube_channel", lambda: calls.append(1) or dict(CHANNEL))
    assert channel() == dict(CHANNEL, status="ok")
    assert channel()["title"] == "My Science Channel" and len(calls) == 1, "answered from the cache"

    def expired():
        raise RuntimeError("YouTube login is missing or expired. Sign in again with: python pipeline.py --login")
    monkeypatch.setattr(pl, "youtube_channel", expired)
    r = client.get("/api/youtube/channel?refresh=1").get_json()
    assert r["status"] == "expired" and "--login" in r["message"]
    monkeypatch.setattr(pl, "youtube_channel", lambda: (_ for _ in ()).throw(ConnectionError("no network")))
    assert client.get("/api/youtube/channel?refresh=1").get_json() == {"status": "error", "message": "no network"}


def test_the_channel_comes_from_the_signed_in_account(monkeypatch):
    answers = [{"items": [{"id": "UC9", "snippet": {"title": "Space Daily"}}]}, {"items": []}]
    seen = []

    def fake_youtube(interactive):
        seen.append(interactive)
        request = SimpleNamespace(execute=lambda: answers.pop(0))
        return SimpleNamespace(channels=lambda: SimpleNamespace(list=lambda **kw: request))

    monkeypatch.setattr(pl, "get_youtube", fake_youtube)
    assert pl.youtube_channel() == {"id": "UC9", "title": "Space Daily", "url": "https://www.youtube.com/channel/UC9"}
    with pytest.raises(RuntimeError, match="no YouTube channel"):
        pl.youtube_channel()
    assert seen == [False, False], "looking up the channel never opens a browser"


def test_a_video_with_ai_visuals_is_flagged_for_disclosure(client, fakes):
    slug, P = new_project(client)
    assert project(client, slug)["uses_ai"] is False
    pl.save_json(P / "assets.json", [{"kind": "image", "id": "ai:1", "source": "ai", "credit": "", "url": "",
                                      "path": str(P / "ai" / "x.png")}])
    assert project(client, slug)["uses_ai"] is True
    assert pl.upload_status(SimpleNamespace(synthetic=False, privacy="private", publish_at=None),
                            pl.load_manifest(P))["containsSyntheticMedia"] is True
