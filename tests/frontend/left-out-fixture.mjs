// SYNTHETIC signals that an invented Paper record did not take (#516). Nothing is market data.
import { paperBody, signal } from "./signal-lists-fixture.mjs";

const HOUR = 3_600_000;
const iso = (at) => new Date(at).toISOString().replace(".000", "");
export const UPDATED = Date.parse("2027-01-12T00:00:00Z"); // the record's last day; the check since then starts here
const RULES = ["t1-4h", "r2-1h", "t3-4h"];
const COINS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "ADAUSDT", "XRPUSDT"];
export const REASONS = ["the signal is outside his hours", "the entry is outside his hours", "a trade was open", "under the exchange's minimum", "over 2% at risk on this side", "over 100% of the book in open positions"];
export const rowOf = (key, coin, side, at, reason) => ({ signal_id: `${key}:${coin}:${side}:${iso(at)}`, member_key: key, coin, side, signal_at: iso(at), reason });
// `count` signals, one an hour, the newest `from` hours before `end`.
export const several = (reason, count, { end = UPDATED, from = 1, shift = 0 } = {}) => Array.from({ length: count }, (_, at) => rowOf(RULES[(at + shift) % 3], COINS[(at + shift) % 5], at % 2 ? "short" : "long", end - (at + from) * HOUR, reason));
// A record with these signals: `record` are its own, `today` those of the check. `named`: false when they cannot be read.
export const leftBody = ({ record = [], today = [], counts = null, named = true, checked = "2027-01-12T08:01:00Z", since = iso(UPDATED), change = () => {} } = {}) => paperBody((b) => {
  const skipped = {};
  for (const row of record) skipped[row.reason] = (skipped[row.reason] ?? 0) + 1;
  b.record.main_result.group.skipped = counts ?? skipped;
  b.record.computed_through = iso(UPDATED);
  b.signals_not_taken = named ? structuredClone(record) : null;
  b.today.since = since;
  b.today.checked_at = checked;
  b.today.signals = today.map((row) => signal("NOT_TAKEN", { ...row, entry_price: null, stop_price: null, size_usdt: null, risk_usdt: null, mark: null, can_mark: false }));
  b.today.exits = [];
  change(b);
});
