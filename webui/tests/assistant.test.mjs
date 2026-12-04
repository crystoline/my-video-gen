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

const { mountAssistant, markdown, usdText } = await import("../assistant.js");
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
      const job = { id: `j${s.next++}`, status: "running", lines: ["[10:00:00] Reading the brief of this video"] };
      s.jobs[job.id] = job;
      s.views[m[1]].items.push({ type: "user", text: body.text });
      s.pending = { tid: m[1], job };
      return { job: { id: job.id, status: "running" } };
    }
    if ((m = /^\/api\/jobs\/(j\d+)$/.exec(u.pathname))) {
      const j = s.jobs[m[1]];
      const since = Number(u.searchParams.get("since") || 0);
      return { status: j.status, lines: j.lines.slice(since) };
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
function mount(s, where = { slug: null, where: "the Videos page", route: "#/" }, stored = {}) {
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
    where: () => where, navigate: r => navigated.push(r), reload: async (what, slug) => { reloads.push([what, slug]); }, pollMs: 2 });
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
