// #614 Bookmap v2 data (B1) and the DOM side ladder geometry (B3). Pure and
// typed-array based: 250 ms book columns and trades for 60 minutes since
// connect, price grouping scaled to price, and the power percentages. Live
// view only — never stored, never sent, never used by signals.

export const COLUMN_MS = 250;
export const BOOKMAP_KEEP_MS = 60 * 60_000;
export const COLUMN_CAPACITY = BOOKMAP_KEEP_MS / COLUMN_MS; // 14 400 columns
// #663 K7: 800 fine rows per column (±400 base steps around that moment's mid):
// 14 400 × 800 × 4 bytes ≈ 46 MB of Float32, bounded for the 60-minute buffer.
export const COLUMN_ROWS = 800;
export const TRADE_CAPACITY = 300_000;
export const GROUPINGS = Object.freeze([1, 5, 10]);

const round = (value) => Number(value.toPrecision(12));

// The nearest 1, 2 or 5 × 10^k.
export function niceStep(value) {
  if (!(value > 0)) return 1;
  const base = 10 ** Math.floor(Math.log10(value));
  const fraction = value / base;
  return round((fraction < 1.5 ? 1 : fraction < 3.5 ? 2 : fraction < 7.5 ? 5 : 10) * base);
}

// Default price grouping, scaled to price: about 1/10 000 of it (BTC ≈ $5,
// ETH ≈ $0.2–0.5), times the 1× / 5× / 10× control.
export function defaultPriceStep(mid) {
  return niceStep(mid * 1e-4);
}
// #663 K7: the heatmap's base row: about 1/50 000 of price (BTC ≈ 1 USDT,
// ETH ≈ 0.05), so a row is about 2–5 px at the default Auto range instead of
// a 20–40 px block; 1× / 5× / 10× group N base rows.
export function bookBaseStep(mid) {
  return niceStep(mid * 2e-5);
}
export function groupStep(baseStep, multiple = 1) {
  return round(baseStep * (GROUPINGS.includes(multiple) ? multiple : 1));
}
// #667 M1: at the Auto range a 1 USDT row was about 1.3 px (not the 2–5 px
// #663 K7 assumed), so the heat was mostly the darkest step. "Auto" grouping
// (the default) groups whole base rows so that a row is AUTO_ROW_PX px or
// more (2–4 px) at the current price range; 1× / 5× / 10× stay manual.
export const AUTO_ROW_PX = 2;
export function autoGroupMultiple(baseStep, span, heightPx) {
  if (!(baseStep > 0) || !(span > 0) || !(heightPx > 0)) return 1;
  const basePx = (baseStep * heightPx) / span;
  return Math.max(1, Math.ceil(AUTO_ROW_PX / basePx - 1e-9));
}
// #667 M1: the colour reference is about the 95th percentile of the non-zero
// visible cells (not the newest column's single largest group, a wall that
// left every other row dark), smoothed so one wall does not flash the map.
export const HEAT_REFERENCE_PERCENTILE = 0.95;
export function heatReference(values) {
  const sorted = [...values].filter((value) => value > 0).sort((a, b) => a - b);
  if (!sorted.length) return null;
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * HEAT_REFERENCE_PERCENTILE))];
}
export function nextHeatReference(previous, sample) {
  if (!(sample > 0)) return previous ?? null;
  return previous > 0 ? previous * 0.7 + sample * 0.3 : sample;
}

// 250 ms book columns in a ring: each column holds the resting size (bids and
// asks) per base price step within COLUMN_ROWS rows around that moment's mid.
export function createColumnBuffer({ capacity = COLUMN_CAPACITY, rows = COLUMN_ROWS } = {}) {
  const buffer = {
    capacity, rows, step: null, count: 0, head: 0,
    times: new Float64Array(capacity),
    base: new Float64Array(capacity),
    sizes: new Float32Array(capacity * rows),
    bidTop: new Float64Array(capacity),
    askTop: new Float64Array(capacity),
    // Columns are slotted to 250 ms; a later update in the same slot replaces it.
    push(timeMs, bids, asks) {
      let bestBid = -Infinity;
      let bestAsk = Infinity;
      for (const [price] of bids) if (price > bestBid) bestBid = price;
      for (const [price] of asks) if (price < bestAsk) bestAsk = price;
      const mid = Number.isFinite(bestBid) && Number.isFinite(bestAsk) ? (bestBid + bestAsk) / 2 : Number.isFinite(bestBid) ? bestBid : bestAsk;
      if (!Number.isFinite(mid)) return false;
      buffer.step ??= bookBaseStep(mid);
      const slot = Math.floor(timeMs / COLUMN_MS) * COLUMN_MS;
      let index;
      if (buffer.count && buffer.times[(buffer.head - 1 + capacity) % capacity] === slot) {
        index = (buffer.head - 1 + capacity) % capacity;
      } else {
        index = buffer.head;
        buffer.head = (buffer.head + 1) % capacity;
        buffer.count = Math.min(capacity, buffer.count + 1);
      }
      const base = Math.floor(mid / buffer.step) - rows / 2;
      buffer.times[index] = slot;
      buffer.base[index] = base;
      buffer.bidTop[index] = bestBid;
      buffer.askTop[index] = bestAsk;
      const row = buffer.sizes.subarray(index * rows, (index + 1) * rows);
      row.fill(0);
      for (const levels of [bids, asks]) {
        for (const [price, quantity] of levels) {
          const r = Math.floor(price / buffer.step + 1e-9) - base;
          if (r >= 0 && r < rows && quantity > 0) row[r] += quantity;
        }
      }
      return true;
    },
    // The i-th oldest column's ring index.
    at(i) {
      return (buffer.head - buffer.count + i + capacity) % capacity;
    },
    // The newest column at or before timeMs (ring index), or -1.
    find(timeMs) {
      let low = 0;
      let high = buffer.count - 1;
      let found = -1;
      while (low <= high) {
        const middle = (low + high) >> 1;
        if (buffer.times[buffer.at(middle)] <= timeMs) { found = middle; low = middle + 1; } else high = middle - 1;
      }
      return found < 0 ? -1 : buffer.at(found);
    },
    latest() {
      return buffer.count ? (buffer.head - 1 + capacity) % capacity : -1;
    },
    // Summed size per price group [groupLow + g·step, +step) for one column.
    groups(index, groupLow, groupCount, step, out = new Float32Array(groupCount)) {
      out.fill(0);
      const base = buffer.base[index];
      const row = buffer.sizes.subarray(index * rows, (index + 1) * rows);
      for (let r = 0; r < rows; r += 1) {
        const size = row[r];
        if (!size) continue;
        const g = Math.floor(((base + r) * buffer.step - groupLow) / step + 1e-9);
        if (g >= 0 && g < groupCount) out[g] += size;
      }
      return out;
    },
  };
  return buffer;
}

// Trades for the Bookmap line, bubbles, volume and Time & Sales (60 minutes).
export function createTradeBuffer(capacity = TRADE_CAPACITY) {
  const buffer = {
    capacity, count: 0, head: 0,
    // #663 K11: `times` is the local receive time (the book columns' clock, so
    // trades and book share one time base); `exchangeTimes` is Binance's trade
    // time T, shown in Time & Sales.
    times: new Float64Array(capacity),
    exchangeTimes: new Float64Array(capacity),
    prices: new Float64Array(capacity),
    quantities: new Float32Array(capacity),
    sides: new Uint8Array(capacity), // 1 buy aggressor, 0 sell
    push(time, price, quantity, side, exchangeTime = time) {
      const index = buffer.head;
      buffer.times[index] = time;
      buffer.exchangeTimes[index] = exchangeTime;
      buffer.prices[index] = price;
      buffer.quantities[index] = quantity;
      buffer.sides[index] = side === "buy" ? 1 : 0;
      buffer.head = (index + 1) % capacity;
      buffer.count = Math.min(capacity, buffer.count + 1);
      // Older than the kept hour (by the newest trade's clock): dropped.
      while (buffer.count > 1 && buffer.times[buffer.at(0)] < time - BOOKMAP_KEEP_MS) buffer.count -= 1;
    },
    at(i) {
      return (buffer.head - buffer.count + i + capacity) % capacity;
    },
    // Position (0…count) of the first trade at or after timeMs.
    from(timeMs) {
      let low = 0;
      let high = buffer.count;
      while (low < high) {
        const middle = (low + high) >> 1;
        if (buffer.times[buffer.at(middle)] < timeMs) low = middle + 1; else high = middle;
      }
      return low;
    },
  };
  return buffer;
}

// Two sides as whole percentages that always add up to 100 (null when empty).
export function powerPercent(bid, ask) {
  const total = bid + ask;
  if (!(total > 0)) return null;
  const bidPercent = Math.round((bid / total) * 100);
  return { bid: bidPercent, ask: 100 - bidPercent, total };
}

// Near-book power: resting bid vs ask size within ±N ticks of the mid.
export function nearBookPower(bids, asks, { mid, tick, ticks }) {
  const reach = tick * ticks;
  let bid = 0;
  let ask = 0;
  for (const [price, quantity] of bids) if (price >= mid - reach) bid += quantity;
  for (const [price, quantity] of asks) if (price <= mid + reach) ask += quantity;
  const percent = powerPercent(bid, ask);
  return { bid, ask, percent };
}

// Aggressive power: buy vs sell aggressor volume over the last N seconds.
export function aggressivePower(trades, { now, seconds }) {
  let buy = 0;
  let sell = 0;
  for (let i = trades.from(now - seconds * 1000); i < trades.count; i += 1) {
    const index = trades.at(i);
    if (trades.sides[index]) buy += trades.quantities[index]; else sell += trades.quantities[index];
  }
  return { buy, sell, percent: powerPercent(buy, sell) };
}

// DOM side ladder rows: levels grouped by the chart's price grouping, each a
// bar spanning exactly [y(low + step), y(low)] on the chart's price scale.
export function ladderRows({ bids, asks, step, priceToY, width, top = -Infinity, bottom = Infinity }) {
  const groups = new Map();
  for (const [side, levels] of [["bid", bids], ["ask", asks]]) {
    for (const [price, quantity] of levels) {
      const low = round(Math.floor(price / step + 1e-9) * step);
      const key = `${side}|${low}`;
      const group = groups.get(key) ?? { side, low, size: 0 };
      group.size += quantity;
      groups.set(key, group);
    }
  }
  const rows = [];
  for (const group of groups.values()) {
    const y1 = priceToY(group.low + step);
    const y2 = priceToY(group.low);
    if (y1 === null || y2 === null) continue;
    const y = Math.min(y1, y2);
    const height = Math.abs(y2 - y1);
    if (y + height < top || y > bottom) continue;
    rows.push({ ...group, y, height });
  }
  const largest = Math.max(1e-12, ...rows.map((row) => row.size));
  for (const row of rows) row.length = Math.max(1, (row.size / largest) * width);
  return rows.sort((a, b) => b.low - a.low);
}

export function shortSize(value) {
  const number = Math.abs(value);
  if (number >= 1e6) return `${(value / 1e6).toFixed(1)}M`;
  if (number >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
  if (number >= 10) return value.toFixed(0);
  if (number >= 1) return value.toFixed(1);
  return value.toFixed(3);
}

// The exchange tick size seen in the live book: the finest price step of
// its exact price strings (e.g. "48769.25" → 0.01). Near-book power counts
// ±N of these ticks, independent of the chart's price grouping (#628 review).
export function bookTick(book, sample = 200) {
  let decimals = 0;
  let seen = 0;
  for (const side of [book?.bids, book?.asks]) {
    for (const price of side?.keys?.() ?? []) {
      const text = String(price);
      const dot = text.indexOf(".");
      if (dot >= 0) decimals = Math.max(decimals, text.replace(/0+$/, "").length - dot - 1);
      if (++seen >= sample) break;
    }
  }
  return Number((10 ** -decimals).toFixed(decimals));
}
