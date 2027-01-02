// The Practice signals panel's three lists in one (#516,
// owner-answer:practice-signals-lists-panel): the practice signals, the paper
// record (T1, R2, T3) and the VT-EMA paper record. Pure: no DOM, no network.
// Every figure is the API's own. A paper trade without the owner's note comes
// from openTrades(), which has already removed its last price and result: nothing
// here can show, count, colour or order by them.
import { PRACTICE_SETUPS, endReason, isActive, listItems, outcomeText, statusText } from "./practice-signals.mjs";
import { FLOW_NAMES } from "./order-flow-words.mjs";
import {
  OUTSIDE, RULES, between, clock, dayClock, dayWord, endingText, isDecimal, ms, openTrades, reasonText, rule, signed, statusView,
} from "./paper-record-state.mjs";
import { versionsText } from "./practice-statistics.mjs";
import { AFTER_NOTE, afterOther, isLocked, noteLink, otherNote } from "./signal-pages.mjs"; // used inside functions only: the two files know each other

export const LISTS = Object.freeze({
  practice: { tag: "Practice", count: "practice", title: "Practice signals" },
  paper: { tag: "Paper record", count: "paper record", title: "Paper record" },
  vt: { tag: "VT-EMA paper record", count: "VT-EMA", title: "VT-EMA" },
  flow: { tag: "Order flow", count: "order flow", title: "Order flow" },
});
export const VT_LABEL = "Paper record — not proven";
const VT_NAME = "Daily trend";
const SETUP_NAMES = { S1: "Failed selling at a level", S2: "Sweep and reclaim", S3: "Absorption and stacked zone", S4: "EMA cross (gold)" };
// The choices of "All lists and strategies": [group, [value, text]...].
export const STRATEGY_CHOICES = Object.freeze([
  ["Practice signals", ["practice", "All practice signals"], ...PRACTICE_SETUPS.map((key) => [key, `${key} · ${SETUP_NAMES[key]}`])],
  ["Paper record", ["paper", "All of the paper record"], ...Object.values(RULES).map(({ code, name }) => [code, `${code} · ${name}`])],
  ["VT-EMA paper record", ["VT", `VT-EMA · ${VT_NAME}`]],
  ["Order flow (research, paper)", ["flow", "All order-flow signals"], ...Object.entries(FLOW_NAMES).map(([code, name]) => [code, `${code} · ${name}`])],
]);
export const SHOWS = Object.freeze([["ACTIVE", "Active"], ["CLOSED", "Ended"], ["WIN", "Win"], ["LOSS", "Loss"], ["ALL", "All"]]);
export const ENDED_HOVER = "Closed with a result, cancelled before the entry, or not taken.";
const RESULT_COMES = "result comes after the update at 07:40";
const NO_SIDE = "no win, no loss";

const list = (value) => (Array.isArray(value) ? value : []);
const lower = (text) => text.charAt(0).toLowerCase() + text.slice(1);
const many = (count, one, more) => `${count} ${count === 1 ? one : more}`;
const upper = (side) => String(side ?? "").toUpperCase();

export const isFlowChoice = (choice) => choice === "flow" || choice in FLOW_NAMES;
// Which lists a choice shows. "All" names the three lists; the order-flow list is added by the panel, once it is there.
export function chosenLists(choice) {
  if (!choice) return ["practice", "paper", "vt"];
  if (choice === "practice" || PRACTICE_SETUPS.includes(choice)) return ["practice"];
  if (isFlowChoice(choice)) return ["flow"];
  return choice === "VT" ? ["vt"] : ["paper"];
}

// Win, loss or exactly zero, from the exact text the API sends. null: no result.
export function resultOf(value) {
  if (typeof value !== "string" || !/^-?(\d+(\.\d*)?|\.\d+)$/.test(value)) return null;
  if (!/[1-9]/.test(value)) return "ZERO";
  return value.startsWith("-") ? "LOSS" : "WIN";
}
const TONE = { WIN: "win", LOSS: "loss" };

// ---------- practice ----------
export function practiceItem(raw) {
  const { r_after_costs: r, net_return_percent: percent } = raw.outcome ?? {};
  return { key: raw.signal_id, list: "practice", strategy: raw.setup, coin: raw.coin, timeframe: raw.timeframe, at: ms(raw.candle_close_time),
    active: isActive(raw), result: raw.status === "CLOSED" ? resultOf(r) ?? resultOf(percent) : null, stars: raw.stars, raw };
}
// The end of a practice signal: its result apart, for its colour. null while it is active.
export function practiceEnd(item) {
  const ended = endReason(item.raw);
  if (item.active || !ended) return null;
  return { result: item.raw.status === "CLOSED" ? outcomeText(item.raw) ?? statusText("CLOSED") : statusText(item.raw.status),
    tone: TONE[item.result] ?? null, ended, more: item.result === "ZERO" ? ` · ${NO_SIDE}` : "" };
}

// ---------- the paper record ----------
// The desk with the notes the server confirmed in this visit. While notes are off or
// cannot be read, no note counts: every open trade is hidden.
export function withNotes(desk, saved = new Map()) {
  if (!desk) return desk;
  const on = desk.marks.status === "ON";
  const add = (row) => ({ ...row, mark: on ? row.mark ?? saved.get(row.signal_id) ?? null : null });
  return { ...desk, open_trades: Array.isArray(desk.open_trades) ? desk.open_trades.map(add) : desk.open_trades,
    today: { ...desk.today, signals: Array.isArray(desk.today.signals) ? desk.today.signals.map(add) : desk.today.signals } };
}
// One row per signal_id; what the record itself says comes before the check since then.
// `due`: it still says "waiting", but its entry time has come (or `now` is not given): it may be a trade already.
export function paperItems(desk, now) {
  if (!desk) return [];
  const found = new Map();
  const add = (row, kind, result = null) => {
    if (typeof row?.signal_id !== "string" || found.has(row.signal_id)) return;
    found.set(row.signal_id, { key: `paper:${row.signal_id}`, list: "paper", strategy: rule(row.member_key).code, coin: row.coin,
      timeframe: String(row.member_key ?? "").split("-").at(-1), at: ms(row.signal_at), kind, result,
      active: ["waiting", "entered", "open"].includes(kind), due: kind === "waiting" && !(ms(row.entry_at) > now), raw: row });
  };
  for (const row of list(desk.finished_trades?.trades)) add(row, "finished", resultOf(row.result_after_costs_1_5x_usdt));
  for (const row of openTrades(desk) ?? []) add(row, row.exit ? "ended" : "open");
  for (const row of list(desk.signals_not_taken)) add(row, "not-taken");
  const exits = new Map(list(desk.today.exits).map((one) => [one.signal_id, one]));
  for (const row of list(desk.today.signals)) {
    const exit = exits.get(row.signal_id) ?? null;
    if (row.state === "NOT_TAKEN") add(row, "not-taken");
    else if (row.state === "ENDED" || exit) add({ ...row, exit }, "ended");
    else add(row, row.state === "WAITING_FOR_ENTRY" ? "waiting" : "entered");
  }
  return [...found.values()];
}

const endedAt = (exit) => (exit.exit_reason === "stop" ? between(ms(exit.exit_at)) : clock(ms(exit.exit_at)));
const say = (text, tone = "muted") => ({ text, tone });
const toneOf = (value) => ({ up: "win", down: "loss" }[signed(value).tone] ?? "muted");
const soFar = (desk) => `so far, up to ${clock(ms(desk.record.computed_through))}`;

// A signal the record will probably leave out, and one it did not take: the same words on the small card and on the page.
export const leftOutWords = (raw) => `Will probably be left out: ${lower(reasonText(raw.likely_reason))}.${Number.isFinite(ms(raw.exact_at)) ? ` Certain just after ${clock(ms(raw.exact_at))}.` : ""}`;
export const notTakenWords = (item) => `Not taken, signal ${dayClock(item.at)}. ${reasonText(item.raw.reason)}. No result.`;
// What a paper card says: its status in parts, whether a note is asked, and the link to the trade whose note comes first. Its figures: signal-pages.mjs.
export function paperCard(item, desk, items) {
  const { raw, kind } = item;
  const closed = isLocked(item, items);
  const other = otherNote(item, items);
  const link = noteLink(item, items, desk.marks.status === "ON");
  const needed = ["waiting", "entered", "open"].includes(kind) && !raw.mark && !closed;
  let status;
  if (kind === "waiting" && raw.likely_reason) status = [say(leftOutWords(raw), "warn")]; // also after the entry time, with and without a note
  else if (kind === "waiting" && !item.due) status = [say(`Waiting for the entry, ${clock(ms(raw.entry_at))}`, "warn")];
  else if (closed && kind !== "not-taken") {
    const time = clock(ms(raw.entry_at));
    status = kind === "waiting" ? [say(`The entry time ${time} has passed. The rest ${AFTER_NOTE}`, "warn")]
      : [say(["entered", "open"].includes(kind) ? `Entered, ${time}. The rest ${AFTER_NOTE}` : `Ended. Result ${AFTER_NOTE}`, "warn")];
  } else if (other) status = [say(`Result so far: ${afterOther(other, item.coin)}`, "warn")];
  else if (needed) status = [say("Result hidden until you mark it", "warn")];
  else if (kind === "open") {
    const value = raw.open_result_after_entry_cost_usdt;
    status = isDecimal(value) ? [say(signed(value, " USDT").text, toneOf(value)), say(soFar(desk))] : [say("Result so far not known")];
  } else if (kind === "waiting") status = [say(`The entry time ${clock(ms(raw.entry_at))} has passed, not checked yet`, "warn")];
  else if (kind === "entered") status = [say(`Entered · ${RESULT_COMES}`)];
  else if (kind === "ended") status = [say(`${raw.exit ? `${endingText(raw.exit.exit_reason)}, ${endedAt(raw.exit)}` : "Ended"} · ${RESULT_COMES}`)];
  else if (kind === "finished") {
    const value = raw.result_after_costs_1_5x_usdt;
    status = [item.result ? say(`${signed(value, " USDT").text} after costs`, TONE[item.result] ?? "muted") : say("Result not known"),
      say(`· ${lower(endingText(raw.exit_reason))}${item.result === "ZERO" ? ` · ${NO_SIDE}` : ""}`)];
  } else status = [say(notTakenWords(item))];
  return { status, needed, link };
}

// ---------- the VT-EMA paper record ----------
// The finished positions stand beside the present ones, once the API sends them.
const finishedOf = (coin) => (Array.isArray(coin?.page?.finished_positions) ? coin.page.finished_positions : null);
// The record's own start: a position of that very moment began with the record, not with a crossing.
const startOf = (body) => (typeof body?.start === "string" ? { record_start: body.start } : {});
export function vtItems(body) {
  return [...presentVt(body), ...list(body?.coins).flatMap((one) => (finishedOf(one) ?? []).map((row) => ({
    key: `vt:${one.symbol}:${row.closed_at}`, list: "vt", strategy: "VT", coin: one.symbol, timeframe: "1d", at: ms(row.opened_at), kind: "finished", active: false, result: resultOf(row.result_usdt),
    // The rule is never scored, also for a position that has ended: the coin's own word on it goes along.
    raw: { ...row, ...startOf(body), entry_date: row.opened_at, entry_price: row.average_entry_price, ...(one.page.strength ? { page: { strength: one.page.strength } } : {}) } })))];
}
function presentVt(body) {
  return list(body?.coins).filter((one) => ["long", "short"].includes(one.at_last_daily_close?.position)).map((one) => ({
    key: `vt:${one.symbol}`, list: "vt", strategy: "VT", coin: one.symbol, timeframe: "1d", at: ms(one.at_last_daily_close.entry_date),
    kind: "position", active: true, result: null, raw: { ...one.at_last_daily_close, ...startOf(body), side: one.at_last_daily_close.position, now: one.direction_now, page: one.page ?? null } }));
}
const turnedText = (raw) => (raw.now?.differs_from_figures === true
  ? `The rule's direction changed on ${dayClock(ms(raw.now.applies_from))}: ${raw.now.direction === "flat" ? "no position" : `now ${upper(raw.now.direction)}`}. The next daily figures show it.` : null);
export function vtCard(item, body) {
  const { raw } = item;
  if (item.kind === "finished") {
    return { needed: false, note: null, status: item.result ? [say(`${signed(raw.result_usdt, " USDT").text} after costs`, TONE[item.result] ?? "muted"), ...(item.result === "ZERO" ? [say(`· ${NO_SIDE}`)] : [])] : [say("Result not known")] };
  }
  const value = raw.open_result_pct;
  return { needed: false, note: turnedText(raw),
    status: isDecimal(value) ? [say(signed(value, "%").text, toneOf(value)), say(`so far, up to ${clock(ms(body.computed_through))}`)] : [say("Result so far not known")] };
}

// ---------- the list ----------
// `sources`: { practice, paper, vt }, each the API's answer or null, and `now`.
export const allItems = ({ practice, paper, vt, now }) => [
  ...listItems(practice, "ALL").map(practiceItem), ...paperItems(paper, now), ...vtItems(vt),
];
export function fits(item, filter) {
  const { show, list: choice, coin, timeframe, minStars } = filter;
  if (show === "ACTIVE" ? !item.active : show === "CLOSED" ? item.active : show !== "ALL" && item.result !== show) return false;
  if (choice && choice !== item.list && choice !== item.strategy) return false;
  if ((coin && item.coin !== coin) || (timeframe && item.timeframe !== timeframe)) return false;
  // Stars belong to practice signals; S4 has none and is kept, as the API does.
  return item.list !== "practice" || !Number.isInteger(item.stars) || item.stars >= minStars;
}
// Newest signal first: by the signal's time only, then by its name.
export function shownItems(items, filter) {
  const at = (item) => (Number.isFinite(item.at) ? item.at : -Infinity);
  return items.filter((item) => fits(item, filter)).sort((a, b) => (at(a) === at(b) ? 0 : at(b) - at(a)) || (a.key < b.key ? -1 : 1));
}
export function coinsOf({ practice, paper, vt }) {
  return [...new Set([...list(practice?.coins), ...allItems({ practice, paper, vt }).map((item) => item.coin), ...list(vt?.symbols)])].filter((coin) => typeof coin === "string");
}
// A trade that has ended, closed until another note: under Ended and All only. With Win or Loss its number is said.
export const closedEnds = (items, filter) => (["WIN", "LOSS"].includes(filter.show)
  ? items.filter((item) => ["finished", "ended"].includes(item.kind) && isLocked(item, items) && fits(item, { ...filter, show: "CLOSED" })).length : 0);
// Each list has its own number; the practice signals also say their versions, and the one side that `show` leaves. `unread`: the lists
// without an answer, and why. `later`: the number of closedEnds().
export function countLine(shown, choice, unread = {}, later = 0, show = "ALL") {
  const chosen = chosenLists(choice);
  const said = chosen.map((name) => (unread[name] ? `${LISTS[name].count} ${unread[name]}` : `${shown.filter((item) => item.list === name).length} ${LISTS[name].count}${name === "practice" ? `${{ WIN: ", wins only", LOSS: ", losses only" }[show] ?? ""}${versionsText(shown.filter((item) => item.list === name))}` : ""}${name === "paper" && later ? ` (${later} ${AFTER_NOTE})` : ""}`));
  const left = chosen.length === 1 && shown.length && shown.every((item) => item.kind === "not-taken");
  return `Shown: ${said.join(" · ")}${left ? `, ${shown.length === 1 ? "" : shown.length === 2 ? "both " : "all "}not taken` : ""}`;
}

// ---------- what a list says about itself ----------
const reasonLine = (reason) => (reason ? `Reason: ${reason}${/[.!?]$/.test(reason) ? "" : "."}` : "");
const notice = (name, tone, title, text = "") => ({ list: name, tone, title: `${LISTS[name].title}: ${title}`, text });
const ENDED_SHOWS = ["CLOSED", "WIN", "LOSS"];

export function failedNotice(name, others) {
  return notice(name, "warn", "could not be read.", `Its signals are left out.${others ? " The other lists are still shown." : ""}`);
}
export function paperNotices(desk, show, now) {
  const said = [];
  const state = statusView(desk, now);
  const { status, reason } = desk.today;
  if (state.kind === "newer-missing") said.push(notice("paper", "warn", `figures up to ${dayClock(ms(desk.record.computed_through))}.`, "The newest day is not in yet. The update runs at 07:40."));
  else if (["first-day", "first-missing", "not-started", "faulty", "ended-by-stop", "ended-by-owner"].includes(state.kind)) said.push(notice("paper", state.tone === "info" ? "plain" : "warn", lower(state.title), state.text));
  if (desk.trades_problem || (desk.record.main_result && (!Array.isArray(desk.open_trades) || !Array.isArray(desk.finished_trades?.trades)))) {
    said.push(notice("paper", "warn", "its trades could not be read.", `They are left out. ${reasonLine(desk.trades_problem)}`.trim()));
  }
  if (["NOT_CHECKED", "OFF"].includes(status)) said.push(notice("paper", "warn", "new signals not checked.", `${reasonLine(reason)} A signal may have come since then.`.trim()));
  if (status === "CHECKING") said.push(notice("paper", "plain", "checking for new signals now."));
  if (!Array.isArray(desk.signals_not_taken)) said.push(notice("paper", "plain", "it is not known now which signals it did not take."));
  if (ENDED_SHOWS.includes(show) && desk.finished_trades?.count === 0) said.push(notice("paper", "plain", "no finished trade yet."));
  return said;
}
export function vtNotices(body, show) {
  const said = [];
  const through = ms(body.computed_through);
  if (body.status === "STOPPED") said.push(notice("vt", "warn", "the record has ended.", reasonLine(body.status_reason)));
  else if (body.status === "WAITING_FOR_FIRST_DAY") said.push(notice("vt", "plain", "no result yet.", "The first day is still running."));
  else if (body.status !== "RECORDING") {
    said.push(Number.isFinite(through) ? notice("vt", "warn", `figures up to ${dayClock(through)}.`, body.status === "DATA_MISSING" ? "The newest day is not in yet." : reasonLine(body.status_reason))
      : notice("vt", "warn", "its figures cannot be shown now.", reasonLine(body.status_reason)));
  }
  if (ENDED_SHOWS.includes(show)) {
    const coins = list(body.coins);
    if (!coins.some((one) => one.page)) said.push(notice("vt", "plain", "only the direction now.", "The data has no list of its finished trades yet."));
    else if (coins.some((one) => finishedOf(one) === null)) said.push(notice("vt", "warn", "its finished positions cannot be worked out now."));
    else if (!coins.some((one) => finishedOf(one).length)) said.push(notice("vt", "plain", "no finished position yet."));
  }
  return said;
}
export const OLDER_PRACTICE = Object.freeze(notice("practice", "plain", "the newest signals only.", "Older practice signals are not in this list."));

// "Paper record: 2 signals were not taken." null: none, or not known.
export function notTakenLine(desk) {
  const count = Array.isArray(desk.signals_not_taken) ? paperItems(desk).filter((item) => item.kind === "not-taken").length : 0;
  return count ? { text: `Paper record: ${many(count, "signal was", "signals were")} not taken.`, button: count === 1 ? "Show it" : "Show them" } : null;
}

// Why the paper record has nothing under Active, while it has never had a trade. null: it had one, or that is not known.
export function noTradeYet(desk, now) {
  const items = paperItems(desk);
  const left = items.filter((item) => item.kind === "not-taken");
  const kind = statusView(desk, now).kind;
  if (left.length < items.length || desk.trades_problem || ["not-started", "faulty", "ended-by-stop", "ended-by-owner"].includes(kind)) return null;
  if (desk.record.main_result && (!Array.isArray(desk.open_trades) || !Array.isArray(desk.finished_trades?.trades))) return null;
  const lines = [`The record has been running since ${dayClock(ms(desk.record.freeze?.start))} (Colombo).`];
  const reasons = new Map();
  for (const { raw } of left) reasons.set(raw.reason, (reasons.get(raw.reason) ?? 0) + 1);
  const each = [...reasons].map(([reason, count]) => `${count}: ${reasonText(reason)}.`);
  const checked = desk.today.status === "CHECKED";
  if (!Array.isArray(desk.signals_not_taken)) lines.push("It is not known now which signals it did not take.");
  else if (checked && !left.length) lines.push("No signal came so far.");
  else if (checked && left.every(({ raw }) => OUTSIDE.includes(raw.reason))) lines.push(`No signal came in your hours, 08:30 to 22:30. ${many(left.length, "signal", "signals")} came outside them.`);
  else if (left.length) lines.push(`${many(left.length, "signal was", "signals were")} not taken:`, ...each);
  const next = ms(desk.today.next_check_at);
  if (Number.isFinite(next)) lines.push(`Next check: ${dayWord(next, now) === "today" ? clock(next) : dayClock(next)} (Colombo).`);
  return { title: "No paper trade yet.", lines, button: left.length ? `Show the ${left.length === 1 ? "signal" : `${left.length} signals`}` : null };
}
