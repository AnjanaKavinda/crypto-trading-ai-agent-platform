// SYNTHETIC candles and the "page" part of the answers, for the full signal pages (#516).
// Every price, average, cost and event here is invented; nothing is market data.
import { BTC, K, NOW, P, paperBody, PRACTICE, practiceBody, vtBody } from "./signal-lists-fixture.mjs";

const STEP = { "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000 };
export const BASE = { BTCUSDT: 45600, ETHUSDT: 2300, XRPUSDT: 2.42, ADAUSDT: 0.72, SOLUSDT: 180, DOGEUSDT: 0.31, BNBUSDT: 612, XAUUSDT: 2650, LINKUSDT: 20, AVAXUSDT: 35 };
// The served Futures answer: closed candles up to `NOW`, a small wave around the coin's price.
// `after`: every candle that opens at or after `from` is moved by this share (a trade doing well or badly).
export function futuresBody(coin, interval, { from = Infinity, after = 0, count = 300 } = {}) {
  const step = STEP[interval];
  const last = Math.floor(NOW / step) * step;
  const price = (at, add) => { const place = at / step; return (BASE[coin] * (1 + 0.012 * Math.sin(place / 9) + 0.003 * Math.cos(place * 1.7) + add + (at >= from ? after : 0))).toFixed(5); };
  return { symbol: coin, interval, as_of: "2027-01-12T08:06:00Z", provenance: [{ fetched_at: "2027-01-12T08:06:00Z" }], perp_candles: Array.from({ length: count }, (_, index) => {
    const at = last - (count - index) * step;
    const [open, close] = [price(at, 0), price(at, 0.002 * Math.sin(index))];
    return { open_time: new Date(at).toISOString(), close_time: new Date(at + step - 1).toISOString(), open, close, high: price(at, 0.006), low: price(at, -0.006), volume: String(100 + (index % 7) * 10) };
  }) };
}
const event = { status: "KNOWN", high_impact_ahead: false, hours: 12, event: null, reason: null };
const costs = { round_trip_percent: "0.2", share_of_risk_percent: "8.9", counted_round_trip_percent: "0.3", counted_share_of_risk_percent: "13.4", funding_included: false };
const levels = (price) => ({ values: { prior_day_high: String(price * 1.02), prior_day_low: String(price * 0.98) }, not_known: { hours48_high: "NEEDS_1M_CANDLES", prior_week_high: "CANDLES_MISSING" } });
const RULE = {
  "t1-4h": (p) => ({ values: { ema20: String(p * 1.001), ema50: String(p * 0.999), atr: String(p * 0.01) }, trend_and_volume: { trend: true, volume: false, b: false } }),
  "r2-1h": (p) => ({ values: { day_average: String(p * 1.03), atr: String(p * 0.01), distance_in_atr: "-2.94", ema200_slope: "0.4" }, trend_and_volume: null }),
  "t3-4h": () => ({ values: { adx_before: "24.31", adx: "25.62", plus_di: "28.4", minus_di: "15.2" }, trend_and_volume: { trend: true, volume: true, b: true } }),
};
// Signal strength as the API sends it: [state, points, max, reason] for each part.
export const NOT_SCORED = { status: "NOT_SCORED", points: null, out_of: null, stars: null, parts: null };
export const strength = (points, more = {}) => ({ status: "SCORED", points, out_of: 3, stars: null, parts: Object.fromEntries(Object.entries({
  order_flow: ["DOES_NOT_COUNT", 0, 2, "Does not count here: SYNTHETIC order flow"], event_risk: ["YES", 1, 1, "SYNTHETIC: no high-impact event"], costs: ["YES", 1, 1, "SYNTHETIC: stop 6.7% away"],
  level: ["DOES_NOT_COUNT", 0, 2, "Does not count here: SYNTHETIC level"], trend: ["NO", 0, 1, "SYNTHETIC: trading against it"], ...more }).map(([name, [state, own, max, reason]]) => [name, { points: own, max, state, reason }])) });
export const paperPage = (row, more = {}) => ({ status: "SHOWN", strength: strength(2), known_at: row.signal_at, signal_close: String(BASE[row.coin]), ...RULE[row.member_key](BASE[row.coin]), costs, levels: levels(BASE[row.coin]), event_risk: event, for_information: null, ...more });
export const information = (coin, side, stop = String(BASE[coin] * (side === "long" ? 0.96 : 1.04))) => ({ entry_price: String(BASE[coin]), stop_price: stop, stop_distance_percent: "4.0", entry_basis: "SIGNAL_CLOSE" });
// A signal not taken in BTC, one hour after the hidden R2 trade there; `status` as the API sends it.
export const LATER = { signal_id: "t3-4h:BTCUSDT:short:2027-01-11T16:00:00Z", member_key: "t3-4h", coin: "BTCUSDT", side: "short", signal_at: "2027-01-11T16:00:00Z", reason: "a trade was open" };
export const AFTER = { status: "AFTER_YOUR_NOTE", signal_id_to_mark: BTC };
export const paperPages = (change = () => {}) => paperBody((b) => {
  for (const row of b.today.signals) if (row.entry_price) { row.entry_price = String(BASE[row.coin]); row.stop_price = String(BASE[row.coin] * (row.side === "long" ? 0.96 : 1.04)); }
  for (const row of [...b.open_trades, ...b.finished_trades.trades, ...b.today.signals]) row.page = paperPage(row);
  for (const row of b.signals_not_taken) row.page = paperPage(row, { for_information: information(row.coin, row.side) });
  b.signals_not_taken.push({ ...LATER, page: AFTER });
  change(b);
});
export const vtPage = (p, more = {}) => ({ problem: null, strength: NOT_SCORED, close_at: "2027-01-12T00:00:00Z", last_close: String(p), ema20: String(p * 1.02), ema50: String(p * 1.01), turning_price: String(p * 0.95), turns_when_close_is: "below", yearly_volatility_percent: "38.4",
  part_of_account_percent: "13.0", next_reset_at: "2027-01-18T00:00:00Z", costs: { in_percent: "0.08", out_percent: "0.08", round_trip_percent: "0.16", funding_included: false }, event_risk: { ...event, high_impact_ahead: true, event: { name: "SYNTHETIC price index", at: "2027-01-12T13:30:00Z" } }, finished_positions: [], ...more });
export const FINISHED = { side: "short", opened_at: "2026-12-20T00:00:00Z", average_entry_price: "45100", closed_at: "2026-12-28T00:00:00Z", exit_price: "44210.5", result_usdt: "1.93", closed_by: "DIRECTION_CHANGE" };
export const vtPages = (change = () => {}) => vtBody((b) => {
  for (const [one, share] of [[b.coins[0], "0.140000"], [b.coins[1], "0.110000"]]) {
    one.direction_now.target_share_of_book = share;
    Object.assign(one.at_last_daily_close, { last_close: String(BASE[one.symbol]), size_notional_usdt: "129.97", funding_while_open_usdt: "0.02" });
  }
  b.paper_capital_usdt = "1000";
  b.coins[0].page = vtPage(BASE.BTCUSDT, { finished_positions: [FINISHED] });
  b.coins[1].page = vtPage(BASE.ETHUSDT, { ema20: "2280.123456", ema50: "2291.5", turning_price: "2410.987654", turns_when_close_is: "above" });
  change(b);
});
export const practicePages = (items = PRACTICE) => practiceBody(items.map((one) => (one.setup === "S4" ? { ...one, plan: { entry: "2697.84", stop: null, target: null, target_text: "exit by rule" }, page: one.status === "TRIGGERED" ? { ...vtPage(BASE.XAUUSDT), funding_while_open_percent: "-0.12" } : { strength: NOT_SCORED } } : one)));
// Every kind of paper page: [name, key].
export const KINDS = [["vt", "vt:BTCUSDT"], ["vt-finished", `vt:BTCUSDT:${FINISHED.closed_at}`], ["t1-waiting", K.xrp], ["t1-open", K.sol], ["r2-hidden", K.btc], ["t3-open", K.ada], ["r2-entered", K.entered], ["r2-ended", K.ended], ["t1-finished", K.eth], ["not-taken", K.busy], ["not-taken-locked", `paper:${LATER.signal_id}`], ["gold", P(7)], ["gold-closed", P(8)]];
