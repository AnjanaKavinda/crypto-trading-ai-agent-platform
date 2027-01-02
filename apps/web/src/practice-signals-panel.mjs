// Practice signals panel (#516 owner-answer:beginner-signals-design): a new
// "Practice signals" tab in the research panel and a "Signals on chart" chart
// menu. Add-only: no existing panel, tab or control changes. Reads
// /api/research/practice-signals (#760); the one write is a decision, sent
// only from an explicit Follow / Paper only / Skip click. Never an order.
import {
  CHOICES, PART_NAMES, PRACTICE_SETUPS, PRACTICE_TIMEFRAMES, ago, chartCoverage, contextCandles, decimal, engineNote, isActive, isS4, labelTone,
  endReason, listQuery, loadPractice, notServed, outcomeText, practiceApi, recordRow, researchContext, savePractice, starsView, statusText,
} from "./practice-signals.mjs";
import {
  ENDED_HOVER, LISTS, OLDER_PRACTICE, SHOWS, STRATEGY_CHOICES, VT_LABEL, allItems, chosenLists, closedEnds, coinsOf, countLine, failedNotice, fits, isFlowChoice, noTradeYet, notTakenLine,
  paperCard, paperNotices, practiceEnd, practiceItem, shownItems, vtCard, vtNotices, withNotes,
} from "./signal-lists.mjs";
import {
  FLOW_EVERY_MS, FLOW_LINE, FLOW_RULE, GROUPS, apartText, flowBox, flowCard, flowChart, flowChartNote, flowEmpty, flowItems, flowMarks, flowMissing, flowPage, flowPlan, flowShape, feedView,
  onChartAllowed, readFlow, saveSeen, whyNotQuiet,
} from "./order-flow-paper.mjs";
import { flowView } from "./order-flow-view.mjs";
import { monthlyTable, rehearsalTables } from "./order-flow-words.mjs";
import { LOSS_WORDS, NOT_SENT, cardCells, cardExtras, chartAllowed, chartNote, chartPlan, chartView, guarded, isGold, lossFigures, noteLink, nothingToDraw, practicePrice, signalPage, strengthOf } from "./signal-pages.mjs";
import { NARROW, cardStrength, pageView } from "./signal-page-view.mjs";
import { LABEL, figure } from "./paper-record-state.mjs";
import { V1, V2, VERSION_TAG, averageUsdt, bothLines, onlyLines, sumsLine, wordsLine } from "./practice-statistics.mjs";
import { paperNotes, readRecord } from "./paper-record.mjs";
import { API_ORIGIN } from "./runtime-config.mjs";
import { countdown, localTime, nextClose, stampView, utcTitle } from "./freshness.mjs";
import { readFutures } from "./futures-data.mjs";
import { futuresCandles } from "./futures-candles.mjs";
import { landOn, takePaperPage } from "./paper-page-link.mjs";
import { LEVELS_FOOTNOTE, LEVELS_WHY, levelSource, signalLevels, sizingWords } from "./signal-levels.mjs";
import { PROFILE_LEGEND, PROFILE_NOTE, PROFILE_RULES, RANGE_MAX_HOURS, RANGE_MIN_HOURS, profileLimits, profileRangeText, profileRows } from "./signal-profile.mjs";
import { conflictNote, groupNote, groupTag, resultsByGroup, signalConflicts, signalGroups } from "./signal-groups.mjs";

const SVG_NS = "http://www.w3.org/2000/svg";
// U2 (owner-answer:desk-live-updates): everything in the panel is read again a
// minute after each 15m close (1h and 4h closes are 15m closes too) and when the
// tab is shown again, while the panel is in use and the page is visible.
const AFTER_CLOSE_MS = 60_000;
const FOCUS_MIN_GAP_MS = 30_000;
const TICK_MS = 15_000;
// The paper record is read again once a minute while the tab is on screen, as its own tab does.
const PAPER_EVERY_MS = 60_000;
const FLOW_AGAIN_MS = 60_000; // while the API does not have the order-flow list
const VT_PATH = "/api/research/vt-ema-paper-record";
async function readVt(fetcher) {
  const response = await fetcher(API_ORIGIN + VT_PATH, { method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const body = await response.json();
  if (body?.authority?.execution_authorized !== false || !Array.isArray(body.coins) || typeof body.status !== "string") throw new Error("Not the VT-EMA record's answer.");
  return body;
}
const CHECKS = Object.freeze([["15m", 15], ["1h", 60], ["4h", 240]]);
// Nearness from the served distance in 1h ATRs (owner, 2026-12-18).
export function nearness(distanceAtr) {
  const value = Number(distanceAtr);
  if (distanceAtr === null || distanceAtr === undefined || distanceAtr === "" || !Number.isFinite(value)) return null;
  const atr = Math.abs(value);
  return atr <= 0.25 ? "Very close" : atr <= 0.5 ? "Close" : atr <= 1 ? "Near" : null;
}
// Closest first by the served distance in ATRs; items without one last, in served order.
export function byNearness(items) {
  const key = (item) => { const v = Math.abs(Number(item.distance_atr_1h)); return item.distance_atr_1h === null || item.distance_atr_1h === undefined || !Number.isFinite(v) ? Infinity : v; };
  return items.map((item, index) => ({ item, index })).sort((a, b) => key(a.item) - key(b.item) || a.index - b.index).map(({ item }) => item);
}

// showOnChart(signal): the chart switches to the signal's coin and timeframe (owner, 2026-12-19).
export function mountPracticeSignals({ document, fetcher = globalThis.fetch.bind(globalThis), storage = globalThis.localStorage, chart = () => null, onChange = () => {}, now = () => Date.now(), liveOn = () => false, showOnChart = null, profileFor = () => null }) {
  const root = document.getElementById("practice-signals");
  const menu = document.getElementById("practice-menu-panel");
  if (!root) return null;
  const api = practiceApi(fetcher);
  let settings = loadPractice(storage);
  const state = { body: null, error: null, records: {}, watching: null, watchingError: null, selected: null, detail: null, detailError: null, busy: false, decisionError: null, reason: "", context: null, recordVersion: V2 };
  // The two paper lists (read only). A paper signal is chosen by its key, apart from `selected`: the chart knows practice signals only.
  const extra = { paper: { read: readRecord, body: null, error: null, at: -Infinity }, vt: { read: readVt, body: null, error: null, at: -Infinity } };
  let pick = null;
  let onChart = null; // the paper signal on the Single chart: its key only, looked up again at every drawing
  let wantedPage = null; // opens the page a card of the Paper record asked for
  let candles = { key: null, state: "off", rows: null, asOf: null }; // of the open paper page
  // The order-flow list (read only, but for "Seen"). It never enters everything(): nothing of it may change another list's card.
  const flow = { body: null, error: null, at: -Infinity, hours: "mine", priceOnly: false, allRepairs: false, faster: false, seen: new Map() };
  // The note is saved with the same code as in the Paper record tab: one place, one note.
  const notes = paperNotes({ fetcher, render: () => render(),
    markedNow: (id) => { const desk = extra.paper.body; return [...(desk?.open_trades ?? []), ...(desk?.today?.signals ?? []), ...(desk?.finished_trades?.trades ?? [])].find((row) => row.signal_id === id && row.mark)?.mark ?? null; },
    readNewly: async () => { await extra.paper.reading; await loadExtra("paper"); return !extra.paper.error; } });
  // The paper record as it may be shown now: worked out again with a new answer, a new note, or an entry time that has come.
  let shown = {};
  const entered = (body) => (body?.today.signals ?? []).filter((row) => Date.parse(row.entry_at) <= now()).length;
  function paperDesk() {
    const body = extra.paper.body;
    const state_ = [notes.saved.size, entered(body)].join();
    if (shown.body !== body || shown.state !== state_) shown = { body, state: state_, desk: guarded(withNotes(body, notes.saved), now()) };
    return shown.desk;
  }
  const sources = () => ({ practice: state.body, paper: paperDesk(), vt: extra.vt.body, now: now() });
  // All lists without a filter: what is hidden, and "Other lists", never depend on a filter.
  const everything = () => allItems({ ...sources(), practice: groupSource() ?? state.body });
  const complete = () => Boolean(state.body && extra.paper.body && extra.vt.body) && !extra.paper.error && !extra.vt.error;

  const flowAll = () => flowItems(flow.body);
  const isFlow = (key) => typeof key === "string" && key.startsWith("flow:");
  const itemOf = (key) => (isFlow(key) ? flowAll() : everything()).find((one) => one.key === key) ?? null;

  const el = (tag, text, className, attrs = {}) => {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    for (const [key, value] of Object.entries(attrs)) if (value !== undefined && value !== null) node.setAttribute(key, value);
    return node;
  };
  const svg = (tag, attrs = {}) => {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
    return node;
  };
  const stars = (value, note) => {
    const view = starsView(value);
    const box = el("span", null, "ps-stars", { title: view ? `${view.text}: quality checks, not a win chance` : note ?? "No stars" });
    if (!view) { box.append(el("span", "no stars", "ps-stars-none")); return box; }
    box.append(el("span", view.on, "ps-stars-on"), el("span", view.off, "ps-stars-off"));
    return box;
  };
  const label = (text) => el("span", text, `ps-label ps-label-${labelTone(text)}`);
  // A served UTC time shown in Colombo time, the exact UTC in its tooltip.
  const when = (iso) => el("span", localTime(iso, now()) ?? "—", null, { title: utcTitle(iso) });
  const save = (next) => { settings = next; savePractice(storage, settings); };
  // #516 signal groups and conflicts (display only), counted from all loaded signals:
  // when the list is filtered (the API filters coin, timeframe, stars, setup), from an
  // unfiltered read, so a filter never hides a real group or conflict.
  let grouped = { body: undefined, groups: new Map(), conflicts: new Map() };
  const groupSource = () => (filtered() ? state.allBody : state.body);
  const grouping = () => {
    const body = groupSource();
    if (grouped.body !== body) grouped = { body, groups: signalGroups(body?.items), conflicts: signalConflicts(body?.items) };
    return grouped;
  };
  const groupNotes = (id) => {
    const { groups, conflicts } = grouping();
    const notes = [];
    const box = (note, tone) => { const n = el("div", null, `ps-group-note ps-group-note-${tone}`, { "data-note": tone }); n.append(el("b", note.title)); for (const line of note.lines) n.append(el("p", line)); return n; };
    if (groups.has(id)) notes.push(box(groupNote(groups.get(id)), "group"));
    if (conflicts.has(id)) notes.push(box(conflictNote(conflicts.get(id)), "conflict"));
    return notes;
  };

  // ---- loading ----
  // A background re-read never redraws under the owner's cursor (a field in the panel
  // is focused): it waits until the focus leaves the panel.
  let pending = false;
  const typing = () => { const active = document.activeElement; return Boolean(active && root.contains(active) && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)); };
  const paint = (background) => { if (background && typing()) { pending = true; return; } render(); };
  root.addEventListener("focusout", () => { setTimeout(() => { if (pending && !typing()) { pending = false; render(); } }, 0); });

  function filtered() { return listQuery(settings.filter) !== listQuery({}); }
  async function loadAll() {
    if (!filtered()) { state.allBody = null; state.allError = null; return; }
    try { state.allBody = await api.list({}); state.allError = null; } catch (error) { state.allBody = null; state.allError = error; }
  }
  async function loadList(background = false) {
    const all = loadAll();
    try {
      state.body = await api.list(settings.filter);
      state.error = null;
      state.listStaleError = null;
    } catch (error) {
      // A failed background re-read keeps the list shown, marked not up to date with the reason.
      if (background && state.body) state.listStaleError = error;
      else { state.error = error; state.body = null; }
    }
    await all;
    paint(background);
    onChange();
  }
  // One paper list, one read at a time. Redrawn only when its answer changed.
  const said = (body) => JSON.stringify(body, (key, value) => (key === "as_of" ? undefined : value));
  function loadExtra(name) {
    const one = extra[name];
    one.reading ??= (async () => {
      const before = [said(one.body), Boolean(one.error)].join();
      try { one.body = await one.read(fetcher); one.error = null; } catch (error) { one.error = error; }
      one.at = now();
      one.reading = null;
      if ([said(one.body), Boolean(one.error)].join() !== before) { paint(true); if (onChart) onChange(); }
      if (name === "paper") wantedPage?.();
    })();
    return one.reading;
  }
  const tabChosen = () => document.getElementById("of-tab-practice")?.getAttribute("aria-selected") === "true";
  const onScreen = () => document.visibilityState === "visible" && tabChosen() && root.getClientRects().length > 0;
  const loadExtras = () => { if (tabChosen()) { void loadExtra("paper"); void loadExtra("vt"); void loadFlow(); } };
  // Every 5 seconds while the panel is on screen. A failed read keeps the last answer: it grows old, and the feed then counts as lost.
  function loadFlow() {
    flow.reading ??= (async () => {
      const before = [flowShape(flow.body), flowMissing(flow.error), Boolean(flow.error)].join();
      try { flow.body = await readFlow(fetcher); flow.error = null; } catch (error) { flow.error = error; if (flowMissing(error)) flow.body = null; }
      flow.at = now();
      flow.reading = null;
      if ([flowShape(flow.body), flowMissing(flow.error), Boolean(flow.error)].join() !== before) { paint(true); if (isFlow(onChart)) onChange(); } else updateFlow();
    })();
    return flow.reading;
  }
  // The parts that follow the order-flow answer, each drawn again in its place: nothing else on the screen moves.
  const makers = new Map();
  function live(name, make) {
    const fresh = () => { const node = make(); node.setAttribute("data-flow", name); return node; };
    makers.set(name, fresh);
    return fresh();
  }
  function updateFlow() {
    let keep = null;
    for (const [name, make] of makers) {
      const old = [...root.querySelectorAll("[data-flow]")].find((node) => node.dataset.flow === name);
      if (!old || (typing() && old.contains(document.activeElement))) continue;
      const node = make();
      if (node.outerHTML === old.outerHTML) continue;
      keep ??= focusKeeper();
      const scrolled = [...old.querySelectorAll(".ps-table-scroll")].map((one) => one.scrollLeft);
      old.replaceWith(node);
      [...node.querySelectorAll(".ps-table-scroll")].forEach((one, at) => { one.scrollLeft = scrolled[at] ?? 0; });
    }
    keep?.();
  }
  async function pressSeen(id) {
    const mine = flow.seen.get(id);
    if (mine?.busy || mine?.saved) return;
    flow.seen.set(id, { busy: true });
    updateFlow();
    const { seen_at: saved, problem } = await saveSeen(fetcher, id);
    flow.seen.set(id, { saved, problem });
    updateFlow();
  }
  async function loadSide(background = false) {
    // Each version's record has its own place, so a slow answer of one never stands as the other's.
    void loadRecord(V2, background);
    void loadRecord(V1, background);
    const [watching] = await Promise.allSettled([api.watching()]);
    // A failed background re-read keeps what is shown, marked not up to date with the reason.
    const keep = (result, shown) => background && result.status === "rejected" && shown;
    if (keep(watching, state.watching)) state.watchingStaleError = watching.reason;
    else { state.watching = watching.status === "fulfilled" ? watching.value : null; state.watchingError = watching.status === "rejected" ? watching.reason : null; state.watchingStaleError = null; }
    paint(background);
  }
  async function loadDetail(background = false) {
    const id = state.selected;
    if (!id) return;
    try {
      const body = await api.detail(id, settings.account, settings.risk);
      if (state.selected !== id) return;
      state.detail = body.signal;
      state.detailError = null;
      if (!background && isS4(body.signal)) void loadCandles();
      // A background re-read keeps the mini chart's extra candles (same signal).
      if (!background) state.context = null;
      // More candles around the signal for its mini chart: Binance public
      // candles, only while the live view is on (display only, not evidence).
      if (!background && liveOn() && !isS4(body.signal)) void loadContext(body.signal, id);
      if (!background && !isS4(body.signal)) void loadResearchContext(body.signal, id);
    } catch (error) {
      if (state.selected !== id) return;
      // A failed background re-read keeps what is shown (stale, said in the stamp), never blanks it.
      if (background && state.detail) { state.detailStaleError = error; paint(background); return; }
      state.detail = null;
      state.detailError = error;
    }
    state.detailStaleError = null;
    paint(background);
  }
  // Item 3: candles around the signal from the Futures research data (no live view needed).
  async function loadResearchContext(signal, id) {
    const context = await researchContext(readFutures, fetcher, signal);
    if (state.selected !== id || !context) return;
    state.researchContext = context;
    drawCharts();
  }
  function drawCharts() {
    for (const holder of root.querySelectorAll(".ps-minichart-holder")) { if (holder.signal) drawMini(holder); else holder.draw?.(); }
  }
  async function loadContext(signal, id) {
    const candles = await contextCandles(fetcher, signal, now());
    if (state.selected !== id || !candles) return;
    state.context = candles;
    render();
  }
  let lastRead = null;
  const refresh = async (background = false) => { lastRead = now(); loadExtras(); void loadCandles(true); await loadList(background); void loadSide(background); if (state.selected) void loadDetail(background); };

  // Owner, 2026-12-19: back to the watching list (button, the selected card again, or Esc).
  // The page keeps its scroll position.
  function deselect() {
    if (!state.selected && !pick) return;
    const y = globalThis.scrollY ?? 0;
    state.selected = null;
    pick = null;
    state.detail = null;
    state.detailError = null;
    state.decisionError = null;
    state.researchContext = null;
    state.context = null;
    render();
    onChange();
    if (globalThis.scrollY !== y) globalThis.scrollTo?.(globalThis.scrollX ?? 0, y);
  }
  // "Show on chart": boxes on, then the app moves the chart to the signal.
  function show(signal) {
    if (!showOnChart || !signal) return;
    onChart = null;
    if (!settings.boxes) { save({ ...settings, boxes: true }); renderMenu(); start(); }
    showOnChart(signal);
  }
  // A paper signal on the Single chart; while its trade waits for the note there is nothing to press.
  function planOf(key) {
    const item = key ? itemOf(key) : null;
    return !item ? null : item.list === "flow" ? flowPlan(item, now()) : chartPlan(item, everything(), now());
  }
  function showPaper(key) {
    const plan = showOnChart ? planOf(key) : null;
    if (!plan) return;
    onChart = key;
    showOnChart(plan);
  }
  function paperButton(item, items, className) {
    const open = chartAllowed(item, items);
    const button = el("button", open ? "Show on chart ›" : "Show on chart: after your note", className, { type: "button", "data-show-chart": item.key, "data-focus": `${className}|${item.key}`, ...(open ? { title: `Switch the chart to ${item.coin} PERP ${item.timeframe} (Futures, Single) with this signal in view` } : {}) });
    button.disabled = !open || !showOnChart || nothingToDraw(item);
    button.addEventListener("click", (event) => { event.stopPropagation(); showPaper(item.key); });
    return button;
  }
  const showButton = (signal, className) => {
    const button = el("button", "Show on chart ›", className, { type: "button", "data-show-chart": signal.signal_id, title: `Switch the chart to ${signal.coin} PERP ${signal.timeframe} (Futures, Single) with this signal's box in view` });
    button.addEventListener("click", (event) => { event.stopPropagation(); show(signal); });
    return button;
  };

  function openPaper(key) {
    deselect();
    pick = key;
    render();
    void loadCandles();
  }
  // The page of the trade whose note comes first, at its first question. It answers nothing.
  function toMark(key) {
    openPaper(key);
    const narrow = root.clientWidth < NARROW;
    landOn(document, () => root.querySelector(narrow ? '[data-part="answer"]' : ".ps-detail"));
    root.querySelector('[data-focus^="answer|seen"]')?.focus({ preventScroll: true });
  }
  function markLink(item, items) {
    const link = item.list === "paper" ? noteLink(item, items, sources().paper.marks.status === "ON") : null;
    if (!link) return [];
    const button = el("button", link.first, "ps-mark-first", { type: "button", "data-mark-first": item.key, "data-focus": `mark-first|${item.key}` });
    button.addEventListener("click", (event) => { event.stopPropagation(); toMark(link.key); });
    return [button];
  }
  // The candles of the open paper page, from the Futures data the chart uses. A page that may show none reads none.
  function openItem() {
    if (pick) return itemOf(pick);
    return state.detail && isS4(state.detail) ? practiceItem(state.detail) : null;
  }
  async function loadCandles(background = false) {
    const item = openItem();
    if (!item || (item.list !== "flow" && signalPage(item, pageContext(everything())).locked)) return;
    const key = `${item.coin}|${item.timeframe}`;
    if (!background || candles.key !== key) { candles = { key, state: "loading", rows: null, asOf: null }; drawCharts(); }
    const { rows, asOf } = await futuresCandles.read(fetcher, item.coin, item.timeframe, now());
    if (candles.key !== key) return;
    if (!rows && candles.rows) return; // a failed re-read keeps the candles shown
    candles = { key, state: rows ? "ready" : "off", rows, asOf };
    paint(background);
  }
  function pageContext(items) {
    const item = openItem();
    const rows = item && candles.key === `${item.coin}|${item.timeframe}` ? candles.rows : null;
    return { items, complete: complete(), desk: sources().paper, vt: extra.vt.body, settings, now: now(), candles: rows };
  }
  function toRecord() {
    document.getElementById("tab-paper-record")?.click();
  }

  function open(id) {
    pick = null;
    state.selected = id;
    state.detail = null;
    state.researchContext = null;
    state.detailError = null;
    state.decisionError = null;
    state.reason = "";
    render();
    onChange();
    void loadDetail();
  }

  async function decide(choice) {
    const id = state.selected;
    if (!id || state.busy) return;
    state.busy = true;
    state.decisionError = null;
    render();
    try {
      await api.decide(id, choice, state.reason.trim());
      state.reason = "";
      await loadDetail();
      await loadList();
    } catch (error) {
      state.decisionError = error;
    } finally {
      state.busy = false;
      render();
    }
  }

  // ---- rendering ----
  function filters() {
    const bar = el("div", null, "ps-filters", { role: "group", "aria-label": "Signal filters" });
    const select = (name, labelText, options, value, apply) => {
      const box = el("label", null, "ps-filter");
      box.append(el("span", labelText, "visually-hidden"));
      const control = el("select", null, null, { "data-filter": name, "aria-label": labelText });
      for (const [optionValue, text] of options) {
        const option = el("option", text, null, { value: optionValue });
        option.selected = String(value) === optionValue;
        control.append(option);
      }
      control.addEventListener("change", () => { save({ ...settings, filter: apply(control.value) }); void loadList(); });
      box.append(control);
      return box;
    };
    const coins = coinsOf(sources());
    if (settings.filter.coin && !coins.includes(settings.filter.coin)) coins.push(settings.filter.coin);
    bar.append(strategySelect());
    bar.append(
      select("coin", "Coin", [["", "All coins"], ...coins.map((coin) => [coin, coin])], settings.filter.coin, (v) => ({ ...settings.filter, coin: v })),
      select("timeframe", "Timeframe", [["", "All timeframes"], ...PRACTICE_TIMEFRAMES.map((tf) => [tf, tf])], settings.filter.timeframe, (v) => ({ ...settings.filter, timeframe: v })),
      select("stars", "Minimum stars", [["0", "Any ★"], ...[1, 2, 3, 4, 5].map((n) => [String(n), `Min ★${n}`])], settings.filter.minStars, (v) => ({ ...settings.filter, minStars: Number(v) })),
    );
    if (settings.filter.minStars) bar.append(el("p", "Stars count for practice signals only. Paper signals have none and stay in the list.", "ps-muted ps-star-note", { "data-control": "practice-star-note" }));
    const show = el("div", null, "segmented ps-show", { role: "group", "aria-label": "Show" });
    for (const [value, text] of SHOWS) {
      const button = el("button", text, null, { type: "button", "data-show": value, "aria-pressed": String(settings.filter.show === value), title: value === "CLOSED" ? ENDED_HOVER : null });
      button.addEventListener("click", () => { save({ ...settings, filter: { ...settings.filter, show: value } }); render(); });
      show.append(button);
    }
    bar.append(show);
    return bar;
  }

  function strategySelect() {
    const box = el("label", null, "ps-filter");
    const control = el("select", null, null, { "data-filter": "list", "aria-label": "List and strategy" });
    const add = (host, [value, text]) => { const option = el("option", text, null, { value }); option.selected = settings.filter.list === value; host.append(option); };
    add(control, ["", "All lists and strategies"]);
    for (const [title, ...choices] of STRATEGY_CHOICES) {
      const group = el("optgroup", null, null, { label: title });
      for (const choice of choices) add(group, choice);
      control.append(group);
    }
    control.addEventListener("change", () => { save({ ...settings, filter: { ...settings.filter, list: control.value } }); render(); });
    box.append(el("span", "List and strategy", "visually-hidden"), control);
    return box;
  }

  // #516 owner-answer:targets-followups-and-runners-study: the honest line (v1's figure from the
  // targets study's sealed window) and the v2 card line, shown only when the API marks a signal v2.
  const HONEST_LINE = "In past data (2025–2026, 3,631 entered trades), these signals lost about 0.07R a trade after costs.";
  const TARGETS_STUDY = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7977530954";
  const V2_LINE = "Experimental: lost money on average in past data. Target rule chosen for comfort. Not shown to earn more than v1.";
  function honestLine() {
    const line = el("p", null, "ps-muted ps-honest", { "data-control": "practice-honest-line" });
    line.append(el("b", "Practice signals only:", "ps-name-practice"), ` ${HONEST_LINE} `, el("a", "The targets study result", null, { href: TARGETS_STUDY, target: "_blank", rel: "noopener noreferrer" }));
    return line;
  }
  // What is known about the two paper lists, in their own words.
  function paperLines() {
    const paper = el("p", null, "ps-muted ps-honest", { "data-control": "paper-label-line" });
    const link = el("a", "Open the Paper record", null, { href: "#paper-record", "data-focus": "paper-link" });
    link.addEventListener("click", (event) => { event.preventDefault(); toRecord(); });
    paper.append(el("b", "Paper record:", "ps-name-paper"), ` ${extra.paper.body?.label ?? LABEL}. `, link);
    const vt = el("p", null, "ps-muted ps-honest", { "data-control": "vt-label-line" });
    vt.append(el("b", "VT-EMA paper record:", "ps-name-vt"), ` ${extra.vt.body?.label ?? VT_LABEL}.`);
    const third = el("p", null, "ps-muted ps-honest", { "data-control": "flow-label-line" });
    third.append(el("b", "Order flow:", "ps-name-flow"), ` ${FLOW_LINE}`);
    return [paper, vt, third];
  }
  const v2Line = (item) => (item?.rules_version === "practice-signals-v2" ? el("span", V2_LINE, "ps-muted ps-v2-line", { "data-control": "practice-v2-line" }) : null);
  // #516 v2 desk: the API's break-even sentence under the comfort line, and a small version tag on each card.
  const breakEvenLine = (item) => (item?.rules_version === "practice-signals-v2" && typeof item.break_even_note === "string" && item.break_even_note
    ? el("span", item.break_even_note, "ps-muted ps-v2-line ps-break-even", { "data-control": "practice-break-even-line" }) : null);
  const versionTag = (item) => (VERSION_TAG[item?.rules_version] ? el("span", VERSION_TAG[item.rules_version], "ps-version-tag", { "data-control": "practice-version-tag", title: `Rules version: ${item.rules_version}` }) : null);
  // #516 v2 desk: which version's track record is shown (default v2; not remembered).
  const RECORD_VERSIONS = [[V2, "v2 (experimental, since 23 Dec)"], [V1, "v1 (original targets)"]];
  // state.records[version]: { record, error, stale, at }. Both versions are read, once each: the table names what it leaves out.
  const recordReads = new Map(); // one read at a time for each version
  function loadRecord(version, background = false) {
    if (!recordReads.has(version)) recordReads.set(version, readRecordOf(version, background).finally(() => recordReads.delete(version)));
    return recordReads.get(version);
  }
  async function readRecordOf(version, background) {
    let next;
    try { next = { record: await api.trackRecord(version), at: now() }; } catch (error) {
      const held = state.records[version];
      next = background && held?.record ? { ...held, stale: error } : { record: null, error, at: now() };
    }
    state.records[version] = next;
    paint(true);
  }
  function recordSwitch() {
    const row = el("div", null, "ps-record-switch", { role: "group", "aria-label": "Track record: rules version" });
    for (const [version, text] of RECORD_VERSIONS) {
      const button = el("button", text, null, { type: "button", "data-control": `practice-record-${VERSION_TAG[version]}`, "aria-pressed": String(state.recordVersion === version) });
      button.addEventListener("click", () => {
        if (state.recordVersion === version) return;
        state.recordVersion = version;
        const missing = !state.records[version]?.record;
        if (missing) delete state.records[version]; // asked again
        render();
        if (missing) void loadRecord(version);
      });
      row.append(button);
    }
    return row;
  }

  // #516 why a signal ended: " · target hit ✓" after the R result; a cancel in plain words (the code in the tooltip).
  function reasonView(ended) {
    return el("span", ` · ${ended.text}`, `ps-end-reason${ended.tone ? ` ps-end-${ended.tone}` : ""}`, { "data-control": "practice-end-reason", "data-reason": ended.code, title: `Reason code: ${ended.code}` });
  }
  function endedText(item) {
    const ended = isActive(item) ? null : endReason(item);
    if (!ended) return null;
    const end = practiceEnd(practiceItem(item));
    const box = el("span", null, "ps-muted");
    box.append(end.tone ? el("b", end.result, `ps-result-${end.tone}`) : end.result, reasonView(ended), end.more);
    return box;
  }

  const tag = (name) => el("span", LISTS[name].tag, `ps-list-tag ps-name-${name}`);
  function setupLine(name, text) {
    const line = el("span", null, "ps-card-setup");
    line.append(tag(name), el("span", text));
    return line;
  }
  const TONES = { win: "ps-result-win", loss: "ps-result-loss", warn: "ps-warn", muted: "ps-muted" };
  const part = ({ text, tone }) => el(["win", "loss", "strong"].includes(tone) ? "b" : "span", text, TONES[tone] ?? null);

  function groupLine(id) {
    const { groups, conflicts } = grouping();
    const text = groupTag(id, groups, conflicts);
    return el("span", `Group / conflict: ${text}`, `ps-card-group${text === "—" ? " ps-muted" : ""}`, { "data-group": text });
  }

  // A paper signal, and gold (S4): its list, its rule and what may be shown of it. Points, but no stars and no decision.
  function listCard(item, items, whole) {
    const gold = isGold(item);
    const chosen = item.key === (gold ? state.selected : pick);
    const view = gold ? { status: [], needed: false, note: null } : item.list === "vt" ? vtCard(item, extra.vt.body) : paperCard(item, sources().paper, items);
    const more = cardExtras(item, items, whole);
    const box = el("button", null, `ps-card${chosen ? " is-selected" : ""}${item.active ? "" : " is-closed"}`, { type: "button", "data-signal-id": item.key, "aria-pressed": String(chosen) });
    const side = String(item.raw.side).toLowerCase();
    const head = el("span", null, "ps-card-head");
    head.append(el("b", `${item.coin} PERP`), el("span", item.timeframe, "ps-muted"), el("span", side.toUpperCase(), `ps-side ps-side-${side}`));
    if (gold) head.append(el("span", null, "ps-grow"), el("span", "not scored", "ps-stars-none", { title: item.raw.stars_note ?? "No stars" }));
    else { const points = cardStrength(el, strengthOf(item, items)); if (points) head.append(el("span", null, "ps-grow"), points); }
    const names = STRATEGY_CHOICES.flatMap(([, ...choices]) => choices);
    box.append(head, setupLine(item.list, names.find(([value]) => value === item.strategy)?.[1] ?? item.strategy));
    const grid = el("span", null, "ps-card-grid");
    for (const [name, { text, title }, tone] of cardCells(item, items)) { const cell = el("span", null, "ps-cell"); cell.append(el("span", name, "ps-muted"), el("b", text, tone, title && title !== text ? { title } : {})); grid.append(cell); }
    box.append(grid, ...(more.information ? [el("span", more.information, "ps-muted ps-card-line")] : []), el("span", more.cost, "ps-muted ps-card-cost"));
    const foot = el("span", null, "ps-card-foot");
    foot.append(gold ? label(item.raw.label) : el("span", more.label, "ps-label ps-label-paper"), ...(gold ? [endedText(item.raw) ?? el("span", statusText(item.raw.status), "ps-muted")] : view.status.map(part)),
      el("span", null, "ps-grow"), el("span", ago(gold ? item.raw.created_at : item.raw.signal_at ?? item.raw.entry_date, now()), "ps-muted"));
    box.append(foot);
    if (more.line) box.append(el("span", more.line, "ps-muted ps-card-line"));
    if (view.needed) box.append(el("span", "Your mark is needed", "ps-warn"));
    if (view.note) box.append(el("span", view.note, "ps-warn"));
    if (gold && item.raw.decision) box.append(el("span", `My decision: ${choiceText(item.raw.decision.choice)}`, "ps-card-decision"));
    if (gold) box.append(groupLine(item.key));
    else box.append(el("span", more.others, `ps-card-group${more.others.endsWith("—") ? " ps-muted" : ""}`, { "data-control": "other-lists" }));
    box.addEventListener("click", () => (chosen ? deselect() : gold ? open(item.key) : openPaper(item.key)));
    return box;
  }

  function card(item) {
    const selected = item.signal_id === state.selected;
    const box = el("button", null, `ps-card${selected ? " is-selected" : ""}${isActive(item) ? "" : " is-closed"}`, { type: "button", "data-signal-id": item.signal_id, "aria-pressed": String(selected) });
    const head = el("span", null, "ps-card-head");
    head.append(el("b", `${item.coin} PERP`), ...[versionTag(item)].filter(Boolean), el("span", item.timeframe, "ps-muted"), el("span", item.side, `ps-side ps-side-${String(item.side).toLowerCase()}`), el("span", null, "ps-grow"), stars(item.stars, item.stars_note));
    const plan = item.plan ?? {};
    const costs = item.costs ?? {};
    const grid = el("span", null, "ps-card-grid");
    const cell = (name, value, tone) => { const short = practicePrice(item.coin, value); const c = el("span", null, "ps-cell"); c.append(el("span", name, "ps-muted"), el("b", short ?? "—", tone, short === value ? {} : { title: value })); return c; };
    grid.append(
      cell("entry", plan.entry), cell("stop", plan.stop, "ps-stop"), cell("target", plan.target ?? plan.target_text, "ps-target"),
      cell("R:R · cost", `${plan.reward_to_risk ?? "—"} · ${decimal(costs.share_of_risk_percent) ? `${costs.share_of_risk_percent}%` : `${costs.round_trip_percent ?? "—"}% rt`}`),
    );
    const foot = el("span", null, "ps-card-foot");
    foot.append(label(item.label), endedText(item) ?? el("span", isActive(item) ? statusText(item.status) : outcomeText(item) ?? statusText(item.status), "ps-muted"), el("span", null, "ps-grow"), el("span", ago(item.created_at, now()), "ps-muted"));
    box.append(head, setupLine("practice", `${item.setup} · ${item.setup_name}`), grid, foot);
    { const line = v2Line(item); if (line) box.append(line); }
    { const line = breakEvenLine(item); if (line) box.append(line); }
    if (item.decision) box.append(el("span", `My decision: ${choiceText(item.decision.choice)}`, "ps-card-decision"));
    box.append(groupLine(item.signal_id));
    box.addEventListener("click", () => (item.signal_id === state.selected ? deselect() : open(item.signal_id)));
    return box;
  }

  function watchingBox() {
    const box = el("div", null, "ps-watching");
    const items = state.watching?.items ?? [];
    box.append(el("b", `Watching, no signal yet (${items.length})`));
    if (state.watchingError) { box.append(el("p", `Not available: ${state.watchingError.message}`, "ps-muted")); return box; }
    if (!state.watching) { box.append(el("p", "Reading…", "ps-muted")); return box; }
    // No signal selected: the list is shown as a table in the centre, so here it is only its count.
    if (!state.selected && !pick) {
      box.dataset.collapsed = "true";
      box.append(el("p", "Shown as a table in the centre while no signal is selected.", "ps-muted"));
      return box;
    }
    if (state.watching.stale) box.append(el("p", "Not up to date: the last look is older than two 15m closes.", "ps-warn"));
    const list = el("ul");
    for (const item of items) list.append(el("li", `${item.coin} · price ${item.distance_percent}% ${item.price_is === "AT" ? "at" : item.price_is === "ABOVE" ? "above" : "below"} ${item.level_text} (${item.level_price})${item.could_set_up ? ` — could set up a ${item.could_set_up}` : ""}`));
    if (!items.length) list.append(el("li", "No level near the price right now.", "ps-muted"));
    box.append(list, el("p", `${state.watching.label} ${state.watching.note}`, "ps-muted"));
    return box;
  }

  // The watching list as a readable table (owner, 2026-12-18): centre column, no signal selected.
  // Display only: levels near the price, not signals, not stored.
  function watchingTable() {
    const box = el("section", null, "ps-watching-table", { "aria-label": "Watching, no signal yet" });
    const items = state.watching?.items ?? [];
    const head = el("div", null, "ps-head");
    head.append(el("h3", `Watching, no signal yet (${items.length})`, "ps-title"));
    box.append(head);
    if (state.watchingError) { box.append(el("p", `Not available: ${state.watchingError.message}`, "ps-muted")); return box; }
    if (!state.watching) { box.append(el("p", "Reading…", "ps-muted")); return box; }
    // U2: what this table is, in one line (owner, 2026-12-18).
    box.append(el("p", "Levels the price is near right now, closest first. Not signals: a signal appears only if a setup's rules pass at a candle close, costs included.", "ps-explainer"));
    if (state.watching.stale) box.append(el("p", "Not up to date: the last look is older than two 15m closes.", "ps-warn"));
    if (state.watchingStaleError) box.append(el("p", `Not up to date: the last re-read failed (${state.watchingStaleError.message}); showing the earlier read.`, "ps-warn", { "data-state": "stale" }));
    if (items.length) {
      const table = el("table", null, "ps-table");
      const header = el("tr");
      for (const name of ["Coin", "Level", "Level price", "Price now", "Distance", "Nearness", "Could set up", "Updated"]) header.append(el("th", name, null, { scope: "col", ...(name === "Nearness" ? { title: "Distance in 1h ATRs: Very close ≤ 0.25, Close ≤ 0.5, Near ≤ 1.0" } : {}) }));
      const thead = el("thead");
      thead.append(header);
      const tbody = el("tbody");
      for (const item of byNearness(items)) {
        const where = item.price_is === "AT" ? "at the level" : item.price_is === "ABOVE" ? "above" : "below";
        const side = item.could_set_up ? el("span", item.could_set_up, `ps-side ps-side-${String(item.could_set_up).toLowerCase()}`) : el("span", "—", "ps-muted");
        const row = el("tr", null, null, { "data-coin": item.coin });
        const nearCell = (entry) => { const near = nearness(entry.distance_atr_1h); const td = el("td", near ?? "—", near ? `ps-near ps-near-${near.toLowerCase().replace(" ", "-")}` : "ps-muted", { title: entry.distance_atr_1h === undefined || entry.distance_atr_1h === null ? "distance in ATRs not served" : `${entry.distance_atr_1h} × 1h ATR` }); return td; };
        const cell = (content, className) => { const td = el("td", typeof content === "string" ? content : null, className); if (typeof content !== "string") td.append(content); return td; };
        row.append(cell(item.coin), cell(item.level_text ?? item.level_name ?? "—"), cell(item.level_price ?? "—", "ps-num"), cell(item.price ?? "—", "ps-num"),
          cell(`${item.distance_percent ?? "—"}% ${where}`, "ps-num"), nearCell(item), cell(side), cell(when(state.watching.as_of), "ps-muted"));
        tbody.append(row);
      }
      table.append(thead, tbody);
      const scroll = el("div", null, "ps-table-scroll");
      scroll.append(table);
      box.append(scroll);
    } else {
      box.append(el("p", "No level near the price right now.", "ps-muted"));
    }
    const missing = Object.entries(state.watching.unavailable ?? {});
    if (missing.length) box.append(el("p", `Not read: ${missing.map(([coin, reason]) => `${coin} (${typeof reason === "string" ? reason.slice(0, 80) : "no reason given"})`).join(", ")}.`, "ps-muted"));
    box.append(el("p", `${state.watching.label} ${state.watching.note}`, "ps-muted"));
    return box;
  }

  function listColumn() {
    const column = el("section", null, "ps-col ps-list", { "aria-label": "Signals list" });
    const head = el("div", null, "ps-head");
    const updatedAt = state.body?.engine?.updated_at;
    const have = sources();
    const coins = coinsOf(have).length;
    const read = Object.keys(LISTS).filter((name) => have[name]).length;
    const meta = el("span", flow.body && read ? `${read + 1} of 4 lists`.replace("4 of 4", "4") + ` · ${coins} coins` : read ? `${read} of 3 lists`.replace("3 of 3", "3") + ` · ${coins} coins` : "", "ps-muted");
    if (updatedAt) meta.append(" · updated ", when(updatedAt), " (Colombo)");
    head.append(el("h3", "Signals", "ps-title"), meta);
    column.append(head, nextChecks());
    if (state.listStaleError) column.append(el("p", `Practice signals: not up to date. The last re-read failed (${state.listStaleError.message}); showing the earlier read.`, "ps-warn", { "data-state": "stale" }));
    if (state.error) {
      const text = notServed(state.error)
        ? "Practice signals are not served by the running API yet: it was started before #760. They appear after the API is rebuilt (owner action)."
        : `Practice signals could not be read: ${state.error.message}`;
      column.append(el("p", text, "ps-state", { "data-state": notServed(state.error) ? "not-served" : "error" }));
    } else if (!state.body) column.append(el("p", "Reading practice signals…", "ps-state", { "data-state": "loading" }));
    if (state.body) practiceState(column);
    column.append(filters(), ...listArea(), watchingBox(), el("p", state.body?.notice ?? "", "ps-notice"));
    return column;
  }

  function practiceState(column) {
    const engine = engineNote(state.body);
    if (engine) column.append(el("p", engine, "ps-state ps-warn", { "data-state": "engine-off" }));
    if (state.body.s4_status === "UNAVAILABLE") column.append(el("p", "S4 (gold EMA cross) could not be read; it is left out, nothing is guessed.", "ps-muted"));
    const coverage = chartCoverage(state.body, chart());
    if (!coverage.evaluated && coverage.text) column.append(el("p", `This chart: ${coverage.text}`, "ps-muted", { "data-state": "coin-not-evaluated" }));
  }

  const noteBox = (view, ...more) => {
    const box = el("div", null, `ps-list-note ps-list-note-${view.tone}`, { "data-list": view.list });
    box.append(el("b", view.title), ...(view.text ? [el("span", view.text)] : []), ...more);
    return box;
  };
  // The count line, what each list says about itself, and the cards.
  const oneSide = (show) => el("p", `You see only the ${show === "WIN" ? "wins" : "losses"}. This does not show how a list is doing.`, "ps-warn", { "data-control": "practice-one-side" });
  // The order-flow signals that fit the buttons and the hours switch, newest first.
  const flowShown = () => shownItems(flowAll(), settings.filter).filter((item) => flow.hours === "all" || item.inHours);
  const flowContext = () => ({ items: everything(), complete: complete(), feed: feedView(flow.body, now()), now: now() });
  function flowCardNode(item) {
    return live(`card|${item.key}`, () => {
      const at = itemOf(item.key) ?? item;
      return flows.card(at, flowCard(at, { ...flowContext(), seen: flow.seen.get(at.raw.id) }), { chosen: pick === at.key, open: () => (pick === at.key ? deselect() : openPaper(at.key)), chart: onChartAllowed(at) ? paperButton(at, [], "ps-show-chart") : null, seen: () => { void pressSeen(at.raw.id); } });
    });
  }
  const flowBoxNode = (own = false) => live("box", () => flows.box(flowBox(flow.body, { now: now(), error: flow.error, items: flowAll(), hours: flow.hours, own, allRepairs: flow.allRepairs }), flow.body ? flowMarks(everything()) : [], { hours: flow.hours, change: (hours) => { flow.hours = hours; render(); }, showRepairs: () => { flow.allRepairs = true; render(); } }));
  // Only the order-flow list: its four groups, each with its own number, never one sum.
  function flowArea() {
    const { show } = settings.filter;
    const parts = [flowBoxNode(true)];
    if (flow.body?.status === "REHEARSAL") return [...parts, live("rehearsal", () => flows.numbers("flow-rehearsal", "The rehearsal in numbers", { tables: rehearsalTables(flow.body?.rehearsal) }, "Only numbers of patterns: no side, no price and no result. Each strategy stands apart."))];
    if (!flow.body || ["NOT_STARTED", "WAITING_FOR_THE_START", "REHEARSAL", "UNREADABLE"].includes(flow.body.status)) return parts;
    const items = flowShown();
    const apart = apartText(items);
    parts.push(el("p", `Shown: ${items.filter((one) => one.group === "WITH_ORDER_FLOW").length} with order flow.${apart ? ` Apart: ${apart}.` : ""}`, "ps-muted ps-count", { role: "status", "data-control": "practice-count" }), el("p", FLOW_RULE, "ps-muted ps-flow-line"));
    if (show === "WIN" || show === "LOSS") parts.push(oneSide(show));
    if (!items.length) {
      parts.push(live("empty", () => {
        const none = flowEmpty(flow.body, flowAll(), flow.hours, now());
        const box = el("div", null, "ps-state ps-no-trade", { "data-state": "empty" });
        box.append(...(none ? [el("b", none.title), el("span", none.text)] : [el("span", "Nothing here matches these filters.")]));
        return box;
      }));
    }
    const cards = el("div", null, "ps-cards", { role: "group", "aria-label": "Signals", tabindex: "0", "data-focus": "cards" });
    for (const [name, group] of GROUPS) {
      const mine = items.filter((one) => one.group === name);
      const closed = name === "PRICE_PATTERN_ONLY" && !flow.priceOnly;
      cards.append(flows.group(name, group, mine.length, name !== "PRICE_PATTERN_ONLY" ? null : { open: flow.priceOnly, press: () => { flow.priceOnly = !flow.priceOnly; render(); } }), ...(closed ? [] : mine.map(flowCardNode)));
    }
    parts.push(cards);
    if (monthlyTable(flow.body)) parts.push(live("monthly", () => flows.numbers("flow-monthly", "With and without order flow, once a month", monthlyTable(flow.body, flow.hours) ?? { tables: [] }, flow.body?.table_note)));
    return parts;
  }
  // Among all lists: only the first group stands between the others; the rest is one line.
  function flowApart(items) {
    const apart = apartText(items);
    if (!apart) return [];
    const line = el("p", `Order flow: ${apart} `, "ps-muted ps-flow-line", { "data-control": "flow-apart" });
    const go = el("button", "Open the list", "ps-show-left", { type: "button", "data-control": "flow-open-list" });
    go.addEventListener("click", () => { save({ ...settings, filter: { ...settings.filter, list: "flow" } }); render(); });
    line.append(go);
    return [line];
  }
  // A line of counts: win and loss in their colours.
  function countsLine(parts, control) {
    const line = el("p", null, "ps-sums", { "data-control": control });
    for (const { text, tone } of parts) line.append(tone ? el("b", text, { win: "ps-count-win", loss: "ps-count-loss" }[tone]) : text);
    return line;
  }
  function listArea() {
    const { filter } = settings;
    const { show, list: choice } = filter;
    if (isFlowChoice(choice)) return flowArea();
    const have = sources();
    const errors = { practice: state.error, paper: extra.paper.body ? null : extra.paper.error, vt: extra.vt.body ? null : extra.vt.error };
    const chosen = chosenLists(choice);
    const missing = Object.fromEntries(chosen.filter((name) => !have[name]).map((name) => [name, errors[name] ? "not read" : "being read"]));
    const flowed = !choice && flow.body ? flowShown() : [];
    const withFlow = flowed.filter((one) => one.group === "WITH_ORDER_FLOW");
    const items = shownItems([...allItems(have), ...withFlow], filter);
    const parts = [...(choice ? [] : [flowBoxNode()]),
      el("p", `${countLine(items, choice, missing, closedEnds(allItems(have), filter), show)}${!choice && flow.body ? ` · ${withFlow.length} order flow` : ""}`, "ps-muted ps-count", { role: "status", "data-control": "practice-count" })];
    const sums = chosen.includes("practice") && have.practice ? sumsLine(allItems({ practice: have.practice }).filter((item) => fits(item, { ...filter, show: "ALL" })), { alone: chosen.length === 1, complete: have.practice.complete !== false }) : null;
    if (sums) parts.push(countsLine(sums, "practice-sums"));
    if (withFlow.length) parts.push(el("p", FLOW_RULE, "ps-muted ps-flow-line"));
    parts.push(...flowApart(flowed));
    if (show === "WIN" || show === "LOSS") parts.push(oneSide(show));
    for (const name of chosen) {
      const others = chosen.some((one) => one !== name && have[one]);
      if (name !== "practice" && errors[name]) parts.push(noteBox(failedNotice(name, others)));
      else if (name !== "practice" && extra[name].error) parts.push(noteBox({ list: name, tone: "warn", title: `${LISTS[name].title}: not up to date.`, text: "The last re-read failed. The earlier read is shown." }));
    }
    const paper = chosen.includes("paper") ? have.paper : null;
    const none = paper && choice === "paper" && show === "ACTIVE" ? noTradeYet(paper, now()) : null;
    if (paper) parts.push(...paperNotices(paper, show, now()).map((view) => noteBox(view)));
    if (chosen.includes("vt") && have.vt) parts.push(...vtNotices(have.vt, show).map((view) => noteBox(view)));
    if (chosen.includes("practice") && have.practice?.complete === false) parts.push(noteBox(OLDER_PRACTICE));
    const showNotTaken = (text) => {
      const button = el("button", text, "ps-show-left", { type: "button", "data-control": "paper-show-not-taken" });
      button.addEventListener("click", () => {
        const wide = filtered();
        save({ ...settings, filter: { ...filter, show: "CLOSED", list: "paper", coin: "", timeframe: "" } });
        deselect();
        render();
        if (wide) void loadList(); // the coin and timeframe choice is gone: the practice list is read without it
      });
      return button;
    };
    if (none) {
      const box = el("div", null, "ps-state ps-no-trade", { "data-state": "no-paper-trade" });
      box.append(el("b", none.title), ...none.lines.map((line) => el("span", line)), ...(none.button ? [showNotTaken(none.button)] : []));
      parts.push(box);
    } else if (!items.length && !Object.values(missing).includes("being read")) {
      const failed = Object.keys(missing).length;
      if (failed < chosen.length) { // no list could be read: nothing is said about signals
        const unsure = !choice && flow.body && (flow.body.status !== "RUNNING" || whyNotQuiet(flow.body, now()));
        parts.push(el("p", failed || unsure ? "No signal in the lists that could be read matches these filters."
          : show === "ACTIVE" && chosen.length === 1 && chosen[0] === "practice" && !filtered() ? "No active practice signal right now. Most watched levels never become a signal, because of the cost rule."
            : "No signal matches these filters yet.", "ps-state", { "data-state": "empty" }));
      }
    }
    const left = paper && !none && show === "ACTIVE" && ["", "paper"].includes(choice) ? notTakenLine(paper) : null;
    if (left) {
      const line = el("p", `${left.text} `, "ps-muted", { "data-control": "paper-not-taken" });
      line.append(showNotTaken(left.button));
      parts.push(line);
    }
    if (filtered() && state.allError) parts.push(el("p", `Groups and conflicts could not be checked across all signals (${state.allError.message}); none are marked.`, "ps-warn", { "data-state": "groups-unchecked" }));
    const cards = el("div", null, "ps-cards", { role: "group", "aria-label": "Signals", tabindex: "0", "data-focus": "cards" });
    const all = everything();
    const whole = complete();
    for (const item of items) {
      if (item.list === "flow") cards.append(flowCardNode(item));
      else if (item.list === "practice" && !isGold(item)) cards.append(card(item.raw), ...(showOnChart ? [showButton(item.raw, "ps-show-chart")] : []));
      else cards.append(listCard(item, all, whole), ...markLink(item, all), paperButton(item, all, "ps-show-chart"));
    }
    if (items.length) parts.push(cards);
    return parts;
  }

  // The mini chart is drawn at its column's real width (owner, 2026-12-18:
  // fill the width): as many candles as fit, newest at the right.
  function miniChart(signal) {
    const holder = el("div", null, "ps-minichart-holder");
    holder.signal = signal;
    return holder;
  }
  function drawMini(holder) {
    const signal = holder.signal;
    const plan = signal.plan ?? {};
    const ok = (c) => decimal(c.high) && decimal(c.low) && decimal(c.open) && decimal(c.close) && Number.isFinite(Date.parse(c.open_time));
    const stored = (signal.inputs?.candles ?? []).filter(ok);
    const storedTimes = new Set(stored.map((c) => Date.parse(c.open_time)));
    const merged = new Map((state.context ?? state.researchContext?.candles ?? []).filter(ok).map((c) => [Date.parse(c.open_time), c]));
    for (const c of stored) merged.set(Date.parse(c.open_time), c); // the signal's own candles win
    const all = [...merged.entries()].sort((a, b) => a[0] - b[0]).map(([, c]) => c);
    const lines = [["target", plan.target, "ps-mc-target"], ["entry", plan.entry, "ps-mc-entry"], ["stop", plan.stop, "ps-mc-stop"]].filter(([, v]) => decimal(v));
    if (!all.length || !lines.length) { holder.replaceChildren(el("p", "No stored candles to draw for this signal.", "ps-muted")); return; }
    const narrow = root.clientWidth < NARROW;
    const W = Math.max(narrow ? 240 : 320, Math.round(holder.clientWidth || 600));
    const H = 230; const pad = 14; const gutter = narrow ? 104 : 130; const right = W - gutter;
    const slot = 9; // px per candle: the window fills the width when there are enough candles
    const room = Math.floor((right - 10) / slot);
    // A phone: fewer candles, up to a few after the signal's own, so that the letters stay readable.
    const last = all.findLastIndex((c) => storedTimes.has(Date.parse(c.open_time)));
    const phoneEnd = Math.min(all.length, Math.max(last, 0) + Math.floor(room / 2));
    const shown = narrow ? all.slice(Math.max(0, phoneEnd - (room - 3)), phoneEnd) : all.slice(-Math.max(stored.length, room));
    const step = Math.min(28, (right - 10) / Math.max(shown.length + 3, 8));
    const values = [...shown.flatMap((c) => [Number(c.high), Number(c.low)]), ...lines.map(([, v]) => Number(v))];
    const hi = Math.max(...values); const lo = Math.min(...values); const span = hi - lo || 1;
    const y = (v) => pad + (hi - Number(v)) / span * (H - 2 * pad);
    const x0 = right - (shown.length + 3) * step; // the newest candle three slots from the labels
    const box = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "ps-minichart", role: "img", "data-candles": shown.length, "aria-label": `${signal.coin} ${signal.timeframe}: candles around the signal with entry, stop and target` });
    let signalX = null;
    shown.forEach((c, i) => {
      const x = x0 + i * step + step / 2;
      const up = Number(c.close) >= Number(c.open);
      const own = storedTimes.has(Date.parse(c.open_time));
      if (own) signalX = x + step / 2;
      box.append(svg("line", { x1: x, x2: x, y1: y(c.high), y2: y(c.low), class: up ? "ps-mc-up" : "ps-mc-down" }));
      box.append(svg("rect", { x: x - step * 0.35, width: step * 0.7, y: Math.min(y(c.open), y(c.close)), height: Math.max(1, Math.abs(y(c.open) - y(c.close))), class: `${up ? "ps-mc-up-body" : "ps-mc-down-body"}${own ? " ps-mc-own" : ""}` }));
    });
    const zoneX = signalX ?? x0 + shown.length * step;
    if (decimal(plan.entry) && decimal(plan.target)) box.append(svg("rect", { x: zoneX, width: Math.max(4, right - zoneX), y: Math.min(y(plan.entry), y(plan.target)), height: Math.abs(y(plan.entry) - y(plan.target)), class: "ps-mc-zone-target" }));
    if (decimal(plan.entry) && decimal(plan.stop)) box.append(svg("rect", { x: zoneX, width: Math.max(4, right - zoneX), y: Math.min(y(plan.entry), y(plan.stop)), height: Math.abs(y(plan.entry) - y(plan.stop)), class: "ps-mc-zone-stop" }));
    for (const [name, value, cls] of lines) {
      box.append(svg("line", { x1: 10, x2: right, y1: y(value), y2: y(value), class: cls }));
      const text = svg("text", { x: right + 6, y: y(value) + 4, class: `${cls}-label` });
      text.textContent = `${name} ${practicePrice(signal.coin, value)}`;
      if (practicePrice(signal.coin, value) !== value) { const full = svg("title"); full.textContent = value; text.append(full); }
      box.append(text);
    }
    if (signal.level && decimal(signal.level.price)) {
      const text = svg("text", { x: 12, y: y(signal.level.price) - 4, class: "ps-mc-level-label" });
      text.textContent = `level ${practicePrice(signal.coin, signal.level.price)}`;
      box.append(svg("line", { x1: 10, x2: right, y1: y(signal.level.price), y2: y(signal.level.price), class: "ps-mc-level" }), text);
    }
    const note = state.context
      ? "Outlined: the signal's stored candles. The others are Binance public candles (live view on): display only, not evidence."
      : state.researchContext
        ? `Outlined: the signal's stored candles. The others are Futures research data${state.researchContext.asOf ? ` as of ${localTime(state.researchContext.asOf, now())} (Colombo)` : ""}, not live: display only, not evidence.`
        : "The signal's stored candles. Turn on the live view for more candles around it (Binance public candles, display only).";
    holder.replaceChildren(box, el("p", note, "ps-muted ps-mc-note"));
  }

  function choiceText(choice) { return CHOICES.find(([value]) => value === choice)?.[1] ?? choice; }

  function backButton() {
    const back = el("button", "× Back to watching list", "ps-back", { type: "button", "data-control": "practice-back", title: "Close this signal and show the watching list (Esc)" });
    back.addEventListener("click", deselect);
    return back;
  }

  // One paper signal, or gold: the full page (signal-pages.mjs says what may be on it).
  const pages = pageView({ el, svg, narrow: () => root.clientWidth < NARROW });
  const RETRY = /^Not saved(\. Please try again\.| yet\.)/;
  function changeSizing(name, value) {
    if (!decimal(value) || !(Number(value) > 0) || (name === "risk" && Number(value) > 100)) return false;
    save({ ...settings, [name]: value });
    onChange();
    render();
    return true;
  }
  // Asked again at every draw: "off" only when the last read of these very candles failed; before and during a read "loading".
  const chartState = (rows, own) => (rows ? "ready" : candles.key === own && candles.state === "off" ? "off" : "loading");
  function paperColumns(middle, side, item, items, more = []) {
    const context = pageContext(items);
    const view = signalPage(item, context);
    const held = { ...notes.drafts.get(item.raw.signal_id) };
    if (held.message?.code === "OLDER_NOTE_FIRST" && view.answer.kind !== "ask") held.message = null; // the page says it itself now
    const draft = item.list !== "paper" ? {} : { ...held, message: held.message && RETRY.test(held.message.title) ? { title: "Not saved. Try again.", text: held.message.text } : held.message };
    const own = `${item.coin}|${item.timeframe}`;
    if (!view.locked && candles.key !== own) queueMicrotask(() => { if (candles.key !== own) void loadCandles(); }); // a page that opens by itself, as after a note
    const chart = { get state() { return chartState(context.candles, own); }, label: `${item.coin} ${item.timeframe}`, view: (room) => chartView(item, items, context.candles, room, now()), notes: chartNote(item, candles.asOf, items) };
    const actions = { showButton: paperButton(item, items, "ps-show-chart ps-show-chart-detail"), retry: () => { void loadCandles(); }, toRecord,
      toDecision: () => document.getElementById("of-tab-decision")?.click(), toMark,
      answer: (name, value) => { const mine = notes.draft(item.raw.signal_id); if (mine.busy) return; mine[name] = value; mine.message = null; render(); },
      save: async () => { await notes.save(item.raw.signal_id); if (onChart) onChange(); },
      change: changeSizing };
    const gold = isGold(item);
    middle.append(backButton(), ...pages.middle(view, chart, tag(item.list), gold ? label(view.label) : el("span", view.label, "ps-label ps-label-paper"), actions), ...more);
    side.setAttribute("aria-label", "Paper trade, note, checks and size");
    side.append(...pages.side(view, draft, settings, actions));
    return [middle, side];
  }

  // One order-flow signal: the same parts and places as the other full pages.
  const flows = flowView({ el, pages });
  function flowColumns(middle, side, key) {
    const page = () => { const item = itemOf(key); const { candles: rows } = pageContext([]); return flowPage(item, { ...flowContext(), body: flow.body, settings, candles: rows, seen: flow.seen.get(item.raw.id) }); };
    const item = itemOf(key);
    const { candles: rows } = pageContext([]);
    const chart = { get state() { return chartState(rows, `${item.coin}|${item.timeframe}`); }, label: `${item.coin} 15m`, view: (room) => flowChart(itemOf(key) ?? item, rows, room), notes: flowChartNote(item, rows, candles.asOf) };
    const actions = { page, live: (name, make) => live(`page|${name}`, make), chart, retry: () => { void loadCandles(); }, showButton: onChartAllowed(item) ? paperButton(item, [], "ps-show-chart ps-show-chart-detail") : null, settings: () => settings, change: changeSizing,
      seen: () => { void pressSeen(item.raw.id); }, faster: { open: () => flow.faster, set: (on) => { flow.faster = on; } } };
    middle.append(backButton(), ...flows.middle(actions));
    side.setAttribute("aria-label", "Your answer, checks and size");
    side.append(...flows.side(actions));
    return [middle, side];
  }

  function detailColumns() {
    const middle = el("section", null, "ps-col ps-detail", { "aria-label": "Selected signal" });
    const side = el("section", null, "ps-col ps-side-col", { "aria-label": "Strength, sizing and decision" });
    const items = everything();
    if (isFlow(pick)) return flowColumns(middle, side, pick);
    const item = pick ? items.find((one) => one.key === pick) : null;
    if (item) return paperColumns(middle, side, item, items);
    if (!state.selected) {
      middle.append(el("p", "Select a signal to see its plan. For a practice signal, also the reasons for its stars and a safe size.", "ps-state", { "data-state": "none-selected" }), watchingTable());
      return [middle, side];
    }
    middle.append(backButton());
    if (state.detailError) { middle.append(el("p", `This signal could not be read: ${state.detailError.message}`, "ps-state", { "data-state": "error" })); return [middle, side]; }
    const s = state.detail;
    if (!s) { middle.append(el("p", "Reading the signal…", "ps-state", { "data-state": "loading" })); return [middle, side]; }
    const head = el("div", null, "ps-head");
    head.append(el("h3", `${s.coin} PERP · ${s.timeframe} · ${s.setup} ${s.setup_name}`, "ps-title"), label(s.label));
    if (showOnChart) head.append(showButton(s, "ps-show-chart ps-show-chart-detail"));
    const ended = endReason(s);
    const closed = el("p", ended ? `${s.side} · ${statusText(s.status)}${s.status === "CLOSED" && s.outcome ? ` · ${outcomeText(s)}` : ""}` : `${s.side} · ${statusText(s.status)}${s.outcome ? ` · ${outcomeText(s)}` : ""} · signal candle closed `, "ps-muted");
    if (ended) closed.append(reasonView(ended), " · signal candle closed ");
    closed.append(when(s.candle_close_time), " (Colombo)");
    middle.append(head, closed, ...groupNotes(s.signal_id));
    if (isS4(s)) {
      middle.replaceChildren();
      return paperColumns(middle, side, practiceItem(s), items, [...groupNotes(s.signal_id), ...(state.detailStaleError ? [el("p", `Not up to date: the last re-read failed (${state.detailStaleError.message}); showing the earlier read.`, "ps-warn", { "data-state": "stale" })] : [])]);
    }
    { const line = v2Line(s); if (line) { const note = el("p", null, "ps-v2-note"); note.append(line); middle.append(note); } }
    { const line = breakEvenLine(s); if (line) { const note = el("p", null, "ps-v2-note"); note.append(line); middle.append(note); } }
    if (state.detailStaleError) middle.append(el("p", `Not up to date: the last re-read failed (${state.detailStaleError.message}); showing the earlier read.`, "ps-warn", { "data-state": "stale" }));
    middle.append(miniChart(s));
    const words = s.words ?? {};
    const plain = el("div", null, "ps-words");
    plain.append(el("h4", "What is happening (plain words)"), el("p", words.what_is_happening ?? "—"));
    plain.append(el("h4", "The plan"));
    const plan = el("div", null, "ps-plan");
    const planCell = (name, value, note, cls) => { const c = el("div", null, `ps-plan-cell ${cls}`); const short = practicePrice(s.coin, value); c.append(el("span", name), el("b", short ?? "—", null, short === value ? {} : { title: value }), el("span", note ?? "", "ps-muted")); return c; };
    plan.append(planCell("Entry", s.plan?.entry, words.entry, ""), planCell("Stop", s.plan?.stop, words.stop, "ps-plan-stop"), planCell("Target", s.plan?.target, words.target, "ps-plan-target"));
    plain.append(plan, el("p", null, "ps-cancel"));
    plain.lastChild.append(el("b", "The signal is cancelled if "), document.createTextNode(`${words.cancelled_if ?? "—"}.`));
    if (words.time_exit) plain.append(el("p", `Time exit: ${words.time_exit}.`, "ps-muted"));
    for (const reason of words.not_full_marks ?? []) plain.append(el("p", reason, "ps-warn"));
    for (const note of words.levels_not_available ?? []) plain.append(el("p", note, "ps-muted"));
    middle.append(plain, levelsSection(s), profileSection(s));

    // Strength: the five parts with their reasons.
    const strength = el("div", null, "ps-box ps-strength");
    const sHead = el("div", null, "ps-head");
    sHead.append(el("h4", "Signal strength"), stars(s.stars), el("b", s.stars ? `${s.stars} / 5` : ""), el("span", null, "ps-grow"), el("span", `${s.points ?? "—"} of ${s.max_points ?? "—"} points`, "ps-muted"));
    strength.append(sHead, el("p", s.strength?.meaning ?? "Stars count quality checks. They are not a win chance.", "ps-muted"));
    for (const [name, part] of Object.entries(s.strength?.parts ?? {})) {
      const row = el("div", null, "ps-part", { "data-part": name });
      const pips = el("span", null, "ps-pips", { title: `${part.points} of ${part.max}` });
      for (let i = 0; i < (part.max ?? 0); i += 1) pips.append(el("span", null, i < part.points ? "ps-pip on" : "ps-pip"));
      row.append(el("span", PART_NAMES[name] ?? name), pips, el("span", part.reason ?? "", "ps-muted"));
      strength.append(row);
    }

    // Safe sizing: the API computes it from the account and risk typed here.
    const sizing = el("div", null, "ps-box ps-sizing");
    sizing.append(el("h4", "If I take it — size it safely"));
    const form = el("div", null, "ps-sizing-form");
    const input = (name, text, value) => {
      const box = el("label", text);
      const field = el("input", null, null, { inputmode: "decimal", autocomplete: "off", "data-sizing": name, value });
      field.addEventListener("change", () => {
        const v = field.value.trim();
        if (!decimal(v) || !(Number(v) > 0) || (name === "risk" && Number(v) > 100)) { field.setAttribute("aria-invalid", "true"); return; }
        save({ ...settings, [name]: v });
        onChange();
        void loadDetail();
      });
      box.append(field);
      return box;
    };
    form.append(input("account", "Account (USDT)", settings.account), input("risk", "Risk per trade (%)", settings.risk));
    sizing.append(form);
    const z = s.sizing;
    if (z) {
      const rows = el("dl", null, "ps-sizing-rows");
      const add = (name, value, cls) => rows.append(el("dt", name), el("dd", value, cls));
      add("Risk amount", `${z.risk_amount} USDT`);
      add("Position size (costs included)", `${z.position_size_usdt} USDT · ${z.position_size_coin} ${String(s.coin).replace(/USDT$/, "")}`);
      add("Loss if stop hit (with costs)", `${z.loss_if_stopped} USDT`, "ps-stop");
      // The same with the costs counted 1.5 times, as sent; only while the signal has not ended.
      const loss = isActive(s) ? lossFigures(z.loss_at_stop_usdt) : null;
      if (isActive(s)) {
        const pair = el("div", null, "ps-loss-row", { "data-row": "loss-with-costs" });
        pair.append(el("dt", "The same, with costs counted 1.5 times"), el("dd", loss ? `about −${loss.total} USDT` : NOT_SENT, loss ? "ps-loss-total" : null));
        rows.append(pair);
      }
      add("Win if target hit (after costs)", `${Number(z.win_if_target) > 0 ? "+" : ""}${z.win_if_target} USDT`, "ps-target");
      add("Position ÷ account", `${z.position_to_account}×${Number(z.position_to_account) > 1 ? " (needs leverage)" : " (no leverage needed)"}`);
      sizing.append(rows, ...(loss ? [el("p", `Here your ${figure(z.risk_amount)} USDT already include the costs once. ${LOSS_WORDS}`, "ps-muted", { "data-control": "loss-words" })] : []), el("p", `Size = risk ÷ (stop ${z.stop_percent}% + round-trip cost ${z.round_trip_cost_percent}%). Left out: ${(z.left_out ?? []).join(", ")}. ${z.note ?? ""}`, "ps-muted"));
    }

    // Decision: recorded before the outcome is known.
    const decision = el("div", null, "ps-box ps-decision");
    const dHead = el("div", null, "ps-head");
    dHead.append(el("h4", "My decision"), el("span", "· recorded before the outcome is known", "ps-muted"));
    decision.append(dHead);
    if (s.decision) {
      const recorded = el("p", `Recorded: ${choiceText(s.decision.choice)} at `, "ps-recorded");
      recorded.append(when(s.decision.decided_at), ` (Colombo)${s.decision.reason ? ` — "${s.decision.reason}"` : ""}`);
      decision.append(recorded);
    }
    if (s.decision_allowed) {
      const buttons = el("div", null, "ps-choices");
      for (const [value, text] of CHOICES) {
        const button = el("button", text, `ps-choice ps-choice-${value.toLowerCase()}`, { type: "button", "data-choice": value });
        button.disabled = state.busy;
        button.addEventListener("click", () => { void decide(value); });
        buttons.append(button);
      }
      const reason = el("textarea", null, "ps-reason", { rows: "2", maxlength: "2000", placeholder: "Why? (optional) e.g. \"against trend, skipping\"", "aria-label": "Why (optional)" });
      reason.value = state.reason;
      reason.addEventListener("input", () => { state.reason = reason.value; });
      decision.append(buttons, reason);
      if (s.decision) decision.append(el("p", "A new choice is added to the record; the earlier one is kept.", "ps-muted"));
    } else {
      decision.append(el("p", "This signal has ended, so a decision can no longer be recorded.", "ps-muted"));
    }
    if (state.decisionError) decision.append(el("p", state.decisionError.message, "ps-error", { role: "alert" }));
    decision.append(el("p", "The outcome is tracked for every signal, followed or not, so your choices can be compared with the signals.", "ps-muted"));
    side.append(strength, sizing, decision);
    return [middle, side];
  }

  // A wide table scrolls inside its own box, never the page.
  function sideways(table, name) {
    const box = el("div", null, "ps-table-scroll", { tabindex: "0", role: "region", "aria-label": `${name}: table, can be scrolled sideways` });
    box.append(table);
    return box;
  }

  // #516 signal profile (owner-answer:signal-profile-design): where the signal's entry,
  // stop, target and levels in the way sit against the auto FRVP around it, worked out
  // from the candles on the chart (profileFor). Information only: never changes the signal.
  function profileSection(s) {
    const box = el("section", null, "ps-box ps-profile", { "aria-label": "Volume around this signal", "data-control": "practice-signal-profile" });
    box.append(el("h4", "Volume around this signal"));
    const sp = isS4(s) ? null : profileFor(s);
    if (!sp?.ok) {
      box.append(el("p", sp?.reason ?? "Open this signal on the Single chart (Futures, its own coin and timeframe): the profile is worked out from the candles on screen.", "ps-muted", { "data-state": "unavailable" }));
    } else {
      box.dataset.state = "ok";
      box.append(el("p", profileRangeText(sp, now()), "ps-muted ps-profile-range", { title: PROFILE_RULES }));
      const table = el("table", null, "ps-table ps-profile-table");
      const head = el("tr");
      for (const name of ["Level", "Price", "Where it sits"]) head.append(el("th", name, null, { scope: "col" }));
      const thead = el("thead");
      thead.append(head);
      const body = el("tbody");
      for (const row of profileRows(s, sp, levelSource)) {
        const tr = el("tr", null, row.zone ? `ps-profile-${row.zone}` : null);
        tr.append(el("td", row.role), el("td", practicePrice(s.coin, row.price), "ps-num", { title: row.price }), el("td", row.text));
        body.append(tr);
      }
      table.append(thead, body);
      const legend = el("p", null, "ps-profile-legend");
      const [high, low] = PROFILE_LEGEND.split(" · ");
      legend.append(el("span", `■ ${high}`, "ps-profile-key-high"), document.createTextNode(" · "), el("span", `■ ${low}`, "ps-profile-key-low"));
      box.append(sideways(table, "Volume around this signal"), legend);
    }
    box.append(el("p", PROFILE_NOTE, "ps-muted", { title: PROFILE_RULES }));
    return box;
  }

  // #516 signal levels: the signal's own stored levels as a table, sized with the
  // saved account / risk / leverage (display only; never changes the signal).
  function levelsSection(s) {
    const view = signalLevels(s, settings);
    const box = el("section", null, "ps-box ps-levels", { "aria-label": "Levels in this signal", "data-control": "practice-levels-table" });
    box.append(el("h4", "Levels in this signal"));
    if (!view) { box.append(el("p", "No stored target for this signal, so no levels to show.", "ps-muted")); return box; }
    const form = el("div", null, "ps-levels-form");
    form.append(el("span", `Account ${settings.account} USDT · Risk ${settings.risk}% (set under "size it safely")`, "ps-muted"));
    if (view.futures) {
      const leverage = el("label", "Leverage ");
      const select = el("select", null, null, { "data-control": "practice-leverage", "aria-label": "Leverage (isolated)" });
      for (const value of ["1", "2", "3"]) { const option = el("option", `${value}×`, null, { value }); option.selected = settings.leverage === value; select.append(option); }
      select.addEventListener("change", () => { save({ ...settings, leverage: select.value }); render(); onChange(); });
      leverage.append(select);
      const maintenance = el("label", "Maint. margin % ");
      const field = el("input", null, null, { inputmode: "decimal", autocomplete: "off", "data-control": "practice-maintenance", placeholder: "from the tier table", value: settings.maintenance, "aria-label": "Maintenance-margin rate (%) from the exchange's tier table" });
      field.addEventListener("change", () => {
        const v = field.value.trim();
        if (v && !(decimal(v) && Number(v) > 0 && Number(v) < 100)) { field.setAttribute("aria-invalid", "true"); return; }
        save({ ...settings, maintenance: v });
        render();
        onChange();
      });
      maintenance.append(field);
      form.append(leverage, maintenance);
    }
    const words = sizingWords(view);
    box.append(form, el("p", words.text, words.warn ? "ps-levels-sizing ps-error" : "ps-levels-sizing", { "data-state": words.warn ? "liquidation-before-stop" : "ok", ...(words.warn ? { role: "alert" } : {}) }));
    const table = el("table", null, "ps-table ps-levels-table");
    const head = el("tr");
    for (const name of ["Level", "Source", "Price", "R", "Move", "USDT*"]) head.append(el("th", name, null, { scope: "col" }));
    const thead = el("thead");
    thead.append(head);
    const body = el("tbody");
    for (const row of view.rows) {
      const tr = el("tr", null, `ps-level-${row.className}`);
      tr.append(el("td", row.role), el("td", row.source), el("td", practicePrice(s.coin, row.price), "ps-num", { title: row.price }), el("td", row.r, "ps-num"), el("td", row.move, "ps-num"), el("td", row.usdt, "ps-num"));
      body.append(tr);
    }
    table.append(thead, body);
    box.append(sideways(table, "Levels in this signal"), el("p", LEVELS_FOOTNOTE, "ps-muted"), el("p", LEVELS_WHY, "ps-muted"));
    return box;
  }

  function recordSection() {
    const box = el("section", null, "ps-record", { "aria-label": "Track record" });
    box.append(el("h3", "How have these signals done? (real outcomes, after costs)", "ps-title"));
    box.append(recordSwitch());
    const version = state.recordVersion;
    const { record, error, stale, at } = state.records[version] ?? {};
    if (error) { box.append(el("p", `Not available: ${error.message}`, "ps-muted")); return box; }
    if (!record) { box.append(el("p", "Reading…", "ps-muted")); return box; }
    // U1: the track record serves no time of its own: when it was read.
    if (at) { const read = stampView({ readAt: at, nowMs: now() }); box.append(el("p", read.text, "as-of-stamp", { title: read.title, "data-state": read.state })); }
    if (stale) box.append(el("p", `Not up to date: the last re-read failed (${stale.message}); showing the earlier read.`, "ps-warn", { "data-state": "stale" }));
    // The other version's record: what this table leaves out, and the counts of both. Not read, or not up to date: neither is said.
    const held = state.records[version === V1 ? V2 : V1];
    const other = !stale && !held?.stale ? held?.record ?? null : null;
    for (const { strong, text } of other ? onlyLines(record, other, version) : []) { const line = el("p", null, "ps-only", { "data-control": "practice-record-only" }); line.append(el("b", strong), text); box.append(line); }
    // On a phone each row is a block: its cells carry their heads (data-h), and the roles say that it is still a table.
    const table = (headers, rows) => {
      const t = el("table", null, "ps-table ps-record-table", { role: "table" });
      const head = el("tr", null, null, { role: "row" });
      for (const h of headers) head.append(el("th", h, null, { scope: "col", role: "columnheader" }));
      t.append(el("thead", null, null, { role: "rowgroup" }));
      t.firstChild.append(head);
      const body = el("tbody", null, null, { role: "rowgroup" });
      for (const { cells, empty } of rows) {
        const tr = el("tr", null, empty ? "is-empty" : null, { role: "row" });
        cells.forEach((c, index) => { const td = el("td", null, null, { role: "cell", "data-h": headers[index] }); td.append(...[c].flat()); tr.append(td); });
        body.append(tr);
      }
      t.append(body);
      return t;
    };
    const count = (value) => (value === null ? "–" : String(value));
    const counts = (r) => [[count(r.n), ...(r.zeros ? [el("span", ` · ${r.zeros} zero`, "ps-muted")] : [])], count(r.wins), count(r.losses)];
    const judged = (row, r) => {
      const money = r.judged ? averageUsdt(row.average_r_after_costs, settings) : null;
      return [r.won, [r.average, ...(money ? [el("span", money, "ps-muted ps-average-usdt")] : [])], r.judgement];
    };
    // v2 starts empty: say so above the tables (kept: S4 and v2's open and cancelled counts).
    const closedV2 = (record.by_setup ?? []).filter((row) => row.setup !== "S4").reduce((sum, row) => sum + (Number(row.n) || 0), 0);
    if (version === V2 && closedV2 === 0) box.append(el("p", "No v2 signals closed yet", "ps-state", { "data-control": "practice-record-empty" }));
    const LAST = ["Won (95% range)", "Average after costs", "Can it be judged?"];
    const grid = el("div", null, "ps-record-grid");
    const place = (name, className, node) => { const one = sideways(node, name); one.classList.add(className); grid.append(one); };
    place("Each setup", "ps-record-setups", table(["Setup", "Label", "Signals", "Open", "Cancelled", "Closed", "Win", "Loss", ...LAST],
      (record.by_setup ?? []).map((row) => { const r = recordRow(row); return { empty: r.signals === 0, cells: [`${row.setup} ${row.setup_name}`, label(row.label), count(r.signals), count(r.open), count(r.cancelled), ...counts(r), ...judged(row, r)] }; })));
    place("Each star level", "ps-record-stars", table(["Stars", "Closed", "Win", "Loss", ...LAST],
      (record.by_stars ?? []).map((row) => { const r = recordRow(row); return { empty: r.signals === 0, cells: [stars(row.stars), ...counts(r), ...judged(row, r)] }; })));
    box.append(grid);
    if (version === V2) for (const name of ["break_even_note", "target_note"]) if (typeof record[name] === "string" && record[name]) box.append(el("p", record[name], "ps-warn", { "data-control": `practice-record-${name.replaceAll("_", "-")}` }));
    box.append(el("p", wordsLine(record), null, { "data-control": "practice-record-words" }));
    const whole = state.body?.complete === true && !state.listStaleError && !settings.filter.coin && !settings.filter.timeframe && !settings.filter.minStars;
    const listed = (setup) => (whole ? allItems({ practice: state.body }).filter((item) => item.strategy === setup && VERSION_TAG[item.raw.rules_version]).length : null);
    for (const { parts } of other ? bothLines(record, other, listed) : []) box.append(countsLine(parts, "practice-record-both"));
    // #516: the line follows the chosen track-record version (groups are still found among all loaded signals).
    if (groupSource()) {
      const ofVersion = (groupSource().items ?? []).filter((item) => item?.rules_version === version);
      const noneClosed = version === V2 && !ofVersion.some((item) => item?.outcome?.result === "CLOSED");
      box.append(el("p", noneClosed ? "Results by group: No v2 signals closed yet" : resultsByGroup(ofVersion, grouping().groups), "ps-muted ps-record-groups", { "data-version": version }));
    }
    for (const note of record.notes ?? []) box.append(el("p", note, "ps-muted"));
    return box;
  }

  // U2: when the engine next looks, per timeframe (UTC grid closes, shown in Colombo time) with countdowns.
  function nextChecks() {
    const line = el("p", "Next checks: ", "ps-next", { "data-control": "practice-next-checks" });
    CHECKS.forEach(([name, minutes], index) => {
      const at = nextClose(now(), minutes);
      const iso = new Date(at).toISOString();
      line.append(`${index ? " · " : ""}${name} at `, when(iso), " ", el("span", `(${countdown(at - now())})`, "ps-countdown", { "data-at": String(at) }));
    });
    line.append(" (Colombo)");
    return line;
  }
  function tick() {
    const shown = root.querySelectorAll(".ps-countdown");
    // A close passed: the line moves on to the next closes (only that line is redrawn).
    if ([...shown].some((node) => Number(node.dataset.at) <= now())) { root.querySelector(".ps-next")?.replaceWith(nextChecks()); return; }
    for (const node of shown) node.textContent = `(${countdown(Number(node.dataset.at) - now())})`;
  }

  // The chart's coin or timeframe changed (or resolved after the first render): redraw
  // only if what the panel says about this chart changed (no request).
  let coverageKey = null;
  const coverageNow = () => JSON.stringify(chartCoverage(state.body, chart()));
  const chartChanged = () => {
    // Owner, 2026-12-19: the "go to signal" chip works on any Futures chart, so the list is read once a Futures chart is shown.
    if (!started && !listRead && chart()?.market === "usdm") { listRead = true; void loadList(); }
    if (state.body && coverageNow() !== coverageKey) paint(true);
    renderChip();
  };
  // The chip in the chart title row: open or waiting signals for this coin on another timeframe.
  let chip = null;
  let listRead = false; // the list only (for the chip); the rest waits for the tab or the boxes
  function renderChip() {
    const current = chart();
    const others = current?.market === "usdm" && current.symbol && current.timeframe
      ? (state.body?.items ?? []).filter((item) => isActive(item) && item.market === "usdm" && item.coin === current.symbol && item.timeframe !== current.timeframe && !isS4(item))
      : [];
    if (!others.length) { if (chip) chip.hidden = true; return; }
    if (!chip) {
      chip = el("button", null, "practice-go-chip", { type: "button", "data-control": "practice-go-chip" });
      chip.addEventListener("click", () => show(chip.signal));
      document.getElementById("chart-heading")?.after(chip);
    }
    const base = String(current.symbol).replace(/USDT$/, "");
    const parts = others.slice(0, 2).map((item) => `${item.timeframe} ${item.side} ${starsView(item.stars)?.on ?? ""}`.trim());
    chip.textContent = `${others.length} signal${others.length === 1 ? "" : "s"} on ${base}: ${parts.join(", ")}${others.length > 2 ? ", …" : ""} · go ›`;
    chip.title = `Practice signals on ${base} at another timeframe. Go: the chart switches to ${others[0].timeframe} with the signal's box in view. Practice signals, not orders.`;
    chip.signal = others[0];
    chip.hidden = false;
  }

  // A redraw keeps the keyboard's place on the control that was pressed.
  function focusKeeper() {
    const active = document.activeElement;
    if (!active || !root.contains(active)) return () => {};
    const name = ["data-show", "data-signal-id", "data-filter", "data-focus"].find((one) => active.hasAttribute(one));
    const value = name && active.getAttribute(name);
    return () => { if (name) [...root.querySelectorAll(`[${name}]`)].find((node) => node.getAttribute(name) === value)?.focus({ preventScroll: true }); };
  }

  function render() {
    const keepFocus = focusKeeper();
    if (pick && !itemOf(pick)) pick = null;
    makers.clear();
    coverageKey = coverageNow();
    // U2: a redraw keeps the scroll position of the panel's own scrolling boxes.
    const scrolled = new Map();
    for (const box of root.querySelectorAll(".ps-cards, .ps-table-scroll, .ps-col, .ps-record-grid")) {
      if (box.scrollTop || box.scrollLeft) scrolled.set(`${box.className}|${[...root.querySelectorAll(`.${box.classList[0]}`)].indexOf(box)}`, [box.scrollTop, box.scrollLeft]);
    }
    const [middle, side] = detailColumns();
    const grid = el("div", null, "ps-grid");
    // No signal selected: the right column has nothing to show, so the centre (the watching table) takes its width too.
    if (pick || (state.detail && isS4(state.detail) && state.selected)) grid.classList.add("is-paper");
    if (state.selected || pick) grid.append(listColumn(), middle, side);
    else { middle.classList.add("is-wide"); grid.append(listColumn(), middle); }
    root.replaceChildren(honestLine(), ...paperLines(), grid, recordSection());
    for (const [key, [top, left]] of scrolled) {
      const [className, index] = key.split("|");
      const box = root.querySelectorAll(`.${className.split(" ")[0]}`)[Number(index)];
      if (box && box.className === className) { box.scrollTop = top; box.scrollLeft = left; }
    }
    keepFocus();
    drawCharts();
    renderMenu();
    renderChip();
  }

  // #516 owner-answer:signal-profile-range: the signal profile's range limits (remembered in this browser).
  function profileRange() {
    const row = el("div", null, "ps-menu-row ps-menu-profile-range", { role: "group", "aria-label": "Signal profile range", title: "The swing-to-signal range is extended back to at least this, and limited to at most this, before the signal." });
    const pick = (name, text, choices, value, label, key) => {
      const box = el("label", `${text} `);
      const select = el("select", null, null, { "data-control": `practice-profile-${name}`, "aria-label": `Signal profile range: ${text}` });
      for (const hours of choices) { const option = el("option", label(hours), null, { value: String(hours) }); option.selected = value === hours; select.append(option); }
      select.addEventListener("change", () => { save({ ...settings, [key]: Number(select.value) }); render(); onChange(); });
      box.append(select);
      return box;
    };
    row.append(document.createTextNode("Profile range "),
      pick("min", "at least", RANGE_MIN_HOURS, profileLimits(settings).minHours, (h) => `${h} hours`, "profileMinHours"),
      document.createTextNode(" "),
      pick("max", "at most", RANGE_MAX_HOURS, settings.profileMaxHours, (h) => ({ 72: "3 days", 168: "1 week", 336: "2 weeks" })[h], "profileMaxHours"));
    return row;
  }

  // ---- the chart menu: "Signals on chart" (boxes OFF by default) ----
  function renderMenu() {
    if (!menu) return;
    const check = (name, text, on, apply) => {
      const row = el("label", null, "ps-menu-row");
      const box = el("input", null, null, { type: "checkbox", "data-control": `practice-${name}` });
      box.checked = on;
      box.addEventListener("change", () => { save(apply(box.checked)); renderMenu(); onChange(); if (settings.boxes) start(); });
      row.append(box, document.createTextNode(` ${text}`));
      return row;
    };
    const minimum = el("label", "Minimum strength ", "ps-menu-row");
    const select = el("select", null, null, { "data-control": "practice-min-stars" });
    for (const n of [1, 2, 3, 4, 5]) { const o = el("option", `★${n}`, null, { value: String(n) }); o.selected = settings.minStars === n; select.append(o); }
    select.addEventListener("change", () => { save({ ...settings, minStars: Number(select.value) }); onChange(); });
    minimum.append(select);
    const setups = el("div", null, "ps-menu-row ps-menu-setups", { role: "group", "aria-label": "Setups on chart" });
    setups.append(document.createTextNode("Setups "));
    for (const setup of PRACTICE_SETUPS) {
      const button = el("button", setup, null, { type: "button", "data-control": `practice-setup-${setup}`, "aria-pressed": String(settings.setups.includes(setup)) });
      button.addEventListener("click", () => {
        const on = settings.setups.includes(setup);
        save({ ...settings, setups: on ? settings.setups.filter((s) => s !== setup) : PRACTICE_SETUPS.filter((s) => s === setup || settings.setups.includes(s)) });
        renderMenu();
        onChange();
      });
      setups.append(button);
    }
    const coverage = chartCoverage(state.body, chart());
    menu.replaceChildren(
      el("p", "Signals on chart", "menu-section"),
      check("boxes", "Show practice signals on the chart", settings.boxes, (on) => ({ ...settings, boxes: on })),
      check("active", "Show active signals", settings.active, (on) => ({ ...settings, active: on })),
      check("closed", "Show closed signals (faded)", settings.closed, (on) => ({ ...settings, closed: on })),
      check("levels", "Show signal levels", settings.levels, (on) => ({ ...settings, levels: on })),
      check("profile", "Show signal profile (auto FRVP)", settings.profile, (on) => ({ ...settings, profile: on })),
      profileRange(),
      minimum, setups,
      el("p", settings.boxes && state.body && !coverage.evaluated && coverage.text ? coverage.text : "Single chart, the signal's own coin and timeframe. Click a badge to open the signal. Practice signals, not orders.", "card-note"),
    );
    const summary = document.querySelector("#practice-menu > summary");
    if (summary) summary.textContent = settings.boxes ? "Signals on chart ✓" : "Signals on chart";
  }

  render();
  // Nothing is requested until the panel is used: its tab is opened or the boxes are on (add-only: no new request at rest).
  let started = false;
  const inUse = () => settings.boxes || document.getElementById("of-tab-practice")?.getAttribute("aria-selected") === "true";
  const start = () => { if (started) return; started = true; void refresh(); };
  if (settings.boxes) start();
  if (typeof ResizeObserver === "function") {
    let lastWidth = 0;
    const resized = new ResizeObserver(() => {
      const width = Math.round(root.clientWidth);
      if (width === lastWidth) return;
      // Shown again (a note may have been saved in the Paper record tab meanwhile): that list is read again.
      if (!lastWidth && started && tabChosen() && now() - extra.paper.at > 1000) void loadExtra("paper");
      lastWidth = width;
      drawCharts();
    });
    resized.observe(root);
  }
  // The chart's coin and timeframe change outside this panel: read them again when it is shown.
  document.getElementById("of-tab-practice")?.addEventListener("click", () => {
    if (!started) { start(); return; }
    // U2: shown again: read again (at most every 30 s); the selection and scroll stay.
    if (lastRead === null || now() - lastRead >= FOCUS_MIN_GAP_MS) void refresh(true);
    else if (!extra.paper.body || !extra.vt.body) loadExtras();
    render();
    if (state.detail && !state.context && liveOn() && !isS4(state.detail)) void loadContext(state.detail, state.selected);
  });
  // Esc closes the selected signal (Practice signals tab shown; not while typing, a dialog or menu is open).
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented || (!state.selected && !pick) || typing()) return;
    if (document.getElementById("of-tab-practice")?.getAttribute("aria-selected") !== "true" || root.closest("[hidden]")) return;
    if (document.querySelector("dialog[open], details.chart-menu[open]")) return;
    deselect();
  });
  const details = document.getElementById("practice-menu");
  details?.addEventListener("toggle", () => { if (details.open) renderMenu(); });
  document.addEventListener("click", (event) => { if (details?.open && !details.contains(event.target)) details.open = false; });
  // U2: a minute after each 15m close, while the panel is in use and the page visible.
  // Hidden: nothing is read; on return, one read if a close passed meanwhile.
  let closeTimer = null;
  const scheduleClose = () => {
    clearTimeout(closeTimer);
    // (+1 s: a timer that fires a moment early never schedules the same close twice)
    const at = nextClose(now() - AFTER_CLOSE_MS + 1000, 15) + AFTER_CLOSE_MS;
    closeTimer = setTimeout(() => {
      if (document.visibilityState === "visible") {
        if (started && inUse()) void refresh(true);
        else if (listRead && chart()?.market === "usdm") void loadList(true); // the chip's list only
      }
      scheduleClose();
    }, Math.max(1000, at - now()));
  };
  scheduleClose();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible" || !started || !inUse()) return;
    const lastClose = nextClose(now() - AFTER_CLOSE_MS, 15) - 15 * 60_000 + AFTER_CLOSE_MS;
    if (lastRead === null || lastRead < lastClose) void refresh(true);
  });
  // An entry time that has come hides its signal at once, not only at the next read.
  let looked = now();
  const entryCame = () => {
    const [from, to] = [looked, now()];
    const came = (extra.paper.body?.today.signals ?? []).some((row) => Date.parse(row.entry_at) > from && Date.parse(row.entry_at) <= to);
    looked = to;
    if (!came) return;
    paint(true);
    if (onChart) onChange();
  };
  const timer = setInterval(() => {
    tick();
    if (started && onScreen() && now() - extra.paper.at >= PAPER_EVERY_MS) void loadExtra("paper");
  }, TICK_MS);
  const entryTimer = setInterval(entryCame, 1_000);
  const flowTimer = setInterval(() => {
    if (!started || !onScreen()) return;
    if (!flowMissing(flow.error) || now() - flow.at >= FLOW_AGAIN_MS) void loadFlow();
    updateFlow(); // the time left, and an answer that has grown old
  }, FLOW_EVERY_MS);
  const panel = {
    refresh,
    chartChanged,
    // #516 signal profile: the chart's candles changed; redraw only the card's profile section.
    profileChanged: () => { if (state.detail) root.querySelector('[data-control="practice-signal-profile"]')?.replaceWith(profileSection(state.detail)); },
    body: () => state.body,
    settings: () => settings,
    // #516 chart views: set the existing chart toggles (boxes, levels, signal profile) as the menu does.
    setSettings: (next) => { save({ ...settings, ...next }); renderMenu(); if (settings.boxes) start(); },
    selected: () => state.selected,
    // #516 full signal pages: the paper signal to draw on the Single chart, asked anew at every drawing. null: none, or not allowed now.
    chartPlan: () => planOf(onChart),
    removeFromChart: () => { onChart = null; onChange(); },
    // The badge of a paper signal on the Single chart opens its page; gold's page is that of its signal.
    openPaper(key) {
      const item = itemOf(key);
      if (!item) return;
      if (item.list === "flow") { this.openFlow(item); return; }
      if (item.list === "practice") { this.open(key); return; }
      document.getElementById("of-tab-practice")?.click();
      const { filter } = settings;
      if (!fits(item, filter)) save({ ...settings, filter: { ...filter, show: "ALL", list: chosenLists(filter.list).includes(item.list) && [item.strategy, item.list, ""].includes(filter.list) ? filter.list : "" } });
      openPaper(key);
      document.getElementById("of-research")?.scrollIntoView({ block: "start", behavior: "smooth" });
    },
    // An order-flow signal, under a filter, hours and group in which its card is listed.
    openFlow(item) {
      document.getElementById("of-tab-practice")?.click();
      const { filter } = settings;
      const listed = filter.list ? isFlowChoice(filter.list) : item.group === "WITH_ORDER_FLOW";
      if (!listed || !fits(item, filter)) {
        const other = (name) => (filter[name] && filter[name] !== item[name] ? "" : filter[name]);
        save({ ...settings, filter: { ...filter, show: "ALL", list: listed && ["", "flow", item.strategy].includes(filter.list) ? filter.list : "flow", coin: other("coin"), timeframe: other("timeframe") } });
      }
      if (!item.inHours) flow.hours = "all";
      if (item.group === "PRICE_PATTERN_ONLY") flow.priceOnly = true;
      openPaper(item.key);
      document.getElementById("of-research")?.scrollIntoView({ block: "start", behavior: "smooth" });
    },
    open: (id) => {
      document.getElementById("of-tab-practice")?.click();
      // A closed signal opened from the chart is listed, not hidden by "Active".
      const item = state.body?.items?.find((entry) => entry.signal_id === id);
      const { filter } = settings;
      if (item && !fits(practiceItem(item), filter)) save({ ...settings, filter: { ...filter, show: "ALL", list: chosenLists(filter.list).includes("practice") && [item.setup, "practice", ""].includes(filter.list) ? filter.list : "" } });
      open(id);
      document.getElementById("of-research")?.scrollIntoView({ block: "start", behavior: "smooth" });
    },
    stop: () => { clearInterval(timer); clearInterval(entryTimer); clearInterval(flowTimer); clearTimeout(closeTimer); },
  };
  // A card of the Paper record asked for its signal's page: opened at once, or when the list has been read.
  wantedPage = takePaperPage(document, (key) => {
    document.getElementById("of-tab-practice")?.click();
    if (!itemOf(key)) { void loadExtra("paper"); return false; }
    panel.openPaper(key);
    landOn(document, () => root.querySelector(".ps-detail"));
    return true;
  });
  return panel;
}
