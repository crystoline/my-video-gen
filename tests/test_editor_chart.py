"""A chart in the Editor (TASK-109): made from numbers in the edit's own size as a picture, or as a clip when it
builds up; kept beside the edit, so its dialog opens it again and draws it again in place; a picture of the edit
behind it; and the Assistant's editor_chart. Nothing is paid."""
from __future__ import annotations

import io
import re
from pathlib import Path

from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, png_bytes
from test_assistant import on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_charts import BASE, DARK, ITEMS, blueish, frame_at, marks, rgb
from test_drawing import animation
from test_editor import upload

ROOT = Path(pl.__file__).resolve().parent
BARS = [{"label": it["label"], "value": it["value"]} for it in ITEMS]


def chart(client, slug, **body):
    return client.post(f"/api/projects/{slug}/editor/chart", headers=H, json=body)


def kept(client, slug, aid):
    return client.get(f"/api/projects/{slug}/editor/chart/{aid}")


def test_a_still_chart_joins_the_edit_as_a_picture_and_is_drawn_again_in_place(client):
    slug, p = animation(client, "A chart in the edit")
    r = chart(client, slug, chart={**BASE, "animate": False})
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    aid = out["asset"]
    a = out["doc"]["assets"][aid]
    assert (a["kind"], a["alpha"], a["name"], a["width"], a["height"]) == ("image", False, "Distance from the Sun", 1920, 1080)
    assert a["meta"] == "Chart · Bars · 1920×1080" and a["prov"]["text"] == "Your chart · made from your numbers"
    assert a["prov"]["provider"] == "MyVideoGen chart" and not a["prov"].get("ai") and out["charts"] == [aid]
    with Image.open(p / a["file"]) as img:
        assert marks(img.convert("RGB")) > 3000, "the bars are drawn"
    back = kept(client, slug, aid).get_json()
    assert back["length"] is None and back["chart"] == {**pl.clean_chart(BASE), "animate": False}
    assert (p / "editor" / "charts" / f"{aid}.json").is_file() and not (p / "charts").exists()
    # Drawn again in place: its clip shows the new chart, an earlier revision keeps its file, and it stays a picture
    doc = out["doc"]
    doc["clips"].append({"id": "ch", "track": "bg", "asset": aid, "start": 0, "len": 90, "x": 50, "y": 50, "scale": 100,
                         "saved": "an-earlier-library-item"})
    assert client.put(f"/api/projects/{slug}/editor", headers=H, json={"doc": doc, "rev": doc["rev"]}).status_code == 200
    ring = {"title": "Shares", "unit": "%", "items": ITEMS, "type": "donut", "theme": "light", "animate": True}
    r = chart(client, slug, chart=ring, replace=aid, length=12)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    a2 = out["doc"]["assets"][aid]
    assert out["asset"] == aid and a2["file"] != a["file"] and (p / a["file"]).exists() and out["charts"] == [aid]
    assert (a2["kind"], a2["name"], a2["meta"], a2["added"]) == ("image", "Shares", "Chart · Ring · 1920×1080", a["added"])
    with Image.open(p / a2["file"]) as img:
        assert img.convert("RGB").getpixel((5, 5)) == rgb(pl.CHART_LOOKS["light"]["surface"])
    clip = next(c for c in out["doc"]["clips"] if c["id"] == "ch")
    assert clip["asset"] == aid and not clip.get("saved")
    back = kept(client, slug, aid).get_json()
    assert (back["chart"]["type"], back["chart"]["animate"], back["length"]) == ("donut", False, None)
    # A mistake is named and nothing is added
    count = len(out["doc"]["assets"])
    bad = chart(client, slug, chart={"title": "One", "items": ITEMS[:1]})
    assert bad.status_code == 400 and "at least two values" in bad.get_json()["error"]
    pic = upload(client, slug, png_bytes(), "sky.png").get_json()["asset"]
    for wrong in (pic, "nope"):
        bad = chart(client, slug, chart=BASE, replace=wrong)
        assert bad.status_code == 400 and "was not made as a chart here" in bad.get_json()["error"]
        assert kept(client, slug, wrong).status_code == 400
    doc = client.get(f"/api/projects/{slug}/editor").get_json()
    assert len(doc["doc"]["assets"]) == count + 1 and doc["charts"] == [aid]


def test_a_chart_in_an_upright_edit_and_what_settings_decide(client, fakes):
    r = client.post("/api/projects", json={"kind": "animation", "title": "Upright chart", "canvas": "9:16"}, headers=H)
    slug = r.get_json()["slug"]
    assert client.put("/api/settings", headers=H, json={"CHART_ANIMATE": False}).status_code == 200
    out = chart(client, slug, chart={**BASE, "type": "column"}).get_json()
    a = out["doc"]["assets"][out["asset"]]
    assert (a["kind"], a["width"], a["height"], a["meta"]) == ("image", 1080, 1920, "Chart · Columns · 1080×1920")
    assert kept(client, slug, out["asset"]).get_json()["chart"]["animate"] is False, "kept as it was made, whatever Settings say later"
    # How long a chart's clip is: as asked within 2 to 60 s, never shorter than its build, 8 s unless said
    quick, slow = pl.clean_chart({**BASE, "seconds": 1}), pl.clean_chart({**BASE, "seconds": 6})
    assert [pl.chart_length(x, quick) for x in (None, 0, "x", 1, 5.04, 500, float("nan"))] == [8.0, 8.0, 8.0, 2.0, 5.0, 60.0, 8.0]
    assert pl.chart_length(2, slow) == 6.9
    # No edit, no chart
    video, _ = new_project(client, "A video without an edit")
    bad = chart(client, video, chart=BASE)
    assert bad.status_code == 400 and "has no edit yet" in bad.get_json()["error"]


@needs_ffmpeg
def test_a_chart_that_builds_up_joins_the_edit_as_a_clip(client, tmp_path):
    slug, p = animation(client, "A chart that builds up")
    r = chart(client, slug, chart={**BASE, "animate": True, "seconds": 1}, length=3)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    aid = out["asset"]
    a = out["doc"]["assets"][aid]
    assert (a["kind"], a["width"], a["height"], a["audio"]) == ("video", 1920, 1080, False) and abs(a["frames"] - 3 * pl.FPS) <= 2
    assert a["meta"] == "Chart · Bars · builds up · 0:03" and out["charts"] == [aid]
    back = kept(client, slug, aid).get_json()
    assert back["length"] == 3.0 and back["chart"]["animate"] is True and back["chart"]["seconds"] == 1.0
    start, whole = frame_at(p / a["file"], 0.1, tmp_path / "a.png"), frame_at(p / a["file"], 2.5, tmp_path / "b.png")
    assert blueish(start) < 200 and blueish(whole) > 5000, "it starts with nothing of its values and ends whole"
    pl.wait_derived()
    proxy = pl.proxy_path(p, aid)
    small = proxy.read_bytes()
    # Drawn again with other numbers and no length: the same clip length; asked to be still, it stays a clip
    r = chart(client, slug, chart={**BASE, "title": "Again", "animate": False, "seconds": 1}, replace=aid)
    assert r.status_code == 200, r.get_json()
    a2 = r.get_json()["doc"]["assets"][aid]
    pl.wait_derived()
    assert proxy.read_bytes() != small, "the preview's small copy is made again from the new chart"
    assert (a2["kind"], a2["name"]) == ("video", "Again") and abs(a2["frames"] - 3 * pl.FPS) <= 2 and a2["file"] != a["file"]
    back = kept(client, slug, aid).get_json()
    assert back["length"] == 3.0 and back["chart"]["animate"] is True
    pl.wait_derived()   # (the clips' proxies finish before the test's files go)


def test_a_picture_of_the_edit_goes_behind_a_chart(client):
    slug, p = animation(client, "A chart over a picture")
    pic = upload(client, slug, png_bytes((200, 40, 40)), "red.png").get_json()["asset"]
    r = client.post(f"/api/projects/{slug}/chart/background", headers=H, json={"asset": pic})
    assert r.status_code == 200, r.get_json()
    name = r.get_json()["background"]
    assert re.fullmatch(r"bg_[0-9a-f]{12}\.jpg", name) and (p / "charts" / name).is_file()
    out = chart(client, slug, chart={**BASE, "animate": False, "background": name}).get_json()
    a = out["doc"]["assets"][out["asset"]]
    with Image.open(p / a["file"]) as img:
        corner = img.convert("RGB").getpixel((6, 6))
    assert corner != rgb(DARK["surface"]) and corner[0] > corner[1] + 20, "the picture, dimmed, is behind the card"
    assert kept(client, slug, out["asset"]).get_json()["chart"]["background"] == name
    # A chart is not a background, and neither is something that is not in the edit
    bad = client.post(f"/api/projects/{slug}/chart/background", headers=H, json={"asset": out["asset"]})
    assert bad.status_code == 400 and "is a chart itself" in bad.get_json()["error"]
    bad = client.post(f"/api/projects/{slug}/chart/background", headers=H, json={"asset": "nope"})
    assert bad.status_code == 400 and "Choose a picture or a clip of this edit" in bad.get_json()["error"]


def test_the_assistant_makes_a_chart_for_the_edit_and_draws_it_again(client, on):
    ani, p = animation(client, "A chart from the chat")
    base = dict(project="", title="Distance from the Sun", unit="million km", bars=BARS)
    out = tool(ani, "editor_chart", **base, asset="", kind="column", look="light", build="off", seconds=0, length=0,
               background="#102030")
    aid = out["asset"]
    assert out["kind"] == "image" and out["editor_changed"] == ani and "seconds" not in out
    assert out["done"] == "the edit: chart “Distance from the Sun” made (3 columns, on #102030, still; a picture)"
    assert f"asset: {aid}" in out["next"] and "editor_apply" in out["next"] and "length" in out["next"]
    doc = client.get(f"/api/projects/{ani}/editor").get_json()
    assert doc["charts"] == [aid] and doc["doc"]["assets"][aid]["meta"] == "Chart · Columns · 1920×1080"
    # Claude places it, and reads it back
    placed = tool(ani, "editor_apply", project="", ops=[{"op": "add", "track": "bg", "start": 0, "length": 4, "asset": aid}])
    assert "Distance from the Sun added at 0 s" in placed["done"]
    summary = tool(ani, "editor_summary", project="")
    assert summary["charts"] == [{"id": aid, "name": "Distance from the Sun", "chart": "3 columns, on #102030, still",
                                  "picture": True}]
    # Drawn again in place: nulls are the defaults; asked to build up, it stays the picture its clip shows
    first = doc["doc"]["assets"][aid]["file"]
    again = tool(ani, "editor_chart", **dict(base, title="Farther out"), asset=aid, kind=None, look=None, build="on",
                 seconds=None, length=None, background=None)
    assert again["asset"] == aid and again["kind"] == "image"
    assert again["done"] == "the edit: chart “Farther out” drawn again (3 bars, still; a picture)"
    assert "It stays a picture" in again["note"] and "clips on the timeline show the new chart" in again["next"]
    now = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    assert now["assets"][aid]["file"] != first and now["assets"][aid]["name"] == "Farther out"
    assert tool(ani, "undo", project="", change=again["change"])["undone"] == again["change"]
    assert client.get(f"/api/projects/{ani}/editor").get_json()["doc"]["assets"][aid]["file"] == first
    # A picture of the edit behind it, kept for the video's charts
    pic = upload(client, ani, png_bytes((200, 40, 40)), "red.png").get_json()["asset"]
    over = tool(ani, "editor_chart", **base, asset="", kind="pie", look="", build="off", seconds=0, length=0, background=pic)
    assert "(a pie of 3 parts, over a picture, still; a picture)" in over["done"]
    behind = kept(client, ani, over["asset"]).get_json()["chart"]["background"]
    assert re.fullmatch(r"bg_[0-9a-f]{12}\.jpg", behind) and (p / "charts" / behind).is_file()
    named = tool(ani, "editor_chart", **base, asset=over["asset"], kind="pie", look="", build="", seconds=0, length=0,
                 background=behind)
    assert kept(client, ani, named["asset"]).get_json()["chart"]["background"] == behind and "note" not in named
    # Each refusal says what is wrong, and nothing is added
    count = len(client.get(f"/api/projects/{ani}/editor").get_json()["doc"]["assets"])
    args = dict(base, asset="", kind="", look="", build="", seconds=0, length=0, background="")
    for change, why in (
            ({"bars": []}, "needs 2 to 8 values"),
            ({"bars": BARS[:1]}, "A chart has 2 to 8 bars, not 1"),
            ({"title": ""}, "A chart needs a title"),
            ({"asset": pic}, "is not a chart made for this edit"),
            ({"length": 1}, "A chart's clip is 2 to 60 seconds long"),
            ({"seconds": 9}, "A chart builds up in 0.5 to 6 seconds"),
            ({"kind": "pie", "bars": [{"label": "a", "value": 0}, {"label": "b", "value": 0}]}, "add up to more than 0"),
            ({"background": "nope"}, "the id of a picture or a clip of this edit"),
            ({"background": "bg_000000000000.jpg"}, "keeps no picture bg_000000000000.jpg"),
            ({"background": over["asset"]}, "is a chart itself"),
            ({"kind": "radar"}, "kind must be one of")):
        assert why in tool_error(ani, "editor_chart", **dict(args, **change)), why
    assert len(client.get(f"/api/projects/{ani}/editor").get_json()["doc"]["assets"]) == count
    # The tool as Claude is given it, and where the prompt names it
    schema = pl.ASSIST_TOOLS["editor_chart"].definition()["input_schema"]
    assert schema["required"] == ["project", "asset", "title", "unit", "bars", "kind", "look", "build", "seconds", "length",
                                  "background"]
    assert schema["properties"]["kind"]["enum"] == ["", "bar", "column", "line", "pie", "donut"]
    assert pl.ASSIST_TOOLS["editor_chart"].kind == "edit"
    assert "A chart in the Editor is editor_chart" in pl.assistant.system_text()
    assert "the charts made for it" in pl.ASSIST_TOOLS["editor_summary"].description


def test_the_editor_page_offers_a_chart():
    editor, app = ((ROOT / "webui" / name).read_text(encoding="utf-8") for name in ("editor.js", "app.js"))
    for part in ('class: "ed-chart"', 'class: "ed-chart-edit"', "ed-rechart", "async openChart(aid = null)",
                 "this.charts = new Set(p.charts || [])"):
        assert part in editor, part
    for part in ("chartDialog: openChartDialog", 'id: "chart-length"', 'id: "chart-back-asset"', "done(kept, clipSeconds)"):
        assert part in app, part
