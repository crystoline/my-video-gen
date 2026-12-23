"""An edit's own details (TASK-149): the title, the description, the tags and the thumbnail's words and moment are
kept with the edit, as a script keeps a scripted video's. Every export's Publish screen starts with them, a kept
description shows each export's own credits, Claude's description of an export becomes the edit's, the upload carries
them, an export's thumbnail is made with the words at the moment (and made again when asked), and a video without a
rendered thumbnail of its own shows its newest export's on its card."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, run_job
from test_description import BODY, TAGS, claude_writes, edit_with
from test_editor_ui import SMALL, animation, exported, youtube   # noqa: F401 (the last: a fixture)
from test_publish import youtube_files   # noqa: F401 (a fixture the other one needs)

NONE = {"title": "", "description": "", "added": None, "tags": None, "thumbnail_text": "", "thumbnail_at": None}
PIC = {"pic1": {"kind": "image", "name": "Sunset", "prov": {"text": "Photo · Pexels", "credit": "Photo by Ana on Pexels"}}}
BG = {"id": "b1", "track": "bg", "asset": "pic1", "start": 0, "len": 300}
TITLE = {"id": "t1", "track": "title", "text": "Why sunsets are red", "start": 0, "len": 60}
CAP = {"id": "k1", "track": "cap", "text": "The sky turns red", "start": 30, "len": 60}
CREDITS = "Credits:\n- Photo by Ana on Pexels"


def defaults(client, slug: str, record: dict) -> dict:
    return client.get(f"/api/projects/{slug}/editor/exports/{record['id']}").get_json()["defaults"]


def test_an_edit_keeps_its_title_description_and_tags_and_every_export_starts_with_them(client, fakes):
    slug, p = animation(client, "Kept details")
    url = f"/api/projects/{slug}/editor"
    keep = lambda **b: client.put(f"{url}/details", headers=H, json=b)   # noqa: E731
    first = edit_with(p, [BG, TITLE, CAP], PIC)
    one = client.get(f"{url}/exports/{first['id']}").get_json()
    assert one["details"] == NONE
    assert (one["defaults"]["title"], one["defaults"]["description"], one["defaults"]["tags"]) == ("Kept details", CREDITS, [])
    # Kept as the Publish screen's fields are left: the title and the tags tidied, the description as it was typed,
    # with the credits of the export it was typed on
    typed = f"Why the evening sky turns red.\n\n{CREDITS}\n\n#Sky #Sunset"
    r = keep(export=first["id"], title="  Red  skies, explained ", description=f"\n{typed}  ", tags="sky, sunset ,, sky,  evening   light")
    assert r.status_code == 200, r.get_json()
    shown, kept = r.get_json(), dict(NONE, title="Red skies, explained", description=typed, added=CREDITS, tags=["sky", "sunset", "evening light"])
    assert shown["id"] == first["id"] and shown["details"] == kept == pl.edit_details(p)
    assert (shown["defaults"]["title"], shown["defaults"]["description"], shown["defaults"]["tags"]) == (kept["title"], typed, kept["tags"])
    assert pl.load_json(p / "editor" / "details.json") == {k: v for k, v in kept.items() if v not in ("", None)}
    # One field changed leaves the others; without an export the answer is the details alone
    assert keep(title="Red skies").get_json() == {"details": dict(kept, title="Red skies")}
    # Another export of the edit starts with them, and shows its own credits where the first one's were: none for
    # an export that credits nothing, another picture's for another picture; a Short gets its own tag
    plain = edit_with(p, [TITLE, CAP])
    d = defaults(client, slug, plain)
    assert (d["title"], d["description"], d["tags"]) == ("Red skies", "Why the evening sky turns red.\n\n#Sky #Sunset", kept["tags"])
    other = edit_with(p, [dict(BG, asset="pic2"), TITLE], {"pic2": {"kind": "image", "name": "Dusk", "prov": {"text": "Photo", "credit": "Photo by Ben on Pexels"}}})
    assert defaults(client, slug, other)["description"] == "Why the evening sky turns red.\n\nCredits:\n- Photo by Ben on Pexels\n\n#Sky #Sunset"
    short = edit_with(p, [TITLE])
    pl.save_export(p, dict(short, layout="9:16"))
    d = defaults(client, slug, short)
    assert d["tags"] == ["sky", "sunset", "evening light", "Shorts"] and d["format"] == "YouTube Short"
    # Kept on an export that credits nothing: an export with credits shows them before the hashtags
    assert keep(export=plain["id"], description="Only words.\n\n#Sky").status_code == 200
    assert pl.edit_details(p)["added"] == "" and pl.load_json(p / "editor" / "details.json")["added"] == ""
    assert defaults(client, slug, first)["description"] == f"Only words.\n\n{CREDITS}\n\n#Sky"
    assert defaults(client, slug, plain)["description"] == "Only words.\n\n#Sky"
    # Credits the creator rewrote by hand are theirs: they stay as typed on every export
    assert keep(export=first["id"], description="Words.\n\nPhoto: Ana.").status_code == 200
    assert defaults(client, slug, other)["description"] == "Words.\n\nPhoto: Ana." == defaults(client, slug, plain)["description"]
    # The text for a Reel or a TikTok starts with the edit's title and ends with its tags
    snapshot = pl.load_json(pl.export_dir(p, first["id"]) / "snapshot.json")
    post = pl.post_text(p, snapshot, 0, 300).splitlines()
    assert post[0] == "Red skies" and post[-1] == "#sky #sunset #eveninglight"
    # Emptied, each goes back to what every export starts with, and nothing is kept
    r = keep(export=first["id"], title="", description=" ", tags=[])
    assert r.get_json()["details"] == NONE and pl.load_json(p / "editor" / "details.json") == {}
    d = r.get_json()["defaults"]
    assert (d["title"], d["description"], d["tags"]) == ("Kept details", CREDITS, [])
    # Refused in words, and a refused change keeps nothing of what came with it
    for given, said in (({"title": "x" * 101}, "at most 100 characters"), ({"description": "x" * 4901}, "4,900 characters (this one has 4,901)"),
                        ({"tags": 7}, "Tags are words"), ({"tags": ["a", 3]}, "Tags are words"), ({"thumbnail_text": "x" * 61}, "at most 60 characters"),
                        ({"thumbnail_at": -1}, "number of seconds"), ({"thumbnail_at": "3"}, "number of seconds"),
                        ({"thumbnail_at": True}, "number of seconds"), ({"title": "Fine", "thumbnail_at": -1}, "number of seconds")):
        r = keep(**given)
        assert r.status_code == 400 and said in r.get_json()["error"], given
    assert pl.edit_details(p) == NONE
    assert keep(export="r1-16x9-nope", title="T").status_code == 404 and keep(export="../x", title="T").status_code == 400
    assert client.put(f"{url}/details", json={"title": "T"}).status_code == 403, "a change needs the app's own header"
    assert client.put("/api/projects/no-such-video/editor/details", headers=H, json={"title": "T"}).status_code == 404
    scripted, _ = new_project(client, "Details without an edit")
    r = client.put(f"/api/projects/{scripted}/editor/details", headers=H, json={"title": "T"})
    assert r.status_code == 409 and "no edit yet" in r.get_json()["error"]
    assert pl.edit_details(p) == NONE


def test_the_credits_of_a_kept_description_give_way_to_another_exports(tmp_path):
    a, b = "Credits:\n- Photo by Ana", "Credits:\n- Photo by Ben\n\nContains AI-generated media."
    assert pl.with_credits(f"Body.\n\n{a}\n\n#Tag", a, b) == f"Body.\n\n{b}\n\n#Tag"
    assert pl.with_credits(f"Body.\n\n{a}\n\n#Tag", a, "") == "Body.\n\n#Tag" and pl.with_credits(f"Body.\n\n{a}", a, "") == "Body."
    assert pl.with_credits(a, a, b) == b and pl.with_credits(a, a, "") == ""
    assert pl.with_credits("Body.\n\n#Tag", "", b) == f"Body.\n\n{b}\n\n#Tag" and pl.with_credits("Body.", "", b) == f"Body.\n\n{b}"
    assert pl.with_credits("#Tag", "", b) == f"{b}\n\n#Tag"
    # The same credits, credits that are not known, and credits no longer found in the text: the text stays
    for old, new in ((a, a), (None, b), ("", ""), (a, b)):
        assert pl.with_credits("Body.\n\nPhoto: Ana.\n\n#Tag", old, new) == "Body.\n\nPhoto: Ana.\n\n#Tag", (old, new)
    # No details file, one that is not a record and one that cannot be read: nothing is kept
    assert pl.edit_details(tmp_path) == NONE
    (tmp_path / "editor").mkdir()
    for broken in ("[1, 2]", "{broken", '{"title": 7, "tags": "sky", "thumbnail_at": "soon", "added": null}'):
        (tmp_path / "editor" / "details.json").write_text(broken, encoding="utf-8")
        assert pl.edit_details(tmp_path) == dict(NONE, title="7" if "title" in broken else ""), broken


def test_claudes_description_of_an_export_becomes_the_edits(client, monkeypatch):
    slug, p = animation(client, "Described edit")
    first = edit_with(p, [BG, TITLE, CAP], PIC)
    pl.save_details(p, {"title": "Red skies", "description": "Mine, for now."}, first["id"])
    seen = claude_writes(monkeypatch)
    run_job(client, slug, action="editor_describe", export=first["id"])
    assert "Video title: Red skies" in seen["prompt"], "Claude is told the edit's own title"
    kept = pl.edit_details(p)
    assert kept == dict(NONE, title="Red skies", description=f"{BODY}\n\n{CREDITS}\n\n{TAGS}", added=CREDITS)
    d = defaults(client, slug, first)
    assert d["description"] == kept["description"] and d["written"] is True
    # The next export starts with it too, with its own credits (none here); it was not written for that export
    plain = edit_with(p, [TITLE, CAP])
    d = defaults(client, slug, plain)
    assert d["description"] == f"{BODY}\n\n{TAGS}" and d["written"] is False


def test_an_upload_carries_the_edits_details_and_the_screens_tags(client, youtube):   # noqa: F811
    slug, p = animation(client, "Upload details")
    short = edit_with(p, [TITLE])
    pl.save_export(p, dict(short, layout="9:16"))
    Image.new("RGB", (72, 128), "navy").save(pl.export_dir(p, short["id"]) / "thumbnail.jpg")
    pl.save_details(p, {"title": "Kept title", "description": "Kept words.", "tags": ["one", "two"]}, short["id"])
    # Nothing typed: the edit's own title, description and tags, a Short's tag, and the export's thumbnail
    run_job(client, slug, action="editor_publish", export=short["id"])
    snippet = youtube.videos_sent[0]["snippet"]
    assert (snippet["title"], snippet["description"], snippet["tags"]) == ("Kept title", "Kept words.", ["one", "two", "Shorts"])
    assert youtube.extras == [("thumbnail", "V1")]
    # The screen's line of tags is what is sent: tidied, none twice; an emptied line sends none
    wide = edit_with(p, [TITLE])
    run_job(client, slug, action="editor_publish", export=wide["id"], title="Typed", tags=["sky", " sky ", "red   light", ""])
    snippet = youtube.videos_sent[1]["snippet"]
    assert (snippet["title"], snippet["tags"]) == ("Typed", ["sky", "red light"])
    again = edit_with(p, [TITLE])
    run_job(client, slug, action="editor_publish", export=again["id"], tags="")
    assert youtube.videos_sent[2]["snippet"]["tags"] == []
    last = edit_with(p, [TITLE])
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_publish", "export": last["id"], "tags": 7})
    assert r.status_code == 400 and "Tags are words" in r.get_json()["error"] and len(youtube.videos_sent) == 3
    assert pl.publish_tags("a, b ,a", True) == ["a", "b", "Shorts"] and pl.publish_tags(["Shorts", "a"], True) == ["Shorts", "a"]


def yellow(image) -> int:
    """How many pixels are the yellow of a thumbnail's words."""
    data = image.convert("RGB").tobytes()
    return sum(1 for i in range(0, len(data), 3) if data[i] > 200 and data[i + 1] > 170 and data[i + 2] < 90)


def test_a_thumbnails_words_fit_a_wide_picture_and_a_tall_one():
    blue = (40, 90, 160)
    wide = pl.thumbnail_words(Image.new("RGB", (1280, 720), blue), "Why sunsets are red")
    assert wide.size == (1280, 720) and yellow(wide) > 5000
    assert wide.getpixel((1270, 10)) == blue and wide.getpixel((2, 700))[2] < 60, "the fade comes from the left, under the words"
    # A tall picture is narrow: the fade comes from the bottom, the words stand above it, and wide letters shrink so
    # that no line reaches the right edge
    tall = pl.thumbnail_words(Image.new("RGB", (720, 1280), blue), "WWWWWWWWWWW MMMMMMMMMMM")
    assert tall.size == (720, 1280) and yellow(tall) > 5000
    assert tall.getpixel((360, 5)) == blue and tall.getpixel((700, 1275))[2] < 60
    edge = tall.crop((680, 0, 720, 1280))
    assert yellow(edge) == 0, "no letter is cut at the right edge"
    rows = [y for y in range(0, 1280, 4) if yellow(tall.crop((0, y, 720, y + 1)))]
    assert rows and min(rows) > 640 and max(rows) < 1200, "the words are in the lower half, clear of the bottom edge"
    assert yellow(pl.thumbnail_words(Image.new("RGB", (720, 1280), blue), "")) == 0


@needs_ffmpeg
def test_an_exports_thumbnail_gets_the_edits_words_at_its_moment(client, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Thumbnail words")
    url = f"/api/projects/{slug}/editor"
    doc = client.get(url).get_json()["doc"]
    doc["clips"] = [{"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 60},
                    {"id": "t2", "track": "title", "text": "Goodbye", "start": 60, "len": 30}]
    assert client.put(url, json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    assert client.get(f"/api/projects/{slug}").get_json()["thumbnail_url"] is None, "no export yet: no picture"
    # An edit that keeps no words and no moment: the export's own frame, a third of the way in, and nothing recorded
    e = exported(client, slug, "16:9", False)
    folder = pl.export_dir(p, e["id"])
    thumb, one = folder / "thumbnail.jpg", client.get(f"{url}/exports/{e['id']}").get_json()
    with Image.open(thumb) as image:
        assert image.size == (640, 360) and yellow(image) < 50
    assert not (folder / "thumbnail.json").exists()
    state = one["thumbnail"]
    assert abs(state["length"] - 3) < 0.25 and abs(state["second"] - state["length"] / 3) < 0.01
    assert state == {"text": "", "at": None, "second": state["second"], "length": state["length"], "outdated": False, "changes": []}
    # A video without a rendered thumbnail of its own shows its newest export's: on its page and on its card
    assert client.get(f"/api/projects/{slug}").get_json()["thumbnail_url"] == one["thumbnail_url"]
    card = next(v for v in client.get("/api/projects").get_json() if v["slug"] == slug)
    assert card["thumbnail_url"] == one["thumbnail_url"] and f"/editor/exports/{e['id']}/thumbnail.jpg" in card["thumbnail_url"]
    # Save and update: the words and the moment are kept with the edit, and the picture is made again with them,
    # 1280 pixels wide as YouTube takes one
    r = client.post(f"{url}/exports/{e['id']}/thumbnail", headers=H, json={"text": "  Hello   there ", "at": 2.5})
    assert r.status_code == 200, r.get_json()
    shown = r.get_json()
    assert (shown["details"]["thumbnail_text"], shown["details"]["thumbnail_at"]) == ("Hello there", 2.5) and shown["id"] == e["id"]
    assert shown["thumbnail"] == dict(state, text="Hello there", at=2.5, second=2.5)
    assert shown["thumbnail_url"] != one["thumbnail_url"], "the browser is given the new picture"
    with Image.open(thumb) as image:
        assert image.size == (1280, 720) and yellow(image) > 5000
    made = pl.load_json(folder / "thumbnail.json")
    assert (made["text"], made["at"]) == ("Hello there", 2.5) and made["made"] and not (folder / "thumbnail.new.jpg").exists()
    # The edit's words or its moment change: this export's thumbnail is out of date, and says with what
    keep = lambda **b: client.put(f"{url}/details", headers=H, json=dict(b, export=e["id"])).get_json()["thumbnail"]   # noqa: E731
    assert keep(thumbnail_text="New words") == dict(shown["thumbnail"], outdated=True, changes=["Thumbnail text changed"])
    assert keep(thumbnail_at=None)["changes"] == ["Thumbnail text changed", "The moment it is taken from changed"]
    # The next export is made with them by itself, here a tall one; and its log says so
    tall = exported(client, slug, "9:16", False)
    assert pl.thumbnail_made(p, tall["id"]) == {"text": "New words", "at": None}
    with Image.open(pl.export_dir(p, tall["id"]) / "thumbnail.jpg") as image:
        assert image.size == (720, 1280) and yellow(image) > 3000
    shown = client.get(f"{url}/exports/{tall['id']}").get_json()
    assert shown["thumbnail"]["outdated"] is False and shown["thumbnail"]["text"] == "New words"
    assert "Thumbnail made with the edit's thumbnail text and moment" in (p / "activity.log").read_text(encoding="utf-8")
    assert f"/editor/exports/{tall['id']}/thumbnail.jpg" in client.get(f"/api/projects/{slug}").get_json()["thumbnail_url"]
    # A moment past the end is kept as asked and read just before the end
    r = client.post(f"{url}/exports/{tall['id']}/thumbnail", headers=H, json={"at": 99})
    assert r.status_code == 200, r.get_json()
    state = r.get_json()["thumbnail"]
    assert state["at"] == 99 and state["second"] == round(state["length"] - 0.2, 3) and state["text"] == "New words"
    # Without words and without a moment it is the export's own frame again, at the export's size
    r = client.post(f"{url}/exports/{tall['id']}/thumbnail", headers=H, json={"text": "", "at": None})
    assert r.get_json()["thumbnail"]["text"] == "" and r.get_json()["details"]["thumbnail_text"] == ""
    with Image.open(pl.export_dir(p, tall["id"]) / "thumbnail.jpg") as image:
        assert image.size == (360, 640) and yellow(image) < 50
    # A larger export (TASK-140): its thumbnail is at most 1280 pixels on its longer side, with words and without.
    # A "4K" export of the tests' small canvas is 1280 by 720, and gets the edit's words by itself
    assert client.put(f"{url}/details", headers=H, json={"thumbnail_text": "Big picture"}).status_code == 200
    earlier = {x["id"] for x in client.get(f"{url}/exports").get_json()}
    run_job(client, slug, action="editor_export", layout="16:9", size="4K", range="all", captions=False)
    big = next(x for x in client.get(f"{url}/exports").get_json() if x["id"] not in earlier)
    assert (big["size"], big["width"], big["height"]) == ("2160p", 1280, 720) and pl.thumbnail_made(p, big["id"])["text"] == "Big picture"
    with Image.open(pl.export_dir(p, big["id"]) / "thumbnail.jpg") as image:
        assert image.size == (1280, 720) and yellow(image) > 5000
    # An export whose record says more pixels than 1280 has its frame brought down, with words and as its own frame
    pl.save_export(p, dict(pl.load_export(p, e["id"]), width=2560, height=1440))
    for words in ("Big picture", ""):
        r = client.post(f"{url}/exports/{e['id']}/thumbnail", headers=H, json={"text": words, "at": None})
        assert r.status_code == 200, r.get_json()
        with Image.open(thumb) as image:
            assert image.size == (1280, 720) and (yellow(image) > 5000) is bool(words), words
    # An export that is on YouTube keeps the thumbnail it was uploaded with, and so does one whose upload is not settled
    for status, says in (("uploaded", "on YouTube with the thumbnail it was uploaded with"), ("unknown", "answer never came")):
        pl.save_publish(p, tall["id"], {"status": status, "url": "https://youtu.be/abc"})
        r = client.post(f"{url}/exports/{tall['id']}/thumbnail", headers=H, json={"text": "Later words"})
        assert r.status_code == 409 and says in r.get_json()["error"], r.get_json()
    pl.publish_path(p, tall["id"]).unlink()
    assert pl.edit_details(p)["thumbnail_text"] == "", "a refused request keeps nothing"
    # Refused: an unknown export, one that is not finished, a moment that is no number; and a change needs the header
    assert client.post(f"{url}/exports/r1-16x9-nope/thumbnail", headers=H, json={}).status_code == 404
    pl.save_export(p, dict(pl.load_export(p, e["id"]), status="rendering"))
    r = client.post(f"{url}/exports/{e['id']}/thumbnail", headers=H, json={})
    assert r.status_code == 400 and "finished export" in r.get_json()["error"]
    assert client.get(f"{url}/exports/{e['id']}").get_json()["thumbnail"] is None
    r = client.post(f"{url}/exports/{tall['id']}/thumbnail", headers=H, json={"at": "soon"})
    assert r.status_code == 400 and "number of seconds" in r.get_json()["error"]
    assert client.post(f"{url}/exports/{tall['id']}/thumbnail", json={}).status_code == 403
    # A thumbnail that cannot be made leaves the export finished with its own frame
    monkeypatch.setattr(pl, "export_thumbnail", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no frame")))
    pl.save_details(p, {"thumbnail_text": "Words"})
    assert pl.dress_thumbnail(p, tall["id"]) is False and pl.load_export(p, tall["id"])["status"] == "done"


def test_a_scripted_videos_own_thumbnail_comes_first(client, fakes):
    slug, p = new_project(client, "Thumbnail of its own")
    assert pl.newest_thumbnail(p) is None
    folder = pl.exports_dir(p) / "r1-16x9-20260101-000000"
    folder.mkdir(parents=True)
    Image.new("RGB", (64, 36), "navy").save(folder / "thumbnail.jpg")
    assert pl.newest_thumbnail(p) is None, "a folder without its record is no export"
    pl.save_json(folder / "export.json", {"id": folder.name, "status": "rendering", "started": "2026-01-01T00:00:00"})
    assert pl.newest_thumbnail(p) is None, "an unfinished export has no picture to show"
    pl.save_json(folder / "export.json", {"id": folder.name, "status": "done", "started": "2026-01-01T00:00:00"})
    newer = pl.exports_dir(p) / "r2-16x9-20260102-000000"
    newer.mkdir()
    Image.new("RGB", (64, 36), "maroon").save(newer / "thumbnail.jpg")
    pl.save_json(newer / "export.json", {"id": newer.name, "status": "done", "started": "2026-01-02T00:00:00"})
    assert pl.newest_thumbnail(p) == newer / "thumbnail.jpg"
    state = client.get(f"/api/projects/{slug}").get_json()
    assert f"/editor/exports/{newer.name}/thumbnail.jpg" in state["thumbnail_url"]
    assert state["thumbnail_of_export"] is True, "the Video tab's Thumbnail panel does not show it as the video's own"
    # Once the video has a rendered thumbnail of its own, that is the one shown
    Image.new("RGB", (64, 36), "green").save(p / "thumbnail.jpg")
    state = client.get(f"/api/projects/{slug}").get_json()
    assert state["thumbnail_url"].startswith(f"/files/{slug}/thumbnail.jpg") and state["thumbnail_of_export"] is False


def test_details_that_cannot_be_read_are_kept_and_never_written_over(client):
    slug, p = animation(client, "Details kept aside")
    path = p / "editor" / "details.json"
    for text in ("{ not json", "[1, 2]"):
        path.write_text(text, encoding="utf-8")
        assert pl.edit_details(p)["title"] == ""
        assert pl.save_details(p, {"title": "A new title"})["title"] == "A new title"
        [aside] = path.parent.glob("details.unreadable-*.json")
        assert aside.read_text(encoding="utf-8") == text and pl.load_json(path) == {"title": "A new title"}
        aside.unlink()


def test_the_publish_screen_keeps_the_details_and_makes_the_thumbnail():
    web = Path(pl.__file__).parent / "webui"
    editor_js, app_js, css = ((web / name).read_text(encoding="utf-8") for name in ("editor.js", "app.js", "editor.css"))
    for text in ("keepDetails({ title: pub.title })", "keepDetails({ description: pub.description })", "keepDetails({ tags: tagList(typed) })",
                 'class: "ed-pub-tags"', "tags: tagList(pub.tags),", "this.thumbnailCard(pub)", 'class: "ed-thumb-text"', 'class: "ed-thumb-at"',
                 "async updateThumbnail()", "/thumbnail`", "`${this.base}/details`", "Save and update", "Update the thumbnail to include:",
                 "episodeOffer(pub)", "are kept with this edit as you change them", "this.keepTyped(this.pub)"):
        assert text in editor_js, text
    assert "p.thumbnail_url && !p.thumbnail_of_export" in app_js and "st.data.problem" in app_js
    assert "episode: () =>" in app_js and "seriesLogic: () => S.seriesLogic" in app_js
    assert ".ed-thumb-big" in css and ".ed-pub-thumbnail" in css
