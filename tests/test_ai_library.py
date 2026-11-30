"""AI visuals made for one video can be picked in another: listed from every project, copied in when used."""
from __future__ import annotations

import pipeline as pl
from helpers import H, new_project, png_bytes, project, run_job


def made_in(P, gid, kind="image", prompt="A lava river at night"):
    """An AI image already generated (and paid for) in project P."""
    folder = P / "ai"
    folder.mkdir(exist_ok=True)
    (folder / f"{gid}.jpg").write_bytes(png_bytes((200, 60, 20)))
    item = {"id": f"ai:{gid}", "kind": kind, "file": f"{gid}.jpg", "thumb": f"{gid}.jpg", "prompt": prompt,
            "model": "fal-ai/flux-2-pro", "created": "2026-11-20T10:00:00", "source": "ai", "provider": "AI (fal.ai)",
            "credit": "AI-generated image (fal-ai/flux-2-pro via fal.ai)", "fal_url": f"https://v3.fal.media/files/{gid}.jpg"}
    pl.save_json(folder / "index.json", pl.ai_items(P) + [item])
    return item


OURS = {"ai:aaa111", "ai:bbb222"}


def ours(r):
    """The results this test made (other tests' videos share the projects folder)."""
    return [c for c in r.get_json()["results"] if c["id"] in OURS]


def test_ai_visuals_from_other_videos_can_be_listed_and_picked(client, fakes):
    a_slug, A = new_project(client, "Volcanoes of Iceland")
    b_slug, B = new_project(client, "Deep sea vents")
    made_in(A, "aaa111")
    made_in(B, "bbb222", prompt="Black smokers on the sea floor")
    url = f"/api/projects/{b_slug}/scenes/0/candidates?source=ai"
    # By default the picker lists this video's own; "all" adds the other videos' (marked with where they came from)
    assert [c["id"] for c in client.get(url).get_json()["results"]] == ["ai:bbb222"]
    r = ours(client.get(url + "&scope=all"))
    assert [c["id"] for c in r] == ["ai:bbb222", "ai:aaa111"]   # this video's first
    other = r[1]
    assert other["project"] == project(client, a_slug)["script"]["title"] and other["thumb"].startswith(f"/files/{a_slug}/ai/")
    assert client.get(other["thumb"]).status_code == 200
    assert r[0]["project"] is None

    # Picking one copies it into this video (so the video keeps working if the other is deleted) and costs nothing
    run_job(client, b_slug, action="pick_visual", scene=0, candidate="ai:aaa111", query="")
    copied = next(i for i in pl.ai_items(B) if i["id"] == "ai:aaa111")
    assert copied["copied_from"] == a_slug and (B / "ai" / "aaa111.jpg").read_bytes() == (A / "ai" / "aaa111.jpg").read_bytes()
    m = pl.load_json(B / "assets.json")
    assert m[0]["id"] == "ai:aaa111" and m[0]["source"] == "ai" and m[0]["path"].startswith(str(B))
    assert [i["id"] for i in pl.ai_items(A)] == ["ai:aaa111"] and not [c for c in pl.load_costs(B) if c["service"] == "fal.ai"]
    # It is listed once from then on, as this video's own
    r = ours(client.get(url + "&scope=all"))
    assert [(c["id"], c["project"]) for c in r] == [("ai:aaa111", None), ("ai:bbb222", None)]
    # A third video sees each picture once, even though two videos now have it
    c_slug, C = new_project(client, "Glaciers")
    ids = [c["id"] for c in ours(client.get(f"/api/projects/{c_slug}/scenes/0/candidates?source=ai&scope=all"))]
    assert sorted(ids) == ["ai:aaa111", "ai:bbb222"]
    # Only pictures that are really in another video's ai folder can be picked
    assert client.post(f"/api/projects/{c_slug}/jobs", headers=H, json={
        "action": "pick_visual", "scene": 0, "candidate": "ai:nothere"}).status_code == 400


def test_a_broken_entry_in_another_video_is_skipped(client, fakes):
    a_slug, A = new_project(client, "Comets")
    b_slug, B = new_project(client, "Meteors")
    made_in(A, "ccc333")
    items = pl.ai_items(A)
    items.append(dict(items[0], id="ai:ddd444", file="../../secret.jpg"))   # names a file outside its ai folder
    items.append(dict(items[0], id="ai:eee555", file="gone.jpg"))           # its file was deleted
    pl.save_json(A / "ai" / "index.json", items)
    r = client.get(f"/api/projects/{b_slug}/scenes/0/candidates?source=ai&scope=all").get_json()
    ids = [c["id"] for c in r["results"]]   # (other tests' videos share the projects folder)
    assert "ai:ccc333" in ids and "ai:ddd444" not in ids and "ai:eee555" not in ids
    assert client.post(f"/api/projects/{b_slug}/jobs", headers=H, json={
        "action": "pick_visual", "scene": 0, "candidate": "ai:ddd444"}).status_code == 400
