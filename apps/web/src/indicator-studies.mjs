// UI-IND browser studies: pure, deterministic functions over the validated
// candles on screen. They are display aids for reading a chart, never
// evidence and never a signal; nothing here is sent anywhere. A value that
// cannot be computed from the candles on screen is null, never estimated.

// ---- Series helpers (arrays aligned with the candles; null = no value) ----

export function sourceValues(candles, source = "close") {
  return candles.map(({ values }) => {
    const open = values.open.numeric;
    const high = values.high.numeric;
    const low = values.low.numeric;
    const close = values.close.numeric;
    if (source === "open") return open;
    if (source === "high") return high;
    if (source === "low") return low;
    if (source === "hl2") return (high + low) / 2;
    if (source === "hlc3") return (high + low + close) / 3;
    if (source === "ohlc4") return (open + high + low + close) / 4;
    return close;
  });
}

const field = (candles, key) => candles.map(({ values }) => values[key].numeric);

// fn(window) over every full window of n non-null values.
function rolling(values, n, fn) {
  return values.map((_, index) => {
    if (index < n - 1) return null;
    const window = values.slice(index - n + 1, index + 1);
    return window.some((value) => value === null || !Number.isFinite(value)) ? null : fn(window);
  });
}

const mean = (window) => window.reduce((sum, value) => sum + value, 0) / window.length;

export function sma(values, n) {
  return rolling(values, n, mean);
}

// EMA seeded with the SMA of the first n values, then 2/(n+1) smoothing.
export function ema(values, n) {
  const out = values.map(() => null);
  const k = 2 / (n + 1);
  let previous = null;
  let run = 0;
  for (let index = 0; index < values.length; index += 1) {
    const value = values[index];
    if (value === null || !Number.isFinite(value)) {
      if (previous !== null) break;
      run = 0;
      continue;
    }
    if (previous === null) {
      run += 1;
      if (run === n) {
        previous = mean(values.slice(index - n + 1, index + 1));
        out[index] = previous;
      }
      continue;
    }
    previous = (value - previous) * k + previous;
    out[index] = previous;
  }
  return out;
}

export function wma(values, n) {
  const weight = (n * (n + 1)) / 2;
  return rolling(values, n, (window) => window.reduce((sum, value, index) => sum + value * (index + 1), 0) / weight);
}

export function vwma(values, volumes, n) {
  return values.map((_, index) => {
    if (index < n - 1) return null;
    let priced = 0;
    let volume = 0;
    for (let offset = index - n + 1; offset <= index; offset += 1) {
      priced += values[offset] * volumes[offset];
      volume += volumes[offset];
    }
    return volume > 0 ? priced / volume : null;
  });
}

// Wilder's smoothing seeded with the mean of the first n defined values.
function wilder(values, n) {
  const out = values.map(() => null);
  let previous = null;
  const seed = [];
  for (let index = 0; index < values.length; index += 1) {
    const value = values[index];
    if (value === null) continue;
    if (previous === null) {
      seed.push(value);
      if (seed.length === n) {
        previous = mean(seed);
        out[index] = previous;
      }
      continue;
    }
    previous = (previous * (n - 1) + value) / n;
    out[index] = previous;
  }
  return out;
}

export function rsi(values, n = 14) {
  const gains = values.map((value, index) => index === 0 ? null : Math.max(0, value - values[index - 1]));
  const losses = values.map((value, index) => index === 0 ? null : Math.max(0, values[index - 1] - value));
  const gain = wilder(gains, n);
  const loss = wilder(losses, n);
  return gain.map((average, index) => {
    if (average === null || loss[index] === null) return null;
    if (loss[index] === 0) return average === 0 ? null : 100;
    return 100 - 100 / (1 + average / loss[index]);
  });
}

// #660 C6: true range starts at the second candle (it needs the previous
// close), as the backend ATR 14 does; the first candle has none (null), so
// every ATR on screen (ATR pane, Keltner, Supertrend) uses one convention.
export function trueRange(candles) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  const close = field(candles, "close");
  return high.map((value, index) => index === 0
    ? null
    : Math.max(value - low[index], Math.abs(value - close[index - 1]), Math.abs(low[index] - close[index - 1])));
}

export function atr(candles, n = 14) {
  return wilder(trueRange(candles), n);
}

// Stochastic RSI: RSI(n), its position in the last m RSI values (0–100),
// %K = SMA(k) of that, %D = SMA(d) of %K. A flat RSI window has no value.
export function stochRsi(values, { rsiPeriod = 14, stochPeriod = 14, k = 3, d = 3 } = {}) {
  const base = rsi(values, rsiPeriod);
  const raw = rolling(base, stochPeriod, (window) => {
    const low = Math.min(...window);
    const high = Math.max(...window);
    return high === low ? null : ((window.at(-1) - low) / (high - low)) * 100;
  });
  const kLine = sma(raw, k);
  return { k: kLine, d: sma(kLine, d) };
}

// ADX / DMI (Wilder): +DI, −DI and ADX on a 0–100 scale.
export function adx(candles, n = 14) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  const tr = trueRange(candles).map((value, index) => index === 0 ? null : value);
  const plusDm = high.map((value, index) => {
    if (index === 0) return null;
    const up = value - high[index - 1];
    const down = low[index - 1] - low[index];
    return up > down && up > 0 ? up : 0;
  });
  const minusDm = high.map((value, index) => {
    if (index === 0) return null;
    const up = value - high[index - 1];
    const down = low[index - 1] - low[index];
    return down > up && down > 0 ? down : 0;
  });
  const sTr = wilder(tr, n);
  const sPlus = wilder(plusDm, n);
  const sMinus = wilder(minusDm, n);
  const plus = sTr.map((value, index) => value ? (100 * sPlus[index]) / value : null);
  const minus = sTr.map((value, index) => value ? (100 * sMinus[index]) / value : null);
  const dx = plus.map((value, index) => {
    if (value === null || minus[index] === null) return null;
    const sum = value + minus[index];
    return sum === 0 ? 0 : (100 * Math.abs(value - minus[index])) / sum;
  });
  return { plus, minus, adx: wilder(dx, n) };
}

export function donchian(candles, n = 20) {
  const upper = rolling(field(candles, "high"), n, (window) => Math.max(...window));
  const lower = rolling(field(candles, "low"), n, (window) => Math.min(...window));
  return { upper, lower, middle: upper.map((value, index) => value === null ? null : (value + lower[index]) / 2) };
}

export function keltner(candles, { period = 20, multiplier = 2, atrPeriod = 10 } = {}) {
  const middle = ema(field(candles, "close"), period);
  const range = atr(candles, atrPeriod);
  const band = (sign) => middle.map((value, index) => value === null || range[index] === null ? null : value + sign * multiplier * range[index]);
  return { upper: band(1), middle, lower: band(-1) };
}

export function bollinger(values, { period = 20, multiplier = 2 } = {}) {
  const middle = sma(values, period);
  const deviation = rolling(values, period, (window) => {
    const average = mean(window);
    return Math.sqrt(mean(window.map((value) => (value - average) ** 2)));
  });
  const band = (sign) => middle.map((value, index) => value === null ? null : value + sign * multiplier * deviation[index]);
  return { upper: band(1), middle, lower: band(-1) };
}

// Supertrend: ATR bands around hl2 that only tighten; the line is the lower
// band in an up-trend and the upper band in a down-trend.
export function supertrend(candles, { period = 10, multiplier = 3 } = {}) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  const close = field(candles, "close");
  const range = atr(candles, period);
  const up = candles.map(() => null);
  const down = candles.map(() => null);
  let upper = null;
  let lower = null;
  let trend = 0;
  for (let index = 0; index < candles.length; index += 1) {
    if (range[index] === null) continue;
    const middle = (high[index] + low[index]) / 2;
    const basicUpper = middle + multiplier * range[index];
    const basicLower = middle - multiplier * range[index];
    if (trend === 0) {
      upper = basicUpper;
      lower = basicLower;
      trend = close[index] >= middle ? 1 : -1;
    } else {
      upper = basicUpper < upper || close[index - 1] > upper ? basicUpper : upper;
      lower = basicLower > lower || close[index - 1] < lower ? basicLower : lower;
      if (trend === 1 && close[index] < lower) trend = -1;
      else if (trend === -1 && close[index] > upper) trend = 1;
    }
    if (trend === 1) up[index] = lower; else down[index] = upper;
  }
  return { up, down };
}

// Ichimoku 9/26/52. Spans are shifted forward and the lagging line back by
// the displacement; points that would fall beyond the last candle are not drawn.
export function ichimoku(candles, { conversion = 9, base = 26, spanB = 52, displacement = 26 } = {}) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  const close = field(candles, "close");
  const midpoint = (n) => high.map((_, index) => {
    if (index < n - 1) return null;
    return (Math.max(...high.slice(index - n + 1, index + 1)) + Math.min(...low.slice(index - n + 1, index + 1))) / 2;
  });
  const tenkan = midpoint(conversion);
  const kijun = midpoint(base);
  const longMid = midpoint(spanB);
  const shift = (values, by) => values.map((_, index) => {
    const from = index - by;
    return from >= 0 && from < values.length ? values[from] : null;
  });
  const spanA = shift(tenkan.map((value, index) => value === null || kijun[index] === null ? null : (value + kijun[index]) / 2), displacement);
  return { tenkan, kijun, spanA, spanB: shift(longMid, displacement), lagging: shift(close, -displacement) };
}

// OBV from the first candle on screen (starts at 0).
export function obv(candles) {
  const close = field(candles, "close");
  const volume = field(candles, "volume");
  let total = 0;
  return close.map((value, index) => {
    if (index > 0) total += value > close[index - 1] ? volume[index] : value < close[index - 1] ? -volume[index] : 0;
    return total;
  });
}

// Relative volume: this candle's volume / the mean of the previous n.
export function relativeVolume(candles, n = 20) {
  const volume = field(candles, "volume");
  return volume.map((value, index) => {
    if (index < n) return null;
    const average = mean(volume.slice(index - n, index));
    return average > 0 ? value / average : null;
  });
}

// VWAP of the typical price anchored `barsBack` candles before the last one.
export function anchoredVwap(candles, barsBack = 100) {
  const anchor = Math.max(0, candles.length - barsBack);
  let priced = 0;
  let volume = 0;
  return candles.map(({ values }, index) => {
    if (index < anchor) return null;
    const typical = (values.high.numeric + values.low.numeric + values.close.numeric) / 3;
    priced += typical * values.volume.numeric;
    volume += values.volume.numeric;
    return volume > 0 ? priced / volume : null;
  });
}

// ---- Calendar periods (UTC) ----

const DAY = 86_400;
const WEEK = 7 * DAY;
const MONDAY_OFFSET = 4 * DAY; // 1970-01-05 was a Monday.
export function periodStart(openSeconds, period) {
  return period === "week"
    ? Math.floor((openSeconds - MONDAY_OFFSET) / WEEK) * WEEK + MONDAY_OFFSET
    : Math.floor(openSeconds / DAY) * DAY;
}

// Complete UTC days/weeks on screen. A period counts only when all its
// candles are present, so a partly loaded first day is never used.
export function completePeriods(candles, timeframeSeconds, period) {
  const length = period === "week" ? WEEK : DAY;
  if (!(timeframeSeconds > 0) || timeframeSeconds > length) return [];
  const expected = length / timeframeSeconds;
  const groups = new Map();
  candles.forEach(({ source, values }, index) => {
    const start = periodStart(Date.parse(source.open_time) / 1000, period);
    const group = groups.get(start) ?? { start, first: index, last: index, count: 0, high: -Infinity, low: Infinity, close: null };
    group.last = index;
    group.count += 1;
    group.high = Math.max(group.high, values.high.numeric);
    group.low = Math.min(group.low, values.low.numeric);
    group.close = values.close.numeric;
    groups.set(start, group);
  });
  return [...groups.values()].map((group) => ({ ...group, complete: group.count === expected, length }));
}

// For each candle: the previous complete period's value, or null.
function fromPreviousPeriod(candles, timeframeSeconds, period, pick) {
  const out = candles.map(() => null);
  const periods = completePeriods(candles, timeframeSeconds, period);
  const byStart = new Map(periods.map((item) => [item.start, item]));
  for (const current of periods) {
    const previous = byStart.get(current.start - current.length);
    if (!previous?.complete) continue;
    for (let index = current.first; index <= current.last; index += 1) out[index] = { value: pick(previous), segment: current.start };
  }
  return out;
}

export function previousHighLow(candles, timeframeSeconds, period = "day") {
  return {
    high: fromPreviousPeriod(candles, timeframeSeconds, period, (item) => item.high),
    low: fromPreviousPeriod(candles, timeframeSeconds, period, (item) => item.low),
  };
}

// Classic floor pivots from the previous complete UTC day.
export function pivotPoints(candles, timeframeSeconds) {
  const level = (formula) => fromPreviousPeriod(candles, timeframeSeconds, "day", (day) => {
    const pivot = (day.high + day.low + day.close) / 3;
    return formula(pivot, day);
  });
  return {
    p: level((pivot) => pivot),
    r1: level((pivot, day) => 2 * pivot - day.low),
    s1: level((pivot, day) => 2 * pivot - day.high),
    r2: level((pivot, day) => pivot + (day.high - day.low)),
    s2: level((pivot, day) => pivot - (day.high - day.low)),
  };
}

// ---- Smart Money Concepts (deterministic visual aids, not evidence) ----

// Swing points: a high (low) strictly above (below) the `width` candles on
// each side. A swing is only known `width` candles after it.
export function swingPoints(candles, width = 2) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  const swings = [];
  for (let index = width; index < candles.length - width; index += 1) {
    const around = (values, compare) => [...Array(width).keys()].every((offset) =>
      compare(values[index], values[index - offset - 1]) && compare(values[index], values[index + offset + 1]));
    if (around(high, (a, b) => a > b)) swings.push({ type: "high", index, price: high[index], confirmed: index + width });
    if (around(low, (a, b) => a < b)) swings.push({ type: "low", index, price: low[index], confirmed: index + width });
  }
  return swings;
}

// Break of structure: a close beyond the last confirmed swing. The first break
// against the current direction is a CHoCH, a break with it a BOS.
export function marketStructure(candles, width = 2) {
  const close = field(candles, "close");
  const swings = swingPoints(candles, width);
  const events = [];
  let trend = 0;
  let lastHigh = null;
  let lastLow = null;
  let next = 0;
  for (let index = 0; index < candles.length; index += 1) {
    while (next < swings.length && swings[next].confirmed <= index) {
      if (swings[next].type === "high") lastHigh = { ...swings[next] }; else lastLow = { ...swings[next] };
      next += 1;
    }
    if (lastHigh && !lastHigh.broken && close[index] > lastHigh.price) {
      events.push({ kind: trend === -1 ? "CHoCH" : "BOS", direction: "up", from: lastHigh.index, to: index, price: lastHigh.price });
      lastHigh.broken = true;
      trend = 1;
    }
    if (lastLow && !lastLow.broken && close[index] < lastLow.price) {
      events.push({ kind: trend === 1 ? "CHoCH" : "BOS", direction: "down", from: lastLow.index, to: index, price: lastLow.price });
      lastLow.broken = true;
      trend = -1;
    }
  }
  return events;
}

// Fair value gaps: candle i's low above candle i-2's high (bullish) or its
// high below candle i-2's low (bearish). A gap ends when price trades back
// through it, or at the last candle.
export function fairValueGaps(candles) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  const gaps = [];
  for (let index = 2; index < candles.length; index += 1) {
    const bullish = low[index] > high[index - 2];
    const bearish = high[index] < low[index - 2];
    if (!bullish && !bearish) continue;
    const top = bullish ? low[index] : low[index - 2];
    const bottom = bullish ? high[index - 2] : high[index];
    let end = candles.length - 1;
    let filled = false;
    for (let later = index + 1; later < candles.length; later += 1) {
      if (bullish ? low[later] <= bottom : high[later] >= top) {
        end = later;
        filled = true;
        break;
      }
    }
    gaps.push({ direction: bullish ? "up" : "down", from: index - 2, to: end, top, bottom, filled });
  }
  return gaps;
}

// Swing liquidity: each swing level until price trades through it (a sweep).
export function swingLiquidity(candles, width = 2) {
  const high = field(candles, "high");
  const low = field(candles, "low");
  return swingPoints(candles, width).map((swing) => {
    let end = candles.length - 1;
    let swept = false;
    for (let later = swing.confirmed; later < candles.length; later += 1) {
      if (swing.type === "high" ? high[later] > swing.price : low[later] < swing.price) {
        end = later;
        swept = true;
        break;
      }
    }
    return { ...swing, to: end, swept };
  });
}

// Session VWAP: the typical-price VWAP restarts at each UTC session (day, or
// week on daily candles). A session only counts from its first candle, so a
// partly loaded first session has no value; it is never cumulative over the
// whole window.
export function sessionVwap(candles, timeframeSeconds, session = "auto") {
  const period = session === "week" || (session === "auto" && timeframeSeconds >= DAY) ? "week" : "day";
  const length = period === "week" ? WEEK : DAY;
  let current = null;
  let priced = 0;
  let volume = 0;
  let complete = false;
  return candles.map(({ source, values }) => {
    const open = Date.parse(source.open_time) / 1000;
    const start = periodStart(open, period);
    if (start !== current) {
      current = start;
      priced = 0;
      volume = 0;
      complete = open === start && timeframeSeconds <= length;
    }
    if (!complete) return null;
    priced += ((values.high.numeric + values.low.numeric + values.close.numeric) / 3) * values.volume.numeric;
    volume += values.volume.numeric;
    return volume > 0 ? { value: priced / volume, segment: start } : null;
  });
}

// Anchored VWAP from a chosen UTC start (the first candle opening at or after it).
export function anchoredVwapFrom(candles, startMs) {
  const anchor = candles.findIndex(({ source }) => Date.parse(source.open_time) >= startMs);
  if (anchor < 0) return candles.map(() => null);
  return anchoredVwap(candles, candles.length - anchor);
}
