// The Futures candles of the signals' charts (#516): one reading for each coin and timeframe, shared by the page of a
// signal and by the cards of the Paper record. Two that ask at the same time get the same reading. Nothing is read by itself.
import { readFutures, researchAsOf } from "./futures-data.mjs";
import { readCandles } from "./signal-pages.mjs";

const COUNT = 1000;
export function candleStore() {
  const kept = new Map(); // "BTCUSDT|1h" -> { rows, asOf, failed, at, reading }
  // The last good answer: { rows, asOf, failed (the last reading), at (when it came), reading }; null: never asked.
  const last = (coin, timeframe) => kept.get(`${coin}|${timeframe}`) ?? null;
  // A new reading, or the one that runs: { rows, asOf }, null rows when it failed. What was there before then stays.
  function read(fetcher, coin, timeframe, now = Date.now()) {
    const key = `${coin}|${timeframe}`;
    if (!kept.has(key)) kept.set(key, { rows: null, asOf: null, failed: false, at: null, reading: null });
    const one = kept.get(key);
    one.reading ??= (async () => {
      let rows = null;
      let asOf = null;
      try { const { body } = await readFutures(fetcher, coin, timeframe, COUNT); rows = readCandles(body); asOf = researchAsOf(body); } catch { /* said in the chart's place */ }
      if (rows) Object.assign(one, { rows, asOf });
      Object.assign(one, { failed: !rows, at: now, reading: null });
      return { rows, asOf };
    })();
    return one.reading;
  }
  return { last, read };
}
export const futuresCandles = candleStore();
