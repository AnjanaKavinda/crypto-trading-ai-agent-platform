// SYNTHETIC signals and track records for the clearer statistics of the practice signals (#516). Every signal and result is invented.
import { AUTHORITY, practiceBody } from "./signal-lists-fixture.mjs";

const NAMES = { S1: "Failed selling/buying at a level", S2: "Sweep and reclaim", S3: "Absorption (from candle volume)" };
const COINS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"];
const FRAMES = ["15m", "1h", "4h"];
export const TAGS = { v1: "practice-signals-v1", v2: "practice-signals-v2" };
let made = 0;
export function signalOf(version, status, r = null, more = {}) {
  made += 1;
  const at = new Date(Date.parse("2027-01-11T00:00:00Z") - made * 900_000).toISOString().replace(".000", "");
  return { signal_id: `00000000-0000-4000-8000-${String(made).padStart(12, "0")}`, label: "Practice — not validated", rules_version: TAGS[version] ?? version, market: "usdm", setup: "S2", setup_name: NAMES.S2,
    coin: COINS[made % 3], timeframe: FRAMES[made % 3], side: made % 2 ? "LONG" : "SHORT", candle_close_time: at, created_at: at, expires_at: null, level: { name: "prior_day_low", price: "1" }, levels_not_available: [],
    plan: { entry: "100", stop: "98", target: "104", reward_to_risk: "2.00" }, costs: { round_trip_percent: "0.2", share_of_risk_percent: "9.9" }, stars: 1 + (made % 4), points: 3, max_points: 7, status,
    outcome: ["CLOSED", "CANCELLED"].includes(status) ? { result: status, reason: status === "CLOSED" ? "TARGET" : "NOT_ENTERED_IN_TIME", at, price: "101", r_after_costs: r } : null, decision: null, decision_allowed: false, ...more };
}
const times = (count, make) => Array.from({ length: count }, make);
export const some = (version, { win = 0, loss = 0, cancelled = 0, open = 0, zero = 0 }, more) => [...times(win, () => signalOf(version, "CLOSED", "1.2300", more)), ...times(loss, () => signalOf(version, "CLOSED", "-1.0100", more)), ...times(zero, () => signalOf(version, "CLOSED", "0.0000", more)),
  ...times(cancelled, () => signalOf(version, "CANCELLED", null, more)), ...times(open, () => signalOf(version, "ACTIVE", null, more))];
// S2: v1 32 = 0 open, 11 cancelled, 21 closed (10, 11); v2 37 = 0, 14, 23 (19, 4).
export const S2 = { v1: { win: 10, loss: 11, cancelled: 11 }, v2: { win: 19, loss: 4, cancelled: 14 } };
export const ITEMS = [...some("v1", S2.v1), ...some("v2", S2.v2)];
export const listOf = (items = ITEMS, more = {}) => practiceBody(items, more);

const LOW = { needed: 30, judgement: "too few to judge", win_percent: null, win_percent_range: null, average_r_after_costs: null };
// A row of the track record, as the API makes it: with 30 closed it has a percent, a range and an average.
export const counts = ({ win = 0, loss = 0, zero = 0, cancelled = 0, open = 0 }, judged = {}) => { const n = win + loss + zero; return { n, wins: win, losses: loss, zeros: zero, ...LOW, ...(n >= 30 ? { judgement: "judgeable", win_percent: "56.7", win_percent_range: ["39.2", "72.6"], average_r_after_costs: "0.12", ...judged } : {}), signals: n + cancelled + open, cancelled, open }; };
export const setupRow = (setup, given = {}, judged) => ({ setup, setup_name: NAMES[setup], label: "Practice — not validated", ...counts(given, judged) });
export const starRow = (stars, given = {}, judged) => ({ stars, label: "Practice — not validated", ...counts(given, judged) });
export const goldRow = (more = {}) => ({ setup: "S4", setup_name: "EMA cross (gold)", label: "Forward testing", ...counts({}), average_net_return_percent: null, note: "SYNTHETIC", ...more });
export const NOTES = { break_even_note: "SYNTHETIC break-even words.", target_note: "SYNTHETIC target words." };
export const recordOf = (version, { s2 = S2[version], stars = { 2: { win: 2, loss: 4, cancelled: 3 }, 1: { win: 8, loss: 7, cancelled: 8 } }, judged, gold = {}, more = {} } = {}) => ({ notice: "SYNTHETIC", authority: AUTHORITY, rules_version: TAGS[version], ...(version === "v2" ? NOTES : {}),
  by_setup: [setupRow("S1"), setupRow("S2", s2, judged), setupRow("S3"), goldRow(gold)], by_stars: [5, 4, 3, 2, 1].map((level) => starRow(level, stars[level], judged)), notes: ["SYNTHETIC note one.", "SYNTHETIC note two."], ...more });
export const both = (v1 = {}, v2 = {}) => (version) => recordOf(version === TAGS.v1 ? "v1" : "v2", version === TAGS.v1 ? v1 : v2);
