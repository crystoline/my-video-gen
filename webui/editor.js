// The Editor tab (docs/EDITOR_PRD.md, "Screens"): the Start screen, the editor's bar, the media bin, the preview,
// the Inspector and the timeline, over the document webui.py keeps per video (GET/PUT /api/projects/<slug>/editor).
// app.js loads this module when the tab opens and calls mountEditor(root, ctx); the instance's unmount() flushes
// the last save. The pose maths comes from pose.js, the same functions the export uses.
import { poseAt, layout, presetKeyframes, POSE, CANVASES } from "./pose.js";

const FPS = 30;
const TRACKS = [
  { id: "title", name: "Titles", audio: false }, { id: "char", name: "Characters", audio: false },
  { id: "bg", name: "Background", audio: false }, { id: "cap", name: "Captions", audio: false },
  { id: "nar", name: "Narration", audio: true }, { id: "sfx", name: "Sound effects", audio: true },
  { id: "mus", name: "Music", audio: true },
];
const PICTURE = ["title", "char", "bg"];
const PRESETS = [["slide_in", "Slide in"], ["bounce", "Bounce"], ["fade", "Fade"]];
const TRANSITIONS = [["", "None"], ["fade", "Cross-fade"], ["fadeblack", "Dip to black"], ["fadewhite", "Dip to white"],
  ["wipeleft", "Wipe left"], ["wiperight", "Wipe right"], ["slideleft", "Slide left"], ["slideright", "Slide right"]];
const MIN_LEN = 6;          // frames: the shortest a clip can be trimmed to
const SNAP_PX = 6;
const AUTOSAVE_MS = 1500;
const COALESCE_MS = 700;    // slider nudges this close together are one undo step
const DEFAULT_LEN = { image: 90, title: 75 };

export function mountEditor(root, ctx) {
  const ed = new Editor(root, ctx);
  ed.start();
  return ed;
}

const pad2 = n => String(n).padStart(2, "0");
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

class Editor {
  constructor(root, ctx) {
    this.root = root;
    this.ctx = ctx;           // { slug, api, h, toast, status, project }
    this.h = ctx.h;
    this.slug = ctx.slug;
    this.base = `/api/projects/${encodeURIComponent(ctx.slug)}/editor`;
    this.doc = null; this.rev = 0; this.urls = {}; this.payload = null;
    this.sel = null; this.frame = 0; this.playing = false; this.raf = 0;
    this.zoom = 36; this.snap = true; this.binTab = "media";
    this.past = []; this.future = []; this.lastCommit = 0;
    this.dirty = false; this.saving = false; this.saveTimer = null; this.conflict = null; this.saveError = null;
    this.waves = {}; this.modal = null; this.startMode = "scenes"; this.startCanvas = "9:16"; this.showStart = false;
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
  }

  async unmount() {
    window.removeEventListener("keydown", this.onKey);
    window.removeEventListener("beforeunload", this.onUnload);
    cancelAnimationFrame(this.raf);
    this.playing = false;
    clearTimeout(this.saveTimer);
    if (this.dirty && this.doc && !this.conflict) await this.save("leave", true);
  }

  // ---------------------------------------------------------------- the document and saving
  setPayload(p, keepHistory = false) {
    this.payload = p;
    this.doc = p.doc;
    this.rev = p.doc ? p.doc.rev : 0;
    this.urls = p.urls || {};
    this.dirty = false; this.conflict = null; this.saveError = null;
    if (!keepHistory) { this.past = []; this.future = []; }
    if (this.doc && this.sel && !this.clip(this.sel)) this.sel = null;
    this.showStart = !this.doc;
  }

  clip(id) { return this.doc ? this.doc.clips.find(c => c.id === id) : null; }
  asset(c) { return c && c.asset ? this.doc.assets[c.asset] : null; }
  length() { return this.doc.clips.reduce((m, c) => Math.max(m, endOf(c)), 0); }
  size() { return CANVASES[this.doc.canvas]; }
  ppf() { return this.zoom / FPS; }

  // Apply a change to a copy of the document, keep the old one for undo (unless this is a nudge following
  // another within COALESCE_MS) and autosave.
  commit(mutate, coalesce = false, parts = null) {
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
    this.root.replaceChildren(h("div", { class: "ed" },
      h("div", { id: "ed-bar", class: "ed-bar" }),
      h("div", { class: "ed-middle" },
        h("div", { id: "ed-bin", class: "ed-bin" }),
        h("div", { id: "ed-preview", class: "ed-preview" }),
        h("div", { id: "ed-inspector", class: "ed-inspector" })),
      h("div", { id: "ed-timeline", class: "ed-timeline" }),
      h("div", { id: "ed-modal" })));
    this.update();
  }

  update(parts) {
    const all = { bar: () => this.bar(), bin: () => this.bin(), preview: () => this.preview(),
      inspector: () => this.inspector(), timeline: () => this.timeline(), modal: () => this.modalBox() };
    for (const name of parts || Object.keys(all)) {
      const box = this.root.querySelector(`#ed-${name}`);
      if (!box) continue;
      const kids = all[name]();
      if (name === "preview") this.keepMedia(box, () => box.replaceChildren(...[kids].flat()));
      else box.replaceChildren(...[kids].flat());
    }
  }

  // Pictures and clips of the preview are moved into the new layout instead of being created again, so a
  // video keeps its decoded frame and nothing flickers.
  keepMedia(box, build) {
    this.pool = new Map();
    box.querySelectorAll("[data-src]").forEach(el => {
      const list = this.pool.get(el.dataset.src) || [];
      list.push(el);
      this.pool.set(el.dataset.src, list);
    });
    try { build(); } finally { this.pool = null; }
  }
  mediaEl(tag, src, attrs) {
    const kept = this.pool && this.pool.get(src);
    if (kept && kept.length) { const el = kept.shift(); Object.assign(el.style, attrs.style || {}); el.className = attrs.class || ""; return el; }
    const el = this.h(tag, { ...attrs, src, style: undefined });
    Object.assign(el.style, attrs.style || {});
    el.dataset.src = src;
    return el;
  }

  // ---------------------------------------------------------------- the Start screen
  startScreen() {
    const h = this.h, pv = (this.payload && this.payload.preview) || { scenes: 0 };
    const hasScenes = pv.scenes > 0;
    if (!hasScenes && this.startMode === "scenes") this.startMode = "blank";
    const existing = !!this.doc;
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
          [["Project media", "Available in the bin"], ["Asset library", "Available in the bin"], ["Scene builds", "Unaffected"]])),
      h("div", { class: "row between", style: "align-items:flex-end" },
        h("div", {}, h("div", { class: "muted small" }, "Canvas"), canvasPick),
        h("div", { class: "row" }, existing ? h("button", { onclick: () => { this.showStart = false; this.render(); } }, "Back to the edit") : null, open)));
  }

  async openEditor() {
    const existing = !!this.doc;
    if (existing && !confirm("Replace the current edit? It is kept as a revision you can restore.")) return;
    const body = { canvas: this.startCanvas, replace: existing };
    try {
      const p = await this.ctx.api("POST", `${this.base}/${this.startMode === "scenes" ? "import" : "new"}`, body);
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
    } else if (this.saving) state = h("span", { class: "ed-state muted" }, "Saving…");
    else if (this.dirty) state = h("span", { class: "ed-state muted" }, "Unsaved changes");
    else state = h("span", { class: "ed-state muted" }, `Autosaved · revision ${this.rev}`);
    return [
      h("a", { class: "ed-brand", href: `#/p/${this.slug}/script`, title: "The scene workflow" }, "Scenes"),
      h("span", { class: "ed-pill" }, "Editor"),
      h("span", { class: "ed-title" }, this.ctx.project.title),
      state,
      h("span", { class: "grow" }),
      h("button", { class: "small", disabled: !this.past.length, onclick: () => this.undo(), title: "Ctrl+Z" }, "Undo"),
      h("button", { class: "small", disabled: !this.future.length, onclick: () => this.redo(), title: "Ctrl+Shift+Z" }, "Redo"),
      h("button", { class: "small", onclick: () => this.openRevisions() }, "Revisions…"),
      h("button", { class: "small", onclick: () => { this.showStart = true; this.render(); } }, "Start over…"),
      h("button", { class: "small primary", disabled: true, title: "Exporting arrives with the next update (TASK-036)" }, "Export"),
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

  // ---------------------------------------------------------------- the media bin
  binItems() {
    const items = [];
    for (const [aid, a] of Object.entries(this.doc.assets)) {
      let track = "sfx";
      if (a.kind === "image") track = a.alpha ? "char" : "bg";
      else if (a.kind === "video") track = "bg";
      else if (/^Narration/.test(a.name || "")) track = "nar";
      else if (/^Music/.test(a.meta || "")) track = "mus";
      items.push({ aid, name: a.name || aid, meta: a.meta || a.kind, track, kind: a.kind, prov: a.prov });
    }
    items.push({ title: true, name: "Title", meta: "Text layer", track: "title" });
    return items;
  }

  bin() {
    const h = this.h;
    const seg = (k, label) => h("button", { type: "button", class: this.binTab === k ? "active" : "", "aria-pressed": String(this.binTab === k),
      onclick: () => { this.binTab = k; this.update(["bin"]); } }, label);
    const list = this.binTab === "library"
      ? [h("p", { class: "muted small ed-bin-note" }, "The shared library (characters and rendered clips) arrives with a later update.")]
      : this.binItems().map(it => h("div", { class: "ed-item" },
        h("div", { class: "ed-item-thumb" + (it.kind ? ` ${it.kind}` : " title") }, it.aid && this.urls[it.aid] && it.kind === "image"
          ? h("img", { src: this.urls[it.aid].file, alt: "" }) : null),
        h("div", { class: "ed-item-text" }, h("div", { class: "ed-item-name" }, it.name), h("div", { class: "muted small" }, it.meta)),
        h("button", { class: "ed-add", title: "Add at playhead", onclick: () => this.addItem(it) }, "+")));
    const file = h("input", { type: "file", hidden: true, accept: ".png,.jpg,.jpeg,.webp,.mp4,.mov,.webm,.mp3,.wav,.m4a,.ogg,.srt",
      onchange: () => { if (file.files[0]) this.importMedia(file.files[0]); } });
    return [
      h("div", { class: "seg ed-bin-tabs" }, seg("media", "Project media"), seg("library", "Library")),
      h("div", { class: "ed-bin-list" }, list),
      h("div", { class: "ed-bin-actions" },
        h("button", { class: "ed-ai", disabled: true, title: "Generating with AI arrives with a later update (TASK-038)" }, "Generate with AI"),
        h("button", { onclick: () => file.click() }, "Import media"), file),
    ];
  }

  async importMedia(f) {
    if (this.dirty && !(await this.save("leave"))) return;
    const form = new FormData();
    form.append("file", f, f.name);
    form.append("at", String(this.frame));
    this.ctx.toast(`Adding ${f.name}…`);
    try {
      const p = await this.ctx.api("POST", `${this.base}/media`, form, true);
      this.setPayload(p, true);
      if (p.asset) {
        const it = this.binItems().find(x => x.aid === p.asset);
        if (it) this.addItem(it);
      } else this.update();
      this.ctx.toast(p.asset ? `${f.name} added` : "Captions added");
    } catch (e) { this.ctx.toast(e.message, true); }
  }

  newId(prefix) {
    let n = 1;
    while (this.doc.clips.some(c => c.id === `${prefix}${n}`)) n++;
    return `${prefix}${n}`;
  }

  // An item from the bin becomes a clip at the playhead on its natural track
  addItem(it) {
    const at = Math.max(0, this.frame);
    const a = it.aid ? this.doc.assets[it.aid] : null;
    let len = it.title ? DEFAULT_LEN.title : a.kind === "image" ? DEFAULT_LEN.image : a.frames;
    len = Math.max(1, len);
    const id = this.newId(it.title ? "t" : it.track === "bg" ? "b" : it.track === "char" ? "c" : "a");
    const clip = it.title
      ? { id, track: "title", text: "Title", name: "Title", start: at, len, ...POSE, y: 22, kfs: [] }
      : isAudio({ track: it.track })
        ? { id, track: it.track, asset: it.aid, name: a.name, start: at, len, in: 0, vol: it.track === "mus" ? 35 : 80, fade_in: 0, fade_out: 0 }
        : { id, track: it.track, asset: it.aid, name: a.name, start: at, len, in: 0, ...POSE, y: it.track === "char" ? 66 : 50, kfs: [] };
    this.commit(d => { d.clips.push(clip); });
    this.sel = id;
    this.update(["inspector", "timeline", "preview"]);
  }

  // ---------------------------------------------------------------- the preview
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

  preview() {
    const h = this.h, [W, H] = this.size(), n = this.frame;
    const layers = [];
    const place = (c, el, lay, extra = {}) => {
      const pose = poseAt(c, n);
      const filters = [c.tint ? "sepia(1) saturate(2.2) hue-rotate(-18deg)" : "", c.shadow ? "drop-shadow(0 1.5cqmin 1.5cqmin rgba(0,0,0,.7))" : ""].filter(Boolean).join(" ");
      Object.assign(el.style, { left: `${lay.cx / W * 100}%`, top: `${lay.cy / H * 100}%`, opacity: String(pose.op / 100),
        transform: `translate(-50%,-50%) rotate(${lay.rot}deg)`, filter: filters || "none", ...extra });
      el.classList.toggle("on", c.id === this.sel);
      el.onmousedown = e => this.layerDrag(e, c.id);
      return el;
    };
    for (const c of this.activeAt("bg")) {
      const a = this.asset(c), url = this.urls[c.asset] || {};
      if (!a) continue;
      const lay = layout("bg", poseAt(c, n), W, H, a.width || W, a.height || H);
      const el = a.kind === "image"
        ? this.mediaEl("img", url.file, { class: "ed-layer bg", alt: "", draggable: false })
        : this.mediaEl("video", url.proxy || url.file, { class: "ed-layer bg", muted: true, playsinline: true, preload: "auto" });
      if (a.kind === "video") this.seek(el, (c.in || 0) + (n - c.start));
      layers.push(place(c, el, lay, { width: `${lay.w / W * 100}%`, height: `${lay.h / H * 100}%` }));
    }
    for (const c of this.activeAt("char")) {
      const a = this.asset(c), url = this.urls[c.asset] || {};
      if (!a) continue;
      const lay = layout("char", poseAt(c, n), W, H, a.width || 4, a.height || 3);
      const el = a.kind === "image"
        ? this.mediaEl("img", url.file, { class: "ed-layer char", alt: "", draggable: false })
        : this.mediaEl("video", url.proxy || url.file, { class: "ed-layer char", muted: true, playsinline: true, preload: "auto" });
      if (a.kind === "video") this.seek(el, (c.in || 0) + (n - c.start));
      layers.push(place(c, el, lay, { width: `${lay.w / W * 100}%`, height: `${lay.h / H * 100}%` }));
    }
    for (const c of this.activeAt("title")) {
      const lay = layout("title", poseAt(c, n), W, H);
      layers.push(place(c, h("div", { class: "ed-layer title" }, c.text), lay, { fontSize: `${lay.font / Math.min(W, H) * 100}cqmin` }));
    }
    const cap = this.captionAt();
    const box = h("div", { class: "ed-canvas", style: `aspect-ratio:${W}/${H}`, onmousedown: e => { if (e.target === e.currentTarget) { this.sel = null; this.update(["inspector", "timeline", "preview"]); } } },
      h("div", { class: "ed-canvas-bg" }, layers.length ? null : h("span", { class: "ed-mono" }, "empty canvas")),
      ...layers,
      cap ? h("div", { class: "ed-caption" }, h("span", {}, cap.text)) : null);
    const aspect = h("div", { class: "seg" }, [["9:16", "9:16"], ["16:9", "16:9"]].map(([v, label]) =>
      h("button", { type: "button", class: this.doc.canvas === v ? "active" : "", "aria-pressed": String(this.doc.canvas === v),
        onclick: () => { if (this.doc.canvas !== v) this.commit(d => { d.canvas = v; }); } }, label)));
    return [
      h("div", { class: "ed-stage" }, box),
      h("div", { class: "ed-transport" },
        h("button", { class: "ed-play", onclick: () => this.togglePlay() }, this.playing ? "Pause" : "Play"),
        h("button", { class: "small", onclick: () => this.setFrame(0) }, "To start"),
        h("span", { class: "ed-timecode" }, timecode(n)),
        h("span", { class: "muted small ed-mono" }, `/ ${timecode(this.length())} · frame ${n} · ${FPS} fps`),
        h("span", { class: "grow" }), aspect),
    ];
  }

  seek(video, sourceFrame) {
    const t = Math.max(0, sourceFrame) / FPS;
    if (Math.abs((video.currentTime || 0) - t) > 1 / FPS) {
      try { video.currentTime = t; } catch (e) { /* not loaded yet */ }
    }
  }

  setFrame(n) {
    this.frame = clamp(Math.round(n), 0, Math.max(this.length(), 0));
    this.update(["preview", "inspector"]);
    const ph = this.root.querySelector(".ed-playhead");
    if (ph) ph.style.left = `${this.frame * this.ppf()}px`;
    const ruler = this.root.querySelector(".ed-ruler");
    if (ruler) this.update(["timeline"]);
  }

  togglePlay() {
    if (this.playing) { cancelAnimationFrame(this.raf); this.playing = false; this.update(["preview"]); return; }
    const total = this.length();
    const f0 = this.frame >= total - 1 ? 0 : this.frame, t0 = performance.now();
    this.playing = true;
    const tick = now => {
      if (!this.playing) return;
      const f = f0 + Math.floor((now - t0) / 1000 * FPS);
      if (f >= total) { this.playing = false; this.frame = total; this.update(["preview", "timeline", "inspector"]); return; }
      if (f !== this.frame) { this.frame = f; this.update(["preview"]); const ph = this.root.querySelector(".ed-playhead"); if (ph) ph.style.left = `${f * this.ppf()}px`; }
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
    this.update(["preview"]);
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
        (c.kfs || []).length ? h("button", { class: "small ed-link", onclick: () => this.clearKeyframes(c.id) }, "Clear keyframes") : null));
      out.push(section("Motion presets", h("div", { class: "ed-presets" }, PRESETS.map(([k, label]) =>
        h("button", { class: "small" + (c.preset === k ? " primary" : ""), onclick: () => this.applyPreset(c.id, k) }, label)))));
      out.push(section("Effects",
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: !!c.tint, onchange: e => this.setField(c.id, "tint", e.target.checked) }), "Tint"),
        h("label", { class: "row" }, h("input", { type: "checkbox", checked: !!c.shadow, onchange: e => this.setField(c.id, "shadow", e.target.checked) }), "Drop shadow")));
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
      out.push(section("Audio",
        slider("Volume", 0, 100, c.vol, `${Math.round(c.vol)}%`, v => this.setField(c.id, "vol", v, true)),
        slider("Fade in", 0, 60, c.fade_in || 0, `${c.fade_in || 0}f`, v => this.setField(c.id, "fade_in", v, true)),
        slider("Fade out", 0, 60, c.fade_out || 0, `${c.fade_out || 0}f`, v => this.setField(c.id, "fade_out", v, true))));
    }
    out.push(section(null,
      c.track === "char" ? h("button", { disabled: true, title: "The library arrives with a later update (TASK-037)" }, c.saved ? "Saved in library" : "Save to library") : null,
      c.track === "char" || c.track === "bg" ? h("button", { class: "ed-ai", disabled: true, title: "Animating with AI arrives with a later update (TASK-038)" }, "Animate with AI") : null));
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
  setTransition(id, effect, frames) {
    this.commit(d => { const c = d.clips.find(x => x.id === id); if (effect) c.transition = { effect, frames: clamp(Math.round(frames) || 15, 1, 300) }; else delete c.transition; },
      false, ["preview", "timeline", "inspector"]);
  }

  // A full pose at a frame of the clip (frames from its start), replacing one already there
  keyframeAt(c, frame, changes = {}) {
    const lf = clamp(frame - c.start, 0, c.len);
    const pose = poseAt(c, frame);
    const kf = { f: lf, x: Math.round(pose.x), y: Math.round(pose.y), scale: Math.round(pose.scale), rot: Math.round(pose.rot), op: Math.round(pose.op), ...changes };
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
    this.commit(d => { const c = d.clips.find(x => x.id === id); c.kfs = presetKeyframes(name, c); c.preset = name; }, false, ["preview", "timeline", "inspector"]);
  }

  // ---------------------------------------------------------------- the timeline
  timeline() {
    const h = this.h, ppf = this.ppf(), total = Math.max(this.length(), 30 * FPS);
    const width = total * ppf + 60;
    const step = this.zoom < 30 ? 5 : this.zoom < 70 ? 2 : 1;
    const ticks = [];
    for (let sec = 0; sec * FPS <= total; sec += step) {
      ticks.push(h("div", { class: "ed-tick", style: `left:${sec * FPS * ppf}px` }, `${Math.floor(sec / 60)}:${pad2(sec % 60)}`));
    }
    const sel = this.sel ? this.clip(this.sel) : null;
    const canSplit = sel && this.frame > sel.start && this.frame < endOf(sel);
    const rows = TRACKS.map(t => h("div", { class: "ed-row" + (this.doc.muted && this.doc.muted[t.id] ? " muted" : "") },
      this.doc.clips.filter(c => c.track === t.id).map(c => this.clipEl(c, ppf))));
    const heads = TRACKS.map(t => h("div", { class: "ed-head" }, h("span", { class: `ed-dot ${t.id}` }), h("span", { class: "grow" }, t.name),
      t.audio ? h("button", { class: "ed-mute" + (this.doc.muted && this.doc.muted[t.id] ? " on" : ""), title: "Mute",
        onclick: () => this.commit(d => { d.muted = d.muted || {}; d.muted[t.id] = !d.muted[t.id]; }, false, ["timeline"]) }, "M") : null));
    return [
      h("div", { class: "ed-tools" },
        h("button", { class: "small", disabled: !canSplit, onclick: () => this.split(), title: "S" }, "Split at playhead"),
        h("button", { class: "small", disabled: !sel, onclick: () => this.del(), title: "Delete" }, "Delete"),
        h("label", { class: "row small" }, h("input", { type: "checkbox", checked: this.snap, onchange: e => { this.snap = e.target.checked; } }), "Snap"),
        h("span", { class: "muted small grow ed-hint" }, "Drag a clip to move, its right edge to trim, the ruler to scrub"),
        h("span", { class: "muted small" }, "Zoom"),
        h("input", { type: "range", min: 20, max: 120, value: this.zoom, style: "width:110px", oninput: e => { this.zoom = Number(e.target.value); this.update(["timeline"]); } })),
      h("div", { class: "ed-tracks" },
        h("div", { class: "ed-heads" }, h("div", { class: "ed-ruler-head" }), ...heads),
        h("div", { class: "ed-scroll" }, h("div", { class: "ed-inner", style: `width:${width}px` },
          h("div", { class: "ed-ruler", onmousedown: e => this.scrub(e) }, ...ticks),
          ...rows,
          h("div", { class: "ed-playhead", style: `left:${this.frame * ppf}px` }, h("div", { class: "ed-playhead-cap" }))))),
    ];
  }

  clipEl(c, ppf) {
    const h = this.h, on = c.id === this.sel;
    const el = h("div", { class: `ed-clip ${c.track}` + (on ? " on" : ""), style: `left:${c.start * ppf}px;width:${Math.max(4, c.len * ppf - 1)}px`,
      onmousedown: e => this.clipDrag(e, c.id, false), title: c.name || c.text || "" },
      isAudio(c) ? this.waveEl(c, ppf) : null,
      h("div", { class: "ed-clip-name" }, c.track === "cap" ? c.text : c.name || c.text || c.id),
      ...(c.kfs || []).map(k => h("div", { class: "ed-kf", style: `left:${k.f * ppf - 3}px` })),
      c.transition ? h("div", { class: "ed-transition", style: `width:${c.transition.frames * ppf}px`, title: `Transition in: ${c.transition.effect}` }) : null,
      h("div", { class: "ed-trim", onmousedown: e => this.clipDrag(e, c.id, true) }));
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
        if (c.id === id) { c.start = start; c.len = len; }
        else if (c.link === id && !trim) c.start = Math.max(0, c.start + start - orig.start);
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
    const v0 = poseAt(orig, frame);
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
      if (!moved) return;
      const after = this.doc;
      this.doc = before;
      this.commit(d => { Object.assign(d, { clips: after.clips }); }, false, ["timeline", "preview", "inspector"]);
    });
  }

  scrub(e) {
    if (e.button !== 0) return;
    const inner = this.root.querySelector(".ed-inner");
    const set = x => { const r = inner.getBoundingClientRect(); this.frame = clamp(Math.round((x - r.left) / this.ppf()), 0, this.length()); };
    cancelAnimationFrame(this.raf); this.playing = false;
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
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable) return;
    if (!this.doc || this.showStart) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) this.redo(); else this.undo(); }
    else if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); this.redo(); }
    else if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); this.save("leave"); }
    else if (e.key === " ") { e.preventDefault(); this.togglePlay(); }
    else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); this.del(); }
    else if (e.key.toLowerCase() === "s") { e.preventDefault(); this.split(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const step = (e.shiftKey ? FPS : 1) * (e.key === "ArrowLeft" ? -1 : 1);
      cancelAnimationFrame(this.raf); this.playing = false;
      this.setFrame(this.frame + step);
    }
  }
}
