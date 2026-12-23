"""Who a video is for (TASK-077): an age range per video, its channel's by default (adults), that guides the writer,
the fact-checker, the visual plans and the AI images, and starts YouTube's "made for kids" ticked under 13. Claude,
YouTube and fal.ai are faked."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, project, run_job, wait

CARTOONS = 'choose "cartoon" for most scenes'


@pytest.fixture(autouse=True)
def no_channels_file():
    pl.channels_path().unlink(missing_ok=True)
    yield
    pl.channels_path().unlink(missing_ok=True)


def little_explorers(age="4-7"):
    """A second channel, for small children."""
    pl.save_channels({"default": "science", "channels": [dict(pl.DEFAULT_CHANNEL), pl.clean_channel(
        {"name": "Little Explorers", "about": "nature and science for small children", "age": age})]})


def created(client, **body) -> str:
    r = client.post("/api/projects", headers=H, json=body)
    assert r.status_code == 200, r.get_json()
    if r.get_json().get("job"):
        wait(client, r.get_json()["job"]["id"])
    return r.get_json()["slug"]


def test_a_video_is_for_its_own_age_range_else_its_channels_and_adults_by_default():
    assert pl.DEFAULT_CHANNEL["age"] == "18+" and pl.get_channel()["age"] == "18+"
    assert list(pl.AGES) == ["4-7", "8-12", "13-17", "18+", "all"] and pl.KID_AGES == ("4-7", "8-12")
    assert pl.video_age({}, {}) == "18+"
    assert pl.video_age({}, {"age": "8-12"}) == "8-12"
    assert pl.video_age({"age": "4-7"}, {"age": "8-12"}) == "4-7"
    assert pl.video_age({"age": "21+"}, {"age": "13-17"}) == "13-17"   # (an unknown range is not used)
    little_explorers()
    assert pl.get_channel("little-explorers")["age"] == "4-7"
    assert pl.clean_channel({"name": "X", "about": "y"})["age"] == "18+"
    with pytest.raises(ValueError, match="age range"):
        pl.clean_channel({"name": "X", "about": "y", "age": "3+"})
    # A channels.json from before the age range: its channels are for adults
    pl.save_channels({"default": "old", "channels": [{"id": "old", "name": "Old", "about": "history"}]})
    assert pl.get_channel("old")["age"] == "18+"


def test_the_writer_fact_checker_planners_and_image_prompts_are_told_who_the_video_is_for(monkeypatch):
    adult = pl.get_channel()
    assert pl.age_note(adult) == "" and pl.writer_system(adult) == pl.writer_system(dict(adult, age=None))
    young = dict(adult, age="4-7")
    system = pl.writer_system(young)
    assert "This video is for young children aged 4 to 7. Use very simple, everyday words" in system
    assert CARTOONS in system   # (the writer chooses each scene's visual)
    check = pl.factcheck_system(young)
    assert "This video is for young children aged 4 to 7" in check and CARTOONS not in check
    teen = pl.writer_system(dict(adult, age="13-17"))
    assert "teenagers aged 13 to 17" in teen and CARTOONS not in teen
    assert "a family audience that includes children" in pl.writer_system(dict(adult, age="all"))
    assert CARTOONS in pl.writer_system(dict(adult, age="8-12"))
    prompts = []

    def claude_json(model, system, prompt, schema, **kw):
        prompts.append(prompt)
        raise RuntimeError("only the prompt was wanted")

    monkeypatch.setattr(pl, "claude_json", claude_json)
    script = {"title": "Why is the sky blue", "scenes": [{"narration": "The sky is blue.", "visual": {"query": "blue sky"}}]}
    for channel in (young, adult):
        for call in (lambda: pl.plan_visuals(script["title"], ["The sky is blue."], channel=channel),
                     lambda: pl.plan_visuals_auto(script, [0], 2, False, channel),
                     lambda: pl.write_image_prompts(script, [0], channel)):
            with pytest.raises(RuntimeError, match="only the prompt"):
                call()
    plan, auto, images, plan_adult, auto_adult, images_adult = prompts
    assert CARTOONS in plan and CARTOONS in auto and "an AI-generated cartoon illustration" in auto
    assert "every image is a bright, friendly cartoon illustration, not a photograph" in images
    assert CARTOONS not in plan_adult + auto_adult and "an AI-generated photorealistic image" in auto_adult
    assert "cartoon illustration" not in images_adult


def test_a_new_video_takes_the_age_range_chosen_or_its_channels(client, fakes, monkeypatch):
    little_explorers()
    slug = created(client, topic="Why do cats purr", minutes=2, age="8-12")
    assert pl.load_meta(pl.PROJECTS_DIR / slug)["age"] == "8-12"
    p = project(client, slug)
    assert (p["age"], p["kids_default"]) == ("8-12", True)
    slug = created(client, topic="Why do bees buzz", minutes=2, channel="little-explorers")
    assert pl.load_meta(pl.PROJECTS_DIR / slug)["age"] == "4-7"
    slug = created(client, mode="manual", title="A song about rain", script="Drip, drop, the rain is here.",
                   suggest=False, factcheck=False, channel="little-explorers", age="all")
    assert pl.load_meta(pl.PROJECTS_DIR / slug)["age"] == "all" and project(client, slug)["kids_default"] is False
    slug = created(client, kind="animation", title="Bouncy ball", canvas="16:9")
    assert pl.load_meta(pl.PROJECTS_DIR / slug)["age"] == "18+"
    r = client.post("/api/projects", headers=H, json={"topic": "Too old", "minutes": 2, "age": "21+"})
    assert r.status_code == 400 and "age range" in r.get_json()["error"]
    # The writer was told: the channel it was given carries the video's age range
    seen = []
    write = pl.write_script
    monkeypatch.setattr(pl, "write_script", lambda topic, minutes, previous, channel=None:
                        (seen.append(channel), write(topic, minutes, previous, channel))[1])
    created(client, topic="How do fish breathe", minutes=2, age="4-7")
    assert seen[0]["age"] == "4-7" and "young children aged 4 to 7" in pl.writer_system(seen[0])
    # Settings: each channel's age range, and the ranges to choose from
    st = client.get("/api/status").get_json()
    assert st["ages"][:2] == [["4-7", "Ages 4 to 7"], ["8-12", "Ages 8 to 12"]]   # (in order, youngest first)
    assert {c["id"]: c["age"] for c in st["channels"]["list"]} == {"science": "18+", "little-explorers": "4-7"}
    chans = client.get("/api/channels").get_json()
    assert chans["ages"] == [list(a) for a in pl.AGES.items()]
    chans["channels"][0]["age"] = "13-17"
    r = client.put("/api/channels", headers=H, json={"default": "science", "channels": chans["channels"]})
    assert r.status_code == 200, r.get_json()
    assert pl.get_channel("science")["age"] == "13-17"


def test_the_age_range_is_changed_on_the_video_and_its_ai_images_turn_cartoon(client, fakes):
    slug, P = new_project(client)
    assert project(client, slug)["age"] == "18+" and pl.project_channel(P)["age"] == "18+"
    assert pl.video_image_style(P, {}) is None   # (AI_STYLE: photorealistic)
    r = client.put(f"/api/projects/{slug}/age", headers=H, json={"age": "8-12"})
    assert r.status_code == 200 and r.get_json()["age"] == "8-12" and r.get_json()["kids_default"] is True
    assert pl.project_channel(P)["age"] == "8-12" and pl.made_for_kids(P)
    assert pl.video_image_style(P, {}) == pl.AI_STYLE_CARTOON
    assert pl.video_image_style(P, {"image_style": "Soft watercolour"}) == "Soft watercolour"   # (its own look wins)
    assert pl.AI_STYLE_CARTOON in pl.ai_prompt({"narration": "A cat.", "visual": {"query": "cat"}}, pl.video_image_style(P, {}))
    assert client.put(f"/api/projects/{slug}/age", headers=H, json={"age": "toddlers"}).status_code == 400
    # The Assistant knows it
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "project_brief", {"project": ""})
    assert not bad and "for Ages 8 to 12" in text
    blocks = pl.system_blocks(slug, wu.ASSISTANT_HOST)
    assert any("This video's brief: for: Ages 8 to 12" in b["text"] for b in blocks)
    client.put(f"/api/projects/{slug}/age", headers=H, json={"age": "18+"})
    assert not any("This video's brief" in b["text"] for b in pl.system_blocks(slug, wu.ASSISTANT_HOST))


@needs_ffmpeg
def test_a_childrens_video_over_the_ai_budget_gets_drawings_not_footage(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "AI_VISUALS", "off")   # (no AI images at all: every "ai" scene is over the budget)
    monkeypatch.setattr(pl, "suggest_extras", fakes.suggest_extras)
    fakes.plan = [{"scene": 0, "source": "ai", "query": "dinosaur egg hatching", "visuals": None, "animate": False, "priority": 1},
                  {"scene": 1, "source": "stock_video", "query": "forest stream", "visuals": None, "animate": False, "priority": 5}]
    slug = created(client, topic="Where did dinosaurs live", minutes=2, auto=True, age="4-7")
    scenes = project(client, slug)["script"]["scenes"]
    assert scenes[0]["visual"]["source"] == "cartoon" and scenes[1]["visual"]["source"] == "stock_video"
    slug = created(client, topic="Where did mammoths live", minutes=2, auto=True)
    assert project(client, slug)["script"]["scenes"][0]["visual"]["source"] == "stock_video"   # (adults: footage)


def test_made_for_kids_starts_ticked_under_13_and_the_upload_sends_what_was_chosen(client, fakes, monkeypatch):
    args = SimpleNamespace(synthetic=False, privacy="private", publish_at=None)
    assert pl.upload_status(args)["selfDeclaredMadeForKids"] is False
    assert pl.upload_status(args, [], True)["selfDeclaredMadeForKids"] is True
    slug, P = new_project(client)
    assert pl.kids_flag(P, args) is False
    client.put(f"/api/projects/{slug}/age", headers=H, json={"age": "4-7"})
    assert pl.kids_flag(P, args) is True   # (no choice made: from the age range)
    assert pl.kids_flag(P, SimpleNamespace(kids=False)) is False and pl.kids_flag(P, SimpleNamespace(kids=True)) is True
    assert pl.publish_defaults(P, {"id": "none", "layout": "16:9"})["kids"] is True   # (the Editor's Publish screen)
    # The Video tab's upload passes the box as ticked or not, or nothing (the age range decides)
    sent = []
    monkeypatch.setattr(wu, "job_upload", lambda **kw: sent.append(kw))
    monkeypatch.setattr(wu, "job_upload_short", lambda **kw: sent.append(kw))
    first = run_job(client, slug, action="upload", privacy="private", kids=False)
    run_job(client, slug, action="upload_short", privacy="unlisted", kids=True)
    last = run_job(client, slug, action="upload", privacy="private")
    assert [k["kids"] for k in sent] == [False, True, None]
    # (TASK-144) and an upload that failed is tried again with the box as it was, not as the age range has it
    history = {j["id"]: j for j in wu.job_history(slug)}
    assert history[first["id"]]["retry"] == {"action": "upload", "privacy": "private", "kids": False}
    assert history[last["id"]]["retry"] == {"action": "upload", "privacy": "private"}
