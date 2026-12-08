"""A character made with AI from its description (TASK-092): drawn alone and whole on a plain background (the
framing from Settings, then the style), cut out of it with the matting model, cropped to the figure, named, given
its voice and kept in the library; priced as pictures plus background removals; refused without a name; and
proposed by the Assistant as a plan step that is never placed. fal.ai is faked."""
from __future__ import annotations

import io

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, png_bytes, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai)
from test_assistant import on, tool_error  # noqa: F401  (on)
from test_editor_ui import animation
from videogen import library, voice as V

FIGURE = (80, 10, 110, 100)   # where the figure is in the cut-out the fake matting model answers (200 x 120)


def figure_png() -> bytes:
    """A cut-out as the matting model answers it: the whole 16:9 frame, transparent but for the figure."""
    im = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
    im.paste((30, 120, 200, 255), FIGURE)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def downloads(monkeypatch):
    """The pictures on white are plain PNGs; what the matting model answers is the cut-out."""
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(
        figure_png() if dest.name.startswith("cutout_") else png_bytes()))


def made(p, job_id: str) -> tuple[list[tuple[str, dict]], list[tuple[str, dict]]]:
    """The pictures on white a job drew, and its cut-outs."""
    assets = pl.load_document(p)["assets"].items()
    return ([(k, a) for k, a in assets if (a.get("prov") or {}).get("ai", {}).get("job") == job_id],
            [(k, a) for k, a in assets if (a.get("prov") or {}).get("cutout", {}).get("job") == job_id])


def test_a_character_is_drawn_on_white_cut_out_cropped_named_voiced_and_kept_in_the_library(client, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "LIBRARY_DIR", tmp_path / "library")   # (a library of its own: other tests look for no Leo)
    monkeypatch.setattr(pl, "AI_IMAGE_COST", 0.05)
    monkeypatch.setattr(pl, "AI_REMOVE_BG_COST", 0.02)
    monkeypatch.setattr(pl, "AI_STYLE_CARTOON", "Bold cartoon.")
    slug, p = animation(client, "Make Leo")
    url = f"/api/projects/{slug}"

    def estimate(**b):
        e = client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "character", **b}).get_json()
        return [(i["service"], i["what"], i["usd"]) for i in e["items"]]

    # Priced as the pictures and their cut-outs; one take unless more are asked for
    assert estimate() == [("fal.ai", "1 AI image", 0.05), ("fal.ai", "remove the background of 1 picture", 0.02)]
    assert estimate(takes=2) == [("fal.ai", "2 AI images", 0.10), ("fal.ai", "remove the background of 2 pictures", 0.04)]
    # Refused before anything is sent: no name, a name too long, a voice that is not one
    for bad, msg in (({"name": "  "}, "Name the character"), ({"name": "L" * 41}, "to 40 characters"),
                     ({"name": "Leo", "voice": "minimax:Bad|Voice"}, "MiniMax voice ID"),
                     ({"name": "Leo", "prompt": " "}, "Describe what the AI should make")):
        r = client.post(f"{url}/jobs", headers=H, json={"action": "editor_generate", "kind": "character", "prompt": "A boy", **bad})
        assert r.status_code == 400 and msg in r.get_json()["error"], (bad, r.get_json())
    assert fal.calls["posts"] == [] and fal.calls["uploads"] == []
    # Drawn alone and whole on white in the style, then cut out of it
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/leo.png"}]}
    downloads(monkeypatch)
    j = run_job(client, slug, action="editor_generate", kind="character", style="cartoon", name="  Leo ",
                prompt="A cheerful boy with curly brown hair.", voice="minimax:Lively_Girl")
    assert j["label"] == "Make the character Leo with AI"
    (draw_url, _, drawn), (cut_url, _, cut_body) = fal.calls["posts"]
    framing = pl.AI_CHARACTER_PROMPT.rstrip(".")
    assert drawn["prompt"] == f"A cheerful boy with curly brown hair. {framing}. Bold cartoon. {pl.AI_CLEAN}" and drawn["num_images"] == 1
    assert framing.startswith("One character alone, full body") and "plain flat white background" in framing
    assert cut_url == "https://queue.fal.run/fal-ai/birefnet" and cut_body == {"image_url": "https://v3.fal.media/files/uploaded1.jpg"}
    assert j["stage"] == {"name": "Cutting Leo out", "step": 2, "of": 2}
    [(white, w)], [(leo, a)] = made(p, j["id"])
    assert w["name"] == "Leo · AI still" and w["meta"] == "AI still · Cartoon" and not w["alpha"]
    assert w["prov"]["ai"]["character"] == "Leo" and w["prov"]["ai"]["prompt"] == "A cheerful boy with curly brown hair."
    # The cut-out: named, transparent, cropped to the figure with a small margin, the voice its own
    assert a["name"] == "Leo" and a["alpha"] is True and a["meta"] == "Character · made with AI · background removed"
    x0, y0, x1, y1 = FIGURE
    pad = round(max(x1 - x0, y1 - y0) * 0.03)
    assert (a["width"], a["height"]) == (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad) == Image.open(p / a["file"]).size
    assert a["prov"]["cutout"] == {"model": "fal-ai/birefnet", "from": white, "job": j["id"]}
    assert a["prov"]["ai"]["character"] == "Leo" and "job" not in a["prov"]["ai"], "AI media; the take is found by its cut-out"
    assert a["voice"] == {"id": "minimax:Lively_Girl", "name": V.voice_name("minimax:Lively_Girl")}
    # ... kept in the library with its voice, for the next videos
    [item] = [it for it in library.library_index() if it.get("project") == slug]
    assert item["kind"] == "character" and item["name"] == "Leo" and item["alpha"] is True
    assert item["voice"]["id"] == "minimax:Lively_Girl"
    # The spend: the picture and its cut-out, both on the job
    spent = [c for c in pl.load_costs(p) if c.get("job") == j["id"]]
    assert sorted(c["usd"] for c in spent) == pytest.approx([0.02, 0.05])
    # Two takes, kept out of the library and without a voice: named Luna and Luna 2
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/a.png"}, {"url": "https://v3.fal.media/files/b.png"}]}
    j2 = run_job(client, slug, action="editor_generate", kind="character", name="Luna", prompt="A girl in a yellow raincoat",
                 takes=2, library=False)
    assert j2["label"] == "Make the character Luna with AI (2 takes)"
    assert j2["stage"] == {"name": "Cutting Luna out (take 2 of 2)", "step": 3, "of": 3}
    whites, cuts = made(p, j2["id"])
    assert [a["name"] for _, a in whites] == ["Luna · AI still"] * 2 and [a["name"] for _, a in cuts] == ["Luna", "Luna 2"]
    assert all("voice" not in a for _, a in cuts)
    assert [it["name"] for it in library.library_index() if it.get("project") == slug] == ["Leo"]


def test_a_take_that_cannot_be_cut_out_keeps_the_picture_and_says_how_to_try_again(client, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "LIBRARY_DIR", tmp_path / "library")
    slug, p = animation(client, "Make Pixel")
    downloads(monkeypatch)
    real = pl.editor_remove_bg
    tries = []

    def remove_bg(project, source, *args, **kw):
        tries.append(source)
        if len(tries) == 2:
            raise RuntimeError("fal-ai/birefnet answered without a picture")
        return real(project, source, *args, **kw)

    monkeypatch.setattr(pl, "editor_remove_bg", remove_bg)
    j = run_job(client, slug, "failed", action="editor_generate", kind="character", name="Pixel", prompt="A small robot",
                takes=2, voice="kokoro:af_heart")
    assert "Pixel was drawn, but take 2 could not be cut out of its background (RuntimeError: fal-ai/birefnet answered" in j["error"]
    assert "Pixel · AI still: Remove background in its Inspector tries again; 1 take was cut out before it" in j["error"]
    whites, cuts = made(p, j["id"])
    assert len(whites) == 2, "both pictures paid for are kept"
    assert library.library_index() == [], "the job stopped before the library"
    [(_, pixel)] = cuts
    assert pixel["name"] == "Pixel" and pixel["voice"]["id"] == "kokoro:af_heart", "what was cut out speaks in its voice"


def test_a_figure_is_cropped_only_when_there_is_something_around_it(tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(figure_png())
    assert pl.crop_to_figure(f) is True and Image.open(f).size == (36, 96)
    assert pl.crop_to_figure(f) is False, "already tight: the margin is all that is left"
    f.write_bytes(png_bytes())
    assert pl.crop_to_figure(f) is False, "no transparency: left as it is"
    Image.new("RGBA", (40, 20), (0, 0, 0, 0)).save(f)
    assert pl.crop_to_figure(f) is False and Image.open(f).size == (40, 20), "nothing in it: left as it is"


def test_the_assistant_proposes_a_character_by_its_name_and_voice_and_never_places_it(client, on, fal, monkeypatch):
    monkeypatch.setattr(pl, "AI_IMAGE_COST", 0.05)
    monkeypatch.setattr(pl, "AI_REMOVE_BG_COST", 0.02)
    slug, p = animation(client, "Assistant makes Leo")
    step = {"action": "editor_generate", "options": {"kind": "character", "name": "Leo", "voice": "Lively_Girl",
                                                     "prompt": "A cheerful boy with curly brown hair"}}
    with pytest.raises(pl.CardNeeded) as got:
        pl.run_tool(wu.ASSISTANT_HOST, slug, "plan", {"project": "", "title": "The cast", "steps": [step]})
    card = got.value.card
    [row] = card["steps"]
    assert row["title"] == "Make the character Leo with AI"
    assert row["data"] == {"action": "editor_generate", "kind": "character", "name": "Leo", "voice": "minimax:Lively_Girl",
                           "prompt": "A cheerful boy with curly brown hair"}, "a bare MiniMax name is a MiniMax voice"
    assert card["estimate"]["usd"] == pytest.approx(0.07)
    for options, msg in (({"name": " "}, "A character needs options.name"),
                         ({"name": "Leo", "voice": "nobody|here"}, "options.voice"),
                         ({"name": "Leo", "place_at": 3}, "A character made with AI is not placed by its job")):
        bad = {"action": "editor_generate", "options": {"kind": "character", "prompt": "A boy", **options}}
        assert msg in tool_error(slug, "plan", project="", title="The cast", steps=[bad]), options
    help_text = pl.ASSIST_ACTIONS["editor_generate"][1]
    assert "character" in help_text and "options.name" in help_text and "options.voice" in help_text
    assert "options.kind character" in pl.assistant.ASSIST_SYSTEM
