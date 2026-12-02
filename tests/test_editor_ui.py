"""The Editor's outside-world jobs through the web UI with the services faked: stills, clips and animated pictures
generated from the editor in a style, estimated first and kept as takes of the edit (TASK-038, fal.ai); a finished
export published to YouTube from the Publish screen, its record settled when the answer never came (TASK-040)."""
from __future__ import annotations

import io
import subprocess
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError
from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, png_bytes, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai: its queue, its storage and its files)
from test_editor import rgba_png, upload
from test_publish import CHANNEL, youtube_files  # noqa: F401  (no YouTube set-up to begin with)

SMALL = {"16:9": (640, 360), "9:16": (360, 640)}


def animation(client, title: str):
    r = client.post("/api/projects", json={"kind": "animation", "title": title, "canvas": "16:9"}, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["slug"], pl.PROJECTS_DIR / r.get_json()["slug"]


def takes_of(p) -> list[dict]:
    return [a for a in pl.load_document(p)["assets"].values() if (a.get("prov") or {}).get("ai")]


def test_stills_from_a_prompt_in_a_style_become_takes_of_the_edit(client, fal, monkeypatch):
    monkeypatch.setattr(pl, "AI_IMAGE_COST", 0.05)
    monkeypatch.setattr(pl, "AI_STYLE_ANIME", "Anime illustration, cel shading.")
    slug, p = animation(client, "Generate Mars")
    url = f"/api/projects/{slug}"
    # The estimate: fal.ai's price per image times the takes (1 to 3), and what the video has spent
    e = client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "still", "takes": 3}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [("fal.ai", "3 AI images", 0.15)] and e["spent"] == 0
    assert client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "still", "takes": 9}).get_json()["usd"] == 0.15
    assert client.get(f"{url}/editor").get_json()["styles"]["anime"] == {"label": "Anime", "text": "Anime illustration, cel shading."}
    j = run_job(client, slug, action="editor_generate", kind="still", style="anime", prompt="  A wide  Martian plain at dusk ", takes=3)
    body = fal.calls["posts"][-1][2]
    assert body["prompt"] == f"A wide Martian plain at dusk. Anime illustration, cel shading. {pl.AI_CLEAN}" and body["num_images"] == 3
    takes = takes_of(p)
    assert len(takes) == 2   # (the fake fal.ai answers two pictures)
    a = takes[0]
    assert a["kind"] == "image" and a["file"].startswith("ai/") and (p / a["file"]).exists() and not a["alpha"]
    assert a["name"] == "A wide Martian plain at dusk" and a["meta"] == "AI still · Anime"
    assert a["prov"]["text"] == "AI-generated · fal.ai · Anime style" and a["prov"]["provider"] == "fal.ai" and a["prov"]["chosen"] == "ai"
    assert a["prov"]["ai"]["style"] == "anime" and a["prov"]["ai"]["prompt"] == "A wide Martian plain at dusk"
    assert a["prov"]["ai"]["model"] == pl.AI_IMAGE_MODEL and a["prov"]["ai"]["job"] == j["id"] and a["prov"]["ai"]["item"].startswith("ai:")
    assert "fal.ai" in a["prov"]["credit"]
    # Every take is kept in ai/ with how it was asked for, so Project media and the other videos' AI picker see it
    items = pl.ai_items(p)
    assert [it["id"] for it in items] == [t["prov"]["ai"]["item"] for t in takes]
    assert items[0]["style"] == "anime" and items[0]["request"] == "A wide Martian plain at dusk" and items[0]["editor"]
    assert items[0]["job"] == j["id"] and items[0]["style_text"] == "Anime illustration, cel shading."
    other, _ = animation(client, "Generate other")
    assert {x["id"] for _, x in pl.other_ai_items(pl.PROJECTS_DIR / other)} >= {it["id"] for it in items}
    # The spend is recorded on the video and the job
    cost = pl.load_costs(p)[-1]
    assert cost["usd"] == pytest.approx(0.10) and cost["job"] == j["id"]
    assert client.get(url).get_json()["costs"]["usd"] == pytest.approx(0.10)
    assert client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "still", "takes": 1}).get_json()["spent"] == pytest.approx(0.10)


def test_refusals_and_the_custom_style(client, fal, monkeypatch):
    slug, p = animation(client, "Generate refusals")
    url = f"/api/projects/{slug}/jobs"

    def post(**b):
        return client.post(url, headers=H, json={"action": "editor_generate", **b})

    assert post(kind="still", prompt=" ").status_code == 400
    assert post(kind="poster", prompt="x").status_code == 400
    assert post(kind="still", prompt="x", style="gothic").status_code == 400
    assert post(kind="still", prompt="x", takes="many").status_code == 400
    assert post(kind="animate", source="nope").status_code == 400
    r = post(kind="clip", prompt="x")   # AI_VISUALS is "images" in the fake
    assert r.status_code == 400 and "switched off" in r.get_json()["error"]
    monkeypatch.setattr(pl, "AI_VISUALS", "off")
    r = post(kind="still", prompt="x")
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"]
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    # The Custom style is the video's own text, and the video's style is the default for a request
    doc = pl.load_document(p)
    doc["style"] = {"preset": "custom", "custom": "Chalk drawing on a blackboard."}
    pl.save_document(p, doc, None)
    assert client.get(f"/api/projects/{slug}/editor").get_json()["styles"]["custom"]["text"] == "Chalk drawing on a blackboard."
    run_job(client, slug, action="editor_generate", kind="still", prompt="A comet", takes=1)
    assert fal.calls["posts"][-1][2]["prompt"] == f"A comet. Chalk drawing on a blackboard. {pl.AI_CLEAN}"
    a = takes_of(p)[0]
    assert a["meta"] == "AI still · Custom" and a["prov"]["ai"]["style"] == "custom" and a["name"] == "A comet"
    # The three styles' guidance texts are settings
    r = client.put("/api/settings", headers=H, json={"AI_STYLE_CARTOON": "Bold cartoon."})
    assert r.status_code == 200, r.get_json()
    assert pl.AI_STYLE_CARTOON == "Bold cartoon." and r.get_json()["settings"]["AI_STYLE_CARTOON"] == "Bold cartoon."
    assert client.get(f"/api/projects/{slug}/editor").get_json()["styles"]["cartoon"]["text"] == "Bold cartoon."


@needs_ffmpeg
def test_pictures_of_the_edit_are_animated_and_clips_come_one_request_per_take(client, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    monkeypatch.setattr(pl, "AI_ANIMATE_COST", 0.4)
    slug, p = animation(client, "Generate animate")
    img = Image.new("RGBA", (64, 32), (255, 0, 0, 0))
    img.putpixel((1, 1), (255, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    r = client.post(f"/api/projects/{slug}/editor/media", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(buf.getvalue()), "rover.png"), "name": "Rover drawing.png"})
    aid = r.get_json()["asset"]
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_generate", "kind": "animate", "takes": 2}).get_json()
    assert [(i["service"], i["usd"]) for i in e["items"]] == [("fal.ai", 0.8)]
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))
    j = run_job(client, slug, action="editor_generate", kind="animate", source=aid, prompt="Waves roll in", takes=2)
    # The picture is uploaded once (as a JPEG), and both takes start from it
    [(_, _, data, _)] = fal.calls["uploads"]
    assert data[:2] == b"\xff\xd8"
    posts = fal.calls["posts"]
    assert len(posts) == 2
    assert all(b["image_url"] == "https://v3.fal.media/files/uploaded1.jpg" and b["prompt"] == "Waves roll in" for _, _, b in posts)
    assert j["stage"] == {"name": "Generating take 2", "step": 2, "of": 2}
    takes = takes_of(p)
    assert len(takes) == 2 and all(a["kind"] == "video" and a["frames"] == 60 for a in takes)
    a = takes[0]
    assert a["name"] == "Rover drawing.png · animated" and a["meta"] == "AI clip · from Rover drawing.png"
    assert a["prov"]["text"] == "AI-animated · fal.ai · from Rover drawing.png" and a["prov"]["ai"]["from"] == aid
    assert a["prov"]["ai"]["job"] == j["id"] and "AI-animated" in a["prov"]["credit"]
    pl.wait_derived()
    aid_a = next(k for k, v in pl.load_document(p)["assets"].items() if v == a)
    assert pl.proxy_path(p, aid_a).exists()
    costs = pl.load_costs(p)
    assert len(costs) == 2 and costs[-1]["usd"] == pytest.approx(0.4) and costs[-1]["job"] == j["id"]
    # A clip from a prompt: one request per take, 16:9, the style's guidance added
    monkeypatch.setattr(pl, "AI_STYLE_REALISTIC", "Photorealistic.")
    run_job(client, slug, action="editor_generate", kind="clip", style="realistic", prompt="A dust storm", takes=2)
    bodies = [b for _, _, b in fal.calls["posts"][-2:]]
    assert all(b["aspect_ratio"] == "16:9" and b["prompt"] == f"A dust storm. Photorealistic. {pl.AI_CLEAN}" for b in bodies)
    clips = [a for a in takes_of(p) if a["meta"] == "AI clip · Realistic"]
    assert len(clips) == 2 and clips[0]["prov"]["text"] == "AI-generated · fal.ai · Realistic style"
    # An AI still of this video is animated from where fal.ai keeps it, its prompt saying what it shows
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/a.jpg"}]}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(png_bytes()))
    run_job(client, slug, action="editor_generate", kind="still", prompt="A lava river", takes=1)
    still_aid = next(k for k, v in pl.load_document(p)["assets"].items() if v["kind"] == "image" and v["prov"].get("ai"))
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))
    run_job(client, slug, action="editor_generate", kind="animate", source=still_aid, prompt="", takes=1)
    body = fal.calls["posts"][-1][2]
    assert body["image_url"] == "https://v3.fal.media/files/a.jpg" and len(fal.calls["uploads"]) == 1
    assert body["prompt"].startswith(pl.ANIMATE_MOTION) and "The picture: A lava river." in body["prompt"]
    animated = takes_of(p)[-1]
    assert animated["kind"] == "video" and animated["prov"]["ai"]["from"] == still_aid and animated["name"] == "A lava river · animated"
    pl.wait_derived()   # (the clips' proxies finish before the test's files go)


# ---------------------------------------------------------------------------- publishing an export (TASK-040)
class FakeYouTube:
    """videos().insert, captions().insert and thumbnails().set as the Editor's publish uses them. `fail` is an
    exception next_chunk raises (the connection breaking, or YouTube refusing the request)."""

    def __init__(self):
        self.videos_sent, self.extras, self.fail = [], [], None

    def videos(self):
        fake = self

        class Request:
            def next_chunk(self):
                if fake.fail:
                    raise fake.fail
                return None, {"id": f"V{len(fake.videos_sent)}"}

        class Videos:
            def insert(self, part, body, media_body):
                fake.videos_sent.append(body)
                return Request()

        return Videos()

    def captions(self):
        return SimpleNamespace(insert=lambda part, body, media_body: SimpleNamespace(
            execute=lambda: self.extras.append(("captions", body["snippet"]["videoId"]))))

    def thumbnails(self):
        return SimpleNamespace(set=lambda videoId, media_body: SimpleNamespace(
            execute=lambda: self.extras.append(("thumbnail", videoId))))


@pytest.fixture()
def youtube(youtube_files, monkeypatch):
    """A signed-in YouTube that accepts uploads (FakeYouTube), with the channel from test_publish."""
    pl.YT_CLIENT_SECRETS.write_text("{}", encoding="utf-8")
    pl.YT_TOKEN.write_text("{}", encoding="utf-8")
    fake = FakeYouTube()
    monkeypatch.setattr(pl, "get_youtube", lambda interactive: fake)
    monkeypatch.setattr(pl, "youtube_channel", lambda: dict(CHANNEL))
    return fake


def exported(client, slug: str, layout: str, captions: bool) -> dict:
    """A new export of the whole timeline (found by its id: exports made within one second list in name order)."""
    exports = f"/api/projects/{slug}/editor/exports"
    before = {x["id"] for x in client.get(exports).get_json()}
    run_job(client, slug, action="editor_export", layout=layout, range="all", captions=captions)
    return next(x for x in client.get(exports).get_json() if x["id"] not in before)


@needs_ffmpeg
def test_an_export_is_published_private_by_default_and_its_record_says_where(client, youtube, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Publish Mars")
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = [{"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 60},
                    {"id": "k1", "track": "cap", "text": "A caption", "start": 0, "len": 30}]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e = exported(client, slug, "9:16", True)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    one = client.get(url).get_json()
    assert one["id"] == e["id"] and one["publish"] is None and one["credits"] == []
    assert one["defaults"] == {"title": "Publish Mars", "description": "", "tags": ["Shorts"], "format": "YouTube Short", "synthetic_locked": False}
    assert client.get(f"/api/projects/{slug}/editor/exports/nope").status_code == 404
    # Public or Scheduled without the confirmation, an unknown export, a bad privacy or time: refused before anything is queued
    post = lambda **b: client.post(jobs, headers=H, json={"action": "editor_publish", **b})   # noqa: E731
    r = post(export=e["id"], privacy="public")
    assert r.status_code == 400 and "confirmation" in r.get_json()["error"]
    r = post(export=e["id"], publish_at="2030-01-01T10:00:00Z")
    assert r.status_code == 400 and "schedule" in r.get_json()["error"]
    assert post(export="nope").status_code == 400 and post(export=e["id"], privacy="secret").status_code == 400
    assert post(export=e["id"], publish_at="yesterday").status_code == 400
    # Private by default, the title and description as edited, the Short's tag, then the thumbnail and the captions
    j = run_job(client, slug, action="editor_publish", export=e["id"], title="  Mars,  explained ", description="Why the planet is red.",
                channel="My Science Channel")
    assert j["label"] == f"Publish {e['name']} to YouTube"
    body = youtube.videos_sent[0]
    assert body["snippet"]["title"] == "Mars, explained" and body["snippet"]["description"] == "Why the planet is red."
    assert body["snippet"]["tags"] == ["Shorts"] and body["snippet"]["categoryId"] == "28" and body["snippet"]["defaultLanguage"]
    assert body["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    assert youtube.extras == [("thumbnail", "V1"), ("captions", "V1")]
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "uploaded" and pub["video_id"] == "V1" and pub["url"] == "https://youtube.com/shorts/V1"
    assert pub["privacy"] == "private" and pub["publish_at"] is None and pub["title"] == "Mars, explained"
    assert pub["channel"] == "My Science Channel" and pub["format"] == "YouTube Short" and pub["uploaded_at"] and not pub["synthetic"]
    assert client.get(url).get_json()["publish"]["url"] == "https://youtube.com/shorts/V1"
    assert client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]["publish"]["status"] == "uploaded"
    r = post(export=e["id"])
    assert r.status_code == 409 and "already" in r.get_json()["error"]
    # A 16:9 export using an AI picture: a YouTube video, scheduled (private until then), the disclosure locked on
    r = upload(client, slug, rgba_png((64, 32)), "ai.png", name="AI still")
    aid = r.get_json()["asset"]
    doc = r.get_json()["doc"]
    doc["assets"][aid]["prov"] = {"text": "AI-generated · fal.ai", "chosen": "ai", "ai": {"model": "m"}}
    doc["clips"].append({"id": "b1", "track": "bg", "asset": aid, "start": 0, "len": 60})
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e2 = exported(client, slug, "16:9", False)
    assert e2["uses_ai"] and e2["layout"] == "16:9"
    d = client.get(f"/api/projects/{slug}/editor/exports/{e2['id']}").get_json()["defaults"]
    assert d == {"title": "Publish Mars", "description": "Credits:\n- AI-generated · fal.ai\n\nContains AI-generated media.",
                 "tags": [], "format": "YouTube video", "synthetic_locked": True}
    run_job(client, slug, action="editor_publish", export=e2["id"], privacy="public", publish_at="2030-01-01T10:00:00Z", confirm=True,
            synthetic=False, description="")
    body = youtube.videos_sent[1]
    assert body["status"] == {"privacyStatus": "private", "publishAt": "2030-01-01T10:00:00Z", "selfDeclaredMadeForKids": False,
                              "containsSyntheticMedia": True}
    assert body["snippet"]["title"] == "Publish Mars" and body["snippet"]["description"] == "" and body["snippet"]["tags"] == []
    pub2 = pl.load_publish(p, e2["id"])
    assert pub2["status"] == "uploaded" and pub2["url"] == "https://youtu.be/V2" and pub2["publish_at"] == "2030-01-01T10:00:00Z"
    assert pub2["privacy"] == "public" and pub2["synthetic"] and pub2["format"] == "YouTube video"
    assert youtube.extras[2:] == [("thumbnail", "V2"), ("captions", "V2")]   # the caption clip is still in the edit


@needs_ffmpeg
def test_an_upload_whose_answer_never_came_is_settled_before_another_attempt(client, youtube, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Publish unknown")
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = [{"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 30}]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e = exported(client, slug, "9:16", False)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    # The connection breaks after the request is sent: the result is unknown, and no new attempt starts
    youtube.fail = ConnectionError("connection reset")
    j = run_job(client, slug, "failed", action="editor_publish", export=e["id"])
    assert "did not come back" in j["error"] and "YouTube Studio" in j["error"]
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "unknown" and "connection reset" in pub["error"] and pub["video_id"] is None and pub["finished"]
    failure = client.get(f"/api/projects/{slug}").get_json()["failure"]
    assert failure["action"] == "editor_publish" and "YouTube Studio" in failure["hint"]
    youtube.fail = None
    r = client.post(jobs, headers=H, json={"action": "editor_publish", "export": e["id"]})
    assert r.status_code == 409 and "never came" in r.get_json()["error"]
    assert client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]["publish"]["status"] == "unknown"
    # Settled with the link from YouTube Studio: uploaded, the id taken from the link
    assert client.post(f"{url}/resolve", headers=H, json={"url": "not a link"}).status_code == 400
    r = client.post(f"{url}/resolve", headers=H, json={"url": "https://www.youtube.com/watch?v=abcDEF12345&t=3"})
    assert r.status_code == 200, r.get_json()
    pub = r.get_json()["publish"]
    assert pub["status"] == "uploaded" and pub["video_id"] == "abcDEF12345" and pub["resolved"] and pub["error"] is None
    assert pub["url"] == "https://youtube.com/shorts/abcDEF12345"
    assert client.post(f"{url}/resolve", headers=H, json={"url": ""}).status_code == 400   # nothing left to settle
    assert pl.video_id_from("https://youtu.be/abcDEF12345") == "abcDEF12345" == pl.video_id_from("abcDEF12345")
    assert pl.video_id_from("https://youtube.com/shorts/abcDEF12345?feature=share") == "abcDEF12345"
    assert pl.video_id_from("https://example.com") is None and pl.video_id_from("") is None
    # Another export, the answer never comes again, and it is settled as not on YouTube: a new attempt uploads
    e2 = exported(client, slug, "16:9", False)
    youtube.fail = ConnectionError("connection reset")
    run_job(client, slug, "failed", action="editor_publish", export=e2["id"])
    youtube.fail = None
    r = client.post(f"/api/projects/{slug}/editor/exports/{e2['id']}/resolve", headers=H, json={"url": " "})
    assert r.get_json()["publish"]["status"] == "failed" and "not on YouTube" in r.get_json()["publish"]["error"]
    run_job(client, slug, action="editor_publish", export=e2["id"])
    pub2 = pl.load_publish(p, e2["id"])
    assert pub2["status"] == "uploaded" and pub2["url"] == f"https://youtu.be/V{len(youtube.videos_sent)}"
    # YouTube refusing the request (a 4xx) is a plain failure: nothing reached it, so trying again is allowed
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"].append({"id": "t2", "track": "title", "text": "Again", "start": 30, "len": 30})
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e3 = exported(client, slug, "9:16", False)
    youtube.fail = HttpError(SimpleNamespace(status=403, reason="Forbidden"), b'{"error": {"message": "quotaExceeded"}}')
    j = run_job(client, slug, "failed", action="editor_publish", export=e3["id"])
    assert "quotaExceeded" in j["error"] and pl.load_publish(p, e3["id"])["status"] == "failed"
    assert "quota" in client.get(f"/api/projects/{slug}").get_json()["failure"]["hint"].lower()
    youtube.fail = None
    run_job(client, slug, action="editor_publish", export=e3["id"])
    assert pl.load_publish(p, e3["id"])["status"] == "uploaded"
