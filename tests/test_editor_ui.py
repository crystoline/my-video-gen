"""The Editor's outside-world jobs through the web UI with the services faked: stills, clips and animated pictures
generated from the editor in a style, estimated first and kept as takes of the edit (TASK-038, fal.ai); a finished
export published to YouTube from the Publish screen, its record settled when the answer never came (TASK-040); a
picture's background removed by fal.ai's matting model and a picture touched up with the brush (TASK-046)."""
from __future__ import annotations

import hashlib
import io
import subprocess
from types import SimpleNamespace

import pytest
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


@pytest.fixture()
def standin(youtube_files, monkeypatch):
    """A signed-in YouTube that is the stand-in on this computer (tests/youtube_standin.py): the Google library
    itself sends an export in pieces, to 127.0.0.1 and nowhere else, and the stand-in breaks as a connection does."""
    from youtube_standin import StandIn
    pl.YT_CLIENT_SECRETS.write_text("{}", encoding="utf-8")
    pl.YT_TOKEN.write_text("{}", encoding="utf-8")
    s = StandIn()
    monkeypatch.setattr(pl, "get_youtube", lambda interactive: s.youtube())
    monkeypatch.setattr(pl, "youtube_channel", lambda: dict(CHANNEL))
    yield s
    s.close()


def in_pieces(monkeypatch, video, pieces: int = 4) -> int:
    """Make an export's small file go to YouTube in `pieces` pieces and a little more. The size of a piece."""
    piece = video.stat().st_size // pieces
    monkeypatch.setattr(pl, "UPLOAD_PIECE", piece)
    monkeypatch.setattr(pl, "UPLOAD_FIRST_PIECES", 1)
    monkeypatch.setattr(pl, "UPLOAD_MOST_PIECES", 1)
    return piece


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
    assert one["defaults"] == {"title": "Publish Mars", "description": "", "written": False, "tags": ["Shorts"], "format": "YouTube Short",
                               "synthetic_locked": False, "kids": False}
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
    assert client.put(f"/api/projects/{slug}/age", headers=H, json={"age": "4-7"}).status_code == 200   # (TASK-077)
    d = client.get(f"/api/projects/{slug}/editor/exports/{e2['id']}").get_json()["defaults"]
    assert d == {"title": "Publish Mars", "description": "Credits:\n- AI-generated · fal.ai\n\nContains AI-generated media.",
                 "written": False, "tags": [], "format": "YouTube video", "synthetic_locked": True, "kids": True}
    run_job(client, slug, action="editor_publish", export=e2["id"], privacy="public", publish_at="2030-01-01T10:00:00Z", confirm=True,
            synthetic=False, description="")
    body = youtube.videos_sent[1]
    assert body["status"] == {"privacyStatus": "private", "publishAt": "2030-01-01T10:00:00Z", "selfDeclaredMadeForKids": True,
                              "containsSyntheticMedia": True}   # (made for kids: from the age range, as the screen showed)
    assert body["snippet"]["title"] == "Publish Mars" and body["snippet"]["description"] == "" and body["snippet"]["tags"] == []
    pub2 = pl.load_publish(p, e2["id"])
    assert pub2["status"] == "uploaded" and pub2["url"] == "https://youtu.be/V2" and pub2["publish_at"] == "2030-01-01T10:00:00Z"
    assert pub2["privacy"] == "public" and pub2["synthetic"] and pub2["format"] == "YouTube video"
    assert youtube.extras[2:] == [("thumbnail", "V2"), ("captions", "V2")]   # the caption clip is still in the edit


@needs_ffmpeg
def test_an_upload_whose_answer_never_came_is_settled_before_another_attempt(client, standin, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Publish unknown")
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = [{"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 30}]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e = exported(client, slug, "9:16", False)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    # The file's last piece arrives (here its only one), its answer never comes, and YouTube no longer knows the
    # upload when it is asked (TASK-144: the one case left): the result is unknown, and no new attempt starts
    standin.plan = ["gone"]
    j = run_job(client, slug, "failed", action="editor_publish", export=e["id"])
    assert "did not come back" in j["error"] and "YouTube Studio" in j["error"]
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "unknown" and "no longer takes the upload" in pub["error"] and pub["video_id"] is None and pub["finished"]
    assert len(standin.videos) == 1 and standin.begun == 1, "the video is there, and the app did not send it again"
    failure = client.get(f"/api/projects/{slug}").get_json()["failure"]
    assert failure["action"] == "editor_publish" and "YouTube Studio" in failure["hint"]
    r = client.post(jobs, headers=H, json={"action": "editor_publish", "export": e["id"]})
    assert r.status_code == 409 and "never came" in r.get_json()["error"]
    r = client.post(jobs, headers=H, json={"action": "editor_publish", "export": e["id"], "resume": True})
    assert r.status_code == 409 and "never came" in r.get_json()["error"], "nothing of it can be gone on with"
    shown = client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]["publish"]
    assert shown["status"] == "unknown" and "body" not in shown and "begun" not in shown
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
    standin.plan = ["gone"]
    run_job(client, slug, "failed", action="editor_publish", export=e2["id"])
    r = client.post(f"/api/projects/{slug}/editor/exports/{e2['id']}/resolve", headers=H, json={"url": " "})
    assert r.get_json()["publish"]["status"] == "failed" and "not on YouTube" in r.get_json()["publish"]["error"]
    run_job(client, slug, action="editor_publish", export=e2["id"])
    pub2 = pl.load_publish(p, e2["id"])
    assert pub2["status"] == "uploaded" and pub2["url"] == f"https://youtu.be/{standin.videos[-1]['id']}" and len(standin.videos) == 3
    # YouTube refusing the request (a 4xx) is a plain failure: nothing reached it, so trying again is allowed
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"].append({"id": "t2", "track": "title", "text": "Again", "start": 30, "len": 30})
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e3 = exported(client, slug, "9:16", False)
    standin.refuse = (403, "quotaExceeded")
    j = run_job(client, slug, "failed", action="editor_publish", export=e3["id"])
    assert "quotaExceeded" in j["error"] and pl.load_publish(p, e3["id"])["status"] == "failed"
    assert "quota" in client.get(f"/api/projects/{slug}").get_json()["failure"]["hint"].lower()
    standin.refuse = None
    run_job(client, slug, action="editor_publish", export=e3["id"])
    assert pl.load_publish(p, e3["id"])["status"] == "uploaded"
    # A YouTube that cannot be reached at all is a plain failure too (nothing was sent), said after a few tries
    e4 = exported(client, slug, "16:9", False)
    standin.down = 10 ** 6
    j = run_job(client, slug, "failed", action="editor_publish", export=e4["id"])
    assert "YouTube could not be reached" in j["error"] and "Nothing was sent" in j["error"]
    assert pl.load_publish(p, e4["id"])["status"] == "failed" and sum("Trying again" in line for line in j["lines"]) == pl.UPLOAD_FIRST_WAITS
    standin.down = 0
    run_job(client, slug, action="editor_publish", export=e4["id"])
    assert pl.load_publish(p, e4["id"])["status"] == "uploaded" and len(standin.videos) == 5


@needs_ffmpeg
def test_an_export_goes_to_youtube_in_pieces_and_an_upload_that_broke_off_goes_on(client, standin, monkeypatch):
    """TASK-144: the job says how far the upload is; one that broke off is "interrupted" and is gone on with from
    where it was, with the details it was begun with, and ends with one video."""
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Publish pieces")
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = [{"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 60}]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e = exported(client, slug, "16:9", False)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    video = pl.export_dir(p, e["id"]) / "video.mp4"
    size, piece = video.stat().st_size, in_pieces(monkeypatch, video)
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()   # noqa: E731
    # Before the upload: the file's size (and about how long, once an upload was timed on this computer)
    assert client.get(url).get_json()["upload"] == {"bytes": size, "size": pl.megabytes(size), "seconds": None, "words": pl.megabytes(size)}
    # The connection breaks in the third piece and stays broken: the job tried again by itself, then says where
    # the upload stopped and that it goes on from there
    standin.plan = [None, None, "down"]
    j = run_job(client, slug, "failed", action="editor_publish", export=e["id"], title="Mars in pieces")
    assert "The upload stopped at" in j["error"] and "goes on from there" in j["error"]
    assert j["stage"]["percent"] and j["stage"]["name"] == "Uploading to YouTube" and 0 < j["stage"]["step"] < 100
    assert sum("The upload broke off at" in line for line in j["lines"]) == len(pl.UPLOAD_WAITS)
    assert any("Uploading to YouTube: 0% (" in line for line in j["lines"])
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "interrupted" and pub["sent"] == 2 * piece and not pub["finishing"] and pub["bytes"] == size
    assert pub["body"]["snippet"]["title"] == "Mars in pieces" and pub["video_id"] is None and standin.videos == []
    failure = client.get(f"/api/projects/{slug}").get_json()["failure"]
    assert failure["action"] == "editor_publish" and "goes on from where it stopped" in failure["hint"]
    shown = client.get(url).get_json()
    assert "body" not in shown["publish"], "what YouTube was given stays on this computer"
    assert shown["publish"]["begun"] == {"sent": 2 * piece, "size": size, "started": shown["publish"]["begun"]["started"], "restart": True,
                                         "words": f"{pl.megabytes(2 * piece)} of {pl.megabytes(size)}"}
    assert shown["upload"]["begun"]["sent"] == 2 * piece and "still to send" in shown["upload"]["words"]
    assert client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]["publish"]["begun"]["restart"] is True
    # Go on with the upload: YouTube is asked how far it is, the rest is sent, and one video is there
    standin.down = 0
    assert client.post(jobs, headers=H, json={"action": "editor_publish", "export": "nope", "resume": True}).status_code == 400
    j = run_job(client, slug, action="editor_publish", export=e["id"], resume=True)
    assert j["label"] == f"Go on with the upload of {e['name']} to YouTube" and j["stage"]["step"] == 100
    assert any("Going on with the upload begun" in line for line in j["lines"]) and any("Uploading to YouTube: 100%" in line for line in j["lines"])
    assert len(standin.videos) == 1 and standin.begun == 1 and standin.asked == 1
    made = standin.videos[0]
    assert made["sha256"] == sha(video) and made["bytes"] == size and made["body"]["snippet"]["title"] == "Mars in pieces"
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "uploaded" and pub["video_id"] == made["id"] and pub["url"] == f"https://youtu.be/{made['id']}"
    assert pub["resumed"] and pub["title"] == "Mars in pieces" and not {"body", "sent", "finishing"} & set(pub)
    assert ("thumbnail", made["id"]) in standin.extras and not pl.session_path(video).exists()
    shown = client.get(url).get_json()
    assert "begun" not in shown["publish"] and "at the last upload's speed" in shown["upload"]["words"], "the next estimate has a speed"
    assert client.post(jobs, headers=H, json={"action": "editor_publish", "export": e["id"], "resume": True}).status_code == 409
    # Another export breaks off in the middle too. None of it can be a video yet, so other details may be chosen:
    # the upload starts again with them
    e2 = exported(client, slug, "9:16", False)
    video2 = pl.export_dir(p, e2["id"]) / "video.mp4"
    in_pieces(monkeypatch, video2)
    standin.plan = [None, None, "down"]
    run_job(client, slug, "failed", action="editor_publish", export=e2["id"], title="First title")
    standin.down = 0
    assert pl.load_publish(p, e2["id"])["status"] == "interrupted"
    run_job(client, slug, action="editor_publish", export=e2["id"], title="Second title")
    assert standin.begun == 3 and len(standin.videos) == 2 and standin.videos[1]["body"]["snippet"]["title"] == "Second title"
    assert standin.videos[1]["sha256"] == sha(video2) and pl.load_publish(p, e2["id"])["title"] == "Second title"


@needs_ffmpeg
def test_an_upload_that_may_be_on_youtube_whole_is_gone_on_with_before_anything_else(client, standin, monkeypatch):
    """TASK-144: the file's last piece was on its way when the upload broke off, or the app was closed while it
    ran: the video may be there, so only going on (which asks YouTube) is offered, and no second copy is made."""
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Publish last piece")
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = [{"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 30}]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    e = exported(client, slug, "16:9", False)
    url, jobs = f"/api/projects/{slug}/editor/exports/{e['id']}", f"/api/projects/{slug}/jobs"
    post = lambda **b: client.post(jobs, headers=H, json={"action": "editor_publish", "export": e["id"], **b})   # noqa: E731
    # The whole file is one piece: it arrives, its answer is lost, and the connection stays broken
    standin.plan = ["lost", "down"]
    run_job(client, slug, "failed", action="editor_publish", export=e["id"], title="Whole", tags=["rain", "clouds"], kids=True)
    standin.down = 0
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "interrupted" and pub["finishing"] and len(standin.videos) == 1
    assert client.get(url).get_json()["publish"]["begun"]["restart"] is False
    r = post(title="Other details")
    assert r.status_code == 409 and "Go on with the upload first" in r.get_json()["error"]
    r = client.post(f"{url}/thumbnail", headers=H, json={"text": "NEW WORDS"})
    assert r.status_code == 409 and "until the upload is gone on with" in r.get_json()["error"]
    r = post(title="Whole")
    assert r.status_code == 409 and "Go on with the upload first" in r.get_json()["error"], "without its tags and its tick they are other details"
    # The same details again go on with it, and the failure's Try again sends them whole (the tags and "made for
    # kids" too): the answer is the video made
    retry = client.get(f"/api/projects/{slug}").get_json()["failure"]["retry"]
    assert retry == {"action": "editor_publish", "export": e["id"], "title": "Whole", "tags": ["rain", "clouds"], "kids": True}
    j = run_job(client, slug, **retry)
    pub = pl.load_publish(p, e["id"])
    assert pub["status"] == "uploaded" and pub["video_id"] == standin.videos[0]["id"] and len(standin.videos) == 1 and standin.begun == 1
    assert any("Going on with the upload begun" in line for line in j["lines"])
    assert standin.videos[0]["body"]["snippet"]["tags"] == ["rain", "clouds"] and standin.videos[0]["body"]["status"]["selfDeclaredMadeForKids"] is True
    # The app was closed while an upload ran: its record still says "uploading". With what YouTube has of it kept
    # beside the file it is gone on with; other details wait, since nothing says the last piece was not on its way
    e2 = exported(client, slug, "9:16", False)
    video2 = pl.export_dir(p, e2["id"]) / "video.mp4"
    in_pieces(monkeypatch, video2)
    standin.plan = [None, None, "down"]
    run_job(client, slug, "failed", action="editor_publish", export=e2["id"], title="Closed in the middle")
    standin.down = 0
    pl.save_publish(p, e2["id"], dict(pl.load_publish(p, e2["id"]), status="uploading", finished=None, error=None))
    url2 = f"/api/projects/{slug}/editor/exports/{e2['id']}"
    shown = client.get(url2).get_json()["publish"]
    assert shown["status"] == "uploading" and shown["begun"]["restart"] is False and "job" not in shown
    r = client.post(jobs, headers=H, json={"action": "editor_publish", "export": e2["id"], "title": "Other details"})
    assert r.status_code == 409 and "Go on with the upload first" in r.get_json()["error"]
    # Gone on with while the connection is still broken, the job fails again; its Try again goes on as well
    standin.down = 10 ** 6
    run_job(client, slug, "failed", action="editor_publish", export=e2["id"], resume=True)
    standin.down = 0
    retry = client.get(f"/api/projects/{slug}").get_json()["failure"]["retry"]
    assert retry == {"action": "editor_publish", "export": e2["id"], "resume": True}
    run_job(client, slug, **retry)
    assert pl.load_publish(p, e2["id"])["status"] == "uploaded" and len(standin.videos) == 2 and standin.begun == 2
    assert standin.videos[1]["body"]["snippet"]["title"] == "Closed in the middle"
    # Without that record (the app was closed before the first piece, or an older version ran it), it is settled
    # against YouTube Studio as before
    e3 = exported(client, slug, "16:9", True)
    pl.save_publish(p, e3["id"], {"status": "uploading", "export": e3["id"], "title": "Old", "privacy": "private"})
    r = client.post(jobs, headers=H, json={"action": "editor_publish", "export": e3["id"]})
    assert r.status_code == 409 and "still running or was interrupted" in r.get_json()["error"] and "YouTube Studio" in r.get_json()["error"]
    r = client.post(jobs, headers=H, json={"action": "editor_publish", "export": e3["id"], "resume": True})
    assert r.status_code == 409 and "YouTube Studio" in r.get_json()["error"]


def rgb_png(size=(64, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 60, 40)).save(buf, "PNG")
    return buf.getvalue()


def with_clip(client, slug: str, aid: str, cid: str = "c1", track: str = "char") -> None:
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"].append({"id": cid, "track": track, "asset": aid, "start": 0, "len": 90})
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc, "keep": "autosave"}, headers=H)
    assert r.status_code == 200, r.get_json()


def test_a_pictures_background_is_removed_through_fal_and_the_clip_shows_the_cut_out(client, fal, monkeypatch):
    monkeypatch.setattr(pl, "AI_REMOVE_BG_COST", 0.02)
    slug, p = animation(client, "Remove background")
    r = upload(client, slug, rgb_png(), "rover.png", name="Rover photo.png")
    assert r.status_code == 200, r.get_json()
    aid = r.get_json()["asset"]
    assert r.get_json()["doc"]["assets"][aid]["alpha"] is False
    with_clip(client, slug, aid)
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_remove_bg", "source": aid}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [("fal.ai", "remove the background of 1 picture", 0.02)]
    # Wrong requests are refused before anything is sent
    for bad in ({"source": "nope"}, {"source": aid, "clip": "c9"}):
        r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_remove_bg", **bad})
        assert r.status_code == 400, bad
    assert fal.calls["posts"] == [] and fal.calls["uploads"] == []
    fal.state["result"] = {"image": {"url": "https://v3.fal.media/files/cut.png", "content_type": "image/png"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(rgba_png((64, 32))))
    j = run_job(client, slug, action="editor_remove_bg", source=aid, clip="c1")
    [(_, _, data, _)] = fal.calls["uploads"]
    assert data[:2] == b"\xff\xd8", "the picture goes up once, as a JPEG"
    [(url, _, body)] = fal.calls["posts"]
    assert url == "https://queue.fal.run/fal-ai/birefnet" and body == {"image_url": "https://v3.fal.media/files/uploaded1.jpg"}
    assert j["stage"] == {"name": "Saving the cut-out", "step": 3, "of": 3}
    doc = pl.load_document(p)
    [cut] = [k for k, a in doc["assets"].items() if (a.get("prov") or {}).get("cutout")]
    a = doc["assets"][cut]
    assert a["kind"] == "image" and a["alpha"] is True and a["name"] == "Rover photo.png · cut out"
    assert a["meta"] == "Transparent PNG · background removed" and a["file"] == f"editor/media/{cut}.png" and (p / a["file"]).is_file()
    assert a["prov"]["text"] == "Background removed · fal.ai · from Rover photo.png" and "ai" not in a["prov"], "your own photo, cut out, is still yours"
    assert a["prov"]["cutout"] == {"model": "fal-ai/birefnet", "from": aid, "job": j["id"]} and a["prov"]["provider"] == "Your file"
    assert aid in doc["assets"], "the original stays"
    assert next(c for c in doc["clips"] if c["id"] == "c1")["asset"] == cut
    costs = pl.load_costs(p)
    assert costs[-1]["usd"] == pytest.approx(0.02) and costs[-1]["job"] == j["id"]
    # A model that answers without a picture fails the job, and nothing joins the edit
    fal.state["result"] = {"detail": "busy"}
    j2 = run_job(client, slug, "failed", action="editor_remove_bg", source=aid)
    assert "answered without a picture" in j2["error"] and len(pl.load_document(p)["assets"]) == len(doc["assets"])
    # With AI visuals off the job is refused with the fix
    monkeypatch.setattr(pl, "AI_VISUALS", "off")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_remove_bg", "source": aid})
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"]


def test_a_picture_touched_up_with_the_brush_takes_the_clips_place(client):
    slug, p = animation(client, "Touch up")
    r = upload(client, slug, rgba_png(), "rover.png", name="Rover drawing.png")
    assert r.status_code == 200, r.get_json()
    aid = r.get_json()["asset"]
    with_clip(client, slug, aid)
    before = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]["rev"]

    def touch(**form):
        data = {"file": (io.BytesIO(rgba_png((64, 32))), "touchup.png"), "source": aid, "clip": "c1",
                "name": "Rover drawing.png · touched up", **form}
        data = {k: v for k, v in data.items() if v is not None}
        return client.post(f"/api/projects/{slug}/editor/touchup", headers=H, content_type="multipart/form-data", data=data)

    r = touch()
    assert r.status_code == 200, r.get_json()
    new, doc = r.get_json()["asset"], r.get_json()["doc"]
    a = doc["assets"][new]
    assert a["kind"] == "image" and a["alpha"] is True and a["name"] == "Rover drawing.png · touched up"
    assert a["meta"] == "Touched up · with the brush" and a["file"] == f"editor/media/{new}.png" and (p / a["file"]).is_file()
    assert a["prov"] == {"provider": "Your file", "chosen": "upload", "credit": "", "license": "",
                         "text": "Your drawing · original · touched up", "touched": aid}
    assert next(c for c in doc["clips"] if c["id"] == "c1")["asset"] == new and aid in doc["assets"]
    assert doc["rev"] == before + 1, "one revision: the picture and the clip together"
    # Refused: no drawing, an unknown source, a file that is no picture
    assert touch(file=None).status_code == 400
    assert touch(source="nope").status_code == 400
    r = touch(file=(io.BytesIO(b"not a png"), "touchup.png"))
    assert r.status_code == 400 and "could not be read" in r.get_json()["error"]
    # A touched-up AI still is still AI media (its job was the still's, not this picture's); no clip named, nothing swaps
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["assets"][aid]["prov"] = {"provider": "fal.ai", "chosen": "ai", "text": "AI-generated · fal.ai · Cartoon style",
                                  "ai": {"model": "fal-ai/flux-2-pro", "job": "old"}}
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    r = touch(clip="", name="")
    assert r.status_code == 200, r.get_json()
    a2 = r.get_json()["doc"]["assets"][r.get_json()["asset"]]
    assert a2["name"] == "Rover drawing.png · touched up" and a2["prov"]["chosen"] == "ai"
    assert a2["prov"]["ai"] == {"model": "fal-ai/flux-2-pro"} and a2["prov"]["text"] == "AI-generated · fal.ai · Cartoon style · touched up"
    assert next(c for c in r.get_json()["doc"]["clips"] if c["id"] == "c1")["asset"] == new
