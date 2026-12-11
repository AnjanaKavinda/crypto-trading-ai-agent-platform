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
