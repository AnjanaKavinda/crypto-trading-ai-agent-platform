// #516 Item 2 (owner-answer:orderflow-extras-design): stacked imbalances and
// the CVD pane on the footprint. Pure helpers (no DOM, no network). Reading
// aids for the owner's own practice — not evidence of an edge, never a signal.
//
// Source: the footprint's cells only — real aggressor trades since the live
// view connected, or recorded (OF5) bars exactly as served. Candles without
// cells are gaps: nothing is estimated.

import { footprintRows } from "./panel-models.mjs";

export const EXTRAS_KEY = "spot-research.orderflow-extras.v1";
export const EXTRAS_NOTE = "Reading aids for your own practice — not evidence of an edge";
export const MIN_ROWS_CHOICES = Object.freeze([3, 4, 5]);
export const RATIO_CHOICES = Object.freeze([2.5, 3, 4]);
export const CVD_RESETS = Object.freeze([
  Object.freeze({ id: "session", label: "Session 00:00 UTC" }),
  Object.freeze({ id: "visible", label: "Visible range" }),
]);
export const DEFAULT_EXTRAS = Object.freeze({ stacked: false, minRows: 3, ratio: 3, cvd: false, reset: "session" });

export function loadExtras(storage) {
  try {
    const raw = JSON.parse(storage?.getItem(EXTRAS_KEY) ?? "null") ?? {};
    return {
      stacked: raw.stacked === true,
      minRows: MIN_ROWS_CHOICES.includes(raw.minRows) ? raw.minRows : DEFAULT_EXTRAS.minRows,
      ratio: RATIO_CHOICES.includes(raw.ratio) ? raw.ratio : DEFAULT_EXTRAS.ratio,
      cvd: raw.cvd === true,
      reset: CVD_RESETS.some((item) => item.id === raw.reset) ? raw.reset : DEFAULT_EXTRAS.reset,
    };
  } catch {
    return { ...DEFAULT_EXTRAS };
  }
}
export function saveExtras(storage, value) {
  try { storage?.setItem(EXTRAS_KEY, JSON.stringify(value)); } catch { /* storage full or blocked: settings stay for this page */ }
}

// Diagonal imbalance (the usual footprint rule): a row is a BUY imbalance when
// its ask (buy aggressors) is at least `ratio` × the bid one row BELOW; a SELL
// imbalance when its bid is at least `ratio` × the ask one row ABOVE. The row
// compared against must have traded in this candle (no comparison with an
// empty row). Stacked = `minRows`+ consecutive rows on one side.
export function stackedImbalances(cells, step, { minRows = 3, ratio = 3 } = {}) {
  const rows = footprintRows(cells, step).slice().sort((a, b) => a.low - b.low);
  const key = (low) => Math.round(low / step);
  const byKey = new Map(rows.map((row) => [key(row.low), row]));
  const sideOf = (row) => {
    const below = byKey.get(key(row.low) - 1);
    const above = byKey.get(key(row.low) + 1);
    if (below && row.ask > 0 && row.ask >= ratio * below.bid) return { side: "buy", buy: row.ask, sell: below.bid };
    if (above && row.bid > 0 && row.bid >= ratio * above.ask) return { side: "sell", buy: above.ask, sell: row.bid };
    return null;
  };
  const zones = [];
  let run = [];
  const flush = () => {
    if (run.length >= minRows) {
      const buy = run.reduce((sum, item) => sum + item.buy, 0);
      const sell = run.reduce((sum, item) => sum + item.sell, 0);
      zones.push({ side: run[0].side, rows: run.length, low: run[0].row.low, high: run.at(-1).row.high, buy, sell });
    }
    run = [];
  };
  for (const row of rows) {
    const flag = sideOf(row);
    const last = run.at(-1);
    if (flag && last && flag.side === last.side && key(row.low) === key(last.row.low) + 1) run.push({ ...flag, row });
    else { flush(); if (flag) run.push({ ...flag, row }); }
  }
  flush();
  return zones;
}

// A zone runs from its candle to the right until a later candle trades
// through it (buy zone: a low below the zone; sell zone: a high above it).
// Tested = a later candle entered the zone without trading through.
// candles: [{ open, high, low }] oldest first (open = ms); index = the zone's candle.
export function zoneExtent(zone, candles, index) {
  let tested = null;
  for (let j = index + 1; j < candles.length; j += 1) {
    const { high, low, open } = candles[j];
    if (zone.side === "buy" ? low < zone.low : high > zone.high) return { end: j, through: open, tested };
    if (tested === null && (zone.side === "buy" ? low <= zone.high : high >= zone.low)) tested = open;
  }
  return { end: null, through: null, tested };
}

// Per-candle CVD: Σ (ask − bid) of the candle's real cells, cumulated from
// the reset point. A candle without cells is a gap (no point); the line
// restarts at the next candle with cells (a new segment), never bridged.
// candles: [{ open, close }] (ms); footprint: Map(open → cells).
export const UTC_DAY_MS = 86_400_000;
export function cvdPoints(candles, footprint, { reset = "session", fromIndex = 0 } = {}) {
  const out = [];
  let sum = 0;
  let segment = 0;
  let open = false;
  let day = null;
  candles.forEach((candle, index) => {
    if (reset === "visible" && index < fromIndex) return;
    const cells = footprint?.get(candle.open);
    const thisDay = Math.floor(candle.open / UTC_DAY_MS);
    if (reset === "session" && day !== null && thisDay !== day) { sum = 0; if (open) { segment += 1; open = false; } }
    day = thisDay;
    if (!cells?.size) { if (open) { segment += 1; open = false; } return; }
    if (!open) sum = 0;
    let delta = 0;
    for (const cell of cells.values()) delta += cell.ask - cell.bid;
    sum += delta;
    open = true;
    out.push({ index, open: candle.open, close: candle.close, delta, value: sum, segment });
  });
  return out;
}

// Divergence (information only): inside one CVD segment, two consecutive
// swing highs (a high above the 2 candles on each side) where price makes a
// higher high but CVD is lower, or two swing lows where price makes a lower
// low but CVD is higher.
export function cvdDivergences(candles, points) {
  const byIndex = new Map(points.map((point) => [point.index, point]));
  const swing = (index, field, better) => {
    for (const offset of [-2, -1, 1, 2]) {
      const other = candles[index + offset];
      if (!other || !byIndex.has(index + offset) || !better(candles[index][field], other[field])) return false;
    }
    return true;
  };
  const marks = [];
  for (const [field, kind, better] of [["high", "bearish", (a, b) => a > b], ["low", "bullish", (a, b) => a < b]]) {
    let previous = null;
    for (const point of points) {
      if (!swing(point.index, field, better)) continue;
      if (previous && previous.segment === point.segment) {
        const priceBeyond = better(candles[point.index][field], candles[previous.index][field]);
        const cvdFails = kind === "bearish" ? point.value < previous.value : point.value > previous.value;
        if (priceBeyond && cvdFails) marks.push({ kind, index: point.index, from: previous.index, open: point.open });
      }
      previous = point;
    }
  }
  return marks.sort((a, b) => a.index - b.index);
}
