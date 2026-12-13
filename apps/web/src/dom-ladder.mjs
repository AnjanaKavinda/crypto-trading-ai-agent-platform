// #614 B3 DOM side ladder (claude-correction:614-dom-side-ladder): the live
// book drawn as price-aligned bars in a strip between the plot and the price
// axis, sharing the chart's price scale — asks red above the last price,
// bids green below, the size labelled when the row is tall enough — with
// "Near-book power" and "Aggressive power" bars (totals, %, adjustable N) and
// a T&S button. Redrawn at most ~10 times a second. Live view — not
// evidence: never stored, never sent to the backend.
import { bookLevels } from "./live-feed.mjs";
import { aggressivePower, bookTick, ladderRows, nearBookPower, shortSize } from "./bookmap-data.mjs";
import { ladderLabelRows } from "./chart-readability.mjs";

export const LADDER_STRIP = 96;
export const LADDER_KEY = "spot-research.dom-ladder.v1";
const MIN_INTERVAL_MS = 100;

export function loadLadderOn(storage) {
  try { return storage?.getItem(LADDER_KEY) !== "off"; } catch { return true; }
}
export function saveLadderOn(storage, on) {
  try { storage?.setItem(LADDER_KEY, on ? "on" : "off"); } catch { /* convenience only */ }
}

// Polish #2: a ladder size. From 0.001 up (and a true zero) it is shortSize;
// a smaller non-zero size (Spot BTC rests 0.00011 lots) shows two significant
// digits instead of "0.000" (never rounded to zero). The exact book value, rounded only.
export function ladderSize(value) {
  const number = Math.abs(value);
  if (!Number.isFinite(number) || number === 0 || number >= 0.001) return shortSize(value);
  const decimals = Math.min(20, Math.ceil(-Math.log10(number)) + 1);
  return value.toFixed(decimals).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
}

// Bars drawn on a 2D context in the strip [x, x + width): each row spans
// exactly the price group's [y(low + step), y(low)] on the chart's scale.
// #635 C8: a size label is skipped when it would overlap a neighbour's (the
// larger size keeps its label) or the last-price tag at lastY; bars stay.
// Returns the number of labels drawn.
export function drawLadderRows(context, rows, { x, width, height, lastY = null }) {
  const labelled = ladderLabelRows(rows, { lastY });
  context.save();
  context.beginPath();
  context.rect(x, 0, width, height);
  context.clip();
  context.fillStyle = "rgba(11,15,20,0.82)";
  context.fillRect(x, 0, width, height);
  context.font = "10px system-ui, sans-serif";
  context.textBaseline = "middle";
  for (const row of rows) {
    const h = Math.max(1, row.height - (row.height > 4 ? 1 : 0));
    context.fillStyle = row.side === "ask" ? "rgba(239,68,68,0.72)" : "rgba(34,197,94,0.72)";
    context.fillRect(x + width - row.length, row.y, row.length, h);
    if (labelled.has(row)) {
      context.fillStyle = "#f8fafc";
      context.textAlign = "left";
      context.fillText(ladderSize(row.size), x + 3, row.y + row.height / 2);
    }
  }
  // Bundle 13: the current price marker (last trade, else the book mid) across the strip.
  if (Number.isFinite(lastY) && lastY >= 0 && lastY <= height) {
    context.fillStyle = "#f8fafc";
    context.fillRect(x, Math.round(lastY) - 0.5, width, 1.5);
    context.fillRect(x, Math.round(lastY) - 3, 4, 6);
  }
  context.restore();
  return labelled.size;
}

// The power box: two bars with totals and %, the N inputs and a T&S button.
// Bundle 13: setNeedsBook(true) (live view off) shows "Needs book" with a
// Live view button (onLive) and BOOK / AGGR "—": no empty or stale bars.
export const NEEDS_BOOK_TEXT = "Turn on Live view to draw the book at price.";
export function createPowerBox({ document, onTape = null, onLive = null, ticks = 10, seconds = 30 }) {
  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  // #631 R0.1: a compact strip outside the plot (never over a chart): two thin
  // bars with their % by default; "more" opens totals, the N inputs and T&S.
  const root = node("div", "dom-power");
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", "DOM power. Live view — not evidence.");
  const more = node("button", "power-more", "▸");
  more.type = "button";
  more.dataset.control = "power-more";
  more.setAttribute("aria-expanded", "false");
  more.setAttribute("aria-label", "Show DOM power details (totals, N, Time & Sales)");
  const details = node("div", "power-details");
  details.hidden = true;
  more.addEventListener("click", () => {
    details.hidden = !details.hidden;
    more.setAttribute("aria-expanded", String(!details.hidden));
    more.textContent = details.hidden ? "▸" : "▾";
  });
  root.append(more);
  const bar = (title, short, control, value, unit, min, max) => {
    const row = node("div", "power-row");
    row.title = title;
    const meter = node("div", "power-meter");
    const bid = node("span", "power-bid");
    const ask = node("span", "power-ask");
    meter.append(bid, ask);
    const percent = node("span", "power-percent", "—");
    row.append(node("span", "power-name", short), meter, percent);
    root.append(row);
    const label = node("label", "power-label");
    const input = node("input", "power-n");
    input.type = "number";
    Object.assign(input, { min: String(min), max: String(max), step: "1", value: String(value) });
    input.dataset.control = control;
    input.setAttribute("aria-label", `${title}: N (${unit})`);
    const text = node("span", "power-text", "—");
    text.setAttribute("aria-live", "polite");
    label.append(`${title} ${unit === "ticks" ? "±" : "last"} `, input, ` ${unit}`);
    details.append(label, text);
    return { input, bid, ask, text, percent, row };
  };
  const near = bar("Near-book power", "Book", "power-ticks", ticks, "ticks", 1, 500);
  const aggressive = bar("Aggressive power", "Aggr", "power-seconds", seconds, "s", 1, 600);
  if (onTape) {
    const tape = node("button", "bm-button power-tape", "T&S");
    tape.type = "button";
    tape.dataset.control = "ladder-tape";
    tape.setAttribute("aria-label", "Open Time & Sales");
    tape.addEventListener("click", onTape);
    details.append(tape);
  }
  root.append(node("span", "power-tag", "Live — not evidence"), details);
  const needs = node("span", "power-needs");
  needs.hidden = true;
  const needsBadge = node("span", "readiness-badge", "Needs book");
  needsBadge.dataset.tone = "blocked";
  needs.append(node("span", "power-needs-title", "DOM ladder at price"), needsBadge, node("span", "power-needs-text", NEEDS_BOOK_TEXT));
  if (onLive) {
    const liveButton = node("button", "bm-button power-live", "○ Live view");
    liveButton.type = "button";
    liveButton.dataset.control = "power-live";
    liveButton.setAttribute("aria-label", "Turn on Live view (public stream; live view, not evidence)");
    liveButton.addEventListener("click", onLive);
    needs.append(liveButton);
  }
  root.prepend(needs);
  // Bundle 13b: the last shown percents, for the bars above the DOM-at-price column.
  const latest = { near: null, aggressive: null };
  const show = (target, percent, left, right, leftLabel, rightLabel) => {
    latest[target === near ? "near" : "aggressive"] = percent ?? null;
    if (!percent) {
      target.bid.style.width = "50%";
      target.ask.style.width = "50%";
      target.text.textContent = "—";
      target.percent.textContent = "—";
      target.row.dataset.bid = "";
      target.row.dataset.ask = "";
      return;
    }
    target.bid.style.width = `${percent.bid}%`;
    target.ask.style.width = `${percent.ask}%`;
    target.percent.textContent = `${percent.bid}/${percent.ask}`;
    target.text.textContent = `${leftLabel} ${ladderSize(left)} ${percent.bid}% · ${rightLabel} ${ladderSize(right)} ${percent.ask}%`;
    target.row.dataset.bid = String(percent.bid);
    target.row.dataset.ask = String(percent.ask);
  };
  const clear = () => { show(near, null); show(aggressive, null); };
  return {
    root,
    clear,
    values: () => ({ ...latest }),
    setNeedsBook(on) {
      needs.hidden = !on;
      root.dataset.needsBook = String(Boolean(on));
      if (on) { clear(); details.hidden = true; more.setAttribute("aria-expanded", "false"); more.textContent = "▸"; }
      more.hidden = Boolean(on);
    },
    ticks: () => Math.max(1, Math.round(Number(near.input.value) || ticks)),
    seconds: () => Math.max(1, Math.round(Number(aggressive.input.value) || seconds)),
    update({ book, tape, now = Date.now() }) {
      if (!book) return;
      const levels = bookLevels(book);
      const bestBid = Math.max(...levels.bids.map(([price]) => price), -Infinity);
      const bestAsk = Math.min(...levels.asks.map(([price]) => price), Infinity);
      const mid = Number.isFinite(bestBid) && Number.isFinite(bestAsk) ? (bestBid + bestAsk) / 2 : NaN;
      if (Number.isFinite(mid)) {
        // ±N exchange ticks (from the book's price strings), not the chart's price grouping.
        const power = nearBookPower(levels.bids, levels.asks, { mid, tick: bookTick(book), ticks: this.ticks() });
        show(near, power.percent, power.bid, power.ask, "bid", "ask");
      }
      if (tape) {
        // The last N seconds of wall-clock time: with no new trades the window still moves on.
        const power = aggressivePower(tape, { now, seconds: this.seconds() });
        show(aggressive, power.percent, power.buy, power.sell, "buy", "sell");
      }
    },
  };
}

// Bundle 13b (screenshot 7): BOOK (near-book bid / ask %) and AGGR (taker
// buy / sell % since connect, last N s) as two labelled bars above the
// DOM-at-price column, and the size unit (the coin). "—" without values.
// Live view — not evidence.
export const sizeUnit = (symbol) => String(symbol ?? "").toUpperCase().replace(/(USDT|USDC|BUSD|USD)$/, "") || null;
export function createColumnPower({ document, compact = false }) {
  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const root = node("div", `dom-ladder-power${compact ? " compact" : ""}`);
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", "DOM at price: BOOK and AGGR power. Live view — not evidence.");
  const row = (name, title, left, right) => {
    const el = node("div", "column-power-row");
    el.title = title;
    const meter = node("div", "power-meter");
    const bid = node("span", "power-bid");
    const ask = node("span", "power-ask");
    meter.append(bid, ask);
    const text = node("span", "column-power-text", "—");
    el.append(node("span", "column-power-name", name), meter, text);
    root.append(el);
    return { el, bid, ask, text, left, right };
  };
  const book = row("BOOK", "Near-book power: resting bid vs ask size within ±N exchange ticks of the mid", "bid", "ask");
  const aggr = row("AGGR", "Aggressive power: taker buy vs sell volume in the last N seconds since connect", "buy", "sell");
  const unit = node("span", "column-power-unit", "");
  root.append(unit);
  const set = (target, percent) => {
    target.el.dataset.value = percent ? `${percent.bid}/${percent.ask}` : "";
    target.bid.style.width = percent ? `${percent.bid}%` : "0";
    target.ask.style.width = percent ? `${percent.ask}%` : "0";
    target.text.textContent = !percent ? "—" : compact ? `${percent.bid}/${percent.ask}` : `${target.left} ${percent.bid}% ${percent.ask}% ${target.right}`;
  };
  return {
    root,
    set({ near = null, aggressive = null, symbol = null } = {}) {
      set(book, near);
      set(aggr, aggressive);
      const coin = sizeUnit(symbol);
      unit.textContent = coin ? `sizes in ${coin}` : "";
    },
  };
}

// Bundle 13b (screenshot 8): live view off on the Single footprint: the
// DOM-at-price column says "Needs book" with a Live view button; BOOK and
// AGGR "—"; no empty or stale bars.
export function createLadderNeedsCard({ document, onLive }) {
  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const root = node("div", "dom-ladder-needs");
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", "DOM ladder at price: needs the live book. Live view — not evidence.");
  const badge = node("span", "readiness-badge", "Needs book");
  badge.dataset.tone = "blocked";
  const button = node("button", "bm-button power-live", "○ Live view");
  button.type = "button";
  button.dataset.control = "column-live";
  button.setAttribute("aria-label", "Turn on Live view (public stream; live view, not evidence)");
  button.addEventListener("click", () => onLive?.());
  const power = createColumnPower({ document, compact: true });
  power.set();
  root.append(badge, node("p", "dom-ladder-needs-text", NEEDS_BOOK_TEXT), button, power.root);
  return { root };
}

// The ladder on a Lightweight Charts host: a canvas over the strip the chart
// keeps free (rightOffsetPixels) next to the price axis, plus the power box.
// #660 B4: `outside` (the 3 panels) puts the strip in a gutter right of the
// price axis: never over candles or footprint cells, labelled live, not evidence.
export const PANEL_LADDER_STRIP = 56;
export function attachDomLadder(host, { document, onTape, outside = false }) {
  const canvas = document.createElement("canvas");
  canvas.className = `dom-ladder-strip${outside ? " dom-ladder-outside" : ""}`;
  canvas.dataset.placement = outside ? "outside" : "inside";
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "DOM side ladder: resting asks (red, above) and bids (green, below) at their prices. Live view — not evidence.");
  const power = createPowerBox({ document, onTape });
  const column = createColumnPower({ document, compact: outside });
  column.root.hidden = true;
  host.stage.append(canvas, column.root);
  // The power strip sits just above the chart, outside the plot.
  host.stage.before(power.root);
  let lastDraw = 0;
  let pending = null;
  let destroyed = false;
  const ladder = {
    canvas,
    power,
    rows: [],
    // state: the live feed state; step: the price grouping; strip: px.
    update(state, { step, strip = LADDER_STRIP } = {}) {
      // Polish #3: a throttled update left over after destroy() draws nothing (and never re-reserves the strip).
      if (destroyed) return;
      const nowMs = Date.now();
      if (nowMs - lastDraw < MIN_INTERVAL_MS) {
        pending ??= setTimeout(() => { pending = null; ladder.update(state, { step, strip }); }, MIN_INTERVAL_MS);
        return;
      }
      lastDraw = nowMs;
      // A chart rebuilt or removed meanwhile (e.g. a Futures panel without candles) draws nothing.
      let g = null;
      try { g = host.chart ? host.helpers?.() : null; } catch { g = null; }
      const visible = Boolean(state?.book && state.book.status === "LIVE" && g && step > 0);
      canvas.hidden = !visible;
      power.root.hidden = !visible;
      column.root.hidden = !visible;
      // The bars are drawn above the column; the strip above the chart keeps its details (N, T&S).
      power.root.classList.toggle("power-in-column", visible);
      if (outside) host.setRightGutter?.(visible ? strip : 0);
      else host.setLadderStrip?.(visible ? strip : 0);
      if (!visible) { ladder.rows = []; return; }
      const width = strip;
      const height = Math.round(g.paneHeight);
      canvas.width = width;
      canvas.height = height;
      canvas.style.left = `${Math.round(outside ? g.width : g.plotWidth - strip)}px`;
      column.root.style.left = canvas.style.left;
      column.root.style.width = `${width}px`;
      canvas.style.top = "0px";
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const context = canvas.getContext?.("2d");
      const levels = bookLevels(state.book);
      const rows = ladderRows({ ...levels, step, priceToY: g.priceY, width: width - 4, top: 0, bottom: height });
      ladder.rows = rows;
      canvas.ladder = ladder;
      canvas.dataset.rows = String(rows.length);
      canvas.dataset.step = String(step);
      // The last trade's price (else the book mid): where the last-price tag sits.
      const tape = state.tape;
      const lastPrice = tape?.count ? tape.prices[tape.at(tape.count - 1)]
        : levels.bids.length && levels.asks.length ? (Math.max(...levels.bids.map(([price]) => price)) + Math.min(...levels.asks.map(([price]) => price))) / 2 : null;
      const lastY = Number.isFinite(lastPrice) ? g.priceY(lastPrice) : null;
      if (context) canvas.dataset.labels = String(drawLadderRows(context, rows, { x: 0, width, height, lastY }));
      power.update({ book: state.book, tape: state.tape });
      column.set({ ...power.values(), symbol: state.symbol });
    },
    destroy() { destroyed = true; clearTimeout(pending); pending = null; canvas.remove(); column.root.remove(); power.root.remove(); if (outside) host.setRightGutter?.(0); else host.setLadderStrip?.(0); },
  };
  return ladder;
}

// #631 R0.2: the ladder is only readable when the book spans a fair part of
// the visible price range; below `share` (10%) the main chart hides it.
// Only the dense book near the price counts (levels within ±2% of the mid):
// the depth stream also updates far-away levels, which would otherwise make
// a thin book look as if it spanned the whole chart.
export const LADDER_NEAR = 0.02;
export function ladderFitsRange({ top, bottom }, levels, share = 0.1) {
  const range = Math.abs(top - bottom);
  const bids = (levels?.bids ?? []).map(([price]) => price);
  const asks = (levels?.asks ?? []).map(([price]) => price);
  if (!(range > 0) || !bids.length || !asks.length) return true;
  const mid = (Math.max(...bids) + Math.min(...asks)) / 2;
  const near = [...bids, ...asks].filter((price) => Math.abs(price - mid) <= mid * LADDER_NEAR);
  return Math.max(...near) - Math.min(...near) >= range * share;
}

// #652 D1 (#651): the Single chart's live book depth, and the one-line reason
// when it is not drawn. Display only: "live, not evidence".
export const DEPTH_LABEL = "Live book depth — live, not evidence";
export function depthStatus({ on = true, liveEnabled = false, state = null, market = "spot", symbol = null, wide = false } = {}) {
  if (!on) return { shown: false, text: "Live book depth: off (Order flow menu)" };
  if (!liveEnabled || !state) return { shown: false, text: "Live book depth: not drawn, the live view is off" };
  if (state.market !== market || state.symbol !== symbol) return { shown: false, text: "Live book depth: not drawn, the live view is on another symbol or market" };
  const status = state.book?.status;
  if (status === "GAP") return { shown: false, text: "Live book depth: not drawn, the order book is resyncing after a gap" };
  if (status !== "LIVE") return { shown: false, text: "Live book depth: not drawn, the order book is syncing" };
  if (wide) return { shown: false, text: "Live book depth: zoom in (the live book spans under 10% of this price range)" };
  return { shown: true, text: DEPTH_LABEL };
}
