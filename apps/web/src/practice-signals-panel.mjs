// Practice signals panel (#516 owner-answer:beginner-signals-design): a new
// "Practice signals" tab in the research panel and a "Signals on chart" chart
// menu. Add-only: no existing panel, tab or control changes. Reads
// /api/research/practice-signals (#760); the one write is a decision, sent
// only from an explicit Follow / Paper only / Skip click. Never an order.
import {
  CHOICES, PART_NAMES, PRACTICE_SETUPS, PRACTICE_TIMEFRAMES, ago, chartCoverage, contextCandles, decimal, engineNote, isActive, isS4, labelTone,
  listItems, loadPractice, notServed, outcomeText, practiceApi, recordRow, savePractice, starsView, statusText,
} from "./practice-signals.mjs";

const SVG_NS = "http://www.w3.org/2000/svg";
const REFRESH_MS = 60_000;

export function mountPracticeSignals({ document, fetcher = globalThis.fetch.bind(globalThis), storage = globalThis.localStorage, chart = () => null, onChange = () => {}, now = () => Date.now(), liveOn = () => false }) {
  const root = document.getElementById("practice-signals");
  const menu = document.getElementById("practice-menu-panel");
  if (!root) return null;
  const api = practiceApi(fetcher);
  let settings = loadPractice(storage);
  const state = { body: null, error: null, record: null, recordError: null, watching: null, watchingError: null, selected: null, detail: null, detailError: null, busy: false, decisionError: null, reason: "", context: null };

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
  const save = (next) => { settings = next; savePractice(storage, settings); };

  // ---- loading ----
  async function loadList() {
    try {
      state.body = await api.list(settings.filter);
      state.error = null;
    } catch (error) {
      state.error = error;
      state.body = null;
    }
    render();
    onChange();
  }
  async function loadSide() {
    const [record, watching] = await Promise.allSettled([api.trackRecord(), api.watching()]);
    state.record = record.status === "fulfilled" ? record.value : null;
    state.recordError = record.status === "rejected" ? record.reason : null;
    state.watching = watching.status === "fulfilled" ? watching.value : null;
    state.watchingError = watching.status === "rejected" ? watching.reason : null;
    render();
  }
  async function loadDetail() {
    const id = state.selected;
    if (!id) return;
    try {
      const body = await api.detail(id, settings.account, settings.risk);
      if (state.selected !== id) return;
      state.detail = body.signal;
      state.detailError = null;
      state.context = null;
      // More candles around the signal for its mini chart: Binance public
      // candles, only while the live view is on (display only, not evidence).
      if (liveOn() && !isS4(body.signal)) void loadContext(body.signal, id);
    } catch (error) {
      if (state.selected !== id) return;
      state.detail = null;
      state.detailError = error;
    }
    render();
  }
  async function loadContext(signal, id) {
    const candles = await contextCandles(fetcher, signal, now());
    if (state.selected !== id || !candles) return;
    state.context = candles;
    render();
  }
  const refresh = async () => { await loadList(); void loadSide(); if (state.selected) void loadDetail(); };

  function open(id) {
    state.selected = id;
    state.detail = null;
    state.detailError = null;
    state.decisionError = null;
    state.reason = "";
    render();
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
    const coins = state.body?.coins ?? [];
    bar.append(
      select("coin", "Coin", [["", "All coins"], ...coins.map((coin) => [coin, coin])], settings.filter.coin, (v) => ({ ...settings.filter, coin: v })),
      select("timeframe", "Timeframe", [["", "All timeframes"], ...PRACTICE_TIMEFRAMES.map((tf) => [tf, tf])], settings.filter.timeframe, (v) => ({ ...settings.filter, timeframe: v })),
      select("stars", "Minimum stars", [["0", "Any ★"], ...[1, 2, 3, 4, 5].map((n) => [String(n), `Min ★${n}`])], settings.filter.minStars, (v) => ({ ...settings.filter, minStars: Number(v) })),
    );
    const show = el("div", null, "segmented ps-show", { role: "group", "aria-label": "Show" });
    for (const [value, text] of [["ACTIVE", "Active"], ["CLOSED", "Closed"], ["ALL", "All"]]) {
      const button = el("button", text, null, { type: "button", "data-show": value, "aria-pressed": String(settings.filter.show === value) });
      button.addEventListener("click", () => { save({ ...settings, filter: { ...settings.filter, show: value } }); render(); });
      show.append(button);
    }
    bar.append(show);
    return bar;
  }

  function card(item) {
    const selected = item.signal_id === state.selected;
    const box = el("button", null, `ps-card${selected ? " is-selected" : ""}${isActive(item) ? "" : " is-closed"}`, { type: "button", "data-signal-id": item.signal_id, "aria-pressed": String(selected) });
    const head = el("span", null, "ps-card-head");
    head.append(el("b", `${item.coin} PERP`), el("span", item.timeframe, "ps-muted"), el("span", item.side, `ps-side ps-side-${String(item.side).toLowerCase()}`), el("span", null, "ps-grow"), stars(item.stars, item.stars_note));
    const plan = item.plan ?? {};
    const costs = item.costs ?? {};
    const grid = el("span", null, "ps-card-grid");
    const cell = (name, value, tone) => { const c = el("span", null, "ps-cell"); c.append(el("span", name, "ps-muted"), el("b", value ?? "—", tone)); return c; };
    grid.append(
      cell("entry", plan.entry), cell("stop", plan.stop, "ps-stop"), cell("target", plan.target ?? plan.target_text, "ps-target"),
      cell("R:R · cost", `${plan.reward_to_risk ?? "—"} · ${decimal(costs.share_of_risk_percent) ? `${costs.share_of_risk_percent}%` : `${costs.round_trip_percent ?? "—"}% rt`}`),
    );
    const foot = el("span", null, "ps-card-foot");
    foot.append(label(item.label), el("span", isActive(item) ? statusText(item.status) : outcomeText(item) ?? statusText(item.status), "ps-muted"), el("span", null, "ps-grow"), el("span", ago(item.created_at, now()), "ps-muted"));
    box.append(head, el("span", `${item.setup} · ${item.setup_name}`, "ps-card-setup"), grid, foot);
    if (item.decision) box.append(el("span", `My decision: ${choiceText(item.decision.choice)}`, "ps-card-decision"));
    box.addEventListener("click", () => open(item.signal_id));
    return box;
  }

  function watchingBox() {
    const box = el("div", null, "ps-watching");
    const items = state.watching?.items ?? [];
    box.append(el("b", `Watching, no signal yet (${items.length})`));
    if (state.watchingError) { box.append(el("p", `Not available: ${state.watchingError.message}`, "ps-muted")); return box; }
    if (!state.watching) { box.append(el("p", "Reading…", "ps-muted")); return box; }
    // No signal selected: the list is shown as a table in the centre, so here it is only its count.
    if (!state.selected) {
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
    const asOf = typeof state.watching.as_of === "string" ? `${state.watching.as_of.slice(11, 16)} UTC` : "—";
    if (state.watching.stale) box.append(el("p", "Not up to date: the last look is older than two 15m closes.", "ps-warn"));
    if (items.length) {
      const table = el("table", null, "ps-table");
      const header = el("tr");
      for (const name of ["Coin", "Level", "Level price", "Price now", "Distance", "Could set up", "Updated"]) header.append(el("th", name, null, { scope: "col" }));
      const thead = el("thead");
      thead.append(header);
      const tbody = el("tbody");
      for (const item of items) {
        const where = item.price_is === "AT" ? "at the level" : item.price_is === "ABOVE" ? "above" : "below";
        const side = item.could_set_up ? el("span", item.could_set_up, `ps-side ps-side-${String(item.could_set_up).toLowerCase()}`) : el("span", "—", "ps-muted");
        const row = el("tr", null, null, { "data-coin": item.coin });
        const cell = (content, className) => { const td = el("td", typeof content === "string" ? content : null, className); if (typeof content !== "string") td.append(content); return td; };
        row.append(cell(item.coin), cell(item.level_text ?? item.level_name ?? "—"), cell(item.level_price ?? "—", "ps-num"), cell(item.price ?? "—", "ps-num"),
          cell(`${item.distance_percent ?? "—"}% ${where}`, "ps-num"), cell(side), cell(asOf, "ps-muted"));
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
    const column = el("section", null, "ps-col ps-list", { "aria-label": "Practice signals list" });
    const head = el("div", null, "ps-head");
    const updated = state.body?.engine?.updated_at ? ` · updated ${state.body.engine.updated_at.slice(11, 16)} UTC` : "";
    head.append(el("h3", "Signals", "ps-title"), el("span", `${state.body ? `${state.body.coins?.length ?? 0} coins` : ""}${updated}`, "ps-muted"));
    column.append(head);
    if (state.error) {
      const text = notServed(state.error)
        ? "Practice signals are not served by the running API yet: it was started before #760. They appear after the API is rebuilt (owner action)."
        : `Practice signals could not be read: ${state.error.message}`;
      column.append(el("p", text, "ps-state", { "data-state": notServed(state.error) ? "not-served" : "error" }));
      return column;
    }
    if (!state.body) { column.append(el("p", "Reading practice signals…", "ps-state", { "data-state": "loading" })); return column; }
    const engine = engineNote(state.body);
    if (engine) column.append(el("p", engine, "ps-state ps-warn", { "data-state": "engine-off" }));
    if (state.body.s4_status === "UNAVAILABLE") column.append(el("p", "S4 (gold EMA cross) could not be read; it is left out, nothing is guessed.", "ps-muted"));
    const coverage = chartCoverage(state.body, chart());
    if (!coverage.evaluated && coverage.text) column.append(el("p", `This chart: ${coverage.text}`, "ps-muted", { "data-state": "coin-not-evaluated" }));
    column.append(filters());
    const items = listItems(state.body, settings.filter.show);
    if (!items.length) {
      column.append(el("p", settings.filter.show === "ACTIVE"
        ? "No active practice signal right now. Most watched levels never become a signal, because of the cost rule."
        : "No practice signal matches these filters yet.", "ps-state", { "data-state": "empty" }));
    }
    const list = el("div", null, "ps-cards");
    for (const item of items) list.append(card(item));
    column.append(list, watchingBox(), el("p", state.body.notice ?? "", "ps-notice"));
    return column;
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
    const merged = new Map((state.context ?? []).filter(ok).map((c) => [Date.parse(c.open_time), c]));
    for (const c of stored) merged.set(Date.parse(c.open_time), c); // the signal's own candles win
    const all = [...merged.entries()].sort((a, b) => a[0] - b[0]).map(([, c]) => c);
    const lines = [["target", plan.target, "ps-mc-target"], ["entry", plan.entry, "ps-mc-entry"], ["stop", plan.stop, "ps-mc-stop"]].filter(([, v]) => decimal(v));
    if (!all.length || !lines.length) { holder.replaceChildren(el("p", "No stored candles to draw for this signal.", "ps-muted")); return; }
    const W = Math.max(320, Math.round(holder.clientWidth || 600));
    const H = 230; const pad = 14; const gutter = 130; const right = W - gutter;
    const slot = 9; // px per candle: the window fills the width when there are enough candles
    const shown = all.slice(-Math.max(stored.length, Math.floor((right - 10) / slot)));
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
      text.textContent = `${name} ${value}`;
      box.append(text);
    }
    if (signal.level && decimal(signal.level.price)) {
      const text = svg("text", { x: 12, y: y(signal.level.price) - 4, class: "ps-mc-level-label" });
      text.textContent = `level ${signal.level.price}`;
      box.append(svg("line", { x1: 10, x2: right, y1: y(signal.level.price), y2: y(signal.level.price), class: "ps-mc-level" }), text);
    }
    const note = state.context
      ? "Outlined: the signal's stored candles. The others are Binance public candles (live view on): display only, not evidence."
      : "The signal's stored candles. Turn on the live view for more candles around it (Binance public candles, display only).";
    holder.replaceChildren(box, el("p", note, "ps-muted ps-mc-note"));
  }

  function choiceText(choice) { return CHOICES.find(([value]) => value === choice)?.[1] ?? choice; }

  function detailColumns() {
    const middle = el("section", null, "ps-col ps-detail", { "aria-label": "Selected signal" });
    const side = el("section", null, "ps-col ps-side-col", { "aria-label": "Strength, sizing and decision" });
    if (!state.selected) {
      middle.append(el("p", "Select a signal to see its plan, the reasons for its stars and a safe size.", "ps-state", { "data-state": "none-selected" }), watchingTable());
      return [middle, side];
    }
    if (state.detailError) { middle.append(el("p", `This signal could not be read: ${state.detailError.message}`, "ps-state", { "data-state": "error" })); return [middle, side]; }
    const s = state.detail;
    if (!s) { middle.append(el("p", "Reading the signal…", "ps-state", { "data-state": "loading" })); return [middle, side]; }
    const head = el("div", null, "ps-head");
    head.append(el("h3", `${s.coin} PERP · ${s.timeframe} · ${s.setup} ${s.setup_name}`, "ps-title"), label(s.label));
    middle.append(head, el("p", `${s.side} · ${statusText(s.status)}${s.outcome ? ` · ${outcomeText(s)}` : ""} · signal candle closed ${String(s.candle_close_time).replace("T", " ").slice(0, 16)} UTC`, "ps-muted"));
    if (isS4(s)) {
      middle.append(el("p", s.stars_note ?? "Not scored.", "ps-muted"),
        el("p", `Entry ${s.plan?.entry ?? "—"} · stop ${s.plan?.stop ?? "—"} · ${s.plan?.target_text ?? "exit by rule"} · costs ${s.costs?.round_trip_percent ?? "—"}% round trip (funding included).`),
        el("p", s.decision_note ?? "Use the existing Record my decision for this signal.", "ps-warn"));
      return [middle, side];
    }
    middle.append(miniChart(s));
    const words = s.words ?? {};
    const plain = el("div", null, "ps-words");
    plain.append(el("h4", "What is happening (plain words)"), el("p", words.what_is_happening ?? "—"));
    plain.append(el("h4", "The plan"));
    const plan = el("div", null, "ps-plan");
    const planCell = (name, value, note, cls) => { const c = el("div", null, `ps-plan-cell ${cls}`); c.append(el("span", name), el("b", value ?? "—"), el("span", note ?? "", "ps-muted")); return c; };
    plan.append(planCell("Entry", s.plan?.entry, words.entry, ""), planCell("Stop", s.plan?.stop, words.stop, "ps-plan-stop"), planCell("Target", s.plan?.target, words.target, "ps-plan-target"));
    plain.append(plan, el("p", null, "ps-cancel"));
    plain.lastChild.append(el("b", "The signal is cancelled if "), document.createTextNode(`${words.cancelled_if ?? "—"}.`));
    if (words.time_exit) plain.append(el("p", `Time exit: ${words.time_exit}.`, "ps-muted"));
    for (const reason of words.not_full_marks ?? []) plain.append(el("p", reason, "ps-warn"));
    for (const note of words.levels_not_available ?? []) plain.append(el("p", note, "ps-muted"));
    middle.append(plain);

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
      add("Win if target hit (after costs)", `${Number(z.win_if_target) > 0 ? "+" : ""}${z.win_if_target} USDT`, "ps-target");
      add("Position ÷ account", `${z.position_to_account}×${Number(z.position_to_account) > 1 ? " (needs leverage)" : " (no leverage needed)"}`);
      sizing.append(rows, el("p", `Size = risk ÷ (stop ${z.stop_percent}% + round-trip cost ${z.round_trip_cost_percent}%). Left out: ${(z.left_out ?? []).join(", ")}. ${z.note ?? ""}`, "ps-muted"));
    }

    // Decision: recorded before the outcome is known.
    const decision = el("div", null, "ps-box ps-decision");
    const dHead = el("div", null, "ps-head");
    dHead.append(el("h4", "My decision"), el("span", "· recorded before the outcome is known", "ps-muted"));
    decision.append(dHead);
    if (s.decision) decision.append(el("p", `Recorded: ${choiceText(s.decision.choice)} at ${String(s.decision.decided_at).replace("T", " ").slice(0, 16)} UTC${s.decision.reason ? ` — "${s.decision.reason}"` : ""}`, "ps-recorded"));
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

  function recordSection() {
    const box = el("section", null, "ps-record", { "aria-label": "Track record" });
    box.append(el("h3", "How have these signals done? (real outcomes, after costs)", "ps-title"));
    if (state.recordError) { box.append(el("p", `Not available: ${state.recordError.message}`, "ps-muted")); return box; }
    if (!state.record) { box.append(el("p", "Reading…", "ps-muted")); return box; }
    const table = (headers, rows) => {
      const t = el("table", null, "ps-table");
      const head = el("tr");
      for (const h of headers) head.append(el("th", h, null, { scope: "col" }));
      t.append(el("thead"));
      t.firstChild.append(head);
      const body = el("tbody");
      for (const cells of rows) { const tr = el("tr"); for (const c of cells) tr.append(c instanceof Node ? (() => { const td = el("td"); td.append(c); return td; })() : el("td", c)); body.append(tr); }
      t.append(body);
      return t;
    };
    const grid = el("div", null, "ps-record-grid");
    grid.append(table(["Setup", "Label", "Signals", "Open", "Cancelled", "Won (95% range)", "Avg after costs", ""],
      (state.record.by_setup ?? []).map((row) => { const r = recordRow(row); return [`${row.setup} ${row.setup_name}`, label(row.label), String(r.signals), String(r.open), String(r.cancelled), r.won, r.average, r.judgement]; })));
    grid.append(table(["Stars", "Closed", "Won (95% range)", "Avg after costs", ""],
      (state.record.by_stars ?? []).map((row) => { const r = recordRow(row); return [stars(row.stars), String(r.n), r.won, r.average, r.judgement]; })));
    box.append(grid);
    for (const note of state.record.notes ?? []) box.append(el("p", note, "ps-muted"));
    return box;
  }

  function render() {
    const [middle, side] = detailColumns();
    const grid = el("div", null, "ps-grid");
    // No signal selected: the right column has nothing to show, so the centre (the watching table) takes its width too.
    if (state.selected) grid.append(listColumn(), middle, side);
    else { middle.classList.add("is-wide"); grid.append(listColumn(), middle); }
    root.replaceChildren(grid, recordSection());
    for (const holder of root.querySelectorAll(".ps-minichart-holder")) drawMini(holder);
    renderMenu();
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
      lastWidth = width;
      for (const holder of root.querySelectorAll(".ps-minichart-holder")) drawMini(holder);
    });
    resized.observe(root);
  }
  // The chart's coin and timeframe change outside this panel: read them again when it is shown.
  document.getElementById("of-tab-practice")?.addEventListener("click", () => {
    if (!started) { start(); return; }
    render();
    if (state.detail && !state.context && liveOn() && !isS4(state.detail)) void loadContext(state.detail, state.selected);
  });
  const details = document.getElementById("practice-menu");
  details?.addEventListener("toggle", () => { if (details.open) renderMenu(); });
  document.addEventListener("click", (event) => { if (details?.open && !details.contains(event.target)) details.open = false; });
  const timer = setInterval(() => { if (started && inUse() && document.visibilityState === "visible") void loadList(); }, REFRESH_MS);
  return {
    refresh,
    body: () => state.body,
    settings: () => settings,
    open: (id) => {
      document.getElementById("of-tab-practice")?.click();
      // A closed signal opened from the chart is listed, not hidden by "Active".
      const item = state.body?.items?.find((entry) => entry.signal_id === id);
      if (item && !isActive(item) && settings.filter.show === "ACTIVE") save({ ...settings, filter: { ...settings.filter, show: "ALL" } });
      open(id);
      document.getElementById("of-research")?.scrollIntoView({ block: "start", behavior: "smooth" });
    },
    stop: () => clearInterval(timer),
  };
}
