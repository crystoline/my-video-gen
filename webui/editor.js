// The Editor tab (docs/EDITOR_PRD.md, "Screens"): the Start screen, the editor's bar, the media bin, the preview,
// the Inspector and the timeline, over the document webui.py keeps per video (GET/PUT /api/projects/<slug>/editor).
// app.js loads this module when the tab opens and calls mountEditor(root, ctx); the instance's unmount() flushes
// the last save. The pose maths comes from pose.js, the same functions the export uses.
import { poseAt, layout, presetKeyframes, rigLayouts, mouthShapeAt, duckEnvelope, facingAt, CHAR_WIDTH, POSE, PART_POSE, REST_POSE, MOUTH_SHAPES, DUCK, EASES } from "./pose.js";

const FPS = 30;
const TRACKS = [
  { id: "title", name: "Titles", audio: false }, { id: "char", name: "Characters", audio: false },
  { id: "bg", name: "Background", audio: false }, { id: "cap", name: "Captions", audio: false },
  { id: "nar", name: "Narration", audio: true }, { id: "sfx", name: "Sound effects", audio: true },
  { id: "mus", name: "Music", audio: true },
];
const PICTURE = ["title", "char", "bg"];
const PRESETS = [["slide_in", "Slide in"], ["bounce", "Bounce"], ["fade", "Fade"], ["walk", "Walk across"]];
const STYLES = [["cartoon", "Cartoon"], ["anime", "Anime"], ["realistic", "Realistic"], ["custom", "Custom"]];
const TRANSITIONS = [["", "None"], ["fade", "Cross-fade"], ["fadeblack", "Dip to black"], ["fadewhite", "Dip to white"],
  ["wipeleft", "Wipe left"], ["wiperight", "Wipe right"], ["slideleft", "Slide left"], ["slideright", "Slide right"]];
const MIN_LEN = 6;          // frames: the shortest a clip can be trimmed to
const SHEET_MAX = 24;       // the most pictures a sheet of characters is cut into at a time (editor.SHEET_MAX)
const SNAP_PX = 6;
const AUTOSAVE_MS = 1500;
const COALESCE_MS = 700;    // slider nudges this close together are one undo step
const ISOLATE_DIM = 0.25;   // how much of its opacity a layer keeps while another is edited with the others dimmed
const PATH_TOLERANCE = 1.5;  // percent of the canvas: a freehand stroke keeps the corners that stray further than this from a straight line
const PATH_MAX_POINTS = 24;  // the most keyframes a drawn path writes
const DEFAULT_LEN = { image: 90, title: 75 };
const FLIP_RATE = 8;   // pictures a second a new flip-book plays at (editor.FLIP_RATE)
const CHART_SECONDS = 8;     // how long a new chart's clip is until another length is chosen (TASK-109)
const CHART_PICTURES = 40;   // how many of the edit's pictures the chart's dialog offers for a background
const TRACE_PICTURES = 40;   // the most pictures of an edit the drawing tool offers to trace over

// A flip-book's picture at `offset` frames into its clip (null for a plain picture), as editor.flip_picture: the
// pictures show in turn at the asset's rate, the first at the clip's start
export function flipIndex(a, offset) {
  const n = ((a && a.pictures) || []).length;
  return n ? Math.floor(Math.max(0, offset) * (a.rate || FLIP_RATE) / FPS) % n : -1;
}
export function flipPicture(a, offset) {
  const i = flipIndex(a, offset);
  return i < 0 ? null : a.pictures[i];
}
// The same as videogen/compose.py, so the preview and the export draw alike
const CAPTION_SIZE = 0.034, CAPTION_BOTTOM = 0.93, CAPTION_WIDTH = 0.88, SHADOW = 0.015, SHADOW_OPACITY = 0.7;
const TITLE_SHADOW = [0.03, 0.17, 0.6], CAPTION_BOX = "rgba(15,16,18,.85)";

export function mountEditor(root, ctx) {
  const ed = new Editor(root, ctx);
  ed.start();
  return ed;
}

const pad2 = n => String(n).padStart(2, "0");
const clockText = frames => { const s = Math.round(frames / FPS); return `${Math.floor(s / 60)}:${pad2(s % 60)}`; };   // the server's clock_text
export function timecode(f) {
  const s = Math.floor(f / FPS);
  return `${pad2(Math.floor(s / 60))}:${pad2(s % 60)}:${pad2(f % FPS)}`;
}
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const trackOf = id => TRACKS.find(t => t.id === id);
const isPicture = c => PICTURE.includes(c.track);
const isAudio = c => !!trackOf(c.track).audio;
const clone = doc => JSON.parse(JSON.stringify(doc));
const endOf = c => c.start + c.len;

// A stable colour per asset (its hue from the id), so a clip on the timeline and its layer on the canvas match
export function assetHue(aid) {
  let n = 0;
  for (const ch of String(aid || "")) n = (n * 31 + ch.charCodeAt(0)) >>> 0;
  return n % 360;
}
export function assetColor(aid) { return `hsl(${assetHue(aid)} 65% 48%)`; }

// The lanes of one track's clips: when clips overlap in time, the one drawn in front (later in the document) takes
// the lane above every overlapping clip behind it, so a track reads front to back from the top. Clips that overlap
// nothing stay in the first lane. Returns the lane of each clip by id and how many lanes the track needs.
export function laneLayout(clips) {
  const lanes = {}, placed = [];
  for (const c of [...clips].reverse()) {   // front to back
    let lane = 0;
    for (const p of placed) if (p.start < endOf(c) && c.start < endOf(p)) lane = Math.max(lane, lanes[p.id] + 1);
    lanes[c.id] = lane;
    placed.push(c);
  }
  return { lanes, count: placed.reduce((m, p) => Math.max(m, lanes[p.id] + 1), 1) };
}

// The fewest points of a polyline that keep every dropped point within tol of it (Ramer–Douglas–Peucker): a
// freehand stroke's corners, without its wobble
export function simplifyPath(points, tol) {
  if (points.length <= 2) return points.slice();
  const a = points[0], b = points[points.length - 1];
  let far = -1, at = 0;
  for (let i = 1; i < points.length - 1; i++) {
    const d = pointLineDistance(points[i], a, b);
    if (d > far) { far = d; at = i; }
  }
  if (far <= tol) return [a, b];
  return simplifyPath(points.slice(0, at + 1), tol).slice(0, -1).concat(simplifyPath(points.slice(at), tol));
}
function pointLineDistance(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], len2 = dx * dx + dy * dy;
  if (!len2) return Math.hypot(p[0] - a[0], p[1] - a[1]);
  const t = clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2, 0, 1);
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

// What a character's part may hold (editor.py's Part): its centre and its width, in percent of the character's box
const PART_AT = [-100, 200], PART_WIDE = [1, 400];
// A character's parts with one of them placed anew: its centre ("x", "y") or its width ("w"); any other key is only
// set. With `carry`, the parts that follow it, through their parents, go with it: moved by as much, or, when it is
// made wider or narrower, grown with it about its centre. So a head keeps its mouth where it is on the face.
export function partsCarried(parts, pid, key, v, carry = true) {
  const me = parts.find(p => p.id === pid);
  if (!me) return parts;
  const byId = Object.fromEntries(parts.map(p => [p.id, p])), placed = key === "x" || key === "y" || key === "w";
  const follows = p => { let cur = p.parent, n = 0; while (cur && n++ < 64) { if (cur === pid) return true; cur = (byId[cur] || {}).parent; } return false; };
  const hold = (x, [lo, hi]) => Math.round(clamp(x, lo, hi) * 1000) / 1000;
  const was = me[key], f = key === "w" && was > 0 ? v / was : 1;
  return parts.map(p => {
    if (p.id === pid) return { ...p, [key]: v };
    if (!carry || !placed || !follows(p)) return p;
    if (key !== "w") return { ...p, [key]: hold(p[key] + (v - was), PART_AT) };
    return { ...p, x: hold(me.x + (p.x - me.x) * f, PART_AT), y: hold(me.y + (p.y - me.y) * f, PART_AT), w: hold(p.w * f, PART_WIDE) };
  });
}

// The keyframes of a path: its points spread evenly over the clip's len frames, at the pose's scale, turn and
// opacity. A short clip can put two points on one frame: the first wins.
export function pathKeyframes(points, len, pose) {
  const n = points.length, end = Math.trunc(len), out = [];
  for (let i = 0; i < n; i++) {
    const f = n === 1 ? 0 : Math.round(i * end / (n - 1));
    if (out.length && out[out.length - 1].f === f) continue;
    out.push({ f, x: Math.round(points[i][0]), y: Math.round(points[i][1]), scale: Math.round(pose.scale), rot: Math.round(pose.rot), op: Math.round(pose.op) });
  }
  return out;
}
// A box being drawn on a sheet of characters, from where the drag began to where it is: [x, y, width, height]
const sheetBox = d => [Math.round(Math.min(d.x0, d.x1)), Math.round(Math.min(d.y0, d.y1)),
  Math.round(Math.abs(d.x1 - d.x0)), Math.round(Math.abs(d.y1 - d.y0))];
function wrapText(ctx, text, width) {
  const lines = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const trial = line ? `${line} ${word}` : word;
    if (line && ctx.measureText(trial).width > width) { lines.push(line); line = word; } else line = trial;
  }
  if (line) lines.push(line);
  return lines.length ? lines : [""];
}
function roundedBox(ctx, x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.arcTo(x + w, y, x + w, y + r, r);
  ctx.lineTo(x + w, y + h - r);
  ctx.arcTo(x + w, y + h, x + w - r, y + h, r);
  ctx.lineTo(x + r, y + h);
  ctx.arcTo(x, y + h, x, y + h - r, r);
  ctx.lineTo(x, y + r);
  ctx.arcTo(x, y, x + r, y, r);
  ctx.closePath();
}

// How tall the Publish screen's description box is: its lines as they wrap in that narrow column (about 56
// characters), and one more, 6 to 24 rows, so the hashtags on its last line are in sight (TASK-110)
const descriptionRows = text => Math.min(24, Math.max(6,
  String(text || "").split("\n").reduce((n, line) => n + Math.max(1, Math.ceil(line.length / 56)), 0) + 1));

// The Publish screen's line of tags (TASK-149): the words between its commas; and the tags as that line shows them,
// without the tag a Short gets by itself. A thumbnail's moment reads as minutes, seconds and tenths.
export const tagList = text => String(text || "").split(",").map(t => t.trim()).filter(Boolean);
export const tagLine = (tags, layout) => (tags || []).filter((t, i, all) => !(layout === "9:16" && t === "Shorts" && i === all.length - 1)).join(", ");
export const momentText = s => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;

class Editor {
  constructor(root, ctx) {
    this.root = root;
    this.ctx = ctx;           // { slug, api, h, toast, status, project }
    this.h = ctx.h;
    this.slug = ctx.slug;
    this.base = `/api/projects/${encodeURIComponent(ctx.slug)}/editor`;
    this.doc = null; this.rev = 0; this.urls = {}; this.payload = null;
    this.canvases = {}; this.sizes = {};   // the server's table of sizes: each layout's canvas, and the sizes an export of it can be made at
    this.chosenSize = {};                  // the export size chosen in this visit, by layout
    this.codecs = []; this.chosenCodec = null;   // the codecs an export can be made as (the server's list), and the one chosen in this visit
    this.rigUi = {};          // per rig asset: which part and which pose the Inspector is on
    this.sel = null; this.frame = 0; this.playing = false; this.raf = 0;
    this.zoom = 36; this.snap = true; this.binTab = "media"; this.pane = "";
    this.past = []; this.future = []; this.lastCommit = 0;
    this.dirty = false; this.saving = false; this.saveTimer = null; this.conflict = null; this.saveError = null;
    this.waves = {}; this.media = {}; this.buffers = {}; this.loads = {}; this.sources = []; this.audio = null; this.modal = null; this.startMode = "scenes"; this.startTemplate = null; this.startCanvas = "9:16"; this.showStart = false;
    this.library = null; this.libraryError = null;   // the shared library's items, once loaded
    this.screen = "editor"; this.pub = null;           // "publish": the Publish screen for one export
    this.onKey = e => this.keydown(e);
    this.onUnload = e => { if (this.dirty) { e.preventDefault(); e.returnValue = ""; } };
  }

  async start() {
    window.addEventListener("keydown", this.onKey);
    window.addEventListener("beforeunload", this.onUnload);
    this.root.replaceChildren(this.h("p", { class: "muted" }, "Loading the editor…"));
    try {
      this.setPayload(await this.ctx.api("GET", this.base));
    } catch (e) {
      this.root.replaceChildren(this.h("p", { class: "muted" }, `The editor could not load (${e.message}).`));
      return;
    }
    this.render();
    this.loadLibrary();
    if (document.fonts && document.fonts.load) document.fonts.load('700 32px "Geist"').then(() => this.paint()).catch(() => {});
  }

  async unmount() {
    this.unmounted = true;   // (a render being followed is followed no more)
    window.removeEventListener("keydown", this.onKey);
    window.removeEventListener("beforeunload", this.onUnload);
    this.stop();
    if (this.audio) { try { await this.audio.close(); } catch (e) { /* already closed */ } this.audio = null; }
    clearTimeout(this.saveTimer);
    if (this.dirty && this.doc && !this.conflict) await this.save("leave", true);
  }

  // ---------------------------------------------------------------- the document and saving
  setPayload(p, keepHistory = false) {
    this.payload = p;
    this.doc = p.doc;
    this.rev = p.doc ? p.doc.rev : 0;
    this.urls = p.urls || {};
    this.canvases = p.canvases || this.canvases; this.sizes = p.sizes || this.sizes; this.codecs = p.codecs || this.codecs;
    this.mouths = p.mouths || {};   // a mouth track per narration with word timings
    this.drawn = new Set(p.drawn || []);   // what was drawn in the app: the drawing tool opens it again (TASK-101)
    this.charts = new Set(p.charts || []);   // the charts made for the edit: the chart's dialog opens them again (TASK-109)
    this.models = p.models || {};   // the 3D characters: each one's clips and expressions (TASK-117)
    this.scenes = p.scenes3d || {};   // the 3D scenes: each one's state, and its render while one runs (TASK-118)
    this.followRenders();
    this.dirty = false; this.conflict = null; this.saveError = null;
    if (!keepHistory) { this.past = []; this.future = []; }
    if (this.doc && this.sel && !this.clip(this.sel)) this.sel = null;
    this.showStart = !this.doc;
  }
  // What a job of the editor still needs set up ("export", "generate" or "publish"), as the server checks before queuing it
  setupProblems(job) { return ((this.payload && this.payload.setup) || {})[job] || []; }
  setupNote(job) {
    const problems = this.setupProblems(job);
    return problems.length ? this.h("p", { class: "ed-state bad ed-setup" }, problems.join(" ")) : null;
  }

  clip(id) { return this.doc ? this.doc.clips.find(c => c.id === id) : null; }
  asset(c) { return c && c.asset ? this.doc.assets[c.asset] : null; }
  length() { return this.doc.clips.reduce((m, c) => Math.max(m, endOf(c)), 0); }
  size() { return this.canvases[this.doc.canvas]; }
  ppf() { return this.zoom / FPS; }

  // Apply a change to a copy of the document, keep the old one for undo (unless this is a nudge following
  // another within COALESCE_MS) and autosave.
  commit(mutate, coalesce = false, parts = null) {
    if (this.playing) this.stop();
    const next = clone(this.doc);
    if (mutate(next) === false) return;
    const now = Date.now();
    if (!(coalesce && now - this.lastCommit < COALESCE_MS)) {
      this.past.push(this.doc);
      if (this.past.length > 200) this.past.shift();
      this.future = [];
    }
    this.lastCommit = now;
    this.doc = next;
    this.touch();
    this.update(parts);
  }
  undo() { if (!this.past.length) return; this.future.unshift(this.doc); this.doc = this.past.pop(); this.afterHistory(); }
  redo() { if (!this.future.length) return; this.past.push(this.doc); this.doc = this.future.shift(); this.afterHistory(); }
  afterHistory() { if (this.sel && !this.clip(this.sel)) this.sel = null; this.touch(); this.update(); }

  touch() {
    this.dirty = true;
    this.gen = (this.gen || 0) + 1;   // which edit the next save carries, so a reply for an older one is known
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.save("autosave"), AUTOSAVE_MS);
  }

  async save(keep = "autosave", leaving = false) {
    if (!this.doc || this.saving || this.conflict) return false;
    if (this.busy) { clearTimeout(this.saveTimer); this.saveTimer = setTimeout(() => this.save(keep), AUTOSAVE_MS); return false; }   // a job of ours runs: the server refuses saves meanwhile
    clearTimeout(this.saveTimer);
    this.saving = true; this.saveError = null;
    this.update(["bar"]);
    const gen = this.gen || 0;
    const body = JSON.stringify({ rev: this.rev, doc: this.doc, keep });
    try {
      const r = await fetch(this.base, { method: "PUT", keepalive: leaving, body,
        headers: { "X-Requested-By": "myvideogen", "Content-Type": "application/json" } });
      const data = await r.json().catch(() => ({}));
      if (r.status === 409 && data.stale) {
        this.conflict = data.current;
      } else if (!r.ok) {
        this.saveError = data.error || `${r.status} ${r.statusText}`;
      } else {
        this.rev = data.doc.rev;
        this.urls = data.urls || this.urls;
        this.payload = data;
        this.scenes = data.scenes3d || this.scenes;
        if ((this.gen || 0) === gen) {   // nothing changed meanwhile: the server's copy (defaults filled in) is ours
          this.doc = data.doc;
          this.dirty = false;
          this.update(["timeline", "preview", "inspector"]);
        } else {                          // edits since: they go out with the next save, from this revision
          this.doc.rev = data.doc.rev;
          this.doc.saved = data.doc.saved;
        }
      }
    } catch (e) {
      this.saveError = e.message;
    } finally {
      this.saving = false;
      this.update(["bar"]);
    }
    return !this.saveError && !this.conflict;
  }

  // The document was changed from outside (the Assistant): take the server's copy, unless there are unsaved edits
  // (their autosave then meets the newer revision and the conflict bar offers both)
  async reload() {
    if (!this.doc || this.dirty || this.saving || this.conflict) return false;
    try { this.setPayload(await this.ctx.api("GET", this.base)); } catch (e) { return false; }
    this.render();
    return true;
  }

  async resolveConflict(overwrite) {
    const current = this.conflict;
    this.conflict = null;
    if (overwrite) {
      this.rev = current.doc.rev;
      this.dirty = true;
      await this.save("leave");
    } else {
      this.setPayload(current);
    }
    this.update();
  }

  // ---------------------------------------------------------------- rendering
  render() {
    const h = this.h;
    if (!this.doc || this.showStart) { this.root.replaceChildren(this.startScreen()); return; }
    if (this.screen === "publish" && this.pub) { this.keepTyped(this.pub); this.root.replaceChildren(this.publishScreen()); return; }
    const scroll = this.timelineScroll();
    this.root.replaceChildren(h("div", { class: "ed" },
      h("div", { id: "ed-bar", class: "ed-bar" }),
      h("div", { class: "ed-middle", "data-pane": this.pane },
        h("div", { class: "ed-pane-tabs", role: "group", "aria-label": "Editor panels" },
          this.paneButton("bin", "Media"), this.paneButton("inspector", "Inspector")),
        h("section", { id: "ed-bin", class: "ed-bin", "aria-label": "Media" }),
        h("section", { id: "ed-preview", class: "ed-preview", "aria-label": "Preview" }),
        h("section", { id: "ed-inspector", class: "ed-inspector", "aria-label": "Inspector" })),
      h("div", { id: "ed-timeline", class: "ed-timeline" }),
      h("div", { id: "ed-modal" }),
      h("div", { class: "ed-media", "aria-hidden": "true" })));
    this.update();
    this.restoreTimelineScroll(scroll);
  }

  paneButton(pane, label) {
    return this.h("button", { type: "button", class: "small ed-pane-button", "data-pane": pane, "aria-controls": `ed-${pane}`,
      "aria-expanded": String(this.pane === pane), onclick: () => {
        this.pane = this.pane === pane ? "" : pane;
        this.root.querySelector(".ed-middle").setAttribute("data-pane", this.pane);
        for (const button of this.root.querySelectorAll(".ed-pane-button")) {
          button.setAttribute("aria-expanded", String(button.getAttribute("data-pane") === this.pane));
        }
      } }, label);
  }

  timelineScroll() {
    return { left: this.root.querySelector(".ed-scroll")?.scrollLeft || 0,
      top: this.root.querySelector(".ed-tracks")?.scrollTop || 0 };
  }

  restoreTimelineScroll(scroll) {
    const track = this.root.querySelector(".ed-tracks");
    const timeline = this.root.querySelector(".ed-scroll");
    if (track) track.scrollTop = scroll.top;
    if (timeline) timeline.scrollLeft = scroll.left;
  }

  update(parts) {
    const all = { bar: () => this.bar(), bin: () => this.bin(), preview: () => this.preview(),
      inspector: () => this.inspector(), timeline: () => this.timeline(), modal: () => this.modalBox() };
    for (const name of parts || Object.keys(all)) {
      const box = this.root.querySelector(`#ed-${name}`);
      if (!box) continue;
      const scroll = name === "timeline" ? this.timelineScroll() : null;
      box.replaceChildren(...[all[name]()].flat());
      if (scroll) this.restoreTimelineScroll(scroll);
      if (name === "preview") this.paint();
    }
    this.ctx.onContext?.();
  }

  // ---------------------------------------------------------------- the Start screen
  startScreen() {
    const h = this.h, pv = (this.payload && this.payload.preview) || { scenes: 0 };
    const hasScenes = pv.scenes > 0;
    if (!hasScenes && this.startMode === "scenes") this.startMode = "blank";
    const existing = !!this.doc, templates = (this.library || []).filter(it => it.kind === "template");
    if (this.startMode === "template" && !templates.length) this.startMode = hasScenes ? "scenes" : "blank";
    if (this.startMode === "template" && !templates.some(t => t.id === this.startTemplate)) this.startTemplate = templates[0].id;
    const tpl = templates.find(t => t.id === this.startTemplate);
    const card = (mode, title, body, facts) => h("button", { type: "button", class: "ed-card" + (this.startMode === mode ? " on" : ""),
      "aria-pressed": String(this.startMode === mode), onclick: () => { this.startMode = mode; this.render(); } },
      h("div", { class: "ed-card-head" }, h("span", { class: "ed-radio" }), h("span", { class: "ed-card-title" }, title)),
      h("div", { class: "muted" }, body),
      h("div", { class: "ed-facts" }, facts.map(([a, b]) => h("div", { class: "ed-fact" }, h("span", {}, a), h("span", { class: "muted" }, b)))));
    const canvasPick = h("div", { class: "seg" }, [["9:16", "9:16 vertical"], ["16:9", "16:9 landscape"]].map(([v, label]) =>
      h("button", { type: "button", class: this.startCanvas === v ? "active" : "", "aria-pressed": String(this.startCanvas === v),
        onclick: () => { this.startCanvas = v; this.render(); } }, label)));
    const open = h("button", { class: "primary", onclick: () => this.openEditor() }, "Open editor");
    return h("div", { class: "ed-start" },
      h("div", { class: "muted" }, this.ctx.project.topic || this.ctx.project.title),
      h("h2", { class: "ed-start-title" }, existing ? "Start a new edit" : "Start a new edit"),
      existing ? h("p", { class: "muted small" }, "This video already has an edit. Opening a new one replaces it; the current edit is kept as a revision.") : null,
      h("div", { class: "ed-cards" },
        hasScenes ? card("scenes", "Use prepared scenes", "Import this project’s shots, narration and captions as editable tracks.",
          [["Shots", String(pv.shots)], ["Narration clips", String(pv.narration)], ["Captions", pv.captions]]) : null,
        card("blank", "Blank canvas", "Start an animation from scratch with empty tracks.",
          [["Project media", "Available in the bin"], ["Asset library", "Available in the bin"], ["Scene builds", "Unaffected"]]),
        templates.length ? card("template", "From a template", "Start from an edit saved as a template: its clips and media become this video’s own.",
          [["Templates", String(templates.length)], ["Canvas", "The template’s"], ["Media", "Copied into this video"]]) : null),
      this.startMode === "template" ? h("div", { class: "ed-templates" }, templates.map(it => h("div", { class: "ed-item" + (it.id === this.startTemplate ? " on" : "") },
        h("div", { class: "ed-item-thumb" }, it.thumb_url ? h("img", { src: it.thumb_url, alt: "" }) : null),
        h("button", { type: "button", class: "ed-item-text ed-pick", "aria-pressed": String(it.id === this.startTemplate), onclick: () => { this.startTemplate = it.id; this.render(); } },
          h("div", { class: "ed-item-name" }, it.name), h("div", { class: "muted small", title: it.note || "" }, this.libraryMeta(it))),
        h("button", { class: "ed-remove", title: "Remove from the library", onclick: () => this.removeLibraryItem(it) }, "×")))) : null,
      h("div", { class: "row between", style: "align-items:flex-end" },
        h("div", {}, h("div", { class: "muted small" }, "Canvas"), tpl && this.startMode === "template" ? h("div", { class: "muted small" }, `The template’s (${tpl.canvas})`) : canvasPick),
        h("div", { class: "row" }, existing ? h("button", { onclick: () => { this.showStart = false; this.render(); } }, "Back to the edit") : null, open)));
  }

  async openEditor() {
    const existing = !!this.doc;
    if (existing && this.doc.clips.length && !confirm("Replace the current edit? It is kept as a revision you can restore.")) return;
    const body = { canvas: this.startCanvas, replace: existing };
    const route = this.startMode === "scenes" ? "import" : this.startMode === "template" ? "template" : "new";
    if (route === "template") body.item = this.startTemplate;
    try {
      const p = await this.ctx.api("POST", `${this.base}/${route}`, body);
      this.setPayload(p);
      this.sel = null; this.frame = 0;
      this.render();
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  // ---------------------------------------------------------------- the bar
  bar() {
    const h = this.h;
    let state;
    if (this.conflict) {
      state = h("span", { class: "ed-state bad" }, `Changed elsewhere (revision ${this.conflict.doc.rev}). `,
        h("button", { class: "small", onclick: () => this.resolveConflict(false) }, "Reload"),
        h("button", { class: "small", onclick: () => this.resolveConflict(true) }, "Overwrite"));
    } else if (this.saveError) {
      state = h("span", { class: "ed-state bad" }, `Not saved: ${this.saveError} `, h("button", { class: "small", onclick: () => this.save("autosave") }, "Try again"));
    } else if (this.busy) state = h("span", { class: "ed-state muted" }, this.busy);
    else if (this.saving) state = h("span", { class: "ed-state muted" }, "Saving…");
    else if (this.dirty) state = h("span", { class: "ed-state muted" }, "Unsaved changes");
    else state = h("span", { class: "ed-state muted" }, `Autosaved · revision ${this.rev}`);
    const more = h("details", { class: "ed-more", onfocusout: e => {
      if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false;
    }, onkeydown: e => {
      if (e.key !== "Escape" || !e.currentTarget.open) return;
      e.stopPropagation();
      e.currentTarget.open = false;
      e.currentTarget.querySelector("summary").focus();
    } }, h("summary", {}, "More"),
      h("div", {},
        h("button", { class: "small", onclick: () => this.openRevisions() }, "Revisions…"),
        h("button", { class: "small", disabled: !this.doc.clips.length, onclick: () => this.openSaveTemplate() }, "Save as template…"),
        h("button", { class: "small", onclick: () => { this.showStart = true; this.render(); } }, "Start over…")));
    return [
      h("div", { class: "ed-bar-project" },
        h("h2", { class: "ed-title", title: this.ctx.project.title }, this.ctx.project.title),
        state),
      h("div", { class: "ed-bar-actions" },
        h("button", { class: "small", disabled: !this.past.length, onclick: () => this.undo(), title: "Ctrl+Z" }, "Undo"),
        h("button", { class: "small", disabled: !this.future.length, onclick: () => this.redo(), title: "Ctrl+Shift+Z" }, "Redo"),
        more,
        this.ctx.openAssistant ? h("button", { class: "small ed-ask", onclick: e => this.ctx.openAssistant(e.currentTarget) }, "Ask Assistant") : null,
        (this.payload.state || {}).exports ? h("button", { class: "small", disabled: !!this.busy, title: "Play, download or publish the newest finished export",
          onclick: () => this.openLastExport() }, "Last export") : null,
        h("button", { class: "small primary", disabled: !!this.busy || !this.doc.clips.length, onclick: () => this.openExport() }, "Export")),
    ];
  }

  async openRevisions() {
    this.modal = { kind: "revisions", list: null };
    this.update(["modal"]);
    try { this.modal.list = await this.ctx.api("GET", `${this.base}/revisions`); }
    catch (e) { this.modal.error = e.message; }
    this.update(["modal"]);
  }

  modalBox() {
    const h = this.h, m = this.modal;
    if (!m) return [];
    const close = () => { this.modal = null; this.update(["modal"]); };
    if (m.kind === "export") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && m.phase !== "busy") close(); } }, this.exportDialog(m, close));
    if (m.kind === "save") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.saveDialog(m, close));
    if (m.kind === "rig") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.rigDialog(m, close));
    if (m.kind === "model-import") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.modelImportDialog(m, close));
    if (m.kind === "model") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget) close(); } }, this.modelDialog(m, close));
    if (m.kind === "flip") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.flipDialog(m, close));
    if (m.kind === "nar") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && m.phase !== "busy") close(); } }, this.narDialog(m, close));
    if (m.kind === "align") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && m.phase !== "busy") close(); } }, this.alignDialog(m, close));
    if (m.kind === "template") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.templateDialog(m, close));
    if (m.kind === "gen") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && m.phase !== "busy") close(); } }, this.genDialog(m, close));
    if (m.kind === "rembg") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && m.phase !== "busy") close(); } }, this.rembgDialog(m, close));
    if (m.kind === "render3d") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget) close(); } }, this.renderDialog(m, close));
    if (m.kind === "blend3d") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget) close(); } }, this.blendDialog(m, close));
    if (m.kind === "brush") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.brushDialog(m, close));
    if (m.kind === "sheet") return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget && !m.busy) close(); } }, this.sheetDialog(m, close));
    let body;
    if (m.kind === "revisions") {
      const list = m.list;
      body = [h("p", { class: "muted small" }, "Autosaves are kept at most every two minutes, and always when you leave, import, restore or start over. Restoring makes a revision the current edit again (as a new revision)."),
        m.error ? h("p", { class: "bad" }, m.error) : !list ? h("p", { class: "muted" }, "Loading…")
        : !list.length ? h("p", { class: "muted" }, "No revisions kept yet.")
        : h("div", { class: "ed-revisions" }, list.map(r => h("div", { class: "ed-revision" },
          h("div", {}, h("strong", {}, `Revision ${r.rev}`), h("span", { class: "muted small" }, ` · ${r.reason} · ${r.saved.replace("T", " ")} · ${r.clips} clips · ${timecode(r.frames)} · ${r.canvas}`)),
          r.rev === this.rev ? h("span", { class: "chip" }, "current") : h("button", { class: "small", onclick: () => this.restore(r.rev) }, "Restore"))))];
    }
    return h("div", { class: "ed-overlay", onmousedown: e => { if (e.target === e.currentTarget) close(); } },
      h("div", { class: "ed-dialog", role: "dialog", "aria-label": "Revisions" },
        h("div", { class: "row between" }, h("h2", {}, "Revisions"), h("button", { class: "small", onclick: close }, "Close")),
        body));
  }

  async restore(rev) {
    if (this.dirty && !(await this.save("leave"))) return;
    try {
      this.setPayload(await this.ctx.api("POST", `${this.base}/restore`, { rev }));
      this.modal = null;
      this.render();
      this.ctx.toast(`Revision ${rev} restored`);
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  // ---------------------------------------------------------------- the Export dialog: a snapshot of this revision
  // rendered by the export job (webui.py), its progress, then the finished file to play, download or publish
  openExport(last = null) {   // `last`: a finished export to show at once (the bar's Last export)
    if (!last && (!this.doc || !this.doc.clips.length)) { this.ctx.toast("Add something to the timeline first"); return; }
    const sel = this.sel ? this.clip(this.sel) : null;
    const m = { kind: "export", phase: "form", layout: this.doc.canvas, size: this.exportSizeFor(this.doc.canvas), codec: this.exportCodec(), range: sel ? "clip" : "all", captions: true, pct: 0, job: null, result: null, error: null, exports: null, est: null, asking: false,
      scenes3d: false, stops: false, frames: null };   // (scenes3d: the 3D scenes are rendered at the export's size first; stops: that render is what runs now)
    this.modal = m;
    if (last) { this.openFinishedExport(m, last); return; }
    this.estimateExport();   // (first: it marks the dialog as asking, so the dialog says so until the answer is here)
    this.update(["modal"]);
    this.ctx.api("GET", `${this.base}/exports`).then(list => {   // the finished ones can be opened again (an animation has no Video tab)
      if (this.modal !== m) return;
      m.exports = (list || []).filter(e => e.status === "done");
      if (m.phase === "form") this.update(["modal"]);
    }).catch(() => {});
  }

  // Coming back to an edit, the creator finds what they rendered: the newest finished export, from the bar
  async openLastExport() {
    try {
      const last = (await this.ctx.api("GET", `${this.base}/exports`)).find(e => e.status === "done");
      if (last) this.openExport(last); else this.ctx.toast("No finished export was found");
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  openFinishedExport(m, e) {
    m.result = e; m.layout = e.layout || m.layout; m.size = e.size || m.size; m.captions = !!e.captions; m.phase = "done"; m.error = null;
    m.unplayable = false;
    this.update(["modal"]);
  }

  // The codecs an export can be made as (TASK-143), and the one the dialog opens on: the one chosen last in this
  // visit, else the one this edit's last export was asked as, else H.264
  exportCodec() {
    const ids = this.codecs.map(c => c.id), kept = this.chosenCodec || (this.payload && this.payload.export_codec);
    return ids.includes(kept) ? kept : "h264";
  }
  codecLabel(id) { return (this.codecs.find(c => c.id === id) || {}).label || (id === "hevc" ? "H.265" : "H.264"); }
  // Whether this browser shows a codec's picture, asked of the browser itself (a browser that cannot be asked: yes).
  // One that cannot show H.265 plays such a file as sound alone: the dialog says so before the export is made.
  canShow(codec) {
    if (codec !== "hevc") return true;
    try {
      const v = document.createElement("video");
      return typeof v.canPlayType !== "function" || v.canPlayType('video/mp4; codecs="hvc1.1.6.L120.B0"') !== "";
    } catch (e) { return true; }
  }

  // The sizes an export of a layout can be made at, and the one the dialog opens on: the one chosen last in this
  // visit, else the one this edit's last export of that layout was made at (the server keeps it), else the first
  exportSizes(layout) { return this.sizes[layout] || []; }
  exportSizeFor(layout) {
    const ids = this.exportSizes(layout).map(s => s.id), kept = this.chosenSize[layout] || ((this.payload && this.payload.export_size) || {})[layout];
    return ids.includes(kept) ? kept : ids[0] || "1080p";
  }
  sizeLabel(layout, id) { return (this.exportSizes(layout).find(s => s.id === id) || {}).label || id; }
  exportPixels(m) {   // a finished export's own pixels, else those of the layout and size chosen
    if (m.phase === "done" && m.result && m.result.width) return [m.result.width, m.result.height];
    const s = this.exportSizes(m.layout).find(s => s.id === m.size);
    return s ? [s.width, s.height] : this.canvases[m.layout] || [0, 0];
  }
  exportAsked(m) {
    const sel = this.sel ? this.clip(this.sel) : null;
    return { layout: m.layout, size: m.size, range: m.range === "clip" && sel ? `clip:${sel.id}` : "all", captions: m.captions,
      ...(m.codec && m.codec !== "h264" ? { codec: m.codec } : {}), ...(m.scenes3d ? { scenes3d: true } : {}) };
  }
  // What the export would take, asked before it starts and again when the form changes (its time is its price)
  async estimateExport() {
    const m = this.modal;
    if (!m || m.kind !== "export" || m.phase !== "form") return;
    const asked = this.exportAsked(m), key = JSON.stringify(asked);
    m.est = null; m.asking = key;
    let est = null;
    try { est = (await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_export", ...asked })).export || null; }
    catch (e) { est = null; }   // (the dialog works without it)
    if (this.modal !== m || m.asking !== key) return;
    m.est = est; m.asking = false;
    // (Blender is not set up: the choice to render the 3D scenes first is off, and the estimate is of the export alone)
    if (m.scenes3d && est && est.scenes3d && (est.scenes3d.problems || []).length) { m.scenes3d = false; this.estimateExport(); return; }
    // (this video's 3D scenes are being rendered for an export already: the dialog goes on with that job, and its Stop)
    if (est && est.rendering && m.phase === "form") { m.scenes3d = true; this.followExport(m, { id: est.rendering, stops: true }); return; }
    if (m.phase === "form") this.update(["modal"]);
  }
  exportTime(m) {
    const e = m.est;
    if (!e) return m.asking ? "Working out how long it takes…" : null;
    const s = e.scenes3d, first = m.scenes3d && s && s.todo.length ? `Rendering the 3D scenes takes ${s.time} on this computer. Then the export: ` : "";
    if (!e.todo) return `${first}${first ? "its" : "The"} picture is kept from an earlier export at this size: only the sound is mixed again.`;
    const kept = e.todo < e.frames ? ` (${timecode(e.frames - e.todo)} of the picture is kept from an earlier export)` : "";
    // (TASK-143) frames made before at this size with other encoder settings: said, so that making them once more is no surprise
    const again = e.again ? ` ${e.again >= e.todo ? "The picture" : `${timecode(e.again)} of the picture`} was made before at this size with other encoder settings${m.codec && m.codec !== "h264" ? ` (not as ${this.codecLabel(m.codec)})` : ""}, and is made again with these.` : "";
    return `${first}${first ? "it takes" : "Takes"} ${e.time}${first ? "" : " on this computer"}${kept}.` + again + (e.measured ? "" : " A rough guess: no export at this size was timed here yet.");
  }

  // What an export at a larger size is made of (TASK-141): what the app draws again at that size, and its 3D scenes,
  // which are rendered at it when the creator asks (their time is said first) and scaled up otherwise
  exportMadeOf(m) {
    const h = this.h, e = m.est;
    if (!e || !e.scenes3d) return [];   // (1080p, or the answer is not here yet)
    const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
    const d = e.drawn || {}, drawn = [["chart", d.chart], ["drawing", d.drawing], ["drawn character", d.character]].filter(([, n]) => n).map(([word, n]) => many(n, word));
    const out = [h("div", { class: "muted small" }, `Drawn at this size: titles and captions${drawn.length ? `, ${drawn.join(", ")}` : ""}.`)];
    const s = e.scenes3d, todo = s.todo.length;
    if (!s.shown) return out;
    const lines = [];
    if (todo) {
      const off = (s.problems || []).length > 0;
      lines.push(h("label", { class: "row" },
        h("input", { type: "checkbox", checked: m.scenes3d && !off, disabled: off, onchange: ev => { m.scenes3d = ev.target.checked; this.estimateExport(); this.update(["modal"]); } }),
        `Render the ${todo === s.shown ? "" : "other "}${many(todo, "3D scene")} at this size first (${s.time})`));
      if (off) lines.push(h("div", { class: "muted small" }, s.problems.join(" ")));
      else lines.push(h("div", { class: "muted small" }, m.scenes3d
        ? "They are kept, so a later export at this size renders nothing again. The export follows by itself."
        : `Without it, ${todo === 1 ? "that scene is" : "those scenes are"} scaled up from the size ${todo === 1 ? "it was" : "they were"} rendered at.`));
    }
    if (s.rendered) lines.push(h("div", { class: "muted small" }, `${s.rendered === s.shown ? (s.shown === 1 ? "The 3D scene is" : `The ${s.shown} 3D scenes are`) : `${many(s.rendered, "3D scene")} ${s.rendered === 1 ? "is" : "are"}`} rendered at this size${todo ? " already" : ""}.`));
    if (s.stale.length) lines.push(h("div", { class: "muted small" },
      `${many(s.stale.length, "3D scene")} ${s.stale.length === 1 ? "is" : "are"} out of date in the edit and scaled up (${s.stale.map(x => `${x.name}: ${x.why}`).join("; ")}). Render ${s.stale.length === 1 ? "it" : "them"} in the Editor first.`));
    out.push(h("div", { class: "ed-export-3d" }, lines));
    return out;
  }

  // What will be scaled up (docs/HIDEF_PLAN.md D4): each picture and clip that is smaller than this export needs
  exportScaled(m) {
    const h = this.h, list = (m.est && m.est.scaled) || [];
    if (!list.length) return null;
    const words = { picture: "picture", clip: "clip", "3D scene": "3D scene", character: "character", chart: "chart", drawing: "drawing" }, counts = {};
    for (const e of list) counts[e.kind] = (counts[e.kind] || 0) + 1;
    const parts = Object.keys(words).filter(k => counts[k]).map(k => `${counts[k]} ${words[k]}${counts[k] === 1 ? "" : "s"}`);
    const said = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
    return h("details", { class: "ed-export-scaled muted small" },
      h("summary", {}, `${said} ${list.length === 1 ? "is" : "are"} smaller than this size needs and will be scaled up.`),
      h("ul", {}, list.map(e => h("li", {}, e.kind === "character"
        ? `${e.name || "A character"} · its parts are shown at up to ${e.by}× their size`
        : `${e.name || `A ${e.kind}`} · ${e.kind} · ${e.width}×${e.height} · shown at ${e.by}× its size`))));
  }

  exportSummary(m) {
    const [W, H] = this.exportPixels(m);
    const sel = this.sel ? this.clip(this.sel) : null;
    const frames = m.phase === "done" && m.result && m.result.frames ? m.result.frames : m.range === "clip" && sel ? sel.len : this.length();
    const codec = m.phase === "done" && m.result ? m.result.codec : m.codec;   // (said when it is not H.264)
    return `${W}×${H} MP4${codec && codec !== "h264" ? ` (${this.codecLabel(codec)})` : ""} · ${FPS} fps · ${timecode(frames)} · captions ${m.captions ? "burned in" : "off"}`;
  }

  exportDialog(m, close) {
    const h = this.h, sel = this.sel ? this.clip(this.sel) : null;
    const seg = (key, options) => h("div", { class: "seg" }, options.map(([v, label, disabled]) =>
      h("button", { type: "button", class: m[key] === v ? "active" : "", disabled: !!disabled, "aria-pressed": String(m[key] === v),
        onclick: () => {
          if (m[key] === v) return;
          m[key] = v;
          if (key === "size") this.chosenSize[m.layout] = v;      // (kept for this visit; an export's record keeps it for later ones)
          if (key === "codec") this.chosenCodec = v;
          if (key === "layout") m.size = this.exportSizeFor(v);   // (each layout has its own sizes)
          this.estimateExport(); this.update(["modal"]);          // (asked first: the time of the form before is not shown for this one)
        } }, label)));
    const heading = m.phase === "done" && m.result ? `${m.result.name} is ready` : "Export";
    const sizes = this.exportSizes(m.layout), time = m.phase === "form" ? this.exportTime(m) : null;
    let body;
    if (m.phase === "form") {
      body = [
        h("div", {}, h("div", { class: "muted small" }, "Layout"), seg("layout", [["9:16", "9:16 vertical"], ["16:9", "16:9 landscape"]])),
        sizes.length > 1 ? h("div", { class: "ed-export-size" }, h("div", { class: "muted small" }, "Size"), seg("size", sizes.map(s => [s.id, s.label])),
          m.size !== sizes[0].id ? this.exportMadeOf(m) : null) : null,
        this.codecs.length > 1 ? h("div", { class: "ed-export-codec" }, h("div", { class: "muted small" }, "Format"), seg("codec", this.codecs.map(c => [c.id, c.label])),
          (this.codecs.find(c => c.id === m.codec) || {}).note ? h("div", { class: "muted small" }, this.codecs.find(c => c.id === m.codec).note) : null,
          this.canShow(m.codec) ? null : h("div", { class: "muted small ed-export-noshow" },
            `This browser does not show ${this.codecLabel(m.codec)}: the export can be downloaded and published from here, but not watched here.`)) : null,
        h("div", {}, h("div", { class: "muted small" }, "Range"), seg("range", [["all", "Whole timeline"], ["clip", "Selected clip range", !sel]])),
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: m.captions, onchange: e => { m.captions = e.target.checked; this.estimateExport(); this.update(["modal"]); } }), "Burn in captions"),
        h("div", { class: "muted" }, this.exportSummary(m)),
        time ? h("div", { class: "muted small ed-export-time" }, time) : null,
        this.exportScaled(m),
        this.setupNote("export"),
        m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
        h("button", { class: "primary", disabled: this.setupProblems("export").length > 0, onclick: () => this.runExport() }, `Render revision ${this.rev}`),
        m.exports && m.exports.length ? h("div", { class: "ed-exports" }, h("div", { class: "muted small" }, "Finished exports"),
          ...m.exports.map(e => h("div", { class: "row between" },
            h("span", { class: "small" }, `${e.name} · ${timecode(e.frames || 0)} · ${e.layout}${e.size && e.size !== "1080p" ? ` · ${this.sizeLabel(e.layout, e.size)}` : ""}${e.codec && e.codec !== "h264" ? ` · ${this.codecLabel(e.codec)}` : ""}${e.captions ? " · captions" : ""}`),
            h("button", { class: "small", onclick: () => this.openFinishedExport(m, e) }, "Open")))) : null,
      ];
    } else if (m.phase === "busy") {
      body = m.stops ? [   // the 3D scenes at the export's size, on the renders' own queue: the editor stays free, and it can be stopped
        h("div", { class: "ed-bar-track" }, h("div", { class: "ed-bar-fill", style: `width:${m.pct}%` })),
        h("div", { class: "muted ed-mono" }, `Rendering the 3D scenes for the export · ${m.frames ? `frame ${m.frames[0]} of ${m.frames[1]}` : "starting"}`),
        h("p", { class: "muted small" }, "The export follows by itself when they are rendered. You can close this and go on editing; a 3D scene changed meanwhile is scaled up in this export. Export opens this again."),
        h("div", { class: "row" }, h("button", { onclick: () => this.stopExportRender(m) }, "Stop")),
      ] : [
        h("div", { class: "ed-bar-track" }, h("div", { class: "ed-bar-fill", style: `width:${m.pct}%` })),
        h("div", { class: "muted ed-mono" }, `Rendering a snapshot of revision ${m.rev} · ${m.pct}%`),
        h("p", { class: "muted small" }, "The editor waits while the export runs; your edit is saved."),
      ];
    } else {
      const r = m.result;
      const unplayable = () => { if (!m.unplayable && this.modal === m) { m.unplayable = true; this.update(["modal"]); } };
      body = [
        h("div", { class: "muted" }, `${this.exportSummary(m)}. Later edits do not change this file.`),
        // (an H.265 file in a browser that cannot show it: it plays the sound alone, or nothing; said, so the file is not taken for broken)
        r.video_url ? h("video", { class: "ed-export-video", controls: true, src: r.video_url, preload: "metadata",
          onloadedmetadata: ev => { if (!ev.target.videoWidth) unplayable(); }, onerror: () => unplayable() }) : null,
        m.unplayable ? h("p", { class: "muted small ed-export-unplayable" }, r.codec && r.codec !== "h264"
          ? `This browser does not show ${this.codecLabel(r.codec)} video. The file is whole: download it, or open it in a player that does.`
          : "This browser could not play the file here. Download it to play it.") : null,
        h("div", { class: "ed-export-actions" },
          r.publish && r.publish.status === "uploaded" ? h("a", { class: "btn", href: r.publish.url, target: "_blank", rel: "noopener" }, "On YouTube")
            : h("button", { class: "primary", onclick: () => this.openPublish(r) }, "Publish to YouTube"),
          r.instagram && r.instagram.status === "posted" ? (r.instagram.url ? h("a", { class: "btn", href: r.instagram.url, target: "_blank", rel: "noopener" }, "On Instagram")
            : h("button", { disabled: true, title: `Posted as media ${r.instagram.media_id}` }, "On Instagram"))
            : h("button", { onclick: () => this.openPublish(r, "instagram") }, "Post to Instagram"),
          h("a", { class: "btn", href: r.video_url, download: `${this.slug}-${r.id}.mp4` }, "Download MP4"),
          r.srt_url ? h("a", { class: "btn", href: r.srt_url, download: `${this.slug}-${r.id}.srt` }, "Download captions") : null,
          r.in_library ? h("button", { disabled: true, title: "This render is in the library (the bin's Library tab)" }, "Saved to library")
            : h("button", { disabled: !!m.saving, onclick: () => this.saveRender(m) }, m.saving ? "Saving…" : "Save as reusable clip"),
          r.post_text ? h("button", { onclick: async () => {
            try { await navigator.clipboard.writeText(r.post_text); this.ctx.toast("Post text copied for Reels or TikTok"); }
            catch (e) { this.ctx.toast("Could not copy; the text is shown below", true); m.showPost = true; this.update(["modal"]); }
          } }, "Copy post text") : null),
        m.showPost && r.post_text ? h("pre", {}, r.post_text) : null,
      ];
    }
    return h("div", { class: "ed-dialog", role: "dialog", "aria-label": "Export" },
      h("div", { class: "row between" }, h("h2", {}, heading), h("button", { class: "small", onclick: close }, "Close")),
      ...body);
  }

  async runExport() {
    const m = this.modal;
    if (!m || m.kind !== "export") return;
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was exported."; this.update(["modal"]); return; }
    m.phase = "busy"; m.pct = 0; m.rev = this.rev; m.error = null; m.stops = false; m.frames = null;
    this.busy = "Exporting…";
    this.update(["modal", "bar"]);
    let job;
    try {
      job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`,
        { action: "editor_export", ...this.exportAsked(m) });
    } catch (e) {
      m.phase = "form"; m.error = e.message; this.busy = null;
      this.update(["modal", "bar"]);
      return;
    }
    await this.followExport(m, job);
  }

  // An export's job followed to its end. Asked with its 3D scenes rendered at its size first, it is two jobs: the
  // render (on the renders' queue: the editor stays free meanwhile, and it has a Stop), which names the export it
  // queued when it is done (`then`); and the export itself, as always.
  async followExport(m, job) {
    m.phase = "busy"; m.job = job; m.error = null;
    if (m.rev == null) m.rev = this.rev;
    try {
      for (let first = true; ; first = false) {
        const scenes = !!m.job.stops;
        if (first || m.stops !== scenes) {
          m.stops = scenes; m.pct = 0; m.frames = null;
          this.busy = scenes ? null : "Exporting…";
          this.update(["modal", "bar"]);
        }
        await new Promise(r => setTimeout(r, 1000));
        if (this.modal !== m) break;   // closed meanwhile: the job goes on; the Video tab lists it
        const j = await this.ctx.api("GET", `/api/jobs/${m.job.id}?since=0`);
        if (j.stage && j.stage.of) { m.pct = Math.min(99, Math.round(100 * j.stage.step / j.stage.of)); m.frames = [j.stage.step, j.stage.of]; }
        if (j.status === "done" && j.then) { m.job = { id: j.then }; m.rev = this.rev; continue; }   // the 3D scenes are rendered: the export follows, of the edit as it is now
        if (j.status === "stopped") {
          m.phase = "form"; m.error = "Stopped. The frames rendered so far are kept, and rendering goes on from them the next time.";
          break;
        }
        if (j.status === "done") {
          const list = await this.ctx.api("GET", `/api/projects/${encodeURIComponent(this.slug)}/editor/exports`);
          m.result = list.find(e => e.status === "done") || null;
          if (this.payload.state) this.payload.state.exports = list.filter(e => e.status === "done").length;   // (the bar's Last export)
          m.pct = 100; m.phase = m.result ? "done" : "form";
          if (!m.result) m.error = "The export finished but its record was not found.";
          break;
        }
        if (j.status === "failed") { m.phase = "form"; m.error = `${m.stops ? "Rendering the 3D scenes" : "The export"} failed: ${j.error || "see the Log tab"}`; break; }
        this.update(["modal"]);
      }
    } catch (e) {
      m.phase = "form"; m.error = e.message;
    } finally {
      this.busy = null;
      if (this.modal === m && m.phase === "form") this.estimateExport();   // (what is left to render, now)
      this.update(["modal", "bar"]);
    }
  }

  async stopExportRender(m) {
    if (!m.job) return;
    try { await this.ctx.api("POST", `/api/jobs/${m.job.id}/stop`); } catch (e) { this.ctx.toast(e.message, true); }
  }

  // ---------------------------------------------------------------- the Publish screen (the design's third screen):
  // one finished export to YouTube through the saved sign-in, or to Instagram as a Reel through the token in .env
  // (`to`). The record beside the export (publish.json, or instagram.json) goes through uploading, uploaded or
  // posted, failed or unknown; an unknown answer is settled here against YouTube Studio or the Instagram app.
  async openPublish(r, to = "youtube") {
    this.modal = null;
    if (this.playing) this.togglePlay();
    this.screen = "publish";
    const pub = this.pub = { to, export: r, defaults: null, reel: null, channel: null, account: null, phase: "loading", title: "", description: "",
      vis: "private", when: "", confirmed: false, synthetic: !!r.uses_ai, kids: false, caption: "", feed: true, ai: !!r.uses_ai, error: null, link: "", busy: false, stage: null };
    this.render();
    try {
      const [e, who] = await Promise.all([
        this.ctx.api("GET", `${this.base}/exports/${encodeURIComponent(r.id)}`),
        this.ctx.api("GET", to === "instagram" ? "/api/instagram/account" : "/api/youtube/channel").catch(err => ({ status: "error", message: err.message })),
      ]);
      if (this.pub !== pub) return;
      pub.export = e;
      pub.defaults = e.defaults || { title: "", description: "", format: e.layout === "9:16" ? "YouTube Short" : "YouTube video", synthetic_locked: false };
      pub.title = pub.defaults.title; pub.description = pub.defaults.description;
      this.keptDetails(pub, e);   // (TASK-149) the tags' line, the thumbnail's words and its moment
      pub.synthetic = pub.synthetic || pub.defaults.synthetic_locked;
      pub.kids = !!pub.defaults.kids;   // (ticked for a video under 13)
      pub.reel = e.reel || { caption: e.post_text || "", ai_locked: false, upload: "link", format: "Reel", problems: [] };
      pub.caption = pub.reel.caption || ""; pub.ai = pub.ai || !!pub.reel.ai_locked;
      if (to === "instagram") pub.account = who; else pub.channel = who;
      const rec = this.pubRecord(pub);
      pub.phase = this.publishPhase(rec);
      if (rec && rec.status === "failed") pub.error = `The last ${to === "instagram" ? "post" : "upload"} failed: ${rec.error || "see the Log tab"}`;
    } catch (err) { pub.phase = "form"; pub.error = err.message; }
    if (this.pub !== pub) return;
    this.render();
    if (pub.phase === "busy") this.watchPublish(pub, this.pubRecord(pub).job);   // (its upload is running: follow it)
  }
  pubRecord(pub) { return pub.to === "instagram" ? pub.export.instagram : pub.export.publish; }
  // (TASK-144) "job": the export's upload is running, and the screen follows it. "begun": an upload broke off and
  // can be gone on with. One that can no longer be gone on with is settled against YouTube Studio where its last
  // piece was on its way, and is a plain failure otherwise
  publishPhase(p) {
    if (!p) return "form";
    if (p.status === "uploaded" || p.status === "posted") return "done";
    if (p.job) return "busy";
    if (p.begun) return "interrupted";
    if (p.status === "interrupted") return p.finishing ? "unknown" : "form";
    return ["unknown", "uploading", "processing"].includes(p.status) ? "unknown" : "form";
  }
  closePublish() { this.screen = "editor"; this.pub = null; this.render(); }

  publishScreen() {
    const h = this.h, pub = this.pub, e = pub.export, [W, H] = e.width ? [e.width, e.height] : this.canvases[e.layout] || [0, 0];
    const ig = pub.to === "instagram";
    const format = ig ? (pub.reel ? pub.reel.format : "Reel") : pub.defaults ? pub.defaults.format : e.layout === "9:16" ? "YouTube Short" : "YouTube video";
    const facts = [["Render", `${e.name} · ${W}×${H} MP4${e.codec && e.codec !== "h264" ? ` (${this.codecLabel(e.codec)})` : ""}`], ["Duration", timecode(e.frames || 0)], ["Captions", e.captions ? "Burned in" : "Off"], ["Format", format]];
    const credits = e.credits || [];
    return h("div", { class: "ed-publish" },
      h("div", { class: "ed-publish-head" }, h("strong", {}, "MyVideoGen"), h("span", { class: "muted" }, `${this.ctx.project.title} · Publish`),
        h("span", { class: "grow" }), h("button", { class: "small", disabled: pub.phase === "busy", onclick: () => this.closePublish() }, "Back to editor")),
      h("div", { class: "ed-publish-grid" },
        h("div", { class: "ed-publish-left" },
          h("h2", { class: "ed-start-title" }, ig ? "Post to Instagram as a Reel" : "Publish to YouTube"),
          h("div", { class: "ed-pub-card ed-pub-render" },
            h("div", { class: "ed-pub-thumb" + (e.layout === "9:16" ? " tall" : "") }, e.thumbnail_url ? h("img", { src: e.thumbnail_url, alt: "" }) : null, h("span", { class: "ed-tag" }, `export r${e.rev}`)),
            h("div", { class: "ed-facts" }, facts.map(([a, b]) => h("div", { class: "ed-fact" }, h("span", { class: "muted" }, a), h("span", {}, b))))),
          ig ? null : this.thumbnailCard(pub),
          h("div", { class: "ed-pub-card" }, h("div", { class: "ed-pub-heading" }, "Credits and provenance for media in this export"),
            credits.length ? credits.map(c => h("div", { class: "ed-credit" }, h("span", {}, c.name), h("span", { class: "muted" }, c.credit || c.provenance || "—")))
              : h("p", { class: "muted small" }, "This export uses no media files (titles and captions only)."))),
        h("div", { class: "ed-pub-card ed-pub-form" }, ...(ig ? this.reelForm(pub) : this.publishForm(pub)))));
  }

  // The Reel form: the account the token belongs to (and its posting quota), the caption (the export's post text,
  // 2,200 characters), whether it also shows in the Feed, the AI label (locked on when the export uses AI media),
  // how the video reaches Meta, and what would make Meta refuse the export
  reelForm(pub) {
    const h = this.h, e = pub.export, p = e.instagram, acc = pub.account, ok = !!(acc && acc.status === "ok");
    if (pub.phase === "loading") return [h("p", { class: "muted" }, "Loading…")];
    if (pub.phase === "busy") {
      const st = pub.stage;
      return [
        h("div", { class: "ed-pub-big" }, `Posting ${e.name.toLowerCase()}`),
        h("p", { class: "muted" }, st ? `${st.name}${st.of ? ` · ${Math.min(100, Math.round(100 * st.step / st.of))}%` : ""}` : "Starting…"),
        h("p", { class: "muted" }, "The provider response is recorded so a retry can be reconciled before another post is attempted."),
        h("p", { class: "muted small" }, "The editor waits while the post runs; your edit is saved. Instagram processes the video after the upload, which can take a few minutes.")];
    }
    if (pub.phase === "done" && p) return [
      h("div", { class: "ed-pub-big" }, "Posted as a Reel"),
      h("p", { class: "muted" }, `${e.name} is on Instagram${p.account ? ` as @${p.account}` : ""}. The editable project stays available for revisions.`),
      p.url ? h("a", { href: p.url, target: "_blank", rel: "noopener" }, p.url)
        : h("p", { class: "muted small" }, `Instagram gave no link; the Reel is on the account as media ${p.media_id || "?"}.`),
      h("button", { onclick: () => this.closePublish() }, "Back to editor")];
    if (pub.phase === "unknown" && p) return [
      h("div", { class: "ed-pub-big" }, "The post's answer never came"),
      h("p", { class: "muted" }, `${e.name} may or may not be on Instagram${p.error ? ` (${p.error})` : ""}. Open Instagram before another attempt.`),
      h("label", {}, h("div", { class: "muted small" }, "The Reel's link on Instagram, if it is there"),
        h("input", { value: pub.link, placeholder: "https://www.instagram.com/reel/…", oninput: ev => { pub.link = ev.target.value; this.render(); } })),
      pub.error ? h("p", { class: "ed-state bad" }, pub.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { disabled: !!pub.busy, onclick: () => this.resolvePublish("") }, "Not on Instagram"),
        h("button", { class: "primary", disabled: !!pub.busy || !pub.link.trim(), onclick: () => this.resolvePublish(pub.link) }, "Mark as posted"))];
    const reel = pub.reel || {}, setup = this.setupProblems("instagram"), problems = reel.problems || [];
    const locked = !!reel.ai_locked;
    const count = h("span", { class: "muted small ed-mono" }, `${pub.caption.length}/2200`);
    const disabled = !ok || setup.length > 0 || problems.length > 0;
    return [
      this.setupNote("instagram"),
      h("div", {}, h("div", { class: "muted small" }, "Account"),
        h("div", { class: "ed-channel" }, ok ? [h("strong", {}, `@${acc.username}`),
          h("span", { class: "muted" }, acc.quota_total != null ? `Connected · ${acc.quota_usage || 0} of ${acc.quota_total} API posts used today` : "Connected")]
          : h("span", { class: "ed-state bad" }, acc ? acc.message : "Checking the Instagram account…"))),
      h("label", {}, h("div", { class: "row between" }, h("span", { class: "muted small" }, "Caption"), count),
        h("textarea", { rows: 8, maxlength: 2200, oninput: ev => { pub.caption = ev.target.value; count.textContent = `${pub.caption.length}/2200`; } }, pub.caption)),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: pub.feed, onchange: ev => { pub.feed = ev.target.checked; } }),
        h("span", {}, "Also show it in the Feed, not only in the Reels tab.")),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: pub.ai, disabled: locked, onchange: ev => { pub.ai = ev.target.checked; } }),
        h("span", {}, locked ? "Label it as AI-generated. This export uses AI-generated media." : "Label it as AI-generated.")),
      h("p", { class: "muted small" }, reel.upload === "resumable" ? "The video is uploaded from this computer."
        : "Instagram fetches the video from a link: the export is put on fal.ai's storage first."),
      problems.length ? h("p", { class: "ed-state bad" }, problems.join(" ")) : null,
      pub.error ? h("p", { class: "ed-state bad" }, pub.error) : null,
      h("button", { class: "primary", disabled, onclick: () => this.runPublish() }, "Post the Reel"),
    ];
  }

  publishForm(pub) {
    const h = this.h, e = pub.export, p = e.publish;
    if (pub.phase === "loading") return [h("p", { class: "muted" }, "Loading…")];
    if (pub.phase === "busy") {   // (TASK-144) how far the upload is, as its job says it after every piece
      const st = pub.stage, pct = st && st.of ? Math.min(100, Math.round(100 * st.step / st.of)) : 0;
      return [
        h("div", { class: "ed-pub-big" }, `Uploading ${e.name.toLowerCase()}`),
        h("p", { class: "muted ed-pub-progress", role: "status" }, st ? `${st.detail || st.name} · ${pct}%` : "Starting…"),
        st ? h("progress", { class: "ed-pub-bar", max: 100, value: pct, "aria-label": "Upload progress" }) : null,
        h("p", { class: "muted" }, "The video goes to YouTube in pieces. When the connection breaks, the upload tries again by itself and goes on from where it was."),
        h("p", { class: "muted small" }, "The editor waits while the upload runs; your edit is saved.")];
    }
    if (pub.phase === "interrupted" && p) {   // an upload that broke off: YouTube keeps what it was sent
      const b = p.begun, how = p.publish_at ? "scheduled" : p.privacy;
      return [
        h("div", { class: "ed-pub-big" }, "The upload stopped part-way"),
        h("p", { class: "muted" }, p.status === "interrupted" && p.error ? p.error : "An upload of this export was begun and did not finish: the app was closed while it ran."),
        h("p", { class: "ed-pub-begun" }, `YouTube keeps what it was sent: ${b.words}. Going on sends the rest, with the details the upload was begun with (“${p.title}”, ${how}).`),
        b.restart ? null : h("p", { class: "muted small" }, "Other details can be chosen only after that: the video may have reached YouTube whole, and going on asks YouTube first."),
        pub.error ? h("p", { class: "ed-state bad" }, pub.error) : null,
        h("div", { class: "ed-actions-end" },
          b.restart ? h("button", { onclick: () => { pub.phase = "form"; pub.error = null; this.render(); } }, "Start again with other details") : null,
          h("button", { class: "primary", onclick: () => this.runPublish(true) }, "Go on with the upload"))];
    }
    if (pub.phase === "done" && p) return [
      h("div", { class: "ed-pub-big" }, p.publish_at ? "Scheduled" : `Uploaded as ${p.privacy}`),
      h("p", { class: "muted" }, `${e.name} is on ${p.channel || "your channel"}. The editable project stays available for revisions.`),
      p.publish_at ? h("p", { class: "muted small" }, `Private until ${new Date(p.publish_at).toLocaleString()}, then public.`) : null,
      h("a", { href: p.url, target: "_blank", rel: "noopener" }, p.url),
      h("button", { onclick: () => this.closePublish() }, "Back to editor")];
    if (pub.phase === "unknown" && p) return [
      h("div", { class: "ed-pub-big" }, "The upload's answer never came"),
      h("p", { class: "muted" }, `${e.name} may or may not be on YouTube${p.error ? ` (${p.error})` : ""}. Check YouTube Studio before another attempt.`),
      h("label", {}, h("div", { class: "muted small" }, "Its link in YouTube Studio, if it is there"),
        h("input", { value: pub.link, placeholder: "https://youtu.be/…", oninput: ev => { pub.link = ev.target.value; this.render(); } })),
      pub.error ? h("p", { class: "ed-state bad" }, pub.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { disabled: !!pub.busy, onclick: () => this.resolvePublish("") }, "Not on YouTube"),
        h("button", { class: "primary", disabled: !!pub.busy || !pub.link.trim(), onclick: () => this.resolvePublish(pub.link) }, "Mark as uploaded"))];
    const ch = pub.channel, ok = !!(ch && ch.status === "ok");
    const locked = !!(pub.defaults && pub.defaults.synthetic_locked);
    const needsConfirm = pub.vis === "public" || pub.vis === "scheduled";
    const seg = h("div", { class: "seg ed-seg-fill" }, [["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"], ["scheduled", "Scheduled"]].map(([v, label]) =>
      h("button", { type: "button", class: pub.vis === v ? "active" : "", "aria-pressed": String(pub.vis === v), onclick: () => { pub.vis = v; pub.confirmed = false; this.render(); } }, label)));
    const setup = this.setupProblems("publish");
    const disabled = !!pub.describing || !ok || setup.length > 0 || (needsConfirm && !pub.confirmed) || (pub.vis === "scheduled" && !pub.when) || !pub.title.trim();
    return [
      this.setupNote("publish"),
      h("div", {}, h("div", { class: "muted small" }, "Channel"),
        h("div", { class: "ed-channel" }, ok ? [h("strong", {}, ch.title), h("span", { class: "muted" }, "Connected")]
          : h("span", { class: "ed-state bad" }, ch ? ch.message : "Checking the YouTube sign-in…"))),
      h("label", {}, h("div", { class: "muted small" }, "Title"), h("input", { class: "ed-pub-title", value: pub.title, maxlength: 100, oninput: ev => { pub.title = ev.target.value; this.typing(pub, "title"); },
        onchange: () => { this.typing(pub, "title", false); this.keepDetails({ title: pub.title }); } })),
      h("label", {}, h("div", { class: "muted small" }, "Description"), h("textarea", { class: "ed-pub-description", rows: descriptionRows(pub.description), oninput: ev => { pub.description = ev.target.value; this.typing(pub, "description"); },
        onchange: () => { this.typing(pub, "description", false); this.keepDetails({ description: pub.description }); } }, pub.description)),
      // TASK-110: Claude writes it as YouTube shows one, from what this export says and shows (paid: it asks first)
      h("div", { class: "row" },
        h("button", { type: "button", class: "ed-describe", disabled: !!pub.describing,
          title: "A first line that says what the video is about, what it covers, the points it explains, your closing line and hashtags",
          onclick: () => this.describeExport() }, pub.describing ? "Writing…" : pub.defaults && pub.defaults.written ? "Write again with Claude" : "Write with Claude"),
        h("span", { class: "muted small", style: "flex:1;min-width:0" },
          "From what this export says and shows, as YouTube shows a description: a first line, what it covers, its points, your closing line and hashtags (Settings → Description). The credits and disclosures stay.")),
      h("label", {}, h("div", { class: "muted small" }, e.layout === "9:16" ? "Tags (comma separated; a Short also gets the tag Shorts)" : "Tags (comma separated)"),
        h("input", { class: "ed-pub-tags", value: pub.tags || "", oninput: ev => { pub.tags = ev.target.value; this.typing(pub, "tags"); },
          onchange: ev => { this.typing(pub, "tags", false); this.keepTags(ev.target); } })),
      this.episodeOffer(pub),
      h("p", { class: "muted small ed-pub-kept" }, "The title, the description and the tags are kept with this edit as you change them: its next export starts with them."),
      h("div", {}, h("div", { class: "muted small" }, "Visibility"), seg),
      pub.vis === "scheduled" ? h("label", {}, h("div", { class: "muted small" }, "Goes public at (your local time)"),
        h("input", { type: "datetime-local", value: pub.when, onchange: ev => { pub.when = ev.target.value; this.render(); } })) : null,
      needsConfirm ? h("label", { class: "ed-confirm" }, h("input", { type: "checkbox", checked: pub.confirmed, onchange: ev => { pub.confirmed = ev.target.checked; this.render(); } }),
        h("span", {}, pub.vis === "public" ? "I confirm this video will be visible to everyone as soon as it uploads." : "I confirm this video will go public at the scheduled time.")) : null,
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: pub.synthetic, disabled: locked, onchange: ev => { pub.synthetic = ev.target.checked; } }),
        h("span", {}, locked ? "Disclose altered or synthetic content. This export uses AI-generated media." : "Disclose altered or synthetic content.")),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: pub.kids, onchange: ev => { pub.kids = ev.target.checked; } }),
        h("span", {}, "Made for kids. YouTube requires it for a video made for children; it turns off comments and personalised ads on it.")),
      // (TASK-144) the file's size and about how long its upload takes, from the last upload's own speed
      e.upload ? h("p", { class: "muted small ed-pub-size" }, e.upload.begun
        ? `An upload of this file broke off after ${e.upload.begun.words}: with the same details it goes on from there, and with other details the whole file (${e.upload.size}) is sent again.`
        : `The file is ${e.upload.words}. It goes to YouTube in pieces: its progress is shown, and an upload that breaks off goes on from where it was.`) : null,
      pub.error ? h("p", { class: "ed-state bad" }, pub.error) : null,
      h("button", { class: "primary", disabled, onclick: () => this.runPublish() }, pub.vis === "scheduled" ? "Schedule the upload" : `Upload as ${pub.vis}`),
    ];
  }

  // `resume` (TASK-144): go on with the upload that broke off, with the details it was begun with
  async runPublish(resume = false) {
    const pub = this.pub, was = resume ? "interrupted" : "form";
    if (!pub || pub.phase !== was) return;
    const ig = pub.to === "instagram";
    const body = resume ? { action: "editor_publish", export: pub.export.id, resume: true } : ig
      ? { action: "editor_instagram", export: pub.export.id, caption: pub.caption, share_to_feed: pub.feed, ai: pub.ai,
        account: pub.account && pub.account.status === "ok" ? pub.account.username : null }
      : { action: "editor_publish", export: pub.export.id, title: pub.title, description: pub.description, tags: tagList(pub.tags),
        privacy: pub.vis === "scheduled" ? "public" : pub.vis, confirm: pub.confirmed, synthetic: pub.synthetic, kids: pub.kids,
        channel: pub.channel && pub.channel.status === "ok" ? pub.channel.title : null };
    if (!resume && !ig && pub.vis === "scheduled") {
      const when = pub.when ? new Date(pub.when) : null;
      if (!when || isNaN(when)) { pub.error = "Choose when the video goes public"; this.render(); return; }
      body.publish_at = when.toISOString();
    }
    pub.phase = "busy"; pub.error = null; pub.stage = null;
    this.busy = ig ? "Posting…" : "Publishing…";
    this.render();
    try {
      const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, body);
      await this.followPublish(pub, job.id);
    } catch (err) { pub.phase = was; pub.error = err.message; }
    finally { this.busy = null; if (this.pub === pub) this.render(); else this.update(["bar"]); }
  }

  // Follow a publish job to its end: how far it is while it runs (an upload's pieces; for Instagram the upload,
  // then Meta's processing), then the phase the export's record says
  async followPublish(pub, id) {
    const ig = pub.to === "instagram";
    for (;;) {
      await new Promise(r => setTimeout(r, 1000));
      if (this.pub !== pub) break;
      const j = await this.ctx.api("GET", `/api/jobs/${id}?since=0`);
      if (j.status === "done" || j.status === "failed") {
        const e = await this.ctx.api("GET", `${this.base}/exports/${encodeURIComponent(pub.export.id)}`);
        pub.export = e;
        pub.phase = this.publishPhase(this.pubRecord(pub));
        if (j.status === "failed" && pub.phase === "form") pub.error = `The ${ig ? "post" : "upload"} failed: ${j.error || "see the Log tab"}`;
        break;
      }
      const was = pub.stage || {};
      if (j.stage && (ig || j.stage.percent) && (was.name !== j.stage.name || was.step !== j.stage.step || was.detail !== j.stage.detail)) { pub.stage = j.stage; this.render(); }
    }
  }

  // (TASK-144) The Publish screen was opened while the export's upload runs (the page was loaded again, say): it
  // follows the job as the screen that started it does
  async watchPublish(pub, id) {
    this.busy = "Publishing…";
    try { await this.followPublish(pub, id); }
    catch (err) { pub.phase = "form"; pub.error = err.message; }
    finally { this.busy = null; if (this.pub === pub) this.render(); else this.update(["bar"]); }
  }

  // (TASK-144) The export's upload was started outside this screen while it is open (the failure's "Try again"
  // above it): the screen follows that job, where it would go on offering an upload that is running already
  publishStarted(job, exportId) {
    const pub = this.pub;
    if (!pub || pub.to === "instagram" || !pub.export || pub.export.id !== exportId || !["form", "interrupted", "unknown"].includes(pub.phase)) return;
    pub.phase = "busy"; pub.error = null; pub.stage = null;
    this.render();
    this.watchPublish(pub, job.id);
  }

  // Claude writes the export's description as YouTube shows one (TASK-110): the estimate asks first, then the job
  // runs, and the form takes the text when it is done
  async describeExport() {
    const pub = this.pub;
    if (!pub || pub.phase !== "form" || pub.describing) return;
    const slug = encodeURIComponent(this.slug), body = { action: "editor_describe", export: pub.export.id };
    pub.error = null;
    try {
      const est = await this.ctx.api("POST", `/api/projects/${slug}/estimate`, body);
      const replace = pub.description.trim() ? "Replace this description with one Claude writes from what the export says and shows?" : "";
      const uses = est.items && est.items.length ? `This uses:\n${est.text}${replace ? "" : "\n\nContinue?"}` : "";
      const asked = [replace, uses].filter(Boolean).join("\n\n");
      if (this.pub !== pub || (asked && !confirm(asked))) return;
      pub.describing = true; this.render();
      const job = await this.ctx.api("POST", `/api/projects/${slug}/jobs`, body);
      for (;;) {
        await new Promise(r => setTimeout(r, 1000));
        if (this.pub !== pub) return;
        const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
        if (j.status === "failed") { pub.error = `The description could not be written: ${j.error || "see the Log tab"}`; break; }
        if (j.status === "done") {
          const e = await this.ctx.api("GET", `${this.base}/exports/${encodeURIComponent(pub.export.id)}`);
          if (this.pub !== pub) return;
          if (e.defaults) { pub.defaults = e.defaults; pub.description = e.defaults.description; this.typing(pub, "description", false); }
          if (e.details) pub.details = e.details;   // (it is the edit's description from now on: TASK-149)
          this.ctx.toast("Claude wrote the description: read it before you upload");
          break;
        }
      }
    } catch (err) { pub.error = err.message; }
    finally { pub.describing = false; if (this.pub === pub) this.render(); }
  }

  // ---------------------------------------------------------------- an edit's own details (TASK-149): the title, the
  // description, the tags and the thumbnail's words and moment are kept with the edit, as a script keeps a scripted
  // video's, so every export's Publish screen starts with them
  keptDetails(pub, e) {
    pub.details = e.details || pub.details || {};
    pub.tags = tagLine(e.defaults ? e.defaults.tags : [], e.layout);
    pub.thumbText = pub.details.thumbnail_text || "";
    pub.thumbAt = pub.details.thumbnail_at ?? null;
  }

  // A field is kept as it is left. When the form is drawn again before that (the channel's answer arrives, a
  // thumbnail is made), the field goes and its `change` never comes: so what is typed and not yet kept is marked,
  // and kept before a redraw
  typing(pub, key, on = true) { pub.typed = { ...(pub.typed || {}), [key]: on }; }
  keepTyped(pub) {
    const t = pub.typed;
    if (!t || pub.phase !== "form" || !(t.title || t.description || t.tags)) return;
    pub.typed = null;
    this.keepDetails({ ...(t.title ? { title: pub.title } : {}), ...(t.description ? { description: pub.description } : {}),
      ...(t.tags ? { tags: tagList(pub.tags) } : {}) });
  }

  // Kept as the field is left; nothing is drawn again, so the typing elsewhere goes on. True when it was kept
  async keepDetails(changes) {
    const pub = this.pub;
    if (!pub || pub.phase !== "form") return false;
    try {
      const r = await this.ctx.api("PUT", `${this.base}/details`, { ...changes, export: pub.export.id });
      if (this.pub === pub && r && r.details) pub.details = r.details;
      return true;
    } catch (err) { this.ctx.toast(`Not kept with the edit: ${err.message}`, true); return false; }
  }

  // The line of tags reads as it was kept (tidied, none twice) once the field is left
  async keepTags(field) {
    const pub = this.pub, typed = pub.tags;
    const kept = await this.keepDetails({ tags: tagList(typed) });
    if (!kept || this.pub !== pub || pub.tags !== typed) return;   // (refused, left, or typed in again meanwhile)
    pub.tags = (pub.details.tags || []).join(", ");
    field.value = pub.tags;
  }

  // The export's thumbnail, made and changed as a scripted video's is: the picture the upload sets, the words on it
  // and the moment it is taken from; Save and update makes it again (free: FFmpeg reads one frame)
  thumbnailCard(pub) {
    const h = this.h, e = pub.export, th = e.thumbnail;
    if (!th || pub.phase === "loading") return null;
    const form = pub.phase === "form";
    // (None: a third of the way in, where an export takes its frame. A moment the edit keeps for a longer export
    // is shown where this one has it, at its end, as its picture is taken; what is kept stays until the slider moves)
    const at = Math.min(pub.thumbAt ?? Math.round(th.length / 3 * 10) / 10, th.length);
    const when = h("span", { class: "ed-mono ed-thumb-when" }, momentText(at));
    return h("div", { class: "ed-pub-card ed-pub-thumbnail" },
      h("div", { class: "ed-pub-heading" }, "Thumbnail"),
      e.thumbnail_url ? h("img", { class: "ed-thumb-big" + (e.layout === "9:16" ? " tall" : ""), src: e.thumbnail_url, alt: "This export's thumbnail" })
        : h("p", { class: "muted small" }, "This export has no thumbnail picture yet."),
      form && th.outdated ? h("div", { class: "ed-state ed-thumb-outdated" }, `Update the thumbnail to include: ${th.changes.join(" · ")}`) : null,
      form ? [
        h("label", {}, h("div", { class: "muted small" }, "Thumbnail text (2-5 words; empty for the frame alone)"),
          h("input", { class: "ed-thumb-text", value: pub.thumbText || "", maxlength: 60, oninput: ev => { pub.thumbText = ev.target.value; } })),
        h("label", {}, h("div", { class: "muted small" }, "Taken at ", when, pub.thumbAt == null ? " (a third of the way in)" : ""),
          h("input", { class: "ed-thumb-at", type: "range", min: 0, max: th.length, step: 0.1, value: at,
            oninput: ev => { pub.thumbAt = Number(ev.target.value); when.textContent = momentText(pub.thumbAt); } })),
        h("div", { class: "row" },
          h("button", { type: "button", class: "ed-thumb-update", disabled: !!pub.thumbBusy || this.setupProblems("export").length > 0,
            onclick: () => this.updateThumbnail() }, pub.thumbBusy ? "Updating…" : "Save and update"),
          pub.thumbAt != null ? h("button", { type: "button", class: "small ed-thumb-third", disabled: !!pub.thumbBusy,
            onclick: () => { pub.thumbAt = null; this.render(); } }, "A third of the way in") : null),
        h("p", { class: "muted small" }, "Kept with this edit: its next export gets the same words at the same moment. The upload sets it as the video's thumbnail."),
      ] : null);
  }

  async updateThumbnail() {
    const pub = this.pub;
    if (!pub || pub.phase !== "form" || pub.thumbBusy) return;
    pub.thumbBusy = true; pub.error = null;
    this.render();
    try {
      const e = await this.ctx.api("POST", `${this.base}/exports/${encodeURIComponent(pub.export.id)}/thumbnail`, { text: pub.thumbText || "", at: pub.thumbAt ?? null });
      if (this.pub !== pub) return;
      pub.export = e;
      pub.details = e.details || pub.details;
      pub.thumbText = pub.details.thumbnail_text || ""; pub.thumbAt = pub.details.thumbnail_at ?? null;
      this.ctx.toast("Thumbnail updated");
    } catch (err) { pub.error = err.message; }
    finally { pub.thumbBusy = false; if (this.pub === pub) this.render(); }
  }

  // An episode of a series can be named in the title and the description when the creator asks (the Script tab's
  // offer for a scripted video: TASK-148), and what is added is kept with the edit like any other change
  episodeOffer(pub) {
    const h = this.h, s = this.ctx.episode ? this.ctx.episode() : null, E = this.ctx.seriesLogic ? this.ctx.seriesLogic() : null;
    if (!s || !E) return null;
    const title = E.episodeTitle(pub.title, s), description = E.withEpisodeLine(pub.description, s);
    const titled = E.namesEpisode(pub.title, s);
    const note = titled && description == null ? " Its title and its description say so."
      : !title && !titled ? " With it the title would be longer than 100 characters." : "";
    // (what is added is worked out at the click: the fields may have been typed in since the form was drawn)
    const add = (key, to) => () => {
      const text = to(pub[key], s);
      if (text != null) { pub[key] = text; this.keepDetails({ [key]: text }); }
      this.render();
    };
    return h("div", { class: "row ed-pub-episode" },
      h("span", { class: "muted small", style: "flex:1;min-width:0" }, `This video is ${s.label} of “${s.name}”.${note}`),
      title ? h("button", { type: "button", class: "small ed-episode-title", title: `Adds to the title: ${title.slice(pub.title.length)}`,
        onclick: add("title", E.episodeTitle) }, "Add to the title") : null,
      description != null ? h("button", { type: "button", class: "small ed-episode-description", title: `Adds the line: ${E.episodeLine(s)}`,
        onclick: add("description", E.withEpisodeLine) }, "Add to the description") : null);
  }

  async resolvePublish(link) {
    const pub = this.pub;
    if (!pub || pub.busy) return;
    const ig = pub.to === "instagram";
    if (!link.trim() && !confirm(ig ? "Mark this post as not on Instagram? Open Instagram first: if the Reel is there, posting again makes a second copy."
      : "Mark this upload as not on YouTube? Check YouTube Studio first: if the export is there, uploading again makes a second copy.")) return;
    pub.busy = true; pub.error = null; this.render();
    try {
      const e = await this.ctx.api("POST", `${this.base}/exports/${encodeURIComponent(pub.export.id)}/${ig ? "instagram/resolve" : "resolve"}`, { url: link.trim() });
      pub.export = e; pub.phase = this.publishPhase(this.pubRecord(pub));
      if (pub.phase === "form") this.ctx.toast(ig ? "Marked as not on Instagram; you can post again" : "Marked as not on YouTube; you can upload again");
    } catch (err) { pub.error = err.message; }
    finally { pub.busy = false; if (this.pub === pub) this.render(); }
  }

  // Save as reusable clip: the finished export (picture and sound) goes into the shared library with the credits
  // of the clips it contains; the button then reads Saved to library
  async saveRender(m) {
    const r = m.result;
    if (!r || m.saving) return;
    m.saving = true; this.update(["modal"]);
    try {
      const reply = await this.ctx.api("POST", "/api/library", { project: this.slug, export: r.id });
      m.result = { ...r, ...reply.export };
      this.library = reply.library.items;
      this.ctx.toast(`${reply.item.name} saved to the library`);
    } catch (e) { this.ctx.toast(e.message, true); }
    finally { m.saving = false; this.update(["modal", "bin"]); }
  }

  // ---------------------------------------------------------------- the Generate dialog: stills or clips from a
  // prompt in the video's style, a character from its description (drawn on a plain background and cut out of it,
  // TASK-092), or a picture of the edit animated, through the editor_generate job (webui.py). The takes come back
  // as assets whose provenance names the job (a character's cut-outs: prov.cutout.job), to tick and insert.
  openGenerate(source = null) {
    if (!this.doc) return;
    const a = source ? this.doc.assets[source] : null;
    if (source && (!a || a.kind !== "image")) { this.ctx.toast("Only a picture can be animated", true); return; }
    this.modal = { kind: "gen", phase: "form", source, sourceName: a ? a.name : null, output: "still", style: this.doc.style.preset,
      prompt: "", takes: 3, name: "", library: true, estimate: null, error: null, stage: null, job: null, takeIds: [], picked: {} };
    this.update(["modal"]);
    this.estimateGen();
  }
  genKind(m) { return m.source ? "animate" : m.output === "clip" || m.output === "character" ? m.output : "still"; }

  async estimateGen() {
    const m = this.modal;
    if (!m || m.kind !== "gen") return;
    const asked = { kind: this.genKind(m), takes: m.takes };
    m.estimate = null;
    try {
      const est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_generate", ...asked });
      if (this.modal === m && this.genKind(m) === asked.kind && m.takes === asked.takes) m.estimate = est;
    } catch (e) { if (this.modal === m) m.estimate = { error: e.message }; }
    if (this.modal === m) this.update(["modal"]);
  }

  // The style is the video's (the next request starts from it); Custom's text too
  setStyle(style) {
    const m = this.modal;
    if (m && m.kind === "gen") m.style = style;
    if (this.doc.style.preset !== style) this.commit(d => { d.style.preset = style; }, false, []);
    this.update(["modal"]);
  }
  setCustomStyle(text) {
    const value = text.trim().slice(0, 500);
    if (this.doc.style.custom !== value) this.commit(d => { d.style.custom = value; }, false, []);
    this.update(["modal"]);
  }

  genDialog(m, close) {
    const h = this.h, settings = (this.ctx.status && this.ctx.status.settings) || {};
    const seg = (key, options, onpick) => h("div", { class: "seg ed-seg-fill" }, options.map(([v, label]) =>
      h("button", { type: "button", class: m[key] === v ? "active" : "", "aria-pressed": String(m[key] === v), onclick: () => onpick(v) }, label)));
    const fact = (a, b) => h("div", { class: "ed-fact" }, h("span", { class: "muted" }, a), h("span", {}, b));
    const kind = this.genKind(m);
    const model = kind === "animate" ? settings.AI_ANIMATE_MODEL : kind === "clip" ? settings.AI_VIDEO_MODEL
      : kind === "character" ? [settings.AI_IMAGE_MODEL, settings.AI_REMOVE_BG_MODEL].filter(Boolean).join(", then ") : settings.AI_IMAGE_MODEL;
    const styles = (this.payload && this.payload.styles) || {};
    const guidance = m.style === "custom" ? this.doc.style.custom : ((styles[m.style] || {}).text || "");
    const heading = m.source ? `Animate ${m.sourceName}` : "Generate with AI";
    const est = m.estimate, cost = est && !est.error ? `$${(est.usd || 0).toFixed(2)}` : "…";
    const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
    let body;
    if (m.phase === "form") {
      body = [
        h("div", {}, h("div", { class: "muted small" }, "Style"), seg("style", STYLES, v => this.setStyle(v))),
        m.style === "custom" ? h("textarea", { rows: 2, placeholder: "What every picture of this video should look like", value: this.doc.style.custom,
          onchange: e => this.setCustomStyle(e.target.value) }) : null,
        m.source ? null : h("div", {}, h("div", { class: "muted small" }, "Output"),
          seg("output", [["still", "Still image"], ["clip", "Short clip"], ["character", "Character"]], v => {
            m.output = v; if (v === "character") m.takes = 1; this.update(["modal"]); this.estimateGen(); })),
        kind === "character" ? h("div", {}, h("div", { class: "muted small" }, "Name (the name its lines use in a script or storyboard)"),
          h("input", { type: "text", maxlength: 40, value: m.name, placeholder: "Leo", "aria-label": "Character name", oninput: e => { m.name = e.target.value; } })) : null,
        h("div", {}, h("div", { class: "muted small" }, m.source ? "How it should move" : kind === "character" ? "What it looks like" : "Prompt"),
          h("textarea", { rows: 3, value: m.prompt, placeholder: m.source ? "Empty: a slow, steady push-in with gentle motion"
            : kind === "character" ? "A cheerful 8-year-old boy with curly brown hair, a red T-shirt with a rocket on it, blue shorts and white sneakers"
            : "A wide Martian plain at dusk with rust-coloured dunes",
            oninput: e => { m.prompt = e.target.value; } }),
          kind === "character" ? h("div", { class: "muted small" }, "Drawn alone, whole and facing you on a plain background (Settings, Editor), then cut out of it, so it stands on any scene. It is one picture: its mouth does not move and it has no poses. For a character that talks, ask the Assistant to draw it.") : null,
          m.source ? null : h("div", { class: "muted small" }, guidance ? `Project style adds: ${guidance}` : "The Custom style adds nothing until you write it above.")),
        kind === "character" ? h("label", { class: "row" }, h("input", { type: "checkbox", checked: m.library, onchange: e => { m.library = e.target.checked; } }),
          "Keep it in the library for the next videos") : null,
        h("div", {}, h("div", { class: "muted small" }, "Takes"), seg("takes", [[1, "1"], [2, "2"], [3, "3"]], v => { m.takes = v; this.update(["modal"]); this.estimateGen(); })),
        h("div", { class: "ed-facts ed-gen-facts" },
          fact("Provider", `fal.ai · ${model || "the model set in Settings"}`),
          fact("Source", m.source ? `${m.sourceName} (still)` : "Text prompt"),
          m.source ? h("div", { class: "muted small" }, "The picture is fitted to the model first: transparency on white, enlarged to at least 300 px a side, white margins past 2.5:1, at most 1920 wide.") : null,
          fact("Expected output", kind === "still" ? `${plural(m.takes, "still")} · 16:9`
            : kind === "character" ? `${plural(m.takes, "character")} · transparent PNG, cut out` : `${plural(m.takes, "take")} · 5 s each · silent`),
          h("div", { class: "ed-fact" }, h("span", { class: "muted" }, "Estimated cost"), h("strong", { class: "ed-cost" }, cost),
            h("span", { class: "muted small" }, est && !est.error && est.spent != null ? `Spent in this project: $${est.spent.toFixed(2)}` : ""))),
        est && est.error ? h("p", { class: "ed-state bad" }, `The estimate could not load (${est.error}).`) : null,
        this.setupNote("generate"),
        m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
        h("button", { class: "primary", disabled: !est || !!est.error || this.setupProblems("generate").length > 0, onclick: () => this.runGenerate() }, `Confirm ${cost} and generate`),
      ];
    } else if (m.phase === "busy") {
      body = [
        h("p", { class: "muted" }, m.stage ? `${m.stage}…` : "Generation job running. Takes appear here when it completes."),
        h("p", { class: "muted small" }, "A clip can take fal.ai a few minutes. Closing this keeps the job running; its takes still join Project media."),
      ];
    } else {
      const n = m.takeIds.filter(id => m.picked[id]).length;
      body = [
        h("p", { class: "muted" }, kind === "character"
          ? `Tick the take to put on Characters at the playhead. Every take is kept in Project media${m.library ? " and the library" : ""}, cut out, with its name.`
          : "Preview the takes and tick the ones to insert at the playhead. Every take is kept in Project media with its settings."),
        h("div", { class: "ed-takes" }, m.takeIds.map((id, i) => {
          const a = this.doc.assets[id], url = this.urls[id] || {};
          if (!a) return null;
          return h("button", { type: "button", class: "ed-take" + (m.picked[id] ? " on" : ""), "aria-pressed": String(!!m.picked[id]),
            onclick: () => { m.picked[id] = !m.picked[id]; this.update(["modal"]); } },
            a.kind === "video" ? h("video", { src: url.proxy || url.file, muted: true, loop: true, autoplay: true, playsinline: true }) : h("img", { src: url.file, alt: "" }),
            h("div", { class: "row" }, h("span", { class: "ed-check" }), h("span", {}, kind === "character" ? a.name : `Take ${i + 1}`), h("span", { class: "muted small" }, a.kind === "video" ? timecode(a.frames) : `${a.width}×${a.height}`)));
        })),
        h("div", { class: "row" },
          h("button", { onclick: () => { m.phase = "form"; m.error = null; this.update(["modal"]); this.estimateGen(); } }, "Change prompt"),
          h("button", { class: "primary grow", disabled: !n, onclick: () => this.insertTakes() }, n ? `Insert ${n} at playhead` : "Select a take to insert")),
      ];
    }
    return h("div", { class: "ed-dialog", role: "dialog", "aria-label": heading },
      h("div", { class: "row between" }, h("h2", {}, heading), h("button", { class: "small", onclick: close }, "Close")),
      ...body);
  }

  async runGenerate() {
    const m = this.modal;
    if (!m || m.kind !== "gen") return;
    const prompt = m.prompt.trim(), kind = this.genKind(m);
    if (kind === "character" && !m.name.trim()) { m.error = "Name the character"; this.update(["modal"]); return; }
    if (!m.source && !prompt) { m.error = kind === "character" ? "Describe what the character looks like" : "Describe what the AI should make"; this.update(["modal"]); return; }
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was generated."; this.update(["modal"]); return; }
    m.phase = "busy"; m.error = null; m.stage = null;
    this.busy = "Generating…";
    this.update(["modal", "bar"]);
    try {
      const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`,
        { action: "editor_generate", kind, style: m.style, prompt, takes: m.takes, source: m.source, ...(kind === "character" ? { name: m.name.trim(), library: m.library } : {}) });
      m.job = job;
      for (;;) {
        await new Promise(r => setTimeout(r, 1000));
        const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
        if (j.stage && j.stage.name) m.stage = j.stage.name;
        if (j.status === "done" || j.status === "failed") {
          const p = await this.ctx.api("GET", this.base);   // the takes joined the document as a new revision
          if (this.dirty) {   // edits made meanwhile go out with the next save, from the new revision, with the takes
            this.doc.assets = { ...p.doc.assets, ...this.doc.assets };
            this.doc.rev = p.doc.rev; this.rev = p.doc.rev; this.urls = p.urls || this.urls; this.payload = p;
          } else this.setPayload(p, true);
          m.takeIds = Object.keys(this.doc.assets).filter(id => {   // (a character's takes are its cut-outs)
            const prov = this.doc.assets[id].prov || {}, made = kind === "character" ? prov.cutout : prov.ai;
            return !!(made && made.job === job.id);
          });
          if (j.status === "failed") { m.phase = "form"; m.error = `The generation failed: ${j.error || "see the Log tab"}`; }
          else if (!m.takeIds.length) { m.phase = "form"; m.error = "The job finished, but no take was found in the edit."; }
          else m.phase = "done";
          break;
        }
        if (this.modal === m) this.update(["modal"]);
      }
    } catch (e) {
      m.phase = "form"; m.error = e.message;
    } finally {
      this.busy = null;
      this.update(["modal", "bar", "bin", "inspector"]);
    }
  }

  // Narrate with AI (TASK-057): the narrator, or a character in its own voice (TASK-081), reads typed text; the
  // sound and its word timings join Project media and land on Narration at the playhead. The estimate comes first.
  openNarrate(speaker = "") {
    if (!this.doc) return;
    this.modal = { kind: "nar", phase: "form", text: "", name: "", speaker: speaker || "", estimate: null, error: null, stage: null, job: null, timer: null };
    this.update(["modal"]);
  }
  narText(m) { return m.text.trim().replace(/\s+/g, " "); }
  // The edit's characters, who can speak in voices of their own: its rigs, and pictures on Characters or with a voice
  // (as editor.edit_characters)
  speakers() {
    const onStage = new Set(this.doc.clips.filter(c => c.track === "char").map(c => c.asset));
    return Object.entries(this.doc.assets).filter(([aid, a]) => a.kind === "rig" || a.kind === "model" || (a.kind === "image" && (onStage.has(aid) || a.voice)));
  }
  // A character by its name; two of the same name (a library character added twice) by where each first appears
  speakerName(aid, cast = this.speakers()) {
    const a = this.doc.assets[aid] || {}, name = a.name || aid;
    if (cast.filter(([, b]) => (b.name || "") === (a.name || "")).length < 2) return name;
    const first = this.doc.clips.filter(c => c.asset === aid).reduce((m, c) => Math.min(m, c.start), Infinity);
    if (!Number.isFinite(first)) return `${name} (not on the timeline)`;
    const s = Math.floor(first / FPS);
    return `${name} (at ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")})`;
  }
  voiceText(v) {   // a voice by its name; one without a name by the server's label ("ElevenLabs voice tLUy1Fku4wyL")
    if (!v || !v.id) return "";
    if (!v.name && v.label) return v.label;
    return this.ctx.voiceLabel ? this.ctx.voiceLabel(v) : (v.name || v.id);
  }
  // The characters the voice reads: the words between the pause marks, as the estimate counts them (TASK-113: a
  // [pause] in the text is a stop for the voice, never said and never billed)
  narChars(m) {
    return this.narText(m).split(/\[\s*pause(?![a-z])[^\]]*\]/gi).reduce((n, part) => n + part.replace(/\s+/g, " ").trim().length, 0);
  }
  async estimateNar() {
    const m = this.modal;
    if (!m || m.kind !== "nar") return;
    const text = this.narText(m), speaker = m.speaker || "";
    m.estimate = null;
    if (!this.narChars(m)) { this.update(["modal"]); return; }   // (nothing typed, or only pause marks)
    if (this.dirty) await this.save("leave");   // (the voice is the saved edit's: one chosen a moment ago counts)
    try {
      const est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_narrate", text, ...(speaker ? { speaker } : {}) });
      if (this.modal === m && this.narText(m) === text && (m.speaker || "") === speaker) m.estimate = est;
    } catch (e) { if (this.modal === m) m.estimate = { error: e.message }; }
    if (this.modal === m) this.update(["modal"]);
  }
  narDialog(m, close) {
    const h = this.h, settings = (this.ctx.status && this.ctx.status.settings) || {};
    const fact = (a, b) => h("div", { class: "ed-fact" }, h("span", { class: "muted" }, a), h("span", {}, b));
    const chars = this.narChars(m), est = m.estimate;
    const cost = est && !est.error ? (est.usd ? `$${est.usd.toFixed(2)}` : `${chars.toLocaleString()} characters`) : "…";
    const narrator = ((this.payload || {}).voices || {}).narrator, cast = this.speakers();
    const who = m.speaker ? this.doc.assets[m.speaker] : null, v = est && !est.error ? est.voice : null;
    const voiceNote = !v ? "" : who && v.narrator ? " · it has no voice of its own and none could be given (Settings, Character voices), so the narrator's reads it"
      : who && !who.voice ? " · given to it now, then kept as its own" : who ? " · its own" : v.from === "kids" ? " · the children's narrator (Settings)" : "";
    let body;
    if (m.phase === "form") {
      body = [
        h("div", {}, h("div", { class: "muted small" }, "Who says it"),
          h("select", { id: "ed-nar-speaker", "aria-label": "Who says it", onchange: e => { m.speaker = e.target.value; m.estimate = null; this.update(["modal"]); this.estimateNar(); } },
            h("option", { value: "", selected: !m.speaker ? true : null }, `The narrator${narrator && narrator.id ? ` · ${this.voiceText(narrator)}` : ""}`),
            ...cast.map(([aid, a]) => h("option", { value: aid, selected: m.speaker === aid ? true : null },
              `${this.speakerName(aid, cast)} · ${a.voice ? this.voiceText(a.voice) : "a voice of its own, given when it first speaks"}`)))),
        h("div", {}, h("div", { class: "muted small" }, "What the voice should say"),
          h("textarea", { id: "ed-nar-text", rows: 5, value: m.text, placeholder: "Mars looks red from Earth because its dust is rusty.",
            oninput: e => { m.text = e.target.value; clearTimeout(m.timer); m.timer = setTimeout(() => this.estimateNar(), 400); this.update(["modal"]); } })),
        h("div", {}, h("div", { class: "muted small" }, "Name (optional)"),
          h("input", { id: "ed-nar-name", value: m.name, placeholder: "Narration · its first words", oninput: e => { m.name = e.target.value; } })),
        h("div", { class: "ed-facts ed-gen-facts" },
          fact("Voice", v ? `${this.voiceText(v) || v.label}${voiceNote}` : chars ? "…" : (who ? who.name || m.speaker : "The narrator")),
          fact("Length", chars ? `${chars.toLocaleString()} characters · about ${Math.max(1, Math.round(chars / 15))} s` : "Nothing typed yet"),
          h("div", { class: "ed-fact" }, h("span", { class: "muted" }, "Estimated cost"), h("strong", { class: "ed-cost" }, chars ? cost : "—"),
            h("span", { class: "muted small" }, est && !est.error && chars && !est.usd ? "No price set: ELEVENLABS_COST_PER_1K in Settings prices the characters"
              : est && !est.error && est.spent != null ? `Spent in this project: $${est.spent.toFixed(2)}` : ""))),
        h("p", { class: "muted small" }, "Type [pause] where the voice should stop for a moment ([pause 0.8] for its length in seconds): it is never read aloud or shown in captions."),
        h("p", { class: "muted small" }, "The word timings come with the sound: a speaking character's mouth follows them (only its own lines, when its Speech follows Its own lines), and captions can be linked to the clip."),
        est && est.error ? h("p", { class: "ed-state bad" }, `The estimate could not load (${est.error}).`) : null,
        this.setupNote("narrate"),
        m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
        h("button", { class: "primary", disabled: !chars || !est || !!est.error || this.setupProblems("narrate").length > 0, onclick: () => this.runNarrate() },
          chars && est && !est.error ? `Confirm ${cost} and narrate` : "Type the narration first"),
      ];
    } else {
      body = [
        h("p", { class: "muted" }, m.stage ? `${m.stage}…` : "Narration job running."),
        h("p", { class: "muted small" }, "Closing this keeps the job running; the narration still joins Project media."),
      ];
    }
    return h("div", { class: "ed-dialog", role: "dialog", "aria-label": "Narrate with AI" },
      h("div", { class: "row between" }, h("h2", {}, "Narrate with AI"), h("button", { class: "small", onclick: close }, "Close")),
      ...body);
  }
  async runNarrate() {
    const m = this.modal;
    if (!m || m.kind !== "nar" || m.phase !== "form") return;
    const text = this.narText(m), name = m.name.trim();
    if (!text) { m.error = "Type what the voice should say"; this.update(["modal"]); return; }
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was narrated."; this.update(["modal"]); return; }
    m.phase = "busy"; m.error = null; m.stage = null;
    const at = this.frame;
    this.update(["modal"]);
    try {
      const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, { action: "editor_narrate", text, name, ...(m.speaker ? { speaker: m.speaker } : {}) });
      m.job = job;
      for (;;) {
        await new Promise(r => setTimeout(r, 1000));
        const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
        if (j.stage && j.stage.name) m.stage = j.stage.name;
        if (j.status === "done" || j.status === "failed") {
          const p = await this.ctx.api("GET", this.base);   // the narration joined the document as a new revision
          if (this.dirty) {   // edits made meanwhile go out with the next save, from the new revision
            this.doc.assets = { ...p.doc.assets, ...this.doc.assets };
            for (const [id, a] of Object.entries(p.doc.assets)) if (a.voice && !this.doc.assets[id].voice) this.doc.assets[id].voice = a.voice;   // (a voice given to the speaker)
            this.doc.rev = p.doc.rev; this.rev = p.doc.rev; this.urls = p.urls || this.urls; this.payload = p; this.mouths = p.mouths || this.mouths;
          } else this.setPayload(p, true);
          const aid = Object.keys(this.doc.assets).find(id => { const ai = this.doc.assets[id].prov && this.doc.assets[id].prov.ai; return !!(ai && ai.job === job.id); });
          if (j.status === "failed") { m.phase = "form"; m.error = `The narration failed: ${j.error || "see the Log tab"}`; }
          else if (!aid) { m.phase = "form"; m.error = "The job finished, but no narration was found in the edit."; }
          else {
            if (this.modal === m) this.modal = null;
            this.update();
            const it = this.binItems().find(x => x.aid === aid);
            if (it) this.addItem({ ...it, track: "nar" }, at);
            this.ctx.toast("Narration added at the playhead; link captions to it, or let a character speak with it");
          }
          break;
        }
        if (this.modal === m) this.update(["modal"]);
      }
    } catch (e) {
      m.phase = "form"; m.error = e.message;
    } finally {
      if (this.modal === m) this.update(["modal"]);
      this.update(["bin", "inspector"]);
    }
  }

  // Word timings for an imported sound (TASK-058): ElevenLabs transcribes it; the timings move a speaking
  // character's mouth, and the words can become captions under the clip. The estimate comes first.
  openAlign(c) {
    const a = this.asset(c);
    if (!a || a.kind !== "audio") { this.ctx.toast("Only a sound can be transcribed", true); return; }
    this.modal = { kind: "align", phase: "form", source: c.asset, clip: c.id, name: a.name, frames: a.frames || 0, captions: true, estimate: null, error: null, stage: null, job: null };
    this.update(["modal"]);
    this.estimateAlign();
  }
  async estimateAlign() {
    const m = this.modal;
    if (!m || m.kind !== "align") return;
    m.estimate = null;
    try {
      const est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_align", source: m.source });
      if (this.modal === m) m.estimate = est;
    } catch (e) { if (this.modal === m) m.estimate = { error: e.message }; }
    if (this.modal === m) this.update(["modal"]);
  }
  alignDialog(m, close) {
    const h = this.h, settings = (this.ctx.status && this.ctx.status.settings) || {};
    const fact = (a, b) => h("div", { class: "ed-fact" }, h("span", { class: "muted" }, a), h("span", {}, b));
    const est = m.estimate, cost = est && !est.error ? (est.usd ? `$${est.usd.toFixed(2)}` : `${timecode(m.frames)} of sound`) : "…";
    let body;
    if (m.phase === "form") {
      body = [
        h("p", { class: "muted small" }, `ElevenLabs listens to ${m.name} and times every word. A character given a mouth in Speech then follows it, and the words can become captions under the clip.`),
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: m.captions, onchange: e => { m.captions = e.target.checked; } }), "Also add captions from the words, linked to the clip"),
        h("div", { class: "ed-facts ed-gen-facts" },
          fact("Provider", `ElevenLabs · ${settings.ELEVENLABS_STT_MODEL || "scribe_v1"}`),
          fact("Sound", `${m.name} · ${timecode(m.frames)}`),
          h("div", { class: "ed-fact" }, h("span", { class: "muted" }, "Estimated cost"), h("strong", { class: "ed-cost" }, cost),
            h("span", { class: "muted small" }, est && !est.error && !est.usd ? "No price set: ELEVENLABS_STT_COST_PER_HOUR in Settings prices the minutes"
              : est && !est.error && est.spent != null ? `Spent in this project: $${est.spent.toFixed(2)}` : ""))),
        est && est.error ? h("p", { class: "ed-state bad" }, `The estimate could not load (${est.error}).`) : null,
        this.setupNote("align"),
        m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
        h("button", { class: "primary", disabled: !est || !!est.error || this.setupProblems("align").length > 0, onclick: () => this.runAlign() }, `Confirm ${cost} and transcribe`),
      ];
    } else {
      body = [
        h("p", { class: "muted" }, m.stage ? `${m.stage}…` : "Transcription job running."),
        h("p", { class: "muted small" }, "Closing this keeps the job running; the timings still join the sound."),
      ];
    }
    return h("div", { class: "ed-dialog", role: "dialog", "aria-label": "Find the word timings" },
      h("div", { class: "row between" }, h("h2", {}, "Find the word timings"), h("button", { class: "small", onclick: close }, "Close")),
      ...body);
  }
  async runAlign() {
    const m = this.modal;
    if (!m || m.kind !== "align" || m.phase !== "form") return;
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was transcribed."; this.update(["modal"]); return; }
    m.phase = "busy"; m.error = null; m.stage = null;
    this.update(["modal"]);
    try {
      const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, { action: "editor_align", source: m.source, captions: m.captions });
      m.job = job;
      for (;;) {
        await new Promise(r => setTimeout(r, 1000));
        const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
        if (j.stage && j.stage.name) m.stage = j.stage.name;
        if (j.status === "done" || j.status === "failed") {
          const p = await this.ctx.api("GET", this.base);   // the timings (and captions) joined the document as a new revision
          if (this.dirty) {
            this.doc.assets = { ...this.doc.assets, [m.source]: p.doc.assets[m.source] || this.doc.assets[m.source] };
            const have = new Set(this.doc.clips.map(c => c.id));
            this.doc.clips.push(...p.doc.clips.filter(c => c.track === "cap" && !have.has(c.id)));
            this.doc.rev = p.doc.rev; this.rev = p.doc.rev; this.urls = p.urls || this.urls; this.payload = p; this.mouths = p.mouths || this.mouths;
          } else this.setPayload(p, true);
          if (j.status === "failed") { m.phase = "form"; m.error = `The transcription failed: ${j.error || "see the Log tab"}`; }
          else if (!this.mouths[m.source]) { m.phase = "form"; m.error = "The job finished, but the sound has no word timings."; }
          else {
            if (this.modal === m) this.modal = null;
            const caps = this.doc.clips.filter(c => c.track === "cap" && c.link === m.clip).length;
            this.update();
            this.ctx.toast(`${m.name} has its word timings` + (caps ? ` and ${caps} caption${caps === 1 ? "" : "s"}` : "") + "; a character can speak with it now");
          }
          break;
        }
        if (this.modal === m) this.update(["modal"]);
      }
    } catch (e) {
      m.phase = "form"; m.error = e.message;
    } finally {
      if (this.modal === m) this.update(["modal"]);
      this.update(["bin", "inspector", "timeline"]);
    }
  }

  // Remove background (TASK-046): fal.ai's matting model cuts the clip's picture out; the cut-out joins the edit
  // as a new picture and the clip shows it. The estimate comes first, like every generation.
  openRemoveBg(c) {
    const a = this.asset(c);
    if (!a || a.kind !== "image") { this.ctx.toast("Only a picture can have its background removed", true); return; }
    this.modal = { kind: "rembg", phase: "form", clip: c.id, source: c.asset, name: a.name || "picture", estimate: null, error: null, stage: null, job: null };
    this.update(["modal"]);
    this.estimateRemoveBg();
  }

  async estimateRemoveBg() {
    const m = this.modal;
    if (!m || m.kind !== "rembg") return;
    try {
      const est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_remove_bg", source: m.source });
      if (this.modal === m) m.estimate = est;
    } catch (e) { if (this.modal === m) m.estimate = { error: e.message }; }
    if (this.modal === m) this.update(["modal"]);
  }

  rembgDialog(m, close) {
    const h = this.h, settings = (this.ctx.status && this.ctx.status.settings) || {}, a = this.doc.assets[m.source] || {};
    const fact = (x, y) => h("div", { class: "ed-fact" }, h("span", { class: "muted" }, x), h("span", {}, y));
    const est = m.estimate, cost = est && !est.error ? `$${(est.usd || 0).toFixed(2)}` : "…";
    const heading = `Remove the background of ${m.name}`;
    let body;
    if (m.phase === "busy") {
      body = [h("p", { class: "muted" }, m.stage ? `${m.stage}…` : "Removing the background…"),
        h("p", { class: "muted small" }, "fal.ai usually answers in seconds; a slow upload can take a minute. Closing this keeps the job running; the cut-out still joins Project media.")];
    } else {
      body = [
        h("p", { class: "muted small" }, "The picture is sent to fal.ai, which answers with the same picture cut out of its background as a transparent PNG. The original stays in Project media; the clip shows the cut-out."),
        h("div", { class: "ed-facts ed-gen-facts" },
          fact("Provider", `fal.ai · ${settings.AI_REMOVE_BG_MODEL || "the model set in Settings"}`),
          fact("Source", `${m.name} · ${a.width || "?"}×${a.height || "?"}`),
          fact("Expected output", "1 transparent PNG · the same size"),
          h("div", { class: "ed-fact" }, h("span", { class: "muted" }, "Estimated cost"), h("strong", { class: "ed-cost" }, cost),
            h("span", { class: "muted small" }, est && !est.error && est.spent != null ? `Spent in this project: $${est.spent.toFixed(2)}` : ""))),
        est && est.error ? h("p", { class: "ed-state bad" }, `The estimate could not load (${est.error}).`) : null,
        this.setupNote("generate"),
        m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
        h("button", { class: "primary", disabled: !est || !!est.error || this.setupProblems("generate").length > 0, onclick: () => this.runRemoveBg() }, `Confirm ${cost} and remove the background`),
      ];
    }
    return h("div", { class: "ed-dialog", role: "dialog", "aria-label": heading },
      h("div", { class: "row between" }, h("h2", {}, heading), h("button", { class: "small", onclick: close }, "Close")),
      ...body);
  }

  async runRemoveBg() {
    const m = this.modal;
    if (!m || m.kind !== "rembg") return;
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was sent."; this.update(["modal"]); return; }
    m.phase = "busy"; m.error = null; m.stage = null;
    this.busy = "Removing the background…";
    this.update(["modal", "bar"]);
    try {
      const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, { action: "editor_remove_bg", source: m.source, clip: m.clip });
      m.job = job;
      for (;;) {
        await new Promise(r => setTimeout(r, 1000));
        const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
        if (j.stage && j.stage.name) m.stage = j.stage.name;
        if (j.status === "done" || j.status === "failed") {
          const p = await this.ctx.api("GET", this.base);   // the cut-out joined the document as a new revision
          const cut = Object.keys(p.doc.assets).find(id => { const x = p.doc.assets[id].prov && p.doc.assets[id].prov.cutout; return !!(x && x.job === job.id); });
          if (this.dirty) {   // edits made meanwhile go out with the next save, from the new revision, with the cut-out shown
            this.doc.assets = { ...p.doc.assets, ...this.doc.assets };
            const c = this.doc.clips.find(c => c.id === m.clip);
            if (c && cut && c.asset === m.source) { c.asset = cut; delete c.saved; }
            this.doc.rev = p.doc.rev; this.rev = p.doc.rev; this.urls = p.urls || this.urls; this.payload = p;
          } else this.setPayload(p, true);
          if (j.status === "failed") { m.phase = "form"; m.error = `The background could not be removed: ${j.error || "see the Log tab"}`; }
          else if (!cut) { m.phase = "form"; m.error = "The job finished, but no cut-out was found in the edit."; }
          else { this.modal = null; this.sel = m.clip; this.ctx.toast(`${this.doc.assets[cut].name} added; the clip shows it`); }
          break;
        }
        if (this.modal === m) this.update(["modal"]);
      }
    } catch (e) {
      m.phase = "form"; m.error = e.message;
    } finally {
      this.busy = null;
      this.update();
    }
  }

  // Touch up (TASK-046): the clip's picture on a canvas with an eraser and a brush; Save adds the drawing as a new
  // picture in the clip's place. The canvas lives in the modal's state, so re-rendering the dialog keeps the strokes.
  openTouchUp(c) {
    const a = this.asset(c);
    if (!a || a.kind !== "image") { this.ctx.toast("Only a picture can be touched up", true); return; }
    this.modal = { kind: "brush", clip: c.id, source: c.asset, name: a.name || "picture", tool: "erase", size: 24, color: "#1f2937",
      canvas: null, ctx2: null, img: null, loaded: false, history: [], stroke: null, busy: false, error: null, width: a.width, height: a.height };
    this.update(["modal"]);
  }

  brushCanvas(m) {
    if (m.canvas) return m.canvas;
    const h = this.h, url = (this.urls[m.source] || {}).file;
    const canvas = h("canvas", { class: "ed-brush-canvas", width: m.width, height: m.height });
    m.canvas = canvas;
    m.ctx2 = canvas.getContext ? canvas.getContext("2d") : null;
    const img = new Image();
    m.img = img;
    img.onload = () => {
      if (m.ctx2) { m.ctx2.clearRect(0, 0, m.width, m.height); m.ctx2.drawImage(img, 0, 0, m.width, m.height); }
      m.loaded = true;
      if (this.modal === m) this.update(["modal"]);
    };
    img.onerror = () => { m.error = "The picture could not be loaded"; if (this.modal === m) this.update(["modal"]); };
    if (url) img.src = url;
    const at = e => {
      const r = canvas.getBoundingClientRect();
      return [(e.clientX - r.left) * m.width / (r.width || m.width), (e.clientY - r.top) * m.height / (r.height || m.height)];
    };
    canvas.addEventListener("pointerdown", e => {
      if (!m.loaded || m.busy || !m.ctx2) return;
      e.preventDefault();
      if (canvas.setPointerCapture) canvas.setPointerCapture(e.pointerId);
      m.history.push(m.ctx2.getImageData(0, 0, m.width, m.height));
      if (m.history.length > 20) m.history.shift();
      const [x, y] = at(e);
      m.stroke = { x, y };
      this.brushLine(m, x, y, x, y);
      this.update(["modal"]);
    });
    canvas.addEventListener("pointermove", e => {
      if (!m.stroke) return;
      const [x, y] = at(e);
      this.brushLine(m, m.stroke.x, m.stroke.y, x, y);
      m.stroke = { x, y };
    });
    const end = () => { m.stroke = null; };
    canvas.addEventListener("pointerup", end);
    canvas.addEventListener("pointercancel", end);
    canvas.addEventListener("pointerleave", end);
    return canvas;
  }

  brushLine(m, x0, y0, x1, y1) {
    const c = m.ctx2;
    if (!c) return;
    c.save();
    c.globalCompositeOperation = m.tool === "erase" ? "destination-out" : "source-over";
    c.strokeStyle = m.color; c.lineWidth = m.size; c.lineCap = "round"; c.lineJoin = "round";
    c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
    c.restore();
  }

  brushUndo() {
    const m = this.modal;
    if (!m || m.kind !== "brush" || !m.history.length || !m.ctx2) return;
    m.ctx2.putImageData(m.history.pop(), 0, 0);
    this.update(["modal"]);
  }

  brushDialog(m, close) {
    const h = this.h, canvas = this.brushCanvas(m);
    const seg = (options, value, onpick) => h("div", { class: "seg" }, options.map(([v, label]) =>
      h("button", { type: "button", class: value === v ? "active" : "", "aria-pressed": String(value === v), onclick: () => onpick(v) }, label)));
    return h("div", { class: "ed-dialog ed-dialog-wide", role: "dialog", "aria-label": `Touch up ${m.name}` },
      h("div", { class: "row between" }, h("h2", {}, `Touch up ${m.name}`), h("button", { class: "small", onclick: close, disabled: m.busy }, "Close")),
      h("p", { class: "muted small" }, "Erase what should be transparent, or paint over a spot. Saving adds the result as a new picture that the clip shows; the original stays in Project media."),
      h("div", { class: "ed-brush-tools" },
        seg([["erase", "Erase"], ["paint", "Paint"]], m.tool, v => { m.tool = v; this.update(["modal"]); }),
        h("label", { class: "row" }, h("span", { class: "muted small" }, "Size"),
          h("input", { type: "range", min: 2, max: 120, value: m.size, oninput: e => { m.size = Number(e.target.value); } }),
          h("span", { class: "muted small ed-brush-size" }, `${m.size} px`)),
        m.tool === "paint" ? h("label", { class: "row" }, h("span", { class: "muted small" }, "Colour"),
          h("input", { type: "color", value: m.color, oninput: e => { m.color = e.target.value; } })) : null,
        h("button", { class: "small", disabled: !m.history.length || m.busy, onclick: () => this.brushUndo() }, "Undo")),
      h("div", { class: "ed-brush-wrap" }, canvas),
      m.loaded ? null : h("p", { class: "muted small" }, "Loading the picture…"),
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy }, "Cancel"),
        h("button", { class: "primary", disabled: m.busy || !m.loaded || !m.history.length, onclick: () => this.saveTouchUp() }, m.busy ? "Saving…" : "Save as new picture")));
  }

  async saveTouchUp() {
    const m = this.modal;
    if (!m || m.kind !== "brush" || !m.canvas || m.busy) return;
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so the drawing was not sent."; this.update(["modal"]); return; }
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const blob = await new Promise((ok, no) => m.canvas.toBlob
        ? m.canvas.toBlob(b => b ? ok(b) : no(new Error("The drawing could not be read from the canvas")), "image/png")
        : no(new Error("This browser cannot save the drawing")));
      const form = new FormData();
      form.append("file", blob, "touchup.png");
      form.append("source", m.source);
      form.append("clip", m.clip);
      form.append("name", `${m.name} · touched up`);
      const p = await this.ctx.api("POST", `${this.base}/touchup`, form, true);
      this.setPayload(p, true);
      this.modal = null;
      this.sel = m.clip;
      this.ctx.toast(p.asset && this.doc.assets[p.asset] ? `${this.doc.assets[p.asset].name} added; the clip shows it` : "Touch-up added");
      this.update();
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }

  // Cut out characters (TASK-052): a sheet with several characters on it becomes a picture for each. The server
  // suggests a box around each figure; the creator draws more, removes some or lays a grid, and each box is added
  // to Project media. The stage (the picture and its boxes) lives in the modal's state, so a drag survives renders.
  async openSheet(aid) {
    const a = this.doc.assets[aid];
    if (!a || a.kind !== "image") { this.ctx.toast("Only a picture can be cut into characters", true); return; }
    // bg: what happens to the background around each character: kept, the plain colour cleared (free), or removed
    // by fal.ai's matting model, one request per box (TASK-053)
    const m = { kind: "sheet", source: aid, name: a.name || "picture", width: a.width || 1000, height: a.height || 1000, alpha: !!a.alpha,
      boxes: [], background: null, detecting: true, bg: a.alpha ? "keep" : "plain", rows: 2, cols: 3, drag: null, stage: null, layer: null,
      busy: false, phase: "form", stage_name: null, estimate: null, estimating: null, find: null, error: null };
    this.modal = m;
    this.update(["modal"]);
    await this.detectSheet(m);
  }

  async detectSheet(m) {
    m.detecting = true; m.error = null;
    if (this.modal === m) this.update(["modal"]);
    try {
      const r = await this.ctx.api("GET", `${this.base}/sheet/${encodeURIComponent(m.source)}`);
      m.width = r.width; m.height = r.height; m.background = r.background;
      m.boxes = r.boxes.map(b => [...b]);
      // (a busy background cannot be cleared for free: AI, when it is set up)
      if (r.background === "busy" && m.bg === "plain") m.bg = this.setupProblems("generate").length ? "keep" : "ai";
      if (r.background === "busy" && !m.alpha && !m.find && !this.setupProblems("generate").length) this.estimateFind(m);
    } catch (e) { m.error = e.message; }
    m.detecting = false;
    if (this.modal === m) this.update(["modal"]);
  }

  // A grid of equal boxes over the whole sheet, for characters drawn in rows and columns on a busy background
  sheetGrid(m) {
    const rows = clamp(Math.round(m.rows) || 1, 1, 6), cols = clamp(Math.round(m.cols) || 1, 1, 6);
    if (rows * cols > SHEET_MAX) { m.error = `At most ${SHEET_MAX} pictures at a time`; this.update(["modal"]); return; }
    const edge = (n, parts, size) => Math.round(n * size / parts);
    m.boxes = [];
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
      const x = edge(c, cols, m.width), y = edge(r, rows, m.height);
      m.boxes.push([x, y, edge(c + 1, cols, m.width) - x, edge(r + 1, rows, m.height) - y]);
    }
    m.error = null;
    this.update(["modal"]);
  }

  sheetStage(m) {
    if (m.stage) { this.sheetBoxes(m); return m.stage; }
    const h = this.h, url = (this.urls[m.source] || {}).file;
    m.layer = h("div", { class: "ed-sheet-boxes" });
    m.stage = h("div", { class: "ed-sheet-stage", style: `aspect-ratio:${m.width} / ${m.height};width:min(100%, ${(55 * m.width / m.height).toFixed(2)}vh)` },
      h("img", { src: url || "", alt: `${m.name}`, draggable: "false" }), m.layer);
    const at = e => {
      const r = m.stage.getBoundingClientRect();
      return [clamp((e.clientX - r.left) * m.width / (r.width || m.width), 0, m.width),
        clamp((e.clientY - r.top) * m.height / (r.height || m.height), 0, m.height)];
    };
    m.stage.addEventListener("pointerdown", e => {
      if (m.busy || m.detecting || (e.target && e.target.dataset && e.target.dataset.remove != null)) return;   // (× removes a box)
      e.preventDefault();
      if (m.stage.setPointerCapture) m.stage.setPointerCapture(e.pointerId);
      const [x, y] = at(e);
      m.drag = { x0: x, y0: y, x1: x, y1: y };
      this.sheetBoxes(m);
    });
    m.stage.addEventListener("pointermove", e => {
      if (!m.drag) return;
      [m.drag.x1, m.drag.y1] = at(e);
      this.sheetBoxes(m);
    });
    m.stage.addEventListener("pointerup", () => {
      if (!m.drag) return;
      const b = sheetBox(m.drag);
      m.drag = null;
      if (b[2] >= 8 && b[3] >= 8) {   // (a click is not a box)
        if (m.boxes.length < SHEET_MAX) { m.boxes.push(b); m.error = null; } else m.error = `At most ${SHEET_MAX} pictures at a time`;
      }
      this.update(["modal"]);
    });
    m.stage.addEventListener("pointercancel", () => { m.drag = null; this.sheetBoxes(m); });
    this.sheetBoxes(m);
    return m.stage;
  }

  sheetBoxes(m) {
    if (!m.layer) return;
    const h = this.h, pct = (v, of) => `${(v / of * 100).toFixed(3)}%`;
    const place = b => `left:${pct(b[0], m.width)};top:${pct(b[1], m.height)};width:${pct(b[2], m.width)};height:${pct(b[3], m.height)}`;
    m.layer.replaceChildren(...m.boxes.map((b, k) => h("div", { class: "ed-sheet-box", style: place(b) },
      h("span", { class: "ed-sheet-n" }, String(k + 1)),
      h("button", { type: "button", class: "ed-sheet-x", "data-remove": String(k), title: `Remove box ${k + 1}`, "aria-label": `Remove box ${k + 1}`,
        onclick: () => { if (m.busy) return; m.boxes.splice(k, 1); this.update(["modal"]); } }, "\u00d7"))),
    ...(m.drag ? [h("div", { class: "ed-sheet-box drawing", style: place(sheetBox(m.drag)) })] : []));
  }

  sheetDialog(m, close) {
    const h = this.h, stage = this.sheetStage(m), n = m.boxes.length;
    const settings = (this.ctx.status && this.ctx.status.settings) || {};
    const ai = m.bg === "ai", aiBlocked = this.setupProblems("generate").length > 0;
    const est = m.estimate && m.estimate.n === n ? m.estimate : null, cost = est && !est.error ? `$${(est.usd || 0).toFixed(2)}` : "…";
    if (ai && n && !m.busy && !est && m.estimating !== n) this.estimateSheet(m, n);
    const note = m.phase === "busy" ? `${m.stage_name || "Cutting out the characters"}… Closing this keeps the job running; the pictures still join Project media.`
      : m.detecting ? "Looking for the characters…"
      : m.background === "busy" ? "The background is not one plain colour, so the characters could not be found: drag a box around each one, or lay a grid."
      : n ? `Found ${n} character${n === 1 ? "" : "s"} ${m.background === "transparent" ? "on the transparent sheet" : "on the plain background"}. Drag on the picture to add a box; × removes one.`
      : "No characters were found: drag a box around each one, or lay a grid.";
    const find = m.background === "busy" && !m.alpha && !aiBlocked ? h("div", { class: "ed-sheet-find" },
      h("button", { class: "small", disabled: m.busy || m.detecting || !m.find || !!m.find.error, onclick: () => this.findSheetWithAi(m) },
        m.find && !m.find.error ? `Find with AI · $${(m.find.usd || 0).toFixed(2)}` : "Find with AI"),
      h("span", { class: "muted small" }, m.find && m.find.error ? `The estimate could not load (${m.find.error}).`
        : "fal.ai cuts the whole sheet out of its background in one request; the characters are then found on it and cut out for free. For a few large characters, Remove with AI below does each box at full size instead.")) : null;
    const count = (key, label) => h("label", { class: "row" }, h("span", { class: "muted small" }, label),
      h("input", { type: "number", min: 1, max: 6, step: 1, value: m[key], style: "width:4rem", "aria-label": `Grid ${label.toLowerCase()}`,
        oninput: e => { m[key] = Number(e.target.value); } }));
    return h("div", { class: "ed-dialog ed-dialog-wide", role: "dialog", "aria-label": `Cut out characters from ${m.name}` },
      h("div", { class: "row between" }, h("h2", {}, `Cut out characters from ${m.name}`), h("button", { class: "small", onclick: close, disabled: m.busy && m.phase !== "busy" }, "Close")),
      h("p", { class: "muted small" }, "For a picture with several characters on it: each box becomes a picture of its own in Project media, with the sheet's credit. The sheet stays."),
      h("div", { class: "ed-brush-tools" },
        h("button", { class: "small", disabled: m.busy || m.detecting, onclick: () => this.detectSheet(m) }, "Detect again"),
        count("rows", "Rows"), count("cols", "Columns"),
        h("button", { class: "small", disabled: m.busy || m.detecting, onclick: () => this.sheetGrid(m) }, "Lay a grid"),
        h("button", { class: "small", disabled: m.busy || !n, onclick: () => { m.boxes = []; this.update(["modal"]); } }, "Clear boxes")),
      h("p", { class: "muted small", role: "status" }, note),
      find,
      h("div", { class: "ed-sheet-wrap" }, stage),
      m.alpha ? null : h("div", { class: "ed-sheet-bg" },
        h("span", { class: "muted small" }, "Background around each character"),
        h("div", { class: "seg" }, [["keep", "Keep it"], ["plain", "Clear the plain colour"], ["ai", "Remove with AI"]].map(([v, label]) =>
          h("button", { type: "button", class: m.bg === v ? "active" : "", "aria-pressed": String(m.bg === v),
            disabled: m.busy || (v === "plain" && m.background === "busy") || (v === "ai" && aiBlocked),
            onclick: () => { m.bg = v; m.error = null; this.update(["modal"]); } }, label))),
        h("p", { class: "muted small" }, m.bg === "plain"
          ? "Free: the colour around the sheet's edge becomes transparent around each character; spots of it inside a character, such as the whites of the eyes, stay."
          : ai ? `Each box is sent to fal.ai (${settings.AI_REMOVE_BG_MODEL || "the model set in Settings"}), which cuts the character out of any background: one request per box, paid for each. Each picture is sent as a JPEG; a slow upload takes a while.`
          : "Each picture keeps the background it was cut with.")),
      ai ? this.setupNote("generate") : null,
      ai ? h("div", { class: "ed-fact" }, h("span", { class: "muted" }, "Estimated cost"), h("strong", { class: "ed-cost" }, n ? cost : "$0.00"),
        h("span", { class: "muted small" }, est && est.error ? `The estimate could not load (${est.error}).` : est && est.spent != null ? `Spent in this project: $${est.spent.toFixed(2)}` : "")) : null,
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy && m.phase !== "busy" }, m.phase === "busy" ? "Close" : "Cancel"),
        h("button", { class: "primary", disabled: m.busy || m.detecting || !n || (ai && (!est || !!est.error || aiBlocked)), onclick: () => this.cutSheet() },
          m.phase === "busy" ? "Cutting out…" : m.busy ? "Adding…"
            : ai ? `Confirm ${cost} and add ${n} picture${n === 1 ? "" : "s"}` : `Add ${n} picture${n === 1 ? "" : "s"}`)));
  }

  // What removing the background of n boxes would spend (fal.ai's price in Settings, per box), asked once per count
  async estimateSheet(m, n) {
    m.estimating = n;
    let est;
    try { est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_cut_sheet", source: m.source, count: n }); }
    catch (e) { est = { error: e.message }; }
    if (m.estimating === n) m.estimating = null;
    m.estimate = { ...est, n };
    if (this.modal === m) this.update(["modal"]);
  }

  async cutSheet() {
    const m = this.modal;
    if (!m || m.kind !== "sheet" || m.busy || !m.boxes.length) return;
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was cut."; this.update(["modal"]); return; }
    if (m.bg === "ai") return this.cutSheetWithAi(m);
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const p = await this.ctx.api("POST", `${this.base}/sheet`,
        { source: m.source, boxes: m.boxes, clear_bg: !m.alpha && m.bg === "plain" && m.background !== "busy" });
      this.setPayload(p, true);
      this.modal = null;
      this.binTab = "media";
      const n = (p.assets || []).length;
      this.ctx.toast(`${n} picture${n === 1 ? "" : "s"} added to Project media; press + on one to use it`);
      this.update();
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }

  // Remove with AI (TASK-053): a job sends each box to fal.ai's matting model; the dialog follows its stage, and the
  // pictures it adds (each marked with the job) join Project media, also those matted before a failure
  async cutSheetWithAi(m) {
    try {
      const { j, p, added } = await this.followSheetJob(m, { action: "editor_cut_sheet", source: m.source, boxes: m.boxes }, "Cutting out the characters");
      if (j.status === "failed") {
        m.busy = false; m.phase = "form";
        m.error = j.error || "The characters could not be cut out; see the Log tab";
        const cut = new Set(added.map(id => JSON.stringify(((p.doc.assets[id].prov || {}).cut || {}).box)));
        const left = m.boxes.filter(b => !cut.has(JSON.stringify(b)));
        if (left.length < m.boxes.length) {   // (those are in Project media: Confirm again pays for the rest)
          const k = m.boxes.length - left.length;
          m.error += `. ${k === 1 ? "The box" : `The ${k} boxes`} already cut out ${k === 1 ? "was" : "were"} taken off; Confirm cuts out the rest.`;
          m.boxes = left;
        }
        if (this.modal !== m) this.ctx.toast(m.error, true);
      } else {
        if (this.modal === m) this.modal = null;
        this.ctx.toast(`${added.length} picture${added.length === 1 ? "" : "s"} cut out and added to Project media; press + on one to use it`);
      }
    } catch (e) {
      m.busy = false; m.phase = "form"; m.error = e.message;
      if (this.modal !== m) this.ctx.toast(e.message, true);
    } finally {
      this.busy = null;
      this.update();
    }
  }

  // A job started from the sheet dialog and followed to its end: the dialog shows the stage and can be closed
  // meanwhile. Answers the job's record and the document it left, with the assets it added (marked with the job)
  async followSheetJob(m, body, label) {
    m.busy = true; m.phase = "busy"; m.error = null; m.stage_name = label;
    this.busy = `${label}…`;
    this.update(["modal", "bar"]);
    const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, body);
    for (;;) {
      await new Promise(r => setTimeout(r, 1000));
      const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
      if (j.stage && j.stage.name) m.stage_name = j.stage.name;
      if (j.status === "done" || j.status === "failed") {
        const p = await this.ctx.api("GET", this.base);   // the pictures joined the document as a new revision
        const added = Object.keys(p.doc.assets).filter(id => { const x = p.doc.assets[id].prov && p.doc.assets[id].prov.cutout; return !!(x && x.job === job.id); });
        if (this.dirty) {   // edits made meanwhile go out with the next save, from the new revision
          this.doc.assets = { ...p.doc.assets, ...this.doc.assets };
          this.doc.rev = p.doc.rev; this.rev = p.doc.rev; this.urls = p.urls || this.urls; this.payload = p;
        } else this.setPayload(p, true);
        this.binTab = "media";
        return { job, j, p, added };
      }
      if (this.modal === m) this.update(["modal"]);
    }
  }

  // What cutting the whole sheet out would spend (one Remove background), for the Find with AI button
  async estimateFind(m) {
    m.find = { pending: true };
    let est;
    try { est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_remove_bg", source: m.source }); }
    catch (e) { est = { error: e.message }; }
    m.find = est;
    if (this.modal === m) this.update(["modal"]);
  }

  // Find with AI (TASK-055): the sheet goes to fal.ai's matting model once (the Remove background job); the
  // transparent sheet it answers joins Project media and the dialog moves to it, its figures found and cut for free
  async findSheetWithAi(m) {
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing was sent."; this.update(["modal"]); return; }
    try {
      const { j, p, added } = await this.followSheetJob(m, { action: "editor_remove_bg", source: m.source }, "Cutting the sheet out of its background");
      const cut = added[0];
      if (j.status === "failed" || !cut) {
        m.busy = false; m.phase = "form";
        m.error = j.error || "The sheet could not be cut out; see the Log tab";
        if (this.modal !== m) this.ctx.toast(m.error, true);
      } else if (this.modal === m) await this.openSheet(cut);
      else this.ctx.toast(`${p.doc.assets[cut].name} joined Project media; press ✂ on it to cut the characters out`);
    } catch (e) {
      m.busy = false; m.phase = "form"; m.error = e.message;
      if (this.modal !== m) this.ctx.toast(e.message, true);
    } finally {
      this.busy = null;
      this.update();
    }
  }

  // The ticked takes become clips at the playhead, one after another
  insertTakes() {
    const m = this.modal;
    if (!m || m.kind !== "gen") return;
    const ids = m.takeIds.filter(id => m.picked[id]);
    let at = Math.max(0, this.frame);
    for (const id of ids) {
      const it = this.binItems().find(x => x.aid === id);
      if (!it) continue;
      this.addItem(it, at);
      at += this.clip(this.sel).len;
    }
    this.modal = null;
    this.update();
    this.ctx.toast(`${ids.length} take${ids.length === 1 ? "" : "s"} inserted at the playhead`);
  }

  // ---------------------------------------------------------------- the media bin
  binItems() {
    const items = [];
    for (const [aid, a] of Object.entries(this.doc.assets)) {
      let track = "sfx";
      if (a.kind === "rig") track = "char";
      else if (a.kind === "model") track = null;   // a 3D character plays in a 3D scene, never on a track
      else if (a.kind === "image") track = a.alpha || /^Character/.test(a.meta || "") ? "char" : "bg";   // a library character keeps its track
      else if (a.kind === "video") track = a.alpha ? "char" : "bg";   // a clip with transparency (a 3D layer) goes over the Background
      else if (/^Narration/.test(a.name || "")) track = "nar";
      else if (/^Music/.test(a.meta || "")) track = "mus";
      items.push({ aid, name: a.name || aid, meta: a.meta || a.kind, track, kind: a.kind, prov: a.prov, added: a.added || "", flip: !!(a.pictures || []).length });
    }
    items.sort((p, q) => (q.added > p.added) - (q.added < p.added));   // the newest first; a tie keeps the document's order
    items.push({ title: true, name: "Title", meta: "Text layer", track: "title" });
    return items;
  }

  bin() {
    const h = this.h;
    const seg = (k, label) => h("button", { type: "button", class: this.binTab === k ? "active" : "", "aria-pressed": String(this.binTab === k),
      onclick: () => { this.binTab = k; this.update(["bin"]); } }, label);
    const list = this.binTab === "library" ? this.libraryList() : this.binItems().map(it => h("div", { class: "ed-item" },
        h("div", { class: "ed-item-thumb" + (it.kind ? ` ${it.kind}` : " title") }, it.aid && this.thumbUrl(it.aid)
          ? h("img", { src: this.thumbUrl(it.aid), alt: "" }) : null),
        h("div", { class: "ed-item-text" }, h("div", { class: "ed-item-name" }, it.name), h("div", { class: "muted small" }, it.meta)),
        it.aid && this.drawn.has(it.aid) ? h("button", { class: "ed-add ed-redraw", title: "Open in the drawing tool", "aria-label": `Edit the drawing ${it.name}`,
          onclick: () => this.openDraw(it.aid) }, "\u270e") : null,   // TASK-101
        it.aid && this.charts.has(it.aid) ? h("button", { class: "ed-add ed-rechart", title: "Change the chart: its numbers, its kind, its look", "aria-label": `Edit the chart ${it.name}`,
          onclick: () => this.openChart(it.aid) }, "\u270e") : null,   // TASK-109
        it.kind === "image" && !it.flip && !(it.aid && (this.drawn.has(it.aid) || this.charts.has(it.aid))) ? h("button", { class: "ed-add ed-cut", title: "Cut out characters: a picture with several on it becomes a picture for each",
          "aria-label": `Cut out characters from ${it.name}`, onclick: () => this.openSheet(it.aid) }, "\u2702") : null,   // TASK-052
        it.kind === "audio" && it.track !== "mus" ? h("button", { class: "ed-add ed-music", title: "Add as music at playhead", "aria-label": "Add as music",
          onclick: () => this.addItem({ ...it, track: "mus" }) }, "\u266a") : null,   // any sound can be music (TASK-047)
        it.kind === "model" ? h("button", { class: "ed-add ed-model", title: "Its clips, its voice and the library", "aria-label": `Open the 3D character ${it.name}`,
          onclick: () => this.openModel(it.aid) }, "\u2026")   // TASK-117: not placed on a track; it is cast in 3D scenes
          : h("button", { class: "ed-add", title: it.title ? "Add at playhead" : `Add to ${trackOf(it.track).name} at playhead`, onclick: () => this.addItem(it) }, "+")));
    const file = h("input", { type: "file", hidden: true, multiple: true, accept: ".png,.jpg,.jpeg,.webp,.mp4,.mov,.webm,.mp3,.wav,.m4a,.ogg,.srt,.glb",
      onchange: () => { if (file.files.length) this.importFiles([...file.files]); } });
    return [
      h("div", { class: "seg ed-bin-tabs" }, seg("media", "Project media"), seg("library", "Library")),
      h("div", { class: "ed-bin-list" }, list),
      h("div", { class: "ed-bin-actions" },
        h("button", { class: "ed-ai", onclick: () => this.openGenerate() }, "Generate with AI"),
        h("button", { class: "ed-ai", onclick: () => this.openNarrate() }, "Narrate with AI"),
        h("button", { class: "ed-draw", title: "Draw a picture or a character yourself", onclick: () => this.openDraw() }, "Draw"),
        this.ctx.chartDialog ? h("button", { class: "ed-chart", title: "A chart drawn from your numbers: a picture, or a clip in which it builds up",
          onclick: () => this.openChart() }, "Chart") : null,
        h("button", { onclick: () => this.openRig() }, "Assemble character"),
        h("button", { onclick: () => this.openFlip() }, "Make a flip-book"),
        ((this.ctx.status || {}).settings || {}).SCENES_3D ? h("button", { class: "ed-3d", title: "A 3D character for 3D scenes: a .glb file, or the sample robot",
          onclick: () => this.openModelImport() }, "3D character") : null,
        h("button", { onclick: () => file.click() }, "Import media"), file),
    ];
  }

  // One file lands on the timeline at the playhead; several at once only join Project media (a pack of pictures
  // is not a stack of clips)
  async importFiles(files) {
    const model = files.find(f => /\.glb$/i.test(f.name));   // a 3D character is asked how it may be used first
    if (model) { this.openModelImport(model); files = files.filter(f => f !== model); if (!files.length) return; }
    if (files.length === 1) return this.importMedia(files[0]);
    let n = 0;
    for (const f of files) n += (await this.importMedia(f, false)) ? 1 : 0;
    this.ctx.toast(`${n} of ${files.length} files added to Project media`);
  }

  async importMedia(f, place = true) {
    if (this.dirty && !(await this.save("leave"))) return false;
    const form = new FormData();
    form.append("file", f, f.name);
    form.append("at", String(this.frame));
    this.ctx.toast(`Adding ${f.name}…`);
    try {
      const p = await this.ctx.api("POST", `${this.base}/media`, form, true);
      this.setPayload(p, true);
      if (p.asset && place) {
        const it = this.binItems().find(x => x.aid === p.asset);
        if (it) this.addItem(it);
      } else this.update();
      this.ctx.toast(p.asset ? `${f.name} added` : "Captions added");
      return true;
    } catch (e) { this.ctx.toast(e.message, true); return false; }
  }

  // The shared library (videogen/library.py): characters saved from any video, each added as this video's own copy
  async loadLibrary() {
    try { this.library = (await this.ctx.api("GET", "/api/library")).items; this.libraryError = null; }
    catch (e) { this.library = this.library || []; this.libraryError = e.message; }
    if (this.doc && !this.showStart) this.update(["bin", "inspector"]);
    else this.render();   // the Start screen offers the templates
  }
  libraryItem(id) { return (this.library || []).find(it => it.id === id) || null; }
  speakerMap() {   // narration asset -> the character whose line it is (as compose's speakers)
    return Object.fromEntries(Object.entries(this.doc.assets).filter(([, a]) => a.speaker).map(([aid, a]) => [aid, a.speaker]));
  }
  libraryMeta(it) {   // an item's second line, as the server writes a copy's meta
    const kind = it.kind === "render" ? `Rendered clip · ${clockText(it.frames || 0)}`
      : it.kind === "rig" ? `Character rig · ${(it.parts || []).length} part${(it.parts || []).length === 1 ? "" : "s"}`
      : it.kind === "template" ? `Template · ${it.clips || 0} clip${it.clips === 1 ? "" : "s"} · ${clockText(it.frames || 0)} · ${it.canvas || ""}`
      : it.kind === "model" ? `3D character · ${(it.clips || []).length} clip${(it.clips || []).length === 1 ? "" : "s"}` : "Character";
    return `${kind} · from ${it.project_title || it.project || "the library"}`;   // (added on the Library page: no video is behind it)
  }
  isSaved(c) {   // a character that is in the library: saved from here, or a copy of an item that is still there
    if (!this.library) return !!c.saved;
    const a = this.asset(c), from = a && a.prov ? a.prov.library : null;
    return !!((c.saved && this.libraryItem(c.saved)) || (from && this.libraryItem(from)));
  }

  libraryList() {
    const h = this.h, lib = this.library;
    if (!lib) return [h("p", { class: "muted small ed-bin-note" }, this.libraryError ? `The library could not load (${this.libraryError}).` : "Loading the library…")];
    if (!lib.length) return [h("p", { class: "muted small ed-bin-note" }, "Nothing saved yet. Select a character on the timeline and press Save to library in the Inspector, or press Save as reusable clip on a finished export; it is then here for every video.")];
    return lib.map(it => h("div", { class: "ed-item" },
      h("div", { class: "ed-item-thumb" + (it.kind === "render" ? " video" : "") }, it.thumb_url ? h("img", { src: it.thumb_url, alt: "" }) : null),
      h("div", { class: "ed-item-text" }, h("div", { class: "ed-item-name" }, it.name),
        h("div", { class: "muted small", title: it.note || "" }, this.libraryMeta(it))),
      h("button", { class: "ed-remove", title: "Remove from the library", onclick: () => this.removeLibraryItem(it) }, "×"),
      it.kind === "template" ? h("span", { class: "muted small ed-tpl-hint", title: "A template starts a new edit: press Start over… and choose From a template" }, "Start over…")
        : h("button", { class: "ed-add", title: "Add at playhead", onclick: () => this.addLibraryItem(it) }, "+")));
  }

  async addLibraryItem(it) {
    if (this.dirty && !(await this.save("leave"))) return;
    try {
      const p = await this.ctx.api("POST", `${this.base}/library`, { item: it.id });
      this.setPayload(p, true);
      const added = this.binItems().find(x => x.aid === p.asset);
      if (added && added.kind !== "model") this.addItem(added); else this.update();
      this.ctx.toast(it.kind === "model" ? `${it.name} added from the library: it is in Project media, to be cast in 3D scenes` : `${it.name} added from the library`);
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  async removeLibraryItem(it) {
    if (!confirm(`Remove ${it.name} from the library? Videos that use it keep their own copies.`)) return;
    try {
      this.library = (await this.ctx.api("DELETE", `/api/library/${encodeURIComponent(it.id)}`)).items;
      if (!this.doc || this.showStart) this.render(); else this.update(["bin", "inspector"]);
      this.ctx.toast(`${it.name} removed from the library`);
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  // The Save character dialog (the design's "Save character to library")
  openSaveCharacter(c) {
    const a = this.asset(c);
    if (!a) return;
    this.modal = { kind: "save", clip: c.id, asset: c.asset, name: (c.name || a.name || "Character").replace(/\.[a-z0-9]{2,4}$/i, ""), busy: false, error: null };
    this.update(["modal"]);
  }

  saveDialog(m, close) {
    const h = this.h, a = this.doc.assets[m.asset], url = this.thumbUrl(m.asset);
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": "Save character to library" },
      h("h2", {}, "Save character to library"),
      h("div", { class: "ed-save-row" },
        h("div", { class: "ed-save-thumb" }, url ? h("img", { src: url, alt: "" }) : null),
        h("div", { class: "ed-save-fields" },
          h("label", { class: "muted small", for: "ed-save-name" }, "Name"),
          h("input", { id: "ed-save-name", value: m.name, oninput: e => { m.name = e.target.value; }, onkeydown: e => { if (e.key === "Enter") this.saveCharacter(); } }),
          h("p", { class: "muted small" }, "Saved with its source, licence and credit. Each project keeps its own copy, so edits reopen even if the library entry is removed."),
          a && a.kind === "model" ? h("p", { class: "muted small" }, "Its file, its clips and expressions, and its voice go with it.") : null,
          a && a.kind === "rig" ? h("p", { class: "muted small" }, `Its ${a.parts.length} part${a.parts.length === 1 ? "" : "s"}, their pivots and parents, and its ${Object.keys(a.poses || {}).length} saved pose${Object.keys(a.poses || {}).length === 1 ? "" : "s"} go with it.`) : null,
          a && a.kind === "image" && !a.alpha ? h("p", { class: "small ed-note" }, "This picture has no transparency, so it keeps its background. Cancel and press Remove background… in the Inspector first if it should be cut out.") : null)),
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy }, "Cancel"),
        h("button", { class: "primary", disabled: m.busy, onclick: () => this.saveCharacter() }, m.busy ? "Saving…" : "Save to library")));
  }

  async saveCharacter() {
    const m = this.modal;
    if (!m || m.kind !== "save" || m.busy) return;
    const name = m.name.trim();
    if (!name) { m.error = "Give the character a name"; this.update(["modal"]); return; }
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing went to the library."; this.update(["modal"]); return; }
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const r = await this.ctx.api("POST", "/api/library", { project: this.slug, asset: m.asset, clip: m.clip, name });
      this.library = r.library.items;
      if (r.editor) this.setPayload(r.editor, true);
      this.modal = null;
      this.update();
      this.ctx.toast(`${name} saved to the library`);
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }

  // The Save as template dialog: the whole edit with its media into the library, for new videos to start from
  openSaveTemplate() {
    this.modal = { kind: "template", name: this.ctx.project.title || "Template", note: "", busy: false, error: null };
    this.update(["modal"]);
  }

  templateDialog(m, close) {
    const h = this.h, n = this.doc.clips.length, used = new Set(this.doc.clips.map(c => c.asset).filter(Boolean));
    const frames = Math.max(0, ...this.doc.clips.map(c => c.start + c.len));
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": "Save as template" },
      h("h2", {}, "Save as template"),
      h("div", { class: "ed-save-fields" },
        h("label", { class: "muted small", for: "ed-tpl-name" }, "Name"),
        h("input", { id: "ed-tpl-name", value: m.name, oninput: e => { m.name = e.target.value; }, onkeydown: e => { if (e.key === "Enter") this.saveTemplate(); } }),
        h("label", { class: "muted small", for: "ed-tpl-note" }, "Note"),
        h("input", { id: "ed-tpl-note", value: m.note, placeholder: "What it is for", oninput: e => { m.note = e.target.value; } }),
        h("p", { class: "muted small" }, `The timeline (${n} clip${n === 1 ? "" : "s"}, ${clockText(frames)}) and the ${used.size} media file${used.size === 1 ? "" : "s"} its clips use go into the library. A new video starts from it on the Start screen (From a template) or from the Videos page; each video gets its own copies.`)),
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy }, "Cancel"),
        h("button", { class: "primary", disabled: m.busy, onclick: () => this.saveTemplate() }, m.busy ? "Saving…" : "Save to library")));
  }

  async saveTemplate() {
    const m = this.modal;
    if (!m || m.kind !== "template" || m.busy) return;
    const name = m.name.trim();
    if (!name) { m.error = "Give the template a name"; this.update(["modal"]); return; }
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved, so nothing went to the library."; this.update(["modal"]); return; }
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const r = await this.ctx.api("POST", "/api/library", { project: this.slug, template: true, name, note: m.note.trim() });
      this.library = r.library.items;
      this.modal = null;
      this.update();
      this.ctx.toast(`${name} saved to the library as a template`);
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }

  newId(prefix) {
    let n = 1;
    while (this.doc.clips.some(c => c.id === `${prefix}${n}`)) n++;
    return `${prefix}${n}`;
  }

  // An item from the bin becomes a clip at the playhead on its natural track
  // A picture for an asset's thumbnail: its own file, or a rig's widest part (its body, as a rule: the first part is
  // the one at the back, such as a drawn character's leg)
  thumbUrl(aid) {
    const a = this.doc.assets[aid];
    if (!a) return null;
    if (a.kind === "rig") {
      const big = a.parts.filter(p => this.urls[p.asset]).reduce((b, p) => (!b || p.w > b.w ? p : b), null);
      return big ? this.urls[big.asset].file : null;
    }
    if (a.kind === "model") return (this.urls[aid] || {}).thumb || null;   // its portrait
    return a.kind === "image" && this.urls[aid] ? this.urls[aid].file : null;
  }

  // ---------------------------------------------------------------- 3D characters (TASK-117): a .glb, or the sample robot
  // A 3D character joins Project media through a job (Blender reads its clips and draws its portrait). It is asked
  // how it may be used first; it is then cast in 3D scenes, and has a voice like any character. A third way
  // (TASK-125): fal.ai makes one from a picture of the edit, paid, with its estimate first like every generation.
  openModelImport(file = null) {
    this.modal = { kind: "model-import", file, sample: !file, ai: false, picture: "", estimate: null, name: file ? file.name.replace(/\.glb$/i, "") : "", licence: "", credit: "", busy: false, error: null, stage: null };
    this.update(["modal"]);
  }
  async modelFromPicture() {
    const m = this.modal;
    if (!m || m.kind !== "model-import") return;
    m.ai = true; m.sample = false; m.file = null; m.name = "";
    this.update(["modal"]);
    try {
      const est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_model_ai" });
      if (this.modal === m) m.estimate = est;
    } catch (e) { if (this.modal === m) m.estimate = { error: e.message }; }
    if (this.modal === m) this.update(["modal"]);
  }
  modelFromPicturePane(m) {
    const h = this.h, settings = (this.ctx.status && this.ctx.status.settings) || {}, est = m.estimate;
    const pictures = Object.entries(this.doc.assets).filter(([, a]) => a.kind === "image");
    const cost = est && !est.error ? `$${(est.usd || 0).toFixed(2)}` : "…";
    const fact = (x, y) => h("div", { class: "ed-fact" }, h("span", { class: "muted" }, x), h("span", {}, y));
    return { cost, ready: !!m.picture && !!est && !est.error && !this.setupProblems("model_ai").length, pane: h("div", { class: "stack" },
      h("p", { class: "muted small" }, "The picture is sent to fal.ai, which answers with a 3D model of what it shows. It works best with one character alone, whole and facing the viewer, on a plain background. It takes a few minutes."),
      h("label", { class: "muted small", for: "ed-model-picture" }, "Picture"),
      pictures.length ? h("select", { id: "ed-model-picture", disabled: m.busy, onchange: e => { m.picture = e.target.value; this.update(["modal"]); } },
        h("option", { value: "", selected: !m.picture ? true : null }, "Choose a picture of the edit…"),
        pictures.map(([aid, a]) => h("option", { value: aid, selected: m.picture === aid ? true : null }, a.name || "picture")))
        : h("p", { class: "small", id: "ed-model-picture" }, "The edit has no picture yet: import one, or generate a character first."),
      h("label", { class: "muted small", for: "ed-model-name" }, "Name"),
      h("input", { id: "ed-model-name", value: m.name, maxlength: 80, placeholder: "The name its lines use", disabled: m.busy, oninput: e => { m.name = e.target.value; } }),
      h("div", { class: "ed-facts ed-gen-facts" },
        fact("Provider", `fal.ai · ${settings.AI_MODEL3D_MODEL || "the model set in Settings"}`),
        fact("Expected output", "1 3D character · it walks and runs when the model gives it a skeleton; without one it stands, and slides when it moves"),
        h("div", { class: "ed-fact" }, h("span", { class: "muted" }, "Estimated cost"), h("strong", { class: "ed-cost" }, cost),
          h("span", { class: "muted small" }, est && !est.error && est.spent != null ? `Spent in this project: $${est.spent.toFixed(2)}` : ""))),
      est && est.error ? h("p", { class: "ed-state bad" }, `The estimate could not load (${est.error}).`) : null,
      h("p", { class: "muted small" }, "It is AI-generated, and a video that shows it is marked so.")) };
  }
  modelImportDialog(m, close) {
    const h = this.h, missing = this.setupProblems(m.ai ? "model_ai" : "model"), settings = (this.ctx.status && this.ctx.status.settings) || {};
    const ai = m.ai ? this.modelFromPicturePane(m) : null;
    const pick = h("input", { type: "file", hidden: true, accept: ".glb", onchange: () => {
      if (pick.files.length) { m.file = pick.files[0]; m.sample = false; m.ai = false; m.name = m.name || m.file.name.replace(/\.glb$/i, ""); this.update(["modal"]); } } });
    const radio = (value, label) => h("label", { class: "row" }, h("input", { type: "radio", name: "ed-model-licence", checked: m.licence === value,
      onchange: () => { m.licence = value; this.update(["modal"]); } }), h("span", {}, label));
    const ready = ai ? ai.ready : !missing.length && (m.sample || (m.file && m.licence && (m.licence !== "credit" || m.credit.trim())));
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": "Add a 3D character" },
      h("h2", {}, "Add a 3D character"),
      h("p", { class: "muted small" }, "A 3D character is a .glb file with a body, a skeleton and movement clips (a walk, a wave), as most free character packs offer. It is cast in 3D scenes, which Blender renders on this computer."),
      missing.length ? h("p", { class: "ed-state bad" }, missing.join(" ")) : null,
      h("div", { class: "row ed-ways" },
        h("button", { class: m.sample ? "active" : "", "aria-pressed": String(m.sample), disabled: m.busy, onclick: () => { m.sample = true; m.ai = false; m.file = null; this.update(["modal"]); } }, "The sample robot"),
        h("button", { class: !m.sample && !m.ai ? "active" : "", "aria-pressed": String(!m.sample && !m.ai), disabled: m.busy, onclick: () => pick.click() }, m.file ? "Another .glb file…" : "A .glb file…"), pick,
        settings.AI_MODEL3D_MODEL ? h("button", { class: m.ai ? "active" : "", "aria-pressed": String(m.ai), disabled: m.busy, title: "fal.ai makes a 3D model of what a picture of the edit shows (paid)",
          onclick: () => this.modelFromPicture() }, "From a picture, with AI") : null),
      ai ? ai.pane : m.sample ? h("p", { class: "small" }, "A robot that walks, runs, waves, dances, nods and sits, with three expressions. It is free to use and needs no credit (CC0).")
        : h("div", { class: "stack" },
          h("p", { class: "small" }, m.file ? `${m.file.name} · ${(m.file.size / 1e6).toFixed(1)} MB (up to 50 MB)` : "Choose a .glb file."),
          h("label", { class: "muted small", for: "ed-model-name" }, "Name"),
          h("input", { id: "ed-model-name", value: m.name, maxlength: 80, oninput: e => { m.name = e.target.value; } }),
          h("p", { class: "muted small", style: "margin:.4rem 0 0" }, "How may this model be used? Its page says so."),
          radio("own", "I made it, or I own it"),
          radio("cc0", "Free to use, no credit needed (CC0, public domain)"),
          radio("credit", "Free to use with credit (CC BY and the like)"),
          m.licence === "credit" ? h("input", { id: "ed-model-credit", value: m.credit, maxlength: 200, placeholder: "Its name, its maker and its licence, as its page asks", "aria-label": "The credit's line",
            oninput: e => { m.credit = e.target.value; this.update(["modal"]); } }) : null,
          m.licence === "credit" ? h("p", { class: "muted small" }, "The line goes into the description of a video that shows the character.") : null),
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      m.busy ? h("p", { class: "muted small" }, m.stage ? `${m.stage}…` : ai ? "Sending the picture to fal.ai…" : "Blender is reading the model and drawing its portrait…") : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy }, "Cancel"),
        h("button", { class: "primary", disabled: m.busy || !ready, onclick: () => this.addModel() }, m.busy ? (ai ? "Making…" : "Adding…") : ai ? `Confirm ${ai.cost} and make the character` : m.sample ? "Add the sample robot" : "Add to Project media")));
  }
  async addModel() {
    const m = this.modal;
    if (!m || m.kind !== "model-import" || m.busy) return;
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved first."; this.update(["modal"]); return; }
    const form = new FormData();
    if (m.sample) form.append("sample", "1");
    else if (!m.ai) { form.append("file", m.file, m.file.name); form.append("name", m.name.trim()); form.append("licence", m.licence); form.append("credit", m.credit.trim()); }
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const before = new Set(Object.keys(this.doc.assets));
      const job = m.ai ? await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, { action: "editor_model_ai", source: m.picture, name: m.name.trim() })
        : await this.ctx.api("POST", `${this.base}/model`, form, true);
      for (;;) {
        await new Promise(r => setTimeout(r, 700));
        const j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`);
        if (m.ai && j.stage && j.stage.name && j.stage.name !== m.stage) { m.stage = j.stage.name; if (this.modal === m) this.update(["modal"]); }
        if (j.status === "failed") throw new Error(j.error || "The model could not be added; the Log tab says why");
        if (j.status === "done") break;
      }
      this.setPayload(await this.ctx.api("GET", this.base), true);
      const aid = Object.keys(this.doc.assets).find(id => !before.has(id) && this.doc.assets[id].kind === "model");
      this.modal = aid ? { kind: "model", asset: aid } : null;
      this.update();
      this.ctx.toast(aid ? `${this.doc.assets[aid].name} is in Project media` : "The 3D character was added");
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }
  // A 3D character's own dialog: what it can do (its clips and expressions), how it may be used, its voice, the library
  openModel(aid) {
    this.modal = { kind: "model", asset: aid };
    this.update(["modal"]);
  }
  modelDialog(m, close) {
    const h = this.h, a = this.doc.assets[m.asset], d = this.models[m.asset], url = this.thumbUrl(m.asset);
    if (!a) return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog" }, h("p", {}, "This 3D character is no longer in the edit."),
      h("div", { class: "ed-actions-end" }, h("button", { onclick: close }, "Close")));
    const plays = { loop: "plays over and over", hold: "plays once and stays", once: "plays once" };
    const section = (title, ...kids) => h("div", { class: "ed-section" }, title ? h("div", { class: "ed-section-title" }, title) : null, ...kids);
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": `3D character ${a.name}` },
      h("h2", {}, a.name || "3D character"),
      h("div", { class: "ed-save-row" },
        h("div", { class: "ed-save-thumb" }, url ? h("img", { src: url, alt: "" }) : null),
        h("div", { class: "ed-save-fields" },
          h("p", { class: "small" }, a.meta || "3D character"),
          h("p", { class: "muted small" }, (a.prov || {}).text || ""),
          h("p", { class: "muted small" }, "It is cast in 3D scenes: ask the Assistant for a 3D scene with it. It is not placed on a track."))),
      !d ? h("p", { class: "ed-state bad" }, "What Blender read in this model is missing from the video's folder, so it cannot be cast. Add the model again.")
        : section("What it can do",
          d.clips.length ? h("ul", { class: "small ed-model-clips" }, d.clips.map(c => h("li", {}, h("b", {}, c.name), ` · ${c.seconds.toFixed(1)} s · ${plays[c.plays] || c.plays}`)))
            : h("p", { class: "small" }, "It has no movement clips: it stands still, as a thing on a set."),
          d.expressions.length ? h("p", { class: "small" }, `Expressions: ${d.expressions.join(", ")}.`) : h("p", { class: "muted small" }, "It has no expressions."),
          d.speaks ? h("p", { class: "small ed-model-speaks" }, `In a 3D shot, ${d.speaks}.`) : null,
          d.roles.sit ? h("p", { class: "small ed-model-sits" }, `It sits down with ${d.roles.sit}` + (d.roles.stand ? ` and gets up with ${d.roles.stand}.` : ", and has no clip for getting up.")) : null,
          d.hands && d.hands.length ? h("p", { class: "small ed-model-hands" }, `It can hold a small thing in its ${d.hands.join(" or ")} hand.`) : null,
          d.clips.length ? h("p", { class: "muted small" }, `It walks with ${d.roles.walk || "no clip (it slides)"} and stands about with ${d.roles.idle || "no clip (it stands still)"}.`) : null),
      this.voiceSection({ asset: m.asset, name: a.name }, a, section),
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: () => { this.modal = { kind: "save", clip: null, asset: m.asset, name: a.name || "3D character", busy: false, error: null }; this.update(["modal"]); } }, "Save to library"),
        h("button", { class: "primary", onclick: close }, "Close")));
  }

  // ---------------------------------------------------------------- character rigs: parts, pivots, parents and poses
  singlePictures() {   // the pictures that can be a part or a frame of a flip-book: every picture that is not a flip-book
    return Object.entries(this.doc.assets).filter(([, a]) => a.kind === "image" && !(a.pictures || []).length);
  }
  openRig() {
    const pics = this.singlePictures();
    if (!pics.length) { this.ctx.toast("Import or generate the character's pictures first: one transparent PNG per part", true); return; }
    const picked = {}, sizes = {};
    for (const [aid, a] of pics) if (a.alpha) (sizes[`${a.width}×${a.height}`] ||= []).push(aid);
    const clear = Object.values(sizes).flat(), group = Object.entries(sizes).sort((p, q) => q[1].length - p[1].length)[0];
    let why;
    if (group && group[1].length >= 2) {   // the layers of one drawing, exported together, share a size
      for (const aid of group[1]) picked[aid] = true;
      why = `Ticked: the ${group[1].length} transparent pictures of ${group[0]}, the size the layers of one drawing share.`;
    } else if (clear.length && clear.length <= 3) {
      for (const aid of clear) picked[aid] = true;
      why = null;
    } else why = clear.length ? "Nothing is ticked: no two transparent pictures share a size, as the layers of one drawing would." : null;
    this.modal = { kind: "rig", name: "Character", picked, busy: false, error: null, why };
    this.update(["modal"]);
  }
  rigDialog(m, close) {
    const h = this.h, pics = this.singlePictures();
    const n = Object.keys(m.picked).filter(k => m.picked[k]).length;
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": "Assemble a character" },
      h("h2", {}, "Assemble a character"),
      h("p", { class: "muted small" }, "Tick the pictures that are its parts: the layers of one drawing, exported at the same size, line up as they are. Each part then gets a pivot, a parent and poses in the Inspector."),
      m.why ? h("p", { class: "muted small" }, m.why) : null,
      h("label", { class: "muted small", for: "ed-rig-name" }, "Name"),
      h("input", { id: "ed-rig-name", value: m.name, oninput: e => { m.name = e.target.value; } }),
      h("div", { class: "ed-rig-pick" }, pics.map(([aid, a]) => h("label", {},
        h("input", { type: "checkbox", checked: !!m.picked[aid], onchange: e => { m.picked[aid] = e.target.checked; this.update(["modal"]); } }),
        this.urls[aid] && this.urls[aid].file ? h("img", { src: this.urls[aid].file, alt: "" }) : h("span", { class: "ed-item-thumb image" }),
        h("span", {}, a.name || aid, " ", h("span", { class: "muted small" }, a.alpha ? "transparent" : "no transparency"))))),
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy }, "Cancel"),
        h("button", { class: "primary", disabled: m.busy || !n, onclick: () => this.assembleRig() }, m.busy ? "Assembling…" : n ? `Assemble from ${n} part${n === 1 ? "" : "s"}` : "Tick at least one picture")));
  }
  async assembleRig() {
    const m = this.modal;
    if (!m || m.kind !== "rig" || m.busy) return;
    const parts = Object.keys(m.picked).filter(k => m.picked[k]), name = m.name.trim() || "Character";
    if (!parts.length) { m.error = "Tick at least one picture"; this.update(["modal"]); return; }
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved first."; this.update(["modal"]); return; }
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const p = await this.ctx.api("POST", `${this.base}/rig`, { name, parts });
      this.setPayload(p, true);
      this.modal = null;
      this.update();
      const it = this.binItems().find(x => x.aid === p.asset);
      if (it) this.addItem(it);
      this.ctx.toast(`${name} assembled from ${parts.length} part${parts.length === 1 ? "" : "s"}`);
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }
  // ---------------------------------------------------------------- Draw (TASK-101): the drawing tool over the Editor
  // A new drawing is a picture (an item cut out around what was drawn and see-through, or a backdrop when it has a
  // background) or a character in parts; one drawn here before opens again and is drawn in place when saved.
  async openDraw(aid = null) {
    const toast = this.ctx.toast, settings = (this.ctx.status || {}).settings || {};
    if (this.dirty && !(await this.save("leave"))) { toast("The edit could not be saved first", true); return; }
    let kept = null, tool;
    try {
      if (aid) kept = await this.ctx.api("GET", `${this.base}/drawn/${encodeURIComponent(aid)}`);
      tool = await import("./draw.js");
    } catch (e) { toast(aid ? e.message : `The drawing tool could not load (${e.message})`, true); return; }
    const name = aid ? (this.doc.assets[aid] || {}).name || "The drawing" : "";
    // Pictures to trace over (TASK-103): the edit's own, without the parts of its characters and the drawing itself
    const parts = new Set(Object.values(this.doc.assets).flatMap(a => (a.kind === "rig" ? a.parts.flatMap(p => [p.asset, ...Object.values(p.shapes || {})]) : [])));
    const traces = this.singlePictures().filter(([id]) => id !== aid && !parts.has(id) && this.urls[id] && this.urls[id].file)
      .slice(0, TRACE_PICTURES).map(([id, a]) => ({ label: a.name || id, url: this.urls[id].file }));
    tool.openDrawing({ h: this.h, toast, kind: kept ? kept.kind : "picture", kinds: kept ? null : ["picture", "character"], traces,
      drawing: kept ? kept.drawing : null, title: kept ? `Edit ${name}` : "Draw", colours: settings.DRAW_COLOURS, steady: settings.DRAW_STEADY !== false,
      starters: !kept && settings.DRAW_STARTER_POSES !== false,
      saves: [{ id: "save", label: kept ? "Save changes" : "Add to the edit", primary: true }],
      onSave: async (drawing, _id, kind) => {
        const p = await this.ctx.api("POST", `${this.base}/drawn`, { kind, drawing, replace: aid });
        this.setPayload(p, true);
        this.update();
        if (!aid) { const it = this.binItems().find(x => x.aid === p.asset); if (it) this.addItem(it); }
        const poses = kind === "character" ? Object.keys((this.doc.assets[p.asset] || {}).poses || {}) : [];
        toast(aid ? `${name} is drawn again` : kind === "character" ? `${drawing.name} is on the timeline`
          + (poses.length ? `, with poses to start from (${poses.join(", ")})` : "") + "; its parts and poses are in the Inspector"
          : "Your drawing is in Project media and on the timeline");
      } });
  }

  // ---------------------------------------------------------------- charts: drawn by the app from numbers (TASK-109)
  // A new chart joins Project media and the timeline: a picture, or a clip when it builds up. One made before opens
  // again with its numbers and is drawn again in place.
  async openChart(aid = null) {
    const toast = this.ctx.toast;
    if (this.dirty && !(await this.save("leave"))) { toast("The edit could not be saved first", true); return; }
    let kept = null;
    try { if (aid) kept = await this.ctx.api("GET", `${this.base}/chart/${encodeURIComponent(aid)}`); }
    catch (e) { toast(e.message, true); return; }
    const name = aid ? (this.doc.assets[aid] || {}).name || "The chart" : "";
    const moves = kept ? !!kept.chart.animate : null;
    const pictures = this.singlePictures().filter(([id]) => !this.charts.has(id)).slice(0, CHART_PICTURES).map(([id, a]) => ({ id, name: a.name || id }));
    this.ctx.chartDialog({ chart: kept ? kept.chart : null, slug: this.slug, canvas: this.doc.canvas, title: aid ? `Edit ${name}` : "Chart",
      note: aid ? "The chart is drawn again in place: its clips on the timeline show the new one."
        : "The chart joins Project media and the timeline in the edit’s own size: a picture, or a clip when it builds up.",
      length: moves === false ? null : (kept && kept.length) || CHART_SECONDS, fixed: moves, pictures,
      stillNote: moves === null ? "Off: a still picture, for as long as its clip on the timeline." : moves ? "" : "This chart is a still picture.",
      doneLabel: aid ? "Save changes" : "Add to the edit",
      done: async (chart, length) => {
        try {
          toast("Drawing the chart…");
          const p = await this.ctx.api("POST", `${this.base}/chart`, { chart, length, replace: aid });
          this.setPayload(p, true);
          this.update();
          if (!aid) { const it = this.binItems().find(x => x.aid === p.asset); if (it) this.addItem(it); }
          toast(aid ? `${name} is drawn again` : "The chart is in Project media and on the timeline");
        } catch (e) { toast(e.message, true); }
      } });
  }

  // ---------------------------------------------------------------- flip-books: pictures shown in turn (TASK-056)
  openFlip() {
    const pics = this.singlePictures();
    if (pics.length < 2) { this.ctx.toast("Import, cut out or generate at least two pictures first: a flip-book shows them in turn", true); return; }
    this.modal = { kind: "flip", name: "Flip-book", order: [], rate: FLIP_RATE, busy: false, error: null };
    this.update(["modal"]);
  }
  toggleFlipPicture(aid) {   // ticked pictures play in the order they were ticked
    const m = this.modal;
    if (!m || m.kind !== "flip") return;
    m.order = m.order.includes(aid) ? m.order.filter(x => x !== aid) : [...m.order, aid];
    this.update(["modal"]);
  }
  flipDialog(m, close) {
    const h = this.h, pics = this.singlePictures(), n = m.order.length;
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": "Make a flip-book" },
      h("h2", {}, "Make a flip-book"),
      h("p", { class: "muted small" }, "Tick the pictures in the order they play: the frames of a walk, a blink or a flame, cut from a sheet or drawn one by one. The clip shows them in turn from its start, at this rate; the Inspector changes the rate later."),
      h("label", { class: "muted small", for: "ed-flip-name" }, "Name"),
      h("input", { id: "ed-flip-name", value: m.name, oninput: e => { m.name = e.target.value; } }),
      h("label", { class: "ed-flip-rate" }, h("span", { class: "muted small" }, "Rate"),
        h("input", { id: "ed-flip-rate", type: "number", min: 1, max: FPS, step: 1, value: m.rate, style: "width:4.5rem",
          onchange: e => { m.rate = Math.min(FPS, Math.max(1, Math.round(Number(e.target.value)) || FLIP_RATE)); e.target.value = m.rate; } }),
        h("span", { class: "muted small" }, "pictures a second")),
      h("div", { class: "ed-rig-pick ed-flip-pick" }, pics.map(([aid, a]) => { const at = m.order.indexOf(aid); return h("label", {},
        h("input", { type: "checkbox", checked: at >= 0, onchange: () => this.toggleFlipPicture(aid) }),
        h("span", { class: "ed-flip-n" + (at >= 0 ? "" : " muted") }, at >= 0 ? String(at + 1) : "·"),
        this.urls[aid] && this.urls[aid].file ? h("img", { src: this.urls[aid].file, alt: "" }) : h("span", { class: "ed-item-thumb image" }),
        h("span", {}, a.name || aid, " ", h("span", { class: "muted small" }, `${a.width}×${a.height}`))); })),
      m.error ? h("p", { class: "ed-state bad" }, m.error) : null,
      h("div", { class: "ed-actions-end" },
        h("button", { onclick: close, disabled: m.busy }, "Cancel"),
        h("button", { class: "primary", disabled: m.busy || n < 2, onclick: () => this.makeFlip() }, m.busy ? "Making…" : n >= 2 ? `Make from ${n} pictures` : "Tick at least two pictures")));
  }
  async makeFlip() {
    const m = this.modal;
    if (!m || m.kind !== "flip" || m.busy) return;
    const pictures = [...m.order], name = m.name.trim() || "Flip-book";
    if (pictures.length < 2) { m.error = "Tick at least two pictures"; this.update(["modal"]); return; }
    if (this.dirty && !(await this.save("leave"))) { m.error = "The edit could not be saved first."; this.update(["modal"]); return; }
    m.busy = true; m.error = null;
    this.update(["modal"]);
    try {
      const p = await this.ctx.api("POST", `${this.base}/flip`, { name, pictures, rate: m.rate });
      this.setPayload(p, true);
      this.modal = null;
      this.update();
      const it = this.binItems().find(x => x.aid === p.asset);
      if (it) this.addItem(it);
      this.ctx.toast(`${name} made from ${pictures.length} pictures`);
    } catch (e) {
      m.busy = false; m.error = e.message;
      this.update(["modal"]);
    }
  }
  setFlipRate(aid, rate) {
    const v = Math.min(FPS, Math.max(1, Math.round(rate)));
    this.commit(d => { const a = d.assets[aid]; a.rate = v; a.meta = `Flip-book · ${a.pictures.length} pictures · ${v}/s`; }, true, ["preview", "bin"]);
  }
  flipSection(c, a, section, slider) {
    const h = this.h, n = a.pictures.length, rate = a.rate || FLIP_RATE, inClip = this.frame >= c.start && this.frame < endOf(c);
    const at = inClip ? flipIndex(a, this.frame - c.start) + 1 : 0;
    return section("Flip-book",
      h("p", { class: "muted small" }, `${n} pictures show in turn from the clip's start, each for ${(FPS / rate).toFixed(1)} frames.${at ? ` Picture ${at} is at the playhead.` : ""}`),
      slider("Rate", 1, FPS, Math.round(rate), `${Math.round(rate)}/s`, v => this.setFlipRate(c.asset, v)));
  }
  // A character's voice (TASK-081): the one its lines are read in, chosen with the voice picker; given one of the
  // Character voices (Settings) when it first speaks without one. A library character keeps it there on request.
  voiceSection(c, a, section) {
    const h = this.h, name = a.name || c.name || "this character";
    const item = this.libraryItem(c.saved || (a.prov && a.prov.library) || "");
    const same = item && ((item.voice || {}).id || "") === ((a.voice || {}).id || "");
    // Who else speaks in this voice (the reason each character has its own: they should not sound alike)
    const narrator = ((this.payload || {}).voices || {}).narrator || {}, cast = this.speakers();
    const alike = !a.voice ? [] : [...(narrator.id === a.voice.id ? ["the narrator"] : []),
      ...cast.filter(([aid, b]) => aid !== c.asset && b.voice && b.voice.id === a.voice.id).map(([aid]) => this.speakerName(aid, cast))];
    return section("Voice",
      h("p", { class: "small ed-voice-now" }, a.voice ? `Speaks in ${this.voiceText(a.voice)}.`
        : "No voice of its own yet: it is given one of the Character voices (Settings) when it first speaks, one the narrator and the other characters do not use."),
      alike.length ? h("p", { class: "small warn-text ed-voice-alike" }, `${alike.join(", ")} ${alike.length > 1 ? "speak" : "speaks"} in this voice too: choose another so they sound different.`.replace(/^t/, "T")) : null,
      h("div", { class: "row" },
        h("button", { class: "small", disabled: !this.ctx.voicePicker, onclick: () => this.ctx.voicePicker({
          heading: `Voice for ${name}`, current: a.voice ? { ...a.voice, from: "character" } : null,
          fallback: a.voice ? "No voice of its own" : null, onPick: ({ id, name: vname }) => this.setVoice(c.asset, id, vname) }) }, "Choose…"),
        h("button", { class: "small ed-ai", onclick: () => this.openNarrate(c.asset) }, `Narrate as ${name}…`)),
      item && !same ? h("div", { class: "row ed-voice-lib" },
        h("span", { class: "muted small" }, `In the library: ${item.voice ? this.voiceText(item.voice) : "no voice"}.`),
        h("button", { class: "small", onclick: () => this.keepVoice(item, a.voice) }, a.voice ? "Keep this voice in the library" : "Clear it in the library")) : null);
  }
  setVoice(aid, id, name) {
    this.commit(d => { if (id) d.assets[aid].voice = { id, name: name || "" }; else delete d.assets[aid].voice; }, false, ["inspector", "modal"]);
  }
  async keepVoice(item, voice) {
    try {
      const r = await this.ctx.api("PUT", `/api/library/${encodeURIComponent(item.id)}/voice`, { voice: (voice || {}).id || "", name: (voice || {}).name || "" });
      this.library = r.library.items;
      this.update(["inspector", "bin"]);
      this.ctx.toast(voice ? `${item.name} keeps this voice in the library, for the next video` : `${item.name} has no voice in the library now`);
    } catch (e) { this.ctx.toast(e.message, true); }
  }
  partDescends(a, pid, ancestor) {   // whether part pid is ancestor, or follows it through its parents
    const byId = Object.fromEntries(a.parts.map(p => [p.id, p]));
    let cur = pid, n = 0;
    while (cur && n++ < 64) { if (cur === ancestor) return true; cur = (byId[cur] || {}).parent; }
    return false;
  }
  rigSections(c, a, section, slider) {
    const h = this.h, parts = a.parts || [], poses = a.poses || {}, names = Object.keys(poses);
    const pictures = this.singlePictures(), cap = s => s[0].toUpperCase() + s.slice(1);
    const mouths = parts.filter(p => Object.values(p.shapes || {}).some(Boolean)), nars = this.doc.clips.filter(x => x.track === "nar");
    const ui = this.rigUi[c.asset] || (this.rigUi[c.asset] = { part: parts[0] && parts[0].id, pose: REST_POSE });
    if (!parts.some(p => p.id === ui.part)) ui.part = parts[0] && parts[0].id;
    if (ui.pose !== REST_POSE && !poses[ui.pose]) ui.pose = REST_POSE;
    const part = parts.find(p => p.id === ui.part), i = parts.indexOf(part), current = ui.pose;
    const setPart = (key, v) => this.placePart(c.asset, part.id, key, v);
    const followers = part ? parts.filter(p => p.id !== part.id && this.partDescends(a, p.id, part.id)).length : 0;
    const inClip = this.frame >= c.start && this.frame <= endOf(c);
    const pp = part && current !== REST_POSE ? { ...PART_POSE, ...(poses[current][part.id] || {}) } : null;
    const keys = c.poses || [];
    return [
      section("Parts",
        h("p", { class: "muted small" }, "Drawn back to front in this order. A part sits at its centre, turns about its pivot and follows its parent."),
        h("div", { class: "ed-parts" }, parts.map(p => h("button", { type: "button", class: "small" + (p.id === ui.part ? " primary" : ""), "aria-pressed": String(p.id === ui.part),
          onclick: () => { ui.part = p.id; this.update(["inspector"]); } }, p.name || p.id))),
        part ? [
          slider("Width", 10, 200, Math.round(part.w), `${Math.round(part.w)}%`, v => setPart("w", v)),
          slider("Centre X", -50, 150, Math.round(part.x), `${Math.round(part.x)}%`, v => setPart("x", v)),
          slider("Centre Y", -50, 150, Math.round(part.y), `${Math.round(part.y)}%`, v => setPart("y", v)),
          followers ? h("label", { class: "row", title: "Its width and centre move them too: by as much, or grown with it about its centre. Untick to place this part alone." },
            h("input", { type: "checkbox", "aria-label": "Take along the parts that follow it", checked: !ui.alone, onchange: e => { ui.alone = !e.target.checked; } }),
            followers === 1 ? "Take along the part that follows it" : `Take along the ${followers} parts that follow it`) : null,
          slider("Pivot X", 0, 100, Math.round(part.px), `${Math.round(part.px)}%`, v => setPart("px", v)),
          slider("Pivot Y", 0, 100, Math.round(part.py), `${Math.round(part.py)}%`, v => setPart("py", v)),
          h("label", { class: "ed-slider" }, h("span", { class: "muted small" }, "Follows"),
            h("select", { onchange: e => this.setPartParent(c.asset, part.id, e.target.value) },
              h("option", { value: "", selected: !part.parent ? true : null }, "Nothing (the whole character)"),
              ...parts.filter(p => p.id !== part.id && !this.partDescends(a, p.id, part.id)).map(p => h("option", { value: p.id, selected: part.parent === p.id ? true : null }, p.name || p.id)))),
          h("div", { class: "row" },
            h("button", { class: "small", disabled: i <= 0, onclick: () => this.movePart(c.asset, part.id, -1) }, "Further back"),
            h("button", { class: "small", disabled: i >= parts.length - 1, onclick: () => this.movePart(c.asset, part.id, 1) }, "Further front")),
          h("p", { class: "muted small" }, "Mouth shapes, if this part is a mouth (its own picture is the closed mouth):"),
          ...MOUTH_SHAPES.map(shape => h("label", { class: "ed-slider" }, h("span", { class: "muted small" }, cap(shape)),
            h("select", { "aria-label": `${cap(shape)} mouth`, onchange: e => this.setPartShape(c.asset, part.id, shape, e.target.value) },
              h("option", { value: "", selected: !(part.shapes || {})[shape] ? true : null }, "—"),
              ...pictures.map(([pid, pa]) => h("option", { value: pid, selected: (part.shapes || {})[shape] === pid ? true : null }, pa.name || pid))))),
        ] : null),
      section("Poses",
        h("div", { class: "row" },
          h("select", { "aria-label": "Pose", onchange: e => { ui.pose = e.target.value; this.update(["inspector"]); } },
            h("option", { value: REST_POSE, selected: current === REST_POSE ? true : null }, "Rest (parts as placed)"),
            ...names.map(name => h("option", { value: name, selected: current === name ? true : null }, name))),
          h("button", { class: "small", onclick: () => this.newPose(c.asset, current) }, "New pose")),
        part && pp ? [
          slider("Turn", -180, 180, Math.round(pp.rot), `${Math.round(pp.rot)}°`, v => this.setPartPose(c.asset, current, part.id, "rot", v)),
          slider("Move X", -50, 50, Math.round(pp.dx), `${Math.round(pp.dx)}%`, v => this.setPartPose(c.asset, current, part.id, "dx", v)),
          slider("Move Y", -50, 50, Math.round(pp.dy), `${Math.round(pp.dy)}%`, v => this.setPartPose(c.asset, current, part.id, "dy", v)),
        ] : h("p", { class: "muted small" }, names.length
          ? "Choose a pose to turn and move its parts (the selected part above), or make a new one."
          : "Make a new pose to turn and move the parts. Set poses along the clip and the character moves from one to the next."),
        h("div", { class: "row" },
          h("button", { class: "small", disabled: !inClip, onclick: () => this.setPoseKey(c.id, current) },
            inClip ? `◆ Set ${current === REST_POSE ? "rest" : current} at ${timecode(this.frame)}` : "Move playhead onto clip"),
          current !== REST_POSE ? h("button", { class: "small ed-link", onclick: () => this.deletePose(c.asset, current) }, "Delete pose") : null),
        this.easeRow(c, keys, "Pose easing", (f, v) => this.setEase(c.id, "poses", f, v)),
        keys.length ? h("div", { class: "ed-pose-keys" }, keys.map(k => h("span", { class: "chip" }, `${timecode(c.start + k.f)} ${k.pose}${k.ease && k.ease !== "linear" ? ` · ${EASES.find(e => e[0] === k.ease)[1]}` : ""}`,
          h("button", { class: "ed-remove", title: "Remove this pose key", onclick: () => this.removePoseKey(c.id, k.f) }, "×")))) : null),
      section("Speech",
        h("p", { class: "muted small" }, "A mouth part switches its pictures with the narration's word timings."),
        mouths.length ? [
          h("label", { class: "ed-slider" }, h("span", { class: "muted small" }, "Mouth"),
            h("select", { "aria-label": "Mouth", onchange: e => this.setMouth(c.id, e.target.value, (c.mouth || {}).nar || null, !!(c.mouth || {}).own) },
              h("option", { value: "", selected: !c.mouth ? true : null }, "Does not speak"),
              ...mouths.map(p => h("option", { value: p.id, selected: c.mouth && c.mouth.part === p.id ? true : null }, p.name || p.id)))),
          c.mouth ? h("label", { class: "ed-slider" }, h("span", { class: "muted small" }, "Follows"),
            h("select", { "aria-label": "Follows", onchange: e => this.setMouth(c.id, c.mouth.part, e.target.value === "own" ? null : e.target.value || null, e.target.value === "own") },
              h("option", { value: "", selected: !c.mouth.nar && !c.mouth.own ? true : null }, "The narration playing (never another character’s line)"),
              h("option", { value: "own", selected: c.mouth.own ? true : null }, "Its own lines (read in its voice)"),
              ...nars.map(x => h("option", { value: x.id, selected: c.mouth.nar === x.id ? true : null }, x.name || x.id)))) : null,
          c.mouth && !Object.keys(this.mouths || {}).length ? h("p", { class: "muted small" },
            "No narration in this edit has word timings yet, so the mouth stays closed. Narration the pipeline made (Use prepared scenes) and Narrate with AI have them; an imported sound gets them with Find the word timings… in its Inspector.") : null,
        ] : h("p", { class: "muted small" }, "Give a part its mouth shapes above (Small, Open, Round) and the character can speak.")),
    ];
  }
  setPartShape(aid, pid, shape, picture) {
    this.commit(d => {
      const p = d.assets[aid].parts.find(x => x.id === pid), shapes = { ...(p.shapes || {}) };
      if (picture) shapes[shape] = picture; else delete shapes[shape];
      if (Object.keys(shapes).length) p.shapes = shapes;
      else {   // no shapes left: the part is no mouth, and no clip speaks through it
        delete p.shapes;
        for (const c of d.clips) if (c.asset === aid && c.mouth && c.mouth.part === pid) delete c.mouth;
      }
    }, false, ["preview", "inspector"]);
  }
  setMouth(id, pid, nar, own = false) {
    this.commit(d => {
      const c = d.clips.find(x => x.id === id);
      if (pid) c.mouth = own && !nar ? { part: pid, own: true } : { part: pid, nar: nar || null }; else delete c.mouth;
    }, false, ["preview", "inspector"]);
  }
  // A part placed anew from the Inspector. Its centre and its width take the parts that follow it along, unless the
  // Inspector's box is unticked for this character (rigUi[aid].alone)
  placePart(aid, pid, key, v) {
    const carry = !(this.rigUi[aid] || {}).alone;
    this.commit(d => { const a = d.assets[aid]; a.parts = partsCarried(a.parts, pid, key, v, carry); }, true, ["preview"]);
  }
  setPartParent(aid, pid, parent) {
    this.commit(d => { d.assets[aid].parts.find(p => p.id === pid).parent = parent || null; }, false, ["preview", "inspector"]);
  }
  movePart(aid, pid, dir) {
    this.commit(d => {
      const ps = d.assets[aid].parts, i = ps.findIndex(p => p.id === pid), j = i + dir;
      if (i < 0 || j < 0 || j >= ps.length) return;
      [ps[i], ps[j]] = [ps[j], ps[i]];
    }, false, ["preview", "inspector"]);
  }
  // A new saved pose, copied from the one shown; set at the playhead when it is on the selected clip of this rig
  newPose(aid, from) {
    const a = this.doc.assets[aid], names = Object.keys(a.poses || {});
    let n = names.length + 1, name = `Pose ${n}`;
    while (names.includes(name)) name = `Pose ${++n}`;
    const base = from !== REST_POSE && a.poses && a.poses[from] ? clone(a.poses[from]) : {};
    this.commit(d => { const r = d.assets[aid]; r.poses = { ...(r.poses || {}), [name]: base }; }, false, []);
    (this.rigUi[aid] || (this.rigUi[aid] = {})).pose = name;
    const c = this.sel ? this.clip(this.sel) : null;
    if (c && c.asset === aid && this.frame >= c.start && this.frame <= endOf(c)) this.setPoseKey(c.id, name);
    else this.update(["inspector", "preview"]);
  }
  setPartPose(aid, name, pid, key, v) {
    this.commit(d => {
      const r = d.assets[aid], pose = r.poses[name] || (r.poses[name] = {});
      pose[pid] = { ...PART_POSE, ...(pose[pid] || {}), [key]: v };
    }, true, ["preview"]);
  }
  deletePose(aid, name) {
    if (!confirm(`Delete the pose “${name}”? Clips that set it lose those keys.`)) return;
    this.commit(d => {
      const r = d.assets[aid];
      delete r.poses[name];
      for (const c of d.clips) if (c.asset === aid && c.poses) { c.poses = c.poses.filter(k => k.pose !== name); if (!c.poses.length) delete c.poses; }
    }, false, ["preview", "timeline"]);
    if (this.rigUi[aid]) this.rigUi[aid].pose = REST_POSE;
    this.update(["inspector"]);
  }
  setPoseKey(id, name) {
    this.commit(d => {
      const c = d.clips.find(x => x.id === id), lf = clamp(this.frame - c.start, 0, c.len);
      const old = (c.poses || []).find(k => k.f === lf), key = { f: lf, pose: name };
      if (old && old.ease) key.ease = old.ease;   // a key set again keeps its curve
      c.poses = [...(c.poses || []).filter(k => k.f !== lf), key].sort((p, q) => p.f - q.f);
    }, false, ["preview", "timeline", "inspector"]);
  }
  // The curve from a key to the next (`list` is "kfs" or "poses"); linear is stored as no curve. One undo step
  setEase(id, list, f, kind) {
    this.commit(d => {
      const c = d.clips.find(x => x.id === id), k = c && (c[list] || []).find(x => x.f === f);
      if (!k || (k.ease || "linear") === kind) return false;
      if (kind === "linear") delete k.ease; else k.ease = kind;
      if (list === "kfs") delete c.preset;
    }, false, ["preview", "timeline", "inspector"]);
  }
  // The Inspector's curve for the stretch of keys under the playhead: the key at or before it and the next one
  easeRow(c, keys, label, set) {
    const h = this.h, lf = this.frame - c.start;
    let i = -1;
    keys.forEach((k, n) => { if (k.f <= lf) i = n; });
    if (keys.length < 2) return null;
    if (i < 0 || i >= keys.length - 1) return h("p", { class: "muted small" }, `${label}: put the playhead between two keys to choose how it moves from one to the next.`);
    const a = keys[i], b = keys[i + 1];
    return h("label", { class: "ed-slider" }, h("span", { class: "muted small" }, label),
      h("select", { "aria-label": label, title: `From ${timecode(c.start + a.f)} to ${timecode(c.start + b.f)}`, onchange: e => set(a.f, e.target.value) },
        ...EASES.map(([v, name]) => h("option", { value: v, selected: (a.ease || "linear") === v ? true : null }, name))),
      h("span", { class: "ed-mono small" }, `${timecode(c.start + a.f)}→${timecode(c.start + b.f)}`));
  }
  removePoseKey(id, f) {
    this.commit(d => { const c = d.clips.find(x => x.id === id); c.poses = (c.poses || []).filter(k => k.f !== f); if (!c.poses.length) delete c.poses; },
      false, ["preview", "timeline", "inspector"]);
  }

  addItem(it, start = this.frame) {
    const at = Math.max(0, start);
    const a = it.aid ? this.doc.assets[it.aid] : null;
    let len = it.title ? DEFAULT_LEN.title : a.kind === "image" || a.kind === "rig" ? DEFAULT_LEN.image : a.frames;
    len = Math.max(1, len);
    const id = this.newId(it.title ? "t" : it.track === "bg" ? "b" : it.track === "char" ? "c" : "a");
    const clip = it.title
      ? { id, track: "title", text: "Title", name: "Title", start: at, len, ...POSE, y: 22, kfs: [] }
      : isAudio({ track: it.track })
        ? { id, track: it.track, asset: it.aid, name: a.name, start: at, len, in: 0, vol: it.track === "mus" ? 35 : 80, fade_in: 0, fade_out: 0 }
        : { id, track: it.track, asset: it.aid, name: a.name, start: at, len, in: 0, ...POSE, y: it.track === "char" ? 66 : 50, kfs: [],
            // a 3D layer covers the canvas as its camera framed it (videogen/scene3d.py LAYER_POSE)
            ...(it.track === "char" && a.kind === "video" ? { y: 50, scale: +(100 / CHAR_WIDTH).toFixed(4) } : {}) };
    // A clip with its own sound (a rendered clip from the library) brings it along on Sound effects: one asset, two clips
    const sound = !it.title && a.kind === "video" && a.audio && !isAudio(clip)
      ? { id: this.newId("a"), track: "sfx", asset: it.aid, name: a.name, start: at, len, in: 0, vol: 80, fade_in: 0, fade_out: 0 } : null;
    this.commit(d => { d.clips.push(clip); if (sound) d.clips.push(sound); });
    this.sel = id;
    this.update(["inspector", "timeline", "preview"]);
  }

  // ---------------------------------------------------------------- the preview: the frame painted on a canvas
  // with the compositor's maths (pose.js and the same constants as videogen/compose.py), video layers from
  // hidden <video> elements, titles and captions in the bundled font. Transparent overlays above the canvas
  // give the layers their selection outline and their drag.
  activeAt(track, n = this.frame) { return this.doc.clips.filter(c => c.track === track && c.start <= n && n < endOf(c)); }
  captionAt(n = this.frame) {
    let shown = null;
    for (const c of this.activeAt("cap", n)) {
      const link = c.link ? this.clip(c.link) : null;
      if (link && n >= endOf(link)) continue;
      shown = c;
    }
    return shown;
  }
  transitionFrom(c, n) {
    const tr = c.transition;
    if (!tr || n >= c.start + tr.frames) return null;
    return this.doc.clips.find(x => x.track === "bg" && x.id !== c.id && endOf(x) === c.start) || null;
  }

  // The decoded picture of an asset: an Image, or a hidden <video> (kept in .ed-media across redraws)
  source(aid) {
    const url = this.urls[aid] || {};
    const key = `${aid}|${url.proxy || url.file}`;
    let s = this.media[key];
    if (s) return s;
    const a = this.doc.assets[aid];
    if (!a || !url.file) return null;
    if (a.kind === "image") {
      const img = new Image();
      img.onload = () => this.paint();
      img.src = url.file;
      s = { kind: "image", img };
    } else if (a.kind === "video") {
      const v = document.createElement("video");
      v.muted = true; v.playsInline = true; v.preload = "auto";
      v.addEventListener("seeked", () => { if (!this.playing) this.paint(); });
      v.addEventListener("loadeddata", () => this.paint());
      v.src = url.proxy || url.file;
      const holder = this.root.querySelector(".ed-media");
      if (holder) holder.append(v);
      s = { kind: "video", video: v };
    } else return null;
    this.media[key] = s;
    return s;
  }

  // The pictures about to show are decoded ahead of the playhead, so the first Play does not stutter while
  // the browser decodes each one as it appears
  warm(from, span) {
    for (const c of this.doc.clips) {
      if (!c.asset || c.start >= from + span || endOf(c) <= from) continue;
      const a = this.doc.assets[c.asset];
      const ids = !a ? [] : a.kind === "rig" ? a.parts.flatMap(p => [p.asset, ...Object.values(p.shapes || {})])
        : a.kind === "image" ? ((a.pictures || []).length ? a.pictures : [c.asset]) : [];
      for (const id of ids) {
        const s = this.source(id);
        if (s && s.kind === "image" && !s.warmed) { s.warmed = true; if (s.img.decode) s.img.decode().catch(() => {}); }
      }
    }
  }

  seek(video, sourceFrame) {
    const t = Math.max(0, sourceFrame) / FPS;
    if (Math.abs((video.currentTime || 0) - t) > 1 / FPS) {
      try { video.currentTime = t; } catch (e) { /* not loaded yet */ }
    }
  }

  paint() {
    const canvas = this.root.querySelector("canvas.ed-paint");
    if (!canvas || !this.doc) return;
    const [W, H] = this.size(), n = this.frame;
    if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
    if ("filter" in ctx) ctx.filter = "none";
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, W, H);
    for (const c of this.activeAt("bg", n)) {
      const prev = this.transitionFrom(c, n);
      if (!prev) { this.drawClip(ctx, c, n, W, H); continue; }
      const tr = c.transition, t = tr.frames > 1 ? (n - c.start) / (tr.frames - 1) : 1;
      this.mixDraw(ctx, W, H, tr.effect, t, g => this.drawClip(g, prev, n, W, H), g => this.drawClip(g, c, n, W, H));
    }
    for (const c of this.activeAt("char", n)) this.drawClip(ctx, c, n, W, H);
    for (const c of this.activeAt("title", n)) this.drawClip(ctx, c, n, W, H);
    const cap = this.captionAt(n);
    if (cap) this.drawCaption(ctx, cap.text, W, H);
    const pc = this.pathClip();
    if (pc) this.drawPath(ctx, pc, W, H);
  }

  // A clip's pose at a frame with the turn its heading adds, and whether to mirror it (face, orient: pose.js facingAt)
  facingPose(c, n, W, H) {
    const pose = poseAt(c, n), facing = facingAt(c, n, W, H);
    return { pose: { ...pose, rot: facing.rot }, flip: facing.flip };
  }

  drawClip(ctx, c, n, W, H) {
    const { pose, flip } = this.facingPose(c, n, W, H);
    if (pose.op <= 0) return;
    ctx.save();
    const filters = [];
    if (c.tint) filters.push("sepia(1) saturate(2.2) hue-rotate(-18deg)");
    if (c.shadow) { const px = SHADOW * Math.min(W, H); filters.push(`drop-shadow(0 ${px}px ${px}px rgba(0,0,0,${SHADOW_OPACITY}))`); }
    if ("filter" in ctx) ctx.filter = filters.join(" ") || "none";
    ctx.globalAlpha = pose.op / 100 * this.layerAlpha(c);
    if (c.track === "title") {
      const lay = layout("title", pose, W, H);
      ctx.translate(lay.cx, lay.cy);
      ctx.rotate(lay.rot * Math.PI / 180);
      ctx.font = `700 ${lay.font}px Geist, system-ui, sans-serif`;
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.shadowColor = `rgba(0,0,0,${TITLE_SHADOW[2]})`; ctx.shadowBlur = TITLE_SHADOW[1] * lay.font; ctx.shadowOffsetY = TITLE_SHADOW[0] * lay.font;
      ctx.fillStyle = "#fff";
      ctx.fillText(c.text, 0, 0);
    } else if ((this.asset(c) || {}).kind === "rig") {   // every part, back to front (pose.js rigLayouts, as compose.rig_layouts)
      const a = this.asset(c), sizes = {}, byId = {}, mouth = c.mouth || {};
      const shape = c.mouth ? mouthShapeAt(this.doc.clips, c, n, this.mouths || {}, !!(this.doc.muted || {}).nar, this.speakerMap()) : "closed";
      for (const p of a.parts) { const pa = this.doc.assets[p.asset] || {}; sizes[p.asset] = [pa.width || 4, pa.height || 3]; byId[p.id] = p; }
      for (const lay of rigLayouts(a, c, n, W, H, sizes)) {
        const part = byId[lay.part], pic = (part.id === mouth.part && part.shapes && part.shapes[shape]) || part.asset;
        const s = this.source(pic), el = s && s.img;
        if (!el || !(el.complete && el.naturalWidth > 0)) continue;
        ctx.save();
        ctx.translate(lay.cx, lay.cy);
        ctx.rotate(lay.rot * Math.PI / 180);
        if (flip) ctx.scale(-1, 1);   // the part's picture mirrored (its place and turn were mirrored by rigLayouts)
        ctx.drawImage(el, -lay.w / 2, -lay.h / 2, lay.w, lay.h);
        ctx.restore();
      }
    } else {
      const a = this.asset(c), pid = flipPicture(a, n - c.start), s = this.source(pid || c.asset);   // a flip-book: this frame's picture
      if (s && a) {
        const pa = (pid && this.doc.assets[pid]) || a;   // laid out at the picture's own size, as compose.draw_clip
        const el = s.kind === "image" ? s.img : s.video;
        const ready = s.kind === "image" ? (el.complete && el.naturalWidth > 0) : el.readyState >= 2;
        if (s.kind === "video" && !this.playing) this.seek(el, (c.in || 0) + (n - c.start));
        if (ready) {
          const w0 = pa.width || el.naturalWidth || el.videoWidth || 16, h0 = pa.height || el.naturalHeight || el.videoHeight || 9;
          const lay = layout(c.track, pose, W, H, w0, h0);
          ctx.translate(lay.cx, lay.cy);
          ctx.rotate(lay.rot * Math.PI / 180);
          if (flip) ctx.scale(-1, 1);   // mirrored about its centre, as compose.warp
          ctx.drawImage(el, -lay.w / 2, -lay.h / 2, lay.w, lay.h);
        }
      }
    }
    ctx.restore();
  }

  // The transition picture between the outgoing and the incoming background, t from 0 to 1 (as compose.mix)
  mixDraw(ctx, W, H, effect, t, drawA, drawB) {
    const offscreen = () => {
      const c = document.createElement("canvas");
      c.width = W; c.height = H;
      const g = c.getContext("2d");
      g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
      return [c, g];
    };
    const [ca, ga] = offscreen(), [cb, gb] = offscreen();
    drawA(ga); drawB(gb);
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
    if ("filter" in ctx) ctx.filter = "none";
    if (effect === "fadeblack" || effect === "fadewhite") {
      ctx.fillStyle = effect === "fadewhite" ? "#fff" : "#000";
      ctx.fillRect(0, 0, W, H);
      if (t < 0.5) { ctx.globalAlpha = 1 - 2 * t; ctx.drawImage(ca, 0, 0); } else { ctx.globalAlpha = 2 * t - 1; ctx.drawImage(cb, 0, 0); }
    } else if (effect === "wipeleft" || effect === "wiperight") {
      ctx.drawImage(ca, 0, 0);
      const edge = Math.round(effect === "wipeleft" ? W * (1 - t) : W * t);
      ctx.beginPath();
      if (effect === "wipeleft") ctx.rect(edge, 0, W - edge, H); else ctx.rect(0, 0, edge, H);
      ctx.clip();
      ctx.drawImage(cb, 0, 0);
    } else if (effect === "slideleft" || effect === "slideright") {
      const shift = Math.round(W * t) * (effect === "slideleft" ? -1 : 1);
      ctx.drawImage(ca, shift, 0);
      ctx.drawImage(cb, shift + (effect === "slideleft" ? W : -W), 0);
    } else {   // fade
      ctx.drawImage(ca, 0, 0);
      ctx.globalAlpha = t;
      ctx.drawImage(cb, 0, 0);
    }
    ctx.restore();
  }

  drawCaption(ctx, text, W, H) {
    const size = CAPTION_SIZE * Math.min(W, H), padX = 0.7 * size, padY = 0.3 * size, radius = 0.4 * size, lineH = size * 1.25;
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
    if ("filter" in ctx) ctx.filter = "none";
    ctx.font = `700 ${size}px Geist, system-ui, sans-serif`;
    const lines = wrapText(ctx, text, CAPTION_WIDTH * W - 2 * padX);
    const textW = Math.max(...lines.map(l => ctx.measureText(l).width));
    const w = Math.ceil(textW + 2 * padX), h = Math.ceil(lines.length * lineH + 2 * padY);
    const left = Math.round((W - w) / 2), top = Math.round(CAPTION_BOTTOM * H - h);
    roundedBox(ctx, left, top, w, h, radius);
    ctx.fillStyle = CAPTION_BOX;
    ctx.fill();
    ctx.fillStyle = "#fff"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    lines.forEach((line, k) => ctx.fillText(line, left + w / 2, top + padY + k * lineH + lineH / 2));
    ctx.restore();
  }

  measure(text, font) {
    const g = (this.measureCtx ||= document.createElement("canvas").getContext("2d"));
    if (!g) return text.length * font * 0.55;
    g.font = `700 ${font}px Geist, system-ui, sans-serif`;
    return g.measureText(text).width;
  }

  // Transparent boxes over the characters and titles, for selecting and dragging them on the canvas
  overlays(W, H, n) {
    const h = this.h, out = [];
    const place = (c, lay, w, hh) => h("div", { class: "ed-hit" + (c.id === this.sel ? " on" : ""), title: c.name || c.text || "",
      style: `left:${lay.cx / W * 100}%;top:${lay.cy / H * 100}%;width:${w / W * 100}%;height:${hh / H * 100}%;transform:translate(-50%,-50%) rotate(${lay.rot}deg)`
        + (c.asset ? `;--tone:${assetColor(c.asset)}` : ""),
      onmousedown: e => this.layerDrag(e, c.id) },
      h("span", { class: "ed-tag" }, c.name || c.text || c.id));
    for (const [c, lay, w, hh] of this.layerBoxes(W, H, n)) out.push(place(c, lay, w, hh));
    return out;
  }

  // Every picture layer at a frame with where it sits on a W × H canvas, back to front (characters, then titles)
  layerBoxes(W, H, n = this.frame) {
    const out = [];
    for (const c of this.activeAt("char", n)) {
      const a = this.asset(c);
      if (!a) continue;
      const lay = layout("char", this.facingPose(c, n, W, H).pose, W, H, a.width || 4, a.height || 3);
      out.push([c, lay, lay.w, lay.h]);
    }
    for (const c of this.activeAt("title", n)) {
      const lay = layout("title", this.facingPose(c, n, W, H).pose, W, H);
      out.push([c, lay, this.measure(c.text, lay.font), lay.font * 1.1]);
    }
    return out;
  }

  // The layers under a canvas point (in canvas pixels), front to back: each box turned back by its rotation
  layersAt(x, y, n = this.frame) {
    const [W, H] = this.size(), out = [];
    for (const [c, lay, w, hh] of this.layerBoxes(W, H, n)) {
      const th = -lay.rot * Math.PI / 180, dx = x - lay.cx, dy = y - lay.cy;
      const lx = dx * Math.cos(th) - dy * Math.sin(th), ly = dx * Math.sin(th) + dy * Math.cos(th);
      if (Math.abs(lx) <= w / 2 && Math.abs(ly) <= hh / 2) out.push(c);
    }
    return out.reverse();
  }

  // A click (no drag) on the layer already selected selects the next layer under the pointer, round and round, so
  // every one of a stack of characters can be reached from the canvas
  selectBeneath(id, x, y) {
    const stack = this.layersAt(x, y), i = stack.findIndex(c => c.id === id);
    if (stack.length < 2 || i < 0) return false;
    this.sel = stack[(i + 1) % stack.length].id;
    this.update(["inspector", "timeline", "preview"]);
    return true;
  }

  preview() {
    const h = this.h, [W, H] = this.size(), n = this.frame;
    if (this.pathing && this.pathing.id !== this.sel) this.pathing = null;   // another clip chosen: the path being drawn is dropped
    const pc = this.pathClip(), drawing = !!(pc && this.pathing);
    const canvas = h("canvas", { class: "ed-paint", width: W, height: H });
    const box = h("div", { class: "ed-canvas" + (drawing ? " ed-pathing" : ""), style: `aspect-ratio:${W}/${H};--ar:${(W / H).toFixed(6)}`,   // (--ar: the stylesheet fits the canvas into the stage by it, whatever its size)
      onmousedown: e => {
        if (drawing) { this.pathDrag(e); return; }
        if (e.target === e.currentTarget || e.target === canvas) { this.sel = null; this.update(["inspector", "timeline", "preview"]); } } },
      canvas, ...(drawing ? [] : this.overlays(W, H, n)), ...(pc ? this.pathDots(pc) : []),
      this.doc.clips.length ? null : h("div", { class: "ed-canvas-empty" }, h("span", { class: "ed-mono" }, "empty canvas")));
    const aspect = h("div", { class: "seg" }, [["9:16", "9:16"], ["16:9", "16:9"]].map(([v, label]) =>
      h("button", { type: "button", class: this.doc.canvas === v ? "active" : "", "aria-pressed": String(this.doc.canvas === v),
        onclick: () => { if (this.doc.canvas !== v) this.commit(d => { d.canvas = v; }); } }, label)));
    return [
      h("div", { class: "ed-stage" }, box),
      h("div", { class: "ed-transport" },
        h("button", { class: "ed-play", onclick: () => this.togglePlay() }, this.playing ? "Pause" : "Play"),
        h("button", { class: "small", onclick: () => this.setFrame(0) }, "To start"),
        h("span", { class: "ed-timecode" }, timecode(n)),
        h("span", { class: "muted small ed-mono ed-frameinfo" }, `/ ${timecode(this.length())} · frame ${n} · ${FPS} fps`),
        h("span", { class: "grow" }), aspect),
    ];
  }

  updateTransport() {
    const tc = this.root.querySelector(".ed-timecode");
    if (tc) tc.textContent = timecode(this.frame);
    const info = this.root.querySelector(".ed-frameinfo");
    if (info) info.textContent = `/ ${timecode(this.length())} · frame ${this.frame} · ${FPS} fps`;
    const ph = this.root.querySelector(".ed-playhead");
    if (ph) ph.style.left = `${this.frame * this.ppf()}px`;
    const second = Math.floor(this.frame / FPS);
    if (second !== this.contextSecond) {
      this.contextSecond = second;
      this.ctx.onContext?.();
    }
  }

  setFrame(n) {
    if (this.playing) this.stop();
    this.frame = clamp(Math.round(n), 0, Math.max(this.length(), 0));
    this.update(["preview", "inspector"]);
    this.updateTransport();
  }

  // ---------------------------------------------------------------- playback: the sound through Web Audio (each
  // clip at its volume and fades) is the clock; the picture follows it, video layers play along
  togglePlay() { if (this.playing) this.stop(); else this.play(); }

  async play() {
    const total = this.length();
    if (!total || this.playing) return;
    const f0 = this.frame >= total - 1 ? 0 : this.frame;
    this.frame = f0;
    this.playing = true;
    this.warm(f0, 10 * FPS);
    this.update(["preview"]);
    let clock = null;
    try { clock = await this.startAudio(f0); } catch (e) { clock = null; }
    if (!this.playing) return;   // stopped while the sound was loading
    const now = clock ? clock.now : () => performance.now() / 1000;
    const t0 = clock ? clock.t0 : now();
    let shown = "";
    const tick = () => {
      if (!this.playing) return;
      const f = f0 + Math.floor((now() - t0) * FPS);
      if (f >= total) { this.stop(total); return; }
      if (f !== this.frame) {
        this.frame = f;
        if (f % FPS === 0) this.warm(f, 5 * FPS);
        const sig = this.doc.clips.filter(c => isPicture(c) && c.start <= f && f < endOf(c)).map(c => c.id).join(",");
        if (sig !== shown) { shown = sig; this.update(["preview"]); } else this.paint();
        this.updateTransport();
        this.syncVideos(true);
      }
      this.raf = requestAnimationFrame(tick);
    };
    this.syncVideos(true);
    this.raf = requestAnimationFrame(tick);
  }

  stop(at) {
    const was = this.playing;
    this.playing = false;
    cancelAnimationFrame(this.raf);
    this.stopAudio();
    this.syncVideos(false);
    if (at !== undefined) this.frame = Math.min(at, this.length());
    if (was || at !== undefined) this.update(["preview", "timeline", "inspector"]);
  }

  syncVideos(playing) {
    for (const [key, s] of Object.entries(this.media)) {
      if (s.kind !== "video") continue;
      const aid = key.split("|")[0], v = s.video;
      const c = this.doc.clips.find(x => x.asset === aid && isPicture(x) && x.start <= this.frame && this.frame < endOf(x));
      if (!playing || !c) { if (!v.paused) v.pause(); continue; }
      const target = ((c.in || 0) + (this.frame - c.start)) / FPS;
      if (v.paused) { try { v.currentTime = target; } catch (e) { /* not loaded */ } const p = v.play(); if (p && p.catch) p.catch(() => {}); }
      else if (Math.abs(v.currentTime - target) > 0.2) v.currentTime = target;
    }
  }

  async loadBuffer(aid) {
    if (this.buffers[aid] !== undefined) return this.buffers[aid];
    if (!this.loads[aid]) {
      this.loads[aid] = (async () => {
        try {
          const r = await fetch((this.urls[aid] || {}).file);
          this.buffers[aid] = await this.audio.decodeAudioData(await r.arrayBuffer());
        } catch (e) {
          this.buffers[aid] = null;
          this.ctx.toast(`Could not load ${(this.doc.assets[aid] || {}).name || "a sound"} for playback (${e.message})`, true);
        }
      })();
    }
    await this.loads[aid];
    return this.buffers[aid];
  }

  // A sound's per-frame peaks (the timeline's waveform), fetched once; null when it cannot be had
  async loadPeaks(aid) {
    if (Array.isArray(this.waves[aid])) return this.waves[aid];
    const url = (this.urls[aid] || {}).waveform;
    if (!url) return null;
    try { const peaks = await this.ctx.api("GET", url); this.waves[aid] = peaks; return peaks; } catch (e) { return null; }
  }

  // Schedule every audible clip from frame f0 on; returns the clock {now, t0} or null without Web Audio. The Music
  // track goes through one gain that follows the ducking (pose.js duckEnvelope, as the export's mix)
  async startAudio(f0) {
    if (typeof AudioContext === "undefined") return null;
    const ctx = (this.audio ||= new AudioContext());
    if (ctx.state === "suspended") await ctx.resume();
    const muted = this.doc.muted || {};
    const clips = this.doc.clips.filter(c => isAudio(c) && !muted[c.track] && c.vol > 0 && endOf(c) > f0 && this.asset(c));
    const depth = this.doc.duck || 0, ducks = depth > 0 && !muted.nar && clips.some(c => c.track === "mus");
    const nars = ducks ? [...new Set(this.doc.clips.filter(c => c.track === "nar" && c.asset).map(c => c.asset))] : [];
    const peaks = {};
    await Promise.all([...clips.map(c => this.loadBuffer(c.asset)),
      ...nars.map(aid => this.loadPeaks(aid).then(p => { if (Array.isArray(p)) peaks[aid] = p; }))]);
    if (!this.playing) return null;
    const t0 = ctx.currentTime + 0.05;
    this.sources = [];
    let musicBus = ctx.destination;
    if (ducks) {
      const env = duckEnvelope(this.doc.clips, peaks, depth, f0, this.length());
      if (env.length > 1 && env.some(g => g < 1)) {
        musicBus = ctx.createGain();
        musicBus.connect(ctx.destination);
        musicBus.gain.setValueCurveAtTime(Float32Array.from(env), t0, (env.length - 1) / FPS);
      }
    }
    for (const c of clips) {
      const buffer = this.buffers[c.asset];
      if (!buffer) continue;
      const passed = Math.max(0, f0 - c.start), dur = (c.len - passed) / FPS;
      if (dur <= 0) continue;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      const gain = ctx.createGain();
      src.connect(gain);
      gain.connect(c.track === "mus" ? musicBus : ctx.destination);
      const clipStart = t0 + (c.start - f0) / FPS, end = clipStart + c.len / FPS;
      const v = c.vol / 100, fi = (c.fade_in || 0) / FPS, fo = (c.fade_out || 0) / FPS;
      gain.gain.setValueAtTime(fi ? 0 : v, Math.max(0, clipStart));
      if (fi) gain.gain.linearRampToValueAtTime(v, clipStart + fi);
      if (fo) { gain.gain.setValueAtTime(v, Math.max(0, end - fo)); gain.gain.linearRampToValueAtTime(0, end); }
      src.start(Math.max(t0, clipStart), ((c.in || 0) + passed) / FPS, dur);
      this.sources.push(src);
    }
    return { now: () => ctx.currentTime, t0 };
  }

  stopAudio() {
    for (const s of this.sources || []) { try { s.stop(); } catch (e) { /* already ended */ } }
    this.sources = [];
  }

  // ---------------------------------------------------------------- the Inspector
  inspector() {
    const h = this.h, c = this.sel ? this.clip(this.sel) : null;
    if (!c) return h("p", { class: "muted ed-pad" }, "Select a clip on the timeline or a layer on the canvas to edit its properties.");
    const t = trackOf(c.track), a = this.asset(c);
    const out = [h("div", { class: "ed-sel-head" },
      h("div", { class: "muted small" }, h("span", { class: `ed-dot ${c.track}` }), " ", t.name),
      h("div", { class: "ed-sel-name" }, c.track === "cap" ? "Caption" : c.name || c.text || c.id),
      h("div", { class: "muted small ed-mono" }, `Starts ${timecode(c.start)} · ${c.len} frames`),
      a && a.prov && a.prov.text ? h("div", { class: "muted small" }, a.prov.text) : null)];
    const section = (title, ...kids) => h("div", { class: "ed-section" }, title ? h("div", { class: "ed-section-title" }, title) : null, ...kids);
    const slider = (label, min, max, value, shown, oninput, step = 1) => {
      const val = h("span", { class: "ed-mono small" }, shown);
      return h("div", { class: "ed-slider" }, h("span", { class: "muted small" }, label),
        h("input", { type: "range", min, max, step, value, oninput: e => { oninput(Number(e.target.value)); val.textContent = shown.replace(/^-?[\d.]+/, String(Math.round(Number(e.target.value)))); } }), val);
    };
    const scene3d = this.sceneSection(c, section);
    if (scene3d) out.push(scene3d);
    if (c.track === "cap") {
      out.push(section("Caption text", h("textarea", { rows: 3, value: c.text, onchange: e => this.setText(c.id, e.target.value) }),
        h("p", { class: "muted small" }, c.link ? "Linked to its narration clip. Moving or trimming the narration moves this caption." : "Not linked to a narration clip.")));
    }
    if (c.track === "title") {
      out.push(section("Title text", h("input", { value: c.text, onchange: e => this.setText(c.id, e.target.value) })));
    }
    if (isPicture(c)) {
      const inClip = this.frame >= c.start && this.frame <= endOf(c);
      const pose = poseAt(c, this.frame);
      const props = [["X", "x", -50, 150, "%"], ["Y", "y", -50, 150, "%"], ["Scale", "scale", 10, 300, "%"], ["Rotation", "rot", -180, 180, "°"], ["Opacity", "op", 0, 100, "%"]];
      out.push(section(null,
        h("div", { class: "row between" }, h("strong", {}, "Transform"), h("span", { class: "muted small" }, `${(c.kfs || []).length} keyframes`)),
        ...props.map(([label, p, min, max, unit]) => slider(label, min, max, Math.round(pose[p]), `${Math.round(pose[p])}${unit}`, v => this.setPose(c.id, p, v))),
        h("button", { class: "small", disabled: !inClip, onclick: () => this.addKeyframe(c.id) },
          inClip ? `◆ Add keyframe at ${timecode(this.frame)}` : "Move playhead onto clip"),
        this.easeRow(c, c.kfs || [], "Easing", (f, v) => this.setEase(c.id, "kfs", f, v)),
        (c.kfs || []).length ? h("button", { class: "small ed-link", onclick: () => this.clearKeyframes(c.id) }, "Clear keyframes") : null));
      out.push(section("Motion presets", h("div", { class: "ed-presets" }, PRESETS.map(([k, label]) =>
        h("button", { class: "small" + (c.preset === k ? " primary" : ""), onclick: () => this.applyPreset(c.id, k) }, label)))));
      out.push(this.pathSection(c, section));
      out.push(section("Effects",
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: !!c.tint, onchange: e => this.setField(c.id, "tint", e.target.checked) }), "Tint"),
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: !!c.shadow, onchange: e => this.setField(c.id, "shadow", e.target.checked) }), "Drop shadow"),
        c.track !== "title" ? h("label", { class: "row", title: "Mirrored left to right: a character faces the other way, its parts and poses with it" },
          h("input", { type: "checkbox", checked: !!c.flip, onchange: e => this.setField(c.id, "flip", e.target.checked) }), "Flip horizontal") : null));
      out.push(this.layerSection(c, section));
      if (a && c.track === "char" && (a.kind === "rig" || a.kind === "image")) out.push(this.voiceSection(c, a, section));
      if (a && a.kind === "rig") out.push(...this.rigSections(c, a, section, slider));
      if (a && (a.pictures || []).length) out.push(this.flipSection(c, a, section, slider));
      if (c.track === "bg") {
        const prev = this.doc.clips.find(x => x.track === "bg" && x.id !== c.id && endOf(x) === c.start);
        const tr = c.transition || null;
        out.push(section("Transition in", prev
          ? h("div", { class: "row" },
            h("select", { onchange: e => this.setTransition(c.id, e.target.value, tr ? tr.frames : 15) },
              TRANSITIONS.map(([v, label]) => h("option", { value: v, selected: (tr ? tr.effect : "") === v ? true : null }, label))),
            tr ? h("label", { class: "row small" }, h("input", { type: "number", min: 1, max: 300, value: tr.frames, style: "width:4.5rem",
              onchange: e => this.setTransition(c.id, tr.effect, Number(e.target.value)) }), "frames") : null)
          : h("p", { class: "muted small" }, "Only a clip that starts where the previous Background clip ends can have one.")));
      }
    }
    if (isAudio(c)) {
      // Any sound may sit on Narration, Sound effects or Music; what captions and a character's mouth follow must stay on Narration
      const caps = this.doc.clips.filter(k => k.link === c.id).length;
      const mouths = this.doc.clips.filter(k => k.mouth && k.mouth.nar === c.id).length;
      const followers = [caps ? `${caps} caption${caps === 1 ? "" : "s"}` : "", mouths ? `${mouths} character${mouths === 1 ? "'s mouth" : "s' mouths"}` : ""].filter(Boolean).join(" and ");
      out.push(section("Audio",
        h("label", { class: "ed-slider" }, h("span", { class: "muted small" }, "Track"),
          h("select", { "aria-label": "Track", disabled: followers ? true : null, onchange: e => this.setTrack(c.id, e.target.value) },
            ...TRACKS.filter(t => t.audio).map(t => h("option", { value: t.id, selected: c.track === t.id ? true : null }, t.name)))),
        followers ? h("p", { class: "muted small" }, `${followers} follow${caps + mouths === 1 ? "s" : ""} this narration, so it stays on Narration.`) : null,
        a && a.speaker ? h("p", { class: "muted small ed-spoken-by" }, `Spoken by ${(this.doc.assets[a.speaker] || {}).name || "a character no longer in the edit"}, in its own voice.`) : null,
        a && a.prov && a.prov.ai && a.prov.ai.text ? h("p", { class: "muted small ed-says" }, `Says: ${a.prov.ai.text}`) : null,
        a && a.prov && a.prov.timings && a.prov.timings.text ? h("p", { class: "muted small ed-says" }, `Heard: ${a.prov.timings.text}`) : null,
        c.track === "nar" && a && a.kind === "audio" && !(this.mouths || {})[c.asset]
          ? h("button", { class: "ed-ai", onclick: () => this.openAlign(c) }, "Find the word timings…") : null,
        c.track === "mus" ? [
          slider("Duck under narration", 0, DUCK.max, this.doc.duck || 0, `${Math.round(this.doc.duck || 0)} dB`, v => this.setDuck(v)),
          h("p", { class: "muted small" }, "The whole edit: every music clip dips this far while the narration speaks, in the preview and the export. 0 dB turns it off."),
        ] : null,
        slider("Volume", 0, 100, c.vol, `${Math.round(c.vol)}%`, v => this.setField(c.id, "vol", v, true)),
        slider("Fade in", 0, 60, c.fade_in || 0, `${c.fade_in || 0}f`, v => this.setField(c.id, "fade_in", v, true)),
        slider("Fade out", 0, 60, c.fade_out || 0, `${c.fade_out || 0}f`, v => this.setField(c.id, "fade_out", v, true))));
    }
    const flip = !!(a && (a.pictures || []).length);   // a flip-book is its pictures: what takes one picture is off
    out.push(section(null,
      c.asset && this.drawn.has(c.asset) ? h("button", { class: "ed-draw-edit", title: "Open it in the drawing tool; saving draws it again in place",
        onclick: () => this.openDraw(c.asset) }, "Edit drawing…") : null,
      c.asset && this.charts.has(c.asset) && this.ctx.chartDialog ? h("button", { class: "ed-chart-edit", title: "Change its numbers, its kind or its look; it is drawn again in place",
        onclick: () => this.openChart(c.asset) }, "Edit chart…") : null,
      c.track === "char" ? (this.isSaved(c)
        ? h("button", { disabled: true, title: "This character is in the library (the bin's Library tab)" }, "Saved in library")
        : flip ? h("button", { disabled: true, title: "A flip-book is not saved to the library yet; save one of its pictures" }, "Save to library")
        : h("button", { onclick: () => this.openSaveCharacter(c) }, "Save to library")) : null,
      c.track === "char" || c.track === "bg" ? (a && a.kind === "image" && !flip
        ? h("button", { class: "ed-ai", onclick: () => this.openGenerate(c.asset) }, "Animate with AI")
        : h("button", { class: "ed-ai", disabled: true, title: flip ? "Animate one of its pictures instead" : "Only a picture can be animated" }, "Animate with AI")) : null,
      (c.track === "char" || c.track === "bg") && a && a.kind === "image" && !flip ? [
        a.alpha ? h("button", { disabled: true, title: "This picture is already transparent" }, "Remove background…")
          : h("button", { class: "ed-ai", onclick: () => this.openRemoveBg(c) }, "Remove background…"),
        h("button", { onclick: () => this.openTouchUp(c) }, "Touch up…"),
        h("button", { onclick: () => this.openSheet(c.asset) }, "Cut out characters…")] : null));
    return out;
  }

  setText(id, text) {
    const value = text.trim();
    if (!value) { this.ctx.toast("The text cannot be empty", true); this.update(["inspector"]); return; }
    this.commit(d => { const c = d.clips.find(x => x.id === id); c.text = value; }, false, ["preview", "timeline"]);
  }
  setField(id, key, value, coalesce = false) {
    this.commit(d => { d.clips.find(x => x.id === id)[key] = value; }, coalesce, ["preview", "timeline"]);
  }

  // ---------------------------------------------------------------- 3D scenes (TASK-118)
  // A 3D scene is a clip that Blender rendered on this computer from a shot kept beside the edit. Its render has a
  // queue of its own and leaves the video free, so nothing here sets this.busy: the edit goes on, and is saved,
  // while it renders. When it finishes, its clip joins the edit as a new revision on the server.
  followRenders() {
    this.renders = this.renders || {};
    for (const [aid, s] of Object.entries(this.scenes)) if (s.job && !this.renders[aid]) this.followRender(aid, s.job);
  }

  async followRender(aid, job) {
    if (this.renders[aid]) return;   // (followed already: the page's activity check may name a render this page started)
    this.renders[aid] = job;
    const c = this.sel ? this.clip(this.sel) : null;
    if (c && c.asset === aid) this.update(["inspector"]);   // its bar and Stop, for a render started elsewhere too
    let j = job, misses = 0;
    while (!this.unmounted && (j.status === "queued" || j.status === "running")) {
      await new Promise(r => setTimeout(r, 1000));
      try { j = await this.ctx.api("GET", `/api/jobs/${job.id}?since=0`); misses = 0; }
      catch (e) { if (String(e.message).includes("Unknown job") || ++misses > 5) break; continue; }
      const was = this.renders[aid];
      this.renders[aid] = j;
      if (!this.unmounted) this.showRender(aid, was);
    }
    delete this.renders[aid];
    if (this.unmounted) return;
    if (j.status === "failed") this.ctx.toast(`${j.label} failed: ${j.error}`, true);
    else if (j.status === "stopped") this.ctx.toast("The render was stopped. The frames it finished are kept: Render again goes on from them.");
    await this.takeScene(aid);
  }

  // A render's progress in the Inspector while its clip is the one selected. The count is written in place, and the
  // Inspector is built again only when the render starts or changes state, so a slider being dragged or a field
  // being typed in is not replaced every second.
  showRender(aid, was) {
    const c = this.sel ? this.clip(this.sel) : null, j = this.renders[aid];
    if (!c || c.asset !== aid) return;
    const bar = this.root.querySelector(".ed-scene3d-bar"), line = this.root.querySelector(".ed-scene3d-progress");
    if (j.stage && bar && line) { bar.max = j.stage.of; bar.value = j.stage.step; line.textContent = `Rendering: frame ${j.stage.step} of ${j.stage.of}`; }
    else if (was.status !== j.status || !was.stage !== !j.stage) this.update(["inspector"]);
  }

  // The scene as the server has it now. Without unsaved edits the server's copy is taken whole. With them, when the
  // render's own revision is the only one since ours, the scene's clip joins our document, which is saved from that
  // revision; anything else is left to the next save, which meets the newer revision and offers both.
  async takeScene(aid) {
    while (this.saving) await new Promise(r => setTimeout(r, 100));
    let p;
    try { p = await this.ctx.api("GET", this.base); } catch (e) { return; }
    if (this.unmounted || this.conflict || !this.doc || !p.doc) return;
    if (!this.dirty) this.setPayload(p, true);
    else {
      this.scenes = p.scenes3d || this.scenes;
      const theirs = p.doc.assets[aid];
      if (theirs && p.doc.rev === this.rev + 1) {
        this.doc.assets[aid] = theirs;
        for (const c of this.doc.clips) {
          if (c.asset !== aid) continue;   // (a clip cannot run past its source: cut as the server cut it)
          c.in = Math.min(c.in || 0, theirs.frames - 1);
          c.len = Math.min(c.len, theirs.frames - c.in);
          if (c.kfs) c.kfs = c.kfs.filter(k => k.f <= c.len);
        }
        this.doc.rev = p.doc.rev; this.rev = p.doc.rev; this.urls = p.urls || this.urls; this.payload = p;
      }
    }
    this.update();
  }

  // Where a scene's frames come from: its own Blender file when it has one (unless the creator unticks that), else its data
  sceneSource(aid) { const s = (this.scenes || {})[aid]; return s && s.blend && !(this.fromData || {})[aid] ? "blend" : ""; }

  async renderScene(aid, quality) {
    if (this.dirty && !(await this.save("leave"))) { this.ctx.toast("The edit could not be saved, so nothing was rendered.", true); return; }
    const source = this.sceneSource(aid);
    let est;
    try { est = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/estimate`, { action: "editor_scene3d", asset: aid, quality, source }); }
    catch (e) { this.ctx.toast(e.message, true); return; }
    if (est.confirm) { this.modal = { kind: "render3d", asset: aid, quality, source, estimate: est }; this.update(["modal"]); return; }   // a long render waits for Confirm, as paid work does
    await this.startRender(aid, quality, source);
  }

  // A scene opened in Blender (TASK-127): its Blender file is written when it has none (or again), then Blender opens it
  async openBlend(aid, again = false) {
    if (this.dirty && !(await this.save("leave"))) { this.ctx.toast("The edit could not be saved, so nothing was opened.", true); return; }
    this.blendBusy = aid;
    this.update(["inspector"]);
    try {
      const out = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/editor/scene3d/${encodeURIComponent(aid)}/blend`, { again });
      this.scenes = { ...this.scenes, [aid]: out.scene };
      this.ctx.toast(out.wrote ? "The shot was written as a Blender file. Blender is opening it: change it there, save, and render from the file here."
        : "Blender is opening the scene's file. Save there, then render from the file here.");
    } catch (e) { this.ctx.toast(e.message, true); }
    this.blendBusy = null;
    this.update(["inspector"]);
  }

  blendDialog(m, close) {
    const h = this.h, s = this.scenes[m.asset] || {};
    const heading = `Write the Blender file of ${s.name ? `“${s.name}”` : "the 3D scene"} again`;
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": heading },
      h("div", { class: "row between" }, h("h2", {}, heading), h("button", { class: "small", onclick: close }, "Close")),
      h("p", {}, "The file is written again from the shot as it is now, and Blender opens it. What you changed in the file by hand is replaced; nothing brings it back."),
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => { close(); this.openBlend(m.asset, true); } }, "Write it again"),
        h("button", { onclick: close }, "Not now")));
  }

  async startRender(aid, quality, source = "") {
    try {
      const job = await this.ctx.api("POST", `/api/projects/${encodeURIComponent(this.slug)}/jobs`, { action: "editor_scene3d", asset: aid, quality, source });
      this.followRender(aid, job);
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  async stopRender(aid) {
    const job = (this.renders || {})[aid];
    if (!job) return;
    try { await this.ctx.api("POST", `/api/jobs/${job.id}/stop`); } catch (e) { this.ctx.toast(e.message, true); }
  }

  renderDialog(m, close) {
    const h = this.h, est = m.estimate, s = this.scenes[m.asset] || {};
    const heading = `Render ${s.name ? `“${s.name}”` : "the 3D scene"}${m.quality === "draft" ? " as a draft" : ""}`;
    return h("div", { class: "ed-dialog ed-dialog-narrow", role: "dialog", "aria-label": heading },
      h("div", { class: "row between" }, h("h2", {}, heading), h("button", { class: "small", onclick: close }, "Close")),
      h("p", {}, est.text.replace(/^• /, "")),
      h("p", { class: "muted small" }, "Rendering costs nothing, but it keeps this computer's graphics card busy for that long. It runs beside your work: you can go on editing, and stop it at any time. The frames it has finished are kept, so starting it again goes on from them."),
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => { close(); this.startRender(m.asset, m.quality, m.source); } }, `Confirm ${est.time} and render`),
        h("button", { onclick: close }, "Not now")));
  }

  sceneSection(c, section) {
    const h = this.h, s = c.asset ? (this.scenes || {})[c.asset] : null;
    if (!s) return null;
    const job = (this.renders || {})[c.asset], cannot = this.setupProblems("scene3d").length > 0;
    const took = !s.took ? "" : s.took < 90 ? ` · took ${Math.round(s.took)} s` : ` · took ${Math.round(s.took / 60)} min`;
    const stage = job && job.stage, busy = this.blendBusy === c.asset, fromFile = this.sceneSource(c.asset) === "blend";
    const file = !s.blend ? "" : s.blend.older ? "The shot was changed after its Blender file was written: the file shows it as it was. Write it again to bring it up to date."
      : s.blend.changed ? (s.from === "blend" && s.state === "rendered" ? "Its Blender file was changed in Blender, and this render shows it."
        : "Its Blender file was changed in Blender. Render from the file to show that.")
        : "It has a Blender file: open it to change the shot by hand, save there, then render from the file.";
    return section("3D scene",
      h("p", { class: "muted small ed-scene3d-what" }, `${s.cast.join(", ") || "No characters"}${s.set ? ` · ${s.set}` : ""} · a shot rendered by Blender on this computer. Its lines, captions and music stay on their own tracks.`),
      s.state === "data" ? null : h("p", { class: "small ed-scene3d-made" },
        `${s.quality === "draft" ? "Draft" : s.level === "high" ? "High final" : "Final"} render${s.from === "blend" ? " from its Blender file" : ""} · ${s.size[0]}×${s.size[1]} · ${s.samples} passes${took}.`
        + (s.quality === "draft" ? " A draft is small and rough: Render again makes the final."
          // (a final's level is chosen in Settings; a scene rendered at another is not out of date, and may be rendered again)
          : s.final && s.final.samples !== s.samples ? ` A final now has ${s.final.samples} passes${s.final.level === "high" ? " (High)" : ""}: Render again makes this one so.` : "")),
      s.state === "stale" ? h("p", { class: "ed-state bad ed-scene3d-stale" }, `Out of date: ${s.why}. Render again to show the shot as it is now.`) : null,
      job ? [
        h("p", { class: "small ed-scene3d-progress", role: "status" }, job.status === "queued" ? "Waiting for another render to finish…" : stage ? `Rendering: frame ${stage.step} of ${stage.of}` : "Starting Blender…"),
        stage ? h("progress", { class: "ed-scene3d-bar", max: stage.of, value: stage.step, "aria-label": "Render progress" }) : null,
        h("button", { class: "small ed-scene3d-stop", title: "End the render; the frames it finished are kept, and Render again goes on from them", onclick: () => this.stopRender(c.asset) }, "Stop"),
      ] : h("div", { class: "row" },
        h("button", { class: "small ed-scene3d-draft", disabled: cannot, title: "A small, rough render in well under a minute, to see the shot move", onclick: () => this.renderScene(c.asset, "draft") }, "Draft"),
        h("button", { class: "small ed-scene3d-render" + (s.state === "stale" || s.quality === "draft" ? " primary" : ""), disabled: cannot, title: "Render the shot in the edit's own size; its clip stays where it is on the timeline", onclick: () => this.renderScene(c.asset, "final") }, "Render again")),
      job ? null : h("div", { class: "row ed-scene3d-blend" },
        h("button", { class: "small ed-scene3d-open", disabled: cannot || busy, title: s.blend ? "Open this scene's Blender file in Blender, on this computer" : "Write the shot as a Blender file and open it in Blender, to change by hand what the Assistant cannot",
          onclick: () => this.openBlend(c.asset) }, busy ? "Opening…" : "Open in Blender"),
        s.blend ? h("button", { class: "small ed-scene3d-rewrite", disabled: cannot || busy, title: "Write the file again from the shot as it is now; what you changed in Blender is replaced",
          onclick: () => { this.modal = { kind: "blend3d", asset: c.asset }; this.update(["modal"]); } }, "Write it again") : null),
      s.blend && !job ? h("label", { class: "row small ed-scene3d-source" }, h("input", { type: "checkbox", checked: fromFile,
        onchange: e => { this.fromData = { ...(this.fromData || {}), [c.asset]: !e.target.checked }; this.update(["inspector"]); } }), "Render from the Blender file") : null,
      file ? h("p", { class: "muted small ed-scene3d-file" }, file) : null,
      job ? null : this.setupNote("scene3d"),
      this.ctx.openAssistant ? h("button", { class: "small ed-ask", title: "Ask the Assistant to change the shot: its set, its cast, what they do, the camera", onclick: e => this.ctx.openAssistant(e.currentTarget) }, "Ask Assistant") : null);
  }

  // ---------------------------------------------------------------- layer order: the document's order is the draw order
  // The layers of a clip's track at the playhead, front to back
  stackAt(c, n = this.frame) { return this.activeAt(c.track, n).reverse(); }
  // Whether the clip can move past the next layer of its stack in front (dir 1) or behind (dir -1)
  canReorder(id, dir) {
    const c = this.clip(id);
    if (!c || !isPicture(c)) return false;
    const stack = this.activeAt(c.track), i = stack.findIndex(x => x.id === id);
    return i >= 0 && !!stack[i + dir];
  }
  // Move the clip just past that layer in the document (so the preview and the export both draw it there); one undo step
  reorder(id, dir) {
    if (!this.canReorder(id, dir)) return false;
    const c = this.clip(id), stack = this.activeAt(c.track), target = stack[stack.findIndex(x => x.id === id) + dir];
    this.commit(d => {
      const [moved] = d.clips.splice(d.clips.findIndex(x => x.id === id), 1);
      const at = d.clips.findIndex(x => x.id === target.id);
      d.clips.splice(dir > 0 ? at + 1 : at, 0, moved);
    }, false, ["preview", "timeline", "inspector"]);
    return true;
  }
  // While "Dim the other layers" is on, every character and title but the selected one is painted faint (preview only)
  layerAlpha(c) { return this.isolate && this.sel && c.id !== this.sel && c.track !== "bg" ? ISOLATE_DIM : 1; }
  layerSection(c, section) {
    const h = this.h, stack = this.stackAt(c), onClip = stack.some(x => x.id === c.id);
    return section("Layer order",
      h("div", { class: "row" },
        h("button", { class: "small", disabled: !this.canReorder(c.id, 1), onclick: () => this.reorder(c.id, 1) }, "Bring forward"),
        h("button", { class: "small", disabled: !this.canReorder(c.id, -1), onclick: () => this.reorder(c.id, -1) }, "Send back")),
      !onClip ? h("p", { class: "muted small" }, "Move the playhead onto the clip to order it among the layers there.")
        : stack.length > 1 ? h("div", { class: "ed-stack" }, stack.map(x => h("button", { class: "ed-layer" + (x.id === c.id ? " on" : ""), type: "button",
          onclick: () => { this.sel = x.id; this.update(["inspector", "timeline", "preview"]); } },
          h("span", { class: "ed-dot", style: `background:${x.asset ? assetColor(x.asset) : "var(--ed-title)"}` }), x.name || x.text || x.id)))
        : h("p", { class: "muted small" }, "Alone on its track at the playhead."),
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: !!this.isolate, onchange: e => { this.isolate = e.target.checked; this.update(["preview"]); } }),
        "Dim the other layers while editing this one (preview only)"));
  }
  // Solo: a sound track heard alone, every other sound track muted (one undo step). Pressed on the track already alone,
  // every track is heard again. The export reads the same `muted`, so what plays alone exports alone.
  isSolo(id, muted = this.doc.muted || {}) {
    return !muted[id] && TRACKS.every(t => !t.audio || t.id === id || muted[t.id]);
  }
  solo(id) {
    this.commit(d => {
      d.muted = d.muted || {};
      const alone = this.isSolo(id, d.muted);
      for (const t of TRACKS) if (t.audio) d.muted[t.id] = alone ? false : t.id !== id;
    }, false, ["timeline"]);
  }
  // How far the music dips while the narration speaks, for the whole edit (a slider: drags coalesce into one step)
  setDuck(db) {
    this.commit(d => { d.duck = clamp(Math.round(db), 0, DUCK.max); }, true, []);
  }
  // A sound moved to another audio track keeps its level and fades; one undo step. Refused off the audio tracks, and
  // for a narration that captions or a character's mouth follow (the document wants those on Narration).
  setTrack(id, track) {
    if (!(trackOf(track) || {}).audio) return;
    this.commit(d => {
      const c = d.clips.find(x => x.id === id);
      if (!c || !isAudio(c) || c.track === track) return false;
      if (track !== "nar" && d.clips.some(k => k.link === id || (k.mouth && k.mouth.nar === id))) return false;
      c.track = track;
    }, false, ["preview", "timeline", "inspector"]);
  }
  setTransition(id, effect, frames) {
    this.commit(d => { const c = d.clips.find(x => x.id === id); if (effect) c.transition = { effect, frames: clamp(Math.round(frames) || 15, 1, 300) }; else delete c.transition; },
      false, ["preview", "timeline", "inspector"]);
  }

  // A full pose at a frame of the clip (frames from its start), replacing one already there
  keyframeAt(c, frame, changes = {}) {
    const lf = clamp(frame - c.start, 0, c.len);
    const pose = poseAt(c, frame);
    const kf = { f: lf, x: Math.round(pose.x), y: Math.round(pose.y), scale: Math.round(pose.scale), rot: Math.round(pose.rot), op: Math.round(pose.op), ...changes };
    const old = (c.kfs || []).find(k => k.f === lf);
    if (old && old.ease && !("ease" in changes)) kf.ease = old.ease;   // a key set again keeps its curve
    c.kfs = [...(c.kfs || []).filter(k => k.f !== lf), kf].sort((a, b) => a.f - b.f);
    delete c.preset;
  }
  setPose(id, prop, value) {
    this.commit(d => {
      const c = d.clips.find(x => x.id === id);
      if ((c.kfs || []).length) this.keyframeAt(c, this.frame, { [prop]: value });
      else c[prop] = value;
    }, true, ["preview", "timeline"]);
  }
  addKeyframe(id) { this.commit(d => { this.keyframeAt(d.clips.find(x => x.id === id), this.frame); }, false, ["preview", "timeline", "inspector"]); }
  clearKeyframes(id) {
    this.commit(d => { const c = d.clips.find(x => x.id === id); Object.assign(c, poseAt(c, this.frame)); c.kfs = []; delete c.preset; },
      false, ["preview", "timeline", "inspector"]);
  }
  applyPreset(id, name) {
    this.commit(d => {
      const c = d.clips.find(x => x.id === id);
      c.kfs = presetKeyframes(name, c); c.preset = name;
      if (name === "walk" && c.track !== "title") c.face = true;   // a walker faces the way it goes
    }, false, ["preview", "timeline", "inspector"]);
  }

  // ---------------------------------------------------------------- the motion path: the keyframes of the selected layer on the canvas
  // The selected clip when it has a path to show: keyframes, or one being drawn
  pathClip() {
    const c = this.sel ? this.clip(this.sel) : null;
    if (!c || !isPicture(c)) return null;
    return (this.pathing && this.pathing.id === c.id) || (c.kfs || []).length ? c : null;
  }
  // The path's points [x, y] in percent of the canvas, in time order; while one is drawn, the points so far and the stroke under way
  pathPoints(c) {
    if (this.pathing && this.pathing.id === c.id) return this.pathing.points.concat(this.pathing.live || []);
    return (c.kfs || []).map(k => [Number(k.x ?? 50), Number(k.y ?? 50)]);
  }
  // The line through the keyframe positions in the clip's colour over a dark halo; dashed while a new path is drawn
  drawPath(ctx, c, W, H) {
    const pts = this.pathPoints(c);
    if (pts.length < 2) return;
    const lw = Math.max(2, 0.004 * Math.min(W, H));
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 0.9;
    if ("filter" in ctx) ctx.filter = "none";
    ctx.lineJoin = "round"; ctx.lineCap = "round";
    ctx.setLineDash(this.pathing && this.pathing.id === c.id ? [lw * 3, lw * 2] : []);
    ctx.beginPath();
    pts.forEach(([x, y], i) => ctx[i ? "lineTo" : "moveTo"](x / 100 * W, y / 100 * H));
    ctx.lineWidth = lw * 2.2; ctx.strokeStyle = "rgba(0,0,0,.55)"; ctx.stroke();
    ctx.lineWidth = lw; ctx.strokeStyle = c.asset ? assetColor(c.asset) : "#fff"; ctx.stroke();
    ctx.restore();
  }
  // A dot at each keyframe's position: drag it to move the keyframe, click it to go to its frame. While a path is drawn, a dot per point so far
  pathDots(c) {
    const h = this.h, tone = c.asset ? assetColor(c.asset) : "var(--ed-title)";
    if (this.pathing && this.pathing.id === c.id) {
      return this.pathing.points.map(([x, y], i) => h("div", { class: "ed-kfdot drawing", style: `left:${x}%;top:${y}%;--tone:${tone}`, title: `Point ${i + 1}` }));
    }
    return (c.kfs || []).map(k => h("div", { class: "ed-kfdot" + (this.frame === c.start + k.f ? " on" : ""),
      title: `Keyframe at ${timecode(c.start + k.f)}: drag to move it, click to go there`,
      style: `left:${Number(k.x ?? 50)}%;top:${Number(k.y ?? 50)}%;--tone:${tone}`, onmousedown: e => this.dotDrag(e, c.id, k.f) }));
  }
  // Drag a keyframe's dot to move that keyframe's position (one undo step at the end); a click without a move goes to its frame
  dotDrag(e, id, f) {
    if (e.button !== 0) return;
    const r = this.root.querySelector(".ed-canvas").getBoundingClientRect(), before = this.doc, orig = this.clip(id);
    const k0 = (orig.kfs || []).find(k => k.f === f);
    if (!k0) return;
    const x0 = Number(k0.x ?? 50), y0 = Number(k0.y ?? 50);
    let moved = false;
    this.drag(e, (dx, dy) => {
      moved = true;
      const next = clone(before), c = next.clips.find(x => x.id === id), k = c.kfs.find(x => x.f === f);
      k.x = clamp(Math.round(x0 + dx / r.width * 100), -50, 150); k.y = clamp(Math.round(y0 + dy / r.height * 100), -50, 150);
      delete c.preset;
      this.doc = next;
      this.update(["preview"]);
    }, () => {
      if (!moved) { this.setFrame(orig.start + f); return; }
      const after = this.doc;
      this.doc = before;
      this.commit(d => { Object.assign(d, { clips: after.clips }); }, false, ["timeline", "preview", "inspector"]);
    });
  }
  // The keyframe at local frame f of a clip moved to x, y (percent, within the sliders' range); one undo step
  moveKeyframe(id, f, x, y) {
    this.commit(d => {
      const c = d.clips.find(k => k.id === id), k = (c.kfs || []).find(k => k.f === f);
      if (!k) return;
      k.x = clamp(Math.round(x), -50, 150); k.y = clamp(Math.round(y), -50, 150);
      delete c.preset;
    }, false, ["preview", "timeline", "inspector"]);
  }
  // Draw a path…: the canvas takes points (a click each, or a freehand drag) until Finish writes them as keyframes
  startPath(id) { this.pathing = { id, points: [] }; this.sel = id; this.update(["preview", "inspector"]); }
  cancelPath() { if (!this.pathing) return; this.pathing = null; this.update(["preview", "inspector"]); }
  pathPoint(x, y) {
    if (!this.pathing || this.pathing.points.length >= PATH_MAX_POINTS) return false;
    this.pathing.points.push([clamp(Math.round(x), -50, 150), clamp(Math.round(y), -50, 150)]);
    return true;
  }
  // The points drawn become the clip's keyframes (replacing its own), spread evenly over its length, at its scale, turn and opacity now
  finishPath() {
    const p = this.pathing;
    if (!p) return false;
    this.pathing = null;
    if (!p.points.length) { this.update(["preview", "inspector"]); return false; }
    this.commit(d => { const c = d.clips.find(x => x.id === p.id); c.kfs = pathKeyframes(p.points, c.len, poseAt(c, this.frame)); delete c.preset; },
      false, ["preview", "timeline", "inspector"]);
    return true;
  }
  // A click adds a point; a drag draws freehand and keeps its corners (simplifyPath), coarser if they would pass the cap
  pathDrag(e) {
    if (e.button !== 0 || !this.pathing) return;
    const p = this.pathing, r = this.root.querySelector(".ed-canvas").getBoundingClientRect();
    const at = ev => [(ev.clientX - r.left) / r.width * 100, (ev.clientY - r.top) / r.height * 100];
    const stroke = [at(e)];
    let moved = false;
    this.drag(e, (dx, dy, ev) => { moved = true; stroke.push(at(ev)); p.live = stroke; this.update(["preview"]); }, () => {
      p.live = null;
      const room = Math.max(2, PATH_MAX_POINTS - p.points.length);
      let pts = stroke, tol = PATH_TOLERANCE;
      if (moved) { pts = simplifyPath(stroke, tol); while (pts.length > room) { tol *= 1.5; pts = simplifyPath(stroke, tol); } }
      for (const [x, y] of pts) this.pathPoint(x, y);
      this.update(["preview", "inspector"]);
    });
  }
  pathSection(c, section) {
    const h = this.h, n = (c.kfs || []).length;
    if (this.pathing && this.pathing.id === c.id) {
      const k = this.pathing.points.length;
      return section("Motion path",
        h("p", { class: "small" }, `Click the points of the path on the canvas, or drag to draw it freehand. ${k} point${k === 1 ? "" : "s"} so far (up to ${PATH_MAX_POINTS}).`),
        h("div", { class: "row" },
          h("button", { class: "small primary", disabled: !k, onclick: () => this.finishPath() }, k ? `Finish: ${k} keyframe${k === 1 ? "" : "s"}` : "Finish"),
          h("button", { class: "small", onclick: () => this.cancelPath() }, "Cancel")),
        h("p", { class: "muted small" }, "The points spread evenly over the clip; its scale, rotation and opacity stay. Enter finishes, Esc cancels."));
    }
    return section("Motion path",
      h("p", { class: "muted small" }, n >= 2 ? "The line on the canvas is the path the keyframes trace. Drag a dot to move its keyframe; click one to go to it."
        : n === 1 ? "One keyframe: drag its dot on the canvas to move it. A path needs two or more." : "No keyframes yet. Draw a path for the layer to travel along, or add keyframes."),
      h("button", { class: "small", onclick: () => this.startPath(c.id) }, "Draw a path…"),
      n ? h("p", { class: "muted small" }, "Drawing a new path replaces the keyframes.") : null,
      c.track !== "title" ? h("label", { class: "row", title: "Mirrored while its keyframes carry it to the left, so it faces where it is going (the other way round from Flip horizontal)" },
        h("input", { type: "checkbox", checked: !!c.face, onchange: e => this.setField(c.id, "face", e.target.checked) }), "Face the way it moves") : null,
      h("label", { class: "row", title: "Its rotation follows the direction of travel: with Face the way it moves, it leans into a slope; alone, it follows the path round" },
        h("input", { type: "checkbox", checked: !!c.orient, onchange: e => this.setField(c.id, "orient", e.target.checked) }), "Turn along the path"));
  }

  // ---------------------------------------------------------------- the timeline
  timelineFrames() { return Math.max(this.length(), 30 * FPS); }

  fitTimeline() {
    const scroller = this.root.querySelector(".ed-scroll");
    const width = scroller?.clientWidth;
    if (!width || width <= 24) return;
    this.zoom = Math.min(120, (width - 24) * FPS / this.timelineFrames());
    this.update(["timeline"]);
    this.restoreTimelineScroll({ left: 0, top: this.timelineScroll().top });
    this.root.querySelector(".ed-fit")?.focus({ preventScroll: true });
  }

  zoomTimeline(value) {
    const scroll = this.root.querySelector(".ed-scroll");
    const left = scroll?.scrollLeft || 0;
    const frameX = this.frame * this.ppf() - left;
    const playheadVisible = frameX >= 0 && frameX <= (scroll?.clientWidth || 0);
    const anchor = playheadVisible ? this.frame : left / this.ppf();
    this.zoom = Number(value);
    this.update(["timeline"]);
    this.restoreTimelineScroll({ left: Math.max(0, anchor * this.ppf() - (playheadVisible ? frameX : 0)), top: this.timelineScroll().top });
    this.root.querySelector(".ed-zoom")?.focus({ preventScroll: true });
  }

  timeline() {
    const h = this.h, ppf = this.ppf(), total = this.timelineFrames();
    const width = total * ppf + 24;
    const step = [1, 2, 5, 10, 15, 30, 60, 120, 300].find(s => s * this.zoom >= 42)
      || Math.ceil(42 / this.zoom / 60) * 60;
    const ticks = [];
    for (let sec = 0; sec * FPS <= total; sec += step) {
      ticks.push(h("div", { class: "ed-tick", style: `left:${sec * FPS * ppf}px` }, `${Math.floor(sec / 60)}:${pad2(sec % 60)}`));
    }
    const sel = this.sel ? this.clip(this.sel) : null;
    const canSplit = sel && this.frame > sel.start && this.frame < endOf(sel);
    const muted = this.doc.muted || {};
    const laneOf = {}, laneCount = {};
    for (const t of TRACKS) {
      const l = laneLayout(this.doc.clips.filter(c => c.track === t.id));
      Object.assign(laneOf, l.lanes);
      laneCount[t.id] = l.count;
    }
    const rows = TRACKS.map(t => h("div", { class: "ed-row" + (muted[t.id] ? " muted" : ""), style: `--lanes:${laneCount[t.id]}` },
      this.doc.clips.filter(c => c.track === t.id).map(c => this.clipEl(c, ppf, laneOf[c.id]))));
    const heads = TRACKS.map(t => h("div", { class: "ed-head", style: `--lanes:${laneCount[t.id]}` }, h("span", { class: `ed-dot ${t.id}` }), h("span", { class: "grow" }, t.name),
      t.audio ? h("button", { class: "ed-mute" + (muted[t.id] ? " on" : ""), title: "Mute",
        onclick: () => this.commit(d => { d.muted = d.muted || {}; d.muted[t.id] = !d.muted[t.id]; }, false, ["timeline"]) }, "M") : null,
      t.audio ? h("button", { class: "ed-mute ed-solo" + (this.isSolo(t.id) ? " on" : ""), title: "Solo: hear only this track (press again to hear every track)",
        onclick: () => this.solo(t.id) }, "S") : null));
    return [
      h("div", { class: "ed-tools" },
        h("button", { class: "small", disabled: !canSplit, onclick: () => this.split(), title: "S" }, "Split at playhead"),
        h("button", { class: "small", disabled: !sel, onclick: () => this.del(), title: "Delete" }, "Delete"),
        h("label", { class: "row small" }, h("input", { type: "checkbox", checked: this.snap, onchange: e => { this.snap = e.target.checked; } }), "Snap"),
        h("span", { class: "grow" }),
        h("div", { class: "ed-zoom-tools" },
          h("label", { class: "ed-zoom-label muted small" }, "Zoom",
            h("input", { type: "range", class: "ed-zoom", min: Math.min(4, this.zoom), max: 120, step: "any",
              value: this.zoom, onchange: e => this.zoomTimeline(e.target.value) })),
          h("button", { class: "small ed-fit", title: "Fit the whole timeline in view", onclick: () => this.fitTimeline() }, "Fit"))),
      h("div", { class: "ed-tracks" },
        h("div", { class: "ed-heads" }, h("div", { class: "ed-ruler-head" }), ...heads),
        h("div", { class: "ed-scroll" }, h("div", { class: "ed-inner", style: `width:${width}px` },
          h("div", { class: "ed-ruler", title: "Drag to move the playhead", onmousedown: e => this.scrub(e) }, ...ticks),
          ...rows,
          h("div", { class: "ed-playhead", style: `left:${this.frame * ppf}px` }, h("div", { class: "ed-playhead-cap" }))))),
    ];
  }

  clipEl(c, ppf, lane = 0) {
    const h = this.h, on = c.id === this.sel;
    const thumb = c.len * ppf >= 48 && isPicture(c) ? this.thumbUrl(c.asset) : null;   // room for a picture
    const el = h("div", { class: `ed-clip ${c.track}` + (on ? " on" : "") + (thumb ? " thumbed" : ""),
      style: `left:${c.start * ppf}px;width:${Math.max(4, c.len * ppf - 1)}px;--lane:${lane}`,
      onmousedown: e => this.clipDrag(e, c.id, false), title: c.name || c.text || "" },
      isAudio(c) ? this.waveEl(c, ppf) : null,
      c.asset ? h("div", { class: "ed-clip-strip", style: `background:${assetColor(c.asset)}` }) : null,
      thumb ? h("img", { class: "ed-thumb", src: thumb, alt: "" }) : null,
      h("div", { class: "ed-clip-name" }, c.track === "cap" ? c.text : c.name || c.text || c.id),
      ...(c.kfs || []).map(k => h("div", { class: "ed-kf" + (k.ease && k.ease !== "linear" ? " eased" : ""), style: `left:${k.f * ppf - 3}px`,
        title: k.ease && k.ease !== "linear" ? EASES.find(e => e[0] === k.ease)[1] : null })),
      ...(c.poses || []).map(k => h("div", { class: "ed-kf pose", style: `left:${k.f * ppf - 3}px`, title: `Pose: ${k.pose}` })),
      c.transition ? h("div", { class: "ed-transition", style: `width:${c.transition.frames * ppf}px`, title: `Transition in: ${c.transition.effect}` }) : null,
      h("div", { class: "ed-trim", title: "Drag to trim the end", onmousedown: e => this.clipDrag(e, c.id, true) }));
    return el;
  }

  waveEl(c, ppf) {
    const wave = this.waves[c.asset];
    const canvas = this.h("canvas", { class: "ed-wave", width: Math.max(1, Math.round(c.len * ppf)), height: 20 });
    if (Array.isArray(wave)) {
      const ctx = canvas.getContext("2d"), w = canvas.width;
      ctx.fillStyle = "rgba(15,16,18,.45)";
      for (let x = 0; x < w; x++) {
        const f = (c.in || 0) + Math.floor(x / ppf);
        const v = wave[f] || 0;
        ctx.fillRect(x, 20 - v * 20, 1, v * 20);
      }
    } else if (wave !== "loading" && this.urls[c.asset] && this.urls[c.asset].waveform) {
      this.waves[c.asset] = "loading";
      this.ctx.api("GET", this.urls[c.asset].waveform).then(peaks => { this.waves[c.asset] = peaks; this.update(["timeline"]); })
        .catch(() => { this.waves[c.asset] = []; });
    }
    return canvas;
  }

  snapTo(v, id, clips) {
    if (!this.snap) return v;
    let best = v, d = SNAP_PX / this.ppf();
    const cands = [0, this.length(), this.frame];
    clips.forEach(c => { if (c.id !== id && c.link !== id) cands.push(c.start, endOf(c)); });
    cands.forEach(x => { if (Math.abs(x - v) < d) { d = Math.abs(x - v); best = x; } });
    return Math.round(best);
  }

  drag(e, onMove, onEnd) {
    e.preventDefault(); e.stopPropagation();
    const x0 = e.clientX, y0 = e.clientY;
    const mv = ev => onMove(ev.clientX - x0, ev.clientY - y0, ev);
    const up = () => { window.removeEventListener("mousemove", mv); window.removeEventListener("mouseup", up); onEnd && onEnd(); };
    window.addEventListener("mousemove", mv); window.addEventListener("mouseup", up);
  }

  // Move a clip (its linked captions follow) or trim its right edge; one undo step at the end of the drag
  clipDrag(e, id, trim) {
    if (e.button !== 0) return;
    const before = this.doc, orig = this.clip(id), ppf = this.ppf(), a = this.asset(orig);
    const maxLen = a && a.frames ? a.frames - (orig.in || 0) : Infinity;
    let moved = false;
    this.sel = id;
    this.update(["inspector", "timeline", "preview"]);
    this.drag(e, dx => {
      const df = Math.round(dx / ppf);
      if (!df && !moved) return;
      moved = true;
      let start = orig.start, len = orig.len;
      if (trim) {
        len = clamp(orig.len + df, MIN_LEN, maxLen);
        len = clamp(this.snapTo(orig.start + len, id, before.clips) - orig.start, MIN_LEN, maxLen);
      } else {
        start = Math.max(0, orig.start + df);
        const s1 = this.snapTo(start, id, before.clips), e1 = this.snapTo(start + orig.len, id, before.clips);
        start = Math.max(0, s1 !== start ? s1 : e1 - orig.len);
      }
      const next = clone(before);
      for (const c of next.clips) {
        if (c.id === id) {
          c.start = start; c.len = len;
          if (trim) {   // keys past the new end would make the document invalid
            if (c.kfs) c.kfs = c.kfs.filter(k => k.f <= len);
            if (c.poses) c.poses = c.poses.filter(k => k.f <= len);
          }
        } else if (c.link === id && !trim) c.start = Math.max(0, c.start + start - orig.start);
      }
      this.doc = next;
      this.update(["timeline", "preview"]);
    }, () => {
      if (!moved) return;
      const after = this.doc;
      this.doc = before;
      this.commit(d => { Object.assign(d, { clips: after.clips }); }, false, ["timeline", "preview", "inspector"]);
    });
  }

  layerDrag(e, id) {
    if (e.button !== 0) return;
    const box = this.root.querySelector(".ed-canvas");
    const r = box.getBoundingClientRect(), before = this.doc, orig = this.clip(id), frame = this.frame;
    const v0 = poseAt(orig, frame), [W, H] = this.size(), wasSelected = this.sel === id;
    const px = (e.clientX - r.left) / r.width * W, py = (e.clientY - r.top) / r.height * H;
    let moved = false;
    this.sel = id;
    this.update(["inspector", "timeline", "preview"]);
    this.drag(e, (dx, dy) => {
      moved = true;
      const next = clone(before), c = next.clips.find(x => x.id === id);
      const x = Math.round(v0.x + dx / r.width * 100), y = Math.round(v0.y + dy / r.height * 100);
      if ((c.kfs || []).length) this.keyframeAt(c, frame, { x, y });
      else { c.x = x; c.y = y; }
      this.doc = next;
      this.update(["preview"]);
    }, () => {
      if (!moved) { if (wasSelected) this.selectBeneath(id, px, py); return; }
      const after = this.doc;
      this.doc = before;
      this.commit(d => { Object.assign(d, { clips: after.clips }); }, false, ["timeline", "preview", "inspector"]);
    });
  }

  scrub(e) {
    if (e.button !== 0) return;
    const inner = this.root.querySelector(".ed-inner");
    const set = x => { const r = inner.getBoundingClientRect(); this.frame = clamp(Math.round((x - r.left) / this.ppf()), 0, this.length()); };
    if (this.playing) this.stop();
    set(e.clientX);
    this.update(["preview", "inspector"]);
    const ph = () => { const el = this.root.querySelector(".ed-playhead"); if (el) el.style.left = `${this.frame * this.ppf()}px`; };
    ph();
    this.drag(e, (dx, dy, ev) => { set(ev.clientX); ph(); this.update(["preview"]); }, () => this.update(["inspector", "timeline"]));
  }

  split() {
    const c = this.sel ? this.clip(this.sel) : null;
    if (!c || this.frame <= c.start || this.frame >= endOf(c)) return;
    const cut = this.frame - c.start, id2 = this.newId(c.id.replace(/\d+$/, "") || "x");
    this.commit(d => {
      const i = d.clips.findIndex(x => x.id === c.id), src = d.clips[i];
      const a = { ...src, len: cut }, b = { ...src, id: id2, start: this.frame, len: src.len - cut };
      if (src.asset && d.assets[src.asset].kind !== "image") b.in = (src.in || 0) + cut;
      if (src.kfs) { a.kfs = src.kfs.filter(k => k.f < cut); b.kfs = src.kfs.filter(k => k.f >= cut).map(k => ({ ...k, f: k.f - cut })); }
      if (src.poses) { a.poses = src.poses.filter(k => k.f < cut); b.poses = src.poses.filter(k => k.f >= cut).map(k => ({ ...k, f: k.f - cut })); }
      if (src.link) delete b.link;
      if (src.transition) delete b.transition;
      d.clips.splice(i, 1, a, b);
      if (src.track === "nar") for (const k of d.clips) if (k.link === src.id && k.start >= this.frame) delete k.link;
    });
    this.sel = id2;
    this.update(["inspector", "timeline", "preview"]);
  }

  del() {
    const id = this.sel;
    if (!id) return;
    this.commit(d => { d.clips = d.clips.filter(c => c.id !== id && c.link !== id); });
    this.sel = null;
    this.update(["inspector", "timeline", "preview"]);
  }

  keydown(e) {
    const tag = (e.target.tagName || "").toLowerCase();
    if (e.defaultPrevented || e.target.closest?.("#assistant, #assistant-toggle, .ed-overlay") ||
        tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable ||
        (e.key === " " && e.target.closest?.("button, summary, a"))) return;
    if (!this.doc || this.showStart || this.screen === "publish") return;
    const mod = e.ctrlKey || e.metaKey;
    if (this.pathing && (e.key === "Escape" || e.key === "Enter")) { e.preventDefault(); if (e.key === "Enter") this.finishPath(); else this.cancelPath(); return; }
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) this.redo(); else this.undo(); }
    else if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); this.redo(); }
    else if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); this.save("leave"); }
    else if (e.key === " ") { e.preventDefault(); this.togglePlay(); }
    else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); this.del(); }
    else if (e.key.toLowerCase() === "s") { e.preventDefault(); this.split(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const step = (e.shiftKey ? FPS : 1) * (e.key === "ArrowLeft" ? -1 : 1);
      this.setFrame(this.frame + step);
    }
  }
}
