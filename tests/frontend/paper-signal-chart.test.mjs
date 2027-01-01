// #516 paper signals on the charts: the height, the places, the badge and the words. Every candle and price is SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { allItems, withNotes } from "../../apps/web/src/signal-lists.mjs";
import { chartPlan, chartView, placeOf, readCandles } from "../../apps/web/src/signal-pages.mjs";
import { BADGE_HEIGHT } from "../../apps/web/src/practice-boxes.mjs";
import { badgePlace, picture, spread } from "../../apps/web/src/paper-signal-chart.mjs";
import { K, NOW, P } from "./signal-lists-fixture.mjs";
import { practicePages, walkBody, walkWorld } from "./signal-pages-fixture.mjs";

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
function world(options = {}, now = NOW) {
  const { paper, vt, candles } = walkWorld(options);
  const items = allItems({ practice: practicePages(), paper: withNotes(paper), vt, now });
  const item = (key) => items.find((one) => one.key === key);
  const rows = (key) => readCandles(candles(item(key).coin, item(key).timeframe));
  return { items, item, rows, plan: (key) => chartPlan(item(key), items, now), view: (key, room = 50, given = rows(key)) => chartView(item(key), items, given, room, now) };
}
const range = (rows) => ({ top: Math.max(...rows.map((one) => Number(one.high))), low: Math.min(...rows.map((one) => Number(one.low))) });

test("the turning price counts for the height only inside the candles' range and a tenth of it; elsewhere the words name it", () => {
  const rows = world().rows("vt:BTCUSDT");
  for (const show of [50, 200]) {
    const seen = range(rows.slice(-show));
    const size = seen.top - seen.low;
    const height = (value) => { const { hi, lo, turns } = picture({ ...seen, levels: { entry: { value: seen.top - size / 2 }, turns: value === null ? null : { value } } }); return [hi, lo, turns]; };
    const without = height(null);
    const last = Number(rows.at(-2).close);
    for (const far of [last * 2.26, last * 0.38, seen.top + size * 0.6, seen.low - size * 0.6, seen.top + size * 0.15, seen.low - size * 0.15]) assert.deepEqual(height(far), without, `${show}: ${far}`);
    assert.deepEqual(height(seen.top + size * 0.05), [seen.top + size * 0.05, seen.low, true]);
    assert.deepEqual(height(seen.low - size * 0.05), [seen.top, seen.low - size * 0.05, true]);
  }
  const said = (price, side = "short", last = "1000") => world({ vt: (b) => { Object.assign(b.coins[0].page, { turning_price: price, last_close: last, turns_when_close_is: side === "short" ? "above" : "below" }); b.coins[0].at_last_daily_close.position = side; } }).plan("vt:BTCUSDT").said.turn;
  assert.equal(said("2260"), "It turns if a daily close is above 2,260.0. That is 126% up from the last close, outside this picture.");
  assert.equal(said("380", "long"), "It turns if a daily close is below 380.0. That is 62% down from the last close, outside this picture.");
  assert.equal(said("1020"), "It turns if a daily close is above 1,020.0. That is 2% up from the last close, outside this picture.");
  assert.equal(said("1023.4"), "It turns if a daily close is above 1,023.4. That is 2.3% up from the last close, outside this picture.");
});

test("the stop always counts for the height; the averages widen it by at most a quarter of the range on each side, all together", () => {
  const seen = { top: 200, low: 100 };
  assert.deepEqual(picture({ ...seen, levels: { entry: { value: 150 }, stop: { value: 20 } } }), { turns: false, hi: 200, lo: 20 });
  assert.deepEqual(picture({ ...seen, levels: { entry: { value: 150 } }, curved: [210, 90] }), { turns: false, hi: 210, lo: 90 });
  assert.deepEqual(picture({ ...seen, levels: { entry: { value: 150 } }, curved: [400, 230, 10] }), { turns: false, hi: 225, lo: 75 });
});

test("a moment stands at its own place: the border between two candles, 15 minutes into a 4h candle, before the first and after the last", () => {
  const opens = [0, 1, 2, 4].map((one) => one * 4 * HOUR); // one candle is missing
  assert.deepEqual([placeOf(opens, 4 * HOUR, 4 * HOUR), placeOf(opens, 4 * HOUR, 4 * HOUR + HOUR / 4)], [0.5, 0.5625]);
  assert.deepEqual([placeOf(opens, 4 * HOUR, 14 * HOUR), placeOf(opens, 4 * HOUR, 22 * HOUR), placeOf(opens, 4 * HOUR, -8 * HOUR), placeOf([], HOUR, 1), placeOf(opens, HOUR, NaN)], [2.5, 4, -2.5, null, null]);
});

test("the badge touches nothing: above everything in its width, else below everything, else in a free place", () => {
  const area = { left: 2, right: 600, top: 2, bottom: 338 };
  const clear = (place, width, blocks) => blocks.every((b) => place.x >= b.x + b.w || place.x + width <= b.x || place.y >= b.y + b.h || place.y + BADGE_HEIGHT <= b.y);
  let state = 5;
  const random = (size) => { state = (state * 1103515245 + 12345) % 2147483648; return (state / 2147483648) * size; };
  for (let run = 0; run < 400; run += 1) {
    const candles = Array.from({ length: 60 }, (_, at) => ({ x: at * 10, w: 10, y: 60 + random(100), h: 10 + random(150) }));
    const blocks = [...candles, { x: 0, y: 0, w: 380, h: 34, loose: true }];
    const x = random(640) - 20;
    const place = badgePlace(x, 210, blocks, area);
    assert.ok(clear(place, 210, blocks) && place.x >= 2 && place.x + 210 <= 600, `${run}: ${JSON.stringify(place)}`);
    if (x >= 2 && x + 210 <= 600) assert.equal(place.x, x, "its left edge is at the entry");
  }
  assert.deepEqual(badgePlace(100, 100, [{ x: 90, y: 10, w: 30, h: 100 }], area), { x: 100, y: 114 }, "no room above: below everything");
  assert.deepEqual(badgePlace(100, 100, [{ x: 90, y: 2, w: 30, h: 100 }, { x: 90, y: 200, w: 30, h: 136 }], area), { x: 100, y: 106 }, "neither: the first free place");
  assert.deepEqual(spread([30, 31, 335], 13, 11, 337), [30, 43, 335]);
  assert.deepEqual(spread([330, 334, 336], 13, 11, 337), [311, 324, 337], "never out of the picture");
});

test("what is drawn of each kind: badge words, red or grey, the two times; nothing of it says how the trade goes", () => {
  const { plan } = world();
  const look = (key) => { const { badge, zone, dashed, quiet } = plan(key); return [badge.words.join(" · "), zone, dashed, quiet]; };
  assert.deepEqual(look("vt:ETHUSDT"), ["VT-EMA SHORT · entered · open ›", "time", false, false]);
  assert.deepEqual(look(P(7)), ["S4 LONG · entered · open ›", "time", false, false]);
  assert.deepEqual(look(P(8)), ["S4 SHORT · ended · details ›", "time", false, true]);
  assert.deepEqual(look(K.sol), ["T1 SHORT ■■□ · entered · open ›", "stop", false, false]);
  assert.deepEqual(look(K.xrp), ["T1 LONG ■■□ · waiting for entry · open ›", "stop", true, false]);
  assert.deepEqual(look(K.eth), ["T1 LONG ■■□ · ended · details ›", "stop", false, true]);
  assert.deepEqual(look(K.busy), ["T3 LONG ■■□ · not taken · details ›", null, true, true]);
  assert.equal(plan(K.sol).badge.tip.endsWith("paper signal, not an order"), true);
  assert.deepEqual([plan(K.sol).from, plan(K.eth).to, plan("vt:ETHUSDT").levels.stop, plan("vt:ETHUSDT").to].map((one) => (Number.isFinite(one) ? new Date(one).toISOString() : one)), ["2027-01-09T16:15:00.000Z", "2027-01-05T20:45:00.000Z", null, null]);
  // Far up or far down: the same shape and the same words, but for the figures sent.
  const of = (key, more) => { const { curves, ...rest } = world({ change: (b) => Object.assign([...b.open_trades, ...b.finished_trades.trades].find((row) => `paper:${row.signal_id}` === key), more) }).plan(key); return JSON.stringify({ ...rest, exit: null }); };
  assert.equal(of(K.sol, { last_price: "90", open_result_after_entry_cost_usdt: "80.11" }), of(K.sol, { last_price: "290", open_result_after_entry_cost_usdt: "-80.11" }));
  assert.equal(of(K.eth, { exit_price: "2900", result_after_costs_1_5x_usdt: "80.11", exit_reason: "own exit" }), of(K.eth, { exit_price: "1900", result_after_costs_1_5x_usdt: "-80.11", exit_reason: "stop" }));
});

test("the words over the chart", () => {
  const { plan } = world();
  const vt = plan("vt:ETHUSDT").said;
  assert.deepEqual([vt.head, vt.frame, vt.area, vt.first], ["VT-EMA: SHORT since 28 Dec, 05:30 (Colombo), open for 15 days",
    "Yellow frame: the daily candle of 27 Dec. It closed on 28 Dec, 05:30, and the position began there.", "Grey area: the time it is open.", null]);
  assert.equal(vt.elsewhere, "The averages are shown on 1d.");
  const t1 = plan(K.sol).said;
  assert.deepEqual([t1.head, t1.frame, t1.averages, t1.elsewhere], ["T1: SHORT since 9 Jan, 21:45 (Colombo), open for 2 days",
    "Yellow frame: the 4h candle of the signal. It closed on 9 Jan, 21:30, and the entry came on 9 Jan, 21:45.", "At the signal: EMA20 180.18, EMA50 179.82.", "The averages are shown on 4h."]);
  assert.match(plan(K.doge).said.averages, /^At the signal: day average 0\.\d{5}\.$/);
  assert.deepEqual([plan(K.ada).said.averages, plan(K.ada).said.elsewhere], [null, null], "T3 has no average");
  assert.match(plan(K.eth).said.head, /^T1: LONG from 3 Jan, 13:45 to 6 Jan, 02:15 \(Colombo\)$/);
  // Only a position of the record's very first moment began without a crossing.
  const first = (start) => world({ vt: (b) => { b.start = start; } }).plan("vt:BTCUSDT").said.first;
  assert.deepEqual([first("2026-12-28T00:00:00Z"), first("2026-12-20T00:00:00Z")], ["The averages had crossed before. The position began when the record started.", null]);
});

test("the averages: closed candles only, the same last point on the page and on the Single chart; each has the number of its curve's own last point", () => {
  const one = world();
  for (const key of ["vt:ETHUSDT", K.sol, K.doge]) {
    const rows = one.rows(key);
    const closed = rows.slice(0, -1); // the last candle still runs
    const page = one.view(key, 50, rows);
    const wild = one.view(key, 50, [...closed, { ...rows.at(-1), high: "99999", low: "0.00001", close: "99999" }]);
    const big = one.plan(key).curves(closed);
    const last = (curves) => curves.map((curve) => curve.parts.at(-1).at(-1).value);
    if (key !== K.doge) assert.deepEqual(last(page.curves), last(big), key);
    else assert.deepEqual(last(page.curves), last([{ parts: [big[0].parts.flat().filter(({ at }) => rows[at].at === page.candles[page.curves[0].parts.at(-1).at(-1).at].at)] }]), "the page of an ended trade stops ten candles after it");
    assert.deepEqual(page.curves, wild.curves, `${key}: the running candle changes nothing`);
    if (key !== K.doge) assert.ok(big.every((curve) => curve.parts[0][0].at === 199), "the curves begin at the 200th candle");
  }
  for (const [key, name] of [[K.sol, /^EMA20 [\d,.]+;EMA50 [\d,.]+$/], ["vt:ETHUSDT", /^EMA20 [\d,.]+;EMA50 [\d,.]+$/], [K.doge, /^day avg 0\.\d{5}$/]]) {
    const curves = one.plan(key).curves(one.rows(key).slice(0, -1));
    assert.match(curves.map(({ text }) => text).join(";"), name);
    for (const curve of curves) assert.ok(Math.abs(Number(curve.text.split(" ").at(-1).replaceAll(",", "")) - curve.parts.at(-1).at(-1).value) < 0.01, curve.text);
  }
  assert.deepEqual(one.plan(K.ada).averages, []);
  assert.deepEqual(one.plan("vt:ETHUSDT").curves(one.rows("vt:ETHUSDT").slice(0, 249)), [], "too few candles: no curve");
});

test("a position open for 120 days, and a trade that ended long ago: at most 90 candles, the entry left of them", () => {
  const old = new Date(Math.floor(NOW / DAY) * DAY - 120 * DAY).toISOString();
  const one = world({ vt: (b) => { b.coins[0].at_last_daily_close.entry_date = old; } });
  const long = one.view("vt:BTCUSDT", 50);
  assert.deepEqual([long.candles.length, long.own, long.to], [90, null, null]);
  assert.ok(long.from < -0.5, String(long.from));
  const past = one.view(K.btcOld, 50); // ended 13 days ago, on 1h candles
  assert.ok(past.to !== null && past.candles.length - 1 - Math.floor(past.to + 0.5) === 10, "ten candles after the exit");
  assert.equal(walkBody("BTCUSDT", "1d").perp_candles.length, 500);
});
