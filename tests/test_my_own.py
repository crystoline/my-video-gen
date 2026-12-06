"""My own (TASK-075): the pictures and clips uploaded for scenes are kept in the video's mine/ folder, listed by the
picker (this video's, then the other videos'), used again in any scene, copied into another video when used there,
and can be taken out again. Uploads from before My own existed are picked up from the scenes."""
from __future__ import annotations

import io

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, png_bytes, project, run_job
from test_assistant import on, tool  # noqa: F401  (the Assistant switched on, and a tool run as a turn runs it)
from test_trim import red_then_blue


def upload(client, slug, scene, data: bytes, name: str, credit: str = "", shot: int = 1):
    r = client.post(f"/api/projects/{slug}/scenes/{scene}/visual", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(data), name), "credit": credit, "shot": str(shot)})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def mine(client, slug, scene=0, **args):
    r = client.get(f"/api/projects/{slug}/scenes/{scene}/candidates", query_string=dict(source="mine", **args))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def ids(listing, ours):
    """The results this test made, in order (other tests' videos share the projects folder)."""
    return [c["id"] for c in listing["results"] if c["id"] in ours]


def test_an_upload_is_kept_and_can_be_used_again_in_any_scene_and_video(client, fakes):
    a_slug, A = new_project(client, "Lava fields of Hawaii")
    lava, ash = png_bytes((200, 40, 20)), png_bytes((90, 90, 90))
    upload(client, a_slug, 0, lava, "lava-field.png", "Photo by me")
    [first] = pl.upload_items(A)
    assert first["id"].startswith("mine:") and first["kind"] == "image" and first["name"] == "lava-field.png"
    assert first["credit"] == "Photo by me" and (A / "mine" / first["file"]).read_bytes() == lava
    assert (A / "mine" / first["thumb"]).is_file() and first["thumb"] != first["file"]
    m = pl.load_json(A / "assets.json")
    assert (m[0]["id"], m[0]["source"], m[0]["chosen"], m[0]["provider"]) == (first["id"], "custom", "upload", "Your file")
    # The same file again is kept once (a new credit replaces the old one)
    upload(client, a_slug, 1, lava, "lava again.png", "Photo by me, 2026")
    assert [x["id"] for x in pl.upload_items(A)] == [first["id"]] and pl.upload_items(A)[0]["credit"] == "Photo by me, 2026"
    # Replacing a scene's upload keeps the one it replaced
    upload(client, a_slug, 0, ash, "ash.png")
    second = pl.upload_items(A)[1]
    assert pl.load_json(A / "assets.json")[0]["id"] == second["id"] and (A / "mine" / first["file"]).is_file()

    # The picker lists this video's, newest first, with where each is used; the filter matches name and credit
    r = mine(client, a_slug, 2)
    assert ids(r, {first["id"], second["id"]}) == [second["id"], first["id"]]
    c = r["results"][1]
    assert (c["provider"], c["source"], c["title"], c["used_in"], c["project"], c["rejected"]) == (
        "Your file", "custom", "lava again.png", 2, None, False)
    assert c["thumb"].startswith(f"/files/{a_slug}/mine/") and client.get(c["thumb"]).status_code == 200
    assert ids(mine(client, a_slug, 2, q="LAVA"), {first["id"], second["id"]}) == [first["id"]]
    assert ids(mine(client, a_slug, 2, q="2026 photo"), {first["id"]}) == [first["id"]]
    assert mine(client, a_slug, 2, q="glacier")["results"] == [] and mine(client, a_slug, 2, q="glacier")["query"] == "glacier"
    # Used again for scene 3: the scene's search (source and words) stays as it was, since a filter is no search
    visual = project(client, a_slug)["script"]["scenes"][2]["visual"]
    run_job(client, a_slug, action="pick_visual", scene=2, candidate=first["id"], query="lava")
    m = pl.load_json(A / "assets.json")
    assert (m[2]["id"], m[2]["source"], m[2]["chosen"], m[2]["credit"]) == (first["id"], "custom", "upload", "Photo by me, 2026")
    assert (A / "assets" / "scene_02.png").read_bytes() == lava
    assert project(client, a_slug)["script"]["scenes"][2]["visual"] == visual

    # Another video lists them under "All my videos" only, with the video they came from
    b_slug, B = new_project(client, "Volcanic islands")
    assert ids(mine(client, b_slug), {first["id"], second["id"]}) == []
    r = mine(client, b_slug, scope="all")
    assert ids(r, {first["id"], second["id"]}) == [second["id"], first["id"]]
    title = project(client, a_slug)["script"]["title"]
    assert {c["project"] for c in r["results"] if c["id"] == first["id"]} == {title}
    # Picking one copies it into that video, so it keeps working on its own; from then on it is that video's own
    run_job(client, b_slug, action="pick_visual", scene=0, candidate=first["id"], query="")
    copied = next(x for x in pl.upload_items(B) if x["id"] == first["id"])
    assert copied["copied_from"] == a_slug and (B / "mine" / copied["file"]).read_bytes() == lava
    assert pl.load_json(B / "assets.json")[0]["path"].startswith(str(B))
    r = mine(client, b_slug, scope="all")
    assert [(c["id"], c["project"]) for c in r["results"] if c["id"] in {first["id"], second["id"]}] == [
        (first["id"], None), (second["id"], title)]
    # A third video sees each once, though two videos have it
    c_slug, _ = new_project(client, "Hot springs")
    assert sorted(ids(mine(client, c_slug, scope="all"), {first["id"], second["id"]})) == sorted([first["id"], second["id"]])
    # Only a file some video really keeps can be picked
    assert client.post(f"/api/projects/{c_slug}/jobs", headers=H, json={
        "action": "pick_visual", "scene": 0, "candidate": "mine:0000000000000000"}).status_code == 400

    # Taken out of B's My own: its files go, the scene keeps its copy, and A's is listed again
    r = client.delete(f"/api/projects/{b_slug}/mine/{first['id']}", headers=H)
    assert r.status_code == 200, r.get_json()
    assert not (B / "mine" / copied["file"]).exists() and (B / "assets" / "scene_00.png").read_bytes() == lava
    assert [x["id"] for x in pl.upload_items(B)] == []
    assert [c["project"] for c in mine(client, b_slug, scope="all")["results"] if c["id"] == first["id"]] == [title]
    assert client.delete(f"/api/projects/{b_slug}/mine/{first['id']}", headers=H).status_code == 400
    # Uploaded again, it comes back
    upload(client, b_slug, 1, lava, "lava-field.png")
    assert [x["id"] for x in pl.upload_items(B)] == [first["id"]]


def test_uploads_from_before_my_own_are_picked_up_from_the_scenes(client, fakes):
    slug, P = new_project(client, "Old uploads")
    old = png_bytes((10, 120, 60))
    (P / "assets").mkdir(exist_ok=True)
    (P / "assets" / "scene_01.png").write_bytes(old)
    manifest = pl.load_manifest(P)
    while len(manifest) < 2:
        manifest.append(None)
    manifest[1] = {"kind": "image", "url": "", "id": "custom:scene_01_1764000000.png", "credit": "Drawn by my son",
                   "query": "", "source": "custom", "provider": "Your file", "chosen": "upload",
                   "path": str(P / "assets" / "scene_01.png")}
    pl.save_json(P / "assets.json", manifest)
    [item] = pl.upload_items(P)
    assert (item["name"], item["credit"], item["was"]) == ("Uploaded for scene 2", "Drawn by my son",
                                                          ["custom:scene_01_1764000000.png"])
    assert (P / "mine" / item["file"]).read_bytes() == old
    assert [x["id"] for x in pl.upload_items(P)] == [item["id"]]   # (once)
    # Taken out, it does not come back from the scene that still shows it
    assert client.delete(f"/api/projects/{slug}/mine/{item['id']}", headers=H).status_code == 200
    assert pl.upload_items(P) == [] and pl.upload_items(P) == []
    # A new upload elsewhere leaves it out too; the scene's visual changes and nothing is lost that was kept
    upload(client, slug, 1, png_bytes((250, 250, 0)), "sun.png")
    assert [x["name"] for x in pl.upload_items(P)] == ["sun.png"]
    # Uploaded again, it is kept again (once); an upload of it without a credit keeps the credit given before
    upload(client, slug, 2, old, "old again.png")
    upload(client, slug, 3, old, "old again.png")
    kept = {x["name"]: x for x in pl.upload_items(P)}
    assert sorted(kept) == ["old again.png", "sun.png"] and kept["old again.png"]["id"] == item["id"]
    assert kept["old again.png"]["was"] == ["custom:scene_01_1764000000.png"]
    upload(client, slug, 3, old, "old again.png", "Drawn by my son, aged 6")
    assert {x["credit"] for x in pl.upload_items(P) if x["id"] == item["id"]} == {"Drawn by my son, aged 6"}
    upload(client, slug, 3, old, "old again.png")
    assert {x["credit"] for x in pl.upload_items(P) if x["id"] == item["id"]} == {"Drawn by my son, aged 6"}


def test_keeping_uploads_can_be_switched_off(client, fakes):
    assert client.get("/api/status").get_json()["settings"]["KEEP_UPLOADS"] is True
    assert client.put("/api/settings", headers=H, json={"KEEP_UPLOADS": False}).status_code == 200
    assert client.get("/api/status").get_json()["settings"]["KEEP_UPLOADS"] is False
    slug, P = new_project(client, "Nothing kept")
    upload(client, slug, 0, png_bytes((1, 2, 3)), "once.png")
    assert pl.load_json(P / "assets.json")[0]["id"].startswith("custom:scene_00_")   # (as before My own)
    assert not (P / "mine").exists() and mine(client, slug)["results"] == []


@needs_ffmpeg
def test_a_clip_is_kept_with_its_length_and_a_preview(client, fakes, tmp_path):
    slug, P = new_project(client, "My clips")
    clip = red_then_blue(tmp_path / "walk.mp4", seconds=1).read_bytes()
    upload(client, slug, 0, clip, "Walk in the park.MP4", "Filmed by me")
    [item] = pl.upload_items(P)
    assert item["kind"] == "video" and item["file"].endswith(".mp4") and abs(item["duration"] - 2.0) < 0.2
    assert item["thumb"].endswith("_thumb.jpg") and (P / "mine" / item["thumb"]).is_file()
    [c] = mine(client, slug, 1)["results"]
    assert c["preview"].startswith(f"/files/{slug}/mine/{item['file']}") and c["duration"] == item["duration"]
    assert c["thumb"].startswith(f"/files/{slug}/mine/{item['thumb']}")
    run_job(client, slug, action="pick_visual", scene=1, candidate=item["id"], query="")
    assert pl.load_json(P / "assets.json")[1]["kind"] == "video" and (P / "assets" / "scene_01.mp4").read_bytes() == clip


def test_the_assistant_searches_my_own_across_videos(client, fakes, on):
    a_slug, A = new_project(client, "Assistant uploads A")
    upload(client, a_slug, 0, png_bytes((5, 5, 200)), "blue sky.png", "Photo by me")
    b_slug, _ = new_project(client, "Assistant uploads B")
    [item] = pl.upload_items(A)
    out = tool(b_slug, "search_visuals", project="", scene=1, query="blue", source="mine")
    assert out["source"] == "mine" and out["query"] == "blue"
    assert [r for r in out["results"] if r["id"] == item["id"]] == [
        {"id": item["id"], "kind": "image", "provider": "Your file", "title": "blue sky.png",
         "thumb": next(c["thumb"] for c in mine(client, b_slug, scope="all")["results"] if c["id"] == item["id"]),
         "credit": "Photo by me"}]
    assert tool(b_slug, "search_visuals", project="", scene=1, query="red", source="mine")["results"] == []
