// The Videos page's own logic, kept apart from the page so that it can be tested (webui/tests/videos.test.mjs):
// which videos a set of filters shows, and what each filter offers. The page (app.js) draws it.

// A video's kind as the page names it: made from a script ("creator mode"), or only an edit ("editor mode")
export const KINDS = [["video", "From a script"], ["animation", "Animations"]];
// Where a video stands, in the order the filter lists it: a running job and an open failure come before its step
export const STAGES = ["working", "failed", "empty", "writing", "review", "voiceover", "visuals", "render", "upload",
  "uploaded", "edit", "exported", "published"];
export const NO_FILTERS = { q: "", kind: "", channel: "", series: "", stage: "", age: "", language: "" };
export const FACETS = ["kind", "channel", "series", "stage", "age", "language"];
// The series filter's value for a video that is in no series (TASK-148). It is never a series' id: an id starts
// with a letter or a digit.
export const NO_SERIES = "-";

export function stageOf(p) { return p.job ? "working" : p.failure ? "failed" : p.step || ""; }

// The value a video has for a filter ("" when it has none)
export function valueOf(p, key) {
  if (key === "kind") return p.kind === "animation" ? "animation" : "video";
  if (key === "channel") return (p.channel && p.channel.id) || "";
  if (key === "series") return (p.series && p.series.id) || NO_SERIES;
  if (key === "stage") return stageOf(p);
  if (key === "age") return p.age || "";
  if (key === "language") return p.language || "";
  return "";
}

// Every word of the search is somewhere in the video's title, topic or folder name, or in its series' name
export function found(p, q) {
  const words = String(q || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const text = `${p.title || ""} ${p.topic || ""} ${p.slug || ""} ${(p.series && p.series.name) || ""}`.toLowerCase();
  return words.every(w => text.includes(w));
}

export function matches(p, f) {
  return found(p, f.q) && FACETS.every(key => !f[key] || valueOf(p, key) === f[key]);
}

export function filterVideos(projects, f) { return projects.filter(p => matches(p, f)); }

export function filtering(f) { return !!String(f.q || "").trim() || FACETS.some(key => !!f[key]); }

// What a filter offers: every value the videos have for it, as { value, count }, the count being the videos that
// choice would show with the other filters as they are. The value chosen now is always among them, even when no
// video has it any more (a job that ended while "Working" was chosen), so the bar always shows what is filtering.
// `order` (a list of values) sorts them; values it does not name come after, by name.
export function choices(projects, f, key, order = null) {
  const others = projects.filter(p => matches(p, { ...f, [key]: "" }));
  const values = [...new Set([...projects.map(p => valueOf(p, key)), f[key]].filter(Boolean))];
  const at = v => { const i = order ? order.indexOf(v) : -1; return i < 0 ? Infinity : i; };
  values.sort((a, b) => at(a) - at(b) || (a < b ? -1 : a > b ? 1 : 0));
  return values.map(value => ({ value, count: others.filter(p => valueOf(p, key) === value).length }));
}

// The filters as kept between visits, made safe for the videos there are now: only known keys, only text, and a
// choice that no video has any more (a channel that was removed) is dropped, so the page never shows nothing for a
// filter its bar no longer offers.
export function cleanFilters(saved, projects) {
  const f = { ...NO_FILTERS };
  if (!saved || typeof saved !== "object") return f;
  if (typeof saved.q === "string") f.q = saved.q.slice(0, 200);
  for (const key of FACETS) {
    const v = saved[key];
    if (typeof v === "string" && v && projects.some(p => valueOf(p, key) === v)) f[key] = v;
  }
  return f;
}

// "12 videos", or "3 of 12 videos" while a filter hides some
export function countText(shown, all) {
  const videos = `${all} video${all === 1 ? "" : "s"}`;
  return shown === all ? videos : `${shown} of ${videos}`;
}
