// The full page and the added card lines of every paper signal in the Practice
// signals panel (#516): VT-EMA, T1, R2, T3, signals not taken, and gold (S4).
// Pure: no DOM, no network. Nothing is guessed: a value the API does not send reads
// "not sent yet". What a hidden trade must not show never enters a view:
// - a trade whose entry time has come counts as open, also while the list still says "waiting";
// - an open trade without the owner's note comes from openTrades(), which has removed
//   its last price and result, and its chart is cut at the signal's candle;
// - a signal that came after such a trade, in the same coin, carries no figure at all (isLocked);
// - a trade with its note keeps back what moves with the price, while another one in its coin has none (otherNote).
// guarded() takes these figures out of the answer itself, before any screen reads it.
import { candleVolumeProfile } from "./chart-series.mjs";
import { PART_NAMES, isS4 } from "./practice-signals.mjs";
import {
  ANSWERS, OUTSIDE, PRICE_DECIMALS, between, blockedText, cardOf, clock, coinName, day, dayClock, dayWord, endingText, figure, isDecimal, ms, price, reasonText, rule, sideName, signed,
} from "./paper-record-state.mjs";
import { leftOutWords, notTakenWords, paperItems } from "./signal-lists.mjs";
import { SCALE, exact, fixed, levelSource, ratio } from "./signal-levels.mjs";
import { PROFILE_ROWS, VALUE_AREA } from "./signal-profile.mjs";

export { PRICE_DECIMALS, price };
export const NOT_SENT = "not sent yet";
export const AFTER_NOTE = "after your note";
export const NO_CHART = "The chart is not available now. Try again."; // only after a request that failed
// A turning price counts for the picture's height, and is drawn, only inside the high-low range of the candles in view
// (`top` to `low`) and a tenth of that range on each side. One rule for the page's chart and the Single chart.
export const isFar = (value, top, low) => value > top + (top - low) / 10 || value < low - (top - low) / 10;
export const NOT_IN_DATA = "The candle of this signal is not in these data.";
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const MONDAY = 4 * DAY; // 1970-01-05, a Monday
const STEP = { "15m": HOUR / 4, "1h": HOUR, "4h": 4 * HOUR, "1d": DAY };
const upper = (side) => String(side ?? "").toUpperCase();
const lower = (text) => text.charAt(0).toLowerCase() + text.slice(1);

// A practice signal's own text, as sent; only one longer than the step is shortened to it.
export function practicePrice(coin, value) {
  const places = PRICE_DECIMALS[coin];
  if (!isDecimal(value) || places === undefined || !value.includes(".")) return value;
  return value.split(".")[1].length > places ? fixed(exact(value), places) : value;
}

// ---------- what the API sends about the rule itself: the key "page" on each row ----------
// Absent or null: "not sent yet". A null value inside it: not known, with its reason.
const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const pageOf = (item) => (isObject(item.raw.page) ? item.raw.page : null);
const EMPTY = Object.freeze({});
export function ruleFigures(item) {
  const page = pageOf(item);
  const now = item.list !== "paper"; // these values are of now, never facts of something that has ended
  const past = now && !item.active;
  const from = past ? EMPTY : page ?? EMPTY;
  const text = (value) => (isDecimal(value) ? value : null);
  const costs = isObject(from.costs) ? from.costs : EMPTY;
  const values = isObject(from.values) ? from.values : EMPTY;
  const information = isObject(from.for_information) ? from.for_information : EMPTY;
  const own = item.list === "practice" ? text(item.raw.costs?.round_trip_percent) : null;
  return {
    gap: past ? "not known: the values sent are of now" : page ? "not known" : NOT_SENT,
    sent: Boolean(page) && !past, problem: past ? null : text0(from.problem), closeAt: ms(from.close_at), lastClose: text(from.last_close),
    costShare: text(costs.share_of_risk_percent), costPercent: text(costs.round_trip_percent) ?? own, countedShare: text(costs.counted_share_of_risk_percent), countedPercent: text(costs.counted_round_trip_percent),
    turns: text(from.turning_price), beyond: ["above", "below"].includes(from.turns_when_close_is) ? from.turns_when_close_is : null, fast: text(now ? from.ema20 : values.ema20), slow: text(now ? from.ema50 : values.ema50),
    volatility: text(from.yearly_volatility_percent), partNow: text(from.part_of_account_percent), resetAt: ms(from.next_reset_at), funding: text(from.funding_while_open_percent),
    values, marks: isObject(from.trend_and_volume) ? from.trend_and_volume : EMPTY, event: isObject(from.event_risk) ? from.event_risk : null,
    entry: text(information.entry_price), stop: text(information.stop_price), stopUnknown: isObject(from.for_information) && information.stop_price === null,
    levels: isObject(from.levels) ? { values: from.levels.values ?? {}, unknown: from.levels.not_known ?? {} } : null,
  };
}
const text0 = (value) => (typeof value === "string" && value ? value : null);
// The turning price of a rule without a stop: sent, impossible at the next close, or not known.
const turnsText = (item, figures) => (figures.turns ? price(item.coin, figures.turns)
  : { text: figures.sent && !figures.problem && figures.fast ? "none" : figures.gap });
const NO_TURN = "no price above zero can turn it at the next close";

// ---------- hidden trades ----------
export const isGold = (item) => item.list === "practice" && isS4(item.raw);
export const isHidden = (item) => item.list === "paper" && (["open", "entered"].includes(item.kind) || item.due === true) && !item.raw.mark;
const hiddenOthers = (item, items) => items.filter((one) => one.coin === item.coin && one.key !== item.key && isHidden(one));
// It still waits, and the record will probably not take it: no estimate, a reason instead.
const leftOut = (item) => item.kind === "waiting" && !item.raw.about && Boolean(item.raw.likely_reason);
// ---------- the older note first ----------
// Two questions, asked here and nowhere else. "Older" and "later": by the signal's time; at the same time neither is the later one.
// The screen looks itself, and the API says it too: either is enough to close, neither opens what the other closes.
// 1. CLOSED: later than a hidden trade in its coin. Every figure of it would show how that trade is doing.
export const isLocked = (item, items) => item.list === "paper" && (pageOf(item)?.status === "AFTER_YOUR_NOTE" || hiddenOthers(item, items).some((one) => !(one.at >= item.at)));
// 2. RUNNING FIGURES WAIT: it is open and has its note, but another hidden trade is in its coin. null, or that trade (the oldest):
// { key, at, word }. Number 1 comes first.
export function otherNote(item, items) {
  if (item.list !== "paper" || !item.active || !item.raw.mark || isLocked(item, items)) return null;
  const other = oldestOf(hiddenOthers(item, items)) ?? named(item.raw.running_after_note_on, items);
  return other && other.key !== item.key ? { ...other, word: other.at > item.at ? "later" : "other" } : null;
}
const oldestOf = (some) => some.reduce((first, one) => (first && !(one.at < first.at) ? first : one), null);
// A signal by its name, "rule:coin:side:time": from the lists, else what the name itself says.
function named(id, items) {
  if (typeof id !== "string") return null;
  const [key, coin, side, ...time] = id.split(":");
  return items.find((one) => one.key === `paper:${id}`) ?? { key: `paper:${id}`, list: "paper", strategy: rule(key).code, coin, at: ms(time.join(":")), raw: { signal_id: id, side }, missing: true };
}
// The trade whose note comes first, as an item: the oldest hidden one of the coin. null: not known.
function firstOf(item, items) {
  return oldestOf(hiddenOthers(item, items).filter((one) => !(one.at >= item.at))) ?? named(pageOf(item)?.signal_id_to_mark, items);
}
// Its key in the list; null when it is not there.
export function tradeToMark(item, items) {
  const first = firstOf(item, items);
  return first && !first.missing && first.key !== item.key ? first.key : null;
}
export const afterOther = ({ word }, coin) => `${AFTER_NOTE} on the ${word} ${coinName(coin)} trade`;
// The one button or link of a signal that waits for another note: where it leads, and its words. `on`: notes can be saved.
export function noteLink(item, items, on = true) {
  if (!on || item.list !== "paper") return null;
  const coin = coinName(item.coin);
  if (isLocked(item, items)) { const key = tradeToMark(item, items); return key && { key, text: `Mark the older ${coin} trade ›`, first: `Mark the older ${coin} trade first ›` }; }
  const other = otherNote(item, items);
  return other && !other.missing ? { key: other.key, text: `Mark the ${other.word} ${coin} trade ›`, first: `Mark the ${other.word} ${coin} trade first ›` } : null;
}

// The answer without these figures, in the API's own way: null in their place. An older API still sends them.
const RUNNING = ["last_price", "last_close", "open_result_after_entry_cost_usdt", "open_result_pct_of_trade", "funding_so_far_usdt", "funding_counted_to"];
const CLOSED = [...RUNNING, "entry_price", "stop_price", "size_usdt", "risk_usdt", "about", "result_after_costs_1_5x_usdt", "trend_and_volume", "exit_price", "exit_reason", "exit_at"];
const without = (row, names) => Object.fromEntries(Object.entries(row).map(([name, value]) => [name, names.includes(name) ? null : value]));
export function guarded(desk, now) {
  if (!desk) return desk;
  const items = paperItems(desk, now);
  const own = new Map(items.map((item) => [item.raw.signal_id, item]));
  const hidden = items.filter(isHidden); // all that the two questions look at
  const itemOf = (id) => own.get(id) ?? named(id, []);
  const closed = (id) => typeof id === "string" && isLocked(itemOf(id), hidden);
  const row = (one) => {
    if (closed(one.signal_id)) return { ...without(one, CLOSED), page: { status: "AFTER_YOUR_NOTE", signal_id_to_mark: firstOf(itemOf(one.signal_id), hidden)?.raw.signal_id ?? null }, can_mark: false };
    return own.has(one.signal_id) && otherNote(own.get(one.signal_id), hidden) ? without(one, RUNNING) : one;
  };
  const each = (some, make) => (Array.isArray(some) ? some.map(make) : some);
  const finished = desk.finished_trades;
  return { ...desk, open_trades: each(desk.open_trades, row), signals_not_taken: each(desk.signals_not_taken, row),
    finished_trades: Array.isArray(finished?.trades) ? { ...finished, trades: neutral(finished.trades.map(row), closed) } : finished,
    today: { ...desk.today, signals: each(desk.today.signals, row), exits: each(desk.today.exits, (one) => (closed(one.signal_id) ? without(one, CLOSED) : one)) },
    differences: each(desk.differences, (one) => (closed(one.signal_id) ? { ...one, closed: true, check: one.check && without(one.check, CLOSED), record: one.record && without(one.record, CLOSED) } : one)) };
}
// The API puts the last end first. That place would tell when a closed one ended: they stand first, by their signals' times.
function neutral(trades, closed) {
  const wait = trades.filter((one) => closed(one.signal_id)).sort((a, b) => ms(b.signal_at) - ms(a.signal_at) || (a.signal_id < b.signal_id ? -1 : 1));
  return [...wait, ...trades.filter((one) => !wait.includes(one))];
}

export const chartAllowed = (item, items) => !isHidden(item) && !isLocked(item, items) && !otherNote(item, items);
// Of a signal that will probably be left out nothing is drawn while its prices are not sent.
export const nothingToDraw = (item) => leftOut(item) && !ruleFigures(item).entry;

export function amberLine(item, items) {
  if (!hiddenOthers(item, items).length && !isLocked(item, items) && !otherNote(item, items)) return null;
  if (isHidden(item) && !isLocked(item, items)) return null; // this is the page on which that note is saved
  const coin = coinName(item.coin);
  const other = otherNote(item, items);
  if (other) return `Your mark is needed for ${coin} in the Paper record: ${other.word === "later" ? "a later" : "another"} trade has no note yet. This page shows nothing newer than that trade’s signal.`;
  return `Your mark is needed for ${coin} in the Paper record. Save it before you read this ${coin} page${isLocked(item, items) ? "." : ": its chart, last price and result can show how your open trade is doing."}`;
}

// ---------- the same coin in other lists: the direction only ----------
const codeOf = (item) => (item.list === "vt" ? "VT-EMA" : item.strategy);
const othersOf = (item, items) => items.filter((one) => one.active && one.coin === item.coin && one.strategy !== item.strategy);
// How the other lists do ends or turns with the price: while the note is missing, they are not named here.
const othersWait = (item, items) => isHidden(item) || isLocked(item, items);
const against = (item, one) => upper(item.raw.side) !== upper(one.raw.side);
// `complete`: every list could be read.
export function otherLists(item, items, complete = true) {
  if (othersWait(item, items)) return `Other lists: ${AFTER_NOTE}`;
  const others = othersOf(item, items);
  if (!others.length) return `Other lists: ${complete ? "—" : "not known now"}`;
  return `Other lists: ${others.map((one) => `${codeOf(one)} ${upper(one.raw.side)}, ${against(item, one) ? "against" : "with"} this one`).join("; ")}`;
}
function othersBox(item, items, complete) {
  if (othersWait(item, items)) return { said: [`Other lists: ${AFTER_NOTE}.`], note: "Only the direction is compared. The lists are never added together." };
  const others = othersOf(item, items);
  const said = others.map((one) => `${codeOf(one)}${one.list === "paper" ? " in the Paper record" : ""} is ${upper(one.raw.side)} on ${one.timeframe}: ${against(item, one) ? "against" : "the same way as"} this one.${isHidden(one) ? " It needs your mark." : ""}`);
  if (!others.length) said.push(complete ? `No other list has a signal in ${coinName(item.coin)} now.` : "Not known now: not every list could be read.");
  if (!item.active && item.kind !== "not-taken") said.push("This trade has ended.");
  return { said, note: "Only the direction is compared. The lists are never added together." };
}

// ---------- signal strength: three quality checks, as sent (form B) ----------
// Nothing is added up here: "2 of 3" is what the API says. It is part of no rule and of no practice star or count.
// null: this list has none (order flow). A hidden trade shows its points: they were fixed before its entry.
const PARTS = ["costs", "level", "trend", "event_risk", "order_flow"];
const whole = (value) => Number.isInteger(value) && value >= 0;
// The squares of one part: lit for its points; dark, "?" or dashed by its state.
function squaresOf(part) {
  if (!isObject(part) || !whole(part.max)) return [];
  const other = { YES: "off", NO: "off", DOES_NOT_COUNT: "na" }[part.state] ?? "unknown";
  return Array.from({ length: part.max }, (_, at) => (part.state === "YES" && at < part.points ? "on" : other));
}
const SPOKEN = { DOES_NOT_COUNT: "does not count", YES: null, NO: null };
export function strengthOf(item, items) {
  if (!["vt", "paper"].includes(item.list) && !isGold(item)) return null;
  const title = "Signal strength";
  if (isLocked(item, items)) return { title, state: "after-note", beside: AFTER_NOTE, note: "The points open after your note on the older trade in this coin.", rows: [] };
  const sent = pageOf(item)?.strength;
  if (sent?.status === "NOT_SCORED") return { title, state: "not-scored", beside: "not scored", note: "This rule has no stop and no price level. The points cannot be counted, so none are shown.", rows: [] };
  if (sent?.status !== "SCORED" || !whole(sent.points) || !whole(sent.out_of) || sent.points > sent.out_of || !isObject(sent.parts)) return { title, state: "not-sent", beside: NOT_SENT, note: "The program does not send the points yet.", rows: [] };
  const unknown = Math.min(sent.out_of - sent.points, PARTS.flatMap((name) => squaresOf(sent.parts[name])).filter((one) => one === "unknown").length);
  const text = `${sent.points} of ${sent.out_of}`;
  return { title, state: "scored", beside: "no stars", text, spoken: `${text} points`, tip: `${text} points: quality checks, not a win chance`,
    squares: Array.from({ length: sent.out_of }, (_, at) => (at < sent.points ? "on" : at < sent.out_of - unknown ? "off" : "unknown")),
    note: "Points count quality checks. They are not a win chance. They are not part of this rule and change nothing in the record.",
    rows: PARTS.map((key) => { const part = sent.parts[key]; const squares = squaresOf(part); return { key, name: PART_NAMES[key], squares, spoken: !squares.length ? null : part.state in SPOKEN ? SPOKEN[part.state] ?? `${part.points} of ${part.max} points` : "not known", text: text0(part?.reason) ?? NOT_SENT }; }) };
}

// ---------- the added card lines ----------
export function cardExtras(item, items, complete) {
  const figures = ruleFigures(item);
  const locked = isLocked(item, items);
  const plain = item.list === "vt" || isGold(item);
  const value = plain ? figures.costPercent : figures.costShare;
  const cost = locked ? `cost: ${AFTER_NOTE}` : !isDecimal(value) ? `cost: ${figures.gap}` : plain ? `cost ${figure(value)}% for in and out` : `cost ${figure(value)}% of the risk`;
  const others = otherLists(item, items, complete);
  if (item.list === "vt") return { cost, others, label: "Paper record — not proven", line: "No stop and no target. It ends when the trend turns." };
  const information = locked ? null : informationWords(item);
  if (item.kind === "not-taken") return { cost, others, label: "Not taken by the record", line: null, information }; // the reason stands beside it
  if (leftOut(item)) return { cost, others, label: "Lead — nothing passed", line: null, information };
  if (item.list === "paper") return { cost, others, label: "Lead — nothing passed", line: "Followed on paper only. No target price." };
  return { cost, others: null, label: null, line: null }; // gold keeps its own label, words and "Group / conflict"
}
// No trade, or probably none: its two prices are for information, and never an entry.
const noTrade = (item) => item.kind === "not-taken" || leftOut(item);
const informationWords = (item) => (noTrade(item) ? `For information, from the signal’s close. ${item.kind === "not-taken" ? "There is no paper trade." : "No paper trade yet."}` : null);
// The four figures of a card: [name, { text, title }, class].
export function cardCells(item, items) {
  const { raw, coin } = item;
  const figures = ruleFigures(item);
  const turns = turnsText(item, figures);
  if (item.list === "vt" && item.kind === "finished") return [["entry", price(coin, raw.entry_price)], ["stop", { text: "none" }], ["exit", price(coin, raw.exit_price)], ["ended", { text: day(ms(raw.closed_at)) }]];
  if (item.list === "vt") return [["entry", price(coin, raw.entry_price)], ["stop", { text: "none" }], ["turns at", turns, "ps-turns"], ["size, USDT", { text: figure0(raw.size_notional_usdt) }]];
  if (isGold(item)) return [["entry", price(coin, raw.plan?.entry)], ["stop", isDecimal(raw.plan?.stop) ? price(coin, raw.plan.stop) : { text: "none" }], ["turns at", turns, "ps-turns"], ["ends", { text: "by its rule" }]];
  const { entry, stop, size, risk } = planOf(item, items, "≈");
  const names = noTrade(item) ? ["signal close", "stop would be"] : ["entry", "stop"];
  return [[names[0], entry], [names[1], stop, "ps-stop"], ["size, USDT", size], ["loss at stop", risk]];
}
const figure0 = (value) => (isDecimal(value) ? figure(value) : "—");

// Entry, stop, size and loss of a paper signal, exact or as an estimate; a missing value is never a zero.
function planOf(item, items, sign) {
  const { raw, coin } = item;
  const none = { text: "–" };
  if (isLocked(item, items)) return { entry: { text: AFTER_NOTE }, stop: { text: AFTER_NOTE }, size: none, risk: none, from: {} };
  if (noTrade(item)) {
    const { entry, stop, stopUnknown, gap } = ruleFigures(item);
    const from = { entry_price: entry, stop_price: stop };
    return { entry: entry ? price(coin, entry) : { text: gap }, stop: stop ? price(coin, stop) : { text: stopUnknown ? "not worked out" : gap }, size: none, risk: none, from };
  }
  const known = isDecimal(raw.entry_price);
  const from = known ? raw : raw.about ?? {};
  const mark = known ? "" : sign;
  const plain = (value) => ({ text: isDecimal(value) ? `${mark}${figure(value)}` : "—" });
  return { entry: price(coin, from.entry_price, mark), stop: price(coin, from.stop_price, mark), size: plain(from.size_usdt), risk: plain(from.risk_usdt), from };
}

// ---------- the loss at the stop with costs ----------
// The three figures as sent, never worked out here. null: a figure is missing.
export function lossFigures(block) {
  if (!isObject(block) || ![block.planned, block.costs, block.total].every(isDecimal)) return null;
  return { planned: figure(block.planned), costs: figure(block.costs), total: figure(block.total) };
}
// Asked here and nowhere else, for the page and for the card "Your mark is needed". null: no line. The lock is looked at first. A trade
// keeps its line, letter by letter, until the same answer says that it has ended: never by its price, and never because a figure is missing.
export function lossAtStop(item, items) {
  if (isLocked(item, items) || item.list !== "paper" || !item.active || noTrade(item)) return null;
  return { sent: lossFigures(pageOf(item)?.loss_at_stop_usdt) };
}
export const LOSS_WORDS = "Costs are fees and slippage, counted 1.5 times. Not included: funding, and a price jump past the stop. So the real loss can be larger.";

// ---------- the page: words ----------
const T = {
  "t1-4h": { stop: "2 times the usual 4h move (ATR)", limit: "10 days. The rule has no target price: it stays in while the trend holds.", facts: "Averages at the signal", trend: true },
  "r2-1h": { stop: "worked out from the hourly move (ATR) for 24 hours", hours: 24, limit: "24 hours. The rule has no target price: reaching the average does not end the trade.", facts: "The day’s average price at the signal" },
  "t3-4h": { stop: "worked out from the hourly move (ATR) for 48 hours", hours: 48, limit: "48 hours. The rule has no target price.", facts: "Trend strength (ADX) at the signal", trend: true },
};
const LEFT_OUT = "The record leaves it out if signal or entry fall outside 08:30 to 22:30, if this rule already has a trade in this coin, or if its limits are full.";
const NO_STARS = "No stars were ever defined for this list. A tick means the point holds. It is no win chance.";

// Why the signal came, with its own figures: one sentence for the page and for the card of the Paper record, which also marks
// its main figures (every second part). null: a figure is not sent, or none may be shown.
export const whyNow = (item, items) => whyParts(item, items)?.join("") ?? null;
const whyParts = (item, items) => whySentence(item, items)?.split("*") ?? null;
function whySentence(item, items) {
  const { raw, coin } = item;
  if (item.list !== "paper" || isLocked(item, items)) return null;
  const { fast, slow, values } = ruleFigures(item);
  const up = upper(raw.side) === "LONG";
  const expects = ["finished", "ended", "not-taken"].includes(item.kind) ? "expected" : "expects";
  const way = `The rule ${expects} a ${up ? "rise" : "fall"}.`;
  const at = (value) => price(coin, value).text;
  const all = (...needed) => needed.every(isDecimal);
  const two = (value) => figure(fixed(exact(value), 2));
  if (raw.member_key === "t1-4h") return all(fast, slow) ? `The fast average price (EMA20, *${at(fast)}*) crossed ${up ? "above" : "below"} the slow one (EMA50, *${at(slow)}*) at this 4-hour candle. ${way}` : null;
  if (raw.member_key === "r2-1h") {
    const close = pageOf(item)?.signal_close;
    return all(close, values.distance_in_atr, values.day_average) ? `The 1-hour candle closed at *${at(close)}*. That is *${hourlyMoves(values.distance_in_atr)} hourly moves ${up ? "below" : "above"}* the average price of the day, ${at(values.day_average)}. The rule ${up ? "buys" : "sells"} when it is more than 2. It ${expects} the price to come back ${up ? "up" : "down"}.` : null;
  }
  if (raw.member_key !== "t3-4h" || !all(values.adx_before, values.adx, values.plus_di, values.minus_di)) return null;
  return `The trend strength (ADX) rose from *${two(values.adx_before)} to ${two(values.adx)}*. The rule needs a rise above 25. ${leads(values)} ${way}`;
}
// "The up side leads, 28 against 14."
function leads({ plus_di: plus, minus_di: minus }) {
  const up = exact(plus) > exact(minus);
  return `The ${up ? "up" : "down"} side leads, ${fixed(exact(up ? plus : minus), 0)} against ${fixed(exact(up ? minus : plus), 0)}.`;
}

// How far from the day's average: one decimal. A distance above 2 never reads "2.0": then it is cut, never rounded, at the first
// decimals that show it is above 2.
export function hourlyMoves(text) {
  const far = text.replace(/^-/, "");
  const short = fixed(exact(far), 1);
  if (short !== "2.0" || exact(far) <= exact("2")) return short;
  const [whole, part = ""] = far.split(".");
  return `${whole}.${part.slice(0, Math.max(2, part.search(/[1-9]/) + 1))}`;
}

function happening(item, items) {
  const { raw, kind } = item;
  const own = whyNow(item, items);
  if (own) return own;
  const up = upper(raw.side) === "LONG";
  if (item.list !== "paper" && !item.active) return `The fast daily average price (EMA20) was ${up ? "above" : "below"} the slow one (EMA50). The rule was a ${up ? "buyer" : "seller"} while that held.`;
  if (item.list !== "paper") return `The fast daily average price (EMA20) is ${up ? "above" : "below"} the slow one (EMA50). The rule stays a ${up ? "buyer" : "seller"} while that holds.`;
  const past = ["finished", "ended", "not-taken"].includes(kind);
  const has = past ? "had" : "has";
  const expects = past ? "expected" : "expects";
  const way = up ? "rise" : "fall";
  const far = isLocked(item, items) ? null : ruleFigures(item).values.distance_in_atr;
  const distance = isDecimal(far) ? hourlyMoves(far) : null;
  return {
    "t1-4h": `The fast average price (EMA20) ${has} crossed ${up ? "above" : "below"} the slow one (EMA50). The rule ${expects} a ${way}.`,
    "r2-1h": `Price was ${distance ? `${distance} times its usual hourly move` : "far"} ${up ? "below" : "above"} the average price of the day. The rule ${expects} it to come back ${up ? "up" : "down"}.`,
    "t3-4h": `A trend ${has} just become strong (ADX above 25) and ${past ? "pointed" : "points"} ${up ? "up" : "down"}. The rule ${expects} a ${way}.`,
  }[raw.member_key] ?? "";
}

const CLOSED_BY = { DIRECTION_CHANGE: "The trend turned", RECORD_STOPPED: "The record was stopped", LIQUIDATION: "Liquidated" };
const cell = (name, value, note, className) => ({ name, value, note, className });
const line = (text, tone = "muted", strong = null) => ({ text, tone, strong });
const row = (name, value, tone, edge = false) => ({ name, value: typeof value === "string" ? { text: value } : value, tone, edge });
const toneOf = (value) => ({ up: "win", down: "loss" }[signed(value).tone]);
const usdt = (value) => ({ text: signed(value, " USDT").text });
const amountRow = (name, value) => (isDecimal(value) ? row(name, usdt(value), toneOf(value)) : row(name, "not known"));
export const awayPercent = (from, to) => fixed(abs(ratio((to - from) * 100n, from)), 1);
const abs = (value) => (value < 0n ? -value : value);
const exactSigned = (text) => (text.startsWith("-") ? -exact(text.slice(1)) : exact(text));
const lost = (value) => (value.startsWith("−") ? value : `−${value}`);

const stopWords = (item, from) => {
  const [entry, stop] = [exact(from.entry_price), exact(from.stop_price)];
  return `${entry && stop ? `${awayPercent(entry, stop)}% away, ` : ""}${T[item.raw.member_key]?.stop ?? ""}`;
};
const exitAt = (exit) => (exit.exit_reason === "stop" ? between(ms(exit.exit_at)) : clock(ms(exit.exit_at)));

function endCell(item, items) {
  const { raw, kind, coin } = item;
  if (["finished", "ended"].includes(kind) && isLocked(item, items)) return cell("How it ended", { text: AFTER_NOTE }, "");
  if (kind === "finished") return cell("How it ended", { text: endingText(raw.exit_reason) }, `${day(ms(raw.exit_at))}, ${exitAt(raw)}, at ${price(coin, raw.exit_price).text}`);
  if (kind === "ended") return cell("How it ended", { text: raw.exit ? endingText(raw.exit.exit_reason) : "Ended" }, raw.exit ? `${day(ms(raw.exit.exit_at))}, ${exitAt(raw.exit)}` : "");
  const latest = ms(raw.latest_exit_at);
  if (raw.member_key === "t1-4h") return cell("How it ends", { text: "When the trend turns" }, `when the fast average crosses back, at the latest ${Number.isFinite(latest) ? dayClock(latest) : "after 10 days"}, or at the stop`);
  return cell("How it ends", { text: "When time is up" }, `after ${T[raw.member_key]?.hours ?? "some"} hours${Number.isFinite(latest) ? `, ${dayClock(latest)}` : ""}, or at the stop`);
}

function planBox(item, items) {
  const { raw, coin } = item;
  if (item.list !== "paper") {
    const figures = ruleFigures(item);
    const entry = item.list === "vt" ? raw.entry_price : raw.plan?.entry;
    const beyond = figures.beyond ?? (upper(raw.side) === "LONG" ? "below" : "above");
    const turns = figures.turns ? price(coin, figures.turns).text : null;
    const away = turns && figures.lastClose ? ` (${awayPercent(exact(figures.lastClose), exact(figures.turns))}% ${exact(figures.turns) < exact(figures.lastClose) ? "down" : "up"} from the last close)` : "";
    const none = turnsText(item, figures).text === "none";
    const when = turns ? `if the next daily close is ${beyond} ${turns}${away}` : none ? NO_TURN : `the price at which it turns: ${figures.gap}`;
    const gap = figures.fast && figures.slow ? ` The gap is ${awayPercent(exact(figures.slow), exact(figures.fast))}%.` : "";
    const ended = item.list === "vt" ? CLOSED_BY[raw.closed_by] ?? "By its rule" : "By its rule";
    const endedAt = ms(item.list === "vt" ? raw.closed_at : raw.outcome?.at);
    return { intro: null,
      cells: [cell("Entry", price(coin, entry), `${dayClock(item.at)}, the price at the daily close`), cell("Stop", { text: "none" }, "this rule has no stop price. See “turns” instead", "ps-plan-stop"),
        item.active ? cell("How it ends", { text: "When the trend turns" }, when)
          : cell("How it ended", { text: ended }, `${dayClock(endedAt)}${item.list === "vt" && isDecimal(raw.exit_price) ? `, at ${price(coin, raw.exit_price).text}` : ""}`)],
      lines: [line("No time limit, no target price.", "plain", "It ends only when the averages cross."),
        ...(item.active ? [line(`Now${Number.isFinite(figures.closeAt) ? ` (daily close of ${dayClock(figures.closeAt)})` : ""}: ${figures.fast && figures.slow ? `EMA20 ${price(coin, figures.fast).text}, EMA50 ${price(coin, figures.slow).text}.${gap}` : `EMA20 and EMA50 ${figures.gap}.`}`, "warn"),
          line(turns ? `It turns ${when}.` : none ? `Now ${NO_TURN}.` : `The price at which it turns: ${figures.gap}.`, "warn")] : []),
        ...(isGold(item) && raw.stars_note ? [line(raw.stars_note, "warn")] : [])] };
  }
  const rules = T[raw.member_key] ?? {};
  const taken = !noTrade(item);
  const locked = isLocked(item, items);
  const { entry, stop, from } = planOf(item, items, "about ");
  const cells = [cell(taken ? "Entry" : "Signal close", locked && taken ? { text: `${clock(ms(raw.entry_at))}, price ${AFTER_NOTE}` } : entry, taken ? "the price 15 minutes after the signal candle" : "the price at the signal, for information"),
    cell(taken ? "Stop" : "Stop would be", stop, locked ? (taken ? "" : "for information") : `${stopWords(item, from)}${taken ? "" : ", for information"}`, "ps-plan-stop"), endCell(item, items)];
  const figures = ruleFigures(item);
  const { costShare, countedShare, stopUnknown, values, gap } = figures;
  const facts = { "t1-4h": figures.fast && figures.slow && `EMA20 ${price(coin, figures.fast).text}, EMA50 ${price(coin, figures.slow).text}`, "r2-1h": isDecimal(values.day_average) && price(coin, values.day_average).text, "t3-4h": isDecimal(values.adx) && `ADX ${figure(fixed(exact(values.adx), 2))}` }[raw.member_key];
  const [a, b] = [exact(from.entry_price), exact(from.stop_price)];
  return { intro: taken || locked ? null : informationWords(item), cells,
    lines: [line(LEFT_OUT, "plain", "Not taken if:"), line(`Time limit: ${rules.limit ?? NOT_SENT}`),
      ...(stopUnknown ? [line("The stop could not be worked out for this signal.", "warn")] : []),
      line(`${rules.facts}: ${locked ? AFTER_NOTE : facts || gap}.`, "warn"),
      line(locked ? `Costs: ${AFTER_NOTE}.` : `${a && b ? `Stop ${awayPercent(a, b)}% away: costs` : "Costs:"} ${costShare ? `${figure(costShare)}% of the risk` : gap}.`, "warn"),
      ...(countedShare && !locked ? [line(`As the record counts, at 1.5 times costs: ${figure(countedShare)}% of the risk.`)] : [])] };
}

// ---------- levels ----------
// `closed`: closed daily candles up to the last daily close used, newest last; null when they cannot be read.
function dailyLevels(closed) {
  if (!closed || closed.length < 7) return null;
  const week = closed.slice(-7);
  const most = (name, way) => week.map((one) => one[name]).reduce((a, b) => ((exact(b) - exact(a)) * way > 0n ? b : a));
  return [["yesterday’s high", week.at(-1).high], ["yesterday’s low", week.at(-1).low], ["high of the last 7 days", most("high", 1n)], ["low of the last 7 days", most("low", -1n)]];
}
const minusFirst = (text) => (text.startsWith("-") ? text.replace("-", "−") : `+${text}`);
// [role, source, price] rows into the table's cells: highest price first.
export function levelRows(coin, side, entryText, stopText, notional, costPercent, rows, withR) {
  const entry = exact(entryText);
  const sign = side === "SHORT" ? -1n : 1n;
  const gap = isDecimal(stopText) ? abs(entry - exact(stopText)) : null;
  const cost = isDecimal(costPercent) ? exact(costPercent) : null;
  const wide = notional ?? null;
  return rows.filter(([, , value]) => isDecimal(value)).sort((a, b) => (exact(b[2]) > exact(a[2]) ? 1 : exact(b[2]) < exact(a[2]) ? -1 : 0)).map(([role, source, value, className]) => {
    const move = sign * (exact(value) - entry);
    const own = role === "Entry";
    const placed = role ?? (move > 0n ? "In the way" : gap !== null && -move > gap ? "Beyond the stop" : "Behind the entry");
    const profit = cost === null || wide === null ? null : (wide * ratio(move, entry)) / SCALE - (wide * cost) / (100n * SCALE);
    return { className: className ?? (placed === "In the way" ? "way" : "behind"), cells: [{ text: placed }, { text: source }, price(coin, value),
      ...(withR ? [{ text: own ? "0" : `${minusFirst(fixed(ratio(move, gap), 1))}R` }] : []),
      { text: own ? "–" : `${minusFirst(fixed(ratio(move, entry) * 100n, 1))}%` }, { text: own ? "–" : profit === null ? "not known" : minusFirst(fixed(profit, 1)) }] };
  });
}
function levelsBox(item, items, context) {
  const { raw, coin } = item;
  const figures = ruleFigures(item);
  const title = "Levels in this signal";
  if (isLocked(item, items)) return { title, words: [line(AFTER_NOTE, "warn")] };
  if (item.list !== "paper") {
    const entry = item.list === "vt" ? raw.entry_price : raw.plan?.entry;
    const daily = dailyLevels(context.daily);
    if (!item.active) return { title, words: [line("Not shown: the values the API sends are of now, and this one has ended.")] };
    if (!isDecimal(entry)) return { title, words: [line("Not worked out: the entry price is not known.")] };
    const size = item.list === "vt" ? sizeByRule(item, context.settings) : exact("100");
    const rows = levelRows(coin, upper(raw.side), entry, null, size, figures.costPercent, [["Entry", "entry price", entry, "entry"], ["Turns here", "the averages cross, if the next close is beyond it", figures.turns, "turns"],
      [null, "fast average, EMA20", figures.fast], [null, "slow average, EMA50", figures.slow], ...(daily ?? []).map(([source, value]) => [null, source, value])], false);
    const missing = [...(daily ? [] : [["Yesterday and the last 7 days", "not available now"]]), ...(figures.fast ? [] : [["EMA20 and EMA50", figures.gap]]), ...(figures.turns ? [] : [["The price at which it turns", turnsText(item, figures).text === "none" ? NO_TURN : figures.gap]])];
    return { title, columns: ["Level", "Source", "Price", "Move", "USDT*"], rows, missing,
      words: [line(`As of the last daily close${Number.isFinite(context.dailyTo) ? `, ${dayClock(context.dailyTo)}` : ""}. USDT for a position of ${size === null ? NOT_SENT : `${figure(fixed(size, 0))} USDT`} (${item.list === "vt" ? `the rule’s size on your ${figure(context.settings.account)} USDT` : "as an example"}).`)],
      foot: `* counted from the entry, if price reaches the level, after costs; funding not included.${item.list === "vt" ? " The size box counts from the last price, so its figure for “turns” is different." : ""} No R column: without a stop there is no fixed risk to compare with.` };
  }
  const { from } = planOf(item, items, "");
  const missing = figures.levels ? unknownLevels(figures.levels.unknown) : [["Levels known at the signal", figures.gap]];
  const more = [...Object.entries(figures.levels?.values ?? {}).map(([name, value]) => [null, levelSource(name), value]),
    [null, "EMA50 at the signal", figures.slow], [null, "the day’s average at the signal", figures.values.day_average]];
  if (!isDecimal(from.entry_price) || !isDecimal(from.stop_price)) return { title, columns: ["Level", "Source", "Price", "R", "Move", "USDT*"], rows: [], missing: [[noTrade(item) ? "Signal close and stop" : "Entry and stop", figures.stopUnknown ? "the stop could not be worked out" : figures.gap], ...missing], words: [line("Levels as they were at the signal.")], foot: LEVELS_FOOT };
  const position = sizeByStop(from, figures.costPercent, context.settings);
  // Without a trade the two prices have the same names as on the card.
  const named = (rows) => (noTrade(item) ? rows.map((one) => ({ ...one, cells: one.cells.map((said, at) => (at < 2 ? { ...said, text: NO_ENTRY[said.text] ?? said.text } : said)) })) : rows);
  return { title, columns: ["Level", "Source", "Price", "R", "Move", "USDT*"], missing,
    rows: named(levelRows(coin, upper(raw.side), from.entry_price, from.stop_price, position, figures.costPercent,
      [["Entry", "entry price", from.entry_price, "entry"], ["Stop", "the rule’s own stop", from.stop_price, "stop"], ...more], true)),
    words: [line(`Levels as they were at the signal. Sized with your account and risk from “size it safely”: position ${position === null ? (figures.costPercent ? "not known" : figures.gap) : `${figure(fixed(position, 2))} USDT`}.`)], foot: LEVELS_FOOT };
}
const NO_ENTRY = { Entry: "Signal close", "entry price": "the price at the signal", Stop: "Stop would be", "Behind the entry": "Behind the close" };
const LEVEL_REASONS = { NEEDS_1M_CANDLES: "not known: this record keeps no 1-minute prices", CANDLES_MISSING: "not known: candles are missing" };
export function unknownLevels(unknown) {
  const reasons = new Map();
  for (const [name, reason] of Object.entries(unknown)) reasons.set(reason, [...(reasons.get(reason) ?? []), levelSource(name)]);
  return [...reasons].map(([reason, names]) => [names.join(", "), LEVEL_REASONS[reason] ?? `not known: ${reason}`]);
}
const LEVELS_FOOT = "* result if price reaches the level, after costs; funding not included. No target: the rule has none. The levels are information and not part of the rule.";

// ---------- volume: the 7 days up to the signal's candle ----------
function volumeBox(item, items, candles) {
  const title = "Volume around this signal";
  if (item.list !== "paper") return { title, words: [line("Not worked out for daily signals: the 7 days it uses are only 7 daily candles, too few for a useful picture.", "plain"), line("Useful instead: the high and low of the last 7 days, in the table above.")] };
  if (isLocked(item, items)) return { title, words: [line(AFTER_NOTE, "warn")] };
  const { from } = planOf(item, items, "");
  const { stopUnknown, gap } = ruleFigures(item);
  return weekVolume(item, candles, [[noTrade(item) ? "Signal close" : "Entry", from.entry_price, gap], [noTrade(item) ? "Stop would be" : "Stop", from.stop_price, stopUnknown ? "not worked out" : gap]]);
}
// Where the prices of a signal sit in the volume of the 7 days up to its candle. own: [name, price, words when there is none].
export function weekVolume(item, candles, prices) {
  const title = "Volume around this signal";
  const step = STEP[item.timeframe];
  const end = Math.floor(item.at / step) * step;
  const week = (candles ?? []).filter((one) => one.at >= end - 7 * DAY && one.at + step <= end);
  const numeric = (text) => ({ numeric: Number(text) });
  const profile = week.length === (7 * DAY) / step ? candleVolumeProfile(week.map((one) => ({ values: { high: numeric(one.high), low: numeric(one.low), close: numeric(one.close), volume: numeric(one.volume) } })), { rows: PROFILE_ROWS, valueArea: VALUE_AREA }) : null;
  if (!profile) return { title, words: [line("Not available now: the candles of the 7 days before the signal could not be read.")] };
  const text = (value) => price(item.coin, value.toFixed(8)).text;
  const where = (value) => (Number(value) > profile.vah ? "above the busy area" : Number(value) < profile.val ? "below the busy area" : "inside the busy area");
  const own = ([name, value, gap]) => ({ className: "", cells: [{ text: name }, isDecimal(value) ? price(item.coin, value) : { text: gap }, { text: isDecimal(value) ? where(value) : "–" }] });
  return { title, columns: ["Level", "Price", "Where it sits"], missing: [],
    rows: [...prices.map(own), { className: "", cells: [{ text: "Busiest price (POC)" }, { text: text(profile.pocLine) }, { text: "most volume of the 7 days" }] },
      { className: "", cells: [{ text: "Busy area" }, { text: `${text(profile.val)} to ${text(profile.vah)}` }, { text: "70% of the volume" }] }],
    words: [line(`The 7 days up to the signal candle, ${dayClock(end - 7 * DAY)} to ${dayClock(end)} (Colombo), worked out from the ${item.timeframe} candles.`)],
    foot: "Information only: not a signal rule, and nothing after the signal is used." };
}

// ---------- the right column ----------
const RESULT_COMES = "comes after the update at 07:40";
// A result divided by the risk at the stop, one decimal.
const multiple = (result, risk) => (isDecimal(result) && isDecimal(risk) && exact(risk) > 0n ? `${minusFirst(fixed(ratio(result.startsWith("-") ? -exact(result.slice(1)) : exact(result), exact(risk)), 1))}R` : "not known");
function nextMonday(now) { return (Math.floor((now - MONDAY) / (7 * DAY)) + 1) * 7 * DAY + MONDAY; }
const midnight = (now) => Math.floor(now / DAY) * DAY; // 05:30 in Colombo: the daily close
// 07:40 in Colombo is 02:10 UTC.
const nextFigures = (now) => { const today = midnight(now) + 2 * HOUR + 600_000; return today > now ? today : today + DAY; };

// Costs in USDT, always with a minus, two decimals: `name` of what the API sends, times `half` / 2 (the record counts 1.5 times).
// Asked only for a finished trade and for an open one with its note: before that note the API sends them all the same.
function costRow(title, item, name, half = 2n) {
  const costs = pageOf(item)?.costs_usdt;
  const sent = isObject(costs) && isDecimal(costs[name]) ? abs(exactSigned(costs[name])) : null;
  return row(title, sent === null ? NOT_SENT : `−${figure(fixed((sent * half) / 2n, 2))} USDT`);
}
function tradeBox(item, items, desk, vt) {
  const { raw, kind, coin } = item;
  if (item.list === "vt" && kind === "finished") {
    return { title: "This paper position", rows: [isDecimal(raw.result_usdt) ? row("Result after costs and funding", usdt(raw.result_usdt), toneOf(raw.result_usdt)) : row("Result after costs and funding", "not known"),
      row("Average entry price", price(coin, raw.entry_price)), row("Exit price", isDecimal(raw.exit_price) ? price(coin, raw.exit_price) : "not known"), row("Ended", dayClock(ms(raw.closed_at)))], lines: [] };
  }
  if (item.list === "vt") {
    return { title: "This paper position", rows: [
      isDecimal(raw.open_result_pct) ? row(`Result so far, up to ${clock(ms(vt.computed_through))}`, signed(raw.open_result_pct, "%").text, toneOf(raw.open_result_pct)) : row("Result so far", "not known"),
      amountRow("In USDT", raw.open_result_usdt), row(`Price at the daily close of ${dayClock(ms(raw.close_at ?? vt.computed_through))}`, price(coin, raw.last_close)), row("Size in its paper account", isDecimal(raw.size_notional_usdt) ? `${figure(raw.size_notional_usdt)} USDT` : "not known"),
      row("Average entry price", price(coin, raw.average_entry_price)), amountRow("Funding while open", raw.funding_while_open_usdt)],
    lines: [line(`This list has its own paper account of ${isDecimal(vt.paper_capital_usdt) ? `${figure(vt.paper_capital_usdt)} USDT` : "its own"} for ${(vt.symbols ?? []).map(coinName).join(" and ")} together.`)] };
  }
  if (isGold(item)) {
    const percent = raw.outcome?.net_return_percent;
    const figures = ruleFigures(item);
    return { title: "This signal so far", rows: item.active ? [row(`Price at the daily close${Number.isFinite(figures.closeAt) ? ` of ${dayClock(figures.closeAt)}` : ""}`, figures.lastClose ? price(coin, figures.lastClose) : figures.gap), sinceEntry(item),
      figures.funding ? row("Funding while open", signed(figures.funding, "%").text, toneOf(figures.funding)) : row("Funding while open", figures.sent ? "none yet, or not known" : NOT_SENT)]
      : [isDecimal(percent) ? row("Result after costs", signed(percent, "%").text, toneOf(percent)) : row("Result after costs", "not known"), row("Ended", dayClock(ms(raw.outcome?.at)))],
    lines: item.active ? [line("The outcome is counted when the rule ends it.")] : [] };
  }
  const title = "This paper trade";
  if (isLocked(item, items)) return { title, rows: [...(kind === "not-taken" ? [] : [row("Entry", dayClock(ms(raw.entry_at)))]), row("Size", AFTER_NOTE), row("Loss at the stop, before costs", AFTER_NOTE), row("Result", leftOut(item) ? leftOutWords(raw) : kind === "not-taken" ? notTakenWords(item) : AFTER_NOTE)], lines: [] };
  // No trade, or probably none: no size and no loss, and under "Result" the words of the small card.
  if (noTrade(item)) return { title, rows: [...(kind === "not-taken" ? [] : [row("Entry", dayClock(ms(raw.entry_at)))]), row("Size", "–"), row("Loss at the stop, before costs", "–"), row("Result", kind === "not-taken" ? notTakenWords(item) : leftOutWords(raw))], lines: [line(informationWords(item), "plain")] };
  const { size, risk, from } = planOf(item, items, "about ");
  const sizeRow = row("Size", `${size.text} USDT`);
  const lossRow = row("Loss at the stop, before costs", isDecimal(from.risk_usdt) ? `${risk.text.startsWith("about") ? "about " : ""}${lost(figure(from.risk_usdt))} USDT` : "—", "loss");
  const entryRow = row("Entry", dayClock(ms(raw.entry_at)));
  const loss = lossAtStop(item, items);
  const withCosts = "Loss at the stop with costs";
  const lossRows = [lossRow, ...(!loss ? [] : loss.sent ? [row("Costs, if the stop is hit", `about ${lost(loss.sent.costs)} USDT`, null, true), row(withCosts, `about ${lost(loss.sent.total)} USDT`, "stop", true)] : [row(withCosts, NOT_SENT, null, true)])];
  const lossLines = loss?.sent ? [line(LOSS_WORDS)] : [];
  if (kind === "waiting" && !item.due) return { title, rows: [entryRow, sizeRow, ...lossRows, row("Result", "comes after the entry")], lines: [...lossLines, line(`Exact figures come when the entry candle has closed, at ${clock(ms(raw.exact_at))}.`), ...(raw.likely_reason ? [line(`It will probably not be taken: ${lower(reasonText(raw.likely_reason))}.`, "warn")] : [])] };
  if (isHidden(item)) return { title, rows: [entryRow, sizeRow, ...lossRows], lines: [...lossLines, line("Result and last price are hidden until you save your note.", "warn")] };
  const other = otherNote(item, items);
  if (kind === "open" && other) { const wait = afterOther(other, coin); return { title, rows: [row("Result so far", wait), row("Price then", wait), row("In multiples of the risk", wait), sizeRow, costRow("Entry cost, counted already", item, "in", 3n), ...lossRows], lines: [...lossLines, line("The exit cost comes when it ends.")] }; }
  if (kind === "open") {
    const value = raw.open_result_after_entry_cost_usdt;
    return { title, rows: [isDecimal(value) ? row(`Result so far, up to ${clock(ms(desk.record.computed_through))}`, usdt(value), toneOf(value)) : row("Result so far", "not known"), row("Price then", price(coin, raw.last_price)),
      row("In multiples of the risk", multiple(value, raw.risk_usdt)), sizeRow, costRow("Entry cost, counted already", item, "in", 3n), ...lossRows], lines: [...lossLines, line("The figures move once a day, at 07:40. The exit cost comes when it ends.")] };
  }
  if (kind === "finished") {
    const value = raw.result_after_costs_1_5x_usdt;
    const held = (ms(raw.exit_at) - ms(raw.entry_at)) / DAY;
    return { title, rows: [amountRow("Result after costs", value), row("In multiples of the risk", multiple(value, raw.risk_usdt)), row("Exit price", price(coin, raw.exit_price)), row("Ended", `${day(ms(raw.exit_at))}, ${exitAt(raw)}`),
      row("Held", Number.isFinite(held) ? `${held.toFixed(1)} days` : "not known"), sizeRow, costRow("Costs, at 1.5 times", item, "counted_round_trip")], lines: [] };
  }
  return { title, rows: [entryRow, sizeRow, ...lossRows, row("Result", RESULT_COMES)], lines: lossLines };
}

// Gold, still open: funding is in this figure already. The key missing: not sent; null: the API does not know it.
function sinceEntry(item) {
  const page = pageOf(item);
  const value = page?.result_so_far_percent;
  const name = "Since the entry, after costs";
  if (isDecimal(value)) return row(name, signed(signedFixed(value), "%").text, toneOf(value));
  return row(name, value === null ? "none yet, or not known" : NOT_SENT);
}
const signedFixed = (value) => fixed(exactSigned(value), 2);

// What the owner is asked: "ask" has the two questions; the rest is said in words.
function answerBox(item, items, desk, now) {
  const { raw } = item;
  if (item.list === "vt") return { title: "Your note", kind: "none", lines: [line("This list asks for no note.", "plain")] };
  if (isGold(item)) return { title: "My decision", kind: "gold", lines: [line("Gold signals use the existing “Record my decision” tab.", "plain"), line("One place to save, so nothing is counted twice.")] };
  if (item.kind === "not-taken") return { title: "Your note", kind: "none", lines: [line("The record did not take this signal, so there is no paper trade to judge.", "plain", "No note is asked.")] };
  const card = cardOf(raw, desk, now);
  if ((item.kind === "finished" || (item.kind === "ended" && isLocked(item, items))) && !raw.mark) return { title: "Your note", kind: "none", lines: [line("The trade ended without your note.", "plain", "No mark.")] };
  if (raw.mark?.counts === false) return { title: "Your note", kind: "saved", lines: [line(`The trade had already ended. ${ANSWERS(raw.mark)}`, "plain", "Note kept, but it counts as “No mark”.")] };
  if (raw.mark) return { title: "Your note", kind: "saved", lines: [line(ANSWERS(raw.mark), "plain", "Saved."), line(`It cannot be changed.${item.kind === "waiting" && !item.due ? ` The entry comes at ${clock(ms(raw.entry_at))}.` : ""}`)] };
  if (isLocked(item, items) && desk.marks.status === "ON") return { title: "Your note", kind: "none", lines: [line(`The two questions open after your note on the older ${coinName(item.coin)} trade.`, "warn")] };
  if (card.kind === "ask") {
    return { title: "Your note", beside: "· before you see the result", kind: "ask", id: raw.signal_id,
      lines: [line(`${item.kind === "waiting" && !item.due ? "You can answer now, before the entry." : "The result, the last price and the newer candles open after it."} Once saved, it cannot be changed. It is the same note as in the Paper record: save it here or there.`)] };
  }
  return { title: "Your note", kind: "none", lines: [line(card.text ?? "A note cannot be saved now.", card.kind === "blocked" ? "warn" : "plain", card.kind === "blocked" ? null : card.title)] };
}

// Holds, does not hold, not known (never counted as a tick).
const check = (name, state, text) => ({ name, state, text });
const NO_EVENT = { CALENDAR_NEWER_THAN_SIGNAL: "not known: the calendar was read after this signal", NOT_COVERED: "not known: the calendar does not cover this time" };
export function eventCheck(event, gap, span) {
  if (!event) return check("Event risk", "?", gap);
  if (event.status !== "KNOWN" || typeof event.high_impact_ahead !== "boolean") return check("Event risk", "?", NO_EVENT[event.reason] ?? `not known${event.reason ? `: ${event.reason}` : ""}`);
  return event.high_impact_ahead ? check("Event risk", "–", `high-impact event ahead: ${event.event?.name ?? "name not given"}, ${dayClock(ms(event.event?.at))}`)
    : check("Event risk", "✓", `no high-impact event in the ${event.hours ?? 12} hours ${span}`);
}
const holds = (name, yes, text) => check(name, yes ? "✓" : "–", text);
function checksBox(item, items) {
  const { raw, coin } = item;
  const figures = ruleFigures(item);
  const { values, gap } = figures;
  const unknown = (name) => check(name, "?", gap);
  const box = (rows, more = "") => ({ title: "Checks of this rule", beside: "no stars", note: NO_STARS + more, rows });
  const long = upper(raw.side) === "LONG";
  if (item.list !== "paper") {
    const { fast, slow, costPercent, volatility } = figures;
    const turned = raw.now?.differs_from_figures;
    const crossed = fast && slow ? holds("Averages", long ? exact(fast) > exact(slow) : exact(fast) < exact(slow), `now: EMA20 ${price(coin, fast).text} is ${awayPercent(exact(slow), exact(fast))}% ${exact(fast) < exact(slow) ? "below" : "above"} EMA50 ${price(coin, slow).text}`) : unknown("Averages");
    const same = item.list === "vt" && item.active && typeof turned === "boolean" ? holds("Same direction", !turned, turned ? "the rule’s direction has changed since this position" : "the rule’s direction now is the one of this position")
      : isGold(item) && fast && slow ? holds("Same direction", crossed.state === "✓", crossed.state === "✓" ? "the averages have not crossed back" : "the averages have crossed back") : unknown("Same direction");
    return box([crossed, same, check("Fixed stop", "–", "none. The loss has no fixed limit"),
      ...(item.list === "vt" ? [volatility ? holds("Calm market", exact(volatility) <= exact("10"), `price moves about ${figure(volatility)}% a year. The rule’s aim is 10%${exact(volatility) > exact("10") ? ", so its size is small" : ""}`) : unknown("Calm market")] : []),
      costPercent ? check("Costs", "✓", `${figure(costPercent)}% for in and out`) : unknown("Costs"), item.active ? eventCheck(figures.event, gap, "from now") : unknown("Event risk")]);
  }
  const rules = T[raw.member_key] ?? { };
  const locked = isLocked(item, items);
  const two = (text) => figure(fixed(abs(exactSigned(text)), 2));
  const known = (name, needs, make) => (locked ? check(name, "?", AFTER_NOTE) : needs.every(isDecimal) ? make() : unknown(name));
  const points = {
    "t1-4h": () => [known("Averages", [figures.fast, figures.slow], () => holds("Averages", long ? exact(figures.fast) > exact(figures.slow) : exact(figures.fast) < exact(figures.slow), `EMA20 ${price(coin, figures.fast).text} crossed EMA50 ${price(coin, figures.slow).text} at this candle`))],
    "r2-1h": () => [known("Distance", [values.distance_in_atr], () => holds("Distance", abs(exactSigned(values.distance_in_atr)) > exact("2"), `${hourlyMoves(values.distance_in_atr)} hourly moves from the day’s average${isDecimal(values.day_average) ? ` ${price(coin, values.day_average).text}` : ""}. The rule needs more than 2`)),
      known("Longer trend", [values.ema200_slope], () => { const fits = long ? exactSigned(values.ema200_slope) >= 0n : exactSigned(values.ema200_slope) <= 0n; return holds("Longer trend", fits, `the 200-hour average ${fits ? "does not point" : "points"} against the trade`); })],
    "t3-4h": () => [known("Trend strength", [values.adx_before, values.adx], () => holds("Trend strength", exact(values.adx) > exact("25") && exact(values.adx) > exact(values.adx_before), `ADX went from ${two(values.adx_before)} to ${two(values.adx)}. The rule needs a rise above 25`)),
      known("Direction", [values.plus_di, values.minus_di], () => { const up = exact(values.plus_di) > exact(values.minus_di); return holds("Direction", up === long, lower(leads(values)).slice(0, -1)); })],
  }[raw.member_key]?.() ?? [];
  const share = figures.costShare;
  const costs = known("Costs", [share], () => holds("Costs", exact(share) <= exact("10"), `costs are ${figure(share)}% of the risk (practice signals allow at most 10%)`));
  const mark = (name, value, yes, no) => (locked ? check(name, "?", AFTER_NOTE) : typeof value === "boolean" ? holds(name, value, value ? yes : no) : unknown(name));
  return box([...points, hoursCheck(item), costs, ...(rules.trend ? [mark("Long trend", figures.marks.trend, `price is ${long ? "above" : "below"} the 200-candle average`, `price is not ${long ? "above" : "below"} the 200-candle average`),
    mark("Volume", figures.marks.volume, "at least 1.5 times normal in the signal candle", "less than 1.5 times normal in the signal candle")] : []), locked ? check("Event risk", "?", AFTER_NOTE) : eventCheck(figures.event, gap, "after the signal")],
  ` ${rules.trend ? "Long trend, volume and event risk are" : "Event risk is"} information, not part of the rule.`);
}
// His hours, 08:30 to 22:30 in Colombo: from the signal's own time.
function hoursCheck({ raw, at }) {
  const minutes = (time) => { const [h, m] = clock(time).split(":").map(Number); return h * 60 + m; };
  if (!Number.isFinite(at)) return check("Your hours", "?", "the time is not known");
  if (raw.reason === OUTSIDE[1]) return check("Your hours", "–", "the entry fell outside 08:30 to 22:30");
  if (raw.reason === OUTSIDE[0] || minutes(at) < 510 || minutes(at) > 1335) return check("Your hours", "–", `the signal came at ${clock(at)}, outside 08:30 to 22:30`);
  return check("Your hours", "✓", "signal and entry are inside 08:30 to 22:30");
}

const typed = (text) => (isDecimal(text) && exact(text) > 0n ? exact(text) : null);
// VT-EMA: the rule's own share of the book, on the owner's account. Scaled by SCALE; null when not sent.
function sizeByRule(item, settings) {
  const share = item.raw.now?.target_share_of_book ?? item.raw.share_of_book;
  const account = typed(settings.account);
  return isDecimal(share) && account !== null ? (exact(share) * account) / SCALE : null;
}
// T1, R2, T3: risk ÷ (stop + cost), as a practice signal.
function sizeByStop(from, costPercent, settings) {
  const [entry, stop, account, risk] = [exact(from.entry_price), exact(from.stop_price), typed(settings.account), typed(settings.risk)];
  if ([entry, stop, account, risk].some((one) => !one) || !isDecimal(costPercent)) return null;
  const share = abs(ratio((stop - entry) * 100n, entry)) + exact(costPercent);
  return share > 0n ? ((account * risk) / SCALE) * SCALE / share : null;
}
const money = (value) => figure(fixed(value, 2));
const moved = (value) => signed(fixed(value, 2), " USDT").text;
const times = (value, account) => row("Position ÷ account", `${fixed(ratio(value, account), 2)}× (${value > account ? "needs leverage" : "no leverage needed"})`);
function sizeBox(item, items, settings) {
  const { raw, coin } = item;
  const figures = ruleFigures(item);
  const base = coinName(coin);
  if (isGold(item)) {
    if (!item.active) return { title: "If I take it: size it safely", inputs: false, rows: [], lines: [line("This signal has ended.")] };
    return { title: "If I take it: size it safely", inputs: false, rows: [row("With 100 USDT, 5% against it", "−5.00 USDT", "loss"), row("With 100 USDT, 10% against it", "−10.00 USDT", "loss"),
      row("Costs for in and out", isDecimal(figures.costPercent) ? `${figure(fixed(exact(figures.costPercent), 2))} USDT` : NOT_SENT)],
    first: "No safe size can be worked out. The rule has no stop price, and it names no size of its own.", lines: [line("Gold runs all day and night, and the loss has no fixed limit. The platform never places orders.")] };
  }
  if (isLocked(item, items)) return { title: "If I take it: size it safely", inputs: false, rows: [], lines: [line(AFTER_NOTE, "warn")] };
  const account = typed(settings.account);
  if (!item.active && item.list === "vt") return { title: "If I take it: size by this rule", inputs: false, rows: [], lines: [line("This position has ended.")] };
  if (item.list === "vt") {
    const size = sizeByRule(item, settings);
    const last = typed(figures.lastClose);
    const turns = typed(figures.turns);
    // From the last price to the price at which it turns: a gain when that lies on the good side.
    const move = size !== null && turns && last ? (upper(raw.side) === "SHORT" ? -1n : 1n) * ((size * ratio(turns - last, last)) / SCALE) : null;
    const against = (percent) => (size === null ? NOT_SENT : `−${money((size * percent) / 100n)} USDT`);
    return { title: "If I take it: size by this rule", inputs: "account",
      rows: size === null ? [row("Position by the rule", NOT_SENT)] : [row("Position by the rule", `${money(size)} USDT${last ? ` · ${fixed(ratio(size, last), 4)} ${base}` : ""}`), row("Part of the account, as held now", `${fixed(ratio(size, account) * 100n, 1)}%`),
        row("Part if it were set now", figures.partNow ? `${figure(figures.partNow)}%` : figures.gap),
        row("If price goes 5% against it", against(5n), "loss"), row("If price goes 10% against it", against(10n), "loss"),
        row(`If it goes to “turns”, from the last price${last ? ` (${price(coin, figures.lastClose).text}, ${dayClock(figures.closeAt)})` : ""}`, move !== null ? moved(move) : turnsText(item, figures).text === "none" ? "One daily close cannot turn it now." : turnsText(item, figures).text, move > 0n ? "win" : move < 0n ? "loss" : undefined), times(size, account)],
      lines: [line(`Size = 50% of the account × (10 ÷ ${figures.volatility ? `${figure(figures.volatility)}), where ${figure(figures.volatility)}% is how much price moves in a year now` : `how much price moves in a year, in %; ${figures.gap})`}. It is set on a Monday or when the direction changes, not in between. A stop size cannot be worked out, because the rule has no stop. The exchange’s smallest order can be larger than this size. The platform never places orders.`)] };
  }
  const { from } = planOf(item, items, "");
  const position = sizeByStop(from, figures.costPercent, settings);
  const risk = account !== null && typed(settings.risk) !== null ? (account * typed(settings.risk)) / (100n * SCALE) : null;
  const [entry, stop] = [exact(from.entry_price), exact(from.stop_price)];
  const own = isDecimal(raw.size_usdt) ? `The paper record itself used ${figure(raw.size_usdt)} USDT: 0.5% of 1,000 USDT at risk.` : item.kind === "not-taken" ? "The paper record did not take this signal." : "";
  return { title: "If I take it: size it safely", inputs: "both", rows: [row("Risk amount", risk === null ? "—" : `${money(risk)} USDT`),
    row("Position size (costs included)", position === null ? figures.costPercent ? "not known" : figures.gap : `${money(position)} USDT · ${fixed(ratio(position, entry), 4)} ${base}`),
    row("Loss if the stop is hit (with costs)", risk === null ? "—" : `−${money(risk)} USDT`, "loss"), row("Win", "no target price"), position === null ? row("Position ÷ account", figures.costPercent ? "not known" : figures.gap) : times(position, account)],
  lines: [line(`Size = risk ÷ (stop ${entry && stop ? `${fixed(abs(ratio((stop - entry) * 100n, entry)), 2)}%` : "not known"} + round-trip cost ${isDecimal(figures.costPercent) ? `${figure(figures.costPercent)}%` : figures.gap}). Left out: funding while held, a price gap through the stop. ${own} The platform never places orders.`.replace("  ", " "))] };
}

function timesBox(item, now, vt, context) {
  const { raw, kind } = item;
  const title = "Times (Colombo)";
  const signal = row("Signal candle closed", dayClock(item.at));
  if (item.list !== "paper") {
    const used = Number.isFinite(ruleFigures(item).closeAt) ? ruleFigures(item).closeAt : context.dailyTo;
    return { title, rows: [signal, row("Entry", dayClock(item.at)), ...(item.active ? [row("Last daily close used", Number.isFinite(used) ? dayClock(used) : "not known"), row("Next daily close", dayClock(midnight(now) + DAY)),
      ...(item.list === "vt" ? [row("Next daily figures", dayClock(nextFigures(now))), row("Size is set again", `Monday ${dayClock(Number.isFinite(ruleFigures(item).resetAt) ? ruleFigures(item).resetAt : nextMonday(now))}`)] : [])] : [row("Ended", dayClock(ms(item.list === "vt" ? raw.closed_at : raw.outcome?.at)))])] };
  }
  if (kind === "not-taken") return { title, rows: [signal, row("Entry", "none")] };
  return { title, rows: [signal, row("Entry", dayClock(ms(raw.entry_at))), ...(Number.isFinite(ms(raw.latest_exit_at)) && item.active ? [row("Ends at the latest", dayClock(ms(raw.latest_exit_at)))] : []), ...(item.active ? [row("Next daily figures", dayClock(nextFigures(now)))] : [])] };
}

// ---------- the chart ----------
// The served rows as { at (open), open, high, low, close, volume }, exact text kept; null when they are not candles.
export function readCandles(body) {
  const rows = Array.isArray(body?.perp_candles) ? body.perp_candles : null;
  const good = rows?.filter((one) => Number.isFinite(ms(one?.open_time)) && [one.open, one.high, one.low, one.close].every((value) => isDecimal(value) && exact(value) > 0n))
    .map(({ open_time, open, high, low, close, volume }) => ({ at: ms(open_time), open, high, low, close, volume }));
  return good?.length ? good : null;
}
// The candles a page may use. A hidden trade: nothing after its signal's candle, so nothing newer can reach the page.
// A signal later than a hidden trade: none at all.
export function allowedCandles(item, items, candles) {
  if (!candles || isLocked(item, items)) return null;
  const step = STEP[item.timeframe];
  const other = otherNote(item, items); // another note is missing: up to that trade's signal
  const until = isHidden(item) ? item.at : other ? Math.max(item.at, other.at) : undefined;
  return until === undefined ? candles : candles.filter((one) => one.at + step <= until);
}
const outAt = ({ list, kind, active, raw }, gold) => (list === "vt" ? ms(raw.closed_at) : kind === "finished" || raw.exit ? ms((raw.exit ?? raw).exit_at) : gold && !active ? ms(raw.outcome?.at) : NaN);
const pricesOf = (item, items) => (item.list === "paper" ? planOf(item, items, "").from : { entry_price: item.list === "vt" ? item.raw.entry_price : item.raw.plan?.entry });
// Which averages a rule has, by their curve's class.
const averagesOf = (item) => (item.list !== "paper" || item.raw.member_key === "t1-4h" ? [["fast", "EMA20"], ["slow", "EMA50"]] : item.raw.member_key === "r2-1h" ? [["fast", "day avg"]] : []);
const SQUARE = { on: "■", off: "□" };
// The rule's latest end, in hours after the entry, and in words.
const LIMITS = { "r2-1h": [24, "ends after 24 h"], "t3-4h": [48, "ends after 48 h"], "t1-4h": [240, "ends after 10 days at the latest"] };
// What is drawn of a signal, on its page and on the Single chart: the badge's words, the prices and the two times.
// Nothing in it says how a trade goes or went. A hidden trade has its entry and stop only. `plan`: drawn lighter, before
// the exact price is known; `limit`: the rule's latest end; `ends`: the same in words.
function shapeOf(item, items) {
  const { raw, coin } = item;
  const figures = ruleFigures(item);
  const closed = isHidden(item) || Boolean(otherNote(item, items));
  const left = leftOut(item) && !isHidden(item);
  const from = pricesOf(item, items);
  const about = item.kind === "waiting" && !isHidden(item) && !left ? "≈ " : "";
  const level = (name, value) => (isDecimal(value) ? { value: Number(value), text: `${name} ${price(coin, value, about).text}`, title: `${about}${value}` } : null);
  const plain = item.list !== "paper";
  const levels = { entry: level(noTrade(item) ? "close" : "entry", from.entry_price), stop: plain ? null : level("stop", from.stop_price), turns: level("turns", figures.turns) };
  const averages = averagesOf(item).map(([className, name]) => ({ className, name })); // their numbers are those of the curves' own ends
  if (closed) return { levels, averages, badge: null, zone: null, dashed: false, quiet: false, from: null, to: null, exit: null };
  const state = item.kind === "not-taken" ? "not taken" : !item.active ? "ended" : left ? "will probably be left out" : item.kind === "waiting" ? (item.due ? "entry time passed" : "waiting for entry") : "entered";
  const quiet = !item.active;
  const dashed = item.kind === "not-taken" || item.kind === "waiting";
  const both = Boolean(levels.stop && levels.entry);
  const entryAt = plain || item.kind === "not-taken" ? NaN : ms(raw.entry_at);
  const out = state === "ended" ? outAt(item, isGold(item)) : NaN;
  const points = strengthOf(item, items);
  const squares = points?.state === "scored" ? ` ${points.squares.map((one) => SQUARE[one] ?? "?").join("")}` : "";
  const name = `${codeOf(item)} ${upper(raw.side)}`;
  const [hours, words] = LIMITS[raw.member_key] ?? [];
  const limit = plain || item.kind === "not-taken" ? null : Number.isFinite(ms(raw.latest_exit_at)) ? ms(raw.latest_exit_at) : Number.isFinite(entryAt) && hours ? entryAt + hours * HOUR : null;
  return { levels, averages, quiet, dashed, plan: item.kind === "waiting" && !left, zone: plain ? "time" : both && !left && item.kind !== "not-taken" ? "stop" : null, limit, ends: item.active && limit !== null ? words : null,
    from: Number.isFinite(entryAt) ? entryAt : item.at, to: Number.isFinite(out) ? out : null,
    exit: item.kind === "finished" && isDecimal(raw.exit_price) ? Number(raw.exit_price) : null,
    badge: { short: name, words: [`${name}${squares}`, state, quiet ? "details ›" : "open ›"], label: `Open paper signal ${name} ${coin} ${item.timeframe}`,
      tip: [name, levels.entry?.text, plain ? "no stop" : levels.stop?.text, "paper signal, not an order"].filter(Boolean).join(" · ") } };
}
// Where a moment sits between the candles: candle i reaches from i − 0.5 to i + 0.5.
export function placeOf(opens, step, at) {
  if (!opens.length || !Number.isFinite(at)) return null;
  let lo = 0;
  let hi = opens.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (opens[mid] <= at) lo = mid; else hi = mid - 1; }
  const part = (at - opens[lo]) / step;
  return lo - 0.5 + (lo < opens.length - 1 ? Math.min(1, part) : part);
}

// ---------- the words over the Single chart, and beside the page's chart ----------
// "126" and "2.3": no decimals from 10 on.
const roundPercent = (from, to) => { const one = awayPercent(from, to); return exact(one) >= exact("10") ? fixed(abs(ratio((to - from) * 100n, from)), 0) : one.replace(/\.0$/, ""); };
function turnWords(item) {
  const { turns, beyond, lastClose } = ruleFigures(item);
  if (!turns) return null;
  const [at, last] = [exact(turns), lastClose ? exact(lastClose) : null];
  return `It turns if a daily close is ${beyond ?? (upper(item.raw.side) === "LONG" ? "below" : "above")} ${price(item.coin, turns).text}. ${last ? `That is ${roundPercent(last, at)}% ${at < last ? "down" : "up"} from the last close, outside this picture.` : "It is outside this picture."}`;
}
// The averages in words, as sent: at the signal, or at the last daily close. null: none, or not sent.
function averageWords(item) {
  const { fast, slow, values } = ruleFigures(item);
  const both = fast && slow ? `EMA20 ${price(item.coin, fast).text}, EMA50 ${price(item.coin, slow).text}` : null;
  if (item.list !== "paper") return both ? `At the last daily close: ${both}.` : null;
  const said = { "t1-4h": both, "r2-1h": isDecimal(values.day_average) ? `day average ${price(item.coin, values.day_average).text}` : null }[item.raw.member_key];
  return said ? `At the signal: ${said}.` : null;
}
export const spell = (from, to) => { const [count, name] = to - from >= DAY ? [Math.floor((to - from) / DAY), "day"] : [Math.max(0, Math.floor((to - from) / HOUR)), "hour"]; return count ? `${count} ${name}${count === 1 ? "" : "s"}` : "less than an hour"; };
const utcDay = (at) => day(at - 5.5 * HOUR); // the day a candle has on the chart's own axis
function barWords(item, shape, now) {
  const { raw, kind } = item;
  const plain = item.list !== "paper";
  const name = `${codeOf(item)}: ${upper(raw.side)}`;
  const [entry, closed] = [dayClock(shape.from), dayClock(item.at)];
  const waits = kind === "waiting";
  const head = kind === "not-taken" ? `${name}, signal of ${closed} (Colombo), not taken`
    : waits ? `${name}, ${item.due ? `the entry time ${entry} (Colombo) has passed, not checked yet` : `waiting for the entry at ${entry} (Colombo)`}`
      : item.active ? `${name} since ${entry} (Colombo), open for ${spell(shape.from, now)}`
        : shape.to === null ? `${name} since ${entry} (Colombo), ended` : `${name} from ${entry} to ${dayClock(shape.to)} (Colombo)`;
  const frame = plain ? `Yellow frame: the daily candle of ${utcDay(item.at - DAY)}. It closed on ${closed}, and the position began there.`
    : `Yellow frame: the ${item.timeframe} candle of the signal. It closed on ${closed}${kind === "not-taken" ? "." : waits ? `. The entry time is ${entry}.` : `, and the entry came on ${entry}.`}`;
  const open = item.active ? "is" : "was";
  const red = `Red part: from the entry to the stop${item.active ? "" : ", for the time it was open"}.`;
  const area = shape.dashed ? `Dashed lines: the plan${shape.plan ? `, as an estimate. ${red}` : " at the signal, for information."}` : { time: `Grey area: the time it ${open} open.`, stop: red }[shape.zone] ?? null;
  const first = item.list === "vt" && Number.isFinite(ms(raw.record_start)) && item.at === ms(raw.record_start) ? "The averages had crossed before. The position began when the record started." : null;
  return { head, frame, area, first, turn: turnWords(item), averages: averageWords(item), always: !plain, elsewhere: shape.averages.length ? `The averages are shown on ${item.timeframe}.` : null };
}
// The same signal on the Single chart. null: not allowed (its trade waits for the note).
export function chartPlan(item, items, now = Date.now()) {
  if (!chartAllowed(item, items) || nothingToDraw(item)) return null;
  const shape = shapeOf(item, items);
  return { ...shape, paper: true, key: item.key, coin: item.coin, timeframe: item.timeframe, own: item.at - STEP[item.timeframe], candle_close_time: new Date(item.at).toISOString(),
    said: barWords(item, shape, now), curves: (rows) => curvesOf(item, rows, 0, rows.length).curves };
}
// The averages as curves through the candles, worked out here, for display only: no text, check or label uses them.
// `allowed`: only closed candles this page may use. `first` to `last`: the part that is drawn. An EMA is drawn from the
// 200th candle on: before it, the first candle's price still weighs in it.
const LEAD_IN = 250;
const SETTLED = 199;
export function curvesOf(item, allowed, first, last) {
  const key = item.list === "paper" ? item.raw.member_key : "daily";
  const rows = allowed;
  const none = (note) => ({ curves: [], note: `No curve of the average is drawn: ${note}.` });
  // `text`: its name with the value at its own last closed candle.
  const named = (curve) => ({ ...curve, text: `${averagesOf(item).find(([className]) => className === curve.className)[1]} ${price(item.coin, curve.parts.at(-1).at(-1).value.toFixed(8)).text}` });
  const done = (curves) => ({ curves: curves.map(named), note: "Curves are drawn from public candles, for display only." });
  if (["daily", "t1-4h"].includes(key)) {
    if (rows.length < LEAD_IN) return none(`it needs at least ${LEAD_IN} candles, and ${rows.length} are there`);
    const ema = (days) => { let value = null; return rows.map((one) => { const close = Number(one.close); value = value === null ? close : value + (close - value) * 2 / (days + 1); return value; }); };
    const from = Math.max(first, SETTLED);
    if (last <= from) return none("too few candles are there before it");
    return done([["fast", 20], ["slow", 50]].map(([className, days]) => ({ className, parts: [ema(days).slice(from, last).map((value, at) => ({ at: at + from - first, value }))] })));
  }
  if (key !== "r2-1h") return { curves: [], note: null };
  // The day's average price, by volume: new at 00:00 UTC. A day whose first candle or a volume is missing has none.
  const parts = [];
  let day = null;
  rows.forEach((one, index) => {
    const start = Math.floor(one.at / DAY) * DAY;
    if (day?.start !== start) { day = { start, good: one.at === start, money: 0, volume: 0, points: [] }; parts.push(day.points); }
    day.good &&= isDecimal(one.volume) && (!day.points.length || rows[index - 1].at + STEP["1h"] === one.at);
    if (!day.good) return;
    day.money += (Number(one.high) + Number(one.low) + Number(one.close)) / 3 * Number(one.volume);
    day.volume += Number(one.volume);
    if (index >= first && index < last && day.volume > 0) day.points.push({ at: index - first, value: day.money / day.volume });
  });
  const drawn = parts.filter((points) => points.length);
  return drawn.length ? done([{ className: "fast", day: true, parts: drawn }]) : none("candles or volumes of the day are missing");
}
// Everything the drawing needs. `room`: how many candles fit; never more than 90 are shown. null: it cannot be drawn.
const MOST = 90;
export function chartView(item, items, candles, room, now = Infinity) {
  const allowed = allowedCandles(item, items, candles);
  const step = STEP[item.timeframe];
  const own = allowed?.findIndex((one) => one.at + step === item.at) ?? -1;
  if (own < 0) return null;
  const shape = shapeOf(item, items);
  const opens = allowed.map((one) => one.at);
  const [from, to, limit] = [shape.from, shape.to, shape.limit].map((at) => placeOf(opens, step, at ?? NaN));
  const last = to === null ? allowed.length : Math.min(allowed.length, Math.max(own + 1, Math.floor(to + 0.5) + 11));
  const first = Math.max(0, last - MOST, Math.min(last - room, own - 5));
  const closed = allowed.filter((one) => one.at + step <= now);
  const { curves, note } = curvesOf(item, closed, first, Math.min(last, closed.length));
  const other = otherNote(item, items);
  return { candles: allowed.slice(first, last), own: own < first ? null : own - first, hidden: isHidden(item) || Boolean(other), shape,
    ...(other ? { words: ["newer", "candles", "after the", `${other.word} note`], spoken: `up to the ${other.word} trade’s signal. Newer ones are left out until your note on it.` } : {}), curves, note,
    from: from === null ? null : from - first, to: to === null ? null : to - first, limit: limit === null ? null : limit - first, turn: turnWords(item) };
}
export function chartNote(item, asOf, items = []) {
  const { gap } = ruleFigures(item);
  const averages = averagesOf(item).length && (item.active || item.list === "paper") ? averageWords(item) ?? `${item.raw.member_key === "r2-1h" ? "The day’s average" : "EMA20 and EMA50"}: ${gap}.` : null;
  const own = `Yellow frame: the ${item.list === "paper" ? "signal’s candle" : "candle at which it started"}.`;
  const other = otherNote(item, items);
  return [other ? `${own} Newer candles are left out on purpose: they would show how the ${other.word} trade is doing before your note.` : isHidden(item) ? `${own} Newer candles are left out on purpose: they would show the result before your note.`
    : `${own} Futures research data${asOf ? ` as of ${dayClock(ms(asOf))} (Colombo)` : ""}, not live: display only, not evidence.`, ...(averages ? [averages] : [])];
}

// ---------- the card "Your mark is needed" of the Paper record ----------
// What was known when the signal's candle closed, for the two questions; nothing from after it. It uses the page's own
// rules and words.
const ON_MARK_CARD = ["costs", "trend", "event_risk"];
const NOT_IN_CHECKS = ["Costs", "Event risk"]; // they stand in the signal strength
const FOR_INFORMATION = ["Long trend", "Volume"];
export function markFacts(item, items) {
  if (isLocked(item, items)) return null; // closedCard()
  const sent = pageOf(item) !== null;
  const strength = strengthOf(item, items);
  const checks = checksBox(item, items);
  const [entry, stop] = noTrade(item) ? cardCells(item, items).map(([, value]) => value) : [];
  return { why: whyParts(item, items), information: noTrade(item) ? { entry, stop } : null,
    strength: { title: strength.title, squares: strength.squares ?? null, spoken: strength.spoken, text: strength.text, note: strength.state === "scored" ? "Points count quality checks. They are not a win chance." : strength.beside,
      rows: strength.rows.filter(({ key }) => ON_MARK_CARD.includes(key)) },
    checks: { title: checks.title, note: sent ? null : NOT_SENT, rows: sent ? checks.rows.filter(({ name }) => !NOT_IN_CHECKS.includes(name)).map((one) => ({ ...one, more: FOR_INFORMATION.includes(one.name) ? "For information" : null })) : [] } };
}
// Its small chart: the last `room` candles up to the signal's own and none after it, whatever the trade does now. The
// averages are named with the values as sent. null: nothing may be drawn, or the signal's candle is not in the data.
export function markChart(item, items, candles, room) {
  if (!candles || isLocked(item, items)) return null;
  const step = STEP[item.timeframe];
  const known = candles.filter((one) => one.at + step <= item.at);
  if (!known.length || known.at(-1).at + step !== item.at) return null;
  const first = Math.max(0, known.length - room);
  const { entry_price: entry, stop_price: stop } = pricesOf(item, items);
  const level = (name, value) => (isDecimal(value) ? { value: Number(value), text: `${name} ${price(item.coin, value).text}`, title: value } : null);
  const { fast, slow, values } = ruleFigures(item);
  const sent = item.raw.member_key === "r2-1h" ? { fast: values.day_average } : { fast, slow };
  const averages = averagesOf(item).map(([className, name]) => ({ className, name: isDecimal(sent[className]) ? `${name} ${price(item.coin, sent[className]).text}` : name }));
  const { curves, note } = curvesOf(item, known, first, known.length);
  return { candles: known.slice(first), own: known.length - first - 1, hidden: true, curves, note: averages.length && !curves.length ? note : null, from: known.length - first - 1.5, to: null, limit: null, turn: null,
    shape: { levels: { entry: level(noTrade(item) ? "close" : "entry", entry), stop: level("stop", stop), turns: null }, averages, badge: null, zone: null, dashed: true, quiet: true } };
}

// ---------- the page ----------
// context: { items (all lists), complete, desk, vt, settings, now, candles (the page's own timeframe) }.
export function signalPage(item, context) {
  const { items, desk, vt, settings, now } = context;
  const { raw, kind } = item;
  const plain = item.list !== "paper";
  const figures = ruleFigures(item);
  const usedTo = Number.isFinite(figures.closeAt) ? figures.closeAt : item.list === "vt" ? ms(vt.computed_through) : midnight(now);
  const closed = plain ? context.candles?.filter((one) => one.at + DAY <= usedTo) ?? null : null;
  const whole = closed?.length >= 7 && closed.at(-1).at + DAY === usedTo && closed.at(-1).at - closed.at(-7).at === 6 * DAY;
  const more = { settings, daily: whole ? closed : null, dailyTo: item.list === "vt" || whole ? usedTo : NaN };
  const days = Math.max(0, Math.floor((now - item.at) / DAY));
  const locked = isLocked(item, items);
  const { code, name } = plain ? { code: item.list === "vt" ? "VT-EMA" : raw.setup, name: item.list === "vt" ? "Daily trend" : raw.setup_name } : rule(raw.member_key);
  const on = desk?.marks.status === "ON";
  const words = locked && ["finished", "ended"].includes(kind) ? `ended, the rest ${AFTER_NOTE}` : { waiting: leftOut(item) ? lower(leftOutWords(raw)).replace(/\.$/, "") : item.due ? `the entry time ${clock(ms(raw.entry_at))} has passed, not checked yet` : `waiting for the entry at ${clock(ms(raw.entry_at))}`, entered: "entered", open: "entered", ended: "ended, result not in yet", finished: "closed", "not-taken": "not taken" }[kind];
  const result = kind === "finished" && !locked && isDecimal(raw.result_after_costs_1_5x_usdt) ? ` · ${signed(raw.result_after_costs_1_5x_usdt, " USDT").text} after costs · ${lower(endingText(raw.exit_reason))}` : "";
  const waits = (item.list === "vt" || (item.active && item.list === "paper")) && ms((item.list === "vt" ? vt : desk.record).computed_through) < midnight(now) && now < midnight(now) + 2 * HOUR + 600_000;
  const turned = item.list === "vt" && raw.now?.differs_from_figures === true
    ? `The rule’s direction changed on ${dayClock(ms(raw.now.applies_from))}: ${raw.now.direction === "flat" ? "no position" : `now ${upper(raw.now.direction)}`}. The next daily figures show it.` : null;
  return {
    heading: `${item.coin} PERP · ${item.timeframe} · ${code} ${name}`, label: item.list === "vt" ? vt.label : plain ? raw.label : desk.label,
    show: chartAllowed(item, items), amber: amberLine(item, items),
    line: plain ? `${upper(raw.side)} · ${item.list === "vt" ? "since" : "entered"} ${dayClock(item.at)} (Colombo)${item.active ? ` · open for ${days} ${days === 1 ? "day" : "days"}` : " · closed"}`
      : `${upper(raw.side)} · ${words}${result} · signal candle closed ${dayClock(item.at)} (Colombo)`,
    notes: [...(waits ? ["New figures at about 07:40."] : []), ...(turned ? [turned] : []), ...(figures.problem ? [figures.problem] : []), ...(plain && item.active && figures.sent ? ["The averages, the turning price, the costs and the event risk are of now, not of the signal."] : [])],
    first: noteLink(item, items, on), // the one button beside the amber line
    locked: locked ? { title: "The chart opens after your note.", text: `You have an open ${coinName(item.coin)} trade in the Paper record without a note. This signal came later: its price would show how that trade is doing.` } : null,
    happening: happening(item, items), plan: planBox(item, items), levels: levelsBox(item, items, more), volume: volumeBox(item, items, context.candles),
    strength: strengthOf(item, items), trade: tradeBox(item, items, desk, vt), answer: answerBox(item, items, desk, now), checks: checksBox(item, items), size: sizeBox(item, items, settings),
    times: timesBox(item, now, vt, more), others: othersBox(item, items, context.complete), toRecord: item.list === "paper",
  };
}

// ---------- the cards of the Paper record while another note comes first ----------
// The closed card: its box, its amber line and its one button. null: it is not closed. `card`: cardOf() of its row.
export function closedCard(item, items, desk, card, now) {
  if (!isLocked(item, items)) return null;
  const coin = coinName(item.coin);
  const { raw } = item;
  const on = desk.marks.status === "ON";
  if (!on) return { state: "off", title: "Figures after your note", text: `${blockedText(desk)} Until then this card stays closed.`, link: null };
  const link = noteLink(item, items);
  const rest = `${AFTER_NOTE} on the older ${coin} trade.`;
  if (card.mark) return { state: "noted", title: card.mark.counts === false ? card.title : `Note saved ${dayClock(ms(card.mark.marked_at))}.`, text: ANSWERS(card.mark), more: `Result and prices: ${rest}`, link };
  if (card.ended) return { state: "ended", title: `Ended. The rest ${AFTER_NOTE}`, text: `It ended before your note, so it counts as “No mark”. How it ended, its exit price and its result open ${rest}`, link };
  const title = `Mark the older ${coin} trade first`;
  const time = clock(ms(raw.entry_at));
  const first = firstOf(item, items);
  const left = leftOut(item);
  if (!left && (item.kind !== "waiting" || item.due)) return { state: "passed", title, text: `The entry time ${time} has passed. After the older note you can still mark this one while its trade is open. Question 1 is then “No, I missed it”.`, link, old: true };
  return { state: "waiting", title, link, old: true, amber: left ? null : `The entry of this signal is at ${time}. “In time” means before then, also when this card opens late.`,
    text: `You have an open ${coin} trade without a note${first ? `: ${tradeWords(first, now)}` : ""}. This signal came later, so its chart and prices would show how that trade is doing. Chart, prices, strength, checks and the two questions open here as soon as that note is saved.` };
}
// "T1, Buy, yesterday 13:30"
const tradeWords = (item, now) => `${item.strategy}, ${sideName(item.raw.side)}, ${dayWord(item.at, now)} ${clock(item.at)}`;
const asksNote = (item) => item.active && !item.raw.mark;
// What stands on top of an older card while a closed card of its coin waits for a note: the oldest of them.
export function markFirst(item, items, now) {
  if (!isHidden(item) || isLocked(item, items)) return null;
  const next = oldestOf(items.filter((one) => one.coin === item.coin && asksNote(one) && isLocked(one, items) && tradeToMark(one, items) === item.key));
  return next && { title: "Mark this one first.", text: `A newer ${coinName(item.coin)} signal waits for this note. Its entry ${ms(next.raw.entry_at) > now ? "is" : "was"} at ${clock(ms(next.raw.entry_at))}.` };
}
// In place of the result on the card of a trade that has its note: another trade of its coin has none.
export function runningCard(item, items, now) {
  const other = otherNote(item, items);
  if (!other || (item.kind === "waiting" && !item.due)) return null;
  const coin = coinName(item.coin);
  return { title: `Result so far: after your other note`, text: `${other.word === "later" ? "A later" : "Another"} ${coin} trade (${tradeWords(other, now)}) is open and has no note yet. This result would show how that trade is doing. Save that note, and the figures are back.`, link: noteLink(item, items) };
}
// After an older note of this visit: the next signal of the coin that still needs one, and is open to be marked. null: none.
export const nextToMark = (item, items) => oldestOf(items.filter((one) => one.coin === item.coin && one.at > item.at && asksNote(one) && !isLocked(one, items)));
// When this card opened, if that was after its own entry: the last note on an older trade of its coin.
export function openedAt(item, items) {
  const entry = ms(item.raw.entry_at);
  const times = items.filter((one) => one.list === "paper" && one.coin === item.coin && one.at < item.at && one.raw.mark && one.raw.mark.counts !== false).map((one) => ms(one.raw.mark.marked_at)).filter((at) => at > entry);
  return times.length ? Math.max(...times) : null;
}
// The cards newest first. But in a coin with a closed card, the trade that is marked first and its later cards stand together, oldest
// first, where the newest of them would stand. An older one that got its note in this visit (`saved`) stays there while a later one has none.
export function cardOrder(cards, items, saved) {
  const own = new Map(items.map((item) => [item.raw.signal_id, item]));
  const of = (card) => own.get(card.id);
  const groups = new Map(); // coin -> its cards from the first of them on, oldest first
  for (const card of cards) {
    const item = of(card);
    if (!item || groups.has(item.coin)) continue;
    const coin = cards.filter((one) => of(one)?.coin === item.coin).map((one, place) => ({ one, place, item: of(one) })).sort((a, b) => a.item.at - b.item.at || a.place - b.place);
    const first = coin.findIndex(({ item: one }) => coin.some(({ item: later }) => later.at > one.at && (saved.has(one.raw.signal_id) ? asksNote(later) : isHidden(one) && isLocked(later, items))));
    groups.set(item.coin, first < 0 ? [] : coin.slice(first).map(({ one }) => one));
  }
  const placed = new Set();
  return cards.flatMap((card) => {
    if (placed.has(card)) return [];
    const group = groups.get(of(card)?.coin) ?? [];
    const now = group.includes(card) ? group : [card];
    now.forEach((one) => placed.add(one));
    return now;
  });
}
// Under "Not yet" in the two tables. null: nothing.
export function seenNote(item, items) {
  if (!asksNote(item)) return null;
  if (isLocked(item, items)) return "After the older one";
  if (!isHidden(item)) return null;
  const same = items.filter((one) => one.list === "paper" && one.coin === item.coin && one.key !== item.key);
  if (same.some((one) => one.kind !== "not-taken" && isLocked(one, items) && tradeToMark(one, items) === item.key)) return "mark this first";
  return same.some((one) => otherNote(one, items)?.key === item.key) ? "mark this one" : null;
}
