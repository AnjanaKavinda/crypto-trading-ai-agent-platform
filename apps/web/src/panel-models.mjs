// Pure models for the 3-panel desk (no network or DOM). Display only.
//
// Footprint: bid × ask volume per price bucket for a candle, from the live
// trade stream since connect (bid = sell aggressor, ask = buy aggressor),
// with diagonal-free imbalance flags and the candle's delta.
//
// Liquidation map: a MODEL ESTIMATE, not observed liquidations. Each live
// candle's volume is assumed to open positions at its typical price, spread
// equally over 10×, 25×, 50× and 100× leverage; a long is liquidated near
// entry × (1 − 1/L + m), a short near entry × (1 + 1/L − m), m = 0.4%
// maintenance margin. A level stops counting once a later candle trades
// through it. Every assumption is printed on the panel.

export const MODEL_LEVERAGE = Object.freeze([10, 25, 50, 100]);
export const MODEL_MAINTENANCE = 0.004;
export const MODEL_LABEL = "MODEL ESTIMATE — assumes each candle's volume opened at 10/25/50/100× (0.4% maintenance); not observed liquidations";
export const IMBALANCE_RATIO = 3;

// A "nice" bucket size (1/2/2.5/5 × 10^n) giving about `rows` rows over a range.
export function bucketSize(range, rows = 24) {
  if (!(range > 0)) return 1;
  const raw = range / rows;
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((step) => step * power).find((step) => step >= raw * 0.999);
}

// cells: Map(price string → { bid, ask }) for one candle.
export function footprintRows(cells, step) {
  const rows = new Map();
  for (const [price, cell] of cells ?? []) {
    const value = Number(price);
    if (!Number.isFinite(value)) continue;
    const low = Math.floor(value / step + 1e-9) * step;
    const key = low.toFixed(10);
    const row = rows.get(key) ?? { low, high: low + step, bid: 0, ask: 0 };
    row.bid += cell.bid;
    row.ask += cell.ask;
    rows.set(key, row);
  }
  return [...rows.values()].sort((a, b) => b.low - a.low).map((row) => ({
    ...row,
    imbalance: row.ask >= IMBALANCE_RATIO * Math.max(row.bid, 1e-12) && row.ask > 0 ? "buy"
      : row.bid >= IMBALANCE_RATIO * Math.max(row.ask, 1e-12) && row.bid > 0 ? "sell" : null,
  }));
}

export function footprintDelta(cells) {
  let delta = 0;
  for (const cell of cells?.values?.() ?? []) delta += cell.ask - cell.bid;
  return delta;
}

// candles: [{ high, low, close, volume }] oldest first. Returns bands of
// { price, side, weight, from } that have not been traded through.
export function liquidationModel(candles, { leverage = MODEL_LEVERAGE, maintenance = MODEL_MAINTENANCE } = {}) {
  const bands = [];
  candles.forEach((candle, index) => {
    const entry = (candle.high + candle.low + candle.close) / 3;
    const weight = candle.volume / leverage.length;
    for (const level of leverage) {
      const long = entry * (1 - 1 / level + maintenance);
      const short = entry * (1 + 1 / level - maintenance);
      let longAlive = true;
      let shortAlive = true;
      for (let later = index + 1; later < candles.length && (longAlive || shortAlive); later += 1) {
        if (candles[later].low <= long) longAlive = false;
        if (candles[later].high >= short) shortAlive = false;
      }
      if (longAlive) bands.push({ price: long, side: "long", weight, from: index, leverage: level });
      if (shortAlive) bands.push({ price: short, side: "short", weight, from: index, leverage: level });
    }
  });
  return bands;
}

// Bands binned into price rows for drawing; weight is relative (0–1).
export function liquidationRows(bands, step) {
  const rows = new Map();
  for (const band of bands) {
    const low = Math.floor(band.price / step) * step;
    const key = `${band.side}|${low.toFixed(10)}`;
    const row = rows.get(key) ?? { low, high: low + step, side: band.side, weight: 0, from: band.from };
    row.weight += band.weight;
    row.from = Math.min(row.from, band.from);
    rows.set(key, row);
  }
  const values = [...rows.values()];
  const largest = Math.max(...values.map((row) => row.weight), 0);
  return values.map((row) => ({ ...row, weight: largest > 0 ? row.weight / largest : 0 }));
}
