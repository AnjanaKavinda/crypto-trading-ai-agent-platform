// Paper record (#516, owner-answer:paper-record-screen-design): what the screen
// says, from GET /api/research/hand-paper-record/desk. Pure: no DOM, no network.
// Every figure is the API's own text (never rounded, never a zero for "no value").
// The screen, not the API, hides the last price and the result of an open trade
// until the owner's note is saved: `trade.hidden` carries no figure at all.
import { exact, fixed } from "./signal-levels.mjs";

export const LABEL = "Lead — followed on paper, nothing passed";
const DAY = 86_400_000;
const QUARTER = 900_000;
const COLOMBO = 19_800_000; // +05:30, no summer time
const UPDATE = 7 * 3_600_000 + 40 * 60_000; // 07:40 Colombo
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

// ---------- times (Colombo) ----------
export const ms = (iso) => (typeof iso === "string" ? Date.parse(iso) : NaN);
const local = (at) => new Date(at + COLOMBO);
const two = (n) => String(n).padStart(2, "0");
const known = (at, say) => (Number.isFinite(at) ? say(local(at)) : "time not known");
export const clock = (at) => known(at, (d) => `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`);
export const day = (at) => known(at, (d) => `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`);
export const dayYear = (at) => known(at, (d) => `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`);
export const longDate = (at) => known(at, (d) => `${d.getUTCDate()} ${LONG_MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`);
export const dayClock = (at) => (Number.isFinite(at) ? `${day(at)}, ${clock(at)}` : "time not known");
export const dayYearClock = (at) => (Number.isFinite(at) ? `${dayYear(at)}, ${clock(at)}` : "time not known");
const dayNumber = (at) => Math.floor((at + COLOMBO) / DAY);
// "today", "yesterday", "tomorrow" or "12 Jan".
export function dayWord(at, now) {
  const away = dayNumber(at) - dayNumber(now);
  return { "-1": "yesterday", 0: "today", 1: "tomorrow" }[away] ?? day(at);
}
const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// ---------- exact decimals, as text ----------
const DECIMAL = /^-?\d+(\.\d+)?$/;
export const isDecimal = (value) => typeof value === "string" && DECIMAL.test(value);
const isZero = (value) => /^-?0+(\.0+)?$/.test(value);
export const NO_VALUE = "No value";

// "1234.50" -> "1,234.50": every digit kept.
export function figure(value) {
  if (value === null || value === undefined || value === "") return NO_VALUE;
  if (!isDecimal(value)) return String(value);
  const [whole, part] = value.replace("-", "").split(".");
  const minus = value.startsWith("-") && !isZero(value) ? "−" : "";
  return `${minus}${whole.replace(/\B(?=(\d{3})+$)/g, ",")}${part === undefined ? "" : `.${part}`}`;
}
// With its sign, and up / down / flat for the colour.
export function signed(value, unit = "") {
  const text = figure(value);
  if (!isDecimal(value) || isZero(value)) return { text: isDecimal(value) ? text + unit : text, tone: "flat" };
  return value.startsWith("-") ? { text: text + unit, tone: "down" } : { text: `+${text}${unit}`, tone: "up" };
}
// A price with as many decimals as the coin's smallest price step: { text, title }, the full value in the tooltip.
export const PRICE_DECIMALS = Object.freeze({ BTCUSDT: 1, ETHUSDT: 2, SOLUSDT: 2, BNBUSDT: 2, XAUUSDT: 2, LINKUSDT: 3, AVAXUSDT: 3, XRPUSDT: 4, ADAUSDT: 4, DOGEUSDT: 5 });
export function price(coin, value, sign = "") {
  if (!isDecimal(value)) return { text: "—" };
  const places = PRICE_DECIMALS[coin];
  return { text: sign + figure(places === undefined || exact(value) === null ? value : fixed(exact(value), places)), title: value };
}
// a − b without floating point.
export function minus(a, b) {
  if (!isDecimal(a) || !isDecimal(b)) return null;
  const digits = Math.max(...[a, b].map((x) => (x.split(".")[1] ?? "").length));
  const whole = (x) => BigInt(x.replace(".", "") + "0".repeat(digits - (x.split(".")[1] ?? "").length));
  const left = whole(a) - whole(b);
  const text = String(left < 0n ? -left : left).padStart(digits + 1, "0");
  return `${left < 0n ? "-" : ""}${text.slice(0, text.length - digits)}${digits ? `.${text.slice(-digits)}` : ""}`;
}

// ---------- the board's words ----------
export const RULES = Object.freeze({
  "t1-4h": { code: "T1", name: "New trend", frame: "4-hour",
    waits: "A fast average price (EMA20) crosses a slow one (EMA50). A new trend may be starting. Buys and sells.",
    ends: "When they cross back, at the stop, or after 10 days" },
  "r2-1h": { code: "R2", name: "Back to the average", frame: "1-hour",
    waits: "Price is far from the average price of the day (VWAP). It may come back. Buys and sells.",
    ends: "After 24 hours, or at the stop" },
  "t3-4h": { code: "T3", name: "Strong trend", frame: "4-hour",
    waits: "A trend has just become strong (ADX above 25) and has a clear direction. Buys and sells.",
    ends: "After 48 hours, or at the stop" },
});
const NO_RULE = { code: "", name: "Unknown rule", frame: "", waits: "", ends: "" };
export const rule = (key) => RULES[key] ?? { ...NO_RULE, code: String(key ?? "") };
export const coinName = (symbol) => String(symbol ?? "").replace(/USDT$/, "");
export const sideName = (side) => ({ long: "Buy", short: "Sell" }[side] ?? String(side ?? ""));

// Why the signal came, without its figures, and how its trade ends.
function whyText(row, now) {
  const up = row.side === "long";
  const when = (hours) => (row.latest_exit_at
    ? `It ends ${dayWord(ms(row.latest_exit_at), now)} at ${clock(ms(row.latest_exit_at))}, or at the stop.`
    : `It ends after ${hours} hours, or at the stop.`);
  if (row.member_key === "t1-4h") {
    return [`The fast average price has crossed ${up ? "above" : "below"} the slow one. The rule expects a ${up ? "rise" : "fall"}.`, "It ends when they cross back, at the stop, or after 10 days."];
  }
  if (row.member_key === "r2-1h") {
    return [`Price was far ${up ? "below" : "above"} the average price of the day. The rule expects it to come back ${up ? "up" : "down"}.`, when(24)];
  }
  if (row.member_key === "t3-4h") {
    return [`A trend has just become strong (ADX above 25) and points ${up ? "up" : "down"}. The rule expects a ${up ? "rise" : "fall"}.`, when(48)];
  }
  return [];
}

// The API's reasons for a signal that is no trade, in the board's words and order.
export const OUTSIDE = ["the signal is outside his hours", "the entry is outside his hours"];
const REASONS = new Map([
  [OUTSIDE[0], "The signal came outside 08:30 to 22:30"],
  [OUTSIDE[1], "The entry fell outside 08:30 to 22:30"],
  ["a trade was open", "This rule already had a trade in this coin"],
  ["under the exchange's minimum", "Too small for the exchange’s minimum order"],
  ["over 2% at risk on this side", "Over 2% at risk on one side"],
  ["over 100% of the book in open positions", "Over 100% of the account in open trades"],
]);
const RARE = new Map([
  ["no candle at the entry", "No price at the entry"],
  ["no ATR yet", "Not enough prices yet to work out the stop"],
  ["too late for this hold", "Too late for the rule’s holding time"],
]);
export const reasonText = (reason) => REASONS.get(reason) ?? RARE.get(reason) ?? String(reason ?? "Reason not given");
const inside = (text) => text.charAt(0).toLowerCase() + text.slice(1);

const ENDINGS = { stop: "Stop was hit", time: "Time was up", "own exit": "The trend turned",
  "group stop": "Safety stop", discontinued: "Ended by your decision" };
export const endingText = (reason) => ENDINGS[reason] ?? String(reason ?? "Reason not given");
// A stop is known to its 15-minute candle only.
export const between = (at) => `between ${clock(at)} and ${clock(at + QUARTER)}`;

// The first daily update (07:40 Colombo) after the day of `at` (a UTC day) has closed.
function updateAfter(at) {
  const close = (Math.floor(at / DAY) + 1) * DAY;
  return close - (5 * 3_600_000 + 30 * 60_000) + UPDATE;
}
function joinsText(row, now) {
  const update = updateAfter(ms(row.signal_at));
  const when = now > update ? "with the next update" : `${dayWord(update, now)} at 07:40`;
  return row.state === "WAITING_FOR_ENTRY" ? `If it becomes a trade, it joins the figures ${when}.` : `It joins the figures ${when}.`;
}
export const RESULT_LATER = "The result in USDT comes with the next update at 07:40.";

// ---------- the answer ----------
const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
// Fail closed: anything that is not the desk answer is "cannot be reached".
export function readDesk(body) {
  if (!isObject(body) || !isObject(body.record) || typeof body.record.status !== "string"
    || !isObject(body.today) || !isObject(body.marks)) throw new Error("Not the paper record's answer.");
  return body;
}

const list = (value) => (Array.isArray(value) ? value : []);
// The record's days end here; a signal from before is in the record's own figures.
const cutOf = (desk) => Math.max(ms(desk.today.since) || 0, ms(desk.record.computed_through) || 0);

// ---------- the top of the screen ----------
const FAULTY = "The record cannot be shown now.";
const UNREACHABLE = Object.freeze({ kind: "unreachable", tone: "warn", title: "The paper record cannot be reached.",
  text: "The research service is off or not in research mode. Your marks are safe. Try again, or tell the operator.", retry: true, figures: false });
export const unreachable = () => UNREACHABLE;

function missingText(faults) {
  const said = [];
  for (const [symbol, one] of Object.entries(faults?.missing_prices ?? {})) {
    const count = one.missing_15m_candles;
    const days = [...new Set(list(one.first).map((iso) => day(ms(iso))))];
    const where = count > list(one.first).length ? `, the first on ${days[0]}` : ` on ${days.join(", ").replace(/, ([^,]*)$/, " and $1")}`;
    said.push(`For ${coinName(symbol)}, ${count} price ${count === 1 ? "candle was" : "candles were"} missing${where}.`);
  }
  return said.length ? `${said.join(" ")} The last known price was used, as the plan says.` : null;
}

export function decisionLink(record) {
  const said = `${list(record.discontinued).map((one) => one.evidence).join(" ")} ${record.stop?.reason ?? ""}`;
  const comment = /issuecomment-\d+/.exec(said)?.[0];
  return comment ? `https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#${comment}` : null;
}

export function statusView(desk, now) {
  const { record } = desk;
  const code = desk.reason_code;
  const through = ms(record.computed_through);
  const start = ms(record.freeze?.start);
  const updated = `Figures up to ${dayClock(through)} Colombo. They are updated once a day, at 07:40.`;
  const missing = missingText(record.faults);
  const view = (kind, tone, title, text, more = {}) => ({ kind, tone, title, text, figures: true, ...more });
  if (record.status === "NOT_FROZEN") {
    return view("not-started", "plain", "The paper record has not been started.",
      "There is nothing to show. If it was started before, its files cannot be read now: tell the operator.", { reason: record.status_reason, figures: false });
  }
  if (record.status === "WAITING_FOR_FIRST_DAY") {
    return view("first-day", "info", "Started. No result yet.",
      `The first day runs from ${dayClock(start)} to ${dayClock(start + DAY)}. The first figures come on ${day(start + DAY)}, after the update at 07:40.`);
  }
  if (record.status === "DATA_MISSING" && Number.isFinite(through)) {
    return view("newer-missing", "warn", `Figures only up to ${dayClock(through)}.`,
      "The newest day is not in yet. The update runs at 07:40. Missing days are never guessed. If this message is still here after 08:00, tell the operator.", { more: missing });
  }
  if (record.status === "DATA_MISSING" && code === "FIRST_DAY_NOT_IN") {
    return view("first-missing", "warn", "No result yet. The first day is not in.",
      "The first day has closed. Its prices arrive with the update at 07:40. If this message is still here after 08:00, tell the operator.");
  }
  if (record.status === "STOPPED" && record.stop && record.main_result) {
    const mine = !String(record.stop.reason).startsWith("STOPPED_75_PERCENT");
    const at = dayYear(ms(record.stop.at));
    return view(mine ? "ended-by-owner" : "ended-by-stop", "stop", mine ? `Ended by your decision on ${at}.` : `Ended for good on ${at}.`,
      mine ? "All open trades were closed on paper. The record cannot pass."
        : "The account closed a day at 75% of its highest value or lower. All open trades were closed on paper. The record cannot pass and will not start again.",
      { note: "The final figures stay. No new signals and no new marks.", link: mine ? decisionLink(record) : null, more: missing });
  }
  if (record.status === "RECORDING" && record.main_result) {
    const group = record.main_result.group;
    const review = record.review ?? {};
    const reached = (date) => now >= ms(`${date}T00:00:00Z`);
    const judged = "The screen does not work out the judgement. It is made once, and recorded on #516.";
    if (reached(review.judgement)) return view("judgement-due", "info", "24 months are done. The judgement is due.", judged, { updated, more: missing });
    if (reached(review.report_for_information)) return view("report", "info", "12 months are done. This is a report, not a judgement.", judged, { updated, more: missing });
    if (group.trades_closed + group.trades_open === 0) {
      return view("no-trade", "info", "Recording. No trade so far.",
        "No signal has become a trade yet. That is normal: the rules wait, and signals at night are left out.", { updated, more: missing });
    }
    if (missing) return view("prices-missing", "info", "Recording. A few prices were missing.", missing, { updated });
    return view("recording", "info", "Recording. Too early to judge.", updated);
  }
  return view("faulty", "warn", FAULTY,
    "A file is missing or damaged. The screen shows no figures instead of wrong ones. Tell the operator.", { reason: record.status_reason, figures: false });
}

export function progressView(record) {
  const start = ms(record.freeze?.start);
  const judgement = ms(record.review?.judgement && `${record.review.judgement}T00:00:00Z`);
  const report = ms(record.review?.report_for_information && `${record.review.report_for_information}T00:00:00Z`);
  if (![start, judgement, report].every(Number.isFinite)) return null;
  const total = Math.round((judgement - start) / DAY);
  const through = ms(record.computed_through);
  const done = Number.isFinite(through) ? Math.min(total, Math.round((through - start) / DAY)) : 0;
  return { total, done, text: done ? `Day ${done} of ${total}` : `Day 1 of ${total}`,
    share: done / total, reportShare: (report - start) / (judgement - start),
    started: dayYear(start), report: dayYear(report), judgement: dayYear(judgement) };
}

// ---------- trades, with what may be shown ----------
const FIGURES = ["entry_price", "stop_price", "size_usdt", "risk_usdt"];

function noteOf(row, saved) {
  return row.mark ?? saved?.get(row.signal_id) ?? null;
}

// One open trade. Without a note its last price and result are not in the answer
// of this function at all, so that they cannot reach the page in any form.
export function openTrade(row, desk, saved) {
  const exit = list(desk.today.exits).find((one) => one.signal_id === row.signal_id) ?? null;
  const mark = noteOf(row, saved);
  const { last_price, open_result_after_entry_cost_usdt, ...rest } = row;
  const hidden = !exit && !mark;
  return { ...rest, mark, exit, hidden, inRecord: true,
    ...(exit || hidden ? {} : { last_price, open_result_after_entry_cost_usdt }) };
}

export function openTrades(desk, saved) {
  return desk.open_trades === null || desk.open_trades === undefined ? null
    : list(desk.open_trades).map((row) => openTrade(row, desk, saved));
}

const marksWord = (desk) => ({ OFF: "Notes are off", UNREADABLE: "Notes cannot be read" }[desk.marks.status] ?? null);

// "Seen in time?" and "Would take?" in the two tables. `ended`: by its place, when its exit is closed until another note.
export function markCells(row, desk, ended = Boolean(row.exit || row.exit_at)) {
  const yes = (value) => (value ? "Yes" : "No");
  if (row.mark?.counts) return { seen: yes(row.mark.seen_in_time), take: yes(row.mark.would_take), quiet: false };
  if (row.mark) return { seen: "No mark", take: "No mark", quiet: true, note: "Your note came too late" };
  if (marksWord(desk)) return { seen: marksWord(desk), take: marksWord(desk), quiet: true };
  return !ended ? { seen: "Not yet", take: "Not yet", quiet: false } : { seen: "No mark", take: "No mark", quiet: true };
}

export function openEnding(row, now) {
  if (row.exit) {
    const at = ms(row.exit.exit_at);
    return { title: endingText(row.exit.exit_reason), sub: `${day(at)}, ${row.exit.exit_reason === "stop" ? between(at) : clock(at)}` };
  }
  const at = dayClock(ms(row.latest_exit_at));
  return row.member_key === "t1-4h" ? { title: "Ends when the trend turns", sub: `at the latest ${at}, or at the stop` }
    : { title: "Ends when time is up", sub: `${at}, or at the stop` };
}

// ---------- the cards ----------
export const ANSWERS = (mark) => `Seen in time: ${mark.seen_in_time ? "yes" : "no"}. Would take: ${mark.would_take ? "yes" : "no"}.`;

function lateText(mark, exit) {
  const saved = clock(ms(mark.marked_at));
  if (!exit) return "The trade had already ended, so your note came too late.";
  const at = ms(exit.exit_at);
  return exit.exit_reason === "stop"
    ? `The stop was hit ${between(at)}, and you saved at ${saved}. The app could see the stop only after the ${clock(at + QUARTER)} candle. The trade had already ended, so your note came too late.`
    : `The trade ended at ${clock(at)}, and you saved at ${saved}. The trade had already ended, so your note came too late.`;
}

// Why a note cannot be saved now, for a trade that has not ended.
export function blockedText(desk) {
  if (desk.marks.status === "UNREADABLE") return "A note cannot be saved now: the file with your notes is damaged. This does not mean that you have no notes. Tell the operator.";
  if (desk.marks.status === "OFF") return "A note cannot be saved now: saving notes is not set up here.";
  const reason = desk.today.reason ? ` Reason: ${desk.today.reason}` : "";
  return `Saving a mark must wait until the app knows again whether this trade is still open.${reason}`;
}

export function cardOf(row, desk, now, saved) {
  const { code, name, frame } = rule(row.member_key);
  const signalAt = ms(row.signal_at);
  const word = dayWord(signalAt, now);
  const exact = isDecimal(row.entry_price);
  const shown = exact ? row : isObject(row.about) ? row.about : null;
  const exit = row.exit ?? list(desk.today.exits).find((one) => one.signal_id === row.signal_id) ?? null;
  const mark = noteOf(row, saved);
  const ended = Boolean(exit) || row.state === "ENDED";
  const [reason, ends] = whyText(row, now);
  const card = {
    id: row.signal_id, symbol: row.coin, code, coin: coinName(row.coin), side: row.side, sideName: sideName(row.side),
    rule: [name, code, frame].filter(Boolean).join(" · "),
    age: word === "today" ? `New today, ${clock(signalAt)}` : `${capital(word)}, ${clock(signalAt)}`,
    why: [reason, ends].filter(Boolean).join(" "), ends, entryTime: clock(ms(row.entry_at)), about: Boolean(shown) && !exact,
    figures: shown && FIGURES.map((key) => shown[key]),
    estimate: null, likely: null, mark, ended,
  };
  if (card.about) card.estimate = `“About” means an estimate from the last close. The exact figures come just after ${clock(ms(row.exact_at))}. Until then, a limit can still leave this signal out.`;
  if (!shown && row.likely_reason) card.likely = `The record will probably leave this signal out. Reason: ${inside(reasonText(row.likely_reason))}. This is certain just after ${clock(ms(row.exact_at))}.`;
  const how = exit && `${endingText(exit.exit_reason)}, ${day(ms(exit.exit_at))}, ${exit.exit_reason === "stop" ? between(ms(exit.exit_at)) : clock(ms(exit.exit_at))}. Exit price ${isDecimal(exit.exit_price) ? price(row.coin, exit.exit_price).text : figure(exit.exit_price)}. ${RESULT_LATER}`;
  if (isDecimal(exit?.exit_price)) card.exitTitle = `Exit price ${exit.exit_price}`; // the full value
  if (mark && mark.counts === false) {
    card.kind = "late-note";
    card.title = "Note kept, but it counts as “No mark”.";
    card.text = `${lateText(mark, exit)} ${ANSWERS(mark)}`;
    card.how = how;
  } else if (mark) {
    card.kind = "saved";
    card.title = `Note saved ${dayClock(ms(mark.marked_at))},`;
    const after = ended ? how ?? RESULT_LATER
      : row.inRecord ? `Result so far, up to ${clock(ms(desk.record.computed_through))}: ${signed(row.open_result_after_entry_cost_usdt).text} USDT.`
        : joinsText(row, now);
    card.text = `before the result was known. ${after}`;
    card.fixed = "The answers are fixed and cannot be changed.";
  } else if (ended) {
    card.kind = "too-late";
    card.title = "No mark. The result is already known.";
    card.text = "A mark after the result would be hindsight, so the buttons are gone.";
    card.how = how;
  } else if (row.can_mark) card.kind = "ask";
  else {
    card.kind = "blocked";
    card.text = blockedText(desk);
  }
  return card;
}

// Today's signals and the open trades that need a word from the owner. `saved`:
// notes the server confirmed in this visit, by signal.
export function cardsView(desk, now, saved = new Map()) {
  if (desk.record.status === "STOPPED" || desk.today.status === "ENDED") return { cards: [], waiting: 0 };
  const open = openTrades(desk, saved) ?? [];
  const inRecord = new Set([...open, ...list(desk.finished_trades?.trades)].map((row) => row.signal_id));
  const fresh = list(desk.today.signals).filter((row) => row.state !== "NOT_TAKEN" && !inRecord.has(row.signal_id));
  const asked = open.filter((row) => !row.mark || saved.has(row.signal_id) || row.mark.counts === false);
  const cards = [...fresh, ...asked]
    .sort((a, b) => ms(b.signal_at) - ms(a.signal_at))
    .map((row) => cardOf(row, desk, now, saved));
  return { cards, waiting: cards.filter((card) => card.kind === "ask" || card.kind === "blocked").length };
}

// The line about the signal check. "Nothing to mark" only after a real check.
export function checkView(desk, waiting, now) {
  const { status, reason } = desk.today;
  const said = (at) => (/\d/.test(dayWord(at, now)) ? `on ${day(at)}` : dayWord(at, now));
  const at = (iso) => `${said(ms(iso))} at ${clock(ms(iso))}`;
  const last = desk.today.checked_at ? `Last checked ${at(desk.today.checked_at)}.` : "Not checked yet since the app was started.";
  if (status === "CHECKED") {
    if (waiting) return null;
    const next = ms(desk.today.next_check_at);
    const word = said(next);
    return { kind: "quiet", tone: "plain", title: "Nothing to mark.",
      text: `${last}${Number.isFinite(next) ? ` The next signals can come ${word === "today" ? "" : `${word} `}at ${clock(next)}.` : ""}` };
  }
  if (status === "CHECKING") return { kind: "checking", tone: "plain", title: "Checking now…", text: `${last} A new signal can appear in a few minutes.` };
  if (status === "ENDED") return null;
  return { kind: "not-checked", tone: "warn", title: "New signals: not checked.",
    text: `${last} Reason: ${reason ?? "not given"}${/[.!?]$/.test(reason ?? "") ? "" : "."} A signal may have come since then. Saving a mark must wait too, until the app knows again whether a trade is still open.` };
}

// Where the last check and the record do not agree, only while the API says so.
export function differenceCards(desk, saved = new Map()) {
  const rows = [...list(desk.open_trades), ...list(desk.finished_trades?.trades), ...list(desk.today.signals)];
  const names = { entry_price: "entry", stop_price: "stop", size_usdt: "size", risk_usdt: "loss at the stop" };
  return list(desk.differences).map((one) => {
    const [key, symbol, side, ...rest] = one.signal_id.split(":");
    const both = one.check && one.record;
    const closed = one.closed === true; // closed until the older note: every figure, whether the two differ in it or not
    const differ = FIGURES.filter((name) => (closed ? true : both ? one.check[name] !== one.record[name] : name === "entry_price"));
    // A price has the coin's decimals; every digit where the two would look the same.
    const shown = (side_, name) => {
      if (closed) return "after your note";
      if (!["entry_price", "stop_price"].includes(name) || !isDecimal(side_[name])) return figure(side_[name]);
      const text = price(symbol, side_[name]).text;
      return both && [one.check, one.record].every((other) => price(symbol, other[name]).text === text) ? figure(side_[name]) : text;
    };
    const say = (side_) => (side_ ? `${coinName(symbol)} ${sideName(side).toLowerCase()}, ${differ.map((name) => `${names[name]} ${shown(side_, name)}`).join(", ") || `entry at ${clock(ms(side_.entry_at))}`}` : "no trade");
    const noted = rows.some((row) => row.signal_id === one.signal_id && row.mark) || saved.has(one.signal_id)
      || list(desk.marks.without_trade).some((row) => row.signal_id === one.signal_id);
    return { id: one.signal_id, tone: "warn", title: "The record differs from what you saw.", rule: rule(key).name,
      full: [one.check, one.record].filter(Boolean).map((side_) => differ.filter((name) => closed || isDecimal(side_[name])).map((name) => `${names[name]} ${closed ? "after your note" : side_[name]}`).join(", ")).join("; "),
      text: `Shown on ${day(ms(rest.join(":")))}: ${say(one.check)}. In the record: ${say(one.record)}. The record is the one that counts.${noted ? " Your note is kept." : ""}` };
  });
}

// ---------- the signals the record did not take ----------
// Each reason's number and its signals, from here and nowhere else: the record's own, and those of the check since then, by the same cut.
// A signal that is in both is counted and listed once. A signal has its name, side, rule and time here, and nothing else: no price, no result.
export function leftOutView(desk) {
  const cut = cutOf(desk);
  const today = list(desk.today.signals).filter((row) => row.state === "NOT_TAKEN" && ms(row.signal_at) >= cut);
  const counts = new Map(Object.entries(desk.record.main_result?.group?.skipped ?? {}));
  const named = new Map();
  const name = (row) => { if (typeof row.signal_id === "string" && !named.has(row.signal_id)) named.set(row.signal_id, row); };
  list(desk.signals_not_taken).forEach(name);
  for (const row of today) if (!named.has(row.signal_id)) { counts.set(row.reason, (counts.get(row.reason) ?? 0) + 1); name(row); }
  const signalsOf = (reason) => [...named.values()].filter((row) => row.reason === reason)
    .map((row) => { const words = rule(row.member_key); return { id: row.signal_id, coin: coinName(row.coin), side: row.side, rule: [words.name, words.code, words.frame].filter(Boolean).join(" · "), at: ms(row.signal_at), time: dayClock(ms(row.signal_at)) }; })
    .sort((a, b) => (b.at || 0) - (a.at || 0) || byName(a.coin, b.coin) || byName(a.rule, b.rule));
  const line = (reason, count) => ({ reason, text: reasonText(reason), count, signals: count > 0 ? signalsOf(reason) : [] });
  const complete = Boolean(desk.record.main_result);
  const rows = [...REASONS.keys()].filter((reason) => complete || counts.has(reason)).map((reason) => line(reason, counts.get(reason) ?? 0));
  for (const [reason, count] of counts) if (!REASONS.has(reason) && count > 0) rows.push(line(reason, count));
  const cards = today.filter((row) => !OUTSIDE.includes(row.reason)).map((row) => ({
    id: row.signal_id, coin: coinName(row.coin), side: row.side, sideName: sideName(row.side), rule: rule(row.member_key).name,
    today: dayWord(ms(row.signal_at), ms(desk.record.as_of)) === "today",
    at: `${capital(dayWord(ms(row.signal_at), ms(desk.record.as_of)))}, ${clock(ms(row.signal_at))}`,
    title: "The record did not take this signal.",
    text: `Reason: ${inside(reasonText(row.reason))}. There is no paper trade, so there is no result.${row.mark ? ` Your note is kept, but has no result. ${ANSWERS(row.mark)}` : ""}`,
  }));
  const why = { not_known_yet: "Its result is not known yet.", not_taken: "The record did not take this signal, so there is no result.", not_in_record: "The record has no such trade, so there is no result." };
  const notes = list(desk.marks.without_trade).map((one) => {
    const [key, symbol, side, ...rest] = one.signal_id.split(":");
    return { id: one.signal_id, text: `${coinName(symbol)} ${sideName(side).toLowerCase()}, ${rule(key).name}, ${dayClock(ms(rest.join(":")))}: your note is kept. ${why[one.reason] ?? ""} ${ANSWERS(one)}` };
  });
  const all = rows.reduce((sum, row) => sum + row.count, 0);
  const checked = ms(desk.today.checked_at);
  const foot = `${all} ${all === 1 ? "signal" : "signals"}${Number.isFinite(checked) ? `, last check ${dayClock(checked)}` : ""}. The numbers can grow after each check.${all ? " Press a row to see its signals." : ""}`;
  return { rows, cards, notes, foot };
}
const byName = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
// Fewer signals are named than counted. null: every one is named.
export function unnamedText({ count, signals }) {
  const named = signals.length;
  if (named >= count) return null;
  if (!named) return `${count === 1 ? "This signal" : `These ${count} signals`} can’t be named now. The number itself is right.`;
  return `${named} of ${count} signals ${named === 1 ? "is" : "are"} listed. The other ${count - named} can’t be named now. The number itself is right.`;
}

// ---------- figures ----------
export function groupView(desk) {
  const main = desk.record.main_result;
  if (!main) return null;
  const { group } = main;
  const last = list(desk.record.days).at(-1)?.group_value_usdt ?? null;
  const finished = desk.finished_trades;
  const stop = desk.safety_stop;
  const none = group.trades_closed + group.trades_open === 0;
  return {
    result: signed(group.result_after_costs_1_5x_usdt, " USDT"),
    account: last === null ? "The account’s value is not known." : `The account stands at ${figure(last)} of ${figure(main.book_usdt)} USDT, open trades included.`,
    fall: group.largest_fall_usdt === null ? NO_VALUE : `${figure(group.largest_fall_usdt)} USDT`,
    trades: none ? "No trade yet" : `${group.trades_closed} finished, ${group.trades_open} open`,
    gained: none ? "" : !finished ? "" : finished.count ? `${finished.gained} of ${finished.count} finished trades gained` : "No finished trade yet",
    stop: stop ? `${figure(stop.stop_value_usdt)} USDT` : NO_VALUE,
    stopNote: desk.record.status === "STOPPED" ? "75% of the highest value. The record has ended."
      : `75% of the highest value. If the account closes a day there, the record ends for good.${stop && last !== null ? ` Room left: ${figure(minus(last, stop.stop_value_usdt))}.` : ""}`,
  };
}

export function daysView(record) {
  const days = list(record.days).map((one) => ({ at: ms(one.close_at), value: one.group_value_usdt,
    source: String(one.source).startsWith("recorded") ? "Recorded by the daily run" : "Worked out later from the stored candles" }));
  const start = ms(record.freeze?.start);
  const points = days.length ? [{ at: start, value: record.main_result?.book_usdt }, ...days] : [];
  // After one year the same day and month come again: the dates then show the year.
  return { days: [...days].reverse(), points, years: days.length > 365 };
}

const each = (part) => (part.trades ? { count: `${part.trades} finished, `, value: signed(part.result_per_trade_1_5x_usdt), tail: " each" } : { count: "no finished trade yet" });

export function extraLines(record) {
  const main = record.main_result;
  if (!main) return null;
  const lines = new Map(list(main.lines).map((line) => [line.key, line]));
  const plain = (name, line, shows) => line && ({ name, shows,
    result: line.trades_closed + line.trades_open ? { value: signed(line.result_after_costs_1_5x_usdt) } : { count: "No trade yet" } });
  const sells = "Do its sells work by themselves?";
  const rows = [
    plain("The three rules, but no new trade while BTC is falling", lines.get("group-btc-not-falling"), "Would standing aside in a falling market help?"),
    plain("T1, sells only", lines.get("t1-4h-sells"), sells),
    plain("R2, sells only", lines.get("r2-1h-sells"), sells),
    plain("T3, sells only", lines.get("t3-4h-sells"), sells),
    plain("T5 on 4-hour candles", lines.get("t5-4h"), "A fourth rule, watched but not a member"),
  ];
  for (const key of ["t1-4h", "t3-4h"]) {
    const name = list(main.members).find((one) => one.key === key)?.name;
    const sets = main.trend_and_volume_mark?.members?.[name];
    if (sets) rows.push({ name: `${rule(key).code} trades with trend and volume behind them`, result: each(sets.with), without: each(sets.without) });
  }
  const all = record.all_hours_view;
  if (all) {
    const some = list(all.members).some((one) => one.trades_closed + one.trades_open);
    rows.push({ name: "All three rules at all hours, the study’s own sizing", shows: "Not tradable by hand: it includes the night",
      result: some ? { value: signed(all.group?.result_after_costs_1_5x_pct, "%") } : { count: "No trade yet" } });
  }
  return rows.filter(Boolean);
}

export function summaryView(desk, now) {
  const { status, summary } = desk.marks;
  if (status === "UNREADABLE") return { problem: "Your notes cannot be read now.", text: "The file with your notes is damaged. This does not mean that you have no notes. Tell the operator." };
  if (status !== "ON") return { problem: "Notes are off.", text: "Saving notes is not set up here." };
  if (!summary) return { problem: "No result yet" };
  const names = { seen_would_take: "Seen in time, would take", seen_would_not_take: "Seen in time, would not take", missed: "Missed", no_mark: "No mark",
    ...(summary.after_later_card?.count > 0 ? { after_later_card: "Written after a later card of the same coin" } : {}), all: "All finished trades" };
  const more = { after_later_card: "You may have seen how the trade was going. Not counted in the rows above." };
  const count = summary.all?.count ?? 0;
  const due = now >= ms(`${desk.record.review?.judgement}T00:00:00Z`);
  const lead = count === 0 ? "No finished trade so far." : `${count} finished ${count === 1 ? "trade" : "trades"} so far.`;
  const cells = (sums, key) => ({ count: sums[key]?.count, value: sums[key]?.count ? signed(sums[key].result_after_costs_1_5x_usdt) : null });
  // The signals before and since the day of the cards with the reasons: two parts as sent, never added up here.
  const { status: change, since, before, after } = desk.marks.with_reasons ?? {};
  const parts = change === "ON_SINCE" && isObject(before) && isObject(after) && Number.isFinite(ms(since));
  return {
    rows: Object.entries(names).map(([key, name]) => ({ name, more: more[key] ?? null, ...cells(summary, key), ...(parts ? { before: cells(before, key), after: cells(after, key) } : {}) })),
    since: parts ? dayClock(ms(since)) : null,
    unknown: change === "NOT_KNOWN" ? "The day of the new cards is not known." : null,
    note: `This says something about your own choices, not about the rules.${due ? "" : ` ${lead} The record is judged only after 24 months, not before.`}`,
  };
}

// ---------- hide and show (owner-answer of 29 Dec 2026) ----------
export const SECTIONS_KEY = "spot-research.paper-record-sections.v1";
// Open on a first visit; every other section starts hidden.
const FIRST_VISIT = Object.freeze({ need: true, group: true, rules: false, open: true, finished: false, marks: false, left: false, extra: false, judged: false });

// The owner's stored choices, by section. Anything that cannot be read counts as "nothing stored".
export function storedSections(text) {
  try {
    const said = JSON.parse(text);
    return isObject(said) ? Object.fromEntries(Object.keys(FIRST_VISIT).filter((key) => typeof said[key] === "boolean").map((key) => [key, said[key]])) : {};
  } catch { return {}; }
}
export const sectionOpen = (key, choices) => choices[key] ?? FIRST_VISIT[key];

const many = (count, one, more) => (count === 1 ? one : more);
// What a hidden section says beside its title. Never a result, a price, a gain, a
// loss or how a trade ended. null (no line at all) when its number is not known.
export function shortLines(desk, now, saved) {
  const { all, no_mark: none } = desk.marks.summary ?? {};
  const marked = all?.count - none?.count;
  const left = leftOutView(desk);
  const today = left.cards.filter((card) => card.today).length; // of today's Colombo date, as the card says
  const before = left.rows.reduce((sum, row) => sum + row.count, 0) - today; // today's cards are in the column too
  const extra = extraLines(desk.record)?.length;
  const judged = ms(desk.record.review?.judgement && `${desk.record.review.judgement}T00:00:00Z`);
  return {
    // "No note is missing" only after a real check, and not beside a trade that ended without a note.
    need: desk.today.status === "CHECKED" && !cardsView(desk, now, saved).cards.some((card) => card.kind === "too-late") ? "No note is missing" : null,
    group: "Result, largest fall, safety stop and the account chart",
    rules: "New trend, Back to the average, Strong trend",
    open: "Prices, end and result so far of each open trade",
    finished: "Prices, end and result of each finished trade",
    marks: desk.marks.status === "ON" && Number.isInteger(marked) && all.count > 0
      ? `${marked} of ${all.count} finished trades ${many(marked, "has", "have")} your mark` : null,
    left: left.rows.length && Number.isInteger(before) ? `${before} ${many(before, "signal", "signals")} so far${today ? `, and ${today} today` : ""}` : null,
    extra: extra ? `${extra} extra ${many(extra, "line", "lines")}` : null,
    judged: Number.isFinite(judged) ? `Once, on ${longDate(judged)}` : null,
  };
}

export function openNote(desk, trades) {
  const fresh = list(desk.today.signals).filter((row) => ms(row.signal_at) >= cutOf(desk) && ["WAITING_FOR_ENTRY", "ENTERED", "ENDED"].includes(row.state));
  const waiting = fresh.filter((row) => row.state === "WAITING_FOR_ENTRY");
  const entered = fresh.filter((row) => row.state !== "WAITING_FOR_ENTRY");
  const names = (rows) => [...new Set(rows.map((row) => coinName(row.coin)))].join(", ").replace(/, ([^,]*)$/, " and $1");
  const said = [`Counted up to ${dayClock(ms(desk.record.computed_through))}.`];
  if (waiting.length === 1) said.push(`If the new ${names(waiting)} signal becomes a trade, it joins the figures with the next morning update.`);
  else if (waiting.length) said.push(`If the new signals (${names(waiting)}) become trades, they join the figures with the next morning update.`);
  if (entered.length) said.push(`The new ${entered.length === 1 ? "trade" : "trades"} (${names(entered)}) ${entered.length === 1 ? "joins" : "join"} the figures with the next morning update.`);
  if (trades.some((row) => row.hidden)) said.push("The group and rule totals still contain a trade whose result is hidden.");
  return said.join(" ");
}
