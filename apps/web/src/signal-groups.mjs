// #516 owner-answer:signal-groups-design: signal groups and conflicts, worked out
// in the browser from the practice-signals list already read (no API change).
// Display only: nothing here changes rules, stars, outcomes, the track record's
// numbers or decisions.
//
// Group    = 3 or more signals with the same side, timeframe and candle_close_time (any coins).
// Conflict = an ACTIVE or TRIGGERED signal on the same coin and timeframe in the
//            opposite direction, while this signal is ACTIVE or TRIGGERED too.

export const GROUP_MIN = 3;
export const JUDGE_MIN = 30;
const OPEN = Object.freeze(["ACTIVE", "TRIGGERED"]);
const SIDES = Object.freeze(["LONG", "SHORT"]);
const DECIMAL = /^-?\d+(\.\d+)?$/;

const usable = (item) => item && typeof item.signal_id === "string" && typeof item.coin === "string" && typeof item.timeframe === "string"
  && SIDES.includes(item.side) && typeof item.candle_close_time === "string" && Number.isFinite(Date.parse(item.candle_close_time));
const coinShort = (coin) => coin.replace(/USDT$/, "");

// "22 Dec 05:30 Colombo".
export function colomboText(iso) {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "time not given";
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Colombo", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date(ms)).map((p) => [p.type, p.value]));
  return `${parts.day} ${parts.month} ${parts.hour}:${parts.minute} Colombo`;
}

// signal_id -> { count, side, timeframe, close, coins } for members of a group of 3+.
export function signalGroups(items) {
  const buckets = new Map();
  for (const item of (Array.isArray(items) ? items : []).filter(usable)) {
    const key = `${item.side}|${item.timeframe}|${Date.parse(item.candle_close_time)}`;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(item);
  }
  const out = new Map();
  for (const members of buckets.values()) {
    if (members.length < GROUP_MIN) continue;
    const group = { count: members.length, side: members[0].side, timeframe: members[0].timeframe, close: members[0].candle_close_time, coins: members.map((m) => coinShort(m.coin)) };
    for (const m of members) out.set(m.signal_id, group);
  }
  return out;
}

// signal_id -> the open/waiting signals on the same coin and timeframe in the opposite direction.
export function signalConflicts(items) {
  const open = (Array.isArray(items) ? items : []).filter((item) => usable(item) && OPEN.includes(item.status));
  const out = new Map();
  for (const a of open) {
    const others = open.filter((b) => b !== a && b.coin === a.coin && b.timeframe === a.timeframe && b.side !== a.side);
    if (others.length) out.set(a.signal_id, others);
  }
  return out;
}

// The list's one-line marker: "group of N", "conflict", both, or "—".
export function groupTag(id, groups, conflicts) {
  const parts = [];
  if (groups.has(id)) parts.push(`group of ${groups.get(id).count}`);
  if (conflicts.has(id)) parts.push("conflict");
  return parts.length ? parts.join(" · ") : "—";
}

export function groupNote(group) {
  return {
    title: `⚠ Moves together with ${group.count - 1} other signal${group.count - 1 === 1 ? "" : "s"}`,
    lines: [
      `${group.count} ${group.side} signals fired on the same ${group.timeframe} candle (${colomboText(group.close)}): ${group.coins.join(", ")}.`,
      `Crypto coins usually move together, so taking all of them is one large trade, not ${group.count} small ones. Treat the group as one trade.`,
    ],
  };
}

// The other signal's entry time is not in the list, so its signal candle time is
// given (not an "entered" date that could be wrong).
export function conflictNote(others) {
  const one = (o) => {
    const entry = typeof o.plan?.entry === "string" && DECIMAL.test(o.plan.entry) ? o.plan.entry : "—";
    return o.status === "TRIGGERED"
      ? `${o.coin} ${o.timeframe} also has an open ${o.side} (${o.setup}, signal ${colomboText(o.candle_close_time)}, entered at ${entry}).`
      : `${o.coin} ${o.timeframe} also has a waiting ${o.side} (${o.setup}, signal ${colomboText(o.candle_close_time)}, entry ${entry} not reached yet).`;
  };
  return {
    title: "⚠ Conflicting signal on this coin",
    lines: [...others.map(one), "Following both would cancel out. The rules allow one signal per side; this note only makes it visible."],
  };
}

// Exact decimal average to 2 places (half away from zero), from served decimal strings.
const SCALE = 10_000n;
function units(text) {
  if (typeof text !== "string" || !DECIMAL.test(text)) return null;
  const negative = text.startsWith("-");
  const [whole, frac = ""] = text.replace("-", "").split(".");
  const value = BigInt(whole) * SCALE + BigInt((frac + "0000").slice(0, 4));
  return negative ? -value : value;
}
function average(values) {
  if (!values.length) return null;
  const sum = values.reduce((a, b) => a + b, 0n);
  const n = BigInt(values.length);
  const hundredths = (2n * sum * 100n + (sum < 0n ? -n : n) * SCALE) / (2n * n * SCALE); // rounded half away from zero
  const negative = hundredths < 0n;
  const abs = negative ? -hundredths : hundredths;
  return `${negative ? "-" : ""}${abs / 100n}.${String(abs % 100n).padStart(2, "0")}`;
}

// "Results by group: single n, avg R · grouped n, avg R" from the closed outcomes in the list. Below JUDGE_MIN: the number only.
export function resultsByGroup(items, groups) {
  const closed = (Array.isArray(items) ? items : []).filter((item) => usable(item) && item.outcome?.result === "CLOSED" && units(item.outcome?.r_after_costs) !== null);
  const part = (name, rows) => {
    const avg = average(rows.map((r) => units(r.outcome.r_after_costs)));
    return rows.length < JUDGE_MIN ? `${name} ${rows.length} (too few to judge)` : `${name} ${rows.length}, avg ${avg} R`;
  };
  const grouped = closed.filter((item) => groups.has(item.signal_id));
  const single = closed.filter((item) => !groups.has(item.signal_id));
  return `Results by group (closed signals loaded, all coins, after costs; information only): ${part("single", single)} · ${part("grouped", grouped)}`;
}
