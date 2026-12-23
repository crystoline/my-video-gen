"""Series (TASK-148): a named group of videos in an order, each an episode with its number. A limited series plans a
number of episodes, a full one has no set end; a video of either kind is an episode of one series at a time; and
nothing a series does changes a video."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import pipeline as pl
from helpers import H, new_project, wait
from test_editor import animation


@pytest.fixture(autouse=True)
def no_series():
    """Each test starts with no series and leaves none behind (the tests share one folder of videos)."""
    pl.series_path().unlink(missing_ok=True)
    yield
    pl.series_path().unlink(missing_ok=True)


def names():
    return [(s["id"], s["name"], s["kind"], s["planned"], s["episodes"]) for s in pl.load_series()]


# ---------------------------------------------------------------------------- the series themselves
def test_a_series_is_made_with_a_name_a_kind_and_for_a_limited_one_its_number():
    a = pl.create_series({"name": "  Leo and   the Moon ", "kind": "limited", "planned": 3, "about": " A boy  and a rocket. "})
    assert (a["id"], a["name"], a["kind"], a["planned"], a["about"], a["episodes"]) == (
        "leo-and-the-moon", "Leo and the Moon", "limited", 3, "A boy and a rocket.", [])
    assert a["created"]
    b = pl.create_series({"name": "Sky questions"})   # (no kind: a full series, with no set end)
    assert (b["id"], b["kind"], b["planned"]) == ("sky-questions", "ongoing", None)
    assert pl.create_series({"name": "Sky questions?", "kind": "ongoing"})["id"] == "sky-questions-2"   # (ids never collide)
    assert pl.create_series({"name": "Eight", "kind": "limited", "planned": "8"})["planned"] == 8   # (as typed in a form)
    assert [s["id"] for s in pl.load_series()] == ["leo-and-the-moon", "sky-questions", "sky-questions-2", "eight"]
    assert pl.series_path().parent == pl.PROJECTS_DIR and pl.series_path().name == "series.json"


@pytest.mark.parametrize("data, says", [
    ({"name": "   "}, "Give the series a name"),
    ({"name": "x" * 81}, "longer than 80"),
    ({"name": "LEO AND THE MOON"}, "already a series named"),
    ({"name": "Other", "kind": "trilogy"}, "limited"),
    ({"name": "Other", "kind": "limited"}, "how many episodes"),
    ({"name": "Other", "kind": "limited", "planned": 0}, "1 to 500"),
    ({"name": "Other", "kind": "limited", "planned": 501}, "1 to 500"),
    ({"name": "Other", "kind": "limited", "planned": 2.5}, "how many episodes"),
    ({"name": "Other", "kind": "limited", "planned": True}, "how many episodes"),
    ({"name": "Other", "about": "y" * 301}, "longer than 300"),
])
def test_a_series_that_cannot_be_is_refused_with_what_is_wrong(data, says):
    pl.create_series({"name": "Leo and the Moon"})
    with pytest.raises(ValueError, match=says):
        pl.create_series(data)
    assert [s["name"] for s in pl.load_series()] == ["Leo and the Moon"]


def test_videos_join_in_order_move_between_series_and_leave():
    leo = pl.create_series({"name": "Leo", "kind": "limited", "planned": 3})["id"]
    sky = pl.create_series({"name": "Sky"})["id"]
    for slug in ("one", "two"):
        assert pl.set_series(slug, leo)["id"] == leo
    assert pl.episode_facts("two") == {"id": leo, "name": "Leo", "kind": "limited", "episode": 2, "planned": 3,
                                       "count": 2, "label": "Episode 2 of 3"}
    assert pl.episode_facts("nine") is None
    pl.set_series("zero", leo, 1)   # (as number 1: the others move down)
    assert pl.find_series(leo)["episodes"] == ["zero", "one", "two"] and pl.episode_facts("two")["episode"] == 3
    # A limited series that has all its episodes takes no more, and says what to do
    assert pl.series_full(pl.find_series(leo)) and not pl.series_full(pl.find_series(sky))
    with pytest.raises(ValueError, match="limited series of 3 episodes and has them all"):
        pl.set_series("three", leo)
    assert pl.set_series("one", leo) is not None and pl.find_series(leo)["episodes"] == ["zero", "one", "two"]   # (already in: stays where it is)
    pl.set_series("one", leo, 3)   # (its own series, another number: it moves, though the series is full)
    assert pl.find_series(leo)["episodes"] == ["zero", "two", "one"]
    # To another series: it leaves the first, so it is an episode of one series only
    assert pl.set_series("zero", sky)["id"] == sky
    assert pl.find_series(leo)["episodes"] == ["two", "one"] and pl.find_series(sky)["episodes"] == ["zero"]
    assert pl.episode_facts("zero")["label"] == "Episode 1" and pl.episode_facts("zero")["planned"] is None
    assert pl.set_series("zero", None) is None and pl.series_of("zero") is None
    assert pl.set_series("never-in-one", None) is None
    with pytest.raises(ValueError, match="no longer exists"):
        pl.set_series("one", "gone")
    for bad in (0, -1, True, 1.5, "2"):
        with pytest.raises(ValueError, match="1 or more"):
            pl.set_series("three", sky, bad)
    assert pl.find_series(sky)["episodes"] == []


def test_a_series_is_renamed_replanned_and_reordered_and_keeps_its_id():
    leo = pl.create_series({"name": "Leo", "kind": "limited", "planned": 4, "about": "A boy."})["id"]
    pl.create_series({"name": "Sky"})
    for slug in ("a", "b", "c"):
        pl.set_series(slug, leo)
    s = pl.update_series(leo, {"name": "Leo and the Moon"})   # (what is left out stays)
    assert (s["id"], s["name"], s["kind"], s["planned"], s["about"], s["episodes"]) == (
        leo, "Leo and the Moon", "limited", 4, "A boy.", ["a", "b", "c"])
    assert pl.update_series(leo, {"name": "leo and the moon"})["name"] == "leo and the moon"   # (its own name, in another case)
    with pytest.raises(ValueError, match="already a series named"):
        pl.update_series(leo, {"name": "sky"})
    with pytest.raises(ValueError, match="already has 3 episodes: plan at least 3"):
        pl.update_series(leo, {"planned": 2})
    assert pl.update_series(leo, {"planned": 3})["planned"] == 3
    assert pl.update_series(leo, {"kind": "ongoing"})["planned"] is None
    with pytest.raises(ValueError, match="how many episodes"):
        pl.update_series(leo, {"kind": "limited"})
    assert pl.update_series(leo, {"kind": "limited", "planned": 5, "about": ""})["about"] == ""
    # Another order: the same episodes, each once
    assert pl.update_series(leo, {"episodes": ["c", "a", "b"]})["episodes"] == ["c", "a", "b"]
    assert pl.episode_facts("c")["label"] == "Episode 1 of 5"
    for bad in (["c", "a"], ["c", "a", "b", "d"], ["c", "a", "a"], "cab", ["c", "a", 3]):
        with pytest.raises(ValueError, match="each once"):
            pl.update_series(leo, {"episodes": bad})
    assert pl.find_series(leo)["episodes"] == ["c", "a", "b"]
    with pytest.raises(ValueError, match="no longer exists"):
        pl.update_series("gone", {"name": "x"})


def test_a_file_changed_by_hand_is_read_safely():
    pl.save_json(pl.series_path(), {"series": [
        {"id": "a", "name": "A", "kind": "limited", "planned": 1, "episodes": ["x", "y", "x", 7, ""]},
        {"id": "b", "name": "B", "kind": "saga", "planned": 4, "episodes": ["y", "z"]},
        {"id": "a", "name": "A again", "episodes": ["q"]}, {"id": "c"}, "nonsense",
        {"id": "d", "name": "D", "kind": "limited", "episodes": "x"}]})
    assert names() == [("a", "A", "limited", 2, ["x", "y"]),   # (plans at least what it has; an episode once)
                       ("b", "B", "ongoing", None, ["z"]),     # (a video is an episode of the first series that names it)
                       ("d", "D", "limited", 1, [])]
    pl.series_path().write_text("{ not json", encoding="utf-8")
    assert pl.load_series() == []
    pl.series_path().write_text("[1, 2]", encoding="utf-8")
    assert pl.load_series() == []


def test_a_file_that_cannot_be_read_is_kept_and_never_written_over(client):
    folder = pl.series_path().parent
    for text in ("{ not json", '{"series": 7}', "[1, 2]", '{"name": "another file"}'):
        pl.series_path().write_text(text, encoding="utf-8")
        assert pl.load_series() == [] and "could not be read" in pl.series_problem()
        assert "could not be read" in client.get("/api/series").get_json()["problem"], "the Series page says so"
        sid = make(client, name="Kept aside")
        [aside] = folder.glob("series.unreadable-*.json")
        assert aside.read_text(encoding="utf-8") == text, "what was there is kept as it was"
        assert [s["id"] for s in pl.load_series()] == [sid] and pl.series_problem() is None
        assert "problem" not in client.get("/api/series").get_json()
        aside.unlink()
        pl.series_path().unlink()
    # Two kept in the same second do not replace each other
    for text in ("one", "two"):
        pl.series_path().write_text(text, encoding="utf-8")
        pl.save_series([])
    assert sorted(f.read_text(encoding="utf-8") for f in folder.glob("series.unreadable-*.json")) == ["one", "two"]
    for f in folder.glob("series.unreadable-*.json"):
        f.unlink()


# ---------------------------------------------------------------------------- through the app
def make(client, **data):
    r = client.post("/api/series", json=data, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def listed(client):
    return {s["id"]: s for s in client.get("/api/series").get_json()["series"]}


def test_series_are_made_changed_and_deleted_through_the_app(client):
    r = client.get("/api/series").get_json()
    assert r == {"series": [], "kinds": [["limited", "Limited series"], ["ongoing", "Full series"]], "max_episodes": 500}
    leo = make(client, name="App: Leo and the Moon", kind="limited", planned=2, about="A boy and a rocket.")
    sky = make(client, name="App: Sky questions", kind="ongoing")
    got = listed(client)
    assert (got[leo]["kind_label"], got[leo]["planned"], got[leo]["full"], got[leo]["episodes"]) == ("Limited series", 2, False, [])
    assert (got[sky]["kind_label"], got[sky]["planned"], got[sky]["full"]) == ("Full series", None, False)
    # Refused with what is wrong, and nothing is made
    r = client.post("/api/series", json={"name": "app: leo and the moon"}, headers=H)
    assert r.status_code == 400 and "already a series named" in r.get_json()["error"]
    assert client.post("/api/series", json={"name": "No header"}).status_code == 403
    assert len(listed(client)) == 2
    r = client.put(f"/api/series/{leo}", json={"name": "App: Leo's trip", "planned": 3}, headers=H)
    assert r.status_code == 200 and listed(client)[leo]["name"] == "App: Leo's trip" and listed(client)[leo]["planned"] == 3
    assert client.put("/api/series/gone", json={"name": "x"}, headers=H).status_code == 404
    assert client.delete("/api/series/gone", headers=H).status_code == 404
    r = client.delete(f"/api/series/{sky}", headers=H)
    assert r.status_code == 200 and [s["id"] for s in r.get_json()["series"]] == [leo]


def test_a_video_of_either_kind_is_an_episode_and_its_page_and_its_card_say_so(client, fakes):
    scripted, folder = new_project(client, "Series: why the Moon follows us")
    drawn, _ = animation(client, "Series: Leo lands")
    leo = make(client, name="Series: Leo and the Moon", kind="limited", planned=2)
    before = (folder / "project.json").read_bytes(), sorted(f.name for f in folder.iterdir())
    r = client.put(f"/api/projects/{scripted}/series", json={"series": leo}, headers=H)
    assert r.status_code == 200, r.get_json()
    page = r.get_json()
    assert page["series"] == {"id": leo, "name": "Series: Leo and the Moon", "kind": "limited", "episode": 1, "planned": 2,
                              "count": 1, "label": "Episode 1 of 2"}
    assert page["series_list"] == [{"id": leo, "name": "Series: Leo and the Moon", "full": False}]
    # The video itself is not changed by joining: a series is kept beside the videos
    assert ((folder / "project.json").read_bytes(), sorted(f.name for f in folder.iterdir())) == before
    r = client.post(f"/api/series/{leo}/episodes", json={"slug": drawn, "position": 1}, headers=H)
    assert r.status_code == 200 and listed(client)[leo]["episodes"] == [drawn, scripted] and listed(client)[leo]["full"]
    cards = {p["slug"]: p for p in client.get("/api/projects").get_json()}
    assert cards[drawn]["series"]["label"] == "Episode 1 of 2" and cards[drawn]["kind"] == "animation"
    assert cards[scripted]["series"]["label"] == "Episode 2 of 2" and cards[scripted]["kind"] == "video"
    assert client.get(f"/api/projects/{drawn}").get_json()["series_list"][0]["full"] is True
    # Another order
    r = client.put(f"/api/series/{leo}", json={"episodes": [scripted, drawn]}, headers=H)
    assert r.status_code == 200 and client.get(f"/api/projects/{drawn}").get_json()["series"]["episode"] == 2
    r = client.put(f"/api/series/{leo}", json={"episodes": [scripted]}, headers=H)
    assert r.status_code == 400 and "each once" in r.get_json()["error"]
    # A full limited series takes no more; an unknown video or series is not found
    other, _ = animation(client, "Series: one too many")
    r = client.post(f"/api/series/{leo}/episodes", json={"slug": other}, headers=H)
    assert r.status_code == 400 and "has them all" in r.get_json()["error"]
    r = client.put(f"/api/projects/{other}/series", json={"series": leo}, headers=H)
    assert r.status_code == 400 and client.get(f"/api/projects/{other}").get_json()["series"] is None
    assert client.post(f"/api/series/{leo}/episodes", json={"slug": "no-such-video"}, headers=H).status_code == 404
    assert client.post("/api/series/gone/episodes", json={"slug": other}, headers=H).status_code == 404
    assert client.put("/api/projects/no-such-video/series", json={"series": leo}, headers=H).status_code == 404
    r = client.put(f"/api/projects/{other}/series", json={"series": "gone"}, headers=H)
    assert r.status_code == 400 and "no longer exists" in r.get_json()["error"]
    r = client.post(f"/api/series/{leo}/episodes", json={"slug": other, "position": 0}, headers=H)
    assert r.status_code == 400 and "1 or more" in r.get_json()["error"]
    # Leaving, from the video's page and from the series' page
    r = client.put(f"/api/projects/{scripted}/series", json={"series": None}, headers=H)
    assert r.status_code == 200 and r.get_json()["series"] is None and listed(client)[leo]["episodes"] == [drawn]
    assert client.delete(f"/api/series/{leo}/episodes/{scripted}", headers=H).status_code == 404   # (no longer one)
    r = client.delete(f"/api/series/{leo}/episodes/{drawn}", headers=H)
    assert r.status_code == 200 and listed(client)[leo]["episodes"] == []


def test_deleting_a_series_keeps_its_videos(client):
    one, folder = animation(client, "Series kept: the first")
    two, _ = animation(client, "Series kept: the second")
    sid = make(client, name="Series kept", kind="ongoing")
    for slug in (one, two):
        assert client.put(f"/api/projects/{slug}/series", json={"series": sid}, headers=H).status_code == 200
    files = sorted(str(f.relative_to(folder)) for f in folder.rglob("*"))
    assert client.delete(f"/api/series/{sid}", headers=H).status_code == 200
    assert listed(client) == {}
    cards = {p["slug"]: p for p in client.get("/api/projects").get_json()}
    assert cards[one]["series"] is None and cards[two]["series"] is None and cards[one]["title"] == "Series kept: the first"
    assert sorted(str(f.relative_to(folder)) for f in folder.rglob("*")) == files
    assert client.get(f"/api/projects/{one}").get_json()["series_list"] == []


def test_a_new_video_joins_a_series_as_its_next_episode(client, fakes):
    sid = make(client, name="Series new: lessons", kind="limited", planned=3)
    r = client.post("/api/projects", json={"kind": "animation", "title": "Series new: an animation", "canvas": "16:9", "series": sid}, headers=H)
    assert r.status_code == 200, r.get_json()
    drawn = r.get_json()["slug"]
    r = client.post("/api/projects", json={"topic": "Series new: a topic for Claude", "minutes": 2, "series": sid}, headers=H)
    assert r.status_code == 200, r.get_json()
    written, jobs = r.get_json()["slug"], [r.get_json()["job"]["id"]]
    r = client.post("/api/projects", json={"mode": "manual", "title": "Series new: my own words", "script": "One line of my own.",
                                           "suggest": False, "factcheck": False, "series": sid}, headers=H)
    assert r.status_code == 200, r.get_json()
    pasted = r.get_json()["slug"]
    jobs.append(r.get_json()["job"]["id"])
    assert listed(client)[sid]["episodes"] == [drawn, written, pasted]   # (each is an episode at once, before its script is there)
    assert client.get(f"/api/projects/{pasted}").get_json()["series"]["label"] == "Episode 3 of 3"
    # The series has all three: a fourth is refused before anything is made of it
    for data in ({"kind": "animation", "title": "Series new: a fourth", "canvas": "9:16"},
                 {"topic": "Series new: a fourth topic", "minutes": 2},
                 {"mode": "manual", "title": "Series new: a fourth of mine", "script": "A line.", "suggest": False, "factcheck": False}):
        r = client.post("/api/projects", json=dict(data, series=sid), headers=H)
        assert r.status_code == 400 and "already has all 3 of its episodes" in r.get_json()["error"], r.get_json()
        r = client.post("/api/projects", json=dict(data, series="gone"), headers=H)
        assert r.status_code == 400 and "no longer exists" in r.get_json()["error"]
    made = {p["slug"] for p in client.get("/api/projects").get_json()}
    assert not {s for s in made if s.startswith("series-new-a-fourth")}
    for job_id in jobs:   # (the two videos' own jobs end as they would have: being an episode changes nothing of them)
        wait(client, job_id)
    assert client.get(f"/api/projects/{written}").get_json()["step"] == "review"


def test_a_new_video_does_not_take_the_place_of_a_removed_one(client, fakes):
    sid = make(client, name="Series place: lessons", kind="ongoing")
    for slug in ("series-place-the-first", "series-place-in-my-words"):   # (episodes whose folders were removed since)
        pl.set_series(slug, sid)
    r = client.post("/api/projects", json={"kind": "animation", "title": "Series place: the first", "canvas": "16:9"}, headers=H)
    assert r.status_code == 200 and r.get_json()["slug"] == "series-place-the-first", r.get_json()
    assert listed(client)[sid]["episodes"] == ["series-place-in-my-words"], "a new video is in no series unless asked"
    assert client.get("/api/projects/series-place-the-first").get_json()["series"] is None
    r = client.post("/api/projects", json={"mode": "manual", "title": "Series place: in my words", "script": "One line of my own.",
                                           "suggest": False, "factcheck": False, "series": sid}, headers=H)
    assert r.status_code == 200 and r.get_json()["slug"] == "series-place-in-my-words", r.get_json()
    wait(client, r.get_json()["job"]["id"])
    assert listed(client)[sid]["episodes"] == ["series-place-in-my-words"], "asked for, it is the series' next episode"


def test_an_episode_whose_folder_is_gone_can_still_be_taken_out(client):
    sid = make(client, name="Series gone: a folder", kind="ongoing")
    here, _ = animation(client, "Series gone: still here")
    pl.set_series("series-gone-was-deleted", sid)   # (a video whose folder was removed by hand since)
    pl.set_series(here, sid)
    assert listed(client)[sid]["episodes"] == ["series-gone-was-deleted", here]
    assert client.get(f"/api/projects/{here}").get_json()["series"]["label"] == "Episode 2"
    r = client.delete(f"/api/series/{sid}/episodes/series-gone-was-deleted", headers=H)
    assert r.status_code == 200 and listed(client)[sid]["episodes"] == [here]
    assert client.get(f"/api/projects/{here}").get_json()["series"]["label"] == "Episode 1"


def test_the_series_page_is_in_the_app(client):
    assert b'<a href="#/series" data-nav="series">Series</a>' in client.get("/").data
    page = client.get("/static/app.js").get_data(as_text=True)
    assert "async function showSeries(" in page and '"/api/series"' in page and 'import("/static/series.js")' in page
    r = client.get("/static/series.js")
    assert r.status_code == 200 and "javascript" in r.headers["Content-Type"]
    assert "export function seriesRows" in r.get_data(as_text=True)
    assert 'key === "series"' in client.get("/static/videos.js").get_data(as_text=True)   # (the Videos page filters by it)


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_series_page_s_logic_passes_its_own_tests_in_node():
    root = Path(pl.__file__).resolve().parent
    r = subprocess.run(["node", "--test", str(root / "webui" / "tests" / "series.test.mjs")], capture_output=True, text=True,
                       cwd=root, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
