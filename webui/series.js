// Series (TASK-148): what the Series page and a video's page say and work out, kept apart from the pages so that
// it can be tested (webui/tests/series.test.mjs). A series as the server gives it: { id, name, kind ("limited" or
// "ongoing"), planned (a limited one's number of episodes), about, episodes (the videos' folder names, in order) }.
// A video's own facts about its series (its `series` in the list of videos): { id, name, kind, episode, planned,
// count, label }.

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// "Episode 3 of 8" in a limited series, "Episode 3" in a full one
export function episodeLabel(number, s) {
  return s.kind === "limited" && s.planned ? `Episode ${number} of ${s.planned}` : `Episode ${number}`;
}

// A limited series that has every episode it plans
export function seriesComplete(s) { return s.kind === "limited" && s.episodes.length >= (s.planned || 0); }

// How many episodes a series has: "3 of 8 episodes" in a limited one, "5 episodes" in a full one
export function episodeCount(s) {
  const n = s.episodes.length;
  return s.kind === "limited" ? `${n} of ${plural(s.planned || 0, "episode")}` : plural(n, "episode");
}

// What a series says of itself: "Limited series · 3 of 8 episodes", "Full series · 5 episodes"
export function seriesFacts(s) { return `${s.kind === "limited" ? "Limited series" : "Full series"} · ${episodeCount(s)}`; }

// How many episodes a limited series still lacks ("" when none, and for a full series, which has no end)
export function seriesLacks(s) {
  const lacks = s.kind === "limited" ? (s.planned || 0) - s.episodes.length : 0;
  return lacks > 0 ? `${plural(lacks, "more episode")} to make: this series plans ${s.planned}.` : "";
}

// The episodes as the series' page lists them: each with its number, its label and its video (null when the
// video's folder is no longer there)
export function seriesRows(s, projects) {
  const by = new Map((projects || []).map(p => [p.slug, p]));
  return s.episodes.map((slug, i) => ({ slug, number: i + 1, label: episodeLabel(i + 1, s), video: by.get(slug) || null }));
}

// The videos that can join a series: those in none (a video is an episode of one series at a time)
export function outsideSeries(projects) { return (projects || []).filter(p => !p.series); }

// The list with the item at `from` moved to `to` (an episode moved up or down); null when it cannot move there
export function moved(list, from, to) {
  if (!Number.isInteger(from) || !Number.isInteger(to) || from === to) return null;
  if (from < 0 || to < 0 || from >= list.length || to >= list.length) return null;
  const out = [...list];
  out.splice(to, 0, ...out.splice(from, 1));
  return out;
}

// "Leo and the Moon · Episode 2 of 3": what a card and a video's page say of the video's series
export function episodeText(facts) { return facts ? `${facts.name} · ${facts.label}` : ""; }

// Whether a title or a description already names the series and this episode's number
export function namesEpisode(text, facts) {
  const t = String(text || "").toLowerCase();
  return t.includes(String(facts.name).toLowerCase()) && new RegExp(`\\bepisode\\s+${facts.episode}\\b`).test(t);
}

// The title with the series and the episode's number after it ("Leo lands | Leo and the Moon, Episode 2"); null
// when the title already says it, or when it would be longer than YouTube's 100 characters
export function episodeTitle(title, facts, limit = 100) {
  const t = String(title || "").trim();
  if (!t || namesEpisode(t, facts)) return null;
  const out = `${t} | ${facts.name}, Episode ${facts.episode}`;
  return out.length <= limit ? out : null;
}

// The line a description gets: "Episode 2 of 3 of the series “Leo and the Moon”."
export function episodeLine(facts) { return `${facts.label} of the series “${facts.name}”.`; }

// The description with that line added: as a paragraph of its own at the end, before a last line of hashtags
// (which YouTube reads from the end). null when the description already says it.
export function withEpisodeLine(description, facts) {
  const text = String(description || "").replace(/\s+$/, "");
  if (namesEpisode(text, facts)) return null;
  const line = episodeLine(facts);
  if (!text) return line;
  const lines = text.split("\n");
  const last = lines[lines.length - 1].trim();
  if (/^(#[^\s#]+\s*)+$/.test(last)) {
    const body = lines.slice(0, -1).join("\n").replace(/\s+$/, "");
    return body ? `${body}\n\n${line}\n\n${last}` : `${line}\n\n${last}`;
  }
  return `${text}\n\n${line}`;
}

// The choices a "Series" list gives a video: none, then each series; one that is complete is offered only to the
// video that is already in it
export function seriesChoices(list, current) {
  return [{ value: "", label: "None", disabled: false },
    ...(list || []).map(s => ({ value: s.id, label: s.full && s.id !== current ? `${s.name} (complete)` : s.name,
      disabled: !!s.full && s.id !== current }))];
}
