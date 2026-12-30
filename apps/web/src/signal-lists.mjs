// The Practice signals panel's three lists in one (#516,
// owner-answer:practice-signals-lists-panel): the practice signals, the paper
// record (T1, R2, T3) and the VT-EMA paper record. Pure: no DOM, no network.
// Every figure is the API's own. A paper trade without the owner's note comes
// from openTrades(), which has already removed its last price and result: nothing
// here can show, count, colour or order by them.
import { PRACTICE_SETUPS, endReason, isActive, listItems, outcomeText, statusText } from "./practice-signals.mjs";
import {
  ANSWERS, OUTSIDE, RULES, between, clock, day, dayClock, dayWord, endingText, figure, isDecimal, ms, openTrades, reasonText, rule, signed, statusView,
} from "./paper-record-state.mjs";

export const LISTS = Object.freeze({
  practice: { tag: "Practice", count: "practice", title: "Practice signals" },
  paper: { tag: "Paper record", count: "paper record", title: "Paper record" },
  vt: { tag: "VT-EMA paper record", count: "VT-EMA", title: "VT-EMA" },
});
export const VT_LABEL = "Paper record — not proven";
const VT_NAME = "Daily trend";
const SETUP_NAMES = { S1: "Failed selling at a level", S2: "Sweep and reclaim", S3: "Absorption and stacked zone", S4: "EMA cross (gold)" };
// The choices of "All lists and strategies": [group, [value, text]...].
export const STRATEGY_CHOICES = Object.freeze([
  ["Practice signals", ["practice", "All practice signals"], ...PRACTICE_SETUPS.map((key) => [key, `${key} · ${SETUP_NAMES[key]}`])],
  ["Paper record", ["paper", "All of the paper record"], ...Object.values(RULES).map(({ code, name }) => [code, `${code} · ${name}`])],
  ["VT-EMA paper record", ["VT", `VT-EMA · ${VT_NAME}`]],
]);
export const SHOWS = Object.freeze([["ACTIVE", "Active"], ["CLOSED", "Closed"], ["WIN", "Win"], ["LOSS", "Loss"], ["ALL", "All"]]);
const RESULT_COMES = "result comes after the update at 07:40";
const NO_SIDE = "no win, no loss";

const list = (value) => (Array.isArray(value) ? value : []);
const lower = (text) => text.charAt(0).toLowerCase() + text.slice(1);
const many = (count, one, more) => `${count} ${count === 1 ? one : more}`;
const upper = (side) => String(side ?? "").toUpperCase();

// Which lists a choice shows.
export function chosenLists(choice) {
  if (!choice) return ["practice", "paper", "vt"];
  if (choice === "practice" || PRACTICE_SETUPS.includes(choice)) return ["practice"];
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
// One row per signal_id; what the record itself says comes before the check since then.
export function paperItems(desk) {
  if (!desk) return [];
  const found = new Map();
  const add = (row, kind, result = null) => {
    if (typeof row?.signal_id !== "string" || found.has(row.signal_id)) return;
    found.set(row.signal_id, { key: `paper:${row.signal_id}`, list: "paper", strategy: rule(row.member_key).code, coin: row.coin,
      timeframe: String(row.member_key ?? "").split("-").at(-1), at: ms(row.signal_at), kind, result,
      active: ["waiting", "entered", "open"].includes(kind), raw: row });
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

const FIGURES = ["entry_price", "stop_price", "size_usdt", "risk_usdt"];
// Exact, or an estimate ("≈"), or not known yet. Never a zero for a missing value.
function figuresOf(row, sign) {
  const exact = isDecimal(row.entry_price);
  const from = exact ? row : row.about ?? {};
  return FIGURES.map((name) => (isDecimal(from[name]) ? `${exact ? "" : sign}${figure(from[name])}` : "—"));
}
const endedAt = (exit) => (exit.exit_reason === "stop" ? between(ms(exit.exit_at)) : clock(ms(exit.exit_at)));
const say = (text, tone = "muted") => ({ text, tone });
const toneOf = (value) => ({ up: "win", down: "loss" }[signed(value).tone] ?? "muted");
const soFar = (desk) => `so far, up to ${clock(ms(desk.record.computed_through))}`;

// What a paper card says: its four figures, its status in parts, and whether a note is asked.
export function paperCard(item, desk) {
  const { raw, kind } = item;
  const [entry, stop, size, risk] = figuresOf(raw, "≈");
  const cells = kind === "not-taken" ? [] : [["entry", entry], ["stop", stop, "ps-stop"], ["size, USDT", size], ["loss at stop", risk]];
  const needed = ["waiting", "entered", "open"].includes(kind) && !raw.mark;
  let status;
  if (kind === "waiting") {
    status = [say(`Waiting for the entry, ${clock(ms(raw.entry_at))}`, "warn")];
    if (raw.likely_reason) status.push(say(`· will probably not be taken: ${lower(reasonText(raw.likely_reason))}`));
  } else if (needed) status = [say("Result hidden until you mark it", "warn")];
  else if (kind === "open") {
    const value = raw.open_result_after_entry_cost_usdt;
    status = isDecimal(value) ? [say(signed(value, " USDT").text, toneOf(value)), say(soFar(desk))] : [say("Result so far not known")];
  } else if (kind === "entered") status = [say(`Entered · ${RESULT_COMES}`)];
  else if (kind === "ended") status = [say(`${raw.exit ? `${endingText(raw.exit.exit_reason)}, ${endedAt(raw.exit)}` : "Ended"} · ${RESULT_COMES}`)];
  else if (kind === "finished") {
    const value = raw.result_after_costs_1_5x_usdt;
    status = [item.result ? say(`${signed(value, " USDT").text} after costs`, TONE[item.result] ?? "muted") : say("Result not known"),
      say(`· ${lower(endingText(raw.exit_reason))}${item.result === "ZERO" ? ` · ${NO_SIDE}` : ""}`)];
  } else status = [say(`Not taken, signal ${dayClock(item.at)}. ${reasonText(raw.reason)}. No result.`)];
  return { cells, status, needed };
}

// ---------- the VT-EMA paper record ----------
export function vtItems(body) {
  return list(body?.coins).filter((one) => ["long", "short"].includes(one.at_last_daily_close?.position)).map((one) => ({
    key: `vt:${one.symbol}`, list: "vt", strategy: "VT", coin: one.symbol, timeframe: "1d", at: ms(one.at_last_daily_close.entry_date),
    kind: "position", active: true, result: null, raw: { ...one.at_last_daily_close, side: one.at_last_daily_close.position, now: one.direction_now } }));
}
const trimmed = (value) => (isDecimal(value) && value.includes(".") ? value.replace(/\.?0+$/, "") : value);
const shareText = (value) => (isDecimal(value) ? `${(Number(value) * 100).toFixed(1)}%` : "—");
const price = (value) => (isDecimal(value) ? figure(trimmed(value)) : "—");
const turnedText = (raw) => (raw.now?.differs_from_figures === true
  ? `The rule's direction changed on ${dayClock(ms(raw.now.applies_from))}: ${raw.now.direction === "flat" ? "no position" : `now ${upper(raw.now.direction)}`}. The next daily figures show it.` : null);
export function vtCard(item, body) {
  const { raw } = item;
  const value = raw.open_result_pct;
  return { needed: false, note: turnedText(raw),
    cells: [["entry", price(raw.entry_price)], ["stop", "none"], ["part of account", shareText(raw.share_of_book)], ["since", day(item.at)]],
    status: isDecimal(value) ? [say(signed(value, "%").text, toneOf(value)), say(`so far, up to ${clock(ms(body.computed_through))}`)] : [say("Result so far not known")] };
}

// ---------- the list ----------
// `sources`: { practice, paper, vt }, each the API's answer or null.
export const allItems = ({ practice, paper, vt }) => [
  ...listItems(practice, "ALL").map(practiceItem), ...paperItems(paper), ...vtItems(vt),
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
// Each list has its own number. `unread`: the lists without an answer, and why.
export function countLine(shown, choice, unread = {}) {
  const chosen = chosenLists(choice);
  const said = chosen.map((name) => (unread[name] ? `${LISTS[name].count} ${unread[name]}` : `${shown.filter((item) => item.list === name).length} ${LISTS[name].count}`));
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
  if (ENDED_SHOWS.includes(show)) said.push(notice("vt", "plain", "only the direction now.", "The data has no list of its finished trades yet."));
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

// ---------- one paper signal ----------
const HOURS = { "r2-1h": 24, "t3-4h": 48 };
function happening({ kind, raw }) {
  const up = raw.side === "long";
  const past = kind === "finished" || kind === "ended";
  const way = up ? "rise" : "fall";
  const expects = past ? "expected" : "expects";
  const [seen, then] = {
    "t1-4h": [`The fast average price ${past ? "had" : "has"} crossed ${up ? "above" : "below"} the slow one.`, `The rule ${expects} a ${way}.`],
    "r2-1h": [`Price was far ${up ? "below" : "above"} the average price of the day.`, `The rule ${expects} it to come back ${up ? "up" : "down"}.`],
    "t3-4h": [`A trend ${past ? "had" : "has"} just become strong (ADX above 25) and ${past ? "pointed" : "points"} ${up ? "up" : "down"}.`, `The rule ${expects} a ${way}.`],
  }[raw.member_key] ?? ["", ""];
  return kind === "not-taken" ? seen : `${seen} ${then}`.trim();
}
function endCell({ kind, raw }) {
  if (kind === "finished") return ["How it ended", endingText(raw.exit_reason), `${day(ms(raw.exit_at))}, ${endedAt(raw)}, at ${figure(raw.exit_price)}`];
  if (kind === "ended") return ["How it ended", raw.exit ? endingText(raw.exit.exit_reason) : "Ended", raw.exit ? `${day(ms(raw.exit.exit_at))}, ${endedAt(raw.exit)}` : ""];
  const latest = ms(raw.latest_exit_at);
  if (raw.member_key === "t1-4h") return ["How it ends", "When the trend turns", `at the latest ${Number.isFinite(latest) ? dayClock(latest) : "after 10 days"}, or at the stop`];
  return ["How it ends", "When time is up", `${Number.isFinite(latest) ? dayClock(latest) : `after ${HOURS[raw.member_key]} hours`}, or at the stop`];
}
function noteBox(item, desk) {
  const { kind, raw } = item;
  const { mark } = raw;
  const off = { OFF: "Notes are off now.", UNREADABLE: "Notes cannot be read now." }[desk.marks.status];
  if (kind === "not-taken") return [say("The record did not take this signal.", "strong"), say(`${reasonText(raw.reason)}. There is no paper trade, so there is no result.`, "plain")];
  if (item.active && !mark) {
    return [say("Your mark is needed.", "warn"), say(kind === "waiting" ? "Did you see it in time, and would you take it? You answer in the Paper record."
      : "The last price and the result so far are hidden until you save your note in the Paper record.", "plain"), ...(off ? [say(off, "plain")] : [])];
  }
  if (!mark) return [say(off ?? "No mark.", "strong"), ...(off ? [] : [say("The trade ended without your note.", "plain")])];
  if (mark.counts === false) return [say("Note kept, but it counts as “No mark”.", "strong"), say(`The trade had already ended. ${ANSWERS(mark)}`, "plain")];
  const said = [say("Your note is saved.", "strong"), say(ANSWERS(mark), "plain")];
  if (kind === "open" && isDecimal(raw.open_result_after_entry_cost_usdt)) {
    said.push(say(`Result ${soFar(desk)}:`, "plain"), say(`${signed(raw.open_result_after_entry_cost_usdt, " USDT").text}.`, toneOf(raw.open_result_after_entry_cost_usdt)));
    if (isDecimal(raw.last_price)) said.push(say(`Last price ${figure(raw.last_price)}.`, "plain"));
  } else if (kind === "entered" || kind === "ended") said.push(say(`The ${RESULT_COMES}.`, "plain"));
  return said;
}
export function paperDetail(item, desk) {
  const { raw, kind } = item;
  const { code, name } = rule(raw.member_key);
  const [entry, stop, size, risk] = figuresOf(raw, "about ");
  const words = { waiting: `waiting for the entry at ${clock(ms(raw.entry_at))}`, entered: "entered", open: "entered", ended: "ended, result not in yet", finished: "closed", "not-taken": "not taken" }[kind];
  return {
    heading: `${raw.coin} PERP · ${item.timeframe} · ${code} ${name}`, label: desk.label,
    line: [say(`${upper(raw.side)} · ${words}`), ...(kind === "finished" ? [say("·"), paperCard(item, desk).status[0]] : []), say(`· signal candle closed ${dayClock(item.at)} (Colombo)`)],
    happening: happening(item),
    plan: kind === "not-taken" ? [] : [["Entry", entry, `size ${size} USDT`], ["Stop", stop, `loss at the stop ${risk} USDT`, "ps-plan-stop"], endCell(item)],
    box: noteBox(item, desk), toRecord: true,
  };
}
export function vtDetail(item, body) {
  const { raw } = item;
  const up = raw.side === "long";
  const { status } = vtCard(item, body);
  const turned = turnedText(raw);
  return {
    heading: `${item.coin} PERP · 1d · VT-EMA ${VT_NAME}`, label: body.label,
    line: [say(`${upper(raw.side)} · since ${dayClock(item.at)} (Colombo)`)],
    happening: `The fast daily average price is ${up ? "above" : "below"} the slow one. The rule stays a ${up ? "buyer" : "seller"} while that holds.`,
    plan: [["Entry", price(raw.entry_price), `${shareText(raw.share_of_book)} of its paper account`], ["Stop", "none", "the rule has no stop price", "ps-plan-stop"], ["How it ends", "When the trend turns", "the size is set again every Monday"]],
    box: [...(status.length > 1 ? [say(`Result ${status[1].text}:`, "plain"), say(`${status[0].text}.`, status[0].tone)] : [say(`${status[0].text}.`, "plain")]),
      say("This list has its own paper account and asks for no note.", "plain"), ...(turned ? [say(turned, "warn")] : [])],
    toRecord: false,
  };
}
