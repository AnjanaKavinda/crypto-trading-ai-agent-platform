// Order-flow desk shell for the Charts tab (UI Bundle 3: UF1 + UF2).
// Toolbar: symbol picker, Spot | Futures, timeframes and chart type (#576),
// Order-flow and Strategy menus, Replay, Single | 3 panels, status chips.
// Below the chart: the research panel (evidence, data readiness, Record my
// decision) and the status bar. Real API data only; no order path anywhere.
import { badgeFor, READINESS, READINESS_STATUSES, readinessFor } from "./readiness.mjs";
import { CVD_RESETS, EXTRAS_NOTE, MIN_ROWS_CHOICES, RATIO_CHOICES } from "./orderflow-extras.mjs";
import { filterRows, GOLD_NOTE, PERP_NOTE, SYMBOL_VENUES, symbolButtonLabel, symbolRows, venueForMarket } from "./desk-symbols.mjs";
import { effectiveMinimised, loadLayout, loadPanelSizes, MIN_PANEL_SHARE, panelColumns, PANELS, panelState, resizePanels, saveLayout, savePanelSizes, toggleMinimisedFor } from "./desk-layout.mjs";
import { statusItems } from "./status-bar.mjs";
import { decisionNow, forwardSummary, strategyMenuItems } from "./desk-evidence.mjs";
import { flowPanelRows } from "./flow-panels.mjs";
import { timeframeLabel } from "./desk-state.mjs";
import { goldDataToText, orderFlowNote } from "./gold-data.mjs";
import { DESK_PERP_SYMBOLS, readDeskPerps } from "./futures-data.mjs";
import { researchAge, snapshotStale, snapshotsView, stamp, stampAfter, stampView } from "./freshness.mjs";

export function mountOrderFlowDesk({ document, desk, state, select, redraw, replay, live = null, panelBody = null, slotExtra = null, depth = null, extras = null, storage = globalThis.localStorage }) {
  const $ = (selector) => document.querySelector(selector);
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const badge = (status, text = badgeFor(status)) => {
    const el = node("span", text, "readiness-badge");
    el.dataset.tone = READINESS_STATUSES[status]?.tone ?? "blocked";
    return el;
  };
  const workspace = $("#charts-workspace");
  let gold = false;
  let perpSymbol = null;
  // #762: the added perpetuals (validated) from GET /api/research/futures/desk-perps; null until read or when it fails.
  let deskPerps = null;
  let venue = "spot";
  let watch = null;
  let stages = null;
  let verdicts = null;
  let verdictError = null;
  let layout = loadLayout(storage);
  let lastFuturesKey = null;
  const market = () => document.body.dataset.market === "futures" ? "futures" : "spot";
  const view = () => gold ? "gold" : market();

  // ---- Market switch (shared with the header switch via desk events) ----
  for (const button of document.querySelectorAll("#of-market [data-market]")) {
    // desk-shell dispatches desk:set-market; here only leave the gold view.
    button.addEventListener("click", () => {
      gold = false;
      refresh();
    });
  }
  document.addEventListener("desk:market", () => refresh());

  // ---- Symbol picker dialog ----
  const dialog = $("#symbol-dialog");
  const search = $("#symbol-search");
  const openPicker = async () => {
    // #713: the XAUUSDT perpetual is listed under Gold.
    venue = view() === "futures" && perpSymbol === "XAUUSDT" ? "gold" : venueForMarket(view());
    search.value = "";
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
    renderPicker();
    search.focus();
    const timeframe = state().selected.timeframe;
    // The added perpetuals are read with the watchlist; a failed read keeps the last good list (none at first).
    const perps = readDeskPerps().then((read) => { if (read) { deskPerps = read; renderPicker(); } }).catch(() => {});
    try {
      watch = await desk.watchlist(timeframe);
    } catch {
      watch = null;
    }
    renderPicker();
    await perps;
  };
  const closePicker = () => {
    if (dialog.open) dialog.close?.();
    dialog.removeAttribute("open");
    $("#symbol-button").focus({ preventScroll: true });
  };
  $("#symbol-button").addEventListener("click", () => { void openPicker(); });
  $("#symbol-close").addEventListener("click", closePicker);
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); closePicker(); });
  dialog.addEventListener("keydown", (event) => { if (event.key === "Escape") { event.preventDefault(); closePicker(); } });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) closePicker(); });
  search.addEventListener("input", () => renderPicker());
  const choose = (row) => {
    if (row.market === "gold") {
      gold = true;
      document.dispatchEvent(new CustomEvent("desk:set-market", { detail: { market: "spot" } }));
    } else {
      gold = false;
      perpSymbol = row.market === "futures" ? row.symbol : perpSymbol;
      document.dispatchEvent(new CustomEvent("desk:set-market", { detail: { market: row.market } }));
      if (row.market === "spot") select({ instrumentId: row.instrumentId });
    }
    closePicker();
    refresh();
  };
  function renderPicker() {
    const rows = symbolRows({ spotSymbols: state().symbols, watch, deskPerps });
    const tabs = $("#symbol-venues");
    tabs.replaceChildren(...SYMBOL_VENUES.map((item) => {
      const tab = node("button", item.label);
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.id = `symbol-venue-${item.id}`;
      tab.setAttribute("aria-selected", String(item.id === venue));
      tab.tabIndex = item.id === venue ? 0 : -1;
      tab.addEventListener("click", () => { venue = item.id; renderPicker(); $(`#symbol-venue-${venue}`).focus(); });
      return tab;
    }));
    const shown = filterRows(rows, venue, search.value);
    // U1: how old the prices are (Spot: the stored snapshots, oldest as_of; the other venues show no prices).
    const age = venue === "spot" && watch?.length ? snapshotsView(watch) : null;
    $("#symbol-count").textContent = `${shown.length} pair${shown.length === 1 ? "" : "s"}${age ? ` · prices ${age.text}` : ""}`;
    $("#symbol-count").title = age?.title ?? "";
    if (age) $("#symbol-count").dataset.state = age.state; else delete $("#symbol-count").dataset.state;
    const list = $("#symbol-rows");
    list.setAttribute("aria-labelledby", `symbol-venue-${venue}`);
    list.replaceChildren(...shown.map((row) => {
      const item = node("li");
      const button = node("button", undefined, "symbol-row");
      button.type = "button";
      button.dataset.symbolKey = row.key;
      const current = row.market === view() && (row.market === "gold" || row.market === "futures"
        ? row.market === "gold" || row.symbol === perpSymbol : row.instrumentId === state().selected.instrumentId);
      button.setAttribute("aria-current", String(current));
      const status = node("span", row.status, "symbol-status");
      status.dataset.status = row.venue;
      const price = node("span", row.price ?? "—", "symbol-price");
      if (row.exactPrice) price.title = `Exact last close ${row.exactPrice}`;
      const change = node("span", row.change ?? (row.price ? "—" : ""), `symbol-change${row.direction ? ` change-${row.direction}` : ""}`);
      button.append(node("strong", row.pair, "symbol-pair"), node("span", row.venueLabel, "symbol-venue"), status, price, change);
      if (row.note) button.append(node("span", row.note, "symbol-note"));
      button.setAttribute("aria-label", `${row.pair}, ${row.venueLabel}, ${row.status}${row.price ? `, last ${row.exactPrice}` : ""}${row.change ? `, 24h ${row.change}` : ""}${row.note ? `. ${row.note}` : ""}`);
      button.addEventListener("click", () => choose(row));
      item.append(button);
      return item;
    }));
    if (!shown.length) list.append(node("li", "No pair matches this search.", "card-note"));
  }
  $("#symbol-venues").addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const index = SYMBOL_VENUES.findIndex((item) => item.id === venue);
    venue = SYMBOL_VENUES[(index + (event.key === "ArrowRight" ? 1 : -1) + SYMBOL_VENUES.length) % SYMBOL_VENUES.length].id;
    renderPicker();
    $(`#symbol-venue-${venue}`).focus();
  });

  // ---- Toolbar menus (details/summary: keyboard and screen-reader friendly) ----
  const menus = [$("#order-flow-menu"), $("#strategy-menu")];
  for (const menu of menus) {
    menu.addEventListener("toggle", () => {
      if (menu.open) for (const other of menus) if (other !== menu) other.open = false;
      if (menu.id === "strategy-menu" && menu.open) void loadVerdicts();
    });
  }
  document.addEventListener("pointerdown", (event) => {
    for (const menu of menus) if (menu.open && !menu.contains(event.target)) menu.open = false;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const open = menus.find((menu) => menu.open);
    if (!open) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    open.open = false;
    open.querySelector("summary").focus();
  }, true);

  // Order-flow menu: the order-flow panels only. Green = validated data,
  // cyan = live view (display only), grey = needs data.
  const showPanel = (row) => {
    menus.forEach((menu) => { menu.open = false; });
    if (row.panel === "ladder") {
      $("#ladder-slot").scrollIntoView({ block: "nearest" });
      $("#ladder-slot").focus({ preventScroll: true });
      return;
    }
    // Open the 3-panel layout with this panel maximised (Restore shows all three).
    layout = { layout: "panels", maximised: row.panel };
    saveLayout(storage, layout);
    refresh();
    redraw();
    $(`#of-panels [data-panel="${row.panel}"]`)?.scrollIntoView({ block: "nearest" });
    $(`[data-maximise="${row.panel}"]`)?.focus({ preventScroll: true });
  };
  const renderOrderFlowMenu = () => {
    const panel = $("#order-flow-panel");
    const rows = flowPanelRows(view() === "gold" ? "gold" : market(), { liveEnabled: Boolean(live?.enabled()) });
    panel.replaceChildren(node("p", "Order-flow panels", "menu-section"));
    for (const row of rows) {
      const el = node("div", undefined, "flow-row");
      el.dataset.tool = row.id;
      const text = node("div", undefined, "flow-text");
      text.append(node("strong", row.name), node("span", row.description, "flow-description"));
      const tag = node("span", row.badge, "readiness-badge");
      tag.dataset.tone = row.tone;
      if (row.title) tag.title = row.title;
      const open = node("button", "Show", "flow-toggle");
      open.type = "button";
      open.dataset.control = `show-flow-${row.id}`;
      open.disabled = !row.showable;
      open.setAttribute("aria-label", row.showable ? `Show ${row.name}` : `${row.name}: ${row.reason}`);
      if (!row.showable) open.title = row.reason;
      open.addEventListener("click", () => showPanel(row));
      el.append(text, tag, open);
      panel.append(el);
    }
    // #652 D1 (#651): live book depth on the Single chart price axis (same toggle as the tool rail).
    if (depth && view() !== "gold") {
      const el = node("div", undefined, "flow-row");
      el.dataset.tool = "book-depth";
      const text = node("div", undefined, "flow-text");
      text.append(node("strong", "Live book depth"), node("span", "Resting bids and asks at the Single chart's price axis; live view only, live, not evidence", "flow-description"));
      const toggle = node("button", depth.on() ? "On" : "Off", "flow-toggle");
      toggle.type = "button";
      toggle.dataset.control = "toggle-book-depth";
      toggle.setAttribute("aria-pressed", String(depth.on()));
      toggle.setAttribute("aria-label", "Live book depth on the Single chart");
      toggle.addEventListener("click", () => {
        depth.toggle();
        toggle.textContent = depth.on() ? "On" : "Off";
        toggle.setAttribute("aria-pressed", String(depth.on()));
      });
      el.append(text, toggle);
      panel.append(el);
    }
    // #516 Item 2: stacked imbalances and the CVD pane on the footprint (default off).
    if (extras) {
      const value = extras.get();
      panel.append(node("p", "Footprint reading aids", "menu-section"));
      const choice = (id, label, options, current, apply) => {
        const select = node("select", undefined, "flow-select");
        select.id = id;
        select.setAttribute("aria-label", label);
        for (const [optionValue, text] of options) {
          const option = node("option", text);
          option.value = String(optionValue);
          select.append(option);
        }
        select.value = String(current);
        select.addEventListener("change", () => apply(select.value));
        return select;
      };
      const extraRow = (id, name, description, on, controls, flip) => {
        const el = node("div", undefined, "flow-row flow-extra");
        el.dataset.tool = id;
        const text = node("div", undefined, "flow-text");
        text.append(node("strong", name), node("span", description, "flow-description"));
        const settings = node("div", undefined, "flow-settings");
        settings.append(...controls);
        text.append(settings);
        const toggle = node("button", on ? "On" : "Off", "flow-toggle");
        toggle.type = "button";
        toggle.dataset.control = `toggle-${id}`;
        toggle.setAttribute("aria-pressed", String(on));
        toggle.setAttribute("aria-label", name);
        toggle.addEventListener("click", flip);
        el.append(text, toggle);
        panel.append(el);
      };
      extraRow("stacked-imbalances", "Stacked imbalances", "3+ consecutive diagonal imbalance rows on one side, drawn until price trades through · real trades only", value.stacked, [
        choice("stacked-min-rows", "Stacked imbalances: minimum rows", MIN_ROWS_CHOICES.map((rows) => [rows, `min ${rows} rows`]), value.minRows, (next) => { extras.set({ minRows: Number(next) }); renderOrderFlowMenu(); }),
        choice("stacked-ratio", "Stacked imbalances: ratio", RATIO_CHOICES.map((ratio) => [ratio, `ratio ${ratio}:1`]), value.ratio, (next) => { extras.set({ ratio: Number(next) }); renderOrderFlowMenu(); }),
      ], () => { extras.set({ stacked: !value.stacked }); renderOrderFlowMenu(); });
      extraRow("cvd-pane", "CVD pane", "Cumulative buy − sell aggressor volume per candle under the Single footprint · candles without trades are gaps", value.cvd, [
        choice("cvd-reset", "CVD pane: reset", CVD_RESETS.map((item) => [item.id, `reset: ${item.label}`]), value.reset, (next) => { extras.set({ reset: next }); renderOrderFlowMenu(); }),
      ], () => { extras.set({ cvd: !value.cvd }); renderOrderFlowMenu(); });
      panel.append(node("p", `${EXTRAS_NOTE}. Zones: Footprint chart type (Single) and the Footprint panel. CVD pane: Single footprint only. Divergence flags are information only, never a signal.`, "card-note"));
    }
    panel.append(node("p", "Live view panels draw public Binance streams from the moment the live view connects: display only, never evidence. Liquidation map stays a model estimate.", "card-note"));
    $("#order-flow-menu summary").textContent = `Order flow ${rows.filter((row) => row.tone !== "blocked").length}`;
  };

  const loadVerdicts = async () => {
    if (verdicts || verdictError) return;
    try {
      verdicts = await desk.forwardVerdicts();
    } catch (error) {
      verdictError = error.message;
    }
    renderStrategyMenu();
  };
  const renderStrategyMenu = () => {
    const menu = strategyMenuItems(verdicts, verdictError);
    const panel = $("#strategy-panel");
    panel.replaceChildren();
    if (!verdicts && !verdictError) panel.append(node("p", "Reading verdicts…", "card-note"));
    if (verdictError) panel.append(node("p", `Imported verdicts unavailable — ${verdictError}`, "card-note"));
    for (const item of menu.items) {
      const row = node("div", undefined, "strategy-row");
      row.tabIndex = 0;
      const text = node("div");
      text.append(node("strong", item.name), node("span", item.source, "flow-description"));
      const chip = node("span", item.status, "state-chip");
      chip.dataset.tone = item.tone === "fail" ? "fail" : item.tone === "testing" ? "notrade" : "muted";
      row.setAttribute("aria-label", `${item.name}: ${item.status}. ${item.source}`);
      row.append(text, chip);
      panel.append(row);
    }
    panel.append(node("p", `${menu.footer} Today: none, so the chart shows NO_TRADE.`, "card-note strategy-footer"));
  };

  // ---- Replay over closed candles ----
  $("#replay-button").addEventListener("click", () => {
    if (replay.state().active) replay.stop(); else replay.start();
  });
  $("#replay-back").addEventListener("click", () => replay.step(-1));
  $("#replay-forward").addEventListener("click", () => replay.step(1));
  $("#replay-exit").addEventListener("click", () => { replay.stop(); $("#replay-button").focus(); });

  // ---- Layout ----
  for (const button of document.querySelectorAll("#layout-switch [data-layout]")) {
    button.addEventListener("click", () => {
      layout = { layout: button.dataset.layout, maximised: null };
      saveLayout(storage, layout);
      refresh();
      redraw();
    });
  }
  // #613 F6: draggable dividers and per-pane minimise, saved per browser.
  let sizes = loadPanelSizes(storage);
  const panelMarket = () => (view() === "futures" ? "futures" : "spot");
  const setSizes = (next, { save = true } = {}) => {
    sizes = next;
    if (save) savePanelSizes(storage, sizes);
    const container = $("#of-panels");
    const shown = PANELS.filter((panel) => !layout.maximised || layout.maximised === panel.id).map((panel) => panel.id);
    if (layout.maximised) container.style.removeProperty("--panel-columns"); else container.style.setProperty("--panel-columns", panelColumns({ ...sizes, minimised: effectiveMinimised(sizes, panelMarket()) }, shown));
    for (const divider of container.querySelectorAll(".of-divider")) {
      const { left, right } = divider.dataset;
      divider.setAttribute("aria-valuenow", String(Math.round((100 * sizes.sizes[left]) / (sizes.sizes[left] + sizes.sizes[right]))));
    }
  };
  const divider = (left, right) => {
    const el = node("div", undefined, "of-divider");
    el.dataset.left = left.id;
    el.dataset.right = right.id;
    el.tabIndex = 0;
    el.setAttribute("role", "separator");
    el.setAttribute("aria-orientation", "vertical");
    el.setAttribute("aria-valuemin", String(Math.round(MIN_PANEL_SHARE * 100)));
    el.setAttribute("aria-valuemax", String(Math.round((1 - MIN_PANEL_SHARE) * 100)));
    el.setAttribute("aria-label", `Resize ${left.title} and ${right.title} (left and right arrows)`);
    el.title = "Drag to resize (or focus and use ← →)";
    el.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      setSizes(resizePanels(sizes, left.id, right.id, event.key === "ArrowLeft" ? -0.05 : 0.05));
      redraw();
    });
    el.addEventListener("pointerdown", (event) => {
      const a = $(`#of-panels [data-panel="${left.id}"]`);
      const b = $(`#of-panels [data-panel="${right.id}"]`);
      if (!a || !b) return;
      event.preventDefault();
      el.setPointerCapture?.(event.pointerId);
      const width = a.getBoundingClientRect().width + b.getBoundingClientRect().width;
      const start = { x: event.clientX, sizes };
      el.classList.add("dragging");
      const move = (e) => setSizes(resizePanels(start.sizes, left.id, right.id, (e.clientX - start.x) / Math.max(1, width)), { save: false });
      const up = () => {
        el.classList.remove("dragging");
        el.removeEventListener("pointermove", move);
        el.removeEventListener("pointerup", up);
        el.removeEventListener("pointercancel", up);
        setSizes(sizes);
        redraw();
      };
      el.addEventListener("pointermove", move);
      el.addEventListener("pointerup", up);
      el.addEventListener("pointercancel", up);
    });
    return el;
  };
  // #713: the order_flow block of the research body on screen (Futures or Gold), null when recorded or not read.
  const flowNote = () => {
    const futures = view() === "futures" ? state().futures : null;
    const gold = view() === "gold" ? state().gold : null;
    // #762: for the added perpetuals the desk-perps order_flow block is the one shown (DOGEUSDT: "not recorded").
    const added = DESK_PERP_SYMBOLS.includes(futures?.body?.symbol) ? deskPerps?.instruments.find((item) => item.symbol === futures.body.symbol) : null;
    if (added) return orderFlowNote({ order_flow: added.orderFlow }, added.symbol);
    return orderFlowNote(futures?.body ?? gold?.body ?? null, futures?.body?.symbol ?? gold?.body?.symbol ?? "");
  };
  let flowNoteKey = null;
  const renderPanels = () => {
    flowNoteKey = `${view()}|${flowNote()?.text ?? ""}`;
    const container = $("#of-panels");
    container.dataset.maximised = layout.maximised ?? "";
    const cards = PANELS.map((panel) => {
      const info = panelState(panel, view() === "futures" ? "futures" : "spot");
      // #713 item 3: PAXG has no live view; its panels say what the API says about its order flow.
      if (view() === "gold") Object.assign(info, { status: null, badge: "Research only", message: flowNote()?.text ?? "PAXG/USDT is research only; no live view." });
      const minimised = !layout.maximised && effectiveMinimised(sizes, panelMarket()).includes(panel.id);
      const card = node("section", undefined, `of-panel card${minimised ? " is-minimised" : ""}`);
      card.dataset.panel = panel.id;
      card.hidden = Boolean(layout.maximised) && layout.maximised !== panel.id;
      card.setAttribute("aria-label", panel.title);
      const head = node("div", undefined, "of-panel-head");
      if (!layout.maximised) {
        const mini = node("button", minimised ? "▸" : "–", "ghost-button of-minimise");
        mini.type = "button";
        mini.dataset.minimise = panel.id;
        mini.setAttribute("aria-pressed", String(minimised));
        mini.setAttribute("aria-label", `${minimised ? "Expand" : "Minimise"} ${panel.title}`);
        mini.title = `${minimised ? "Expand" : "Minimise"} ${panel.title}`;
        mini.addEventListener("click", () => {
          setSizes(toggleMinimisedFor(sizes, panel.id, panelMarket()));
          renderPanels();
          redraw();
          $(`[data-minimise="${panel.id}"]`)?.focus();
        });
        head.append(mini);
      }
      head.append(node("h3", panel.title));
      if (minimised) {
        card.append(head);
        return card;
      }
      if (info.status) head.append(badge(info.status, info.badge)); else head.append(node("span", info.badge, "readiness-badge"));
      const max = node("button", layout.maximised === panel.id ? "Restore" : "Maximise", "ghost-button");
      max.type = "button";
      max.dataset.maximise = panel.id;
      max.setAttribute("aria-pressed", String(layout.maximised === panel.id));
      max.setAttribute("aria-label", `${layout.maximised === panel.id ? "Restore" : "Maximise"} ${panel.title}`);
      max.addEventListener("click", () => {
        layout = { ...layout, maximised: layout.maximised === panel.id ? null : panel.id };
        saveLayout(storage, layout);
        renderPanels();
        redraw();
        $(`[data-maximise="${panel.id}"]`)?.focus();
      });
      head.append(max);
      const body = view() !== "gold" ? panelBody?.(panel.id, view()) : null;
      const liveHere = Boolean(body);
      if (liveHere) {
        const tag = node("span", "Live view", "readiness-badge");
        tag.dataset.tone = "live-view";
        head.insertBefore(tag, max);
      }
      card.append(head);
      if (info.message && !liveHere) card.append(node("p", info.message, "empty-state"));
      if (liveHere) card.append(body);
      // #713 item 3: a symbol the recorder does not cover says so (the API's order_flow block), not an empty panel.
      const note = flowNote();
      if (note && view() !== "gold") {
        const line = node("p", note.text, "card-note order-flow-note");
        line.title = note.title;
        card.append(line);
      } else if (note && card.querySelector(".empty-state")) card.querySelector(".empty-state").title = note.title;
      return card;
    });
    const children = [];
    cards.forEach((card, index) => {
      children.push(card);
      if (!layout.maximised && index < cards.length - 1) children.push(divider(PANELS[index], PANELS[index + 1]));
    });
    container.replaceChildren(...children);
    setSizes(sizes, { save: false });
  };

  // ---- Research panel tabs ----
  const tabs = [...document.querySelectorAll("#of-research-tabs [role=tab]")];
  const showTab = (id, focus = false) => {
    for (const tab of tabs) {
      const selected = tab.id === id;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      $(`#${tab.getAttribute("aria-controls")}`).hidden = !selected;
      if (selected && focus) tab.focus();
    }
  };
  for (const tab of tabs) tab.addEventListener("click", () => showTab(tab.id));
  $("#of-research-tabs").addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const index = tabs.findIndex((tab) => tab.getAttribute("aria-selected") === "true");
    showTab(tabs[(index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length].id, true);
  });

  const field = (label, value, detail) => {
    const box = node("div", undefined, "evidence-field");
    box.append(node("span", label, "evidence-label"), node("strong", value, "evidence-value"));
    if (detail) box.append(node("span", detail, "evidence-detail"));
    return box;
  };
  const renderEvidence = () => {
    const { snapshot, selected } = state();
    const decision = decisionNow(stages);
    const futures = state().futures;
    const data = view() === "futures"
      ? futures?.error
        ? field("Data", `Futures research data unavailable · ${futures.error.code ?? `HTTP ${futures.error.status}`}`, futures.error.reason)
        : futures?.asOf
          ? field("Data", `RESEARCH DATA as of ${futures.asOf}`, "Perpetual candles, funding and basis from GET /api/research/futures; not current market data.")
          : field("Data", "Reading the Futures research data…", PERP_NOTE)
      : view() === "gold"
        ? state().gold?.error
          ? field("Data", `Gold research data unavailable · ${state().gold.error.code ?? `HTTP ${state().gold.error.status}`}`, state().gold.error.reason)
          : state().gold?.asOf
            ? field("Data", `RESEARCH ONLY · ${goldDataToText(state().gold.asOf)}`, "PAXG/USDT candles from the gold-study files (GET /api/research/gold): a fixed snapshot, not live data.")
            : field("Data", "Reading the gold research data…", GOLD_NOTE)
      : snapshot
        ? field("Data", `snapshot ${String(snapshot.snapshot_id).slice(0, 8)} · quality ${snapshot.data_quality?.status}`,
          `quality policy sha256 ${String(snapshot.data_quality?.policy_sha256 ?? "").slice(0, 12)}… · ${snapshot.candles.length} closed ${timeframeLabel(selected.timeframe)} candles`)
        : field("Data", "No snapshot loaded", "Waiting for a stored snapshot.");
    const forward = node("div", undefined, "evidence-field");
    forward.append(node("span", "Forward tracker", "evidence-label"));
    // Read on request only: building a forward record takes the API about
    // 30 s, and while the snapshots are not VALID it fails closed (422).
    if (!stagesRequested) {
      const read = node("button", "Read forward records", "ghost-button");
      read.type = "button";
      read.id = "of-read-forward";
      read.addEventListener("click", () => { void loadStages(); });
      forward.append(read, node("span", "About 30 s per strategy; shown here, never auto-loaded.", "evidence-detail"));
    } else {
      for (const line of forwardSummary(stages)) {
        const text = node("span", line.text, "evidence-detail");
        text.dataset.tone = line.tone;
        forward.append(text);
      }
    }
    $("#of-evidence").replaceChildren(
      field("Decision now", decision.decision, decision.reason),
      data,
      forward,
      field("Futures study", "funding-carry-8h v1", "Its imported verdict is on Research results; margin tiers are an assumption."),
    );
    $("#of-evidence .evidence-value").dataset.decision = decision.decision;
    stampEvidence();
  };
  // U1: how old the data behind the Evidence tab is (served times; fail-closed stale marker).
  const stampEvidence = () => {
    const { snapshot } = state();
    const futures = state().futures;
    const asOf = view() === "futures" ? futures?.asOf ?? null : view() === "gold" ? state().gold?.asOf ?? null : snapshot?.as_of ?? null;
    if (asOf) {
      const stale = view() === "spot" ? snapshotStale(snapshot) : researchAge(asOf);
      const line = stampView({ asOf, stale });
      if (stagesReadAt !== null) line.text += ` · forward records ${stampView({ readAt: stagesReadAt }).text}`;
      stamp(document, $("#of-evidence"), line);
    }
  };
  const renderReadiness = () => {
    const body = $("#of-readiness-rows");
    const current = view() === "futures" ? "futures" : "spot";
    body.replaceChildren(...READINESS.filter((tool) => tool.markets.includes(current)).map((tool) => {
      const row = node("tr");
      const status = node("td");
      status.append(badge(tool.status));
      // #652 F1: funding & basis show the real API state.
      const futures = state().futures;
      const needs = tool.id === "funding-basis" && futures
        ? futures.error ? `${futures.error.code ?? `HTTP ${futures.error.status}`}: ${futures.error.reason}` : futures.asOf ? `Served: RESEARCH DATA as of ${futures.asOf} (GET /api/research/futures)` : tool.needs
        : tool.needs;
      row.append(node("td", tool.name), node("td", needs), status);
      return row;
    }));
    // U1: this list ships with the desk (not read from the API); only funding & basis is a live read.
    const table = body.closest("table");
    if (table) stampAfter(document, table, { text: "Tool status from this desk version (changes with a new build, not read from the API); funding & basis from the Futures research read.", title: "", state: "ok" });
  };
  let stagesRequested = false;
  let stagesReadAt = null;
  const loadStages = async () => {
    if (stagesRequested) return;
    stagesRequested = true;
    renderEvidence();
    stages = await desk.forwardStages();
    stagesReadAt = Date.now();
    renderEvidence();
  };

  // ---- Status bar, chips, ladder, pending view ----
  const renderStatus = () => {
    const items = statusItems({ snapshot: state().snapshot, market: view(), live: live?.summary() ?? null, futures: state().futures, gold: state().gold });
    $("#of-status").replaceChildren(...items.map((item) => {
      const el = node("span", undefined, "status-item");
      el.dataset.key = item.key;
      el.dataset.state = item.state;
      el.title = item.title;
      el.append(node("span", item.label, "status-label"), node("span", item.value, "status-value"));
      return el;
    }));
  };
  const renderLadder = () => {
    const tool = readinessFor("dom-ladder");
    const slot = $("#ladder-slot");
    const head = node("div", undefined, "of-panel-head");
    head.append(node("h3", "DOM ladder"), badge(tool.status));
    if (live && view() !== "gold") {
      const tag = node("span", "Live view", "readiness-badge");
      tag.dataset.tone = "live-view";
      head.append(tag);
      // #614 B2: Time & Sales under the ladder (the depth ladder itself is on the chart, B3).
      slot.replaceChildren(head, node("p", `Validated history: ${badgeFor(tool.status)}.`, "card-note"), live.ladderBody(), ...(slotExtra ? [slotExtra()] : []));
      return;
    }
    slot.replaceChildren(head, node("p", `Not available yet. Needs: ${tool.needs}. No bid/ask sizes are shown until that data exists.`, "card-note"));
  };

  let shownView = null;
  function refresh() {
    const { selected, symbols, snapshot } = state();
    const current = view();
    workspace.dataset.view = current;
    // #713: entering or leaving the Gold view changes what the chart, chip and decision panel read.
    const goldChanged = shownView !== null && shownView !== current && (shownView === "gold" || current === "gold");
    shownView = current;
    workspace.dataset.layout = layout.layout;
    for (const button of document.querySelectorAll("#of-market [data-market]")) {
      button.setAttribute("aria-pressed", String(!gold && button.dataset.market === market()));
    }
    for (const button of document.querySelectorAll("#layout-switch [data-layout]")) {
      button.setAttribute("aria-pressed", String(button.dataset.layout === layout.layout));
    }
    const symbol = symbols.find((item) => item.instrument_id === selected.instrumentId)?.symbol;
    // Live catch-up starts at the next candle open after the last validated candle
    // (open + its length in whole seconds, whatever the close-time convention).
    const lastCandle = current === "spot" && snapshot && snapshot.symbol === symbol ? snapshot.candles?.at(-1) : null;
    const lastOpen = Date.parse(lastCandle?.open_time);
    const lastClose = lastCandle ? lastOpen + Math.ceil((Date.parse(lastCandle.close_time) - lastOpen) / 1000) * 1000 : NaN;
    // Single view: the chart's timeframe after the last validated close.
    // 3 panels: the panel interval (live candles; validated ones only at the chart's timeframe).
    // #613 F7: a live-only chart timeframe (1m–30m) is the single view's interval.
    const interval = layout.layout === "panels" ? state().panelInterval ?? selected.timeframe : state().chartTimeframe ?? selected.timeframe;
    live?.sync({ market: current, symbol: current === "futures" ? perpSymbol ?? symbol : current === "gold" ? null : symbol,
      interval, since: Number.isFinite(lastClose) && interval === selected.timeframe ? lastClose : null });
    $("#symbol-button").textContent = `${symbolButtonLabel(current, current === "futures" ? perpSymbol ?? symbol : symbol)} ▾`;
    // #652 F1 / #713: Futures and PAXG both draw on the Single chart (no pending card).
    $("#of-pending").hidden = true;
    const futuresKey = current === "futures" ? `${perpSymbol ?? symbol}|${interval}` : current === "gold" ? `gold|${interval}` : null;
    if (futuresKey !== lastFuturesKey) { lastFuturesKey = futuresKey; redraw?.(); }
    const replayState = replay.state();
    $("#replay-button").setAttribute("aria-pressed", String(replayState.active));
    $("#replay-button").disabled = current !== "spot" || !snapshot || Boolean(state().chartTimeframe);
    $("#replay-bar").hidden = !replayState.active;
    if (replayState.active) {
      $("#replay-label").textContent = `Replay · candle ${replayState.index + 1} of ${replayState.count} · closed candles only`;
      $("#replay-back").disabled = replayState.index <= 1;
      $("#replay-forward").disabled = replayState.index >= replayState.count - 1;
    }
    renderOrderFlowMenu();
    renderStrategyMenu();
    renderPanels();
    renderLadder();
    renderStatus();
    renderEvidence();
    renderReadiness();
    if (dialog.open) renderPicker();
    if (stagesRequested && !stages) void loadStages();
    if (goldChanged) document.dispatchEvent(new CustomEvent("desk:market"));
  }
  // "Show on chart" (owner, 2026-12-19): the picker's own path to a perpetual, and the layout switch.
  refresh.showPerp = (symbol) => choose({ market: "futures", symbol });
  refresh.setLayout = (name) => { if (layout.layout === name) return; document.querySelector(`#layout-switch [data-layout="${name}"]`)?.click(); };
  refresh.perpSymbol = () => perpSymbol ?? state().symbols.find((item) => item.instrument_id === state().selected.instrumentId)?.symbol ?? null;
  refresh();
  refresh.status = renderStatus;
  // #652 F1: after the Futures research read, everything that shows its state.
  refresh.futures = () => {
    renderStatus(); renderEvidence(); renderReadiness();
    if (flowNoteKey !== `${view()}|${flowNote()?.text ?? ""}`) renderPanels();
  };
  // U1 (fail-closed): the status bar's DATA re-checks the snapshot's freshness
  // cutoff as time passes (no request; the same snapshot, re-judged).
  setInterval(() => { renderStatus(); stampEvidence(); }, 30_000);
  return refresh;
}
