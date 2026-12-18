// UF3 Signals panel: the first tab of the Order-flow desk's research panel.
// Reads GET /api/signals (with the filters shown) and GET /api/signals/{id}
// for a record's evidence. Actionable and research signals are separate;
// NO_TRADE and its reason codes show when nothing qualifies. Off until the
// owner turns SIGNALS on. Read-only: no order path, levels are SIMULATED.
// The chosen signal's position (GET /api/signals/{id}/position, #733) is
// listed here and handed to the chart as its position box (onPosition).
import { positionRows, positionView, chartHint } from "./signal-box.mjs";
import { readSignal, readSignalPosition, readSignals, SIGNAL_STAGES, SIGNAL_TIMEFRAMES } from "./signals-api.mjs";
import { evidenceView, signalsView } from "./signals-view.mjs";
import { stamp, stampView } from "./freshness.mjs";
import { afterEachClose } from "./close-rereads.mjs";

export function mountSignalsPanel({ document, state, setSignals, fetcher = globalThis.fetch, onPosition = () => {} }) {
  const $ = (id) => document.getElementById(id);
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const root = $("of-signals");
  let readAt = null;
  let staleReason = null;
  let page = null;
  let error = null;
  let loadedKey = null;
  let loading = false;
  let selectedId = null;
  let detail = null;
  let request = 0;
  const filters = { market: "", scope: "all", timeframe: "", stage: "" };

  const currentSymbol = () => {
    const { selected, symbols } = state();
    return symbols.find((item) => item.instrument_id === selected.instrumentId)?.symbol ?? null;
  };
  const query = () => ({
    market: filters.market || undefined,
    symbol: filters.scope === "symbol" ? currentSymbol() ?? undefined : undefined,
    timeframe: filters.timeframe || undefined,
    stage: filters.stage || undefined,
  });

  // background (U3 re-read after a close): no loading state in between, and a failure
  // keeps the list shown, marked stale with the reason (fail-closed, never blanked).
  const load = async (force = false, background = false) => {
    const filter = query();
    const key = JSON.stringify(filter);
    if (!force && key === loadedKey) return;
    loadedKey = key;
    const mine = ++request;
    if (background && page) {
      try {
        const response = await readSignals(fetcher, filter);
        if (mine !== request) return;
        page = response;
        readAt = Date.now();
        staleReason = null;
      } catch (failure) {
        if (mine !== request) return;
        staleReason = `the re-read failed (${failure.message}); showing the earlier read`;
      }
      render();
      return;
    }
    staleReason = null;
    loading = true;
    error = null;
    render();
    try {
      const response = await readSignals(fetcher, filter);
      if (mine !== request) return;
      page = response;
      readAt = Date.now();
    } catch (failure) {
      if (mine !== request) return;
      page = null;
      error = failure.message;
    }
    loading = false;
    render();
  };

  const openEvidence = async (id) => {
    selectedId = id;
    detail = { loading: true };
    onPosition(null);
    render();
    const position = readSignalPosition(fetcher, id).then((body) => positionView(body, id), (failure) => ({ error: `Position unavailable — ${failure.message}` }));
    try {
      const signal = await readSignal(fetcher, id);
      if (selectedId !== id) return;
      detail = { view: evidenceView(signal), position: { loading: true } };
    } catch (failure) {
      if (selectedId !== id) return;
      detail = { error: failure.message };
    }
    render();
    if (detail.view) {
      const view = await position;
      if (selectedId !== id || !detail.view) return;
      detail = { ...detail, position: view };
      onPosition(view.error ? null : view);
      render();
    }
    $("signal-evidence")?.focus({ preventScroll: true });
  };

  const select = (id, label, options, value) => {
    const wrap = node("label", `${label} `, "signal-filter");
    const input = node("select");
    input.id = id;
    for (const [optionValue, text] of options) {
      const option = node("option", text);
      option.value = optionValue;
      input.append(option);
    }
    input.value = value;
    wrap.append(input);
    return { wrap, input };
  };

  const table = (rows, caption, emptyText) => {
    const box = node("div", undefined, "signal-table-wrap");
    if (!rows.length) {
      box.append(node("p", emptyText, "card-note"));
      return box;
    }
    const element = node("table", undefined, "signal-table");
    element.append(node("caption", caption, "visually-hidden"));
    const head = node("tr");
    for (const title of ["Strategy", "Symbol · timeframe", "Side", "Stage", "Reason", "Candle close"]) {
      const th = node("th", title);
      th.scope = "col";
      head.append(th);
    }
    const thead = node("thead");
    thead.append(head);
    const body = node("tbody");
    for (const row of rows) {
      const tr = node("tr");
      tr.dataset.signalId = row.id;
      tr.setAttribute("aria-selected", String(row.id === selectedId));
      const open = node("button", row.strategy, "signal-open");
      open.type = "button";
      open.dataset.signalId = row.id;
      open.setAttribute("aria-label", `Show evidence: ${row.strategy}, ${row.symbol}, ${row.side}, ${row.stage}`);
      open.addEventListener("click", () => { void openEvidence(row.id); });
      const first = node("td");
      first.append(open);
      const side = node("td", row.side, "signal-side");
      side.dataset.side = row.side;
      tr.append(first, node("td", `${row.symbol} (${row.market})`), side, node("td", row.stage), node("td", row.reason, "signal-reason"), node("td", row.close));
      tr.addEventListener("click", (event) => { if (event.target === tr || event.target.tagName === "TD") void openEvidence(row.id); });
      body.append(tr);
    }
    element.append(thead, body);
    box.append(element);
    return box;
  };

  const fieldList = (pairs) => {
    const list = node("dl", undefined, "signal-fields");
    for (const [label, value] of pairs) list.append(node("dt", label), node("dd", value));
    return list;
  };

  const renderEvidence = () => {
    const aside = node("aside", undefined, "signal-evidence");
    aside.id = "signal-evidence";
    aside.tabIndex = -1;
    aside.setAttribute("aria-label", "Signal evidence");
    aside.setAttribute("aria-live", "polite");
    if (!detail) {
      aside.append(node("p", "Choose a signal to see its evidence: strategy and digest, stage, reasons, dataset and snapshot, indicator values and SIMULATED levels.", "card-note"));
      return aside;
    }
    if (detail.loading) { aside.append(node("p", "Reading the signal's evidence…", "card-note")); return aside; }
    if (detail.error) { aside.append(node("p", detail.error, "error-text")); return aside; }
    const view = detail.view;
    if (view.error) { aside.append(node("p", view.error, "error-text")); return aside; }
    const label = node("span", view.label, "readiness-badge");
    label.dataset.tone = view.label === "ACTIONABLE_SIMULATED" ? "live" : "research";
    aside.append(node("h3", view.title), label, fieldList(view.strategy), fieldList(view.data));
    aside.append(node("h4", "Indicator values on the signal candle"));
    aside.append(view.indicators?.length ? fieldList(view.indicators) : node("p", "No indicator values recorded.", "card-note"));
    aside.append(node("h4", "SIMULATED levels — not an order"), fieldList(view.simulated), node("p", view.costs, "card-note"), fieldList(view.record));
    aside.append(renderPosition(detail.position));
    return aside;
  };

  // The position view (#733): what the frozen rule did after this signal.
  const renderPosition = (position) => {
    const section = node("section", undefined, "signal-position");
    section.id = "signal-position";
    section.append(node("h4", "Position — SIMULATED, RESEARCH — not an order"));
    if (!position || position.loading) { section.append(node("p", "Reading the signal's position…", "card-note")); return section; }
    if (position.error) { section.append(node("p", position.error, "error-text")); return section; }
    const status = node("p", `${position.notice} · ${position.stage}`, "signal-position-notice");
    section.append(status, fieldList(positionRows(position)), node("p", chartHint(position), "card-note signal-position-hint"));
    const expectations = position.expectations;
    section.append(node("h4", "Tested expectations"));
    if (expectations.available) {
      section.append(fieldList(expectations.rows));
      if (expectations.source) {
        const link = node("a", "Ledger source", "signal-position-source");
        link.href = expectations.source;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        section.append(link);
      }
    } else section.append(node("p", expectations.text, "card-note signal-expectations-unavailable"));
    if (expectations.label) section.append(node("p", expectations.label, "card-note"));
    return section;
  };

  // Re-rendering keeps keyboard focus on the control that had it.
  function render() {
    const focused = document.activeElement?.id;
    draw();
    if (focused && root.contains(document.getElementById(focused))) document.getElementById(focused).focus({ preventScroll: true });
  }

  function draw() {
    const { preferences } = state();
    root.replaceChildren();
    const head = node("div", undefined, "signals-head");
    if (!preferences.signals) {
      const off = node("p", "SIGNALS is off. Signals stay off until you turn them on; they are research evidence, never an order.", "card-note");
      const on = node("button", "Turn on SIGNALS", "ghost-button");
      on.type = "button";
      on.id = "signals-turn-on";
      on.addEventListener("click", () => setSignals(true));
      head.append(off, on);
      root.append(head);
      return;
    }
    const symbol = currentSymbol();
    const controls = node("div", undefined, "signal-filters");
    const marketSelect = select("signal-filter-market", "Market", [["", "All"], ["spot", "Spot"], ["usdm", "USDⓈ-M"]], filters.market);
    const scopeSelect = select("signal-filter-scope", "Symbol", [["all", "All symbols"], ["symbol", symbol ? `This chart (${symbol})` : "This chart"]], filters.scope);
    const timeframeSelect = select("signal-filter-timeframe", "Timeframe", [["", "All"], ...SIGNAL_TIMEFRAMES.map((id) => [id, id])], filters.timeframe);
    const stageSelect = select("signal-filter-stage", "Stage", [["", "All"], ...SIGNAL_STAGES.map((id) => [id, id])], filters.stage);
    for (const [key, item] of [["market", marketSelect], ["scope", scopeSelect], ["timeframe", timeframeSelect], ["stage", stageSelect]]) {
      item.input.addEventListener("change", () => { filters[key] = item.input.value; void load(); });
      controls.append(item.wrap);
    }
    const again = node("button", "Read again", "ghost-button");
    again.type = "button";
    again.id = "signals-reload";
    again.addEventListener("click", () => { void load(true); });
    controls.append(again);
    head.append(controls);
    const status = node("p", "", "card-note signals-status");
    status.id = "signals-status";
    status.setAttribute("role", "status");
    head.append(status);
    root.append(head);
    if (loading && !page) { status.textContent = "Reading signals…"; return; }
    if (error) {
      status.textContent = `Signals unavailable — ${error} No signal is shown.`;
      status.dataset.state = "error";
      return;
    }
    if (!page) return;
    const view = signalsView(page);
    status.textContent = `${page.label ?? "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER"} · latest per strategy, market, symbol and timeframe${loading ? " · refreshing…" : ""}`;
    if (view.notice) {
      const notice = node("p", view.notice, "signals-incomplete");
      notice.id = "signals-incomplete";
      notice.setAttribute("role", "note");
      root.append(notice);
    }
    if (view.withheld) root.append(node("p", `${view.withheld} record${view.withheld === 1 ? "" : "s"} failed validation and ${view.withheld === 1 ? "is" : "are"} not shown.`, "error-text"));
    const layout = node("div", undefined, "signals-layout");
    const lists = node("div", undefined, "signals-lists");
    const actionable = node("section", undefined, "signals-section signals-actionable");
    actionable.id = "signals-actionable";
    actionable.setAttribute("aria-labelledby", "signals-actionable-heading");
    const title = node("h3", `Actionable (${view.actionable.length})`);
    title.id = "signals-actionable-heading";
    actionable.append(title);
    if (view.noTrade) {
      const box = node("div", undefined, "signals-notrade");
      box.id = "signals-notrade";
      // With a filter active, NO_TRADE is only about the filtered list.
      const filtered = Boolean(filters.market || filters.timeframe || filters.stage || filters.scope !== "all");
      box.append(node("strong", filtered ? `${view.noTrade.headline} for these filters` : view.noTrade.headline));
      if (view.noTrade.reasons.length) {
        const reasons = node("ul", undefined, "signal-reasons");
        for (const reason of view.noTrade.reasons) reasons.append(node("li", `${reason.code} × ${reason.count}`));
        box.append(reasons);
      } else {
        box.append(node("p", `No signal records${view.scanned === 0 ? " are stored yet" : " match these filters"}.`, "card-note"));
      }
      actionable.append(box);
    } else {
      actionable.append(table(view.actionable, "Actionable signals (SIMULATED)", ""));
    }
    const research = node("section", undefined, "signals-section");
    research.id = "signals-research";
    research.setAttribute("aria-labelledby", "signals-research-heading");
    const researchTitle = node("h3", `Research signals (${view.research.length})`);
    researchTitle.id = "signals-research-heading";
    research.append(researchTitle, table(view.research, "Research signals (not actionable)", "No research signals for these filters."));
    lists.append(actionable, research);
    layout.append(lists, renderEvidence());
    root.append(layout);
    // U1: when this list was read (the list serves no single time); re-read by Read again.
    if (readAt !== null) stamp(document, root, stampView({ readAt, stale: staleReason }));
  }

  // U3: the signal engine runs at each 4h and 1d close (+30 s), so the list is read
  // again a minute after each 4h close (1d closes are 4h closes too) while SIGNALS is on:
  // at once when the Signals tab is shown, otherwise when it is next shown.
  let behind = false;
  const shown = () => document.getElementById("of-tab-signals")?.getAttribute("aria-selected") === "true" && !document.getElementById("of-panel-signals")?.hidden;
  afterEachClose({ seconds: () => 4 * 3600, run: () => { if (!state().preferences.signals) return; if (shown()) void load(true, true); else behind = true; } });
  document.getElementById("of-tab-signals")?.addEventListener("click", () => { if (behind && state().preferences.signals) { behind = false; void load(true, true); } });

  return () => {
    const { preferences } = state();
    if (preferences.signals) void load();
    render();
  };
}
