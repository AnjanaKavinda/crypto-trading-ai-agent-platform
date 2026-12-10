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
