// A paper signal on a chart (#516), drawn like a practice signal: one function for the
// chart in the signal's page and for the Single chart. It gets what signal-pages.mjs lets
// it have and says nothing about how a trade goes: red is the way to the stop, grey is the
// time a rule without a stop is open. Display only: nothing can be dragged or ordered.
import { BADGE_HEIGHT, CHAR, badgeNode } from "./practice-boxes.mjs";
import { isFar } from "./signal-pages.mjs";

const GAP = 4; // px between the badge and what it stands beside
// A tenth of a pixel is enough; long coordinates could hold the digits of a price or a result by chance.
export const tenth = (value) => Math.round(value * 10) / 10;
let clips = 0;
const LINE = 13; // px between two labels at the right

// Lines a plan may have besides its entry and stop (order flow: the targets and the wide stop): { value, text, title, className, dashed }.
const extraOf = (levels) => levels.more ?? [];
// The long names of such a plan stand over their prices on a phone's Single chart: the candles keep room.
const stacked = (levels, narrow) => narrow && extraOf(levels).length > 0;
const halves = (text) => [text.slice(0, text.lastIndexOf(" ")), text.slice(text.lastIndexOf(" "))];
// How many letters the names at the right need.
export const labelLetters = (texts, levels, narrow) => Math.max(0, ...(stacked(levels, narrow) ? texts.flatMap(halves) : texts).map((text) => text.length));

// The height of the picture. The candles in view decide it, with the entry and the stop; the turning price only when it
// is near (isFar); further lines of the plan always; the averages, all together, widen it by at most a quarter of the candles' range on each side.
export function picture({ top, low, levels, curved = [] }) {
  const turns = levels.turns && !isFar(levels.turns.value, top, low) ? levels.turns.value : null;
  const always = [levels.entry?.value, levels.stop?.value, turns, ...extraOf(levels).map((one) => one.value)].filter(Number.isFinite);
  const spare = (top - low) / 4;
  return { turns: turns !== null, hi: Math.max(top, ...always, Math.min(top + spare, Math.max(top, ...curved))), lo: Math.min(low, ...always, Math.max(low - spare, Math.min(low, ...curved))) };
}

// Labels at the right, never on top of each other and inside the picture: their y positions, highest first.
export function spread(places, gap, top = -Infinity, bottom = Infinity) {
  const order = places.map((y, index) => ({ y: Math.max(top, y), index })).sort((a, b) => a.y - b.y);
  order.forEach((one, at) => { if (at && one.y < order[at - 1].y + gap) one.y = order[at - 1].y + gap; });
  let floor = bottom;
  for (const one of [...order].reverse()) { one.y = Math.min(one.y, floor); floor = one.y - gap; }
  const out = [];
  for (const { y, index } of order) out[index] = y;
  return out;
}

// Where the badge stands: from `x` on, farther left where it would leave the picture; above everything in its width,
// with no room there below everything, and else in the first free place. `blocks`: { x, y, w, h } of all that is drawn;
// `loose` ones (another badge, the chart's own texts) are only kept clear of.
export function badgePlace(x, width, blocks, { left, right, top, bottom }) {
  const at = Math.max(left, Math.min(x, right - width));
  const there = blocks.filter((one) => one.x < at + width + GAP && one.x + one.w > at - GAP);
  const own = there.filter((one) => !one.loose);
  const hit = (y) => there.find((one) => y < one.y + one.h + GAP && y + BADGE_HEIGHT + GAP > one.y);
  let y = Math.min(bottom, ...own.map((one) => one.y)) - GAP - BADGE_HEIGHT;
  for (let one = hit(y); one && y >= top; one = hit(y)) y = one.y - GAP - BADGE_HEIGHT;
  if (y >= top) return { x: at, y };
  y = Math.max(top, ...own.map((one) => one.y + one.h)) + GAP;
  for (let one = hit(y); one && y + BADGE_HEIGHT <= bottom; one = hit(y)) y = one.y + one.h + GAP;
  if (y + BADGE_HEIGHT <= bottom) return { x: at, y };
  for (y = top; y + BADGE_HEIGHT <= bottom; y += 2) if (!hit(y)) return { x: at, y };
  return { x: at, y: top };
}

// `layers`: { zones (under the candles), over }. `shape`: shapeOf() of the signal.
// `g`: { svgNode, xOf(place between the candles), yOf(price), left, right (where lines that run on end),
//   labels: { x, right, top (under the chart's own texts) }, top, bottom (of the pane), hi, lo, turns (as picture() says), spacing, last (place of
//   the last candle), candles: [{ at, high, low }] in view, curves, own (place of the framed candle, or null), from, to,
//   short (the page's badge), narrow, blocks, open }.
export function drawPaperSignal(layers, shape, g) {
  const { svgNode } = g;
  const xOf = (place) => tenth(g.xOf(place));
  const yOf = (price) => tenth(g.yOf(price));
  const node = (parent, tag, attributes, text) => { const one = svgNode(tag, attributes); if (text !== undefined) one.textContent = text; parent.append(one); return one; };
  const blocks = [...(g.blocks ?? []).map((one) => ({ ...one, loose: true }))];
  const block = (x1, x2, y1, y2) => blocks.push({ x: Math.min(x1, x2), w: Math.abs(x2 - x1), y: Math.min(y1, y2), h: Math.abs(y2 - y1) });
  const [ceiling, ground] = [Math.max(g.top, yOf(g.hi)), Math.min(g.bottom, yOf(g.lo))];
  const { entry, stop, turns } = shape.levels;

  // ---------- from the entry to now, or to the exit ----------
  const begins = g.from === null ? g.left : xOf(g.from);
  const older = begins < g.left;
  const start = tenth(Math.max(g.left, begins));
  const now = Math.max(xOf(g.last + 0.5), begins + Math.max(6, g.spacing));
  const finish = tenth(Math.min(g.right, g.from === null || shape.dashed ? g.right : g.to === null ? now : Math.max(xOf(g.to), begins + 2)));
  const seen = start < g.right && finish > g.left;
  const box = svgNode("g", { class: `paper-box${shape.quiet && !shape.dashed ? " is-closed" : ""}`, "data-paper-signal": g.key ?? "" });
  if (seen && shape.zone === "time") node(layers.zones, "rect", { x: start, width: tenth(finish - start), y: g.top, height: g.bottom - g.top, class: "paper-box-time-zone" });
  if (seen && shape.zone === "stop") node(box, "rect", { x: start, width: tenth(finish - start), y: Math.min(yOf(entry.value), yOf(stop.value)), height: tenth(Math.max(1, Math.abs(yOf(entry.value) - yOf(stop.value)))), class: "practice-box-stop-zone" });
  const more = extraOf(shape.levels);
  for (const [level, name] of [...more.map((one) => [one, one.className]), [stop, "stop"], [entry, "entry"]]) {
    if (!seen || !level) continue;
    node(box, "line", { x1: start, x2: finish, y1: yOf(level.value), y2: yOf(level.value), class: `practice-box-${name}${shape.dashed || level.dashed ? " is-dashed" : ""}` });
    block(start, finish, yOf(level.value) - 1, yOf(level.value) + 1);
  }
  layers.zones.append(box);
  if (g.turns && start < g.right) { node(layers.over, "line", { x1: start, x2: g.right, y1: yOf(turns.value), y2: yOf(turns.value), class: "ps-mc-turns" }); block(start, g.right, yOf(turns.value) - 1, yOf(turns.value) + 1); }

  // ---------- the averages, cut at the picture's edge ----------
  const clip = `paper-curves-${clips += 1}`;
  node(node(layers.over, "clipPath", { id: clip }), "rect", { x: g.left, y: ceiling - 1, width: Math.max(0, g.right - g.left), height: Math.max(0, ground - ceiling + 2) });
  const labels = [];
  const label = (y, text, className, title = null) => labels.push({ y, text, className, title });
  if (entry) label(yOf(entry.value), entry.text, "entry", entry.title);
  if (stop) label(yOf(stop.value), stop.text, "stop", stop.title);
  for (const one of more) label(yOf(one.value), one.text, one.className, one.title);
  if (g.turns) label(yOf(turns.value), turns.text, "turns", turns.title);
  for (const { className, parts } of g.curves) {
    const names = shape.averages.find((one) => one.className === className);
    let end = null;
    for (const points of parts) {
      const at = points.map((point) => ({ x: xOf(point.at), y: yOf(point.value) }));
      node(layers.over, "polyline", { points: at.map(({ x, y }) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" "), class: `ps-mc-curve ps-mc-${className}`, "clip-path": `url(#${clip})` });
      const inside = at.filter(({ x }) => x >= g.left && x <= g.right);
      if (inside.length) end = { ...inside.at(-1), whole: inside.at(-1) === at.at(-1) && points === parts.at(-1) };
      at.forEach((one, index) => { if (index && one.x >= g.left && at[index - 1].x <= g.right && Math.max(one.y, at[index - 1].y) >= ceiling && Math.min(one.y, at[index - 1].y) <= ground) block(at[index - 1].x, one.x, Math.max(ceiling, Math.min(one.y, at[index - 1].y)) - 1, Math.min(ground, Math.max(one.y, at[index - 1].y)) + 1); });
    }
    if (!end) continue;
    const beyond = end.y < ceiling - 0.5 ? " ↑" : end.y > ground + 0.5 ? " ↓" : "";
    label(Math.max(ceiling, Math.min(ground, end.y)), `${end.whole ? names.text : names.name}${beyond}`, className); // its number is that of the curve's own end
  }

  // ---------- the candle's frame, the names and prices ----------
  for (const { at, high, low } of g.candles) block(xOf(at) - g.spacing / 2, xOf(at) + g.spacing / 2, yOf(high), yOf(low));
  const own = g.own === null ? null : g.candles.find((one) => one.at === g.own);
  if (own) {
    const frame = { x: tenth(xOf(own.at) - g.spacing / 2), width: tenth(g.spacing), y: yOf(own.high) - 3, height: tenth(Math.max(1, yOf(own.low) - yOf(own.high)) + 6) };
    node(layers.over, "rect", { ...frame, class: "paper-plan-own" });
    block(frame.x, frame.x + frame.width, frame.y, frame.y + frame.height);
  }
  const under = stacked(shape.levels, g.narrow && !g.short) ? 11 : 0;
  const places = spread(labels.map(({ y }) => y + 4 - under / 2), LINE + under, Math.max(g.top, g.labels.top ?? 0) + 11, g.bottom - 3 - under);
  labels.forEach(({ text, className, title }, index) => {
    const name = node(layers.over, "text", { x: tenth(g.labels.x), y: tenth(places[index]), class: `paper-plan-label ps-mc-${className}-label` }, under ? halves(text)[0] : text);
    if (under) node(name, "tspan", { x: tenth(g.labels.x), dy: under }, halves(text)[1]);
    if (title) node(name, "title", {}, `${className} ${title}`); // the full value, as sent
    block(g.labels.x, g.labels.x + labelLetters([text], shape.levels, under > 0) * CHAR, places[index] - 10, places[index] + 3 + under);
  });

  // ---------- the two points and the badge ----------
  if (!shape.badge || !entry || (!older && !seen)) return;
  if (seen && !shape.noExit && g.to !== null && xOf(g.to) <= g.right) {
    const y = Math.max(ceiling, Math.min(ground, yOf(shape.exit ?? entry.value)));
    node(layers.over, "circle", { cx: finish, cy: y, r: 3.5, class: "ps-mc-mark paper-exit" });
    block(finish - 4, finish + 4, y - 4, y + 4);
  }
  const { badge } = shape;
  const room = g.labels.right - g.left - 4;
  const wide = (text) => [...text].length * CHAR + 12;
  const whole = `${older ? "← " : ""}${g.short ? badge.short : badge.words.join(" · ")}`;
  const content = !g.short && (g.narrow || wide(whole) > room) ? `${older ? "← " : ""}${badge.words.slice(0, 2).join(" · ")}` : whole;
  const width = tenth(wide(content));
  const place = badgePlace(older ? g.left + 2 : start, width, blocks, { left: g.left + 2, right: g.labels.right - 2, top: g.top + 2, bottom: g.bottom - 2 });
  const quiet = shape.quiet ? " is-closed" : "";
  if (!older) {
    const y = yOf(entry.value);
    const from = place.y > y ? place.y : place.y + BADGE_HEIGHT;
    node(layers.over, "line", { x1: start, x2: start, y1: from, y2: y, class: `paper-badge-line${quiet}` });
    node(layers.over, "circle", { cx: start, cy: y, r: 3.5, class: "ps-mc-mark paper-entry" });
  }
  layers.over.append(badgeNode(svgNode, { x: tenth(place.x), y: tenth(place.y), width: tenth(width), content, tip: badge.tip, open: g.open ?? null,
    attributes: { class: `paper-badge${quiet}`, "data-paper-key": g.key ?? "", ...(g.open ? { role: "button", tabindex: "0", "aria-label": `${badge.label}: paper signal, not an order` } : { role: "img", "aria-label": badge.tip }) } }));
}
