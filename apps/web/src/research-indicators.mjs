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
export function liveIndicatorExtension(candles, timeframeSeconds) {
  const ends = candles.map(({ source }) => source.close_time);
  const rv = realizedVolatility(candles.map(({ values }) => values.close.numeric), 20, timeframeSeconds);
  return {
    ...researchIndicators(candles),
    "realized-volatility-20": { value: rv.flatMap((value, index) => (value === null || !Number.isFinite(value) ? [] : [{ candleEnd: ends[index], value: String(value) }])) },
  };
}
