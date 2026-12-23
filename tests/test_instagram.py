"""Posting a finished export to Instagram as a Reel from the Editor's Publish screen, with Meta's Graph API faked
(TASK-045): the account check that stands in for verifying eligibility, the two ways the video reaches Meta, Meta's
processing of the container, the record beside the export, an answer that never came and its settling, the set-up
checks, and the settings. Nothing is called for real."""
from __future__ import annotations

import pytest

import pipeline as pl
import webui as wu
from helpers import H, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai: its storage takes the video in link mode)
from test_editor_ui import animation
from videogen.instagram import ig_call as real_ig_call   # bound before the fixture replaces it

CONTAINER, MEDIA = "18000000000000001", "17900000000000001"
PERMALINK = "https://www.instagram.com/reel/ABC123/"


class FakeGraph:
    """Meta's Graph API as post_reel and ig_account use it: the account, the posting limit, the container (a
    resumable session or a link), the upload host, the container's status, media_publish and the permalink."""

    def __init__(self):
        self.calls: list = []            # (method, url, params, data, headers)
        self.statuses = ["IN_PROGRESS", "FINISHED"]
        self.publish_error = None        # an exception media_publish raises
        self.container_error = None      # an exception the container's creation raises
        self.token_valid = True
        self.uploaded = 0                # bytes taken by the upload host
        self.quota = {"quota_usage": 3, "config": {"quota_total": 100, "quota_duration": 86400}}

    def __call__(self, method, url, *, params=None, data=None, headers=None, timeout=60):
        self.calls.append((method, url, params, dict(data) if isinstance(data, dict) else data, headers))
        if not self.token_valid:
            raise RuntimeError("Instagram refused the request: Error validating access token: Session has expired (code 190, 463)")
        if "rupload.facebook.com" in url:
            self.uploaded = len(data.read())
            return {"success": True, "message": "Upload successful."}
        if url.endswith("/content_publishing_limit"):
            return {"data": [self.quota]}
        if url.endswith("/media_publish"):
            if self.publish_error:
                raise self.publish_error
            return {"id": MEDIA}
        if url.endswith("/media"):
            if self.container_error:
                raise self.container_error
            out = {"id": CONTAINER}
            if (data or {}).get("upload_type") == "resumable":
                out["uri"] = f"https://rupload.facebook.com/ig-api-upload/{pl.INSTAGRAM_API_VERSION}/{CONTAINER}"
            return out
        fields = (params or {}).get("fields", "")
        if fields == "status_code,status":
            code = self.statuses.pop(0) if self.statuses else "FINISHED"
            return {"status_code": code, "status": f"{code}: the container", "id": CONTAINER}
        if fields == "permalink":
            return {"permalink": PERMALINK, "id": MEDIA}
        if fields == "id,username,name":
            return {"id": "1784", "username": "redplanet", "name": "Red Planet"}
        raise AssertionError(f"unexpected {method} {url} {params}")

    def urls(self) -> list[str]:
        return [c[1] for c in self.calls]


@pytest.fixture()
def graph(monkeypatch):
    """Instagram set up with Instagram Login (the default) and a fake Graph API; the account cache starts empty."""
    monkeypatch.setattr(pl, "INSTAGRAM_ACCESS_TOKEN", "IGQ-test-token")
    monkeypatch.setattr(pl, "INSTAGRAM_USER_ID", "1784")
    monkeypatch.setattr(pl, "INSTAGRAM_API", "instagram")
    monkeypatch.setattr(pl, "INSTAGRAM_UPLOAD", "auto")
    monkeypatch.setattr(pl, "INSTAGRAM_API_VERSION", "v27.0")
    monkeypatch.setattr(pl.time, "sleep", lambda s: None)
    fake = FakeGraph()
    monkeypatch.setattr(pl, "ig_call", fake)
    wu._account_cache.update(at=0.0, key=None, data=None)
    yield fake
    wu._account_cache.update(at=0.0, key=None, data=None)


def finished_export(p, layout="9:16", frames=600, size=4096, uses_ai=False, rev=None) -> dict:
    """A finished export with a stand-in video file (no FFmpeg needed: nothing probes the file)."""
    doc = pl.load_document(p)
    if rev is not None:
        doc = dict(doc, rev=rev)
    record = pl.new_export(p, doc, layout, 0, frames, False)
    record.update(status="done", finished=record["started"], uses_ai=uses_ai)
    pl.save_export(p, record)
    (pl.export_dir(p, record["id"]) / "video.mp4").write_bytes(b"\0" * size)
    return record


def test_the_account_check_names_the_account_and_its_quota_and_explains_a_bad_token(client, graph, monkeypatch):
    account = lambda q="": client.get(f"/api/instagram/account{q}").get_json()   # noqa: E731
    monkeypatch.setattr(pl, "INSTAGRAM_ACCESS_TOKEN", "")
    assert account()["status"] == "missing" and "INSTAGRAM_ACCESS_TOKEN" in account()["message"]
    assert client.get("/api/status").get_json()["keys"]["instagram"] is False
    monkeypatch.setattr(pl, "INSTAGRAM_ACCESS_TOKEN", "IGQ-test-token")
    assert client.get("/api/status").get_json()["keys"]["instagram"] is True
    assert account() == {"status": "ok", "id": "1784", "username": "redplanet", "name": "Red Planet", "quota_usage": 3,
                         "quota_total": 100, "api": "instagram", "upload": "link"}
    method, url, params, _, _ = graph.calls[0]
    assert (method, url, params) == ("GET", "https://graph.instagram.com/v27.0/1784", {"fields": "id,username,name"})
    assert graph.urls()[1] == "https://graph.instagram.com/v27.0/1784/content_publishing_limit"
    assert account()["username"] == "redplanet" and len(graph.calls) == 2, "answered from the cache"
    assert len(graph.calls) == 2 and account("?refresh=1")["status"] == "ok" and len(graph.calls) == 4, "refresh asks Meta again"
    # Facebook Login for Business: graph.facebook.com, and the video uploaded from this computer by default
    monkeypatch.setattr(pl, "INSTAGRAM_API", "facebook")
    a = account()
    assert a["api"] == "facebook" and a["upload"] == "resumable", "a changed login is looked up afresh"
    assert graph.urls()[-2].startswith("https://graph.facebook.com/v27.0/1784")
    # An invalid or expired token: the message, how to fix it, and the Editor's set-up note while the check is recent
    graph.token_valid = False
    a = account("?refresh=1")
    assert a["status"] == "invalid" and "code 190" in a["message"] and "60 days" in a["message"]
    slug, _ = animation(client, "Reel account")
    setup = client.get(f"/api/projects/{slug}/editor").get_json()["setup"]
    assert setup["instagram"] == [a["message"]]
    assert client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_instagram", "export": "x"}).status_code == 409
    graph.token_valid = True
    assert account("?refresh=1")["status"] == "ok"
    assert client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["instagram"] == []


def test_a_reel_goes_through_a_link_on_fal_ai_and_its_record_says_where(client, graph, fal):
    slug, p = animation(client, "Reel Mars")
    e = finished_export(p, "9:16", 600)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    one = client.get(url).get_json()
    assert one["instagram"] is None
    assert one["reel"] == {"caption": "Reel Mars", "ai_locked": False, "upload": "link", "api": "instagram",
                           "format": "Reel · 9:16", "problems": []}, "the caption is the export's post text"
    # Refused before anything is sent: an unknown export, too many hashtags
    post = lambda **b: client.post(jobs, headers=H, json={"action": "editor_instagram", **b})   # noqa: E731
    assert post(export="nope").status_code == 400
    r = post(export=e["id"], caption=" ".join(f"#tag{i}" for i in range(31)))
    assert r.status_code == 400 and "30 hashtags" in r.get_json()["error"]
    assert graph.calls == [] and fal.calls["uploads"] == []
    # The post: the video on fal.ai's storage, the container from its link, Meta's processing, media_publish, the link
    j = run_job(client, slug, action="editor_instagram", export=e["id"], caption="  Mars, up close  #mars #space ",
                share_to_feed=False, ai=True, account="redplanet")
    assert j["label"] == f"Post {e['name']} to Instagram"
    assert j["stage"] == {"name": "Publishing the Reel", "step": 0, "of": 0}
    (up_url, up_headers, data, _), = fal.calls["uploads"]
    assert up_url.endswith("/files/upload") and up_headers["Content-Type"] == "video/mp4"
    assert up_headers["X-Fal-File-Name"] == f"{slug}-{e['id']}.mp4" and len(data) == 4096
    methods = [(c[0], c[1].rsplit("/", 1)[-1]) for c in graph.calls]
    assert methods == [("POST", "media"), ("GET", CONTAINER), ("GET", CONTAINER), ("POST", "media_publish"), ("GET", MEDIA)]
    assert graph.calls[0][1] == "https://graph.instagram.com/v27.0/1784/media"
    assert graph.calls[0][3] == {"media_type": "REELS", "caption": "Mars, up close  #mars #space", "is_ai_generated": "true",
                                 "share_to_feed": "false", "video_url": "https://v3.fal.media/files/uploaded1.jpg"}
    assert graph.calls[1][2] == {"fields": "status_code,status"}
    assert graph.calls[3][3] == {"creation_id": CONTAINER} and graph.calls[4][2] == {"fields": "permalink"}
    rec = pl.load_reel(p, e["id"])
    assert rec["status"] == "posted" and rec["container"] == CONTAINER and rec["media_id"] == MEDIA and rec["url"] == PERMALINK
    assert rec["caption"] == "Mars, up close  #mars #space" and rec["share_to_feed"] is False and rec["ai"] is True
    assert rec["account"] == "redplanet" and rec["api"] == "instagram" and rec["upload"] == "link"
    assert rec["link"] == "https://v3.fal.media/files/uploaded1.jpg" and rec["error"] is None
    assert rec["started"] and rec["finished"] and rec["posted_at"] and rec["rev"] == e["rev"]
    assert client.get(url).get_json()["instagram"]["status"] == "posted"
    assert client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]["instagram"]["url"] == PERMALINK
    r = post(export=e["id"])
    assert r.status_code == 409 and "already" in r.get_json()["error"]
    assert not (p / "costs.json").exists(), "posting costs nothing, so nothing is recorded"
    # An export that uses AI media is labelled whatever the request says; the default caption and feed setting apply
    e2 = finished_export(p, "9:16", 600, uses_ai=True, rev=7)
    assert client.get(f"/api/projects/{slug}/editor/exports/{e2['id']}").get_json()["reel"]["ai_locked"] is True
    run_job(client, slug, action="editor_instagram", export=e2["id"], ai=False)
    sent = graph.calls[-4][3]   # the container (then one status, media_publish and the permalink)
    assert sent["is_ai_generated"] == "true" and sent["share_to_feed"] == "true" and sent["caption"] == "Reel Mars"
    assert pl.load_reel(p, e2["id"])["ai"] is True


def test_a_reel_is_uploaded_from_this_computer_with_facebook_login(client, graph, fal, monkeypatch):
    monkeypatch.setattr(pl, "INSTAGRAM_API", "facebook")
    assert pl.ig_upload_mode() == "resumable"
    slug, p = animation(client, "Reel resumable")
    e = finished_export(p, "16:9", 450, size=10_000)
    one = client.get(f"/api/projects/{slug}/editor/exports/{e['id']}").get_json()
    assert one["reel"]["upload"] == "resumable" and one["reel"]["format"].startswith("Reel · 16:9")
    j = run_job(client, slug, action="editor_instagram", export=e["id"], caption="From the desk")
    assert fal.calls["uploads"] == [], "nothing goes through fal.ai"
    made, upload = graph.calls[0], graph.calls[1]
    assert made[1] == "https://graph.facebook.com/v27.0/1784/media"
    assert made[3] == {"media_type": "REELS", "caption": "From the desk", "is_ai_generated": "false", "upload_type": "resumable"}, \
        "share_to_feed is sent only when it is off (the resumable session takes few parameters)"
    assert upload[0] == "POST" and upload[1] == f"https://rupload.facebook.com/ig-api-upload/v27.0/{CONTAINER}"
    assert upload[4] == {"Authorization": "OAuth IGQ-test-token", "offset": "0", "file_size": "10000"}
    assert graph.uploaded == 10_000
    assert [c[1].rsplit("/", 1)[-1] for c in graph.calls[2:]] == [CONTAINER, CONTAINER, "media_publish", MEDIA]
    rec = pl.load_reel(p, e["id"])
    assert rec["status"] == "posted" and rec["upload"] == "resumable" and rec["api"] == "facebook" and "link" not in rec
    assert j["status"] == "done" and j["stage"]["name"] == "Publishing the Reel"
    # The other combinations of login and upload setting
    monkeypatch.setattr(pl, "INSTAGRAM_UPLOAD", "link")
    assert pl.ig_upload_mode() == "link"
    monkeypatch.setattr(pl, "INSTAGRAM_API", "instagram")
    monkeypatch.setattr(pl, "INSTAGRAM_UPLOAD", "resumable")
    assert pl.ig_upload_mode() == "resumable"


def test_a_post_whose_answer_never_came_is_settled_before_another_attempt(client, graph, fal):
    slug, p = animation(client, "Reel unknown")
    e = finished_export(p, "9:16", 600)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    # The connection breaks while media_publish is out: the result is unknown, and no new attempt starts
    graph.publish_error = pl.requests.ConnectionError("connection reset")
    j = run_job(client, slug, "failed", action="editor_instagram", export=e["id"])
    assert "did not come back" in j["error"] and "Open Instagram" in j["error"]
    rec = pl.load_reel(p, e["id"])
    assert rec["status"] == "unknown" and "connection reset" in rec["error"] and rec["container"] == CONTAINER and rec["media_id"] is None
    failure = client.get(f"/api/projects/{slug}").get_json()["failure"]
    assert failure["action"] == "editor_instagram" and "Open Instagram" in failure["hint"]
    graph.publish_error = None
    r = client.post(jobs, headers=H, json={"action": "editor_instagram", "export": e["id"]})
    assert r.status_code == 409 and "never came" in r.get_json()["error"]
    assert client.get(url).get_json()["instagram"]["status"] == "unknown"
    # Settled with the Reel's link: posted
    assert client.post(f"{url}/instagram/resolve", headers=H, json={"url": "https://youtu.be/nope"}).status_code == 400
    r = client.post(f"{url}/instagram/resolve", headers=H, json={"url": " https://www.instagram.com/reel/XYZ/ "})
    assert r.status_code == 200, r.get_json()
    rec = r.get_json()["instagram"]
    assert rec["status"] == "posted" and rec["url"] == "https://www.instagram.com/reel/XYZ/" and rec["resolved"] and rec["error"] is None
    assert client.post(f"{url}/instagram/resolve", headers=H, json={"url": ""}).status_code == 400   # nothing left to settle
    # Another export, the answer never comes again, settled as not on Instagram: a new attempt posts
    e2 = finished_export(p, "16:9", 600, rev=2)
    url2 = f"/api/projects/{slug}/editor/exports/{e2['id']}"
    graph.publish_error = pl.requests.ConnectionError("connection reset")
    run_job(client, slug, "failed", action="editor_instagram", export=e2["id"])
    graph.publish_error = None
    r = client.post(f"{url2}/instagram/resolve", headers=H, json={"url": " "})
    assert r.get_json()["instagram"]["status"] == "failed" and "not on Instagram" in r.get_json()["instagram"]["error"]
    run_job(client, slug, action="editor_instagram", export=e2["id"])
    assert pl.load_reel(p, e2["id"])["status"] == "posted"
    # Meta failing to process the video, or refusing the request: plain failures, so trying again is allowed
    e3 = finished_export(p, "9:16", 600, rev=3)
    graph.statuses = ["IN_PROGRESS", "ERROR"]
    j = run_job(client, slug, "failed", action="editor_instagram", export=e3["id"])
    assert "could not process" in j["error"] and pl.load_reel(p, e3["id"])["status"] == "failed"
    graph.container_error = RuntimeError("Instagram refused the request: You reached maximum number of posts that is allowed to be published by Content Publishing API (code 9, 2207042)")
    run_job(client, slug, "failed", action="editor_instagram", export=e3["id"])
    assert "tomorrow" in client.get(f"/api/projects/{slug}").get_json()["failure"]["hint"]
    graph.container_error = RuntimeError("Instagram refused the request: (#100) upload_type is not supported for this account (code 100)")
    run_job(client, slug, "failed", action="editor_instagram", export=e3["id"])
    assert "through a public link" in client.get(f"/api/projects/{slug}").get_json()["failure"]["hint"]
    graph.container_error = None
    graph.token_valid = False
    run_job(client, slug, "failed", action="editor_instagram", export=e3["id"])
    assert "60 days" in client.get(f"/api/projects/{slug}").get_json()["failure"]["hint"]
    graph.token_valid = True
    run_job(client, slug, action="editor_instagram", export=e3["id"])
    assert pl.load_reel(p, e3["id"])["status"] == "posted"


def test_posting_is_refused_until_instagram_is_set_up_and_the_export_fits_a_reel(client, graph, monkeypatch):
    slug, p = animation(client, "Reel refused")
    e = finished_export(p, "9:16", 600)
    jobs = f"/api/projects/{slug}/jobs"
    post = lambda **b: client.post(jobs, headers=H, json={"action": "editor_instagram", **b})   # noqa: E731
    monkeypatch.setattr(pl, "INSTAGRAM_USER_ID", "")
    r = post(export=e["id"])
    assert r.status_code == 409 and "INSTAGRAM_USER_ID" in r.get_json()["error"]
    assert client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["instagram"] == [r.get_json()["error"]]
    monkeypatch.setattr(pl, "INSTAGRAM_USER_ID", "1784")
    # Instagram Login fetches the video from a link, which needs fal.ai's storage
    monkeypatch.setattr(pl, "FAL_KEY", "")
    r = post(export=e["id"])
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"] and "from this computer" in r.get_json()["error"]
    monkeypatch.setattr(pl, "INSTAGRAM_API", "facebook")
    assert client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["instagram"] == [], "the resumable upload needs no fal.ai"
    monkeypatch.setattr(pl, "INSTAGRAM_API", "instagram")
    monkeypatch.setattr(pl, "FAL_KEY", "fal-secret")
    # What Meta would refuse: too short, and too big a file
    short = finished_export(p, "9:16", 60, rev=5)
    one = client.get(f"/api/projects/{slug}/editor/exports/{short['id']}").get_json()
    assert one["reel"]["problems"] == ["A Reel is at least 3 seconds long; this export is 2 s."]
    r = post(export=short["id"])
    assert r.status_code == 400 and "at least 3 seconds" in r.get_json()["error"] and graph.calls == []
    monkeypatch.setattr(pl, "REEL_MAX_BYTES", 1000)
    one = client.get(f"/api/projects/{slug}/editor/exports/{e['id']}").get_json()
    assert one["reel"]["problems"] == ["Instagram takes files up to 300 MB; this export is 0 MB."]
    assert post(export=e["id"]).status_code == 400
    unfinished = dict(e, id=e["id"] + "-x", status="rendering")
    pl.export_dir(p, unfinished["id"]).mkdir(parents=True, exist_ok=True)
    pl.save_export(p, unfinished)
    assert client.get(f"/api/projects/{slug}/editor/exports/{unfinished['id']}").get_json()["reel"] is None
    assert post(export=unfinished["id"]).status_code == 400


def test_one_graph_call_carries_the_token_and_turns_metas_errors_into_messages(graph, monkeypatch):
    sent = []

    class Answer:
        def __init__(self, status, data=None, text=""):
            self.status_code, self.data, self.text = status, data, text

        def json(self):
            if self.data is None:
                raise ValueError("not JSON")
            return self.data

    answers = []
    monkeypatch.setattr(pl.requests, "request", lambda method, url, **kw: sent.append((method, url, kw)) or answers.pop(0))
    answers.append(Answer(200, {"id": "1784", "username": "redplanet"}))
    assert real_ig_call("GET", "https://graph.instagram.com/v27.0/1784", params={"fields": "id,username"}) == {"id": "1784", "username": "redplanet"}
    method, url, kw = sent[0]
    assert (method, url, kw["params"]) == ("GET", "https://graph.instagram.com/v27.0/1784", {"fields": "id,username"})
    assert kw["headers"] == {"Authorization": "Bearer IGQ-test-token"} and kw["timeout"] == 60
    answers.append(Answer(200, {"success": True}))
    real_ig_call("POST", "https://rupload.facebook.com/ig-api-upload/v27.0/1", data=b"x",
                 headers={"Authorization": "OAuth IGQ-test-token", "offset": "0", "file_size": "1"}, timeout=3600)
    assert sent[1][2]["headers"] == {"Authorization": "OAuth IGQ-test-token", "offset": "0", "file_size": "1"}, \
        "the upload host takes Meta's OAuth form instead"
    assert sent[1][2]["timeout"] == 3600
    answers.append(Answer(400, {"error": {"message": "Invalid OAuth access token - Cannot parse access token", "type": "OAuthException",
                                          "code": 190, "error_subcode": 463}}))
    with pytest.raises(RuntimeError, match=r"Instagram refused the request: Invalid OAuth access token.*\(code 190, 463\)"):
        real_ig_call("GET", "https://graph.instagram.com/v27.0/me")
    answers.append(Answer(200, {"error": {"message": "The media is not ready for publishing, please wait for a moment.",
                                          "code": 9007, "error_subcode": 2207027}}))
    with pytest.raises(RuntimeError, match="not ready for publishing.*code 9007, 2207027"):
        real_ig_call("POST", "https://graph.instagram.com/v27.0/1784/media_publish", data={"creation_id": "1"})
    answers.append(Answer(502, None, "<html>Bad gateway</html>"))
    with pytest.raises(RuntimeError, match="Instagram answered 502: <html>Bad gateway"):
        real_ig_call("GET", "https://graph.instagram.com/v27.0/1")
    answers.append(Answer(200, [{"a": 1}]))
    assert real_ig_call("GET", "https://graph.instagram.com/v27.0/list") == {"data": [{"a": 1}]}


def test_instagram_settings_are_validated_saved_and_shown(client):
    r = client.put("/api/settings", headers=H, json={"INSTAGRAM_API": "facebook", "INSTAGRAM_UPLOAD": "link", "INSTAGRAM_API_VERSION": "v28.0"})
    assert r.status_code == 200, r.get_json()
    assert pl.INSTAGRAM_API == "facebook" and pl.INSTAGRAM_UPLOAD == "link" and pl.INSTAGRAM_API_VERSION == "v28.0"
    st = client.get("/api/status").get_json()["settings"]
    assert st["INSTAGRAM_API"] == "facebook" and st["INSTAGRAM_UPLOAD"] == "link" and st["INSTAGRAM_API_VERSION"] == "v28.0"
    for bad in ({"INSTAGRAM_API": "tiktok"}, {"INSTAGRAM_UPLOAD": "ftp"}, {"INSTAGRAM_API_VERSION": "latest"},
                {"INSTAGRAM_ACCESS_TOKEN": "x"}):
        assert client.put("/api/settings", headers=H, json=bad).status_code == 400, bad
    assert pl.INSTAGRAM_API == "facebook", "a refused save changes nothing"
    env = wu.ENV_PATH.read_text(encoding="utf-8")
    assert "INSTAGRAM_API=facebook" in env and "INSTAGRAM_UPLOAD=link" in env and "INSTAGRAM_ACCESS_TOKEN=\n" in env, \
        "the token itself is never written from the web UI"


def test_an_export_wider_than_1920_is_refused_as_a_reel_with_what_to_do(tmp_path):
    missing = tmp_path / "none.mp4"
    wide = pl.reel_problems({"seconds": 20, "layout": "16:9", "size": "1440p", "width": 2560, "height": 1440}, missing)
    assert wide == ["Instagram takes a video up to 1920 pixels wide; this export is 2560×1440. Export the edit at 1080p for a Reel."]
    assert pl.reel_problems({"seconds": 20, "layout": "16:9", "width": 1920, "height": 1080}, missing) == []
    assert pl.reel_problems({"seconds": 20, "layout": "9:16"}, missing) == []   # (a record from before sizes: its layout's)
