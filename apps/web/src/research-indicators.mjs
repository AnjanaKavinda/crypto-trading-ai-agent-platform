// #660 A2: on Futures research data the backend's chart indicators are not
// served, so the same ones are computed in the browser on the validated
// research candles (display only, labelled "on research data"), with the
// existing functions and conventions (checked equal to the backend on Spot:
// EMA seeded by the SMA, Wilder RSI and ATR from the second candle, Bollinger
// population sigma). The points have the backend's shape
// ({ candleEnd, value }), so the chart draws them as it draws Spot ones.
import { atr, bollinger, ema, rsi } from "./indicator-studies.mjs";

export const RESEARCH_INDICATOR_IDS = Object.freeze(["ema-20", "ema-50", "ema-500", "bollinger-bands-20", "rsi-14", "atr-14"]);
export const RESEARCH_LABEL_TEXT = "on research data";

// candles: [{ source: { close_time }, values: { high, low, close: { numeric } } }]
export function researchIndicators(candles) {
  const closes = candles.map(({ values }) => values.close.numeric);
  const ends = candles.map(({ source }) => source.close_time);
  const points = (series) => series.flatMap((value, index) => (value === null || !Number.isFinite(value) ? [] : [{ candleEnd: ends[index], value: String(value) }]));
  const bands = bollinger(closes, { period: 20, multiplier: 2 });
  return {
    "ema-20": { value: points(ema(closes, 20)) },
    "ema-50": { value: points(ema(closes, 50)) },
    "ema-500": { value: points(ema(closes, 500)) },
    "bollinger-bands-20": { upper: points(bands.upper), middle: points(bands.middle), lower: points(bands.lower) },
    "rsi-14": { value: points(rsi(closes, 14)) },
    "atr-14": { value: points(atr(candles, 14)) },
  };
}

// #667 M6 (owner-answer:M6-live-indicators, "Include live"): while the live
// view is on, the display indicators continue over the live candles (display
// only, labelled once "incl. live candles — display only"); evidence never
// uses them. The chart keeps the served points on validated / research
// candles and appends only the points after them from this (the same
// functions as above, on validated + live candles), plus realized volatility
// as the backend computes it (sample stdev of close log returns × √candles per
// 365-day year).
export const LIVE_INDICATOR_NOTE = "incl. live candles — display only";
export function realizedVolatility(closes, period, timeframeSeconds) {
  const out = new Array(closes.length).fill(null);
  const perYear = Math.max(1, Math.floor((365 * 86400) / timeframeSeconds));
  if (!(timeframeSeconds > 0)) return out;
  const returns = closes.slice(1).map((close, index) => Math.log(close) - Math.log(closes[index]));
  for (let end = period; end <= returns.length; end += 1) {
    const window = returns.slice(end - period, end);
    const mean = window.reduce((sum, value) => sum + value, 0) / period;
    const variance = window.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (period - 1);
    out[end] = Math.sqrt(variance) * Math.sqrt(perYear);
  }
  return out;
}
// #667 M6 review: MACD 12-26-9, Stochastic 14-3 and CCI 20 as the backend
// computes them (analysis/momentum.py), for the live points only.
// MACD: SMA-seeded fast and slow EMAs; the signal is an SMA-seeded EMA of the
// line from its first value; histogram = line − signal.
export function macdSeries(closes, { fast = 12, slow = 26, signal = 9 } = {}) {
  const a = ema(closes, fast);
  const b = ema(closes, slow);
  const line = closes.map((_, index) => (a[index] === null || b[index] === null ? null : a[index] - b[index]));
  const first = line.findIndex((value) => value !== null);
  const signalLine = new Array(closes.length).fill(null);
  if (first >= 0) ema(line.slice(first), signal).forEach((value, index) => { signalLine[first + index] = value; });
  const histogram = line.map((value, index) => (value === null || signalLine[index] === null ? null : value - signalLine[index]));
  return { line, signal: signalLine, histogram };
}
// Stochastic: raw %K over the last k candles (undefined on a zero range); %D
// the mean of the last d raw values, undefined if any of them is.
export function stochasticSeries(candles, { k = 14, d = 3 } = {}) {
  const raw = new Array(candles.length).fill(null);
  for (let end = k; end <= candles.length; end += 1) {
    const window = candles.slice(end - k, end);
    const highest = Math.max(...window.map(({ values }) => values.high.numeric));
    const lowest = Math.min(...window.map(({ values }) => values.low.numeric));
    if (highest !== lowest) raw[end - 1] = (100 * (candles[end - 1].values.close.numeric - lowest)) / (highest - lowest);
  }
  const mean = raw.map((_, index) => {
    if (index - d + 1 < k - 1) return null;
    const window = raw.slice(index - d + 1, index + 1);
    return window.some((value) => value === null) ? null : window.reduce((sum, value) => sum + value, 0) / d;
  });
  return { k: raw, d: mean };
}
// CCI: typical price against its mean over the period and the mean absolute
// deviation (× 0.015); undefined when the deviation is zero.
export function cciSeries(candles, period = 20) {
  const typical = candles.map(({ values }) => (values.high.numeric + values.low.numeric + values.close.numeric) / 3);
  const out = new Array(candles.length).fill(null);
  for (let end = period; end <= candles.length; end += 1) {
    const window = typical.slice(end - period, end);
    const mean = window.reduce((sum, value) => sum + value, 0) / period;
    const deviation = window.reduce((sum, value) => sum + Math.abs(value - mean), 0) / period;
    if (deviation !== 0) out[end - 1] = (typical[end - 1] - mean) / (0.015 * deviation);
  }
  return out;
}
export function liveIndicatorExtension(candles, timeframeSeconds) {
  const ends = candles.map(({ source }) => source.close_time);
  const points = (series) => series.flatMap((value, index) => (value === null || !Number.isFinite(value) ? [] : [{ candleEnd: ends[index], value: String(value) }]));
  const closes = candles.map(({ values }) => values.close.numeric);
  const macd = macdSeries(closes);
  const stochastic = stochasticSeries(candles);
  return {
    ...researchIndicators(candles),
    "realized-volatility-20": { value: points(realizedVolatility(closes, 20, timeframeSeconds)) },
    "macd-12-26-9": { line: points(macd.line), signal: points(macd.signal), histogram: points(macd.histogram) },
    "stochastic-14-3": { k: points(stochastic.k), d: points(stochastic.d) },
    "cci-20": { value: points(cciSeries(candles)) },
  };
}
// #667 M6 review: the legend note names only what it is true for. `live`:
// names of drawn indicators that received live points; `stale`: drawn ones
// that did not (they keep their "at … (last …)" note). Null: no note.
export function liveLegendNote({ live = [], stale = [] }) {
  if (!live.length) return null;
  return stale.length ? `${LIVE_INDICATOR_NOTE} (not ${stale.join(", ")}: last value)` : LIVE_INDICATOR_NOTE;
}
