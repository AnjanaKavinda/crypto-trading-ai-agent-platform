// Pure data transforms for the Lightweight Charts engine (#598). No network or
// DOM. Times are UTC seconds of the candle OPEN (Lightweight Charts' bar time);
// indicator points are bound to candle CLOSE times and mapped to their candle.
import { footprintRows } from "./panel-models.mjs";

export const seconds = (iso) => Math.floor(Date.parse(iso) / 1000);
const TRANSPARENT = "rgba(0,0,0,0)";

// Candles → bars. Live (not validated) bars are drawn translucent.
export function barData(candles, { liveStart = candles.length, style = "candles" } = {}) {
  return candles.map(({ source, values }, index) => {
    const bar = {
      time: seconds(source.open_time),
      open: values.open.numeric, high: values.high.numeric, low: values.low.numeric, close: values.close.numeric,
    };
    if (index >= liveStart) {
      const up = bar.close >= bar.open;
      Object.assign(bar, { color: up ? "rgba(34,197,94,.45)" : "rgba(239,68,68,.45)", wickColor: up ? "rgba(34,197,94,.7)" : "rgba(239,68,68,.7)", borderColor: up ? "#86efac" : "#fca5a5" });
    }
    if (style === "line" || style === "step") return { time: bar.time, value: bar.close };
    return bar;
  });
}

export function volumeData(candles, { liveStart = candles.length } = {}) {
  return candles.map(({ source, values }, index) => ({
    time: seconds(source.open_time),
    value: values.volume.numeric,
    color: `${values.close.numeric >= values.open.numeric ? "rgba(34,197,94," : "rgba(239,68,68,"}${index >= liveStart ? ".3)" : ".55)"}`,
  }));
}

// One entry per candle (aligned), whitespace where there is no value, so a
// line never bridges a gap. Split series also stop at each segment change:
// the last point of a segment is transparent, which hides the joining step.
export function lineData(candles, points, { split = false, field = "value" } = {}) {
  const byClose = new Map(points.map((point) => [Date.parse(point.candleEnd), point]));
  const rows = candles.map(({ source }) => {
    const point = byClose.get(Date.parse(source.close_time));
    const value = point ? Number(point[field] ?? point.value) : NaN;
    return Number.isFinite(value) ? { time: seconds(source.open_time), value, segment: point.segment } : { time: seconds(source.open_time) };
  });
  const first = rows.findIndex((row) => "value" in row);
  if (first < 0) return [];
  let last = rows.length - 1;
  while (last > first && !("value" in rows[last])) last -= 1;
  const out = rows.slice(first, last + 1);
  if (split) {
    out.forEach((row, index) => {
      const next = out[index + 1];
      if ("value" in row && next && "value" in next && next.segment !== row.segment) row.color = TRANSPARENT;
    });
  }
  return out.map(({ segment, ...row }) => row);
}

export function histogramData(candles, points, { up = "#4ade80", down = "#f87171" } = {}) {
  return lineData(candles, points).map((row) => ("value" in row ? { ...row, color: row.value >= 0 ? up : down } : row));
}

// Previous day/week levels (#598 correction "598-levels"): by default only
// the current four levels, from the last candle on screen.
export function currentLevels(levels) {
  const last = (values) => [...values].reverse().find((item) => item?.value !== undefined && item !== null) ?? null;
  return [
    ["PDH", levels.dayHigh, "#4ade80"], ["PDL", levels.dayLow, "#f87171"],
    ["PWH", levels.weekHigh, "#4ade80"], ["PWL", levels.weekLow, "#f87171"],
  ].flatMap(([title, values, color]) => {
    const item = last(values ?? []);
    return item ? [{ title, price: item.value, color }] : [];
  });
}

// ---- CE4 ATAS-style footprint ----

// One candle's footprint at a price step: rows (high → low) with bid × ask,
// 3:1 imbalances, the POC row (largest total), delta and volume.
// Bundle 13: also the candle's 70% value area (vaHigh / vaLow), grown from
// the POC row as the volume profile does. Real trades only (bid + ask).
export function footprintCandle(cells, step) {
  const rows = footprintRows(cells, step);
  let poc = null;
  for (const row of rows) if (!poc || row.bid + row.ask > poc.bid + poc.ask) poc = row;
  const delta = rows.reduce((sum, row) => sum + row.ask - row.bid, 0);
  const volume = rows.reduce((sum, row) => sum + row.ask + row.bid, 0);
  const area = valueAreaRows(rows.map((row) => ({ low: row.low, high: row.high, volume: row.bid + row.ask })));
  return { rows: rows.map((row) => ({ ...row, poc: row === poc })), delta, volume, vaHigh: area?.high ?? null, vaLow: area?.low ?? null };
}

// Bundle 13: the value area (default 70%) of price rows: from the largest
// row, grow toward the larger neighbour (rows in price order; a price row
// without trades counts as zero). Returns { low, high, pocLow, pocHigh } or null.
export function valueAreaRows(rows, share = 0.7) {
  const sorted = rows.filter((row) => Number.isFinite(row.low) && row.volume > 0).sort((a, b) => a.low - b.low);
  if (!sorted.length) return null;
  const total = sorted.reduce((sum, row) => sum + row.volume, 0);
  let poc = 0;
  sorted.forEach((row, index) => { if (row.volume > sorted[poc].volume) poc = index; });
  let from = poc;
  let to = poc;
  let inside = sorted[poc].volume;
  while (inside < total * share && (from > 0 || to < sorted.length - 1)) {
    const below = from > 0 ? sorted[from - 1].volume : -1;
    const above = to < sorted.length - 1 ? sorted[to + 1].volume : -1;
    if (above >= below) { to += 1; inside += sorted[to].volume; } else { from -= 1; inside += sorted[from].volume; }
  }
  return { low: sorted[from].low, high: sorted[to].high, pocLow: sorted[poc].low, pocHigh: sorted[poc].high };
}

// Bundle 13: the footprint's volume profile from REAL traded volume since
// connect: bid + ask per price row (the footprint's row step) summed over the
// given candles' cells, with the POC and the 70% value area. Never from
// candles, never estimated: no cells, no profile (null).
export const FOOTPRINT_VP_LABEL = "VP since connect";
export function footprintProfile(cellsList, step) {
  const rows = new Map();
  for (const cells of cellsList) {
    for (const row of footprintRows(cells, step)) {
      const key = row.low.toFixed(10);
      const sum = rows.get(key) ?? { low: row.low, high: row.high, bid: 0, ask: 0, volume: 0 };
      sum.bid += row.bid;
      sum.ask += row.ask;
      sum.volume += row.bid + row.ask;
      rows.set(key, sum);
    }
  }
  const list = [...rows.values()].filter((row) => row.volume > 0).sort((a, b) => b.low - a.low);
  const area = valueAreaRows(list);
  if (!area) return null;
  return {
    rows: list.map((row) => ({ ...row, poc: row.low === area.pocLow, inValueArea: row.low >= area.low && row.high <= area.high })),
    pocLow: area.pocLow, pocHigh: area.pocHigh, poc: (area.pocLow + area.pocHigh) / 2, val: area.low, vah: area.high,
  };
}

export const TICK_STEPS = Object.freeze(["auto", "0.1", "0.5", "1", "5", "10", "25", "50", "100"]);

// ---- #613 F1 volume profile (candle proxy) ----

// Bars right-aligned inside the price pane, at most maxFraction of its width
// and semi-transparent (never a solid block over the latest candles), plus
// the POC, VAH and VAL as labelled price lines on the axis.
// #644 K6: readable — about 0.55 for normal rows, 0.85 in the value area, the POC row highlighted.
export const VP_OPACITY = Object.freeze({ bin: 0.55, valueArea: 0.85, poc: 0.95 });

// #614 B6: the candle-proxy profile from the validated candles on screen, at
// a chosen row count (default 60): each candle's volume at its typical price
// (high + low + close) / 3, the POC (largest row) and the 70% value area grown
// from the POC toward the larger neighbour. The API's candle-proxy method, at
// the owner's resolution; nothing is inferred.
export function candleVolumeProfile(candles, { rows = 60, valueArea = 0.7 } = {}) {
  const usable = candles.filter(({ values }) => [values.high, values.low, values.close, values.volume].every((metric) => Number.isFinite(metric?.numeric)));
  if (!usable.length) return null;
  const low = Math.min(...usable.map(({ values }) => values.low.numeric));
  const high = Math.max(...usable.map(({ values }) => values.high.numeric));
  if (!(high > low)) return null;
  const size = (high - low) / rows;
  const volumes = new Array(rows).fill(0);
  for (const { values } of usable) {
    const typical = (values.high.numeric + values.low.numeric + values.close.numeric) / 3;
    volumes[Math.min(rows - 1, Math.max(0, Math.floor((typical - low) / size)))] += values.volume.numeric;
  }
  const total = volumes.reduce((sum, value) => sum + value, 0);
  if (!(total > 0)) return null;
  const poc = volumes.indexOf(Math.max(...volumes));
  let from = poc;
  let to = poc;
  let inside = volumes[poc];
  while (inside < total * valueArea && (from > 0 || to < rows - 1)) {
    const below = from > 0 ? volumes[from - 1] : -1;
    const above = to < rows - 1 ? volumes[to + 1] : -1;
    if (above >= below) { to += 1; inside += volumes[to]; } else { from -= 1; inside += volumes[from]; }
  }
  const bound = (index) => low + index * size;
  return {
    rows,
    bins: volumes.map((volume, index) => ({ lower: bound(index), upper: bound(index + 1), volume, inValueArea: index >= from && index <= to, poc: index === poc })),
    pocLow: bound(poc), pocHigh: bound(poc + 1), pocLine: (bound(poc) + bound(poc + 1)) / 2, val: bound(from), vah: bound(to + 1),
  };
}

// #614 B6: in its own strip next to the price axis (strip: { right, width }),
// so it never covers the latest candles; the bars grow from the axis side.
export const VP_STRIP = 90;
// #644 K6: the strip is about 15% of the plot width (90–240 px, in 10 px steps).
export function vpStripWidth(plotWidth) {
  if (!(plotWidth > 0)) return VP_STRIP;
  return Math.max(VP_STRIP, Math.min(240, Math.round((plotWidth * 0.15) / 10) * 10));
}
// #644 K6: "Visible range" (default) profiles the validated candles on screen
// (the same candle-proxy maths); "Whole snapshot" profiles every validated
// candle. allCandles starts with the validated candles, then any live ones.
export const VP_RANGES = Object.freeze(["Visible range", "Whole snapshot"]);
// The overlay name tags (EMA20, BB mid, VWAP, POC, VAL…) are drawn at the
// pane's right edge; the profile strip stops this far left of it so the tags
// stay readable.
export const VP_TAG_GAP = 58;
export function profileCandles({ validated, range, mode = "Visible range" }) {
  if (mode !== "Visible range" || !range || !Number.isFinite(range.from) || !Number.isFinite(range.to)) return validated;
  const from = Math.max(0, Math.floor(range.from));
  const to = Math.min(validated.length - 1, Math.ceil(range.to));
  return to >= from ? validated.slice(from, to + 1) : [];
}
export function volumeProfileGeometry(profile, { plotWidth, priceY, maxFraction = 0.2, strip = null }) {
  const widest = Math.max(0, ...profile.bins.map((bin) => bin.volume));
  const right = strip ? strip.right : plotWidth;
  const room = strip ? strip.width - 2 : plotWidth * maxFraction;
  const bars = [];
  if (widest > 0 && right > 0 && room > 0) {
    for (const bin of profile.bins) {
      const top = priceY(bin.upper);
      const bottom = priceY(bin.lower);
      if (top === null || bottom === null || bin.volume <= 0) continue;
      const width = (bin.volume / widest) * room;
      bars.push({
        x: right - width, y: Math.min(top, bottom), width, height: Math.max(1, Math.abs(bottom - top) - 1),
        opacity: bin.poc ? VP_OPACITY.poc : bin.inValueArea ? VP_OPACITY.valueArea : VP_OPACITY.bin,
        className: `vp-bin${bin.inValueArea ? " vp-value-area" : ""}${bin.poc ? " vp-poc" : ""}`,
      });
    }
  }
  const lines = [
    { title: "POC", price: Number(profile.pocLine), color: "#f59e0b" },
    { title: "VAH", price: Number(profile.vah), color: "#60a5fa" },
    { title: "VAL", price: Number(profile.val), color: "#60a5fa" },
  ].filter((line) => Number.isFinite(line.price));
  return { bars, lines };
}

// ---- #613 F5 footprint layout ----

// The candle's wick and a narrow body strip sit at the left edge of its slot;
// the rest of the slot holds the bid × ask cells. Rows follow the tick step,
// never shorter than minRow px (a coarser step is used instead), and numbers
// show only where a row is tall and wide enough to read.
export function footprintLayout({ slot, pxPerPrice, step, minRow = 3, textRow = 11, textWidth = 44 }) {
  const strip = Math.max(2, Math.min(8, Math.round(slot * 0.16)));
  const gap = slot >= 24 ? 2 : 1;
  const cellsX = strip + gap;
  const cellsWidth = Math.max(0, slot - cellsX - 1);
  let rowStep = step;
  // Rows shorter than minRow merge into multiples of the step (still aligned to it).
  if (pxPerPrice > 0 && rowStep * pxPerPrice < minRow) rowStep = step * Math.ceil(minRow / (step * pxPerPrice));
  const rowHeight = rowStep * pxPerPrice;
  return { strip, wickX: strip / 2, cellsX, cellsWidth, rowStep, rowHeight, numbers: rowHeight >= textRow && cellsWidth >= textWidth };
}

// The footprint panel's own candles. Candles with cells are transparent bars
// (they set the slots and the scale; the overlay draws wick, strip and
// cells). #614 B5: candles without cells are drawn as normal candles, dimmed,
// with their reason beneath (footprintCoverage), instead of blank space.
export const FOOTPRINT_DIM = Object.freeze({ up: "rgba(34,197,94,0.28)", down: "rgba(239,68,68,0.28)", wick: "rgba(148,163,184,0.45)" });
export function footprintBars(bars, candles, footprint) {
  const clear = "rgba(0,0,0,0)";
  return bars.map((bar, index) => {
    const traded = Boolean(footprint?.get(Date.parse(candles[index].source.open_time))?.size);
    if (traded) return { ...bar, color: clear, wickColor: clear, borderColor: clear };
    const tone = bar.close >= bar.open ? FOOTPRINT_DIM.up : FOOTPRINT_DIM.down;
    return { ...bar, color: tone, borderColor: tone, wickColor: FOOTPRINT_DIM.wick };
  });
}

// #614 B5: how much of a candle the footprint covers, and the label beneath it.
//   before-connect  closed before the live view connected: no trades seen
//   partial         straddles the connection: cells only since connect
//   outside-buffer  after connect but older than the kept trades (24 h)
//   full            null label
// Bundle 13: candles before connect have no footprint, and none is ever
// estimated (no "~" bell-curve cells).
export const FOOTPRINT_BEFORE_CONNECT = "before connect — no trades recorded, so no footprint (never estimated)";
export const FOOTPRINT_OUTSIDE_BUFFER = "outside the 24 h trade buffer";
export const FOOTPRINT_PARTIAL = "partial: trades since connect";
export function footprintCoverage({ openTime, closeTime }, { connectedAt = null, keptFrom = null } = {}) {
  if (Number.isFinite(connectedAt) && closeTime < connectedAt) return { kind: "before-connect", label: FOOTPRINT_BEFORE_CONNECT };
  if (Number.isFinite(connectedAt) && openTime < connectedAt) return { kind: "partial", label: FOOTPRINT_PARTIAL };
  if (Number.isFinite(keptFrom) && openTime < keptFrom) return { kind: "outside-buffer", label: FOOTPRINT_OUTSIDE_BUFFER };
  return { kind: "full", label: null };
}

// #614 B5: the footprint opens zoomed to the latest ~6 candles (numbers readable).
// #660 B3: about 12 candles: readable cells at 1h, and the Reset target.
// Bundle 13: about 15 candles on entering the footprint, fewer when the plot
// is too narrow for readable bid × ask numbers (about 64 px per candle).
export const FOOTPRINT_INITIAL_BARS = 15;
export const FOOTPRINT_MIN_SLOT_PX = 64;
export function footprintInitialBars(plotWidth) {
  if (!(plotWidth > 0)) return FOOTPRINT_INITIAL_BARS;
  return Math.max(6, Math.min(FOOTPRINT_INITIAL_BARS, Math.floor(plotWidth / FOOTPRINT_MIN_SLOT_PX)));
}
