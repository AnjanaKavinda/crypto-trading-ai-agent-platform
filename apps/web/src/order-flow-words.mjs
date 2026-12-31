// The codes of GET /api/research/order-flow-paper in plain words (#516): the parts of the order flow, the reasons,
// lost data, the rehearsal's numbers and the table of the month. Pure. A code that is not named here reads "not known".
import { clock, coinName, day, dayClock, figure, isDecimal, minus, signed } from "./paper-record-state.mjs";
import { fixed, exact } from "./signal-levels.mjs";

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
export const FLOW_NAMES = Object.freeze({ OF1: "Failed break", OF2: "Deep pullback", OF3: "Break that holds" });
const list = (value) => (Array.isArray(value) ? value : []);
const count = (value) => (Number.isFinite(value) ? figure(String(value)) : "not known");
// A result in USDT: two decimals, the colour of the exact value, and the full text as `title` when it says more.
export function usdtResult(value) {
  const full = signed(value);
  const size = exact(value.replace("-", ""));
  const text = size === null ? full.text : signed(fixed(value.startsWith("-") ? -size : size, 2)).text;
  return { text, tone: full.tone, title: text === full.text ? undefined : `${full.text} USDT` };
}
const many = (value, one, more) => `${count(value)} ${value === 1 ? one : more}`;

// ---------- the parts ----------
// For a buy; a sell is the mirror. OF2 looks at pressure against the trade, OF3 at pressure with it.
const PARTS = {
  "OF1 heavy": (up) => `Heavy ${up ? "selling" : "buying"} in the minute after the break that did not push the price further`,
  "OF2 heavy_a": (up) => `Heavy ${up ? "selling" : "buying"} at the first test`,
  "OF2 heavy_b": (up) => `Heavy ${up ? "selling" : "buying"} at the second test`,
  "OF3 heavy": (up) => `Heavy ${up ? "buying" : "selling"} in the minute of the break`,
  "OF3 thin": (up) => `Thin ${up ? "sell" : "buy"} orders in the book, on the side the break runs into`,
};
const REASONS = {
  FEWER_THAN_1296_KNOWN_MINUTES: "Too few minutes to compare with are known",
  LIMIT_IS_ZERO: "The limit to compare with is zero",
  NO_BOOK: "There was no order book",
  BOOK_OLDER_THAN_5_SECONDS: "The order book was older than 5 seconds",
  BOOK_NOT_KNOWN: "The order book is not known",
  SIDE_OUTSIDE_THE_KNOWN_RANGE: "This side of the order book was outside its known range",
  CROSSED_BOOK: "The order book was crossed, so it cannot be used",
  BAND_BEYOND_THE_KNOWN_RANGE: "The order book was not known far enough from the price",
  ENDED_FOR_LOST_DATA: "This part has ended, because too many data were lost",
};
const isThin = (part) => part.name === "thin";
const nameOf = (item, part) => PARTS[`${item.strategy} ${part.name}`]?.(item.raw.side === "buy") ?? "A part of the order flow";
const missingWords = (part) => `${isThin(part) ? "were" : "was"} not there`;
const unknownWords = (part) => `${isThin(part) ? "are" : "is"} not known`;
// One part with its figures: "Heavy selling at the second test was not there: 610 ETH. Heavy means 1,190 ETH or more."
export function partText(item, part) {
  const coin = coinName(item.raw.coin);
  const words = part.state === "yes" ? "" : `${isThin(part) ? "," : ""} ${part.state === "no" ? missingWords(part) : unknownWords(part)}`;
  const said = [`${nameOf(item, part)}${words}${isDecimal(part.value) ? `: ${figure(part.value)} ${coin}` : ""}.`];
  if (isDecimal(part.limit) && part.reason !== "LIMIT_IS_ZERO") said.push(isThin(part) ? `Thin means less than ${figure(part.limit)} ${coin}.` : `Heavy means ${figure(part.limit)} ${coin} or more.`);
  if (part.reason) {
    const few = part.reason === "FEWER_THAN_1296_KNOWN_MINUTES" && Number.isFinite(part.known) && Number.isFinite(part.needed);
    said.push(`${REASONS[part.reason] ?? "The reason is not known"}${few ? `: ${count(part.known)}, and ${count(part.needed)} are needed` : ""}.`);
  }
  return said.join(" ");
}
// Exactly which part was not there or is not known. "": the API names none.
export const missingParts = (item) => list(item.raw.parts).filter((part) => part.state !== "yes").map((part) => ` ${nameOf(item, part)}${isThin(part) ? "," : ""} ${part.state === "no" ? missingWords(part) : unknownWords(part)}.`).join("");

// ---------- why there is no trade ----------
const NOT_TAKEN = {
  "no price": "no price came within 10 seconds", "missing data": "data are missing", "stop touched": "the price was already through the stop", "back beyond the level": "the price was back beyond the level",
  "stop too far": "the stop would be more than 2% away", "closed day": "no entry is made on this day", "after the end": "it was after the end of the list", "over the cap": "costs above 10%",
  "not priced": "the order book could not price the trade", "too small": "the size would be too small",
};
export const notTakenText = (reason) => NOT_TAKEN[reason] ?? "the reason is not known";

// ---------- lost data ----------
export const dayAt = (text) => (typeof text === "string" && /^\d{4}-\d{2}-\d{2}$/.test(text) ? Date.parse(`${text}T00:00:00Z`) : NaN);
const STREAMS = [["trades", "trades"], ["book", "order book"], ["bids", "buy side of the book"], ["asks", "sell side of the book"]];
function spanOf(value) {
  if (!Number.isFinite(value)) return "for a time that is not known";
  if (value < 60) return `${Math.ceil(value)} s`;
  const minutes = Math.round(value / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
// Newest day first: { title, text, signals } for each day and coin with lost data. `signals`: signals can be missing
// for good, which is so only when trades or the raw files were lost; without the book a price pattern is still found.
const NO_BOOK = "In that time the order flow can be not known, and a paper trade cannot be priced.";
export const lostDays = (missing) => list(missing).filter((one) => one?.raw_files_lost || STREAMS.some(([name]) => one?.lost_seconds?.[name])).sort((a, b) => (a.day > b.day ? -1 : 1)).map((one) => {
  const lost = STREAMS.filter(([name]) => one.lost_seconds?.[name]).map(([name, words]) => `${words} ${spanOf(one.lost_seconds[name])}`);
  const signals = Boolean(one.raw_files_lost || one.lost_seconds?.trades);
  return { signals, title: `Saved data missing: ${Number.isFinite(dayAt(one.day)) ? day(dayAt(one.day)) : "day not known"}, ${coinName(one.coin)}.`,
    text: `${lost.length ? `Lost: ${lost.join(", ")}. ` : ""}${one.raw_files_lost ? "The raw files of the day are lost. " : ""}${signals ? "Not a quiet time. Signals of these hours are missing for good." : NO_BOOK}` };
});

// ---------- a time that waits for its repair ----------
// "11 Jan, 13:20 to 13:34"; both days over midnight; one time when both ends are the same minute.
function stretch(from, to) {
  const [first, last] = [dayClock(from), dayClock(to)];
  return first === last ? first : `${first} to ${Number.isFinite(to) && day(from) === day(to) ? clock(to) : last}`;
}
// The served reason can hold file names: only these words are ever shown.
const LOOKS = [
  [(reason) => reason.endsWith("is not published yet"), "the exchange has not published its file yet."],
  [(reason) => /does not pass its (checksum|format check)/.test(reason), "the exchange’s file was damaged. It is tried again."],
  [(reason) => reason.startsWith("the exchange could not be asked"), "the exchange could not be reached. It is tried again."],
  [(reason) => reason.startsWith("RAW_FILES_GONE"), "the recorder’s own files of these days are not on this computer. Restore them from the backup.", true],
];
function heldThen(ids, signals) {
  const known = ids.map((id) => signals.find((one) => one?.id === id)).filter(Boolean).map((raw) => `${raw.strategy} ${coinName(raw.coin)} ${raw.side === "buy" ? "buy" : "sell"}, ${dayClock(raw.times?.pattern_complete)}`);
  const others = ids.length - known.length;
  const last = others ? `${known.length ? ", and " : ""}${others} that ${others === 1 ? "is" : "are"} not in this list` : "";
  const more = ids.length > 1;
  return `${more ? `${ids.length} trades were` : "A trade was"} open then${ids.length ? `: ${known.join("; ")}${last}` : ""}. The order-flow accounts that held ${more ? "them" : "it"} stand still until this time is repaired.`;
}
// Newest first: { title, text, look, needsYou }.
export const repairsOf = (repairs, signals) => [...list(repairs)].sort((a, b) => b.since - a.since).map((one) => {
  const [, words, needsYou = false] = LOOKS.find(([fits]) => fits(String(one.reason).trim())) ?? [null, "the repair could not be tried yet."];
  const looked = Number.isFinite(one.last_look_at) && (one.reason ?? null) !== null;
  return { title: `Waiting for a repair: ${coinName(one.coin)}, ${stretch(one.since, one.until)}.`, text: heldThen([...new Set(list(one.signals))], list(signals)),
    look: looked ? `Last look ${dayClock(one.last_look_at)}: ${words}` : "Not looked yet. The next morning check does it.", needsYou: looked && needsYou };
});

// ---------- the exchange's order rules were not known: no signal could be formed ----------
export const RULES_NOT_SENT = "Order rules: not sent yet.";
const MINUTE = 60_000;
const RULES = "The exchange’s rules for orders, such as the smallest price step,";
// Still so first, then ended: { title, text, look }. BTC before ETH; coins with the same times share one name.
export function rulesUnknown(sent, last_check) {
  const all = [...list(sent)].sort((a, b) => (a.coin < b.coin ? -1 : 1));
  const checked = dayAt(last_check);
  const box = (rows, words, text, look) => {
    if (!rows.length) return [];
    const coins = new Map();
    for (const one of rows) coins.set(words(one), [...(coins.get(words(one)) ?? []), coinName(one.coin)]);
    return [{ title: `No signals possible: ${[...coins].map(([when, names]) => `${names.join(" and ")}, ${when}`).join("; ")}.`, text: `${RULES} ${text}`, look }];
  };
  return [...box(all.filter((one) => one.until === null), (one) => `since ${dayClock(one.since)}`, "are not known. No signal can be formed until they are. It is not a quiet time, and missed signals are not added later.", Number.isFinite(checked) ? `As of the last morning check, for ${day(checked)}.` : null),
    ...box(all.filter((one) => one.until !== null), (one) => stretch(one.since, Math.ceil(one.until / MINUTE) * MINUTE), "were not known. No signal could be formed then. It was not a quiet time, and missed signals are not added later.", null)];
}

// ---------- payment times that are not certain ----------
export const PAYMENTS_NOT_SENT = "Funding payment times: not sent yet.";
export const REPAIRS_NOT_SENT = "Repairs: not sent yet.";
const SHOWN = 3;
const firstThree = (all) => `${all.slice(0, SHOWN).join("; ")}${all.length > SHOWN ? ` and ${all.length - SHOWN} more` : ""}`;
// "" says nothing: an empty list, or null before the first check.
export function paymentsText(value) {
  if (value === undefined) return PAYMENTS_NOT_SENT;
  const all = [...list(value)].sort((a, b) => (a.day === b.day ? 0 : a.day > b.day ? -1 : 1)).map((one) => `${coinName(one.coin)}, ${Number.isFinite(dayAt(one.day)) ? day(dayAt(one.day)) : "day not known"}`);
  if (!all.length) return "";
  return `Funding payment times not certain: ${firstThree(all)}. ${all.length === 1 ? "One payment can be missing from the results of that day." : "A payment can be missing from the results of those days."}`;
}

// ---------- 4h candles from the exchange, OF2 only ----------
// { value, text }: the row, and the grey words under it when one of the 42 candles is named.
export function candlesFrom(sent) {
  if (sent === undefined) return { value: "not sent yet" };
  if (sent === null) return { value: "not checked yet" };
  const starts = sent.among_the_42;
  if (!Array.isArray(starts)) return { value: "not known" };
  const inside = sent.in_the_averages;
  if (!starts.length && inside === 0) return { value: "none" };
  const value = `${starts.length ? count(starts.length) : "none"} of its 42 · ${Number.isFinite(inside) ? `${inside ? count(inside) : "none"} in its averages` : "averages not known"}`;
  if (!starts.length) return { value };
  const one = starts.length === 1;
  const it = one ? "it" : "them";
  const live = { yes: `The live program had ${it} before the signal.`, no: `The live program did not have ${one ? "it" : "all of them"} at the signal, so this signal could not have been shown live.` }[sent.live_had_them] ?? `It is not known if the live program had ${it} before the signal.`;
  const times = firstThree([...starts].sort((a, b) => b - a).map((at) => stretch(at, at + 4 * HOUR)));
  return { value, text: `OF2 looks back at 42 candles of 4 hours. Our own data had ${one ? "a gap in this one, so the exchange’s public candle was" : `gaps in ${count(starts.length)} of them, so the exchange’s public candles were`} used: ${times}. ${live}` };
}

// ---------- the rehearsal: numbers only, no side, no price ----------
const SHORT = { "OF1 heavy": "heavy trading after the break", "OF2 heavy_a": "heavy trading at the first test", "OF2 heavy_b": "heavy trading at the second test", "OF3 heavy": "heavy trading in the break", "OF3 thin": "thin orders ahead of the break" };
const STATES = [["yes", "Yes"], ["no", "No"], ["unknown", "Not known"]];
const strategyOf = (name) => `${name} · ${FLOW_NAMES[name] ?? "not known"}`;
const grouped = (rows, keyOf) => { const found = new Map(); for (const one of list(rows)) { const key = keyOf(one); found.set(key, [...(found.get(key) ?? []), one]); } return [...found].sort(([a], [b]) => (a < b ? -1 : 1)); };
// Hours are UTC in the answer; here each hour stands with the time in Colombo at which it begins.
const byHour = (title, rows, hour) => ({ title, columns: [title, "Hour from (Colombo) and number"], rows: grouped(rows, (one) => `${strategyOf(one.strategy)}, ${coinName(one.coin)}`).map(([name, all]) => [name, [...all].sort((a, b) => a[hour] - b[hour]).map((one) => `${clock(one[hour] * HOUR)}: ${count(one.count)}`).join(", ")]) });
const byState = (title, rows, key, keyOf) => ({ title, columns: [title, ...STATES.map(([, word]) => word)], rows: grouped(rows, keyOf).map(([name, all]) => [name, ...STATES.map(([state]) => count(all.find((one) => one[key] === state)?.count ?? 0))]) });
const partOf = (one) => `${one.strategy}: ${SHORT[`${one.strategy} ${one.part}`] ?? "a part that is not known"}`;
const inSeconds = (value) => (Number.isFinite(value) ? `${(value / 1000).toFixed(1)} s` : "not known");
export function rehearsalLines(rehearsal) {
  if (!rehearsal) return ["No number yet."];
  const sent = rehearsal.published_after_ms;
  return [...(sent?.count ? [`Published: ${count(sent.count)}, ${count(sent.within_30_seconds)} of them within 30 seconds. Time to publishing: middle ${inSeconds(sent.middle)}, longest ${inSeconds(sent.longest)}.`] : ["Nothing published yet."]),
    ...(rehearsal.check ? [`The morning check found ${many(rehearsal.check.signals, "price pattern", "price patterns")}.`] : ["The morning check has not run yet."])];
}
export function rehearsalTables(rehearsal) {
  if (!rehearsal) return [];
  const { check } = rehearsal;
  const lost = list(check?.no_pattern_for_lost_data).length;
  return [byHour("Price patterns, live", rehearsal.live_signals, "hour_utc"), byState("Parts of the order flow, live", rehearsal.parts, "state", partOf),
    ...(check ? [byHour("Price patterns, in the check", check.by_hour_utc, "hour"), byState("Parts of the order flow, in the check", check.parts, "state", partOf), byState("Order flow as a whole, in the check", check.flags, "flag", (one) => strategyOf(one.strategy)),
      { title: "Live against the check", columns: ["Live against the check", "Number"], rows: [...Object.entries(check.live_against_check ?? {}).map(([text, value]) => [text, count(value)]), ...(lost ? [["patterns that ended for lost data", count(lost)]] : [])] }] : [])].filter((one) => one.rows.length);
}

// ---------- the table of the month ----------
const HAND = 120;
// A cell is a text, or { text, title } when a result in it is cut to two decimals.
const cell = (parts) => { const join = (key) => parts.map((one) => (typeof one === "string" ? one : one[key])).join("; "); return join("text") === join("title") ? join("text") : { text: join("text"), title: join("title") }; };
const usdt = (value) => { const { text, title } = usdtResult(value); return { text: `${text} USDT a trade`, title: `${title ?? `${text} USDT`} a trade` }; };
const inRisk = (value) => signed(value.startsWith("-") ? `-${fixed(exact(value.slice(1)), 2)}` : fixed(exact(value), 2)).text;
// One group: its trades, and its figures only where the API sends them.
function groupText(group) {
  if (!Number.isFinite(group?.trades)) return "not known";
  const said = [many(group.trades, "trade", "trades")];
  if (isDecimal(group.usdt_a_trade_1_5x)) said.push(usdt(group.usdt_a_trade_1_5x));
  if (isDecimal(group.planned_losses_a_trade)) said.push(`${inRisk(group.planned_losses_a_trade)} times the planned loss`);
  if (Number.isFinite(group.winners)) said.push(`${count(group.winners)} gained`);
  return cell(said);
}
// With minus without: only when there are enough trades (`word` is null) and both figures are sent.
function differenceText({ word, yes, no }) {
  if (word !== null) return typeof word === "string" && word ? word : "not known";
  return isDecimal(yes?.usdt_a_trade_1_5x) && isDecimal(no?.usdt_a_trade_1_5x) ? cell([usdt(minus(yes.usdt_a_trade_1_5x, no.usdt_a_trade_1_5x))]) : "not known";
}
const withAndWithout = (one) => [groupText(one?.yes), groupText(one?.no), differenceText(one ?? {})];
const TESTS = [["heavy_a", "first test"], ["heavy_b", "second test"]];
const held = (value) => ({ yes: "yes", no: "no", true: "yes", false: "no" }[String(value)] ?? "not known");
// { reason: number }, {} when there is none.
const notCompared = (reasons) => Object.values(reasons ?? {}).filter(Number.isFinite).reduce((sum, one) => sum + one, 0);
// hours: "mine" or "all". Only the rows "by hand" (120 seconds). null: no table yet.
export function monthlyTable(body, hours = "mine") {
  const month = body?.monthly_table;
  if (!month || !Array.isArray(month.rows)) return null;
  const view = hours === "all" ? "all hours" : "his hours";
  const rows = (stop) => month.rows.filter((one) => FLOW_NAMES[one?.strategy] && one.view === view && one.stop === stop && one.delay === HAND).sort((a, b) => (a.strategy < b.strategy ? -1 : 1));
  const at = (value) => (Number.isFinite(value) ? value : NaN); // in ms, not days as the `from` and `until` of the list
  const [from, until] = [at(month.from), at(month.until) - DAY]; // `until` is not included: the last day is the one before
  const enough = Number.isFinite(month.needed?.comparable) ? `Figures come only from ${count(month.needed.comparable)} trades that can be compared, with at least ${count(month.needed.in_each_group)} in each group.` : "";
  const span = from === until ? day(from) : `${day(from)} to ${day(until)}`;
  const line = [Number.isFinite(from) && Number.isFinite(until) ? `${span}${month.part_month === true ? ", a part of a month" : ""}.` : null, hours === "all" ? "All 24 hours." : "Your hours.", "Entry 120 seconds after the signal, costs at 1.5 times.", enough].filter(Boolean).join(" ");
  const tables = [["close", "Close stop"], ["wide", "Wide stop"]].flatMap(([stop, title]) => {
    const found = rows(stop);
    const combined = found.flatMap((one) => (one.strategy === "OF3" ? list(one.four_combinations) : []));
    return [{ title, columns: [title, "With", "Without", "Difference", "Signals"], rows: found.flatMap((one) => [
      [strategyOf(one.strategy), ...withAndWithout(one), `${count(one.signals)}${notCompared(one.not_compared) ? `, ${count(notCompared(one.not_compared))} not compared` : ""}`],
      ...(one.strategy === "OF2" && one.each_test_apart ? TESTS.map(([key, words]) => [`OF2, ${words} alone`, ...withAndWithout(one.each_test_apart[key]), ""]) : [])]) },
    ...(combined.length ? [{ title: `${title}: OF3, its two parts`, columns: [`${title}: OF3, its two parts`, "Trades"], rows: combined.map((one) => [`heavy trading: ${held(one.heavy)}, thin orders: ${held(one.thin)}`, groupText(one)]) }] : [])];
  }).filter((one) => one.rows.length);
  const days = month.days_with_payment_interval_not_certain;
  const payments = days === undefined ? PAYMENTS_NOT_SENT : days > 0 ? `Funding payment times were not certain on ${many(days, "day", "days")} of this table.` : "";
  return { line, tables, last: month.final === true, payments };
}
