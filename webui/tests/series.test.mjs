// Series (webui/series.js): what a series says of itself, its episodes as its page lists them, an episode moved,
// and the episode's place offered for a title and a description. Run with: node --test webui/tests/series.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { episodeLabel, episodeCount, seriesComplete, seriesFacts, seriesLacks, seriesRows, outsideSeries, moved, episodeText, namesEpisode,
  episodeTitle, episodeLine, withEpisodeLine, seriesChoices } from "../series.js";

const LEO = { id: "leo", name: "Leo and the Moon", kind: "limited", planned: 3, about: "", episodes: ["leo-lands", "the-crater"] };
const SKY = { id: "sky", name: "Sky questions", kind: "ongoing", planned: null, about: "", episodes: ["why-blue"] };
const facts = (s, n) => ({ id: s.id, name: s.name, kind: s.kind, episode: n, planned: s.planned, count: s.episodes.length, label: episodeLabel(n, s) });
const VIDEOS = [
  { slug: "the-crater", title: "The crater", kind: "animation", series: facts(LEO, 2) },
  { slug: "why-blue", title: "Why is the sky blue?", kind: "video", series: facts(SKY, 1) },
  { slug: "rover", title: "Rover on Mars", kind: "animation", series: null },
  { slug: "auroras", title: "How do auroras form?", kind: "video" },
];

test("an episode is numbered within what a limited series plans, and plainly in a full one", () => {
  assert.equal(episodeLabel(2, LEO), "Episode 2 of 3");
  assert.equal(episodeLabel(7, SKY), "Episode 7");
  assert.equal(episodeText(facts(LEO, 2)), "Leo and the Moon · Episode 2 of 3");
  assert.equal(episodeText(null), "");
});

test("a series says its kind and how many episodes it has, and a limited one how many it lacks", () => {
  assert.equal(seriesFacts(LEO), "Limited series · 2 of 3 episodes");
  assert.equal(seriesFacts(SKY), "Full series · 1 episode");
  assert.equal(seriesFacts({ ...SKY, episodes: [] }), "Full series · 0 episodes");
  assert.equal(seriesFacts({ ...LEO, planned: 1, episodes: ["a"] }), "Limited series · 1 of 1 episode");
  assert.equal(episodeCount(LEO), "2 of 3 episodes");
  assert.equal(episodeCount(SKY), "1 episode");
  assert.equal(seriesLacks(LEO), "1 more episode to make: this series plans 3.");
  assert.equal(seriesLacks({ ...LEO, episodes: [] }), "3 more episodes to make: this series plans 3.");
  assert.equal(seriesLacks({ ...LEO, episodes: ["a", "b", "c"] }), "");
  assert.equal(seriesLacks(SKY), "", "a full series has no end, so it lacks nothing");
  assert.equal(seriesComplete(LEO), false);
  assert.equal(seriesComplete({ ...LEO, episodes: ["a", "b", "c"] }), true);
  assert.equal(seriesComplete({ ...SKY, episodes: new Array(40).fill("x") }), false);
});

test("the episodes are listed in order with their videos, and one whose folder is gone is still listed", () => {
  const rows = seriesRows(LEO, VIDEOS);
  assert.deepEqual(rows.map(r => [r.number, r.slug, r.label, r.video && r.video.title]),
    [[1, "leo-lands", "Episode 1 of 3", null], [2, "the-crater", "Episode 2 of 3", "The crater"]]);
  assert.deepEqual(seriesRows({ ...SKY, episodes: [] }, VIDEOS), []);
});

test("the videos that can join are those in no series", () => {
  assert.deepEqual(outsideSeries(VIDEOS).map(p => p.slug), ["rover", "auroras"]);
  assert.deepEqual(outsideSeries(null), []);
});

test("an episode moves up or down, and not past either end", () => {
  const list = ["a", "b", "c"];
  assert.deepEqual(moved(list, 2, 1), ["a", "c", "b"]);
  assert.deepEqual(moved(list, 0, 1), ["b", "a", "c"]);
  assert.deepEqual(moved(list, 0, 2), ["b", "c", "a"]);
  assert.deepEqual(list, ["a", "b", "c"], "the list given is not changed");
  for (const [from, to] of [[0, -1], [2, 3], [1, 1], [5, 0], [0.5, 1]]) assert.equal(moved(list, from, to), null);
});

test("the episode's place is offered for a title once, and not when the title would be too long", () => {
  const f = facts(LEO, 2);
  assert.equal(episodeTitle("The crater", f), "The crater | Leo and the Moon, Episode 2");
  assert.equal(episodeTitle("  The crater ", f), "The crater | Leo and the Moon, Episode 2");
  assert.equal(episodeTitle("The crater | Leo and the Moon, Episode 2", f), null, "it already says so");
  assert.equal(episodeTitle("LEO AND THE MOON episode 2: the crater", f), null);
  assert.ok(episodeTitle("Leo and the Moon, Episode 20", f), "episode 20 is not episode 2");
  assert.equal(episodeTitle("", f), null);
  assert.equal(episodeTitle("x".repeat(70), f).length, 100, "exactly YouTube's 100 characters still fits");
  assert.equal(episodeTitle("x".repeat(71), f), null, "longer than 100 characters with the series after it");
  assert.equal(namesEpisode("Episode 2 of another series", f), false);
  assert.equal(namesEpisode("Leo and the Moon", f), false);
});

test("the episode's line joins a description as its own paragraph, before a last line of hashtags", () => {
  const f = facts(LEO, 2);
  assert.equal(episodeLine(f), "Episode 2 of 3 of the series “Leo and the Moon”.");
  assert.equal(episodeLine(facts(SKY, 4)), "Episode 4 of the series “Sky questions”.");
  assert.equal(withEpisodeLine("", f), "Episode 2 of 3 of the series “Leo and the Moon”.");
  assert.equal(withEpisodeLine("Leo finds a crater.\n", f), "Leo finds a crater.\n\nEpisode 2 of 3 of the series “Leo and the Moon”.");
  assert.equal(withEpisodeLine("Leo finds a crater.\n\nSubscribe for more.\n\n#moon #kids", f),
    "Leo finds a crater.\n\nSubscribe for more.\n\nEpisode 2 of 3 of the series “Leo and the Moon”.\n\n#moon #kids");
  assert.equal(withEpisodeLine("#moon #kids", f), "Episode 2 of 3 of the series “Leo and the Moon”.\n\n#moon #kids");
  assert.equal(withEpisodeLine("We count #1 hits here", f), "We count #1 hits here\n\nEpisode 2 of 3 of the series “Leo and the Moon”.",
    "a last line that only mentions a hashtag is not a line of hashtags");
  const once = withEpisodeLine("Leo finds a crater.", f);
  assert.equal(withEpisodeLine(once, f), null, "it is added once");
});

test("a video's list of series offers none and each series, and a complete one only to its own episode", () => {
  const list = [{ id: "leo", name: "Leo and the Moon", full: true }, { id: "sky", name: "Sky questions", full: false }];
  assert.deepEqual(seriesChoices(list, ""), [{ value: "", label: "None", disabled: false },
    { value: "leo", label: "Leo and the Moon (complete)", disabled: true }, { value: "sky", label: "Sky questions", disabled: false }]);
  assert.deepEqual(seriesChoices(list, "leo")[1], { value: "leo", label: "Leo and the Moon", disabled: false });
  assert.deepEqual(seriesChoices(null, ""), [{ value: "", label: "None", disabled: false }]);
});
