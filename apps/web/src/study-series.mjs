// UI-IND: turns a browser study into what the chart draws — price-pane lines
// (overlays), a sub-panel, or SMC shapes. Points are bound to the close time
// of the candle they were computed on. Display only; never a signal.
import { studySettings } from "./indicator-catalog.mjs";
import { currentLevels } from "./chart-series.mjs";
import {
  adx, anchoredVwap, anchoredVwapFrom, sessionVwap, donchian, ema, fairValueGaps, ichimoku, keltner, marketStructure, obv, pivotPoints,
  lastSwingLeg, majorSwingLeg, MAJOR_SWING_ATR, previousHighLow, relativeVolume, sma, sourceValues, stochRsi, supertrend, swingLiquidity, vwma, wma, wyckoffEvents,
} from "./indicator-studies.mjs";
import { fibLevels } from "./chart-drawings.mjs";

// Auto Fibonacci extensions (setting, off by default), beyond the swing start
// like the retracement ratios: price = end + (start − end) × ratio.
export const FIB_EXTENSIONS = Object.freeze([1.272, 1.618]);
const percent = (ratio) => `${(ratio * 100).toFixed(1)}%`;
const candleText = (candle) => `${candle.source.open_time.slice(0, 16).replace("T", " ")} UTC`;

const UP = "#4ade80";
const DOWN = "#f87171";

// Values as plain decimal strings (the renderer's exact-value format).
const text = (value) => Number(value.toPrecision(12)).toString();

export function seriesPoints(candles, values, segments = null) {
  return values.flatMap((value, index) => {
    const entry = value !== null && typeof value === "object" ? value : { value, segment: segments?.[index] };
    if (entry.value === null || entry.value === undefined || !Number.isFinite(entry.value)) return [];
    return [{ candleEnd: candles[index].source.close_time, value: text(entry.value), ...(entry.segment !== undefined ? { segment: entry.segment } : {}) }];
  });
}

const line = (id, className, label, color, points, split = false) => ({ id, className, label, color, points, split });

function paneOf(id, title, series, range, reference = []) {
  return { definition: { id, key: id, title, priceUnit: false, range, reference, series: series.map(({ className, label, color, kind }) => ({ className, label, color, kind })) }, series };
}

// Shapes use candle close times for their ends and prices for their levels.
const at = (candles, index) => candles[index].source.close_time;

export function browserStudy(id, candles, saved = {}, timeframeSeconds = 0) {
  const settings = studySettings(id, saved);
  const points = (values) => seriesPoints(candles, values);
  const empty = { overlays: [], pane: null, shapes: [] };
  if (candles.length < 2) return empty;
  if (id === "ma-custom") {
    const values = sourceValues(candles, settings.source);
    const result = settings.type === "EMA" ? ema(values, settings.period) : sma(values, settings.period);
    return { ...empty, overlays: [line(id, "ma-custom-line", `${settings.type} ${settings.period}`, settings.color, points(result))] };
  }
  if (id === "wma") {
    const values = sourceValues(candles, settings.source);
    const result = settings.type === "VWMA"
      ? vwma(values, candles.map(({ values: candle }) => candle.volume.numeric), settings.period)
      : wma(values, settings.period);
    return { ...empty, overlays: [line(id, "wma-line", `${settings.type} ${settings.period}`, settings.color, points(result))] };
  }
  if (id === "donchian") {
    const result = donchian(candles, settings.period);
    return { ...empty, overlays: [
      line(id, "donchian-upper", `DC${settings.period} upper`, settings.color, points(result.upper)),
      line(id, "donchian-middle", "DC mid", "#94a3b8", points(result.middle)),
      line(id, "donchian-lower", "DC lower", settings.color, points(result.lower)),
    ] };
  }
  if (id === "keltner") {
    const result = keltner(candles, { period: settings.period, multiplier: Number(settings.multiplier) });
    return { ...empty, overlays: [
      line(id, "keltner-upper", `KC${settings.period} upper`, settings.color, points(result.upper)),
      line(id, "keltner-middle", "KC mid", "#94a3b8", points(result.middle)),
      line(id, "keltner-lower", "KC lower", settings.color, points(result.lower)),
    ] };
  }
  if (id === "supertrend") {
    const result = supertrend(candles, { period: settings.period, multiplier: Number(settings.multiplier) });
    let run = 0;
    const segments = result.up.map((value, index) => {
      if (index > 0 && (value === null) !== (result.up[index - 1] === null)) run += 1;
      return run;
    });
    return { ...empty, overlays: [
      line(id, "supertrend-up", "ST up", UP, seriesPoints(candles, result.up, segments), true),
      line(id, "supertrend-down", "ST down", DOWN, seriesPoints(candles, result.down, segments), true),
    ] };
  }
  if (id === "ichimoku") {
    const result = ichimoku(candles);
    return { ...empty, overlays: [
      line(id, "ichimoku-tenkan", "Tenkan", "#38bdf8", points(result.tenkan)),
      line(id, "ichimoku-kijun", "Kijun", "#f87171", points(result.kijun)),
      line(id, "ichimoku-span-a", "Span A", UP, points(result.spanA)),
      line(id, "ichimoku-span-b", "Span B", "#fb923c", points(result.spanB)),
      line(id, "ichimoku-lagging", "Lagging", "#c084fc", points(result.lagging)),
    ] };
  }
  if (id === "vwap") {
    const values = sessionVwap(candles, timeframeSeconds, settings.session);
    const label = `VWAP (UTC ${settings.session === "week" || (settings.session === "auto" && timeframeSeconds >= 86400) ? "week" : "day"})`;
    return { ...empty, overlays: [line(id, "spot-vwap-line", label, settings.color, seriesPoints(candles, values), true)] };
  }
  if (id === "anchored-vwap") {
    const values = settings.start ? anchoredVwapFrom(candles, Date.parse(`${settings.start}Z`)) : anchoredVwap(candles, settings.barsBack);
    const label = settings.start ? `AVWAP from ${settings.start.replace("T", " ")} UTC` : `AVWAP ${settings.barsBack} back`;
    return { ...empty, overlays: [line(id, "anchored-vwap-line", label, settings.color, points(values))] };
  }
  if (id === "prev-hl") {
    // #598 "598-levels": the current PDH/PDL/PWH/PWL as four labelled lines;
    // the optional History draws past levels as connected stepped lines.
    const day = previousHighLow(candles, timeframeSeconds, "day");
    const week = previousHighLow(candles, timeframeSeconds, "week");
    const levels = currentLevels({ dayHigh: day.high, dayLow: day.low, weekHigh: week.high, weekLow: week.low });
    if (settings.history !== "on") return { ...empty, levels };
    const stepped = (className, label, color, values) => ({ ...line(id, className, label, color, seriesPoints(candles, values.map((item) => item?.value ?? null))), step: true, width: 1 });
    return { ...empty, levels, overlays: [
      stepped("prev-day-high", "PDH history", UP, day.high), stepped("prev-day-low", "PDL history", DOWN, day.low),
      stepped("prev-week-high", "PWH history", "#86efac", week.high), stepped("prev-week-low", "PWL history", "#fca5a5", week.low),
    ] };
  }
  if (id === "pivots") {
    const result = pivotPoints(candles, timeframeSeconds);
    return { ...empty, overlays: [
      ["p", "P", "#e2e8f0"], ["r1", "R1", DOWN], ["r2", "R2", DOWN], ["s1", "S1", UP], ["s2", "S2", UP],
    ].map(([key, label, color]) => line(id, `pivot-${key}`, label, color, seriesPoints(candles, result[key]), true)) };
  }
  if (id === "smc-fvg") {
    return { ...empty, shapes: fairValueGaps(candles).slice(-40).map((gap) => ({
      kind: "box", from: at(candles, gap.from), to: at(candles, gap.to), top: gap.top, bottom: gap.bottom,
      className: `smc-fvg smc-${gap.direction}`, label: gap.direction === "up" ? "FVG ↑" : "FVG ↓",
    })) };
  }
  if (id === "smc-structure") {
    return { ...empty, shapes: marketStructure(candles, settings.width).slice(-30).map((event) => ({
      kind: "segment", from: at(candles, event.from), to: at(candles, event.to), price: event.price,
      className: `smc-structure smc-${event.direction}`, label: event.kind,
    })) };
  }
  if (id === "smc-liquidity") {
    return { ...empty, shapes: swingLiquidity(candles, settings.width).slice(-16).map((level) => ({
      kind: "segment", from: at(candles, level.index), to: at(candles, level.to), price: level.price,
      className: `smc-liquidity smc-${level.type === "high" ? "up" : "down"}${level.swept ? " smc-swept" : ""}`,
      label: level.swept ? "swept" : level.type === "high" ? "BSL" : "SSL",
    })) };
  }
  if (id === "auto-fib") {
    // #516: levels of the latest confirmed swing; 0% at the swing end, 100% at its start.
    const major = settings.swing === "Major";
    const leg = major ? majorSwingLeg(candles, settings.width) : lastSwingLeg(candles, settings.width);
    if (!leg) return { ...empty, legend: () => (major ? `no major swing (≥ ${MAJOR_SWING_ATR} × ATR 14) on screen yet` : "no confirmed swing yet") };
    const from = at(candles, leg.start.index);
    const to = at(candles, candles.length - 1);
    const levels = [...fibLevels(leg.start.price, leg.end.price),
      ...(settings.extensions === "on" ? FIB_EXTENSIONS.map((ratio) => ({ ratio, price: leg.end.price + (leg.start.price - leg.end.price) * ratio })) : [])];
    const zone = (ratio) => leg.end.price + (leg.start.price - leg.end.price) * ratio;
    return { ...empty, legend: (format) => `${major ? "major swing" : "last swing"} ${format(leg.start.price)} → ${format(leg.end.price)}`, shapes: [
      ...levels.map(({ ratio, price }) => ({ kind: "level", from, to, price, className: `auto-fib-level${ratio > 1 ? " auto-fib-extension" : ""}`, label: percent(ratio) })),
      ...(settings.zone === "on" ? [{ kind: "box", from: at(candles, leg.end.index), to, top: Math.max(zone(0.618), zone(0.65)), bottom: Math.min(zone(0.618), zone(0.65)),
        className: "auto-fib-zone", label: "61.8–65% zone", labelEnd: true }] : []),
    ] };
  }
  if (id === "wyckoff") {
    // #516: hints only (rules in indicator-studies.mjs); never a signal or a decision input.
    const found = wyckoffEvents(candles, { sensitivity: settings.sensitivity, width: 2 });
    if (!found) return { ...empty, legend: () => "no trading range found · hints" };
    const { range } = found;
    return { ...empty, legend: () => `possible ${found.side} · hints, not validated`, shapes: [
      { kind: "box", from: at(candles, range.from), to: at(candles, range.to), top: range.top, bottom: range.bottom,
        className: "wyckoff-range", label: `Trading range (possible ${found.side})`, labelTop: true },
      ...found.events.map((event) => ({ kind: "tag", from: at(candles, event.index), to: at(candles, event.index), price: event.price, at: event.at,
        className: `wyckoff-tag wyckoff-${event.code.toLowerCase()}`, label: event.code,
        title: `${event.code} — ${event.rule}\nCandle: ${candleText(candles[event.index])}\nHint — not validated.` })),
      ...(settings.phases === "on" ? found.phases.map(({ phase, index }) => ({ kind: "phase", from: at(candles, index), to: at(candles, index), className: "wyckoff-phase", label: `phase ${phase}` })) : []),
    ] };
  }
  if (id === "stoch-rsi") {
    const result = stochRsi(sourceValues(candles), { rsiPeriod: settings.period, stochPeriod: settings.period });
    return { ...empty, pane: paneOf(id, `Stoch RSI ${settings.period}`, [
      { ...line(id, "stoch-rsi-k", "%K", "#38bdf8", points(result.k)) },
      { ...line(id, "stoch-rsi-d", "%D", "#f59e0b", points(result.d)) },
    ], { type: "fixed", min: 0, max: 100 }, [20, 80]) };
  }
  if (id === "adx") {
    const result = adx(candles, settings.period);
    return { ...empty, pane: paneOf(id, `ADX / DMI ${settings.period}`, [
      line(id, "adx-line", "ADX", "#e2e8f0", points(result.adx)),
      line(id, "adx-plus", "+DI", UP, points(result.plus)),
      line(id, "adx-minus", "−DI", DOWN, points(result.minus)),
    ], { type: "fixed", min: 0, max: 100 }, [25]) };
  }
  if (id === "obv") {
    return { ...empty, pane: paneOf(id, "OBV", [line(id, "obv-line", "OBV", settings.color, points(obv(candles)))], { type: "auto", include: [0] }) };
  }
  if (id === "rvol") {
    return { ...empty, pane: paneOf(id, `Relative volume ${settings.period}`, [
      { ...line(id, "rvol", "RVOL", "#facc15", points(relativeVolume(candles, settings.period))), kind: "bars" },
    ], { type: "auto", floor: 0, include: [0, 1] }, [1]) };
  }
  return empty;
}
