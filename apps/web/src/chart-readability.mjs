// #635 UI Bundle 7: chart readability. Pure helpers (no DOM, no network) for
// how series are presented. Nothing here changes an indicator's maths: the
// values are the served (or browser-study) points as they are.

// C1: the legend opens expanded; the owner's collapse choice is remembered.
export const LEGEND_OPEN_KEY = "spot-research.legend-open.v1";
export function loadLegendOpen(storage) {
  try { return storage?.getItem(LEGEND_OPEN_KEY) !== "closed"; } catch { return true; }
}
export function saveLegendOpen(storage, open) {
  try { storage?.setItem(LEGEND_OPEN_KEY, open ? "open" : "closed"); } catch { /* convenience only */ }
}

// C1: the value a legend shows. While hovering (time given): that candle's
// point, or null when the series has none there. Not hovering: the series'
// latest point.
export function legendPoint(data, time = null) {
  if (!Array.isArray(data)) return null;
  if (time !== null) return data.find((item) => item.time === time && "value" in item) ?? null;
  for (let index = data.length - 1; index >= 0; index -= 1) if ("value" in data[index]) return data[index];
  return null;
}

// C2: the short name on each overlay's price-axis label.
const AXIS_TITLES = Object.freeze({
  "ema-20": "EMA20",
  "ema-50": "EMA50",
  "ema-500": "EMA500",
  "bollinger-upper": "BB↑",
  "bollinger-middle": "BB mid",
  "bollinger-lower": "BB↓",
  "spot-vwap-line": "VWAP",
  "anchored-vwap-line": "AVWAP",
});
export function axisTitle({ className, label }) {
  return AXIS_TITLES[className] ?? String(label ?? "").trim();
}

// C3: Bollinger Bands in one neutral hue: thin dashed bands, a dotted mid.
export const BOLLINGER_HUE = "#a5b4fc";
export const BOLLINGER_STYLE = Object.freeze({
  "bollinger-upper": Object.freeze({ color: BOLLINGER_HUE, width: 1, lineStyle: "dashed" }),
  "bollinger-middle": Object.freeze({ color: BOLLINGER_HUE, width: 1, lineStyle: "dotted" }),
  "bollinger-lower": Object.freeze({ color: BOLLINGER_HUE, width: 1, lineStyle: "dashed" }),
});

// C9: a moving average whose period exceeds about a third of the loaded
// candles is still warming up: its first 3 × period points are not shown.
export const WARMUP_LABEL = "warming up — limited history";
export const WARMUP_SHARE = 1 / 3;
export const WARMUP_FACTOR = 3;
export function maWarmup(period, candleCount) {
  const n = Number(period);
  if (!Number.isInteger(n) || n < 2 || !(candleCount > 0)) return { warming: false, from: 0, label: null };
  const warming = n > candleCount * WARMUP_SHARE;
  return { warming, from: warming ? WARMUP_FACTOR * n : 0, label: warming ? WARMUP_LABEL : null };
}
// Points (bound to candle close times) kept after the warm-up: the candle
// index of each point must be at least `from`.
export function afterWarmup(points, closeTimes, from) {
  if (!(from > 0)) return points;
  const index = new Map(closeTimes.map((time, at) => [Date.parse(time), at]));
  return points.filter((point) => (index.get(Date.parse(point.candleEnd)) ?? -1) >= from);
}

// C7: round half away from zero to `decimals` places. The value is first
// normalised to 12 significant digits so 5.85 is 5.85, not 5.8499999….
export function roundHalfAway(value, decimals) {
  if (!Number.isFinite(value)) return String(value);
  const scale = 10 ** decimals;
  const magnitude = Math.round(Number((Math.abs(value) * scale).toPrecision(12)));
  const rounded = (Math.sign(value) * magnitude) / scale;
  return (Object.is(rounded, -0) ? 0 : rounded).toFixed(decimals);
}

// C8: which ladder rows get a size label. Bars always stay; a label is
// skipped when it would overlap an already placed one (larger sizes are
// placed first) or the last-price tag.
export function ladderLabelRows(rows, { lastY = null, textHeight = 11, tagHalf = 8, minHeight = 11 } = {}) {
  const placed = [];
  const centre = (row) => row.y + row.height / 2;
  const candidates = rows.filter((row) => row.height >= minHeight).sort((a, b) => b.size - a.size);
  for (const row of candidates) {
    const y = centre(row);
    if (Number.isFinite(lastY) && Math.abs(y - lastY) < tagHalf + textHeight / 2) continue;
    if (placed.some((other) => Math.abs(centre(other) - y) < textHeight)) continue;
    placed.push(row);
  }
  return new Set(placed);
}

// C9: the period of each moving-average overlay (backend EMAs by id; the
// browser MA studies from their settings). Other overlays have none.
const BACKEND_MA_PERIODS = Object.freeze({ "ema-20": 20, "ema-50": 50, "ema-500": 500 });
export function maPeriod(id, settings = {}) {
  if (id in BACKEND_MA_PERIODS) return BACKEND_MA_PERIODS[id];
  if (id === "ma-custom" || id === "wma") return Number(settings?.period);
  return null;
}
