// #644 Bookmap view maths (pure; no DOM). Display geometry only: zoom, pan,
// price scale and projection. Nothing here changes or stores market data.

export const MIN_WINDOW_MS = 10_000;
export const MAX_WINDOW_MS = 60 * 60_000; // the column buffer keeps 60 minutes
export const SCALE_MODES = Object.freeze(["linear", "log", "percent"]);

// K1 time zoom: factor < 1 zooms in (a shorter window), > 1 zooms out.
export function zoomTime(windowMs, factor) {
  if (!Number.isFinite(windowMs) || !Number.isFinite(factor) || factor <= 0) return windowMs;
  return Math.max(MIN_WINDOW_MS, Math.min(MAX_WINDOW_MS, windowMs * factor));
}

// K1 pan: the right edge moves by a fraction of the window (negative = earlier).
// Returns { follow, rightTime }: reaching "now" follows live again.
export function panTime({ rightTime, now, windowMs, fraction }) {
  const next = Math.min(now, (rightTime ?? now) + windowMs * fraction);
  return next >= now ? { follow: true, rightTime: null } : { follow: false, rightTime: next };
}

// Price projection for the heatmap rows, bubbles, ladder and axis. "linear"
// and "percent" are linear in price (percent only relabels the axis from a
// base price); "log" is linear in ln(price) and falls back to linear when
// the range is not above zero.
export function priceProjection({ center, span, height, mode = "linear" }) {
  const top = center + span / 2;
  const bottom = center - span / 2;
  const log = mode === "log" && bottom > 0;
  if (log) {
    const high = Math.log(top);
    const low = Math.log(bottom);
    const perPx = (high - low) / height;
    return {
      mode, effective: "log", top, bottom,
      priceToY: (price) => (price > 0 ? (high - Math.log(price)) / perPx : Number.NaN),
      yToPrice: (y) => Math.exp(high - y * perPx),
    };
  }
  const perPx = span / height;
  return {
    mode, effective: mode === "percent" ? "percent" : "linear", top, bottom,
    priceToY: (price) => (top - price) / perPx,
    yToPrice: (y) => top - y * perPx,
  };
}

// Axis label: the price, or its change from the base price in percent.
export function axisLabel(price, { mode, base, decimals }) {
  if (mode === "percent" && Number.isFinite(base) && base > 0) {
    const change = (price / base - 1) * 100;
    return `${change >= 0 ? "+" : ""}${change.toFixed(2)}%`;
  }
  return price.toFixed(decimals);
}

// K2 wheel: time zoom by default; Shift+wheel or Ctrl+wheel zooms price.
// (Shift+wheel arrives as deltaX in some browsers.) Down/away = zoom out.
export function wheelZoom({ deltaY = 0, deltaX = 0, shiftKey = false, ctrlKey = false }) {
  const delta = deltaY || deltaX;
  if (!delta) return null;
  return { target: shiftKey || ctrlKey ? "price" : "time", factor: delta > 0 ? 1.15 : 1 / 1.15 };
}

// K2 price-axis drag scales the price range about its centre (like the
// Footprint / chart axes): dragging down widens it, up narrows it.
export function scaleSpanByDrag(span, dy, height) {
  if (!Number.isFinite(span) || !Number.isFinite(dy) || !(height > 0)) return span;
  return span * Math.exp((dy * 2) / height);
}

// K3 Auto price range: fit the visible trades, the last price and the best
// bid / ask, plus a margin each side of at least 0.15% of the last price or
// 10 grouped rows (whichever is larger; 10% of the fitted range if wider).
// Edges snap to the grouping step. Returns { center, span, low, high } or null.
export const AUTO_MIN_FRACTION = 0.0015;
export const AUTO_MIN_ROWS = 10;
export function autoPriceRange({ prices = [], last, step }) {
  let low = Infinity;
  let high = -Infinity;
  for (const value of [...prices, last]) {
    if (!(Number.isFinite(value) && value > 0)) continue;
    if (value < low) low = value;
    if (value > high) high = value;
  }
  if (low === Infinity || !(step > 0)) return null;
  const reference = Number.isFinite(last) && last > 0 ? last : (low + high) / 2;
  const margin = Math.max((high - low) * 0.1, reference * AUTO_MIN_FRACTION, AUTO_MIN_ROWS * step);
  const data = { low, high };
  low = Math.floor((low - margin) / step) * step;
  high = Math.ceil((high + margin) / step) * step;
  return { low, high, center: (low + high) / 2, span: high - low, data, margin };
}

// Refit only when the data come within half a margin of an edge or the
// current range is much wider than the fit (hysteresis: the heatmap is not
// repainted on every trade).
export function needsRefit(current, fitted) {
  if (!fitted) return false;
  if (!current || !Number.isFinite(current.low) || !Number.isFinite(current.high)) return true;
  const inner = fitted.margin / 2;
  return fitted.data.low < current.low + inner || fitted.data.high > current.high - inner
    || current.high - current.low > fitted.span * 1.5;
}
