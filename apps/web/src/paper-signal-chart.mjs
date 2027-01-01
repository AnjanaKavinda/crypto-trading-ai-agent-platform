// A paper signal on a chart (#516), drawn like a practice signal: one function for the
// chart in the signal's page and for the Single chart. It gets what signal-pages.mjs lets
// it have and says nothing about how a trade goes: red is the way to the stop; grey-blue the
// other side of a rule without a target; grey the time a rule without a stop is open; green the
// way to the target of an order-flow signal. A box ends at the rule's latest end, at the names
// or at the exit, never at the last price. Display only: nothing can be dragged or ordered.
import { BADGE_HEIGHT, CHAR, badgeNode } from "./practice-boxes.mjs";
import { isFar } from "./signal-pages.mjs";

const GAP = 4; // px between the badge and what it stands beside
// A tenth of a pixel is enough; long coordinates could hold the digits of a price or a result by chance.
export const tenth = (value) => Math.round(value * 10) / 10;
let clips = 0;
// Letters in px: the names at the right, the badge, their widths and the space between two names. PLAIN is the look of
// a trade that waits for its note: its page has no badge and stays as it always was.
const PLAIN = { key: "", name: 10.5, char: CHAR, line: 13 };
export const SIZES = {
  normal: { key: "", name: 12.5, char: 7.7, line: 16, column: 160, level: 11, badge: { char: 8, height: 24, pad: 8, base: 16.5 } },
  large: { key: " is-large", name: 14.5, char: 8.9, line: 18, column: 160, level: 12, badge: { char: 9.2, height: 27, pad: 8, base: 18.5 } },
  phone: { key: " is-phone", name: 11, char: 6.8, line: 14, column: 90, level: 10, badge: { char: 7.1, height: 21, pad: 6, base: 14.5 } },
};
const WORDS = 10.5; // "ends after 24 h"

// Lines a plan may have besides its entry and stop (order flow: the targets and the wide stop): { value, text, title, className, dashed }.
const extraOf = (levels) => levels.more ?? [];
// On a phone's Single chart the names stand over their prices: the candles keep room.
const halves = (text) => [text.slice(0, text.lastIndexOf(" ")), text.slice(text.lastIndexOf(" "))];
const lettersOf = (texts, stack) => Math.max(0, ...(stack ? texts.flatMap(halves) : texts).map((text) => text.length));
// How wide the column of the names is. It belongs to the box, so a trade of one minute has a box as wide as this.
export function columnWidth({ levels, curves, size, stack = false }) {
  const texts = [levels.entry, levels.stop, levels.turns, ...extraOf(levels), ...curves].filter(Boolean).map((one) => one.text);
  return Math.max(size.column, Math.ceil((lettersOf(texts, stack) + 2) * size.char)); // 2: the arrow of a curve that leaves the picture
}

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
// `loose` ones (another badge, the chart's own texts) are only kept clear of; a `firm` one is never covered, also when no place is free.
export function badgePlace(x, width, blocks, { left, right, top, bottom }, height = BADGE_HEIGHT) {
  const at = Math.max(left, Math.min(x, right - width));
  const there = blocks.filter((one) => one.x < at + width + GAP && one.x + one.w > at - GAP);
  const own = there.filter((one) => !one.loose);
  const hit = (y) => there.find((one) => y < one.y + one.h + GAP && y + height + GAP > one.y);
  let y = Math.min(bottom, ...own.map((one) => one.y)) - GAP - height;
  for (let one = hit(y); one && y >= top; one = hit(y)) y = one.y - GAP - height;
  if (y >= top) return { x: at, y };
  y = Math.max(top, ...own.map((one) => one.y + one.h)) + GAP;
  for (let one = hit(y); one && y + height <= bottom; one = hit(y)) y = one.y + one.h + GAP;
  if (y + height <= bottom) return { x: at, y };
  for (y = top; y + height <= bottom; y += 2) if (!hit(y)) return { x: at, y };
  // No place is free: never on a `firm` one.
  const firm = there.filter((one) => one.firm);
  for (y = top; y + height <= bottom; y += 2) if (!firm.some((one) => y < one.y + one.h + GAP && y + height + GAP > one.y)) return { x: at, y };
  return { x: at, y: top };
}
// The upright line of the latest end leaves out each name that stands on it, with 2 px above and below; elsewhere it goes on at the same place.
const CLEAR = 2;
function cutUpright({ line, from, to }, names, x, draw) {
  const on = names.filter((one) => x >= one.x - CLEAR && x <= one.x + one.w + CLEAR && one.y - CLEAR < to && one.y + one.h + CLEAR > from).sort((a, b) => a.y - b.y);
  if (!on.length) return;
  let y = from;
  for (const one of on) { if (one.y - CLEAR > y) line.before(draw(tenth(y), tenth(one.y - CLEAR))); y = Math.max(y, one.y + one.h + CLEAR); }
  if (y < to) line.before(draw(tenth(y), tenth(to)));
  line.remove();
}
// `layers`: { zones (under the candles), over }. `shape`: shapeOf() of the signal.
// `g`: { svgNode, xOf(place between the candles), yOf(price), left, right (the left edge of the names' column),
//   labels: { x, right (the column's right edge), far (as far as a long badge may go), top (under the chart's own texts) }, top, bottom (of the pane),
//   hi, lo, turns (as picture() says), spacing, last (place of the last candle), candles: [{ at, high, low }] in view, curves,
//   own (place of the framed candle, or null), from, to, limit (the rule's latest end), cut (where the colours end, when before `to`),
//   size (one of SIZES), short (the page's badge), narrow, blocks, open }.
export function drawPaperSignal(layers, shape, g) {
  const { svgNode } = g;
  const clear = Boolean(shape.badge); // everything but the page of a trade that waits for its note
  const size = clear ? g.size : PLAIN;
  const look = clear ? `paper-clear${size.key}` : "";
  const xOf = (place) => tenth(g.xOf(place));
  const yOf = (price) => tenth(g.yOf(price));
  const node = (parent, tag, attributes, text) => { const one = svgNode(tag, attributes); if (text !== undefined) one.textContent = text; parent.append(one); return one; };
  const blocks = [...(g.blocks ?? []).map((one) => ({ ...one, loose: true }))];
  const block = (x1, x2, y1, y2) => blocks.push({ x: Math.min(x1, x2), w: Math.abs(x2 - x1), y: Math.min(y1, y2), h: Math.abs(y2 - y1) });
  const [ceiling, ground] = [Math.max(g.top, yOf(g.hi)), Math.min(g.bottom, yOf(g.lo))];
  const { entry, stop, turns } = shape.levels;
  if (look) layers.over.classList.add(...look.split(" "));

  // ---------- from the entry to the rule's latest end, to the names, or to the exit ----------
  const edge = clear ? g.labels.right : g.right;
  const begins = g.from === null ? g.left : xOf(g.from);
  const older = begins < g.left;
  const start = tenth(Math.max(g.left, begins));
  const limit = (g.limit ?? null) === null ? Infinity : Math.max(xOf(g.limit), begins + 2);
  const ended = (g.to ?? null) !== null;
  const until = (place) => Math.max(xOf(place), begins + 2);
  const over = g.from === null || (shape.dashed && shape.quiet) ? g.right // the page without a note, and a signal not taken: the lines alone, up to the names
    : ended ? until(g.to) : limit;
  const finish = tenth(Math.min(edge, over));
  const seen = start < edge && finish > g.left;
  // The names stand clear of the upright line of the latest end, as far as their column has room.
  const beside = clear && !ended && !shape.quiet && shape.zone !== null && finish === limit ? finish + 5 - g.labels.x : 0;
  const column = clear ? { ...g.labels, x: tenth(g.labels.x + (beside > 0 && beside <= g.labels.right - g.labels.x - lettersOf([entry, stop, turns, ...extraOf(shape.levels), ...g.curves].filter(Boolean).map((one) => one.text), g.narrow && !g.short) * size.char ? beside : 0)) } : g.labels;
  const box = svgNode("g", { class: `paper-box${shape.quiet && !shape.dashed ? " is-closed" : ""}${clear ? " is-clear" : ""}${shape.plan ? " is-plan" : ""}`, "data-paper-signal": g.key ?? "" });
  const more = extraOf(shape.levels);
  // A rule without a stop: grey for the time it is open.
  if (seen && shape.zone === "time") {
    const now = tenth(Math.min(edge, ended ? until(g.to) : Math.max(xOf(g.last + 0.5), begins + Math.max(6, g.spacing))));
    node(layers.zones, "rect", { x: start, width: tenth(now - start), y: g.top, height: g.bottom - g.top, class: "paper-box-time-zone" });
  }
  // Red to the stop. The other side: green to the target of an order-flow signal; grey-blue, as high as the red and
  // fading to nothing, for a rule without one. Cut at the edge of the picture; the colours never make it higher.
  let upright = null;
  const names = []; // the places of the names and of "ends after 24 h"
  // Their width as it is drawn; on a picture that is not in the page yet, as worked out from the letters.
  const named = (text, ...place) => { block(...place); names.push({ ...blocks.at(-1), w: text.getBBox?.().width || blocks.at(-1).w }); };
  const goal = more.find((one) => one.goal) ?? null;
  const colours = seen && ["stop", "pair"].includes(shape.zone);
  const [zero, risk] = colours ? [yOf(entry.value), yOf(stop.value)] : [0, 0];
  if (colours) {
    const cut = (g.cut ?? null) === null ? finish : tenth(Math.max(start, Math.min(finish, until(g.cut))));
    const past = (g.cut ?? null) !== null && !shape.quiet ? " is-over" : "";
    const part = (y, className, more_ = {}) => {
      const [high, low] = [Math.max(g.top, Math.min(zero, y)), Math.min(g.bottom, Math.max(zero, y))];
      if (low > high) node(box, "rect", { x: start, width: tenth(cut - start), y: high, height: tenth(Math.max(1, low - high)), class: `${className}${past}`, ...more_ });
    };
    part(risk, "paper-risk");
    if (shape.zone === "pair") { if (goal) part(yOf(goal.value), "paper-gain"); } else {
      const id = `paper-fade-${clips += 1}`;
      const away = tenth(2 * zero - risk);
      const fade = node(box, "linearGradient", { id, gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: zero, y2: away });
      node(fade, "stop", { offset: 0, class: "paper-free-stop" });
      node(fade, "stop", { offset: 1, class: "paper-free-stop is-gone" });
      part(away, "paper-free", { fill: `url(#${id})` });
    }
    // Its latest end, when that is in the picture. It is cut where a name stands on it, so it waits for the names.
    if (!ended && !shape.quiet && limit <= edge) {
      const ys = [risk, shape.zone === "pair" ? goal ? yOf(goal.value) : zero : 2 * zero - risk].map((y) => Math.max(g.top, Math.min(g.bottom, y)));
      upright = { line: node(box, "line", { x1: finish, x2: finish, y1: Math.min(...ys), y2: Math.max(...ys), class: "paper-limit" }), from: Math.min(...ys), to: Math.max(...ys) };
      block(finish - 1, finish + 1, ...ys);
    }
  }
  const lineEnd = (name) => (shape.zone === "time" && name === "entry" && !ended ? edge : finish); // no stop: the entry line runs to the names
  for (const [level, name] of [...more.map((one) => [one, one.className]), [stop, "stop"], [entry, "entry"]]) {
    if (!seen || !level) continue;
    const x2 = tenth(lineEnd(name));
    node(box, "line", { x1: start, x2, y1: yOf(level.value), y2: yOf(level.value), class: `practice-box-${name}${level.dotted ? " is-dotted" : shape.dashed ? " is-dashed" : ""}` });
    block(start, x2, yOf(level.value) - 1, yOf(level.value) + 1);
  }
  layers.zones.append(box);
  if (g.turns && start < g.right) { node(layers.over, "line", { x1: start, x2: g.right, y1: yOf(turns.value), y2: yOf(turns.value), class: "ps-mc-turns" }); block(start, g.right, yOf(turns.value) - 1, yOf(turns.value) + 1); }

  // ---------- the averages, cut at the picture's edge ----------
  const clip = `paper-curves-${clips += 1}`;
  node(node(layers.over, "clipPath", { id: clip }), "rect", { x: g.left, y: ceiling - 1, width: Math.max(0, g.right - g.left), height: Math.max(0, ground - ceiling + 2) });
  const labels = [];
  // A name stands on its line where the line runs under it, the stop's on the side of the entry; else beside its end.
  const under = clear && g.narrow && !g.short ? size.name + 1 : 0;
  const label = (y, text, className, title = null, line = null) => {
    const on = clear && line !== null && line > column.x;
    const below = className === "stop" && entry && y < yOf(entry.value);
    labels.push({ y: !on ? y + 4 - under / 2 : below ? y + size.name : y - 5 - under, text, className, title });
  };
  if (entry) label(yOf(entry.value), entry.text, "entry", entry.title, seen ? lineEnd("entry") : null);
  if (stop) label(yOf(stop.value), stop.text, "stop", stop.title, seen ? finish : null);
  for (const one of more) label(yOf(one.value), one.text, one.className, one.title, seen ? finish : null);
  if (g.turns) label(yOf(turns.value), turns.text, "turns", turns.title);
  for (const { className, parts, text, day } of g.curves) {
    const average = shape.averages.find((one) => one.className === className);
    const kind = `ps-mc-${className}${clear && day ? " ps-mc-day" : ""}`;
    let end = null;
    for (const points of parts) {
      const at = points.map((point) => ({ x: xOf(point.at), y: yOf(point.value) }));
      const line = { points: at.map(({ x, y }) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" "), "clip-path": `url(#${clip})` };
      if (clear) node(layers.over, "polyline", { ...line, class: "paper-curve-edge" });
      node(layers.over, "polyline", { points: line.points, class: `ps-mc-curve ${kind}`, "clip-path": line["clip-path"] });
      const inside = at.filter(({ x }) => x >= g.left && x <= g.right);
      if (inside.length) end = { ...inside.at(-1), whole: inside.at(-1) === at.at(-1) && points === parts.at(-1) };
      at.forEach((one, index) => { if (index && one.x >= g.left && at[index - 1].x <= g.right && Math.max(one.y, at[index - 1].y) >= ceiling && Math.min(one.y, at[index - 1].y) <= ground) block(at[index - 1].x, one.x, Math.max(ceiling, Math.min(one.y, at[index - 1].y)) - 1, Math.min(ground, Math.max(one.y, at[index - 1].y)) + 1); });
    }
    if (!end) continue;
    const beyond = end.y < ceiling - 0.5 ? " ↑" : end.y > ground + 0.5 ? " ↓" : "";
    const y = Math.max(ceiling, Math.min(ground, end.y));
    if (clear && end.whole && !beyond && column.x - end.x > 14) { node(layers.over, "line", { x1: end.x, x2: tenth(column.x - 5), y1: y, y2: y, class: `paper-lead ${kind}` }); block(end.x, column.x - 5, y - 1, y + 1); }
    label(y, `${clear && end.whole ? text : average.name}${beyond}`, `${className}${clear && day ? " day" : ""}`); // its number is that of the curve's own end
  }

  // ---------- the candle's frame, the names and prices ----------
  for (const { at, high, low } of g.candles) block(xOf(at) - g.spacing / 2, xOf(at) + g.spacing / 2, yOf(high), yOf(low));
  const own = g.own === null ? null : g.candles.find((one) => one.at === g.own);
  if (own) {
    const frame = { x: tenth(xOf(own.at) - g.spacing / 2), width: tenth(g.spacing), y: yOf(own.high) - 3, height: tenth(Math.max(1, yOf(own.low) - yOf(own.high)) + 6) };
    node(layers.over, "rect", { ...frame, class: "paper-plan-own" });
    block(frame.x, frame.x + frame.width, frame.y, frame.y + frame.height);
  }
  const places = spread(labels.map(({ y }) => y), size.line + under, Math.max(g.top, g.labels.top ?? 0) + Math.ceil(size.name), g.bottom - 3 - under);
  labels.forEach(({ text, className, title }, index) => {
    const name = node(layers.over, "text", { x: tenth(column.x), y: tenth(places[index]), class: `paper-plan-label ${className.split(" ").map((one) => `ps-mc-${one}-label`).join(" ")}` }, under ? halves(text)[0] : text);
    if (under) node(name, "tspan", { x: tenth(column.x), dy: under }, halves(text)[1]);
    if (title) node(name, "title", {}, `${className} ${title}`); // the full value, as sent
    named(name, column.x, column.x + lettersOf([text], under > 0) * size.char, places[index] - size.name + 0.5, places[index] + 3 + under);
  });

  // ---------- "ends after 24 h", in the red part, only where it touches nothing ----------
  if (colours && shape.ends && !ended) {
    const width = shape.ends.length * CHAR;
    const [high, low] = [Math.max(g.top, Math.min(zero, risk)) + 4, Math.min(g.bottom, Math.max(zero, risk)) - 4];
    const free = (x, y) => x >= start + 4 && x + width <= finish - 3 && !blocks.some((one) => one.x < x + width + 3 && one.x + one.w > x - 3 && one.y < y + 3 + 2 && one.y + one.h > y - WORDS - 2);
    let found = null;
    for (let away = 0; !found && away <= (low - high) / 2; away += 3) for (const y of [(high + low + WORDS) / 2 + away, (high + low + WORDS) / 2 - away]) for (const x of [column.x, finish - 6 - width]) {
      if (!found && y - WORDS >= high && y <= low && free(x, y)) found = { x: tenth(x), y: tenth(y) };
    }
    if (found) { named(node(layers.over, "text", { ...found, class: "paper-ends" }, shape.ends), found.x, found.x + width, found.y - WORDS, found.y + 3); }
  }
  if (upright) cutUpright(upright, names, finish, (y1, y2) => node(box, "line", { x1: finish, x2: finish, y1, y2, class: "paper-limit" }));

  // ---------- the two points and the badge ----------
  if (!shape.badge || !entry || (!older && !seen)) return;
  if (seen && !shape.noExit && ended && xOf(g.to) <= edge) {
    const y = Math.max(ceiling, Math.min(ground, yOf(shape.exit ?? entry.value)));
    node(layers.over, "circle", { cx: finish, cy: y, r: 3.5, class: "ps-mc-mark paper-exit" });
    block(finish - 4, finish + 4, y - 4, y + 4);
  }
  const { badge } = shape;
  const { height, char, pad } = size.badge;
  const wide = (text) => [...text].length * char + 2 * pad;
  const [near, far] = [g.labels.right - 2, Math.max(g.labels.right, g.labels.far ?? 0) - 2];
  const two = badge.words.slice(0, 2).join(" · ");
  // The whole badge; with too little room without its last word, then up to the edge of the picture, then without its squares.
  const [content, end] = (g.short ? [[badge.short, near]] : [...(g.narrow ? [] : [[badge.words.join(" · "), near]]), [two, near], [two, far], [`${badge.short} · ${badge.words[1]}`, far], [badge.short, far]])
    .map(([text, right]) => [`${older ? "← " : ""}${text}`, right]).find(([text, right], at, all) => at === all.length - 1 || wide(text) <= right - g.left - 2);
  const width = tenth(wide(content));
  const place = badgePlace(older ? g.left + 2 : start, width, blocks, { left: g.left + 2, right: end, top: g.top + 2, bottom: g.bottom - 2 }, height);
  const quiet = shape.quiet ? " is-closed" : "";
  if (!older) {
    const y = yOf(entry.value);
    const from = place.y > y ? place.y : place.y + height;
    node(layers.over, "line", { x1: start, x2: start, y1: from, y2: y, class: `paper-badge-line${quiet}` });
    node(layers.over, "circle", { cx: start, cy: y, r: 3.5, class: "ps-mc-mark paper-entry" });
  }
  layers.over.append(badgeNode(svgNode, { x: tenth(place.x), y: tenth(place.y), width: tenth(width), content, tip: badge.tip, open: g.open ?? null, size: size.badge,
    attributes: { class: `paper-badge${quiet}`, "data-paper-key": g.key ?? "", ...(g.open ? { role: "button", tabindex: "0", "aria-label": `${badge.label}: paper signal, not an order` } : { role: "img", "aria-label": badge.tip }) } }));
}
