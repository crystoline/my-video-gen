// The Videos page's filters (webui/videos.js): which videos a choice shows, what each filter offers and counts,
// and what is kept of a choice between visits. Run with: node --test webui/tests/videos.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { KINDS, STAGES, NO_FILTERS, NO_SERIES, FACETS, stageOf, valueOf, found, matches, filterVideos, filtering, choices, cleanFilters, countText } from "../videos.js";

const video = (slug, more = {}) => ({ slug, title: slug, topic: "", kind: "video", channel: { id: "science", name: "Science & space" },
  step: "review", age: "18+", language: "en", job: null, failure: null, ...more });
const VIDEOS = [
  video("why-is-mars-red", { title: "Why is Mars red?", topic: "Mars and its rust", step: "uploaded" }),
  video("how-do-auroras-form", { title: "How do auroras form?", step: "voiceover" }),
  video("rover-on-mars", { title: "Rover on Mars", kind: "animation", step: "edit", channel: { id: "kids", name: "Fav Science Kids" }, age: "4-7" }),
  video("why-do-stars-twinkle", { title: "Why do stars twinkle?", kind: "animation", step: "exported", channel: { id: "kids", name: "Fav Science Kids" }, age: "4-7" }),
  video("the-moon", { title: "The Moon", step: "render", job: { id: "j1", label: "Render" } }),
  video("saturn", { title: "Saturn's rings", step: "visuals", failure: { stage: "Visuals", status: "failed" }, language: "fr" }),
];
const slugs = list => list.map(p => p.slug);
const only = f => slugs(filterVideos(VIDEOS, { ...NO_FILTERS, ...f }));

test("a video's stage is its running job or its open failure before its step", () => {
  assert.equal(stageOf(VIDEOS[0]), "uploaded");
  assert.equal(stageOf(VIDEOS[4]), "working");
  assert.equal(stageOf(VIDEOS[5]), "failed");
  assert.equal(stageOf({ step: "review", job: { id: "j" }, failure: { stage: "Script" } }), "working", "a job running now wins over an older failure");
  assert.ok(STAGES.includes("working") && STAGES.includes("failed") && STAGES.indexOf("working") < STAGES.indexOf("review"));
});

test("a video without a kind is one from a script", () => {
  assert.equal(valueOf({ slug: "old" }, "kind"), "video");
  assert.equal(valueOf(VIDEOS[2], "kind"), "animation");
  assert.deepEqual(KINDS.map(k => k[0]), ["video", "animation"]);
  assert.equal(valueOf({ slug: "old" }, "channel"), "", "a video with no channel has no value to filter by");
});

test("no filter shows every video, and each filter narrows to its videos", () => {
  assert.deepEqual(only({}), slugs(VIDEOS));
  assert.equal(filtering(NO_FILTERS), false);
  assert.deepEqual(only({ kind: "animation" }), ["rover-on-mars", "why-do-stars-twinkle"]);
  assert.deepEqual(only({ kind: "video" }), ["why-is-mars-red", "how-do-auroras-form", "the-moon", "saturn"]);
  assert.deepEqual(only({ channel: "kids" }), ["rover-on-mars", "why-do-stars-twinkle"]);
  assert.deepEqual(only({ stage: "working" }), ["the-moon"]);
  assert.deepEqual(only({ stage: "failed" }), ["saturn"]);
  assert.deepEqual(only({ stage: "render" }), [], "a video with a job running is Working now, not at its step");
  assert.deepEqual(only({ age: "4-7" }), ["rover-on-mars", "why-do-stars-twinkle"]);
  assert.deepEqual(only({ language: "fr" }), ["saturn"]);
  assert.equal(filtering({ ...NO_FILTERS, language: "fr" }), true);
});

test("filters are combined: a video must pass each one", () => {
  assert.deepEqual(only({ channel: "kids", stage: "exported" }), ["why-do-stars-twinkle"]);
  assert.deepEqual(only({ kind: "video", channel: "kids" }), []);
  assert.deepEqual(only({ kind: "animation", q: "mars" }), ["rover-on-mars"]);
});

test("the search finds every word in a title, a topic or a folder name, whatever its case", () => {
  assert.deepEqual(only({ q: "mars" }), ["why-is-mars-red", "rover-on-mars"]);
  assert.deepEqual(only({ q: "MARS red" }), ["why-is-mars-red"], "both words, in any order and case");
  assert.deepEqual(only({ q: "rust" }), ["why-is-mars-red"], "the topic counts too");
  assert.deepEqual(only({ q: "   " }), slugs(VIDEOS), "blanks alone are no search");
  assert.equal(filtering({ ...NO_FILTERS, q: "   " }), false);
  assert.equal(found({ slug: "the-moon", title: "Luna" }, "moon"), true, "the folder's name counts");
  assert.equal(found({ slug: "x" }, "moon"), false);
});

test("a filter offers the values the videos have, counted with the other filters as they are", () => {
  assert.deepEqual(choices(VIDEOS, NO_FILTERS, "channel"), [{ value: "kids", count: 2 }, { value: "science", count: 4 }]);
  assert.deepEqual(choices(VIDEOS, { ...NO_FILTERS, kind: "video" }, "channel"), [{ value: "kids", count: 0 }, { value: "science", count: 4 }],
    "a channel with none of the chosen kind is still offered, with 0");
  assert.deepEqual(choices(VIDEOS, { ...NO_FILTERS, channel: "kids" }, "channel"), [{ value: "kids", count: 2 }, { value: "science", count: 4 }],
    "a filter's own choice does not lower its own counts");
  assert.deepEqual(choices(VIDEOS, NO_FILTERS, "kind", KINDS.map(k => k[0])), [{ value: "video", count: 4 }, { value: "animation", count: 2 }]);
  assert.deepEqual(choices(VIDEOS, NO_FILTERS, "stage", STAGES).map(c => c.value),
    ["working", "failed", "voiceover", "uploaded", "edit", "exported"], "stages in the order a video goes through them");
  assert.deepEqual(choices(VIDEOS, { ...NO_FILTERS, q: "mars" }, "stage", STAGES).filter(c => c.count).map(c => c.value), ["uploaded", "edit"]);
});

test("the value chosen now stays on offer when no video has it any more", () => {
  const done = VIDEOS.map(p => ({ ...p, job: null }));   // the job has ended
  const rows = choices(done, { ...NO_FILTERS, stage: "working" }, "stage", STAGES);
  assert.deepEqual(rows[0], { value: "working", count: 0 });
  assert.deepEqual(filterVideos(done, { ...NO_FILTERS, stage: "working" }), []);
});

test("what is kept between visits is made safe for the videos there are now", () => {
  assert.deepEqual(cleanFilters(null, VIDEOS), NO_FILTERS);
  assert.deepEqual(cleanFilters("kids", VIDEOS), NO_FILTERS);
  assert.deepEqual(cleanFilters({ q: "mars", kind: "animation", channel: "kids", stage: "edit", age: "4-7", language: "en" }, VIDEOS),
    { q: "mars", kind: "animation", channel: "kids", series: "", stage: "edit", age: "4-7", language: "en" });
  assert.deepEqual(cleanFilters({ channel: "gone", kind: 3, stage: ["edit"], extra: "x", q: 7 }, VIDEOS), NO_FILTERS,
    "a channel that was removed, a value that is not text and a key nobody knows are dropped");
  assert.equal(cleanFilters({ q: "x".repeat(500) }, VIDEOS).q.length, 200);
  assert.notEqual(cleanFilters(null, VIDEOS), NO_FILTERS, "a copy: changing it never changes the defaults");
});

test("the videos are filtered by their series, and those in none have a choice of their own", () => {
  const leo = n => ({ id: "leo", name: "Leo and the Moon", kind: "limited", episode: n, planned: 3, count: 2, label: `Episode ${n} of 3` });
  const some = [{ ...VIDEOS[2], series: leo(1) }, { ...VIDEOS[3], series: leo(2) }, VIDEOS[0], { ...VIDEOS[1], series: null }];
  assert.equal(valueOf(some[0], "series"), "leo");
  assert.equal(valueOf(some[2], "series"), NO_SERIES);
  assert.equal(valueOf(some[3], "series"), NO_SERIES);
  assert.deepEqual(slugs(filterVideos(some, { ...NO_FILTERS, series: "leo" })), ["rover-on-mars", "why-do-stars-twinkle"]);
  assert.deepEqual(slugs(filterVideos(some, { ...NO_FILTERS, series: NO_SERIES })), ["why-is-mars-red", "how-do-auroras-form"]);
  assert.deepEqual(choices(some, NO_FILTERS, "series"), [{ value: NO_SERIES, count: 2 }, { value: "leo", count: 2 }]);
  assert.deepEqual(choices(VIDEOS, NO_FILTERS, "series"), [{ value: NO_SERIES, count: 6 }], "with no series there is one value: nothing to choose");
  assert.equal(cleanFilters({ series: "leo" }, some).series, "leo");
  assert.equal(cleanFilters({ series: "leo" }, VIDEOS).series, "", "a series that was deleted is dropped");
  assert.deepEqual(slugs(filterVideos(some, { ...NO_FILTERS, q: "leo moon" })), ["rover-on-mars", "why-do-stars-twinkle"], "the search finds a series' name");
  assert.ok(FACETS.includes("series") && NO_FILTERS.series === "");
});

test("the count names how many of the videos are shown", () => {
  assert.equal(countText(12, 12), "12 videos");
  assert.equal(countText(1, 1), "1 video");
  assert.equal(countText(3, 12), "3 of 12 videos");
  assert.equal(countText(0, 1), "0 of 1 video");
});
