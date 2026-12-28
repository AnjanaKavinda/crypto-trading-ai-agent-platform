// Book heatmap bubbles (owner-answer:bookmap-bubbles on #516). Every trade here is SYNTHETIC.
import test from "node:test";
import assert from "node:assert/strict";
import { bubbleAt, bubbleDiameter, bubbleLabels, bubbleText, bubbleTopPx, cellStep, coinSize, createBubbleCells, nextBubbleReference, niceStep, sizeKeyCorner, sizeKeySteps } from "../../apps/web/src/bookmap-bubbles.mjs";
import { createTradeBuffer } from "../../apps/web/src/bookmap-data.mjs";

const T0 = Date.UTC(2026, 11, 28, 10);
const near = (a, b, message) => assert.ok(Math.abs(a - b) < 1e-6 * Math.max(1, Math.abs(b)), `${message ?? ""} ${a} ≈ ${b}`);
const fill = (tape, n, from = 0) => { for (let k = from; k < from + n; k += 1) tape.push(T0 + k * 70, 100 + Math.sin(k / 9) * 2, 0.25 * (1 + (k * 7) % 11), k % 3 ? "buy" : "sell"); };
const sums = (tape) => { let quantity = 0; let trades = 0; for (let i = 0; i < tape.count; i += 1) { quantity += tape.quantities[tape.at(i)]; trades += 1; } return { quantity, trades }; };
const total = (list, key) => list.reduce((sum, item) => sum + item[key], 0);

test("size: the area follows the volume, 4 px to 9% of the plot (≤ 56 px), and the slider keeps the order and the differences", () => {
  assert.equal(bubbleTopPx(300), 27);
  assert.equal(bubbleTopPx(2000), 56);
  for (const scale of [0.5, 1, 2]) {
    const top = bubbleTopPx(500, scale);
    near(top, 45 * scale);
    near(bubbleDiameter(8, 20, top), 2 * bubbleDiameter(2, 20, top), "4× the volume, 2× the diameter");
    const sizes = [1, 2, 5, 9, 14, 20].map((quantity) => bubbleDiameter(quantity, 20, top));
    assert.ok(sizes.every((d, k) => k === 0 || d > sizes[k - 1]), `order kept at ${scale}: ${sizes}`);
    assert.equal(bubbleDiameter(20, 20, top), top);
    assert.equal(bubbleDiameter(500, 20, top), top, "never above the largest");
    assert.equal(bubbleDiameter(0.0001, 20, top), 4, "never below 4 px");
  }
});

test("reference: the 99th percentile of the bubbles shown, moved a tenth of the way per frame", () => {
  const quantities = Array.from({ length: 1000 }, (_, k) => k + 1);
  assert.equal(nextBubbleReference(null, quantities), 991);
  near(nextBubbleReference(100, quantities), 100 * 0.9 + 991 * 0.1);
  assert.equal(nextBubbleReference(5, []), 5);
});

test("cells: two clearly different prices in one time cell are two bubbles, each at the weighted time and price of its own trades; sides stay apart", () => {
  const tape = createTradeBuffer(100);
  tape.push(T0 + 100, 100, 1, "buy");
  tape.push(T0 + 500, 100.02, 3, "buy");
  tape.push(T0 + 600, 103, 2, "buy");
  tape.push(T0 + 700, 100, 4, "sell");
  const cells = createBubbleCells();
  cells.update(tape, 1000, 0.5);
  const list = cells.list(T0, T0 + 1000).sort((a, b) => a.quantity - b.quantity);
  assert.deepEqual(list.map((item) => [item.side, item.trades, item.quantity]), [[1, 1, 2], [1, 2, 4], [0, 1, 4]]);
  near(list[1].price, (100 + 3 * 100.02) / 4);
  near(list[1].time - T0, (100 + 3 * 500) / 4);
});

test("Min size: with 'all' the bubbles hold every trade; a value hides smaller ones and moves nothing", () => {
  const tape = createTradeBuffer(5000);
  fill(tape, 3000);
  const cells = createBubbleCells();
  cells.update(tape, 2000, 0.2);
  const all = cells.list(T0, T0 + 1e9);
  near(total(all, "quantity"), sums(tape).quantity, "volume");
  assert.equal(total(all, "trades"), 3000);
  const large = cells.list(T0, T0 + 1e9, 1000);
  assert.ok(large.length > 0 && large.length < all.length);
  assert.deepEqual(large, all.filter((item) => item.notional >= 1000), "the rest are unchanged");
});

test("scrolling never changes a finished bubble: at the window's edges, while trades arrive, and when old trades leave the buffer", () => {
  const tape = createTradeBuffer(1000);
  fill(tape, 900);
  const cells = createBubbleCells();
  cells.update(tape, 1000, 0.5);
  const finished = cells.list(T0 + 20_000, T0 + 40_000);
  const wanted = JSON.stringify(finished.filter((item) => item.time >= T0 + 30_000 && item.time < T0 + 40_000));
  const at = () => JSON.stringify(cells.list(T0 + 30_000, T0 + 40_000 - 1).filter((item) => item.time >= T0 + 30_000));
  for (let step = 0; step < 52; step += 1) {
    fill(tape, 10, 900 + step * 10); // the ring buffer (1,000) starts dropping its oldest trades
    assert.equal(cells.update(tape, 1000, 0.5), false, "added to, not regrouped");
    assert.equal(at(), wanted);
  }
  // The buffer now starts inside the cell at 29 s: the cell keeps all its trades.
  const oldest = tape.times[tape.at(0)];
  assert.ok(oldest > T0 + 29_000 && oldest < T0 + 30_000, `${(oldest - T0) / 1000}`);
  assert.deepEqual(cells.list(T0 + 29_500, T0 + 29_999), finished.filter((item) => item.time >= T0 + 29_000 && item.time < T0 + 30_000));
  // Incremental and from-scratch grouping agree on the newer cells.
  const fresh = createBubbleCells();
  fresh.update(tape, 1000, 0.5);
  assert.deepEqual(cells.list(T0 + 60_000, Infinity), fresh.list(T0 + 60_000, Infinity));
});

test("cells are grouped again for a new buffer, a new cell size, or more trades than the buffer holds since the last frame", () => {
  const cells = createBubbleCells();
  const tape = createTradeBuffer(50);
  fill(tape, 40);
  assert.equal(cells.update(tape, 1000, 0.5), true);
  assert.equal(cells.update(tape, 1000, 0.5), false);
  assert.equal(cells.update(tape, 2000, 0.5), true);
  fill(tape, 130, 40);
  assert.equal(cells.update(tape, 2000, 0.5), true);
  assert.equal(total(cells.list(0, Infinity), "trades"), 50);
  assert.equal(cells.update(createTradeBuffer(50), 2000, 0.5), true);
  assert.equal(cells.list(0, Infinity).length, 0);
});

test("cell size: a 1-2-5 step near the wanted one, kept until the zoom changes clearly", () => {
  assert.deepEqual([0.9, 1.3, 1.6, 4, 8].map(niceStep), [1, 1, 2, 5, 10]);
  assert.equal(cellStep(null, 1300), 1000);
  assert.equal(cellStep(1000, 1900), 1000);
  assert.equal(cellStep(1000, 550), 1000);
  assert.equal(cellStep(1000, 2100), 2000);
  assert.equal(cellStep(1000, 450), 500);
});

test("numbers: largest first, only where they fit, never over another, at most 14; the largest always has one", () => {
  const measure = (text, size) => text.length * size * 0.6;
  const place = { width: 600, height: 300, measure };
  const ball = (x, y, d, quantity) => ({ x, y, d, quantity });
  assert.deepEqual(bubbleLabels([ball(2, 1, 4, 0.0004)], place).map((label) => label.text), ["0.0004"], "even when it is tiny");
  const [edge] = bubbleLabels([ball(2, 1, 4, 0.0004)], place);
  assert.ok(edge.x - edge.w / 2 >= 0 && edge.y - edge.size / 2 >= 0, "kept inside the plot");
  const labels = bubbleLabels([ball(100, 100, 50, 50), ball(104, 102, 45, 40), ball(300, 100, 30, 20), ball(500, 100, 12, 3)], place);
  assert.deepEqual(labels.map((label) => label.text), ["50", "20"], "one over another and one that does not fit are skipped");
  assert.ok(labels.every((label) => label.size >= 10 && label.size <= 15));
  assert.equal(bubbleLabels(Array.from({ length: 30 }, (_, k) => ball(10 + (k % 10) * 60, 40 + Math.floor(k / 10) * 90, 40, 99 - k)), place).length, 14);
});

test("size key: three volumes at the present scale, in a corner that covers no ball and no label, else not drawn", () => {
  const steps = sizeKeySteps(18, 40);
  assert.deepEqual(steps.map((step) => step.quantity), [1, 5, 20]);
  assert.deepEqual(steps.map((step) => step.d), [1, 5, 20].map((quantity) => bubbleDiameter(quantity, 18, 40)));
  const at = (balls, more = {}) => sizeKeyCorner({ width: 100, height: 60, plotWidth: 600, plotHeight: 300, balls, ...more });
  const topRight = { x: 540, y: 60, d: 20 };
  assert.equal(at([]).index, 0);
  assert.equal(at([topRight]).index, 1);
  assert.equal(at([topRight], { current: 2 }).index, 2, "stays where it is while that is free");
  assert.equal(at([], { taken: [{ x: 480, y: 20, w: 80, h: 16 }] }).index, 1);
  assert.equal(at([topRight, { x: 540, y: 240, d: 20 }, { x: 40, y: 240, d: 20 }, { x: 40, y: 60, d: 20 }]), null);
  assert.equal(at([], { plotWidth: 180 }), null, "no room");
});

test("pointing: the ball on top is named with side, volume, value, price and time", () => {
  const large = { x: 100, y: 100, d: 50, side: 0, quantity: 12, notional: 600_000, price: 50_000, time: T0 };
  const small = { x: 105, y: 100, d: 6, side: 1, quantity: 0.5, notional: 25_000, price: 50_000.5, time: T0 + 61_000 };
  assert.equal(bubbleAt([large, small], 104, 100), small);
  assert.equal(bubbleAt([large, small], 85, 100), large);
  assert.equal(bubbleAt([large, small], 200, 100), null);
  assert.equal(bubbleText(small, { coin: "BTC", decimals: 2 }), "BUY 0.500 BTC · 25.0K USDT · 50000.50 · 10:01:01 UTC");
  assert.match(bubbleText(large, { coin: "", decimals: 0 }), /^SELL 12 · 600\.0K USDT · 50000 · 10:00:00 UTC$/);
  assert.equal(coinSize(0.00042), "0.0004");
});
