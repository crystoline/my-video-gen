// The Assistant's dock (webui/assistant.js) in Node on a small stand-in DOM: it mounts into its own <aside>
// (outside #app, so a route change never replaces it), follows the page's video, renders a thread (Markdown
// without HTML, tool lines, open chips, turn footers), sends a message with the page's context, shows the working
// row from the turn's job, and counts unread answers while closed. How it looks is checked in a browser.
// Run with: node --test webui/tests/assistant.test.mjs
import test from "node:test";
import assert from "node:assert/strict";

// ---------------------------------------------------------------- a stand-in DOM (as in editor.test.mjs)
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
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  removeEventListener(t, fn) { this.listeners[t] = (this.listeners[t] || []).filter(f => f !== fn); }
  append(...kids) { for (const k of kids) { const el = k instanceof El ? k : textNode(k); el.parent = this; this.children.push(el); } }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  get textContent() { return this.tagName === "#TEXT" ? this._text : this.children.map(c => c.textContent).join(""); }
  set textContent(v) { this.children = [textNode(v)]; }
  querySelectorAll(sel) { const out = []; walk(this, el => { if (matches(el, sel)) out.push(el); }); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  focus() { this.focused = true; }
  click() { (this.listeners.click || []).forEach(f => f({ target: this, preventDefault() {} })); }
  fire(type, event = {}) {
    const ev = { target: this, currentTarget: this, preventDefault() {}, stopPropagation() {}, ...event };
    (this.listeners[type] || []).forEach(f => f(ev));
  }
}
function textNode(v) { const t = new El("#text"); t._text = String(v); return t; }
function walk(el, fn) { for (const c of el.children) { if (c.tagName !== "#TEXT") { fn(c); walk(c, fn); } } }
function matches(el, sel) {
  return sel.split(",").some(s => {
    const parts = s.trim().match(/^[a-z]+|[.#][\w-]+|\[[^\]]+\]/g) || [];
    return parts.every(part => {
      if (part.startsWith("#")) return el.attrs.id === part.slice(1);
      if (part.startsWith(".")) return el._cls.has(part.slice(1));
      if (part.startsWith("[")) {
        const m = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(part);
        return m && (m[2] === undefined ? el.attrs[m[1]] !== undefined : el.attrs[m[1]] === m[2]);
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
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof El ? kid : String(kid));
  }
  return el;
}
globalThis.window = globalThis;
globalThis.innerWidth = 1400;
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
globalThis.confirm = () => true;

const { mountAssistant, markdown, usdText, revealTo, settled } = await import("../assistant.js");
const tick = (ms = 5) => new Promise(r => setTimeout(r, ms));

// ---------------------------------------------------------------- a stand-in server
function server() {
  const s = { calls: [], threads: { "": [], why: [] }, views: {}, jobs: {}, next: 1 };
  s.api = async (method, url, body) => {
    s.calls.push([method, url, body]);
    const u = new URL(url, "http://x");
    const scope = u.searchParams.get("project") || "";
    let m;
    if (method === "GET" && u.pathname === "/api/assistant/threads") return { threads: s.threads[scope] || [] };
    if (method === "POST" && u.pathname === "/api/assistant/threads") {
      const id = `t00000000000${s.next++}`;
      s.threads[scope] = [{ id, title: "New thread", usd: 0 }, ...(s.threads[scope] || [])];
      s.views[id] = { id, title: "New thread", items: [], job: null };
      return s.views[id];
    }
    if ((m = /^\/api\/assistant\/threads\/(t\w+)$/.exec(u.pathname)) && method === "GET") return JSON.parse(JSON.stringify(s.views[m[1]]));
    if ((m = /^\/api\/assistant\/threads\/(t\w+)\/undo$/.exec(u.pathname)) && method === "POST") {
      const view = s.views[m[1]];
      for (const i of view.items) if (i.change && i.change.id === body.change) i.change.undone = true;
      return { undone: body.change, project_changed: body.project, thread: JSON.parse(JSON.stringify(view)) };
    }
    if ((m = /^\/api\/assistant\/threads\/(t\w+)\/messages$/.exec(u.pathname))) {
      const job = { id: `j${s.next++}`, status: "running", lines: ["[10:00:00] Reading the brief of this video"],
        live: s.stream ? { text: "", request: 0 } : null };
      s.jobs[job.id] = job;
      s.views[m[1]].items.push({ type: "user", text: body.text,
        ...(body.images ? { attachments: body.images.map((im, k) => ({ id: `a00000000${k}`, name: im.name,
          ...(/\.(md|txt|json|csv|tsv)$/i.test(im.name) ? { kind: "text", format: "CSV" } : {}) })) } : {}) });
      s.pending = { tid: m[1], job };
      return { job: { id: job.id, status: "running", live: job.live } };
    }
    if ((m = /^\/api\/assistant\/threads\/(t\w+)\/cards\/(k\w+)$/.exec(u.pathname)) && method === "POST") {
      const view = s.views[m[1]];
      let plan = false;
      for (const i of view.items) {
        if (i.card && i.card.id === m[2]) {
          plan = i.card.kind === "plan";
          Object.assign(i.card, { waiting: false, status: { confirm: "confirmed", decline: "declined", steps: "steps" }[body.decision], job_label: plan ? null : "Generate the voiceover" });
        }
      }
      view.waiting = null;
      const started = body.decision === "confirm" && !plan ? { id: "jv1", label: "Generate the voiceover", project: "why" } : null;
      const job = { id: `j${s.next++}`, status: "running", lines: ["[10:00:05] Waiting for: Generate the voiceover"], waiting: started };
      s.jobs[job.id] = job;
      s.pending = { tid: m[1], job };
      return { job: { id: job.id, status: "running" }, started, error: null, thread: JSON.parse(JSON.stringify(view)) };
    }
    if ((m = /^\/api\/assistant\/threads\/(t\w+)\/pick$/.exec(u.pathname)) && method === "POST") {
      const view = s.views[m[1]];
      for (const i of view.items) if (i.picker && i.picker.tool === body.tool) i.picker.picked = body.candidate;
      return { started: { id: "jp1", label: "Use the picked visual for scene 3", project: "why" }, thread: JSON.parse(JSON.stringify(view)) };
    }
    if ((m = /^\/api\/assistant\/threads\/(t\w+)\/suggestions$/.exec(u.pathname)) && method === "POST") {
      const view = s.views[m[1]];
      for (const mk of body.marks || [body]) for (const x of view.suggestions || []) if (x.label === mk.label) { x.state = mk.state; delete x.note; }
      return { thread: JSON.parse(JSON.stringify(view)) };
    }
    if (method === "GET" && u.pathname === "/api/youtube/channel") return { status: "ok", title: "Stars Channel" };
    if ((m = /^\/api\/jobs\/(j\d+)$/.exec(u.pathname))) {
      const j = s.jobs[m[1]];
      const since = Number(u.searchParams.get("since") || 0);
      return { status: j.status, lines: j.lines.slice(since), waiting: j.waiting || null, live: j.live || null };
    }
    if (u.pathname === "/api/assistant/notes" && method === "GET") return { project: scope || null, text: (s.notes || {})[scope] || "", max: 4000 };
    if (u.pathname === "/api/assistant/notes" && method === "PUT") {
      (s.notes ||= {})[scope] = body.text;
      return { project: scope || null, text: body.text, max: 4000 };
    }
    throw new Error(`unexpected ${method} ${url}`);
  };
  s.finish = (items) => {   // the turn ends: its items are in the thread, its job is done
    s.views[s.pending.tid].items.push(...items);
    s.pending.job.lines.push("[10:00:02] Finished: Assistant: hi");
    s.pending.job.status = "done";
  };
  return s;
}
function mount(s, where = { slug: null, where: "the Videos page", route: "#/" }, stored = {}, more = {}) {
  const app = h("main", { id: "app" }, h("p", {}, "page"));
  const dock = h("aside", { id: "assistant" });
  dock.hidden = true;
  const button = h("button", { id: "assistant-toggle" }, "Assistant ", h("span", { class: "badge" }));
  const body = h("body", {}, app, dock);
  const store = { data: { "mvg-assistant": stored }, get(k) { return this.data[k]; }, set(k, v) { this.data[k] = v; } };
  const navigated = [];
  const toasts = [];
  const reloads = [];
  const dockApi = mountAssistant({ dock, button, body, api: s.api, h, toast: (m, bad) => toasts.push([m, bad]), store,
    where: () => where, navigate: r => navigated.push(r), reload: async (what, slug) => { reloads.push([what, slug]); }, pollMs: 2, ...more });
  return { app, dock, button, body, store, navigated, toasts, reloads, dockApi, where };
}

// ---------------------------------------------------------------- tests
test("markdown is a safe subset: no HTML, only app and web links", () => {
  const nodes = markdown(h, "Hello **there** and `code`.\n\n- one [Visuals](#/p/why/visuals)\n- two <img src=x onerror=alert(1)>\n\n1. [x](javascript:alert(1))\n2. [web](https://example.org)");
  const root = h("div", {}, nodes);
  assert.equal(root.querySelectorAll("p").length, 1);
  assert.equal(root.querySelector("strong").textContent, "there");
  assert.equal(root.querySelector("code").textContent, "code");
  assert.equal(root.querySelectorAll("ul").length, 1);
  assert.equal(root.querySelectorAll("li").length, 4);
  const links = root.querySelectorAll("a");
  assert.deepEqual(links.map(a => a.getAttribute("href")), ["#/p/why/visuals", "https://example.org"]);
  assert.equal(links[1].getAttribute("target"), "_blank");
  assert.ok(root.textContent.includes("<img src=x onerror=alert(1)>"), "HTML stays text");
  assert.ok(root.textContent.includes("x (javascript:alert(1))"), "a script link stays text");
  assert.equal(root.querySelectorAll("img").length, 0);
  assert.equal(usdText(0.001), "under $0.01");
  assert.equal(usdText(0.0234), "$0.02");
});

test("the dock mounts in its own aside, opens and closes, and survives the page being replaced", async () => {
  const s = server();
  const t = mount(s);
  await t.dockApi.follow(null);
  assert.equal(t.button.hidden, false);
  assert.equal(t.dock.hidden, true);
  t.button.click();
  assert.equal(t.dock.hidden, false);
  assert.equal(t.button.getAttribute("aria-expanded"), "true");
  assert.ok(t.body.classList.contains("assistant-open"));
  assert.equal(t.store.data["mvg-assistant"].open, true);
  assert.ok(t.dock.querySelector(".as-messages"));
  assert.equal(t.app.querySelector(".as-messages"), null, "nothing of the dock is inside #app");
  t.app.replaceChildren(h("p", {}, "another page"));   // what route() does
  assert.ok(t.dock.querySelector(".as-empty").textContent.includes("Ask about your videos"));
  assert.ok(t.dock.querySelector(".as-context").textContent.includes("the Videos page"));
  t.dock.fire("keydown", { key: "Escape" });
  assert.equal(t.dock.hidden, true);
  assert.equal(t.body.classList.contains("assistant-open"), false);
  t.dockApi.unmount();
  assert.equal(t.button.hidden, true);
});

test("a message starts a thread, shows the working row, and renders the answer", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Script tab of “Why?”", route: "#/p/why/script", scene: 3 }, { open: true });
  await t.dockApi.follow("why");
  const input = t.dock.querySelector("textarea");
  input.value = "What is this video about?";
  input.fire("keydown", { key: "Enter", shiftKey: false });
  await tick();
  const post = s.calls.find(c => c[1].startsWith("/api/assistant/threads/") && c[1].includes("/messages"));
  assert.ok(post, "the message was sent");
  assert.ok(post[1].endsWith("?project=why"));
  assert.equal(post[2].text, "What is this video about?");
  assert.deepEqual(post[2].context, t.where);
  assert.equal(input.value, "");
  assert.equal(t.dock.querySelector(".as-user").textContent, "What is this video about?");
  await tick(10);
  assert.equal(t.dock.querySelector(".as-working").hidden, false);
  assert.equal(t.dock.querySelector(".as-working-text").textContent, "Reading the brief of this video");
  s.finish([
    { type: "tool", name: "project_brief", says: "Reading the brief of this video", done: true, error: null },
    { type: "assistant", text: "It is about **light**. See [the Visuals tab](#/p/why/visuals)." },
    { type: "tool", name: "open_page", says: "Opening the Visuals tab", done: true, error: null, open: { route: "#/p/why/visuals", label: "the Visuals tab" } },
    { type: "turn", status: "done", usd: 0.0224, priced: true, model: "claude-opus-5-5", fallback: false },
  ]);
  await tick(30);
  assert.equal(t.dock.querySelector(".as-working").hidden, true);
  assert.equal(t.dock.querySelector(".as-answer").querySelector("strong").textContent, "light");
  assert.equal(t.dock.querySelectorAll(".as-tool").length, 2);
  assert.equal(t.dock.querySelector(".as-cost").textContent, "This answer: $0.02 · claude-opus-5-5");
  assert.deepEqual(t.navigated, ["#/p/why/visuals"], "the page the turn opened is shown");
  assert.equal(t.store.data["mvg-assistant"].active.why, "t000000000001");
  t.dockApi.unmount();
});

test("the thread follows the page, a closed dock counts the answer as unread, and turn endings are shown", async () => {
  const s = server();
  s.threads[""] = [{ id: "t0000000000aa", title: "General", usd: 0 }];
  s.views.t0000000000aa = { id: "t0000000000aa", title: "General", job: null, items: [
    { type: "user", text: "Hi" },
    { type: "notice", text: "claude-sonnet-5-5 answered: claude-opus-5-5 declined this request." },
    { type: "assistant", text: "Hello." },
    { type: "turn", status: "max_tokens", usd: 0.001, priced: true, model: "claude-sonnet-5-5", fallback: true },
    { type: "turn", status: "failed", note: "connection reset", usd: 0, priced: true },
    { type: "turn", status: "done", usd: 0.19, priced: true, model: "claude-opus-5-5", fallback: false, reread: 35788 },
  ] };
  s.threads.why = [{ id: "t0000000000bb", title: "About why", usd: 0.01 }];
  s.views.t0000000000bb = { id: "t0000000000bb", title: "About why", job: null, items: [{ type: "user", text: "Scene 2?" }] };
  const t = mount(s);
  await t.dockApi.follow(null);
  assert.equal(t.dock.querySelector(".as-notice").textContent.startsWith("claude-sonnet-5-5 answered"), true);
  const turns = t.dock.querySelectorAll(".as-turn");
  assert.ok(turns[0].textContent.includes("cut off") && turns[0].textContent.includes("(fallback)"));
  assert.ok(turns[0].querySelector(".as-chip"), "a cut-off answer offers Continue");
  assert.ok(turns[1].classList.contains("bad") && turns[1].textContent.includes("connection reset"));
  assert.equal(turns[2].querySelector(".as-cost").textContent, "This answer: $0.19 · claude-opus-5-5 · it read the "
    + "whole thread again (36k tokens): Claude's cached copy had expired or changed");
  await t.dockApi.follow("why");
  assert.equal(t.dock.querySelector(".as-user").textContent, "Scene 2?");
  assert.ok(t.dock.querySelector(".as-threads").textContent.includes("About why · $0.01"));
  // an answer that finishes while the dock is closed shows on the button
  const input = t.dock.querySelector("textarea");
  input.value = "And scene 3?";
  t.dockApi.send();
  await tick(10);
  s.finish([{ type: "assistant", text: "Scene 3 shows the sky." }, { type: "turn", status: "done", usd: 0.004, model: "claude-opus-5-5" }]);
  await tick(30);
  const badge = t.button.querySelector(".badge");
  assert.equal(badge.hidden, false);
  assert.equal(badge.textContent, "1");
  t.button.click();
  assert.equal(badge.hidden, true);
  t.dockApi.unmount();
});

test("a running turn keeps its thread while the creator moves to another video", async () => {
  const s = server();
  s.threads.why = [{ id: "t0000000000cc", title: "Why", usd: 0 }];
  s.views.t0000000000cc = { id: "t0000000000cc", title: "Why", job: null, items: [] };
  s.threads.other = [{ id: "t0000000000dd", title: "Other", usd: 0 }];
  s.views.t0000000000dd = { id: "t0000000000dd", title: "Other", job: null, items: [{ type: "user", text: "Other thread" }] };
  const t = mount(s, { slug: "why", where: "the Video tab", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Long question");
  await tick(10);
  await t.dockApi.follow("other");   // the page changed while the turn runs: the thread stays
  assert.equal(t.dockApi.state.tid, "t0000000000cc");
  s.finish([{ type: "assistant", text: "Done." }, { type: "turn", status: "done", usd: 0.01, model: "claude-opus-5-5" }]);
  await tick(30);
  assert.equal(t.dock.querySelector(".as-answer").textContent, "Done.");
  await t.dockApi.follow("other");   // the next move follows the page again
  assert.equal(t.dockApi.state.tid, "t0000000000dd");
  t.dockApi.unmount();
});

test("a change card reloads the page it changed, and its Undo posts the decision", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Script tab of “Why?”", route: "#/p/why/script" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Shorten scene 2");
  await tick(10);
  const change = { id: "c000000000001", what: "scene 2's narration changed", kind: "script", project: "why", undone: false, to_voice: [2] };
  s.finish([
    { type: "tool", name: "set_narration", says: "Changing scene 2's narration", done: true, error: null, change },
    { type: "assistant", text: "Scene 2 is one sentence now." },
    { type: "turn", status: "done", usd: 0.01, priced: true, model: "claude-opus-5-5" },
  ]);
  await tick(30);
  assert.deepEqual(t.reloads, [["script", "why"]], "the page showing the video takes the saved copy");
  const card = t.dock.querySelector(".as-change");
  assert.ok(card.textContent.startsWith("scene 2's narration changed"));
  assert.ok(card.textContent.includes("Narration to voice (paid, from the Script tab): scene 2"));
  card.querySelector(".as-chip").click();
  await tick(10);
  const post = s.calls.find(c => c[1].includes("/undo"));
  assert.equal(post[0], "POST");
  assert.ok(post[1].endsWith("/undo?project=why"));
  assert.deepEqual(post[2], { project: "why", change: "c000000000001", context: t.where });
  const undone = t.dock.querySelector(".as-change");
  assert.ok(undone.classList.contains("undone") && undone.textContent.startsWith("Undone: "));
  assert.equal(undone.querySelector(".as-chip"), null, "an undone change has no Undo");
  assert.deepEqual(t.reloads, [["script", "why"], ["script", "why"]]);
  assert.deepEqual(t.toasts.at(-1), ["Undone: scene 2's narration changed", undefined]);
  t.dockApi.unmount();
});

test("a card shows the estimate and takes the decision; the page follows the job; a picker starts a pick", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Script tab of “Why?”", route: "#/p/why/script" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Narrate it");
  await tick(10);
  const tid = s.pending.tid;
  const card = { id: "k000000001", project: "why", action: "voiceover", title: "Narrate the scenes that need it", video: "Why?",
    estimate: { items: [{ service: "ElevenLabs", what: "narrate 4 scenes", usd: 0.12, chars: 1234 }], usd: 0.12, elevenlabs_chars: 1234 },
    spent: 0.5, status: "waiting", waiting: true };
  const picker = { tool: "tu7", scene: 3, query: "clouds", picked: null, results: [
    { id: "pexels-91", kind: "video", provider: "pexels", title: "Clouds", thumb: "https://example.org/c.jpg", seconds: 8 },
    { id: "nasa-1", kind: "image", provider: "nasa", title: "Earth" }] };
  s.views[tid].waiting = card.id;
  s.finish([
    { type: "tool", name: "search_visuals", says: "Searching visuals for scene 3", done: true, error: null, picker },
    { type: "tool", name: "run_action", says: "Narrate the scenes that need it", done: false, error: null, card },
    { type: "turn", status: "waiting", usd: 0.01, priced: true, model: "claude-opus-5-5" },
  ]);
  await tick(30);
  const el = t.dock.querySelector(".as-card");
  assert.ok(el.textContent.includes("ElevenLabs: narrate 4 scenes (1,234 characters, about $0.12)"));
  assert.ok(el.textContent.includes("Estimated: about $0.12") && el.textContent.includes("Spent on this video so far: $0.50"));
  assert.ok(t.dock.textContent.includes("Waiting for your decision on the card above."));
  const picks = t.dock.querySelectorAll(".as-pick");
  assert.equal(picks.length, 2);
  assert.equal(picks[0].getAttribute("disabled"), "", "no pick while a card waits");
  assert.equal(picks[0].querySelector("img").getAttribute("src"), "https://example.org/c.jpg");
  const [confirm, notNow] = el.querySelectorAll("button");
  assert.equal(confirm.textContent, "Confirm");
  assert.equal(notNow.textContent, "Not now");
  confirm.click();
  await tick(20);
  const post = s.calls.find(c => c[1].includes("/cards/"));
  assert.deepEqual(post, ["POST", `/api/assistant/threads/${tid}/cards/k000000001?project=why`, { decision: "confirm", context: t.where }]);
  assert.deepEqual(t.toasts.at(-1), ["Started: Generate the voiceover", undefined]);
  assert.deepEqual(t.reloads, [["job", "why"]], "the page shows the job and follows it (once)");
  const decided = t.dock.querySelector(".as-card");
  assert.ok(decided.classList.contains("decided") && decided.textContent.includes("Confirmed: Generate the voiceover"));
  assert.equal(decided.querySelector("button"), null);
  assert.ok(t.dock.querySelector(".as-working").textContent.includes("Waiting for: Generate the voiceover"));
  s.finish([{ type: "assistant", text: "Narrated." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const pick = t.dock.querySelectorAll(".as-pick")[0];
  assert.equal(pick.getAttribute("disabled"), null);
  pick.click();
  await tick(10);
  assert.deepEqual(s.calls.find(c => c[1].includes("/pick"))[2], { tool: "tu7", candidate: "pexels-91" });
  const picked = t.dock.querySelectorAll(".as-pick");
  assert.ok(picked[0].classList.contains("picked") && picked[0].textContent.startsWith("✓ Picked · pexels"));
  assert.equal(picked[1].getAttribute("disabled"), "", "one pick per search");
  assert.deepEqual(t.reloads.at(-1), ["job", "why"]);
  assert.deepEqual(t.toasts.at(-1), ["Started: Use the picked visual for scene 3", undefined]);
  t.dockApi.unmount();
});

test("a publishing card names the channel, privacy and disclosure, and Not now declines it", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Upload it unlisted");
  await tick(10);
  const tid = s.pending.tid;
  const card = { id: "k000000002", project: "why", action: "upload", title: "Upload to YouTube", video: "Why?",
    estimate: { items: [], usd: 0, elevenlabs_chars: 0 }, spent: 1.2, status: "waiting", waiting: true,
    publish: { service: "YouTube", what: "the video", privacy: "unlisted", publish_at: null, disclosure: true, locked: true, channel: "Science", note: null,
      file: "12.4 MB: about 14 minutes at the last upload's speed (15 KB a second)" } };   // (TASK-144) its size, and about how long its upload takes
  s.views[tid].waiting = card.id;
  s.finish([{ type: "tool", name: "run_action", says: "Upload to YouTube", done: false, error: null, card },
    { type: "turn", status: "waiting", usd: 0.01, priced: true }]);
  await tick(30);
  const el = t.dock.querySelector(".as-card");
  for (const line of ["Nothing is paid for.", "YouTube: the video", "YouTube channel: Stars Channel", "Privacy: unlisted",
    "AI disclosure: yes, marked as altered or synthetic content (this video uses AI-generated visuals)",
    "File: 12.4 MB: about 14 minutes at the last upload's speed (15 KB a second)"]) {
    assert.ok(el.textContent.includes(line), line);
  }
  const [confirm, notNow] = el.querySelectorAll("button");
  assert.equal(confirm.textContent, "Confirm and upload");
  notNow.click();
  await tick(20);
  assert.deepEqual(s.calls.find(c => c[1].includes("/cards/"))[2], { decision: "decline", context: t.where });
  assert.deepEqual(t.reloads, [], "nothing started");
  assert.ok(t.dock.querySelector(".as-card").textContent.includes("Not now"));
  t.dockApi.unmount();
});


test("a fix chip in an answer asks the Assistant for exactly that fix", async () => {
  const chipped = markdown(h, "- Scene 1 loops its clip. [Add a second shot to scene 1](#fix)")[0].children[0];
  const chip = chipped.querySelector(".as-fix");
  assert.equal(chip.tagName, "BUTTON");
  assert.equal(chip.getAttribute("data-fix"), "Add a second shot to scene 1");
  assert.equal(chip.getAttribute("href"), null, "a chip is not a link");
  const s = server();
  const t = mount(s, { slug: "why", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("How is this video?");
  await tick(10);
  s.finish([{ type: "assistant", text: "**Checks**\n- Scene 1 loops its clip. [Add a second shot to scene 1](#fix)" },
    { type: "turn", status: "done", usd: 0.02, priced: true, model: "claude-opus-5-5" }]);
  await tick(30);
  const answer = t.dock.querySelectorAll(".as-answer").at(-1);
  answer.fire("click", { target: answer.querySelector(".as-fix") });
  await tick(10);
  const posts = s.calls.filter(c => c[1].includes("/messages"));
  assert.equal(posts.length, 2);
  assert.deepEqual(posts[1][2], { text: "Add a second shot to scene 1", context: t.where });
  assert.deepEqual(t.navigated, [], "a chip is not a page");
  t.dockApi.unmount();
});


test("a plan step of several priced parts shows what it costs in all, naming the parts", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Editor of “Why?”", route: "#/p/why/editor" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Make Leo");
  await tick(10);
  const tid = s.pending.tid;
  const leo = { items: [{ service: "fal.ai", what: "1 AI image", usd: 0.04 }, { service: "fal.ai", what: "remove the background of 1 picture", usd: 0.01 }],
    usd: 0.05, elevenlabs_chars: 0 };
  const plan = { id: "k000000009", kind: "plan", project: "why", action: "plan", title: "Make Leo with AI", video: "Why?", spent: 0,
    status: "waiting", waiting: true, checkpoint: false, estimate: { usd: 0.05, elevenlabs_chars: 0, items: leo.items },
    steps: [{ action: "editor_generate", title: "Make the character Leo with AI", estimate: leo, status: "todo" }] };
  s.views[tid].waiting = plan.id;
  s.finish([{ type: "tool", name: "plan", says: "Planning: Make Leo with AI", done: false, error: null, card: plan },
    { type: "turn", status: "waiting", usd: 0.01, priced: true }]);
  await tick(30);
  const [step] = t.dock.querySelector(".as-plan").querySelectorAll(".as-step");
  assert.equal(step.textContent, "Make the character Leo with AI · about $0.05 (1 AI image + remove the background of 1 picture)");
  t.dockApi.unmount();
});


test("a plan card lists its steps and total, and takes Confirm all, Step by step or Not now", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Get it ready and put it in the Editor");
  await tick(10);
  const tid = s.pending.tid;
  const voice = { items: [{ service: "ElevenLabs", what: "narrate 4 scenes", chars: 1200, usd: 0.36 }], usd: 0.36, elevenlabs_chars: 1200 };
  const plan = { id: "k000000003", kind: "plan", project: "why", action: "plan", title: "Narrate, fetch visuals, open the Editor",
    video: "Why?", spent: 0.4, status: "waiting", waiting: true, checkpoint: false,
    estimate: { usd: 0.36, elevenlabs_chars: 1200, items: voice.items },
    steps: [{ action: "voiceover", title: "Narrate the scenes that need it", estimate: voice, status: "todo" },
      { action: "visuals", title: "Fetch the missing visuals", estimate: { items: [], usd: 0 }, status: "todo" },
      { action: "import_to_editor", title: "Put the scenes into the Editor (16:9)", estimate: { items: [], usd: 0 }, status: "todo" }] };
  s.views[tid].waiting = plan.id;
  s.finish([{ type: "tool", name: "plan", says: "Planning: Narrate, fetch visuals, open the Editor", done: false, error: null, card: plan },
    { type: "turn", status: "waiting", usd: 0.01, priced: true }]);
  await tick(30);
  const el = t.dock.querySelector(".as-plan");
  assert.ok(el.textContent.includes("Plan: Narrate, fetch visuals, open the Editor"));
  const steps = el.querySelectorAll(".as-step");
  assert.equal(steps.length, 3);
  assert.ok(steps[0].textContent.startsWith("Narrate the scenes that need it") && steps[0].textContent.includes("1,200 characters, about $0.36"));
  assert.ok(steps[1].textContent.endsWith("free"));
  assert.ok(el.textContent.includes("Total: about $0.36 + 1,200 ElevenLabs characters"));
  assert.ok(!el.textContent.includes("stops after the script"));
  assert.deepEqual(el.querySelectorAll("button").map(b => b.textContent), ["Confirm all", "Step by step", "Not now"]);
  el.querySelectorAll("button")[1].click();
  await tick(20);
  assert.deepEqual(s.calls.find(c => c[1].includes("/cards/"))[2], { decision: "steps", context: t.where });
  assert.deepEqual(t.reloads, [], "step by step starts nothing by itself");
  assert.ok(t.dock.querySelector(".as-plan").textContent.includes("Step by step: each paid step gets its own card"));
  assert.equal(t.dock.querySelector(".as-plan").querySelector("button"), null);
  // A plan that ran: each step's mark, and the error of the one that stopped it
  s.finish([{ type: "assistant", text: "Then one at a time." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const ran = { ...plan, id: "k000000004", status: "confirmed", waiting: false, checkpoint: true,
    steps: [{ ...plan.steps[0], status: "done" }, { ...plan.steps[1], status: "failed", error: "No stock search is set up" },
      { ...plan.steps[2], status: "not run" }] };
  t.dockApi.send("Do it all");
  await tick(10);
  s.finish([{ type: "tool", name: "plan", says: "Planning", done: true, error: null, card: ran },
    { type: "assistant", text: "Step 2 failed." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const done = t.dock.querySelectorAll(".as-plan").at(-1);
  const marks = done.querySelectorAll(".as-step");
  assert.ok(marks[0].textContent.startsWith("✓ ") && marks[1].textContent.startsWith("✗ ") && marks[2].textContent.startsWith("– "));
  assert.ok(marks[1].classList.contains("failed") && marks[2].classList.contains("not-run"));
  assert.equal(done.querySelector(".as-step-error").textContent, "No stock search is set up");
  assert.ok(done.textContent.includes("The plan stops after the script, for you to read it."));
  assert.ok(done.textContent.includes("Confirmed: all steps"));
  t.dockApi.unmount();
});


test("a plan card says each 3D render's time and the renders' total, which is not money", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Editor of “Why?”", route: "#/p/why/editor" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Render the cartoon");
  await tick(10);
  const render = (name, at, status) => ({ action: "editor_scene3d", title: `Render the 3D shot “${name}”`, status,
    estimate: { items: [], usd: 0, seconds: 240, time: "about 4 minutes of rendering (free)" }, then: `Then placed on Background at ${at} s` });
  const plan = { id: "k000000005", kind: "plan", project: "why", action: "plan", title: "Render two shots", video: "Why?", spent: 0,
    status: "confirmed", waiting: false, checkpoint: false, estimate: { usd: 0, elevenlabs_chars: 0, items: [], render: "about 8 minutes" },
    steps: [render("Pip arrives", 0, "stopped"), render("Mo waves", 5, "not run")] };
  s.finish([{ type: "tool", name: "plan", says: "Planning: Render two shots", done: true, error: null, card: plan },
    { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const el = t.dock.querySelector(".as-plan"), steps = el.querySelectorAll(".as-step");
  assert.equal(steps[0].textContent, "■ Render the 3D shot “Pip arrives” · about 4 minutes of rendering (free)Then placed on Background at 0 s");
  assert.ok(steps[1].textContent.startsWith("– Render the 3D shot “Mo waves”"));
  assert.ok(el.textContent.includes("Nothing is paid for.The 3D renders take about 8 minutes on this computer in all."));
  t.dockApi.unmount();
});


test("quick-action chips follow the page and send their words; the context names the Editor's clip and playhead", async () => {
  const s = server();
  const where = { slug: null, page: "videos", where: "the Videos page", route: "#/" };
  const t = mount(s, where, { open: true });
  await t.dockApi.follow(null);
  const chips = () => t.dock.querySelectorAll(".as-quick").map(b => b.textContent);
  assert.deepEqual(chips(), ["What should I make next?", "Which videos need attention?"]);
  Object.assign(where, { slug: "why", page: "project", tab: "script", where: "the Script tab of “Why?”", route: "#/p/why/script" });
  await t.dockApi.follow("why");
  assert.deepEqual(chips(), ["Review this video", "What is left before upload?", "Fix the health findings"]);
  Object.assign(where, { tab: "editor", where: "the Editor of “Why?”", route: "#/p/why/editor", frame: 375,
    clip: { id: "k1", name: "Chibi walk", track: "char" } });
  t.dock.fire("pointerenter");
  assert.deepEqual(chips(), ["Describe this edit", "What is at the playhead?"]);
  assert.equal(t.dock.querySelector(".as-context-page").textContent, "the Editor of “Why?”");
  assert.equal(t.dock.querySelector(".as-context-target").textContent, "Clip “Chibi walk” · Playhead 0:12");
  assert.equal(t.dock.querySelector(".as-context-scope").hidden, true);
  t.dock.querySelectorAll(".as-quick")[1].click();
  await tick(10);
  assert.deepEqual(s.calls.find(c => c[1].includes("/messages"))[2], { text: "What is at the playhead?", context: where });
  assert.equal(t.dock.querySelector(".as-chips").hidden, true, "no chips while the Assistant answers");
  s.finish([{ type: "assistant", text: "The walk." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  assert.equal(t.dock.querySelector(".as-chips").hidden, false);
  t.dockApi.unmount();
  const off = mount(server(), { slug: null, page: "videos", where: "the Videos page", route: "#/" }, { open: true }, { chips: () => false });
  await off.dockApi.follow(null);
  assert.equal(off.dock.querySelectorAll(".as-quick").length, 0, "switched off in Settings");
  off.dockApi.unmount();
});

test("a rejected send keeps the draft and attachments, and a second submission waits for the first", async () => {
  const s = server(), api = s.api;
  let attempts = 0;
  let release;
  const rejected = new Promise(resolve => { release = resolve; });
  s.api = async (method, url, body) => {
    if (method === "POST" && url.includes("/messages")) {
      attempts += 1;
      if (attempts === 1) {
        await rejected;
        throw new Error("Could not send");
      }
    }
    return api(method, url, body);
  };
  const where = { slug: "why", page: "project", tab: "editor", frame: 90 };
  const t = mount(s, where, { open: true }, { readFile: async () => "YWJj" });
  try {
    await t.dockApi.follow("why");
    const input = t.dock.querySelector("textarea");
    await t.dockApi.attach([{ name: "clip.png", type: "image/png", size: 3 }]);
    input.value = "Review this clip";
    const first = t.dockApi.send();
    await tick();
    await t.dockApi.send();
    assert.equal(attempts, 1, "one post while sending");
    release();
    await first;
    assert.equal(input.value, "Review this clip");
    assert.equal(t.dock.querySelectorAll(".as-attachment").length, 1);
    await t.dockApi.send();
    assert.equal(input.value, "");
    assert.equal(t.dock.querySelectorAll(".as-attachment").length, 0);
    const body = s.calls.find(c => c[1].includes("/messages"))[2];
    assert.equal(body.images[0].name, "clip.png");
    assert.equal(body.context.frame, 90);
  } finally { t.dockApi.unmount(); }
});

test("a completed reply keeps a scrolled transcript in place until Jump to latest is clicked", async () => {
  const s = server();
  const t = mount(s, { slug: "why", page: "project", tab: "editor" }, { open: true });
  try {
    await t.dockApi.follow("why");
    await t.dockApi.send("Draft a hook");
    const messages = t.dock.querySelector(".as-messages");
    messages.scrollHeight = 1200;
    messages.clientHeight = 300;
    messages.scrollTop = 160;
    messages.scrollTo = (_, top) => { messages.scrollTop = Math.min(top, messages.scrollHeight - messages.clientHeight); };
    messages.fire("scroll");
    const latest = t.dock.querySelector(".as-jump");
    assert.equal(latest.hidden, false);
    s.finish([{ type: "assistant", text: "A new opening." }]);
    await tick(35);
    assert.equal(messages.scrollTop, 160);
    latest.click();
    assert.equal(messages.scrollTop, 900);
    assert.equal(latest.hidden, true);
  } finally { t.dockApi.unmount(); }
});

test("pictures dropped or pasted into the dock go with the message and show in it", async () => {
  const s = server();
  const read = [];
  const t = mount(s, { slug: "why", page: "project", tab: "editor", where: "the Editor of “Why?”", route: "#/p/why/editor" },
    { open: true }, { readFile: async f => { read.push(f.name); return "QUJD"; } });
  await t.dockApi.follow("why");
  const png = { name: "sketch.png", type: "image/png", size: 2048 };
  t.dock.fire("dragover", { dataTransfer: { types: ["Files"] } });
  assert.ok(t.dock.classList.contains("as-drop"));
  t.dock.fire("drop", { dataTransfer: { types: ["Files"], files: [png, { name: "anim.gif", type: "image/gif", size: 10 }] } });
  await tick(10);
  assert.ok(!t.dock.classList.contains("as-drop"));
  assert.deepEqual(read, ["sketch.png"]);
  assert.deepEqual(t.toasts.at(-1), ["anim.gif: attach a PNG, JPG or WebP picture, or a .md, .txt, .json or .csv file", true]);
  const input = t.dock.querySelector("textarea");
  input.fire("paste", { clipboardData: { files: [{ name: "big.jpg", type: "image/jpeg", size: 11 * 1024 * 1024 },
    { name: "shot.webp", type: "image/webp", size: 10 }] } });
  await tick(10);
  assert.deepEqual(t.toasts.at(-1), ["big.jpg is larger than 10 MB", true]);
  const thumbs = t.dock.querySelectorAll(".as-attachment");
  assert.equal(thumbs.length, 2);
  assert.equal(thumbs[0].querySelector("img").getAttribute("src"), "data:image/png;base64,QUJD");
  thumbs[1].querySelector(".as-unattach").click();
  assert.equal(t.dock.querySelectorAll(".as-attachment").length, 1);
  input.value = "Use this in the editor";
  input.fire("keydown", { key: "Enter", shiftKey: false });
  await tick(10);
  const post = s.calls.find(c => c[1].includes("/messages"));
  assert.deepEqual(post[2].images, [{ name: "sketch.png", type: "image/png", data: "QUJD" }]);
  assert.equal(t.dock.querySelector(".as-attachments").hidden, true, "sent: nothing waits in the tray");
  assert.equal(t.dock.querySelector(".as-user").querySelector(".as-pic").getAttribute("src"), "data:image/png;base64,QUJD");
  s.finish([{ type: "assistant", text: "Added." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const pic = t.dock.querySelectorAll(".as-user").at(-1).querySelector(".as-pic");   // (the thread as the server keeps it)
  assert.equal(pic.getAttribute("src"), `/api/assistant/threads/${s.pending.tid}/files/a000000000?project=why`);
  assert.equal(pic.getAttribute("alt"), "sketch.png");
  await t.dockApi.attach([png]);
  t.dockApi.send();
  await tick(10);
  const posts = s.calls.filter(c => c[1].includes("/messages"));
  assert.equal(posts.length, 2, "a picture alone is a message");
  assert.equal(posts[1][2].text, "");
  t.dockApi.unmount();
});

test("text files go with the message, and show in it as links to their text (FR-A53)", async () => {
  const s = server();
  const read = [];
  const t = mount(s, { slug: "why", page: "project", tab: "editor", where: "the Editor of “Why?”", route: "#/p/why/editor" },
    { open: true }, { readFile: async f => { read.push(f.name); return "c2NlbmU="; } });
  await t.dockApi.follow("why");
  assert.equal(t.dock.querySelector('input[type="file"]').getAttribute("accept"),
    "image/png,image/jpeg,image/webp,.md,.markdown,.txt,.json,.csv,.tsv");
  await t.dockApi.attach([{ name: "Storyboard.CSV", type: "", size: 4096 }, { name: "script.json", type: "application/json", size: 900 },
    { name: "brief.docx", type: "application/msword", size: 10 }]);
  assert.deepEqual(read, ["Storyboard.CSV", "script.json"]);
  assert.deepEqual(t.toasts.at(-1), ["brief.docx: attach a PNG, JPG or WebP picture, or a .md, .txt, .json or .csv file", true]);
  const tray = t.dock.querySelectorAll(".as-attachment");
  assert.equal(tray.length, 2);
  assert.equal(tray[0].querySelector(".as-file").textContent, "📄 Storyboard.CSV");
  assert.equal(tray[0].querySelector("img"), null, "a file shows its name, not a picture");
  t.dockApi.send("Make the video from these");
  await tick(10);
  const post = s.calls.find(c => c[1].includes("/messages"));
  assert.deepEqual(post[2].images, [{ name: "Storyboard.CSV", type: "text/plain", data: "c2NlbmU=" },
    { name: "script.json", type: "application/json", data: "c2NlbmU=" }]);
  assert.equal(t.dock.querySelector(".as-user").querySelectorAll(".as-file").length, 2, "shown in the message as it goes");
  s.finish([{ type: "assistant", text: "Read." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const links = t.dock.querySelectorAll(".as-user").at(-1).querySelectorAll("a");
  assert.deepEqual(links.map(a => [a.textContent, a.getAttribute("href"), a.getAttribute("target")]), [
    ["📄 Storyboard.CSV", `/api/assistant/threads/${s.pending.tid}/files/a000000000?project=why`, "_blank"],
    ["📄 script.json", `/api/assistant/threads/${s.pending.tid}/files/a000000001?project=why`, "_blank"]]);
  // A long message (a brief pasted whole) shows its start, and all of it on request
  const brief = "Scene 1: Look up at the night sky! ".repeat(60);
  t.dockApi.send(brief);
  await tick(10);
  const mine = t.dock.querySelectorAll(".as-user").at(-1);
  const more = mine.querySelector(".as-more");
  assert.equal(more.textContent, "Show all 2,099 characters");
  assert.equal(mine.textContent, brief.slice(0, 1500).trimEnd() + "…" + "Show all 2,099 characters");
  more.click();
  assert.equal(mine.textContent, brief.trim() + "Show less");
  more.click();
  assert.ok(mine.textContent.startsWith(brief.slice(0, 1500).trimEnd() + "…"));
  t.dockApi.unmount();
});

test("Notes shows what the Assistant keeps in mind, and saves the creator's edits", async () => {
  const s = server();
  s.notes = { why: "- Always end with a question." };
  const t = mount(s, { slug: "why", page: "project", tab: "video", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  const notesButton = t.dock.querySelectorAll(".as-iconbtn").find(b => b.textContent === "Notes");
  notesButton.click();
  await tick(10);
  const panel = t.dock.querySelector(".as-notes");
  assert.equal(panel.hidden, false);
  assert.equal(t.dock.querySelector(".as-messages").hidden, true);
  assert.equal(notesButton.getAttribute("aria-pressed"), "true");
  assert.ok(panel.textContent.startsWith("Notes about why"));
  const area = panel.querySelector("textarea");
  assert.equal(area.value, "- Always end with a question.");
  assert.equal(t.dock.querySelector(".as-chips").hidden, true, "no chips over the notes");
  area.value = "- Always end with a question.\n- British spelling.";
  panel.querySelectorAll("button").find(b => b.textContent === "Save").click();
  await tick(10);
  assert.deepEqual(s.calls.find(c => c[0] === "PUT"),
    ["PUT", "/api/assistant/notes?project=why", { text: "- Always end with a question.\n- British spelling." }]);
  assert.deepEqual(t.toasts.at(-1), ["Notes saved", undefined]);
  assert.equal(t.dock.querySelector(".as-notes").hidden, true);
  assert.equal(t.dock.querySelector(".as-messages").hidden, false);
  assert.equal(t.dock.querySelector(".as-chips").hidden, false);
  t.dockApi.unmount();
});

test("a storyboard's cards say where each result goes, and the Editor takes the placed results", async () => {
  const s = server();
  const t = mount(s, { slug: "cartoon", page: "project", tab: "editor", where: "the Editor of “Cartoon”", route: "#/p/cartoon/editor" }, { open: true });
  await t.dockApi.follow("cartoon");
  t.dockApi.send("Make a short cartoon about a rover");
  await tick(10);
  const tid = s.pending.tid;
  const voice = { items: [{ service: "ElevenLabs", what: "narrate 23 characters", chars: 23 }], usd: 0, elevenlabs_chars: 23 };
  const still = { items: [{ service: "fal.ai", what: "1 AI image", usd: 0.04 }], usd: 0.04 };
  const plan = { id: "k000000005", kind: "plan", project: "cartoon", action: "plan", title: "Narration and a background",
    video: "Cartoon", spent: 0, status: "waiting", waiting: true, checkpoint: false,
    estimate: { usd: 0.04, elevenlabs_chars: 23, items: [...voice.items, ...still.items] },
    steps: [{ action: "editor_narrate", title: "Narrate a text in the Editor", estimate: voice, status: "todo",
      then: "Then placed on Narration at 0 s, with its captions" },
    { action: "editor_generate", title: "Generate in the Editor", estimate: still, status: "todo",
      then: "Then placed on Background at 3 s for 2 s" }] };
  const change = { id: "c000000000009", what: "the edit: 2 beat(s) laid out from 0.0 to 5.0 s (5 clips)", kind: "editor", project: "cartoon", undone: false, to_voice: [] };
  s.views[tid].waiting = plan.id;
  s.finish([{ type: "tool", name: "storyboard", says: "Laying out 2 beat(s) in the Editor", done: true, error: null, change },
    { type: "tool", name: "plan", says: "Planning: Narration and a background", done: false, error: null, card: plan },
    { type: "turn", status: "waiting", usd: 0.01, priced: true }]);
  await tick(30);
  assert.deepEqual(t.reloads, [["editor", "cartoon"]], "the layout shows in the Editor at once");
  const steps = t.dock.querySelector(".as-plan").querySelectorAll(".as-step");
  assert.ok(steps[0].textContent.includes("Then placed on Narration at 0 s, with its captions"));
  assert.ok(steps[1].textContent.includes("Then placed on Background at 3 s for 2 s"));
  // Once the jobs ran, each step says where its result went, and the Editor takes them
  const ran = { ...plan, id: "k000000006", status: "confirmed", waiting: false,
    steps: [{ ...plan.steps[0], status: "done", placed: "“Narration · Beat 1” placed at 0.0 s on Narration, with 2 captions" },
      { ...plan.steps[1], status: "done", placed: "“A red plain” placed at 3.0 s on Background" }] };
  t.dockApi.send("Go ahead");
  await tick(10);
  s.finish([{ type: "tool", name: "plan", says: "Planning", done: true, error: null, card: ran, refresh: { kind: "editor", project: "cartoon" } },
    { type: "assistant", text: "Both are on the timeline." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  const done = t.dock.querySelectorAll(".as-plan").at(-1).querySelectorAll(".as-step");
  assert.ok(done[0].textContent.includes("placed at 0.0 s on Narration, with 2 captions") && !done[0].textContent.includes("Then placed"));
  assert.ok(done[1].textContent.includes("“A red plain” placed at 3.0 s on Background"));
  assert.deepEqual(t.reloads, [["editor", "cartoon"], ["editor", "cartoon"]]);
  // One job's card says it too
  const card = { id: "k000000007", project: "cartoon", action: "editor_narrate", title: "Narrate a text in the Editor", video: "Cartoon",
    spent: 0.04, status: "waiting", waiting: true, estimate: voice, then: "Then placed on Narration at 5 s" };
  t.dockApi.send("And an outro at 5 s");
  await tick(10);
  s.views[tid].waiting = card.id;
  s.finish([{ type: "tool", name: "run_action", says: "Narrate a text in the Editor", done: false, error: null, card },
    { type: "turn", status: "waiting", usd: 0.01, priced: true }]);
  await tick(30);
  assert.ok(t.dock.querySelectorAll(".as-card").at(-1).textContent.includes("Then placed on Narration at 5 s"));
  t.dockApi.unmount();
});

test("a streamed answer is revealed word by word, a few words a tick", () => {
  const text = "Stars twinkle because moving air bends their light.";
  assert.equal(revealTo(text, 0, 8), 5, "one word when the reveal has eight ticks for eight words");
  assert.equal(text.slice(0, revealTo(text, 5, 8)), "Stars twinkle");
  assert.equal(text.slice(0, revealTo(text, 0, 2)), "Stars twinkle because moving", "four words a tick to catch up in two");
  assert.equal(revealTo(text, 13, 1), text.length, "the rest at once in one tick");
  assert.equal(revealTo("Done. ", 5, 4), 6, "trailing space with no word left");
  // What is not closed yet is held back
  assert.equal(settled("From the brief: **Why Stars"), "From the brief: Why Stars");
  assert.equal(settled("It is **bold** and `code"), "It is **bold** and code");
  assert.equal(settled("See [the Visuals tab](#/p/wh"), "See the Visuals tab");
  assert.equal(settled("See [the Vis"), "See the Vis");
  assert.equal(settled("See [the tab](#/p/why/visuals) and **this**."), "See [the tab](#/p/why/visuals) and **this**.");
});

test("an answer that streams shows as it grows, the next request's text below the last, then the thread's own", async () => {
  const s = server();
  s.stream = true;
  const t = mount(s, { slug: "why", where: "the Script tab", route: "#/p/why/script" }, { open: true }, { liveMs: 2, revealMs: 0 });
  await t.dockApi.follow("why");
  const input = t.dock.querySelector("textarea");
  input.value = "What is this video about?";
  input.fire("keydown", { key: "Enter", shiftKey: false });
  await tick(10);
  const job = s.pending.job;
  assert.equal(t.dock.querySelector(".as-live"), null, "nothing shown before the first words");
  job.live = { text: "Let me **look", request: 1 };
  await tick(10);
  assert.equal(t.dock.querySelector(".as-live").textContent, "Let me look", "no stray ** while bold is unclosed");
  assert.equal(t.dock.querySelector(".as-working-text").textContent, "Writing the answer…");
  job.live = { text: "Let me look", request: 1 };
  await tick(10);
  const messages = t.dock.querySelector(".as-messages");
  assert.equal(t.dock.querySelector(".as-live").textContent, "Let me look");
  assert.equal(messages.getAttribute("aria-busy"), "true", "read out once whole");
  job.live = { text: "Let me look at the brief.", request: 1 };
  await tick(10);
  assert.equal(t.dock.querySelector(".as-live").textContent, "Let me look at the brief.");
  // The next request: the thread is fetched again (the first text and the tool call), the new text grows below
  const fetched = s.calls.filter(c => c[0] === "GET" && /threads\/t\w+\?/.test(c[1])).length;
  s.views[s.pending.tid].items.push({ type: "assistant", text: "Let me look at the brief." },
    { type: "tool", name: "project_brief", says: "Reading the brief of this video", done: true, error: null });
  job.live = { text: "It is about **light**.", request: 2 };
  await tick(10);
  assert.equal(s.calls.filter(c => c[0] === "GET" && /threads\/t\w+\?/.test(c[1])).length, fetched + 1);
  const answers = t.dock.querySelectorAll(".as-answer");
  assert.equal(answers.length, 2);
  assert.equal(answers[0].textContent, "Let me look at the brief.");
  assert.equal(answers[1].classList.contains("as-live"), true);
  assert.equal(answers[1].querySelector("strong").textContent, "light");
  assert.equal(t.dock.querySelectorAll(".as-tool").length, 1);
  assert.equal(t.dock.querySelector(".as-working").hidden, false, "the working row stays, with Stop");
  job.lines.push("[10:00:01] Reading scene 2");   // a tool runs: its line takes over while the text stands still
  await tick(10);
  assert.equal(t.dock.querySelector(".as-working-text").textContent, "Reading scene 2");
  // A fallback model starting again replaces what the declined one wrote
  job.live = { text: "Stars", request: 2 };
  await tick(10);
  assert.equal(t.dock.querySelector(".as-live").textContent, "Stars");
  // The turn ends: the thread's own answer replaces the bubble
  s.finish([{ type: "assistant", text: "Stars twinkle because air moves." },
    { type: "turn", status: "done", usd: 0.03, priced: true, model: "claude-opus-5-5", fallback: false }]);
  job.live = { text: "Stars twinkle because air moves.", request: 2 };
  await tick(30);
  assert.equal(t.dock.querySelector(".as-live"), null);
  assert.equal(messages.getAttribute("aria-busy"), "false");
  assert.deepEqual(t.dock.querySelectorAll(".as-answer").map(a => a.textContent),
    ["Let me look at the brief.", "Stars twinkle because air moves."]);
  t.dockApi.unmount();
});

test("a streamed answer shows only in its own thread", async () => {
  const s = server();
  s.stream = true;
  const t = mount(s, { slug: "why", where: "the Script tab", route: "#/p/why/script" }, { open: true }, { liveMs: 2, revealMs: 0 });
  await t.dockApi.follow("why");
  const input = t.dock.querySelector("textarea");
  input.value = "Tell me a story";
  input.fire("keydown", { key: "Enter", shiftKey: false });
  await tick(10);
  s.pending.job.live = { text: "Once upon a time", request: 1 };
  await tick(10);
  assert.equal(t.dock.querySelector(".as-live").textContent, "Once upon a time");
  t.dock.querySelectorAll("button").find(b => b.textContent === "New").click();
  await tick(10);
  assert.equal(t.dock.querySelector(".as-live"), null, "a new thread does not show it");
  t.dockApi.unmount();
});


test("the fixes of a thread show as a list: each asked, ticked several at once, skipped or reopened; chips show their state", async () => {
  const chipped = markdown(h, "[Use the chart for scene 3](#fix) [Add a shot](#fix)",
    label => ({ "use the chart for scene 3": { state: "failed", note: "Scene 3 has no chart yet" } })[label.toLowerCase()])[0];
  const [failed, open] = chipped.querySelectorAll(".as-fix");
  assert.ok(failed.classList.contains("as-fix-failed"));
  assert.equal(failed.getAttribute("title"), "Failed: Scene 3 has no chart yet");
  assert.equal(failed.textContent, "Use the chart for scene 3", "the label stays the words sent");
  assert.ok(!open.className.includes("as-fix-") && open.getAttribute("title") === null);
  const s = server();
  const t = mount(s, { slug: "why", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Review this video");
  await tick(10);
  const tid = s.pending.tid;
  const suggestions = [
    { key: "put tilt on screen in scene 2", label: "Put Tilt on screen in scene 2", state: "done" },
    { key: "use the chart for scene 3", label: "Use the chart for scene 3", state: "failed", note: "Scene 3 has no chart yet" },
    { key: "narrate scene 2 again", label: "Narrate scene 2 again", state: "declined", note: "nothing was started" },
    { key: "add a second shot to scene 4", label: "Add a second shot to scene 4", state: "open" },
    { key: "find a new visual for scene 1", label: "Find a new visual for scene 1", state: "open" },
  ];
  s.views[tid].suggestions = suggestions;
  s.finish([{ type: "assistant", text: suggestions.map(x => `- [${x.label}](#fix)`).join("\n") },
    { type: "turn", status: "done", usd: 0.19, priced: true, model: "claude-opus-5-5" }]);
  await tick(30);
  const todo = t.dock.querySelector(".as-todo");
  assert.equal(todo.hidden, false);
  assert.equal(todo.querySelector("summary").textContent, "Suggestions: 1 of 5 done · 2 open · 1 failed · 1 not now");
  const rows = todo.querySelectorAll(".as-todo-item");
  assert.deepEqual(rows.map(r => r.className.split(" ").at(-1)),
    ["as-todo-done", "as-todo-failed", "as-todo-declined", "as-todo-open", "as-todo-open"]);
  assert.equal(rows[1].querySelector(".as-todo-state").textContent, "Failed: Scene 3 has no chart yet");
  assert.equal(rows[2].querySelector(".as-todo-state").textContent, "Not now: nothing was started");
  assert.equal(rows[0].querySelector(".as-todo-state"), null, "a done fix needs no words: it is ticked and struck through");
  const chips = t.dock.querySelectorAll(".as-answer").at(-1).querySelectorAll(".as-fix");
  assert.deepEqual(chips.map(c => c.className), ["as-chip as-fix as-fix-done", "as-chip as-fix as-fix-failed",
    "as-chip as-fix as-fix-declined", "as-chip as-fix", "as-chip as-fix"]);
  const buttons = row => row.querySelectorAll("button").map(b => b.textContent);
  assert.deepEqual(buttons(rows[0]), ["Reopen"]);
  assert.deepEqual(buttons(rows[1]), ["Ask again", "Done", "Skip"]);
  assert.deepEqual(buttons(rows[3]), ["Ask", "Done", "Skip"]);
  assert.equal(rows[0].querySelector("input"), null, "a done fix is not ticked again");
  // Ask sends the chip's words, as the chip does
  rows[3].querySelectorAll("button")[0].click();
  await tick(10);
  let posts = s.calls.filter(c => c[1].includes("/messages"));
  assert.deepEqual(posts.at(-1)[2], { text: "Add a second shot to scene 4", context: t.where });
  assert.ok(t.dock.querySelectorAll(".as-todo-btn").every(b => b.getAttribute("disabled") !== null), "nothing more while the turn runs");
  s.finish([{ type: "turn", status: "done", usd: 0.02, priced: true, model: "claude-opus-5-5" }]);
  await tick(30);
  // Ticking two asks for both in one message, one line each
  const ticks = t.dock.querySelectorAll(".as-todo-item").map(r => r.querySelector("input"));
  ticks[1].checked = true; ticks[1].fire("change");
  t.dock.querySelectorAll(".as-todo-item")[4].querySelector("input").checked = true;
  t.dock.querySelectorAll(".as-todo-item")[4].querySelector("input").fire("change");
  const ask = t.dock.querySelector(".as-todo-actions").querySelector(".as-todo-ask");
  assert.equal(ask.textContent, "Ask for the 2 ticked");
  assert.equal(ask.disabled, false);
  ask.click();
  await tick(10);
  posts = s.calls.filter(c => c[1].includes("/messages"));
  assert.equal(posts.at(-1)[2].text, "Please do these, one after another:\n- Use the chart for scene 3\n- Find a new visual for scene 1");
  s.finish([{ type: "turn", status: "done", usd: 0.02, priced: true, model: "claude-opus-5-5" }]);
  await tick(30);
  // Skip and Reopen are the creator's marks, kept by the server
  t.dock.querySelectorAll(".as-todo-item")[2].querySelectorAll("button")[2].click();
  await tick(10);
  assert.deepEqual(s.calls.at(-1), ["POST", `/api/assistant/threads/${tid}/suggestions?project=why`,
    { label: "Narrate scene 2 again", state: "skipped" }]);
  assert.ok(t.dock.querySelectorAll(".as-todo-item")[2].classList.contains("as-todo-skipped"));
  t.dock.querySelectorAll(".as-todo-item")[0].querySelector("button").click();
  await tick(10);
  assert.deepEqual(s.calls.at(-1)[2], { label: "Put Tilt on screen in scene 2", state: "open" });
  t.dockApi.unmount();
});

test("many suggestions are ticked and marked at once, and the Assistant is asked what is done", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Review this video");
  await tick(10);
  const tid = s.pending.tid;
  const suggestions = [
    { key: "put tilt on screen in scene 2", label: "Put Tilt on screen in scene 2", state: "done", by: "assistant" },
    { key: "use the chart for scene 3", label: "Use the chart for scene 3", state: "failed", note: "Scene 3 has no chart yet" },
    { key: "narrate scene 2 again", label: "Narrate scene 2 again", state: "declined", note: "nothing was started" },
    { key: "add a second shot to scene 4", label: "Add a second shot to scene 4", state: "open" },
    { key: "find a new visual for scene 1", label: "Find a new visual for scene 1", state: "skipped" },
    { key: "trim scene 5", label: "Trim scene 5", state: "asked" },
  ];
  s.views[tid].suggestions = suggestions;
  s.finish([{ type: "assistant", text: suggestions.map(x => `- [${x.label}](#fix)`).join("\n") },
    { type: "turn", status: "stopped", usd: 0.19, priced: true, model: "claude-opus-5-5" }]);
  await tick(30);
  const rows = () => t.dock.querySelectorAll(".as-todo-item");
  const buttons = row => row.querySelectorAll("button").map(b => b.textContent);
  const actions = t.dock.querySelector(".as-todo-actions");
  const all = actions.querySelector("input");
  const [check, done, skip, ask] = ["check", "mark-done", "mark-skip", "ask"].map(c => actions.querySelector(`.as-todo-${c}`));
  assert.deepEqual(actions.querySelectorAll("button").map(b => b.textContent), ["Check what is done", "Mark done", "Skip", "Ask for the ticked"]);
  assert.ok(done.disabled && skip.disabled && ask.disabled, "nothing is ticked yet");
  assert.equal(all.checked, false);
  assert.equal(check.disabled, false);
  assert.equal(rows()[0].querySelector(".as-todo-state").textContent, "Done (marked by the Assistant)", "what Claude ticked off says so");
  // Every row that is not done can be marked done by hand, also one that failed or was answered Not now
  assert.deepEqual(buttons(rows()[1]), ["Ask again", "Done", "Skip"]);
  assert.deepEqual(buttons(rows()[2]), ["Ask again", "Done", "Skip"]);
  // A row whose turn stopped short can be dealt with once nothing runs
  assert.deepEqual(buttons(rows()[5]), ["Ask again", "Done", "Skip"]);
  assert.equal(rows()[5].querySelector(".as-todo-state").textContent, "Asked: its turn stopped before the end");
  assert.ok(rows()[5].querySelector("input"), "and ticked");
  // One tick: All shows that only some are ticked
  const first = rows()[3].querySelector("input");
  first.checked = true; first.fire("change");
  assert.equal(all.checked, false);
  assert.equal(all.indeterminate, true);
  assert.equal(done.disabled, false);
  // All ticks what is not done and not set aside
  all.checked = true; all.fire("change");
  assert.deepEqual(rows().map(r => { const i = r.querySelector("input"); return i ? i.checked : null; }), [null, true, true, true, false, true]);
  assert.equal(all.checked, true);
  assert.equal(all.indeterminate, false);
  assert.equal(ask.textContent, "Ask for the 4 ticked");
  // Mark done: one request with every ticked one
  done.click();
  await tick(10);
  assert.deepEqual(s.calls.at(-1), ["POST", `/api/assistant/threads/${tid}/suggestions?project=why`, { marks: [
    { label: "Use the chart for scene 3", state: "done" }, { label: "Narrate scene 2 again", state: "done" },
    { label: "Add a second shot to scene 4", state: "done" }, { label: "Trim scene 5", state: "done" }] }]);
  assert.deepEqual(rows().map(r => r.className.split(" ").at(-1)),
    ["as-todo-done", "as-todo-done", "as-todo-done", "as-todo-done", "as-todo-skipped", "as-todo-done"]);
  assert.equal(t.dock.querySelector(".as-todo").querySelector("summary").textContent, "Suggestions: 5 of 6 done · 1 skipped");
  assert.ok(actions.querySelector(".as-todo-all").hidden && check.hidden, "nothing is left to do: All and Check what is done go");
  assert.ok(done.disabled && skip.disabled && ask.disabled, "the ticks are gone with the marks");
  // Two put back. All adds what is left to do to a tick made by hand, and unticked it clears every tick
  rows()[1].querySelector("button").click();
  await tick(10);
  rows()[2].querySelector("button").click();
  await tick(10);
  assert.equal(actions.querySelector(".as-todo-all").hidden, false);
  rows()[4].querySelector("input").checked = true; rows()[4].querySelector("input").fire("change");
  assert.ok(!all.checked && !all.indeterminate, "what is set aside is not All's");
  all.checked = true; all.fire("change");
  assert.equal(ask.textContent, "Ask for the 3 ticked");
  all.checked = false; all.fire("change");
  assert.ok(ask.disabled && rows().every(r => !r.querySelector("input") || !r.querySelector("input").checked));
  // The two set aside together
  all.checked = true; all.fire("change");
  skip.click();
  await tick(10);
  assert.deepEqual(s.calls.at(-1)[2], { marks: [{ label: "Use the chart for scene 3", state: "skipped" },
    { label: "Narrate scene 2 again", state: "skipped" }] });
  // Check what is done asks the Assistant in words
  rows()[0].querySelector("button").click();   // (Reopen: something is left again)
  await tick(10);
  assert.equal(check.hidden, false);
  check.click();
  await tick(10);
  const posts = s.calls.filter(c => c[1].includes("/messages"));
  assert.equal(posts.at(-1)[2].text, "Check the list of suggestions against the video as it is now, and mark the ones that are already done.");
  assert.ok(check.disabled && all.disabled, "nothing more while the turn runs");
  t.dockApi.unmount();
});

test("a thread without fix chips shows no list", async () => {
  const s = server();
  const t = mount(s, { slug: "why", where: "the Video tab of “Why?”", route: "#/p/why/video" }, { open: true });
  await t.dockApi.follow("why");
  t.dockApi.send("Hi");
  await tick(10);
  s.finish([{ type: "assistant", text: "Hello." }, { type: "turn", status: "done", usd: 0.01, priced: true }]);
  await tick(30);
  assert.equal(t.dock.querySelector(".as-todo").hidden, true);
  t.dockApi.unmount();
});
