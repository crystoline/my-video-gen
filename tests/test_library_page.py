"""The library on a page of its own (TASK-133): a picture and a 3D character kept with no video behind them, an item
renamed and noted, an item's file replaced where it is (its id, name and voice kept), and the videos that use an
item. Blender's reading of a model is the stand-in of test_scene3d_models; each test has a library of its own."""
from __future__ import annotations

import io

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, fake_blender, project, wait
from test_library import animation, rgba_png
from test_scene3d_edit import shot
from test_scene3d_models import ROBOT_GLB, add, edit, glb, models, scenes3d   # noqa: F401 (scenes3d is a fixture)

NO_3D = "Switch 3D scenes on in Settings → 3D scenes."
CALM = {"id": "minimax:Calm_Woman", "name": "Calm Woman"}
FORM = "multipart/form-data"


@pytest.fixture
def shelf(monkeypatch, tmp_path):
    """A library of this test's own (the tests otherwise share one): its folder."""
    monkeypatch.setenv("LIBRARY_DIR", str(tmp_path / "library"))
    pl.configure()
    return tmp_path / "library"


def jpg_bytes(size=(40, 20)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(buf, "JPEG")
    return buf.getvalue()


def picture(client, data: bytes, filename: str, **form):
    return client.post("/api/library/pictures", headers=H, content_type=FORM,
                       data=dict(form, file=(io.BytesIO(data), filename)))


def model(client, **form):
    return client.post("/api/library/models", data=form, headers=H, content_type=FORM)


def replace(client, item_id: str, data: bytes, filename: str):
    return client.post(f"/api/library/{item_id}/file", headers=H, content_type=FORM,
                       data={"file": (io.BytesIO(data), filename)})


def files(folder) -> list[str]:
    """Every file under the library's folder but its index, by its path from there."""
    return sorted(f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file() and f.name != "index.json")


def says(r, status: int = 400) -> str:
    assert r.status_code == status, r.get_json()
    return r.get_json()["error"]


def test_a_picture_is_kept_with_no_video_behind_it_and_joins_an_edit(client, shelf):
    r = picture(client, rgba_png(), "pip the fox.png")
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    iid = item["id"]
    assert item["kind"] == "character" and item["name"] == "pip the fox" and item["alpha"] and item["note"] == ""
    assert item["project"] is None and item["project_title"] == "" and (item["width"], item["height"]) == (64, 32)
    assert item["prov"] == {"provider": "Your file", "chosen": "upload", "text": "Your drawing · original"}
    assert iid.startswith("lib-") and item["file"] == f"{iid}.png" and item["thumb"] == f"thumbs/{iid}.png"
    assert (shelf / item["file"]).read_bytes() == rgba_png() and item["portrait_url"] is None
    assert client.get(item["thumb_url"]).status_code == 200 and client.get(item["file_url"]).status_code == 200
    listed = client.get("/api/library").get_json()
    assert [it["id"] for it in listed["items"]] == [iid] and listed["setup"] == {"model": [NO_3D]}
    # Under a name of its own; a photo keeps its background, and says so
    r = picture(client, jpg_bytes(), "IMG_0042.JPG", name="  Grandma   Rose ")
    assert r.status_code == 200, r.get_json()
    rose = r.get_json()["item"]
    assert rose["name"] == "Grandma Rose" and rose["file"] == f"{rose['id']}.jpg" and not rose["alpha"]
    assert rose["note"] == pl.NO_ALPHA_NOTE and rose["prov"]["text"] == "Your file" and (rose["width"], rose["height"]) == (40, 20)
    # What is no picture is refused by its name, and nothing of it is kept
    assert says(picture(client, b"hello", "notes.txt")) == "notes.txt is not a picture (.jpeg, .jpg, .png, .webp)"
    assert says(picture(client, b"not a picture at all", "broken.png")) == "Could not read broken as a picture (UnidentifiedImageError)"
    assert says(client.post("/api/library/pictures", headers=H, content_type=FORM, data={})) == "Choose a picture"
    assert files(shelf) == sorted([item["file"], rose["file"], item["thumb"], rose["thumb"]])
    # Into a video's edit as its own copy: from the library, since no video is behind it
    slug, p = animation(client, "Pip's first video")
    r = client.post(f"/api/projects/{slug}/editor/library", json={"item": iid}, headers=H)
    assert r.status_code == 200, r.get_json()
    aid = r.get_json()["asset"]
    copy = r.get_json()["doc"]["assets"][aid]
    assert copy["meta"] == "Character · from the library" and copy["prov"]["library"] == iid
    assert copy["prov"].get("from_project") is None and (p / copy["file"]).read_bytes() == rgba_png()
    # The videos that use it
    assert client.get(f"/api/library/{iid}/uses").get_json() == {
        "uses": [{"slug": slug, "title": "Pip's first video", "copies": 1, "scenes": []}]}
    assert client.get(f"/api/library/{rose['id']}/uses").get_json() == {"uses": []}
    assert says(client.get("/api/library/lib-nope/uses")) == "That library item no longer exists"
    # Its name and its note; the video's copy keeps the name it has
    r = client.put(f"/api/library/{iid}", json={"name": "  Pip   the fox ", "note": " wears a  red scarf "}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert (r.get_json()["item"]["name"], r.get_json()["item"]["note"]) == ("Pip the fox", "wears a red scarf")
    assert {it["name"] for it in r.get_json()["library"]["items"]} == {"Pip the fox", "Grandma Rose"}
    r = client.put(f"/api/library/{iid}", json={"note": ""}, headers=H)
    assert (r.get_json()["item"]["name"], r.get_json()["item"]["note"]) == ("Pip the fox", "")
    r = client.put(f"/api/library/{iid}", json={"name": "x" * 200}, headers=H)
    assert r.get_json()["item"]["name"] == "x" * 80
    assert says(client.put(f"/api/library/{iid}", json={"name": "   "}, headers=H)) == "Give it a name"
    assert says(client.put("/api/library/lib-nope", json={"name": "Nobody"}, headers=H)) == "That library item no longer exists"
    assert pl.library_item(iid)["name"] == "x" * 80 and pl.load_document(p)["assets"][aid]["name"] == "pip the fox"


def test_a_pictures_file_is_replaced_where_it_is(client, shelf):
    item = picture(client, rgba_png(), "Pip.png").get_json()["item"]
    iid = item["id"]
    assert client.put(f"/api/library/{iid}/voice", json={"voice": CALM["id"], "name": CALM["name"]}, headers=H).status_code == 200
    slug, p = animation(client, "Pip before the new picture")
    r = client.post(f"/api/projects/{slug}/editor/library", json={"item": iid}, headers=H)
    copy = p / r.get_json()["doc"]["assets"][r.get_json()["asset"]]["file"]
    index = pl.library_index()   # (as a picture drawn in the app has: its drawing beside it)
    next(it for it in index if it["id"] == iid)["drawing"] = f"{iid}.drawing.json"
    pl.save_library_index(index)
    (shelf / f"{iid}.drawing.json").write_text("{}", encoding="utf-8")
    # A photo in its place: the same item, with what the new file is
    r = replace(client, iid, jpg_bytes(), "new look.jpeg")
    assert r.status_code == 200, r.get_json()
    new = r.get_json()["item"]
    assert new["id"] == iid and new["name"] == "Pip" and new["voice"] == CALM and new["created"] == item["created"]
    assert new["file"] == f"{iid}.jpeg" and (new["width"], new["height"]) == (40, 20) and not new["alpha"]
    assert new["note"] == pl.NO_ALPHA_NOTE and new["updated"] and "drawing" not in new
    assert new["prov"] == dict(item["prov"], text="Your file") and new["file_url"] != item["file_url"]
    assert files(shelf) == [f"{iid}.jpeg", f"thumbs/{iid}.png"], "the old picture and its drawing are gone"
    with Image.open(shelf / new["thumb"]) as thumb:
        assert thumb.size == (40, 20)
    assert [it["id"] for it in r.get_json()["library"]["items"]] == [iid]
    assert copy.read_bytes() == rgba_png(), "the video keeps the copy it has"
    # A note of the creator's own stays, whatever the new file is
    client.put(f"/api/library/{iid}", json={"note": "the old Pip"}, headers=H)
    new = replace(client, iid, rgba_png((30, 30)), "Pip again.png").get_json()["item"]
    assert new["note"] == "the old Pip" and new["alpha"] and new["file"] == f"{iid}.png" and new["prov"]["text"] == "Your drawing · original"
    assert files(shelf) == [f"{iid}.png", f"thumbs/{iid}.png"]
    # A file that cannot be read leaves the item as it was
    was = (shelf / new["file"]).read_bytes()
    assert says(replace(client, iid, b"not a picture", "broken.png")) == "Could not read Pip as a picture (UnidentifiedImageError)"
    assert says(replace(client, iid, b"hello", "notes.txt")) == "notes.txt is not a picture (.jpeg, .jpg, .png, .webp)"
    assert says(client.post(f"/api/library/{iid}/file", headers=H, content_type=FORM, data={})) == "Choose a picture"
    assert (shelf / new["file"]).read_bytes() == was and files(shelf) == [f"{iid}.png", f"thumbs/{iid}.png"]
    assert pl.library_item(iid) == {k: v for k, v in new.items() if not k.endswith("_url")}
    # Only a picture or a 3D character has a file to replace
    index = pl.library_index()
    index.append({"id": "lib-clip", "kind": "render", "name": "A clip", "file": "lib-clip.mp4", "created": "2026-01-01T00:00:00"})
    pl.save_library_index(index)
    assert says(replace(client, "lib-clip", rgba_png(), "Pip.png")) == pl.NO_FILE_TO_REPLACE
    assert says(replace(client, "lib-nope", rgba_png(), "Pip.png")) == "That library item no longer exists"


def test_a_3d_character_is_only_added_when_3d_scenes_are_ready(client, shelf, monkeypatch, tmp_path):
    assert says(model(client, file=glb(), licence="own"), 409) == NO_3D
    monkeypatch.setenv("SCENES_3D", "on")
    pl.configure()
    missing = says(model(client, file=glb(), licence="own"), 409)
    assert "BLENDER_PATH points to" in missing and client.get("/api/library").get_json()["setup"] == {"model": [missing]}
    assert not (shelf / "uploads").exists(), "asked before the file is taken"
    monkeypatch.setenv("BLENDER_PATH", str(fake_blender(tmp_path / "b")))
    pl.configure()
    assert client.get("/api/library").get_json()["setup"] == {"model": []}


def test_a_3d_character_is_added_by_a_job_of_no_video_and_a_scene_casts_it(client, fakes, shelf, scenes3d, monkeypatch):
    # Asked before anything is kept: how it may be used, the credit's line, the kind of file
    for form, why in (({"file": glb()}, "Say how the model may be used"),
                      ({"file": glb(), "licence": "credit"}, "Give the credit's line"),
                      ({"file": glb("Fox.fbx"), "licence": "own"}, "A 3D character is a .glb file"),
                      ({"licence": "own"}, "Choose a .glb file")):
        assert why in says(model(client, **form)), why
    assert files(shelf) == [] and scenes3d == []
    # Read by Blender in a job that belongs to no video, named after its file
    r = model(client, file=glb("Kofi.glb"), licence="credit", credit="  Kofi by  Ada (CC BY 4.0) ")
    assert r.status_code == 200, r.get_json()
    queued = r.get_json()
    assert (queued["project"], queued["action"], queued["label"]) == (None, "library_model", "Add the 3D character Kofi to the library")
    job = wait(client, queued["id"])
    assert any("Library: added the 3D character Kofi (lib-" in line and "14 clips (Dance, " in line for line in job["lines"])
    assert len(scenes3d) == 1
    [item] = client.get("/api/library").get_json()["items"]
    iid = item["id"]
    assert item["kind"] == "model" and item["name"] == "Kofi" and item["project"] is None and item["project_title"] == ""
    assert len(item["clips"]) == 14 and item["expressions"] == ["Angry", "Surprised", "Sad"]
    assert files(shelf) == sorted([f"{iid}.glb", f"{iid}.model.json", f"{iid}.png", f"thumbs/{iid}.png"]), "the upload is not kept twice"
    assert (shelf / f"{iid}.glb").read_bytes() == ROBOT_GLB.read_bytes()
    with Image.open(shelf / item["thumb"]) as thumb, Image.open(shelf / item["portrait"]) as portrait:
        assert thumb.size == (192, 192) and portrait.size == (512, 512)
    assert client.get(item["portrait_url"]).status_code == 200 and client.get(item["thumb_url"]).status_code == 200
    assert item["file_url"].startswith(f"/library/{iid}.glb?v=")
    # How it may be used is kept as an edit keeps it for the same file
    slug, p = edit(client)
    add(client, slug, file=glb("Kofi.glb"), licence="credit", credit="Kofi by Ada (CC BY 4.0)")
    (_aid, (asset, _)), = models(client, slug).items()
    assert item["prov"] == asset["prov"] == {"provider": "Your file", "chosen": "upload", "license": "Free to use with credit",
                                             "credit": "Kofi by Ada (CC BY 4.0)", "text": "3D model · Kofi by Ada (CC BY 4.0)"}
    # A scene's 3D shot casts it at once, by its library id
    cast, provs = pl.library_models()
    assert "Wave" in cast[iid]["clips"] and provs[iid]["credit"] == "Kofi by Ada (CC BY 4.0)"
    script = project(client, slug)["script"]
    script["scenes"][1]["scene3d"] = shot(iid)
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    # Into a video's edit as its own copy, with its portrait as Blender drew it
    home, q = animation(client, "Kofi at the park")
    r = client.post(f"/api/projects/{home}/editor/library", json={"item": iid}, headers=H)
    assert r.status_code == 200, r.get_json()
    copy = r.get_json()["doc"]["assets"][r.get_json()["asset"]]
    assert copy["kind"] == "model" and copy["prov"]["library"] == iid and copy["meta"] == asset["meta"]
    with Image.open(pl.model_files(q, copy)[2]) as portrait:
        assert portrait.size == (512, 512), "not the library's thumbnail"
    # The videos that use it: a copy in one, cast by a scene of the other
    assert client.get(f"/api/library/{iid}/uses").get_json()["uses"] == [
        {"slug": home, "title": "Kofi at the park", "copies": 1, "scenes": []},
        {"slug": slug, "title": script["title"], "copies": 0, "scenes": [2]}]
    # Not a .glb inside, a file Blender cannot read, nothing in it: the job says so and nothing is left behind
    before = files(shelf)

    def failed(**form) -> str:
        r = model(client, **form)
        assert r.status_code == 200, r.get_json()
        return wait(client, r.get_json()["id"], "failed")["error"]

    assert failed(file=glb(data=b"<html>not a model</html>"), licence="cc0") == "Fox is not a .glb file (it does not start as one)"

    def broken(model, details, portrait=None):
        details.write_text("{}", encoding="utf-8")
        raise RuntimeError("Blender failed in inspect_model.py: the file is damaged")

    monkeypatch.setattr(pl, "inspect_model", broken)
    assert failed(file=glb(), licence="cc0") == "Could not add Fox as a 3D character (Blender failed in inspect_model.py: the file is damaged)"
    monkeypatch.setattr(pl, "inspect_model", lambda model, details, portrait=None: {"clips": [], "triangles": 0, "box": None})
    assert failed(file=glb(), licence="own", name="  Foxy ") == "Could not add Foxy as a 3D character (there is no shape in it)"
    assert files(shelf) == before and [it["id"] for it in pl.library_items()] == [iid]
    monkeypatch.setattr(pl, "MODEL_MAX_BYTES", 1000)
    assert "a 3D character can be up to" in says(model(client, file=glb(), licence="cc0"))
    assert files(shelf) == before
    # Removed: its files go, its portrait among them; the video keeps its copy, and its script still saves
    assert client.delete(f"/api/library/{iid}", headers=H).status_code == 200
    assert files(shelf) == [] and pl.model_files(q, copy)[0].is_file()
    script = project(client, slug)["script"]
    script["scenes"][0]["narration"] += " And more."
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    assert client.get(f"/api/projects/{slug}").get_json()["script"]["scenes"][1]["scene3d"]["cast"][0]["model"] == iid


def test_a_3d_characters_file_is_replaced_and_what_casts_it_follows(client, shelf, scenes3d, monkeypatch):
    r = model(client, file=glb("Mei.glb"), licence="own")
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["id"])
    [item] = client.get("/api/library").get_json()["items"]
    iid = item["id"]
    assert item["prov"]["text"] == "Your own 3D model" and len(pl.library_models()[0][iid]["clips"]) == 14
    assert client.put(f"/api/library/{iid}/voice", json={"voice": CALM["id"], "name": CALM["name"]}, headers=H).status_code == 200
    assert client.put(f"/api/library/{iid}", json={"name": "Mei the brave", "note": "ponytail"}, headers=H).status_code == 200
    was = pl.model_signature(shelf / f"{iid}.glb")
    robot = pl.load_json(ROBOT_GLB.with_suffix(".json"))

    def reads_less(model, details, portrait=None):   # (the new file: two clips, no expressions, another portrait)
        pl.save_json(details, dict(robot, clips=robot["clips"][:2], expressions=[]))
        Image.new("RGBA", (512, 512), (20, 200, 90, 255)).save(portrait)
        return pl.load_json(details)

    monkeypatch.setattr(pl, "inspect_model", reads_less)
    newer = ROBOT_GLB.read_bytes() + b"\0\0\0\0"
    r = replace(client, iid, newer, "Mei v2.glb")
    assert r.status_code == 200, r.get_json()
    queued = r.get_json()["job"]
    assert (queued["project"], queued["label"]) == (None, "Replace the file of the 3D character Mei the brave")
    wait(client, queued["id"])
    new = pl.library_item(iid)
    assert new["name"] == "Mei the brave" and new["voice"] == CALM and new["note"] == "ponytail" and new["prov"] == item["prov"]
    assert new["created"] == item["created"] and new["updated"]
    assert new["clips"] == [c["name"] for c in robot["clips"][:2]] and new["expressions"] == []
    assert (shelf / f"{iid}.glb").read_bytes() == newer and pl.model_signature(shelf / f"{iid}.glb") != was, "a scene that casts it renders anew"
    assert len(pl.library_models()[0][iid]["clips"]) == 2
    with Image.open(shelf / new["thumb"]) as thumb:
        assert thumb.getpixel((5, 5)) == (20, 200, 90, 255)
    assert files(shelf) == sorted([f"{iid}.glb", f"{iid}.model.json", f"{iid}.png", f"thumbs/{iid}.png"])
    # A new file Blender cannot read leaves the character as it was
    def broken(model, details, portrait=None):
        raise RuntimeError("Blender failed in inspect_model.py: the file is damaged")

    monkeypatch.setattr(pl, "inspect_model", broken)
    r = replace(client, iid, ROBOT_GLB.read_bytes(), "Mei v3.glb")
    job = wait(client, r.get_json()["job"]["id"], "failed")
    assert job["error"] == "Could not read the new file of Mei the brave (Blender failed in inspect_model.py: the file is damaged)"
    assert (shelf / f"{iid}.glb").read_bytes() == newer and pl.library_item(iid) == new
    assert files(shelf) == sorted([f"{iid}.glb", f"{iid}.model.json", f"{iid}.png", f"thumbs/{iid}.png"])
    # Asked before the file is taken: its kind, and 3D scenes switched on
    assert "A 3D character is a .glb file" in says(replace(client, iid, ROBOT_GLB.read_bytes(), "Mei.fbx"))
    monkeypatch.setenv("SCENES_3D", "off")
    pl.configure()
    assert says(replace(client, iid, ROBOT_GLB.read_bytes(), "Mei.glb"), 409) == NO_3D
    assert files(shelf) == sorted([f"{iid}.glb", f"{iid}.model.json", f"{iid}.png", f"thumbs/{iid}.png"])


def test_the_page_is_in_the_navigation_and_the_assistant_can_open_it(client):
    assert b'<a href="#/library" data-nav="library">Library</a>' in client.get("/").data
    script = client.get("/static/app.js").get_data(as_text=True)
    assert 'parts[0] === "library"' in script and "async function showLibrary()" in script
    assert pl.page_route(None, "#/library") == "#/library"
    with pytest.raises(pl.AssistantError, match="#/, #/queue, #/library, #/settings"):
        pl.page_route(None, "#/library/lib-1234")


def test_an_edit_started_from_a_template_counts_once_among_its_uses(client, shelf):
    from test_library import with_picture
    first, _p, _aid = with_picture(client, "The template's first video", rgba_png(), "star.png")
    r = client.post("/api/library", json={"project": first, "template": True, "name": "Star opener"}, headers=H)
    assert r.status_code == 200, r.get_json()
    template = r.get_json()["item"]
    r = client.post("/api/projects", json={"kind": "animation", "title": "The template's second video", "canvas": "9:16",
                                           "template": template["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert client.get(f"/api/library/{template['id']}/uses").get_json()["uses"] == [
        {"slug": r.get_json()["slug"], "title": "The template's second video", "copies": 1, "scenes": []}]
