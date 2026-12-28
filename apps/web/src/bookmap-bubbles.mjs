// Book heatmap trade bubbles (owner-answer:bookmap-bubbles on #516). Display
// only. Trades are added up per side in small cells fixed to absolute time and
// price, so a finished bubble keeps its trades and volume while the chart
// scrolls. The AREA of a ball follows its volume in the coin.
import { shortSize } from "./bookmap-data.mjs";

export const BUBBLE_MIN_NOTIONALS = Object.freeze([0, 1_000, 5_000, 10_000, 50_000, 100_000]);
export const BUBBLE_MIN_PX = 4;
export const BUBBLE_MAX_PX = 56; // at slider 1
export const BUBBLE_MAX_FRACTION = 0.09; // of the plot height, at slider 1
export const BUBBLE_CELL_PX = 10;
export const BUBBLE_LABELS = 14;
export const SIZE_KEY_MIN_WIDTH = 500;

// ---------- Cells ----------
// The 1-2-5 step nearest to `target` (in ratio).
export function niceStep(target) {
  const power = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 5, 10].map((m) => m * power).reduce((a, b) => (Math.abs(Math.log(b / target)) < Math.abs(Math.log(a / target)) ? b : a));
  return Number(step.toPrecision(12));
}
// Keeps the present cell size until it is less than half or more than twice
// the wanted one, so a small zoom or refit never regroups the bubbles.
export function cellStep(current, target) {
  if (!(target > 0) || !Number.isFinite(target)) return current ?? null;
  return current > 0 && current / target >= 0.5 && current / target <= 2 ? current : niceStep(target);
}

// The trade buffer's bubbles, kept between frames: only new trades are added.
export function createBubbleCells() {
  let source = null;
  let timeStep = 0;
  let priceStep = 0;
  let head = 0;
  let lastTime = null;
  let slots = new Map(); // time cell → (price cell and side → sums)
  const add = (index) => {
    const time = source.times[index];
    const price = source.prices[index];
    const quantity = source.quantities[index];
    const side = source.sides[index];
    const slot = Math.floor(time / timeStep);
    let cells = slots.get(slot);
    if (!cells) slots.set(slot, cells = new Map());
    const key = Math.floor(price / priceStep + 1e-6) * 2 + side;
    let cell = cells.get(key);
    if (!cell) cells.set(key, cell = { side, trades: 0, quantity: 0, notional: 0, timeSum: 0 });
    cell.trades += 1;
    cell.quantity += quantity;
    cell.notional += quantity * price;
    cell.timeSum += quantity * (time - slot * timeStep);
  };
  return {
    // Returns true when everything was grouped again (new buffer or cell size).
    update(tape, nextTimeStep, nextPriceStep) {
      const added = (tape.head - head + tape.capacity) % tape.capacity;
      const known = lastTime === null || tape.times[(head - 1 + tape.capacity) % tape.capacity] === lastTime;
      const again = tape !== source || nextTimeStep !== timeStep || nextPriceStep !== priceStep || !known;
      if (again) { source = tape; timeStep = nextTimeStep; priceStep = nextPriceStep; slots = new Map(); }
      for (let i = again ? 0 : Math.max(0, tape.count - added); i < tape.count; i += 1) add(tape.at(i));
      head = tape.head;
      lastTime = tape.count ? tape.times[tape.at(tape.count - 1)] : null;
      // A cell goes only when the whole of it is older than the kept trades.
      const oldest = tape.count ? tape.times[tape.at(0)] : Infinity;
      for (const slot of slots.keys()) { if ((slot + 1) * timeStep > oldest) break; slots.delete(slot); }
      return again;
    },
    // Whole cells touching [from, to], each at the volume-weighted time and
    // price of its own trades. Below `min` (USDT) a bubble is left out.
    list(from, to, min = 0) {
      const out = [];
      for (const [slot, cells] of slots) {
        const start = slot * timeStep;
        if (start + timeStep <= from || start > to) continue;
        for (const cell of cells.values()) {
          if (cell.notional < min || !(cell.quantity > 0)) continue;
          const time = start + cell.timeSum / cell.quantity;
          if (time > to) continue;
          out.push({ side: cell.side, trades: cell.trades, quantity: cell.quantity, notional: cell.notional, time, price: cell.notional / cell.quantity });
        }
      }
      return out;
    },
  };
}

// ---------- Size ----------
// The largest ball: 9% of the plot height, at most 56 px, times the slider.
export function bubbleTopPx(plotHeight, scale = 1) {
  return Math.max(BUBBLE_MIN_PX, Math.min(BUBBLE_MAX_PX, (Number(plotHeight) || 0) * BUBBLE_MAX_FRACTION) * scale);
}
export function bubbleDiameter(quantity, reference, top) {
  if (!(quantity > 0) || !(reference > 0)) return BUBBLE_MIN_PX;
  return Math.max(BUBBLE_MIN_PX, Math.min(top, top * Math.sqrt(quantity / reference)));
}
// The volume drawn at the largest size: the 99th percentile of the bubbles on
// screen, moved 10% of the way per frame.
export function nextBubbleReference(previous, quantities) {
  if (!quantities.length) return previous ?? null;
  const sorted = Float64Array.from(quantities).sort();
  const p99 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.99))];
  return previous > 0 ? previous * 0.9 + p99 * 0.1 : p99;
}
// Volume in the coin; very small ones keep a digit instead of "0.000".
export function coinSize(quantity) {
  return quantity > 0 && quantity < 0.001 ? String(Number(quantity.toPrecision(1))) : shortSize(quantity);
}

// ---------- Numbers, size key and pointing ----------
// Numbers for balls given largest first: the ones they fit in, never over
// another number; the largest always has its own, kept inside the plot.
export function bubbleLabels(balls, { width, height, measure, limit = BUBBLE_LABELS }) {
  const labels = [];
  for (const ball of balls) {
    if (labels.length >= limit) break;
    if (ball.x < 0 || ball.x > width || ball.y < 0 || ball.y > height) continue;
    const text = coinSize(ball.quantity);
    const size = Math.max(10, Math.min(15, ball.d * 0.36));
    const w = measure(text, size) + 5;
    let { x, y } = ball;
    if (!labels.length) {
      x = Math.max(w / 2, Math.min(width - w / 2, x));
      y = Math.max(size / 2 + 2, Math.min(height - size / 2 - 2, y));
    } else if (ball.d < w || ball.d < 15) continue;
    if (labels.some((other) => Math.abs(other.x - x) < (other.w + w) / 2 && Math.abs(other.y - y) < (other.size + size) / 2 + 2)) continue;
    labels.push({ x, y, w, size, text });
  }
  return labels;
}

// Three round volumes at the present scale, with their diameters.
export function sizeKeySteps(reference, top) {
  if (!(reference > 0)) return [];
  return [reference / 16, reference / 4, reference].map(niceStep).map((quantity) => ({ quantity, d: bubbleDiameter(quantity, reference, top) }));
}
// The first corner (the present one first) that covers no ball and none of the
// `taken` boxes; null when there is none.
export function sizeKeyCorner({ width, height, plotWidth, plotHeight, balls, taken = [], current = 0 }) {
  if (width > plotWidth / 2 || height > plotHeight / 2 - 24) return null;
  const right = plotWidth - width - 10;
  const bottom = plotHeight - height - 36; // above the crosshair text
  const corners = [[right, 22], [right, bottom], [8, bottom], [8, 22]].map(([x, y], index) => ({ x, y, index }));
  const free = ({ x, y }) => !balls.some((ball) => ball.x + ball.d / 2 > x && ball.x - ball.d / 2 < x + width && ball.y + ball.d / 2 > y && ball.y - ball.d / 2 < y + height)
    && !taken.some((box) => box.x + box.w > x && box.x < x + width && box.y + box.h > y && box.y < y + height);
  return [corners[current], ...corners].find(free) ?? null;
}

// The ball under the pointer: the one drawn on top (balls are largest first).
export function bubbleAt(balls, x, y) {
  for (let i = balls.length - 1; i >= 0; i -= 1) {
    const ball = balls[i];
    if (Math.hypot(ball.x - x, ball.y - y) <= Math.max(6, ball.d / 2)) return ball;
  }
  return null;
}
export function bubbleText(ball, { coin, decimals }) {
  return `${ball.side ? "BUY" : "SELL"} ${coinSize(ball.quantity)}${coin ? ` ${coin}` : ""} · ${shortSize(ball.notional)} USDT · ${ball.price.toFixed(decimals)} · ${new Date(ball.time).toISOString().slice(11, 19)} UTC`;
}

// ---------- Drawing ----------
// Each colour is painted once and reused: light spot upper left, darker edge,
// thin dark outline. Index = side (0 sell, 1 buy).
export function ballSprites(document) {
  return [["#ffe4e1", "#f4564e", "#7d1414"], ["#dcffe8", "#2fd673", "#0a5c2e"]].map(([light, base, edge]) => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 128;
    const context = canvas.getContext("2d");
    const fill = context.createRadialGradient(42, 38, 3, 64, 64, 62);
    fill.addColorStop(0, light);
    fill.addColorStop(0.36, base);
    fill.addColorStop(1, edge);
    context.fillStyle = fill;
    context.beginPath();
    context.arc(64, 64, 62, 0, Math.PI * 2);
    context.fill();
    context.lineWidth = 3;
    context.strokeStyle = "rgba(4,8,13,0.9)";
    context.stroke();
    return canvas;
  });
}
const drawBall = (context, sprite, x, y, d) => context.drawImage(sprite, x - d / 2, y - d / 2, d, d);

export function drawBalls(context, sprites, balls) {
  context.globalAlpha = 0.94;
  for (const ball of balls) drawBall(context, sprites[ball.side], ball.x, ball.y, ball.d);
  context.globalAlpha = 1;
}
const labelFont = (size) => `800 ${size}px system-ui, sans-serif`;
export function drawBubbleLabels(context, balls, { width, height }) {
  const labels = bubbleLabels(balls, { width, height, measure: (text, size) => { context.font = labelFont(size); return context.measureText(text).width; } });
  context.save();
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.lineJoin = "round";
  context.lineWidth = 3.2;
  context.strokeStyle = "rgba(4,8,13,0.95)";
  context.fillStyle = "#ffffff";
  for (const label of labels) {
    context.font = labelFont(label.size);
    context.strokeText(label.text, label.x, label.y);
    context.fillText(label.text, label.x, label.y);
  }
  context.restore();
  return labels;
}
// Returns the corner used, or null when the key is not drawn.
export function drawSizeKey(context, sprite, { reference, top, coin, plotWidth, plotHeight, balls, taken, current }) {
  const steps = sizeKeySteps(reference, top);
  if (!steps.length) return null;
  context.font = "12px system-ui, sans-serif";
  const items = steps.map((step, index) => {
    const text = `${step.quantity < 1 ? step.quantity : coinSize(step.quantity)}${index === 2 && coin ? ` ${coin}` : ""}`;
    return { ...step, text, w: Math.max(step.d, context.measureText(text).width) };
  });
  const tallest = Math.max(...items.map((item) => item.d));
  const width = items.reduce((sum, item) => sum + item.w, 0) + 36;
  const height = tallest + 30;
  const corner = sizeKeyCorner({ width, height, plotWidth, plotHeight, balls, taken, current });
  if (!corner) return null;
  context.fillStyle = "rgba(9,13,19,0.88)";
  context.fillRect(corner.x, corner.y, width, height);
  context.textAlign = "center";
  context.fillStyle = "#e6edf3";
  let x = corner.x + 8;
  for (const item of items) {
    drawBall(context, sprite, x + item.w / 2, corner.y + 6 + tallest / 2, item.d);
    context.fillText(item.text, x + item.w / 2, corner.y + height - 7);
    x += item.w + 10;
  }
  return corner;
}
