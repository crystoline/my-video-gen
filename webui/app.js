"use strict";
// MyVideoGen web UI. Plain JavaScript, no build step. Talks to webui.py's JSON API.

const $app = document.getElementById("app");
const S = {
  view: null, status: null,
  slug: null, project: null, draft: null, dirty: false, tab: "script", settingsPage: null,
  job: null, jobLines: [], logJobId: null, activitySig: "",
};
const SOURCES = { nasa: "NASA images", stock_video: "Stock video", stock_photo: "Stock photo",
  cartoon: "Cartoons & animation", archive: "Archive & museums", ai: "AI-generated" };
const STEP_LABELS = {
  empty: "Not started", writing: "Writing script", review: "Needs review", voiceover: "Needs voiceover",
  visuals: "Needs visuals", render: "Ready to render", upload: "Ready for review", uploaded: "Uploaded",
  edit: "In the editor", exported: "Exported", published: "Published",
};
const RESUME = {
  empty: ["script", "Resume script"], writing: ["script", "View progress"],
  review: ["script", "Review script"], voiceover: ["script", "Generate voiceover"],
  visuals: ["visuals", "Review visuals"], render: ["video", "Render video"],
  upload: ["video", "Review video"], uploaded: ["video", "Open video"],
  edit: ["editor", "Open editor"], exported: ["editor", "Open editor"], published: ["editor", "Open editor"],
};
const STEPS = [["review", "Script"], ["voiceover", "Voiceover"], ["visuals", "Visuals"], ["render", "Render"], ["upload", "Export"]];
const TONES = {
  natural: "Natural: the ElevenLabs audio as delivered",
  soft: "Soft: tames harsh “s” sounds and the 3 kHz edge, adds a little body",
  warm: "Warm: a stronger version of soft, for bright or thin voices",
};
const WPM = 150;

// ---------------------------------------------------------------- helpers
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = v;
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : String(kid));
  }
  return el;
}

// Pictures and videos of the project view. When the view is rebuilt (a job starts or ends, a save, a new pick),
// the elements already on the page are moved into the new layout instead of being created again, so the other
// scenes do not go black and load again, and a video that is playing keeps playing. Only a changed file
// (its URL carries the file's version) gets a new element.
let mediaPool = null;
function media(tag, attrs) {
  const key = `${tag} ${attrs.class || ""} ${attrs.src}`;
  const kept = mediaPool && mediaPool.get(key);
  if (kept && kept.length) return kept.shift();
  const el = h(tag, attrs);
  el.dataset.keep = key;
  return el;
}
function withKeptMedia(root, build) {
  mediaPool = new Map();
  root.querySelectorAll("[data-keep]").forEach(el => {
    const list = mediaPool.get(el.dataset.keep) || [];
    list.push(el);
    mediaPool.set(el.dataset.keep, list);
  });
  try { build(); } finally { mediaPool = null; }
}

async function api(method, url, body, isForm) {
  const opts = { method, headers: { "X-Requested-By": "myvideogen" } };
  if (body !== undefined) {
    if (isForm) opts.body = body;
    else { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `${r.status} ${r.statusText}`);
  return data;
}

let toastTimer = null;
function toast(msg, bad) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast" + (bad ? " bad" : "");
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, bad ? 9000 : 3500);
}

function ago(ts) {
  if (!ts) return "";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

// A pause inside a narration (TASK-113): "[pause]" or "[pause 0.8]" where the voice should stop for a moment. It is
// not a word: never read aloud, never shown in captions, and not counted here.
const PAUSE_MARK = /\[\s*pause(?![a-z])[^\]]*\]/gi;
function pauseMarks(text) { return ((text || "").match(PAUSE_MARK) || []).length; }
function saidText(text) { return (text || "").replace(PAUSE_MARK, " ").replace(/\s+/g, " ").trim(); }
function words(text) { return saidText(text).split(/\s+/).filter(Boolean).length; }
function sceneStats(text) {
  const w = words(text), c = saidText(text).length, p = pauseMarks(text);
  return `${w} words · ${c} characters · ~${Math.round(w * 60 / WPM)} s` + (p ? ` · ${p} pause${p === 1 ? "" : "s"} inside` : "");
}
function active(job) { return job && (job.status === "queued" || job.status === "running"); }
function chip(text, cls) { return h("span", { class: "chip" + (cls ? " " + cls : "") }, text); }

// ---------------------------------------------------------------- job following
const followers = new Map();
function follow(job, onUpdate, onDone) {
  if (followers.has(job.id)) return;
  const f = { lines: [], timer: null, stopped: false };
  followers.set(job.id, f);
  const tick = async () => {
    if (f.stopped) return;
    try {
      const j = await api("GET", `/api/jobs/${job.id}?since=${f.lines.length}`);
      f.lines.push(...(j.lines || []));
      if (onUpdate) onUpdate(j, f.lines);
      if (active(j)) { f.timer = setTimeout(tick, 1000); return; }
      followers.delete(job.id);
      if (j.status === "failed") toast(`${j.label} failed: ${j.error}`, true);
      else toast(`${j.label}: done`);
      if (onDone) onDone(j, f.lines);
    } catch (e) {
      if (String(e.message).includes("Unknown job")) { followers.delete(job.id); return; }
      f.timer = setTimeout(tick, 2500);
    }
  };
  tick();
}
function stopFollowers() {
  for (const f of followers.values()) { f.stopped = true; clearTimeout(f.timer); }
  followers.clear();
}

async function pollActivity() {
  try {
    const jobs = await api("GET", "/api/jobs?active=1");
    const el = document.getElementById("activity");
    if (jobs.length) {
      const j = jobs.find(x => x.status === "running") || jobs[0];
      el.replaceChildren(h("span", { class: "spinner" }),
        h("span", {}, `${j.label}${j.project ? " · " + j.project : ""}${jobs.length > 1 ? ` (+${jobs.length - 1} waiting)` : ""}`));
      el.hidden = false;
    } else el.hidden = true;
    if (S.view === "project" && S.slug) {
      const mine = jobs.find(x => x.project === S.slug && !x.stops);   // (a 3D render leaves its video free: the Editor follows it)
      if (mine && !followers.has(mine.id)) watchProjectJob(mine);
      for (const j of jobs)   // a 3D render the Editor did not start itself (the Assistant's): it takes its clip when it ends
        if (j.stops && j.asset && j.project === S.slug && S.editor && S.editor.renders && !S.editor.renders[j.asset]) S.editor.followRender(j.asset, j);   // (no asset: an export's 3D scenes, which the Export dialog follows)
    }
    const sig = jobs.map(x => x.id + x.status).join(",");
    if (S.view === "projects" && sig !== S.activitySig) refreshProjectCards();
    S.activitySig = sig;
  } catch (e) { /* server restarting */ }
  setTimeout(pollActivity, 2500);
}

// ---------------------------------------------------------------- routing
let currentHash = location.hash;
window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", e => {
  if (S.dirty || S.settingsPage?.hasChanges()) { e.preventDefault(); e.returnValue = ""; }
});

async function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  const leavingProject = S.view === "project" && !(parts[0] === "p" && parts[1] === S.slug);
  const leavingSettings = S.view === "settings" && parts[0] !== "settings";
  const unsaved = leavingProject && S.dirty ? "script changes" : leavingSettings && S.settingsPage?.hasChanges() ? "settings" : "";
  if (unsaved && !confirm(`You have unsaved ${unsaved}. Leave without saving?`)) {
    history.replaceState(null, "", currentHash);
    return;
  }
  const changedPage = currentHash !== location.hash;
  currentHash = location.hash;
  if (changedPage) window.scrollTo(0, 0);
  if (leavingProject) { S.dirty = false; hideSaveBar(); }
  if (leavingSettings) S.settingsPage = null;
  if (!(parts[0] === "p" && parts[1])) unmountEditor();
  const page = ["queue", "settings", "library", "series"].includes(parts[0]) ? parts[0] : "projects";
  document.querySelectorAll("[data-nav]").forEach(a => {
    const selected = a.dataset.nav === page;
    a.classList.toggle("active", selected);
    if (selected) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  try {
    if (!S.status && page !== "settings") S.status = await api("GET", "/api/status");
    if (page !== "settings") await seriesLogic();   // (what the pages say of a video's series: webui/series.js)
    if (parts[0] === "p" && parts[1]) await showProject(parts[1], parts[2] || "script");
    else if (parts[0] === "queue") { stopFollowers(); S.view = "queue"; await showQueue(); }
    else if (parts[0] === "series") { stopFollowers(); S.view = "series"; await showSeries(parts[1]); }
    else if (parts[0] === "library") { stopFollowers(); S.view = "library"; await showLibrary(); }
    else if (parts[0] === "settings") {
      if (S.view !== "settings") stopFollowers();
      S.view = "settings";
      await showSettings(parts[1]);
    }
    else { stopFollowers(); S.view = "projects"; await showProjects(); }
  } catch (e) {
    $app.replaceChildren(h("div", { class: "panel callout bad" }, h("h2", {}, "Something went wrong"), h("p", {}, e.message)));
  }
  syncAssistant();
}

// ---------------------------------------------------------------- the Assistant
// The chat dock (webui/assistant.js, docs/ASSISTANT_PRD.md) lives beside #app and is mounted once, when Settings
// switch it on; after each route it is told which video the page is about, so it shows that video's thread.
let assistant = null, assistantLoading = null;
const ASSISTANT_TABS = { script: "the Script tab", visuals: "the Visuals tab", video: "the Video tab", short: "the Short tab",
  editor: "the Editor", log: "the Log tab" };
// What the creator is looking at, sent with each message (FR-A9): the page, the tab, the selected scene, and in the
// Editor the selected clip and the playhead (frames at 30 per second), with the unsaved-work flags.
function assistantWhere() {
  if (S.view === "project" && S.slug) {
    const title = (S.project && S.project.title) || S.slug;
    const w = { slug: S.slug, route: location.hash, page: "project", tab: S.tab,
      where: `${ASSISTANT_TABS[S.tab] || S.tab} of “${title}”`,
      scene: S.tab === "script" && S.draft && S.draft.scenes.length ? (S.scriptScene || 0) + 1 : null,
      dirty: !!S.dirty, editor_dirty: !!(S.editor && S.editor.dirty) };
    const ed = S.tab === "editor" && S.editor;
    if (ed && ed.doc) {
      w.frame = ed.frame || 0;
      const c = ed.sel && ed.clip ? ed.clip(ed.sel) : null;
      if (c) w.clip = { id: c.id, track: c.track, name: c.name || c.text || ((ed.doc.assets || {})[c.asset] || {}).name || c.track };
    }
    return w;
  }
  const page = ["queue", "settings", "library", "series"].includes(S.view) ? S.view : "videos";
  const where = { queue: "the topic queue", settings: "the Settings page", library: "the Library page", series: "the Series page",
    videos: "the Videos page" }[page];
  return { slug: null, route: location.hash || "#/", page, where };
}
// A change the Assistant made (or undid): the page showing that video takes the saved copy. The Script tab keeps
// unsaved edits (an edit is refused while there are some); the Editor reloads unless it has unsaved changes.
async function assistantReload(what, slug) {
  if (S.view !== "project" || S.slug !== slug) return;
  if (what === "editor") { if (S.editor && S.editor.reload) await S.editor.reload(); return; }
  if ((what === "job" || what === "project") && S.tab === "editor") return;   // (the Editor follows its own jobs)
  try { await loadProject(true); } catch (e) { toast(e.message, true); }
}
function assistantStore() {
  return {
    get: k => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
  };
}
async function syncAssistant() {
  const on = !!(S.status && S.status.assistant && S.status.assistant.on);
  if (!on) { if (assistant) { assistant.unmount(); assistant = null; } return; }
  if (!assistant) {
    try {
      const m = await (assistantLoading ||= import("/static/assistant.js"));
      if (!assistant && S.status.assistant.on) {
        assistant = m.mountAssistant({ dock: document.getElementById("assistant"), button: document.getElementById("assistant-toggle"),
          body: document.body, api, h, toast, store: assistantStore(), where: assistantWhere,
          chips: () => !!(S.status && S.status.assistant && S.status.assistant.chips),
          navigate: route => { location.hash = route; }, reload: assistantReload });
      }
    } catch (e) { assistantLoading = null; toast(`The Assistant could not load (${e.message})`, true); return; }
  }
  assistant.follow(S.view === "project" ? S.slug : null);
}

// ---------------------------------------------------------------- videos list
async function showProjects() {
  S.slug = null; S.project = null; S.draft = null;
  // (TASK-148) The series a new video can join. "New episode" on a series' page comes here with its series chosen.
  let seriesList = [];
  const requested = location.hash;
  try { seriesList = (await api("GET", "/api/series")).series; } catch (e) { /* the forms then offer no series */ }
  if (S.view !== "projects" || location.hash !== requested) return;   // (the creator went elsewhere meanwhile)
  const joining = seriesList.some(x => x.id === S.newSeries && !x.full) ? S.newSeries : "";
  S.newSeries = null;
  const box = h("section", { class: "panel stack create-panel", "aria-labelledby": "create-heading" });
  const forms = {};
  const draw = () => {
    const mode = S.newMode || "claude";
    const seg = (k, label) => h("button", { type: "button", class: mode === k ? "active" : "",
      "aria-pressed": String(mode === k),
      onclick: () => {
        if (mode === k) return;
        S.newMode = k;
        draw();
        box.querySelector('[aria-pressed="true"]').focus();
      } }, label);
    box.replaceChildren(
      h("div", { class: "row between" }, h("h2", { id: "create-heading" }, "New video"),
        h("div", { class: "seg" }, seg("claude", "Start with a topic"), seg("manual", "Paste a script"), seg("animation", "New animation"))),
      forms[mode] ||= (mode === "manual" ? manualForm : mode === "animation" ? animationForm : claudeForm)(seriesList, joining));
  };
  draw();
  $app.replaceChildren(h("h1", { class: "workspace-heading" }, "Videos"), box,
    h("section", { class: "library", "aria-labelledby": "library-heading" },
      h("div", { class: "row between" }, h("h2", { id: "library-heading" }, "Your projects"),
        h("a", { href: "#/queue" }, "Open topic queue")),
      h("p", { id: "spendtotal", class: "muted small", hidden: true }),
      h("div", { id: "video-filters", class: "video-filters", hidden: true }),
      h("p", { id: "video-count", class: "muted small lib-count", role: "status", hidden: true }),
      h("div", { id: "cards", class: "cards" }, h("p", { class: "muted" }, "Loading…"))),
    h("div", { id: "perf" }));
  await refreshProjectCards();
}

// The Videos page's filters (TASK-147). What they show is worked out in webui/videos.js; the choice is kept in the
// browser, so it is there again after a reload.
const VIDEO_FILTERS_KEY = "mvg-videos";
let videosModule = null;
function storedVideoFilters() { try { return JSON.parse(localStorage.getItem(VIDEO_FILTERS_KEY) || "null"); } catch (e) { return null; } }
function keepVideoFilters(f) { try { localStorage.setItem(VIDEO_FILTERS_KEY, JSON.stringify(f)); } catch (e) { /* private mode */ } }
const VIDEO_FILTERS = [   // [key, what "no choice" reads, the label of a value]
  ["channel", "Any channel", (v, projects) => ((projects.find(p => p.channel && p.channel.id === v) || {}).channel || {}).name || v],
  ["series", "Any series", (v, projects) => v === "-" ? "Not in a series" : ((projects.find(p => p.series && p.series.id === v) || {}).series || {}).name || v],
  ["stage", "Any stage", v => ({ working: "Working now", failed: "Failed or interrupted" })[v] || STEP_LABELS[v] || v],
  ["age", "Any audience", v => ageLabel(v)],
  ["language", "Any language", v => ((S.status && S.status.languages) || {})[v] || v],
];

// The bar above the cards: the kinds as buttons, a search, and a list for each thing the videos differ in. The
// search box is made once, so typing in it is never interrupted by the page drawing itself again.
function drawVideoFilters(bar, projects, f, V) {
  const set = (key, value) => { f[key] = value; keepVideoFilters(f); drawVideos(); };
  let ui = bar._ui;
  if (!ui) {
    ui = bar._ui = {
      q: h("input", { type: "search", class: "grow", placeholder: "Search by title or topic", "aria-label": "Search the videos",
        value: f.q, oninput: e => set("q", e.target.value) }),
      kinds: h("div", { class: "seg lib-kinds", role: "group", "aria-label": "Kind of video" }),
      lists: h("div", { class: "row video-lists" }),
    };
    bar.replaceChildren(h("div", { class: "row lib-bar" }, ui.kinds, ui.q), ui.lists);
  }
  if (ui.q.value !== f.q) ui.q.value = f.q;
  // (the control just used keeps the focus, though the lists are drawn again)
  const focused = ui.used || (document.activeElement && bar.contains(document.activeElement) ? document.activeElement.dataset.filter : "");
  ui.used = "";
  const kinds = V.choices(projects, f, "kind", V.KINDS.map(k => k[0]));
  ui.kinds.hidden = kinds.length < 2;
  const all = projects.filter(p => V.matches(p, { ...f, kind: "" })).length;
  ui.kinds.replaceChildren(...[{ value: "", count: all }, ...kinds].map(k => h("button", { type: "button", "data-filter": `kind:${k.value}`,
    class: f.kind === k.value ? "active" : "", "aria-pressed": String(f.kind === k.value), onclick: () => set("kind", k.value) },
    k.value ? (V.KINDS.find(x => x[0] === k.value) || [0, k.value])[1] : "All", h("span", { class: "lib-n" }, k.count))));
  const lists = VIDEO_FILTERS.map(([key, any, label]) => {
    const rows = V.choices(projects, f, key, key === "stage" ? V.STAGES : key === "age" ? (S.status.ages || []).map(a => a[0])
      : key === "series" ? [...projects.filter(p => p.series).sort((a, b) => a.series.name.localeCompare(b.series.name)).map(p => p.series.id), "-"]
        : null);   // (the series by name, then "Not in a series")
    if (rows.length < 2 && !f[key]) return null;   // (nothing to choose between)
    return h("select", { "data-filter": key, "aria-label": any.replace("Any ", "Filter by "), title: any.replace("Any ", "Filter by "),
      onchange: e => { ui.used = key; set(key, e.target.value); } },
      h("option", { value: "" }, any),
      rows.map(r => h("option", { value: r.value, selected: r.value === f[key] ? true : null }, `${label(r.value, projects)} (${r.count})`)));
  }).filter(Boolean);
  if (V.filtering(f)) lists.push(h("button", { type: "button", class: "small", "data-filter": "clear", onclick: () => clearVideoFilters() }, "Clear filters"));
  ui.lists.replaceChildren(...lists);
  ui.lists.hidden = !lists.length;
  if (focused) { const el = [...bar.querySelectorAll("[data-filter]")].find(x => x.dataset.filter === focused); if (el) el.focus(); }
}
function clearVideoFilters() {
  const st = S.videos;
  if (!st || !st.V) return;
  Object.assign(st.f, st.V.NO_FILTERS);
  keepVideoFilters(st.f);
  drawVideos();
}

// The cards of the videos the filters show, with the bar and the count ("3 of 12 videos"). With one video or none
// there is nothing to filter: the bar is hidden and no filter applies.
function drawVideos() {
  const box = document.getElementById("cards"), bar = document.getElementById("video-filters"), count = document.getElementById("video-count");
  const st = S.videos;
  if (!box || !bar || !count || !st || !st.all) return;
  const projects = st.all, V = projects.length > 1 ? st.V : null;
  bar.hidden = count.hidden = !V;
  if (!projects.length) {
    box.replaceChildren(h("p", { class: "library-empty muted" }, "Create a video above or start with an idea from your topic queue."));
    return;
  }
  if (V) drawVideoFilters(bar, projects, st.f, V);
  const shown = V ? V.filterVideos(projects, st.f) : projects;
  if (V) count.textContent = V.countText(shown.length, projects.length);
  if (!shown.length) {
    box.replaceChildren(h("p", { class: "library-empty muted" }, "No video matches these filters. ",
      h("button", { type: "button", class: "small", onclick: () => clearVideoFilters() }, "Clear filters")));
    return;
  }
  box.replaceChildren(...shown.map(videoCard));
}

// A channel dropdown (only when there is more than one channel). onPick(id) is called on change.
function channelSelect(value, onPick) {
  const ch = (S.status && S.status.channels) || { list: [] };
  if (ch.list.length < 2) return null;
  return h("select", { title: "Channel", onchange: e => onPick(e.target.value) },
    ch.list.map(c => h("option", { value: c.id, selected: c.id === (value || ch.default) ? true : null }, c.name)));
}
// Who a video is for (an age range): the writer, the fact-checker, the visual plans and the AI images follow it
function ageSelect(value, onPick) {
  return h("select", { title: "Who the video is for", onchange: e => onPick(e.target.value) },
    (S.status.ages || []).map(([v, label]) => h("option", { value: v, selected: v === value ? true : null }, label)));
}
function ageLabel(v) { const a = (S.status.ages || []).find(x => x[0] === v); return a ? a[1] : v; }
function channelAge(id) {
  const ch = S.status.channels, c = ch && ch.list.find(x => x.id === (id || ch.default));
  return (c && c.age) || "18+";
}
function defaultChannel() { const ch = S.status && S.status.channels; return ch ? ch.list.find(c => c.id === ch.default) : null; }

// What a stage of this project still needs set up, as one sentence ("" when ready). The server makes the
// same checks before it queues the job.
function setupText(p, stage) { return ((p.setup && p.setup[stage]) || []).join(" "); }

function setupNote(text) {
  return h("p", { class: "setup-note small" }, text, " ", h("a", { href: "#/settings/setup" }, "View setup"));
}

async function createProject(data, submit) {
  if (submit.disabled) return;
  submit.disabled = true;
  submit.setAttribute("aria-busy", "true");
  try {
    const r = await api("POST", "/api/projects", data);
    location.hash = `#/p/${r.slug}`;
  } catch (err) {
    toast(err.message, true);
  } finally {
    submit.disabled = false;
    submit.removeAttribute("aria-busy");
  }
}

function claudeForm(seriesList, joining) {
  let channel = S.status.channels.default, series = joining || "";
  const pickSeries = seriesSelect(seriesList, series, v => { series = v; });
  const topic = h("input", { placeholder: "Why do stars twinkle?", required: true, maxlength: 200 });
  const minutes = h("input", { type: "number", min: 1, max: 30, step: 0.5, value: (defaultChannel() || {}).minutes || 6, style: "width:5.5rem" });
  let age = channelAge(channel);
  const pickAge = ageSelect(age, v => { age = v; });
  const pickChannel = channelSelect(channel, id => {
    channel = id;
    const c = S.status.channels.list.find(x => x.id === id);
    if (c) minutes.value = c.minutes;
    age = pickAge.value = channelAge(id);   // (each channel has its own audience)
  });
  const needsKey = S.status.keys.anthropic === false;
  const auto = h("input", { type: "checkbox", checked: true, onchange: () => { submit.textContent = auto.checked ? "Prepare the whole video" : "Generate script"; } });
  const submit = h("button", { class: "primary", type: "submit", disabled: needsKey }, "Prepare the whole video");
  return h("form", { class: "stack", onsubmit: e => {
    e.preventDefault();
    createProject({ topic: topic.value, minutes: Number(minutes.value), channel, age, auto: auto.checked, series: series || undefined }, submit);
  } },
    h("div", { class: "create-fields" + (pickChannel ? " with-channel" : "") },
      h("label", {}, h("span", {}, "Video topic"), topic),
      h("label", {}, h("span", {}, "Length (minutes)"), minutes),
      h("label", {}, h("span", {}, "Audience"), pickAge),
      pickChannel ? h("label", {}, h("span", {}, "Channel"), pickChannel) : null),
    seriesField(pickSeries),
    autoOption(auto),
    h("div", { class: "row create-action" },
      submit, h("p", { class: "muted small" }, "Script generation and fact-checking use Claude API credits.")),
    needsKey ? setupNote("Add your Anthropic API key in .env to generate scripts.") : null);
}

// "Prepare the whole video": Claude also applies the fact-check fixes, suggests on-screen text, charts,
// transitions, motion and pauses, plans and fetches every visual (AI within the budget in Settings) and places
// the music pauses, then stops for your review. Shown with what it may spend.
// (TASK-146) What one AI picture for a scene costs: the price in Settings, times what the model charges for a
// picture as large as the video (the server works it out)
function aiImagePrice() {
  const ai = (S.status && S.status.ai_image) || {};
  return Number(ai.price ?? ((S.status && S.status.settings) || {}).AI_IMAGE_COST ?? 0);
}

// (TASK-146) How many times its own size a visual of w × h is shown in a video of the given size: it fills the
// frame, so the larger of the two ratios. Over 1.05 it is "scaled up" (as an export counts it).
function scaledUp(own, video) {
  if (!own || !video || !own[0] || !own[1]) return 0;
  const times = Math.max(video[0] / own[0], video[1] / own[1]);
  return times > 1.05 ? times : 0;
}

function autoOption(checkbox) {
  const st = S.status.settings || {};
  const fal = S.status.keys.fal && st.AI_VISUALS !== "off";
  const takes = S.status.keys.anthropic ? Math.min(4, Math.max(1, Number(st.AI_TAKES || 1))) : 1;
  const images = fal ? Number(st.AUTO_AI_IMAGES || 0) * takes : 0;
  const clips = fal && st.AI_VISUALS === "images_and_video" ? Number(st.AUTO_AI_CLIPS || 0) : 0;
  const spend = [images ? `up to ${images} AI image${images === 1 ? "" : "s"}${takes > 1 ? ` (${takes} takes of each, Claude keeps the best)` : ""} (about $${(images * aiImagePrice() + 1e-9).toFixed(2)})` : "",
    clips ? `up to ${clips} animated clip${clips === 1 ? "" : "s"} (about $${(clips * Number(st.AI_ANIMATE_COST || 0)).toFixed(2)})` : ""].filter(Boolean);
  return h("label", { class: "row", style: "align-items:flex-start" }, checkbox,
    h("span", { style: "margin:0" }, h("strong", {}, "Prepare the whole video for review"),
      h("span", { class: "muted small" }, " Claude fact-checks and applies the fixes, suggests on-screen text and charts, transitions, " +
        "motion and pauses, plans every visual and picks each one from the previews, decides when the music pauses, then stops for you to " +
        "review before the narration is made. " + (spend.length ? `It may spend ${spend.join(" and ")} on fal.ai; change the limits in Settings.`
          : "No paid AI visuals (turn AI visuals on in Settings to allow some)."))));
}

// Rough preview of how a pasted script will be split (the server does the real split)
function manualStats(text) {
  const w = words(text);
  if (!w) return "Separate scenes with a blank line, or start lines with “Scene 1:”, “Scene 2:”…";
  const body = text.split("\n").filter(l => !/^\s*[\[(]?\s*visual\s*[:\-–—]/i.test(l)).join("\n");
  const blocks = body.split(/\n\s*\n|\n(?=\s*[\[(]?\s*scene\s*\d)/i).filter(b => b.trim()).length;
  const scenes = blocks > 1 ? `${blocks} scenes` : w > 50 ? `about ${Math.max(2, Math.round(w / 30))} scenes (split automatically into about two sentences each)` : "1 scene";
  return `${w} words · ${body.trim().length} characters · ~${(w / WPM).toFixed(1)} min · ${scenes}`;
}

function manualForm(seriesList, joining) {
  const title = h("input", { placeholder: "Title, e.g. The day the Moon saved Earth", required: true, maxlength: 100, style: "width:100%" });
  const stats = h("div", { class: "muted small" }, manualStats(""));
  const text = h("textarea", { rows: 12, required: true, placeholder:
    "Scene 1: Four billion years ago, a day on Earth lasted just six hours.\nVisual: nasa: early Earth\n\n" +
    "Scene 2: The Moon was much closer then, and its pull raised enormous tides.\nVisual: giant ocean waves\n\n" +
    "…or paste the whole speech as one block and it is split into scenes for you.",
    oninput: () => { stats.textContent = manualStats(text.value); } });
  const submit = h("button", { class: "primary", type: "submit" }, "Create video");
  const note = setupNote("Add an Anthropic API key to use Claude, or turn off both options to create the project locally.");
  const updateSetup = () => {
    const needsKey = S.status.keys.anthropic === false && (suggest.checked || check.checked);
    note.hidden = !needsKey;
    submit.disabled = needsKey || submit.hasAttribute("aria-busy");
  };
  const suggest = h("input", { type: "checkbox", checked: true, onchange: updateSetup });
  const check = h("input", { type: "checkbox", checked: true, onchange: updateSetup });
  // (the whole preparation includes the fact-check and Claude's visuals, whatever the two boxes above say)
  const auto = h("input", { type: "checkbox", checked: false, onchange: () => {
    suggest.disabled = check.disabled = auto.checked; if (auto.checked) suggest.checked = check.checked = true; updateSetup();
  } });
  updateSetup();
  let channel = S.status.channels.default, age = channelAge(channel), series = joining || "";
  const pickAge = ageSelect(age, v => { age = v; });
  const pickChannel = channelSelect(channel, id => { channel = id; age = pickAge.value = channelAge(id); });
  const pickSeries = seriesSelect(seriesList, series, v => { series = v; });
  return h("form", { class: "stack", onsubmit: async e => {
    e.preventDefault();
    await createProject({ mode: "manual", title: title.value, script: text.value,
      suggest: suggest.checked, factcheck: check.checked, channel, age, auto: auto.checked, series: series || undefined }, submit);
    updateSetup();
  } },
    pickChannel ? h("label", {}, h("span", {}, "Channel"), pickChannel) : null,
    h("label", {}, h("span", {}, "Title"), title),
    h("label", { class: "age-field" }, h("span", {}, "Audience"), pickAge),
    seriesField(pickSeries),
    h("label", {}, h("span", {}, "Narration, exactly as it should be spoken"), text),
    stats,
    h("p", { class: "muted small" }, "Optional: under a scene, add a line “Visual: ocean waves” to choose its visual search ",
      "(“Visual: nasa: Saturn rings” for NASA images, “Visual: photo: old map” for a still photo)."),
    h("label", { class: "row" }, suggest, h("span", { style: "margin:0" },
      "Let Claude choose visuals for the other scenes and write the description, tags and thumbnail text (about a cent; your narration is not changed)")),
    h("label", { class: "row" }, check, h("span", { style: "margin:0" },
      "Fact-check it with web searches (a few cents). You review the findings before anything is narrated.")),
    autoOption(auto),
    note, h("div", { class: "row create-action" }, submit));
}

// "New animation": a project that is only an edit (the Editor's blank canvas), with no script or narration
function animationForm(seriesList, joining) {
  const title = h("input", { placeholder: "Title, e.g. Rover on Mars", required: true, maxlength: 100, style: "width:100%" });
  let canvas = "9:16", channel = S.status.channels.default, template = "", age = channelAge(channel), series = joining || "";
  const pickSeries = seriesSelect(seriesList, series, v => { series = v; });
  const pick = h("div", { class: "seg" });
  const canvasRow = h("div", {}, h("div", { class: "muted small" }, "Canvas"), pick);
  const draw = () => {
    pick.replaceChildren(...[["9:16", "9:16 vertical"], ["16:9", "16:9 landscape"]].map(([v, label]) =>
      h("button", { type: "button", class: canvas === v ? "active" : "", "aria-pressed": String(canvas === v), onclick: () => { canvas = v; draw(); } }, label)));
    canvasRow.hidden = !!template;   // a template brings its own canvas
  };
  draw();
  // The library's templates (saved in the editor with Save as template…): the edit starts as the template's
  const templates = h("select", { onchange: e => { template = e.target.value; draw(); } }, h("option", { value: "" }, "None: a blank canvas"));
  const templateRow = h("label", {}, h("span", {}, "Template"), templates);
  templateRow.hidden = true;
  api("GET", "/api/library").then(lib => {
    for (const it of (lib.items || []).filter(it => it.kind === "template")) templates.append(h("option", { value: it.id }, `${it.name} (${it.canvas || "?"}, ${it.clips || 0} clips)`));
    templateRow.hidden = templates.options.length < 2;
  }).catch(() => {});
  const pickAge = ageSelect(age, v => { age = v; });
  const pickChannel = channelSelect(channel, id => { channel = id; age = pickAge.value = channelAge(id); });
  const submit = h("button", { class: "primary", type: "submit" }, "Open the editor");
  return h("form", { class: "stack", onsubmit: async e => {
    e.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      const r = await api("POST", "/api/projects", { kind: "animation", title: title.value, canvas, channel, age, template: template || undefined,
        series: series || undefined });
      location.hash = `#/p/${r.slug}/editor`;
    } catch (err) { toast(err.message, true); } finally { submit.disabled = false; }
  } },
    h("label", {}, h("span", {}, "Title"), title),
    templateRow,
    canvasRow,
    pickChannel ? h("label", {}, h("span", {}, "Channel"), pickChannel) : null,
    h("label", { class: "age-field" }, h("span", {}, "Audience"), pickAge),
    seriesField(pickSeries),
    h("p", { class: "muted small" }, "An animation made in the editor from your drawings, footage and sound, with no script, narration or fact-check. Nothing is spent unless you generate with AI."),
    h("div", { class: "row create-action" }, submit));
}

function perfPanel(projects) {
  const uploaded = projects.filter(p => p.youtube || p.short_youtube);
  if (!uploaded.length) return null;
  const fetched = uploaded.map(p => p.stats && p.stats.fetched).filter(Boolean).sort().pop();
  const rows = uploaded.map(p => ({ p, v: (p.stats && p.stats.video) || {}, s: (p.stats && p.stats.short) || {} }))
    .sort((a, b) => (b.v.views || 0) - (a.v.views || 0));
  const num = x => (x == null ? "–" : Number(x).toLocaleString());
  const dur = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
  const btn = h("button", { class: "small", onclick: async () => {
    try {
      const job = await api("POST", "/api/stats/refresh");
      btn.disabled = true; btn.textContent = "Refreshing…";
      follow(job, null, () => refreshProjectCards());
    } catch (e) { toast(e.message, true); }
  } }, "Refresh statistics");
  return h("div", { class: "panel" },
    h("div", { class: "row between" }, h("h2", { style: "margin:0" }, "How your videos are doing"),
      h("div", { class: "row" }, h("span", { class: "muted small" }, fetched ? `Updated ${ago(Date.parse(fetched) / 1000)}` : "Not fetched yet"), btn)),
    h("div", { class: "tablewrap" }, h("table", { class: "stats" },
      h("tr", {}, ["Video", "Views", "Watch time", "Average view", "Likes", "Short views"].map(t => h("th", {}, t))),
      rows.map(({ p, v, s }) => h("tr", {},
        h("td", {}, h("a", { href: `#/p/${p.slug}` }, p.title)),
        h("td", {}, p.youtube ? num(v.views) : "–"),
        h("td", {}, v.minutes_watched == null ? "–" : `${(v.minutes_watched / 60).toFixed(1)} h`),
        h("td", {}, v.avg_view_seconds == null ? "–"
          : `${dur(v.avg_view_seconds)}${v.avg_view_percent != null ? ` (${Math.round(v.avg_view_percent)}%)` : ""}`),
        h("td", {}, p.youtube ? num(v.likes) : "–"),
        h("td", {}, p.short_youtube ? num(s.views) : "–"))))),
    h("p", { class: "muted small" }, "Views and likes are live. Watch time and average view come from YouTube Analytics, which lags a day or two."));
}

// What has been spent, short: "$1.24" or "$0.31 + 5,432 ElevenLabs characters" (narration without a price)
function spendShort(c) {
  const money = c.usd > 0 && c.usd < 0.005 ? "under $0.01" : `$${c.usd.toFixed(2)}`;
  const chars = c.characters && !c.elevenlabs_priced ? `${c.characters.toLocaleString()} ElevenLabs characters` : "";
  return c.usd > 0 || !chars ? money + (chars ? ` + ${chars}` : "") : chars;
}

// The project's spend: a one-line total that opens into a row per kind of paid call
function spendPanel(p) {
  const c = p.costs;
  if (!c || !c.calls) return null;
  const cell = t => {
    const parts = [];
    if (t.service !== "ElevenLabs" || c.elevenlabs_priced) parts.push(spendShort({ usd: t.usd, characters: 0 }));
    if (t.characters) parts.push(`${t.characters.toLocaleString()} characters`);
    else parts.push(`${t.calls} ${t.calls === 1 ? "call" : "calls"}`);
    if (t.searches) parts.push(`${t.searches} web ${t.searches === 1 ? "search" : "searches"}`);
    if (t.unpriced && t.service !== "ElevenLabs") parts.push("model without a price");
    return parts.join(" · ");
  };
  return h("details", { class: "spend small" },
    h("summary", {}, "Spent so far: ", h("strong", {}, spendShort(c))),
    h("table", { class: "kv" }, c.tasks.map(t => h("tr", {}, h("td", {}, `${t.label} (${t.service})`), h("td", {}, cell(t))))),
    c.characters && !c.elevenlabs_priced ? h("p", { class: "muted small" },
      "Narration is counted in characters. Set what 1,000 characters cost on your ElevenLabs plan in Settings to include it in the total.") : null,
    h("p", { class: "muted small" }, "Claude and fal.ai amounts are worked out from each call as it happens, at list prices and your fal.ai prices in Settings."));
}

async function refreshProjectCards() {
  const box = document.getElementById("cards");
  if (!box) return;
  const projects = await api("GET", "/api/projects");
  api("GET", "/api/costs").then(t => {
    const el = document.getElementById("spendtotal");
    if (!el) return;
    el.hidden = !t.videos.calls && !t.outside.calls;
    el.textContent = `Spent on all videos: ${spendShort(t.videos)}`
      + (t.outside.calls ? ` (and ${spendShort(t.outside)} on topic ideas)` : "");
  }).catch(() => {});
  const perf = document.getElementById("perf");
  const panel = perfPanel(projects);
  if (perf) perf.replaceChildren(...(panel ? [panel] : []));
  let V = null;   // (without the filters' module the page still lists every video)
  try { V = await (videosModule ||= import("/static/videos.js")); } catch (e) { videosModule = null; }
  const st = S.videos ||= { f: null };
  st.all = projects; st.V = V;
  if (V && !st.f) st.f = V.cleanFilters(storedVideoFilters(), projects);
  drawVideos();
}

function videoCard(p) {
  const f = !p.job && p.failure;
  const [tab, label] = f ? [f.tab, "Fix and try again"] : RESUME[p.step] || ["script", "Open project"];
  const state = p.job ? jobTitle(p.job) : f ? `${f.stage} ${f.status === "interrupted" ? "interrupted" : "failed"}`
    : STEP_LABELS[p.step] || p.step;
  const tone = f ? "bad" : p.step === "uploaded" ? "ok" : ["review", "voiceover"].includes(p.step) ? "warn" : "accent";
  return h("a", { class: "card", href: `#/p/${p.slug}/${tab}` },
    h("div", { class: "row card-status" }, p.job ? h("span", { class: "spinner", "aria-hidden": "true" }) : null, chip(state, tone)),
    h("div", { class: "card-summary" },
      h("div", {},
        h("h3", { class: "title" }, p.title),
        p.channel ? h("div", { class: "muted small" }, p.channel.name,
          p.age && p.age !== "18+" ? ` · ${ageLabel(p.age)}` : "", p.kind === "animation" ? " · Animation" : "") : null,
        p.series ? h("div", { class: "muted small card-series" }, `${p.series.name} · ${p.series.label}`) : null,
        p.scenes ? h("div", { class: "muted small" }, `${p.scenes} scenes · ~${p.minutes} min`) : null,
        p.costs && p.costs.calls ? h("div", { class: "muted small" }, `Spent ${spendShort(p.costs)}`) : null),
      p.thumbnail_url ? h("div", { class: "thumb" }, h("img", { src: p.thumbnail_url, alt: "", loading: "lazy" })) : null),
    h("div", { class: "card-footer" },
      h("span", { class: "card-action" }, p.job ? "View progress" : label, h("span", { "aria-hidden": "true" }, " →")),
      h("span", { class: "muted small" }, ago(p.updated))));
}

// ---------------------------------------------------------------- series (TASK-148)
// A series is a named group of videos in an order, each an episode with its number (videogen/series.py). What its
// pages say and work out is in webui/series.js; this draws them. #/series lists the series and makes one;
// #/series/<id> is one series with its episodes. Nothing here changes a video: a series is kept beside the videos.
let seriesModule = null;
async function seriesLogic() {
  if (!S.seriesLogic) {
    try { S.seriesLogic = await (seriesModule ||= import("/static/series.js")); } catch (e) { seriesModule = null; }
  }
  return S.seriesLogic || null;
}

// A "Series" list for a video (a new one's form, or its own page): none, then each series; null when there is no
// series to choose. A limited series that has all its episodes is offered only to a video that is already in it.
function seriesSelect(list, value, onPick) {
  const E = S.seriesLogic;
  if (!E || !(list || []).length) return null;
  return h("select", { title: "The series this video is an episode of", onchange: e => onPick(e.target.value) },
    E.seriesChoices(list, value || "").map(c => h("option", { value: c.value, disabled: c.disabled, selected: c.value === (value || "") ? true : null }, c.label)));
}

async function showSeries(id) {
  S.slug = null; S.project = null; S.draft = null;
  const requested = location.hash;
  const E = await seriesLogic();
  if (!E) throw new Error("The Series page could not load. Load the page again.");
  const [data, projects] = await Promise.all([api("GET", "/api/series"), api("GET", "/api/projects")]);
  if (S.view !== "series" || location.hash !== requested) return;   // (the creator went elsewhere meanwhile)
  S.seriesPage = { E, data, projects, id: id || null, editing: false, focus: null };
  drawSeries();
}

// A change made on the Series page: the page then takes the saved series and the videos as they are now
async function seriesChange(change, done) {
  const st = S.seriesPage;
  try {
    const data = await change();
    const projects = await api("GET", "/api/projects");
    if (S.view !== "series" || S.seriesPage !== st) return;
    st.data = data; st.projects = projects;
    if (done) done();
    drawSeries();
  } catch (e) { toast(e.message, true); }
}

// The fields of a series, for a new one or one being changed: its name, its kind, how many episodes a limited one
// plans, and a line about it
function seriesForm(s, label, onSubmit, onCancel) {
  const st = S.seriesPage;
  const v = { name: s ? s.name : "", kind: s ? s.kind : "ongoing", planned: s && s.planned ? s.planned : "", about: s ? s.about : "" };
  const name = h("input", { value: v.name, maxlength: 80, required: true, placeholder: "Name, e.g. Leo and the Moon", style: "width:100%",
    oninput: e => { v.name = e.target.value; } });
  const planned = h("input", { type: "number", min: Math.max(1, s ? s.episodes.length : 1), max: st.data.max_episodes, step: 1, value: v.planned,
    placeholder: "e.g. 8", style: "width:6rem", oninput: e => { v.planned = e.target.value; } });
  const plannedField = h("label", { class: "series-planned" }, h("span", {}, "Number of episodes"), planned);
  const hint = h("p", { class: "muted small", style: "margin:0" });
  const kinds = h("div", { class: "seg", role: "group", "aria-label": "Kind of series" });
  const drawKind = () => {
    kinds.replaceChildren(...st.data.kinds.map(([k, text]) => h("button", { type: "button", class: v.kind === k ? "active" : "",
      "aria-pressed": String(v.kind === k), "data-kind": k,
      onclick: () => { if (v.kind === k) return; v.kind = k; drawKind(); kinds.querySelector('[aria-pressed="true"]').focus(); } }, text)));
    plannedField.hidden = v.kind !== "limited";
    hint.textContent = v.kind === "limited"
      ? "A set number of episodes: each video is “Episode 3 of 8”, and the series is complete when all are there."
      : "Goes on with no set end: each video is “Episode 3”.";
  };
  drawKind();
  const about = h("input", { value: v.about, maxlength: 300, style: "width:100%", placeholder: "Optional: a line about the series",
    oninput: e => { v.about = e.target.value; } });
  const submit = h("button", { class: "primary", type: "submit" }, label);
  return h("form", { class: "stack series-form", onsubmit: async e => {
    e.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    try { await onSubmit({ name: v.name, kind: v.kind, planned: v.kind === "limited" ? Number(v.planned) : null, about: v.about }); }
    catch (err) { toast(err.message, true); }
    finally { submit.disabled = false; }
  } },
    h("label", {}, h("span", {}, "Name"), name),
    h("div", { class: "row series-kind" }, h("div", {}, h("div", { class: "muted small" }, "Kind"), kinds), plannedField),
    hint,
    h("label", {}, h("span", {}, "About"), about),
    h("div", { class: "row" }, submit, onCancel ? h("button", { type: "button", onclick: onCancel }, "Cancel") : null));
}

function seriesCard(s) {
  const { E, projects } = S.seriesPage;
  const shown = E.seriesRows(s, projects).find(r => r.video && r.video.thumbnail_url);
  return h("a", { class: "card", href: `#/series/${encodeURIComponent(s.id)}` },
    h("div", { class: "row card-status" }, chip(s.kind_label, "accent"), E.seriesComplete(s) ? chip("Complete", "ok") : null),
    h("div", { class: "card-summary" },
      h("div", {}, h("h3", { class: "title" }, s.name),
        h("div", { class: "muted small" }, E.episodeCount(s)),
        s.about ? h("div", { class: "muted small lib-note" }, s.about) : null),
      shown ? h("div", { class: "thumb" }, h("img", { src: shown.video.thumbnail_url, alt: "", loading: "lazy" })) : null),
    h("div", { class: "card-footer" }, h("span", { class: "card-action" }, "Open series", h("span", { "aria-hidden": "true" }, " →"))));
}

function drawSeries() {
  const st = S.seriesPage, all = st.data.series;
  const s = st.id ? all.find(x => x.id === st.id) : null;
  if (st.id && !s) {
    $app.replaceChildren(h("a", { class: "back-link", href: "#/series" }, "← All series"),
      h("div", { class: "panel callout bad" }, h("h2", {}, "That series no longer exists"),
        h("p", {}, "It may have been deleted. Its videos are still on the Videos page.")));
    return;
  }
  if (s) { drawOneSeries(s); return; }
  const form = seriesForm(null, "Create series", async fields => {
    const r = await api("POST", "/api/series", fields);
    toast(`Series “${(r.series.find(x => x.id === r.id) || fields).name}” created. Add its videos below.`);
    location.hash = `#/series/${encodeURIComponent(r.id)}`;
  });
  $app.replaceChildren(h("h1", { class: "workspace-heading" }, "Series"),
    ...(st.data.problem ? [h("div", { class: "callout warn panel series-problem" }, st.data.problem)] : []),
    h("section", { class: "panel stack create-panel", "aria-labelledby": "series-new-heading" },
      h("h2", { id: "series-new-heading" }, "New series"),
      h("p", { class: "muted small" }, "A series is a group of your videos in an order: each one is an episode with its number. ",
        "A video made from a script and an animation can both be episodes, and a video is in one series at a time."),
      form),
    h("section", { class: "library", "aria-labelledby": "series-list-heading" },
      h("div", { class: "row between" }, h("h2", { id: "series-list-heading" }, "Your series"),
        all.length ? h("span", { class: "muted small", id: "series-count" }, `${all.length} series`) : null),
      h("div", { class: "cards", id: "series-cards" }, all.length ? all.map(seriesCard)
        : h("p", { class: "library-empty muted" }, "No series yet. Make one above, then add your videos to it."))));
}

// One series: what it is, its episodes in order (move one up or down, take one out), and the videos that can join
function drawOneSeries(s) {
  const st = S.seriesPage, E = st.E;
  const url = `/api/series/${encodeURIComponent(s.id)}`;
  const rows = E.seriesRows(s, st.projects);
  const count = rows.length;
  const move = (i, to, dir) => seriesChange(() => api("PUT", url, { episodes: E.moved(s.episodes, i, to) }),
    () => { st.focus = `${s.episodes[i]}:${dir}`; });
  const row = (r, i) => {
    const p = r.video, name = p ? p.title : r.slug;
    return h("li", { class: "queue-item series-episode", "data-episode": r.slug },
      h("span", { class: "series-n", "aria-hidden": "true" }, String(r.number)),
      p && p.thumbnail_url ? h("img", { class: "series-thumb", src: p.thumbnail_url, alt: "", loading: "lazy" }) : h("span", { class: "series-thumb", "aria-hidden": "true" }),
      h("div", { class: "t" },
        h("div", {}, p ? h("a", { href: `#/p/${p.slug}/${(RESUME[p.step] || ["script"])[0]}` }, p.title) : h("span", {}, r.slug)),
        h("div", { class: "muted small" }, p ? [r.label, p.kind === "animation" ? "Animation" : "From a script",
          p.job ? "Working now" : STEP_LABELS[p.step] || p.step, p.channel ? p.channel.name : ""].filter(Boolean).join(" · ")
          : `${r.label} · This video's folder is no longer there.`)),
      h("button", { type: "button", class: "small", "data-move": `${r.slug}:up`, disabled: i === 0, title: "Earlier in the series",
        "aria-label": `Move “${name}” up`, onclick: () => move(i, i - 1, "up") }, "↑"),
      h("button", { type: "button", class: "small", "data-move": `${r.slug}:down`, disabled: i === count - 1, title: "Later in the series",
        "aria-label": `Move “${name}” down`, onclick: () => move(i, i + 1, "down") }, "↓"),
      h("button", { type: "button", class: "small", "data-out": r.slug, title: "Take this video out of the series. The video is kept.",
        onclick: () => seriesChange(() => api("DELETE", `${url}/episodes/${encodeURIComponent(r.slug)}`),
          () => toast(`“${name}” is no longer in this series. The video is kept.`)) }, "Take out"));
  };
  const outside = E.outsideSeries(st.projects), full = E.seriesComplete(s);
  const pick = h("select", { id: "series-add", "aria-label": "A video to add to this series" },
    outside.map(p => h("option", { value: p.slug }, `${p.title}${p.kind === "animation" ? " (animation)" : ""}`)));
  const add = h("button", { type: "button", id: "series-add-button", onclick: () => {
    const p = outside.find(x => x.slug === pick.value);
    if (p) seriesChange(() => api("POST", `${url}/episodes`, { slug: p.slug }), () => toast(`“${p.title}” is ${E.episodeLabel(count + 1, s)}.`));
  } }, "Add as the next episode");
  const adding = full ? h("p", { class: "muted small" }, `This series has all ${s.planned} of its episodes. To add another video, plan more episodes (Edit) or take one out.`)
    : outside.length ? h("div", { class: "row" }, pick, add)
      : h("p", { class: "muted small" }, st.projects.length ? "Every video is already in a series." : "There are no videos yet.");
  const lacks = E.seriesLacks(s);
  const edit = st.editing ? h("section", { class: "panel stack", "aria-label": "Change this series" },
    seriesForm(s, "Save", fields => seriesChange(() => api("PUT", url, fields), () => { st.editing = false; toast("Series saved"); }),
      () => { st.editing = false; drawSeries(); })) : null;
  $app.replaceChildren(...[
    h("a", { class: "back-link", href: "#/series" }, "← All series"),
    h("div", { class: "row between project-heading series-heading" },
      h("div", {}, h("h1", {}, s.name),
        h("div", { class: "muted small row" }, h("span", { id: "series-facts" }, E.seriesFacts(s)), full ? chip("Complete", "ok") : null),
        s.about ? h("p", { class: "muted", style: "margin:.4rem 0 0" }, s.about) : null),
      h("div", { class: "row" },
        h("button", { type: "button", class: "primary", id: "series-new-episode", disabled: full,
          title: full ? "This series has all its episodes" : "Start a new video as this series' next episode",
          onclick: () => { S.newSeries = s.id; location.hash = "#/"; } }, "New episode"),
        h("button", { type: "button", id: "series-edit", onclick: () => { st.editing = !st.editing; drawSeries(); } }, st.editing ? "Close" : "Edit"),
        h("button", { type: "button", class: "danger", id: "series-delete", onclick: async () => {
          const kept = count ? ` Its ${count === 1 ? "video is" : `${count} videos are`} kept: ${count === 1 ? "it is" : "they are"} only no longer ${count === 1 ? "an episode" : "episodes"}.` : "";
          if (!confirm(`Delete the series “${s.name}”?${kept}`)) return;
          try { await api("DELETE", url); toast(`Series “${s.name}” deleted${count ? ". Its videos are kept." : ""}`); location.hash = "#/series"; }
          catch (e) { toast(e.message, true); }
        } }, "Delete series"))),
    edit,
    h("section", { class: "panel", "aria-labelledby": "series-episodes-heading" },
      h("div", { class: "row between" }, h("h2", { id: "series-episodes-heading", style: "margin:0" }, "Episodes"),
        count ? h("a", { href: "#/", id: "series-on-videos", onclick: () => showSeriesOnVideos(s.id) }, "Show these on the Videos page") : null),
      count ? h("ol", { class: "series-episodes", role: "list" }, rows.map(row))
        : h("p", { class: "muted" }, "No episodes yet. Add a video below, or start a new one with New episode."),
      lacks ? h("p", { class: "muted small", id: "series-lacks" }, lacks) : null),
    h("section", { class: "panel stack", "aria-labelledby": "series-add-heading" },
      h("h2", { id: "series-add-heading" }, "Add a video"),
      adding,
      h("p", { class: "muted small" }, "A video is an episode of one series at a time. One that is in another series is moved from its own page (Series, under its title).")),
  ].filter(Boolean));
  if (st.focus) {   // the episode just moved keeps the focus (on its other arrow when it reached an end)
    const [slug, dir] = [st.focus.slice(0, st.focus.lastIndexOf(":")), st.focus.slice(st.focus.lastIndexOf(":") + 1)];
    const find = d => [...$app.querySelectorAll("[data-move]")].find(x => x.dataset.move === `${slug}:${d}`);
    const el = [find(dir), find(dir === "up" ? "down" : "up")].find(x => x && !x.disabled);
    if (el) el.focus();
    st.focus = null;
  }
}

// The Videos page with only this series' videos: its filter is set as if it had been chosen there
function showSeriesOnVideos(id) {
  const V = S.videos && S.videos.V;
  const f = Object.assign({}, V ? V.NO_FILTERS : { q: "", kind: "", channel: "", stage: "", age: "", language: "" }, { series: id });
  keepVideoFilters(f);
  if (S.videos) S.videos.f = null;   // (read again from what is kept, when the page opens)
}

// The "Series" field of a new video's form (nothing when there is no series yet)
function seriesField(pick) {
  return pick ? h("label", { class: "series-field" }, h("span", {}, "Series (optional: the video becomes its next episode)"), pick) : null;
}

// A video's series, under its title: chosen from a list ("None": in no series), with a link to the series.
// Choosing another moves the video there as its next episode: it is an episode of one series at a time.
function projectSeries(p) {
  const pick = seriesSelect(p.series_list, p.series ? p.series.id : "", async v => {
    try {
      S.project = await api("PUT", `/api/projects/${encodeURIComponent(p.slug)}/series`, { series: v || null });
      renderProject();
      toast(S.project.series ? `${S.project.series.label} of “${S.project.series.name}”` : "No longer in a series");
    } catch (e) { toast(e.message, true); renderProject(); }
  });
  if (!pick) return null;
  return h("div", { class: "muted small row project-series" }, h("label", { class: "row" }, h("span", {}, "Series"), pick),
    p.series ? h("a", { href: `#/series/${encodeURIComponent(p.series.id)}` }, p.series.label) : null);
}

// The video's place in its series, offered for its title and its description (Script tab, Video details). Nothing
// is added unless asked, and what is added is the creator's own text from then on.
function seriesOffer(d) {
  const E = S.seriesLogic, s = S.project && S.project.series;
  if (!E || !s) return null;
  const title = E.episodeTitle(d.title, s), description = E.withEpisodeLine(d.description, s);
  const titled = E.namesEpisode(d.title, s);
  const note = titled && description == null ? " Its title and its description say so."
    : !title && !titled ? " With it the title would be longer than 100 characters." : "";
  return h("div", { class: "full-field row series-offer" },
    h("span", { class: "muted small" }, "This video is ", h("a", { href: `#/series/${encodeURIComponent(s.id)}` }, `${s.label} of “${s.name}”`), ".", note),
    title ? h("button", { type: "button", class: "small", id: "series-title", title: `The title becomes: ${title}`,
      onclick: () => { d.title = title; markDirty(); renderProject(); } }, "Add to the title") : null,
    description != null ? h("button", { type: "button", class: "small", id: "series-description", title: `Adds the line: ${E.episodeLine(s)}`,
      onclick: () => { d.description = description; markDirty(); renderProject(); } }, "Add to the description") : null);
}

// ---------------------------------------------------------------- project view
async function showProject(slug, tab) {
  const same = S.view === "project" && S.slug === slug && S.project;
  S.view = "project"; S.tab = tab;
  if (!same) {
    stopFollowers();
    S.scriptScene = 0;
    S.visualFilter = null;
    S.slug = slug; S.project = null; S.draft = null; S.dirty = false; S.job = null; S.jobLines = []; S.logJobId = null;
    $app.replaceChildren(h("p", { class: "muted" }, "Loading…"));
    await loadProject(false);
  } else renderProject();
}

async function loadProject(keepDraft) {
  const p = await api("GET", `/api/projects/${encodeURIComponent(S.slug)}`);
  S.project = p;
  if (!(keepDraft && S.dirty)) makeDraft();
  renderProject();
  if (p.job && !followers.has(p.job.id)) watchProjectJob(p.job);
}

function makeDraft(previousScenes) {
  if (!previousScenes) {
    previousScenes = [];
    for (const scene of S.draft?.scenes || []) {
      if (scene._orig != null) previousScenes[scene._orig] = scene;
    }
  }
  const sc = S.project && S.project.script;
  S.draft = sc ? JSON.parse(JSON.stringify(sc)) : null;
  if (S.draft) {
    S.draft.scenes.forEach((s, i) => {
      s._orig = i;
      s._editor = previousScenes[i]?._editor || {};
    });
    S.draft._thumbScene = Number.isInteger(S.draft.thumbnail_scene) ? S.draft.scenes[S.draft.thumbnail_scene] : null;
    // Chapters point at scene objects, so they follow their scenes when scenes are moved
    S.draft._chapters = (S.draft.chapters || []).map(c => ({ s: S.draft.scenes[c.scene], title: c.title })).filter(c => c.s);
  }
  S.dirty = false;
  hideSaveBar();
}

function markDirty() {
  if (!S.dirty) { S.dirty = true; showSaveBar(); }
}

function showSaveBar() {
  let bar = document.getElementById("savebar");
  if (!bar) {
    bar = h("div", { id: "savebar", class: "savebar" },
      h("span", { class: "muted" }, "Unsaved changes"),
      h("button", { onclick: () => { if (confirm("Discard your unsaved changes?")) { makeDraft(); renderProject(); } } }, "Discard"),
      h("button", { class: "primary", onclick: () => saveDraft() }, "Save"));
    document.body.append(bar);
  }
}
function hideSaveBar() { const bar = document.getElementById("savebar"); if (bar) bar.remove(); }

async function saveDraft() {
  const d = S.draft;
  const script = {
    title: d.title || "", description: d.description || "", tags: d.tags || [], thumbnail_text: d.thumbnail_text || "",
    image_style: d.image_style,   // (Claude's look for the video's AI images; passed through as loaded)
    scenes: d.scenes.map(s => ({ narration: s.narration, seconds: isSilent(s) ? Number(s.seconds) : null,
      visual: { source: s.visual.source, query: s.visual.query, prompt: s.visual.prompt, motion: s.visual.motion },
      callout: s.callout && s.callout.text ? s.callout : null, chart: s.chart || null, shots: s.shots || null,
      drawing: s.drawing || null, scene3d: s.scene3d || null,
      transition: s.transition || null, music: s.music || null, pause: isSilent(s) || s.pause == null ? null : Number(s.pause) })),
  };
  const ti = d._thumbScene ? d.scenes.indexOf(d._thumbScene) : -1;
  if (ti >= 0) script.thumbnail_scene = ti;
  script.chapters = (d._chapters || []).map(c => ({ scene: d.scenes.indexOf(c.s), title: c.title }))
    .filter(c => c.scene >= 0 && c.title.trim()).sort((a, b) => a.scene - b.scene);
  const origin = d.scenes.map(s => (s._orig == null ? null : s._orig));
  try {
    S.project = await api("PUT", `/api/projects/${encodeURIComponent(S.slug)}/script`, { script, origin });
    makeDraft(d.scenes);
    renderProject();
    toast("Saved");
    return true;
  } catch (e) { toast(e.message, true); return false; }
}

// Show the available allowance alongside the number of characters to narrate.
function usageNote(usage, chars) {
  if (!usage || usage.error || !usage.limit) return "\n\nYour remaining ElevenLabs allowance is unavailable.";
  const resets = usage.resets ? ` (resets ${new Date(usage.resets * 1000).toLocaleDateString()})` : "";
  const over = chars > usage.left ? "\n\nThis exceeds your remaining allowance. ElevenLabs may refuse the rest or bill extra, depending on your plan." : "";
  return `\n\nYou have ${usage.left.toLocaleString()} of ${usage.limit.toLocaleString()} characters left this month${resets}.${over}`;
}

// Start a job: save the draft, show what it will spend (the server's estimate, including paid work the job
// triggers along the way), then ask. `question` is asked even when nothing is paid for.
async function startJob(action, extra, question) {
  const slug = S.slug;
  const here = () => S.view === "project" && S.slug === slug;
  const body = Object.assign({ action }, extra || {});
  try {
    if (S.dirty && !(await saveDraft())) return;   // the estimate and the job both use the saved script
    if (!here()) return;
    const est = await api("POST", `/api/projects/${encodeURIComponent(slug)}/estimate`, body);
    if (action === "voiceover" && !est.items.length) { toast("Voiceover is up to date."); return; }
    let text = question || "";
    if (est.items.length) {
      const usage = est.elevenlabs_chars ? await api("GET", "/api/elevenlabs").catch(() => null) : null;
      text = (text ? text + "\n\n" : "") + "This uses:\n" + est.text
        + (est.elevenlabs_chars ? usageNote(usage, est.elevenlabs_chars) : "") + (question ? "" : "\n\nContinue?");
    } else if (est.confirm) {   // a 3D render is free, and its time is its price (TASK-128)
      text = (text ? text + "\n\n" : "") + "This is free, and it takes time:\n" + est.text + (question ? "" : "\n\nContinue?");
    }
    if (!here() || (text && !confirm(text))) return;
    const job = await api("POST", `/api/projects/${encodeURIComponent(slug)}/jobs`, body);
    if (S.view !== "project" || S.slug !== slug) return;
    S.project.job = job;
    watchProjectJob(job);
    renderProject();
    // (TASK-144) an export's upload started here (the failure's "Try again"): its open Publish screen follows it
    if (action === "editor_publish" && S.editor && S.editor.publishStarted) S.editor.publishStarted(job, body.export);
  } catch (e) { toast(e.message, true); }
}

function watchProjectJob(job) {
  S.job = job; S.jobLines = []; S.logJobId = job.id;
  follow(job, (j, lines) => {
    S.job = j; S.jobLines = lines;
    updateJobBanner(); updateJobLog();
  }, async j => {
    S.job = null;
    if (S.view === "project" && S.slug === j.project) {
      const rewrites = j.action === "create" || j.action === "rewrite" || j.action === "factcheck";
      if (rewrites && S.dirty) toast("The script changed on the server; your unsaved edits were replaced.", true);
      const counts = S.dirty && S.project && S.project.script ? S.project.script.scenes.map(s => s.shots || null) : null;
      await loadProject(!rewrites);
      // A job that placed an extra shot (a chart, a drawing, a generated picture) set its scene to show it: unsaved
      // edits take that count, or the next save would put the scene back to fewer visuals
      if (counts && S.dirty && S.draft && S.project.script) {
        let raised = false;
        for (const s of S.draft.scenes) {
          const saved = s._orig != null ? S.project.script.scenes[s._orig] : null;
          const now = saved ? saved.shots || null : null;
          if (saved && now !== counts[s._orig] && (s.shots || null) !== now) { s.shots = now; raised = true; }
        }
        if (raised) renderProject();
      }
      if (j.action === "description" && j.status === "done" && S.dirty && S.draft && S.project.script) {
        S.draft.description = S.project.script.description || "";   // Claude's description joins the unsaved edits
        renderProject();
      }
      if (j.action === "draw_scene" && S.dirty && S.draft) {   // Claude's drawing joins the unsaved edits
        for (const s of S.draft.scenes) {
          const saved = s._orig != null && S.project.script ? S.project.script.scenes[s._orig] : null;
          if (saved && saved.drawing) s.drawing = saved.drawing;
        }
        renderProject();
      }
    }
  });
}

// A job's label, with its current step when it has several ("Build the preview · step 2 of 3: Visuals")
// (a stage with "percent" is one step that says how far it is: an upload's pieces, TASK-144)
function jobTitle(j) {
  if (!j.stage) return j.label;
  if (j.stage.percent) return `${j.label} · ${j.stage.step}%${j.stage.detail ? ` (${j.stage.detail})` : ""}`;
  return `${j.label} · step ${j.stage.step} of ${j.stage.of}: ${j.stage.name}`;
}

function updateJobBanner() {
  const el = document.getElementById("jobbanner");
  if (!el) return;
  const j = S.job;
  if (!active(j)) { el.replaceChildren(); el.hidden = true; return; }
  el.hidden = false;
  el.replaceChildren(h("div", { class: "panel jobbar" }, h("span", { class: "spinner" }),
    h("div", { class: "grow" }, h("strong", {}, j.status === "queued" ? `Waiting: ${j.label}` : jobTitle(j)),
      h("div", { class: "muted small" }, (S.jobLines[S.jobLines.length - 1] || j.last_line || "Starting…").replace(/^\[[\d:]+\]\s*/, ""))),
    // (a 3D render is the one kind of job that can be stopped: its finished frames are kept for the next one)
    j.action === "use_scene3d" ? h("button", { class: "small", onclick: async () => {
      try { await api("POST", `/api/jobs/${j.id}/stop`); } catch (e) { toast(e.message, true); }
    } }, "Stop") : null,
    h("a", { href: `#/p/${S.slug}/log` }, "Log")));
}

function renderProject() {
  const p = S.project;
  if (!p) return;
  const title = (S.draft && S.draft.title) || p.title;
  const tabs = p.kind === "animation" ? [["editor", "Editor"], ["log", "Log"]]
    : [["script", "Script"], ["visuals", "Visuals"], ["video", "Video"], ["short", "Short"], ["editor", "Editor"], ["log", "Log"]];
  if (p.kind === "animation" && !["editor", "log"].includes(S.tab)) S.tab = "editor";
  if (S.tab !== "editor") unmountEditor();
  const failure = !p.job && !active(S.job) ? p.failure : null;
  const projectHeading = h("div", { class: "row between project-heading" },
      h("div", {}, h("h1", {}, title),
        p.topic && p.topic !== title ? h("p", { class: "project-topic muted small" }, "Topic · ", p.topic) : null,
        p.brief ? h("p", { class: "project-brief muted small" }, "Brief · ",
          ["audience", "tone", "style"].filter(k => p.brief[k]).map(k => `${k}: ${p.brief[k]}`).join(" · ")) : null,
        h("div", { class: "muted small row" },
          channelSelect(p.channel.id, async id => {
            try { S.project = await api("PUT", `/api/projects/${encodeURIComponent(p.slug)}/channel`, { channel: id }); renderProject(); toast(`Channel: ${S.project.channel.name}`); }
            catch (e) { toast(e.message, true); renderProject(); }
          }) || h("span", {}, p.channel.name),
          h("label", { class: "row project-age" }, h("span", {}, "For"), ageSelect(p.age, async v => {
            try { S.project = await api("PUT", `/api/projects/${encodeURIComponent(p.slug)}/age`, { age: v }); renderProject(); toast(`This video is for: ${ageLabel(v)}. Claude writes and plans for it from now on.`); }
            catch (e) { toast(e.message, true); renderProject(); }
          })),
          p.scenes ? h("span", {}, `${p.scenes} scenes · ${p.words} words · ~${p.minutes} min`) : null,
          p.language && p.language !== "en" ? chip((S.status.languages || {})[p.language] || p.language) : null),
        projectSeries(p),
        spendPanel(p)),
      p.youtube ? h("a", { class: "btn", href: p.youtube.url, target: "_blank", rel: "noopener" }, "Open on YouTube") : null);
  const editing = S.tab === "editor";
  const projectDetails = editing ? h("details", { class: "editor-project-details",
    open: $app.querySelector(".editor-project-details")?.open },
    h("summary", {}, "Project details"), projectHeading, stepsBar(p), nextStep(p)) : null;
  withKeptMedia($app, () => $app.replaceChildren(...[
    h("a", { class: "back-link", href: "#/" }, "← All videos"),
    projectDetails,
    editing ? null : projectHeading,
    editing ? null : stepsBar(p),
    h("div", { id: "jobbanner", hidden: true }),
    failure ? failurePanel(p, failure, tabs) : null,
    editing ? null : nextStep(p),
    h("nav", { class: "tabs", "aria-label": "Project sections" }, tabs.map(([k, label]) => h("a", { href: `#/p/${p.slug}/${k}`, class: S.tab === k ? "active" : "", "aria-current": S.tab === k ? "page" : null }, label))),
    h("div", { id: "tabbody" }, S.tab === "visuals" ? visualsTab(p) : S.tab === "video" ? videoTab(p)
      : S.tab === "short" ? shortTab(p) : S.tab === "log" ? logTab(p) : S.tab === "editor" ? editorTab(p) : scriptTab(p)),
  ].filter(Boolean)));
  updateJobBanner();
  if (S.dirty) showSaveBar();
}

// The project's open failure (kept by the server, so it survives a restart): what failed, what to do, try again
function failurePanel(p, f, tabs) {
  const tabLabel = (tabs.find(([k]) => k === f.tab) || [])[1];
  const retry = f.retry && f.retry.action ? h("button", { class: "primary", onclick: () => {
    const { action, ...extra } = f.retry;
    startJob(action, extra, f.retry_confirm);
  } }, "Try again") : null;
  const dismiss = h("button", { onclick: async () => {
    try { S.project = await api("POST", `/api/projects/${encodeURIComponent(p.slug)}/failure/dismiss`, { id: f.id }); renderProject(); }
    catch (e) { toast(e.message, true); }
  } }, "Dismiss");
  return h("section", { class: "panel callout bad row between job-failure", role: "alert" },
    h("div", { class: "grow" },
      h("h2", {}, `${f.stage} ${f.status === "interrupted" ? "was interrupted" : "failed"}`),
      h("div", {}, f.label, f.at ? h("span", { class: "muted small" }, ` · ${ago(f.at)}`) : null),
      f.error ? h("p", { class: "muted small" }, f.error) : null,
      h("p", {}, f.hint)),
    h("div", { class: "row" }, retry,
      tabLabel && S.tab !== f.tab ? h("a", { class: "btn", href: `#/p/${p.slug}/${f.tab}` }, `Open ${tabLabel}`) : null,
      S.tab !== "log" ? h("a", { class: "btn", href: `#/p/${p.slug}/log` }, "View activity") : null,
      dismiss));
}

function stepsBar(p) {
  if (p.kind === "animation") return null;   // an edit has no script, voiceover or scene render
  const order = STEPS.map(s => s[0]);
  const cur = p.step === "uploaded" ? order.length : Math.max(0, order.indexOf(p.step));
  return h("ol", { class: "steps", "aria-label": "Video production progress" }, STEPS.map(([k, label], i) =>
    h("li", { class: "step" + (cur > i ? " done" : cur === i ? " current" : ""),
      "aria-current": cur === i ? "step" : null }, (cur > i ? "✓ " : "") + label)));
}

function nextStep(p) {
  if (active(S.job) || p.job) return null;
  const box = (cls, text, ...actions) => h("section", { class: "panel callout next-step row between " + cls },
    h("div", { class: "grow" }, h("h2", {}, STEP_LABELS[p.step]), text), ...actions);
  const keys = S.status.keys;
  const voiceSetup = setupText(p, "voiceover");
  const renderSetup = setupText(p, "render");
  const buildSetup = setupText(p, "build");
  // One action for the rest of the way to a local MP4: narration, missing visuals, render (finished work is kept)
  const build = (label, primary) => h("button", { class: primary ? "primary" : "", disabled: !!buildSetup,
    title: "Generate the narration, fetch missing visuals and render the video in one go",
    onclick: () => startJob("build", null, "Build the preview: narrate, fetch missing visuals and render?") }, label);
  const failures = p.attempts && p.attempts.errors && p.attempts.errors.length
    ? h("div", { class: "muted small" }, `Last unattended run failed: ${p.attempts.errors[p.attempts.errors.length - 1]}`) : null;
  switch (p.step) {
    case "empty":
      if (p.source === "manual") {
        return box("bad", "Preparing your script failed or was interrupted (see the Log tab). Your text is saved in the project as my_script.txt.",
          h("button", { class: "primary", onclick: async () => {
            try { watchProjectJob(await api("POST", `/api/projects/${encodeURIComponent(p.slug)}/prepare`)); renderProject(); }
            catch (e) { toast(e.message, true); }
          } }, "Try again"));
      }
      return box("bad", h("div", {}, "Resume writing with the project's saved topic, length and channel.", failures,
        keys.anthropic === false ? setupNote("Add your Anthropic API key in .env to generate scripts.") : null),
        h("button", { class: "primary", disabled: keys.anthropic === false, onclick: async () => {
          try {
            await api("POST", "/api/projects", { topic: p.topic, minutes: p.target_minutes, channel: p.channel.id,
              age: p.age, brief: p.brief || undefined });   // (project.json is written again: keep who it is for)
            if (S.view === "project" && S.slug === p.slug) await loadProject(true);
          } catch (e) { toast(e.message, true); }
        } }, "Write script"));
    case "review":
      if (S.tab !== "script") {
        return box("", "Read the script and check any fact-check findings before generating narration.",
          h("a", { class: "btn", href: `#/p/${p.slug}/script` }, "Review script"));
      }
      return box("", h("div", {}, "Review the script and any fact-check findings below. Approve it to build a preview video in one go, or generate only the narration and choose visuals yourself first.",
        buildSetup || voiceSetup ? setupNote(buildSetup || voiceSetup) : null),
        h("div", { class: "row" }, build("Approve and build preview", true),
          h("button", { disabled: !!voiceSetup, onclick: () => startJob("voiceover") }, "Voiceover only"),
          p.visuals_ready < p.scenes && keys.anthropic !== false ? h("button", { title: "Claude fact-checks, suggests on-screen text, charts, transitions, motion and pauses, plans and fetches every visual and places the music pauses; you review before narrating",
            onclick: () => startJob("prepare", null, "Let Claude prepare the whole video for review (fact-check with fixes applied, on-screen text and charts, transitions, motion and pauses, every missing visual, music pauses)?") },
            "Prepare everything with Claude") : null));
    case "voiceover":
      return box("warn", h("div", {}, "New or edited scenes need narration.", voiceSetup ? setupNote(voiceSetup) : null),
        h("div", { class: "row" }, h("button", { class: "primary", disabled: !!voiceSetup, onclick: () => startJob("voiceover") }, "Generate voiceover"),
          build("Narrate and render", false)));
    case "visuals":
      return S.tab === "visuals" ? h("div", { class: "row", style: "justify-content:flex-end" }, build("Fetch missing visuals and render", false))
        : box("", `${p.visuals_ready} of ${p.scenes} scenes have a visual.`,
          h("div", { class: "row" }, h("a", { class: "btn primary", href: `#/p/${p.slug}/visuals` }, "Review visuals"),
            build("Build preview", false)));
    case "render":
      return box("", h("div", {}, p.video === "missing" ? "Your scenes are ready to render." : "Render again to include your latest changes.",
        p.video === "outdated" && S.tab !== "video" ? changesNote("Changed since the last render:", p.video_changes) : null,
        renderSetup ? setupNote(renderSetup) : null),
        h("button", { class: "primary", disabled: !!renderSetup, onclick: () => startJob("render") }, "Render video"));
    case "upload":
      return S.tab === "video" ? null : box("", "Watch the render, download the files or upload to YouTube.",
        h("a", { class: "btn primary", href: `#/p/${p.slug}/video` }, "Review video"));
    default:
      return null;
  }
}

// ---------------------------------------------------------------- script tab
function scriptTab(p) {
  const d = S.draft;
  if (!d) return h("p", { class: "muted" }, p.step === "writing" ? "The script will appear here after generation and fact-checking." : "Prepare a script to begin.");
  S.scriptScene = Math.min(S.scriptScene || 0, d.scenes.length - 1);
  const outline = h("aside", { class: "panel script-outline", "aria-labelledby": "outline-title" },
    h("h2", { id: "outline-title" }, "Scene outline"), h("div", { id: "scene-navigation" }, sceneNavigation()));
  return h("div", { class: "script-layout" }, outline,
    h("section", { class: "script-editor", "aria-labelledby": "script-title" },
      h("header", { class: "workspace-toolbar" },
        h("div", {},
          h("h2", { id: "script-title" }, "Script"),
          h("p", { class: "muted small", id: "totals" }, totalsText())),
        h("div", { class: "row workspace-actions" },
          scriptTools(p),
          h("button", { class: "primary", onclick: () => addScriptScene(d.scenes.length - 1) }, "Add scene"))),
      h("div", { id: "script-factcheck" }, factcheckPanel(p)),
      metaPanel(d),
      retentionPanel(p),
      h("div", { id: "scenes" }, d.scenes.map(sceneEditor))));
}

function scriptTools(p) {
  const busy = !!p.job;
  return editorActions("Script tools",
      h("button", { disabled: busy, onclick: () => startJob("factcheck", null, "Run the fact-check again on the saved script?") }, "Run fact-check"),
      h("button", { disabled: busy, onclick: () => startJob("extras", null, "Let Claude suggest on-screen text and charts? Scenes that already have them keep yours.") }, "Suggest text and charts"),
      h("button", { disabled: busy, onclick: () => startJob("direction", null, "Let Claude suggest transitions, motion, silent scenes, a longer pause after a few lines and a short stop inside a few? Scenes that already have a transition, motion or pause keep yours. A narrated scene that gets a stop inside its line needs narrating again.") }, "Suggest scene direction"),
      h("button", { class: "danger", disabled: busy, onclick: () => {
        const minutes = prompt("Rewrite the whole script from scratch? Current narration clips and visuals move to the project's .trash folder.\n\nTarget length in minutes:", String(p.target_minutes || 6));
        if (minutes) startJob("rewrite", { minutes: Number(minutes) });
      } }, "Rewrite script"));
}

function editorActions(label, ...buttons) {
  return h("details", { class: "editor-actions", onfocusout: e => {
    if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false;
  }, onkeydown: e => {
    const menu = e.currentTarget;
    if (e.key === "Escape" && menu.open) {
      e.stopPropagation();
      menu.open = false;
      menu.querySelector("summary").focus();
    }
  } }, h("summary", {}, label), h("div", { class: "editor-menu" }, buttons));
}

function sceneOutlineText(s) {
  return isSilent(s) ? `Silent pause · ${s.seconds} s` : s.narration.trim().replace(/\s+/g, " ").slice(0, 100) || "Add narration";
}

function sceneNavigation() {
  const scenes = S.draft.scenes;
  return [
    h("nav", { class: "outline-list", "aria-label": "Script scenes" },
      h("ol", {}, scenes.map((s, i) => h("li", {}, h("button", {
        type: "button", "data-scene-index": i, "aria-current": i === S.scriptScene ? "location" : "false",
        onclick: () => focusScriptScene(i),
      }, h("strong", {}, `Scene ${i + 1}`), h("span", { class: "outline-text muted small" }, sceneOutlineText(s))))))),
    h("label", { class: "outline-jump" }, h("span", {}, "Jump to scene"),
      h("select", { id: "scene-jump", onchange: e => focusScriptScene(Number(e.target.value)) },
        scenes.map((s, i) => h("option", { value: i, selected: i === S.scriptScene }, `Scene ${i + 1} · ${sceneOutlineText(s).slice(0, 42)}`)))),
  ];
}

function updateSceneOutline(i, s) {
  const preview = document.querySelector(`[data-scene-index="${i}"] .outline-text`);
  if (preview) preview.textContent = sceneOutlineText(s);
  const option = document.getElementById("scene-jump")?.options[i];
  if (option) option.textContent = `Scene ${i + 1} · ${sceneOutlineText(s).slice(0, 42)}`;
}

function setScriptScene(i) {
  S.scriptScene = i;
  document.querySelectorAll("[data-scene-index]").forEach(el => {
    el.setAttribute("aria-current", Number(el.dataset.sceneIndex) === i ? "location" : "false");
  });
  const jump = document.getElementById("scene-jump");
  if (jump) jump.value = String(i);
}

function focusScriptScene(i, edit = false) {
  const scene = document.getElementById(`script-scene-${i + 1}`);
  if (!scene) return;
  setScriptScene(i);
  scene.scrollIntoView({ block: "start" });
  (edit ? scene.querySelector(".scene-narration textarea") || scene : scene).focus({ preventScroll: true });
}

function addScriptScene(i, silent = false) {
  const scenes = S.draft.scenes;
  const visual = scenes[i]?.visual || { source: "stock_video", query: "" };
  const scene = { narration: "", visual: { source: visual.source, query: silent ? visual.query : "" }, _orig: null };
  if (silent) scene.seconds = 3;
  scenes.splice(i + 1, 0, scene);
  markDirty();
  renderScenes(i + 1, !silent);
}

// Audience retention per scene (from YouTube Analytics, after "Refresh statistics" on the Videos page)
function retentionPanel(p) {
  const r = p.retention || [];
  if (!r.length) return null;
  const worst = r.map((x, i) => Object.assign({ i }, x)).sort((a, b) => b.drop - a.drop).slice(0, 3).filter(x => x.drop > 0);
  return h("details", { class: "panel stack script-disclosure" },
    h("summary", {}, "Audience retention"),
    h("p", { class: "muted small" }, `Of the viewers who start the video, ${Math.round(r[r.length - 1].end)}% are still watching at the end. Each scene shows the share watching at its start and end. The biggest drops:`),
    h("ol", {}, worst.map(x => h("li", {}, h("strong", {}, `Scene ${x.i + 1}`), ` loses ${x.drop.toFixed(1)} points (${Math.round(x.start)}% → ${Math.round(x.end)}%): `,
      h("span", { class: "muted" }, `${(p.script.scenes[x.i]?.narration || "").slice(0, 120)}…`)))),
    h("p", { class: "muted small" }, "Long, slow or off-topic scenes usually lose the most. A sharper line or a new visual there helps the next videos too."));
}

function retentionMeter(s) {
  const r = s._orig != null && S.project.retention ? S.project.retention[s._orig] : null;
  if (!r) return null;
  const pct = Math.max(0, Math.min(100, r.start));
  return h("span", { class: "retention", title: `Viewers watching: ${r.start}% at the start of this scene, ${r.end}% at its end` },
    h("span", { class: "meter" }, h("span", { style: `width:${pct}%` })),
    h("span", { class: "muted small" }, `${Math.round(r.start)}% → ${Math.round(r.end)}%`));
}

function totalsText() {
  const sc = S.draft.scenes;
  const all = sc.map(s => s.narration).join(" ");
  const w = words(all);
  const quiet = sc.filter(isSilent);
  const pause = quiet.reduce((t, s) => t + Number(s.seconds || 0), 0);
  return `${sc.length} scenes${quiet.length ? ` (${quiet.length} silent)` : ""} · ${w} words · ${saidText(all).length} characters` +
    ` · ~${(w / WPM + pause / 60).toFixed(1)} min`;
}
function updateTotals() { const el = document.getElementById("totals"); if (el) el.textContent = totalsText(); }

function factcheckPanel(p) {
  const fc = p.factcheck;
  if (!fc) return null;
  const issues = fc.issues || [];
  const draftIndex = orig => S.draft.scenes.findIndex(s => s._orig === orig);
  return h("details", { class: "panel script-disclosure", open: issues.length && p.step === "review" },
    h("summary", {}, h("strong", {}, "Fact-check"), " ",
      issues.length ? chip(`${issues.length} ${issues.length === 1 ? "issue" : "issues"}`, "warn") : chip("No issues", "ok"),
      (fc.claims_to_verify || []).length ? chip(`${fc.claims_to_verify.length} to verify`) : null),
    h("div", { class: "stack", style: "margin-top:.75rem" },
      issues.map(issue => {
        const k = draftIndex(issue.scene);
        const applied = k >= 0 && S.draft.scenes[k].narration.trim() === (issue.fixed_narration || "").trim();
        const auto = applied && issue.original_narration;   // (put in by "Prepare the whole video": the old wording is kept)
        return h("div", { class: "issue" },
          h("div", {}, h("strong", {}, k >= 0 ? `Scene ${k + 1}: ` : "Removed scene: "), issue.problem),
          issue.fixed_narration ? h("div", { class: "fix" }, issue.fixed_narration) : null,
          auto ? h("div", { class: "muted small" }, "Was: ", issue.original_narration) : null,
          h("div", { class: "row" },
            issue.source ? (/^https?:\/\//.test(issue.source)
              ? h("a", { href: issue.source, target: "_blank", rel: "noopener", class: "small" }, "Source")
              : h("span", { class: "muted small" }, `Source: ${issue.source}`)) : null,
            k >= 0 ? h("button", { class: "small", onclick: () => focusScriptScene(k) }, `Go to scene ${k + 1}`) : null,
            auto ? h("button", { class: "small", title: "Put the wording before the fix back", onclick: () => {
              S.draft.scenes[k].narration = issue.original_narration;
              markDirty(); renderScenes(k);
            } }, "Undo fix") : null,
            k >= 0 && issue.fixed_narration ? (applied ? chip(auto ? "Fix applied by Claude" : "Fix applied", "ok") : h("button", { class: "small", onclick: () => {
              S.draft.scenes[k].narration = issue.fixed_narration;
              markDirty(); renderScenes(k);
            } }, "Apply fix")) : null));
      }),
      (fc.claims_to_verify || []).length ? h("div", {}, h("h3", {}, "Claims to double-check yourself"),
        h("ul", {}, fc.claims_to_verify.map(c => h("li", {}, c)))) : null,
      p.factcheck_notes ? h("details", {}, h("summary", { class: "small" }, "Full fact-checker notes"), h("pre", {}, p.factcheck_notes)) : null));
}

// How tall a description's box is: its lines as they wrap at about `cols` characters, and one more, 6 to 24 rows
// (TASK-110: one Claude wrote has a dozen lines and ends with its hashtags, which should be in sight)
const descriptionRows = (text, cols = 90) => Math.min(24, Math.max(6,
  String(text || "").split("\n").reduce((n, line) => n + Math.max(1, Math.ceil(line.length / cols)), 0) + 1));
function metaPanel(d) {
  const counter = h("span", { class: "muted small" }, `${(d.title || "").length}/100`);
  const has = !!(d.description || "").trim();
  return h("details", { class: "panel script-disclosure", open: S.metaOpen === true, ontoggle: e => { S.metaOpen = e.currentTarget.open; } },
    h("summary", {}, "Video details"),
    h("div", { class: "field-grid metadata-fields" },
    h("label", { class: "full-field" }, h("span", {}, "Title ", counter),
      h("input", { value: d.title || "", maxlength: 100, style: "width:100%", oninput: e => {
        d.title = e.target.value; counter.textContent = `${d.title.length}/100`; markDirty();
      } })),
    h("label", {}, h("span", {}, "Thumbnail text (2-5 words)"),
      h("input", { value: d.thumbnail_text || "", maxlength: 60, style: "width:100%", oninput: e => { d.thumbnail_text = e.target.value; markDirty(); } })),
    h("label", {}, h("span", {}, "Tags (comma separated)"),
      h("input", { value: (d.tags || []).join(", "), style: "width:100%", oninput: e => {
        d.tags = e.target.value.split(",").map(t => t.trim()).filter(Boolean); markDirty();
      } })),
    h("label", { class: "full-field" }, h("span", {}, "Description"),
      h("textarea", { id: "meta-description", rows: descriptionRows(d.description), oninput: e => { d.description = e.target.value; markDirty(); } }, d.description || "")),
    // TASK-110: Claude writes it as YouTube shows one, from the narration (paid: the estimate asks first)
    h("div", { class: "full-field row" },
      h("button", { type: "button", class: "small", id: "write-description",
        title: "A first line that says what the video is about, what it covers, the points it explains, your closing line and hashtags",
        onclick: () => startJob("description", null, (d.description || "").trim() ? "Replace this description with one Claude writes from the narration?" : null) },
        has ? "Write again with Claude" : "Write with Claude"),
      h("span", { class: "muted small", style: "flex:1;min-width:0" },
        "As YouTube shows one: a first line that says what the video is about, what it covers, its points, your closing line and hashtags (Settings → Description). ",
        "Chapters, credits and the AI note are added when the video is uploaded.")),
    seriesOffer(d)));
}

// A silent scene has no narration, only its length: a pause over its visual and the music
const isSilent = s => !(s.narration || "").trim() && s.seconds != null;
function audioState(s) {
  const info = s._orig != null ? S.project.scene_info[s._orig] : null;
  if (isSilent(s)) return { state: "silent", info };
  if (!info || !info.audio.url) return { state: "new", info };
  return { state: info.audio.text === s.narration.trim() ? "voiced" : "changed", info };
}
function audioChip(state) {
  if (state === "silent") return chip("Silent pause", "accent");
  if (state === "voiced") return chip("Voice ready", "ok");
  if (state === "changed") return chip("Voice out of date", "warn");
  return chip("Voice needed");
}

function renderScenes(i, edit = false) {
  setScriptScene(i);
  document.getElementById("scenes").replaceChildren(...S.draft.scenes.map(sceneEditor));
  document.getElementById("scene-navigation").replaceChildren(...sceneNavigation());
  const findings = document.getElementById("script-factcheck");
  if (findings.firstElementChild) {
    const panel = factcheckPanel(S.project);
    panel.open = findings.firstElementChild.open;
    findings.replaceChildren(panel);
  }
  updateTotals();
  focusScriptScene(i, edit);
}

function sceneEditor(s, i) {
  const d = S.draft;
  const n = d.scenes.length;
  const { state, info } = audioState(s);
  // A reading much faster than the video's others (TASK-114): said beside the voice's state, with what helps, until
  // the line is edited (its old reading then says nothing about it)
  const pace = state === "voiced" && info.audio.pace && info.audio.pace.fast ? info.audio.pace : null;
  const paceText = pace ? `Read at ${Math.round(pace.wpm)} words a minute; this video's scenes are usually read at about ${Math.round(pace.usual)}. It may sound rushed.` : "";
  const paceChip = pace ? h("span", { title: `${paceText} “Regenerate voice” gives another take; a pause after a short sentence slows it down (both in Scene actions).` },
    chip("Read fast", "warn")) : null;
  const paceNote = pace ? h("p", { class: "muted small scene-pace" }, paceText,
    " Scene actions has what helps: Regenerate voice for another take, or Add a pause at cursor after a short sentence.") : null;
  const badge = h("span", { class: "scene-voice-status" }, [audioChip(state), paceChip].filter(Boolean));
  const stats = h("span", { class: "muted small" }, sceneStats(s.narration));
  const edit = index => { markDirty(); renderScenes(index); };
  const move = delta => {
    const j = i + delta;
    [d.scenes[i], d.scenes[j]] = [d.scenes[j], d.scenes[i]];
    edit(j);
  };
  const narration = h("textarea", { rows: 3, onfocus: () => setScriptScene(i), oninput: e => {
    s.narration = e.target.value;
    markDirty();
    stats.textContent = sceneStats(s.narration);
    const now = audioState(s).state;
    badge.replaceChildren(...[audioChip(now), now === "voiced" ? paceChip : null].filter(Boolean));
    if (paceNote) paceNote.hidden = now !== "voiced";
    if (playerLabel) playerLabel.textContent = audioState(s).state === "voiced" ? "Recorded narration" : "Previous recording";
    updateSceneOutline(i, s);
    updateTotals();
  } }, s.narration);
  const split = () => {
    const pos = narration.selectionStart;
    const before = s.narration.slice(0, pos).trim();
    const after = s.narration.slice(pos).trim();
    if (!before || !after) {
      narration.focus();
      toast("Place the cursor where the next scene should start.");
      return;
    }
    s.narration = before;
    d.scenes.splice(i + 1, 0, { narration: after, visual: { source: s.visual.source, query: s.visual.query }, _orig: null });
    markDirty();
    renderScenes(i + 1, true);
  };
  // A pause inside the line (TASK-113): "[pause]" goes in where the cursor is, between two words
  const addPause = () => {
    const from = narration.selectionStart ?? s.narration.length, to = narration.selectionEnd ?? from;
    const before = s.narration.slice(0, from).replace(/\s+$/, ""), after = s.narration.slice(to).replace(/^\s+/, "");
    narration.focus();
    if (!before || !after) {
      toast("Place the cursor between two words, where the voice should stop for a moment. The quiet after the scene is “Pause after”.");
      return;
    }
    narration.value = `${before} [pause] ${after}`;
    const caret = before.length + " [pause]".length;
    narration.setSelectionRange(caret, caret);
    narration.dispatchEvent(new Event("input"));
  };
  const hasMedia = scene => {
    const saved = S.project.scene_info[scene._orig];
    return !!(saved?.audio?.url || saved?.asset?.url);
  };
  const join = () => {
    const next = d.scenes[i + 1];
    if (hasMedia(next) && !confirm(`Join scene ${i + 2} into scene ${i + 1}? Its saved media moves to the project’s .trash folder when you save.`)) return;
    s.narration = `${s.narration.trim()} ${next.narration.trim()}`.trim();
    d.scenes.splice(i + 1, 1);
    edit(i);
  };
  const remove = () => {
    if (hasMedia(s) && !confirm(`Delete scene ${i + 1}? Its saved media moves to the project’s .trash folder when you save.`)) return;
    d.scenes.splice(i, 1);
    edit(Math.min(i, n - 2));
  };
  const actions = editorActions("Scene actions",
      h("button", { disabled: i === 0, onclick: () => move(-1) }, "Move up"),
      h("button", { disabled: i === n - 1, onclick: () => move(1) }, "Move down"),
      state !== "silent" ? h("button", { onclick: split }, "Split at cursor") : null,
      state !== "silent" ? h("button", { class: "scene-add-pause", onclick: addPause,
        title: "Puts [pause] where the cursor is: the voice stops there for a moment (how long is in Settings, Voice generation). Write [pause 0.8] to give one its own length in seconds, 0.1 to 3. A pause is never read aloud or shown in captions." },
        "Add a pause at cursor") : null,
      h("button", { disabled: i === n - 1, onclick: join }, "Join with next"),
      h("button", { onclick: () => addScriptScene(i) }, "Add scene below"),
      h("button", { onclick: () => addScriptScene(i, true) }, "Add silent pause below"),
      state === "voiced" ? h("button", { disabled: !!S.project.job, onclick: () => startJob("revoice", { scene: i }, `Re-voice scene ${i + 1}?`) }, "Regenerate voice") : null,
      h("button", { class: "danger", disabled: n === 1, onclick: remove }, "Delete scene"));
  const player = state !== "silent" && info?.audio?.url;
  const playerLabel = player ? h("span", { class: "muted small" }, state === "voiced" ? "Recorded narration" : "Previous recording") : null;
  // The quiet after a narrated scene: its own, or (empty) the setting; the last scene's is the video's ending
  const settled = S.status.settings || {};
  const ending = i === n - 1 && Number(settled.END_PAUSE) > 0;
  const pauseAfter = state !== "silent" && !ending ? h("label", { class: "row scene-pause-after",
      title: "Seconds of quiet after this scene's narration before the next scene starts (0 to 3). Empty: the pause set in Settings. A longer one lets a line land without a whole silent scene." },
    h("span", { class: "muted small", style: "margin:0" }, "Pause after"),
    h("input", { type: "number", min: 0, max: 3, step: 0.25, value: s.pause ?? "", style: "width:5rem",
      placeholder: settled.SCENE_PAUSE != null ? `${settled.SCENE_PAUSE}` : "", "aria-label": `Pause after scene ${i + 1}, in seconds`,
      oninput: e => { s.pause = e.target.value === "" ? null : Math.min(3, Math.max(0, Number(e.target.value) || 0)); markDirty(); } }),
    h("span", { class: "muted small", style: "margin:0" }, "s")) : null;
  const pause = state === "silent" ? h("div", { class: "row scene-pause" },
    h("label", {}, h("span", {}, "Pause length (seconds)"),
      h("input", { type: "number", min: 1, max: 15, step: 0.5, value: s.seconds,
        oninput: e => { s.seconds = Number(e.target.value) || 3; markDirty(); updateSceneOutline(i, s); updateTotals(); } })),
    h("button", { onclick: () => { s.seconds = null; markDirty(); renderScenes(i, true); } }, "Add narration")) : null;
  return h("article", { class: "scene script-scene", id: `script-scene-${i + 1}`, tabindex: "-1",
    "aria-labelledby": `script-scene-title-${i + 1}`, onfocusin: () => setScriptScene(i) },
    h("header", { class: "scene-header" },
      h("div", { class: "row scene-title" },
        h("h3", { id: `script-scene-title-${i + 1}` }, `Scene ${i + 1}`), badge, retentionMeter(s)), actions),
    pause || h("label", { class: "scene-narration" }, h("span", {}, "Narration"), narration),
    state !== "silent" ? h("div", { class: "row scene-recording" }, stats, pauseAfter,
      player ? h("div", { class: "row scene-audio" }, playerLabel,
        media("audio", { src: player, controls: true, preload: "none", "aria-label": `Scene ${i + 1} narration` })) : null) : null,
    paceNote,
    sceneScriptDetails(s));
}

function sceneScriptDetails(s) {
  const state = s._editor ||= {};
  const summary = h("span", { class: "muted small scene-brief" });
  const updateBrief = () => {
    summary.textContent = [SOURCES[s.visual.source], s.visual.query.trim(), s.callout?.text].filter(Boolean).join(" · ");
  };
  updateBrief();
  const edit = (key, value) => {
    s.callout = Object.assign({ text: "", anchor: "" }, s.callout, { [key]: value });
    markDirty(); updateBrief();
  };
  return h("details", { class: "scene-details", open: state.scriptDetails ?? !s.visual.query.trim(),
    ontoggle: e => { if (e.currentTarget.isConnected) state.scriptDetails = e.currentTarget.open; } },
    h("summary", {}, h("strong", {}, "Visual search and on-screen text"), summary),
    h("div", { class: "editor-fields" },
      visualSearchFields(s, updateBrief),
      h("label", {}, h("span", {}, "On-screen text"),
        h("input", { value: s.callout?.text || "", maxlength: 32, placeholder: "e.g. 4 cm a year", oninput: e => edit("text", e.target.value) })),
      h("label", {}, h("span", {}, "Cue word"),
        h("input", { value: s.callout?.anchor || "", maxlength: 40, placeholder: "Word that triggers the text", oninput: e => edit("anchor", e.target.value) }))));
}

function visualSearchFields(s, onEdit) {
  const edit = (key, value) => { s.visual[key] = value; markDirty(); onEdit?.(key); };
  return [
    h("label", {}, h("span", {}, "Search source"),
      h("select", { onchange: e => edit("source", e.target.value) },
        Object.entries(SOURCES).map(([key, label]) => h("option", { value: key, selected: s.visual.source === key }, label)))),
    h("label", {}, h("span", {}, "Search terms"),
      h("input", { value: s.visual.query, maxlength: 100, placeholder: "e.g. aurora night sky", oninput: e => edit("query", e.target.value) })),
  ];
}

// ---------------------------------------------------------------- visuals tab
function aiActive() { return S.status && S.status.keys.fal && S.status.settings.AI_VISUALS !== "off"; }

// Any picture a scene shows (generated, stock, archive or your own) can be animated into a 5-second clip that takes
// its place; not a clip, a chart (it builds up by itself), or a picture whose licence forbids changed versions
const NO_DERIVATIVES = /\bND\b|no[ -]?deriv/i;
const canAnimate = v => v && v.url && v.kind === "image" && v.source !== "chart" && !NO_DERIVATIVES.test(v.license || "");
async function animateScene(i, shot) {
  const st = S.status.settings;
  if (!S.status.keys.fal) { toast("Add FAL_KEY (from fal.ai) to .env to animate pictures", true); return; }
  if (st.AI_VISUALS !== "images_and_video") {
    toast("To animate pictures, set AI visuals to “Images and short video clips” in Settings", true); return;
  }
  const where = `scene ${i + 1}` + (shot > 1 ? `, shot ${shot}` : "");
  const how = await chooseMotion(`Animate the picture of ${where}`, (S.draft.scenes[i].visual || {}).motion,
    `The clip takes the picture's place in ${where} and is disclosed to YouTube as AI-made. A picture fal.ai does not ` +
    "have yet is uploaded first (about a minute on a slow connection).");
  if (how === null) return;
  startJob("animate_visual", { scene: i, shot, prompt: how.motion, ...("check" in how ? { check: how.check } : {}) });
}

// Use only part of a clip: where it starts and ends (empty = the clip's own start or end). The video plays in the
// dialog; "Set to now" takes the player's position, and "Play this part" plays just the part that will be used.
function trimClip(i, shot, v) {
  const where = `scene ${i + 1}` + (shot > 1 ? `, shot ${shot}` : "");
  const video = h("video", { src: v.url, controls: true, muted: true, playsinline: true, preload: "metadata",
    style: "width:100%;max-height:45vh;background:#000;border-radius:8px" });
  const field = (value, placeholder) => h("input", { type: "number", min: 0, step: 0.1, value: value == null ? "" : value,
    placeholder, style: "width:6.5rem" });
  const startIn = field(v.start, "0");
  const endIn = field(v.end, v.length ? Number(v.length).toFixed(1) : "end");
  const note = h("span", { class: "muted small" });
  const length = () => Number(v.length) || video.duration || 0;
  const range = () => [startIn.value === "" ? 0 : Number(startIn.value), endIn.value === "" ? length() : Number(endIn.value)];
  const update = () => {
    const [s0, e0] = range();
    note.textContent = e0 - s0 >= 0.5 ? `Uses ${(e0 - s0).toFixed(1)} s of the ${length().toFixed(1)} s clip.`
      : "The end must be at least half a second after the start.";
  };
  [startIn, endIn].forEach(el => el.addEventListener("input", update));
  video.addEventListener("loadedmetadata", update);
  let stopAt = null;
  video.addEventListener("timeupdate", () => { if (stopAt != null && video.currentTime >= stopAt) { video.pause(); stopAt = null; } });
  const now = el => () => { el.value = video.currentTime.toFixed(1); update(); };
  const overlay = h("div", { class: "modal-back" });
  const onKey = e => { if (e.key === "Escape") close(); };
  function close() { video.pause(); overlay.remove(); document.removeEventListener("keydown", onKey); }
  overlay.addEventListener("click", e => { if (e.target === overlay) close(); });
  async function save(start, end) {
    try {
      if (S.dirty && !(await saveDraft())) return;
      S.project = await api("POST", `/api/projects/${encodeURIComponent(S.slug)}/scenes/${i}/trim`, { shot, start, end });
      close(); makeDraft(); renderProject();
      toast(start == null && end == null ? `The whole clip is used again in ${where}` : `Trimmed the clip in ${where}`);
    } catch (e) { toast(e.message, true); }
  }
  overlay.append(h("div", { class: "modal panel stack", role: "dialog", "aria-label": `Trim the clip of ${where}`, style: "max-width:44rem" },
    h("h2", { style: "margin:0" }, `Trim the clip of ${where}`),
    video,
    h("div", { class: "row" },
      h("label", { class: "row" }, h("span", { style: "margin:0" }, "Start at"), startIn, h("span", { class: "muted small", style: "margin:0" }, "s")),
      h("button", { type: "button", class: "small", onclick: now(startIn) }, "Set to now"),
      h("label", { class: "row" }, h("span", { style: "margin:0" }, "End at"), endIn, h("span", { class: "muted small", style: "margin:0" }, "s")),
      h("button", { type: "button", class: "small", onclick: now(endIn) }, "Set to now"),
      h("button", { type: "button", class: "small", onclick: () => {
        const [s0, e0] = range();
        video.currentTime = s0; stopAt = e0; video.play();
      } }, "Play this part")),
    note,
    h("p", { class: "muted small", style: "margin:0" }, "Leave a field empty for the clip's own start or end. The scene uses only this part, " +
      "and Automatic counts the clip as this long, so a short part may bring in another visual."),
    h("div", { class: "row", style: "justify-content:flex-end" },
      v.start || v.end ? h("button", { type: "button", onclick: () => save(null, null) }, "Use the whole clip") : null,
      h("button", { type: "button", onclick: close }, "Cancel"),
      h("button", { type: "button", class: "primary", onclick: () => {
        const [s0, e0] = range();
        if (e0 - s0 < 0.5) { toast("The end must be at least half a second after the start", true); return; }
        save(startIn.value === "" ? null : s0, endIn.value === "" ? null : e0);
      } }, "Save"))));
  document.body.append(overlay);
  document.addEventListener("keydown", onKey);
  update();
}

// How a picture should move when it is animated: Claude's suggestion for the scene (written with the script), one of
// these camera moves, or your own words. Resolves to the text, or null when cancelled.
const MOTIONS = [
  ["Slow push-in", "Slow, steady camera push-in with gentle natural motion, no cuts"],
  ["Slow pull-back", "Slow camera pull-back that reveals more of the scene, gentle natural motion, no cuts"],
  ["Pan left to right", "Slow, smooth camera pan from left to right, gentle natural motion, no cuts"],
  ["Pan right to left", "Slow, smooth camera pan from right to left, gentle natural motion, no cuts"],
  ["Tilt up", "Slow camera tilt upward, gentle natural motion, no cuts"],
  ["Orbit", "Slow, steady camera orbit around the main subject, no cuts"],
  ["Sideways glide", "Camera glides slowly sideways so the foreground drifts past the background, no cuts"],
  ["Still camera, living scene", "Static camera; only natural motion within the scene, such as wind, water, clouds, smoke or light, no cuts"],
  ["Dramatic push-in", "Slow, dramatic push-in towards the main subject, building tension, no cuts"],
];
function chooseMotion(title, suggested, note) {
  return new Promise(resolve => {
    const options = [...(suggested ? [["Claude's suggestion for this scene", suggested]] : []), ...MOTIONS, ["Your own words…", ""]];
    const text = h("textarea", { rows: 3, maxlength: 500, "aria-label": "How it should move" });
    const sel = h("select", {}, options.map(([label], k) => h("option", { value: k }, label)));
    text.value = options[0][1];
    sel.addEventListener("change", () => {
      const [, words] = options[Number(sel.value)];
      text.value = words;
      if (!words) text.focus();
    });
    // (typing your own words marks the choice as yours)
    text.addEventListener("input", () => { if (!options.some(([, w]) => w && w === text.value)) sel.value = String(options.length - 1); });
    const overlay = h("div", { class: "modal-back" });
    const onKey = e => { if (e.key === "Escape") done(null); };
    function done(value) { overlay.remove(); document.removeEventListener("keydown", onKey); resolve(value); }
    overlay.addEventListener("click", e => { if (e.target === overlay) done(null); });
    const price = Number(S.status.settings.AI_ANIMATE_COST || 0).toFixed(2);
    // (TASK-098) Claude looks at the picture before the clip is made (Settings → AI visuals sets the default)
    const canCheck = Boolean(S.status.keys.anthropic);
    const look = h("input", { type: "checkbox", checked: canCheck && S.status.settings.CLAUDE_MOTION_CHECK !== false,
      "aria-label": "Claude looks at the picture first" });
    overlay.append(h("div", { class: "modal panel stack", role: "dialog", "aria-label": title, style: "max-width:40rem" },
      h("h2", { style: "margin:0" }, title),
      h("p", { class: "muted small", style: "margin:0" }, `A 5-second clip made with fal.ai, about $${price}. ${note || ""}`),
      h("label", {}, h("span", {}, "How should it move?"), sel),
      text,
      canCheck ? h("label", { class: "row", style: "flex-wrap:nowrap;align-items:flex-start" }, look, h("span", { style: "margin:0;flex:1" }, "Claude looks at the picture first (about 1¢): it writes the move for what is really in the picture. When the picture cannot show the move, it stops before the clip is paid for and describes the picture that would.")) : null,
      h("div", { class: "row", style: "justify-content:flex-end" },
        h("button", { type: "button", onclick: () => done(null) }, "Cancel"),
        h("button", { type: "button", class: "primary", onclick: () => {
          if (!text.value.trim()) { toast("Say how it should move, or pick one of the moves", true); return; }
          done({ motion: text.value.trim(), ...(canCheck ? { check: look.checked } : {}) });
        } }, "Animate…"))));
    document.body.append(overlay);
    document.addEventListener("keydown", onKey);
    sel.focus();
  });
}

// "Fetch visuals" (its estimate covers AI images for scenes set to AI-generated and Claude's picks)
function fetchVisuals() { startJob("visuals"); }

// How a visual was chosen (assets.json "chosen"), and the group it is counted in on the Visuals tab
const CHOSEN = { auto: "Automatic", fallback: "Fallback search", claude: "Claude's pick", you: "Your pick",
  upload: "Your file", ai: "AI-generated", chart: "Your chart", drawing: "Drawing", scene3d: "3D shot" };
const SHOT_GROUPS = { missing: "Missing", fallback: "Fallback", auto: "Automatic", claude: "Claude's pick",
  you: "Your choice", upload: "Your choice", chart: "Your choice", drawing: "Your choice", scene3d: "Your choice", ai: "AI-generated",
  unknown: "Not recorded" };
const shotGroup = a => !a || !a.url ? "Missing" : SHOT_GROUPS[a.chosen] || SHOT_GROUPS.unknown;

// The draft's requested shots include empty slots and carry saved timing when the requested count still matches.
function sceneShots(s, p) {
  const info = p.scene_info[s._orig];
  const asset = info?.asset;
  const auto = info?.shots_auto || 1;
  const saved = p.script.scenes[s._orig]?.shots || null;
  const plan = info && (s.shots || null) === saved ? info.shot_plan || [] : [];
  let filled = 0;
  const slots = Array.from({ length: s.shots || auto }, (_, i) => {
    const assetAt = i === 0 ? asset : asset?.shots?.[i - 1];
    const visual = assetAt?.url ? assetAt : null;
    return { visual, timing: visual ? plan[filled++] : null };
  });
  return { slots, auto, filled };
}

function visualsTab(p) {
  const d = S.draft;
  if (!d) return h("p", { class: "muted" }, "Prepare a script to begin.");
  const scenes = d.scenes.map((s, i) => ({ s, i, ...sceneShots(s, p) }));
  const counts = new Map();
  const canFetch = scenes.some(({ s, slots }) => !slots[0].visual ||
    (s.visual.source !== "ai" && slots.some(({ visual }) => !visual)));
  for (const scene of scenes) {
    for (const { visual } of scene.slots) {
      const group = shotGroup(visual);
      counts.set(group, (counts.get(group) || 0) + 1);
    }
  }
  const filter = counts.has(S.visualFilter) ? S.visualFilter : null;
  const shown = scenes.filter(({ slots }) => !filter || slots.some(({ visual }) => shotGroup(visual) === filter));
  const filterButton = (title, group) => h("button", {
    class: "small" + (filter === group ? " active" : ""), "aria-pressed": String(filter === group),
    onclick: () => {
      if (filter === group) return;
      S.visualFilter = group;
      renderProject();
      document.querySelector('.visual-filters [aria-pressed="true"]')?.focus({ preventScroll: true });
    },
  }, title);
  const order = ["Missing", "Fallback", "Automatic", "Claude's pick", "Your choice", "AI-generated", "Not recorded"];
  const total = scenes.reduce((sum, scene) => sum + scene.slots.length, 0);
  return h("section", { class: "visual-workspace", "aria-labelledby": "visual-title" },
    h("div", { class: "panel stack visual-overview" },
      h("div", { class: "workspace-toolbar" },
        h("div", {}, h("h2", { id: "visual-title" }, "Scene visuals"),
          h("p", { class: "muted small" }, `${total - (counts.get("Missing") || 0)} of ${total} shots ready`)),
        canFetch ? h("button", { class: "primary", disabled: active(p.job), title: "Your own picks are kept", onclick: fetchVisuals },
          "Fetch missing visuals") : null),
      h("div", { class: "row filters visual-filters", role: "group", "aria-label": "Filter scenes by shot status" },
        filterButton("All scenes", null), order.filter(g => counts.has(g)).map(g => filterButton(`${g} ${counts.get(g)}`, g))),
      filter ? h("p", { class: "muted small", role: "status" }, `Showing ${shown.length} of ${scenes.length} scenes`) : null),
    S.dirty ? h("div", { class: "panel callout warn small" }, "Visual searches and uploads save your draft first.") : null,
    h("div", { class: "vgrid" }, shown.map(visualCard)));
}

function visualCard({ s, i, slots, auto, filled }) {
  const d = S.draft;
  const state = s._editor ||= {};
  const isThumb = d._thumbScene === s;
  const busy = active(S.project.job) || active(S.job);
  const main = slots[0].visual;
  const slug = S.slug;
  let selected = Math.min(state.shot || 1, slots.length);
  const preview = h("div", { class: "visual-preview" });
  const shotInfo = h("div", { class: "visual-shot-info" });
  const number = n => n === 1 ? "Main visual" : `Shot ${n}`;

  const strip = slots.length > 1 ? h("div", { class: "visual-strip", role: "group", "aria-label": `Shots for scene ${i + 1}` },
    slots.map(({ visual, timing }, k) => h("button", {
      type: "button", class: "visual-thumb" + (visual ? "" : " empty"),
      "aria-label": `${number(k + 1)}${visual ? timing?.loops ? ", looping clip" : "" : ", missing"}`,
      "aria-pressed": String(selected === k + 1),
      onclick: () => {
        if (selected === k + 1) return;
        state.shot = selected = k + 1;
        Array.from(strip.children).forEach((el, j) => el.setAttribute("aria-pressed", String(selected === j + 1)));
        renderShot();
      },
    },
    h("span", { class: "visual-thumb-media" }, visual ? (visual.kind === "video"
      ? h("video", { src: chartRest(visual), muted: true, playsinline: true, preload: "metadata", "aria-hidden": "true" })
      : h("img", { src: visual.url, alt: "", loading: "lazy" })) : "+"),
    h("span", {}, k === 0 ? "Main" : `Shot ${k + 1}`)))) : null;

  async function upload(e, shot) {
    const file = e.target.files[0];
    if (!file) return;
    const credit = prompt("Credit line for the video description (leave empty if none is needed):", "");
    e.target.value = "";
    if (credit === null) return;
    try {
      if (S.dirty && !(await saveDraft())) return;
      if (S.view !== "project" || S.slug !== slug) return;
      const form = new FormData();
      form.append("file", file);
      form.append("credit", credit);
      form.append("shot", String(shot));
      toast("Uploading…");
      const result = await api("POST", `/api/projects/${encodeURIComponent(slug)}/scenes/${i}/visual`, form, true);
      if (S.view !== "project" || S.slug !== slug) return;
      S.project = result;
      makeDraft();
      renderProject();
      toast(`Uploaded your file for scene ${i + 1}, ${number(shot).toLowerCase()}.` +
        (S.status.settings.KEEP_UPLOADS ? " It is kept in My own, to use again." : ""));
    } catch (err) { toast(err.message, true); }
  }

  function renderShot(updatePreview = true) {
    const shot = selected;
    const { visual: v, timing } = slots[shot - 1];
    const blocked = shot > 1 && !main;
    const file = h("input", { type: "file", accept: "image/*,video/*", hidden: true, onchange: e => upload(e, shot) });
    const actions = h("div", { class: "row visual-actions" },
      h("button", { class: "primary", disabled: busy, onclick: () => openPicker(i, shot) }, v ? "Replace visual" : "Choose visual"),
      h("button", { disabled: busy, onclick: () => file.click() }, "Upload file"),
      v?.kind === "video" ? h("button", { disabled: busy, onclick: () => trimClip(i, shot, v) }, "Trim clip") : null,
      canAnimate(v) ? h("button", { disabled: busy, onclick: () => animateScene(i, shot) }, "Animate image") : null,
      file);
    if (updatePreview) {
      preview.classList.toggle("empty", !v);
      const clip = v && v.kind === "video"
        ? media("video", { src: chartRest(v), controls: true, muted: true, loop: true, playsinline: true, preload: "metadata", "aria-label": "Selected clip" }) : null;
      if (clip && v.source === "chart" && !clip.dataset.whole) {   // (kept across renders: the first Play only)
        clip.dataset.whole = "1";
        clip.addEventListener("play", () => { clip.currentTime = v.start || 0; }, { once: true });
      }
      preview.replaceChildren(v ? (clip || media("img", { src: v.url, alt: v.query || "Selected visual", loading: "lazy" }))
        : h("div", {},
          h("strong", {}, shot === 1 ? "Add a visual" : `Add shot ${shot}`),
          blocked ? h("p", { class: "muted small" }, "Choose the main visual first.") : actions));
    }
    const aiSearch = s.visual.source === "ai" && aiActive();
    const credits = v ? [v.provider || SOURCES[v.source] || v.source, v.license || "Licence unknown",
      CHOSEN[v.chosen] || "Choice unknown"].filter(Boolean) : [];
    shotInfo.replaceChildren(...[
      h("div", { class: "row shot-heading" }, h("strong", {}, number(shot)),
        v ? chip(v.kind === "video" ? "Clip" : "Image") : chip("Missing", "warn"),
        timing ? chip(`${timing.seconds} s${timing.loops ? " · loops" : ""}`, timing.loops ? "warn" : "") : null,
        v && (v.start != null || v.end != null) ? chip(`Trimmed · ${Number(v.start ?? 0).toFixed(1)}–${Number(v.end ?? v.length ?? 0).toFixed(1)} s`, "accent") : null,
        // (TASK-146) a visual smaller than the video is scaled up by the render, and says so here
        v && scaledUp(v.size, S.project.video_size) ? h("span", { class: "chip warn", title: `The video is ${S.project.video_size[0]}×${S.project.video_size[1]}: this ${v.kind === "video" ? "clip" : "picture"} is shown at ${scaledUp(v.size, S.project.video_size).toFixed(1)} times its own size, which looks softer.` }, `${v.size[0]}×${v.size[1]} · scaled up`) : null),
      v ? h("div", { class: "shot-credits muted small" }, credits.join(" · "),
        v.credit ? h("p", {}, v.credit) : null,
        v.chosen === "fallback" && v.query ? h("p", {}, `Matched “${v.query}” in ${SOURCES[v.source] || v.source}.`) : null) : null,
      v ? actions : null,
      shot === 1 ? h("div", { class: "row visual-secondary" },
        h("button", { class: "small", disabled: busy, title: "Use the scene’s search terms", onclick: () =>
          startJob("find_visual", { scene: i }, aiSearch ? `Generate a new AI image for scene ${i + 1}?` : null) },
          aiSearch ? "Generate image" : v ? "Next result" : "Find for me"),
        drawButton(s, i, busy), ownDrawButton(s, i, busy),
        main && !isThumb ? h("button", { class: "small", onclick: () => { d._thumbScene = s; markDirty(); renderProject(); } }, "Use as thumbnail") : null) : null,
    ].filter(Boolean));
  }
  renderShot();

  return h("article", { class: "vcard", "aria-labelledby": `visual-scene-title-${i + 1}` },
    h("header", { class: "visual-card-header" },
      h("div", { class: "row between" }, h("h3", { id: `visual-scene-title-${i + 1}` }, `Scene ${i + 1}`),
        h("div", { class: "row visual-badges" }, isThumb ? chip("Thumbnail", "accent") : null,
          chip(`${filled} / ${slots.length} ready`, filled === slots.length ? "ok" : "warn"))),
      h("p", { class: "visual-narration muted small", title: s.narration }, isSilent(s) ? `Silent pause · ${s.seconds} s` : s.narration)),
    preview, strip, shotInfo,
    h("details", { class: "visual-card-settings", open: state.visualSettings,
      ontoggle: e => { if (e.currentTarget.isConnected) state.visualSettings = e.currentTarget.open; } },
      h("summary", {}, "Scene settings"),
      h("div", { class: "editor-fields" }, visualSearchFields(s, key => { if (key === "source") renderShot(false); })),
      sceneEditRow(s, auto, i),
      chartRow(s, i, slots, busy),
      drawingRow(s, i, main, busy),
      scene3dRow(s, i, main, busy)));
}

// A scene's 3D shot (TASK-128): the Assistant writes it as data, kept with the script; Blender renders it on this
// computer (free, some minutes) and the clip becomes the scene's visual. No row for a scene without one.
function scene3dRow(s, i, main, busy) {
  const d = s.scene3d;
  if (!d) return null;
  const shown = main?.source === "scene3d";
  return h("div", { class: "row chart-actions scene3d-actions" },
    chip(`${d.name || "3D shot"} · 3D · ${d.seconds} s`, shown ? "ok" : "accent"),
    h("button", { class: "small", disabled: busy, title: "Blender renders the shot on this computer: free, and it takes some minutes",
      onclick: () => startJob("use_scene3d", { scene: i }) }, shown ? "Render 3D shot again" : "Use 3D shot as visual"),
    h("button", { class: "small", title: "The scene keeps its visual; only the 3D shot is removed from the script",
      onclick: () => { delete s.scene3d; markDirty(); renderProject(); } }, "Remove 3D shot"));
}

// A scene's drawing (TASK-100): flat shapes, text and arrows that the app renders exactly, still or with a simple
// move. Claude draws it from the narration (paid, shown first), and it becomes the scene's visual.
function drawingRow(s, i, main, busy) {
  const d = s.drawing, shown = main?.source === "drawing";
  const moves = d && (d.shapes || []).some(x => x.to);
  return h("div", { class: "row chart-actions drawing-actions" },
    d ? chip((d.name || "Drawing") + (moves ? ` · moves ${d.seconds || ""} s` : ""), shown ? "ok" : "accent") : null,
    drawButton(s, i, busy), ownDrawButton(s, i, busy),
    d ? h("button", { class: "small", disabled: busy, onclick: () => startJob("use_drawing", { scene: i }) },
      shown ? "Render drawing again" : "Use drawing as visual") : null,
    d ? h("button", { class: "small", title: "The scene keeps its visual; only the drawing is removed from the script",
      onclick: () => { delete s.drawing; markDirty(); renderProject(); } }, "Remove drawing") : null);
}

function drawButton(s, i, busy) {
  const noKey = S.status.keys.anthropic === false;
  return h("button", { class: "small draw-claude", disabled: busy || noKey,
    title: noKey ? "Add your Anthropic API key in .env first"
      : "Claude draws this scene as a diagram or a simple illustration, exactly, with a move when it shows a change",
    onclick: () => openDrawRequest(s, i) }, s.drawing && s.drawing.by !== "you" ? "Claude draws it again" : "Claude draws it");
}

// Draw it yourself (TASK-101): the app's drawing tool (webui/draw.js) on the scene's own drawing, Claude's included.
// What it saves is the scene's drawing, kept with the script; Save and use as visual renders it straight away.
let drawModule = null;
function ownDrawButton(s, i, busy) {
  return h("button", { class: "small draw-own", disabled: busy,
    title: "Open the drawing tool: pen, shapes, arrows and text, and one simple move when the picture shows a change",
    onclick: () => openDrawTool(s, i) }, s.drawing ? "Edit drawing" : "Draw it yourself");
}
async function openDrawTool(s, i) {
  let tool;
  try { tool = await (drawModule ||= import("/static/draw.js")); }
  catch (e) { drawModule = null; toast(`The drawing tool could not load (${e.message})`, true); return; }
  const settings = S.status.settings || {};
  // Pictures to trace over (TASK-103): the ones the scene shows now, but not the drawing itself
  const info = s._orig != null ? S.project.scene_info[s._orig] : null;
  const shown = info && info.asset ? [info.asset, ...(info.asset.shots || [])] : [];
  const traces = shown.filter(v => v && v.url && v.kind === "image" && v.source !== "drawing")
    .map((v, n, all) => ({ label: all.length > 1 ? `This scene's picture ${n + 1}` : "This scene's picture", url: v.url }));
  tool.openDrawing({ h, toast, kind: "scene", drawing: s.drawing || null, title: `Scene ${i + 1}: draw its picture`,
    note: isSilent(s) ? "" : s.narration, colours: settings.DRAW_COLOURS, steady: settings.DRAW_STEADY !== false,
    seconds: Number(settings.DRAWING_SECONDS) || 4, traces,
    saves: [{ id: "keep", label: "Save drawing" }, { id: "use", label: "Save and use as visual", primary: true }],
    onSave: async (drawing, id) => {
      s.drawing = drawing;
      markDirty();
      renderProject();
      if (id === "use") startJob("use_drawing", { scene: i });
    } });
}

// What Claude should draw for a scene: its narration by itself, or what the creator adds
function openDrawRequest(s, i) {
  const overlay = h("div", { class: "modal-back", onclick: e => { if (e.target === overlay) overlay.remove(); } });
  const hint = h("textarea", { id: "draw-hint", rows: 4, maxlength: 600, style: "width:100%",
    placeholder: "Optional. For example: a hand holding a torch above a table; the torch tilts and the circle of light stretches into a dimmer oval" });
  overlay.append(h("div", { class: "modal panel stack", style: "max-width:640px" },
    h("h2", {}, `Claude draws scene ${i + 1}`),
    h("p", { class: "muted small" }, "Claude draws the picture in flat shapes, with labels and arrows where they help, and the app renders it exactly as drawn: ",
      "right for how something works, the parts of a thing, a comparison, or one simple change shown as a move. ",
      "It reads the scene's narration; add what it should show if you have something in mind. The price is shown before it starts."),
    h("p", { class: "visual-narration muted small" }, isSilent(s) ? "Silent scene" : s.narration),
    s.drawing && s.drawing.by === "you" ? h("p", { class: "small warn-text", id: "draw-replaces" },
      `Claude's drawing takes the place of the one you drew${s.drawing.name ? ` (“${s.drawing.name}”)` : ""}. Yours is not kept.`) : null,
    h("label", {}, h("span", {}, "What it should show"), hint),
    h("div", { class: "row" }, h("span", { class: "grow" }),
      h("button", { onclick: () => overlay.remove() }, "Cancel"),
      h("button", { class: "primary", id: "draw-start", onclick: () => {
        overlay.remove();
        startJob("draw_scene", { scene: i, prompt: hint.value.trim() });
      } }, "Draw it"))));
  document.body.append(overlay);
  hint.focus();
}

// How a scene is put together, saved with the script: how many visuals it shows (each gets an equal share, but a
// shorter clip plays once and leaves the rest to the others),
// after the first scene how it appears (its transition; empty = the default from Settings), and a music cue
// (another track or none from this scene on; empty = the music carries on)
function sceneEditRow(s, auto, i) {
  const st = S.status || {};
  const max = st.max_shots || 6;
  const transitions = st.transitions || [];
  const settings = st.settings || {};
  const tracks = (st.music_files || []).map(trackName);
  const defaultName = (transitions.find(([k]) => k === settings.TRANSITION) || [null, "Cross-fade"])[1];
  const label = (text, control) => h("label", {}, h("span", {}, text), control);
  return h("div", { class: "editor-fields" },
    label("Shot count", h("select", { title: "How many different visuals this scene shows, one after another. Automatic: as many as fill the scene, so no clip loops",
      onchange: e => { s.shots = Number(e.target.value) || null; markDirty(); renderProject(); } },
      h("option", { value: "", selected: s.shots ? null : true }, `Automatic (${auto})`),
      Array.from({ length: max }, (_, k) => h("option", { value: k + 1, selected: s.shots === k + 1 ? true : null }, String(k + 1))))),
    i > 0 ? label("Transition in", h("select", {
      title: Number(settings.CROSSFADE) > 0 ? `How this scene appears after scene ${i}`
        : "The transition length in Settings is 0, so every scene cuts until you raise it",
      onchange: e => { s.transition = e.target.value || null; markDirty(); } },
      h("option", { value: "", selected: s.transition ? null : true }, `Default (${defaultName})`),
      transitions.map(([k, name]) => h("option", { value: k, selected: s.transition === k ? true : null }, name)))) : null,
    label(i === 0 ? "Music" : "Music from here", h("select", {
      title: "Change the background music from this scene on; it keeps playing until a later scene changes it",
      onchange: e => { s.music = e.target.value || null; markDirty(); } },
      h("option", { value: "", selected: s.music ? null : true }, i === 0 ? "The video's track" : "Keep playing"),
      h("option", { value: "none", selected: s.music === "none" ? true : null }, "No music"),
      i > 0 ? h("option", { value: "music", selected: s.music === "music" ? true : null }, "The video's track again") : null,
      tracks.map(n => h("option", { value: n, selected: s.music === n ? true : null }, n)),
      s.music && s.music !== "none" && s.music !== "music" && !tracks.includes(s.music)
        ? h("option", { value: s.music, selected: true }, `${s.music} (no longer in the library)`) : null)));
}

// A chart (TASK-107): bars, columns, a line, a pie or a ring that the app draws from numbers (free), dark or light, on
// its own or as a card over a colour or a picture, still or building up. One dialog makes and changes it, with a
// preview drawn by the app: a scene's chart is saved with the script; the Editor's becomes a picture or a clip.
const CHART_KINDS = [["bar", "Bars"], ["column", "Columns"], ["line", "Line"], ["pie", "Pie"], ["donut", "Ring"]];
const CHART_HINTS = { bar: "Amounts compared, each with its label beside it.", column: "A few amounts side by side, with short labels.",
  line: "One quantity at points in order, such as years.", pie: "The parts of one whole.",
  donut: "The parts of one whole, with the total in the middle." };
const chartKindName = c => (CHART_KINDS.find(([k]) => k === ((c || {}).type || "bar")) || CHART_KINDS[0])[1];
const chartMoves = c => typeof (c || {}).animate === "boolean" ? c.animate : ((S.status || {}).settings || {}).CHART_ANIMATE !== false;
const chartChip = c => `${c.title || "Chart"} · ${chartKindName(c)}${chartMoves(c) ? " · builds up" : ""}`;

// For the Editor: `length` (seconds: how long the clip of a chart that builds up is), `fixed` (true or false: a chart
// made for the edit stays the clip or the picture it is), `pictures` (the edit's own, to go behind the chart) and
// `stillNote` (what a chart that does not build up is there).
function openChartDialog({ chart, slug, scene = null, canvas = "16:9", title = "Chart", note = "", done, remove = null, doneLabel = "Done",
  length = null, fixed = null, pictures = null, stillNote = "Off: a still picture with the usual slow zoom." }) {
  const st = (S.status || {}).settings || {};
  const c = JSON.parse(JSON.stringify(chart || { title: "", unit: "", items: [{ label: "", value: 0 }, { label: "", value: 0 }] }));
  const base = `/api/projects/${encodeURIComponent(slug)}/chart`;
  let timer = null, shown = null, asked = 0;
  const overlay = h("div", { class: "modal-back", onclick: e => { if (e.target === overlay) close(); } });
  const close = () => { clearTimeout(timer); asked++; if (shown) URL.revokeObjectURL(shown); overlay.remove(); };
  const view = h("div", { class: "chart-preview", "aria-live": "polite" });
  const idle = () => view.replaceChildren(h("p", { class: "muted small" }, "The preview appears once two values have a label and a number."));
  // The chart as it is kept: only what was chosen here; the rest follows Settings
  const cleaned = () => {
    const items = c.items.filter(it => String(it.label || "").trim() && it.value !== "" && isFinite(it.value) && Number(it.value) >= 0)
      .map(it => ({ label: String(it.label).trim(), value: Number(it.value) }));
    if (items.length < 2) return null;
    const kept = { title: String(c.title || "").trim(), unit: String(c.unit || "").trim(), items };
    if (c.type && c.type !== "bar") kept.type = c.type;
    if (c.theme) kept.theme = c.theme;
    if (typeof c.animate === "boolean") kept.animate = c.animate;
    if (fixed !== null) kept.animate = fixed;
    if (c.seconds) kept.seconds = Number(c.seconds);
    if (c.background) kept.background = c.background;
    return kept;
  };
  async function show(clip) {
    const kept = cleaned();
    if (!kept) { idle(); return; }
    const mine = ++asked;
    try {
      const r = await fetch(`${base}/preview`, { method: "POST", headers: { "X-Requested-By": "myvideogen", "Content-Type": "application/json" },
        body: JSON.stringify({ chart: kept, clip: !!clip, canvas }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `${r.status} ${r.statusText}`);
      const url = URL.createObjectURL(await r.blob());
      if (mine !== asked || !overlay.isConnected) { URL.revokeObjectURL(url); return; }
      if (shown) URL.revokeObjectURL(shown);
      shown = url;
      view.replaceChildren(clip
        ? h("video", { src: url, autoplay: true, muted: true, playsinline: true, controls: true, "aria-label": "The chart building up" })
        : h("img", { src: url, alt: `The chart ${kept.title || ""} as the video shows it` }));
    } catch (e) { if (mine === asked) view.replaceChildren(h("p", { class: "callout warn small" }, e.message)); }
  }
  const later = () => { clearTimeout(timer); timer = setTimeout(() => show(false), 350); };

  const rows = h("div", { class: "stack" });
  const drawRows = () => rows.replaceChildren(...c.items.map((it, k) => h("div", { class: "row" },
    h("input", { class: "grow", value: it.label, maxlength: 24, placeholder: "Label", "aria-label": `Label ${k + 1}`, oninput: e => { it.label = e.target.value; later(); } }),
    h("input", { type: "number", value: it.value, step: "any", min: 0, style: "width:9rem", "aria-label": `Value ${k + 1}`,
      oninput: e => { it.value = e.target.value === "" ? "" : Number(e.target.value); later(); } }),
    h("button", { class: "small danger", disabled: c.items.length <= 2, title: "Remove this value", "aria-label": `Remove value ${k + 1}`,
      onclick: () => { c.items.splice(k, 1); drawRows(); later(); } }, "✕"))));

  // What is behind the chart: nothing (it fills the frame), or a colour or a picture with the chart on a card
  let behind = !c.background ? "none" : c.background.startsWith("#") ? "colour" : "picture";
  const back = h("div", { class: "row chart-back" });
  const placed = r => { c.background = r.background; drawBack(); later(); };
  const file = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, onchange: async e => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    const form = new FormData();
    form.append("file", f);
    try { toast("Uploading the picture…"); placed(await api("POST", `${base}/background`, form, true)); toast("The picture is behind the chart."); }
    catch (err) { toast(err.message, true); }
  } });
  const fromScene = async () => {
    try { placed(await api("POST", `${base}/background`, { scene, shot: 1 })); }
    catch (err) { toast(err.message, true); }
  };
  const drawBack = () => back.replaceChildren(...[
    h("label", {}, h("span", {}, "Background"),
      h("select", { id: "chart-back", onchange: e => { behind = e.target.value; c.background = behind === "colour" ? "#0b3d91" : ""; drawBack(); later(); } },
        [["none", "None: the chart fills the frame"], ["colour", "A colour, the chart on a card"], ["picture", "A picture, the chart on a card"]]
          .map(([v, t]) => h("option", { value: v, selected: behind === v }, t)))),
    behind === "colour" ? h("input", { type: "color", id: "chart-colour", value: c.background || "#0b3d91", "aria-label": "Background colour",
      oninput: e => { c.background = e.target.value; later(); } }) : null,
    behind === "picture" ? (c.background && !c.background.startsWith("#")
      ? h("img", { class: "chart-back-thumb", src: `/files/${encodeURIComponent(slug)}/charts/${c.background}`, alt: "The picture behind the chart" })
      : h("span", { class: "muted small" }, "No picture yet.")) : null,
    behind === "picture" && pictures && pictures.length ? h("select", { id: "chart-back-asset", "aria-label": "A picture of the edit",
      onchange: async e => {
        if (!e.target.value) return;
        try { placed(await api("POST", `${base}/background`, { asset: e.target.value })); }
        catch (err) { toast(err.message, true); }
      } }, h("option", { value: "" }, "A picture of the edit…"), pictures.map(x => h("option", { value: x.id }, x.name))) : null,
    behind === "picture" && scene !== null ? h("button", { class: "small", id: "chart-back-scene", onclick: fromScene,
      title: "What the scene shows now goes behind the chart (softened and dimmed); of a clip, its first moment" }, "Use this scene’s picture") : null,
    behind === "picture" ? h("button", { class: "small", onclick: () => file.click() }, "Choose a picture…") : null,
    behind === "picture" ? file : null,
  ].filter(Boolean));

  const hint = h("p", { class: "muted small", id: "chart-hint" }, CHART_HINTS[c.type || "bar"]);
  const moves = fixed !== null ? fixed : chartMoves(c);
  const seconds = h("input", { type: "number", id: "chart-seconds", min: 0.5, max: 6, step: 0.5, value: c.seconds || st.CHART_SECONDS || 2,
    style: "width:5rem", "aria-label": "Seconds the chart takes to build up", disabled: !moves, oninput: e => { c.seconds = Number(e.target.value); } });
  const play = h("button", { class: "small", id: "chart-play", disabled: !moves, onclick: () => show(true) }, "Play the build");
  let clipSeconds = Number(length) || 8;
  const clipLength = length !== null ? h("input", { type: "number", id: "chart-length", min: 2, max: 60, step: 1, value: clipSeconds, style: "width:5rem",
    "aria-label": "Seconds the chart’s clip is long", disabled: !moves, oninput: e => { clipSeconds = Number(e.target.value); } }) : null;
  drawRows(); drawBack(); idle();
  overlay.append(h("div", { class: "modal panel chart-dialog", role: "dialog", "aria-label": title },
    h("h2", {}, title),
    note ? h("p", { class: "muted small" }, note) : null,
    h("div", { class: "chart-columns" },
      h("div", { class: "stack" },
        h("div", { class: "field-grid" },
          h("label", {}, h("span", {}, "Title"), h("input", { id: "chart-title", value: c.title || "", maxlength: 60, style: "width:100%", oninput: e => { c.title = e.target.value; later(); } })),
          h("label", {}, h("span", {}, "Unit (optional)"), h("input", { id: "chart-unit", value: c.unit || "", maxlength: 12, style: "width:100%", oninput: e => { c.unit = e.target.value; later(); } })),
          h("label", {}, h("span", {}, "Kind"),
            h("select", { id: "chart-kind", onchange: e => { c.type = e.target.value; hint.textContent = CHART_HINTS[c.type]; later(); } },
              CHART_KINDS.map(([v, t]) => h("option", { value: v, selected: (c.type || "bar") === v }, t)))),
          h("label", {}, h("span", {}, "Look"),
            h("select", { id: "chart-look", onchange: e => { if (e.target.value) c.theme = e.target.value; else delete c.theme; later(); } },
              [["", `As in Settings (${st.CHART_THEME === "light" ? "light" : "dark"})`], ["dark", "Dark"], ["light", "Light"]]
                .map(([v, t]) => h("option", { value: v, selected: (c.theme || "") === v }, t))))),
        hint, rows,
        h("div", { class: "row" },
          h("button", { class: "small", id: "chart-add", disabled: c.items.length >= 8, onclick: e => {
            c.items.push({ label: "", value: 0 }); drawRows(); e.currentTarget.disabled = c.items.length >= 8; } }, "+ Value")),
        back,
        h("div", { class: "row" },
          h("label", { class: "row" }, h("input", { type: "checkbox", id: "chart-animate", checked: moves, disabled: fixed !== null,
            title: fixed !== null ? "A chart made for the edit stays the clip or the picture it is, as its clips on the timeline are. Make a new chart for the other." : null,
            onchange: e => { c.animate = e.target.checked; seconds.disabled = play.disabled = !c.animate; if (clipLength) clipLength.disabled = !c.animate; } }),
            h("span", { style: "margin:0" }, "Builds up when it appears, in")),
          seconds, h("span", {}, "seconds")),
        clipLength ? h("div", { class: "row" }, h("span", {}, "Its clip is"), clipLength,
          h("span", {}, "seconds long: the build, then the whole chart")) : null,
        stillNote ? h("p", { class: "muted small", style: "margin:0" }, stillNote) : null),
      h("div", { class: "stack" }, view, h("div", { class: "row" }, play,
        h("span", { class: "muted small" }, "Drawn by the app, free. Captions go below the chart.")))),
    h("div", { class: "row" },
      h("span", { class: "grow" }),
      remove ? h("button", { class: "danger", onclick: () => { remove(); close(); } }, "Remove chart") : null,
      h("button", { onclick: close }, "Cancel"),
      h("button", { class: "primary", id: "chart-done", onclick: () => {
        const kept = cleaned();
        if (!kept) { toast("A chart needs at least two values with a label and a number", true); return; }
        done(kept, clipSeconds); close();
      } }, doneLabel))));
  document.body.append(overlay);
  show(false);
}

// A scene's chart: kept with the script, and shown by the scene once it is used as its visual or as an extra shot
function openChartEditor(s) {
  openChartDialog({ chart: s.chart, slug: S.slug, scene: Number.isInteger(s._orig) ? s._orig : null,
    note: "Use only numbers stated in the narration. The chart is kept with the script; the scene shows it once you use it as its visual or add it as an extra shot.",
    done: chart => { s.chart = chart; markDirty(); renderProject(); },
    remove: s.chart ? () => { delete s.chart; markDirty(); renderProject(); } : null });
}

// A chart's clip starts before anything of the chart is drawn. Until it is played, a card shows the chart whole (a
// moment late in the clip, where it holds); the first Play goes back to the start, to show it building up.
function chartRest(v) {
  return v.kind === "video" && v.source === "chart" ? `${v.url}#t=${Math.max(1, Math.min(30, (v.length || 60) - 1))}` : v.url;
}

// A scene's chart on its card: where the scene shows it now, and the buttons that place it. As the main visual it
// takes that visual's place; as an extra shot it is shown beside what the scene has.
function chartRow(s, i, slots, busy) {
  const c = s.chart;
  const at = slots.findIndex(x => x.visual && x.visual.source === "chart");
  const free = slots.findIndex((x, k) => k > 0 && !x.visual);
  const next = free > 0 ? free + 1 : slots.length + 1;
  const full = next > ((S.status || {}).max_shots || 6);
  return h("div", { class: "row chart-actions" },
    c ? chip(chartChip(c), at >= 0 ? "ok" : "accent") : null,
    h("button", { class: "small", onclick: () => openChartEditor(s) }, c ? "Edit chart" : "Make a chart"),
    c && at >= 0 ? h("button", { class: "small", disabled: busy, title: "Draw the chart again where the scene shows it",
      onclick: () => startJob("use_chart", at > 0 ? { scene: i, shot: at + 1 } : { scene: i }) }, at > 0 ? `Redraw chart (shot ${at + 1})` : "Redraw chart") : null,
    c && at < 0 ? h("button", { class: "small", disabled: busy, title: "The chart takes the main visual’s place; the scene’s extra shots stay",
      onclick: () => startJob("use_chart", { scene: i }) }, "Use chart as visual") : null,
    c && at < 0 ? h("button", { class: "small", disabled: busy || !slots[0].visual || full,
      title: !slots[0].visual ? "Choose the scene’s main visual first" : full ? "This scene has as many visuals as a scene can show"
        : `The scene keeps its visuals and shows the chart as well, as shot ${next}`,
      onclick: () => startJob("use_chart", { scene: i, shot: next }) }, "Add chart as extra shot") : null);
}

// ---------------------------------------------------------------- visual picker
async function openPicker(i, shot) {
  shot = shot || 1;
  if (S.dirty && !(await saveDraft())) return;   // scene numbers must match the saved script
  const s = S.draft.scenes[i];
  const slug = S.slug;
  let page = 1, sceneSeconds = null, closed = false, videoSize = null;
  // (TASK-146) Whether a result brings a file narrower than the video, where its source says how wide it is
  const narrower = c => Boolean(videoSize && c.wide && videoSize[0] / c.wide > 1.05);
  const q = h("input", { class: "grow", value: s.visual.query, maxlength: 100, placeholder: "Search words, e.g. molten lava" });
  // The sources, then My own: the pictures and clips you uploaded (never a scene's source)
  const src = h("select", {}, Object.entries(Object.assign({}, SOURCES, { mine: "My own" }))
    .map(([k, label]) => h("option", { value: k, selected: s.visual.source === k ? true : null }, label)));
  const grid = h("div", { class: "pgrid" });
  const status = h("div", { class: "muted small" });
  const more = h("button", { hidden: true, onclick: () => search(page + 1) }, "More results");
  const overlay = h("div", { class: "modal-back", onclick: e => { if (e.target === overlay) close(); } });
  const onKey = e => { if (e.key === "Escape") close(); };
  function close() { closed = true; overlay.remove(); document.removeEventListener("keydown", onKey); }

  // AI generation (source "AI-generated"): a prompt, then generated items appear in the grid to pick from
  const st = S.status.settings;
  const aiPrompt = h("textarea", { rows: 3, placeholder: "Describe the picture, e.g. a lava river flowing into the ocean at night" });
  const aiKind = h("select", {}, h("option", { value: "image" }, "Image"),
    st.AI_VISUALS === "images_and_video" ? h("option", { value: "video" }, "5-second video clip") : null);
  const aiCount = h("select", {}, [1, 2, 3, 4].map(n => h("option", { value: n, selected: n === 2 ? true : null }, `${n}`)));
  const aiCost = () => aiKind.value === "video" ? st.AI_VIDEO_COST : aiImagePrice() * Number(aiCount.value);
  // (TASK-097) While the box holds only the search words, Claude describes the picture from the narration before it
  // is made: ticked when the box is filled for you, unticked by typing your own words
  const canDescribe = Boolean(S.status.keys.anthropic) && st.CLAUDE_IMAGE_PROMPTS !== false;
  const describe = h("input", { type: "checkbox", "aria-label": "Claude describes the picture first" });
  const describeRow = h("label", { class: "row", hidden: true }, describe,
    h("span", { style: "margin:0" }, "Claude describes the picture first, from the narration (about 1¢): what is in it, how it is held or placed, and the light. Untick to send the words above as they are."));
  aiPrompt.addEventListener("input", () => { describe.checked = false; });
  const aiButton = h("button", { class: "primary", type: "button", onclick: async () => {
    const first = describe.checked && !describeRow.hidden;
    if (!first && !aiPrompt.value.trim()) { toast("Describe what the AI should make", true); return; }
    const what = aiKind.value === "video" ? "a 5-second video clip" : `${aiCount.value} image(s)`;
    if (!confirm((first ? `Claude first describes the picture for scene ${i + 1} from its narration (about 1¢). Then:\n\n` : "")
      + `Generate ${what} with fal.ai for about $${(aiCost() + 1e-9).toFixed(2)}?`)) return;
    try {
      const job = await api("POST", `/api/projects/${encodeURIComponent(slug)}/jobs`,
        { action: "generate_visual", scene: i, prompt: aiPrompt.value, kind: aiKind.value,
          count: aiKind.value === "video" ? 1 : Number(aiCount.value), ...(first ? { describe: true } : {}) });
      aiButton.disabled = true;
      status.replaceChildren(h("span", { class: "row" }, h("span", { class: "spinner" }),
        (first ? "Claude describes the picture, then it is generated… " : "Generating… ") + "(images take seconds, video clips minutes)"));
      follow(job, null, async j => {
        aiButton.disabled = false;
        if (first) {   // the saved script now has the description, so the page's copy and the box must too
          await loadProject(true);
          if (!closed) { aiPrompt.value = ""; search(1); }
        } else if (!closed && j.status === "done") search(1);
        else if (!closed) status.textContent = j.error || "";
      });
    } catch (e) { toast(e.message, true); }
  } }, "Generate");
  aiKind.addEventListener("change", () => { aiCount.disabled = aiKind.value === "video"; });
  // Claude writes (or rewrites) this scene's prompt from the narration, in the look of the video's other AI images
  const promptNote = h("span", { class: "muted small" });
  const writeButton = h("button", { class: "small", type: "button", hidden: !S.status.keys.anthropic, onclick: async () => {
    try {
      const body = { action: "write_prompt", scene: i };
      const est = await api("POST", `/api/projects/${encodeURIComponent(slug)}/estimate`, body);
      if (!confirm(`Claude writes the image prompt for scene ${i + 1} from the narration.\n\nThis uses:\n${est.text}`)) return;
      const job = await api("POST", `/api/projects/${encodeURIComponent(slug)}/jobs`, body);
      writeButton.disabled = true;
      promptNote.replaceChildren(h("span", { class: "row" }, h("span", { class: "spinner" }), "Claude is writing the prompt…"));
      follow(job, null, async j => {
        writeButton.disabled = false;
        if (j.status !== "done") { promptNote.textContent = j.error || ""; return; }
        await loadProject(true);   // the saved script now has the prompt, so the page's copy must too
        if (!closed) { aiPrompt.value = ""; search(1); }
      });
    } catch (e) { toast(e.message, true); }
  } }, "Write with Claude");
  const aiOn = st.AI_VISUALS !== "off" && S.status.keys.fal;
  const aiBox = h("div", { class: "stack", hidden: true },
    aiOn ? h("div", { class: "stack" },
      h("label", {}, h("span", {}, "What should the AI make? (Everything generated is kept in this video's ai folder, so you can pick it again later.)"), aiPrompt),
      h("div", { class: "row" }, writeButton, promptNote),
      describeRow,
      h("div", { class: "row" }, aiKind, h("label", { class: "row" }, h("span", { class: "muted small", style: "margin:0" }, "How many"), aiCount), aiButton,
        h("span", { class: "muted small" }, "AI visuals are disclosed to YouTube automatically when the video is uploaded.")))
      : h("div", { class: "callout warn panel" }, S.status.keys.fal ? "AI visuals are switched off. Turn them on in Settings." : "Add FAL_KEY (from fal.ai) to .env and turn AI visuals on in Settings to generate images here."));
  // Which AI visuals or files of your own to list: this video's, or also your other videos' (copied in when used, free).
  // Your own files start with all your videos: they are most often wanted again in another video.
  const scope = h("select", {}, h("option", { value: "" }, "This video's"), h("option", { value: "all" }, "All my videos"));
  const scopes = { ai: "", mine: "all" };
  scope.addEventListener("change", () => { scopes[src.value] = scope.value; search(1); });
  const mineBox = h("p", { class: "muted small", hidden: true },
    "Pictures and clips you upload for scenes (Upload file) are kept here to use again; one from another video is copied into this one when you use it.",
    st.KEEP_UPLOADS ? null : h("span", { class: "warn-text" }, " Keeping uploads is switched off in Settings → Visual sources, so new uploads are not added."));
  // The box holds search words, or for My own a filter by name; each keeps its own text
  const texts = { search: s.visual.query, mine: "" };
  let qMode = "search";
  const submit = h("button", { type: "submit" }, "Search");
  const showAi = () => {
    const mode = src.value === "mine" ? "mine" : "search";
    if (mode !== qMode) { texts[qMode] = q.value; q.value = texts[mode]; qMode = mode; }
    q.placeholder = mode === "mine" ? "Filter by name or credit (empty = all)" : "Search words, e.g. molten lava";
    aiBox.hidden = src.value !== "ai"; q.hidden = src.value === "ai"; mineBox.hidden = src.value !== "mine";
    scope.hidden = !(src.value in scopes);
    if (src.value in scopes) scope.value = scopes[src.value];
    scope.title = src.value === "mine" ? "Files you uploaded for your other videos can be used here too: they are copied into this video"
      : "AI visuals made for your other videos can be used here too, at no cost: they are copied into this video";
    submit.textContent = src.value === "ai" ? "Refresh" : src.value === "mine" ? "Filter" : "Search";
  };
  src.addEventListener("change", () => { showAi(); search(1); });

  const claudeNote = h("div", { class: "small" });
  const cards = new Map();   // result id -> card element
  let lastIds = [];
  async function askClaude() {
    if (!lastIds.length) return;
    claudeNote.replaceChildren(h("span", { class: "row muted" }, h("span", { class: "spinner" }), "Claude is looking at the previews…"));
    try {
      const r = await api("POST", `/api/projects/${encodeURIComponent(slug)}/scenes/${i}/rank`, { ids: lastIds, query: q.value });
      if (closed) return;
      const ranked = r.order.map(id => cards.get(id)).filter(Boolean);
      cards.forEach(el => { el.classList.add("dim"); el.querySelectorAll(".rankchip").forEach(x => x.remove()); });
      ranked.forEach((el, k) => {
        el.classList.remove("dim");
        el.querySelector(".pinfo").prepend(chip(k === 0 ? "Claude's pick" : `Claude #${k + 1}`, k === 0 ? "accent rankchip" : "rankchip"));
      });
      grid.prepend(...ranked);
      claudeNote.replaceChildren(h("span", { class: "muted" }, ranked.length ? `Claude: ${r.reason}` : `Claude found none of these suitable: ${r.reason}`));
    } catch (e) { if (!closed) claudeNote.replaceChildren(h("span", { class: "warn-text" }, e.message)); }
  }
  async function search(p) {
    status.replaceChildren(h("span", { class: "row" }, h("span", { class: "spinner" }), "Searching…"));
    more.hidden = true;
    try {
      const r = await api("GET", `/api/projects/${encodeURIComponent(slug)}/scenes/${i}/candidates?` +
        new URLSearchParams(Object.assign({ q: q.value, source: src.value, page: p },
          src.value in scopes && scope.value ? { scope: scope.value } : {})));
      if (closed) return;
      page = p; sceneSeconds = r.scene_seconds; videoSize = r.video_size || null;
      if (p === 1) { grid.replaceChildren(); cards.clear(); claudeNote.replaceChildren(); }
      r.results.forEach(c => { const el = card(c); cards.set(c.id, el); grid.append(el); });
      lastIds = r.results.map(c => c.id).slice(0, 12);
      const shown = grid.children.length;
      // (TASK-146) results that bring a file narrower than the video: said here and on each. An AI picture kept at
      // the model's usual size and a file of your own are said the same way (TASK-150).
      const narrow = r.results.filter(narrower).length;
      const narrowNote = !narrow ? "" : `${narrow === r.results.length ? (narrow === 1 ? "This one is" : "All of these are") : `${narrow} of these ${narrow === 1 ? "is" : "are"}`} narrower than the video (${videoSize[0]} pixels wide) and would be scaled up, which looks softer. ${narrow === 1 ? "It is" : "Each is"} marked with its width.`;
      const narrowLine = narrowNote ? [h("div", { class: "warn-text" }, narrowNote)] : [];
      if (src.value === "ai") {
        const filled = !aiPrompt.value;
        if (filled) aiPrompt.value = r.ai_prompt || "";
        describeRow.hidden = !canDescribe || r.ai_prompt_written;
        if (filled) describe.checked = !describeRow.hidden;
        writeButton.textContent = r.ai_prompt_written ? "Rewrite with Claude" : "Write with Claude";
        promptNote.textContent = r.ai_prompt_written ? "Written by Claude from the narration; edit it here before generating if you like."
          : canDescribe ? "These are only the search words: a picture made from them alone often misses what the narration says."
          : S.status.keys.anthropic ? "From the search words. Claude can write a fuller description from the narration." : "";
        const mine = r.results.filter(c => !c.project).length;
        status.replaceChildren(!shown ? (scope.value ? "Nothing generated for any of your videos yet." : "Nothing generated for this video yet.")
          : `${mine} generated for this video` + (scope.value ? `, ${shown - mine} for your other videos (free to use here)` : " so far")
            + `. Click one to use it for scene ${i + 1}.`, ...narrowLine);
        more.hidden = true;
        return;
      }
      if (src.value === "mine") {
        const own = r.results.filter(c => !c.project).length, filter = r.query;
        status.replaceChildren(!shown
          ? (filter ? `None of your files match “${filter}”.`
            : scope.value ? "Nothing uploaded for any of your videos yet: a file you upload for a scene appears here."
            : "Nothing uploaded for this video yet. Choose All my videos to see your other videos' files.")
          : `${own} uploaded for this video` + (scope.value ? `, ${shown - own} for your other videos (copied in when used)` : "")
            + (filter ? `, matching “${filter}”` : "") + `. Click one to use it for scene ${i + 1}.`, ...narrowLine);
        more.hidden = true;
        return;
      }
      const notes = [];
      if ((src.value === "stock_video" || src.value === "stock_photo") && !r.stock_providers.length) notes.push("No stock footage key is set, so stock searches only use the free archives (see the README).");
      if (src.value === "cartoon" && !r.providers.includes("Pixabay")) notes.push(r.providers.length
        ? "Animated clips come from Pixabay: add PIXABAY_API_KEY (free, pixabay.com/api/docs) to .env and switch Pixabay on in Settings → Visual sources. Until then only Openverse's illustrations are searched."
        : "No source for cartoons is on: switch on Pixabay (with PIXABAY_API_KEY) or Openverse in Settings → Visual sources.");
      if (narrowNote) notes.push(narrowNote);
      notes.push(...r.errors);
      const pickMode = (S.status && S.status.settings.AUTO_PICK) || "off";
      // (what is not there is left out: the page's own replaceChildren writes a missing part as the word "null")
      status.replaceChildren(...[
        shown ? `${shown} result(s). Click one to use it for scene ${i + 1}.` : "Nothing found. Try other or fewer words.",
        sceneSeconds ? ` The scene lasts ${Math.round(sceneSeconds)} s; shorter clips loop.` : "",
        r.results.length && pickMode === "off" ? h("button", { class: "small", style: "margin-left:.5rem", onclick: askClaude }, "Ask Claude to pick") : null,
        ...notes.map(n => h("div", { class: "warn-text" }, n))].filter(Boolean));
      more.hidden = r.results.length === 0;
      if (r.results.length && pickMode !== "off" && p === 1) askClaude();
    } catch (e) { if (!closed) status.replaceChildren(h("span", { class: "warn-text" }, e.message)); }
  }

  function card(c) {
    const media = h("div", { class: "pmedia" }, c.thumb ? h("img", { src: c.thumb, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : "No preview");
    if (c.kind === "video" && c.preview) {
      let vid = null;
      media.addEventListener("mouseenter", () => {
        vid = h("video", { src: c.preview, muted: true, autoplay: true, loop: true, playsinline: true });
        vid.muted = true;
        media.append(vid);
      });
      media.addEventListener("mouseleave", () => { if (vid) { vid.remove(); vid = null; } });
    }
    const short = c.kind === "video" && sceneSeconds && c.duration && c.duration < sceneSeconds;
    const el = h("button", { class: "pcard" + (c.current ? " current" : ""), title: c.credit, onclick: () => pick(c) },
      media,
      h("div", { class: "pinfo" },
        chip(c.provider),
        c.kind === "video" ? chip(c.duration ? `${c.duration} s${short ? " · loops" : ""}` : "video", short ? "warn" : "") : chip(c.source === "cartoon" ? "drawing" : "photo"),
        narrower(c) ? h("span", { class: "chip warn", title: `The video is ${videoSize[0]} pixels wide: this would be scaled up, which looks softer.` }, `${c.wide} px wide`) : null,
        c.current ? chip("current", "ok") : null,
        c.project ? chip(`from “${c.project}”`, "accent") : null,
        c.used_in ? chip(`in scene ${c.used_in}`, "warn") : null,
        c.rejected && !c.current ? chip("skipped before") : null),
      h("div", { class: "pcredit muted small" }, c.title || c.credit));
    // One of this video's own files can be taken out of My own (the scenes that show it keep their copy)
    if (src.value === "mine" && !c.project) return h("div", { class: "pwrap" }, el,
      h("button", { class: "small", type: "button", title: "Take it out of My own (scenes that show it keep their copy)", onclick: () => removeMine(c) }, "Remove"));
    // One of this video's AI images can be animated into a 5-second clip (image-to-video)
    if (src.value !== "ai" || c.kind !== "image" || st.AI_VISUALS !== "images_and_video") return el;
    return h("div", { class: "pwrap" }, el,
      h("button", { class: "small", type: "button", title: "Make a 5-second clip that starts from this image", onclick: () => animate(c) }, "Animate…"));
  }

  async function animate(c) {
    const how = await chooseMotion("Animate this AI image", (s.visual || {}).motion,
      "The clip is kept with this video's AI visuals, to pick like the others.");
    if (how === null) return;
    try {
      const job = await api("POST", `/api/projects/${encodeURIComponent(slug)}/jobs`,
        { action: "generate_visual", scene: i, kind: "video", source: c.id, prompt: how.motion,
          ...("check" in how ? { check: how.check } : {}) });
      status.replaceChildren(h("span", { class: "row" }, h("span", { class: "spinner" }), "Animating… (this takes a few minutes; the clip appears here when it is ready)"));
      follow(job, null, async j => {
        if (j.status === "done") { if (!closed) search(1); return; }
        if (how.check) {   // Claude may have put the picture that would work in the scene's prompt: show it in the box
          await loadProject(true);
          if (!closed) { aiPrompt.value = ""; await search(1); }
        }
        if (!closed) status.textContent = j.error || "";
      });
    } catch (e) { toast(e.message, true); }
  }

  async function removeMine(c) {
    if (!confirm(`Remove “${c.title}” from this video's My own? Scenes that show it keep their copy.`)) return;
    try {
      await api("DELETE", `/api/projects/${encodeURIComponent(slug)}/mine/${encodeURIComponent(c.id)}`);
      if (!closed) search(1);
    } catch (e) { toast(e.message, true); }
  }

  function pick(c) {
    if (c.current && shot === 1) { toast("That is already this scene's visual"); return; }
    if (c.used_in && !confirm(`Scene ${c.used_in} already uses this. Use it for scene ${i + 1} too?`)) return;
    close();   // (a filter of My own is not a search: the scene's search words stay)
    startJob("pick_visual", { scene: i, candidate: c.id, query: src.value === "mine" ? "" : q.value.trim(), shot });
  }

  const heading = shot > 1 ? `Choose shot ${shot} for scene ${i + 1}` : `Choose a visual for scene ${i + 1}`;
  overlay.append(h("div", { class: "modal panel", role: "dialog", "aria-label": heading },
    h("div", { class: "row between" }, h("h2", { style: "margin:0" }, heading),
      h("button", { class: "small", onclick: close }, "Close")),
    h("div", { class: "narr muted small" }, s.narration),
    h("form", { class: "row", onsubmit: e => { e.preventDefault(); search(1); } },
      src, scope, q, submit),
    aiBox, mineBox, status, claudeNote, grid, h("div", { class: "row", style: "justify-content:center" }, more)));
  document.body.append(overlay);
  document.addEventListener("keydown", onKey);
  showAi();
  (src.value === "ai" ? aiOn ? aiPrompt : src : q).focus();
  search(1);
}

// ---------------------------------------------------------------- voices
const VOICE_FROM = { video: "this video's", kids: "the children's narrator in Settings", channel: "the channel's", settings: "the default in .env", character: "this character's" };

const voiceProvider = id => (id || "").includes(":") ? id.split(":")[0] : "elevenlabs";
const providerName = p => Object.fromEntries((S.status && S.status.voice_providers) || [])[p] || p;
// A voice as the Video tab and Settings show it: its name (else its ID), and its provider unless it is ElevenLabs
function voiceLabel(v) {
  if (!v || !v.id) return "";
  const p = voiceProvider(v.id);
  return (v.name || v.id.replace(/^[a-z]+:/, "")) + (p === "elevenlabs" ? "" : ` · ${providerName(p)}`);
}

// Choose a voice: a provider's voices (ElevenLabs', MiniMax's, Kokoro's), each with a sample to play, a filter, or an
// ID pasted. A MiniMax or Kokoro sample is made through fal.ai the first time (paid, less than a cent: asked first;
// free and unasked while Kokoro is read on this computer), then kept. onPick({ id, name }); with `fallback` (a button's text) the choice can also be cleared (id "").
function openVoicePicker({ heading, current, fallback, onPick }) {
  const overlay = h("div", { class: "modal-back", onclick: e => { if (e.target === overlay) close(); } });
  const onKey = e => { if (e.key === "Escape") close(); };
  let player = null, voices = [], info = {};
  function close() { if (player) player.pause(); overlay.remove(); document.removeEventListener("keydown", onKey); }
  const providers = S.status.voice_providers || [["elevenlabs", "ElevenLabs"]];
  let provider = current && current.id ? voiceProvider(current.id) : providers[0][0];
  const tabs = h("div", { class: "seg", "aria-label": "Voice provider" });
  const note = h("p", { class: "muted small voice-note", style: "margin:0" });
  const problem = h("p", { class: "small warn-text", style: "margin:0" });
  const list = h("div", { class: "voice-list" });
  const status = h("p", { class: "muted small voice-count", style: "margin:0" });
  const filter = h("input", { class: "grow", placeholder: "Filter by name, accent, age…", oninput: () => draw() });
  const pasted = h("input", { maxlength: 80, style: "width:16rem" });
  const pick = (id, name) => { close(); onPick({ id, name }); };
  const nowName = h("strong", {}, current ? voiceLabel(current) : "");
  const play = url => {
    if (player) player.pause();
    player = new Audio(url);
    player.play().catch(e => toast(`The sample could not play (${e.message})`, true));
  };
  const makeSample = async (v, btn) => {
    const usd = info.sample_usd || 0;
    if (!info.local && !confirm(`Make a sample of ${v.name}? fal.ai reads one sentence in it, for ${usd < 0.01 ? "less than a cent" : `about $${usd.toFixed(2)}`}. The sample is kept, so it plays for free after this.`)) return;
    btn.disabled = true;
    btn.textContent = "Making…";
    try {
      const r = await api("POST", "/api/voices/sample", { voice: v.id });
      v.preview = r.preview;
      play(r.preview);
      draw();
    } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = "▶ Sample…"; }
  };
  const draw = () => {
    const q = filter.value.trim().toLowerCase();
    const shown = voices.filter(v => !q || `${v.name} ${v.about} ${v.group}`.toLowerCase().includes(q));
    list.replaceChildren(...shown.map(v => {
      const now = !!current && current.id === v.id;
      return h("div", { class: "voice-row" + (now ? " current" : "") },
        h("div", { class: "grow" }, h("strong", {}, v.name), v.about || v.group ? h("div", { class: "muted small" }, v.about || v.group) : null),
        v.preview ? h("button", { class: "small", title: `Play a sample of ${v.name}`, onclick: () => play(v.preview) }, "▶ Sample")
          : v.sample ? h("button", { class: "small", title: info.local ? "Make a sample on this computer (free)" : "Make a sample through fal.ai (paid, less than a cent; asked first)", onclick: e => makeSample(v, e.currentTarget) }, "▶ Sample…")
          : null,
        now ? chip("current", "ok") : h("button", { class: "small primary", onclick: () => pick(v.id, v.name) }, "Use"));
    }));
    status.textContent = voices.length ? (q ? `${shown.length} of ${voices.length} voices` : `${voices.length} voices`) : "";
  };
  const load = () => {
    tabs.replaceChildren(...providers.map(([k, name]) => h("button", { type: "button", class: k === provider ? "active" : "", "aria-pressed": String(k === provider),
      onclick: () => { if (k !== provider) { provider = k; load(); } } }, name)));
    pasted.placeholder = provider === "elevenlabs" ? "…or paste a voice ID" : `…or paste a ${providerName(provider).replace(/ \(.*\)$/, "")} voice ID`;
    voices = [];
    info = {};
    note.textContent = problem.textContent = status.textContent = "";
    list.replaceChildren(h("span", { class: "row muted small" }, h("span", { class: "spinner" }), "Loading the voices…"));
    const want = provider;
    api("GET", `/api/voices?provider=${encodeURIComponent(want)}`).catch(e => ({ voices: [], error: e.message })).then(r => {
      if (want !== provider || !overlay.isConnected) return;   // (another provider was chosen meanwhile)
      info = r;
      voices = r.voices || [];
      note.textContent = r.note || "";
      problem.textContent = r.error || "";
      const known = current && !current.name && voices.find(v => v.id === current.id);
      if (known) nowName.textContent = voiceLabel(known);   // (a voice known only by its ID, e.g. the default in .env)
      if (!voices.length) { list.replaceChildren(); status.textContent = r.error ? "" : "No voices found."; }
      else draw();
    });
  };
  overlay.append(h("div", { class: "modal panel", role: "dialog", "aria-label": heading, style: "max-width:760px" },
    h("div", { class: "row between" }, h("h2", { style: "margin:0" }, heading), h("button", { class: "small", onclick: close }, "Close")),
    current && current.id ? h("p", { class: "small", style: "margin:0" }, "Now: ", nowName,
      current.from ? h("span", { class: "muted" }, ` (${VOICE_FROM[current.from] || current.from})`) : null) : null,
    providers.length > 1 ? tabs : null, note, problem,
    h("div", { class: "row" }, filter),
    status, list,
    h("div", { class: "row" }, pasted,
      h("button", { class: "small", onclick: () => { const v = pasted.value.trim(); if (v) pick(provider === "elevenlabs" ? v : `${provider}:${v}`, ""); } }, "Use this ID"),
      h("span", { class: "grow" }),
      fallback ? h("button", { class: "small", onclick: () => pick("", "") }, fallback) : null)));
  document.body.append(overlay);
  document.addEventListener("keydown", onKey);
  filter.focus();
  load();
}

// Where Kokoro's voices are read (TASK-099): through fal.ai, or on this computer with the kokoro-onnx package. The
// box under the choice says what is installed, gives the commands for what is missing and reads a test sentence.
function kokoroLocalFields(v, vals) {
  const box = h("div", { class: "stack", id: "kokoro-local", style: "gap:.4rem" },
    h("p", { class: "muted small", style: "margin:0" }, "Checking this computer…"));
  const player = h("div", { class: "row" });
  const check = async () => {
    let s;
    try { s = await api("GET", "/api/voices/kokoro-local"); }
    catch (e) { box.replaceChildren(h("p", { class: "small", style: "margin:0" }, e.message)); return; }
    const again = h("button", { type: "button", class: "small", onclick: check }, "Check again");
    const test = h("button", { type: "button", class: "small", onclick: async e => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Reading…";
      try {
        const r = await api("POST", "/api/voices/kokoro-local/test", {});
        player.replaceChildren(h("audio", { controls: true, autoplay: true, src: r.preview }),
          h("span", { class: "muted small" }, `${r.seconds.toFixed(1)} s of sound, read in ${r.took.toFixed(1)} s`));
      } catch (err) { toast(err.message, true); }
      btn.disabled = false;
      btn.textContent = "Read a test sentence";
    } }, "Read a test sentence");
    box.replaceChildren(...(s.ready
      ? [h("p", { class: "small", style: "margin:0" }, chip("Installed", "ok"), ` Kokoro can read on this computer: ${s.model} in ${s.folder}.`),
        h("div", { class: "row" }, test, again), player]
      : [h("p", { class: "small", style: "margin:0" }, chip("Not installed", "warn"),
          ` To read Kokoro's voices on this computer, ${s.missing.join(", ")} ${s.missing.length === 1 ? "is" : "are"} still needed. Run these in a terminal, then check again:`),
        h("pre", { style: "margin:0" }, s.steps.join("\n")),
        h("div", { class: "row" }, again)]));
  };
  check();
  return {
    fields: [
      h("label", {}, h("span", {}, "Where Kokoro's voices are read (this computer needs the one-time install below)"),
        h("select", { id: "kokoro-engine", onchange: e => { vals.KOKORO_ENGINE = e.target.value; } },
          [["fal", "fal.ai (paid)"], ["local", "This computer (free)"]]
            .map(([k, label]) => h("option", { value: k, selected: v.KOKORO_ENGINE === k ? true : null }, label)))),
      h("label", {}, h("span", {}, "Folder of Kokoro's model files (in the MyVideoGen folder)"),
        h("input", { id: "kokoro-folder", value: v.KOKORO_LOCAL_DIR || "", maxlength: 120, style: "width:100%", oninput: e => { vals.KOKORO_LOCAL_DIR = e.target.value; } }))],
    box };
}

// Settings' voices for children's videos and cartoon characters (TASK-081): the children's narrator (KIDS_VOICE),
// read at its own speed, and the voices a character is given when it first speaks (CHARACTER_VOICES), each one that
// the narrator and the video's other characters do not use. Kept in vals, saved with the other settings.
function kidsVoiceFields(v, vals, num) {
  const names = {};
  const label = id => voiceLabel({ id, name: names[id] || id.replace(/^[a-z]+:/, "").replace(/_/g, " ") });
  vals.CHARACTER_VOICES = (v.CHARACTER_VOICES || []).slice();
  const kidsNow = h("strong", { class: "kids-voice-now" });
  const clearKids = h("button", { type: "button", class: "small", onclick: () => { vals.KIDS_VOICE = ""; drawKids(); } }, "No children's narrator");
  const drawKids = () => {
    kidsNow.textContent = vals.KIDS_VOICE ? label(vals.KIDS_VOICE) : "None: a children's video speaks in its channel's voice";
    clearKids.hidden = !vals.KIDS_VOICE;
  };
  const chips = h("div", { class: "row voice-chips", "aria-label": "Character voices" });
  const drawChips = () => chips.replaceChildren(...[   // (null would show as text: replaceChildren keeps it)
    ...vals.CHARACTER_VOICES.map((id, i) => h("span", { class: "chip voice-chip" }, label(id),
      h("button", { type: "button", class: "chip-x", title: `Take ${label(id)} off the list`, "aria-label": `Remove ${label(id)}`,
        onclick: () => { vals.CHARACTER_VOICES = vals.CHARACTER_VOICES.filter((_, index) => index !== i); drawChips(); } }, "×"))),
    vals.CHARACTER_VOICES.length ? null : h("span", { class: "muted small" }, "None: a character without a voice of its own speaks in the narrator's."),
    vals.CHARACTER_VOICES.length >= 30 ? null : h("button", { type: "button", class: "small", onclick: () => openVoicePicker({
      heading: "Add a character voice", current: null,
      onPick: ({ id, name }) => { if (!id) return; names[id] = name; if (!vals.CHARACTER_VOICES.includes(id)) vals.CHARACTER_VOICES = [...vals.CHARACTER_VOICES, id]; drawChips(); } }) }, "Add a voice…")].filter(Boolean));
  drawKids();
  drawChips();
  return [
    h("h3", { style: "margin:.5rem 0 0" }, "For children and characters"),
    h("div", { class: "field-grid" },
      h("div", { class: "stack", style: "gap:.25rem" }, h("span", {}, "Children's narrator: reads every video for ages 4-7 and 8-12, unless the video has a voice of its own, or its children's channel has one"),
        h("div", { class: "row" }, kidsNow,
          h("button", { type: "button", class: "small", onclick: () => openVoicePicker({
            heading: "Children's narrator", current: vals.KIDS_VOICE ? { id: vals.KIDS_VOICE, name: names[vals.KIDS_VOICE] || "" } : null,
            fallback: "No children's narrator", onPick: ({ id, name }) => { names[id] = name; vals.KIDS_VOICE = id; drawKids(); } }) }, "Choose…"),
          clearKids)),
      h("label", {}, h("span", {}, "Speed for children's videos (0.7-1.2; a little slower than the usual pace is easier to follow)"), num("KIDS_VOICE_SPEED", 0.7, 1.2, 0.05))),
    h("div", { class: "stack", style: "gap:.25rem" },
      h("span", {}, "Character voices: a cartoon character without a voice of its own is given the first of these that the narrator and the video's other characters do not use. Choose one character's voice in the Editor's Inspector (Voice)."),
      chips),
    h("p", { class: "muted small", style: "margin:0" }, "MiniMax and Kokoro voices need FAL_KEY (Kokoro read on this computer needs no key), ElevenLabs' need ELEVENLABS_API_KEY: a voice whose key is missing is skipped."),
  ];
}

// The Video tab's voice: the one the narration is made in, and Change… (scenes in another voice are narrated again)
function voiceCell(p) {
  const v = p.voice || {}, ch = p.channel_voice || {};
  return h("span", { class: "row", style: "gap:.5rem" },
    h("span", {}, v.id ? voiceLabel(v) : "None chosen", v.id ? h("span", { class: "muted small" }, ` · ${VOICE_FROM[v.from] || ""}`) : null),
    h("button", { class: "small", disabled: active(p.job), onclick: () => openVoicePicker({
      heading: "Voice for this video", current: v,
      fallback: v.from === "video" ? `Use the channel's voice${ch.id ? ` (${voiceLabel(ch)})` : ""}` : null,
      onPick: async ({ id, name }) => {
        try {
          const before = p.voice_todo.length;
          S.project = await api("PUT", `/api/projects/${encodeURIComponent(p.slug)}/voice`, { voice: id, name });
          renderProject();
          const n = S.project.voice_todo.length, now = S.project.voice;
          toast(`Voice: ${voiceLabel(now) || "none"}.` + (n > before ? ` ${n} scene${n === 1 ? "" : "s"} will be narrated again in it at the next voiceover or build, which shows the cost first.` : ""));
        } catch (e) { toast(e.message, true); }
      } }) }, "Change…"));
}

// ---------------------------------------------------------------- video tab
function videoTab(p) {
  if (!p.script) return h("p", { class: "muted" }, "Prepare a script to begin.");
  const st = S.status;
  const running = active(p.job);
  const renderSetup = setupText(p, "render");
  const ffmpegMissing = !!renderSetup;
  const voiceText = p.voice_todo.length ? `${p.voice_todo.length} scenes need narration` : "Up to date";
  const upload = uploadPanel(p, st, "video");
  return h("div", {},
    p.final_url ? h("div", { class: "video-review" }, previewPanel(p), thumbnailPanel(p)) : null,
    p.final_url ? upload : null,
    h("section", { class: "panel stack" },
      h("h2", {}, "Render and sound"),
      h("table", { class: "kv" },
        h("tr", {}, h("td", {}, "Voice"), h("td", {}, voiceCell(p))),
        h("tr", {}, h("td", {}, "Voiceover"), h("td", {}, voiceText)),
        h("tr", {}, h("td", {}, "Visuals"), h("td", {}, `${p.visuals_ready} of ${p.scenes} scenes`)),
        h("tr", {}, h("td", {}, "Music"), h("td", {}, musicPicker(p))),
        h("tr", {}, h("td", {}, "Sound"), h("td", {}, `Voice tone ${st.settings.VOICE_TONE || "soft"} · `,
          `Music level ${Math.round((st.settings.MUSIC_VOLUME || 0) * 100)}% · `,
          h("a", { href: "#/settings" }, "Sound settings")))),
      p.step !== "render" && renderSetup ? setupNote(renderSetup) : null,
      h("div", { class: "row" },
        p.step !== "render" ? h("button", { class: p.final_url ? "" : "primary",
          disabled: running || ffmpegMissing || p.voice_todo.length > 0, onclick: () => startJob("render") },
          p.final_url ? "Render again" : "Render video") : null,
        h("button", { disabled: running || ffmpegMissing || p.voice_todo.length === p.scenes,
          onclick: () => startJob("preview", { seconds: 45 }) }, "Preview sound (45 s)"),
        p.preview_url ? media("audio", { controls: true, src: p.preview_url, preload: "none" }) : null)),
    chaptersPanel(p),
    p.final_url ? null : thumbnailPanel(p),
    p.final_url ? null : upload,
    languagesPanel(p),
    exportsPanel(p));
}

// The Editor's exports (each a snapshot that later edits never change), with their downloads
function exportsPanel(p) {
  if (!p.editor || !p.editor.exists) return null;
  const box = h("section", { class: "panel stack", "aria-labelledby": "exports-heading" },
    h("h2", { id: "exports-heading" }, "Editor exports"), h("p", { class: "muted" }, "Loading…"));
  api("GET", `/api/projects/${encodeURIComponent(p.slug)}/editor/exports`).then(list => {
    box.replaceChildren(h("h2", { id: "exports-heading" }, "Editor exports"),
      list.length ? h("div", { class: "stack" }, list.map(e => h("div", { class: "row between" },
        h("div", {},
          h("strong", {}, e.name), ` · ${e.layout}${e.size && e.size !== "1080p" && e.width ? ` · ${e.width}×${e.height}` : ""}${e.codec === "hevc" ? " · H.265" : ""} · ${e.seconds} s · ${e.captions ? "captions burned in" : "no captions"} · `,
          e.status === "done" ? chip("ready", "ok") : e.status === "failed" ? chip("failed", "bad") : chip(e.status, "warn"),
          e.in_library ? chip("in library", "ok") : null,
          e.publish && e.publish.status === "uploaded" ? h("a", { class: "chip ok", href: e.publish.url, target: "_blank", rel: "noopener" }, "on YouTube")
            : e.publish && (e.publish.status === "unknown" || e.publish.status === "uploading") ? chip("upload unsettled", "warn")
            : e.publish && e.publish.status === "failed" ? chip("upload failed", "bad") : null,
          e.instagram && e.instagram.status === "posted" ? (e.instagram.url ? h("a", { class: "chip ok", href: e.instagram.url, target: "_blank", rel: "noopener" }, "on Instagram") : chip("on Instagram", "ok"))
            : e.instagram && ["unknown", "uploading", "processing"].includes(e.instagram.status) ? chip("post unsettled", "warn")
            : e.instagram && e.instagram.status === "failed" ? chip("post failed", "bad") : null,
          e.error ? h("div", { class: "muted small" }, e.error) : null),
        e.status === "done" ? h("div", { class: "row" },
          h("a", { class: "btn small", href: e.video_url, target: "_blank", rel: "noopener" }, "Play"),
          h("a", { class: "btn small", href: e.video_url, download: `${p.slug}-${e.id}.mp4` }, "Download MP4"),
          e.srt_url ? h("a", { class: "btn small", href: e.srt_url, download: `${p.slug}-${e.id}.srt` }, "Captions") : null) : null)))
        : h("p", { class: "muted" }, "No exports yet. Export from the Editor tab."),
      h("p", { class: "muted small" }, "An export is a snapshot of the edit as it was; later edits do not change it."));
  }).catch(e => box.replaceChildren(h("h2", { id: "exports-heading" }, "Editor exports"), h("p", { class: "muted" }, e.message)));
  return box;
}

function previewPanel(p) {
  const assets = p.scene_info.flatMap(({ asset }) => asset ? [asset, ...(asset.shots || [])].filter(Boolean) : []);
  const credits = [...new Set(assets.map(a => a.credit).filter(Boolean))];
  return h("section", { class: "panel stack video-preview" },
    h("div", { class: "row between" }, h("h2", {}, "Video preview"),
      p.video === "outdated" ? chip("Previous render", "warn") : chip("Ready", "ok")),
    p.video === "outdated" ? changesNote("This render does not include:", p.video_changes) : null,
    media("video", { class: "player", controls: true, playsinline: true, preload: "metadata", src: p.final_url }),
    h("div", { class: "row" },
      h("a", { class: "btn small", href: p.final_url, download: `${p.slug}.mp4` }, "Download MP4"),
      p.captions_url ? h("a", { class: "btn small", href: p.captions_url, download: `${p.slug}.srt` }, "Download captions") : null),
    credits.length ? h("details", { class: "small" }, h("summary", {}, "Credits for selected visuals"),
      h("ul", {}, credits.map(credit => h("li", {}, credit)))) : null);
}

// What changed since a render or thumbnail was made (from the server), as a short list
function changesNote(lead, changes) {
  if (!changes || !changes.length) return null;
  return h("div", { class: "small warn-text" }, lead, h("ul", { class: "changes" }, changes.map(c => h("li", {}, c))));
}

function clock(sec) {
  const s = Math.floor(sec);
  return s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s % 3600 / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`
    : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function chaptersPanel(p) {
  const d = S.draft;
  if (!d) return null;
  const secs = (p.short && p.short.scene_seconds) || [];
  const starts = secs.map((_, i) => secs.slice(0, i).reduce((a, b) => a + b, 0));
  const list = d._chapters || (d._chapters = []);
  const sorted = () => list.sort((a, b) => d.scenes.indexOf(a.s) - d.scenes.indexOf(b.s));
  sorted();
  const sceneLabel = k => `${clock(starts[k] || 0)} · scene ${k + 1}: ${d.scenes[k].narration.slice(0, 50)}…`;
  const rows = list.map((c, k) => h("div", { class: "queue-item" },
    h("select", { onchange: e => { c.s = d.scenes[Number(e.target.value)]; markDirty(); renderProject(); } },
      d.scenes.map((s, j) => h("option", { value: j, selected: s === c.s ? true : null }, sceneLabel(j)))),
    h("input", { class: "grow", value: c.title, maxlength: 60, placeholder: "Chapter title", oninput: e => { c.title = e.target.value; markDirty(); } }),
    h("button", { class: "small danger", title: "Remove chapter", onclick: () => { list.splice(k, 1); markDirty(); renderProject(); } }, "✕")));
  const lines = p.chapter_lines || [];
  return h("div", { class: "panel stack" },
    h("div", { class: "row between" }, h("h2", { style: "margin:0" }, "Chapters"),
      h("div", { class: "row" },
        h("button", { class: "small", onclick: () => startJob("chapters", null,
          list.length ? "Replace these chapters with Claude's suggestions?" : null) }, list.length ? "Suggest again" : "Suggest chapters"),
        h("button", { class: "small", onclick: () => {
          const used = new Set(list.map(c => c.s));
          const free = d.scenes.find(s => !used.has(s));
          if (!free) { toast("Every scene already starts a chapter"); return; }
          list.push({ s: free, title: "" }); markDirty(); renderProject();
        } }, "Add chapter"))),
    list.length ? h("div", {}, rows) : h("p", { class: "muted small" }, "No chapters yet. Claude suggests them when the video renders (Settings), or click “Suggest chapters”."),
    h("p", { class: "muted small" }, lines.length
      ? `On upload, the description gets: ${lines.join(" · ")}`
      : "YouTube needs at least 3 chapters, the first at 0:00, each at least 10 seconds long; until then none are added to the description."));
}

function languagesPanel(p) {
  const langs = S.status.languages || {};
  const tr = p.translations || { languages: [], files: {}, uploaded: {} };
  const others = Object.entries(langs).filter(([k]) => k !== p.language);
  const pick = h("select", {}, others.map(([k, name]) => h("option", { value: k }, name)));
  const voiced = p.voice_todo.length === 0;
  return h("div", { class: "panel stack" }, h("h2", {}, "Other languages"),
    p.translation_of ? h("p", { class: "small" }, "This is the ", langs[p.language] || p.language, " version of ",
      h("a", { href: `#/p/${p.translation_of}` }, p.translation_of), ".") : null,
    h("div", {}, h("strong", {}, "Translated captions, title and description "),
      h("span", { class: "muted small" }, "(languages are chosen in Settings; about a cent per language)")),
    tr.languages.length ? h("div", { class: "row" },
      tr.languages.filter(l => l !== p.language).map(l => h("span", {},
        tr.files[l] ? h("a", { class: "chip ok", href: tr.files[l], download: `${p.slug}.${l}.srt` }, `${langs[l] || l} ✓`) : chip(langs[l] || l),
        tr.uploaded[l] ? chip("on YouTube", "ok") : null)),
      h("button", { class: "small", disabled: !voiced, onclick: () => startJob("translate", null,
        p.youtube ? "Translate the captions, title and description and add them to the video on YouTube?"
          : "Translate the captions now? They are added to the video when it is uploaded.") },
        p.youtube ? "Translate and add to YouTube" : "Translate now"))
      : h("p", { class: "muted small" }, "No caption languages chosen. Pick some in Settings and they are added automatically when you upload."),
    h("div", { class: "row" }, h("strong", {}, "Dubbed version"),
      h("span", { class: "muted small" }, "A new video with the same visuals and music and a translated script for you to review; its narration costs ElevenLabs characters like any video.")),
    h("div", { class: "row" }, pick,
      h("button", { onclick: () => startJob("dub", { language: pick.value },
        `Create a ${langs[pick.value]} version of this video? Nothing is narrated until you approve its translated script.`) },
        "Make this version")),
    p.dubs && p.dubs.length ? h("div", { class: "row" }, h("span", { class: "muted small" }, "Versions:"),
      p.dubs.map(d => h("a", { class: "btn small", href: `#/p/${d.slug}` }, `${langs[d.language] || d.language}: ${d.title}`))) : null);
}

function trackName(path) { return String(path).split("/").pop(); }

function musicPicker(p) {
  const m = p.music || {};
  const names = ((S.status && S.status.music_files) || []).map(trackName);
  const explicit = m.choice && !m.auto ? m.choice : "";
  const defaultLabel = explicit
    ? `Default (${m.default})`
    : `Default: ${m.track || "no music"}${m.auto ? " (picked for this video)" : ""}`;
  const select = h("select", { onchange: async e => {
    try {
      S.project = await api("PUT", `/api/projects/${encodeURIComponent(p.slug)}/music`, { music: e.target.value || null });
      renderProject();
      toast("Music changed. Render again to hear it; only the sound is re-mixed, which takes about a minute.");
    } catch (err) { toast(err.message, true); renderProject(); }
  } },
    h("option", { value: "" }, defaultLabel),
    h("option", { value: "none", selected: explicit === "none" ? true : null }, "No music"),
    names.map(n => h("option", { value: n, selected: explicit === n ? true : null }, n)));
  const cues = m.cues || [];
  return h("div", { class: "row" }, select,
    m.track ? h("audio", { controls: true, preload: "none", src: `/music/${encodeURIComponent(m.track)}`, class: "mini" }) : null,
    h("a", { class: "small", href: "#/settings" }, "Music library"),
    cues.length ? h("a", { class: "small", href: `#/p/${p.slug}/visuals`,
      title: cues.map(c => `Scene ${c.scene + 1}: ${c.music === "none" ? "no music" : c.music}`).join("\n") },
      `The music changes at scene${cues.length > 1 ? "s" : ""} ${cues.map(c => c.scene + 1).join(", ")}`) : null);
}

function thumbnailPanel(p) {
  const d = S.draft;
  if (!d) return null;
  return h("section", { class: "panel stack thumbnail-panel" },
    h("h2", {}, "Thumbnail"),
    // (a picture that is an Editor export's is shown on the video's card, and is not this video's own thumbnail)
    p.thumbnail_url && !p.thumbnail_of_export ? media("img", { class: "thumbimg", src: p.thumbnail_url, alt: "Current video thumbnail" })
      : h("p", { class: "muted small" }, "The thumbnail is made when the video renders."),
    p.thumbnail_outdated ? (changesNote("Update the thumbnail to include:", p.thumbnail_changes)
      || chip("Review after script changes", "warn")) : null,
    h("label", {}, h("span", {}, "Thumbnail text"), h("input", { value: d.thumbnail_text || "", maxlength: 60,
      oninput: e => { d.thumbnail_text = e.target.value; markDirty(); } })),
    h("div", { class: "row" },
      h("button", { class: "small", disabled: p.video === "missing" || active(p.job),
        onclick: () => startJob("thumbnail") }, "Save and update"),
      h("a", { class: "small", href: `#/p/${p.slug}/visuals` }, "Choose background scene")));
}

function uploadPanel(p, st, kind) {
  const isShort = kind === "short";
  const yt = isShort ? p.short.youtube : p.youtube;
  const ready = isShort ? p.short.state === "ready" : p.video === "ready";
  const what = isShort ? "the Short" : "the video";
  if (yt) {
    return h("div", { class: "panel" }, h("h2", {}, isShort ? "Short on YouTube" : "YouTube"),
      h("p", {}, "Uploaded ", ago(Date.parse(yt.uploaded_at) / 1000), ": ", h("a", { href: yt.url, target: "_blank", rel: "noopener" }, yt.url)),
      h("p", { class: "muted small" }, `To upload a new version, delete ${isShort ? "short/youtube.json" : "youtube.json"} from the project folder (and the old one in YouTube Studio).`));
  }
  const privacy = h("select", {}, ["Private", "Unlisted", "Public"].map(label => h("option", { value: label.toLowerCase() }, label)));
  const when = h("input", { type: "datetime-local" });
  const ai = !!p.uses_ai;   // AI visuals are always disclosed; the server enforces it too
  const synthetic = h("input", { type: "checkbox", checked: ai ? true : null, disabled: ai ? true : null });
  const kids = h("input", { type: "checkbox", checked: p.kids_default ? true : null });   // (ticked under 13)
  const warn = setupText(p, "upload") || null;
  const up = isShort ? p.short.upload : p.upload;   // (TASK-144) the file's size, and about how long its upload takes
  let channel = null;
  const blocked = () => !ready || !!warn || active(p.job) || !channel || ["missing", "signed_out", "expired"].includes(channel.status);
  const submit = h("button", { class: "primary", disabled: true, onclick: () => {
    const extra = { privacy: privacy.value, synthetic: synthetic.checked, kids: kids.checked };
    const scheduled = when.value ? new Date(when.value) : null;
    if (scheduled) extra.publish_at = scheduled.toISOString();
    const visibility = scheduled ? `private, then public on ${scheduled.toLocaleString()}` : privacy.selectedOptions[0].textContent;
    startJob(isShort ? "upload_short" : "upload", extra, [
      `Upload ${isShort ? "the Short for " : ""}“${p.title}” to YouTube?`, "",
      `Channel: ${channel.status === "ok" ? channel.title : "could not be checked (" + channel.message + ")"}`,
      `Privacy: ${visibility}`,
      `AI disclosure: ${synthetic.checked ? "yes, marked as altered or synthetic content" : "no"}`,
      `Made for kids: ${kids.checked ? "yes" : "no"}`,
      ...(up ? [up.begun ? `Upload: goes on after ${up.begun.words} (with these same details)` : `File: ${up.words}`] : []),
    ].join("\n"));
  } }, ready ? "Upload to YouTube" : isShort ? "Make the Short first" : "Render the video first");
  const who = h("div", { class: "row small" }, h("span", { class: "muted" }, "Checking which YouTube channel you are signed in to…"));
  const showChannel = c => {
    channel = c;
    const again = h("button", { class: "small", onclick: async () => {
      who.replaceChildren(h("span", { class: "muted" }, "Checking…"));
      showChannel(await youtubeChannel(true));
    } }, "Check again");
    who.replaceChildren(c.status === "ok"
      ? h("span", {}, "Uploads to ", h("a", { href: c.url, target: "_blank", rel: "noopener" }, h("strong", {}, c.title)))
      : h("span", { class: "warn-text" }, c.message), again);
    submit.disabled = blocked();
  };
  if (!warn) youtubeChannel(false).then(showChannel);
  return h("div", { class: "panel stack" }, h("h2", {}, isShort ? "Upload the Short" : "Upload to YouTube"),
    warn ? h("div", { class: "callout warn panel" }, warn) : who,
    isShort && !p.youtube ? h("p", { class: "muted small" }, "Tip: upload the full video first, so the Short's description can link to it.") : null,
    h("div", { class: "field-grid" },
      h("label", {}, h("span", {}, "Privacy"), privacy),
      h("label", {}, h("span", {}, "Schedule (optional, your local time)"), when),
      h("label", { class: "row" }, synthetic, h("span", { style: "margin:0" }, ai
        ? "Marked as altered or synthetic content: this video uses AI-generated visuals"
        : "Contains realistic AI-generated visuals")),
      h("label", { class: "row", style: "grid-column:1/-1" }, kids, h("span", { style: "margin:0" }, "Made for kids",
        h("span", { class: "muted small" }, p.kids_default ? ` (suggested: this video is for ${ageLabel(p.age)}). ` : ". ",
          "YouTube requires it for a video made for children; it turns off comments and personalised ads on it.")))),
    h("p", { class: "muted small" }, "Scheduled uploads stay private and go public at that time. Watch the result in YouTube Studio before it goes live."),
    up && ready ? h("p", { class: "muted small upload-size" }, up.begun
      ? `An upload of this file broke off after ${up.begun.words}. With the same privacy and schedule it goes on from there (${up.words}); with others the whole file is sent again.`
      : `The file is ${up.words}. It goes to YouTube in pieces: the job shows how far it is, and an upload that breaks off goes on from where it was.`) : null,
    submit);
}

// The YouTube channel the saved sign-in uploads to (the server caches it for a few minutes)
async function youtubeChannel(refresh) {
  if (!refresh && S.ytChannel) return S.ytChannel;
  S.ytChannel = await api("GET", "/api/youtube/channel" + (refresh ? "?refresh=1" : ""))
    .catch(e => ({ status: "error", message: e.message }));
  return S.ytChannel;
}

// ---------------------------------------------------------------- short tab
function shortTab(p) {
  const sh = p.short;
  if (!sh || !p.script) return h("p", { class: "muted" }, "No script yet.");
  const st = S.status || { keys: {}, settings: {} };
  const scenes = p.script.scenes;   // the saved script: scene numbers must match the server's
  const secs = sh.scene_seconds;
  const v = { first: sh.first, last: sh.last, title: sh.title };
  const label = i => `${i + 1}. ${scenes[i].narration.slice(0, 60)}${scenes[i].narration.length > 60 ? "…" : ""}`;
  const total = h("strong", {});
  const note = h("span", { class: "small" });
  const update = () => {
    const t = secs.slice(v.first, v.last + 1).reduce((a, b) => a + b, 0);
    total.textContent = `${Math.round(t)} s`;
    note.className = "small " + (t > sh.max_seconds ? "warn-text" : "muted");
    note.textContent = t > sh.max_seconds ? ` YouTube Shorts can be at most ${sh.max_seconds / 60} minutes; pick fewer scenes.`
      : t > sh.target_seconds ? " Longer than a minute is allowed, but under 60 s usually does better." : " Good length for a Short.";
  };
  const firstSel = h("select", { onchange: e => { v.first = Number(e.target.value); if (v.last < v.first) { v.last = v.first; lastSel.value = v.last; } update(); } },
    scenes.map((_, i) => h("option", { value: i, selected: i === v.first ? true : null }, label(i))));
  const lastSel = h("select", { onchange: e => { v.last = Number(e.target.value); if (v.first > v.last) { v.first = v.last; firstSel.value = v.first; } update(); } },
    scenes.map((_, i) => h("option", { value: i, selected: i === v.last ? true : null }, label(i))));
  const title = h("input", { value: v.title, maxlength: 90, style: "width:100%", oninput: e => { v.title = e.target.value; } });
  update();
  const saveShort = async () => {
    if (v.first === sh.first && v.last === sh.last && v.title === sh.title) return true;
    try { S.project = await api("PUT", `/api/projects/${encodeURIComponent(p.slug)}/short`, v); return true; }
    catch (e) { toast(e.message, true); return false; }
  };
  const stateText = { ready: "Up to date", outdated: "Out of date with your latest changes", missing: "Not made yet" }[sh.state];
  return h("div", {},
    h("div", { class: "panel stack" },
      h("h2", {}, "Short (vertical, up to a minute)"),
      h("p", { class: "muted small" }, "Made from a run of scenes in this video: the same narration and visuals, cropped to 9:16, with large captions and the title at the top. It costs nothing extra: no new narration."),
      h("div", { class: "field-grid" },
        h("label", {}, h("span", {}, "From scene"), firstSel),
        h("label", {}, h("span", {}, "To scene"), lastSel),
        h("label", { style: "grid-column:1/-1" }, h("span", {}, "Title shown at the top (and used on YouTube)"), title)),
      h("div", {}, "Length: ", total, note),
      h("div", { class: "row" },
        h("button", { class: "primary", disabled: p.voice_todo.length > 0, onclick: async () => {
          if (await saveShort()) startJob("short");
        } }, sh.state === "missing" ? "Make the Short" : "Save and make again"),
        h("button", { onclick: async () => { if (await saveShort()) { renderProject(); toast("Saved"); } } }, "Save"),
        h("span", { class: "muted small" }, stateText),
        p.voice_todo.length ? h("span", { class: "warn-text small" }, "Generate the voiceover first.") : null)),
    sh.url ? h("div", { class: "panel" },
      media("video", { class: "player vertical", controls: true, preload: "metadata", src: sh.url }),
      h("div", { class: "row", style: "margin-top:.5rem" },
        h("a", { class: "btn small", href: sh.url, download: `${p.slug}-short.mp4` }, "Download MP4"))) : null,
    uploadPanel(p, st, "short"));
}

// ---------------------------------------------------------------- editor tab
// The Editor (docs/EDITOR_PRD.md) lives in webui/editor.js, loaded the first time the tab opens. Its root element
// is kept across redraws of the project page, so the edit, the playhead and the loaded media stay as they are;
// leaving the tab unmounts it, which flushes the last save.
let editorModule = null;
function editorTab(p) {
  if (S.editor && S.editor.slug === p.slug) return S.editor.root;
  unmountEditor();
  const root = h("div", { id: "editor-root" }, h("p", { class: "muted" }, "Loading the editor…"));
  const slug = p.slug;
  (editorModule ||= import("/static/editor.js")).then(m => {
    if (S.view !== "project" || S.slug !== slug || S.tab !== "editor" || S.editor) return;
    S.editor = m.mountEditor(root, { slug, project: p, api, h, toast, status: S.status, voicePicker: openVoicePicker, voiceLabel,
      chartDialog: openChartDialog,
      // (TASK-149) the video's episode of a series as it is now, and the series' arithmetic: the Publish screen's offer
      episode: () => (S.project && S.project.slug === slug ? S.project : p).series || null, seriesLogic: () => S.seriesLogic || null,
      openAssistant: S.status.assistant?.on ? async opener => {
        await syncAssistant();
        assistant?.toggle(true, opener);
      } : null,
      onContext: () => { if (assistant?.state.open) assistant.showContext(); },
    });
  }).catch(e => { editorModule = null; root.replaceChildren(h("p", { class: "muted" }, `The editor could not load (${e.message}).`)); });
  return root;
}
function unmountEditor() {
  if (!S.editor) return;
  const ed = S.editor;
  S.editor = null;
  ed.unmount();
}

// ---------------------------------------------------------------- log tab
function logTab(p) {
  const jobs = p.jobs || [];
  const pick = jobs.find(j => j.id === S.logJobId) || jobs[0];
  const pre = h("pre", { id: "joblog" }, "");
  if (pick) {
    if (S.job && pick.id === S.job.id) pre.textContent = S.jobLines.join("\n");
    else api("GET", `/api/jobs/${pick.id}?since=0`).then(j => { pre.textContent = (j.lines || []).join("\n") + (j.error ? `\n\nError: ${j.error}` : ""); }).catch(() => {});
  }
  return h("div", {},
    jobs.length ? h("div", { class: "panel" }, h("h2", {}, "Jobs since the web UI started"),
      h("div", { class: "row" }, jobs.map(j => h("button", { class: "small" + (pick && j.id === pick.id ? " primary" : ""),
        onclick: () => { S.logJobId = j.id; renderProject(); } },
        `${j.label} · ${j.status}`))),
      pre) : h("p", { class: "muted" }, "No jobs for this video since the web UI started."),
    p.activity ? h("details", { class: "panel" }, h("summary", {}, "Earlier activity (activity.log)"), h("pre", {}, p.activity)) : null);
}

function updateJobLog() {
  const pre = document.getElementById("joblog");
  if (pre && S.job && S.logJobId === S.job.id) {
    pre.textContent = S.jobLines.join("\n");
    pre.scrollTop = pre.scrollHeight;
  }
}

// ---------------------------------------------------------------- topic queue
async function showQueue() {
  renderQueue(await api("GET", "/api/queue"));
}

function renderQueue(q) {
  const minutes = h("input", { type: "number", min: 1, max: 30, step: 0.5, value: (defaultChannel() || {}).minutes || 6, style: "width:5.5rem" });
  let channel = S.status.channels.default;
  const pickChannel = channelSelect(channel, id => { channel = id; });
  const add = h("input", { class: "grow", placeholder: "New topic", maxlength: 200 });
  const save = async topics => { try { renderQueue(await api("PUT", "/api/queue", { topics })); } catch (e) { toast(e.message, true); } };
  const topics = q.topics.slice();
  $app.replaceChildren(
    h("h1", {}, "Topic queue"),
    h("p", { class: "muted" }, "Scheduled runs (pipeline.py --topics-file topics.txt --yes) take the top topic. Here you can reorder the queue, or start a video from any topic and review it before it is narrated."),
    h("form", { class: "panel row", onsubmit: e => { e.preventDefault(); if (add.value.trim()) save(topics.concat([add.value.trim()])); } },
      add, h("button", { class: "primary", type: "submit" }, "Add to queue"),
      h("label", { class: "row" }, h("span", { class: "muted small", style: "margin:0" }, "Length for new videos"), minutes),
      pickChannel ? h("label", { class: "row" }, h("span", { class: "muted small", style: "margin:0" }, "Channel"), pickChannel) : null),
    h("div", { class: "panel" }, topics.length ? topics.map((t, i) => h("div", { class: "queue-item" },
      h("span", { class: "muted small" }, `${i + 1}.`), h("span", { class: "t" }, t),
      q.existing[t] ? h("a", { class: "btn small", href: `#/p/${q.existing[t]}` }, "Open video")
        : h("button", { class: "small", onclick: async () => {
          try {
            const r = await api("POST", "/api/projects", { topic: t, minutes: Number(minutes.value), from_queue: true, channel });
            location.hash = `#/p/${r.slug}`;
          } catch (e) { toast(e.message, true); }
        } }, "Start video"),
      h("button", { class: "small", disabled: i === 0, onclick: () => { [topics[i - 1], topics[i]] = [topics[i], topics[i - 1]]; save(topics); } }, "↑"),
      h("button", { class: "small", disabled: i === topics.length - 1, onclick: () => { [topics[i + 1], topics[i]] = [topics[i], topics[i + 1]]; save(topics); } }, "↓"),
      h("button", { class: "small danger", onclick: () => { if (confirm(`Remove “${t}” from the queue?`)) save(topics.filter((_, k) => k !== i)); } }, "✕")))
      : h("p", { class: "muted" }, "The queue is empty.")),
    ideasPanel(topics, save, () => channel),
    q.failed.length ? h("div", { class: "panel" }, h("h2", {}, "Failed topics"),
      q.failed.map(f => h("div", { class: "queue-item" }, h("span", { class: "muted small" }, f.date), h("span", { class: "t" }, f.topic, h("div", { class: "muted small" }, f.note)),
        h("button", { class: "small", onclick: async () => { try { renderQueue(await api("POST", "/api/queue/requeue", { topic: f.topic })); } catch (e) { toast(e.message, true); } } }, "Back to queue")))) : null,
    q.done.length ? h("details", { class: "panel" }, h("summary", {}, `Done (${q.done.length})`),
      q.done.map(f => h("div", { class: "queue-item" }, h("span", { class: "muted small" }, f.date), h("span", { class: "t" }, f.topic)))) : null);
}

// Claude suggests topics from the channel's description and how its videos did
function ideasPanel(topics, save, getChannel) {
  const box = h("div", { class: "stack" });
  const draw = () => {
    const ideas = S.ideas || [];
    box.replaceChildren(...ideas.map(idea => h("div", { class: "queue-item" },
      h("span", { class: "t" }, idea.topic, h("div", { class: "muted small" }, idea.why)),
      topics.includes(idea.topic) ? chip("in the queue", "ok")
        : h("button", { class: "small", onclick: () => save(topics.concat([idea.topic])) }, "Add to queue"))));
  };
  const button = h("button", { onclick: async () => {
    button.disabled = true;
    box.replaceChildren(h("span", { class: "row muted small" }, h("span", { class: "spinner" }), "Claude is looking at your videos and their results…"));
    try {
      const r = await api("POST", "/api/queue/ideas", { channel: getChannel(), count: 10 });
      S.ideas = r.ideas; draw();
    } catch (e) { toast(e.message, true); box.replaceChildren(); }
    button.disabled = false;
  } }, S.ideas && S.ideas.length ? "Suggest more" : "Suggest topics");
  draw();
  return h("div", { class: "panel stack" },
    h("div", { class: "row between" }, h("h2", { style: "margin:0" }, "Topic ideas"), button),
    h("p", { class: "muted small" }, "Claude suggests new topics from what the channel covers, how its uploaded videos performed (refresh statistics on the Videos page first) and what is already queued. About a cent each time."),
    box);
}

// ---------------------------------------------------------------- the library
// The shared library on a page of its own (TASK-133): what every video can use (characters as pictures or in parts,
// 3D characters, rendered clips, templates), added here from files with no video behind them, renamed, given a
// voice, its file replaced, added to a video, and removed. A video that adds an item keeps its own copy; a scene's
// 3D shot casts a 3D character from here by its id.
const LIB_KINDS = [["all", "All"], ["character", "Characters"], ["model", "3D characters"], ["render", "Rendered clips"], ["template", "Templates"]];
const LIB_PICTURES = ".png,.jpg,.jpeg,.webp";
const libGroup = it => it.kind === "rig" ? "character" : it.kind;
const libCount = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
const libList = xs => xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
const libOrigin = it => it.project_title || it.project ? `From ${it.project_title || it.project}` : "Added from a file";
function libDate(iso) { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleDateString(); }
function libClock(frames) {
  const s = Math.round((frames || 0) / 30);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
// An item's second line: what it is, and how much of it there is
function libMeta(it) {
  if (it.kind === "model") {
    const clips = (it.clips || []).length, faces = (it.expressions || []).length;
    return clips ? `3D character · ${libCount(clips, "clip")}` + (faces ? ` · ${libCount(faces, "expression")}` : "") : "3D item · it stands still";
  }
  if (it.kind === "rig") return `Character rig · ${libCount((it.parts || []).length, "part")}`;
  if (it.kind === "render") return `Rendered clip · ${libClock(it.frames)}` + (it.width && it.height ? ` · ${it.width}×${it.height}` : "");
  if (it.kind === "template") return `Template · ${libCount(it.clips || 0, "clip")} · ${libClock(it.frames)}` + (it.canvas ? ` · ${it.canvas}` : "");
  return "Character" + (it.width && it.height ? ` · ${it.width}×${it.height}` : "");
}
// How a video uses an item (one entry of /api/library/<id>/uses)
function libUse(u) {
  const parts = [];
  if (u.copies) parts.push(u.copies === 1 ? "has its own copy" : `has ${u.copies} copies of its own`);
  if (u.scenes.length) parts.push(`${u.scenes.length === 1 ? "scene" : "scenes"} ${libList(u.scenes)} ${u.scenes.length === 1 ? "casts" : "cast"} it in a 3D shot`);
  return parts.join("; ");
}
// A job followed to its end without follow()'s toast: the job as it ended
async function jobEnd(job) {
  for (;;) {
    const j = await api("GET", `/api/jobs/${job.id}?since=0`);
    if (!active(j)) return j;
    await new Promise(r => setTimeout(r, 700));
  }
}
// A dialog over the page: its backdrop and how it closes. Escape closes only the dialog on top.
function libDialog() {
  const overlay = h("div", { class: "modal-back", onclick: e => { if (e.target === overlay) close(); } });
  const onKey = e => { if (e.key === "Escape" && [...document.querySelectorAll(".modal-back")].pop() === overlay) close(); };
  function close() { overlay.remove(); document.removeEventListener("keydown", onKey); }
  const open = box => { overlay.append(box); document.body.append(overlay); document.addEventListener("keydown", onKey); };
  return { overlay, open, close };
}

async function showLibrary() {
  S.slug = null; S.project = null; S.draft = null;
  const L = S.library ||= { filter: "all", q: "", items: null, dir: "", setup: {} };
  const grid = h("div", { class: "lib-grid" });
  const kinds = h("div", { class: "seg lib-kinds", role: "group", "aria-label": "Kind" });
  const shownCount = h("p", { class: "muted small lib-count", role: "status" });
  const folder = h("code", {});
  const search = h("input", { type: "search", class: "grow", placeholder: "Search by name, note or video", value: L.q,
    "aria-label": "Search the library", oninput: e => { L.q = e.target.value; draw(); } });
  const page = {
    L,
    take(lib) { L.items = lib.items || []; L.dir = lib.dir || ""; L.setup = lib.setup || {}; draw(); },
    async load() { page.take(await api("GET", "/api/library")); },
  };
  const draw = () => {
    const items = L.items || [];
    const n = k => items.filter(it => k === "all" || libGroup(it) === k).length;
    kinds.replaceChildren(...LIB_KINDS.map(([k, label]) => h("button", { type: "button", class: L.filter === k ? "active" : "",
      "aria-pressed": String(L.filter === k),
      onclick: () => { L.filter = k; draw(); kinds.querySelector('[aria-pressed="true"]').focus(); } },
      label, h("span", { class: "lib-n" }, n(k)))));
    const q = L.q.trim().toLowerCase();
    const shown = items.filter(it => (L.filter === "all" || libGroup(it) === L.filter)
      && (!q || `${it.name} ${it.note || ""} ${it.project_title || ""}`.toLowerCase().includes(q)));
    folder.textContent = L.dir;
    shownCount.textContent = !items.length ? "" : shown.length === items.length ? libCount(items.length, "item")
      : `${shown.length} of ${libCount(items.length, "item")}`;
    if (L.items === null) grid.replaceChildren(h("p", { class: "muted" }, "Loading…"));
    else if (!items.length) grid.replaceChildren(h("p", { class: "lib-empty muted" }, "Nothing is kept yet. Add pictures of your characters or 3D characters (.glb files) here, or save a character, a finished export or a whole edit from a video's Editor. Each is then here for every video."));
    else if (!shown.length) grid.replaceChildren(h("p", { class: "lib-empty muted" }, q ? `Nothing here matches “${L.q.trim()}”.` : "Nothing of this kind is kept yet."));
    else grid.replaceChildren(...shown.map(it => libCard(it, () => openLibraryItem(page, it))));
  };
  const addPictures = async files => {
    let added = 0;
    const refused = [];
    for (const f of files) {
      const form = new FormData();
      form.append("file", f, f.name);
      try { page.take((await api("POST", "/api/library/pictures", form, true)).library); added += 1; }
      catch (e) { refused.push(e.message); }
    }
    if (refused.length) toast((added ? `${libCount(added, "picture")} added. ` : "") + refused.join(" · "), true);
    else if (added) toast(added === 1 ? "The picture is in the library" : `${added} pictures are in the library`);
  };
  const pickPictures = h("input", { type: "file", hidden: true, multiple: true, accept: LIB_PICTURES,
    onchange: () => { const files = [...pickPictures.files]; pickPictures.value = ""; addPictures(files); } });
  const pickModels = h("input", { type: "file", hidden: true, multiple: true, accept: ".glb",
    onchange: () => { const files = [...pickModels.files]; pickModels.value = ""; if (files.length) openLibraryModels(page, files); } });
  const dropped = files => {
    const models = files.filter(f => /\.glb$/i.test(f.name)), pictures = files.filter(f => /\.(png|jpe?g|webp)$/i.test(f.name));
    if (pictures.length) addPictures(pictures);
    if (models.length) openLibraryModels(page, models);
    if (!pictures.length && !models.length) toast("The library takes pictures (.png, .jpg, .webp) and 3D characters (.glb)", true);
  };
  const withFiles = e => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes("Files");
  const section = h("section", { class: "lib-page",
    ondragover: e => { if (withFiles(e)) { e.preventDefault(); section.classList.add("lib-drop"); } },
    ondragleave: e => { if (!section.contains(e.relatedTarget)) section.classList.remove("lib-drop"); },
    ondrop: e => {
      if (!withFiles(e)) return;
      e.preventDefault();
      section.classList.remove("lib-drop");
      dropped([...e.dataTransfer.files]);
    } },
    h("div", { class: "panel stack" },
      h("p", { class: "muted", style: "margin:0" }, "What every video can use: characters, 3D characters, rendered clips and templates. A video that adds one keeps its own copy, so a video opens again whatever happens here; a scene's 3D shot casts a 3D character straight from here."),
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => pickPictures.click() }, "Add pictures…"),
        h("button", { onclick: () => pickModels.click() }, "Add 3D characters…"),
        pickPictures, pickModels,
        h("span", { class: "muted small" }, "or drop the files here: pictures (.png, .jpg, .webp) and 3D characters (.glb)")),
      h("p", { class: "muted small", style: "margin-bottom:0" }, "Kept in ", folder)),
    h("div", { class: "row lib-bar" }, kinds, search),
    shownCount, grid);
  $app.replaceChildren(h("h1", { class: "workspace-heading" }, "Library"), section);
  draw();
  await page.load();
}

function libCard(it, open) {
  return h("button", { type: "button", class: "lib-card", onclick: open },
    h("span", { class: "lib-thumb" }, it.thumb_url ? h("img", { src: it.thumb_url, alt: "", loading: "lazy" }) : h("span", { class: "muted small" }, "No picture")),
    h("span", { class: "lib-name" }, it.name),
    h("span", { class: "muted small" }, libMeta(it)),
    h("span", { class: "muted small" }, libOrigin(it)),
    it.voice ? h("span", {}, chip(`Voice: ${voiceLabel(it.voice)}`)) : null,
    it.note ? h("span", { class: "muted small lib-note" }, it.note) : null);
}

// One item: its name and note, what it is, its voice, the videos that use it, and what can be done with it
function openLibraryItem(page, first) {
  let it = first, uses = null, usesError = "", busy = "", shownPicture = null;
  const { overlay, open, close } = libDialog();
  const url = () => `/api/library/${encodeURIComponent(it.id)}`;
  const title = h("h2", { style: "margin:0" });
  const name = h("input", { maxlength: 80, value: it.name, style: "width:100%" });
  const note = h("textarea", { maxlength: 300, rows: 2, placeholder: "A note for yourself: who this is, what it is for", value: it.note || "" });
  const save = h("button", { class: "primary small", disabled: true }, "Save the name and note");
  const sync = () => { save.disabled = !name.value.trim() || (name.value.trim() === it.name && note.value.trim() === (it.note || "")); };
  const took = r => { it = r.item; if (r.library) page.take(r.library); };
  const loadUses = () => api("GET", `${url()}/uses`).then(r => { uses = r.uses; usesError = ""; }, e => { usesError = e.message; })
    .then(() => { if (overlay.isConnected) draw(); });
  name.addEventListener("input", sync);
  note.addEventListener("input", sync);
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      took(await api("PUT", url(), { name: name.value, note: note.value }));
      name.value = it.name;
      note.value = it.note || "";
      toast("Saved");
      draw();
    } catch (e) { toast(e.message, true); }
    sync();
  });
  const picture = h("div", { class: "lib-item-pic" });
  const facts = h("div", {}), voice = h("div", {}), used = h("div", {}), working = h("div", {}), actions = h("div", { class: "row lib-actions" });
  const hint = h("p", { class: "muted small", style: "margin:0" });
  const setVoice = async v => {
    try {
      took(await api("PUT", `${url()}/voice`, { voice: v.id, name: v.name }));
      toast(it.voice ? `${it.name} speaks as ${voiceLabel(it.voice)}` : `${it.name} has no voice of its own now`);
      draw();
    } catch (e) { toast(e.message, true); }
  };
  const replaceWith = async file => {
    const form = new FormData();
    form.append("file", file, file.name);
    busy = it.kind === "model" ? "Blender is reading the new file and drawing its portrait…" : "Replacing the picture…";
    draw();
    try {
      const r = await api("POST", `${url()}/file`, form, true);
      if (r.job) {
        const j = await jobEnd(r.job);
        if (j.status !== "done") throw new Error(j.error || "The new file could not be read");
        await page.load();
        it = page.L.items.find(x => x.id === it.id) || it;
      } else took(r);
      toast(`${it.name} is now the new file`);
    } catch (e) { toast(e.message, true); }
    busy = "";
    draw();
  };
  const pick = h("input", { type: "file", hidden: true, accept: it.kind === "model" ? ".glb" : LIB_PICTURES,
    onchange: () => { const f = pick.files[0]; pick.value = ""; if (f) replaceWith(f); } });
  const askFile = () => {
    const missing = it.kind === "model" ? (page.L.setup.model || []).join(" ") : "";
    if (missing) toast(`${missing} A 3D character is read by Blender.`, true);
    else pick.click();
  };
  const remove = async () => {
    const cast = (uses || []).filter(u => u.scenes.length).map(u => `“${u.title}”`);
    const lost = cast.length ? ` ${libList(cast)} ${cast.length === 1 ? "casts" : "cast"} it in a 3D shot, which could then not be rendered again.` : "";
    if (!confirm(`Remove ${it.name} from the library?${lost} Videos that added it keep their own copies.`)) return;
    try {
      page.take(await api("DELETE", url()));
      close();
      toast(`${it.name} removed from the library`);
    } catch (e) { toast(e.message, true); }
  };
  const draw = () => {
    const prov = it.prov || {}, canReplace = it.kind === "character" || it.kind === "model";
    title.textContent = it.name;
    const src = it.kind === "render" ? it.file_url : it.portrait_url || (it.kind === "character" ? it.file_url : null) || it.thumb_url;
    if (src !== shownPicture) {
      shownPicture = src;
      picture.replaceChildren(!src ? h("div", { class: "lib-nopic muted small" }, "No picture")
        : it.kind === "render" ? h("video", { src, controls: true, preload: "metadata", poster: it.thumb_url })
        : h("img", { src, alt: it.name }));
    }
    const rows = [["Kind", libMeta(it)], ["From", it.project_title || it.project || "A file added on this page"],
      ["Added", libDate(it.created) + (it.updated ? ` · its file was replaced on ${libDate(it.updated)}` : "")]];
    if (prov.text) rows.push(["Source", prov.text]);
    if (prov.credit && !(prov.text || "").includes(prov.credit)) rows.push(["Credit", prov.credit]);
    if (it.kind === "model" && (it.clips || []).length) rows.push(["Clips", it.clips.join(", ")]);
    if (it.kind === "model" && (it.expressions || []).length) rows.push(["Expressions", it.expressions.join(", ")]);
    facts.replaceChildren(h("table", { class: "kv small" }, rows.map(([k, v]) => h("tr", {}, h("td", {}, k), h("td", {}, v)))));
    voice.replaceChildren(...(["character", "rig", "model"].includes(it.kind) ? [h("div", { class: "row" },
      h("span", { class: "muted small" }, "Voice"),
      h("strong", { class: "small" }, it.voice ? voiceLabel(it.voice) : "None yet"),
      h("button", { class: "small", disabled: !!busy, onclick: () => openVoicePicker({ heading: `A voice for ${it.name}`, current: it.voice || null,
        fallback: it.voice ? "No voice of its own" : null, onPick: setVoice }) }, it.voice ? "Change…" : "Choose a voice…")),
      h("p", { class: "muted small", style: "margin:.2rem 0 0" }, "It speaks in this voice in every video it joins from now on.")] : []));
    used.replaceChildren(h("h3", {}, "Used in"),
      usesError ? h("p", { class: "muted small" }, `The videos that use it could not be listed (${usesError}).`)
        : !uses ? h("p", { class: "row muted small" }, h("span", { class: "spinner" }), "Looking through your videos…")
        : !uses.length ? h("p", { class: "muted small" }, "No video uses it yet.")
        : h("ul", { class: "lib-uses small" }, uses.map(u => h("li", {},
          h("a", { href: `#/p/${u.slug}/${u.copies ? "editor" : "script"}`, onclick: close }, u.title), ` · ${libUse(u)}`))));
    working.replaceChildren(...(busy ? [h("p", { class: "row muted small", role: "status" }, h("span", { class: "spinner" }), busy)] : []));
    actions.replaceChildren(...[
      h("button", { class: "primary", disabled: !!busy, onclick: () => openLibraryAddTo(page, it, close, loadUses) }, it.kind === "template" ? "Start a video from it…" : "Add to a video…"),
      canReplace ? h("button", { disabled: !!busy, onclick: askFile }, "Replace the file…") : null,
      canReplace ? pick : null,
      h("span", { class: "grow" }),
      h("button", { class: "danger", disabled: !!busy, onclick: remove }, "Remove from the library"),
    ].filter(Boolean));
    hint.textContent = it.kind === "model" ? "A new file keeps the character's name, its voice and its place in the scenes that cast it: they are rendered with the new file from then on. A video that added it to its edit keeps the copy it has."
      : it.kind === "character" ? "A new file keeps the character's name and its voice. A video that added it keeps the copy it has."
      : it.kind === "template" ? "A template starts a new animation: its clips, its canvas and its media, as the video's own."
      : "A video that adds it keeps its own copy.";
  };
  draw();
  open(h("div", { class: "modal panel lib-item", role: "dialog", "aria-label": `${it.name} in the library` },
    h("div", { class: "row between" }, title, h("button", { class: "small", onclick: close }, "Close")),
    h("div", { class: "lib-item-cols" }, picture,
      h("div", { class: "stack" },
        h("label", {}, h("span", {}, "Name"), name),
        h("label", {}, h("span", {}, "Note"), note),
        h("div", { class: "row" }, save),
        facts, voice, used)),
    working, actions, hint));
  loadUses();
}

// A library item into a video's edit as its own copy (a template: a new animation started from it)
function openLibraryAddTo(page, it, closeItem, added) {
  const { open, close } = libDialog();
  const leave = () => { close(); closeItem(); };
  const head = text => h("div", { class: "row between" }, h("h2", { style: "margin:0" }, text), h("button", { class: "small", onclick: close }, "Close"));
  if (it.kind === "template") {
    const title = h("input", { placeholder: "Title, e.g. Rover on Mars", required: true, maxlength: 100, style: "width:100%" });
    const submit = h("button", { class: "primary", type: "submit" }, "Open the editor");
    open(h("form", { class: "modal panel", role: "dialog", "aria-label": `Start a video from ${it.name}`, style: "max-width:560px",
      onsubmit: async e => {
        e.preventDefault();
        if (submit.disabled) return;
        submit.disabled = true;
        try {
          const r = await api("POST", "/api/projects", { kind: "animation", title: title.value, template: it.id });
          leave();
          location.hash = `#/p/${r.slug}/editor`;
        } catch (err) { toast(err.message, true); submit.disabled = false; }
      } },
      head(`Start a video from ${it.name}`),
      h("p", { class: "muted small", style: "margin:0" }, `A new animation whose edit starts as the template's: ${libMeta(it).replace(/^Template · /, "")}. Its channel and audience are the default ones; both can be changed in the video.`),
      h("label", {}, h("span", {}, "Title"), title),
      h("div", { class: "row", style: "justify-content:flex-end" }, h("button", { type: "button", onclick: close }, "Cancel"), submit)));
    title.focus();
    return;
  }
  const list = h("div", { class: "voice-list" }, h("span", { class: "row muted small" }, h("span", { class: "spinner" }), "Loading your videos…"));
  const add = async (p, btn) => {
    btn.disabled = true;
    try {
      await api("POST", `/api/projects/${encodeURIComponent(p.slug)}/editor/library`, { item: it.id });
      btn.replaceWith(h("a", { class: "btn small", href: `#/p/${p.slug}/editor`, onclick: leave }, "Open its editor"));
      toast(`${it.name} is in the Project media of “${p.title}”` + (it.kind === "model" ? ", to be cast in its 3D scenes" : ""));
      added();   // (the item's "Used in" lists the video now)
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  };
  open(h("div", { class: "modal panel", role: "dialog", "aria-label": `Add ${it.name} to a video`, style: "max-width:640px" },
    head(`Add ${it.name} to a video`),
    h("p", { class: "muted small", style: "margin:0" }, "The video's edit gets its own copy, in its Project media."
      + (it.kind === "model" ? " A scene of a script needs no copy: its 3D shot casts the character straight from the library." : "")),
    list));
  api("GET", "/api/projects").then(projects => {
    const edits = projects.filter(p => p.editor && p.editor.exists);
    if (!edits.length) {
      list.replaceChildren(h("p", { class: "muted small", style: "margin:0" }, "No video has an edit yet. Start one on the Videos page with New animation, or open a video's Editor tab."));
      return;
    }
    list.replaceChildren(...edits.map(p => h("div", { class: "voice-row" },
      h("div", { class: "grow" }, h("strong", {}, p.title),
        h("div", { class: "muted small" }, `${p.kind === "animation" ? "Animation" : "Video"} · ${libCount(p.editor.clips || 0, "clip")} in its edit`)),
      h("button", { class: "small primary", onclick: e => add(p, e.currentTarget) }, "Add"))));
  }).catch(e => list.replaceChildren(h("p", { class: "small warn-text", style: "margin:0" }, e.message)));
}

// 3D characters from .glb files: asked once how they may be used, then each is read by Blender in a job of its own
function openLibraryModels(page, files) {
  const m = { files: [], licence: "", credit: "", busy: false };
  const { overlay, open, close } = libDialog();
  const take = more => { for (const f of more) m.files.push({ file: f, name: f.name.replace(/\.glb$/i, ""), state: "", error: "" }); };
  take(files);
  const rows = h("div", { class: "voice-list" });
  const missing = h("div", {});
  const credit = h("input", { maxlength: 200, style: "width:100%", placeholder: "Its name, its maker and its licence, as its page asks",
    "aria-label": "The credit's line", oninput: () => { m.credit = credit.value; sync(); } });
  const creditBox = h("div", { hidden: true }, credit,
    h("p", { class: "muted small", style: "margin:.3rem 0 0" }, "The line goes into the description of a video that shows the character. One line for all the files chosen: add characters with different credits one at a time."));
  const radios = [["own", "I made them, or I own them"], ["cc0", "Free to use, no credit needed (CC0, public domain)"],
    ["credit", "Free to use with credit (CC BY and the like)"]].map(([value, label]) =>
    h("label", { class: "row" }, h("input", { type: "radio", name: "lib-model-licence", value, onchange: () => { m.licence = value; sync(); } }), h("span", { style: "margin:0" }, label)));
  const more = h("input", { type: "file", hidden: true, multiple: true, accept: ".glb",
    onchange: () => { take([...more.files]); more.value = ""; drawRows(); sync(); } });
  const moreButton = h("button", { type: "button", class: "small", onclick: () => more.click() }, "More files…");
  const cancel = h("button", { type: "button", onclick: close }, "Cancel");
  const submit = h("button", { type: "button", class: "primary", onclick: () => run() });
  const STATES = { sending: "Sending the file…", reading: "Blender is reading it and drawing its portrait…" };
  const drawRows = () => {
    rows.replaceChildren(...m.files.map((f, k) => h("div", { class: "voice-row" },
      h("div", { class: "grow" },
        h("input", { value: f.name, maxlength: 80, style: "width:100%", "aria-label": `Name of ${f.file.name}`, disabled: m.busy || f.state === "done",
          oninput: e => { f.name = e.target.value; sync(); } }),
        h("div", { class: "muted small" }, `${f.file.name} · ${(f.file.size / 1e6).toFixed(1)} MB`),
        f.error ? h("div", { class: "small warn-text" }, f.error) : null),
      STATES[f.state] ? h("span", { class: "row muted small", role: "status" }, h("span", { class: "spinner" }), STATES[f.state])
        : f.state === "done" ? chip("In the library", "ok") : f.state === "failed" ? chip("Not added", "bad")
        : m.busy ? chip("Waiting") : h("button", { type: "button", class: "small", title: `Leave ${f.file.name} out`, onclick: () => { m.files.splice(k, 1); drawRows(); sync(); } }, "✕"))));
  };
  const sync = () => {
    const todo = m.files.filter(f => f.state !== "done"), setup = (page.L.setup.model || []).join(" ");
    missing.replaceChildren(...(setup ? [h("p", { class: "setup-note small", style: "margin:0" }, `${setup} A 3D character is read by Blender on this computer. `,
      h("a", { href: "#/settings/scenes3d", onclick: close }, "Open Settings → 3D scenes"))] : []));
    creditBox.hidden = m.licence !== "credit";
    submit.textContent = m.busy ? "Adding…" : todo.length === 1 ? "Add it to the library" : `Add ${todo.length} to the library`;
    submit.disabled = m.busy || !!setup || !todo.length || !m.licence || (m.licence === "credit" && !m.credit.trim()) || todo.some(f => !f.name.trim());
    moreButton.disabled = cancel.disabled = m.busy;
    for (const r of radios) r.querySelector("input").disabled = m.busy;
    credit.disabled = m.busy;
    cancel.textContent = m.files.some(f => f.state === "done") ? "Close" : "Cancel";
  };
  const run = async () => {
    m.busy = true;
    sync();
    for (const f of m.files) {
      if (f.state === "done") continue;
      f.state = "sending";
      f.error = "";
      drawRows();
      try {
        const form = new FormData();
        form.append("file", f.file, f.file.name);
        form.append("name", f.name.trim());
        form.append("licence", m.licence);
        form.append("credit", m.credit.trim());
        const job = await api("POST", "/api/library/models", form, true);
        f.state = "reading";
        drawRows();
        const j = await jobEnd(job);
        if (j.status !== "done") throw new Error(j.error || "Blender could not read it");
        f.state = "done";
      } catch (e) { f.state = "failed"; f.error = e.message; }
      drawRows();
    }
    m.busy = false;
    await page.load().catch(() => {});
    drawRows();
    sync();
    const done = m.files.filter(f => f.state === "done").length;
    if (done === m.files.length) {
      close();
      toast(done === 1 ? `${m.files[0].name.trim()} is in the library` : `${done} 3D characters are in the library`);
    } else if (!overlay.isConnected) {   // (the dialog was closed meanwhile: what was not added is still said)
      toast(m.files.filter(f => f.state === "failed").map(f => `${f.name.trim()}: ${f.error}`).join(" · "), true);
    }
  };
  drawRows();
  sync();
  open(h("div", { class: "modal panel", role: "dialog", "aria-label": "Add 3D characters", style: "max-width:680px" },
    h("h2", { style: "margin:0" }, "Add 3D characters"),
    h("p", { class: "muted small", style: "margin:0" }, "A 3D character is a .glb file with a body, a skeleton and movement clips (a walk, a wave). Blender reads each file on this computer and draws its portrait, which takes some seconds a file. A scene's 3D shot can cast it at once."),
    missing, rows,
    h("div", { class: "row" }, moreButton, more),
    h("p", { class: "muted small", style: "margin:.2rem 0 0" }, "How may these models be used? Their page says so."),
    radios, creditBox,
    h("div", { class: "row", style: "justify-content:flex-end" }, cancel, submit)));
}

// ---------------------------------------------------------------- settings
const SETTINGS_GROUPS = [
  ["Channels", [["channels", "Channels"]]],
  ["Audio", [["sound", "Sound mix"], ["voice", "Voice generation"], ["music", "Music library"]]],
  ["Video & visuals", [["video", "Video"], ["sources", "Visual sources"], ["ai", "AI visuals"],
    ["drawings", "Drawings"], ["charts", "Charts"]]],
  ["Editor", [["editor", "Editor"], ["scenes3d", "3D scenes", "Blender 3D characters render"]]],
  ["Assistant", [["assistant", "Assistant"]]],
  ["Publishing", [["description", "Description"], ["captions", "Caption languages"], ["instagram", "Instagram Reels"]]],
  ["Setup", [["setup", "Setup", "API keys Anthropic Claude ElevenLabs fal.ai YouTube Instagram FFmpeg Blender connections"]]],
];

const settingsHref = key => `#/settings/${key}`;
const sameSetting = (a, b) => JSON.stringify(a) === JSON.stringify(b);

async function showSettings(section) {
  if (S.settingsPage) { S.settingsPage.open(section); return; }
  const requested = location.hash;
  $app.replaceChildren(h("h1", {}, "Settings"), h("p", { class: "muted", role: "status" }, "Loading settings…"));
  const [status, music, channels, projects] = await Promise.all([
    api("GET", "/api/status"), api("GET", "/api/music"), api("GET", "/api/channels"), api("GET", "/api/projects"),
  ]);
  if (S.view !== "settings" || location.hash !== requested) return;
  Object.assign(S, { status, music, channels });
  S.settingsPage = renderSettings(projects.filter(p => p.voice_todo.length < p.scenes), section);
}

function renderSettings(voiced, section) {
  const saved = structuredClone(S.status.settings);
  let sync = () => {};
  const vals = new Proxy(structuredClone(saved), {
    set(target, key, value) { target[key] = value; sync(); return true; },
  });
  const diff = () => Object.fromEntries(Object.entries(vals).filter(([key, value]) => !sameSetting(value, saved[key])));
  let saving = null, error = "", justSaved = false;
  const channelMark = h("span", { class: "settings-unsaved muted small", hidden: true }, "Unsaved");
  const channelOption = h("option", { value: "channels" }, "Channels");
  const channels = channelsPanel(dirty => {
    channelMark.hidden = !dirty;
    channelOption.textContent = dirty ? "Channels (unsaved)" : "Channels";
  });
  const status = h("span", { class: "settings-save-state", role: "status" });
  const errorLine = h("p", { class: "settings-save-error", role: "alert", hidden: true });
  const saveButton = h("button", { class: "primary", type: "button", onclick: () => save() }, "Save settings");
  const bar = h("div", { class: "settings-save" }, h("div", {}, status, errorLine), saveButton);
  const problems = h("div", { class: "settings-problems panel callout bad", hidden: true });
  const refreshProblems = () => {
    const list = S.status.problems || [];
    problems.hidden = !list.length;
    if (list.length) problems.replaceChildren(h("h2", {}, "Configuration issues"),
      h("ul", {}, list.map(problem => h("li", {}, problem))));
  };
  // Keep a submitted snapshot so changes made while the request runs remain pending.
  async function save() {
    if (saving) return (await saving) && save();
    const patch = structuredClone(diff());
    if (!Object.keys(patch).length) return true;
    error = "";
    saving = (async () => {
      try {
        const updated = await api("PUT", "/api/settings", patch);
        updated.channels = S.status.channels;
        S.status = updated;
        Object.assign(saved, patch);
        justSaved = true;
        refreshProblems();
        aiImageNote();
        syncAssistant();
        return true;
      } catch (e) { error = e.message; return false; }
      finally { saving = null; sync(); }
    })();
    sync();
    return saving;
  }

  const panels = new Map([channels.panel, ...settingsPanels(voiced, vals, save, channels.updateTracks)]
    .map(panel => {
      const key = panel.id.replace(/^set-/, "");
      const title = panel.querySelector("h2");
      title.id = `settings-title-${key}`;
      title.tabIndex = -1;
      panel.classList.add("settings-panel");
      panel.setAttribute("aria-labelledby", title.id);
      return [key, panel];
    }));
  const groups = SETTINGS_GROUPS;
  let active = null, activeGroup = null;
  let searchTarget = null;
  const tabs = h("nav", { class: "settings-tabs" });
  const menuLinks = groups.map(([name, entries], i) => h("a", {
    href: settingsHref(entries[0][0]), class: "settings-menu-link",
  }, name, i === 0 ? channelMark : null));
  const mobile = h("select", { onchange: e => { location.hash = settingsHref(e.target.value); } },
    groups.map(([name, entries]) => entries[0][0] === "channels" ? channelOption
      : h("option", { value: entries[0][0] }, name)));
  const menu = h("div", { class: "settings-side" },
    h("nav", { class: "panel settings-menu", "aria-label": "Settings categories" }, menuLinks),
    h("label", { class: "settings-mobile-menu" }, h("span", {}, "Category"), mobile));
  const searchBox = settingsSearch(panels, groups, (key, control) => {
    searchTarget = control || panels.get(key).querySelector("h2");
    if (active === key) open(key);
    else location.hash = settingsHref(key);
  });
  const bars = h("div", { class: "settings-save-stack" }, channels.bar, bar);
  const content = h("div", { class: "settings-content" }, tabs, problems, ...panels.values(), bars);
  const root = h("div", { class: "settings-workspace" },
    h("header", { class: "settings-header" },
      h("div", {}, h("h1", {}, "Settings"), h("p", { class: "muted" }, "Channel defaults, production tools, and service connections.")),
      searchBox),
    h("div", { class: "settings-layout" }, menu, content));

  function open(key) {
    active = panels.has(key) ? key : "channels";
    const group = groups.find(([, entries]) => entries.some(([id]) => id === active));
    const [name, entries] = group;
    if (group !== activeGroup) {
      activeGroup = group;
      mobile.value = entries[0][0];
      menuLinks.forEach((link, i) => markSettingsLink(link, groups[i] === group));
      tabs.hidden = entries.length < 2;
      tabs.setAttribute("aria-label", `${name} settings`);
      tabs.replaceChildren(...entries.map(([id, label]) => h("a", { href: settingsHref(id), "data-section": id }, label)));
    }
    for (const link of tabs.children) markSettingsLink(link, link.dataset.section === active);
    for (const [id, panel] of panels) panel.hidden = id !== active;
    sync();
    if (searchTarget) {
      const target = searchTarget;
      searchTarget = null;
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "center" });
    }
  }

  sync = () => {
    const count = Object.keys(diff()).length;
    const copy = saving ? "Saving settings…" : count ? `${count} unsaved ${count === 1 ? "setting" : "settings"}`
      : justSaved ? "Settings saved" : "All settings saved";
    if (status.textContent !== copy) status.textContent = copy;
    status.classList.toggle("pending", count > 0);
    if (!count && !saving) error = "";
    errorLine.textContent = error;
    errorLine.hidden = !error;
    channels.bar.hidden = active !== "channels";
    bar.hidden = ["channels", "setup", "music"].includes(active) && !count && !error;
    bars.hidden = bar.hidden && channels.bar.hidden;
    saveButton.disabled = !!saving || !count;
  };
  $app.replaceChildren(root);
  refreshProblems();
  open(section);
  return { open, hasChanges: () => Object.keys(diff()).length > 0 || channels.isDirty() };
}

function markSettingsLink(link, selected) {
  if (selected) link.setAttribute("aria-current", "page");
  else link.removeAttribute("aria-current");
}

function settingsSearch(panels, groups, open) {
  const results = h("div", { class: "settings-search-results", hidden: true });
  const input = h("input", { type: "search", placeholder: "Find a setting", "aria-label": "Find a setting",
    oninput: () => draw(),
    onkeydown: e => {
      if (e.key === "Escape") { input.value = ""; draw(); }
      if (e.key === "ArrowDown" && !results.hidden) { e.preventDefault(); results.querySelector("a")?.focus(); }
      if (e.key === "Enter" && !results.hidden) { e.preventDefault(); results.querySelector("a")?.click(); }
    },
  });
  const box = h("div", { class: "settings-search", onfocusin: () => { if (results.hidden && input.value) draw(); },
    onfocusout: e => { if (!box.contains(e.relatedTarget)) results.hidden = true; },
    onkeydown: e => { if (e.key === "Escape" && e.target !== input && !results.hidden) { input.value = ""; draw(); input.focus(); } },
  }, input, results);
  function draw() {
    const words = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    results.hidden = !words.length;
    if (!words.length) { results.replaceChildren(); return; }
    const matches = [];
    const hit = text => words.every(word => text.toLowerCase().includes(word));
    for (const [group, entries] of groups) {
      for (const [key, label, keywords = ""] of entries) {
        const heading = `${group} ${label} ${keywords}`;
        if (hit(heading)) { matches.push({ key, text: label, section: group }); continue; }
        for (const field of panels.get(key).querySelectorAll("label")) {
          const caption = field.querySelector(":scope > span");
          if (!caption || !field.control || !hit(`${heading} ${caption.textContent}`)) continue;
          const text = caption.querySelector("strong")?.textContent || caption.textContent;
          matches.push({ key, text: text.trim(), section: label, control: field.control });
        }
      }
    }
    results.replaceChildren(...(matches.length ? matches.slice(0, 8).map(({ key, text, section, control }) =>
      h("a", { href: settingsHref(key), onclick: e => {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        e.preventDefault(); input.value = ""; draw(); open(key, control);
      } }, h("strong", {}, text), h("span", { class: "small muted" }, section))) :
      [h("p", { class: "small muted", role: "status" }, "No matching settings.")]));
  }
  return box;
}

function settingsField(label, control, help) {
  return h("label", {}, h("span", {}, h("strong", {}, label), help && h("span", { class: "settings-help" }, help)), control);
}

function settingsPanels(voiced, vals, save, updateChannelTracks) {
  const st = S.status, v = vals;
  const dbText = x => x > 0 ? `${Math.round(x * 100)}% · ${Math.round(-20 * Math.log10(x))} dB below voice` : "Muted";
  const level = h("span", { class: "muted small" }, dbText(v.MUSIC_VOLUME));
  const num = (key, min, max, step) => h("input", { type: "number", min, max, step, value: v[key], style: "width:6rem",
    oninput: e => { vals[key] = Number(e.target.value); } });
  const previewProject = h("select", {}, voiced.map(p => h("option", { value: p.slug }, p.title)));
  const previewPlayer = h("div", { role: "status", class: "settings-preview-player" });
  const previewButton = h("button", { type: "button", onclick: async () => {
    const slug = previewProject.value;
    previewButton.disabled = true;
    if (!(await save())) { previewButton.disabled = false; return; }
    try {
      const job = await api("POST", `/api/projects/${encodeURIComponent(slug)}/jobs`, { action: "preview", seconds: 45 });
      previewPlayer.textContent = "Mixing a 45-second preview…";
      follow(job, null, async j => {
        try {
          if (j.status !== "done") { previewPlayer.textContent = "Preview failed."; return; }
          const project = await api("GET", `/api/projects/${encodeURIComponent(slug)}`);
          previewPlayer.replaceChildren(h("audio", { controls: true, autoplay: true, src: project.preview_url, "aria-label": "Sound mix preview" }));
        } catch (e) { previewPlayer.textContent = e.message; }
        finally { previewButton.disabled = false; }
      });
    } catch (e) { previewPlayer.textContent = e.message; previewButton.disabled = false; }
  } }, "Save and preview");
  const kokoroLocal = kokoroLocalFields(v, vals);
  const getToneNote = () => (TONES[vals.VOICE_TONE] || "").split(": ")[1] || "";
  const toneNote = h("small", { class: "settings-help settings-tone-note" }, getToneNote());
  const musicChoice = h("select", { onchange: e => { vals.MUSIC_PATH = e.target.value; } });
  const syncMusicChoices = () => {
    const { music_files, music_library } = S.status;
    const values = [["", "No music"], ...(music_files.length ?
      [[music_library, `Rotate tracks from the library (${music_files.length})`]] : []),
      ...music_files.map(path => [path, trackName(path)])];
    if (vals.MUSIC_PATH && !values.some(([path]) => path === vals.MUSIC_PATH)) values.push([vals.MUSIC_PATH, vals.MUSIC_PATH]);
    musicChoice.replaceChildren(...values.map(([value, label]) =>
      h("option", { value, selected: value === vals.MUSIC_PATH }, label)));
  };
  syncMusicChoices();
  return [
    h("section", { class: "panel stack", id: "set-sound" }, h("h2", {}, "Sound mix"),
      h("p", { class: "muted" }, "Set the default music level and voice tone for the final mix."),
      h("div", { class: "field-grid" },
        h("label", {}, h("span", {}, "Default background music"), musicChoice),
        h("label", {}, h("span", {}, "Music level ", level),
          h("input", { type: "range", min: 0.01, max: 0.3, step: 0.01, value: v.MUSIC_VOLUME, style: "width:100%",
            oninput: e => { vals.MUSIC_VOLUME = Number(e.target.value); level.textContent = dbText(vals.MUSIC_VOLUME); } })),
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.MUSIC_DUCKING, onchange: e => { vals.MUSIC_DUCKING = e.target.checked; } }),
          h("span", { style: "margin:0" }, "Lower the music while the narrator speaks")),
        h("label", {}, h("span", {}, "Voice tone"),
          h("select", { onchange: e => {
            vals.VOICE_TONE = e.target.value;
            toneNote.textContent = getToneNote();
          } }, st.voice_tones.map(t => h("option", { value: t, selected: t === v.VOICE_TONE }, (TONES[t] || t).split(": ")[0]))),
          toneNote)),
      h("div", { class: "settings-preview stack" },
        h("h3", {}, "Preview the mix"),
        voiced.length ? h("div", { class: "row settings-preview-controls" },
          h("label", { class: "grow" }, h("span", {}, "Video to preview"), previewProject), previewButton)
          : h("p", { class: "muted small" }, "Generate a voiceover for a video to preview the mix."),
        voiced.length ? h("p", { class: "muted small" }, "Mixes 45 seconds from the selected video.") : null,
        previewPlayer)),
    musicLibraryPanel(library => {
      S.status.music_files = library.tracks.map(track => track.path);
      S.status.music_library = library.library;
      syncMusicChoices();
      updateChannelTracks(library.tracks.map(track => track.name));
    }),
    h("div", { class: "panel stack", id: "set-voice" }, h("h2", {}, "Voice generation"),
      h("p", { class: "muted" }, "Set narration defaults here. Choose a narrator in Channels or on a video’s Video tab."),
      h("h3", {}, "Pacing"),
      h("div", { class: "field-grid" },
        settingsField("Narration speed", num("VOICE_SPEED", 0.7, 1.2, 0.05), "Applies to every voice. 1 is the narrator’s normal speed."),
        settingsField("Pause inside a line (seconds)", num("VOICE_PAUSE", 0.1, 3, 0.05), "Length of [pause] in the script. Use [pause 0.8] to set a specific duration."),
        settingsField("Flag rushed scenes (%)", num("VOICE_PACE_LIMIT", 0, 100, 5), "Flag scenes that are this much faster than the rest of the video. Set 0 to turn off.")),
      h("h3", {}, "ElevenLabs"),
      h("div", { class: "field-grid" },
        settingsField("Stability", num("VOICE_STABILITY", 0, 1, 0.05), "Higher values make the voice steadier."),
        settingsField("Similarity", num("VOICE_SIMILARITY", 0, 1, 0.05), "Lower values can sound smoother."),
        settingsField("Style exaggeration", num("VOICE_STYLE", 0, 1, 0.05), "0 is the most neutral."),
        settingsField("Price per 1,000 characters (USD)", num("ELEVENLABS_COST_PER_1K", 0, 5, 0.01), "Enter your plan’s rate for cost estimates."),
        settingsField("Speech-to-text per hour (USD)", num("ELEVENLABS_STT_COST_PER_HOUR", 0, 20, 0.01), "Used for word timing on audio imported into the Editor."),
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.VOICE_SPEAKER_BOOST, onchange: e => { vals.VOICE_SPEAKER_BOOST = e.target.checked; } }),
          h("span", { style: "margin:0" }, h("strong", {}, "Speaker boost"), h("span", { class: "settings-help" }, "Turning it off can soften harsh voices.")))),
      h("h3", {}, "MiniMax and Kokoro"),
      h("div", { class: "field-grid" },
        settingsField("MiniMax model on fal.ai",
          h("input", { value: v.MINIMAX_MODEL || "", maxlength: 200, style: "width:100%", oninput: e => { vals.MINIMAX_MODEL = e.target.value; } }),
          "speech-2.8-hd favours quality. speech-2.8-turbo is quicker and cheaper."),
        settingsField("MiniMax per 1,000 characters (USD)", num("MINIMAX_COST_PER_1K", 0, 5, 0.01)),
        settingsField("Kokoro per 1,000 characters (USD)", num("KOKORO_COST_PER_1K", 0, 5, 0.01), "Used when Kokoro runs through fal.ai."),
        ...kokoroLocal.fields,
        h("label", {}, h("span", {}, "Word timings for the captions and a speaking character's mouth (fal.ai's voices; Kokoro on this computer times each sentence itself)"),
          h("select", { onchange: e => { vals.VOICE_TIMINGS = e.target.value; } },
            [["exact", "Exact: heard by speech-to-text (priced per minute, below)"], ["even", "Even: spread over each clip (free; captions may run a little early or late)"]]
              .map(([k, label]) => h("option", { value: k, selected: v.VOICE_TIMINGS === k ? true : null }, label)))),
        h("label", {}, h("span", {}, "Speech-to-text model on fal.ai (for exact timings)"),
          h("input", { value: v.FAL_STT_MODEL || "", maxlength: 200, style: "width:100%", oninput: e => { vals.FAL_STT_MODEL = e.target.value; } })),
        h("label", {}, h("span", {}, "What a minute of speech-to-text costs, USD (fal.ai's price)"), num("FAL_STT_COST_PER_MIN", 0, 1, 0.005))),
      kokoroLocal.box,
      ...kidsVoiceFields(v, vals, num),
      h("p", { class: "muted small" }, "These only affect narration generated after you save. To hear them on an existing scene, use Re-voice on the Script tab (it costs that scene's characters). A scene keeps the voice it was narrated in until it is narrated again.")),
    h("div", { class: "panel stack", id: "set-video" }, h("h2", {}, "Video"),
      h("div", { class: "field-grid" },
        // (TASK-145) the size a scripted video is made at, from the one table of sizes the server sends
        settingsField("Output size",
          h("select", { id: "set-output-size", onchange: e => { vals.OUTPUT_SIZE = e.target.value; } },
            (st.output_sizes || []).map(o => h("option", { value: o.id, selected: v.OUTPUT_SIZE === o.id ? true : null },
              `${o.label} (${o.width}×${o.height})`))),
          "The size a scripted video is made at. A larger video takes longer to make and to upload. "
          + "A video made at another size is out of date, and its scenes are made again. "
          + "A Short stays 1080×1920, and an Editor export chooses its own size."),
        h("label", {}, h("span", {}, "Transition between scenes (each scene can choose its own on the Visuals tab)"),
          h("select", { onchange: e => { vals.TRANSITION = e.target.value; } },
            (st.transitions || []).map(([k, name]) => h("option", { value: k, selected: v.TRANSITION === k ? true : null }, name)))),
        h("label", {}, h("span", {}, "Transition length in seconds (0 = hard cuts everywhere)"), num("CROSSFADE", 0, 2, 0.1)),
        h("label", {}, h("span", {}, "Pause after each scene's narration, in seconds, before the next scene starts"), num("SCENE_PAUSE", 0, 3, 0.05)),
        h("label", {}, h("span", {}, "Ending: seconds the last picture stays after the narration, fading out to black with the music (0 = stop after the usual pause)"),
          num("END_PAUSE", 0, 10, 0.5))),
      h("h3", { style: "margin:.5rem 0 0" }, "Preparing the whole video"),
      h("div", { class: "field-grid" },
        h("label", {}, h("span", {}, "Scenes Claude may give an AI image per video, where no real footage exists (0 = none; each costs Takes per scene images)"), num("AUTO_AI_IMAGES", 0, 20, 1)),
        h("label", {}, h("span", {}, "Key stills Claude may animate into clips per video (0 = none)"), num("AUTO_AI_CLIPS", 0, 10, 1))),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.AUTO_APPLY_FIXES, onchange: e => { vals.AUTO_APPLY_FIXES = e.target.checked; } }),
        h("span", { style: "margin:0" }, "Put the fact-checker's corrections into the narration (the Script tab shows each change, with Undo)")),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.CLAUDE_DIRECTION, onchange: e => { vals.CLAUDE_DIRECTION = e.target.checked; } }),
        h("span", { style: "margin:0" }, "When Claude writes a script, it also picks transitions for the dramatic moments, writes how each picture could move when animated, adds a few short silent scenes after big moments, and gives a few striking lines a longer pause to land (about a cent)")),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.CLAUDE_VOICE_PAUSES, onchange: e => { vals.CLAUDE_VOICE_PAUSES = e.target.checked; } }),
        h("span", { style: "margin:0" }, "With those suggestions, Claude also marks a few places inside a line where the voice should stop for a moment: a [pause] in the narration, after a question or before a reveal")),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.CALLOUTS, onchange: e => { vals.CALLOUTS = e.target.checked; } }),
        h("span", { style: "margin:0" }, "Show each scene's on-screen text (set on the Script tab) in the video")),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: v.AUTO_CHAPTERS, onchange: e => { vals.AUTO_CHAPTERS = e.target.checked; } }),
        h("span", { style: "margin:0" }, "Chapters: when a video renders without chapters, Claude suggests them (about a cent)")),
      h("label", {}, h("span", {}, "Automatic visuals: the longest one picture stays on screen (a scene gets as many visuals as fill it, so no clip loops)"),
        h("select", { onchange: e => { vals.SHOT_SECONDS = Number(e.target.value); } },
          [[0, "No limit: one picture can fill a scene"], [6, "6 s"], [8, "8 s"], [10, "10 s"], [12, "12 s"], [15, "15 s"]]
            .map(([k, label]) => h("option", { value: k, selected: Number(v.SHOT_SECONDS) === k ? true : null }, label))))),
    providersPanel(vals),
    aiPanel(vals),
    drawingsPanel(vals),
    chartsPanel(vals),
    descriptionPanel(vals),
    editorPanel(vals),
    scenes3dPanel(vals),
    instagramPanel(vals, save),
    assistantPanel(vals),
    h("div", { class: "panel stack", id: "set-captions" }, h("h2", {}, "Caption languages"),
      h("p", { class: "muted small" }, "When a video is uploaded, Claude translates its captions, title and description into these languages and adds them to the video (about a cent per language), so viewers can watch with subtitles and find it in their language."),
      h("div", { class: "row" }, Object.entries(st.languages || {}).map(([k, name]) => h("label", { class: "row", style: "gap:.3rem" },
        h("input", { type: "checkbox", checked: (vals.CAPTION_LANGUAGES || []).includes(k), onchange: e => {
          const set = new Set(vals.CAPTION_LANGUAGES || []);
          e.target.checked ? set.add(k) : set.delete(k);
          vals.CAPTION_LANGUAGES = [...set];
        } }), h("span", { style: "margin:0" }, name))))),
    statusPanel(st),
  ];
}

// Channels (channels.json): what each channel is about and how it sounds. Saved separately from .env.
function channelsPanel(onChange) {
  let data = S.channels;
  let list = structuredClone(data.channels);
  let def = data.default;
  let open = list.some(c => c.id === S.openChannel) ? S.openChannel : def;
  let saved = JSON.stringify({ default: def, channels: list });
  let saving = false, error = "", lastSaved = false;
  const isDirty = () => JSON.stringify({ default: def, channels: list }) !== saved;
  const box = h("div", { class: "stack" });
  const fields = h("fieldset", { class: "settings-fields" }, box);
  const feedback = h("span", { class: "settings-save-state", role: "status" });
  const errorLine = h("p", { class: "settings-save-error", role: "alert", hidden: true });
  const saveButton = h("button", { class: "primary", type: "button", onclick: save }, "Save channels");
  const bar = h("div", { class: "settings-save settings-channel-save", hidden: true },
    h("div", {}, feedback, errorLine), saveButton);
  function sync() {
    const dirty = isDirty();
    saveButton.disabled = saving || !dirty;
    const copy = saving ? "Saving channels…" : dirty ? "Unsaved channel changes" : lastSaved ? "Channels saved" : "All channels saved";
    if (feedback.textContent !== copy) feedback.textContent = copy;
    feedback.classList.toggle("pending", dirty);
    if (!dirty && !saving) error = "";
    errorLine.textContent = error;
    errorLine.hidden = !error;
    onChange(dirty);
  }
  async function save() {
    if (saving || !isDirty()) return;
    saving = fields.disabled = true;
    error = "";
    sync();
    const index = list.findIndex(c => c.id === open);
    try {
      data = S.channels = await api("PUT", "/api/channels", { default: def, channels: list });
      list = structuredClone(data.channels);
      def = data.default;
      open = list.some(c => c.id === open) ? open : list[index]?.id || def;
      S.openChannel = open;
      S.status.channels = { default: def, list: list.map(({ id, name, minutes, age }) => ({ id, name, minutes, age })) };
      saved = JSON.stringify({ default: def, channels: list });
      lastSaved = true;
      draw();
    } catch (e) { error = e.message; }
    finally { saving = fields.disabled = false; sync(); }
  }
  const field = (c, key, label, opts = {}) => {
    const edit = e => { c[key] = opts.type === "number" ? Number(e.target.value) : e.target.value; sync(); };
    const input = opts.rows ? h("textarea", { rows: opts.rows, maxlength: opts.max, oninput: edit }, c[key] || "")
      : h("input", { value: c[key] ?? "", maxlength: opts.max, type: opts.type || "text", oninput: edit });
    return h("label", { class: opts.wide ? "settings-wide" : null }, h("span", {}, label), input);
  };
  const select = (c, key, label, options) => h("label", {}, h("span", {}, label),
    h("select", { onchange: e => { c[key] = e.target.value; sync(); } },
      options.map(([v, text]) => h("option", { value: v, selected: String(c[key] || "") === String(v) }, text))));
  function draw() {
    const c = list.find(channel => channel.id === open) || list[0];
    box.replaceChildren(
      h("div", { class: "settings-channel-tabs", role: "group", "aria-label": "Channel profiles" },
        list.map(channel => h("button", { type: "button", "aria-pressed": String(channel.id === open),
          onclick: () => { open = S.openChannel = channel.id; draw(); box.querySelector('[aria-pressed="true"]').focus(); } },
          channel.name || "New channel", channel.id === def ? h("span", { class: "small muted" }, "Default") : null)),
        h("button", { type: "button", onclick: () => {
          const channel = { ...list[0], id: `new-${Date.now()}`, name: "New channel", about: "", voice: "",
            accuracy: "", visuals: "", voice_id: "", voice_name: "", music: "" };
          list.push(channel);
          open = S.openChannel = channel.id;
          draw();
          box.querySelector('input[type="text"]').focus();
        } }, "Add channel")),
      h("div", { class: "field-grid settings-channel-fields" },
        field(c, "name", "Channel name", { max: 60 }),
        field(c, "minutes", "Default length (minutes)", { type: "number" }),
        select(c, "category", "YouTube category", Object.entries(data.categories)),
        select(c, "language", "Narration language", Object.entries(data.languages)),
        select(c, "age", "Default audience", data.ages || []),
        select(c, "music", "Background music", [["", "Use default music"], ["none", "No music"], ...data.tracks.map(t => [t, t])]),
        h("div", { class: "settings-wide settings-channel-voice" }, h("span", { class: "field-label" }, "Narrator"),
          h("div", { class: "row", style: "gap:.5rem" },
            h("span", {}, c.voice_id ? voiceLabel({ id: c.voice_id, name: c.voice_name }) : "App default voice"),
            h("button", { type: "button", class: "small", onclick: () => openVoicePicker({
              heading: `Voice for ${c.name || "this channel"}`,
              current: c.voice_id ? { id: c.voice_id, name: c.voice_name, from: "channel" } : null,
              fallback: c.voice_id ? "Use the default in .env" : null,
              onPick: ({ id, name }) => { c.voice_id = id; c.voice_name = name; draw(); },
            }) }, "Choose voice"))),
        field(c, "about", "What the channel covers", { max: 300, wide: true }),
        field(c, "voice", "Writing voice and style", { rows: 3, max: 1500, wide: true }),
        field(c, "accuracy", "Accuracy rules and preferred sources", { rows: 2, max: 800, wide: true }),
        field(c, "visuals", "Visual guidance", { rows: 2, max: 800, wide: true })),
      h("div", { class: "row between settings-channel-actions" },
        h("label", { class: "row" }, h("input", { type: "radio", name: "defch", checked: c.id === def,
          onchange: () => { def = c.id; draw(); } }), h("span", {}, "Default for new videos and the topic queue")),
        list.length > 1 ? h("button", { class: "small danger", onclick: () => {
          if (!confirm(`Delete the channel “${c.name}”? Its videos switch to the default channel.`)) return;
          list.splice(list.indexOf(c), 1);
          if (def === c.id) def = list[0].id;
          open = S.openChannel = def;
          draw();
        } }, "Delete channel") : null));
    sync();
  }
  draw();
  return {
    panel: h("section", { class: "panel stack", id: "set-channels" }, h("h2", {}, "Channels"),
      h("p", { class: "muted" }, "Set the audience, voice, and creative guidance each channel’s videos start with."),
      fields),
    bar, isDirty,
    updateTracks: tracks => { data.tracks = tracks; draw(); },
  };
}

// Visual providers: switch on/off and order (first = tried first). Keys stay in .env.
function providersPanel(vals) {
  const list = (S.status.providers || []).map(p => Object.assign({}, p));
  const box = h("div", {});
  const sync = () => { vals.VISUAL_PROVIDERS = list.filter(p => p.enabled).map(p => p.id); };
  function move(i, delta) {
    const next = i + delta;
    [list[i], list[next]] = [list[next], list[i]];
    sync();
    draw();
    const row = box.children[next];
    (row.querySelector(`button[data-move="${delta}"]:not(:disabled)`) || row.querySelector("input"))?.focus();
  }
  function draw() {
    box.replaceChildren(...list.map((p, i) => h("div", { class: "settings-provider" },
      h("label", {},
        h("input", { type: "checkbox", checked: p.enabled, onchange: e => {
          p.enabled = e.target.checked;
          sync();
          draw();
          box.children[i].querySelector("input").focus();
        } }),
        h("span", {}, h("strong", {}, p.name), h("span", { class: "settings-help" }, `${p.about} · ${p.kinds.join(", ")}`),
          h("span", { class: "settings-provider-note" }, !p.key ? chip("Keyless", "ok")
            : p.key_set ? chip("API key set", "ok") : chip(`Add ${p.key} to .env`, p.enabled ? "warn" : "")))),
      h("div", { class: "settings-provider-actions" },
        h("button", { class: "small", "data-move": "-1", disabled: i === 0, "aria-label": `Try ${p.name} earlier`, onclick: () => move(i, -1) }, "↑"),
        h("button", { class: "small", "data-move": "1", disabled: i === list.length - 1, "aria-label": `Try ${p.name} later`, onclick: () => move(i, 1) }, "↓")))));
  }
  draw();
  return h("div", { class: "panel stack", id: "set-sources" }, h("h2", {}, "Visual sources"),
    h("p", { class: "muted" }, "Choose which providers to search automatically. Use the arrows to set the order."),
    box,
    h("label", {}, h("span", {}, "Claude as picture editor (looks at up to 12 small previews per search; a small Claude cost each time)"),
      h("select", { onchange: e => { vals.AUTO_PICK = e.target.value; } },
        [["off", "Off: pick yourself (the picker still has an “Ask Claude to pick” button)"],
         ["rank", "In the picker: Claude ranks every search and marks its pick"],
         ["auto", "Also automatically: “Fetch visuals” and “Next result” use Claude's pick"]]
          .map(([k, label]) => h("option", { value: k, selected: vals.AUTO_PICK === k ? true : null }, label)))),
    h("label", { class: "row" }, h("input", { type: "checkbox", checked: vals.ALLOW_SHARE_ALIKE, onchange: e => { vals.ALLOW_SHARE_ALIKE = e.target.checked; } }),
      h("span", { style: "margin:0" }, "Also use CC BY-SA (share-alike) images and footage from Wikimedia Commons and Openverse. ",
        h("span", { class: "muted small" }, "Many more results, but share-alike can require your video to carry the same licence. Public domain, CC0 and CC BY are always allowed; everything is credited in the description."))),
    h("label", { class: "row" }, h("input", { type: "checkbox", checked: vals.KEEP_UPLOADS, onchange: e => { vals.KEEP_UPLOADS = e.target.checked; } }),
      h("span", { style: "margin:0" }, "Keep the pictures and clips you upload for scenes in My own, to use again in any of your videos. ",
        h("span", { class: "muted small" }, "The picker's My own lists them; a copy of each stays in the video's mine folder, and one from another video is copied in when you use it."))));
}

// (TASK-146) Under the AI image price in Settings: what a scene's picture costs where the model charges more for one
// as large as the video. Said again after each save: the Output size, the model, the price and the choice between
// a picture as large as the video and the model's usual size (TASK-150) all change it.
function aiImageNote(el = document.getElementById("ai-image-larger")) {
  if (!el) return el;
  const ai = (S.status && S.status.ai_image) || {};
  const larger = ai.larger || { price: ai.price, size: ai.size };   // what "as large as the video" asks and costs
  const dearer = Number(larger.price) - Number(ai.usual) > 0.0005;
  const usual = ((S.status && S.status.settings) || {}).AI_IMAGE_SIZE === "usual";
  let text = "";
  if (usual) {
    if (larger.size) text = `A scene's picture is made at the model's usual size, at this price, and the video scales it up (your choice below). As large as the video (${larger.size}) it would ${dearer ? `be about $${Number(larger.price).toFixed(3)} each` : "cost the same"}.`;
  } else if (dearer) {
    text = `This is the price of a picture at the model's usual size. A scene's picture is asked for as large as the video${larger.size ? ` (${larger.size})` : ""}, which this model charges more for: about $${Number(larger.price).toFixed(3)} each at the Output size chosen (Settings → Video).`;
  } else if (larger.size) {
    text = `A scene's picture is asked for as large as the video (${larger.size}), at the same price.`;
  }
  el.hidden = !text;
  el.style.display = text ? "block" : "none";
  el.textContent = text;
  return el;
}

function aiPanel(vals) {
  const keyed = S.status.keys.fal;
  const text = (key, width) => h("input", { value: vals[key], style: `width:${width || "100%"}`, oninput: e => { vals[key] = e.target.value; } });
  const money = key => h("input", { type: "number", min: 0, step: 0.005, value: vals[key], style: "width:7rem", oninput: e => { vals[key] = Number(e.target.value); } });
  return h("div", { class: "panel stack", id: "set-ai" }, h("h2", {}, "AI-generated visuals (fal.ai)"),
    keyed ? null : h("div", { class: "callout warn panel" }, "Add FAL_KEY to .env (get a key at fal.ai) and restart the web UI to use AI visuals."),
    h("label", {}, h("span", {}, "AI visuals"),
      h("select", { onchange: e => { vals.AI_VISUALS = e.target.value; } },
        [["off", "Off"], ["images", "Images only"], ["images_and_video", "Images and short video clips"]]
          .map(([k, label]) => h("option", { value: k, selected: vals.AI_VISUALS === k ? true : null }, label)))),
    h("div", { class: "field-grid" },
      h("label", {}, h("span", {}, "Image model (fal.ai model id)"), text("AI_IMAGE_MODEL")),
      h("label", {}, h("span", {}, "Price per image, USD (shown before generating)"), money("AI_IMAGE_COST"),
        aiImageNote(h("small", { class: "muted", id: "ai-image-larger", style: "display:block;margin-top:.3rem", hidden: true }))),
      h("label", {}, h("span", {}, "Video model, from a prompt (fal.ai model id)"), text("AI_VIDEO_MODEL")),
      h("label", {}, h("span", {}, "Price per 5-second clip, USD"), money("AI_VIDEO_COST")),
      h("label", {}, h("span", {}, "Animation model, from one of your AI images (image-to-video)"), text("AI_ANIMATE_MODEL")),
      h("label", {}, h("span", {}, "Price per animated 5-second clip, USD"), money("AI_ANIMATE_COST")),
      h("label", {}, h("span", {}, "Background removal model, for the Editor's Remove background and Cut out characters (takes image_url)"), text("AI_REMOVE_BG_MODEL")),
      h("label", {}, h("span", {}, "Price per background removed, USD"), money("AI_REMOVE_BG_COST")),
      h("label", {}, h("span", {}, "Picture-to-3D model, for the Editor's 3D character from a picture (Meshy gives a skeleton with a walk and a run; cheaper models give none)"), text("AI_MODEL3D_MODEL")),
      h("label", {}, h("span", {}, "Price per 3D character, USD"), money("AI_MODEL3D_COST"))),
    // (TASK-150) a picture as large as the video, or the model's usual size at the price above
    h("label", {}, h("span", {}, "A scene's AI picture in a video larger than 1080p (Settings → Video → Output size)"),
      h("select", { id: "set-ai-image-size", onchange: e => { vals.AI_IMAGE_SIZE = e.target.value; } },
        [["video", "As large as the video, where the model has the size (some models charge more for it)"],
          ["usual", "The model's usual size, at the price above (the video scales it up)"]]
          .map(([k, label]) => h("option", { value: k, selected: vals.AI_IMAGE_SIZE === k ? true : null }, label)))),
    h("label", {}, h("span", {}, "Takes per scene set to AI-generated: Claude looks at them all and keeps the best, leaving out garbled lettering or extra fingers (1-4; 1 = one image, no pick; every take is paid for and stays in the picker)"),
      h("input", { type: "number", min: 1, max: 4, step: 1, value: vals.AI_TAKES, style: "width:7rem",
        oninput: e => { vals.AI_TAKES = Number(e.target.value); } })),
    h("label", { class: "row" }, h("input", { type: "checkbox", checked: vals.CLAUDE_IMAGE_PROMPTS,
      onchange: e => { vals.CLAUDE_IMAGE_PROMPTS = e.target.checked; } }),
      h("span", { style: "margin:0" }, "Claude writes the image prompts for scenes set to AI-generated, from the narration, with one look for the whole video (about a cent per video), and describes a picture before the picker's Generate makes it from search words alone. Off: the visual search words are the prompt.")),
    h("label", { class: "row" }, h("input", { type: "checkbox", checked: vals.CLAUDE_MOTION_CHECK,
      onchange: e => { vals.CLAUDE_MOTION_CHECK = e.target.checked; } }),
      h("span", { style: "margin:0" }, "Before a picture is animated, Claude looks at it and writes the move for what is really in it (about a cent). When the picture cannot show the move, the clip is not made and Claude describes the picture that would. Off: the move is sent as written.")),
    h("p", { class: "muted small" }, "Generate visuals from the picker's “AI-generated” source, or set a scene's source to AI-generated so “Fetch visuals” makes an image for it (never a video). ",
      "With video clips on, each AI image in the picker can be animated into a clip, which usually looks more real than a clip made from words alone. ",
      "Tuned for FLUX.2 (fal-ai/flux-2-pro, 1920×1080), Seedream 4.5 (2560×1440), Nano Banana Pro (16:9, 2K) and Kling clips without sound; other models get FLUX's standard 16:9 size. ",
      "For a video larger than 1080p (Settings → Video → Output size) a scene's picture is asked for as large as the video where the model has the size: FLUX.2 up to 2560×1440, Seedream 4.5 up to 3840×2160, Nano Banana Pro in 4K for a 4K video. FLUX.2 and Nano Banana Pro charge more for that, and the price shown before each picture is that size's. To keep the usual size and price, choose “The model's usual size” above: the picture is then scaled up by the video, and the Visuals tab marks it. ",
      "Every generation asks first and shows its price; check fal.ai's pricing page if you change models. Videos with AI visuals are always marked as containing synthetic media when uploaded."));
}

// Charts (TASK-107): what a chart starts with (whether it builds up and for how long, its look); each chart can
// say otherwise for itself
function chartsPanel(vals) {
  return h("div", { class: "panel stack", id: "set-charts" }, h("h2", {}, "Charts"),
    h("p", { class: "muted small" }, "A chart is drawn by the app from the numbers you give it, free: bars, columns, a line, a pie or a ring, ",
      "on its own or as a card over a colour or a picture. “Make a chart” on a scene of the Visuals tab opens it. ",
      "Each chart can choose its own look and whether it builds up; this is what a chart starts with."),
    h("div", { class: "field-grid" },
      h("label", { class: "row", style: "grid-column:1/-1" }, h("input", { type: "checkbox", id: "chart-animate-default", checked: vals.CHART_ANIMATE !== false,
        onchange: e => { vals.CHART_ANIMATE = e.target.checked; } }),
        h("span", { style: "margin:0;flex:1;min-width:0" }, "Charts build up when they appear: bars and columns grow, a line is drawn, a pie fills, and the numbers count up ",
          "(off = a still picture with the usual slow zoom)")),
      h("label", {}, h("span", {}, "The build takes this long, in seconds (0.5-6)"),
        h("input", { id: "chart-seconds-default", type: "number", min: 0.5, max: 6, step: 0.5, value: vals.CHART_SECONDS, style: "width:7rem",
          oninput: e => { vals.CHART_SECONDS = Number(e.target.value); } })),
      h("label", {}, h("span", {}, "Look"),
        h("select", { id: "chart-theme-default", onchange: e => { vals.CHART_THEME = e.target.value; } },
          [["dark", "Dark"], ["light", "Light"]].map(([v, t]) => h("option", { value: v, selected: vals.CHART_THEME === v }, t))))));
}

// Description (TASK-110): what a description Claude writes ends with: the creator's own closing line, and how
// many hashtags
function descriptionPanel(vals) {
  return h("div", { class: "panel stack", id: "set-description" }, h("h2", {}, "Description"),
    h("p", { class: "muted small" }, "“Write with Claude” by a video's description (Script tab → Video details, and the Editor's Publish screen) writes one as YouTube shows it: ",
      "a first line that says what the video is about, what it covers, the points it explains, your closing line and a few hashtags. ",
      "It asks first and shows its price. Chapters, credits and the AI note are added by the app when the video is uploaded."),
    h("div", { class: "field-grid" },
      h("label", { style: "grid-column:1/-1" }, h("span", {}, "Your closing line, added to each such description as you write it here: a request to subscribe, a link (one line, up to 200 characters; empty = none)"),
        h("input", { id: "description-closing", value: vals.DESCRIPTION_CLOSING || "", maxlength: 200, style: "width:100%",
          oninput: e => { vals.DESCRIPTION_CLOSING = e.target.value; } })),
      h("label", {}, h("span", {}, "Hashtags at the end (0-15; YouTube shows up to three of them by the title)"),
        h("input", { id: "description-hashtags", type: "number", min: 0, max: 15, step: 1, value: vals.DESCRIPTION_HASHTAGS, style: "width:7rem",
          oninput: e => { vals.DESCRIPTION_HASHTAGS = Number(e.target.value); } }))));
}

// Drawings (TASK-100, TASK-101): what Claude draws for scenes (the model, the look they share, how long a move
// takes), and the creator's own drawing tool (its colours, a steadied pen)
function drawingsPanel(vals) {
  return h("div", { class: "panel stack", id: "set-drawings" }, h("h2", {}, "Drawings"),
    h("h3", {}, "By Claude"),
    h("p", { class: "muted small" }, "On the Visuals tab, “Claude draws it” makes a scene's picture as flat shapes with labels and arrows, which the app renders exactly: ",
      "a diagram, the parts of a thing, a comparison, or one simple change shown as a move. Each drawing is one Claude call (two when the first cannot be used); its price is shown before it starts. ",
      "Rendering a drawing is free."),
    h("div", { class: "field-grid" },
      h("label", {}, h("span", {}, "Model that draws (empty = the model that writes scripts; a stronger model draws better and costs more)"),
        h("input", { id: "drawing-model", value: vals.DRAWING_MODEL || "", maxlength: 80, style: "width:100%",
          oninput: e => { vals.DRAWING_MODEL = e.target.value; } })),
      h("label", {}, h("span", {}, "A move takes this long unless Claude gives it another length, in seconds (1-12)"),
        h("input", { id: "drawing-seconds", type: "number", min: 1, max: 12, step: 0.5, value: vals.DRAWING_SECONDS, style: "width:7rem",
          oninput: e => { vals.DRAWING_SECONDS = Number(e.target.value); } })),
      h("label", { style: "grid-column:1/-1" }, h("span", {}, "The look the drawings share, in a sentence (at most 200 characters; empty = flat, clean explainer illustration)"),
        h("input", { id: "drawing-style", value: vals.DRAWING_STYLE || "", maxlength: 200, style: "width:100%",
          oninput: e => { vals.DRAWING_STYLE = e.target.value; } }))),
    h("h3", {}, "By you: the drawing tool"),
    h("p", { class: "muted small" }, "“Draw it yourself” on a scene's card (the Visuals tab) and “Draw” in the Editor's media bin open the drawing tool: ",
      "pen, shapes, lines, arrows and text, in the same flat shapes, which the app renders exactly. A scene's picture can show one simple move; ",
      "in the Editor a drawing is an item cut out around what you drew, a backdrop, or a character in parts whose mouth opens when it speaks. Drawing is free."),
    h("div", { class: "field-grid" },
      h("label", { style: "grid-column:1/-1" }, h("span", {}, "Your colours, as hex colours separated by spaces (up to 24; empty = the tool's own). For example: #111827 #ffffff #ef4444 #3b82f6"),
        h("input", { id: "draw-colours", value: vals.DRAW_COLOURS || "", maxlength: 200, style: "width:100%",
          oninput: e => { vals.DRAW_COLOURS = e.target.value; } })),
      h("label", { class: "row", style: "grid-column:1/-1" }, h("input", { type: "checkbox", id: "draw-steady", checked: vals.DRAW_STEADY !== false,
        onchange: e => { vals.DRAW_STEADY = e.target.checked; } }),
        h("span", { style: "margin:0" }, "Steady the pen: a freehand line keeps fewer points and is joined by a curve (off = exactly as drawn)")),
      h("label", { class: "row", style: "grid-column:1/-1" }, h("input", { type: "checkbox", id: "draw-starter-poses", checked: vals.DRAW_STARTER_POSES !== false,
        onchange: e => { vals.DRAW_STARTER_POSES = e.target.checked; } }),
        h("span", { style: "margin:0;flex:1;min-width:0" }, "Starter poses: a character you draw gets poses from its parts' names (an arm waves, two arms cheer, two legs step, the head nods, the whole character jumps). ",
          "Change or delete them in the Inspector (off = no poses until you make them)"))));
}

// The Editor tab: the shared library's folder, the preview proxies, the revisions kept, the export's chunks and the
// guidance each AI style adds to a prompt
function editorPanel(vals) {
  const text = (key, max) => h("input", { value: vals[key] == null ? "" : vals[key], maxlength: max || 200, style: "width:100%",
    oninput: e => { vals[key] = e.target.value; } });
  const num = (key, min, max, step) => h("input", { type: "number", min, max, step, value: vals[key], style: "width:6rem",
    oninput: e => { vals[key] = Number(e.target.value); } });
  const wide = { style: "grid-column:1/-1" };
  return h("div", { class: "panel stack", id: "set-editor" }, h("h2", {}, "Editor"),
    h("div", { class: "field-grid" },
      h("label", wide, h("span", {}, "Library folder: the characters and rendered clips saved from any video, inside the MyVideoGen folder (made if it does not exist yet; a new folder starts empty, the old one is not moved)"),
        text("LIBRARY_DIR", 120)),
      h("label", {}, h("span", {}, "Preview copies of clips: height in pixels (240-1080; the export always uses the originals)"), num("EDITOR_PROXY_HEIGHT", 240, 1080, 60)),
      h("label", {}, h("span", {}, "Revisions kept of a video's timeline (5-500)"), num("EDITOR_REVISIONS", 5, 500, 5)),
      h("label", {}, h("span", {}, "Export chunk in seconds (1-30): a change re-renders only the chunks it touches"), num("EDITOR_CHUNK_SECONDS", 1, 30, 1)),
      h("label", {}, h("span", {}, "Music ducking in a new edit: dB the music dips while the narration speaks (0-24; 0 = off; each edit sets its own in the Inspector of a music clip)"), num("EDITOR_DUCK_DB", 0, 24, 1)),
      h("label", {}, h("span", {}, "A character the Assistant draws: the longer side of its box in pixels (256-2048; bigger is sharper, and slower to export)"), num("CHARACTER_SIZE", 256, 2048, 64))),
    h("h3", { style: "margin:.5rem 0 0" }, "Styles for Generate with AI"),
    h("p", { class: "muted small" }, "What each style adds to the prompt of a still, a clip or an animated picture made from the editor. Custom is written per video in the Generate dialog."),
    h("div", { class: "field-grid" },
      h("label", wide, h("span", {}, "Cartoon"), text("AI_STYLE_CARTOON")),
      h("label", wide, h("span", {}, "Anime"), text("AI_STYLE_ANIME")),
      h("label", wide, h("span", {}, "Realistic"), text("AI_STYLE_REALISTIC")),
      h("label", wide, h("span", {}, "A character (Generate with AI, Character): what is added to its description so it comes out alone, whole and on a plain background, ready to be cut out of it"),
        text("AI_CHARACTER_PROMPT"))),
    h("p", { class: "muted small" }, "Generating from the editor uses the fal.ai models and prices above; the Generate dialog shows the estimate first. Publishing an export uses the YouTube sign-in."));
}

// 3D scenes (docs/SCENES_3D_PLAN.md): on or off, where Blender is, and what was found on this computer. A missing
// Blender is said here and by the 3D jobs; it never stops a save of these settings.
function scenes3dPanel(vals) {
  const num = (key, min, max, step) => h("input", { type: "number", min, max, step, value: vals[key], style: "width:6rem",
    oninput: e => { vals[key] = Number(e.target.value); } });
  const pick = (key, options) => h("select", { id: "set-" + key.toLowerCase().replaceAll("_", "-"), onchange: e => { vals[key] = e.target.value; } },
    options.map(([value, label]) => h("option", { value, selected: vals[key] === value }, label)));
  const choices = S.status.scene3d_choices || { finishes: [["classic", "Classic (as it was)"]], high: 32, base: 8 };
  // (a frame's time is that of its passes and of a few more that do not grow with them: the server's measured number)
  const passes = Math.max(1, Number(vals.SCENE3D_SAMPLES) || 16), base = choices.base || 0;
  const times = (Math.max(choices.high, passes) + base) / (passes + base);
  const highTimes = times <= 1 ? "the same" : `${Math.round(times * 10) / 10} times`;
  const box = h("div", { class: "stack", id: "blender-status", style: "gap:.4rem" });
  const draw = s => {
    const again = h("button", { type: "button", class: "small", onclick: async e => {
      e.currentTarget.disabled = true;
      try { draw(S.status.scenes3d = await api("GET", "/api/scenes3d/blender?refresh=1")); }
      catch (err) { toast(err.message, true); e.currentTarget.disabled = false; }
    } }, "Check again");
    box.replaceChildren(...(s.ready
      ? [h("p", { class: "small", style: "margin:0" }, chip("Found", "ok"), ` ${s.name} at `, h("code", {}, s.path), ".")]
      : [h("p", { class: "small", style: "margin:0" }, chip(s.found ? "Not usable" : "Not found", "warn"), ` ${s.problem}.`),
        h("ul", { class: "small", style: "margin:0" }, s.steps.map(step => h("li", {}, step)))]),
      h("div", { class: "row" }, again));
  };
  draw(S.status.scenes3d);
  return h("div", { class: "panel stack", id: "set-scenes3d" }, h("h2", {}, "3D scenes"),
    h("p", { class: "muted small" }, "Shots in 3D: a set, characters that walk, wave and speak, and a camera. The Assistant writes a shot, Blender renders it on this computer, and the clip is placed in the Editor under the lines, captions and music. ",
      "Rendering is free and takes time: about half a minute for each second of video on a laptop's graphics card, said before a render starts."),
    h("label", { class: "row settings-option" }, h("input", { type: "checkbox", id: "scenes3d-on", checked: !!vals.SCENES_3D,
      onchange: e => { vals.SCENES_3D = e.target.checked; } }),
      h("span", { style: "margin:0" }, "Offer 3D scenes in the Editor and to the Assistant")),
    h("div", { class: "field-grid" },
      h("label", { style: "grid-column:1/-1" }, h("span", {}, "Where Blender is: its program, or Blender.app on a Mac (empty looks on the PATH and in the usual places)"),
        h("input", { id: "blender-path", value: vals.BLENDER_PATH || "", maxlength: 300, style: "width:100%", placeholder: "found by itself",
          oninput: e => { vals.BLENDER_PATH = e.target.value.trim(); } })),
      h("label", {}, h("span", {}, "A final render: passes over each frame (4-64; more is smoother and slower, 16 suits most shots)"), num("SCENE3D_SAMPLES", 4, 64, 1)),
      h("label", {}, h("span", {}, `A final render's level: Standard uses the passes beside this; High uses ${Math.max(choices.high, passes)}, for smoother edges and shadows in about ${highTimes} the time`),
        pick("SCENE3D_LEVEL", [["standard", "Standard"], ["high", `High (${Math.max(choices.high, passes)} passes)`]])),
      h("label", { style: "grid-column:1/-1" }, h("span", {}, "The soft look's finish: how its light and its surfaces are made (Soft light takes about 1.2 times Classic's time, the two with surfaces about 1.4 times). A scene rendered before keeps its clip and is marked out of date when this changes; Render again shows it in the new finish."),
        pick("SCENE3D_FINISH", choices.finishes)),
      h("label", {}, h("span", {}, "Frames rendered: 1 = every frame; 2 = every second frame, each shown twice (half the time, a little less smooth)"), num("SCENE3D_STEP", 1, 2, 1)),
      h("label", {}, h("span", {}, "Minutes without a new frame before a render is ended as stuck (1-60)"), num("SCENE3D_STALL", 1, 60, 1)),
      h("label", {}, h("span", {}, "A render estimated longer than this many minutes waits for Confirm (0-120; 0 = every render waits)"), num("SCENE3D_CARD_MINUTES", 0, 120, 0.5))),
    box,
    h("p", { class: "muted small" }, "Blender is free. After a change to where it is, save, then press Check again. ",
      "A terminal can try a render: ", h("code", {}, "python pipeline.py --smoke --only blender --yes"), "."));
}

// Posting Reels from the Editor: the login the token was made with, how the video reaches Meta, the API version, and
// a check of the account the token belongs to (the token and the account id themselves stay in .env)
function instagramPanel(vals, save) {
  const keyed = S.status.keys.instagram;
  const result = h("span", { class: "muted small" });
  const check = async () => {
    if (!(await save())) return;
    result.textContent = "Asking Instagram…";
    try {
      const a = await api("GET", "/api/instagram/account?refresh=1");
      result.replaceChildren(a.status === "ok"
        ? h("span", {}, chip("connected", "ok"), ` @${a.username}${a.name ? ` (${a.name})` : ""} · account id ${a.id}`,
          a.quota_total != null ? ` · ${a.quota_usage || 0} of ${a.quota_total} API posts used in the last 24 hours` : "", " · the token works and may publish")
        : h("span", {}, chip(a.status === "missing" ? "not set up" : "problem", "bad"), " ", a.message));
    } catch (e) { result.replaceChildren(chip("problem", "bad"), " ", e.message); }
  };
  const select = (key, options) => h("select", { onchange: e => { vals[key] = e.target.value; } },
    options.map(([k, label]) => h("option", { value: k, selected: vals[key] === k ? true : null }, label)));
  return h("div", { class: "panel stack", id: "set-instagram" }, h("h2", {}, "Instagram Reels (Editor)"),
    keyed ? null : h("div", { class: "callout warn panel" }, "Add INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID to .env (see the README: a Meta app, an Instagram professional account and a long-lived token) and restart the web UI to post Reels from the Editor's Publish screen."),
    h("div", { class: "field-grid" },
      h("label", {}, h("span", {}, "Login the token was made with"), select("INSTAGRAM_API", [["instagram", "Instagram Login (a professional account; no Facebook Page needed)"], ["facebook", "Facebook Login for Business (the account linked to a Facebook Page)"]])),
      h("label", {}, h("span", {}, "How the video reaches Meta"), select("INSTAGRAM_UPLOAD", [["auto", "Automatic: from this computer with Facebook Login, through a link otherwise"], ["resumable", "From this computer (resumable upload; Meta documents it for Facebook Login for Business)"], ["link", "Through a public link: the export is put on fal.ai's storage first (needs FAL_KEY)"]])),
      h("label", {}, h("span", {}, "Graph API version"), h("input", { value: vals.INSTAGRAM_API_VERSION || "", maxlength: 12, style: "width:7rem", oninput: e => { vals.INSTAGRAM_API_VERSION = e.target.value; } }))),
    h("div", { class: "row" }, h("button", { disabled: !keyed, onclick: check }, "Check the account"), result),
    h("p", { class: "muted small" }, "The check saves the settings, then asks Meta which account the token belongs to and whether it may publish: that is the eligibility test for direct posting. ",
      "A long-lived token lasts 60 days; generate a new one in the Meta app dashboard when the check fails. Posting is free; Meta allows 100 API posts per account in 24 hours. ",
      "A Reel is 3 seconds to 15 minutes long and at most 300 MB; a 9:16 export fills the screen, a 16:9 one is shown with bars."));
}

// The Assistant (docs/ASSISTANT_PRD.md): on or off, its model and effort, the tool calls per turn, frames in reviews,
// the fallback, and the folder of the general threads
function assistantPanel(vals) {
  const check = (key, label) => h("label", { class: "row settings-option" }, h("input", { type: "checkbox", checked: !!vals[key],
    onchange: e => { vals[key] = e.target.checked; } }), h("span", { style: "margin:0" }, label));
  return h("div", { class: "panel stack", id: "set-assistant" }, h("h2", {}, "Assistant"),
    h("p", { class: "muted small" }, "A chat beside every page that answers about your videos from their files and works with the app's own functions, with the same checks as the buttons. ",
      "Each answer is a Claude call, recorded in the video's costs. Paid work and publishing always wait for your click, and it never changes these settings: asked to, it tells you where they are."),
    h("label", { class: "row settings-option" }, h("input", { type: "checkbox", checked: vals.ASSISTANT === "on",
      onchange: e => { vals.ASSISTANT = e.target.checked ? "on" : "off"; } }),
      h("span", { style: "margin:0" }, "Show the Assistant (the button at the top right opens it)")),
    h("div", { class: "field-grid" },
      h("label", {}, h("span", {}, "Model (a Claude model id; its price is in the cost list)"),
        h("input", { value: vals.ASSISTANT_MODEL || "", maxlength: 80, oninput: e => { vals.ASSISTANT_MODEL = e.target.value; } })),
      h("label", {}, h("span", {}, "Effort: how much it thinks before it answers"),
        h("select", { onchange: e => { vals.ASSISTANT_EFFORT = e.target.value; } },
          [["low", "Low: quickest and cheapest"], ["medium", "Medium (recommended)"], ["high", "High: slower, for hard questions"]]
            .map(([k, label]) => h("option", { value: k, selected: vals.ASSISTANT_EFFORT === k ? true : null }, label)))),
      h("label", {}, h("span", {}, "Tool calls one answer may make before it stops and says what is left (1-40)"),
        h("input", { type: "number", min: 1, max: 40, step: 1, value: vals.ASSISTANT_MAX_STEPS, style: "width:6rem",
          oninput: e => { vals.ASSISTANT_MAX_STEPS = Number(e.target.value); } })),
      h("label", {}, h("span", {}, "Fixes one answer may offer as chips, the most important first; it says how many more it found (1-15)"),
        h("input", { type: "number", min: 1, max: 15, step: 1, value: vals.ASSISTANT_MAX_CHIPS, style: "width:6rem",
          oninput: e => { vals.ASSISTANT_MAX_CHIPS = Number(e.target.value); } })),
      h("label", {}, h("span", {}, "Longest message, or text file attached (.md, .txt, .json, .csv), in characters (5,000-500,000): 25,000 characters cost about $0.05 when first sent, far less when read again"),
        h("input", { type: "number", min: 5000, max: 500000, step: 1000, value: vals.ASSISTANT_FILE_CHARS, style: "width:8rem",
          oninput: e => { vals.ASSISTANT_FILE_CHARS = Number(e.target.value); } })),
      h("label", {}, h("span", {}, "Folder of the threads not about one video, inside the MyVideoGen folder (a video's threads live in its folder)"),
        h("input", { value: vals.ASSISTANT_DIR || "", maxlength: 120, oninput: e => { vals.ASSISTANT_DIR = e.target.value; } }))),
    check("ASSISTANT_FRAMES", "A review may send up to eight low-resolution stills of the render to Claude"),
    check("ASSISTANT_LOOK", "The Assistant may look at a scene's visuals (small copies; a clip as three frames), at frames of an edit and the characters it drew, and at search results (sent as their links) before it judges or picks one"),
    check("ASSISTANT_CHIPS", "Quick-action chips above the input, by page (“Review this video”, “What is at the playhead?”)"),
    check("ASSISTANT_SUGGESTIONS", "Keep the fixes an answer suggests as a list above the input, each ticked off when it is done or marked when it failed"),
    check("ASSISTANT_SUGGESTIONS_AUTO", "Tell the Assistant with each message what is not done on that list, so it ticks off what its work settles however you asked for it (a few more words sent with a message)"),
    check("ASSISTANT_FALLBACK", "When the model declines a request, the model Anthropic routes it to answers instead (server-side fallback; the answer says which model answered)"),
    check("ASSISTANT_CACHE_HOUR", "Keep a thread in Claude's cache for an hour, not five minutes: coming back to it within the hour reads it for about a cent instead of writing it all again (about $0.15 to $0.25 for a long thread); each new part costs a little more to keep"),
    check("ASSISTANT_STREAM", "Show the answer word by word as Claude writes it (Stop then ends it where it is); off, the whole answer appears when the turn ends"));
}

function musicLibraryPanel(onUpload) {
  const list = h("div", { class: "settings-tracks" });
  const file = h("input", { type: "file", accept: "audio/*", hidden: true, onchange: async e => {
    const track = e.target.files[0];
    file.value = "";
    if (!track) return;
    add.disabled = true;
    add.textContent = "Adding track…";
    try {
      const form = new FormData();
      form.append("file", track);
      S.music = await api("POST", "/api/music", form, true);
      onUpload(S.music);
      draw();
      toast(`${track.name} added to the library`);
    } catch (err) { toast(err.message, true); }
    finally { add.disabled = false; add.textContent = "Add a track"; }
  } });
  const add = h("button", { type: "button", onclick: () => file.click() }, "Add a track");
  function draw() {
    list.replaceChildren(...(S.music.tracks.length ? S.music.tracks.map(t => h("div", { class: "settings-track" },
      h("div", {}, h("strong", {}, t.name), h("div", { class: "muted small" },
        t.videos ? `Used by ${t.videos} ${t.videos === 1 ? "video" : "videos"}` : "Available for new videos")),
      h("audio", { controls: true, preload: "none", src: t.url, "aria-label": `Preview ${t.name}` }))) :
      [h("p", { class: "muted settings-empty" }, "Add a track to preview it and use it in a video.")]));
  }
  draw();
  return h("section", { class: "panel stack", id: "set-music" },
    h("div", { class: "row between settings-panel-heading" }, h("h2", {}, "Music library"), add),
    h("p", { class: "muted" }, "Preview tracks or add music you have the rights to use. Choose the default in Sound mix or pick a track on a video’s Video tab."),
    list, file);
}

function usageCell() {
  const cell = h("span", { class: "muted small" }, "Checking…");
  api("GET", "/api/elevenlabs?refresh=1").then(u => {
    if (u.error) { cell.replaceChildren(chip("unknown", "warn"), " ", h("span", { class: "muted small" }, u.error)); return; }
    const pct = u.limit ? Math.round(100 * u.left / u.limit) : 0;
    const resets = u.resets ? `, resets ${new Date(u.resets * 1000).toLocaleDateString()}` : "";
    cell.replaceChildren(chip(`${u.left.toLocaleString()} of ${u.limit.toLocaleString()} left`, pct < 15 ? "bad" : pct < 35 ? "warn" : "ok"),
      h("span", { class: "muted small" }, ` (${u.used.toLocaleString()} used this month${resets}; a 6-minute video is about 5,500)`));
  }).catch(e => cell.replaceChildren(chip("unknown", "warn"), " ", e.message));
  return cell;
}

function statusPanel(st) {
  const yes = ok => ok ? chip("Configured", "ok") : chip("Setup needed", "warn");
  const balance = h("div", { class: "settings-balance", role: "status" });
  const row = (name, state, note) => h("div", { class: "settings-check" }, h("dt", {}, name),
    state ? h("dd", {}, state) : null, note ? h("dd", { class: "small muted settings-check-note" }, note) : null);
  return h("section", { class: "panel stack setup-panel", id: "setup" }, h("h2", {}, "Setup"),
    h("p", { class: "muted" }, "Check the connections and tools used to generate and publish videos."),
    h("h3", {}, "Services"),
    h("dl", { class: "settings-checks" },
      row("Claude", yes(st.keys.anthropic), st.keys.anthropic ? "Scripting, fact-checking, and the Assistant" : "Set ANTHROPIC_API_KEY in .env."),
      row("ElevenLabs", yes(st.keys.elevenlabs), st.keys.voice_id ? "Default voice set" : "Choose a voice for a channel or set ELEVENLABS_VOICE_ID in .env."),
      row("fal.ai", yes(st.keys.fal), st.keys.fal ? "AI visuals and hosted voices" : "Set FAL_KEY in .env to use hosted voices and AI visuals."),
      row("Stock footage", st.stock_providers.length ? chip("Configured", "ok") : chip("Optional", "accent"),
        st.stock_providers.length ? st.stock_providers.join(", ") : "Archive and other keyless sources are available in Visual sources."),
      row("YouTube", st.keys.youtube_login && st.keys.youtube_client ? chip("Sign-in saved", "ok") : chip("Setup needed", "warn"),
        !st.keys.youtube_client ? "Add client_secret.json to the app folder." :
          !st.keys.youtube_login ? h("code", {}, "python pipeline.py --login") : "Used when you publish a video or export."),
      row("Instagram", st.keys.instagram ? chip("Token set", "ok") : chip("Optional", "accent"),
        h("a", { href: settingsHref("instagram") }, "Instagram Reels settings"))),
    h("div", { class: "row settings-usage" }, h("button", { type: "button", disabled: !st.keys.elevenlabs,
      onclick: () => balance.replaceChildren(usageCell()) }, "Check ElevenLabs balance"), balance),
    h("h3", {}, "Local tools and files"),
    h("dl", { class: "settings-checks" },
      row("FFmpeg", st.ffmpeg ? chip("Available", "ok") : chip("Setup needed", "warn"),
        st.ffmpeg ? [st.ffmpeg, " · ", st.xfade ? "Cross-fades available" : "Hard cuts"] : "Install FFmpeg and restart the web UI."),
      row("Blender", st.scenes3d.ready ? chip("Available", "ok") : chip("Optional", "accent"),
        [st.scenes3d.ready ? `${st.scenes3d.name} · ` : "Needed only for 3D scenes · ", h("a", { href: settingsHref("scenes3d") }, "3D scenes settings")]),
      row("Projects folder", null, h("code", {}, st.projects_dir)),
      row("Models", null, `Writer ${st.models.writer} · Fact-check ${st.models.factcheck} · Voice ${st.models.voice}`)),
    h("p", { class: "muted small" }, "Change API keys and the models above in ", h("code", {}, ".env"),
      " and restart the app. To check whether the keys work, ", h("code", {}, "python pipeline.py --smoke"),
      " estimates a small request to each service. Add ", h("code", {}, "--yes"), " to send the requests."));
}

// ---------------------------------------------------------------- start
route();
pollActivity();
