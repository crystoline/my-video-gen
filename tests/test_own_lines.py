"""Only the speaker's mouth moves (TASK-093): a line said by another character never moves a mouth, a character
with lines of its own speaks only those even when it is placed again after they were voiced, and the Assistant can
set who a drawn character's mouth follows. ElevenLabs is faked."""
from __future__ import annotations

import pipeline as pl
from helpers import run_job
from test_assistant import on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_character_voices import CAST, clean, draw, line_id, settings   # noqa: F401 (clean is a fixture)
from test_drawing import animation


def mouth_part(doc, aid):
    return next(p["id"] for p in doc["assets"][aid]["parts"] if p.get("shapes"))


def test_another_characters_line_never_moves_a_mouth():
    sunny = {"id": "c1", "track": "char", "asset": "sunny", "start": 0, "len": 100, "mouth": {"part": "m"}}
    blu = dict(sunny, id="c2", asset="blu")
    own = dict(sunny, id="c3", mouth={"part": "m", "own": True})
    hers = {"id": "n1", "track": "nar", "asset": "hers", "start": 10, "len": 20}
    told = {"id": "n2", "track": "nar", "asset": "told", "start": 40, "len": 20}
    tracks, speakers = {"hers": "o" * 20, "told": "o" * 20}, {"hers": "sunny"}
    shape = lambda clip, n: pl.mouth_shape_at([hers, told], clip, n, tracks, False, speakers)
    assert (shape(sunny, 15), shape(blu, 15), shape(own, 15)) == ("open", "closed", "open"), "Sunny's line"
    assert (shape(sunny, 45), shape(blu, 45), shape(own, 45)) == ("open", "open", "closed"), "the narrator's line"
    follows = dict(blu, mouth={"part": "m", "nar": "n1"})
    assert shape(follows, 15) == "open", "a mouth set to follow that very clip still does"


def test_a_character_placed_again_after_its_lines_were_voiced_speaks_only_those(client, fakes, on, monkeypatch):
    ani, P = animation(client, "Only the one who speaks moves its mouth")
    settings(monkeypatch, CHARACTER_VOICES=CAST)
    S, B = draw(ani, "Sunny")["asset"], draw(ani, "Blu")["asset"]
    j = run_job(client, slug=ani, action="editor_narrate", text="Hello Blu!", name="", speaker=S)
    # Both placed again with poses, as when new poses are wanted after the voices were made: no lines this time
    story = tool(ani, "storyboard", project="", start=0, beats=[
        {"seconds": 3, "characters": [{"asset": S, "pose": "wave"}, {"asset": B, "speaks": True}]}])
    assert "to_make" not in story
    doc = pl.load_document(P)
    chars = {c["asset"]: c for c in doc["clips"] if c["track"] == "char"}
    assert chars[S]["mouth"] == {"part": mouth_part(doc, S), "own": True}, "Sunny has a line: it speaks that only"
    assert chars[B]["mouth"] == {"part": mouth_part(doc, B)}, "Blu has none: it speaks with the narrator"
    # Sunny's line under both: Blu's mouth stays shut
    line = line_id(doc, j["id"])
    nar = {"id": "n1", "track": "nar", "asset": line, "start": 0, "len": 30}
    tracks, speakers = {line: "o" * 30}, {line: S}
    assert pl.mouth_shape_at([nar], chars[S], 5, tracks, False, speakers) == "open"
    assert pl.mouth_shape_at([nar], chars[B], 5, tracks, False, speakers) == "closed"
    # The Assistant reads who each mouth follows and who says each line
    tool(ani, "editor_apply", project="", ops=[{"op": "add", "track": "nar", "start": 0, "asset": line}])
    rows = [r for rs in tool(ani, "editor_summary", project="")["tracks"].values() for r in rs]
    effects = {r.get("asset"): r.get("effects") or [] for r in rows if r.get("asset") in (S, B)}
    assert "speaks its own lines only" in effects[S]
    assert any(e.startswith("speaks with the narrator's lines") for e in effects[B])
    assert [r["said_by"] for r in rows if r.get("asset") == line] == ["Sunny"]


def test_the_assistant_sets_who_a_mouth_follows(client, on, monkeypatch):
    ani, P = animation(client, "Who a mouth follows")
    S = draw(ani, "Sunny")["asset"]
    tool(ani, "storyboard", project="", start=0, beats=[{"seconds": 2, "characters": [{"asset": S}]}])
    doc = pl.load_document(P)
    [clip] = [c for c in doc["clips"] if c["track"] == "char"]
    assert "mouth" not in clip
    part = mouth_part(doc, S)
    for follows, want in (("own", {"part": part, "own": True}), ("narration", {"part": part}), ("none", None)):
        done = tool(ani, "editor_apply", project="", ops=[{"op": "talk", "clip": clip["id"], "follows": follows}])
        assert done["done"].startswith("the edit: Sunny "), done
        assert [c.get("mouth") for c in pl.load_document(P)["clips"] if c["id"] == clip["id"]] == [want]
    assert "follows is own (its own lines), narration" in tool_error(
        ani, "editor_apply", project="", ops=[{"op": "talk", "clip": clip["id"], "follows": "all"}])
    tool(ani, "editor_apply", project="", ops=[{"op": "add", "track": "title", "start": 0, "text": "Hi"}])
    title = next(c for c in pl.load_document(P)["clips"] if c["track"] == "title")
    assert "has no mouth to speak with" in tool_error(
        ani, "editor_apply", project="", ops=[{"op": "talk", "clip": title["id"], "follows": "own"}])
