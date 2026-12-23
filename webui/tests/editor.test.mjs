// A smoke test of webui/editor.js in Node on a small stand-in DOM: mounting, the Start screen, every part of the
// editor with each kind of clip, the edits (add, pose, keyframes, presets, transitions, text, split, delete, undo
// and redo, keys), autosave with a reply for an older edit, a stale save and the reload, revisions and unmount.
// It catches a code path that throws; how it looks is checked in a browser.
// Run with: node --test webui/tests/editor.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { REST_POSE, poseAt, headingAt, facingAt } from "../pose.js";

// ---------------------------------------------------------------- a stand-in DOM
class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.attrs = {}; this.style = {}; this.dataset = {}; this.children = []; this.parent = null;
    this.listeners = {}; this.value = ""; this.checked = false; this._text = ""; this.hidden = false; this.disabled = false;
    this._cls = new Set();
    const self = this;
    this.classList = {
      add: (...c) => c.forEach(x => self._cls.add(x)), remove: (...c) => c.forEach(x => self._cls.delete(x)),
      toggle: (c, on) => { if (on === undefined) on = !self._cls.has(c); if (on) self._cls.add(c); else self._cls.delete(c); return on; },
      contains: c => self._cls.has(c),
    };
  }
  get className() { return [...this._cls].join(" "); }
  set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); if (k === "class") this.className = v; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  removeEventListener() {}
  append(...kids) { for (const k of kids) { const el = k instanceof El ? k : textNode(k); el.parent = this; this.children.push(el); } }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  get textContent() { return this.tagName === "#TEXT" ? this._text : this.children.map(c => c.textContent).join(""); }
  set textContent(v) { this.children = [textNode(v)]; }
  set innerHTML(v) { this.children = [textNode(v)]; }
  get isContentEditable() { return false; }
  querySelectorAll(sel) { const out = []; walk(this, el => { if (matches(el, sel)) out.push(el); }); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 1000, height: 500 }; }
  getContext() {   // a 2D context whose every method is a no-op and whose measureText counts characters
    this.drawn = this.drawn || [];
    const calls = this.drawn;
    return new Proxy({ filter: "none" }, {
      get: (t, k) => k === "measureText" ? (s => ({ width: String(s).length * 10 })) : k in t ? t[k]
        : typeof k === "string" ? (...a) => { calls.push([k, ...a]); } : undefined,
      set: (t, k, v) => { t[k] = v; return true; },
      has: (t, k) => k === "filter" || k in t,
    });
  }
  play() { this.paused = false; return Promise.resolve(); }
  pause() { this.paused = true; }
  focus() {}
  click() { (this.listeners.click || []).forEach(f => f({ target: this, preventDefault() {} })); }
  fire(type, event = {}) {
    const ev = { target: this, currentTarget: this, preventDefault() {}, stopPropagation() {}, button: 0, clientX: 0, clientY: 0, ...event };
    (this.listeners[type] || []).forEach(f => f(ev));
    if (typeof this["on" + type] === "function") this["on" + type](ev);   // handlers set as properties, like a browser
  }
}
function textNode(v) { const t = new El("#text"); t._text = String(v); return t; }
function walk(el, fn) { for (const c of el.children) { if (c.tagName !== "#TEXT") { fn(c); walk(c, fn); } } }
function matches(el, sel) {   // simple selectors, compound (tag.class#id[attr]) and comma lists
  return sel.split(",").some(s => {
    const parts = s.trim().match(/^[a-z]+|[.#][\w-]+|\[[^\]]+\]/g) || [];
    return parts.every(part => {
      if (part.startsWith("#")) return el.attrs.id === part.slice(1);
      if (part.startsWith(".")) return el._cls.has(part.slice(1));
      if (part.startsWith("[")) {
        const m = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(part);
        if (!m) return false;
        const key = m[1].startsWith("data-") ? "dataset" : "attrs", name = key === "dataset" ? m[1].slice(5) : m[1];
        const v = el[key][name];
        return m[2] === undefined ? v !== undefined : v === m[2];
      }
      return el.tagName === part.toUpperCase();
    });
  });
}
function h(tag, attrs, ...kids) {   // the app's h(), as app.js defines it
  const el = new El(tag);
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
    el.append(kid instanceof El ? kid : String(kid));
  }
  return el;
}
globalThis.Node = El;
globalThis.Image = class extends El { constructor() { super("img"); this.complete = false; this.naturalWidth = 0; } };
globalThis.window = globalThis;
globalThis.document = { createElement: tag => new El(tag) };
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
globalThis.requestAnimationFrame = fn => setTimeout(() => fn(performance.now()), 0);
globalThis.cancelAnimationFrame = id => clearTimeout(id);
globalThis.confirm = () => true;
globalThis.FormData = class { constructor() { this.parts = []; } append(...a) { this.parts.push(a); } };

// ---------------------------------------------------------------- a stand-in server
const assets = {
  bg: { kind: "image", file: "assets/bg.png", name: "Mars landscape", width: 1920, height: 1080, alpha: false, meta: "AI still · Cartoon", prov: { text: "AI-generated · fal.ai" } },
  rover: { kind: "image", file: "editor/media/rover.png", name: "Rover drawing.png", width: 800, height: 600, alpha: true, meta: "Transparent PNG · your drawing", prov: { text: "Your drawing · original" } },
  clip: { kind: "video", file: "assets/scene_01.mp4", name: "Olympus Mons", width: 1920, height: 1080, frames: 300, meta: "Prepared shot · NASA", prov: { text: "NASA" } },
  n1: { kind: "audio", file: "audio/scene_00.mp3", name: "Narration · scene 1", frames: 264, align: "audio/scene_00.json", meta: "Narration · 0:09", prov: { text: "ElevenLabs narration · AI voice" } },
  m1: { kind: "audio", file: "editor/media/music_calm.wav", name: "calm", frames: 900, meta: "Music · 0:30", prov: { text: "Your music library" } },
};
const clips = [
  { id: "b1", track: "bg", asset: "bg", start: 0, len: 300, in: 0, x: 50, y: 50, scale: 100, rot: 0, op: 100, kfs: [{ f: 0, x: 50, y: 50, scale: 100, rot: 0, op: 100 }, { f: 300, x: 50, y: 50, scale: 120, rot: 0, op: 100 }] },
  { id: "b2", track: "bg", asset: "clip", start: 300, len: 300, in: 0, x: 50, y: 50, scale: 100, rot: 0, op: 100, kfs: [], transition: { effect: "fade", frames: 15 } },
  { id: "c1", track: "char", asset: "rover", name: "Rover drawing.png", start: 30, len: 240, in: 0, x: 50, y: 66, scale: 100, rot: 0, op: 100, kfs: [], shadow: true },
  { id: "t1", track: "title", text: "Why is Mars red?", name: "Title", start: 0, len: 75, x: 50, y: 22, scale: 100, rot: 0, op: 100, kfs: [], tint: true },
  { id: "n1", track: "nar", asset: "n1", name: "Narration · scene 1", start: 6, len: 264, in: 0, vol: 80, fade_in: 0, fade_out: 0 },
  { id: "k1", track: "cap", link: "n1", text: "Mars looks red from Earth.", start: 6, len: 60 },
  { id: "k2", track: "cap", text: "Unlinked", start: 400, len: 60 },
  { id: "m1", track: "mus", asset: "m1", name: "calm", start: 0, len: 600, in: 0, vol: 35, fade_in: 0, fade_out: 30 },
];
// The server's table of sizes, as its payload sends it (editor.CANVASES and editor.export_sizes())
const CANVASES = { "9:16": [1080, 1920], "16:9": [1920, 1080] };
const SIZES = { "9:16": [{ id: "1080p", label: "1080p", width: 1080, height: 1920 }],
  "16:9": [{ id: "1080p", label: "1080p", width: 1920, height: 1080 }, { id: "1440p", label: "1440p", width: 2560, height: 1440 }, { id: "2160p", label: "4K", width: 3840, height: 2160 }] };
// The codecs an export can be made as, as the payload sends them (editor.export_codecs())
const CODECS = [{ id: "h264", label: "H.264" }, { id: "hevc", label: "H.265", note: "A smaller file with the same picture; fewer players play it." }];
function payloadFor(doc) {
  const urls = {};
  for (const [aid, a] of Object.entries(doc.assets)) urls[aid] = a.kind === "rig" ? { file: null, proxy: null, waveform: null } : { file: `/files/x/${a.file}?v=1`, proxy: a.kind === "video" ? "/files/x/editor/proxies/clip.mp4" : null, waveform: a.kind === "audio" ? `/api/projects/x/editor/waveform/${aid}` : null };
  return { doc, urls, frames: doc.clips.reduce((m, c) => Math.max(m, c.start + c.len), 0), size: CANVASES[doc.canvas], canvases: CANVASES, sizes: SIZES, export_size: server.exportSize || {},
    codecs: server.codecs || CODECS, export_codec: server.exportCodec || "h264",
    tracks: {}, state: { exists: true, rev: doc.rev, exports: server.exported || 0 }, preview: { scenes: 4, shots: 4, narration: 4, captions: "Linked to narration" },
    setup: server.setup || {}, ...(server.voices ? { voices: server.voices } : {}),
    mouths: Object.fromEntries(Object.entries(doc.assets).filter(([, a]) => a.align).map(([aid, a]) => [aid, "cso".repeat(Math.ceil((a.frames || 0) / 3)).slice(0, a.frames)])) };
}
const server = { rev: 0, doc: null, calls: [], stale: false, puts: 0 };
const library = { dir: "library", items: [{ id: "lib-1", kind: "character", name: "Aurora", project: "auroras", project_title: "How do auroras form?", alpha: true, note: "",
  thumb_url: "/library/thumbs/lib-1.png?v=1", file_url: "/library/lib-1.png?v=1", prov: { text: "Your drawing · original" } }] };
const api = async (method, url, body, isForm) => {
  if (method === "GET" && url === "/api/library") return library;
  if (method === "GET" && url === "/api/youtube/channel") return { status: "ok", id: "UC1", title: "Red Planet Shorts", url: "https://www.youtube.com/channel/UC1" };
  if (method === "GET" && url === "/api/instagram/account") return { status: "ok", id: "1784", username: "redplanet", name: "Red Planet", quota_usage: 3, quota_total: 100, api: "instagram", upload: "link" };
  if (method === "POST" && url === "/api/library" && body.export) {   // save a render: the item, the library and the export record, now marked
    const item = { id: "lib-3", kind: "render", name: "Why is Mars red? · Export r9", project: body.project, project_title: "Why is Mars red?", frames: 600, seconds: 20, layout: "9:16", audio: true, alpha: false, note: "",
      thumb_url: "/library/thumbs/lib-3.png?v=1", file_url: "/library/lib-3.mp4?v=1", prov: { text: "Rendered from Why is Mars red? · r9", chosen: "render" } };
    library.items.unshift(item); server.saved = body;
    return { item, library, export: { id: body.export, name: "Export r9", status: "done", library: "lib-3", in_library: true } };
  }
  if (method === "POST" && url === "/api/library" && body.template) {   // save the edit as a template: the item and the library
    const item = { id: "lib-4", kind: "template", name: body.name, note: body.note, project: body.project, project_title: "Why is Mars red?", canvas: server.doc.canvas,
      clips: server.doc.clips.length, frames: 600, thumb_url: null, file_url: null, prov: { text: "Template · from Why is Mars red?" } };
    library.items.unshift(item); server.saved = body;
    return { item, library };
  }
  if (method === "POST" && url === "/api/library") {   // save a character: the item, the library and the video's new document
    const item = { id: "lib-2", kind: "character", name: body.name, project: body.project, project_title: "Why is Mars red?", alpha: true, note: "", thumb_url: "/library/thumbs/lib-2.png?v=1", prov: {} };
    library.items.unshift(item); server.saved = body;
    server.rev += 1;
    server.doc = { ...server.doc, rev: server.rev, clips: server.doc.clips.map(c => c.track === "char" && c.asset === body.asset ? { ...c, saved: item.id } : c) };
    return { item, library, editor: payloadFor(server.doc) };
  }
  if (method === "PUT" && /^\/api\/library\/[^/]+\/voice$/.test(url)) {   // a character's voice kept in the library
    const item = library.items.find(it => it.id === decodeURIComponent(url.split("/")[3]));
    if (body.voice) item.voice = { id: body.voice, name: body.name }; else delete item.voice;
    server.libraryVoice = body;
    return { item, library };
  }
  if (method === "DELETE" && url.startsWith("/api/library/")) { library.items = library.items.filter(it => it.id !== decodeURIComponent(url.slice("/api/library/".length))); return library; }
  server.calls.push([method, url.replace(/^\/api\/projects\/x\/editor/, ""), isForm ? "form" : body]);
  const path = url.replace(/^\/api\/projects\/x\/editor/, "");
  if (method === "GET" && path === "") return server.doc ? payloadFor(server.doc) : { doc: null, urls: {}, frames: 0, size: null, canvases: CANVASES, sizes: SIZES, tracks: {}, state: { exists: false }, preview: { scenes: 4, shots: 4, narration: 4, captions: "Linked to narration" } };
  if (method === "POST" && (path === "/import" || path === "/new" || path === "/template")) {
    server.rev += 1;
    server.doc = path === "/template" ? { version: 1, rev: server.rev, saved: "", canvas: "16:9", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) }
      : path === "/import" ? { version: 1, rev: server.rev, saved: "", canvas: body.canvas, style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) }
      : { version: 1, rev: server.rev, saved: "", canvas: body.canvas, style: { preset: "cartoon", custom: "" }, muted: {}, assets: {}, clips: [] };
    return payloadFor(server.doc);
  }
  if (method === "GET" && path === "/revisions") return [{ rev: server.rev, reason: "import", at: 0, saved: "2026-12-02T12:00:00", clips: 8, frames: 600, canvas: "9:16" }];
  if (method === "POST" && path === "/restore") { server.rev += 1; server.doc = { ...server.doc, rev: server.rev }; return payloadFor(server.doc); }
  if (method === "GET" && path.startsWith("/waveform/")) return Array.from({ length: 300 }, (_, i) => (i % 10) / 10);
  const oneExport = () => ({ id: "r9-9x16-1", name: "Export r9", rev: 9, status: "done", layout: "9:16", frames: 600, seconds: 20, captions: false, uses_ai: false,
    video_url: "/files/x/editor/exports/r9/video.mp4", thumbnail_url: "/files/x/editor/exports/r9/thumbnail.jpg", in_library: !!server.renderSaved,
    credits: [{ name: "Rover drawing.png", provenance: "Your drawing · original", credit: "" }], publish: server.publish || null, instagram: server.instagram || null,
    reel: { caption: "Why is Mars red?\n\n#mars", ai_locked: !!server.reelAi, upload: server.reelUpload || "link", api: "instagram", format: "Reel · 9:16", problems: server.reelProblems || [] },
    defaults: { title: "Why is Mars red?", description: "First paragraph.\n\nCredits:\n- Your drawing · original", tags: ["mars", "Shorts"], format: "YouTube Short", synthetic_locked: false },
    ...(server.exportFacts || {}) });   // (an export made before records said their size has none: the screen falls back on its layout's)
  if (method === "GET" && path === "/exports/r9-9x16-1") return oneExport();   // the Publish screen's export
  if (method === "POST" && path === "/exports/r9-9x16-1/instagram/resolve") {   // an unsettled post settled against the Instagram app
    server.instagram = body.url ? { status: "posted", media_id: "M9", url: body.url, resolved: true, account: "redplanet" }
      : { status: "failed", error: "The answer never came (marked as not on Instagram)" };
    return oneExport();
  }
  if (method === "POST" && path === "/exports/r9-9x16-1/resolve") {   // an unsettled upload settled against YouTube Studio
    server.publish = body.url ? { status: "uploaded", video_id: "ZZ", url: body.url, privacy: "private", channel: "Red Planet Shorts", resolved: true }
      : { status: "failed", error: "The answer never came (marked as not on YouTube)" };
    return oneExport();
  }
  if (method === "POST" && path === "/library") {   // a library item copied into the video as an asset (a character, or a render with its sound)
    server.rev += 1;
    const render = body.item === "lib-3";
    const copy = render
      ? { kind: "video", file: "editor/media/lib3.mp4", name: "Why is Mars red? · Export r9", width: 1080, height: 1920, alpha: false, audio: true, frames: 600, meta: "Rendered clip · 0:20 · from Why is Mars red?", prov: { text: "Rendered from Why is Mars red? · r9", chosen: "render", library: body.item, from_project: "x" } }
      : { kind: "image", file: "editor/media/lib1.png", name: "Aurora", width: 10, height: 10, alpha: true, meta: "Character · from How do auroras form?", prov: { text: "Your drawing · original", library: body.item, from_project: "auroras" } };
    server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, [render ? "lib3" : "lib1"]: copy } };
    return { ...payloadFor(server.doc), asset: render ? "lib3" : "lib1" };
  }
  if (method === "POST" && path === "/rig") {
    server.rev += 1;
    const parts = body.parts.map((aid, i) => ({ id: `p${i + 1}`, asset: aid, name: server.doc.assets[aid].name.replace(/\.png$/, ""), x: 50, y: 50, w: 100, px: 50, py: 50, parent: null }));
    const rig = { kind: "rig", file: "", name: body.name, width: 800, height: 600, alpha: true, meta: `Character rig · ${parts.length} parts`, parts, poses: {}, prov: { text: "Character rig · your drawing" } };
    server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, rig1: rig } };
    return { ...payloadFor(server.doc), asset: "rig1" };
  }
  if (method === "POST" && path === "/flip") {   // a flip-book: a picture asset that shows the pictures ticked in turn
    server.rev += 1;
    const first = server.doc.assets[body.pictures[0]];
    const flip = { kind: "image", file: "editor/media/flip1.png", name: body.name, width: first.width, height: first.height, alpha: true, pictures: body.pictures, rate: body.rate,
      meta: `Flip-book · ${body.pictures.length} pictures · ${body.rate}/s`, prov: { text: "Flip-book · your drawing" } };
    server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, flip1: flip } };
    return { ...payloadFor(server.doc), asset: "flip1" };
  }
  if (method === "POST" && path === "/touchup") {   // the brush's PNG: a new picture in the clip's place
    server.rev += 1; server.touch = body;
    const assets = { ...server.doc.assets, touch1: { kind: "image", file: "editor/media/touch1.png", name: "Rover drawing.png · touched up", width: 800, height: 600, alpha: true,
      meta: "Touched up · with the brush", prov: { text: "Your drawing · original · touched up", touched: "rover" } } };
    server.doc = { ...server.doc, rev: server.rev, assets, clips: server.doc.clips.map(c => c.id === "c1" ? { ...c, asset: "touch1" } : c) };
    return { ...payloadFor(server.doc), asset: "touch1" };
  }
  if (method === "POST" && path === "/media") { server.rev += 1; server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, new1: { kind: "image", file: "editor/media/new1.png", name: "new.png", width: 10, height: 10, alpha: false } } }; return { ...payloadFor(server.doc), asset: "new1" }; }
  if (method === "POST" && url === "/api/projects/x/estimate" && body.action === "editor_export") {   // free: what it takes is its time, by its size
    (server.exportAsks ||= []).push(body);
    const s = SIZES[body.layout].find(s => s.id === body.size);
    return { items: [], usd: 0, spent: 0.42, export: { size: s.id, label: s.label, width: s.width, height: s.height, fps: 30, frames: 600, todo: 600, seconds: 100,
      time: "about 2 minutes", measured: s.id === "1080p", drawn: { chart: 0, drawing: 0, character: 0 }, draw_seconds: 0, scaled: [],
      // (a larger size says its 3D scenes: none here, unless a test gives some)
      scenes3d: s.id === "1080p" ? null : { size: [s.width, s.height], shown: 0, rendered: 0, todo: [], frames: 0, seconds: 0, stale: [], time: "under a minute", problems: [] },
      ...(typeof server.exportEstimate === "function" ? server.exportEstimate(body, s) : server.exportEstimate || {}) } };
  }
  if (method === "POST" && url === "/api/projects/x/estimate") {
    (server.estimates ||= []).push(body);
    if (body.action === "editor_remove_bg") return { items: [{ service: "fal.ai", what: "remove the background of 1 picture", usd: 0.01 }], usd: 0.01, text: "x", spent: 0.42 };
    if (body.action === "editor_narrate") return { items: [{ service: "ElevenLabs", what: `narrate ${body.text.length} characters`, usd: 0.02, chars: body.text.length }], usd: 0.02, elevenlabs_chars: body.text.length, text: "x", spent: 0.42,
      ...(server.voices ? { voice: body.speaker ? { id: "minimax:Lively_Girl", name: "Lively Girl", from: "character", provider: "minimax", label: "Lively Girl (MiniMax)", character: server.doc.assets[body.speaker].name, narrator: false }
        : { id: "minimax:Calm_Woman", name: "Calm Woman", from: "kids", provider: "minimax", label: "Calm Woman (MiniMax)", character: "", narrator: false } } : {}) };
    if (body.action === "editor_align") return { items: [{ service: "ElevenLabs", what: "transcribe 0:30 of sound", usd: 0.01, chars: 0 }], usd: 0.01, elevenlabs_chars: 0, text: "x", spent: 0.42 };
    return { items: [{ service: "fal.ai", what: `${body.takes} AI images`, usd: 0.05 * body.takes }], usd: 0.05 * body.takes, text: "x", spent: 0.42 };
  }
  if (method === "POST" && url === "/api/projects/x/jobs") {
    server.jobN = (server.jobN || 0) + 1;
    server.job = { id: `job${server.jobN}`, action: body.action, status: "running", stage: { name: "Rendering the picture", step: 1, of: 2 }, request: body };
    if (body.action === "editor_export" && body.scenes3d) { server.job.stops = true; server.job.stage = { name: "Rendering the 3D scenes", step: 150, of: 600 }; }   // (the 3D scenes first: a render, with its Stop)
    if (server.allJobs) server.allJobs[server.job.id] = server.job;
    if (body.action === "editor_publish") {   // the record beside the export: uploaded, or unknown when the answer never comes
      const unknown = server.publishOutcome === "unknown", broke = server.publishOutcome === "interrupted";   // (TASK-144) "interrupted": it broke off and can be gone on with
      server.job.fail = unknown || broke;
      if (broke || body.resume) server.job.stage = { name: "Uploading to YouTube", step: 39, of: 100, detail: "524 KB of 1.3 MB, about 1 minute left", percent: true };   // an upload says how far it is
      const was = server.publish || {};
      server.publish = unknown ? { status: "unknown", error: "YouTube's answer did not come back (ConnectionError: reset)", format: "YouTube Short" }
        : broke ? { status: "interrupted", title: body.title, privacy: body.privacy, publish_at: null, format: "YouTube Short", sent: 524288, finishing: false,
          error: "The upload stopped at 39% (524 KB of 1.3 MB sent): YouTube could not be reached (ConnectionError). Nothing is lost: upload again and it goes on from there.",
          begun: { sent: 524288, size: 1311720, started: "2026-12-23T10:00:00", restart: true, words: "524 KB of 1.3 MB" } }
        : body.resume ? { status: "uploaded", title: was.title, privacy: was.privacy, publish_at: null, video_id: "V2", url: "https://youtube.com/shorts/V2", channel: "Red Planet Shorts", format: "YouTube Short", resumed: "2026-12-23T10:20:00" }
        : { status: "uploaded", privacy: body.privacy, publish_at: body.publish_at || null, video_id: "V1", url: "https://youtube.com/shorts/V1", channel: body.channel, format: "YouTube Short" };
    }
    if (body.action === "editor_instagram") {   // the record beside the export: posted, or unknown when the answer never comes
      const unknown = server.reelOutcome === "unknown";
      server.job.fail = unknown;
      server.job.stage = { name: "Uploading the video", step: 40, of: 100 };
      server.instagram = unknown ? { status: "unknown", error: "Instagram's answer did not come back (ConnectionError: reset)", container: "C1" }
        : { status: "posted", media_id: "M1", url: "https://www.instagram.com/reel/ABC/", caption: body.caption, share_to_feed: body.share_to_feed, ai: body.ai, account: body.account };
    }
    if (body.action === "editor_generate" && body.kind === "character") {   // drawn on white, then cut out: both join the document
      server.rev += 1;
      const assets = { ...server.doc.assets };
      for (let i = 1; i <= body.takes; i++) {
        assets[`${server.job.id}-w${i}`] = { kind: "image", file: `ai/${server.job.id}_${i}.jpg`, name: `${body.name} · AI still`, width: 1920, height: 1080, alpha: false, meta: "AI still · Cartoon",
          prov: { text: "AI-generated · fal.ai · Cartoon style", ai: { job: server.job.id, style: body.style, prompt: body.prompt, character: body.name } } };
        assets[`${server.job.id}-c${i}`] = { kind: "image", file: `editor/media/${server.job.id}-c${i}.png`, name: i === 1 ? body.name : `${body.name} ${i}`, width: 420, height: 980, alpha: true,
          meta: "Character · made with AI · background removed", prov: { text: "Background removed · fal.ai", ai: { style: body.style, prompt: body.prompt, character: body.name },
            cutout: { job: server.job.id, from: `${server.job.id}-w${i}`, model: "fal-ai/birefnet" } } };
      }
      server.doc = { ...server.doc, rev: server.rev, assets };
    } else if (body.action === "editor_generate") {   // the takes join the document as assets named by the job
      server.rev += 1;
      const assets = { ...server.doc.assets };
      for (let i = 1; i <= body.takes; i++) {
        assets[`${server.job.id}-t${i}`] = body.kind === "still"
          ? { kind: "image", file: `ai/${server.job.id}_${i}.jpg`, name: body.prompt.slice(0, 60), width: 1920, height: 1080, alpha: false, meta: "AI still · Cartoon",
            prov: { text: "AI-generated · fal.ai · Cartoon style", ai: { job: server.job.id, style: body.style, prompt: body.prompt, model: "fal-ai/flux-2-pro" } } }
          : { kind: "video", file: `ai/${server.job.id}_${i}.mp4`, name: "Rover drawing.png · animated", width: 1280, height: 720, alpha: false, frames: 150, meta: "AI clip · from Rover drawing.png",
            prov: { text: "AI-animated · fal.ai · from Rover drawing.png", ai: { job: server.job.id, from: body.source } } };
      }
      server.doc = { ...server.doc, rev: server.rev, assets };
    }
    if (body.action === "editor_narrate") {   // the narration joins the document with its word timings, marked with the job
      server.rev += 1;
      const id = `${server.job.id}-nar`;
      server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, [id]: { kind: "audio", file: `editor/media/${id}.mp3`, name: `Narration · ${body.name || body.text.slice(0, 40)}`,
        frames: 90, align: `editor/media/${id}.align.json`, meta: "Narration · 0:03 · ElevenLabs", ...(body.speaker ? { speaker: body.speaker } : {}),
        prov: { provider: "ElevenLabs", text: "ElevenLabs narration · AI voice", ai: { job: server.job.id, text: body.text } } } } };
      if (body.speaker && !server.doc.assets[body.speaker].voice)   // the voice given to the speaker is kept as its own
        server.doc.assets = { ...server.doc.assets, [body.speaker]: { ...server.doc.assets[body.speaker], voice: { id: "minimax:Lively_Girl", name: "Lively Girl" } } };
    }
    if (body.action === "editor_align") {   // the sound gets its timings file; the words become captions under the clip
      server.rev += 1;
      const a = { ...server.doc.assets[body.source], align: `editor/media/${body.source}.align.json`, meta: `${server.doc.assets[body.source].meta} · word timings`,
        prov: { ...(server.doc.assets[body.source].prov || {}), timings: { job: server.job.id, text: "Calm music has no words." } } };
      const clip = server.doc.clips.find(c => c.asset === body.source && c.track === "nar");
      const caps = body.captions && clip ? [{ id: `${server.job.id}-k1`, track: "cap", text: "Calm music has no words.", start: clip.start, len: 60, link: clip.id }] : [];
      server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, [body.source]: a }, clips: [...server.doc.clips, ...caps] };
    }
    if (body.action === "editor_remove_bg") {   // the cut-out joins the document and the clip shows it
      server.rev += 1;
      const id = `${server.job.id}-cut`, src = server.doc.assets[body.source];
      const assets = { ...server.doc.assets, [id]: { kind: "image", file: `editor/media/${id}.png`, name: `${src.name} · cut out`, width: src.width, height: src.height, alpha: true,
        meta: "Transparent PNG · background removed", prov: { text: `Background removed · fal.ai · from ${src.name}`, cutout: { job: server.job.id, from: body.source, model: "fal-ai/birefnet" } } } };
      server.doc = { ...server.doc, rev: server.rev, assets, clips: server.doc.clips.map(c => c.id === body.clip && c.asset === body.source ? { ...c, asset: id } : c) };
    }
    return server.job;
  }
  if (server.jobsApi && url.startsWith("/api/jobs/")) return server.jobsApi(method, url);   // (a test that follows several jobs answers for them itself)
  if (method === "GET" && url.startsWith("/api/jobs/")) { server.job.polls = (server.job.polls || 0) + 1; if (server.job.polls >= 2) server.job.status = server.job.fail ? "failed" : "done"; return server.job; }
  if (method === "GET" && path === "/exports") return [{ id: "r9-9x16-1", name: "Export r9", status: "done", layout: server.job.request.layout, size: server.job.request.size,
    codec: server.job.request.codec || "h264",   // (a record says its codec; a request names it only when it is not H.264)
    ...(s => ({ width: s.width, height: s.height }))((SIZES[server.job.request.layout] || []).find(s => s.id === server.job.request.size) || {}), frames: 600, seconds: 20, captions: server.job.request.captions, video_url: "/files/x/editor/exports/r9/video.mp4", srt_url: "/files/x/editor/exports/r9/captions.srt", post_text: "Why is Mars red?\n\n#mars" }];
  throw new Error(`unexpected ${method} ${url}`);
};
globalThis.fetch = async (url, opts) => {
  server.puts += 1;
  const sent = JSON.parse(opts.body);
  if (server.stale) return { status: 409, ok: false, json: async () => ({ error: "changed elsewhere", stale: true, current: payloadFor({ ...server.doc, rev: server.rev }) }) };
  assert.equal(sent.rev, server.rev, "a save carries the revision it started from");
  server.rev += 1;
  server.doc = { ...sent.doc, rev: server.rev, saved: "2026-12-02T12:00:00" };
  return { status: 200, ok: true, json: async () => payloadFor(server.doc) };
};

const { mountEditor, timecode, laneLayout, assetHue, assetColor, simplifyPath, pathKeyframes, partsCarried } = await import("../editor.js");
const toasts = [];
const ctx = { slug: "x", api, h, toast: m => toasts.push(m), status: {}, project: { title: "Why is Mars red?", topic: "Why is Mars red?", slug: "x" } };
const settle = () => new Promise(r => setTimeout(r, 5));

test("timecode", () => { assert.equal(timecode(0), "00:00:00"); assert.equal(timecode(61 * 30 + 7), "01:01:07"); });

test("timeline updates preserve scroll, Fit uses the available width, and chat owns its keyboard shortcuts", async () => {
  const root = new El("div");
  const doc = { rev: 1, canvas: "16:9", clips, assets };
  const ed = mountEditor(root, { ...ctx, api: async (method, url, ...args) =>
    method === "GET" && url === "/api/projects/x/editor" ? payloadFor(doc) : api(method, url, ...args) });
  try {
    await settle();
    const scroll = () => root.querySelector(".ed-scroll");
    scroll().scrollLeft = 235;
    root.querySelector(".ed-tracks").scrollTop = 45;
    ed.update(["timeline"]);
    assert.equal(scroll().scrollLeft, 235);
    assert.equal(root.querySelector(".ed-tracks").scrollTop, 45);
    scroll().clientWidth = 680;
    ed.fitTimeline();
    assert.equal(scroll().scrollLeft, 0);
    const pixels = parseFloat(root.querySelector(".ed-inner").attrs.style.slice("width:".length));
    assert.ok(pixels <= 680.001);
    ed.sel = ed.doc.clips[0].id;
    const start = ed.doc.clips.length;
    ed.keydown({ key: "Delete", target: { tagName: "BUTTON", closest: selector => selector.includes("#assistant") },
      preventDefault: () => assert.fail("the editor should leave chat keys alone") });
    assert.equal(ed.doc.clips.length, start);
  } finally { await ed.unmount(); }
});

test("the start screen imports the scenes, and every part of the editor renders with each kind of clip", async () => {
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  assert.ok(root.querySelector(".ed-start"), "the Start screen shows when there is no edit");
  assert.equal(ed.startMode, "scenes");
  ed.startCanvas = "9:16";
  await ed.openEditor();
  assert.ok(server.calls.some(c => c[0] === "POST" && c[1] === "/import" && c[2].canvas === "9:16"));
  for (const part of ["bar", "bin", "preview", "inspector", "timeline"]) assert.ok(root.querySelector(`#ed-${part}`).children.length, part);
  assert.equal(root.querySelectorAll(".ed-clip").length, 8);
  assert.equal(root.querySelectorAll(".ed-hit").length, 1, "the title's overlay at frame 0 (the character starts at 30)");
  ed.frame = 40; ed.update(["preview"]);
  assert.equal(root.querySelectorAll(".ed-hit").length, 2, "the character's and the title's overlays at frame 40");
  const paint = root.querySelector("canvas.ed-paint");
  assert.deepEqual([paint.width, paint.height], [1080, 1920]);
  const drawnText = paint.drawn.filter(c => c[0] === "fillText").map(c => c[1]);
  assert.ok(drawnText.includes("Why is Mars red?") && drawnText.includes("Mars looks red from Earth."), "the title and the linked caption are painted");
  ed.frame = 305; ed.update(["preview"]);   // inside b2's transition from b1: painted through the offscreen mix
  assert.ok(root.querySelector("canvas.ed-paint").drawn.some(c => c[0] === "drawImage"), "the transition mixes two offscreen pictures");
  assert.ok(root.querySelector(".ed-media").children.some(el => el.tagName === "VIDEO"), "the clip of b2 gets a hidden video element");
  ed.frame = 0; ed.update(["preview"]);
  assert.ok(root.querySelector("#ed-bar").textContent.includes("Autosaved · revision 1"));
  // Each kind of clip in the Inspector
  for (const id of ["b1", "b2", "c1", "t1", "n1", "k1", "k2", "m1"]) {
    ed.sel = id; ed.update(["inspector"]);
    assert.ok(root.querySelector("#ed-inspector").textContent.includes("Starts"), id);
  }
  ed.sel = "b2"; ed.update(["inspector"]);
  assert.ok(root.querySelector("#ed-inspector").textContent.includes("Transition in"));
  ed.binTab = "library"; ed.update(["bin"]);
  assert.ok(root.querySelector("#ed-bin").textContent.includes("Aurora") && root.querySelector("#ed-bin").textContent.includes("Character · from How do auroras form?"), "the Library tab lists the shared library's items");
  ed.binTab = "media"; ed.update(["bin"]);
  await settle();
  assert.ok(Array.isArray(ed.waves.n1), "waveforms are fetched for sound clips");
  ed.update(["timeline"]);
  ed.frame = 350; ed.update();
  assert.equal(root.querySelectorAll(".ed-hit").length, 0, "no character or title at frame 350");
  assert.ok(!root.querySelector("canvas.ed-paint").drawn.some(c => c[0] === "fillText"), "no caption painted: the unlinked one starts at 400");
  await ed.unmount();
});

test("edits, keyframes, presets, split, delete, undo and redo, keys, and autosave", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  assert.ok(root.querySelector("#ed-bar"), "an existing edit opens straight into the editor");
  // Pose and keyframes
  ed.sel = "c1"; ed.frame = 60; ed.update();
  ed.setPose("c1", "x", 30);
  assert.equal(ed.clip("c1").x, 30, "no keyframes: the clip's own pose changes");
  ed.addKeyframe("c1");
  assert.deepEqual(ed.clip("c1").kfs.map(k => k.f), [30]);
  ed.frame = 100; ed.setPose("c1", "scale", 150);
  assert.deepEqual(ed.clip("c1").kfs.map(k => [k.f, k.scale]), [[30, 100], [70, 150]], "with keyframes a change writes one at the playhead");
  ed.applyPreset("c1", "bounce");
  assert.equal(ed.clip("c1").kfs.length, 6);
  assert.equal(ed.clip("c1").preset, "bounce");
  ed.clearKeyframes("c1");
  assert.deepEqual(ed.clip("c1").kfs, []);
  ed.setField("c1", "tint", true);
  ed.setTransition("b2", "wipeleft", 10);
  assert.deepEqual(ed.clip("b2").transition, { effect: "wipeleft", frames: 10 });
  ed.setTransition("b2", "", 10);
  assert.equal(ed.clip("b2").transition, undefined);
  ed.setText("t1", "Hello");
  assert.equal(ed.clip("t1").text, "Hello");
  ed.setField("n1", "vol", 50, true);
  assert.equal(ed.clip("n1").vol, 50);
  // Split the narration at frame 100: the second half keeps its offset, the caption after the cut is unlinked
  ed.sel = "n1"; ed.frame = 100; ed.split();
  const halves = ed.doc.clips.filter(c => c.track === "nar");
  assert.equal(halves.length, 2);
  assert.deepEqual([halves[0].len, halves[1].start, halves[1].len, halves[1].in], [94, 100, 170, 94]);
  assert.equal(ed.clip("k1").link, "n1", "a caption before the cut stays linked");
  // Delete the first half: its caption goes too
  ed.sel = "n1"; ed.del();
  assert.ok(!ed.clip("n1") && !ed.clip("k1"));
  const before = ed.doc.clips.length;
  ed.undo();
  assert.equal(ed.doc.clips.length, before + 2);
  ed.redo();
  assert.equal(ed.doc.clips.length, before);
  // Add from the bin, at the playhead on the natural track
  const item = ed.binItems().find(it => it.aid === "rover");
  ed.frame = 500; ed.addItem(item);
  const added = ed.clip(ed.sel);
  assert.equal(added.track, "char");
  assert.deepEqual([added.start, added.len, added.y], [500, 90, 66]);
  ed.addItem(ed.binItems().find(it => it.title));
  assert.equal(ed.clip(ed.sel).track, "title");
  // Keys
  const key = (k, extra = {}) => ed.keydown({ key: k, target: { tagName: "DIV" }, preventDefault() {}, ...extra });
  key("ArrowRight", { shiftKey: true });
  assert.equal(ed.frame, 530);
  key("ArrowLeft");
  assert.equal(ed.frame, 529);
  key("z", { ctrlKey: true });
  assert.ok(!ed.clip("t2") || ed.doc.clips.every(c => c.track !== "title" || c.id === "t1"), "Ctrl+Z undid the title");
  key("z", { ctrlKey: true, shiftKey: true });
  key(" ");
  assert.equal(ed.playing, true);
  await settle();   // without Web Audio in Node, the clock is performance.now and the frames still advance
  await new Promise(r => setTimeout(r, 80));
  assert.ok(ed.frame > 529, "playback advanced the frame");
  key(" ");
  assert.equal(ed.playing, false);
  ed.setField("t1", "tint", false);   // an edit while playing stops it; here it is already stopped
  assert.equal(ed.playing, false);
  // Autosave: one save carries the latest edit, the reply adopts the server's copy
  assert.equal(ed.dirty, true);
  const puts = server.puts;
  await ed.save("autosave");
  assert.equal(server.puts, puts + 1);
  assert.equal(ed.dirty, false);
  assert.equal(ed.rev, server.rev);
  assert.ok(root.querySelector("#ed-bar").textContent.includes(`revision ${server.rev}`));
  // A reply for an older edit keeps the newer one dirty
  const p = ed.save("leave");
  ed.setField("t1", "shadow", true);
  await p;
  assert.equal(ed.dirty, true, "the edit made while saving still waits");
  await ed.save("autosave");
  assert.equal(ed.dirty, false);
  // A stale save: the bar offers Reload and Overwrite; reloading adopts the live document
  server.stale = true;
  ed.setField("t1", "shadow", false);
  await ed.save("autosave");
  assert.ok(ed.conflict && root.querySelector("#ed-bar").textContent.includes("Changed elsewhere"));
  server.stale = false;
  await ed.resolveConflict(false);
  assert.equal(ed.conflict, null);
  assert.equal(ed.clip("t1").shadow, true, "the live document (with the shadow) is back");
  // Revisions
  await ed.openRevisions();
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Revision"));
  ed.modal = null; ed.update(["modal"]);
  // Dragging a clip on the timeline and a layer on the canvas (the mouse goes 100 px right)
  let move, up;
  globalThis.addEventListener = (t, fn) => { if (t === "mousemove") move = fn; if (t === "mouseup") up = fn; };
  const clipEl = root.querySelectorAll(".ed-clip").find(el => el._cls.has("bg"));   // b1, the first background clip
  clipEl.fire("mousedown");
  move({ clientX: 100, clientY: 0 }); up();
  assert.equal(ed.clip("b1").start, Math.round(100 / ed.ppf()));
  assert.equal(ed.clip("b1").start, ed.doc.clips.find(c => c.id === "b1").start);
  ed.frame = 40; ed.update();   // (the character starts at frame 30)
  const layer = root.querySelectorAll(".ed-hit").find(el => el.attrs.title === "Rover drawing.png");
  layer.fire("mousedown");
  move({ clientX: 100, clientY: 0 }); up();
  assert.equal(ed.clip("c1").x, 40, "10 % of the canvas width to the right");
  ed.undo(); ed.undo();
  assert.equal(ed.clip("b1").start, 0);
  // The Export dialog: the whole timeline at the canvas's layout, the job polled to its end, the result shown
  const lastExport = () => root.querySelector("#ed-bar").querySelectorAll("button").find(b => b.textContent === "Last export");
  assert.ok(!lastExport(), "an edit never exported has no Last export in its bar");
  ed.sel = "t1";
  ed.openExport();
  const m = ed.modal;
  assert.equal(m.kind, "export");
  assert.equal(m.range, "clip", "a selected clip offers its range");
  assert.ok(root.querySelector("#ed-modal").textContent.includes(`Render revision ${ed.rev}`));
  assert.equal(ed.exportSummary(m), "1080×1920 MP4 · 30 fps · 00:02:15 · captions burned in", "the selected title's 75 frames");
  m.range = "all"; m.captions = false;
  assert.equal(ed.exportSummary(m), `1080×1920 MP4 · 30 fps · ${timecode(ed.length())} · captions off`);
  await ed.runExport();
  assert.equal(server.job.request.range, "all");
  assert.equal(server.job.request.captions, false);
  assert.equal(server.job.request.layout, "9:16");
  assert.equal(m.phase, "done");
  assert.equal(m.result.name, "Export r9");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Export r9 is ready"));
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Later edits do not change this file"));
  assert.equal(ed.busy, null, "the bar's job label is cleared");
  assert.ok(lastExport(), "the bar offers the export from now on");
  // Save as reusable clip: the export goes to the library by id; the button then reads Saved to library
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Save as reusable clip"));
  await ed.saveRender(m);
  assert.deepEqual([server.saved.project, server.saved.export], ["x", "r9-9x16-1"], "the finished export is saved to the library by id");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Saved to library"));
  assert.ok(!root.querySelector("#ed-modal").textContent.includes("Save as reusable clip"));
  assert.ok(ed.library.some(it => it.id === "lib-3" && it.kind === "render"), "the library in the reply is adopted");
  // Publish to YouTube: the screen with the export's facts and credits, the channel and the defaults; Public waits
  // for the confirmation; the job runs and the done state names the channel; an unsettled upload is reconciled
  await ed.openPublish(m.result);
  assert.equal(ed.screen, "publish");
  let text = root.textContent;
  for (const s of ["Why is Mars red? · Publish", "Publish to YouTube", "Export r9 · 1080×1920 MP4", "YouTube Short", "Red Planet Shorts", "Connected",
    "Credits and provenance for media in this export", "Rover drawing.png", "export r9"]) assert.ok(text.includes(s), `the Publish screen says ${s}`);
  assert.equal(ed.pub.title, "Why is Mars red?");
  assert.ok(ed.pub.description.includes("Credits:"));
  const primary = () => root.querySelectorAll(".primary").find(b => b.textContent.startsWith("Upload as") || b.textContent.startsWith("Schedule"));
  const off = () => primary().hasAttribute("disabled");
  assert.equal(primary().textContent, "Upload as private");
  assert.ok(!off(), "private needs no confirmation");
  ed.pub.vis = "public"; ed.render();
  assert.ok(root.textContent.includes("I confirm this video will be visible to everyone as soon as it uploads."));
  assert.equal(primary().textContent, "Upload as public");
  assert.ok(off(), "Public waits for the confirmation");
  ed.pub.confirmed = true; ed.render();
  assert.ok(!off());
  ed.pub.vis = "scheduled"; ed.render();
  assert.ok(root.textContent.includes("I confirm this video will go public at the scheduled time."));
  assert.equal(primary().textContent, "Schedule the upload");
  assert.ok(off(), "Scheduled waits for the confirmation and the time");
  ed.pub.vis = "public"; ed.pub.confirmed = true; ed.pub.title = "Mars, explained"; ed.render();
  await ed.runPublish();
  const sent = server.job.request;
  assert.deepEqual([sent.action, sent.export, sent.title, sent.privacy, sent.confirm, sent.synthetic, sent.channel, sent.publish_at],
    ["editor_publish", "r9-9x16-1", "Mars, explained", "public", true, false, "Red Planet Shorts", undefined]);
  assert.equal(ed.pub.phase, "done");
  text = root.textContent;
  assert.ok(text.includes("Uploaded as public") && text.includes("Export r9 is on Red Planet Shorts") && text.includes("https://youtube.com/shorts/V1"), "the done state");
  assert.equal(ed.busy, null, "the bar's job label is cleared");
  // The answer never came: the screen asks for a look at YouTube Studio, and the link settles it
  server.publish = null; server.publishOutcome = "unknown";
  ed.closePublish();
  assert.equal(ed.screen, "editor");
  assert.ok(root.querySelector("#ed-bar"), "the editor is back");
  await ed.openPublish(m.result);
  assert.equal(ed.pub.phase, "form");
  await ed.runPublish();
  assert.equal(ed.pub.phase, "unknown");
  assert.ok(root.textContent.includes("The upload's answer never came"));
  ed.pub.link = "https://youtu.be/ZZ";
  await ed.resolvePublish(ed.pub.link);
  assert.equal(ed.pub.phase, "done");
  assert.equal(ed.pub.export.publish.video_id, "ZZ");
  server.publishOutcome = null;
  ed.closePublish();
  server.job = null;
  ed.modal = null; ed.update(["modal"]);
  ed.openExport();
  server.jobFail = true;
  const failing = ed.modal;
  const origApi = ctx.api;
  ctx.api = async (method, url, body, isForm) => { const r = await origApi(method, url, body, isForm); if (method === "POST" && url.endsWith("/jobs")) r.fail = true; return r; };
  await ed.runExport();
  ctx.api = origApi;
  assert.equal(failing.phase, "form");
  assert.ok(failing.error && failing.error.includes("failed"));
  ed.modal = null; ed.update(["modal"]);
  // The library: Save to library on a character opens the dialog; saving marks the clip; an item adds as this
  // video's own copy at the playhead; removing an item makes the clip saveable again
  ed.sel = "c1"; ed.update(["inspector"]);
  assert.ok(root.querySelector("#ed-inspector").textContent.includes("Save to library"));
  ed.openSaveCharacter(ed.clip("c1"));
  assert.equal(ed.modal.kind, "save");
  assert.equal(ed.modal.name, "Rover drawing", "the suggested name drops the file's extension");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Save character to library"));
  ed.modal.name = "  ";
  await ed.saveCharacter();
  assert.ok(ed.modal && ed.modal.error, "an empty name is refused");
  ed.modal.name = "Rover";
  await ed.saveCharacter();
  assert.deepEqual([server.saved.project, server.saved.asset, server.saved.clip, server.saved.name], ["x", "rover", "c1", "Rover"]);
  assert.equal(ed.modal, null);
  assert.equal(ed.clip("c1").saved, "lib-2");
  assert.equal(ed.rev, server.rev, "the reply's document (a new revision) is adopted");
  assert.ok(root.querySelector("#ed-inspector").textContent.includes("Saved in library"));
  ed.binTab = "library"; ed.update(["bin"]);
  assert.equal(root.querySelector("#ed-bin").querySelectorAll(".ed-item").length, 3, "the saved character joins the Library tab (with Aurora and the saved render)");
  ed.frame = 10;
  await ed.addLibraryItem(ed.library.find(it => it.id === "lib-1"));
  assert.equal(ed.doc.assets.lib1.meta, "Character · from How do auroras form?");
  assert.deepEqual([ed.clip(ed.sel).track, ed.clip(ed.sel).start, ed.clip(ed.sel).asset], ["char", 10, "lib1"]);
  assert.ok(ed.isSaved(ed.clip(ed.sel)), "a copy of a library item counts as saved");
  // A rendered clip from the library: one asset, two clips (its picture on Background, its sound on Sound effects)
  assert.ok(root.querySelector("#ed-bin").textContent.includes("Rendered clip · 0:20 · from Why is Mars red?"), "the Library tab lists the saved render with its length");
  ed.frame = 20;
  await ed.addLibraryItem(ed.library.find(it => it.id === "lib-3"));
  const picture = ed.clip(ed.sel), sound = ed.doc.clips.find(c => c.track === "sfx" && c.asset === "lib3");
  assert.deepEqual([picture.track, picture.start, picture.len, picture.asset], ["bg", 20, 600, "lib3"]);
  assert.deepEqual([sound.start, sound.len, sound.vol], [20, 600, 80], "the render's sound goes on Sound effects alongside its picture");
  await ed.removeLibraryItem(ed.library.find(it => it.id === "lib-2"));
  assert.equal(ed.library.length, 2);
  ed.sel = "c1"; ed.update(["inspector"]);
  assert.ok(root.querySelector("#ed-inspector").textContent.includes("Save to library"), "its library entry is gone, so the clip can be saved again");
  ed.binTab = "media"; ed.update(["bin"]);
  // Generate with AI: the estimate in the dialog, the style kept on the video, the request, the takes ticked and
  // inserted one after another at the playhead
  ed.frame = 10; ed.sel = null;
  ed.openGenerate();
  await settle();
  let g = ed.modal;
  assert.equal(g.kind, "gen");
  assert.equal(g.style, "cartoon");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Confirm $0.15 and generate"), "the estimate for 3 stills");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Spent in this project: $0.42"));
  g.takes = 2;
  await ed.estimateGen();
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Confirm $0.10 and generate"));
  ed.setStyle("anime");
  assert.equal(ed.doc.style.preset, "anime", "the style is the video's");
  g.prompt = "A wide Martian plain at dusk";
  await ed.runGenerate();
  assert.deepEqual([server.job.request.kind, server.job.request.style, server.job.request.takes, server.job.request.prompt, server.job.request.source],
    ["still", "anime", 2, "A wide Martian plain at dusk", null]);
  assert.equal(g.phase, "done");
  assert.equal(g.takeIds.length, 2);
  assert.equal(root.querySelector("#ed-modal").querySelectorAll(".ed-take").length, 2);
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Select a take to insert"));
  g.picked[g.takeIds[0]] = true; g.picked[g.takeIds[1]] = true; ed.update(["modal"]);
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Insert 2 at playhead"));
  const beforeGen = ed.doc.clips.length;
  ed.insertTakes();
  assert.deepEqual(ed.doc.clips.slice(beforeGen).map(c => [c.track, c.start, c.len]), [["bg", 10, 90], ["bg", 100, 90]], "one after another at the playhead on Background");
  assert.equal(ed.modal, null);
  assert.ok(ed.binItems().some(it => it.aid === g.takeIds[0]), "every take is in Project media");
  assert.equal(ed.busy, null);
  // Animate a layer: the request carries the picture, the takes are clips
  ed.openGenerate("rover");
  await settle();
  g = ed.modal;
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Animate Rover drawing.png"));
  assert.equal(server.estimates.at(-1).kind, "animate");
  g.prompt = "Waves roll in";
  await ed.runGenerate();
  assert.deepEqual([server.job.request.kind, server.job.request.source, server.job.request.takes], ["animate", "rover", 3]);
  assert.equal(g.phase, "done");
  assert.equal(ed.doc.assets[g.takeIds[0]].kind, "video");
  ed.modal = null; ed.update(["modal"]);
  // A character from its description (TASK-092): named, one take by default, kept in the library unless unticked;
  // its takes are the cut-outs (not the pictures on white), and the one ticked goes on Characters
  ed.frame = 30; ed.sel = null;
  ed.openGenerate();
  await settle();
  g = ed.modal;
  g.output = "character"; g.takes = 1; ed.update(["modal"]);
  await ed.estimateGen();
  assert.deepEqual(server.estimates.at(-1), { action: "editor_generate", kind: "character", takes: 1 });
  text = root.querySelector("#ed-modal").textContent;
  assert.ok(text.includes("What it looks like") && text.includes("Keep it in the library for the next videos") && text.includes("1 character · transparent PNG, cut out"), text);
  assert.ok(text.includes("then cut out of it"), "the dialog says how it is made");
  g.prompt = "A cheerful boy with curly brown hair";
  await ed.runGenerate();
  assert.equal(g.error, "Name the character", "a character needs its name first");
  assert.equal(server.job.request.kind, "animate", "nothing was asked");
  g.name = "  Leo "; g.library = false;
  await ed.runGenerate();
  assert.deepEqual(server.job.request, { action: "editor_generate", kind: "character", style: "anime", prompt: "A cheerful boy with curly brown hair", takes: 1, source: null, name: "Leo", library: false });
  assert.equal(g.phase, "done");
  assert.deepEqual(g.takeIds.map(id => ed.doc.assets[id].name), ["Leo"], "the take is the cut-out, not the picture on white");
  text = root.querySelector("#ed-modal").textContent;
  assert.ok(text.includes("Tick the take to put on Characters") && text.includes("Leo") && !text.includes("and the library"), text);
  g.picked[g.takeIds[0]] = true; ed.update(["modal"]);
  ed.insertTakes();
  const leo = ed.clip(ed.sel);
  assert.deepEqual([leo.track, leo.start, leo.asset], ["char", 30, g.takeIds[0]], "a transparent character goes on Characters at the playhead");
  await ed.unmount();
  assert.equal(server.doc.rev, ed.rev, "leaving flushed the last save");
});

test("the dialogs say what a job still needs set up and hold their button", async () => {
  server.rev = 0; server.doc = null; server.calls = [];
  server.setup = { export: [], generate: ["Add your fal.ai key (FAL_KEY) to .env and switch AI visuals on in Settings (AI_VISUALS)."], publish: [] };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  ed.openGenerate();
  await settle();
  const modal = () => root.querySelector("#ed-modal"), button = start => root.querySelectorAll(".primary").find(b => b.textContent.startsWith(start));
  assert.ok(modal().textContent.includes("FAL_KEY"), "the Generate dialog carries the setup problem");
  assert.ok(button("Confirm").hasAttribute("disabled"), "and holds its button");
  ed.modal = null; ed.update(["modal"]);
  ed.openRemoveBg(ed.doc.clips.find(c => c.id === "b1"));
  await settle();
  assert.ok(modal().textContent.includes("FAL_KEY"), "the Remove background dialog carries it too");
  assert.ok(button("Confirm").hasAttribute("disabled"));
  ed.modal = null; ed.update(["modal"]);
  ed.openExport();
  assert.ok(!modal().textContent.includes("FAL_KEY"), "exporting needs nothing more");
  assert.ok(!button("Render revision").hasAttribute("disabled"));
  server.setup = null;
});

test("the Export dialog offers a 16:9 edit its sizes, says what the chosen one takes, asks for it and opens on it again", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.job = null; server.exportAsks = []; server.exportSize = null; server.exportFacts = null;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "16:9";
  await ed.openEditor();
  assert.deepEqual(ed.size(), [1920, 1080], "the canvas comes from the server's table of sizes");
  assert.ok(root.querySelector(".ed-canvas").attrs.style.includes("--ar:1.777778"), "the canvas on screen keeps its proportion by a number, not by two known sizes");
  const modal = () => root.querySelector("#ed-modal");
  const press = label => modal().querySelectorAll("button").find(b => b.textContent === label).click();
  ed.openExport();
  await settle();
  const m = ed.modal;
  assert.equal(m.size, "1080p", "an edit never exported opens on 1080p");
  for (const s of ["Size", "1080p", "1440p", "4K"]) assert.ok(modal().textContent.includes(s), `the dialog offers ${s}`);
  assert.equal(ed.exportSummary(m).split(" · ")[0], "1920×1080 MP4");
  assert.ok(modal().textContent.includes("Takes about 2 minutes on this computer."), "the time is said before the export starts");
  assert.ok(!modal().textContent.includes("rough guess") && !modal().textContent.includes("scaled up"));
  press("1440p");
  assert.ok(modal().textContent.includes("Working out how long it takes") && !modal().textContent.includes("Takes about 2 minutes"),
    "while the answer is on its way the dialog says so, and does not show the time of the form before");
  await settle();
  assert.equal(m.size, "1440p");
  assert.equal(ed.exportSummary(m).split(" · ")[0], "2560×1440 MP4");
  assert.ok(modal().textContent.includes("Drawn at this size: titles and captions."), "a larger size says what is drawn at it");
  assert.ok(!modal().querySelector(".ed-export-3d") && !modal().querySelector(".ed-export-scaled"), "an edit without 3D scenes is offered no render, and nothing of it is scaled up");
  assert.ok(modal().textContent.includes("A rough guess: no export at this size was timed here yet."));
  assert.deepEqual(server.exportAsks.at(-1), { action: "editor_export", layout: "16:9", size: "1440p", range: "all", captions: true });
  // The upright layout has one size: no choice is shown; back on 16:9 the size chosen there is still chosen
  press("9:16 vertical");
  await settle();
  assert.equal(m.size, "1080p");
  assert.ok(!modal().textContent.includes("1440p") && ed.exportSummary(m).startsWith("1080×1920 MP4"));
  press("16:9 landscape");
  await settle();
  assert.equal(m.size, "1440p");
  // What is kept from an earlier export is said, and a picture that is all kept
  server.exportEstimate = { frames: 600, todo: 150, time: "under a minute", measured: true };
  press("4K"); await settle();
  assert.ok(modal().textContent.includes(`Takes under a minute on this computer (${timecode(450)} of the picture is kept from an earlier export).`));
  server.exportEstimate = { frames: 600, todo: 0, time: "under a minute", measured: true };
  press("1440p"); await settle();
  assert.ok(modal().textContent.includes("The picture is kept from an earlier export at this size: only the sound is mixed again."));
  server.exportEstimate = null;
  await ed.runExport();
  assert.deepEqual([server.job.request.layout, server.job.request.size], ["16:9", "1440p"]);
  assert.equal(m.phase, "done");
  assert.ok(ed.exportSummary(m).startsWith("2560×1440 MP4"), "the finished export says its own pixels");
  // Coming back in the same visit the dialog opens on the size chosen; the list names a larger export's size
  ed.modal = null; ed.update(["modal"]);
  ed.openExport();
  await settle();
  assert.equal(ed.modal.size, "1440p");
  assert.ok(modal().textContent.includes(`Export r9 · ${timecode(600)} · 16:9 · 1440p`), "a finished export of a larger size says so in the list");
  // The Publish screen says the export's own pixels
  server.exportFacts = { layout: "16:9", size: "1440p", width: 2560, height: 1440 };
  await ed.openPublish(m.result);
  assert.ok(root.textContent.includes("Export r9 · 2560×1440 MP4"), "the Publish screen's Render fact is the export's own size");
  ed.closePublish();
  server.exportFacts = null;
  await ed.unmount();
  // A later visit: the server says which size this edit's last export of each layout was made at
  server.exportSize = { "16:9": "2160p" };
  const ed2 = mountEditor(new El("div"), ctx);
  await settle();
  ed2.openExport();
  assert.equal(ed2.modal.size, "2160p", "the choice is remembered with the edit");
  assert.equal(ed2.exportSummary(ed2.modal).split(" · ")[0], "3840×2160 MP4");
  server.exportSize = { "16:9": "8k" };   // (a size this app does not offer: the first one)
  ed2.setPayload(payloadFor(server.doc));
  assert.equal(ed2.exportSizeFor("16:9"), "1080p");
  server.exportSize = null; server.job = null;
  await ed2.unmount();
});

test("an export can be asked as H.265, and says what it is from then on", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.job = null; server.exportAsks = []; server.exportSize = null; server.exportFacts = null;
  server.exportEstimate = null; server.codecs = null; server.exportCodec = null;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "16:9";
  await ed.openEditor();
  const modal = () => root.querySelector("#ed-modal");
  const press = label => modal().querySelectorAll("button").find(b => b.textContent === label).click();
  ed.openExport();
  await settle();
  const m = ed.modal;
  assert.equal(m.codec, "h264", "an edit never exported opens on H.264");
  for (const s of ["Format", "H.264", "H.265"]) assert.ok(modal().textContent.includes(s), `the dialog offers ${s}`);
  assert.ok(!modal().textContent.includes("fewer players play it"), "H.264 needs no note");
  assert.equal(ed.exportSummary(m).split(" · ")[0], "1920×1080 MP4");
  assert.deepEqual(server.exportAsks.at(-1), { action: "editor_export", layout: "16:9", size: "1080p", range: "all", captions: true }, "an H.264 export is asked as always");
  press("H.265");
  assert.ok(modal().textContent.includes("Working out how long it takes"), "the time is asked again for the other format");
  await settle();
  assert.equal(m.codec, "hevc");
  assert.ok(modal().textContent.includes("A smaller file with the same picture; fewer players play it."), "what H.265 costs is said under it");
  assert.equal(ed.exportSummary(m).split(" · ")[0], "1920×1080 MP4 (H.265)");
  // A browser that cannot show H.265 says so here, before the export is made (asked of the browser itself)
  assert.ok(!modal().querySelector(".ed-export-noshow"), "a browser that shows it, or cannot be asked, says nothing");
  const shows = ed.canShow;
  ed.canShow = codec => codec !== "hevc";
  ed.update(["modal"]);
  assert.equal(modal().querySelector(".ed-export-noshow").textContent, "This browser does not show H.265: the export can be downloaded and published from here, but not watched here.");
  press("H.264");
  assert.ok(!modal().querySelector(".ed-export-noshow"), "H.264 is shown everywhere");
  press("H.265"); await settle();
  ed.canShow = shows;
  ed.update(["modal"]);
  assert.deepEqual(server.exportAsks.at(-1), { action: "editor_export", layout: "16:9", size: "1080p", range: "all", captions: true, codec: "hevc" });
  // Frames made before with other encoder settings are made again, and the dialog says why
  server.exportEstimate = { frames: 600, todo: 600, again: 600, time: "about 2 minutes", measured: true };
  press("1440p"); await settle();
  assert.ok(modal().textContent.includes("Takes about 2 minutes on this computer. The picture was made before at this size with other encoder settings (not as H.265), and is made again with these."));
  server.exportEstimate = { frames: 600, todo: 300, again: 150, time: "under a minute", measured: true };
  press("H.264"); await settle();
  assert.ok(modal().textContent.includes(`(${timecode(300)} of the picture is kept from an earlier export). ${timecode(150)} of the picture was made before at this size with other encoder settings, and is made again with these.`));
  server.exportEstimate = null;
  press("H.265"); await settle();
  server.exportFacts = { layout: "16:9", size: "1440p", width: 2560, height: 1440, codec: "hevc" };
  await ed.runExport();
  assert.deepEqual([server.job.request.size, server.job.request.codec], ["1440p", "hevc"]);
  assert.equal(m.phase, "done");
  assert.equal(ed.exportSummary(m).split(" · ")[0], "2560×1440 MP4 (H.265)", "the finished export says its own codec");
  // A browser that cannot show H.265 plays the sound alone (no picture size) or nothing: the dialog says the file is whole
  assert.ok(!modal().querySelector(".ed-export-unplayable"));
  modal().querySelector("video").fire("loadedmetadata", { target: { videoWidth: 1920 } });
  assert.ok(!modal().querySelector(".ed-export-unplayable"), "a browser that shows it says nothing");
  modal().querySelector("video").fire("loadedmetadata", { target: { videoWidth: 0 } });
  assert.ok(modal().querySelector(".ed-export-unplayable").textContent.includes("This browser does not show H.265 video. The file is whole"));
  modal().querySelector("video").fire("error");   // (said once: no second note)
  assert.equal(modal().querySelectorAll(".ed-export-unplayable").length, 1);
  // The list of finished exports and the Publish screen say it too
  ed.modal = null; ed.update(["modal"]);
  ed.openExport();
  await settle();
  assert.equal(ed.modal.codec, "hevc", "in the same visit the dialog opens on the format chosen");
  assert.ok(modal().textContent.includes(`Export r9 · ${timecode(600)} · 16:9 · 1440p · H.265`));
  await ed.openPublish(m.result);
  assert.ok(root.textContent.includes("Export r9 · 2560×1440 MP4 (H.265)"), "the Publish screen's Render fact names the codec");
  ed.closePublish();
  server.exportFacts = null;
  await ed.unmount();
  // A later visit: the server says which codec this edit's last export was asked as
  server.exportCodec = "hevc";
  const ed2 = mountEditor(new El("div"), ctx);
  await settle();
  ed2.openExport();
  assert.equal(ed2.modal.codec, "hevc", "the choice is remembered with the edit");
  // An FFmpeg that cannot make H.265: no choice is shown, and an export is H.264 whatever the last one was
  server.codecs = [CODECS[0]];
  ed2.setPayload(payloadFor(server.doc));
  assert.equal(ed2.exportCodec(), "h264");
  ed2.modal = null; ed2.openExport(); ed2.update(["modal"]);
  assert.equal(ed2.modal.codec, "h264");
  assert.deepEqual(ed2.exportAsked(ed2.modal), { layout: "16:9", size: "1080p", range: "all", captions: true });
  server.codecs = null; server.exportCodec = null; server.job = null;
  await ed2.unmount();
});

test("a larger export says what is drawn at its size and what is scaled up, and renders its 3D scenes at it first when asked, with a Stop", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.job = null; server.exportAsks = []; server.exportSize = null; server.exportFacts = null;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "16:9";
  await ed.openEditor();
  const modal = () => root.querySelector("#ed-modal"), text = () => modal().textContent;
  const press = label => modal().querySelectorAll("button").find(b => b.textContent === label).click();
  const second = () => new Promise(r => setTimeout(r, 1100));   // (the dialog asks after a job once a second)
  const scenes = { size: [2560, 1440], shown: 4, rendered: 1, frames: 600, seconds: 6300, time: "about 1 h 45 min", problems: [],
    todo: [{ id: "s1", name: "The park", frames: 300, of: 300, seconds: 3150 }, { id: "s2", name: "The street", frames: 300, of: 300, seconds: 3150 }],
    stale: [{ name: "The moon", why: "its camera was changed after it was rendered" }] };
  const photo = { id: "rover", name: "Rover drawing.png", kind: "picture", width: 800, height: 600, by: 3.2 }, dot = { id: "dot", name: "Dot", kind: "character", width: 400, height: 400, by: 2.3 };
  const flat = ["s1", "s2"].map((id, n) => ({ id, name: scenes.todo[n].name, kind: "3D scene", width: 1920, height: 1080, by: 1.33 }));
  const made = (asked, s) => s.id === "1080p" ? { scaled: [photo] }
    : { drawn: { chart: 2, drawing: 0, character: 1 }, scenes3d: scenes, scaled: asked.scenes3d ? [photo, dot] : [photo, dot, ...flat] };
  server.exportEstimate = made;
  ed.openExport();
  await settle();
  const m = ed.modal;
  assert.ok(text().includes("1 picture is smaller than this size needs and will be scaled up."), "what is scaled up is said at 1080p too");
  assert.ok(!text().includes("Drawn at this size") && !modal().querySelector(".ed-export-3d"));
  press("1440p");
  await settle();
  assert.ok(text().includes("Drawn at this size: titles and captions, 2 charts, 1 drawn character."));
  assert.ok(text().includes("Render the other 2 3D scenes at this size first (about 1 h 45 min)"), "the scenes not rendered at this size, and their time");
  assert.ok(text().includes("Without it, those scenes are scaled up from the size they were rendered at."));
  assert.ok(text().includes("1 3D scene is rendered at this size already."));
  assert.ok(text().includes("1 3D scene is out of date in the edit and scaled up (The moon: its camera was changed after it was rendered). Render it in the Editor first."));
  assert.ok(text().includes("1 picture, 2 3D scenes and 1 character are smaller than this size needs and will be scaled up."));
  assert.deepEqual(modal().querySelector(".ed-export-scaled").querySelectorAll("li").map(li => li.textContent), ["Rover drawing.png · picture · 800×600 · shown at 3.2× its size",
    "Dot · its parts are shown at up to 2.3× their size", "The park · 3D scene · 1920×1080 · shown at 1.33× its size", "The street · 3D scene · 1920×1080 · shown at 1.33× its size"]);
  assert.ok(text().includes("Takes about 2 minutes on this computer."));
  // The choice: the estimate is asked again with it, and the time of the scenes is said before the export's
  const box = () => modal().querySelector(".ed-export-3d").querySelector("input");
  assert.equal(box().checked, false, "it is the creator's choice: nothing is rendered unasked");
  box().checked = true; box().fire("change");
  await settle();
  assert.equal(m.scenes3d, true);
  assert.deepEqual(server.exportAsks.at(-1), { action: "editor_export", layout: "16:9", size: "1440p", range: "all", captions: true, scenes3d: true });
  assert.ok(text().includes("Rendering the 3D scenes takes about 1 h 45 min on this computer. Then the export: it takes about 2 minutes. A rough guess: no export at this size was timed here yet."));
  assert.ok(text().includes("They are kept, so a later export at this size renders nothing again. The export follows by itself."));
  assert.ok(text().includes("1 picture and 1 character are smaller than this size needs and will be scaled up."), "the scenes are no longer among what is scaled up");
  // Rendered at this size first: a job on the renders' queue. The editor stays free, the frames are counted, and it can be stopped
  server.allJobs = {};
  server.jobsApi = (method, url) => {
    const j = server.allJobs[url.split("/")[3].split("?")[0]];
    if (method === "POST") { j.status = "stopped"; j.error = "Stopped: Blender was ended, and what it had finished is kept"; }
    return j;
  };
  const stopped = ed.runExport();
  await second();
  assert.deepEqual(server.job.request, { action: "editor_export", layout: "16:9", size: "1440p", range: "all", captions: true, scenes3d: true });
  assert.equal(m.phase, "busy"); assert.equal(m.stops, true);
  assert.equal(ed.busy, null, "the editor is not held while the 3D scenes render");
  assert.ok(text().includes("Rendering the 3D scenes for the export · frame 150 of 600") && text().includes("The export follows by itself when they are rendered."));
  press("Stop");
  await stopped;
  assert.deepEqual(server.calls.filter(c => c[1].endsWith("/stop")).map(c => `${c[0]} ${c[1]}`), [`POST /api/jobs/${server.job.id}/stop`]);
  assert.equal(m.phase, "form");
  assert.ok(text().includes("Stopped. The frames rendered so far are kept, and rendering goes on from them the next time."));
  await settle();
  assert.ok(box().checked && text().includes("Render the other 2 3D scenes"), "back on the form, with what is left to render asked again");
  // Asked again, the render finishes and names the export it queued: the dialog follows that one to its end
  const finished = ed.runExport();
  await settle();
  const render = server.job;
  assert.equal(render.stops, true);
  server.allJobs.exp1 = { id: "exp1", action: "editor_export", status: "running", stage: { name: "Rendering the picture", step: 1, of: 4 } };
  render.status = "done"; render.then = "exp1";
  await second();
  assert.equal(m.job.id, "exp1"); assert.equal(m.stops, false);
  assert.equal(ed.busy, "Exporting…", "the export itself holds the editor, as always");
  assert.ok(text().includes("Rendering a snapshot of revision") && !modal().querySelectorAll("button").some(b => b.textContent === "Stop"));
  server.allJobs.exp1.status = "done";
  await finished;
  assert.equal(m.phase, "done"); assert.equal(ed.busy, null);
  assert.ok(ed.exportSummary(m).startsWith("2560×1440 MP4"));
  // Coming back while the scenes of another export render: the estimate names the render, and the dialog goes on with it
  ed.modal = null; ed.update(["modal"]);
  server.allJobs.r9 = { id: "r9", action: "editor_export", status: "running", stops: true, stage: { name: "Rendering the 3D scenes", step: 40, of: 600 } };
  server.exportEstimate = (asked, s) => ({ ...made(asked, s), rendering: "r9" });
  ed.openExport();
  await settle();
  assert.equal(ed.modal.phase, "busy"); assert.equal(ed.modal.stops, true); assert.equal(ed.modal.job.id, "r9");
  await second();
  assert.ok(text().includes("Rendering the 3D scenes for the export · frame 40 of 600"));
  server.exportEstimate = made;
  press("Stop");
  await second();
  assert.equal(ed.modal.phase, "form"); assert.equal(server.allJobs.r9.status, "stopped");
  // Blender is not set up: the choice is shown with why, and cannot be made
  await settle();
  ed.modal.scenes3d = true;
  scenes.problems = ["BLENDER_PATH points to nothing: correct it in Settings."];
  await ed.estimateExport();
  await settle();
  assert.equal(ed.modal.scenes3d, false);
  assert.ok(box().hasAttribute("disabled") && !box().checked && text().includes("BLENDER_PATH points to nothing"));
  assert.ok(!("scenes3d" in server.exportAsks.at(-1)), "the estimate is of the export alone");
  ed.modal = null; ed.update(["modal"]);
  server.exportEstimate = null; server.jobsApi = null; server.allJobs = null; server.job = null;
  await ed.unmount();
});

test("a character assembled from pictures: parts, a parent, poses set along the clip, and the paint", async () => {
  server.rev = 0; server.doc = null; server.calls = [];
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  ed.openRig();
  assert.equal(ed.modal.kind, "rig");
  assert.deepEqual(Object.keys(ed.modal.picked).filter(k => ed.modal.picked[k]), ["rover"], "the transparent pictures are ticked");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Assemble from 1 part"));
  ed.modal.picked.bg = true;
  ed.frame = 12;
  await ed.assembleRig();
  const id = ed.sel, c = ed.clip(id);
  assert.ok(c && c.track === "char" && c.asset === "rig1" && c.start === 12 && c.len === 90, "the rig is added at the playhead and selected");
  assert.deepEqual(ed.doc.assets.rig1.parts.map(p => p.id), ["p1", "p2"]);
  const insp = () => root.querySelector("#ed-inspector").textContent;
  assert.ok(insp().includes("Parts") && insp().includes("Poses") && insp().includes("Rover drawing"));
  ed.setPartParent("rig1", "p2", "p1");
  ed.movePart("rig1", "p2", -1);
  assert.deepEqual(ed.doc.assets.rig1.parts.map(p => [p.id, p.parent]), [["p2", "p1"], ["p1", null]]);
  assert.equal(ed.thumbUrl("rig1"), ed.urls.bg.file, "parts as wide: the thumbnail is the first");
  ed.doc.assets.rig1.parts[0].w = 40;   // the part at the back narrower (as a drawn character's leg)
  assert.equal(ed.thumbUrl("rig1"), ed.urls.rover.file, "a rig's thumbnail is its widest part, not the one at the back");
  ed.doc.assets.rig1.parts[0].w = 100;
  // Placing a part from the Inspector takes the parts that follow it along (p2 follows p1); unticked, it goes alone
  const kept = JSON.stringify(ed.doc.assets.rig1.parts), placed = () => Object.fromEntries(ed.doc.assets.rig1.parts.map(p => [p.id, [p.x, p.y, p.w]]));
  const was = placed();
  ed.rigUi.rig1.part = "p1";
  ed.update(["inspector"]);
  assert.ok(insp().includes("Take along the part that follows it"), "the part others follow says so");
  ed.placePart("rig1", "p1", "x", was.p1[0] + 10);
  ed.placePart("rig1", "p1", "y", was.p1[1] - 5);
  assert.deepEqual(placed(), { p2: [was.p2[0] + 10, was.p2[1] - 5, was.p2[2]], p1: [was.p1[0] + 10, was.p1[1] - 5, was.p1[2]] }, "moved together");
  ed.placePart("rig1", "p2", "x", was.p2[0] + 30);
  assert.deepEqual([placed().p2[0], placed().p1[0]], [was.p2[0] + 30, was.p1[0] + 10], "the part that follows moves alone");
  ed.placePart("rig1", "p1", "w", was.p1[2] / 2);
  assert.deepEqual(placed().p2, [was.p1[0] + 10 + 10, was.p2[1] - 5, was.p2[2] / 2], "half as wide: what follows is half as wide and half as far from its centre");
  ed.placePart("rig1", "p1", "px", 20);
  assert.deepEqual([ed.doc.assets.rig1.parts.find(p => p.id === "p1").px, placed().p2[0]], [20, was.p1[0] + 20], "a pivot is the part's own");
  ed.rigUi.rig1.alone = true;
  ed.placePart("rig1", "p1", "x", was.p1[0] - 20);
  assert.deepEqual([placed().p1[0], placed().p2[0]], [was.p1[0] - 20, was.p1[0] + 20], "unticked: the part is placed alone");
  ed.rigUi.rig1.alone = false;
  ed.rigUi.rig1.part = "p2";
  ed.update(["inspector"]);
  assert.ok(!insp().includes("Take along"), "a part nothing follows has no such box");
  ed.doc.assets.rig1.parts = JSON.parse(kept);
  ed.newPose("rig1", REST_POSE);
  assert.deepEqual(Object.keys(ed.doc.assets.rig1.poses), ["Pose 1"]);
  assert.deepEqual(ed.clip(id).poses, [{ f: 0, pose: "Pose 1" }], "a new pose is set at the playhead");
  ed.setPartPose("rig1", "Pose 1", "p2", "rot", 45);
  assert.deepEqual(ed.doc.assets.rig1.poses["Pose 1"].p2, { rot: 45, dx: 0, dy: 0 });
  ed.rigUi.rig1.part = "p2";
  ed.update(["inspector"]);
  assert.ok(insp().includes("Turn") && insp().includes("45°"), "the pose's sliders show for the selected part");
  ed.frame = 40;
  ed.setPoseKey(id, REST_POSE);
  assert.deepEqual(ed.clip(id).poses.map(k => [k.f, k.pose]), [[0, "Pose 1"], [28, "rest"]]);
  ed.update(["preview", "timeline", "inspector"]);
  assert.equal(root.querySelectorAll(".ed-kf.pose").length, 2, "pose keys show on the clip");
  assert.equal(root.querySelectorAll(".ed-hit.on").length, 1, "the selected rig gets one hit box, like a character");
  ed.undo();
  assert.deepEqual(ed.clip(id).poses.map(k => k.pose), ["Pose 1"], "setting a pose key is one undo step");
  ed.redo();
  // The mouth: a part with shapes can speak; the clip follows the narration playing or one clip; no shapes, no mouth
  assert.ok(insp().includes("Speech") && insp().includes("Give a part its mouth shapes"));
  assert.deepEqual(ed.mouths, { n1: "cso".repeat(88) }, "the narration's mouth track came with the payload");
  ed.setPartShape("rig1", "p2", "open", "bg");
  assert.deepEqual(ed.doc.assets.rig1.parts.find(p => p.id === "p2").shapes, { open: "bg" });
  assert.ok(insp().includes("Does not speak"), "a mouth part makes the Speech section offer the clip a mouth");
  ed.setMouth(id, "p2", null);
  assert.deepEqual(ed.clip(id).mouth, { part: "p2", nar: null });
  assert.ok(insp().includes("The narration playing") && insp().includes("Narration · scene 1"));
  ed.setMouth(id, "p2", "n1");
  assert.equal(ed.clip(id).mouth.nar, "n1");
  ed.frame = 40;
  ed.update(["preview"]);   // the rig paints with the mouth shape the track calls for; nothing throws
  ed.setPartShape("rig1", "p2", "open", "");
  assert.equal(ed.doc.assets.rig1.parts.find(p => p.id === "p2").shapes, undefined, "no shapes left");
  assert.equal(ed.clip(id).mouth, undefined, "a part without shapes is no mouth, so the clip stops speaking");
  ed.removePoseKey(id, 28);
  ed.deletePose("rig1", "Pose 1");
  assert.deepEqual(ed.doc.assets.rig1.poses, {});
  assert.equal(ed.clip(id).poses, undefined, "the keys of a deleted pose go with it");
  ed.openSaveCharacter(ed.clip(id));
  assert.ok(root.querySelector("#ed-modal").textContent.includes("2 parts"), "the save dialog says what travels with a rig");
  ed.modal = null;
  ed.unmount();
});

test("a part placed anew takes along the parts that follow it, through their parents", () => {
  const parts = [{ id: "body", x: 50, y: 60, w: 40, px: 50, py: 50, parent: null }, { id: "head", x: 50, y: 30, w: 30, px: 50, py: 90, parent: "body" },
    { id: "mouth", x: 52, y: 36, w: 8, px: 50, py: 50, parent: "head" }, { id: "hat", x: 50, y: 12, w: 20, px: 50, py: 50, parent: null }];
  const at = (ps, id) => { const p = ps.find(x => x.id === id); return [p.x, p.y, p.w]; };
  const moved = partsCarried(parts, "head", "y", 40);
  assert.deepEqual([at(moved, "head"), at(moved, "mouth"), at(moved, "body"), at(moved, "hat")], [[50, 40, 30], [52, 46, 8], [50, 60, 40], [50, 12, 20]], "the head with its mouth; not what it follows");
  assert.deepEqual(parts[2], { id: "mouth", x: 52, y: 36, w: 8, px: 50, py: 50, parent: "head" }, "the list given is left as it was");
  const all = partsCarried(parts, "body", "x", 70);
  assert.deepEqual([at(all, "body")[0], at(all, "head")[0], at(all, "mouth")[0], at(all, "hat")[0]], [70, 70, 72, 50], "the body with the head and the head's mouth");
  const wider = partsCarried(parts, "head", "w", 45);   // half as wide again, about (50, 30)
  assert.deepEqual([at(wider, "head"), at(wider, "mouth")], [[50, 30, 45], [53, 39, 12]]);
  assert.deepEqual(at(partsCarried(parts, "head", "y", 40, false), "mouth"), [52, 36, 8], "alone when asked");
  assert.deepEqual(at(partsCarried(parts, "head", "py", 10), "mouth"), [52, 36, 8], "a pivot moves nothing else");
  assert.equal(partsCarried(parts, "head", "py", 10)[1].py, 10);
  const far = partsCarried(parts, "body", "x", 199), huge = partsCarried(parts, "body", "w", 400);
  assert.deepEqual([at(far, "mouth")[0], at(huge, "head")[2], at(huge, "mouth")[2]], [200, 300, 80], "what follows stays inside what a part may hold");
  assert.ok(at(huge, "head")[1] === -100 && at(huge, "mouth")[1] === -100, "also above the box");
  assert.equal(partsCarried(parts, "nobody", "x", 10), parts);
});

test("a template: offered on the Start screen, a new edit started from it, and the edit saved as one from the bar", async () => {
  server.rev = 0; server.doc = null; server.calls = [];
  library.items.push({ id: "lib-9", kind: "template", name: "Explainer", note: "", canvas: "16:9", clips: 8, frames: 600, project: "mars", project_title: "Why is Mars red?", thumb_url: null, file_url: null, prov: {} });
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const text = () => root.textContent;
  assert.ok(text().includes("From a template") && text().includes("Explainer") === false, "the card shows; the list only once the card is chosen");
  ed.startMode = "template"; ed.render();
  assert.equal(ed.startTemplate, "lib-9", "the first template is picked");
  assert.ok(text().includes("Explainer") && text().includes("Template · 8 clips") && text().includes("The template’s (16:9)"), "the template, its meta and its canvas");
  await ed.openEditor();
  assert.deepEqual(server.calls.find(c => c[1] === "/template"), ["POST", "/template", { canvas: "9:16", replace: false, item: "lib-9" }]);
  assert.ok(ed.doc && ed.doc.canvas === "16:9" && ed.doc.clips.length === 8 && !ed.showStart, "the edit opens as the template");
  // Save as template… from the bar
  assert.ok(root.querySelector("#ed-bar").textContent.includes("Save as template…"));
  ed.openSaveTemplate();
  assert.equal(ed.modal.kind, "template");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("8 clips") && root.querySelector("#ed-modal").textContent.includes("5 media files"));
  ed.modal.name = "  Mars opener "; ed.modal.note = " Two layers ";
  await ed.saveTemplate();
  assert.deepEqual(server.saved, { project: "x", template: true, name: "Mars opener", note: "Two layers" });
  assert.equal(ed.modal, null);
  assert.ok(ed.library.some(it => it.kind === "template" && it.name === "Mars opener"), "the library lists it");
  // The bin's Library tab lists templates without an add button
  ed.binTab = "library"; ed.update(["bin"]);
  const bin = root.querySelector("#ed-bin");
  assert.equal(bin.querySelectorAll(".ed-item").length, library.items.length);
  assert.equal(bin.querySelectorAll(".ed-add").length, library.items.filter(it => it.kind !== "template").length, "no + for a template");
  assert.ok(bin.textContent.includes("Start over…"), "the hint on a template");
  ed.unmount();
  library.items = library.items.filter(it => it.kind !== "template");
});

test("remove background and touch up: the Inspector's buttons, the estimate, the cut-out shown by the clip, the brush and its upload", async () => {
  server.rev = 0; server.doc = null; server.calls = []; toasts.length = 0;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  const inspector = () => root.querySelector("#ed-inspector"), modal = () => root.querySelector("#ed-modal");
  const button = (where, text) => where().querySelectorAll("button").find(b => b.textContent === text);
  ed.sel = "c1"; ed.update(["inspector"]);
  assert.ok(button(inspector, "Remove background…").hasAttribute("disabled"), "a transparent picture needs no cutting out");
  assert.ok(button(inspector, "Touch up…") && !button(inspector, "Touch up…").hasAttribute("disabled"));
  ed.sel = "b1"; ed.update(["inspector"]);
  assert.ok(!button(inspector, "Remove background…").hasAttribute("disabled"), "an opaque picture can be cut out");
  // The dialog: the estimate, the provider and model from Settings, the confirmation; then the clip shows the cut-out
  ctx.status.settings = { AI_REMOVE_BG_MODEL: "fal-ai/birefnet" };
  button(inspector, "Remove background…").click();
  await settle();
  assert.equal(ed.modal.kind, "rembg");
  assert.deepEqual(server.estimates.at(-1), { action: "editor_remove_bg", source: "bg" });
  assert.ok(modal().textContent.includes("Remove the background of Mars landscape") && modal().textContent.includes("fal.ai · fal-ai/birefnet"));
  assert.ok(modal().textContent.includes("Confirm $0.01 and remove the background") && modal().textContent.includes("Spent in this project: $0.42"));
  await ed.runRemoveBg();
  assert.deepEqual(server.job.request, { action: "editor_remove_bg", source: "bg", clip: "b1" });
  const cut = `${server.job.id}-cut`;
  assert.equal(ed.modal, null, "done: the dialog closes");
  assert.equal(ed.doc.clips.find(c => c.id === "b1").asset, cut, "the clip shows the cut-out");
  assert.ok(ed.doc.assets[cut].alpha && ed.doc.assets.bg, "the cut-out is transparent; the original stays");
  assert.equal(ed.sel, "b1");
  assert.ok(toasts.at(-1).includes("Mars landscape · cut out added"));
  assert.equal(ed.busy, null);
  // A failed job keeps the dialog open with the reason
  const origApi = ctx.api;
  ctx.api = async (method, url, body, isForm) => { const r = await origApi(method, url, body, isForm); if (method === "POST" && url.endsWith("/jobs")) r.fail = true; return r; };
  ed.openRemoveBg(ed.doc.clips.find(c => c.id === "b1"));
  await settle();
  await ed.runRemoveBg();
  ctx.api = origApi;
  assert.equal(ed.modal.phase, "form");
  assert.ok(ed.modal.error.includes("could not be removed"));
  ed.modal = null; ed.update(["modal"]);
  delete ctx.status.settings;
  // Touch up: the canvas keeps its strokes across renders, Undo takes one back, Save uploads the PNG and the clip shows the result
  ed.sel = "c1"; ed.update(["inspector"]);
  button(inspector, "Touch up…").click();
  const b = ed.modal;
  assert.equal(b.kind, "brush");
  assert.ok(modal().textContent.includes("Touch up Rover drawing.png") && modal().textContent.includes("Loading the picture…"));
  assert.ok(button(modal, "Save as new picture").hasAttribute("disabled"), "nothing to save until the picture is there and a stroke is made");
  assert.equal(b.img.src, "/files/x/editor/media/rover.png?v=1");
  b.img.onload();
  assert.ok(b.loaded && b.canvas.drawn.some(c => c[0] === "drawImage"), "the picture is drawn onto the canvas");
  assert.ok(!modal().textContent.includes("Loading the picture…"));
  const canvas = b.canvas;
  canvas.fire("pointerdown", { clientX: 100, clientY: 50, pointerId: 1 });
  canvas.fire("pointermove", { clientX: 200, clientY: 60, pointerId: 1 });
  canvas.fire("pointerup", { pointerId: 1 });
  assert.equal(b.history.length, 1, "one stroke, one undo step");
  assert.ok(canvas.drawn.filter(c => c[0] === "lineTo").length >= 2);
  assert.strictEqual(modal().querySelector("canvas"), canvas, "re-rendering keeps the same canvas");
  assert.ok(!button(modal, "Save as new picture").hasAttribute("disabled"));
  button(modal, "Undo").click();
  assert.equal(b.history.length, 0);
  assert.ok(canvas.drawn.some(c => c[0] === "putImageData"));
  assert.ok(button(modal, "Save as new picture").hasAttribute("disabled"), "nothing changed again");
  b.tool = "paint"; ed.update(["modal"]);
  assert.ok(modal().querySelectorAll("input").some(i => i.getAttribute("type") === "color"), "Paint offers a colour");
  canvas.fire("pointerdown", { clientX: 10, clientY: 10, pointerId: 1 });
  canvas.fire("pointerup", { pointerId: 1 });
  canvas.toBlob = (cb, type) => cb(new Blob(["png"], { type }));
  await ed.saveTouchUp();
  const sent = server.touch;
  assert.deepEqual(sent.parts.map(p => p[0]), ["file", "source", "clip", "name"]);
  assert.deepEqual(sent.parts.slice(1).map(p => p[1]), ["rover", "c1", "Rover drawing.png · touched up"]);
  assert.equal(sent.parts[0][2], "touchup.png");
  assert.equal(ed.modal, null);
  assert.equal(ed.doc.clips.find(c => c.id === "c1").asset, "touch1");
  assert.ok(toasts.at(-1).includes("touched up added"));
  await ed.unmount();
});

test("an upload in pieces: the Publish screen says the file's size and how far the upload is, goes on with one that broke off, and follows one that is running (TASK-144)", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.publish = null; server.publishOutcome = null; server.job = null;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  ed.openExport();
  const m = ed.modal;
  await ed.runExport();
  // Before the upload: the file's size and about how long it takes, from the last upload's own speed
  server.exportFacts = { upload: { bytes: 1311720, size: "1.3 MB", seconds: 87, words: "1.3 MB: about 1 minute at the last upload's speed (15 KB a second)" } };
  await ed.openPublish(m.result);
  assert.equal(ed.pub.phase, "form");
  assert.ok(root.querySelector(".ed-pub-size").textContent.startsWith("The file is 1.3 MB: about 1 minute at the last upload's speed (15 KB a second). It goes to YouTube in pieces"));
  // While it runs the screen says how far it is, as the job says after every piece; then it breaks off
  const seen = [];
  server.jobsApi = () => { const j = server.job; seen.push([root.textContent, root.querySelector(".ed-pub-bar")]); j.polls = (j.polls || 0) + 1; if (j.polls >= 3) j.status = j.fail ? "failed" : "done"; return j; };
  server.publishOutcome = "interrupted";
  ed.pub.title = "Mars in pieces";
  await ed.runPublish();
  assert.ok(seen[0][0].includes("Uploading export r9") && seen[0][0].includes("Starting…") && !seen[0][1], "nothing is said of the progress before the job says it");
  assert.ok(seen[1][0].includes("524 KB of 1.3 MB, about 1 minute left · 39%"), "how much of how much, about how long is left, and the percent");
  assert.deepEqual([seen[1][1].attrs.max, seen[1][1].value], ["100", 39], "the bar");
  assert.ok(seen[1][0].includes("tries again by itself and goes on from where it was"));
  // It broke off: where it stopped, what YouTube keeps, the details it goes on with, and the two ways on
  assert.equal(ed.pub.phase, "interrupted");
  let text = root.textContent;
  for (const s of ["The upload stopped part-way", "The upload stopped at 39% (524 KB of 1.3 MB sent)", "YouTube keeps what it was sent: 524 KB of 1.3 MB.",
    "with the details the upload was begun with (“Mars in pieces”, private)", "Go on with the upload", "Start again with other details"]) assert.ok(text.includes(s), `an upload that broke off says ${s}`);
  assert.ok(!text.includes("Other details can be chosen only after that"));
  assert.equal(ed.busy, null, "the bar's job label is cleared");
  // Other details: the form is back, with what was typed
  root.querySelectorAll("button").find(b => b.textContent === "Start again with other details").click();
  assert.equal(ed.pub.phase, "form");
  assert.equal(root.querySelector(".ed-pub-title").value, "Mars in pieces");
  // The screen opened again finds the upload that broke off; going on asks for nothing but that
  ed.closePublish();
  await ed.openPublish(m.result);
  assert.equal(ed.pub.phase, "interrupted");
  server.publishOutcome = null;
  root.querySelectorAll(".primary").find(b => b.textContent === "Go on with the upload").click();
  for (let i = 0; i < 100 && ed.pub.phase !== "done"; i++) await new Promise(r => setTimeout(r, 100));
  assert.deepEqual(server.job.request, { action: "editor_publish", export: "r9-9x16-1", resume: true });
  assert.equal(ed.pub.phase, "done");
  assert.ok(root.textContent.includes("Uploaded as private") && root.textContent.includes("https://youtube.com/shorts/V2"));
  // An upload that may have reached YouTube whole (the app was closed while it ran): only going on is offered
  ed.closePublish();
  server.publish = { status: "uploading", title: "Mars in pieces", privacy: "private", publish_at: null, begun: { sent: 524288, size: 1311720, restart: false, words: "524 KB of 1.3 MB" } };
  await ed.openPublish(m.result);
  assert.equal(ed.pub.phase, "interrupted");
  text = root.textContent;
  assert.ok(text.includes("the app was closed while it ran") && text.includes("Other details can be chosen only after that"));
  assert.ok(!root.querySelectorAll("button").some(b => b.textContent === "Start again with other details"));
  // The failure's "Try again", above this screen, starts the export's upload: the screen follows that job too
  server.job = { id: "job-again", action: "editor_publish", status: "running", stage: { name: "Uploading to YouTube", step: 60, of: 100, detail: "787 KB of 1.3 MB, under a minute left", percent: true } };
  server.jobsApi = () => { const j = server.job; j.polls = (j.polls || 0) + 1;
    if (j.polls >= 2) { j.status = "done"; server.publish = { status: "uploaded", privacy: "private", video_id: "V4", url: "https://youtube.com/shorts/V4", channel: "Red Planet Shorts" }; }
    return j; };
  ed.publishStarted({ id: "job-other" }, "another-export");
  assert.equal(ed.pub.phase, "interrupted", "another export's upload is not this screen's");
  ed.publishStarted(server.job, "r9-9x16-1");
  assert.equal(ed.pub.phase, "busy");
  assert.ok(root.textContent.includes("Uploading export r9") && !root.textContent.includes("Go on with the upload"));
  for (let i = 0; i < 100 && ed.pub.phase !== "done"; i++) await new Promise(r => setTimeout(r, 100));
  assert.equal(ed.pub.phase, "done");
  assert.ok(root.textContent.includes("https://youtube.com/shorts/V4"));
  // The screen opened while the export's upload runs (the page was loaded again): it follows that job to its end
  ed.closePublish();
  server.job = { id: "job-running", action: "editor_publish", status: "running", stage: { name: "Uploading to YouTube", step: 80, of: 100, detail: "1.0 MB of 1.3 MB, under a minute left", percent: true } };
  server.publish = { status: "uploading", title: "Mars in pieces", privacy: "private", publish_at: null, job: "job-running" };
  const asked = [];
  server.jobsApi = (method, url) => { const j = server.job; asked.push(url); j.polls = (j.polls || 0) + 1;
    if (j.polls >= 2) { j.status = "done"; server.publish = { status: "uploaded", privacy: "private", video_id: "V3", url: "https://youtube.com/shorts/V3", channel: "Red Planet Shorts" }; }
    return j; };
  await ed.openPublish(m.result);
  assert.equal(ed.pub.phase, "busy");
  assert.equal(ed.busy, "Publishing…", "the bar says so, as when the upload was started here");
  for (let i = 0; i < 100 && ed.pub.phase !== "done"; i++) await new Promise(r => setTimeout(r, 100));
  assert.equal(ed.pub.phase, "done");
  assert.ok(asked.length >= 2 && asked.every(u => u.startsWith("/api/jobs/job-running")), "the running job was followed, and no new one was started");
  assert.ok(root.textContent.includes("https://youtube.com/shorts/V3"));
  assert.equal(ed.busy, null);
  // An upload that broke off and can no longer be gone on with: settled against YouTube Studio where its last piece
  // was on its way, a plain failure otherwise
  assert.equal(ed.publishPhase({ status: "interrupted", finishing: true }), "unknown");
  assert.equal(ed.publishPhase({ status: "interrupted", finishing: false }), "form");
  // A file whose upload broke off, on the form (other details were chosen): what the same details and others do
  server.publish = null;
  server.exportFacts = { upload: { bytes: 1311720, size: "1.3 MB", seconds: 52, words: "787 KB of 1.3 MB still to send: about 1 minute at the last upload's speed (15 KB a second)", begun: { sent: 524288, started: "2026-12-23T10:00:00", words: "524 KB of 1.3 MB" } } };
  ed.closePublish();
  await ed.openPublish(m.result);
  assert.equal(root.querySelector(".ed-pub-size").textContent, "An upload of this file broke off after 524 KB of 1.3 MB: with the same details it goes on from there, and with other details the whole file (1.3 MB) is sent again.");
  server.exportFacts = null; server.jobsApi = null; server.job = null; server.publish = null;
  await ed.unmount();
});

test("post to Instagram: the export dialog's button, the Reel screen's account, caption and options, the request and the done state, an unsettled post, a refused export and the setup note", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.instagram = null; server.reelOutcome = null; server.reelProblems = null; server.job = null;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  ed.openExport();
  const m = ed.modal;
  await ed.runExport();
  assert.equal(m.phase, "done");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Post to Instagram"), "a finished export offers Instagram beside YouTube");
  // The screen: the account and its quota, the export's facts, the caption from the post text with its count, the options
  await ed.openPublish(m.result, "instagram");
  assert.equal(ed.screen, "publish");
  let text = root.textContent;
  for (const s of ["Post to Instagram as a Reel", "@redplanet", "Connected · 3 of 100 API posts used today", "Export r9 · 1080×1920 MP4", "Reel · 9:16",
    "Rover drawing.png", "Also show it in the Feed", "Label it as AI-generated.", "put on fal.ai's storage first"]) assert.ok(text.includes(s), `the Reel screen says ${s}`);
  assert.equal(ed.pub.caption, "Why is Mars red?\n\n#mars");
  assert.ok(text.includes(`${ed.pub.caption.length}/2200`), "the caption's length is counted");
  assert.ok(!text.includes("Visibility") && !text.includes("Upload as"), "nothing of the YouTube form");
  const primary = () => root.querySelectorAll(".primary").find(b => b.textContent === "Post the Reel");
  assert.ok(primary() && !primary().hasAttribute("disabled"), "the account is connected and the export fits, so the button is live");
  const area = root.querySelectorAll("textarea")[0];
  area.value = "Mars, up close #mars";
  area.fire("input", { target: area });
  assert.equal(ed.pub.caption, "Mars, up close #mars");
  assert.ok(root.textContent.includes("20/2200"), "the count follows the typing without a re-render");
  ed.pub.feed = false; ed.pub.ai = true;
  await ed.runPublish();
  assert.deepEqual(server.job.request, { action: "editor_instagram", export: "r9-9x16-1", caption: "Mars, up close #mars", share_to_feed: false, ai: true, account: "redplanet" });
  assert.equal(ed.pub.phase, "done");
  text = root.textContent;
  assert.ok(text.includes("Posted as a Reel") && text.includes("Export r9 is on Instagram as @redplanet") && text.includes("https://www.instagram.com/reel/ABC/"), "the done state");
  assert.equal(ed.busy, null, "the bar's job label is cleared");
  ed.closePublish();
  assert.equal(ed.screen, "editor");
  // The answer never came: the screen asks for a look at Instagram; the link settles it as posted
  server.instagram = null; server.reelOutcome = "unknown";
  await ed.openPublish(m.result, "instagram");
  assert.equal(ed.pub.phase, "form");
  await ed.runPublish();
  assert.equal(ed.pub.phase, "unknown");
  assert.ok(root.textContent.includes("The post's answer never came") && root.textContent.includes("Open Instagram before another attempt"));
  ed.pub.link = "https://www.instagram.com/reel/ZZ/";
  await ed.resolvePublish(ed.pub.link);
  assert.equal(ed.pub.phase, "done");
  assert.equal(ed.pub.export.instagram.url, "https://www.instagram.com/reel/ZZ/");
  assert.ok(root.textContent.includes("https://www.instagram.com/reel/ZZ/"));
  ed.closePublish();
  // Not on Instagram: the form comes back for another attempt
  server.instagram = null;
  await ed.openPublish(m.result, "instagram");
  await ed.runPublish();
  assert.equal(ed.pub.phase, "unknown");
  await ed.resolvePublish("");
  assert.equal(ed.pub.phase, "form");
  assert.ok(toasts.some(t => t.includes("Marked as not on Instagram")));
  ed.closePublish();
  server.reelOutcome = null; server.instagram = null;
  // The AI label locks on for an export with AI media; an export Meta would refuse holds the button and says why
  server.reelAi = true;
  await ed.openPublish(m.result, "instagram");
  assert.equal(ed.pub.ai, true);
  assert.ok(root.textContent.includes("This export uses AI-generated media."));
  assert.ok(root.querySelectorAll("input").some(i => i.attrs.type === "checkbox" && i.hasAttribute("disabled")), "the label's box is locked");
  server.reelAi = false;
  ed.closePublish();
  server.reelProblems = ["A Reel is at least 3 seconds long; this export is 2 s."];
  await ed.openPublish(m.result, "instagram");
  assert.ok(root.textContent.includes("at least 3 seconds"));
  assert.ok(primary().hasAttribute("disabled"), "Meta would refuse it, so the button is held");
  server.reelProblems = null;
  ed.closePublish();
  // Not set up: the setup note holds the button, like the other dialogs
  server.setup = { export: [], generate: [], publish: [], instagram: ["Posting to Instagram is not set up: add INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID to .env (see the README) and restart the web interface."] };
  ed.setPayload(await ctx.api("GET", "/api/projects/x/editor"));
  await ed.openPublish(m.result, "instagram");
  assert.ok(root.textContent.includes("INSTAGRAM_ACCESS_TOKEN"));
  assert.ok(primary().hasAttribute("disabled"));
  server.setup = null;
  ed.closePublish();
  server.job = null;
});

test("an edit's own details: the Publish screen keeps the title, the description and the tags as they change, sends the tags with the upload, makes the thumbnail again with its words at its moment, and offers the episode of a series", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.publish = null; server.instagram = null; server.job = null; server.publishOutcome = null;
  const E = await import("../series.js");
  const { tagList, tagLine, momentText } = await import("../editor.js");
  assert.deepEqual(tagList(" mars, red planet , ,rover,"), ["mars", "red planet", "rover"]);
  assert.equal(tagLine(["mars", "Shorts"], "9:16"), "mars", "a Short's own tag is not in the line");
  assert.equal(tagLine(["Shorts", "mars"], "9:16"), "Shorts, mars");
  assert.equal(tagLine(["mars", "Shorts"], "16:9"), "mars, Shorts");
  assert.deepEqual([momentText(0), momentText(6.67), momentText(72.5)], ["0:00.0", "0:06.7", "1:12.5"]);
  // The stand-in server keeps the details with the edit and makes the thumbnail from them, as the app's does
  const kept = { title: "", description: "", added: null, tags: null, thumbnail_text: "", thumbnail_at: null }, made = { text: "", at: null }, sent = [];
  const base = ctx.api;
  const shown = e => {
    const changes = [made.text !== kept.thumbnail_text ? "Thumbnail text changed" : null, made.at !== kept.thumbnail_at ? "The moment it is taken from changed" : null].filter(Boolean);
    return { ...e, thumbnail_url: `/files/x/editor/exports/r9/thumbnail.jpg?v=${sent.length}`, details: { ...kept },
      defaults: { ...e.defaults, title: kept.title || e.defaults.title, description: kept.description || e.defaults.description, tags: [...(kept.tags || ["mars"]), "Shorts"] },
      thumbnail: { text: made.text, at: made.at, second: made.at ?? 6.67, length: 20, outdated: changes.length > 0, changes } };
  };
  const one = () => base("GET", "/api/projects/x/editor/exports/r9-9x16-1");
  const episode = { id: "leo", name: "Leo and the Moon", kind: "limited", episode: 2, planned: 3, count: 2, label: "Episode 2 of 3" };
  const mine = { ...ctx, episode: () => episode, seriesLogic: () => E, toast: (m, bad) => toasts.push(bad ? `! ${m}` : m),
    api: async (method, url, body, isForm) => {
      const path = url.replace(/^\/api\/projects\/x\/editor/, "");
      if (method === "PUT" && path === "/details") {
        sent.push(body);
        if (body.title && body.title.length > 100) throw new Error("A title holds at most 100 characters");
        for (const k of Object.keys(kept)) if (k in body) kept[k] = body[k];
        return shown(await one());
      }
      if (method === "POST" && path === "/exports/r9-9x16-1/thumbnail") {
        sent.push(body);
        kept.thumbnail_text = made.text = body.text; kept.thumbnail_at = made.at = body.at;
        return shown(await one());
      }
      const r = await base(method, url, body, isForm);
      return method === "GET" && path === "/exports/r9-9x16-1" ? shown(r) : r;
    } };
  const root = new El("div");
  const ed = mountEditor(root, mine);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  ed.openExport();
  const m = ed.modal;
  await ed.runExport();
  await ed.openPublish(m.result);
  let text = root.textContent;
  for (const s of ["Thumbnail text (2-5 words; empty for the frame alone)", "Taken at 0:06.7 (a third of the way in)", "Save and update",
    "Tags (comma separated; a Short also gets the tag Shorts)", "are kept with this edit as you change them",
    "This video is Episode 2 of 3 of “Leo and the Moon”."]) assert.ok(text.includes(s), `the Publish screen says ${s}`);
  assert.ok(!text.includes("Update the thumbnail to include"), "a thumbnail made from what the edit keeps is not marked");
  assert.equal(root.querySelector(".ed-pub-tags").value, "mars");
  assert.equal(root.querySelector(".ed-thumb-big").getAttribute("src"), "/files/x/editor/exports/r9/thumbnail.jpg?v=0");
  assert.ok(root.querySelector(".ed-thumb-big")._cls.has("tall"), "a Short's thumbnail stands tall");
  assert.ok(!root.querySelector(".ed-thumb-third"), "nothing to go back to while the moment is the usual one");
  // A field that is left is kept with the edit, and the form is not drawn again (the typing elsewhere goes on)
  const leave = (sel, value) => { const el = root.querySelector(sel); el.value = value; el.fire("input"); el.fire("change"); return el; };
  const title = leave(".ed-pub-title", "Mars, explained");
  await settle();
  assert.deepEqual(sent.pop(), { title: "Mars, explained", export: "r9-9x16-1" });
  assert.equal(ed.pub.details.title, "Mars, explained");
  assert.equal(root.querySelector(".ed-pub-title"), title, "the same field is still there");
  leave(".ed-pub-description", "Why the planet is red.\n\nCredits:\n- Your drawing · original");
  leave(".ed-pub-tags", "mars, red planet , ,rover");
  await settle();
  assert.deepEqual(sent.splice(0), [{ description: "Why the planet is red.\n\nCredits:\n- Your drawing · original", export: "r9-9x16-1" },
    { tags: ["mars", "red planet", "rover"], export: "r9-9x16-1" }]);
  assert.deepEqual(ed.pub.details.tags, ["mars", "red planet", "rover"]);
  assert.equal(root.querySelector(".ed-pub-tags").value, "mars, red planet, rover", "the line reads as it was kept");
  // What the server refuses is said, and the field keeps what was typed
  leave(".ed-pub-title", "x".repeat(101));
  await settle();
  assert.equal(toasts.at(-1), "! Not kept with the edit: A title holds at most 100 characters");
  assert.equal(ed.pub.title, "x".repeat(101));
  leave(".ed-pub-title", "Mars, explained");
  await settle();
  sent.length = 0;
  // Typed and not yet left when the form is drawn again (the channel's answer arrives, a thumbnail is made): the
  // field goes with the redraw, so what was typed is kept first, once
  const typed = root.querySelector(".ed-pub-title");
  typed.value = "Mars, explained again"; typed.fire("input");
  const line = root.querySelector(".ed-pub-tags");
  line.value = "mars, rover"; line.fire("input");
  ed.render();
  await settle();
  assert.deepEqual(sent.splice(0), [{ title: "Mars, explained again", tags: ["mars", "rover"], export: "r9-9x16-1" }]);
  assert.equal(root.querySelector(".ed-pub-title").value, "Mars, explained again");
  ed.render();
  await settle();
  assert.equal(sent.length, 0, "kept once");
  leave(".ed-pub-title", "Mars, explained");
  leave(".ed-pub-tags", "mars, red planet, rover");
  await settle();
  sent.length = 0;
  // The thumbnail: its words and its moment, then Save and update makes it again and the picture is the new one
  const words = root.querySelector(".ed-thumb-text");
  words.value = "Red planet"; words.fire("input");
  const at = root.querySelector(".ed-thumb-at");
  assert.deepEqual([at.getAttribute("type"), at.getAttribute("min"), at.getAttribute("max"), at.getAttribute("step"), at.value], ["range", "0", "20", "0.1", 6.7]);
  at.value = "12.5"; at.fire("input");
  assert.equal(ed.pub.thumbAt, 12.5);
  assert.equal(root.querySelector(".ed-thumb-when").textContent, "0:12.5", "the moment follows the slider without a redraw");
  const update = root.querySelector(".ed-thumb-update");
  assert.ok(update && !update.hasAttribute("disabled"));
  update.click();
  assert.equal(root.querySelector(".ed-thumb-update").textContent, "Updating…");
  await settle();
  assert.deepEqual(sent.pop(), { text: "Red planet", at: 12.5 });
  assert.equal(toasts.at(-1), "Thumbnail updated");
  assert.deepEqual([ed.pub.export.thumbnail.text, ed.pub.export.thumbnail.at, ed.pub.thumbText, ed.pub.thumbAt], ["Red planet", 12.5, "Red planet", 12.5]);
  assert.equal(root.querySelector(".ed-thumb-big").getAttribute("src"), "/files/x/editor/exports/r9/thumbnail.jpg?v=1", "the picture is the one just made");
  assert.equal(root.querySelector(".ed-pub-title").value, "Mars, explained", "the redraw keeps what the form holds");
  assert.ok(root.textContent.includes("Taken at 0:12.5") && !root.textContent.includes("(a third of the way in)"));
  root.querySelector(".ed-thumb-third").click();
  assert.equal(ed.pub.thumbAt, null);
  assert.ok(root.textContent.includes("Taken at 0:06.7 (a third of the way in)"), "the slider is back where an export takes its frame");
  assert.ok(!root.querySelector(".ed-thumb-third"));
  // A moment the edit keeps for a longer export is shown at this export's end, where its picture is taken
  ed.pub.thumbAt = 99; ed.render();
  assert.ok(root.textContent.includes("Taken at 0:20.0") && !root.textContent.includes("1:39"));
  assert.equal(ed.pub.thumbAt, 99, "what is kept stays until the slider moves");
  ed.pub.thumbAt = null; ed.render();
  // An episode of a series: added to the title and the description when asked, and kept like any other change. It
  // is added to the title as it stands now, typed since the form was drawn
  ed.pub.title = "Another title"; ed.render();
  leave(".ed-pub-title", "Mars, explained");
  await settle();
  sent.length = 0;
  root.querySelector(".ed-episode-title").click();
  assert.equal(ed.pub.title, "Mars, explained | Leo and the Moon, Episode 2");
  root.querySelector(".ed-episode-description").click();
  assert.ok(ed.pub.description.includes("Episode 2 of 3 of the series “Leo and the Moon”."));
  await settle();
  assert.deepEqual(sent.splice(0).map(b => Object.keys(b)), [["title", "export"], ["description", "export"]]);
  assert.ok(root.textContent.includes("Its title and its description say so."));
  assert.ok(!root.querySelector(".ed-episode-title") && !root.querySelector(".ed-episode-description"), "nothing is offered twice");
  // The upload carries the tags as the line holds them; afterwards the card shows the picture and nothing to change
  await ed.runPublish();
  assert.deepEqual(server.job.request.tags, ["mars", "red planet", "rover"]);
  assert.equal(server.job.request.title, "Mars, explained | Leo and the Moon, Episode 2");
  assert.equal(ed.pub.phase, "done");
  assert.ok(root.querySelector(".ed-pub-thumbnail") && root.querySelector(".ed-thumb-big") && !root.querySelector(".ed-thumb-update") && !root.querySelector(".ed-thumb-text"));
  ed.closePublish();
  // The edit's words changed since this export's thumbnail was made: the next visit says what to update, and starts
  // with what the edit keeps; a Reel has no thumbnail card
  server.publish = null;
  kept.thumbnail_text = "Why Mars is red";
  await ed.openPublish(m.result);
  assert.ok(root.textContent.includes("Update the thumbnail to include: Thumbnail text changed"));
  assert.deepEqual([root.querySelector(".ed-thumb-text").value, root.querySelector(".ed-pub-title").value, root.querySelector(".ed-pub-tags").value],
    ["Why Mars is red", "Mars, explained | Leo and the Moon, Episode 2", "mars, red planet, rover"]);
  ed.closePublish();
  await ed.openPublish(m.result, "instagram");
  assert.ok(!root.querySelector(".ed-pub-thumbnail"), "the Reel screen has no thumbnail card");
  ed.closePublish();
  // Outside a series, and in an app that gives no series, nothing is offered
  episode.none = true;
  const alone = mountEditor(new El("div"), { ...mine, episode: () => null });
  await settle();
  await alone.openPublish(m.result);
  assert.ok(!alone.root.querySelector(".ed-pub-episode") && alone.root.querySelector(".ed-pub-tags"));
  alone.unmount();
  ed.unmount();
  server.publish = null; server.job = null;
});

test("sounds on any audio track: the bin's \u266a adds as music, the Inspector's Track moves a clip, a narration that captions follow stays, undo", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  server.doc.assets.s1 = { kind: "audio", file: "editor/media/hum.wav", name: "Motor hum", frames: 60, meta: "Imported audio \u00b7 0:02", prov: { text: "Your file" } };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  // An imported sound still heads for Sound effects; the bin offers it as music too, and offers that to no music or picture
  assert.equal(ed.binItems().find(it => it.aid === "s1").track, "sfx");
  const rows = () => root.querySelector("#ed-bin").querySelectorAll(".ed-item");
  const hum = rows().find(el => el.textContent.includes("Motor hum"));
  assert.equal(hum.querySelectorAll(".ed-music").length, 1, "an imported sound offers Add as music");
  assert.equal(rows().find(el => el.textContent.includes("calm")).querySelectorAll(".ed-music").length, 0, "music already heads for Music");
  assert.equal(rows().find(el => el.textContent.includes("Rover")).querySelectorAll(".ed-music").length, 0, "a picture is no sound");
  assert.equal(hum.querySelectorAll(".ed-add").find(b => !b.classList.contains("ed-music")).attrs.title, "Add to Sound effects at playhead");
  ed.frame = 120;
  hum.querySelector(".ed-music").click();
  const asMusic = ed.clip(ed.sel);
  assert.deepEqual([asMusic.track, asMusic.start, asMusic.len, asMusic.vol], ["mus", 120, 60, 35], "on Music at the music level");
  hum.querySelectorAll(".ed-add").find(b => !b.classList.contains("ed-music")).click();
  const asEffect = ed.clip(ed.sel);
  assert.deepEqual([asEffect.track, asEffect.vol], ["sfx", 80], "+ still adds on Sound effects");
  // The Inspector's Track select moves the clip and keeps its level; the Inspector follows; undo brings it back
  const trackSel = () => root.querySelectorAll("select").find(s => s.attrs["aria-label"] === "Track");
  ed.update(["inspector"]);
  assert.ok(trackSel() && !trackSel().hasAttribute("disabled"), "a sound nothing follows may move");
  assert.deepEqual(trackSel().children.map(o => o.textContent), ["Narration", "Sound effects", "Music"]);
  assert.equal(trackSel().children.find(o => o.hasAttribute("selected")).value, "sfx");
  trackSel().value = "nar"; trackSel().fire("change");
  assert.deepEqual([ed.clip(asEffect.id).track, ed.clip(asEffect.id).vol], ["nar", 80]);
  assert.equal(trackSel().children.find(o => o.hasAttribute("selected")).value, "nar", "the Inspector re-renders");
  ed.undo();
  assert.equal(ed.clip(asEffect.id).track, "sfx");
  ed.setTrack(asEffect.id, "mus");
  assert.equal(ed.clip(asEffect.id).track, "mus");
  ed.setTrack(asEffect.id, "bg");
  assert.equal(ed.clip(asEffect.id).track, "mus", "only an audio track takes a sound");
  // The narration caption k1 follows stays on Narration: the select is held and the note says why; a mouth counts too
  ed.sel = "n1"; ed.update(["inspector"]);
  assert.ok(trackSel().hasAttribute("disabled"));
  assert.ok(root.textContent.includes("1 caption follows this narration, so it stays on Narration."));
  ed.setTrack("n1", "mus");
  assert.equal(ed.clip("n1").track, "nar");
  ed.commit(d => { d.clips.find(x => x.id === "c1").mouth = { part: "head", nar: "n1" }; });
  ed.update(["inspector"]);
  assert.ok(root.textContent.includes("1 caption and 1 character's mouth follow this narration"));
  // Nothing following it, it moves
  ed.commit(d => { delete d.clips.find(x => x.id === "c1").mouth; delete d.clips.find(x => x.id === "k1").link; });
  ed.update(["inspector"]);
  assert.ok(!trackSel().hasAttribute("disabled"));
  ed.setTrack("n1", "sfx");
  assert.equal(ed.clip("n1").track, "sfx");
});

test("music ducking: the Inspector's slider for the whole edit, and the preview's music bus following the envelope", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, duck: 6, assets: structuredClone(assets), clips: structuredClone(clips) };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  // The slider shows on a music clip only, sets the whole edit's depth, and its drags coalesce into one undo step
  const duckSlider = () => root.querySelectorAll(".ed-slider").find(s => s.textContent.includes("Duck under narration"));
  ed.sel = "n1"; ed.update(["inspector"]);
  assert.equal(duckSlider(), undefined, "not on a narration clip");
  ed.sel = "m1"; ed.update(["inspector"]);
  assert.ok(duckSlider() && duckSlider().textContent.includes("6 dB"));
  const range = duckSlider().querySelector("input");
  range.fire("input", { target: { value: "8" } });
  range.fire("input", { target: { value: "12" } });
  assert.equal(ed.doc.duck, 12);
  assert.ok(duckSlider().textContent.includes("12 dB"), "the value shown follows the drag");
  ed.undo();
  assert.equal(ed.doc.duck, 6, "one undo step for the drag");
  // The preview: music clips go through one gain whose curve is the envelope from the playhead; other sounds do not
  const made = [];
  class Param { constructor() { this.calls = []; } setValueAtTime(...a) { this.calls.push(["set", ...a]); } linearRampToValueAtTime(...a) { this.calls.push(["ramp", ...a]); } setValueCurveAtTime(...a) { this.calls.push(["curve", ...a]); } }
  class Node { constructor(kind) { this.kind = kind; this.gain = new Param(); this.out = []; made.push(this); } connect(n) { this.out.push(n); } start(...a) { this.started = a; } stop() {} }
  globalThis.AudioContext = class { constructor() { this.currentTime = 2; this.state = "running"; this.destination = { kind: "destination" }; }
    createGain() { return new Node("gain"); } createBufferSource() { return new Node("source"); } decodeAudioData() { return Promise.resolve({ duration: 30 }); } resume() {} };
  const saveFetch = globalThis.fetch;
  globalThis.fetch = async (url, opts) => opts ? saveFetch(url, opts) : { arrayBuffer: async () => new ArrayBuffer(8) };
  try {
    ed.playing = true;
    const clock = await ed.startAudio(0);
    assert.ok(clock && clock.t0 > 2);
    const buses = made.filter(n => n.kind === "gain" && n.gain.calls.some(c => c[0] === "curve"));
    assert.equal(buses.length, 1, "one music bus");
    const [, curve, at, seconds] = buses[0].gain.calls.find(c => c[0] === "curve");
    assert.equal(at, clock.t0);
    assert.equal(curve.length, ed.length(), "a gain per frame from the playhead to the end");
    assert.ok(Math.abs(seconds - (curve.length - 1) / 30) < 1e-9);
    assert.equal(curve[0], 1, "full level before the narration (it starts at frame 6)");
    assert.ok(Math.abs(curve[40] - Math.pow(10, -6 / 20)) < 1e-6, "6 dB down while it speaks");
    assert.ok(buses[0].out.includes(ed.audio.destination));
    const sources = made.filter(n => n.kind === "source");
    const clipGain = src => made.find(n => n.kind === "gain" && src.out.includes(n));
    const routes = sources.map(s => clipGain(s).out[0] === buses[0] ? "bus" : clipGain(s).out[0] === ed.audio.destination ? "out" : "?");
    assert.deepEqual(routes.sort(), ["bus", "out"], "the music through the bus, the narration straight out");
    ed.playing = false; ed.stopAudio();
    // Ducking off: no bus
    made.length = 0;
    ed.commit(d => { d.duck = 0; });
    ed.playing = true;
    await ed.startAudio(0);
    assert.ok(!made.some(n => n.gain.calls.some(c => c[0] === "curve")), "no curve with ducking off");
    ed.playing = false; ed.stopAudio();
  } finally {
    delete globalThis.AudioContext;
    globalThis.fetch = saveFetch;
    ed.playing = false;
  }
});

test("easing: the Inspector's curve for the keys around the playhead, kept when a key is set again, one undo step, and pose keys", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const easing = () => root.querySelectorAll("select").find(s => s.attrs["aria-label"] === "Easing");
  ed.sel = "c1"; ed.update(["inspector"]);
  assert.equal(easing(), undefined, "no keyframes, no curve to choose");
  ed.frame = 40; ed.addKeyframe("c1");
  ed.lastCommit = 0; ed.frame = 100; ed.setPose("c1", "x", 90);
  assert.deepEqual(ed.clip("c1").kfs.map(k => k.f), [10, 70]);
  ed.frame = 60; ed.update(["inspector"]);
  assert.ok(easing(), "between two keys the curve can be chosen");
  assert.deepEqual(easing().children.map(o => o.textContent), ["Linear", "Ease in", "Ease out", "Ease in and out", "Overshoot", "Hold"]);
  assert.equal(easing().children.find(o => o.hasAttribute("selected")).value, "linear");
  const linearX = poseAt(ed.clip("c1"), 60).x;
  easing().value = "ease_out"; easing().fire("change");
  assert.equal(ed.clip("c1").kfs[0].ease, "ease_out");
  assert.ok(poseAt(ed.clip("c1"), 60).x > linearX + 10, "ease out covers more of the way early on");
  assert.equal(root.querySelector("#ed-timeline").querySelectorAll(".ed-kf.eased").length, 1, "the eased key shows on the timeline");
  ed.lastCommit = 0; ed.frame = 40; ed.setPose("c1", "y", 40);
  assert.equal(ed.clip("c1").kfs[0].ease, "ease_out", "a key set again keeps its curve");
  ed.undo();
  assert.equal(ed.clip("c1").kfs[0].ease, "ease_out");
  ed.undo();
  assert.equal(ed.clip("c1").kfs[0].ease, undefined, "the curve was one undo step");
  ed.redo();
  ed.frame = 60; ed.update(["inspector"]);
  easing().value = "linear"; easing().fire("change");
  assert.equal("ease" in ed.clip("c1").kfs[0], false, "linear is stored as no curve");
  ed.frame = 110; ed.update(["inspector"]);
  assert.equal(easing(), undefined, "past the last key nothing moves on");
  assert.ok(root.textContent.includes("Easing: put the playhead between two keys"));
  // A preset writes its curves
  ed.applyPreset("c1", "slide_in");
  assert.equal(ed.clip("c1").kfs[0].ease, "ease_out");
  // Pose keys: the same, through setEase on the clip's poses; the same curve again is no new step
  ed.commit(d => { const c = d.clips.find(x => x.id === "c1"); c.poses = [{ f: 0, pose: "rest" }, { f: 20, pose: "rest" }]; });
  ed.setEase("c1", "poses", 0, "hold");
  assert.equal(ed.clip("c1").poses[0].ease, "hold");
  const steps = ed.past.length;
  ed.setEase("c1", "poses", 0, "hold");
  assert.equal(ed.past.length, steps);
});

test("cut out characters: the bin's scissors and the Inspector's button, the boxes found, drawing, removing, a grid, and the pictures added", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  toasts.length = 0;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const modal = () => root.querySelector("#ed-modal");
  const button = (where, text) => where().querySelectorAll("button").find(b => b.textContent === text);
  const origApi = ctx.api;
  let sent = null;
  ctx.api = async (method, url, body, isForm) => {
    if (method === "GET" && url === "/api/projects/x/editor/sheet/bg") return { width: 1920, height: 1080, background: "plain", boxes: [[100, 100, 400, 800], [700, 120, 380, 760]] };
    if (method === "GET" && url === "/api/projects/x/editor/sheet/rover") return { width: 800, height: 600, background: "transparent", boxes: [] };
    if (method === "POST" && url === "/api/projects/x/editor/sheet") {
      sent = structuredClone(body); server.rev += 1;
      const added = Object.fromEntries(body.boxes.map((b, k) => [`cut${k + 1}`, { kind: "image", file: `editor/media/cut${k + 1}.png`, name: `Mars landscape · ${k + 1}`,
        width: b[2], height: b[3], alpha: true, meta: "Transparent PNG · cut from Mars landscape", prov: { text: "AI-generated · fal.ai · cut from Mars landscape" } }]));
      server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, ...added } };
      return { ...payloadFor(server.doc), assets: Object.keys(added) };
    }
    return origApi(method, url, body, isForm);
  };
  try {
    // The bin: scissors on pictures only
    const cuts = root.querySelectorAll("button.ed-cut");
    assert.equal(cuts.length, 2, "the two pictures (not the clip, the sounds or the title) can be cut");
    assert.equal(cuts[0].attrs["aria-label"], "Cut out characters from Mars landscape");
    cuts[0].click();
    await settle();
    const m = ed.modal;
    assert.equal(m.kind, "sheet");
    assert.ok(modal().textContent.includes("Cut out characters from Mars landscape"));
    assert.ok(modal().textContent.includes("Found 2 characters on the plain background"));
    assert.equal(modal().querySelectorAll(".ed-sheet-box").length, 2);
    assert.equal(modal().querySelectorAll(".ed-sheet-box")[0].attrs.style, "left:5.208%;top:9.259%;width:20.833%;height:74.074%");
    assert.ok(!button(modal, "Add 2 pictures").hasAttribute("disabled"));
    // Drawing a box: the stage is 1000×500 on screen for a 1920×1080 picture
    const stage = m.stage;
    stage.fire("pointerdown", { clientX: 600, clientY: 100, pointerId: 1 });
    stage.fire("pointermove", { clientX: 800, clientY: 400, pointerId: 1 });
    assert.equal(modal().querySelectorAll(".ed-sheet-box.drawing").length, 1, "the box being drawn shows");
    stage.fire("pointerup", { pointerId: 1 });
    assert.deepEqual(m.boxes[2], [1152, 216, 384, 648]);
    assert.strictEqual(modal().querySelector(".ed-sheet-stage"), stage, "re-rendering keeps the stage");
    assert.equal(modal().querySelectorAll(".ed-sheet-box.drawing").length, 0);
    assert.ok(button(modal, "Add 3 pictures"));
    stage.fire("pointerdown", { clientX: 10, clientY: 10, pointerId: 1 });
    stage.fire("pointerup", { pointerId: 1 });
    assert.equal(m.boxes.length, 3, "a click is not a box");
    // The remove button takes one away
    modal().querySelectorAll(".ed-sheet-x")[0].click();
    assert.deepEqual(m.boxes.map(b => b[0]), [700, 1152]);
    // A grid replaces the boxes: 2 rows of 3; more than 24 is refused
    button(modal, "Lay a grid").click();
    assert.deepEqual(m.boxes, [[0, 0, 640, 540], [640, 0, 640, 540], [1280, 0, 640, 540], [0, 540, 640, 540], [640, 540, 640, 540], [1280, 540, 640, 540]]);
    m.rows = 5; m.cols = 6; button(modal, "Lay a grid").click();
    assert.ok(m.error.includes("At most 24") && m.boxes.length === 6);
    m.rows = 1; m.cols = 2; button(modal, "Lay a grid").click();
    assert.equal(m.boxes.length, 2);
    assert.equal(m.error, null);
    // Detect again brings the server's boxes back
    button(modal, "Detect again").click();
    await settle();
    assert.deepEqual(m.boxes, [[100, 100, 400, 800], [700, 120, 380, 760]]);
    // Add: the boxes and the background choice go to the server; the pictures join Project media and the sheet stays
    assert.equal(button(modal, "Clear the plain colour").attrs["aria-pressed"], "true", "an opaque sheet clears its plain background by default");
    await ed.cutSheet();
    assert.deepEqual(sent, { source: "bg", boxes: [[100, 100, 400, 800], [700, 120, 380, 760]], clear_bg: true });
    assert.equal(ed.modal, null);
    assert.ok(ed.doc.assets.cut1 && ed.doc.assets.cut2 && ed.doc.assets.bg);
    assert.ok(toasts.at(-1).includes("2 pictures added to Project media"));
    assert.ok(root.querySelector(".ed-bin-list").textContent.includes("Mars landscape · 2"));
    // Kept, nothing is cleared
    cuts[0].click();
    await settle();
    button(modal, "Keep it").click();
    assert.equal(ed.modal.bg, "keep");
    await ed.cutSheet();
    assert.equal(sent.clear_bg, false);
    // The Inspector: a transparent sheet where nothing was found, with no background to clear
    ed.sel = "c1"; ed.update(["inspector"]);
    button(() => root.querySelector("#ed-inspector"), "Cut out characters…").click();
    await settle();
    assert.equal(ed.modal.source, "rover");
    assert.ok(modal().textContent.includes("No characters were found"));
    assert.ok(button(modal, "Add 0 pictures").hasAttribute("disabled"));
    assert.equal(button(modal, "Keep it"), undefined, "a transparent sheet has no background to deal with");
    button(modal, "Close").click();
    assert.equal(ed.modal, null);
  } finally { ctx.api = origApi; }
});

test("cut out characters with AI: the choice on a busy sheet, the estimate per box, the job and the pictures it adds", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  toasts.length = 0; server.setup = {};
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const modal = () => root.querySelector("#ed-modal");
  const button = (where, text) => where().querySelectorAll("button").find(b => b.textContent === text);
  const origApi = ctx.api;
  const estimates = [];
  ctx.api = async (method, url, body, isForm) => {
    if (method === "GET" && url === "/api/projects/x/editor/sheet/bg") return { width: 1920, height: 1080, background: "busy", boxes: [] };
    if (method === "POST" && url === "/api/projects/x/estimate" && body.action === "editor_cut_sheet") {
      estimates.push(body);
      return { items: [{ service: "fal.ai", what: `remove the background of ${body.count} pictures`, usd: 0.01 * body.count }], usd: 0.01 * body.count, text: "x", spent: 0.42 };
    }
    if (method === "POST" && url === "/api/projects/x/jobs" && body.action === "editor_cut_sheet") {   // the pictures join the document, marked with the job
      server.jobN = (server.jobN || 0) + 1;
      server.job = { id: `job${server.jobN}`, action: body.action, status: "running", stage: { name: "Removing the background of picture 1 of 2", step: 1, of: 2 }, request: structuredClone(body) };
      server.rev += 1;
      const added = Object.fromEntries(body.boxes.map((b, k) => [`${server.job.id}-c${k + 1}`, { kind: "image", file: `editor/media/${server.job.id}-c${k + 1}.png`,
        name: `Mars landscape · ${k + 1}`, width: b[2], height: b[3], alpha: true, meta: "Transparent PNG · cut from Mars landscape · background removed",
        prov: { text: "AI-generated · fal.ai · cut from Mars landscape · background removed (fal.ai)", cut: { from: "bg", box: b }, cutout: { job: server.job.id, from: "bg", model: "fal-ai/birefnet" } } }]));
      server.doc = { ...server.doc, rev: server.rev, assets: { ...server.doc.assets, ...added } };
      return server.job;
    }
    return origApi(method, url, body, isForm);
  };
  try {
    ctx.status.settings = { AI_REMOVE_BG_MODEL: "fal-ai/birefnet" };
    root.querySelectorAll("button.ed-cut")[0].click();
    await settle();
    const m = ed.modal;
    assert.ok(modal().textContent.includes("The background is not one plain colour"));
    assert.equal(m.bg, "ai", "a busy sheet turns to AI when fal.ai is set up");
    assert.ok(button(modal, "Clear the plain colour").hasAttribute("disabled"), "a busy background has no plain colour to clear");
    assert.ok(modal().textContent.includes("fal.ai (fal-ai/birefnet)"));
    assert.ok(button(modal, "Confirm … and add 0 pictures").hasAttribute("disabled"));
    assert.equal(estimates.length, 0, "no boxes, nothing to estimate");
    // A grid of 1 × 2: the estimate for 2 boxes, asked once
    m.rows = 1; m.cols = 2; button(modal, "Lay a grid").click();
    await settle();
    assert.deepEqual(estimates, [{ action: "editor_cut_sheet", source: "bg", count: 2 }]);
    assert.ok(modal().textContent.includes("Spent in this project: $0.42"));
    assert.ok(!button(modal, "Confirm $0.02 and add 2 pictures").hasAttribute("disabled"));
    ed.update(["modal"]);
    await settle();
    assert.equal(estimates.length, 1, "the same count is not asked again");
    // Keep it: no price; back to AI
    button(modal, "Keep it").click();
    assert.ok(button(modal, "Add 2 pictures"));
    button(modal, "Remove with AI").click();
    // The job: the dialog follows it, then the pictures join Project media and the dialog closes
    const done = ed.cutSheet();
    await settle();
    assert.deepEqual(server.job.request, { action: "editor_cut_sheet", source: "bg", boxes: [[0, 0, 960, 1080], [960, 0, 960, 1080]] });
    assert.ok(button(modal, "Cutting out…").hasAttribute("disabled"));
    assert.ok(!button(modal, "Close").hasAttribute("disabled"), "the dialog can be closed while the job runs");
    await done;
    assert.equal(ed.modal, null);
    assert.ok(ed.doc.assets[`${server.job.id}-c1`] && ed.doc.assets[`${server.job.id}-c2`] && ed.doc.assets.bg);
    assert.ok(toasts.at(-1).includes("2 pictures cut out and added to Project media"));
    assert.ok(root.querySelector(".ed-bin-list").textContent.includes("Mars landscape · 2"));
    // A failed job keeps the dialog open with the reason
    root.querySelectorAll("button.ed-cut")[0].click();
    await settle();
    ed.modal.boxes = [[0, 0, 500, 500], [500, 0, 500, 500]];
    ed.update(["modal"]);
    await settle();
    const wrapped = ctx.api;
    ctx.api = async (method, url, body, isForm) => {   // the second box fails; the first was added
      const r = await wrapped(method, url, body, isForm);
      if (method === "POST" && url.endsWith("/jobs")) {
        r.fail = true; r.error = "Picture 2 of 2 could not be cut out (RuntimeError: gone); the 1 before it was added to Project media";
        delete server.doc.assets[`${r.id}-c2`];
      }
      return r;
    };
    await ed.cutSheet();
    ctx.api = wrapped;
    assert.equal(ed.modal.phase, "form");
    assert.ok(ed.modal.error.includes("the 1 before it was added") && modal().textContent.includes("the 1 before it was added"));
    assert.ok(ed.modal.error.endsWith("Project media. The box already cut out was taken off; Confirm cuts out the rest."));
    assert.deepEqual(ed.modal.boxes, [[500, 0, 500, 500]], "Confirm again pays only for the box still to do");
    await settle();
    assert.ok(button(modal, "Confirm $0.01 and add 1 picture"), "the estimate follows the boxes left");
    // Without fal.ai set up, AI cannot be chosen and a busy sheet keeps its background
    ed.modal = null;
    ed.payload.setup = { generate: ["Add FAL_KEY to .env."] };
    root.querySelectorAll("button.ed-cut")[0].click();
    await settle();
    assert.equal(ed.modal.bg, "keep");
    assert.ok(button(modal, "Remove with AI").hasAttribute("disabled"));
    button(modal, "Close").click();
    assert.equal(ed.modal, null);
  } finally { ctx.api = origApi; delete ctx.status.settings; }
});

test("walkthrough fixes: the bin lists the newest first, several files import at once into the bin only, Assemble ticks the pictures of one size, Play decodes ahead, and finished exports open from the Export dialog", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  server.doc.assets.bg.added = "2026-12-03T10:00:00"; server.doc.assets.rover.added = "2026-12-03T12:00:00"; server.doc.assets.clip.added = "2026-12-03T12:00:00";
  server.doc.assets.p2 = { kind: "image", file: "editor/media/p2.png", name: "Arm.png", width: 800, height: 600, alpha: true, meta: "Transparent PNG", added: "2026-12-03T09:00:00" };
  server.doc.assets.lone = { kind: "image", file: "editor/media/lone.png", name: "Hat.png", width: 300, height: 300, alpha: true, meta: "Transparent PNG" };
  server.job = { request: { layout: "9:16", captions: true } };
  toasts.length = 0;
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  // The bin: the newest first, a tie in the document's order, the unstamped last, then Title
  assert.deepEqual(ed.binItems().map(x => x.name), ["Rover drawing.png", "Olympus Mons", "Mars landscape", "Arm.png", "Narration · scene 1", "calm", "Hat.png", "Title"]);
  // Import: the input takes several files; two at once only join the bin
  const input = root.querySelector("#ed-bin").querySelectorAll("input").find(i => i.attrs.type === "file");
  assert.ok(input.hasAttribute("multiple"));
  const origApi = ctx.api;
  let posts = 0;
  ctx.api = async (method, url, body, isForm) => { if (method === "POST" && url.endsWith("/media")) posts++; return origApi(method, url, body, isForm); };
  try {
    const before = ed.doc.clips.length;
    await ed.importFiles([{ name: "a.png" }, { name: "b.png" }]);
    assert.equal(posts, 2);
    assert.equal(ed.doc.clips.length, before, "a batch does not stack clips at the playhead");
    assert.ok(toasts.at(-1).includes("2 of 2 files added to Project media"));
    await ed.importFiles([{ name: "c.png" }]);
    assert.equal(ed.doc.clips.length, before + 1, "one file still lands on the timeline");
  } finally { ctx.api = origApi; }
  // Assemble: the two 800×600 transparent pictures are ticked, the lone 300×300 one is not
  ed.openRig();
  assert.deepEqual(Object.keys(ed.modal.picked).filter(k => ed.modal.picked[k]).sort(), ["p2", "rover"]);
  assert.ok(ed.modal.why.includes("the 2 transparent pictures of 800×600"));
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Assemble from 2 parts"));
  ed.modal = null; ed.update(["modal"]);
  // Play warms the pictures ahead: the images of the clips in the next ten seconds are created and decoded
  let decoded = 0;
  Image.prototype.decode = function () { decoded++; return Promise.resolve(); };
  try {
    ed.frame = 0;
    ed.warm(0, 300);
    assert.ok(decoded >= 1, "the background's picture was decoded ahead");
    const again = decoded;
    ed.warm(0, 300);
    assert.equal(decoded, again, "each picture is decoded once");
  } finally { delete Image.prototype.decode; }
  // The Export dialog lists the finished exports and opens one
  ed.openExport();
  await settle();
  const modal = root.querySelector("#ed-modal");
  assert.ok(modal.textContent.includes("Finished exports") && modal.textContent.includes("Export r9 · 00:20:00 · 9:16 · captions"));
  modal.querySelectorAll("button").find(b => b.textContent === "Open").click();
  assert.equal(ed.modal.phase, "done");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Export r9 is ready"));
  assert.ok(root.querySelector("#ed-modal").textContent.includes("00:20:00"), "the summary is the export's own length");
  assert.ok(root.querySelector("#ed-modal").querySelectorAll("button").some(b => b.textContent === "Publish to YouTube"));
  // Back in an edit exported before (the server says how many it has): the bar opens the newest one at once
  ed.modal = null; server.exported = 1;
  ed.setPayload(await api("GET", "/api/projects/x/editor")); ed.render();
  root.querySelector("#ed-bar").querySelectorAll("button").find(b => b.textContent === "Last export").click();
  await settle();
  assert.equal(ed.modal.phase, "done");
  assert.ok(root.querySelector("#ed-modal").textContent.includes("Export r9 is ready"));
  server.exported = 0;
});

test("find characters with AI: a busy sheet offers one Remove background of the whole sheet, priced; the dialog then moves to the transparent sheet with its figures found", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  toasts.length = 0; server.setup = {}; server.estimates = [];
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const modal = () => root.querySelector("#ed-modal");
  const button = (where, text) => where().querySelectorAll("button").find(b => b.textContent === text);
  const origApi = ctx.api;
  ctx.api = async (method, url, body, isForm) => {
    if (method === "GET" && url === "/api/projects/x/editor/sheet/bg") return { width: 1920, height: 1080, background: "busy", boxes: [] };
    if (method === "GET" && url.startsWith("/api/projects/x/editor/sheet/") && url.endsWith("-cut")) return { width: 1920, height: 1080, background: "transparent", boxes: [[100, 100, 400, 800], [700, 120, 380, 760]] };
    return origApi(method, url, body, isForm);
  };
  try {
    root.querySelectorAll("button.ed-cut")[0].click();
    await settle();
    const m = ed.modal;
    assert.deepEqual(server.estimates.filter(e => e.action === "editor_remove_bg"), [{ action: "editor_remove_bg", source: "bg" }], "the whole-sheet price is asked once");
    assert.ok(button(modal, "Find with AI · $0.01") && !button(modal, "Find with AI · $0.01").hasAttribute("disabled"));
    assert.ok(modal().textContent.includes("cuts the whole sheet out of its background in one request"));
    const done = ed.findSheetWithAi(m);
    await settle();
    assert.deepEqual(server.job.request, { action: "editor_remove_bg", source: "bg" });
    assert.ok(modal().textContent.includes("Cutting the sheet out of its background…"), "the dialog follows the job");
    await done;
    const cut = `${server.job.id}-cut`;
    assert.equal(ed.modal.source, cut, "the dialog moved to the cut-out sheet");
    assert.ok(ed.doc.assets[cut] && ed.doc.assets[cut].alpha);
    assert.equal(ed.modal.bg, "keep");
    assert.equal(modal().querySelectorAll(".ed-sheet-box").length, 2);
    assert.ok(modal().textContent.includes("Found 2 characters on the transparent sheet"));
    assert.equal(button(modal, "Find with AI · $0.01"), undefined, "a transparent sheet has nothing to find with AI");
    assert.ok(button(modal, "Add 2 pictures"));
    // A transparent sheet imported as such never offers it, and a busy sheet without fal.ai neither
    ed.modal = null;
    ed.payload.setup = { generate: ["Add FAL_KEY to .env."] };
    root.querySelectorAll("button.ed-cut")[0].click();
    await settle();
    assert.equal(ed.modal.source, "bg");
    assert.equal(modal().querySelectorAll("button").filter(b => b.textContent.startsWith("Find with AI")).length, 0);
    button(modal, "Close").click();
  } finally { ctx.api = origApi; }
});

test("a flip-book: pictures ticked in order become one picture that shows them in turn at a rate, in the preview and the Inspector", async () => {
  server.rev = 0; server.doc = null; server.calls = [];
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  const { flipPicture } = await import("../editor.js");
  const cuts = () => root.querySelector("#ed-bin").querySelectorAll("button.ed-cut").length;
  assert.equal(cuts(), 2, "the two pictures of the bin offer Cut out characters");
  ed.openFlip();
  assert.equal(ed.modal.kind, "flip");
  const dialog = () => root.querySelector("#ed-modal").textContent;
  assert.ok(dialog().includes("Tick at least two pictures") && dialog().includes("pictures a second"), dialog());
  const boxes = () => root.querySelector("#ed-modal").querySelectorAll("input").filter(i => i.attrs.type === "checkbox").length;
  assert.equal(boxes(), 2, "every single picture is offered");
  ed.toggleFlipPicture("rover");
  ed.toggleFlipPicture("bg");
  assert.deepEqual(ed.modal.order, ["rover", "bg"]);
  assert.ok(dialog().includes("Make from 2 pictures"));
  ed.toggleFlipPicture("rover");
  assert.deepEqual(ed.modal.order, ["bg"], "unticking takes a picture out of the order");
  ed.toggleFlipPicture("rover");
  ed.modal.rate = 15;
  ed.frame = 500;
  await ed.makeFlip();
  const call = server.calls.find(([m, path]) => m === "POST" && path === "/flip");
  assert.deepEqual(call[2], { name: "Flip-book", pictures: ["bg", "rover"], rate: 15 });
  const id = ed.sel, c = ed.clip(id);
  assert.ok(c && c.track === "char" && c.asset === "flip1" && c.start === 500 && c.len === 90, "the flip-book is added at the playhead as a character and selected");
  assert.equal(ed.modal, null);
  assert.ok(toasts.at(-1).includes("made from 2 pictures"), toasts.at(-1));
  const a = ed.doc.assets.flip1;
  assert.deepEqual([0, 1, 2, 3, 4, 5].map(f => flipPicture(a, f)), ["bg", "bg", "rover", "rover", "bg", "bg"], "15 a second: two frames each");
  assert.equal(flipPicture(ed.doc.assets.rover, 7), null, "a plain picture is not flipped");
  // The preview asks for this frame's picture
  const seen = [], orig = ed.source.bind(ed);
  ed.source = aid => { seen.push(aid); return orig(aid); };
  ed.frame = 502; ed.paint();
  assert.ok(seen.includes("rover") && !seen.includes("bg"), `frame 2 of the clip shows the second picture (${seen})`);
  seen.length = 0;
  ed.frame = 504; ed.paint();
  assert.ok(seen.includes("bg") && !seen.includes("rover"), `frame 4 shows the first again (${seen})`);
  ed.source = orig;
  // The Inspector: the rate, and what takes one picture is off
  const insp = () => root.querySelector("#ed-inspector").textContent;
  ed.update(["inspector"]);
  assert.ok(insp().includes("Flip-book") && insp().includes("15/s") && insp().includes("Picture 1 is at the playhead"), insp());
  const buttons = root.querySelector("#ed-inspector").querySelectorAll("button");
  assert.ok(buttons.find(b => b.textContent === "Save to library").hasAttribute("disabled"), "a flip-book is not saved as a character");
  assert.ok(!buttons.some(b => b.textContent.startsWith("Cut out characters")) && !buttons.some(b => b.textContent.startsWith("Remove background")), "the picture tools are off");
  ed.lastCommit = 0;
  ed.setFlipRate("flip1", 10);
  assert.equal(ed.doc.assets.flip1.rate, 10);
  assert.equal(ed.doc.assets.flip1.meta, "Flip-book · 2 pictures · 10/s");
  assert.equal(flipPicture(ed.doc.assets.flip1, 3), "rover", "10 a second: three frames each");
  ed.undo();
  assert.equal(ed.doc.assets.flip1.rate, 15, "the rate is one undo step");
  assert.ok(ed.clip(id), "and the clip stays");
  // The bin and Assemble character treat it as one picture that is not cut up or made a part
  assert.equal(cuts(), 2, "the flip-book offers no Cut out characters");
  ed.openRig();
  assert.equal(boxes(), 2, "a flip-book cannot be a part");
  ed.modal = null; ed.update(["modal"]);
  await ed.unmount();
});

test("narrate with AI: typed text is estimated in characters, read by ElevenLabs through a job, and lands on Narration at the playhead with its word timings", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.setup = {};
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  ed.openNarrate();
  assert.equal(ed.modal.kind, "nar");
  const dialog = () => root.querySelector("#ed-modal").textContent;
  assert.ok(dialog().includes("Narrate with AI") && dialog().includes("Type the narration first") && dialog().includes("Nothing typed yet"), dialog());
  ed.modal.text = "  Mars looks red from Earth   because its dust is rusty. ";
  await ed.estimateNar();
  const est = server.estimates.filter(e => e.action === "editor_narrate");
  assert.deepEqual(est.at(-1), { action: "editor_narrate", text: "Mars looks red from Earth because its dust is rusty." }, "the text goes tidied");
  assert.ok(dialog().includes("52 characters") && dialog().includes("Confirm $0.02 and narrate"), dialog());
  ed.frame = 120;
  ed.modal.name = "Rusty dust";
  await ed.runNarrate();
  const call = server.calls.find(([m, url, body]) => m === "POST" && url === "/api/projects/x/jobs" && body && body.action === "editor_narrate");
  assert.deepEqual(call[2], { action: "editor_narrate", text: "Mars looks red from Earth because its dust is rusty.", name: "Rusty dust" });
  assert.equal(ed.modal, null, "the dialog closes when the narration is in");
  const c = ed.clip(ed.sel);
  assert.ok(c && c.track === "nar" && c.start === 120 && c.len === 90 && c.asset.endsWith("-nar") && c.vol === 80, JSON.stringify(c));
  assert.ok(ed.mouths[c.asset], "its word timings came with the payload, for a speaking character");
  assert.ok(toasts.at(-1).includes("Narration added at the playhead"), toasts.at(-1));
  ed.update(["inspector"]);
  assert.ok(root.querySelector("#ed-inspector").textContent.includes("Says: Mars looks red"), "the Inspector shows what it says");
  // Without ElevenLabs set up the dialog says what to add and will not start
  server.setup = { narrate: ["Add your ElevenLabs API key (ELEVENLABS_API_KEY) to .env."] };
  await ed.openEditor();
  ed.openNarrate();
  ed.modal.text = "Hello";
  await ed.estimateNar();
  assert.ok(dialog().includes("ELEVENLABS_API_KEY"), dialog());
  const confirm = root.querySelector("#ed-modal").querySelectorAll("button").find(b => b.textContent.startsWith("Confirm"));
  assert.ok(confirm && confirm.hasAttribute("disabled"), "Confirm is off until ElevenLabs is set up");
  server.setup = {};
  ed.modal = null; ed.update(["modal"]);
  await ed.unmount();
});

test("word timings for an imported sound: a narration clip without them offers Find the word timings, estimated first; the job gives the sound its mouth track and captions under the clip", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.setup = {};
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  const insp = () => root.querySelector("#ed-inspector").textContent;
  const button = () => root.querySelector("#ed-inspector").querySelectorAll("button").find(b => b.textContent.startsWith("Find the word timings"));
  ed.sel = "n1"; ed.update(["inspector"]);
  assert.ok(!button(), "the pipeline's narration has its timings already");
  ed.sel = "m1"; ed.update(["inspector"]);
  assert.ok(!button(), "a sound on Music is not offered timings");
  ed.setTrack("m1", "nar");
  ed.update(["inspector"]);
  assert.ok(button(), "an imported sound on Narration without timings is");
  button().click();
  assert.equal(ed.modal.kind, "align");
  await settle();
  const dialog = () => root.querySelector("#ed-modal").textContent;
  assert.ok(dialog().includes("Find the word timings") && dialog().includes("calm") && dialog().includes("Confirm $0.01 and transcribe"), dialog());
  assert.deepEqual(server.estimates.filter(e => e.action === "editor_align").at(-1), { action: "editor_align", source: "m1" });
  await ed.runAlign();
  const call = server.calls.find(([m, url, body]) => m === "POST" && url === "/api/projects/x/jobs" && body && body.action === "editor_align");
  assert.deepEqual(call[2], { action: "editor_align", source: "m1", captions: true });
  assert.equal(ed.modal, null, "the dialog closes when the timings are in");
  assert.ok(ed.mouths.m1 && ed.doc.assets.m1.align, "the sound has its mouth track now");
  const caps = ed.doc.clips.filter(c => c.track === "cap" && c.link === "m1");
  assert.equal(caps.length, 1, "the words became a caption linked to the clip");
  assert.ok(toasts.at(-1).includes("has its word timings and 1 caption"), toasts.at(-1));
  ed.update(["inspector"]);
  assert.ok(!button() && insp().includes("Heard: Calm music has no words."), "the Inspector shows what was heard and offers no second transcription");
  await ed.unmount();
});

test("solo and flip horizontal: the S on a sound track hears only that track and, pressed again, every track; Flip horizontal in Effects mirrors a picture in the preview", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const solos = () => [...root.querySelectorAll("button.ed-solo")];
  assert.equal(solos().length, 3, "one S per sound track, beside its M");
  solos()[0].click();
  assert.deepEqual(ed.doc.muted, { nar: false, sfx: true, mus: true }, "Narration alone");
  assert.ok(solos()[0].className.includes("on") && !solos()[2].className.includes("on"), "the S of the track alone is lit");
  solos()[2].click();
  assert.deepEqual(ed.doc.muted, { nar: true, sfx: true, mus: false }, "Music alone instead");
  solos()[2].click();
  assert.deepEqual(ed.doc.muted, { nar: false, sfx: false, mus: false }, "pressed on the track alone: every track is heard again");
  ed.undo();
  assert.deepEqual(ed.doc.muted, { nar: true, sfx: true, mus: false }, "one undo step each");
  // Flip horizontal: in the Effects of a picture clip, not of a title; the preview mirrors the picture about its centre
  ed.sel = "c1"; ed.frame = 60; ed.update(["inspector", "preview"]);
  const flipBox = () => { const lab = [...root.querySelector("#ed-inspector").querySelectorAll("label")].find(l => l.textContent.includes("Flip horizontal")); return lab && lab.querySelector("input"); };
  assert.ok(flipBox() && !flipBox().checked, "the checkbox, off");
  const drawn = () => root.querySelector("canvas.ed-paint").drawn || [];
  const rover = ed.source("rover");
  rover.img.complete = true; rover.img.naturalWidth = 800; rover.img.naturalHeight = 600;
  ed.update(["preview"]);
  assert.ok(drawn().some(c => c[0] === "drawImage"), "the character is painted once its picture is ready");
  assert.ok(!drawn().some(c => c[0] === "scale" && c[1] === -1), "unflipped: drawn as it is");
  flipBox().checked = true; flipBox().fire("change");
  assert.equal(ed.clip("c1").flip, true);
  ed.update(["preview"]);
  assert.ok(drawn().some(c => c[0] === "scale" && c[1] === -1 && c[2] === 1), "flipped: the picture is mirrored");
  ed.undo();
  assert.ok(!ed.clip("c1").flip, "one undo step");
  ed.sel = "t1"; ed.update(["inspector"]);
  assert.ok(!flipBox(), "a title has no Flip horizontal");
  await ed.unmount();
});

test("overlapping clips told apart: lanes front to back, a strip colour and a thumbnail per picture, name tags on the canvas, and a click on the selected layer reaching the one beneath", async () => {
  const second = { id: "c2", track: "char", asset: "rover", name: "Second rover", start: 100, len: 100, in: 0, x: 50, y: 66, scale: 100, rot: 0, op: 100, kfs: [] };
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: [...structuredClone(clips), second] };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  // Lanes: c2 comes later in the document, so it is drawn in front and takes the top lane; c1 sits beneath it
  const { lanes, count } = laneLayout(ed.doc.clips.filter(c => c.track === "char"));
  assert.deepEqual([lanes.c2, lanes.c1, count], [0, 1, 2]);
  assert.equal(laneLayout([]).count, 1, "an empty track is one lane");
  assert.deepEqual(laneLayout([{ id: "a", start: 0, len: 10 }, { id: "b", start: 10, len: 10 }]).lanes, { a: 0, b: 0 }, "clips that meet do not overlap");
  const rows = root.querySelectorAll(".ed-row"), heads = root.querySelectorAll(".ed-head");
  assert.ok(rows[1].getAttribute("style").includes("--lanes:2") && rows[0].getAttribute("style").includes("--lanes:1"), "the Characters row has two lanes");
  assert.ok(heads[1].getAttribute("style").includes("--lanes:2"), "its head grows with it");
  const clipEl = name => root.querySelectorAll(".ed-clip").find(el => el.getAttribute("title") === name);
  assert.ok(clipEl("Rover drawing.png").getAttribute("style").includes("--lane:1") && clipEl("Second rover").getAttribute("style").includes("--lane:0"));
  // A strip in the asset's colour and a thumbnail of the picture; a title has neither; a sound has the strip only
  assert.equal(assetColor("rover"), `hsl(${assetHue("rover")} 65% 48%)`);
  assert.notEqual(assetHue("rover"), assetHue("bg"));
  assert.ok(clipEl("Rover drawing.png").querySelector(".ed-clip-strip").getAttribute("style").includes(assetColor("rover")));
  assert.equal(clipEl("Rover drawing.png").querySelector("img.ed-thumb").getAttribute("src"), "/files/x/editor/media/rover.png?v=1");
  assert.ok(!clipEl("Title").querySelector(".ed-thumb") && !clipEl("Title").querySelector(".ed-clip-strip"));
  assert.ok(clipEl("calm").querySelector(".ed-clip-strip") && !clipEl("calm").querySelector(".ed-thumb"));
  // The canvas: a name tag on every layer; a point inside both rovers lists the front one first
  ed.frame = 150; ed.update(["preview"]);
  assert.deepEqual(root.querySelectorAll(".ed-tag").map(t => t.textContent), ["Rover drawing.png", "Second rover"]);
  assert.ok(root.querySelectorAll(".ed-hit")[1].getAttribute("style").includes(`--tone:${assetColor("rover")}`), "the layer carries its colour");
  const [W, H] = ed.size();
  assert.deepEqual(ed.layersAt(W / 2, H * 0.66).map(c => c.id), ["c2", "c1"]);
  assert.deepEqual(ed.layersAt(10, 10), [], "nothing in the corner");
  // A click on the layer already selected selects the one beneath, and round again
  ed.sel = "c2";
  assert.equal(ed.selectBeneath("c2", W / 2, H * 0.66), true);
  assert.equal(ed.sel, "c1", "the layer beneath");
  ed.selectBeneath("c1", W / 2, H * 0.66);
  assert.equal(ed.sel, "c2", "round again");
  assert.equal(ed.selectBeneath("c2", 10, 10), false, "nothing to reach outside the stack");
  await ed.unmount();
});

test("layer order: Bring forward and Send back past the layers at the playhead, the stack listed front to back, and the other layers dimmed while editing", async () => {
  const second = { id: "c2", track: "char", asset: "rover", name: "Second rover", start: 100, len: 100, in: 0, x: 50, y: 66, scale: 100, rot: 0, op: 100, kfs: [] };
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: [...structuredClone(clips), second] };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const insp = () => root.querySelector("#ed-inspector");
  const buttons = () => Object.fromEntries(["Bring forward", "Send back"].map(t => [t, insp().querySelectorAll("button").find(b => b.textContent === t)]));
  ed.sel = "c1"; ed.frame = 150; ed.update();
  assert.deepEqual(ed.stackAt(ed.clip("c1")).map(c => c.id), ["c2", "c1"], "front to back");
  assert.deepEqual(insp().querySelectorAll(".ed-layer").map(b => [b.textContent, b.className.includes("on")]), [["Second rover", false], ["Rover drawing.png", true]]);
  assert.ok(!buttons()["Bring forward"].hasAttribute("disabled") && buttons()["Send back"].hasAttribute("disabled"), "at the back: only forward");
  assert.equal(ed.reorder("c1", -1), false);
  assert.equal(ed.reorder("c1", 1), true);
  assert.deepEqual(ed.doc.clips.filter(c => c.track === "char").map(c => c.id), ["c2", "c1"], "c1 now follows c2 in the document");
  assert.deepEqual(ed.stackAt(ed.clip("c1")).map(c => c.id), ["c1", "c2"], "so it is in front");
  assert.ok(buttons()["Bring forward"].hasAttribute("disabled") && !buttons()["Send back"].hasAttribute("disabled"), "at the front: only back");
  assert.equal(laneLayout(ed.doc.clips.filter(c => c.track === "char")).lanes.c1, 0, "and takes the top lane");
  ed.undo();
  assert.deepEqual(ed.doc.clips.filter(c => c.track === "char").map(c => c.id), ["c1", "c2"], "one undo step");
  assert.deepEqual(ed.doc.clips.map(c => c.id).filter(id => !["c1", "c2"].includes(id)), clips.map(c => c.id).filter(id => id !== "c1"), "the other tracks' clips keep their places");
  // the stack list selects; off the clip the buttons rest
  insp().querySelectorAll(".ed-layer")[0].click();
  assert.equal(ed.sel, "c2");
  ed.sel = "c1"; ed.frame = 20; ed.update();
  assert.ok(insp().textContent.includes("Move the playhead onto the clip") && buttons()["Bring forward"].hasAttribute("disabled"));
  assert.equal(ed.canReorder("t1", 1), false, "a title alone cannot move");
  assert.equal(ed.canReorder("n1", 1), false, "a sound has no layer order");
  // Dim the other layers: preview only, never saved
  ed.frame = 150; ed.update();
  const dim = insp().querySelectorAll("label").find(l => l.textContent.includes("Dim the other layers")).querySelector("input");
  dim.checked = true; dim.fire("change");
  assert.equal(ed.isolate, true);
  assert.deepEqual([ed.layerAlpha(ed.clip("c2")), ed.layerAlpha(ed.clip("c1")), ed.layerAlpha(ed.clip("b1"))], [0.25, 1, 1]);
  assert.ok(!("isolate" in ed.doc));
  ed.isolate = false;
  assert.equal(ed.layerAlpha(ed.clip("c2")), 1);
  await ed.unmount();
});

test("motion path: the selected layer's keyframes traced on the canvas with a dot each, a dot dragged moves its keyframe and clicked goes to its frame, and Draw a path writes keyframes from clicks and a freehand stroke", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const drawn = () => root.querySelector("canvas.ed-paint").drawn || [];
  const dots = () => root.querySelectorAll(".ed-kfdot");
  const box = () => root.querySelector(".ed-canvas");
  const section = () => root.querySelector("#ed-inspector").querySelectorAll(".ed-section").find(s => s.textContent.includes("Motion path"));
  const button = label => section().querySelectorAll("button").find(b => b.textContent.startsWith(label));
  let move, up;
  globalThis.addEventListener = (t, fn) => { if (t === "mousemove") move = fn; if (t === "mouseup") up = fn; };
  ed.sel = "c1"; ed.frame = 100; ed.update();
  assert.equal(dots().length, 0, "no keyframes: no dots");
  assert.ok(section().textContent.includes("No keyframes yet"));
  assert.ok(!drawn().some(c => c[0] === "lineTo"), "and no line");
  ed.applyPreset("c1", "slide_in");   // keys at 0 (x -30) and 20 (x 50), both at y 66
  assert.deepEqual(dots().map(d => d.getAttribute("style").split(";").slice(0, 2)), [["left:-30%", "top:66%"], ["left:50%", "top:66%"]]);
  const line = drawn().filter(c => c[0] === "moveTo" || c[0] === "lineTo").map(c => [c[0], Math.round(c[1]), Math.round(c[2])]);
  assert.deepEqual(line, [["moveTo", -324, 1267], ["lineTo", 540, 1267]], "the path in canvas pixels on 1080×1920");
  assert.ok(section().textContent.includes("Drag a dot to move its keyframe"));
  // the second dot dragged 100 px right and 50 px down on the 1000×500 stand-in box: 10 % each way
  dots()[1].fire("mousedown");
  move({ clientX: 100, clientY: 50 }); up();
  assert.deepEqual(ed.clip("c1").kfs.map(k => [k.f, k.x, k.y]), [[0, -30, 66], [20, 60, 76]]);
  assert.equal(ed.clip("c1").preset, undefined, "no longer the preset as written");
  ed.undo();
  assert.deepEqual(ed.clip("c1").kfs.map(k => [k.f, k.x, k.y]), [[0, -30, 66], [20, 50, 66]], "one undo step");
  assert.equal(ed.clip("c1").preset, "slide_in");
  ed.moveKeyframe("c1", 0, 200, -80);
  assert.deepEqual(ed.clip("c1").kfs[0], { f: 0, x: 150, y: -50, scale: 100, rot: 0, op: 100, ease: "ease_out" }, "kept within the sliders' range, its curve kept");
  ed.undo();
  // a click on a dot goes to its keyframe
  dots()[1].fire("mousedown"); up();
  assert.equal(ed.frame, 50, "the clip starts at 30, the key is at 20");
  assert.ok(dots()[1].className.includes("on"), "the dot at the playhead is marked");
  // Draw a path: two clicks, then an L-shaped freehand stroke whose straight runs collapse to their corners
  button("Draw a path").click();
  assert.equal(ed.pathing.id, "c1");
  assert.ok(box().className.includes("ed-pathing") && root.querySelectorAll(".ed-hit").length === 0, "the canvas takes the points; the layers are not in the way");
  box().fire("mousedown", { clientX: 100, clientY: 100 }); up();
  box().fire("mousedown", { clientX: 900, clientY: 100 }); up();
  box().fire("mousedown", { clientX: 900, clientY: 400 });
  for (const [x, y] of [[700, 400], [500, 400], [500, 250], [500, 100]]) move({ clientX: x, clientY: y });
  assert.ok(drawn().some(c => c[0] === "setLineDash" && c[1].length === 2), "the stroke shows dashed while it is drawn");
  up();
  assert.deepEqual(ed.pathing.points, [[10, 20], [90, 20], [90, 80], [50, 80], [50, 20]]);
  assert.equal(dots().length, 5);
  assert.ok(section().textContent.includes("5 points so far"));
  button("Finish").click();
  assert.equal(ed.pathing, null);
  assert.deepEqual(ed.clip("c1").kfs.map(k => [k.f, k.x, k.y, k.scale, k.rot, k.op]),
    [[0, 10, 20, 100, 0, 100], [60, 90, 20, 100, 0, 100], [120, 90, 80, 100, 0, 100], [180, 50, 80, 100, 0, 100], [240, 50, 20, 100, 0, 100]],
    "spread evenly over the 240 frames at the pose's scale, turn and opacity");
  assert.equal(ed.clip("c1").preset, undefined);
  assert.ok(root.querySelectorAll(".ed-hit").length > 0, "the layers are back");
  assert.ok(drawn().some(c => c[0] === "setLineDash" && c[1].length === 0), "the line is solid again");
  ed.undo();
  assert.deepEqual(ed.clip("c1").kfs.map(k => k.f), [0, 20], "one undo step brings the preset's keys back");
  // Esc drops a path being drawn; Enter finishes one; a path of one point is one keyframe; another clip chosen drops it
  ed.startPath("c1"); ed.pathPoint(30, 40);
  ed.keydown({ key: "Escape", target: { tagName: "DIV" }, preventDefault() {} });
  assert.equal(ed.pathing, null);
  assert.deepEqual(ed.clip("c1").kfs.map(k => k.f), [0, 20], "unchanged");
  ed.startPath("c1"); ed.pathPoint(30, 40);
  ed.keydown({ key: "Enter", target: { tagName: "DIV" }, preventDefault() {} });
  assert.deepEqual(ed.clip("c1").kfs.map(k => [k.f, k.x, k.y]), [[0, 30, 40]]);
  ed.startPath("c1"); ed.sel = "t1"; ed.update();
  assert.equal(ed.pathing, null);
  // the helpers: corners kept, an arc thinned, a short clip's frames
  assert.deepEqual(simplifyPath([[0, 0], [1, 0.1], [2, 0], [3, 5], [4, 0]], 0.5), [[0, 0], [2, 0], [3, 5], [4, 0]]);
  const arc = simplifyPath(Array.from({ length: 200 }, (_, i) => [50 + 30 * Math.cos(i / 199 * Math.PI), 50 + 30 * Math.sin(i / 199 * Math.PI)]), 1.5);
  assert.ok(arc.length > 4 && arc.length < 20, `an arc of 200 samples keeps a few corners, not ${arc.length}`);
  assert.deepEqual(pathKeyframes([[10, 20], [90, 20], [50, 80]], 240, { scale: 120, rot: 15, op: 80 }).map(k => [k.f, k.x, k.scale, k.rot, k.op]), [[0, 10, 120, 15, 80], [120, 90, 120, 15, 80], [240, 50, 120, 15, 80]]);
  assert.deepEqual(pathKeyframes(Array.from({ length: 24 }, (_, i) => [i, i]), 6, { scale: 100, rot: 0, op: 100 }).map(k => k.f), [0, 1, 2, 3, 4, 5, 6], "a short clip: one keyframe a frame, the first point of each winning");
  await ed.unmount();
});

test("walk across, face the way it moves and turn along the path: the preset's keys and face, the checkboxes, the preview mirrored while heading left and turned to the heading, the hit box with it", async () => {
  server.rev = 1; server.doc = { version: 1, rev: 1, saved: "", canvas: "9:16", style: { preset: "cartoon", custom: "" }, muted: {}, assets: structuredClone(assets), clips: structuredClone(clips) };
  const root = new El("div");
  const ed = mountEditor(root, ctx);
  await settle();
  const drawn = () => root.querySelector("canvas.ed-paint").drawn || [];
  const insp = () => root.querySelector("#ed-inspector");
  const tick = label => { const lab = insp().querySelectorAll("label").find(l => l.textContent.includes(label)); return lab && lab.querySelector("input"); };
  const rover = ed.source("rover");
  rover.img.complete = true; rover.img.naturalWidth = 800; rover.img.naturalHeight = 600;
  ed.sel = "c1"; ed.frame = 150; ed.update();
  insp().querySelectorAll("button").find(b => b.textContent === "Walk across").click();
  assert.deepEqual(ed.clip("c1").kfs.map(k => [k.f, k.x, k.y]), [[0, -25, 66], [240, 125, 66]], "from the left: the clip stood at x 50");
  assert.equal(ed.clip("c1").preset, "walk");
  assert.equal(ed.clip("c1").face, true, "and it faces the way it goes");
  assert.ok(tick("Face the way it moves").checked && !tick("Turn along the path").checked, "the checkboxes say so");
  assert.ok(drawn().some(c => c[0] === "drawImage") && !drawn().some(c => c[0] === "scale" && c[1] === -1), "heading right: drawn as it is");
  // heading left and down: mirrored; with Turn along the path it leans into the slope, the hit box with it
  ed.commit(d => { d.clips.find(x => x.id === "c1").kfs = [{ f: 0, x: 90, y: 20, scale: 100, rot: 0, op: 100 }, { f: 240, x: 10, y: 60, scale: 100, rot: 0, op: 100 }]; });
  assert.ok(drawn().some(c => c[0] === "scale" && c[1] === -1 && c[2] === 1), "heading left with face: mirrored");
  const hit = () => root.querySelectorAll(".ed-hit").find(el => el.attrs.title === "Rover drawing.png");
  const rotOf = el => Number(/rotate\(([-\d.e]+)deg\)/.exec(el.getAttribute("style"))[1]);
  assert.equal(rotOf(hit()), 0, "not turned yet");
  tick("Turn along the path").checked = true; tick("Turn along the path").fire("change");
  assert.equal(ed.clip("c1").orient, true);
  assert.deepEqual(headingAt(ed.clip("c1"), 150, 1080, 1920), [-864, 768], "80 % of 1080 to the left, 40 % of 1920 down");
  const lean = Math.atan2(768, -864) * (180 / Math.PI) - 180;   // measured from facing left: about -41.6°
  assert.ok(Math.abs(facingAt(ed.clip("c1"), 150, 1080, 1920).rot - lean) < 1e-9 && lean < -41 && lean > -42);
  assert.ok(Math.abs(rotOf(hit()) - lean) < 1e-9, "the hit box turns with the picture");
  assert.ok(drawn().some(c => c[0] === "rotate" && Math.abs(c[1] - lean * Math.PI / 180) < 1e-9), "the picture is turned");
  ed.undo(); ed.undo();
  assert.ok(!ed.clip("c1").orient && ed.clip("c1").kfs[0].x === -25, "one undo step each");
  // Walk across from the right when the layer stands past the middle; a title cannot face but can turn
  ed.sel = "t1"; ed.frame = 20; ed.update();
  assert.ok(!tick("Face the way it moves") && tick("Turn along the path"), "a title has no face to turn, but can turn along its path");
  ed.commit(d => { d.clips.find(x => x.id === "t1").x = 80; });
  ed.applyPreset("t1", "walk");
  assert.deepEqual(ed.clip("t1").kfs.map(k => [k.f, k.x]), [[0, 125], [75, -25]], "from the right");
  assert.ok(!ed.clip("t1").face, "a title does not get face");
  await ed.unmount();
});

test("voices: a character's Voice in the Inspector, chosen with the picker and kept in the library; Narrate's Who says it, its voice and estimate; a narration spoken by a character; a mouth that follows its own lines", async () => {
  server.rev = 0; server.doc = null; server.calls = []; server.setup = {}; server.estimates = [];
  server.voices = { narrator: { id: "minimax:Calm_Woman", name: "Calm Woman", from: "kids", provider: "minimax", label: "Calm Woman (MiniMax)" }, characters: {} };
  const picks = [];
  let next = { id: "minimax:Decent_Boy", name: "Decent Boy" };
  const vctx = { ...ctx, voiceLabel: v => v.name || v.id, voicePicker: opts => { picks.push(opts); opts.onPick(next); } };
  const root = new El("div");
  const ed = mountEditor(root, vctx);
  await settle();
  ed.startCanvas = "9:16";
  await ed.openEditor();
  const insp = () => root.querySelector("#ed-inspector").textContent;
  const button = text => root.querySelectorAll("button").find(b => b.textContent === text);
  // A picture on Characters has a Voice section: none yet, then the one chosen
  ed.sel = "c1";
  ed.update(["inspector"]);
  assert.ok(insp().includes("Voice") && insp().includes("No voice of its own yet"), insp());
  assert.ok(button("Narrate as Rover drawing.png…"), "Narrate as the character");
  button("Choose…").click();
  assert.equal(picks.at(-1).heading, "Voice for Rover drawing.png");
  assert.deepEqual(ed.doc.assets.rover.voice, { id: "minimax:Decent_Boy", name: "Decent Boy" });
  assert.ok(insp().includes("Speaks in Decent Boy."), insp());
  ed.undo();
  assert.equal(ed.doc.assets.rover.voice, undefined, "choosing a voice is one undo step");
  ed.redo();
  // Narrate as it: Who says it lists the narrator and the characters; the estimate is for its voice
  ed.openNarrate("rover");
  assert.equal(ed.modal.speaker, "rover");
  const dialog = () => root.querySelector("#ed-modal").textContent;
  const who = root.querySelector("#ed-nar-speaker");
  assert.deepEqual(who.querySelectorAll("option").map(o => o.textContent), ["The narrator · Calm Woman", "Rover drawing.png · Decent Boy"]);
  ed.modal.text = "Hello, I am the rover.";
  assert.ok(ed.dirty, "the voice just chosen is not saved yet");
  await ed.estimateNar();
  assert.ok(!ed.dirty && server.doc.assets.rover.voice.id === "minimax:Decent_Boy", "it is saved before the estimate, which reads the saved edit");
  assert.deepEqual(server.estimates.at(-1), { action: "editor_narrate", text: "Hello, I am the rover.", speaker: "rover" });
  assert.ok(dialog().includes("Lively Girl · its own"), dialog());
  assert.equal(ed.voiceText({ id: "tLUy1Fku4wyL5XNHKgVh", name: "", label: "ElevenLabs voice tLUy1Fku4wyL" }), "ElevenLabs voice tLUy1Fku4wyL", "a voice without a name by its label");
  ed.modal.speaker = "";
  await ed.estimateNar();
  assert.deepEqual(server.estimates.at(-1), { action: "editor_narrate", text: "Hello, I am the rover." }, "the narrator: no speaker");
  assert.ok(dialog().includes("Calm Woman · the children's narrator (Settings)"), dialog());
  // A character without a voice: given one when it first speaks, then kept as its own
  delete ed.doc.assets.rover.voice;
  ed.modal.speaker = "rover";
  ed.update(["modal"]);
  assert.ok(root.querySelector("#ed-nar-speaker").textContent.includes("a voice of its own, given when it first speaks"));
  await ed.estimateNar();
  assert.ok(dialog().includes("given to it now, then kept as its own"), dialog());
  ed.frame = 60;
  await ed.save();
  await ed.runNarrate();
  const call = server.calls.find(([m, url, body]) => m === "POST" && url === "/api/projects/x/jobs" && body && body.action === "editor_narrate");
  assert.deepEqual(call[2], { action: "editor_narrate", text: "Hello, I am the rover.", name: "", speaker: "rover" });
  assert.deepEqual(ed.doc.assets.rover.voice, { id: "minimax:Lively_Girl", name: "Lively Girl" }, "the voice it was given came back with the edit");
  const nar = ed.clip(ed.sel);
  assert.equal(ed.doc.assets[nar.asset].speaker, "rover");
  ed.update(["inspector"]);
  assert.ok(insp().includes("Spoken by Rover drawing.png, in its own voice."), insp());
  assert.deepEqual(ed.speakerMap(), { [nar.asset]: "rover" });
  // A library character: its voice kept in the library on request
  await ed.addLibraryItem(ed.library.find(it => it.id === "lib-1"));
  assert.equal(ed.clip(ed.sel).asset, "lib1");
  ed.update(["inspector"]);
  assert.ok(!insp().includes("In the library:"), "no voice here and none in the library: nothing to keep");
  next = { id: "kokoro:af_heart", name: "Heart" };
  button("Choose…").click();
  assert.ok(insp().includes("In the library: no voice.") && button("Keep this voice in the library"), insp());
  button("Keep this voice in the library").click();
  await settle();
  assert.deepEqual(server.libraryVoice, { voice: "kokoro:af_heart", name: "Heart" });
  assert.deepEqual(ed.libraryItem("lib-1").voice, { id: "kokoro:af_heart", name: "Heart" });
  assert.ok(!insp().includes("In the library:"), "the same voice in both: nothing to keep");
  assert.ok(toasts.at(-1).includes("Aurora keeps this voice in the library"), toasts.at(-1));
  // Two characters in one voice are pointed out; two of one name are told apart by where each first appears
  next = { id: "minimax:Lively_Girl", name: "Lively Girl" };
  button("Choose…").click();
  assert.ok(insp().includes("Rover drawing.png speaks in this voice too: choose another so they sound different."), insp());
  next = { id: "minimax:Calm_Woman", name: "Calm Woman" };
  button("Choose…").click();
  assert.ok(insp().includes("The narrator speaks in this voice too"), insp());
  ed.doc.assets.rover2 = { ...ed.doc.assets.rover, voice: { id: "minimax:Patient_Man", name: "Patient Man" } };
  assert.equal(ed.speakerName("rover"), "Rover drawing.png (at 0:01)");
  assert.equal(ed.speakerName("rover2"), "Rover drawing.png (not on the timeline)");
  assert.equal(ed.speakerName("lib1"), "Aurora", "a name of its own needs nothing more");
  delete ed.doc.assets.rover2;
  // A rig's mouth can follow only its own lines
  ed.openRig();
  ed.frame = 12;
  await ed.assembleRig();
  const rid = ed.sel;
  ed.setPartShape("rig1", "p1", "open", "bg");
  ed.setMouth(rid, "p1", null, true);
  assert.deepEqual(ed.clip(rid).mouth, { part: "p1", own: true });
  ed.update(["inspector", "preview"]);
  const follows = root.querySelectorAll("select").find(s => s.getAttribute("aria-label") === "Follows");
  assert.equal(follows.querySelectorAll("option").find(o => o.hasAttribute("selected")).textContent, "Its own lines (read in its voice)");
  follows.value = ""; follows.fire("change");
  assert.deepEqual(ed.clip(rid).mouth, { part: "p1", nar: null }, "back to the narration playing");
  const follows2 = root.querySelectorAll("select").find(s => s.getAttribute("aria-label") === "Follows");
  follows2.value = "own"; follows2.fire("change");
  assert.deepEqual(ed.clip(rid).mouth, { part: "p1", own: true });
  delete library.items.find(it => it.id === "lib-1").voice;
  server.voices = null;
  ed.modal = null;
  await ed.unmount();
});
