// The drawing tool (TASK-101): a scene's picture, an item or a character drawn by hand, in the flat shapes that
// videogen/drawing.py renders (the ones Claude draws in), so what is on the canvas is what the video shows.
// The geometry (spline, arrowHeads) is the JavaScript twin of drawing.py's; tests/vectors/draw.json holds cases both
// must answer the same way, and `node --test webui/tests` runs them here.
// Units are the drawing's own (a scene's picture is 1600 × 900). Colours are #rrggbb or #rrggbbaa. A shape's `to`
// holds the values it has at the end of the picture's move. A circle is kept as an ellipse.

const NS = "http://www.w3.org/2000/svg";
export const SIZES = { scene: [1600, 900], picture: [1000, 1000], character: [600, 800] };
export const CANVASES = [[1000, 1000, "Square"], [1600, 900, "Wide (16:9)"], [900, 1600, "Tall (9:16)"]];
export const MAX_SHAPES = 400, MAX_POINTS = 200, MAX_PARTS = 24, TEXT_MAX = 120;
export const MOVES = ["cx", "cy", "rx", "ry", "x", "y", "w", "h", "r", "rotate", "width", "size", "points", "fill", "stroke"];
const NUMBERS = ["cx", "cy", "rx", "ry", "x", "y", "w", "h", "r", "rotate", "width", "size"];
export const INK = "#111827";
export const COLOURS = ["#111827", "#ffffff", "#9ca3af", "#ef4444", "#f97316", "#facc15", "#22c55e", "#14b8a6", "#3b82f6", "#6366f1",
  "#a855f7", "#ec4899", "#92400e", "#f5d0a9"];

const r2 = v => Math.round(v * 100) / 100;
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const copy = v => JSON.parse(JSON.stringify(v));
const clamp = (v, low, high) => Math.min(high, Math.max(low, v));

// ---------------------------------------------------------------- colours
// The tool's colours from the setting (hex colours in any text); its own when the setting has none
export function paletteFrom(text) {
  const found = String(text || "").match(/#(?:[0-9a-f]{6}|[0-9a-f]{3})(?![0-9a-f])/gi) || [];
  const out = [...new Set(found.map(c => c.toLowerCase()).map(c => (c.length === 4 ? "#" + [...c.slice(1)].map(x => x + x).join("") : c)))];
  return out.length ? out.slice(0, 24) : COLOURS;
}
// A colour as [r, g, b, a] (each 0 to 255); null for none, or for a name this tool cannot read
export function rgba(c) {
  const m = /^#([0-9a-f]+)$/i.exec(String(c || "").trim());
  if (!m || ![3, 4, 6, 8].includes(m[1].length)) return null;
  const x = m[1].length < 6 ? [...m[1]].map(ch => ch + ch).join("") : m[1];
  return [0, 2, 4, 6].map(i => (x.length > i ? parseInt(x.slice(i, i + 2), 16) : 255));
}
export function hex(v) {
  const byte = n => clamp(Math.round(n), 0, 255).toString(16).padStart(2, "0");
  return "#" + v.slice(0, 3).map(byte).join("") + (v[3] == null || v[3] >= 255 ? "" : byte(v[3]));
}
export const solid = c => { const v = rgba(c); return v ? hex(v.slice(0, 3)) : "#000000"; };   // what a colour input takes
export const opacityOf = c => { const v = rgba(c); return v ? Math.round(v[3] * 100 / 255) : 100; };
export const withOpacity = (c, pct) => { const v = rgba(c); return v ? hex([v[0], v[1], v[2], Math.round(pct * 255 / 100)]) : c; };
function colourBetween(a, b, t) {   // as drawing._colour_between: no colour counts as the other one, see-through
  if (!a && !b) return null;
  const x = rgba(a) || (rgba(b) ? [...rgba(b).slice(0, 3), 0] : null), y = rgba(b) || (x ? [...x.slice(0, 3), 0] : null);
  if (!x || !y) return t < 0.5 ? a : b;
  return hex(x.map((v, i) => v + (y[i] - v) * t));
}

// ---------------------------------------------------------------- geometry (as drawing.py)
// A Catmull-Rom curve through the points (a smoothed polygon or line): drawing._spline
export function spline(points, closed, steps = 10) {
  const n = points.length;
  if (n < 3) return points.map(p => [...p]);
  const out = [], spans = closed ? n : n - 1;
  for (let i = 0; i < spans; i++) {
    const p0 = closed || i > 0 ? points[(i - 1 + n) % n] : points[0];
    const p1 = points[i], p2 = points[(i + 1) % n];
    const p3 = closed || i + 2 < n ? points[(i + 2) % n] : points[n - 1];
    for (let k = 0; k < steps; k++) {
      const t = k / steps, t2 = t * t, t3 = t2 * t;
      out.push([0, 1].map(j => 0.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
        + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3)));
    }
  }
  if (!closed) out.push([...points[n - 1]]);
  return out;
}

// A line's points with its arrowed ends pulled back to the heads' bases, and each head as a triangle:
// drawing.arrow_heads (a head is four line widths long and as wide)
export function arrowHeads(points, width, arrow) {
  const pts = points.map(p => [...p]), heads = [], long = 4 * width, half = 2 * width;
  for (const which of ["end", "start"]) {
    if ((arrow !== which && arrow !== "both") || pts.length < 2) continue;
    if (which === "start") pts.reverse();
    const tip = pts[pts.length - 1];
    while (pts.length > 2 && dist(pts[pts.length - 2], tip) < long) pts.splice(pts.length - 2, 1);
    const prev = pts[pts.length - 2], d = dist(prev, tip);
    if (d > 0) {
      const ux = (tip[0] - prev[0]) / d, uy = (tip[1] - prev[1]) / d, reach = Math.min(long, d);
      const base = [tip[0] - ux * reach, tip[1] - uy * reach];
      heads.push([tip, [base[0] - uy * half, base[1] + ux * half], [base[0] + uy * half, base[1] - ux * half]]);
      pts[pts.length - 1] = base;
    }
    if (which === "start") pts.reverse();
  }
  return { line: pts, heads };
}

let pen2d = null;
// How wide a line of text is, in the drawing's units (the app's own font; a guess where there is no page)
export function textWidth(text, size) {
  if (typeof document === "undefined") return String(text).length * size * 0.58;
  pen2d ||= document.createElement("canvas").getContext("2d");
  pen2d.font = '700 200px Geist, "Segoe UI", sans-serif';
  return pen2d.measureText(text).width * size / 200;
}

// Where a shape turns about: its centre (a polygon's or a line's is the middle of its points' box; a text's its place)
export function centreOf(s) {
  if (s.type === "ellipse") return [s.cx, s.cy];
  if (s.type === "rect") return [s.x + s.w / 2, s.y + s.h / 2];
  if (s.type === "text") return [s.x, s.y];
  const xs = s.points.map(p => p[0]), ys = s.points.map(p => p[1]);
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
}
export function turn(p, c, deg) {
  const a = deg * Math.PI / 180, ca = Math.cos(a), sa = Math.sin(a);
  return [c[0] + ca * (p[0] - c[0]) - sa * (p[1] - c[1]), c[1] + sa * (p[0] - c[0]) + ca * (p[1] - c[1])];
}
// A shape's own box before it is turned: [x0, y0, x1, y1]
export function rawBox(s) {
  if (s.type === "ellipse") return [s.cx - s.rx, s.cy - s.ry, s.cx + s.rx, s.cy + s.ry];
  if (s.type === "rect") return [s.x, s.y, s.x + s.w, s.y + s.h];
  if (s.type === "text") {
    const w = textWidth(s.text, s.size), x = s.x - (s.anchor === "start" ? 0 : s.anchor === "end" ? w : w / 2);
    return [x, s.y - s.size * 0.6, x + w, s.y + s.size * 0.6];
  }
  const xs = s.points.map(p => p[0]), ys = s.points.map(p => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
const cornersOf = b => [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]];   // nw, ne, se, sw
// The box around shapes as they are shown (turned)
export function boxOf(shapes) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const s of shapes) {
    const c = centreOf(s);
    for (const p of cornersOf(rawBox(s))) {
      const q = s.rotate ? turn(p, c, s.rotate) : p;
      x0 = Math.min(x0, q[0]); y0 = Math.min(y0, q[1]); x1 = Math.max(x1, q[0]); y1 = Math.max(y1, q[1]);
    }
  }
  return [x0, y0, x1, y1];
}

function segDist(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], len = dx * dx + dy * dy;
  const t = len ? clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len, 0, 1) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}
function inPolygon(pts, x, y) {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i], [xj, yj] = pts[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
// Whether a point is on a shape: inside a filled one, or within `tol` of an outline or a line
export function hits(s, x, y, tol = 4) {
  const c = centreOf(s), [px, py] = s.rotate ? turn([x, y], c, -s.rotate) : [x, y];
  if (s.cuts && inCuts(s, px, py, tol)) return false;   // rubbed out there
  const half = (s.stroke && s.width ? s.width / 2 : 0) + tol;
  if (s.type === "ellipse") {
    const inside = (rx, ry) => rx > 0 && ry > 0 && ((px - s.cx) / rx) ** 2 + ((py - s.cy) / ry) ** 2 <= 1;
    return inside(s.rx + half, s.ry + half) && (!!s.fill || !inside(s.rx - half, s.ry - half));
  }
  if (s.type === "rect" || s.type === "text") {
    const [x0, y0, x1, y1] = rawBox(s);
    if (px < x0 - half || px > x1 + half || py < y0 - half || py > y1 + half) return false;
    return s.type === "text" || !!s.fill || px < x0 + half || px > x1 - half || py < y0 + half || py > y1 - half;
  }
  const closed = s.type === "polygon", pts = s.smooth ? spline(s.points, closed) : s.points;
  if (closed && s.fill && inPolygon(pts, px, py)) return true;
  const path = closed ? [...pts, pts[0]] : pts;
  const reach = s.arrow ? Math.max(half, 2 * (s.width || 0)) : half;
  for (let i = 0; i + 1 < path.length; i++) if (segDist([px, py], path[i], path[i + 1]) <= reach) return true;
  return false;
}

// A freehand stroke with only the points that shape it (Ramer–Douglas–Peucker)
export function simplify(points, tol) {
  if (points.length < 3) return points.slice();
  const keep = new Uint8Array(points.length), stack = [[0, points.length - 1]];
  keep[0] = keep[points.length - 1] = 1;
  while (stack.length) {
    const [a, b] = stack.pop();
    let far = -1, most = tol;
    for (let i = a + 1; i < b; i++) { const d = segDist(points[i], points[a], points[b]); if (d > most) { most = d; far = i; } }
    if (far > 0) { keep[far] = 1; stack.push([a, far], [far, b]); }
  }
  return points.filter((_, i) => keep[i]);
}
// A stroke as a shape keeps it: simplified until it has no more points than a shape may hold
export function strokePoints(points, tol, max = MAX_POINTS) {
  let out = simplify(points, tol);
  while (out.length > max) { tol *= 1.5; out = simplify(points, tol); }
  return out.map(([x, y]) => [r2(x), r2(y)]);
}

// ---------------------------------------------------------------- the eraser
const TRUE_TO = 0.1;   // a piece of a curve keeps the points that hold it this close to the curve, in units
// The outline of a shape as a closed run of points, the ones the renderer paints it through (drawing.shape_outline:
// an ellipse in 96 steps, a rounded corner in 12), so that a piece of it is painted where the whole was
function outlineOf(s) {
  let pts;
  if (s.type === "polygon") pts = s.smooth ? spline(s.points, true) : s.points.map(q => [...q]);
  else if (s.type === "ellipse") pts = Array.from({ length: 96 }, (_, k) => [s.cx + s.rx * Math.cos(2 * Math.PI * k / 96), s.cy + s.ry * Math.sin(2 * Math.PI * k / 96)]);
  else {
    const r = Math.min(s.r || 0, s.w / 2, s.h / 2), x1 = s.x + s.w, y1 = s.y + s.h;
    if (r <= 0) pts = [[s.x, s.y], [x1, s.y], [x1, y1], [s.x, y1]];
    else {
      pts = [];
      for (const [cx, cy, from] of [[x1 - r, s.y + r, -90], [x1 - r, y1 - r, 0], [s.x + r, y1 - r, 90], [s.x + r, s.y + r, 180]])
        for (let k = 0; k <= 12; k++) { const a = (from + 90 * k / 12) * Math.PI / 180; pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]); }
    }
  }
  const c = centreOf(s);
  return s.rotate ? pts.map(q => turn(q, c, s.rotate)) : pts;
}
// ---- what the eraser rubs out of a filled shape: its cuts (TASK-111)
// A filled shape stays one shape when part of it is rubbed out. It keeps the eraser's ways over it as `cuts`, each
// {points, width, box}: the way (in the shape's own frame, before it is turned), the eraser's width, and the shape's
// own box at that time. Both renderers leave those ways unpainted (shapeNode here, drawing.paint_shapes in the
// app), so what is left is painted exactly where it was. A cut lies in its box as the shape lies in its own: moved,
// resized or turned, the shape takes its cuts along.
export const MAX_CUTS = 40;    // rubs one shape keeps: past these the eraser leaves it be (Shift removes it whole)
const CUT_RAW = 2000;          // points of one way while it is rubbed; settled() then keeps the ones that hold it
const CUT_TRUE = 0.1;          // a settled way stays this close to the way the eraser went, in units
const cuttable = s => !s.to && (s.type === "rect" || s.type === "ellipse" || s.type === "polygon") && (!!s.fill || !!(s.cuts && s.cuts.length));
// How a cut's own places become the shape's (before its turn): [fx, fy, x0, y0], for X = x0 + (x - the cut's box x0) * fx
function cutFit(s, c, b = rawBox(s)) {
  const w = c.box[2] - c.box[0], hh = c.box[3] - c.box[1];
  return [w > 1e-6 ? Math.max((b[2] - b[0]) / w, 1e-6) : 1, hh > 1e-6 ? Math.max((b[3] - b[1]) / hh, 1e-6) : 1, b[0], b[1]];
}
const cutReach = new WeakMap();   // a cut's way's own box, so a place far from it is told at once
function wayBox(c) {
  let b = cutReach.get(c);
  if (!b) {
    const xs = c.points.map(q => q[0]), ys = c.points.map(q => q[1]);
    cutReach.set(c, b = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
  }
  return b;
}
// Whether a place of the shape (before its turn) is rubbed out, by more than `margin`
function inCuts(s, px, py, margin = 0) {
  const own = rawBox(s);
  for (const c of s.cuts || []) {
    const [fx, fy, x0, y0] = cutFit(s, c, own), q = [c.box[0] + (px - x0) / fx, c.box[1] + (py - y0) / fy];
    const reach = c.width / 2 - margin / Math.min(fx, fy), b = wayBox(c), pts = c.points;
    if (reach <= 0 || q[0] < b[0] - reach || q[0] > b[2] + reach || q[1] < b[1] - reach || q[1] > b[3] + reach) continue;
    if (pts.length === 1) { if (dist(q, pts[0]) <= reach) return true; continue; }
    for (let i = 1; i < pts.length; i++) if (segDist(q, pts[i - 1], pts[i]) <= reach) return true;
  }
  return false;
}
// Whether the eraser, a disc of radius r, touches what is left of a shape on its way from `from` to p
export function touches(s, p, r, from = p) {
  const n = Math.max(1, Math.ceil(dist(from, p) / Math.max(r / 2, 0.5)));
  for (let k = 0; k <= n; k++) {
    const t = k / n;
    if (hits(s, from[0] + (p[0] - from[0]) * t, from[1] + (p[1] - from[1]) * t, r)) return true;
  }
  return false;
}
// A filled shape with the eraser's way from `from` to p rubbed out of it: the same shape with one more cut, or with
// its last cut gone on when the eraser comes from where that one ended. [s] itself when the eraser touches nothing
// that is left of it, or when it holds as many cuts as a shape may.
function rubbed(s, p, r, from) {
  if (!touches(s, p, r, from)) return [s];
  const cuts = s.cuts || [], c = centreOf(s);
  const own = q => { const v = s.rotate ? turn(q, c, -s.rotate) : q; return [r2(v[0]), r2(v[1])]; };
  const a = own(from), b = own(p), width = r2(2 * r), box = rawBox(s).map(r2), last = cuts[cuts.length - 1];
  if (last && last.width === width && same(last.box, box) && same(last.points[last.points.length - 1], a) && last.points.length < CUT_RAW) {
    if (same(a, b)) return [s];   // (it has not moved on)
    return [{ ...s, cuts: [...cuts.slice(0, -1), { ...last, points: [...last.points, b] }] }];
  }
  if (cuts.length >= MAX_CUTS) return [s];
  return [{ ...s, cuts: [...cuts, { points: same(a, b) ? [b] : [a, b], width, box }] }];
}
// A shape after a rub: the cuts made in it (those from place `from` of its list on) in as few points as hold each
// way, a way that went on from the one before joined to it, and one too long for a list of points in pieces. A cut
// that takes away nothing the others do not (a rub over what was gone already, or an old one a wider rub has
// swallowed) is not kept, so the rubs a shape may hold are spent on what shows.
export function settled(s, from = 0) {
  const cuts = s.cuts || [], runs = [], done = [];
  for (const c of cuts.slice(from)) {
    const last = runs[runs.length - 1];
    if (last && last.width === c.width && same(last.box, c.box) && same(last.points[last.points.length - 1], c.points[0])) last.points.push(...c.points.slice(1));
    else runs.push({ ...c, points: c.points.slice() });
  }
  for (const run of runs) {
    const pts = simplify(run.points, CUT_TRUE);
    for (let i = 0; ; i += MAX_POINTS - 1) {
      done.push({ ...run, points: pts.slice(i, i + MAX_POINTS) });
      if (i + MAX_POINTS >= pts.length) break;
    }
  }
  let kept = [...cuts.slice(0, from), ...done];
  for (const c of kept.slice()) {
    const rest = kept.filter(x => x !== c);
    if (!leftBy(s, rest, c)) kept = rest;
  }
  if (kept.length) return { ...s, cuts: kept };
  const { cuts: _, ...whole } = s;
  return whole;
}
// ---- what is left of a shape, row by row. A shape with nothing left is removed, so this must not take a thin piece
// for nothing: along a row it is worked out exactly, and rows lie ROW apart (further only in a very tall shape).
const ROW = 0.5, ROWS = 1200, NEAR = 1e-4;
// Where the row at height y comes within `reach` of the straight piece a→b: [x0, x1], or null. Along a row the
// distance to a piece has one lowest place, so the reach ends once on each side of it.
function rowReach(a, b, y, reach) {
  const lo = Math.min(a[1], b[1]), hi = Math.max(a[1], b[1]);
  if (y < lo - reach || y > hi + reach) return null;
  const mid = y <= lo ? (a[1] <= b[1] ? a[0] : b[0]) : y >= hi ? (a[1] >= b[1] ? a[0] : b[0]) : a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]);
  if (segDist([mid, y], a, b) > reach) return null;
  const far = Math.abs(b[0] - a[0]) + reach + 1;
  const edge = from => { let outer = from, inner = mid; for (let i = 0; i < 36; i++) { const m = (outer + inner) / 2; if (segDist([m, y], a, b) > reach) outer = m; else inner = m; } return inner; };
  return [edge(mid - far), edge(mid + far)];
}
// The stretches of the row at height y that a shape paints, in its own frame: inside its outline when it has a fill
// (wherever the outline winds round, as both renderers fill it or more), and within half its outline's width of it
function paintedAt(path, y, fill, edge) {
  const spans = [];
  if (fill) {
    const xs = [];
    for (let i = 1; i < path.length; i++) {
      const a = path[i - 1], q = path[i];
      if ((a[1] > y) !== (q[1] > y)) xs.push([a[0] + (q[0] - a[0]) * (y - a[1]) / (q[1] - a[1]), q[1] > a[1] ? 1 : -1]);
    }
    xs.sort((m, n) => m[0] - n[0]);
    for (let i = 0, wind = 0; i + 1 < xs.length; i++) { wind += xs[i][1]; if (wind) spans.push([xs[i][0], xs[i + 1][0]]); }
  }
  if (edge > 0) for (let i = 1; i < path.length; i++) { const span = rowReach(path[i - 1], path[i], y, edge); if (span) spans.push(span); }
  return spans;
}
// The stretches of that row a cut takes away (b: the shape's own box)
function cutAt(s, c, y, b) {
  const [fx, fy, x0, y0] = cutFit(s, c, b), qy = c.box[1] + (y - y0) / fy, reach = c.width / 2, w = wayBox(c), spans = [];
  if (qy < w[1] - reach || qy > w[3] + reach) return spans;
  const pts = c.points;
  for (let i = Math.min(1, pts.length - 1); i < pts.length; i++) {
    const span = rowReach(pts[Math.max(0, i - 1)], pts[i], qy, reach);
    if (span) spans.push([x0 + (span[0] - c.box[0]) * fx, x0 + (span[1] - c.box[0]) * fx]);
  }
  return spans;
}
// Whether the cuts `cuts` leave some place that a shape paints; with `only` (a cut), some place that this one takes away
function leftBy(s, cuts, only = null) {
  const ring = outlineOf(s.rotate ? { ...s, rotate: 0 } : s), path = [...ring, ring[0]];
  const b = rawBox(s), edge = s.stroke && s.width ? s.width / 2 : 0;
  let top = b[1] - edge, bottom = b[3] + edge;
  if (only) {
    const [, fy, , y0] = cutFit(s, only, b), w = wayBox(only), reach = only.width / 2;
    top = Math.max(top, y0 + (w[1] - reach - only.box[1]) * fy);
    bottom = Math.min(bottom, y0 + (w[3] + reach - only.box[1]) * fy);
    if (bottom <= top) return false;
  }
  const rows = Math.min(ROWS, Math.max(1, Math.ceil((bottom - top) / ROW)));
  for (let k = 0; k < rows; k++) {
    const y = top + (bottom - top) * (k + 0.5) / rows;
    let spans = paintedAt(path, y, !!s.fill, edge);
    if (only && spans.length) {
      const by = cutAt(s, only, y, b);
      spans = spans.flatMap(([a0, a1]) => by.map(([c0, c1]) => [Math.max(a0, c0), Math.min(a1, c1)])).filter(([a0, a1]) => a1 - a0 > NEAR);
    }
    if (!spans.length) continue;
    const gone = cuts.flatMap(c => cutAt(s, c, y, b)).sort((m, n) => m[0] - n[0]);
    for (const [from, to] of spans) {
      let at = from;
      for (const [g0, g1] of gone) { if (g0 > at + NEAR) break; if (g1 > at) at = g1; }
      if (at < to - NEAR) return true;
    }
  }
  return false;
}
// Whether nothing is left of a shape: every place it paints, its outline's width with it, is rubbed out
export function rubbedOut(s) {
  if (!s.cuts || !s.cuts.length || s.type === "line" || s.type === "text") return false;
  return !leftBy(s, s.cuts);
}
// Where along the straight piece a→b (0 to 1) the eraser reaches: [t0, t1], or null. da and db are how far its ends
// are from the eraser's path (`away`). Along a straight piece that distance has one lowest place, so the reach ends
// once on each side of it: the cut is found there, at the eraser's edge, however far apart the points are.
function reached(a, b, da, db, away, reach) {
  if (Math.min(da, db) - dist(a, b) > reach) return null;   // too far for any of it to be reached
  const d = t => away([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
  let lo = 0, hi = 1;
  for (let i = 0; i < 32; i++) { const m1 = lo + (hi - lo) / 3, m2 = hi - (hi - lo) / 3; if (d(m1) <= d(m2)) hi = m2; else lo = m1; }
  const mid = (lo + hi) / 2, dm = d(mid), low = da <= db ? (da <= dm ? 0 : mid) : (db <= dm ? 1 : mid);
  if (Math.min(da, db, dm) > reach - 0.02) return null;   // (a touch this light is no rub: an end just cut is left be)
  const edge = (out, inn) => { for (let i = 0; i < 32; i++) { const m = (out + inn) / 2; if (d(m) > reach) out = m; else inn = m; } return out; };
  return [da > reach ? edge(0, low) : 0, db > reach ? edge(1, low) : 1];
}
// A run of points cut where the eraser reaches: the stretches it leaves, each with whether it keeps the run's first
// or last point, or null when the eraser reaches none of it
function cutRun(path, away, reach) {
  const far = path.map(away), pieces = [];
  let cur = null, cut = false;
  const add = (q, first) => { if (!cur) pieces.push(cur = { pts: [], first: !!first, last: false }); cur.pts.push(q); };
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1], b = path[i], hit = reached(a, b, far[i - 1], far[i], away, reach);
    if (!hit || hit[0] > 0) { if (!cur) add(a, i === 1); }
    if (!hit) { add(b); continue; }
    cut = true;
    if (hit[0] > 0) add([a[0] + (b[0] - a[0]) * hit[0], a[1] + (b[1] - a[1]) * hit[0]]);
    cur = null;
    if (hit[1] < 1) { add([a[0] + (b[0] - a[0]) * hit[1], a[1] + (b[1] - a[1]) * hit[1]]); add(b); }
  }
  if (cur) cur.last = true;
  return cut ? pieces : null;
}
// What is left of a shape when the eraser, a disc of radius r, has gone from `from` to p over it (a dab: p alone).
// A line, and the outline of a shape that has no fill, is cut at the eraser's edge and comes back as the pieces on
// either side (none when nothing is left). Each piece lies on the line as it was drawn: a curve's piece keeps the
// curve's own points, not a new curve through fewer of them, which would bend away from it; so a piece is not
// `smooth`. An arrowhead stays on the piece that keeps that end. A filled shape stays one shape and keeps the way as
// a cut (rubbed, above). A text, a shape that moves (its two moments cannot both be cut) and whatever the eraser
// did not reach come back as they are, [s] itself.
export function erased(s, p, r, from = p) {
  if (cuttable(s)) return rubbed(s, p, r, from);
  const liney = s.type === "line", edged = !liney && s.type !== "text" && !s.fill && !!s.stroke && s.width > 0;
  if (s.to || (!liney && !edged)) return [s];
  const reach = r + (s.width || 0) / 2, b = boxOf([s]), slack = reach + (s.smooth ? Math.hypot(b[2] - b[0], b[3] - b[1]) / 6 : 0);
  if (Math.max(p[0], from[0]) < b[0] - slack || Math.min(p[0], from[0]) > b[2] + slack
    || Math.max(p[1], from[1]) < b[1] - slack || Math.min(p[1], from[1]) > b[3] + slack) return [s];   // nowhere near
  let path, curved;
  if (liney) {
    const c = centreOf(s), own = s.points.map(q => (s.rotate ? turn(q, c, s.rotate) : q));
    curved = !!s.smooth && own.length > 2;
    path = curved ? spline(own, false) : own;
  } else {
    const ring = outlineOf(s);
    curved = s.type === "polygon" && !!s.smooth;
    path = [...ring, ring[0]];
  }
  const pieces = cutRun(path, q => segDist(q, from, p), reach);
  if (!pieces) return [s];
  if (!liney && pieces.length > 1 && pieces[0].first && pieces[pieces.length - 1].last) {   // an outline's two ends are one place
    const tail = pieces.pop();
    pieces[0] = { pts: [...tail.pts, ...pieces[0].pts.slice(1)], first: false, last: false };
  }
  const arrow = liney ? s.arrow : null, least = Math.max(s.width || 0, 1), out = [];
  const base = liney ? (({ rotate, arrow: _, smooth, ...rest }) => rest)(s) : { type: "line", points: [], fill: null, stroke: s.stroke, width: s.width };
  for (const { pts, first, last } of pieces) {
    let len = 0;
    for (let i = 1; i < pts.length; i++) len += dist(pts[i - 1], pts[i]);
    if (len < least) continue;   // a stub shorter than the line is wide is rubbed out with the rest
    const start = first && (arrow === "start" || arrow === "both"), end = last && (arrow === "end" || arrow === "both");
    const piece = { ...base, points: strokePoints(pts, curved ? TRUE_TO : 0.01) };
    if (start || end) piece.arrow = start && end ? "both" : start ? "start" : "end";
    out.push(piece);
  }
  return out;
}
// What the list of shapes calls one
export function labelOf(s) {
  const moves = s.to ? " · moves" : "";
  if (s.type === "text") return `“${s.text.length > 18 ? s.text.slice(0, 17) + "…" : s.text}”` + moves;
  if (s.type === "line") return (s.arrow ? "Arrow" : s.points.length > 2 ? "Pen line" : "Line") + moves;
  if (s.type === "ellipse") return (Math.abs(s.rx - s.ry) < 0.01 ? "Circle" : "Ellipse") + moves;
  return (s.type === "rect" ? "Rectangle" : "Shape") + moves;
}

// ---------------------------------------------------------------- a shape's move (its `to`)
export function atStart(s) { const { to, ...rest } = s; return rest; }   // the shape as drawn
export function atEnd(s) { const { to, ...rest } = s; return { ...rest, ...(to || {}) }; }   // at the end of its move
const same = (a, b) => (Array.isArray(a) || Array.isArray(b) ? JSON.stringify(a) === JSON.stringify(b) : a === b);
// The shape with `end` as where its move ends: `to` keeps only what differs
export function withEnd(s, end) {
  const start = atStart(s), to = {};
  for (const k of MOVES) {
    if (!(k in start) && !(k in end)) continue;
    const none = k === "rotate" ? 0 : null, a = start[k] ?? none, b = end[k] ?? none;
    if (!same(a, b)) to[k] = b;
  }
  return Object.keys(to).length ? { ...start, to } : start;
}
// The shape at moment t of its move (0 as drawn, 1 at its `to`): drawing.shape_at
export function shapeAt(s, t) {
  if (!s.to || t <= 0) return atStart(s);
  const end = atEnd(s);
  if (t >= 1) return end;
  const out = atStart(s);
  for (const k of NUMBERS) if (typeof out[k] === "number" || typeof end[k] === "number") out[k] = (out[k] || 0) + ((end[k] || 0) - (out[k] || 0)) * t;
  if (out.points) out.points = out.points.map((p, i) => [p[0] + (end.points[i][0] - p[0]) * t, p[1] + (end.points[i][1] - p[1]) * t]);
  out.fill = colourBetween(s.fill, end.fill, t);
  out.stroke = colourBetween(s.stroke, end.stroke, t);
  return out;
}

// ---------------------------------------------------------------- changing a shape (each returns a new one)
function mapped(s, X, Y, fx, fy, grow = 1) {   // every place through X and Y, every size by fx and fy
  const one = o => {
    const out = { ...o };
    if ("cx" in o) out.cx = X(o.cx);
    if ("cy" in o) out.cy = Y(o.cy);
    if ("rx" in o) out.rx = Math.max(0.1, o.rx * fx);
    if ("ry" in o) out.ry = Math.max(0.1, o.ry * fy);
    if ("x" in o) out.x = X(o.x);
    if ("y" in o) out.y = Y(o.y);
    if ("w" in o) out.w = Math.max(0.1, o.w * fx);
    if ("h" in o) out.h = Math.max(0.1, o.h * fy);
    if ("size" in o) out.size = o.size * fy;
    if (grow !== 1 && "r" in o) out.r = o.r * grow;
    if (grow !== 1 && "width" in o) out.width = o.width * grow;
    if (o.points) out.points = o.points.map(([a, b]) => [X(a), Y(b)]);
    return out;
  };
  const out = one(atStart(s));
  if (s.to) out.to = one(s.to);
  return out;
}
export const moved = (s, dx, dy) => mapped(s, v => v + dx, v => v + dy, 1, 1);
// The shape (and its outline's width) f times the size, about a point
export const scaled = (s, about, f) => mapped(s, v => about[0] + (v - about[0]) * f, v => about[1] + (v - about[1]) * f, f, f, f);
// The shape with its own box `from` laid over the box `to`
export function fitted(s, from, to) {
  const fx = from[2] - from[0] > 1e-6 ? (to[2] - to[0]) / (from[2] - from[0]) : 1;
  const fy = from[3] - from[1] > 1e-6 ? (to[3] - to[1]) / (from[3] - from[1]) : 1;
  return mapped(s, v => to[0] + (v - from[0]) * fx, v => to[1] + (v - from[1]) * fy, fx, fy);
}
// The shape with corner `corner` (0 nw, 1 ne, 2 se, 3 sw) of its own box dragged to p; the opposite corner stays
// where it is on the canvas even when the shape is turned. `keep` keeps its proportions (a text always does).
export function resized(s, corner, p, keep = false) {
  const box = rawBox(s), c = centreOf(s), rot = s.rotate || 0, q = rot ? turn(p, c, -rot) : p;
  const fixed = cornersOf(box)[(corner + 2) % 4], w = box[2] - box[0], hh = box[3] - box[1];
  let nw = Math.abs(q[0] - fixed[0]), nh = Math.abs(q[1] - fixed[1]);
  if (keep || s.type === "text") {
    const f = Math.max(w > 1e-6 ? nw / w : 0, hh > 1e-6 ? nh / hh : 0) || 1;
    nw = w * f; nh = hh * f;
  }
  nw = w > 1e-6 ? Math.max(nw, 1) : 0; nh = hh > 1e-6 ? Math.max(nh, 1) : 0;
  const left = q[0] < fixed[0] || (q[0] === fixed[0] && corner % 3 === 0), up = q[1] < fixed[1] || (q[1] === fixed[1] && corner < 2);
  const nb = [left ? fixed[0] - nw : fixed[0], up ? fixed[1] - nh : fixed[1], left ? fixed[0] : fixed[0] + nw, up ? fixed[1] : fixed[1] + nh];
  let out = s.type === "text" ? scaled(s, [box[0], box[1]], hh > 1e-6 ? nh / hh : 1) : fitted(s, box, nb);
  if (s.type === "text") { const b = rawBox(out); out = moved(out, nb[0] - b[0], nb[1] - b[1]); }
  if (rot) {   // the fixed corner turned about the old centre and about the new one: put it back
    const was = turn(fixed, c, rot), now = turn(fixed, centreOf(out), rot);
    out = moved(out, was[0] - now[0], was[1] - now[1]);
  }
  return out;
}
// The shape turned by deg about a point (its own turn grows by deg). `free` keeps a turn past half a circle, so
// the end of a move turns the way it was dragged.
export function turned(s, about, deg, free = false) {
  const c = centreOf(s), c2 = turn(c, about, deg), out = moved(s, c2[0] - c[0], c2[1] - c[1]);
  const fix = v => clamp(free ? v : ((v + 180) % 360 + 360) % 360 - 180, -360, 360);
  out.rotate = r2(fix((s.rotate || 0) + deg));
  if (out.to && "rotate" in out.to) out.to.rotate = r2(fix(out.to.rotate + deg));
  return out;
}
// The shape mirrored left to right about x = mid
export function flipped(s, mid) {
  const one = (o, whole) => {
    const out = { ...o };
    if ("cx" in o) out.cx = 2 * mid - o.cx;
    if ("x" in o) out.x = 2 * mid - o.x - (s.type === "rect" ? (o.w ?? whole.w) : 0);
    if (o.points) out.points = o.points.map(([a, b]) => [2 * mid - a, b]);
    if ("rotate" in o) out.rotate = -o.rotate;
    if (o.anchor && o.anchor !== "middle") out.anchor = o.anchor === "start" ? "end" : "start";
    return out;
  };
  const out = one(atStart(s), s);
  if (s.to) out.to = one(s.to, atEnd(s));
  if (s.to && s.type === "rect" && "w" in s.to && !("x" in s.to)) out.to.x = 2 * mid - s.x - s.to.w;   // (its left edge moves as it widens)
  if (s.cuts) out.cuts = s.cuts.map(c => ({ ...c, points: c.points.map(([a, b]) => [r2(c.box[0] + c.box[2] - a), b]) }));   // (each in its own box)
  return out;
}
// A line of two points with its turn worked into the points, then one end put at p
export function endMoved(s, i, p) {
  const c = centreOf(s), pts = s.points.map(q => (s.rotate ? turn(q, c, s.rotate) : [...q]));
  pts[i] = [p[0], p[1]];
  const out = { ...s, points: pts };   // (a move it has keeps its end)
  delete out.rotate;
  return out;
}
// A new look for a shape; it never ends up with nothing to show
export function restyled(s, key, value, ink = INK, thick = 4) {
  const out = { ...s };
  if (key === "fill") {
    if (s.type === "line") return s;
    if (value || (s.type !== "text" && s.stroke && s.width)) out.fill = value || null;
  } else if (key === "stroke") {
    if (value) { out.stroke = value; if (!out.width && s.type !== "text") out.width = thick; }
    else if (s.type !== "line" && s.fill) out.stroke = null;
  } else if (key === "width") {
    if (value > 0) { out.width = value; if (!out.stroke) out.stroke = ink; }
    else if (s.type !== "line" && s.fill) out.width = 0;
  } else if (key === "opacity") {
    const which = s.type === "line" || !s.fill ? "stroke" : "fill";
    out[which] = withOpacity(s[which], value);
  } else if (key === "size") { if (s.type === "text") out.size = value; }
  else if (key === "text") { if (s.type === "text" && value) out.text = value; }
  else if (key === "arrow") { if (s.type === "line") { if (value) out.arrow = value; else delete out.arrow; } }
  else if (key === "smooth") { if (s.type === "line" || s.type === "polygon") { if (value) out.smooth = true; else delete out.smooth; } }
  else if (key === "r") { if (s.type === "rect") out.r = value; }
  return out;
}

// ---------------------------------------------------------------- the model: what is drawn, and the JSON the app keeps
function tidyShape(s) {
  const out = {};
  for (const [k, v] of Object.entries(s)) {
    if (v === undefined || k[0] === "_" || (k === "smooth" && !v) || (k === "rotate" && !v) || (k === "arrow" && !v)) continue;   // (_lock, _hide: the tool's own marks)
    if (k === "points") out.points = v.map(([a, b]) => [r2(a), r2(b)]);
    else if (k === "to") { const to = tidyShape(v); if (v.rotate === 0) to.rotate = 0; if (Object.keys(to).length) out.to = to; }
    else out[k] = typeof v === "number" ? r2(v) : v;
  }
  return out;
}
function readShape(raw, big) {
  const s = copy(raw), circle = o => { if (o && "r" in o) { o.rx = o.ry = o.r; delete o.r; } };
  if (s.type === "circle") { circle(s); circle(s.to); s.type = "ellipse"; }
  s.fill = s.fill || null; s.stroke = s.stroke || null; s.width = Number(s.width) || 0;
  if (s.type === "text") { s.anchor = s.anchor || "middle"; s.size = Number(s.size) || big / 20; s.fill = s.fill || "#000000"; }
  if (s.type === "line") { s.stroke = s.stroke || "#000000"; s.width = s.width || big / 100; if (s.arrow === true) s.arrow = "end"; }
  if (s.type === "rect") s.r = Number(s.r) || 0;
  return s;
}
// What the tool works on, from a kept drawing (or nothing): a picture is one part, a character has several
export function toModel(kind, drawing, defaults = {}) {
  const d = drawing || {}, [W, H] = SIZES[kind] || SIZES.picture;
  const m = { name: String(d.name || ""), width: Number(d.width) || W, height: Number(d.height) || H, background: d.background || null,
    seconds: Number(d.seconds) || Number(defaults.seconds) || 4, play: d.play === "hold" ? "hold" : "back", by: d.by === "claude" ? "claude" : "you" };
  const big = Math.max(m.width, m.height), shapes = list => (list || []).map(s => readShape(s, big));
  const part = (p, i) => ({ id: p.id || null, name: String(p.name || `Part ${i + 1}`), shapes: shapes(p.shapes), mouth: p.mouth || null,
    pivot: Array.isArray(p.pivot) ? [Number(p.pivot[0]), Number(p.pivot[1])] : null, parent: p.parent || null });
  if (kind === "character") m.parts = (Array.isArray(d.parts) && d.parts.length ? d.parts : [{ name: "Body", shapes: d.shapes }]).map(part);
  else m.parts = [part({ name: "Drawing", shapes: d.shapes || (d.parts || []).flatMap(p => p.shapes || []) }, 0)];
  return m;
}
// The drawing as the app keeps it: a picture {name, width, height, background, shapes, by, seconds, play}, or a
// character {name, width, height, by, parts: [{name, shapes, mouth, pivot, parent}]} (parts without a shape are left out)
export function fromModel(kind, m) {
  if (kind !== "character") {
    const shapes = m.parts.flatMap(p => p.shapes).map(s => tidyShape(kind === "scene" ? s : atStart(s)));
    const out = { name: m.name.trim(), width: m.width, height: m.height, background: m.background || null, shapes, by: m.by };
    if (shapes.some(s => s.to)) Object.assign(out, { seconds: m.seconds, play: m.play });
    return out;
  }
  const parts = m.parts.filter(p => p.shapes.length), names = new Set(parts.map(p => p.name));
  return { name: m.name.trim() || "Character", width: m.width, height: m.height, by: m.by,
    parts: parts.map(p => ({ ...(p.id ? { id: p.id } : {}), name: p.name, shapes: p.shapes.map(s => tidyShape(atStart(s))),
      ...(p.mouth ? { mouth: p.mouth } : {}), ...(p.pivot ? { pivot: p.pivot.map(r2) } : {}),
      ...(p.parent && p.parent !== p.name && names.has(p.parent) ? { parent: p.parent } : {}) })) };
}
// A simple figure to start a character from (600 × 800): parts with their pivots and what each follows
const SKIN = "#f5d0a9", SHIRT = "#3b82f6", LEGS = "#1f2937", line = { stroke: INK, width: 6 };
export const FIGURE = [
  { name: "Left leg", parent: "Body", pivot: [254, 585], shapes: [{ type: "rect", x: 222, y: 560, w: 64, h: 196, r: 26, fill: LEGS, ...line }] },
  { name: "Right leg", parent: "Body", pivot: [346, 585], shapes: [{ type: "rect", x: 314, y: 560, w: 64, h: 196, r: 26, fill: LEGS, ...line }] },
  { name: "Body", shapes: [{ type: "rect", x: 200, y: 330, w: 200, h: 270, r: 60, fill: SHIRT, ...line }] },
  { name: "Left arm", parent: "Body", pivot: [178, 368], shapes: [{ type: "rect", x: 150, y: 345, w: 56, h: 200, r: 28, fill: SHIRT, ...line },
    { type: "ellipse", cx: 178, cy: 548, rx: 30, ry: 30, fill: SKIN, ...line }] },
  { name: "Right arm", parent: "Body", pivot: [422, 368], shapes: [{ type: "rect", x: 394, y: 345, w: 56, h: 200, r: 28, fill: SHIRT, ...line },
    { type: "ellipse", cx: 422, cy: 548, rx: 30, ry: 30, fill: SKIN, ...line }] },
  { name: "Head", parent: "Body", pivot: [300, 332], shapes: [{ type: "ellipse", cx: 300, cy: 215, rx: 120, ry: 125, fill: SKIN, ...line },
    { type: "ellipse", cx: 255, cy: 195, rx: 13, ry: 17, fill: INK, stroke: null, width: 0 }, { type: "ellipse", cx: 345, cy: 195, rx: 13, ry: 17, fill: INK, stroke: null, width: 0 }] },
  { name: "Mouth", parent: "Head", mouth: "auto", shapes: [{ type: "line", points: [[262, 262], [300, 280], [338, 262]], smooth: true, fill: null, stroke: INK, width: 8 }] },
];

// ---------------------------------------------------------------- drawing a shape on the canvas (SVG)
function el(tag, attrs, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) e.setAttribute(k, v);
  e.append(...kids.filter(k => k != null && k !== false));
  return e;
}
const setKids = (node, ...kids) => node.replaceChildren(...kids.flat(Infinity).filter(k => k != null && k !== false));   // (the DOM writes a null or a list as words)
const pathOf = (pts, closed) => "M" + pts.map(p => `${r2(p[0])} ${r2(p[1])}`).join("L") + (closed ? "Z" : "");
// What is rubbed out of a shape, as a mask: white where it shows, and each way of the eraser black, laid from the
// cut's box onto the shape's own (a shape resized one way only has its cuts stretched with it)
let cutSeq = 0;
function cutMask(s, id) {
  const b = rawBox(s), pad = (s.stroke && s.width ? s.width : 0) + 2;
  const area = { x: b[0] - pad, y: b[1] - pad, width: b[2] - b[0] + 2 * pad, height: b[3] - b[1] + 2 * pad };
  return el("mask", { id, maskUnits: "userSpaceOnUse", ...area }, el("rect", { ...area, fill: "#ffffff" }), ...s.cuts.map(c => {
    const [fx, fy, x0, y0] = cutFit(s, c);
    const way = c.points.length === 1 ? el("circle", { cx: c.points[0][0], cy: c.points[0][1], r: c.width / 2, fill: "#000000" })
      : el("polyline", { points: c.points.map(q => `${q[0]},${q[1]}`).join(" "), fill: "none", stroke: "#000000", "stroke-width": c.width,
        "stroke-linecap": "round", "stroke-linejoin": "round" });
    return el("g", { transform: `matrix(${fx} 0 0 ${fy} ${x0 - c.box[0] * fx} ${y0 - c.box[1] * fy})` }, way);
  }));
}
export function shapeNode(s) {
  const paint = { fill: s.fill || "none", stroke: s.stroke && s.width ? s.stroke : "none", "stroke-width": s.width || 0,
    "stroke-linejoin": "round", "stroke-linecap": "round" };
  let node;
  if (s.type === "ellipse") node = el("ellipse", { cx: s.cx, cy: s.cy, rx: s.rx, ry: s.ry, ...paint });
  else if (s.type === "rect") node = el("rect", { x: s.x, y: s.y, width: s.w, height: s.h, rx: Math.min(s.r || 0, s.w / 2, s.h / 2), ...paint });
  else if (s.type === "text") {
    node = el("text", { x: s.x, y: s.y, "font-size": s.size, "text-anchor": s.anchor || "middle", "dominant-baseline": "central", class: "draw-text",
      ...paint, fill: s.fill || "#000000", "stroke-width": (s.width || 0) * 2, "paint-order": "stroke" });
    node.textContent = s.text;
  } else if (s.type === "polygon") node = el("path", { d: pathOf(s.smooth ? spline(s.points, true) : s.points, true), ...paint });
  else {
    const pts = s.smooth ? spline(s.points, false) : s.points;
    const { line: cut, heads } = s.arrow && s.stroke && s.width ? arrowHeads(pts, s.width, s.arrow) : { line: pts, heads: [] };
    node = el("g", {}, el("path", { d: pathOf(cut, false), ...paint, fill: "none" }),
      ...heads.map(hd => el("polygon", { points: hd.map(p => `${r2(p[0])},${r2(p[1])}`).join(" "), fill: s.stroke })));
  }
  if (s.rotate) { const c = centreOf(s); node.setAttribute("transform", `rotate(${r2(s.rotate)} ${r2(c[0])} ${r2(c[1])})`); }
  if (s.cuts && s.cuts.length && s.type !== "line" && s.type !== "text") {   // (the mask turns with the shape: it is in the shape's own frame)
    const id = `draw-cut-${++cutSeq}`;
    node.setAttribute("mask", `url(#${id})`);
    return el("g", {}, cutMask(s, id), node);
  }
  return node;
}

// ---------------------------------------------------------------- the tool
const icon = d => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
export const TOOLS = [
  ["select", "Select", "v", "M5 3l12 9-5.2.9L15 19l-2.3 1.1-3-6.2L5 17z", "Click a shape to pick it; drag to move it, a corner to resize it, the round handle to turn it. Shift adds to what is picked."],
  ["pen", "Pen", "p", "M4 20l1-5L16 4l4 4L9 19z M14 6l4 4", "Drag to draw a line."],
  ["blob", "Shape", "b", "M7 6c4-3 11-1 11 5s-3 9-8 8-7-9-3-13z", "Drag around an outline: it closes and fills."],
  ["line", "Line", "l", "M5 19L19 5", "Drag from one end to the other. Shift keeps it level, upright or at 45°."],
  ["arrow", "Arrow", "a", "M5 19L19 5 M11 5h8v8", "Drag from the tail to the tip."],
  ["rect", "Rectangle", "r", "M4 6h16v12H4z", "Drag from corner to corner. Shift makes a square."],
  ["ellipse", "Ellipse", "e", "M3.5 12a8.5 6.5 0 1 0 17 0a8.5 6.5 0 1 0-17 0z", "Drag from corner to corner. Shift makes a circle."],
  ["text", "Text", "t", "M6 6h12 M12 6v13 M9.5 19h5", "Type the words below, then click where they go."],
  ["erase", "Eraser", "x", "M8 19l-4-4L14 5l6 6-8 8z M9.5 9.5l6 6 M8 19h11", "Drag over a line or a shape to rub part of it out. Hold Shift to remove whole whatever the eraser touches. A text goes whole by a click."],
];
const DRAWS = ["pen", "blob", "line", "arrow", "rect", "ellipse"];
const EYE = "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M12 9.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5z", EYE_OFF = EYE + " M4 4l16 16";
const LOCK = "M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 7 0v3", LOCK_OFF = "M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 6.7-1.4";
const small = d => icon(d).replace('width="20" height="20"', 'width="15" height="15"');
const angleAt = (p, c) => Math.atan2(p[1] - c[1], p[0] - c[0]) * 180 / Math.PI;

class DrawTool {
  constructor(o) {
    this.o = o; this.h = o.h; this.kind = o.kind || "picture";
    this.palette = paletteFrom(o.colours);
    this.steady = o.steady !== false;
    this.m = toModel(this.kind, o.drawing, { seconds: o.seconds });
    this.part = this.m.parts.length - 1;   // the part being drawn on (a picture has one)
    this.sel = new Set();                  // the picked shapes, as places in the part's list
    this.tool = this.count() ? "select" : "pen";
    this.view = "start";                   // a scene's picture: as drawn, or at the end of its move
    const big = Math.max(this.m.width, this.m.height);
    this.style = { fill: this.palette.find(c => c !== INK && c !== "#ffffff") || this.palette[0], ink: INK, stroke: INK,
      width: Math.round(big / 160), size: Math.round(big / 16), text: "", opacity: 100, r: 0, eraser: Math.round(big / 40), whole: false };
    this.trace = null;                     // a picture under the canvas to draw over: {url, name, own, opacity, top}; never kept
    this.hover = null;                     // where the pointer is, for the eraser's ring
    this.first = JSON.stringify(this.m);
    this.past = [this.first]; this.at = 0;
    this.drag = null; this.busy = false; this.note = ""; this.bad = false; this.leaving = false; this.playing = false;
    this.onKey = e => this.key(e);
    this.shift = false;                    // whether Shift is held: the eraser then removes whole shapes
    this.onShift = e => {                  // (its ring shows that from the moment the key goes down)
      if (e.key !== "Shift") return;
      this.shift = e.type === "keydown";
      if (this.ring) this.ring.setAttribute("class", "draw-ring" + (this.whole() ? " whole" : ""));
    };
  }
  get shapes() { return this.m.parts[this.part].shapes; }
  get big() { return Math.max(this.m.width, this.m.height); }
  get unit() { const m = this.svg.getScreenCTM(); return m && m.a ? 1 / m.a : 1; }   // drawing units in one screen pixel
  get changed() { return this.past[this.at] !== this.first; }
  count() { return this.m.parts.reduce((n, p) => n + p.shapes.length, 0); }
  shown(s) { return this.view === "end" ? atEnd(s) : atStart(s); }
  picked() { return [...this.sel].sort((a, b) => a - b).filter(j => j < this.shapes.length); }
  one() { const p = this.picked(); return p.length === 1 ? this.shapes[p[0]] : null; }
  say(text, bad = false) { this.note = text; this.bad = bad; if (this.status) { this.status.textContent = text || this.hint(); this.status.className = "draw-status" + (bad && text ? " bad" : ""); } }

  // ---------------------------------------------------------------- history
  commit() {
    const now = JSON.stringify(this.m);
    if (now === this.past[this.at]) return;
    this.past = this.past.slice(Math.max(0, this.at - 98), this.at + 1);
    this.past.push(now);
    this.at = this.past.length - 1;
    this.leaving = false; this.note = "";
  }
  step(by) {
    const to = this.at + by;
    if (to < 0 || to >= this.past.length) return;
    this.at = to;
    this.m = JSON.parse(this.past[to]);
    this.part = Math.min(this.part, this.m.parts.length - 1);
    this.sel = new Set();
    this.render();
  }

  // ---------------------------------------------------------------- the page
  mount() {
    const h = this.h;
    this.svg = el("svg", { class: "draw-canvas", role: "img", "aria-label": "The drawing" });
    this.svg.addEventListener("pointerdown", e => this.down(e));
    this.svg.addEventListener("pointermove", e => this.move(e));
    this.svg.addEventListener("pointerup", e => this.up(e));
    this.svg.addEventListener("pointercancel", e => this.up(e));
    this.svg.addEventListener("lostpointercapture", e => this.up(e));   // however a drag ends, it ends
    // A finger's stroke is the tool's own. Left to the browser, a quick one counts as a fling, and the browser then
    // swallows the tap that follows within a moment: a tool's button or Undo would not answer.
    this.svg.addEventListener("touchstart", e => { if (e.cancelable) e.preventDefault(); }, { passive: false });
    this.svg.addEventListener("pointerleave", () => { this.hover = null; if (this.ring) this.ring.setAttribute("visibility", "hidden"); });
    this.top = h("div", { class: "draw-top" });
    this.tools = h("div", { class: "draw-tools", role: "toolbar", "aria-label": "Drawing tools" });
    this.side = h("div", { class: "draw-side" });
    this.options = h("div", { class: "draw-options" });
    this.status = h("p", { class: "draw-status", role: "status" });
    this.root = h("div", { class: "draw-back", role: "dialog", "aria-modal": "true", "aria-label": this.o.title || "Draw" },
      this.top, h("div", { class: "draw-body" }, this.tools, h("div", { class: "draw-stage" }, this.svg), this.side), this.options, this.status);
    document.body.append(this.root);
    document.addEventListener("keydown", this.onKey, true);
    document.addEventListener("keydown", this.onShift, true);
    document.addEventListener("keyup", this.onShift, true);
    this.onResize = () => this.draw();
    window.addEventListener("resize", this.onResize);
    this.render();
    if (document.fonts && document.fonts.load) document.fonts.load("700 20px Geist").then(() => { if (this.root.isConnected) this.draw(); }).catch(() => {});
  }
  close() {
    document.removeEventListener("keydown", this.onKey, true);
    document.removeEventListener("keydown", this.onShift, true);
    document.removeEventListener("keyup", this.onShift, true);
    window.removeEventListener("resize", this.onResize);
    this.setTrace(null, false);
    this.root.remove();
    if (this.o.onClose) this.o.onClose();
  }
  hint() {
    if (this.view === "end") return "The end of the move: move, turn, resize or recolour the shapes that change. Everything else stays still.";
    const t = TOOLS.find(x => x[0] === this.tool);
    return t ? t[4] : "";
  }

  render() {
    this.sel = new Set(this.picked());
    this.renderTop(); this.renderTools(); this.renderSide(); this.renderOptions();
    this.say(this.note, this.bad);
    this.draw();
  }
  renderTop() {
    const h = this.h, o = this.o, kinds = o.kinds || [];
    const label = { picture: "Picture", character: "Character", scene: "Picture" };
    setKids(this.top,
      h("h2", {}, o.title || "Draw"),
      h("input", { id: "draw-name", class: "draw-name", maxlength: 80, placeholder: this.kind === "character" ? "The character's name" : "Name (optional)", "aria-label": "Name",
        value: this.m.name, oninput: e => { this.m.name = e.target.value; }, onchange: () => this.commit() }),
      kinds.length > 1 ? h("div", { class: "seg draw-kind", role: "group", "aria-label": "What you are drawing" }, kinds.map(k =>
        h("button", { type: "button", class: this.kind === k ? "active" : "", "aria-pressed": String(this.kind === k), "data-kind": k, onclick: () => this.setKind(k) }, label[k]))) : null,
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "small", id: "draw-undo", disabled: this.at <= 0, title: "Undo (Ctrl+Z)", onclick: () => this.step(-1) }, "Undo"),
      h("button", { type: "button", class: "small", id: "draw-redo", disabled: this.at >= this.past.length - 1, title: "Redo (Ctrl+Y)", onclick: () => this.step(1) }, "Redo"),
      this.leaving ? [h("button", { type: "button", id: "draw-discard", disabled: this.busy, onclick: () => this.close() }, "Discard the changes"),
        h("button", { type: "button", onclick: () => { this.leaving = false; this.renderTop(); } }, "Keep drawing")]
        : h("button", { type: "button", id: "draw-cancel", disabled: this.busy, onclick: () => { if (this.changed) { this.leaving = true; this.renderTop(); } else this.close(); } }, "Cancel"),
      (o.saves || [{ id: "save", label: "Save", primary: true }]).map(s => h("button", { type: "button", class: s.primary ? "primary" : "", id: `draw-save-${s.id}`,
        disabled: this.busy || !this.count(), title: this.count() ? null : "Draw something first", onclick: () => this.save(s.id) }, this.busy && s.primary ? "Saving…" : s.label)));
  }
  renderTools() {
    const h = this.h;
    this.tools.replaceChildren(...TOOLS.map(([id, name, key, d]) => h("button", { type: "button", class: "draw-tool" + (this.tool === id ? " active" : ""),
      "data-tool": id, "aria-pressed": String(this.tool === id), title: `${name} (${key.toUpperCase()})`, onclick: () => this.setTool(id) },
      h("span", { html: icon(d) }), h("span", {}, name))));
  }
  swatches(id, label, current, pick, none) {   // a row of colours: none (when allowed), the palette, any other
    const h = this.h, now = current ? solid(current) : null;
    return h("div", { class: "draw-swatches", id, role: "group", "aria-label": label }, h("span", { class: "muted small" }, label),
      none ? h("button", { type: "button", class: "draw-swatch none" + (!current ? " on" : ""), title: none, "aria-label": none, "aria-pressed": String(!current), "data-colour": "", onclick: () => pick(null) }) : null,
      this.palette.map(c => h("button", { type: "button", class: "draw-swatch" + (now === c ? " on" : ""), style: `background:${c}`, title: c, "aria-label": c, "aria-pressed": String(now === c),
        "data-colour": c, onclick: () => pick(c) })),
      h("input", { type: "color", class: "draw-any", title: "Another colour", "aria-label": `${label}: another colour`, value: now || "#000000", onchange: e => pick(e.target.value) }));
  }
  renderOptions() {
    const h = this.h, st = this.style, s = this.one(), shown = s ? this.shown(s) : null, n = this.sel.size;
    const texty = this.tool === "text" || (shown && shown.type === "text"), liney = shown ? shown.type === "line" : ["pen", "line", "arrow"].includes(this.tool);
    const fill = shown ? shown.fill : texty ? st.ink : st.fill, stroke = shown ? (shown.width || shown.type === "text" ? shown.stroke : null) : st.stroke;
    const width = shown ? shown.width : st.width, see = shown ? opacityOf(liney ? shown.stroke : shown.fill || shown.stroke) : st.opacity;
    const slider = (id, text, min, max, step, value, key, unit = "") => {
      const out = h("output", { class: "muted small" }, `${Math.round(value)}${unit}`);
      return h("label", { class: "draw-slider" }, h("span", { class: "muted small" }, text),
        h("input", { type: "range", id, min, max, step, value, oninput: e => { out.textContent = `${e.target.value}${unit}`; this.set(key, Number(e.target.value), false); },
          onchange: e => this.set(key, Number(e.target.value)) }), out);
    };
    const act = (id, text, fn, title) => h("button", { type: "button", class: "small", id, title, onclick: fn }, text);
    if (this.tool === "erase") {
      const most = Math.round(this.big / 8), least = Math.max(2, Math.round(this.big / 200));
      setKids(this.options, slider("draw-eraser", "Eraser size", least, most, 1, clamp(Math.round(st.eraser), least, most), "eraser"),
        h("label", { class: "draw-check", title: "The eraser removes whole whatever it touches. Shift does the same while you hold it." },
          h("input", { type: "checkbox", id: "draw-whole", checked: !!st.whole, onchange: e => { st.whole = e.target.checked; this.draw(); } }), "Remove whole shapes"),
        h("span", { class: "muted small" }, "Shift does the same while you hold it. The eraser rubs out what is on top: what a filled shape covers stays until that is rubbed away. ",
          "It leaves alone what is locked or hidden in the list of shapes. A text, or a shape that moves, goes whole by a click."));
      return;
    }
    setKids(this.options,
      liney && !texty ? null : this.swatches("draw-fill", texty ? "Colour" : "Fill", fill, c => this.set("fill", c), texty ? null : "No fill"),
      this.swatches("draw-stroke", "Outline", stroke, c => this.set("stroke", c), liney ? null : "No outline"),
      slider("draw-width", texty ? "Outline width" : "Width", 0, Math.round(this.big / 20), 1, clamp(Math.round(width || 0), 0, Math.round(this.big / 20)), "width"),
      slider("draw-opacity", "Opacity", 10, 100, 5, clamp(see, 10, 100), "opacity", "%"),
      texty ? [h("label", { class: "draw-words" }, h("span", { class: "muted small" }, "Text"),
        h("input", { id: "draw-text", maxlength: TEXT_MAX, placeholder: "Type the words, then click the canvas", value: shown ? shown.text : st.text,
          oninput: e => { if (shown) this.set("text", e.target.value.replace(/\s+/g, " ").trim(), false); else st.text = e.target.value; },
          onchange: e => { if (shown) this.set("text", e.target.value.replace(/\s+/g, " ").trim()); } })),
        slider("draw-size", "Size", Math.round(this.big / 60), Math.round(this.big / 4), 1, clamp(Math.round(shown ? shown.size : st.size), Math.round(this.big / 60), Math.round(this.big / 4)), "size")] : null,
      shown && shown.type === "line" ? h("label", { class: "draw-pick" }, h("span", { class: "muted small" }, "Arrowheads"),
        h("select", { id: "draw-arrow", onchange: e => this.set("arrow", e.target.value) },
          [["", "None"], ["end", "At the end"], ["start", "At the start"], ["both", "Both ends"]].map(([v, t]) => h("option", { value: v, selected: (shown.arrow || "") === v ? true : null }, t)))) : null,
      shown && (shown.type === "line" || shown.type === "polygon") && shown.points.length > 2 ? h("label", { class: "draw-check" },
        h("input", { type: "checkbox", id: "draw-smooth", checked: !!shown.smooth, onchange: e => this.set("smooth", e.target.checked) }), "Smooth") : null,
      shown && shown.type === "rect" ? slider("draw-round", "Round corners", 0, Math.round(Math.min(shown.w, shown.h) / 2), 1, clamp(Math.round(shown.r || 0), 0, Math.round(Math.min(shown.w, shown.h) / 2)), "r")
        : !shown && this.tool === "rect" ? slider("draw-round", "Round corners", 0, Math.round(this.big / 8), 1, clamp(Math.round(st.r || 0), 0, Math.round(this.big / 8)), "r") : null,
      n ? h("div", { class: "draw-acts", role: "group", "aria-label": "The picked shapes" },
        act("draw-front", "To front", () => this.order("front"), "In front of every other shape (])"), act("draw-forward", "Forward", () => this.shift(1), "One place forward (Ctrl+])"),
        act("draw-backward", "Backward", () => this.shift(-1), "One place back (Ctrl+[)"), act("draw-back-one", "To back", () => this.order("back"), "Behind every other shape ([)"),
        act("draw-copy", "Duplicate", () => this.duplicate(), "Ctrl+D"), act("draw-flip", "Flip", () => this.flip(), "Mirror left to right"),
        this.kind === "scene" && this.picked().some(j => this.shapes[j].to) ? act("draw-still", "Clear its move", () => this.still(), "The shape stays as it is at the start") : null,
        act("draw-delete", "Delete", () => this.remove(), "Delete")) : null);
  }
  renderSide() {
    const h = this.h, m = this.m, kids = [];
    if (this.o.note) kids.push(h("p", { class: "draw-note muted small" }, this.o.note));
    if (this.kind !== "character") {
      kids.push(h("h3", {}, "Paper"), this.swatches("draw-paper", "Background", m.background, c => { m.background = c; this.commit(); this.render(); },
        this.kind === "scene" ? "White paper" : "None: see-through"));
      kids.push(h("p", { class: "muted small" }, this.kind === "scene" ? "The picture fills the scene. Without a background it is drawn on white."
        : m.background ? "With a background the picture is a backdrop: the whole canvas, not see-through." : "Without a background the picture is cut out around what you drew, see-through: an item or a character to place over a scene."));
    }
    if (this.kind === "picture") kids.push(h("label", { class: "draw-pick" }, h("span", { class: "muted small" }, "Canvas"),
      h("select", { id: "draw-canvas-size", onchange: e => { const [w, hh] = e.target.value.split("x").map(Number); m.width = w; m.height = hh; this.commit(); this.render(); } },
        [...CANVASES, ...(CANVASES.some(c => c[0] === m.width && c[1] === m.height) ? [] : [[m.width, m.height, `${m.width} × ${m.height}`]])].map(([w, hh, t]) =>
          h("option", { value: `${w}x${hh}`, selected: w === m.width && hh === m.height ? true : null }, t)))));
    if (this.kind === "scene") kids.push(...this.moveControls());
    if (this.kind === "character") kids.push(...this.partControls());
    kids.push(...this.listControls(), ...this.traceControls());
    kids.push(h("p", { class: "muted small draw-count" }, `${this.count()} of ${MAX_SHAPES} shapes`));
    setKids(this.side, kids);
  }
  // The shapes of the part being drawn on, the one in front first: pick one that another covers, lock one so a
  // click or the eraser cannot touch it, hide one while drawing under it. A locked or hidden shape is still saved.
  listControls() {
    const h = this.h, part = this.m.parts[this.part], list = part.shapes, what = this.kind === "character" ? "character" : "picture";
    const hidden = list.filter(s => s._hide).length, locked = list.filter(s => s._lock).length;
    const mark = (s, j, key, on, off, onTitle, offTitle) => h("button", { type: "button", class: "draw-mark" + (s[key] ? " on" : ""), "data-mark": key.slice(1),
      "aria-pressed": String(!!s[key]), title: s[key] ? onTitle : offTitle, "aria-label": `${s[key] ? onTitle : offTitle}: ${labelOf(s)}`, onclick: () => this.mark(j, key) },
      h("span", { html: small(s[key] ? on : off) }));
    const rows = list.map((s, j) => {
      const shown = this.shown(s), colour = shown.type === "line" || !shown.fill ? shown.stroke : shown.fill, off = !!(s._lock || s._hide);
      return h("div", { class: "draw-row" + (this.sel.has(j) ? " on" : "") + (s._hide ? " hidden" : ""), role: "listitem", "data-shape": j },
        h("button", { type: "button", class: "draw-row-pick", disabled: off, "aria-pressed": String(this.sel.has(j)),
          title: off ? "Unlock it or show it to pick it" : "Pick this shape (Shift adds it to what is picked)", onclick: e => this.pickRow(j, e.shiftKey) },
          h("span", { class: "draw-chip", style: `background:${colour ? solid(colour) : "transparent"}` }), h("span", { class: "draw-row-name" }, labelOf(shown))),
        mark(s, j, "_hide", EYE_OFF, EYE, "Show it again", "Hide it while you draw"),
        mark(s, j, "_lock", LOCK, LOCK_OFF, "Unlock it", "Lock it: a click or the eraser cannot touch it"));
    }).reverse();
    return [h("h3", {}, this.kind === "character" ? `Shapes of ${part.name}` : "Shapes"),
      list.length ? h("div", { class: "draw-list", role: "list", "aria-label": "The shapes, the one in front first" }, rows)
        : h("p", { class: "muted small" }, "Nothing is drawn here yet."),
      hidden || locked ? h("p", { class: "muted small", id: "draw-marked" }, [hidden ? `${hidden} hidden` : "", locked ? `${locked} locked` : ""].filter(Boolean).join(", "),
        ` while you draw. Everything is still part of the ${what}.`) : null];
  }
  // A picture under the canvas to draw over: one the page offers (the scene's picture, the edit's pictures) or a
  // file from this computer, which stays in the browser. A guide only: never part of what is saved.
  traceControls() {
    const h = this.h, t = this.trace, offered = this.o.traces || [], at = t && !t.own ? offered.findIndex(x => x.url === t.url) : -1;
    const file = h("input", { type: "file", id: "draw-trace-input", accept: "image/*", hidden: true,
      onchange: e => { const f = e.target.files && e.target.files[0]; if (f) this.setTrace({ url: URL.createObjectURL(f), name: f.name, own: true }); } });
    return [h("h3", {}, "Trace"),
      h("p", { class: "muted small" }, "Put a picture under the canvas and draw over it. It is a guide only: it is not saved with the drawing."),
      offered.length || t ? h("select", { id: "draw-trace", "aria-label": "The picture to trace", onchange: e => this.setTrace(e.target.value === "" ? null : offered[Number(e.target.value)]) },
        h("option", { value: "", selected: !t ? true : null }, "No picture"),
        offered.map((x, k) => h("option", { value: String(k), selected: at === k ? true : null }, x.label)),
        t && at < 0 ? h("option", { value: "own", selected: true }, `${t.name} (from this computer)`) : null) : null,
      h("div", { class: "row" }, h("button", { type: "button", class: "small", id: "draw-trace-file", onclick: () => file.click() }, "A picture from this computer…"), file),
      t ? [(() => {
        const out = h("output", { class: "muted small" }, `${t.opacity}%`);
        return h("label", { class: "draw-slider" }, h("span", { class: "muted small" }, "Strength"),
          h("input", { type: "range", id: "draw-trace-opacity", min: 10, max: 100, step: 5, value: t.opacity,
            oninput: e => { t.opacity = Number(e.target.value); out.textContent = `${t.opacity}%`; this.draw(); } }), out);
      })(),
      h("label", { class: "draw-check" }, h("input", { type: "checkbox", id: "draw-trace-top", checked: !!t.top, onchange: e => { t.top = e.target.checked; this.draw(); } }),
        "Over the drawing")] : null];
  }
  setTrace(t, show = true) {
    const old = this.trace;
    if (old && old.own && (!t || t.url !== old.url)) URL.revokeObjectURL(old.url);
    this.trace = t ? { url: t.url, name: t.name || t.label || "Picture", own: !!t.own, opacity: old ? old.opacity : 45, top: old ? old.top : false } : null;
    if (show) this.render();
  }
  moveControls() {
    const h = this.h, m = this.m, moving = m.parts[0].shapes.filter(s => s.to).length;
    const tab = (v, text) => h("button", { type: "button", class: this.view === v ? "active" : "", "aria-pressed": String(this.view === v), "data-view": v,
      onclick: () => { this.view = v; this.note = ""; this.render(); } }, text);
    return [h("h3", {}, "Movement"),
      h("p", { class: "muted small" }, "A picture can show one simple change: draw it as it starts, then choose The end and move, turn, resize or recolour what changes."),
      h("div", { class: "seg draw-view", role: "group", "aria-label": "Which moment of the move is shown" }, tab("start", "The start"), tab("end", "The end")),
      h("p", { class: "muted small", id: "draw-moving" }, moving ? `${moving} shape${moving === 1 ? " moves" : "s move"}.` : "Nothing moves yet: the picture is a still."),
      moving ? [h("label", { class: "draw-pick" }, h("span", { class: "muted small" }, "It takes"),
        h("input", { type: "number", id: "draw-seconds", min: 1, max: 12, step: 0.5, value: m.seconds, style: "width:4.5rem",
          onchange: e => { m.seconds = clamp(Number(e.target.value) || 4, 1, 12); e.target.value = m.seconds; this.commit(); } }), h("span", { class: "muted small" }, "seconds")),
        h("label", { class: "draw-pick" }, h("span", { class: "muted small" }, "Then it"),
          h("select", { id: "draw-play", onchange: e => { m.play = e.target.value; this.commit(); } },
            [["back", "goes back, again and again"], ["hold", "stays as it ended"]].map(([v, t]) => h("option", { value: v, selected: m.play === v ? true : null }, t)))),
        h("button", { type: "button", class: "small", id: "draw-play-move", disabled: this.playing, onclick: () => this.play() }, "Play the move")] : null];
  }
  partControls() {
    const h = this.h, m = this.m, part = m.parts[this.part], i = this.part;
    const follows = name => { const seen = new Set(); let cur = name; while (cur && !seen.has(cur)) { if (cur === part.name) return true; seen.add(cur); cur = (m.parts.find(p => p.name === cur) || {}).parent; } return false; };
    return [h("h3", {}, "Parts"),
      h("p", { class: "muted small" }, "Draw each thing that moves by itself as its own part: an arm, the head, the mouth. They are drawn back to front in this order; you draw on the part that is picked."),
      h("div", { class: "draw-parts" }, m.parts.map((p, j) => h("button", { type: "button", class: "small" + (j === i ? " primary" : ""), "aria-pressed": String(j === i), "data-part": j,
        onclick: () => { this.part = j; this.sel = new Set(); this.render(); } }, p.name, p.mouth ? " · mouth" : "", p.shapes.length ? "" : " (empty)"))),
      h("div", { class: "row" },
        h("button", { type: "button", class: "small", id: "draw-part-add", disabled: m.parts.length >= MAX_PARTS, onclick: () => this.addPart() }, "Add a part"),
        this.count() ? null : h("button", { type: "button", class: "small", id: "draw-figure", onclick: () => this.figure() }, "Start from a simple figure")),
      h("label", { class: "draw-pick" }, h("span", { class: "muted small" }, "Name"),
        h("input", { id: "draw-part-name", maxlength: 40, value: part.name, onchange: e => this.renamePart(e.target.value) })),
      this.o.starters ? h("p", { class: "muted small", id: "draw-starters" }, "The name counts: a new character starts with poses for the parts called arm, leg and head ",
        "(Left arm, Right leg). An arm waves, two arms cheer, two legs step, the head nods, and every character can jump.") : null,
      h("label", { class: "draw-pick" }, h("span", { class: "muted small" }, "Follows"),
        h("select", { id: "draw-part-parent", onchange: e => { part.parent = e.target.value || null; this.commit(); this.render(); } },
          h("option", { value: "", selected: !part.parent ? true : null }, "Nothing (the whole character)"),
          m.parts.filter(p => p !== part && !follows(p.name)).map(p => h("option", { value: p.name, selected: part.parent === p.name ? true : null }, p.name)))),
      h("label", { class: "draw-check" }, h("input", { type: "checkbox", id: "draw-part-mouth", checked: !!part.mouth,
        onchange: e => { for (const p of m.parts) if (p !== part && e.target.checked) p.mouth = null; part.mouth = e.target.checked ? "auto" : null; this.commit(); this.render(); } }),
        "This part is the mouth"),
      h("p", { class: "muted small" }, part.mouth && part.mouth !== "auto" ? "Its open shapes were drawn with it and are kept."
        : "Draw the mouth closed. The app draws it open in three shapes, and it moves with the character's voice."),
      h("div", { class: "row" },
        h("button", { type: "button", class: "small", disabled: i <= 0, onclick: () => this.movePart(-1) }, "Further back"),
        h("button", { type: "button", class: "small", disabled: i >= m.parts.length - 1, onclick: () => this.movePart(1) }, "Further front"),
        h("button", { type: "button", class: "small", id: "draw-part-delete", disabled: m.parts.length < 2, onclick: () => this.deletePart() }, "Delete part")),
      h("p", { class: "muted small" }, "With Select, drag the ⊕ mark to where the part turns: a shoulder, the neck. Double-click it to put it back in the middle.")];
  }

  // ---------------------------------------------------------------- the canvas
  draw(t = null) {
    const m = this.m, cell = this.big / 40;
    this.svg.setAttribute("viewBox", `0 0 ${m.width} ${m.height}`);
    this.svg.setAttribute("class", `draw-canvas tool-${this.tool}`);
    const u = this.unit;   // (after the box is set: it decides the scale)
    const defs = el("defs", {}, el("pattern", { id: "draw-check", width: cell * 2, height: cell * 2, patternUnits: "userSpaceOnUse" },
      el("rect", { width: cell * 2, height: cell * 2, fill: "#ffffff" }), el("rect", { width: cell, height: cell, fill: "#e3e3ec" }),
      el("rect", { x: cell, y: cell, width: cell, height: cell, fill: "#e3e3ec" })));
    const clear = this.kind === "character" || (this.kind === "picture" && !m.background);
    const paper = el("rect", { class: "draw-paper" + (this.view === "end" ? " end" : ""), x: 0, y: 0, width: m.width, height: m.height,
      fill: clear ? "url(#draw-check)" : m.background || "#ffffff" });
    const shapes = el("g", { class: "draw-shapes" });
    m.parts.forEach((p, i) => shapes.append(el("g", { "data-part": i }, ...p.shapes.filter(s => !s._hide).map(s => shapeNode(t == null ? this.shown(s) : shapeAt(s, t))))));
    const tr = this.trace, traced = tr ? el("image", { class: "draw-trace", href: tr.url, x: 0, y: 0, width: m.width, height: m.height,
      opacity: tr.opacity / 100, preserveAspectRatio: "xMidYMid meet" }) : null;
    this.liveG = el("g", { class: "draw-live" });
    const over = el("g", { class: "draw-over" });
    const f = t == null && this.tool === "select" ? this.frame() : null;
    if (f) {
      const hs = this.handles(f, u);
      over.append(el("polygon", { class: "draw-frame", points: hs.slice(0, 4).map(p => `${r2(p[0])},${r2(p[1])}`).join(" ") }));
      if (hs.length > 4) over.append(el("line", { class: "draw-frame", x1: (hs[0][0] + hs[1][0]) / 2, y1: (hs[0][1] + hs[1][1]) / 2, x2: hs[4][0], y2: hs[4][1] }));
      hs.forEach((p, i) => over.append(el(i === 4 ? "circle" : "rect", i === 4 ? { class: "draw-handle turn", cx: p[0], cy: p[1], r: 6 * u, "data-handle": "turn" }
        : { class: "draw-handle", x: p[0] - 5 * u, y: p[1] - 5 * u, width: 10 * u, height: 10 * u, "data-handle": i })));
    }
    const pv = t == null && this.kind === "character" && this.tool === "select" ? this.pivotAt() : null;
    if (pv) over.append(el("g", { class: "draw-pivot", "data-handle": "pivot" }, el("circle", { cx: pv[0], cy: pv[1], r: 8 * u }),
      el("line", { x1: pv[0] - 12 * u, y1: pv[1], x2: pv[0] + 12 * u, y2: pv[1] }), el("line", { x1: pv[0], y1: pv[1] - 12 * u, x2: pv[0], y2: pv[1] + 12 * u })));
    if (this.drag && this.drag.kind === "marquee") {
      const a = this.drag.start, b = this.drag.end;
      over.append(el("rect", { class: "draw-frame", x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]), width: Math.abs(b[0] - a[0]), height: Math.abs(b[1] - a[1]) }));
    }
    this.ring = this.tool === "erase" && t == null ? el("circle", { class: "draw-ring" + (this.whole() ? " whole" : ""), r: this.style.eraser, cx: this.hover ? this.hover[0] : 0, cy: this.hover ? this.hover[1] : 0,
      visibility: this.hover ? "visible" : "hidden" }) : null;
    if (this.ring) over.append(this.ring);
    this.svg.replaceChildren(...[defs, paper, traced && !tr.top ? traced : null, shapes, traced && tr.top ? traced : null, this.liveG, over].filter(Boolean));
  }
  point(e) { const m = this.svg.getScreenCTM(); return [(e.clientX - m.e) / m.a, (e.clientY - m.f) / m.d]; }
  // The picked shapes' box, how far it is turned, and its centre (one shape keeps its own turn)
  frame() {
    const list = this.picked().map(j => this.shown(this.shapes[j]));
    if (!list.length) return null;
    if (list.length === 1) {
      const s = list[0];
      if (s.type === "line" && s.points.length === 2) return { ends: s.points.map(p => (s.rotate ? turn(p, centreOf(s), s.rotate) : p)), centre: centreOf(s) };
      return { box: rawBox(s), rot: s.rotate || 0, centre: centreOf(s) };
    }
    const box = boxOf(list);
    return { box, rot: 0, centre: [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2] };
  }
  // Where the frame's handles are: its four corners and the turning handle (a two-point line has its two ends)
  handles(f, u) {
    if (f.ends) return f.ends;
    const [x0, y0, x1, y1] = f.box, pts = [...cornersOf(f.box), [(x0 + x1) / 2, y0 - 28 * u]];
    return f.rot ? pts.map(p => turn(p, f.centre, f.rot)) : pts;
  }
  pivotAt() {
    const part = this.m.parts[this.part];
    if (part.pivot) return part.pivot;
    if (!part.shapes.length) return null;
    const b = boxOf(part.shapes.map(atStart));
    return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
  }
  pick(p, u) {   // the shape in front at a point: {part, j}
    for (let i = this.m.parts.length - 1; i >= 0; i--) {
      const list = this.m.parts[i].shapes;
      for (let j = list.length - 1; j >= 0; j--) if (!list[j]._lock && !list[j]._hide && hits(this.shown(list[j]), p[0], p[1], 5 * u)) return { part: i, j };
    }
    return null;
  }
  change(base, j, op) { const s = base[j]; this.shapes[j] = this.view === "end" ? withEnd(s, op(atEnd(s))) : op(s); }

  down(e) {
    if (e.button !== 0 || this.busy || this.playing) return;
    // One pointer draws at a time: a second touch while a finger draws (a palm, another finger) is left out. The
    // same pointer pressed again means its release was never heard: what it was doing is finished first.
    if (this.drag) { if (e.pointerId !== this.pointer) return; this.up(e); }
    this.pointer = e.pointerId;
    e.preventDefault();
    if (document.activeElement && document.activeElement !== document.body && this.root.contains(document.activeElement)) document.activeElement.blur();
    try { this.svg.setPointerCapture(e.pointerId); } catch { /* (a synthetic pointer has nothing to capture) */ }
    const p = this.point(e), u = this.unit, t = this.tool;
    if (t === "select") return this.grab(p, u, e);
    if (t === "erase") return this.startErase(p, e);
    if (t === "text") return this.placeText(p);
    if (this.count() >= MAX_SHAPES) { this.say(`A drawing holds up to ${MAX_SHAPES} shapes; this one is full`, true); return; }
    this.drag = { kind: t, start: p, end: p, pts: [p] };
    this.live(p, e);
  }
  grab(p, u, e) {
    const f = this.frame(), part = this.m.parts[this.part];
    if (f) {
      const hs = this.handles(f, u), i = hs.findIndex(q => dist(q, p) <= 10 * u);
      if (i >= 0 && f.ends) { this.drag = { kind: "end", i, base: copy(this.shapes) }; return; }
      if (i === 4) { this.drag = { kind: "turn", centre: f.centre, last: angleAt(p, f.centre), total: 0, base: copy(this.shapes) }; return; }
      if (i >= 0) { this.drag = { kind: "size", corner: i, off: [p[0] - hs[i][0], p[1] - hs[i][1]], f, base: copy(this.shapes) }; return; }
    }
    const pv = this.kind === "character" ? this.pivotAt() : null;
    if (pv && dist(pv, p) <= 11 * u) {
      if (e.detail > 1) { part.pivot = null; this.commit(); this.render(); return; }
      this.drag = { kind: "pivot" };
      return;
    }
    const hit = this.pick(p, u);
    if (hit) {
      if (hit.part !== this.part) { this.part = hit.part; this.sel = new Set(); }
      if (e.shiftKey) { if (this.sel.has(hit.j)) this.sel.delete(hit.j); else this.sel.add(hit.j); }
      else if (!this.sel.has(hit.j)) this.sel = new Set([hit.j]);
      this.drag = { kind: "move", start: p, base: copy(this.shapes), pivot: this.m.parts[this.part].pivot, moved: false };
      this.render();
      return;
    }
    if (!e.shiftKey) this.sel = new Set();
    this.drag = { kind: "marquee", start: p, end: p };
    this.render();
  }
  move(e) {
    const d = this.drag;
    if (d && e.pointerId !== this.pointer) return;   // (another touch, while one draws)
    if (this.tool === "erase") {   // the ring shows what the eraser reaches
      this.hover = this.point(e);
      if (this.ring) {
        this.ring.setAttribute("cx", this.hover[0]); this.ring.setAttribute("cy", this.hover[1]); this.ring.setAttribute("visibility", "visible");
        this.ring.setAttribute("class", "draw-ring" + (this.whole(e) ? " whole" : ""));
      }
    }
    if (!d) return;
    const p = this.point(e), u = this.unit, part = this.m.parts[this.part];
    if (DRAWS.includes(d.kind)) return this.live(p, e);
    if (d.kind === "erase") { if (dist(p, d.start) > 3 * u) d.moved = true; return this.eraseAt(p, this.whole(e)); }
    if (d.kind === "marquee") { d.end = p; this.draw(); return; }
    if (d.kind === "pivot") { part.pivot = [r2(p[0]), r2(p[1])]; this.draw(); return; }
    if (d.kind === "move") {
      let dx = p[0] - d.start[0], dy = p[1] - d.start[1];
      if (e.shiftKey) { if (Math.abs(dx) > Math.abs(dy)) dy = 0; else dx = 0; }
      if (!d.moved && Math.hypot(dx, dy) < 3 * u) return;
      d.moved = true;
      for (const j of this.sel) this.change(d.base, j, s => moved(s, dx, dy));
      if (d.pivot && this.view === "start" && this.sel.size === this.shapes.length) part.pivot = [r2(d.pivot[0] + dx), r2(d.pivot[1] + dy)];   // the whole part moved: so does where it turns
    } else if (d.kind === "end") {
      const j = this.picked()[0];
      this.change(d.base, j, s => endMoved(s, d.i, p));
    } else if (d.kind === "size") {
      const q = [p[0] - d.off[0], p[1] - d.off[1]];
      if (this.sel.size === 1) this.change(d.base, this.picked()[0], s => resized(s, d.corner, q, e.shiftKey));
      else {
        const cs = cornersOf(d.f.box), about = cs[(d.corner + 2) % 4], f = Math.max(0.05, dist(q, about) / (dist(cs[d.corner], about) || 1));
        for (const j of this.sel) this.change(d.base, j, s => scaled(s, about, f));
      }
    } else if (d.kind === "turn") {
      const a = angleAt(p, d.centre);
      d.total += ((a - d.last + 540) % 360) - 180;
      d.last = a;
      const deg = e.shiftKey ? Math.round(d.total / 15) * 15 : d.total;
      for (const j of this.sel) this.change(d.base, j, s => turned(s, d.centre, deg, this.view === "end"));
    }
    this.draw();
  }
  up(e) {
    const d = this.drag;
    if (d && e.pointerId !== this.pointer) return;   // (another touch lifted: the one that draws goes on)
    this.drag = null;
    if (!d) return;
    try { this.svg.releasePointerCapture(e.pointerId); } catch { /* (nothing was captured) */ }
    if (DRAWS.includes(d.kind)) {
      const s = this.made(d, true);
      if (s) { this.shapes.push(s); this.commit(); }
      this.render();
      return;
    }
    if (d.kind === "erase") {
      if (!d.n && !d.moved) {   // a click that rubbed nothing out: what cannot be rubbed in part goes whole (a text, a shape that moves)
        const hit = this.pick(d.start, this.unit), s = hit && this.m.parts[hit.part].shapes[hit.j];
        if (s && (s.type === "text" || s.to)) { this.m.parts[hit.part].shapes.splice(hit.j, 1); d.n = 1; }
      }
      if (d.had.size) for (const part of this.m.parts) part.shapes = part.shapes.flatMap(s => {   // each way of this rub in the points that hold it; a shape with nothing left goes
        const had = d.had.get(d.z.get(s));
        if (had == null || !s.cuts) return [s];
        const kept = settled(s, had);
        return rubbedOut(kept) ? [] : [kept];
      });
      if (d.n) { this.sel = new Set(); this.commit(); }
      if (d.full) { this.note = `A shape keeps up to ${MAX_CUTS} rubs, and one here has them: hold Shift to remove it whole, or draw it again`; this.bad = true; }
      this.render();
      return;
    }
    if (d.kind === "marquee") {
      const x0 = Math.min(d.start[0], d.end[0]), y0 = Math.min(d.start[1], d.end[1]), x1 = Math.max(d.start[0], d.end[0]), y1 = Math.max(d.start[1], d.end[1]);
      if (x1 - x0 > 3 * this.unit || y1 - y0 > 3 * this.unit) this.shapes.forEach((s, j) => {
        const b = boxOf([this.shown(s)]);
        if (!s._lock && !s._hide && b[0] >= x0 && b[1] >= y0 && b[2] <= x1 && b[3] <= y1) this.sel.add(j);
      });
    }
    this.commit();
    this.render();
  }

  // The shape a drag is making; when the drag is over, nothing if it is too small to be meant
  made(d, done) {
    const st = this.style, u = this.unit, thick = st.width || Math.round(this.big / 160);
    const liney = { fill: null, stroke: withOpacity(st.stroke || INK, st.opacity), width: thick };
    const body = { fill: st.fill ? withOpacity(st.fill, st.opacity) : null, stroke: st.stroke && st.width ? st.stroke : null, width: st.stroke ? st.width : 0 };
    if (!body.fill && !body.stroke) Object.assign(body, { stroke: withOpacity(INK, st.opacity), width: thick });
    if (d.kind === "pen" || d.kind === "blob") {
      const pts = done ? strokePoints(d.pts, (this.steady ? 2.2 : 0.7) * u) : d.pts;
      if (d.kind === "pen" || pts.length < 3) {
        if (d.kind === "blob" && done) return null;
        return { type: "line", points: pts.length < 2 ? [pts[0], pts[0]] : pts, ...(this.steady && pts.length > 2 ? { smooth: true } : {}), ...liney };
      }
      return { type: "polygon", points: pts, ...(this.steady ? { smooth: true } : {}), ...body };
    }
    const a = d.start, b = d.end;
    if (d.kind === "line" || d.kind === "arrow") {
      if (done && dist(a, b) < 4 * u) return null;
      return { type: "line", points: [a, b].map(q => [r2(q[0]), r2(q[1])]), ...liney, ...(d.kind === "arrow" ? { arrow: "end" } : {}) };
    }
    const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1]), w = Math.abs(b[0] - a[0]), hh = Math.abs(b[1] - a[1]);
    if (done && (w < 4 * u || hh < 4 * u)) return null;
    if (d.kind === "rect") return { type: "rect", x: r2(x), y: r2(y), w: r2(Math.max(w, 0.1)), h: r2(Math.max(hh, 0.1)), r: Math.round(Math.min(st.r || 0, w / 2, hh / 2)), ...body };
    return { type: "ellipse", cx: r2(x + w / 2), cy: r2(y + hh / 2), rx: r2(Math.max(w / 2, 0.1)), ry: r2(Math.max(hh / 2, 0.1)), ...body };
  }
  live(p, e) {
    const d = this.drag;
    if (d.kind === "pen" || d.kind === "blob") { if (dist(p, d.pts[d.pts.length - 1]) >= 1.5 * this.unit) d.pts.push(p); }
    else if (!e.shiftKey) d.end = p;
    else if (d.kind === "line" || d.kind === "arrow") {   // level, upright or at 45°
      const a = Math.round(angleAt(p, d.start) / 45) * 45 * Math.PI / 180, len = dist(p, d.start);
      d.end = [d.start[0] + Math.cos(a) * len, d.start[1] + Math.sin(a) * len];
    } else {   // a square, a circle
      const side = Math.max(Math.abs(p[0] - d.start[0]), Math.abs(p[1] - d.start[1]));
      d.end = [d.start[0] + Math.sign(p[0] - d.start[0] || 1) * side, d.start[1] + Math.sign(p[1] - d.start[1] || 1) * side];
    }
    const s = this.made(d, false);
    this.liveG.replaceChildren(...(s ? [shapeNode(s)] : []));
  }
  // The eraser starts a rub. What it may reach is decided by the drawing as it is now: a shape that lies under a
  // filled one stays as it is for the whole rub, also where the one above is rubbed away on the way. So one rub
  // takes off what is on top, and the next what lay under it.
  startErase(p, e) {
    const z = new Map(), tops = [];
    let n = 0;
    for (const part of this.m.parts) for (const s of part.shapes) {
      z.set(s, n);
      if (!s._hide && s.type !== "line" && s.fill) tops.push({ z: n, s: this.shown(s) });
      n += 1;
    }
    this.drag = { kind: "erase", n: 0, start: p, last: null, moved: false, z, tops, had: new Map(), full: false };
    this.hover = p;
    this.eraseAt(p, this.whole(e));
  }
  // Whether the eraser takes whole shapes: its box is ticked, or Shift is held (a pointer's event says so itself:
  // the key may have gone down or up while the page did not hear it)
  whole(e) {
    if (e && typeof e.shiftKey === "boolean") this.shift = e.shiftKey;
    return !!(this.style.whole || this.shift);
  }
  // The eraser come to p. Every line and bare outline on its way from where it last was is cut where it passed, and
  // a filled shape keeps the way as a cut; `whole` removes instead whatever it touches. The way between two pointer
  // positions counts, so a quick rub leaves nothing standing between them.
  eraseAt(p, whole = false) {
    const d = this.drag, r = this.style.eraser, from = d.last || p;
    d.last = p;
    let total = this.count(), cut = false;
    const covered = (z, q) => d.tops.some(t => t.z > z && hits(t.s, q[0], q[1], 0));
    for (const part of this.m.parts) {
      const out = [];
      let changed = false;
      for (const s of part.shapes) {
        const z = d.z.get(s);
        if (s._lock || s._hide || covered(z, p)) { out.push(s); continue; }
        const way = covered(z, from) ? p : from;
        if (whole) {
          if (touches(this.shown(s), p, r, way)) { changed = true; total -= 1; } else out.push(s);
          continue;
        }
        const left = s.to ? [s] : erased(s, p, r, way);
        if (left.length === 1 && left[0] === s) {
          if (!s.to && s.cuts && s.cuts.length >= MAX_CUTS && touches(s, p, r, way)) d.full = true;
          out.push(s); continue;
        }
        if (total - 1 + left.length > MAX_SHAPES) { out.push(s); continue; }
        if (left.length === 1 && left[0].cuts && !d.had.has(z)) d.had.set(z, (s.cuts || []).length);
        for (const x of left) d.z.set(x, z);
        out.push(...left); total += left.length - 1; changed = true;
      }
      if (changed) { part.shapes = out; cut = true; }
    }
    if (!cut) return;
    this.sel = new Set();
    d.n += 1;
    this.draw();
  }
  // The list of shapes: pick one by its row, lock it or hide it, move what is picked one place
  pickRow(j, add) {
    this.tool = "select"; this.note = "";
    if (!add) this.sel = new Set([j]);
    else if (this.sel.has(j)) this.sel.delete(j);
    else this.sel.add(j);
    this.render();
  }
  mark(j, key) {
    const s = { ...this.shapes[j] };
    if (s[key]) delete s[key]; else s[key] = true;
    this.shapes[j] = s;
    this.sel.delete(j);
    this.commit(); this.render();
  }
  shift(by) {
    const list = this.shapes, picked = this.picked(), on = new Set(picked);
    if (!picked.length) return;
    for (const j of by > 0 ? [...picked].reverse() : picked) {
      const to = j + by;
      if (to < 0 || to >= list.length || on.has(to)) continue;
      [list[j], list[to]] = [list[to], list[j]];
      on.delete(j); on.add(to);
    }
    this.sel = on;
    this.commit(); this.render();
  }
  placeText(p) {
    const text = this.style.text.replace(/\s+/g, " ").trim().slice(0, TEXT_MAX);
    if (!text) { this.say("Type the words in the Text box below first, then click where they go", true); const box = this.root.querySelector("#draw-text"); if (box) box.focus(); return; }
    if (this.count() >= MAX_SHAPES) { this.say(`A drawing holds up to ${MAX_SHAPES} shapes; this one is full`, true); return; }
    this.shapes.push({ type: "text", x: r2(p[0]), y: r2(p[1]), text, size: this.style.size, anchor: "middle", fill: withOpacity(this.style.ink || INK, this.style.opacity), stroke: null, width: 0 });
    this.style.text = "";
    this.sel = new Set([this.shapes.length - 1]);
    this.tool = "select";
    this.commit();
    this.render();
  }

  // ---------------------------------------------------------------- what the buttons and keys do
  setTool(id) {
    this.tool = id;
    if (id !== "select") this.sel = new Set();
    this.note = "";
    this.render();
  }
  // A look for the next shape and for the picked ones; a slider being dragged (`done` off) is not a step of the history yet
  set(key, value, done = true) {
    const st = this.style, s = this.one(), texty = this.tool === "text" || (s && s.type === "text");
    if (key === "fill") st[texty ? "ink" : "fill"] = value;
    else if (key !== "text" && key in st) st[key] = value;   // (the words of a picked text are its own)
    const thick = Math.round(this.big / 160);
    for (const j of this.picked()) this.change(this.shapes, j, x => restyled(x, key, value, INK, thick));
    if (done) { this.commit(); this.render(); } else this.draw();
  }
  remove() {
    const gone = new Set(this.picked());
    if (!gone.size) return;
    this.m.parts[this.part].shapes = this.shapes.filter((_, j) => !gone.has(j));
    this.sel = new Set();
    this.commit(); this.render();
  }
  duplicate() {
    const picked = this.picked(), by = 16 * this.unit;
    if (!picked.length) return;
    if (this.count() + picked.length > MAX_SHAPES) { this.say(`A drawing holds up to ${MAX_SHAPES} shapes`, true); return; }
    const first = this.shapes.length;
    for (const j of picked) this.shapes.push(moved(copy(this.shapes[j]), by, by));
    this.sel = new Set(picked.map((_, k) => first + k));
    this.commit(); this.render();
  }
  flip() {
    const f = this.frame();
    if (!f) return;
    const mid = f.ends ? f.centre[0] : (f.rot ? f.centre[0] : (f.box[0] + f.box[2]) / 2);
    for (const j of this.picked()) this.change(this.shapes, j, s => flipped(s, mid));
    this.commit(); this.render();
  }
  still() {
    for (const j of this.picked()) this.shapes[j] = atStart(this.shapes[j]);
    this.commit(); this.render();
  }
  order(how) {
    const picked = this.picked(), on = new Set(picked), list = this.shapes;
    if (!picked.length) return;
    const rest = list.filter((_, j) => !on.has(j)), mine = picked.map(j => list[j]);
    this.m.parts[this.part].shapes = how === "front" ? [...rest, ...mine] : [...mine, ...rest];
    this.sel = new Set(mine.map((_, k) => (how === "front" ? rest.length + k : k)));
    this.commit(); this.render();
  }
  nudge(dx, dy) {
    if (!this.sel.size) return;
    for (const j of this.picked()) this.change(this.shapes, j, s => moved(s, dx, dy));
    this.commit(); this.draw();
  }
  setKind(k) {
    if (k === this.kind || !(this.o.kinds || []).includes(k)) return;
    const m = this.m, empty = !this.count();
    if (k === "character") m.parts = [{ ...m.parts[0], name: "Body" }];
    else m.parts = [{ id: null, name: "Drawing", shapes: m.parts.flatMap(p => p.shapes), mouth: null, pivot: null, parent: null }];
    if (empty) [m.width, m.height] = SIZES[k];
    if (k === "character") m.background = null;
    this.kind = k; this.part = m.parts.length - 1; this.sel = new Set(); this.view = "start";
    if (empty) { this.style.width = Math.round(this.big / 160); this.style.size = Math.round(this.big / 16); this.first = JSON.stringify(m); this.past = [this.first]; this.at = 0; }
    else this.commit();
    this.render();
  }
  freeName(want) {
    const names = new Set(this.m.parts.map(p => p.name));
    let name = want, n = 2;
    while (names.has(name)) name = `${want} ${n++}`;
    return name;
  }
  addPart() {
    if (this.m.parts.length >= MAX_PARTS) return;
    this.m.parts.push({ id: null, name: this.freeName(`Part ${this.m.parts.length + 1}`), shapes: [], mouth: null, pivot: null, parent: null });
    this.part = this.m.parts.length - 1; this.sel = new Set();
    if (this.tool === "select") this.tool = "pen";
    this.commit(); this.render();
  }
  renamePart(text) {
    const part = this.m.parts[this.part], old = part.name, want = text.replace(/\s+/g, " ").trim().slice(0, 40);
    if (!want || want === old) { this.render(); return; }
    part.name = "";
    part.name = this.freeName(want);
    for (const p of this.m.parts) if (p.parent === old) p.parent = part.name;
    this.commit(); this.render();
  }
  movePart(by) {
    const parts = this.m.parts, i = this.part, to = i + by;
    if (to < 0 || to >= parts.length) return;
    [parts[i], parts[to]] = [parts[to], parts[i]];
    this.part = to;
    this.commit(); this.render();
  }
  deletePart() {
    const parts = this.m.parts;
    if (parts.length < 2) return;
    const [gone] = parts.splice(this.part, 1);
    for (const p of parts) if (p.parent === gone.name) p.parent = null;
    this.part = Math.min(this.part, parts.length - 1); this.sel = new Set();
    this.commit(); this.render();
  }
  figure() {
    const m = this.m, f = Math.min(m.width / 600, m.height / 800), dx = (m.width - 600 * f) / 2, dy = (m.height - 800 * f) / 2;
    const place = s => moved(scaled(readShape(s, 800), [0, 0], f), dx, dy);
    m.parts = copy(FIGURE).map(p => ({ id: null, name: p.name, shapes: p.shapes.map(place), mouth: p.mouth || null,
      pivot: p.pivot ? [r2(p.pivot[0] * f + dx), r2(p.pivot[1] * f + dy)] : null, parent: p.parent || null }));
    this.part = m.parts.findIndex(p => p.name === "Body"); this.sel = new Set(); this.tool = "select";
    this.commit(); this.render();
  }
  play() {
    if (this.playing) return;
    const secs = this.m.seconds, from = performance.now();
    this.playing = true; this.sel = new Set(); this.renderSide();
    const tick = now => {
      if (!this.root.isConnected) return;
      const x = Math.min(1, (now - from) / (secs * 1000));
      this.draw(x * x * (3 - 2 * x));   // it starts and ends gently, as the clip does
      if (x < 1) requestAnimationFrame(tick);
      else setTimeout(() => { this.playing = false; if (this.root.isConnected) this.render(); }, 600);
    };
    requestAnimationFrame(tick);
  }
  key(e) {
    e.stopPropagation();   // the page under the tool (the Editor's own shortcuts) hears nothing
    const tag = (e.target.tagName || "").toLowerCase(), typing = tag === "input" || tag === "textarea" || tag === "select";
    if (e.key === "Escape") { e.preventDefault(); if (typing) e.target.blur(); else if (this.sel.size) { this.sel = new Set(); this.render(); } return; }
    if (typing || this.busy || this.playing || this.drag) return;
    const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase(), far = e.shiftKey ? 10 : 1;
    const done = () => e.preventDefault();
    if (mod && k === "z") { done(); this.step(e.shiftKey ? 1 : -1); }
    else if (mod && k === "y") { done(); this.step(1); }
    else if (mod && k === "d") { done(); this.duplicate(); }
    else if (mod && k === "a") { done(); this.tool = "select"; this.sel = new Set(this.shapes.map((s, j) => (s._lock || s._hide ? -1 : j)).filter(j => j >= 0)); this.render(); }
    else if (mod && e.key === "]") { done(); this.shift(1); }
    else if (mod && e.key === "[") { done(); this.shift(-1); }
    else if (mod) return;
    else if (e.key === "Delete" || e.key === "Backspace") { done(); this.remove(); }
    else if (e.key === "ArrowLeft") { done(); this.nudge(-far, 0); }
    else if (e.key === "ArrowRight") { done(); this.nudge(far, 0); }
    else if (e.key === "ArrowUp") { done(); this.nudge(0, -far); }
    else if (e.key === "ArrowDown") { done(); this.nudge(0, far); }
    else if (e.key === "]") { done(); this.order("front"); }
    else if (e.key === "[") { done(); this.order("back"); }
    else { const t = TOOLS.find(x => x[2] === k); if (t) { done(); this.setTool(t[0]); } }
  }
  async save(id) {
    if (this.busy) return;
    if (!this.count()) { this.say("Draw something first", true); return; }
    const out = fromModel(this.kind, this.m);
    this.busy = true; this.note = "";
    this.render();
    try {
      await this.o.onSave(out, id, this.kind);
      this.close();
    } catch (err) {
      this.busy = false;
      this.note = err && err.message ? err.message : String(err); this.bad = true;
      this.render();
    }
  }
}

// Open the tool over the page. o: {h, toast, kind ("scene", "picture" or "character"), kinds (the ones the creator
// may switch between), drawing (a kept one to change), title, note, colours, steady, seconds,
// traces: [{label, url}] (pictures of the page to draw over), starters (a new character gets starter poses from
// its parts' names: say so beside a part's name),
// saves: [{id, label, primary}], onSave(drawing, id, kind) (it may refuse by throwing), onClose}
export function openDrawing(o) {
  const tool = new DrawTool(o);
  tool.mount();
  return tool;
}
