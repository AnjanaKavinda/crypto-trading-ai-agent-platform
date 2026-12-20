// #516 owner-answer:default-zoom-candle-selector: how many of the most recent
// candles the Single chart shows when it opens, switches coin or timeframe, or
// on "Show on chart" (display only: never the downloaded history or what the
// indicators are calculated from). Remembered in this browser; default 100.
export const SHOW_KEY = "spot-research.chart-show.v1";
export const SHOW_OPTIONS = Object.freeze(["50", "100", "200", "All"]);
export const DEFAULT_SHOW = "100";

export function loadShow(storage) {
  try {
    const value = storage?.getItem(SHOW_KEY);
    return SHOW_OPTIONS.includes(value) ? value : DEFAULT_SHOW;
  } catch {
    return DEFAULT_SHOW;
  }
}

export function saveShow(storage, value) {
  if (!SHOW_OPTIONS.includes(value)) return;
  try { storage?.setItem(SHOW_KEY, value); } catch { /* storage blocked: this session keeps it */ }
}

// The number of candles to show, or null for all of them.
export const showBars = (value) => (value === "All" ? null : Number(SHOW_OPTIONS.includes(value) ? value : DEFAULT_SHOW));

// "Show on chart": the most recent `bars` candles, widened on the left so the
// signal's candle (and a few before it) stays in view. Times in seconds.
export function focusWindow({ signalOpen, firstOpen, lastOpen, step, bars }) {
  if (![signalOpen, firstOpen, lastOpen, step].every(Number.isFinite) || step <= 0) return null;
  const recent = bars === null ? firstOpen : lastOpen - (bars - 1) * step;
  return { from: Math.max(firstOpen, Math.min(recent, signalOpen - 5 * step)), to: lastOpen };
}
