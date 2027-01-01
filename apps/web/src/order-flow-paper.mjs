// The order-flow list of the Practice signals panel (#516): GET /api/research/order-flow-paper.
// Pure except for the two requests. Every figure is the API's own or worked out from its text.
// A live figure is always "about" and a final one never; they are never mixed. What the API
// does not say reads "not known" or "not sent yet". No last price is ever printed.
import { ago } from "./practice-signals.mjs";
import { API_ORIGIN } from "./runtime-config.mjs";
import { clock, coinName, day, dayClock, dayWord, figure, isDecimal, signed } from "./paper-record-state.mjs";
import { NOT_SENT, amberLine, eventCheck, isHidden, levelRows, placeOf, price, spell, unknownLevels, weekVolume } from "./signal-pages.mjs";
import { FLOW_NAMES, REPAIRS_NOT_SENT, RULES_NOT_SENT, candlesFrom, dayAt, lostDays, missingParts, notTakenText, partText, paymentsText, rehearsalLines, repairsOf, rulesUnknown, usdtResult } from "./order-flow-words.mjs";
import { SCALE, exact, fixed, levelSource, ratio } from "./signal-levels.mjs";

export const FLOW_PATH = "/api/research/order-flow-paper";
export const FLOW_EVERY_MS = 5_000;
export const FLOW_OLD_MS = 15_000;
export const FLOW_LINE = "Research paper, unvalidated. No verdict. In earlier tests, none of 11 order-flow rules passed.";
export const FLOW_RULE = "Order flow: Active as long as one of the two trades is open. Win and Loss follow the close stop. The wide stop is shown beside it, if it was taken.";
const BY_HAND = "“By hand” means a paper entry 120 seconds after the signal. This is an assumption, not your measured speed.";
const HAND = 120;
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const QUARTER = HOUR / 4;
export const GROUPS = Object.freeze([
  ["WITH_ORDER_FLOW", { title: "With order flow", note: "The price pattern and the order flow were both there.", tag: "Order flow", look: "with" }],
  ["ORDER_FLOW_NOT_KNOWN", { title: "Order flow not known yet", note: "The morning check decides if they join the list above.", tag: "Order flow?", look: "unknown", apart: "not known yet" }],
  ["COULD_NOT_HAVE_TAKEN", { title: "You could not have taken these", note: "Published later than 30 seconds after the signal, or found only by the morning check.", tag: "Order flow", look: "late", apart: "published late or found by the check" }],
  ["PRICE_PATTERN_ONLY", { title: "Price pattern only, for comparison", note: "Not order-flow signals. They show if the order flow adds anything.", tag: "Price only", look: "price", apart: "price pattern only" }],
]);
const groupOf = (name) => GROUPS.find(([key]) => key === name)?.[1];

// ---------- reading ----------
export class FlowError extends Error { constructor(message, status) { super(message); this.status = status; } }
async function call(fetcher, path, init = {}) {
  const response = await fetcher(API_ORIGIN + path, { credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(10_000), ...init, headers: { Accept: "application/json", ...init.headers } });
  let body = null;
  try { body = await response.json(); } catch { /* the status says enough */ }
  return { status: response.status, body };
}
export async function readFlow(fetcher) {
  const { status, body } = await call(fetcher, FLOW_PATH, { method: "GET" });
  if (status !== 200) throw new FlowError(`HTTP ${status}`, status);
  if (typeof body?.status !== "string" || !Array.isArray(body.signals)) throw new FlowError("Not the order-flow list's answer.", 200);
  return body;
}
export const flowMissing = (error) => [404, 421].includes(error?.status);
// One tap, one time. { seen_at } or { problem: the API's own sentence, seen: true when it was saved before }.
export async function saveSeen(fetcher, id) {
  try {
    const { status, body } = await call(fetcher, `${FLOW_PATH}/seen`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ signal_id: id }) });
    if (status === 201 && Number.isFinite(body?.seen_at)) return { seen_at: body.seen_at };
    if (body?.code === "ALREADY_SEEN" && Number.isFinite(body.seen_at)) return { seen_at: body.seen_at };
    return { problem: typeof body?.detail === "string" ? body.detail : "The app did not say why." };
  } catch { return { problem: "The research service did not answer." }; }
}

// ---------- signals ----------
const list = (value) => (Array.isArray(value) ? value : []);
const two = (n) => String(n).padStart(2, "0");
const local = (at) => new Date(at + 5.5 * HOUR);
export const seconds = (at) => (Number.isFinite(at) ? `${clock(at)}:${two(local(at).getUTCSeconds())}` : "time not known");
const tenths = (at) => (Number.isFinite(at) ? `${seconds(at)}.${Math.floor(local(at).getUTCMilliseconds() / 100)}` : "not known");
const shortDay = (at, now) => (dayWord(at, now) === "today" ? clock(at) : dayClock(at));
const upper = (raw) => (raw.side === "buy" ? "LONG" : "SHORT");
const RESULTS = { WIN: "WIN", LOSS: "LOSS", EVEN: "ZERO" };
export function flowItems(body) {
  return list(body?.signals).filter((raw) => typeof raw?.id === "string" && groupOf(raw.group)).map((raw) => {
    return { key: `flow:${raw.id}`, list: "flow", strategy: raw.strategy, coin: raw.coin, timeframe: "15m", at: raw.times?.pattern_complete ?? NaN, kind: "flow", active: raw.tab === "ACTIVE",
      result: raw.confirmed === false ? null : RESULTS[raw.outcome] ?? null, group: raw.group, inHours: raw.in_his_hours === true, raw };
  });
}
const tradesAt = (raw, delay) => ["close", "wide"].map((kind) => list(raw.trades).find((one) => one.stop_kind === kind && Number(one.delay_seconds) === delay) ?? null);
const flowState = (raw) => (["yes", "no", "unknown"].includes(raw.flag) ? raw.flag : raw.group === "WITH_ORDER_FLOW" ? "yes" : raw.group === "PRICE_PATTERN_ONLY" ? "no" : raw.group === "ORDER_FLOW_NOT_KNOWN" ? "unknown"
  : ["no", "unknown"].find((state) => list(raw.parts).some((one) => one.state === state)) ?? (list(raw.parts).length ? "yes" : "unknown"));
const FLOW_WORDS = { yes: "yes", no: "no", unknown: "not known yet" };

// One fixed sentence for each rule, side and answer of the order flow.
export function why(item) {
  const up = item.raw.side === "buy";
  const state = flowState(item.raw);
  const [level, press, orders] = up ? ["low", "selling", "sell"] : ["high", "buying", "buy"];
  // Exactly which part was not there or is not known; the general words only when the API names no part.
  const last = state === "yes" ? "" : missingParts(item) || { no: " The order flow was not there.", unknown: " If the order flow was there, is not known yet." }[state];
  if (item.strategy === "OF1") return state === "yes" ? `Heavy ${press} ${up ? "below" : "above"} yesterday’s ${level} did not push the price further. It came back inside.` : `The price broke yesterday’s ${level} and came back.${last}`;
  if (item.strategy === "OF2") {
    const zone = up ? "the buying zone of a rise" : "the selling zone of a fall";
    return state === "yes" ? `The price came back twice into ${zone}. Heavy ${press} both times, and the second ${level} was ${up ? "higher" : "lower"}.` : `Two ${level}s in ${zone}, the second ${up ? "higher" : "lower"}.${last}`;
  }
  const [broken, side] = up ? ["high", "above"] : ["low", "below"];
  return state === "yes" ? `Heavy ${up ? "buying" : "selling"} broke yesterday’s ${broken}, few ${orders} orders stood ${side} it, and the price stayed ${side}.` : `The price broke yesterday’s ${broken} and stayed ${side}.${last}`;
}

// ---------- the feed ----------
const lostSince = (part) => (Number.isFinite(part?.lost_since) ? part.lost_since : null);
// "OK", "BOOK" (the order book of a coin is lost), "LOST", "NOT_RUNNING".
export function feedView(body, now) {
  const feed = body?.feed ?? {};
  const old = !(now - feed.as_of <= FLOW_OLD_MS);
  if (feed.state === "NOT_RUNNING") return { state: "NOT_RUNNING", since: feed.since };
  if (feed.state !== "OK" || old) return { state: "LOST", since: feed.state === "LOST" && Number.isFinite(feed.since) ? feed.since : feed.last_message_at ?? feed.as_of };
  const coins = Object.entries(feed.coins ?? {});
  const trades = coins.filter(([, one]) => lostSince(one?.trades) !== null);
  if (trades.length) return { state: "LOST", since: Math.min(...trades.map(([, one]) => lostSince(one.trades))), coins: trades.map(([coin]) => coin) };
  const book = coins.filter(([, one]) => lostSince(one?.book) !== null);
  return book.length ? { state: "BOOK", since: Math.min(...book.map(([, one]) => lostSince(one.book))), coins: book.map(([coin]) => coin) } : { state: "OK" };
}
const lostFor = (feed, coin) => feed.state === "NOT_RUNNING" || (feed.state === "LOST" && (!feed.coins || feed.coins.includes(coin)));
const spanText = (one, now) => `${shortDay(one.from, now)} to ${Number.isFinite(one.to) ? clock(one.to) : "now"}`;
// last_check: the last day the morning check has gone through (a UTC day, as text). It has run when that is the last whole day.
const checkRan = (body, now) => dayAt(body?.last_check) >= (Math.floor(now / DAY) - 1) * DAY;
// No coin of the list can have a signal yet: the exchange's order rules are still not known.
const COINS = ["BTCUSDT", "ETHUSDT"];
const noRules = (body) => COINS.every((coin) => list(body.order_rules_not_known).some((one) => one.coin === coin && one.until === null));
// Is "no signal" something that may be said? Never while the feed is lost, the program was off, or the check has not run.
export function whyNotQuiet(body, now) {
  const feed = feedView(body, now);
  if (noRules(body)) return "the exchange’s rules for orders are not known yet";
  if (feed.state === "NOT_RUNNING") return "the program is not running";
  if (feed.state === "LOST") return "the live feed is lost";
  if (list(body.feed?.off).length) return "the laptop was off for a time";
  if (lostDays(body.missing_data).some((one) => one.signals)) return "saved data are missing for a time";
  return checkRan(body, now) ? null : "the morning check has not run yet";
}

const REPAIRS_SHOWN = 3;
const LOST_SHOWN = 4; // newest days; the others are counted
const named = (coins) => (coins ? ` (${coins.map(coinName).join(", ")})` : "");
// `from` and `until` are days as text, as `last_check`; the list ends at 05:30 (Colombo) of `until`.
const waits = (body) => (typeof body.feed?.waiting_for === "string" && body.feed.waiting_for.trim() ? [{ title: "The program is waiting:", text: `${body.feed.waiting_for.trim().replace(/\.$/, "")}.`, tone: "warn" }] : []);
// The box above the list: { state, title, lines [{ title, text, tone }], switch: show the hours switch }.
// `own`: the list Order flow itself is open; only there stand the repairs and "No signals possible". `allRepairs`: "Show 2 more" was pressed.
export function flowBox(body, { now, error = null, items = [], hours = "mine", own = false, allRepairs = false }) {
  if (!body) return flowMissing(error) ? { state: "missing", title: "Order flow: not started yet", lines: [] } : error ? { state: "warn", title: "Order flow: could not be read.", lines: [{ text: "Its signals are left out. The other lists are still shown." }] } : { state: "plain", title: "Order flow: being read…", lines: [] };
  const say = (title, text = "", tone = "warn") => ({ title, text, tone });
  const reason = body.reason ? `Reason: ${body.reason}` : "";
  if (body.status === "NOT_STARTED") return { state: "plain", title: "Order flow: not started.", lines: [say("", "The list appears only after your yes to the start.", "plain")] };
  if (body.status === "WAITING_FOR_THE_START") return { state: "plain", title: "Order flow: waiting for the start.", lines: [say("", Number.isFinite(dayAt(body.from)) ? `It starts on ${dayClock(dayAt(body.from))} (Colombo).` : "Its start is not known yet.", "plain"), ...waits(body)] };
  if (body.status === "UNREADABLE") return { state: "warn", title: "Order flow: cannot be read now.", lines: [say("", `${reason} No signal is shown instead of a wrong one.`.trim())] };
  const feed = feedView(body, now);
  const lines = [];
  // After the stop there is no new signal, but trades that are open still run on.
  const ended = body.status === "ENDED";
  const stillOpen = ended && items.some((one) => one.active);
  if (ended) {
    const at = Number.isFinite(body.stopped_at) ? body.stopped_at : dayAt(body.until);
    lines.push(say("This list has ended.", `${Number.isFinite(at) ? `On ${dayClock(at)} (Colombo). ` : ""}${reason ? `${reason.replace(/\.$/, "")}. ` : ""}${stillOpen ? "No new signals. Open trades still end by their rules. " : ""}All signals stay to read.`, "plain"));
    if (stillOpen && ["LOST", "NOT_RUNNING"].includes(feed.state)) lines.push(say(`${feed.state === "LOST" ? "Live feed lost" : "The program is not running"}${Number.isFinite(feed.since) ? ` since ${shortDay(feed.since, now)}` : ""}${named(feed.coins)}.`, "Open trades stand still."));
  }
  else {
    if (feed.state === "LOST") lines.push(say(`Live feed lost since ${shortDay(feed.since, now)}${named(feed.coins)}.`, "No new signals. Open trades stand still. No signal is not the same as nothing happened."));
    if (feed.state === "NOT_RUNNING") lines.push(say(`The program is not running${Number.isFinite(feed.since) ? ` since ${shortDay(feed.since, now)}` : ""}.`, "No live signals now. The morning check finds them. No signal is not the same as nothing happened."));
    if (feed.state === "BOOK") lines.push(say(`Order book lost since ${shortDay(feed.since, now)}${named(feed.coins)}.`, "New signals are still shown, but no paper trade is made: it cannot be priced. OF3 shows “order flow not known yet”."));
    for (const one of list(body.feed?.off)) lines.push(say(`The laptop was off from ${spanText(one, now)}.`, "No live signals then. The morning check finds them. They come under “You could not have taken these”."));
    lines.push(...waits(body));
    const off = Math.abs(body.feed?.clock_difference_ms ?? 0);
    if (off >= 1000) lines.push(say(`The clock is ${(off / 1000).toFixed(1)} seconds off.`, "Times may be wrong. The check uses the exchange’s own times."));
    if (body.status === "RUNNING" && !checkRan(body, now)) lines.push(say("The morning check has not run yet.", "Yesterday’s results stay “about”."));
    if (body.status === "RUNNING" && new Date(now).getUTCDate() === 1) lines.push(say("No signals on the 1st of a month.", "From 05:30 on the 1st to 05:30 on the 2nd (Colombo). Open trades still end by their rules.", "plain"));
  }
  const lost = lostDays(body.missing_data);
  for (const { title, text } of lost.slice(0, LOST_SHOWN)) lines.push(say(title, text));
  if (lost.length > LOST_SHOWN) lines.push(say(`${lost.length - LOST_SHOWN} more with saved data missing.`, lost.slice(LOST_SHOWN).some((one) => one.signals) ? "Not a quiet time either." : ""));
  if (own && body.order_rules_not_known === undefined) lines.push(say("", RULES_NOT_SENT, "plain"));
  const rules = own ? rulesUnknown(body.order_rules_not_known, body.last_check) : [];
  if (rules.length) lines.push({ ...say(""), rules });
  const payments = paymentsText(body.payment_interval_not_certain);
  if (payments) lines.push(say("", payments, "plain"));
  if (own && body.repairs_waiting === undefined) lines.push(say("", REPAIRS_NOT_SENT, "plain"));
  const repairs = own ? repairsOf(body.repairs_waiting, body.signals) : [];
  if (repairs.length) { const shown = allRepairs ? repairs : repairs.slice(0, REPAIRS_SHOWN); lines.push({ ...say(""), repairs: shown, more: repairs.length - shown.length }); }
  if (body.broken_log_lines > 0) lines.push(say(`${body.broken_log_lines} ${body.broken_log_lines === 1 ? "line" : "lines"} of its log could not be read.`, "Something may be missing here."));
  const running = Number.isFinite(body.feed?.running_since) ? ` Running since ${clock(body.feed.running_since)} ${dayWord(body.feed.running_since, now)}.` : "";
  const live = Number.isFinite(body.feed?.last_message_at) ? `Last message ${seconds(body.feed.last_message_at)}.${running}` : running.trim();
  const quiet = ended && !stillOpen;
  const title = quiet ? "Order flow" : { OK: "live feed: trades and order book OK", BOOK: "live feed: trades OK, order book lost", LOST: "live feed lost", NOT_RUNNING: "not running" }[feed.state];
  const base = { feed: !quiet, state: quiet ? "plain" : feed.state === "OK" ? "ok" : "warn", title, live: quiet ? "" : live, lines, notice: body.notice ?? null };
  if (body.status === "REHEARSAL") {
    return { ...base, lines: [say("Rehearsal.", `Only the numbers are shown, no signal and no result. ${rehearsalLines(body.rehearsal).join(" ")}`, "plain"), ...lines] };
  }
  const outside = items.filter((one) => !one.inHours).length;
  return { ...base, switch: true, hoursText: hours === "mine" ? `Signals from 08:30 to 22:30.${outside ? ` ${outside} more outside your hours.` : ""}` : "Signals at any hour. Those outside 08:30 to 22:30 are marked." };
}
// The words when nothing at all came so far. null: something came.
// `items`: all its signals; `hours`: "mine" or "all".
export function flowEmpty(body, items, hours, now) {
  if (body?.status !== "RUNNING") return null;
  const mine = hours === "mine";
  if (items.some((one) => !mine || one.inHours)) return null;
  const reason = whyNotQuiet(body, now);
  const start = Number.isFinite(dayAt(body.from)) ? `The list runs since ${dayClock(dayAt(body.from))}. ` : "";
  const outside = items.length ? ` ${items.length} outside them.` : "";
  if (reason) return { title: "Nothing is shown here.", text: `${start}This is not the same as nothing happened: ${reason}.${outside && ` ${items.length} outside your hours.`}` };
  // For a part of the time no signal could be formed: nothing is said about price patterns.
  if (list(body.order_rules_not_known).length) return { title: "No signal yet.", text: `${start}${items.length ? `${items.length} outside your hours.` : ""}`.trim() };
  return { title: "No signal yet.", text: `${start}No price pattern ${mine ? "in your hours " : ""}so far.${outside}` };
}
// The amber line in the box, for each coin with a hidden paper trade. Only the missing note counts.
export const flowMarks = (items) => [...new Set(items.filter((one) => COINS.includes(one.coin) && isHidden(one)).map((one) => coinName(one.coin)))].sort()
  .map((coin) => `Your mark is needed for ${coin} in the Paper record. Save it before you look at ${coin} here.`);
// "2 not known yet · 1 price pattern only"
export const apartText = (items) => GROUPS.slice(1).map(([name, { apart }]) => [items.filter((one) => one.group === name).length, apart]).filter(([count]) => count).map(([count, words]) => `${count} ${words}`).join(" · ");

// ---------- one trade ----------
const REASONS = { stop: "stop", target: "target", time: "time was up", time_limit: "time was up" };
const reasonOf = (reason) => REASONS[String(reason ?? "").toLowerCase()] ?? (reason ? String(reason) : "ended");
const tone = (value) => ({ up: "win", down: "loss" }[signed(value).tone]);
// One stop of a signal as a line: { name, stop, target, result, full: its full text, sub, tone, costs, refused }.
function tradeLine(item, trade, name, feed) {
  const { raw } = item;
  if (!trade) return { name, stop: { text: "–" }, target: { text: "–" }, result: "not known", sub: "not sent", costs: "" };
  const about = trade.state === "WAITING" ? "≈" : "";
  const costs = isDecimal(trade.cost_percent) ? `${figure(trade.cost_percent)}%` : "not known";
  const base = { name, stop: price(raw.coin, trade.stop, about), target: price(raw.coin, trade.target, about), costs };
  if (trade.state === "REFUSED_OVER_THE_CAP") return { ...base, refused: "not taken, costs above 10%" };
  if (trade.state === "NOT_TAKEN") return { ...base, refused: `not taken: ${notTakenText(trade.reason)}` };
  if (raw.confirmed === false) return { ...base, result: "–", sub: "not counted" };
  if (trade.state === "WAITING") return { ...base, result: "–", sub: "waiting" };
  if (trade.state === "RESULT_NOT_KNOWN") return { ...base, result: "not known", sub: raw.in_the_check ? "data missing" : "until the check" };
  const grey = raw.group === "COULD_NOT_HAVE_TAKEN";
  const from = isFinal(trade) ? trade.final : trade.about;
  const value = from?.result_1_5x_usdt;
  const live = isFinal(trade) ? "" : "about ";
  const money = isDecimal(value) ? usdtResult(value) : null;
  const shown = { ...base, result: money ? `${live}${money.text}` : "not known", full: money?.title && `${live}${money.title}`, tone: grey ? undefined : isDecimal(value) ? tone(value) : undefined };
  if (trade.state === "OPEN") return { ...shown, sub: lostFor(feed, raw.coin) ? "stands still" : "open" };
  const reason = reasonOf(from?.reason);
  return { ...shown, sub: `${reason}${["stop", "target"].includes(reason) && Number.isFinite(from?.ended_at) ? `, ${clock(from.ended_at)}` : ""}` };
}
// The final result counts only when it is there: a check of an earlier run is taken back.
const isFinal = (one) => one?.is_final === true && Boolean(one.final);
const fromOf = (one) => (isFinal(one) ? one.final : one?.about);
const ASSUMED = "exit cost assumed";
const assumed = (one) => fromOf(one)?.exit_cost_assumed === true;
const isSame = (pair) => pair.some((one) => one?.same_trade === true);
const taken = (one) => one && !["NOT_TAKEN", "REFUSED_OVER_THE_CAP"].includes(one.state);
const endOf = (one) => (isFinal(one) ? one.final : one.about)?.ended_at;
const linesOf = (item, delay, feed) => { const pair = tradesAt(item.raw, delay); return isSame(pair) ? [tradeLine(item, pair[0] ?? pair[1], "Same trade", feed)] : [tradeLine(item, pair[0], "Close stop", feed), tradeLine(item, pair[1], "Wide stop", feed)]; };
function leftText(limit, now) {
  const left = Math.max(0, limit - now);
  return Number.isFinite(left) ? `${Math.floor(left / HOUR)} h ${Math.floor((left % HOUR) / 60_000)} min` : "not known";
}

export const flowAge = (item, now) => (Number.isFinite(item.at) ? ago(new Date(item.at).toISOString(), now) : "time not known");
// Everything whose change moves a card, ends a line or redraws a chart: figures that only follow the price are not in it.
export const flowShape = (body) => JSON.stringify([body?.status, flowItems(body).map(({ key, group, active, result, inHours, raw }) => [key, group, active, result, inHours, raw.confirmed, list(raw.trades).map((one) => [one.state, one.entry, one.stop, one.target, endOf(one)])])]);

// ---------- the card ----------
const say = (text, look = "muted") => ({ text, tone: look });
function lateText(raw) {
  const late = (raw.times?.published - raw.times?.pattern_complete) / 1000;
  if (raw.alert === "not alerted") return "You could not have taken this one. Found only by the morning check.";
  if (raw.alert === "late") return Number.isFinite(late) ? `Published ${Math.round(late)} seconds after the signal.` : "Published later than 30 seconds after the signal.";
  if (raw.alert === "time not known") return "You could not have taken this one. It is not known when it was published.";
  return "You could not have taken this one.";
}
function statusLines(item, pair, feed) {
  const { raw } = item;
  const said = [];
  const open = pair.filter((one) => one?.state === "OPEN");
  const ended = pair.filter((one) => one?.state === "ENDED");
  const names = isSame(pair) ? [""] : ["Close stop", "Wide stop"];
  const priceAt = open.map((one) => one.about?.price_at).find(Number.isFinite);
  if (raw.confirmed === false) return [say("Not confirmed, not counted.", "strong"), say("The check did not find this signal in the saved data.")];
  if (pair.some((one) => one?.state === "WAITING")) said.push(say(`Waiting for the paper entry at ${seconds(pair.find((one) => one?.state === "WAITING").planned_entry_at)}`, "warn"));
  if (open.length && lostFor(feed, raw.coin)) said.push(say(`Live feed lost since ${seconds(feed.since)}.`, "warn"), say(`Last known at ${seconds(priceAt)}.`));
  else if (open.length && ended.length) said.push(say(`About, after costs. ${names[pair.indexOf(open[0])] ?? "Open trade"}: price of ${seconds(priceAt)}.`), say(`The ${pair.indexOf(ended[0]) ? "wide" : "close"}-stop trade has ended, the ${pair.indexOf(open[0]) ? "wide" : "close"} one is still open.`, "strong"));
  else if (open.length) said.push(say(`About, price of ${seconds(priceAt)}, after costs.`));
  else if (ended.length) said.push(...(ended.every((one) => isFinal(one)) ? [say("Final, after costs.")] : [say("After costs."), say("Final after the morning check.", "warn")]));
  const unknown = pair.filter((one) => one?.state === "RESULT_NOT_KNOWN");
  if (unknown.length) {
    const which = isSame(pair) ? "trade" : unknown.length === 2 ? "two trades" : `${pair.indexOf(unknown[0]) ? "wide" : "close"} stop’s trade`;
    said.push(raw.in_the_check ? say(`Data are missing for a time in which the ${which} could have ended. ${unknown.length === 2 && !isSame(pair) ? "They are" : "That trade is"} counted in no sum.`) : say("What happened while the feed was lost is not known until the check.", "warn"));
  }
  const changed = ended.filter((one) => isFinal(one) && isDecimal(one.about?.result_1_5x_usdt) && isDecimal(one.final?.result_1_5x_usdt) && usdtResult(one.about.result_1_5x_usdt).text !== usdtResult(one.final.result_1_5x_usdt).text); // only what is seen to differ
  const before = (key) => `Live before: about ${(isSame(pair) ? [changed[0]] : changed).map((one) => `${usdtResult(one.about.result_1_5x_usdt)[key] ?? usdtResult(one.about.result_1_5x_usdt).text}${isSame(pair) || changed.length === 2 ? "" : ` (${pair.indexOf(one) ? "wide" : "close"} stop)`}`).join(" and ")}`;
  if (changed.length) said.push({ ...say(before("text")), title: before("title") });
  return said;
}
// The direction of the same coin in the other lists: never how one of them does.
export function flowOthers(item, items, complete) {
  const others = items.filter((one) => one.list !== "flow" && one.active && one.coin === item.coin);
  if (!others.length) return complete ? "—" : "not known now";
  return others.map((one) => { const side = String(one.raw.side).toUpperCase(); return `${one.list === "vt" ? "VT-EMA" : one.strategy} ${side}, ${side === upper(item.raw) ? "with" : "against"} this one`; }).join("; ");
}
const MARKS = { "used a replacement 4h candle": "4h candle from the exchange" };
const marksOf = (raw) => [...new Set([...(raw.provisional ? ["provisional"] : []), ...list(raw.marks).filter((one) => typeof one === "string").map((one) => MARKS[one] ?? one), ...(raw.confirmed !== false && tradesAt(raw, HAND).some(assumed) ? [ASSUMED] : [])])];
export function flowCard(item, { items, complete, feed, now, seen = {} }) {
  const { raw } = item;
  const { tag, look } = groupOf(item.group);
  const pair = tradesAt(raw, HAND);
  const main = pair.find(Boolean);
  const none = pair.every((one) => one?.state === "NOT_TAKEN");
  const waiting = pair.some((one) => one?.state === "WAITING");
  const live = pair.filter(taken);
  const done = live.length && live.every((one) => one.state === "ENDED");
  const over = live.map(endOf).filter(Number.isFinite);
  const time = waiting ? ["time limit", "12 hours"] : done || (!item.active && over.length) ? ["ended", over.length ? shortDay(Math.max(...over), now) : "not known"] : ["time left", leftText(main?.limit_at, now)];
  const pills = [[`Order flow: ${FLOW_WORDS[flowState(raw)]}`, flowState(raw)], ...(raw.beside_open_trade ? [[`${raw.beside_open_trade} an open ${coinName(raw.coin)} trade`, "warn"]] : [])];
  return { coin: `${raw.coin} PERP`, side: upper(raw), outside: !item.inHours, tag, look, name: `${item.strategy} · ${FLOW_NAMES[item.strategy] ?? ""}`, why: why(item), age: flowAge(item, now), pills,
    entry: none ? null : price(raw.coin, main?.entry, waiting ? "≈" : ""), time: none ? null : time, lines: none ? [] : linesOf(item, HAND, feed),
    notTaken: none ? `Not taken: ${notTakenText(main.reason)}. No result.` : null,
    status: none ? [] : statusLines(item, pair, feed), marks: marksOf(raw), late: item.group === "COULD_NOT_HAVE_TAKEN" ? lateText(raw) : null,
    foot: none ? "Not taken by the record. No result." : "Followed on paper only. Nothing passed.", others: flowOthers(item, items, complete), seen: seenView(item, seen) };
}
// The "Seen" button: { at } saved, { ask } may be pressed, null: none.
export function seenView(item, { saved, busy, problem } = {}) {
  const at = saved ?? item.raw.times?.seen;
  if (item.group === "COULD_NOT_HAVE_TAKEN") return null;
  if (Number.isFinite(at)) return { at: `Seen ${seconds(at)}` };
  const ask = item.raw.can_be_seen === true;
  return ask || problem ? { ask, busy: Boolean(busy), problem: problem ?? null } : null;
}

// ---------- the page ----------
const line = (text, look = "muted", strong = null) => ({ text, tone: look, strong });
const row = (name, value, look) => ({ name, value: typeof value === "string" ? { text: value } : value, tone: look });
const HOLDS = { yes: "✓", no: "–" };
const ANSWER = { yes: "Yes.", no: "No.", unknown: "Not known yet." };
// All of one trade, scaled: { stopPercent, round trip cost percent of the position, at the stop, at the target }.
function sums(trade) {
  if (!taken(trade) || ![trade.entry, trade.stop, trade.target].every((one) => isDecimal(one) && exact(one) > 0n)) return null;
  const [entry, stop, target] = [exact(trade.entry), exact(trade.stop), exact(trade.target)];
  const away = (one) => { const move = one > entry ? one - entry : entry - one; return ratio(move * 100n, entry); };
  const cost = isDecimal(trade.cost_percent) ? (away(stop) * exact(trade.cost_percent)) / (100n * SCALE) : null; // in % of the position
  const notional = isDecimal(trade.size) ? (exact(trade.size) * entry) / SCALE : null;
  const part = (percent) => (notional === null || cost === null ? null : (notional * percent) / (100n * SCALE));
  const costs = cost === null ? null : part((cost * 3n) / 2n); // at 1.5 times, as the results
  return { stop: away(stop), target: away(target), cost, notional, atStop: costs === null ? null : -(part(away(stop)) + costs), atTarget: costs === null ? null : part(away(target)) - costs };
}
const money = (value) => signed(fixed(value, 2), " USDT").text;
function stopBox(item, trade, title, feed) {
  const { raw } = item;
  const shown = tradeLine(item, trade, title, feed);
  if (!trade || shown.refused) return { title, state: shown.refused ? "not taken" : "not known", rows: [row("Costs compared with the price loss", shown.costs || "not known")], bar: null, result: shown.refused ? { text: `${shown.refused.charAt(0).toUpperCase()}${shown.refused.slice(1)}. No result.` } : null };
  const all = sums(trade);
  const size = all?.notional ? `${figure(trade.size)} ${coinName(raw.coin)}, ${figure(fixed(all.notional, 0))} USDT` : "not known";
  const open = trade.state === "OPEN";
  const lost = open && lostFor(feed, raw.coin);
  const state = raw.confirmed === false ? "not confirmed" : { WAITING: "waiting", OPEN: lost ? "open, stands still" : "open, followed live", ENDED: isFinal(trade) ? "final" : "ended, about", RESULT_NOT_KNOWN: "result not known" }[trade.state] ?? "not known";
  const place = Number(trade.about?.place);
  // Entry on the bar: the stop is 0, the target 1.
  const bar = open && !lost && all && trade.about?.place !== null && Number.isFinite(place) ? { place: Math.min(1, Math.max(0, place)), entry: Number(all.stop) / Number(all.stop + all.target) } : null;
  const from = isFinal(trade) ? trade.final : trade.about;
  const result = raw.confirmed === false ? { text: "Not confirmed: no result is counted." } : { WAITING: { text: "No result before the entry." }, RESULT_NOT_KNOWN: { text: `Result not known${raw.in_the_check ? ": data are missing." : " until the check."}` } }[trade.state]
    ?? { text: `${open ? "Result so far" : `${reasonOf(from?.reason).replace(/^./, (one) => one.toUpperCase())}${Number.isFinite(from?.ended_at) ? `, ${clock(from.ended_at)}` : ""}`}: `, value: `${shown.result}${shown.result === "not known" ? "" : " USDT"}`, title: shown.full, tone: shown.tone };
  return { title, state, bar, result, note: raw.confirmed !== false && assumed(trade) ? ASSUMED : null, rows: [row("Stop", shown.stop, "loss"), row("Target", shown.target, "win"), row("Size", size), row("Result at the stop", all?.atStop ? `about ${money(all.atStop)}` : "not known"), row("Result at the target", all?.atTarget ? `about ${money(all.atTarget)}` : "not known"),
    row("Costs compared with the price loss", shown.costs)] };
}
const typed = (text) => (isDecimal(text) && exact(text) > 0n ? exact(text) : null);
// risk ÷ (stop + cost), never more than the account: no borrowed money.
function sized(all, settings) {
  const [account, risk] = [typed(settings.account), typed(settings.risk)];
  if (!all || all.cost === null || !account || !risk) return null;
  const wanted = (((account * risk) / SCALE) * SCALE) / (all.stop + all.cost);
  const size = wanted > account ? account : wanted;
  const part = (percent) => (size * percent) / (100n * SCALE);
  return { size, capped: wanted > account, loss: part(all.stop + all.cost), win: part(all.target - all.cost), account };
}

export function flowPage(item, { items, complete, body, feed, settings, now, candles, seen = {} }) {
  const { raw, coin } = item;
  const { tag, look } = groupOf(item.group);
  const pair = tradesAt(raw, HAND);
  const [close, wide] = pair;
  const same = isSame(pair);
  const main = close ?? wide;
  const card = flowCard(item, { items, complete, feed, now, seen });
  const state = raw.confirmed === false ? "not confirmed, not counted" : card.notTaken ? "not taken" : pair.some((one) => one?.state === "WAITING") ? "waiting for the paper entry"
    : pair.some((one) => one?.state === "OPEN") ? (lostFor(feed, coin) ? "open, the live feed is lost" : "open, followed live") : pair.filter(taken).every((one) => one.state === "ENDED") ? (pair.filter(taken).every((one) => isFinal(one)) ? "ended, final" : "ended, about") : "result not known";
  const alert = { "published within 30 seconds": " · published within 30 seconds", late: " · published later", "time not known": " · time of publishing not known", changed: " · changed by the check" }[raw.alert] ?? "";
  const [allClose, allWide] = [sums(close ?? wide), sums(wide)];
  const finals = pair.filter((one) => one?.state === "ENDED").every((one) => isFinal(one)) && pair.some((one) => one?.state === "ENDED") && !pair.some((one) => one?.state === "OPEN");
  const priceAt = pair.map((one) => (one?.state === "OPEN" ? one.about?.price_at : null)).find(Number.isFinite);
  const stops = card.notTaken ? [] : same ? [stopBox(item, main, "Same trade for both stops", feed)] : [stopBox(item, close, "Close stop, at least 0.8%", feed), stopBox(item, wide, "Wide stop, at least 1.6%", feed)];
  const waiting = pair.some((one) => one?.state === "WAITING");
  const plan = [{ name: "Paper entry, the same for both stops", value: card.notTaken ? { text: "none" } : card.entry, note: card.notTaken ?? `counted 120 seconds after the signal${waiting ? ", about" : ""}` },
    { name: "Time limit, 12 hours", value: { text: card.time ? (card.time[0] === "time left" ? card.time[1] : waiting ? "12 hours" : `${card.time[0]} ${card.time[1]}`) : "none" }, note: Number.isFinite(main?.limit_at) && !card.notTaken ? dayClock(main.limit_at) : "" }];
  const faster = [2, 30, 60].map((delay) => { const lines = linesOf(item, delay, feed); const one = (at) => { const found = lines[at] ?? lines[0]; return { title: found.full, text: found.refused ?? `${found.result}${found.sub ? `, ${found.sub}` : ""}${raw.confirmed !== false && assumed(tradesAt(raw, delay)[lines[at] ? at : 0]) ? `, ${ASSUMED}` : ""}` }; }; return { cells: [{ text: `${delay} seconds` }, one(0), one(1)] }; });
  const position = sized(allClose, settings);
  const page = raw.page && typeof raw.page === "object" ? raw.page : null;
  const short = raw.side === "sell";
  const entry = main?.entry;
  const okay = isDecimal(entry) && exact(entry) > 0n;
  const costPercent = allClose?.cost ? fixed(allClose.cost, 8) : null;
  // "In the way" is only what stands between the entry and the target; without an entry a level is just nearby.
  const past = (value) => isDecimal(value) && isDecimal(main?.target) && (short ? exact(value) < exact(main.target) : exact(value) > exact(main.target));
  const known = Object.entries(page?.levels?.values ?? {}).map(([name, value]) => (past(value) ? ["Beyond the target", levelSource(name), value, "behind"] : [null, levelSource(name), value]));
  const near = Object.entries(page?.levels?.values ?? {}).filter(([, value]) => isDecimal(value)).sort(([, a], [, b]) => (exact(b) > exact(a) ? 1 : -1))
    .map(([name, value]) => ({ className: "behind", cells: [{ text: "Nearby" }, { text: levelSource(name) }, price(coin, value), ...["–", "–", "–"].map((text) => ({ text }))] }));
  const own = okay && !card.notTaken ? [["Entry", "entry price", entry, "entry"], ["Stop", "the rule’s own stop", main.stop, "stop"], ["Target", `the rule’s target${same ? "" : ", close stop"}`, main.target, "target"], ...(wide && !same && isDecimal(wide.stop) ? [["Wide stop", "the wide stop", wide.stop, "behind"]] : [])] : [];
  const levels = { title: "Levels in this signal", columns: ["Level", "Source", "Price", "R", "Move", "USDT*"],
    words: [line(`Levels as they were at the signal. R and USDT are for the close stop: position ${position ? `${fixed(position.size, 0)} USDT` : "not known"}.`)],
    rows: own.length && isDecimal(main.stop) ? levelRows(coin, short ? "SHORT" : "LONG", entry, main.stop, position?.size ?? null, costPercent, [...own, ...known], true) : near,
    missing: [...(own.length ? [] : [["Entry, stop and target", "there is no paper entry"]]), ...(page?.levels ? unknownLevels(page.levels.not_known ?? {}) : [["The levels in the way", NOT_SENT]])], foot: "* result if price reaches the level, after costs; funding not included." };
  const none = "there is none";
  const volume = weekVolume(item, candles, [["Entry", card.notTaken ? null : entry, none], [same ? "Stop" : "Close stop", main?.stop, none], ...(same ? [] : [["Wide stop", wide?.stop, none]])]);
  const costCheck = (name, trade, own) => { const value = trade?.cost_percent; if (!isDecimal(value)) return { name, state: "?", text: "not known" }; const fits = exact(value) <= exact("10");
    return { name, state: fits ? "✓" : "–", text: own ? `costs are ${figure(value)}% of its price loss. ${fits ? "At most 10% allowed in practice signals" : "Above the 10% that practice signals allow. You approved this exception for this list"}` : `costs are ${figure(value)}%, ${fits ? "at most 10% allowed" : "above the 10% allowed: not taken"}` }; };
  const checks = { title: "Checks of this rule", beside: "no stars", note: "No stars were ever defined for this list. A tick means the point holds. It is no win chance. Hours and event risk are information, not part of the rule.",
    rows: [{ name: "Price pattern", state: "✓", text: `${FLOW_NAMES[item.strategy] ?? item.strategy}, complete` }, ...list(raw.parts).map((one) => ({ name: "Order flow", state: HOLDS[one.state] ?? "?", text: partText(item, one) })),
      costCheck(same ? "Costs" : "Close stop", main, true), ...(same ? [] : [costCheck("Wide stop", wide, false)]),
      typeof raw.in_his_hours === "boolean" ? { name: "Your hours", state: raw.in_his_hours ? "✓" : "–", text: `${raw.in_his_hours ? "inside" : "outside"} 08:30 to 22:30` } : { name: "Your hours", state: "?", text: "not known" }, eventCheck(page?.event_risk ?? null, page ? "not known" : NOT_SENT, "after the signal")] };
  const sizes = card.notTaken ? [] : (same ? [["Same trade", allClose]] : [["Close stop", allClose], ["Wide stop", taken(wide) ? allWide : null]]).flatMap(([name, all]) => { const it = sized(all, settings);
    if (!it) return [row(name, name === "Wide stop" && !taken(wide) ? "not taken" : "not known")];
    const base = typed(entry);
    return [row(name, `${fixed(all.stop, 1)}% away`), row(`Position size (${it.capped ? "capped at your account" : "costs included"})`, `${fixed(it.size, 2)} USDT · ${fixed(ratio(it.size, base), 4)} ${coinName(coin)}`), row("Loss if the stop is hit", `−${fixed(it.loss, 2)} USDT`, "loss"), row("Win if the target is hit", money(it.win), "win"),
      row("Position ÷ account", `${fixed(ratio(it.size, it.account), 2)}× (no leverage needed)`)]; });
  const capped = position?.capped ? ` The ${same ? "" : "close stop’s "}position was capped at your account of ${figure(settings.account)} USDT, so its loss at the stop is smaller than your risk.` : "";
  const t = raw.times ?? {};
  const late = item.group === "COULD_NOT_HAVE_TAKEN";
  const replaced = item.strategy === "OF2" ? candlesFrom(raw.replacement_candles) : null;
  const answer = card.seen?.at ? line(`You pressed it at ${card.seen.at.replace("Seen ", "")}.`, "plain") : card.seen?.ask ? line("Saves the time you saw it. It changes nothing in the record. This list has no Follow, Paper only or Skip.")
    : line(late ? "No “Seen” here. This signal was not shown to you as a new one." : item.group === "WITH_ORDER_FLOW" ? "It can no longer be saved that you saw it." : "No “Seen” here. It is asked only for order-flow signals that were shown live.");
  return { tag, look, heading: `${coin} PERP · ${item.strategy} ${FLOW_NAMES[item.strategy] ?? ""}`, label: "Research paper signal, unvalidated. No order sent.", amber: amberLine({ ...item, raw: {} }, items)?.replace("its chart, last price and result", "its chart and result") ?? null,
    line: `${upper(raw)} (${raw.side === "buy" ? "buy" : "sell"}) · ${state} · signal ${day(item.at)}, ${seconds(item.at)} (Colombo)${alert}${item.inHours ? "" : " · outside your hours"}`,
    notes: [...(late ? [lateText(raw)] : []), ...(item.group === "PRICE_PATTERN_ONLY" ? ["This is not an order-flow signal. Only the price pattern was there. It is kept to see if the order flow adds anything."] : [])],
    happening: `${why(item)} The rule expects a ${raw.side === "buy" ? "rise" : "fall"}.`, parts: list(raw.parts).map((one) => line(partText(item, one), "plain", ANSWER[one.state] ?? ANSWER.unknown)), plan, stops, marks: card.marks,
    // The same words as on the card; a live and a final figure never share a sentence.
    said: [...card.status, ...(finals ? [] : priceAt && !lostFor(feed, coin) ? [say("Every result here is “about”: worked out from the last trade price received, after costs at 1.5 times, exit included.")] : [])],
    costs: "Costs are compared with the price loss at the stop, at normal costs. They differ from signal to signal. A wide stop above 10% is not taken, as in the practice signals. The close stop has no such limit here.",
    byHand: body.by_hand ?? BY_HAND, faster: { columns: ["Entry after", same ? "Same trade" : "Close stop", ...(same ? [] : ["Wide stop"])], rows: faster.map(({ cells }) => ({ cells: same ? cells.slice(0, 2) : cells })), missing: [] },
    levels, volume, answer: { title: "Your answer", lines: [answer] }, seen: card.seen, checks,
    size: { title: "If I take it: size it safely", inputs: card.notTaken ? false : "both", rows: sizes, lines: card.notTaken ? [line("There is no paper entry, so no size is worked out.")] : [line(`Size = risk ÷ (stop + round-trip cost${costPercent ? ` ${fixed(allClose.cost, 2)}%` : ""}). Left out: funding, a price gap through the stop, and a slower entry by hand.${capped} The platform never places orders.`)] },
    times: { title: "Times (Colombo)", rows: [row("Pattern complete", tenths(t.pattern_complete)), row("Decided", Number.isFinite(t.decided) ? tenths(t.decided) : raw.alert === "not alerted" ? "found by the check" : "not known"), row("Published", Number.isFinite(t.published) ? tenths(t.published) : raw.alert === "not alerted" || (item.group === "PRICE_PATTERN_ONLY" && raw.alert !== "time not known") ? "never" : "not known"),
      ...(card.seen?.at ? [row("Your “Seen”", card.seen.at.replace("Seen ", ""))] : []), row("Paper entry", card.notTaken ? "none" : seconds(main?.entered_at ?? main?.planned_entry_at ?? t.planned_entry)),
      row("Time limit", card.notTaken ? "none" : Number.isFinite(main?.limit_at) ? dayClock(main.limit_at) : "not known"), row("Age", flowAge(item, now)), ...(replaced ? [row("4h candles from the exchange", replaced.value)] : [])], lines: replaced?.text ? [line(replaced.text)] : [] },
    others: { said: [card.others === "—" ? `No other list has a signal in ${coinName(coin)} now.` : `${card.others}.`], note: "Only the direction is compared. The lists are never added together." } };
}

// ---------- the chart ----------
const noneTaken = (item) => tradesAt(item.raw, HAND).every((one) => one?.state === "NOT_TAKEN");
export const onChartAllowed = (item) => !noneTaken(item);
const ownCandle = (item) => Math.floor((item.at - 1) / QUARTER) * QUARTER; // the candle in which the pattern was completed
// What is drawn of a signal, on its page and on the Single chart, by drawPaperSignal(). Its words say "entered" or
// "ended", never how a trade goes or went, and there is no point at an exit. Red and green follow the close stop and end
// with its trade (`cut`); the wide stop and its target are thin dotted lines.
function shapeOf(item) {
  const { raw, coin } = item;
  const pair = tradesAt(raw, HAND);
  const same = isSame(pair);
  const [close, wide] = same ? [pair[0] ?? pair[1], null] : pair;
  const none = noneTaken(item);
  const live = pair.filter(taken);
  const waits = live.some((one) => one.state === "WAITING");
  const about = waits ? "≈ " : "";
  const level = (name, value, className, more = {}) => (!none && isDecimal(value) ? { value: Number(value), text: `${name} ${price(coin, value, about).text}`, title: `${about}${value}`, className, ...more } : null);
  const levels = { entry: level("entry", (close ?? wide)?.entry, "entry"), stop: level(same ? "stop" : "close stop", close?.stop, "stop"), turns: null,
    more: [level("wide target", taken(wide) && wide.target, "target", { dotted: true }), level(same ? "target" : "close target", close?.target, "target", { goal: true }), level("wide stop", taken(wide) && wide.stop, "stop", { dotted: true })].filter(Boolean) };
  const main = live[0];
  // The end is known when every trade that was made has one; else, once the signal is closed, its time limit is the latest it can be.
  const ends = live.map((one) => (one.state === "ENDED" ? endOf(one) : NaN));
  const known = ends.length > 0 && ends.every(Number.isFinite);
  const to = item.active ? null : known ? Math.max(...ends) : Number.isFinite(main?.limit_at) ? main.limit_at : null;
  const from = [main?.entered_at, main?.planned_entry_at].find(Number.isFinite) ?? null;
  const name = `${item.strategy} ${upper(raw)}`;
  const limit = Number.isFinite(main?.limit_at) ? main.limit_at : from === null ? null : from + 12 * HOUR;
  const cut = close?.state === "ENDED" && Number.isFinite(endOf(close)) ? endOf(close) : null;
  const shape = { levels, averages: [], quiet: !item.active, dashed: waits, plan: waits, zone: taken(close) && levels.entry && levels.stop ? "pair" : null, limit, cut, exit: null, noExit: true, from, to, badge: null };
  if (levels.entry && from !== null) shape.badge = { short: name, words: [name, waits ? "waiting for entry" : item.active ? "entered" : "ended", item.active ? "open ›" : "details ›"], label: `Open paper signal ${name} ${coin} 15m`,
    tip: [name, levels.entry.text, levels.stop?.text, "paper signal, not an order"].filter(Boolean).join(" · ") };
  return { shape, waits, endKnown: known, stillOpen: live.some((one) => one.state === "OPEN") };
}
// A new signal's candle is not closed yet: the closed ones are drawn up to it, and the note says so.
const notClosed = (item, candles) => candles?.length > 0 && candles.at(-1).at < ownCandle(item);
const MOST = 90;
export function flowChart(item, candles, room) {
  const found = candles?.findIndex((one) => one.at === ownCandle(item)) ?? -1;
  if (found < 0 && !notClosed(item, candles)) return null;
  const own = found < 0 ? candles.length : found;
  const { shape } = shapeOf(item);
  const opens = candles.map((one) => one.at);
  const [from, to, limit, cut] = [shape.from, shape.to, shape.limit, shape.cut].map((at) => placeOf(opens, QUARTER, at ?? NaN));
  const moved = (place) => (place === null ? null : place - first);
  const last = to === null ? candles.length : Math.min(candles.length, Math.max(own + 1, Math.floor(to + 0.5) + 11));
  const first = Math.max(0, last - MOST, Math.min(last - room, own - 5));
  return { candles: candles.slice(first, last), own: own < first ? null : own - first, hidden: false, shape, curves: [], note: null, turn: null, from: moved(from), to: moved(to), limit: moved(limit), cut: moved(cut) };
}
export const flowChartNote = (item, candles, asOf) => [`15-minute candles. ${notClosed(item, candles) ? "The candle of the signal is not in these data yet." : "Yellow frame: the candle of the signal."}${shapeOf(item).shape.levels.entry ? " White line: entry." : ""}${wideLines(item) ? " Dotted lines: the wide stop and its target." : ""} Futures data${asOf ? ` as of ${dayClock(Date.parse(asOf))} (Colombo)` : ""} for display only, not evidence.`];
const wideLines = (item) => shapeOf(item).shape.levels.more.some((one) => one.dotted);
// The words over the Single chart: times only, no result and no last price.
function barWords(item, { shape, waits, endKnown, stillOpen }, now) {
  const name = `${item.strategy}: ${upper(item.raw)}`;
  const since = dayClock(shape.from);
  const head = waits ? `${name}, waiting for the entry at ${since} (Colombo)`
    : item.active ? `${name} since ${since} (Colombo), ${stillOpen ? `open for ${spell(shape.from, now)}` : "not known if it is still open"}`
      : endKnown ? `${name} from ${since} to ${dayClock(shape.to)} (Colombo)` : `${name} since ${since} (Colombo), ended, the time is not known`;
  return { head, frame: `Yellow frame: the 15-minute candle in which the signal came, ${dayClock(item.at)} (Colombo).`, area: wideLines(item) ? "Dotted lines: the wide stop and its target." : null, first: null, turn: null, averages: null, always: false, elsewhere: null };
}
// The same signal on the Single chart. null: no paper trade was made, so there is nothing to draw.
export function flowPlan(item, now = Date.now()) {
  const made = shapeOf(item);
  if (!made.shape.badge) return null;
  return { ...made.shape, paper: true, key: item.key, coin: item.coin, timeframe: "15m", own: ownCandle(item), candle_close_time: new Date(ownCandle(item) + QUARTER).toISOString(), said: barWords(item, made, now), curves: () => [] };
}
