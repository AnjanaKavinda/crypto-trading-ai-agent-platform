// One-page Trading desk (UR1): header status, tabs Today · Charts · Strategy
// lab · My results. Each tab mounts the first time it is shown, so its
// read-only API calls only run when needed. No refresh, polling or writes here.
import {
  adjacentTab, DESK_MARKETS, DESK_TABS, readMarket, saveMarket, tabFromHash, timeframeLabel,
} from "./desk-state.mjs";
import { dataItem } from "./status-bar.mjs";
import { localTime, stamp, stampView, utcTitle } from "./freshness.mjs";
import { afterEachClose } from "./close-rereads.mjs";
import { TIMEFRAME_SECONDS } from "./research-api.mjs";
import { mountFuturesSizing } from "./futures-view.mjs";
import { createDesk } from "./desk-data.mjs";
import { mountFearGreed } from "./fear-greed.mjs";

const $ = (selector) => document.querySelector(selector);

// The query string is a deep link for exactly one tab (an evidence package or
// an exact record); the other tabs never see it.
const DEEP_LINK_TABS = new Set(["strategy-lab", "my-results"]);
const READ_ONCE_TABS = new Set(["strategy-lab", "research-results", "my-results"]);

async function mountTab(id, desk, initialTab, search) {
  const linked = id === initialTab ? search : "";
  if (id === "today") {
    const [{ mountToday }, { mountTodaySizing }] = await Promise.all([import("./today.mjs"), import("./today-sizing.mjs")]);
    mountTodaySizing({ document });
    await mountToday({ document, desk, fetcher: globalThis.fetch, selectTab });
  } else if (id === "charts") {
    const { mountCharts } = await import("./app.mjs");
    await mountCharts({ desk });
  } else if (id === "strategy-lab") {
    const [{ bootstrapEvidence }, { renderVerdictCards }, { mountStrategyLab }] = await Promise.all([
      import("./evidence-page.mjs"), import("./today.mjs"), import("./forward-verdicts.mjs"),
    ]);
    renderVerdictCards(document, $("#lab-verdicts"));
    await Promise.all([
      mountStrategyLab({ document, fetcher: globalThis.fetch, renderRecorded: renderVerdictCards, verdicts: () => desk.forwardVerdicts() }),
      bootstrapEvidence({ document, search: DEEP_LINK_TABS.has(id) ? linked : "" }),
    ]);
  } else if (id === "research-results") {
    // #631: study verdicts, forward tracking and research signals (read-only).
    const { mountResearchResults } = await import("./research-results.mjs");
    await mountResearchResults({ document, desk, fetcher: globalThis.fetch });
  } else if (id === "my-results") {
    const [{ bootstrapBoard }, { bootstrapResults }, { bootstrapLearning }] = await Promise.all([
      import("./signal-board.mjs"), import("./owner-results.mjs"), import("./learning-results.mjs"),
    ]);
    await Promise.all([
      bootstrapResults({ document }),
      bootstrapBoard({ document, search: DEEP_LINK_TABS.has(id) ? linked : "" }),
      // #672: scoreboard, settled outcomes and decisions vs signals (read only).
      bootstrapLearning({ document, symbols: () => desk.symbolsResponse() }),
    ]);
  } else if (id === "paper-record") {
    // #516: reads by itself once a minute while this tab is open and visible.
    const { mountPaperRecord } = await import("./paper-record.mjs");
    await mountPaperRecord({ document }).first;
  }
}

let selectTab = () => {};

async function showFreshness(desk) {
  const status = $("#desk-freshness");
  // #652 H1: on Futures the chip shows the Futures research state (Charts
  // owns it), never the Spot snapshot's status.
  if (document.body.dataset.market === "futures") {
    document.dispatchEvent(new CustomEvent("desk:freshness"));
    if (status.dataset.market !== "futures") {
      status.textContent = "Data: Futures research data (open Charts)";
      status.title = "The Futures research data is read on the Charts tab; the Spot snapshot status is not shown here.";
      status.dataset.state = "loading";
      status.dataset.market = "futures";
      status.dataset.key = "futures";
    }
    return;
  }
  // #713: the Gold view (PAXG research data) shows its own chip (Charts owns it), never the Spot snapshot's.
  if (document.querySelector("#charts-workspace")?.dataset.view === "gold") {
    document.dispatchEvent(new CustomEvent("desk:freshness"));
    return;
  }
  if (status.dataset.market === "futures" || status.dataset.market === "gold") { delete status.dataset.market; status.dataset.key = ""; }
  const selection = await desk.selection();
  const timeframe = selection.timeframe;
  // #631 R0.5: a new coin or timeframe shows "loading" until its snapshot
  // is read, never the previous selection's state.
  const key = `${selection.instrumentId}|${timeframe}`;
  if (status.dataset.key !== key) {
    status.dataset.key = key;
    status.textContent = `Data: loading ${timeframeLabel(timeframe)}…`;
    status.title = "Reading the stored snapshot for this selection";
    status.dataset.state = "loading";
  }
  // One data status: the snapshot on screen (same read and rule as the chart
  // and the status bar), not a summary of every coin.
  try {
    const item = (await desk.symbols()).find((entry) => entry.instrument_id === selection.instrumentId);
    if (!item) throw new Error("The selected coin is not in the API allowlist.");
    const entry = await desk.entry(item, timeframe);
    const current = desk.current();
    if (current?.timeframe !== timeframe || current?.instrumentId !== item.instrument_id) return;
    if (!entry.snapshot) throw new Error(entry.error ?? "No stored snapshot.");
    const data = dataItem(entry.snapshot);
    // U1: "as of HH:MM" (Colombo) on the chip; the exact UTC time in the tooltip.
    const asOf = localTime(entry.snapshot.as_of);
    status.textContent = `Data: ${data.value} · ${item.symbol.replace(/USDT$/, "")} ${timeframeLabel(timeframe)}${asOf ? ` · as of ${asOf}` : ""}`;
    status.title = `${data.title}${asOf ? ` As of ${asOf} Colombo (${utcTitle(entry.snapshot.as_of)}).` : ""}`;
    status.dataset.state = data.state;
  } catch (error) {
    status.textContent = `Data: unavailable · ${timeframeLabel(timeframe)}`;
    status.title = error.message;
    status.dataset.state = "error";
  }
}

function init() {
  const search = location.search;
  const initialTab = tabFromHash(location.hash);
  const desk = createDesk({ fetcher: globalThis.fetch, storage: globalThis.localStorage, search });
  const mounted = new Map();
  selectTab = (id, { focus = false, updateHash = true } = {}) => {
    for (const tab of DESK_TABS) {
      const button = $(`#tab-${tab.id}`);
      const panel = $(`#panel-${tab.id}`);
      const selected = tab.id === id;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
      panel.hidden = !selected;
      if (selected && focus) button.focus();
    }
    document.body.dataset.tab = id;
    if (!mounted.has(id)) {
      // U1: tabs read once when first opened say when (their sources serve no single time).
      if (READ_ONCE_TABS.has(id)) {
        const panel = $(`#panel-${id}`);
        const node = stamp(document, panel, stampView({ readAt: Date.now() }));
        node.textContent += " · read when this tab was first opened; not re-read automatically yet";
        panel.prepend(node);
      }
      mounted.set(id, mountTab(id, desk, initialTab, search).catch((error) => {
        mounted.delete(id);
        const panel = $(`#panel-${id}`);
        panel.prepend(Object.assign(document.createElement("p"), {
          className: "error-text", role: "alert", textContent: `This tab could not start: ${error.message}`,
        }));
      }));
    }
    if (updateHash && location.hash !== `#${id}`) history.replaceState(null, "", `${location.pathname}${location.search}#${id}`);
    document.dispatchEvent(new CustomEvent("desk:tab", { detail: { id } }));
  };
  for (const tab of DESK_TABS) {
    $(`#tab-${tab.id}`).addEventListener("click", () => selectTab(tab.id));
  }
  $("#desk-tabs").addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const current = DESK_TABS.find((tab) => $(`#tab-${tab.id}`).getAttribute("aria-selected") === "true");
    selectTab(adjacentTab(current?.id, event.key), { focus: true });
  });
  // Only tab hashes switch tabs; other in-page anchors (e.g. #snapshot-provenance) do not.
  window.addEventListener("hashchange", () => {
    const id = location.hash.replace(/^#/, "");
    if (DESK_TABS.some((tab) => tab.id === id)) selectTab(id, { updateHash: false });
  });
  // UF1: one market switch (the Charts toolbar) for all tabs, remembered per browser.
  let storage = null;
  try { storage = globalThis.localStorage; } catch { storage = null; }
  const showMarket = (market) => {
    document.body.dataset.market = market;
    // The toolbar switch shows the new state at once, before Charts has loaded.
    for (const button of document.querySelectorAll("#of-market [data-market]")) {
      button.setAttribute("aria-pressed", String(button.dataset.market === market));
    }
    $("#desk-futures-badge").hidden = market !== "futures";
    document.dispatchEvent(new CustomEvent("desk:market", { detail: { market } }));
  };
  // The Charts toolbar switch works before the Charts module has loaded.
  for (const button of document.querySelectorAll("#of-market [data-market]")) {
    button.addEventListener("click", () => {
      document.dispatchEvent(new CustomEvent("desk:set-market", { detail: { market: button.dataset.market } }));
    });
  }
  // The Charts toolbar and the symbol picker switch the market.
  document.addEventListener("desk:set-market", (event) => {
    const market = event.detail?.market;
    if (!DESK_MARKETS.some((item) => item.id === market)) return;
    saveMarket(storage, market);
    showMarket(market);
  });
  showMarket(readMarket(storage));
  document.addEventListener("desk:market", () => { void showFreshness(desk); });
  mountFuturesSizing(document);
  // #516 Fear & Greed: the header chip (every tab) and the Market mood card on Today; display only.
  mountFearGreed({ document });
  desk.onChange(() => { void showFreshness(desk); });
  selectTab(initialTab, { updateHash: false });
  void showFreshness(desk);
  // U1 (fail-closed): re-judge the chip every 30 s (cached snapshot, no request), so
  // "VALID · fresh" turns STALE at its cutoff even with auto-refresh off or failing.
  setInterval(() => { void showFreshness(desk); }, 30_000);
  // U3: a minute after each close of the timeframe on screen, the other coins' stored
  // snapshots are read again (Today, the markets list, the picker prices).
  const rereads = afterEachClose({ seconds: () => TIMEFRAME_SECONDS[desk.current()?.timeframe] ?? 0, run: () => desk.reread(desk.current()?.timeframe) });
  desk.onChange((selection, change) => { if (!change.invalidated) rereads.schedule(); });
  void desk.selection().then(() => rereads.schedule(), () => {});
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
}
