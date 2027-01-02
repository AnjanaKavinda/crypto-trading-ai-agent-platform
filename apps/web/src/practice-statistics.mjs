// The counts of the practice signals (#516): above the list, and under "How have these signals done?". Pure: no DOM, no network.
// One word for one thing. Ended: closed or cancelled. Closed: entered and finished, with a result. Cancelled: never entered, so no win and
// no loss. Win and loss: above and below zero after costs; exactly zero is neither. The paper lists are never counted here.
import { figure } from "./paper-record-state.mjs";
import { isS4 } from "./practice-signals.mjs";
import { SCALE, exact, fixed } from "./signal-levels.mjs";

export const V1 = "practice-signals-v1";
export const V2 = "practice-signals-v2";
export const VERSION_TAG = { [V1]: "v1", [V2]: "v2" };
const whole = (value) => Number.isInteger(value) && value >= 0;
const part = (text, tone = null) => ({ text, tone });

// "(v1 32, v2 37, gold 1)": gold has no version; any other signal without a known one is "other". Without a signal: nothing.
export function versionsText(items) {
  const counts = new Map(["v1", "v2", "gold", "other"].map((name) => [name, 0]));
  for (const { raw } of items) { const name = isS4(raw) ? "gold" : VERSION_TAG[raw.rules_version] ?? "other"; counts.set(name, counts.get(name) + 1); }
  const said = [...counts].filter(([, count]) => count).map(([name, count]) => `${name} ${count}`);
  return said.length ? ` (${said.join(", ")})` : "";
}
// The whole choice, whatever button is pressed. `items`: the practice signals that fit the filters. null: no line.
// A gold signal that ended without a known return is in none of the counts.
export function sumsLine(items, { alone = true, complete = true } = {}) {
  if (!items.length) return null;
  const count = (fits) => items.filter(fits).length;
  const zero = count((item) => item.result === "ZERO");
  const start = alone ? complete ? "With these filters:" : "Of the newest signals loaded:" : complete ? "Practice only:" : "Practice only, of the newest signals loaded:";
  return [part(`${start} `), part(`${count((item) => item.result === "WIN")} win`, "win"), part(" · "), part(`${count((item) => item.result === "LOSS")} loss`, "loss"),
    ...(zero ? [part(` · ${zero} zero`)] : []), part(` · ${count((item) => item.raw.status === "CANCELLED")} cancelled · ${count((item) => item.active)} open`)];
}

// ---------- both versions ----------
const COUNTS = ["signals", "open", "cancelled", "n", "wins", "losses", "zeros"];
// [setup, its row of the version shown, its row of the other one], for each setup with signals in both. Gold is the same row in both answers.
function inBoth(record, other) {
  const rows = (one) => (Array.isArray(one?.by_setup) ? one.by_setup : []);
  return rows(record).filter((row) => !isS4(row)).map((row) => [row.setup, row, rows(other).find((one) => one.setup === row.setup)])
    .filter(([, mine, theirs]) => whole(mine.signals) && whole(theirs?.signals) && mine.signals > 0 && theirs.signals > 0);
}
// What the table leaves out, said above it. `version`: of `record`.
export function onlyLines(record, other, version) {
  const [tag, rest] = version === V1 ? ["v1", "v2"] : ["v2", "v1"];
  return inBoth(record, other).map(([setup, mine, theirs]) => ({ setup, strong: `This table shows only ${tag}: ${mine.signals} of the ${mine.signals + theirs.signals} ${setup} signals.`, text: ` The other ${theirs.signals} ${theirs.signals === 1 ? "is" : "are"} in ${rest}.` }));
}
// The counts of both versions together, never an average, a percent or a judgement: their targets differ. `listed`(setup): how many of
// it the whole list has, or null while a filter is set or the list is not complete.
export function bothLines(record, other, listed = () => null) {
  return inBoth(record, other).flatMap(([setup, mine, theirs]) => {
    if (!COUNTS.every((name) => whole(mine[name]) && whole(theirs[name]))) return [];
    const { signals, open, cancelled, n, wins, losses, zeros } = Object.fromEntries(COUNTS.map((name) => [name, mine[name] + theirs[name]]));
    if (signals !== open + cancelled + n || n !== wins + losses + zeros) return [];
    return [{ setup, parts: [part(`${setup} in both versions: ${signals} signals`, "strong"), part(` = ${cancelled} cancelled + ${n} closed (`), part(`${wins} win`, "win"), part(", "), part(`${losses} loss`, "loss"),
      part(`${zeros ? `, ${zeros} zero` : ""})${open ? `, ${open} open` : ""}.${listed(setup) === signals ? ` The same ${signals} as in the list.` : ""} No average for both together, because their targets differ.`)] }];
  });
}
// Under the tables: what the words mean.
export const wordsLine = (record) => `Signals = open + cancelled + closed. Closed = win + loss${[...(record?.by_setup ?? []), ...(record?.by_stars ?? [])].some((row) => row.zeros > 0) ? " + zero" : ""}. Win: above zero after costs. Cancelled: never entered, so no win and no loss.`;

// An average in R as money, with the account and the risk of his settings: "about +0.60 USDT at 5 USDT risk". null: not worked out.
export function averageUsdt(averageR, { account, risk } = {}) {
  const r = typeof averageR === "string" ? exact(averageR.replace(/^-/, "")) : null;
  const [own, share] = [exact(account), exact(risk)];
  if (r === null || !own || !share) return null;
  const atRisk = (own * share) / (100n * SCALE);
  const money = fixed((r * atRisk) / SCALE, 2);
  const sign = /[1-9]/.test(money) ? averageR.startsWith("-") ? "−" : "+" : "";
  return `about ${sign}${figure(money)} USDT at ${figure(fixed(atRisk, 2).replace(/\.00$/, ""))} USDT risk`;
}
