// The drawing tool's geometry in webui/draw.js against tests/vectors/draw.json, the same cases videogen/drawing.py
// answers (its curves and arrowheads are what the renderer paints), and the tool's own shape maths.
// Run with: node --test webui/tests/draw.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { spline, arrowHeads, paletteFrom, COLOURS, rgba, hex, solid, withOpacity, opacityOf, centreOf, rawBox, boxOf, hits, turn,
  simplify, strokePoints, atStart, atEnd, withEnd, shapeAt, moved, scaled, fitted, resized, turned, flipped, endMoved, restyled,
  toModel, fromModel, FIGURE, MAX_POINTS, MOVES, TOOLS, erased, labelOf, touches, settled, rubbedOut, MAX_CUTS } from "../draw.js";

const vectors = JSON.parse(fs.readFileSync(new URL("../../tests/vectors/draw.json", import.meta.url), "utf8"));

function close(got, want, where, tol = 1e-6) {
  if (typeof want === "number") assert.ok(typeof got === "number" && Math.abs(got - want) <= tol, `${where}: got ${got}, want ${want}`);
  else if (Array.isArray(want)) {
    assert.equal(got.length, want.length, `${where}: ${got.length} items, want ${want.length}`);
    want.forEach((w, i) => close(got[i], w, `${where}[${i}]`, tol));
  } else assert.deepEqual(got, want, where);
}
const circle = (more = {}) => ({ type: "ellipse", cx: 100, cy: 100, rx: 40, ry: 40, fill: "#ff0000", stroke: null, width: 0, ...more });
const box = (more = {}) => ({ type: "rect", x: 100, y: 100, w: 200, h: 100, r: 0, fill: "#00ff00", stroke: null, width: 0, ...more });
const stroke = (more = {}) => ({ type: "line", points: [[0, 0], [100, 0]], fill: null, stroke: "#000000", width: 10, ...more });

test("curves are the renderer's", () => {
  assert.ok(vectors.spline.length >= 4);
  for (const c of vectors.spline) close(spline(c.points, c.closed), c.out, c.name);
});

test("arrowheads are the renderer's", () => {
  assert.ok(vectors.arrows.length >= 5);
  for (const c of vectors.arrows) {
    const { line, heads } = arrowHeads(c.points, c.width, c.arrow);
    close(line, c.line, `${c.name}: line`);
    close(heads, c.heads, `${c.name}: heads`);
  }
  const pts = [[0, 0], [100, 0]];
  arrowHeads(pts, 5, "both");
  assert.deepEqual(pts, [[0, 0], [100, 0]], "the shape's own points are left alone");
});

test("the tool's colours come from the setting, or are its own", () => {
  assert.deepEqual(paletteFrom(""), COLOURS);
  assert.deepEqual(paletteFrom("no colours here"), COLOURS);
  assert.deepEqual(paletteFrom("#111827, #EF4444 #abc; #ef4444 and #12345 #1234567"), ["#111827", "#ef4444", "#aabbcc"]);
  assert.equal(paletteFrom(Array.from({ length: 40 }, (_, i) => `#0000${String(i).padStart(2, "0")}`).join(" ")).length, 24);
});

test("colours are read, written and made see-through", () => {
  assert.deepEqual(rgba("#ff8000"), [255, 128, 0, 255]);
  assert.deepEqual(rgba("#f80"), [255, 136, 0, 255]);
  assert.deepEqual(rgba("#ff800080"), [255, 128, 0, 128]);
  assert.equal(rgba("navy"), null);
  assert.equal(rgba(null), null);
  assert.equal(hex([255, 128, 0, 255]), "#ff8000");
  assert.equal(hex([255, 128, 0, 128]), "#ff800080");
  assert.equal(solid("#ff800080"), "#ff8000");
  assert.equal(withOpacity("#ff8000", 50), "#ff800080");
  assert.equal(withOpacity("#ff800080", 100), "#ff8000");
  assert.equal(opacityOf("#ff800080"), 50);
  assert.equal(opacityOf("#ff8000"), 100);
  assert.equal(withOpacity(null, 50), null);
});

test("a point is on a filled shape, or near an outline or a line", () => {
  assert.ok(hits(circle(), 100, 100) && hits(circle(), 139, 100) && !hits(circle(), 150, 100));
  const ring = circle({ fill: null, stroke: "#000000", width: 6 });
  assert.ok(!hits(ring, 100, 100) && hits(ring, 140, 100) && hits(ring, 100, 62));
  assert.ok(hits(box(), 110, 110) && !hits(box(), 90, 90, 4));
  const frame = box({ fill: null, stroke: "#000000", width: 4 });
  assert.ok(!hits(frame, 200, 150) && hits(frame, 100, 150) && hits(frame, 200, 201));
  const tilted = box({ rotate: 90 });   // (turned about its centre, 200 150: now tall)
  assert.ok(hits(tilted, 200, 60) && !hits(tilted, 110, 110));
  assert.ok(hits(stroke(), 50, 4) && !hits(stroke(), 50, 20) && hits(stroke({ arrow: "end" }), 96, 18));
  const blob = { type: "polygon", points: [[0, 0], [100, 0], [100, 100], [0, 100]], fill: "#0000ff", stroke: null, width: 0 };
  assert.ok(hits(blob, 50, 50) && !hits(blob, 150, 50) && !hits({ ...blob, fill: null, stroke: "#000", width: 2 }, 50, 50));
  const word = { type: "text", x: 100, y: 100, text: "Hello", size: 20, anchor: "middle", fill: "#000000", stroke: null, width: 0 };
  assert.ok(hits(word, 100, 100) && !hits(word, 100, 140));
});

test("a freehand stroke keeps the points that shape it", () => {
  const wobble = Array.from({ length: 101 }, (_, i) => [i, i % 2 ? 0.3 : -0.3]);
  assert.deepEqual(simplify(wobble, 1), [[0, -0.3], [100, -0.3]]);
  const corner = [[0, 0], [50, 1], [100, 0], [100, 50], [100, 100]];
  assert.deepEqual(simplify(corner, 2), [[0, 0], [100, 0], [100, 100]]);
  const wave = Array.from({ length: 2000 }, (_, i) => [i, 100 * Math.sin(i / 30)]);
  const kept = strokePoints(wave, 0.01);
  assert.ok(kept.length <= MAX_POINTS && kept.length > 20, `${kept.length} points`);
  assert.deepEqual(kept[0], [0, 0]);
  assert.deepEqual(strokePoints([[1.23456, 2.34567]], 1), [[1.23, 2.35]]);
});

test("the end of a shape's move keeps only what differs", () => {
  const s = circle({ rotate: 30 });
  assert.deepEqual(withEnd(s, s), s, "nothing differs: it does not move");
  const m = withEnd(s, { ...s, cx: 300, fill: null, rotate: 0 });
  assert.deepEqual(m.to, { cx: 300, fill: null, rotate: 0 });
  assert.deepEqual(atEnd(m), { ...s, cx: 300, fill: null, rotate: 0 });
  assert.deepEqual(atStart(m), s);
  assert.ok(Object.keys(m.to).every(k => MOVES.includes(k)));
  const line = withEnd(stroke(), stroke({ points: [[0, 0], [100, 50]] }));
  assert.deepEqual(line.to, { points: [[0, 0], [100, 50]] });
  assert.deepEqual(withEnd(m, atStart(m)), s, "back where it started: the move is gone");
  const half = shapeAt(m, 0.5);
  close([half.cx, half.rotate], [200, 15], "half way");
  assert.equal(half.fill, "#ff000080", "a colour that ends as none fades out");
  assert.deepEqual(shapeAt(m, 0), s);
  assert.deepEqual(shapeAt(m, 1), atEnd(m));
  close(shapeAt(line, 0.5).points, [[0, 0], [100, 25]], "a line's points glide");
});

test("a shape moves, grows about a point and is laid over a box, with its move", () => {
  const m = withEnd(circle(), circle({ cx: 300, rx: 80 }));
  const shifted = moved(m, 10, -20);
  assert.deepEqual([shifted.cx, shifted.cy, shifted.to.cx, shifted.to.rx], [110, 80, 310, 80]);
  assert.equal("cy" in shifted.to, false, "what did not change stays out of the move");
  const twice = scaled(box({ stroke: "#000000", width: 4, r: 10 }), [100, 100], 2);
  assert.deepEqual([twice.x, twice.y, twice.w, twice.h, twice.width, twice.r], [100, 100, 400, 200, 8, 20]);
  const fit = fitted(stroke({ points: [[0, 0], [50, 50], [100, 0]] }), [0, 0, 100, 50], [200, 100, 400, 150]);
  assert.deepEqual(fit.points, [[200, 100], [300, 150], [400, 100]]);
  assert.equal(fit.width, 10, "its outline keeps its width");
  const flat = fitted(stroke(), [0, 0, 100, 0], [50, 20, 250, 20]);
  assert.deepEqual(flat.points, [[50, 20], [250, 20]], "a level line has no height to stretch");
});

test("resizing keeps the opposite corner where it is, also when the shape is turned", () => {
  const grown = resized(box(), 2, [400, 300]);   // the south-east corner dragged out
  assert.deepEqual([grown.x, grown.y, grown.w, grown.h], [100, 100, 300, 200]);
  const pulled = resized(box(), 0, [50, 80]);    // the north-west corner dragged out
  assert.deepEqual([pulled.x, pulled.y, pulled.w, pulled.h], [50, 80, 250, 120]);
  const same = resized(box(), 2, [500, 160], true);   // proportions kept: the larger pull wins
  assert.deepEqual([same.w, same.h], [400, 200]);
  const s = box({ rotate: 30 }), c = centreOf(s), nw = turn([100, 100], c, 30);
  const out = resized(s, 2, turn([380, 260], c, 30));
  close(turn([out.x, out.y], centreOf(out), 30), nw, "the north-west corner on the canvas", 1e-9);
  close([out.w, out.h], [280, 160], "its new size", 1e-9);
  const word = { type: "text", x: 100, y: 100, text: "Hello", size: 20, anchor: "middle", fill: "#000000", stroke: null, width: 0 };
  const b = rawBox(word), big = resized(word, 2, [b[2] + (b[2] - b[0]), b[3] + 24]);
  close(big.size, 40, "a text grows in proportion");
  close(rawBox(big).slice(0, 2), b.slice(0, 2), "its top left corner stays");
  const circleGrown = resized(circle(), 1, [200, 20]);   // the north-east corner
  assert.deepEqual([circleGrown.cx, circleGrown.cy, circleGrown.rx, circleGrown.ry], [130, 80, 70, 60]);
});

test("turning and flipping", () => {
  const t = turned(box(), [200, 150], 90);
  close([t.x, t.y, t.rotate], [100, 100, 90], "about its own centre it stays in place");
  const about = turned(circle(), [200, 100], 90);
  close([about.cx, about.cy, about.rotate], [200, 0, 90], "about another point it swings round");
  assert.equal(turned(box({ rotate: 170 }), [200, 150], 30).rotate, -160, "kept within half a turn");
  assert.equal(turned(box({ rotate: 170 }), [200, 150], 30, true).rotate, 200, "the end of a move turns the way it was dragged");
  const f = flipped(box({ x: 100, w: 50, rotate: 20 }), 200);
  assert.deepEqual([f.x, f.w, f.rotate], [250, 50, -20]);
  assert.deepEqual(flipped(stroke({ points: [[0, 0], [100, 50]] }), 50).points, [[100, 0], [0, 50]]);
  assert.equal(flipped(circle({ cx: 60 }), 100).cx, 140);
  const word = flipped({ type: "text", x: 80, y: 10, text: "Hi", size: 20, anchor: "start", fill: "#000000", stroke: null, width: 0 }, 100);
  assert.deepEqual([word.x, word.anchor], [120, "end"]);
  const widening = flipped(withEnd(box(), box({ w: 400 })), 300);
  assert.deepEqual([widening.x, widening.to.x, widening.to.w], [300, 100, 400], "a box that widens to the right now widens to the left");
  const end = endMoved(stroke({ rotate: 90 }), 1, [80, 80]);
  close(end.points, [[50, -50], [80, 80]], "a turned line's end goes where it is put");
  assert.equal("rotate" in end, false);
});

test("a new look never leaves a shape with nothing to show", () => {
  assert.equal(restyled(circle(), "fill", null).fill, "#ff0000", "a fill is all it has: it keeps it");
  const outlined = restyled(circle(), "width", 6);
  assert.deepEqual([outlined.stroke, outlined.width], ["#111827", 6]);
  assert.equal(restyled(outlined, "fill", null).fill, null);
  assert.equal(restyled(restyled(outlined, "fill", null), "stroke", null).stroke, "#111827");
  assert.equal(restyled(restyled(outlined, "fill", null), "width", 0).width, 6);
  assert.equal(restyled(stroke(), "stroke", null).stroke, "#000000", "a line is all outline");
  assert.equal(restyled(stroke(), "fill", "#ff0000").fill, null);
  assert.equal(restyled(stroke(), "arrow", "both").arrow, "both");
  assert.equal("arrow" in restyled(stroke({ arrow: "end" }), "arrow", ""), false);
  assert.equal(restyled(circle(), "opacity", 50).fill, "#ff000080");
  assert.equal(restyled(stroke(), "opacity", 50).stroke, "#00000080");
  assert.equal(restyled(circle(), "stroke", "#0000ff", "#111827", 7).width, 7, "a new outline gets a width");
  const word = { type: "text", x: 0, y: 0, text: "Hi", size: 20, anchor: "middle", fill: "#000000", stroke: null, width: 0 };
  assert.equal(restyled(word, "fill", null).fill, "#000000");
  assert.equal(restyled(word, "text", "").text, "Hi");
  assert.deepEqual([restyled(word, "text", "Hello").text, restyled(word, "size", 44).size], ["Hello", 44]);
});

test("a kept drawing is read into the tool and written back", () => {
  const kept = { name: "Lamp", width: 800, height: 600, background: "#101020", by: "claude", seconds: 6, play: "hold", shapes: [
    { type: "circle", cx: 100, cy: 100, r: 30, fill: "#ffcc00", stroke: null, width: 0, to: { r: 60, fill: null } },
    { type: "line", points: [[0, 0], [10, 10]], arrow: true },
    { type: "text", x: 400, y: 50, text: "Light" }] };
  const m = toModel("scene", kept);
  assert.equal(m.parts.length, 1);
  const [sun, arrow, label] = m.parts[0].shapes;
  assert.deepEqual([sun.type, sun.rx, sun.ry, sun.to], ["ellipse", 30, 30, { fill: null, rx: 60, ry: 60 }]);
  assert.deepEqual([arrow.stroke, arrow.width, arrow.arrow], ["#000000", 8, "end"]);
  assert.deepEqual([label.fill, label.size, label.anchor], ["#000000", 40, "middle"]);
  const out = fromModel("scene", m);
  assert.deepEqual([out.name, out.width, out.height, out.background, out.by, out.seconds, out.play], ["Lamp", 800, 600, "#101020", "claude", 6, "hold"]);
  assert.deepEqual(out.shapes[0], { type: "ellipse", cx: 100, cy: 100, fill: "#ffcc00", stroke: null, width: 0, rx: 30, ry: 30, to: { fill: null, rx: 60, ry: 60 } });
  const item = fromModel("picture", m);
  assert.ok(!("to" in item.shapes[0]) && !("seconds" in item), "an item is a still");
  const fresh = toModel("scene", null, { seconds: 7 });
  assert.deepEqual([fresh.width, fresh.height, fresh.by, fresh.seconds, fresh.play, fresh.parts[0].shapes.length], [1600, 900, "you", 7, "back", 0]);
  const still = fromModel("scene", { ...fresh, name: " Boxes ", parts: [{ shapes: [box({ x: 1.23456, rotate: 0 })] }] });
  assert.deepEqual([still.name, still.shapes[0].x, "rotate" in still.shapes[0], "seconds" in still], ["Boxes", 1.23, false, false]);
  const back = fromModel("scene", { ...fresh, parts: [{ shapes: [withEnd(box({ rotate: 20 }), box())] }] });
  assert.deepEqual(back.shapes[0].to, { rotate: 0 }, "a turn back to level is kept");
});

test("a character is parts; empty ones and lost parents are left out", () => {
  const m = toModel("character", null);
  assert.deepEqual([m.width, m.height, m.parts.map(p => p.name)], [600, 800, ["Body"]]);
  m.name = "Pip";
  m.parts = [
    { id: "p1", name: "Body", shapes: [box()], mouth: null, pivot: null, parent: null },
    { id: null, name: "Arm", shapes: [box()], mouth: null, pivot: [10.123, 20], parent: "Body" },
    { id: null, name: "Hat", shapes: [], mouth: null, pivot: null, parent: "Body" },
    { id: null, name: "Feather", shapes: [stroke()], mouth: null, pivot: null, parent: "Hat" },
    { id: null, name: "Mouth", shapes: [stroke()], mouth: "auto", pivot: null, parent: "Mouth" }];
  const out = fromModel("character", m);
  assert.deepEqual(out.parts.map(p => p.name), ["Body", "Arm", "Feather", "Mouth"]);
  assert.deepEqual(out.parts[0], { id: "p1", name: "Body", shapes: [box()] });
  assert.deepEqual([out.parts[1].pivot, out.parts[1].parent], [[10.12, 20], "Body"]);
  assert.ok(!("parent" in out.parts[2]) && !("parent" in out.parts[3]) && out.parts[3].mouth === "auto");
  assert.deepEqual([out.name, out.by, "background" in out], ["Pip", "you", false]);
  const read = toModel("character", { parts: [{ name: "mouth", mouth: { small: [], open: [], round: [] }, shapes: [{ type: "circle", cx: 1, cy: 1, r: 1, fill: "red" }] }] });
  assert.deepEqual(Object.keys(read.parts[0].mouth), ["small", "open", "round"], "a mouth drawn with its shapes keeps them");
  const flat = toModel("picture", { parts: [{ shapes: [box()] }, { shapes: [circle()] }] });
  assert.equal(flat.parts[0].shapes.length, 2, "a character opened as a picture is all its shapes");
});

test("the starter figure is a character with a mouth, pivots and parents that exist", () => {
  const names = FIGURE.map(p => p.name);
  assert.equal(new Set(names).size, names.length);
  assert.equal(FIGURE.filter(p => p.mouth).length, 1);
  for (const p of FIGURE) {
    assert.ok(p.shapes.length >= 1, p.name);
    assert.ok(!p.parent || (names.includes(p.parent) && p.parent !== p.name), `${p.name} follows ${p.parent}`);
  }
  const out = fromModel("character", toModel("character", { name: "Figure", parts: FIGURE }));
  assert.equal(out.parts.length, FIGURE.length);
  assert.deepEqual(out.parts.find(p => p.name === "Left arm").pivot, [178, 368]);
  // Named so that the app can give it starter poses (TASK-104): two arms, two legs that turn at the hip, a head
  assert.deepEqual(names, ["Left leg", "Right leg", "Body", "Left arm", "Right arm", "Head", "Mouth"]);
  assert.deepEqual(out.parts.slice(0, 2).map(p => [p.parent, p.pivot]), [["Body", [254, 585]], ["Body", [346, 585]]]);
  assert.deepEqual(out.parts.filter(p => !p.parent).map(p => p.name), ["Body"], "one part carries the rest");
});

test("every tool has a key of its own", () => {
  const keys = TOOLS.map(t => t[2]);
  assert.equal(new Set(keys).size, keys.length);
  assert.deepEqual(TOOLS.map(t => t[0]), ["select", "pen", "blob", "line", "arrow", "rect", "ellipse", "text", "erase"]);
  assert.ok(boxOf([box(), circle()]).every(Number.isFinite));
});

test("the eraser cuts a line where it passes, and leaves a text and a shape that moves whole", () => {
  const line = stroke();   // from (0, 0) to (100, 0), 10 wide
  assert.equal(erased(line, [50, 40], 10)[0], line, "out of reach: the shape itself comes back");
  const cut = erased(line, [50, 0], 10);   // the eraser's 10 and half the line's width: 35 to 65 goes
  assert.equal(cut.length, 2);
  const [a, b] = cut;
  assert.deepEqual([a.points[0], b.points.at(-1), a.points.length, b.points.length], [[0, 0], [100, 0], 2, 2]);
  close([a.points[1], b.points[0]], [[35, 0], [65, 0]], "the cut is at the eraser's edge", 0.011);
  assert.deepEqual([a.stroke, a.width, a.fill, "rotate" in a, "arrow" in a], ["#000000", 10, null, false, false]);
  const end = erased(line, [100, 0], 10);
  assert.equal(end.length, 1);
  close(end[0].points, [[0, 0], [85, 0]], "the end is rubbed out", 0.011);
  assert.deepEqual(erased(stroke({ points: [[0, 0], [12, 0]] }), [6, 0], 10), [], "nothing is left of a short line");
  assert.equal(erased(stroke({ points: [[0, 0], [40, 0]] }), [32, 0], 10).length, 1, "a stub shorter than the line is wide goes with the rest");
  // An arrowhead stays on the piece that keeps that end
  assert.deepEqual(erased(stroke({ arrow: "both" }), [50, 0], 10).map(s => s.arrow), ["start", "end"]);
  assert.deepEqual(erased(stroke({ arrow: "end" }), [50, 0], 10).map(s => s.arrow), [undefined, "end"]);
  assert.deepEqual(erased(stroke({ arrow: "end" }), [100, 0], 10).map(s => s.arrow), [undefined]);
  // A turned line is cut where it is shown, and its pieces are no longer turned
  const up = stroke({ rotate: 90 });   // shown from (50, -50) to (50, 50)
  assert.equal(erased(up, [10, 0], 10)[0], up);
  const halves = erased(up, [50, 0], 10);
  assert.equal(halves.length, 2);
  assert.ok(halves.every(s => !("rotate" in s) && s.points.every(q => Math.abs(q[0] - 50) < 0.01)), JSON.stringify(halves.map(s => s.points)));
  // A smooth pen line's pieces are the curve's own points on both sides of the cut, no longer a curve of their own
  const wave = stroke({ points: [[0, 0], [50, 40], [100, 0], [150, 40], [200, 0]], smooth: true, width: 4 });
  const sides = erased(wave, [100, 0], 8);
  assert.equal(sides.length, 2);
  for (const s of sides) {
    assert.ok(!("smooth" in s) && s.points.length >= 3 && s.points.length <= MAX_POINTS, `${s.points.length} points`);
    assert.ok(strays(s, spline(wave.points, false)) <= 0.11, `${strays(s, spline(wave.points, false))} off the line that was drawn`);
    assert.ok(s.points.every(q => Math.hypot(q[0] - 100, q[1]) > 9.98), "nothing is left under the eraser");
  }
  close([Math.hypot(sides[0].points.at(-1)[0] - 100, sides[0].points.at(-1)[1]), Math.hypot(sides[1].points[0][0] - 100, sides[1].points[0][1])], [10, 10], "cut at the edge", 0.02);
  // A text and a shape that moves come back as they are (until TASK-111 so did a filled shape: now it is rubbed too)
  const moving = withEnd(stroke(), stroke({ points: [[0, 50], [100, 50]] })), word = { type: "text", text: "Sun", x: 100, y: 100, size: 40, fill: "#000000" };
  const sliding = withEnd(circle(), circle({ cx: 300 }));
  assert.equal(erased(moving, [50, 0], 10)[0], moving);
  assert.equal(erased(word, [100, 100], 10)[0], word);
  assert.equal(erased(sliding, [100, 100], 10)[0], sliding, "a filled shape that moves, too");
});

// How far the points of a line, and the middles between them, are from a run of points
function strays(s, run) {
  const d = (p, a, b) => { const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy, t = l ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l)) : 0; return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy); };
  const off = p => { let best = Infinity; for (let i = 1; i < run.length; i++) best = Math.min(best, d(p, run[i - 1], run[i])); return best; };
  const mids = s.points.slice(1).map((q, i) => [(q[0] + s.points[i][0]) / 2, (q[1] + s.points[i][1]) / 2]);
  return Math.max(...[...s.points, ...mids].map(off));
}
const lengthOf = pts => pts.slice(1).reduce((sum, q, i) => sum + Math.hypot(q[0] - pts[i][0], q[1] - pts[i][1]), 0);

test("the eraser clears its whole way between two places, not only where it stopped", () => {
  const long = stroke({ points: [[0, 0], [300, 0]] });   // 10 wide: the eraser's 10 reaches 15 from its middle
  const dabs = erased(long, [100, 0], 10).flatMap(s => erased(s, [200, 0], 10));
  assert.deepEqual(dabs.map(s => s.points), [[[0, 0], [85, 0]], [[115, 0], [185, 0]], [[215, 0], [300, 0]]], "two dabs leave what lies between them");
  assert.deepEqual(erased(long, [200, 0], 10, [100, 0]).map(s => s.points), [[[0, 0], [85, 0]], [[215, 0], [300, 0]]], "a rub from one to the other does not");
  // Across at a slant, in one move: the cut is where the eraser's edge crossed, on both sides
  const across = erased(long, [180, 60], 10, [120, -60]);
  assert.equal(across.length, 2);
  const gap = [across[0].points.at(-1)[0], across[1].points[0][0]], half = 15 / Math.sin(Math.atan2(120, 60));
  close(gap, [150 - half, 150 + half], "a slanted rub", 0.011);
  // Near the line but never touching it: the line itself comes back
  assert.equal(erased(long, [200, 15.5], 10, [100, 15.5])[0], long);
  assert.equal(erased(long, [400, 0], 10, [316, 0])[0], long);
});

test("what the eraser leaves of a hand's line lies on the line, however often it is rubbed", () => {
  // A stroke as the pen keeps it: few points, far apart on the straights and close in the turns
  const hand = Array.from({ length: 141 }, (_, k) => { const t = k / 140; return [80 + 840 * t + 35 * Math.sin(t * 22), 300 + 160 * Math.sin(t * 9) + 20 * Math.cos(t * 31)]; });
  const line = stroke({ points: strokePoints(hand, 2.7), smooth: true, width: 10 }), drawn = spline(line.points, false), r = 40, reach = r + 5;
  assert.ok(line.points.length > 8 && line.points.length < 60, `${line.points.length} points`);
  const rubs = [
    Array.from({ length: 41 }, (_, k) => [330, 60 + 12 * k]),                                          // slowly across
    [[500, 40], [530, 200], [560, 360], [590, 520]],                                                   // fast across
    Array.from({ length: 26 }, (_, k) => drawn[Math.round(drawn.length * (0.62 + 0.007 * k))]),        // along the line
    Array.from({ length: 61 }, (_, k) => [960 + 30 * Math.sin(k * 0.7), 150 + 5 * k]),                 // back and forth
  ];
  let left = [line], passes = 0;
  for (const rub of rubs) rub.forEach((p, k) => { left = left.flatMap(s => erased(s, p, r, rub[k - 1] || p)); passes += 1; });
  assert.ok(passes > 120 && left.length >= 3, `${left.length} pieces after ${passes} moves`);
  const seg = (p, a, b) => { const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy, t = l ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l)) : 0; return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy); };
  const swept = p => Math.min(...rubs.flatMap(rub => rub.slice(1).map((q, k) => seg(p, rub[k], q))));
  for (const s of left) {
    assert.ok(!("smooth" in s) && s.type === "line" && s.points.length >= 2 && s.points.length <= MAX_POINTS);
    assert.ok(strays(s, drawn) <= 0.12, `a piece is ${strays(s, drawn).toFixed(2)} units off the line that was drawn`);
    assert.ok(s.points.every(q => swept(q) > reach - 0.03), "a piece reaches under the eraser's way");
    assert.ok(lengthOf(s.points) >= 10, "a stub shorter than the line is wide");
  }
  // Nothing the eraser never reached is gone
  const piece = p => Math.min(...left.flatMap(s => s.points.slice(1).map((q, k) => seg(p, s.points[k], q))));
  const gone = drawn.filter(p => swept(p) > reach + 0.5 && piece(p) > 0.5);
  assert.deepEqual(gone, [], `${gone.length} places of the line are gone that the eraser never reached`);
  // The same rubs on the same line with nothing smoothed: the pieces are the line's own corners
  const plain = stroke({ points: line.points, width: 10 });
  let bits = [plain];
  for (const rub of rubs) rub.forEach((p, k) => { bits = bits.flatMap(s => erased(s, p, r, rub[k - 1] || p)); });
  for (const s of bits) assert.ok(strays(s, plain.points) <= 0.011);
});

test("an outline with no fill is rubbed out like a line", () => {
  const frame = box({ fill: null, stroke: "#000000", width: 4 });   // x 100 to 300, y 100 to 200; the eraser's 10 reaches 12
  const open = erased(frame, [200, 100], 10);
  assert.deepEqual(open, [{ type: "line", points: [[212, 100], [300, 100], [300, 200], [100, 200], [100, 100], [188, 100]], fill: null, stroke: "#000000", width: 4 }],
    "one line from one side of the gap round to the other");
  assert.deepEqual(erased(frame, [100, 100], 10).map(s => s.points), [[[112, 100], [300, 100], [300, 200], [100, 200], [100, 112]]], "at the corner where the outline begins");
  assert.deepEqual(erased(frame, [200, 150], 10, [200, 40]).map(s => s.points.length), [6], "rubbed down into the middle: the top is open, the bottom whole");
  assert.equal(erased(frame, [200, 260], 10, [200, 40]).length, 2, "rubbed right through: two halves");
  assert.equal(erased(frame, [200, 150], 10)[0], frame, "inside it, touching nothing");
  const filled = erased(box({ stroke: "#000000", width: 4 }), [200, 100], 10);
  assert.deepEqual([filled.length, filled[0].type, filled[0].cuts.length], [1, "rect", 1], "a filled one stays a rectangle, and keeps the rub");
  // Rounded corners, and a frame that is turned, are cut as they are shown
  const soft = erased(box({ fill: null, stroke: "#000000", width: 4, r: 30 }), [200, 100], 10)[0];
  assert.ok(soft.points.length > 12 && soft.points.every(q => q[0] >= 99.99 && q[0] <= 300.01 && q[1] >= 99.99 && q[1] <= 200.01));
  assert.ok(!soft.points.some(q => Math.hypot(q[0] - 100, q[1] - 100) < 12), "the corner is round: nothing of it is at the box's corner");
  const turned90 = box({ fill: null, stroke: "#000000", width: 4, rotate: 90 });   // shown from x 150 to 250, y 50 to 250
  assert.equal(erased(turned90, [100, 150], 10)[0], turned90);
  const side = erased(turned90, [150, 150], 10);
  assert.equal(side.length, 1);
  assert.ok(!("rotate" in side[0]) && side[0].points.every(q => q[0] > 149.9 && q[0] < 250.1 && q[1] > 49.9 && q[1] < 250.1 && Math.hypot(q[0] - 150, q[1] - 150) > 11.97), JSON.stringify(side[0].points));
  // A ring
  const ring = erased(circle({ fill: null, stroke: "#000000", width: 4 }), [140, 100], 10);
  assert.equal(ring.length, 1);
  assert.ok(ring[0].points.length <= MAX_POINTS && ring[0].points.every(q => Math.abs(Math.hypot(q[0] - 100, q[1] - 100) - 40) < 0.03), "its points are the ones the renderer paints the circle through");
  close([ring[0].points[0], ring[0].points.at(-1)].map(q => Math.hypot(q[0] - 140, q[1] - 100)), [12, 12], "the gap is the eraser's", 0.02);
  // A freehand outline, smoothed: its pieces lie on the curve that was shown
  const blob = { type: "polygon", points: [[0, 0], [120, 10], [100, 100], [10, 90]], smooth: true, fill: null, stroke: "#000000", width: 4 };
  const rim = erased(blob, [0, 0], 10), shown = spline(blob.points, true);
  assert.equal(rim.length, 1);
  assert.ok(!("smooth" in rim[0]) && rim[0].type === "line" && strays(rim[0], [...shown, shown[0]]) <= 0.11);
});

test("the eraser rubs part of a filled shape out, and the shape keeps the rub", () => {
  const sheet = box();   // x 100 to 300, y 100 to 200, filled
  assert.equal(erased(sheet, [200, 60], 10)[0], sheet, "out of reach: the shape itself comes back");
  assert.equal(erased(sheet, [400, 150], 10, [330, 150])[0], sheet);
  // A dab: one cut of one point, as wide as the eraser, with the shape's own box
  const [dab] = erased(sheet, [200, 150], 10);
  assert.deepEqual(dab.cuts, [{ points: [[200, 150]], width: 20, box: [100, 100, 300, 200] }]);
  assert.deepEqual({ ...dab, cuts: null }, { ...sheet, cuts: null }, "nothing else about it changes");
  assert.equal(sheet.cuts, undefined, "the shape that was given is left alone");
  assert.ok(!hits(dab, 200, 150) && !hits(dab, 205, 150) && hits(dab, 215, 150) && hits(dab, 120, 120), "a place that is rubbed out is no longer on the shape");
  // A rub in several moves is one cut: each move goes on from the last
  let rub = [sheet];
  [[120, 150], [160, 150], [200, 150], [200, 190]].forEach((p, k, all) => { rub = rub.flatMap(s => erased(s, p, 10, all[k - 1] || p)); });
  assert.deepEqual(rub[0].cuts, [{ points: [[120, 150], [160, 150], [200, 150], [200, 190]], width: 20, box: [100, 100, 300, 200] }]);
  assert.deepEqual(settled(rub[0]).cuts[0].points, [[120, 150], [200, 150], [200, 190]], "settled: a place the way goes straight through is not kept");
  assert.equal(erased(rub[0], [200, 190], 10)[0], rub[0], "the eraser held still adds nothing");
  // Another rub is another cut; deep inside what is already gone the eraser touches nothing
  assert.equal(erased(rub[0], [260, 120], 10)[0].cuts.length, 2);
  assert.equal(erased(rub[0], [160, 150], 4)[0], rub[0]);
  // A turned shape: the way is kept in the shape's own frame, so it turns with it
  const [tip] = erased(box({ rotate: 90 }), [200, 60], 10);   // shown from x 150 to 250, y 50 to 250: near its top end
  close(tip.cuts[0].points, [[110, 150]], "in its own frame, near its left end", 0.011);
  assert.ok(!hits(tip, 200, 60, 0) && hits(tip, 200, 240, 0));
  assert.ok(!hits(turned(tip, [200, 150], 180), 200, 240, 0) && hits(turned(tip, [200, 150], 180), 200, 60, 0), "turned half round, the hole is at the other end");
  // Moved, resized, flipped: a cut lies in its box as the shape lies in its own
  const far = moved(dab, 500, 40);
  assert.deepEqual(far.cuts, dab.cuts, "a move changes nothing about the cut itself");
  assert.ok(!hits(far, 700, 190, 0) && hits(far, 730, 190, 0) && hits(far, 630, 190, 0));
  const wide = fitted(dab, [100, 100, 300, 200], [100, 100, 500, 200]);   // twice as wide: so is the hole, and no taller
  assert.ok(!hits(wide, 300, 150, 0) && !hits(wide, 318, 150, 0) && hits(wide, 322, 150, 0) && !hits(wide, 300, 159, 0) && hits(wide, 300, 161, 0));
  const mirrored = flipped(erased(sheet, [120, 150], 10)[0], 200);   // a hole near the left end is near the right one
  assert.deepEqual(mirrored.cuts[0].points, [[280, 150]]);
  assert.ok(!hits(mirrored, 280, 150, 0) && hits(mirrored, 120, 150, 0));
  // What is kept: the cuts as they are, and nothing of the tool's own
  const m = toModel("picture", null);
  m.parts[0].shapes.push({ ...settled(rub[0]), _lock: true });
  const saved = fromModel("picture", m).shapes[0];
  assert.deepEqual(saved.cuts, [{ points: [[120, 150], [200, 150], [200, 190]], width: 20, box: [100, 100, 300, 200] }]);
  assert.ok(!("_lock" in saved));
  assert.deepEqual(toModel("picture", { shapes: [saved] }).parts[0].shapes[0].cuts, saved.cuts, "and the tool opens them again");
  // A shape whose fill was taken away after a rub is still rubbed, not cut into lines (its cuts would be lost)
  const bare = restyled({ ...dab, stroke: "#000000", width: 4 }, "fill", null);
  assert.equal(bare.fill, null);
  const more = erased(bare, [200, 100], 10);
  assert.deepEqual([more.length, more[0].type, more[0].cuts.length], [1, "rect", 2]);
  // Up to MAX_CUTS rubs: past them the shape comes back as it is
  let many = sheet;
  for (let k = 0; k < MAX_CUTS + 5; k++) many = erased(many, [105 + 4 * k, 105 + (k % 2) * 90], 2)[0];
  assert.equal(many.cuts.length, MAX_CUTS);
  // A long rub is kept in pieces of no more points than a shape's list holds
  let long = sheet;
  const zig = Array.from({ length: 900 }, (_, k) => [110 + (k % 2) * 180, 100 + k / 9]);
  zig.forEach((p, k) => { long = erased(long, p, 3, zig[k - 1] || p)[0]; });
  assert.equal(long.cuts.length, 1, "one way while it is rubbed");
  const pieces = settled(long).cuts;
  assert.ok(pieces.length === 5 && pieces.every(c => c.points.length <= MAX_POINTS && c.width === 6), `${pieces.map(c => c.points.length)}`);
  assert.deepEqual(pieces.slice(1).map((c, k) => c.points[0]), pieces.slice(0, -1).map(c => c.points.at(-1)), "each piece goes on where the last ended");
});

test("a shape with nothing left of it is told from one with something left", () => {
  const dot = circle({ rx: 20, ry: 20 });   // at (100, 100)
  assert.equal(rubbedOut(dot), false);
  assert.equal(rubbedOut(erased(dot, [100, 100], 30)[0]), true);
  assert.equal(rubbedOut(erased(dot, [100, 100], 19)[0]), false, "a rim is left");
  // Rubbed across in rows: all of it, or all but its right end
  const rows = to => { let s = [box()]; for (let y = 105; y <= 195; y += 15) s = s.flatMap(x => erased(x, [to, y], 10, [90, y])); return settled(s[0]); };
  assert.equal(rows(310).cuts.length, 7);
  assert.equal(rubbedOut(rows(310)), true);
  assert.equal(rubbedOut(rows(270)), false);
  // Rows too far apart leave strips between them, however thin: a piece carved thin is not taken for nothing
  let strips = [box()];
  for (let y = 105; y <= 195; y += 22) strips = strips.flatMap(x => erased(x, [310, y], 10, [90, y]));
  assert.equal(rubbedOut(strips[0]), false);
  assert.equal(rubbedOut([[150, 60], [250, 60]].reduce((s, [x, r]) => erased(s, [x, 300], r, [x, 0])[0], box())), true, "two wide passes down take all of it");
  assert.equal(rubbedOut([[149.5, 50], [250.5, 50]].reduce((s, [x, r]) => erased(s, [x, 300], r, [x, 0])[0], box())), false, "a strip one unit wide stands between them");
  assert.equal(rubbedOut(erased(box({ fill: "#00ff00", stroke: "#000000", width: 6 }), [200, 150], 113)[0]), false, "the corners of the outline show");
  assert.equal(rubbedOut(erased(box({ fill: "#00ff00", stroke: "#000000", width: 6 }), [200, 150], 116)[0]), true);
  // With an outline, its outer half has to be gone too
  const edged = circle({ rx: 20, ry: 20, stroke: "#000000", width: 8 });
  assert.equal(rubbedOut(erased(edged, [100, 100], 22)[0]), false, "the outline's outer half shows past the eraser");
  assert.equal(rubbedOut(erased(edged, [100, 100], 26)[0]), true);
  // Turned, and resized one way only
  assert.equal(rubbedOut(erased(box({ rotate: 40 }), [200, 150], 130)[0]), true);
  assert.equal(rubbedOut(fitted(erased(dot, [100, 100], 30)[0], [80, 80, 120, 120], [80, 80, 400, 120])), true, "stretched, it is still all gone");
});

test("a rub that takes away nothing new is not kept", () => {
  const two = [[195, 150], [205, 150]].reduce((s, p) => erased(s, p, 10)[0], box());
  assert.equal(two.cuts.length, 2);
  const three = erased(two, [200, 150], 6)[0];   // between the two: every place of it is gone already, by one or the other
  assert.equal(three.cuts.length, 3, "while it is rubbed it is a cut like any other");
  assert.deepEqual(settled(three, 2).cuts, two.cuts);
  assert.equal(settled(three, 2).cuts[0], two.cuts[0], "the cuts that stay are the ones it had");
  assert.equal(settled(erased(two, [200, 162], 6)[0], 2).cuts.length, 3, "one that takes a little more stays");
  // An old rub that a wider one swallows goes, too
  const wide = erased(erased(box(), [200, 150], 5)[0], [200, 150], 20)[0];
  assert.equal(wide.cuts.length, 2);
  assert.deepEqual(settled(wide, 1).cuts, [{ points: [[200, 150]], width: 40, box: [100, 100, 300, 200] }]);
  // The eraser came within reach of the shape's box, off its corner, and took nothing: the shape is as it was
  const near = erased(box(), [309, 209], 10)[0];
  assert.equal(near.cuts.length, 1);
  assert.deepEqual(settled(near), box());
  assert.equal(rubbedOut(settled(near)), false);
});

test("the eraser's touch is told for any shape: with Shift it removes what it touches", () => {
  assert.ok(touches(stroke(), [50, 12], 10) && !touches(stroke(), [50, 30], 10), "a line 10 wide, an eraser of 10: 15 from its middle");
  assert.ok(touches(box(), [305, 150], 10) && !touches(box(), [330, 150], 10, [400, 150]));
  assert.ok(touches(box(), [200, 300], 10, [200, 0]), "a quick pass right across, in one move");
  assert.ok(touches(box({ fill: null, stroke: "#000000", width: 4 }), [100, 150], 10) && !touches(box({ fill: null, stroke: "#000000", width: 4 }), [200, 150], 10), "an outline: its edge, not its inside");
  const word = { type: "text", text: "Sun", x: 100, y: 100, size: 40, fill: "#000000" };
  assert.ok(touches(word, [100, 100], 5) && !touches(word, [100, 200], 5));
  assert.ok(touches(withEnd(stroke(), stroke({ points: [[0, 50], [100, 50]] })), [50, 0], 10), "a shape that moves, where it is drawn");
  const [dab] = erased(box(), [200, 150], 10);
  assert.ok(!touches(dab, [200, 150], 3), "deep inside a hole there is nothing to touch");
  assert.ok(touches(dab, [200, 150], 12) && touches(dab, [208, 150], 3), "an eraser wider than the hole, or at its edge");
});

test("the list of shapes names each one", () => {
  const bend = [[0, 0], [5, 5], [9, 0]];
  assert.deepEqual([labelOf(box()), labelOf(circle()), labelOf(circle({ rx: 60 })), labelOf(stroke()), labelOf(stroke({ arrow: "end" })),
    labelOf(stroke({ points: bend })), labelOf({ type: "polygon", points: bend })],
    ["Rectangle", "Circle", "Ellipse", "Line", "Arrow", "Pen line", "Shape"]);
  assert.equal(labelOf({ type: "text", text: "The pool of light on the table" }), "“The pool of light…”");
  assert.equal(labelOf({ type: "text", text: "Sun" }), "“Sun”");
  assert.equal(labelOf(withEnd(box(), box({ x: 300 }))), "Rectangle · moves");
});

test("a locked or hidden shape is saved like any other, without its mark", () => {
  const m = toModel("scene", null);
  m.parts[0].shapes.push({ ...box(), _lock: true }, withEnd({ ...circle(), _hide: true }, circle({ cx: 300 })));
  assert.equal(moved(m.parts[0].shapes[0], 5, 5)._lock, true, "a change keeps the mark while the picture is drawn");
  assert.equal(atEnd(m.parts[0].shapes[1])._hide, true);
  const out = fromModel("scene", m);
  assert.deepEqual(out.shapes[0], box());
  assert.deepEqual([Object.keys(out.shapes[1]).filter(k => k[0] === "_"), out.shapes[1].to], [[], { cx: 300 }]);
  const item = fromModel("picture", m), body = fromModel("character", { ...m, parts: [{ ...m.parts[0], name: "Body", mouth: null, pivot: null, parent: null }] });
  assert.ok(![...item.shapes, ...body.parts[0].shapes].some(s => "_lock" in s || "_hide" in s));
});
