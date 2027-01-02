// Charts tab of the Trading desk (UR1/UR2/UR3/U5b): full-width chart with one
// timeframe control, the indicator pill bar above it, drawing tools on the
// left and a collapsible details drawer (markers + evidence, Record my
// decision, snapshot provenance). Every value comes from the local research
// API; the browser only draws and formats it.
import { futuresDecisionTarget, mountJournal, snapshotDecisionEligibility } from "./decision-journal.mjs";
import { markerAnchors, markerDetailHeader, markerFieldDisplay, markersBindingError, MARKER_LABELS, sizingInputs, tradeDetails } from "./strategy-markers.mjs";
import { mountIndicatorDialog } from "./indicator-dialog.mjs";
import { BROWSER_STUDY_IDS, rowActive, rowsForSet, studySettings } from "./indicator-catalog.mjs";
// Bundle 13b: indicator rows drawn on the Single footprint (price overlays that
// read on a footprint, and the Volume, RSI, MACD and ATR panes).
export const FOOTPRINT_ROWS = Object.freeze(["ma", "wma", "bollinger", "vwap", "anchored-vwap", "prev-hl", "volume", "rsi", "macd", "atr"]);
import { browserStudy } from "./study-series.mjs";
// #516: Auto Fibonacci and Wyckoff hints (shape-only browser rows with a legend summary).
const HINT_ROWS = new Set(["auto-fib", "wyckoff", "key-levels"]);
import { CHART_STYLES, closePath } from "./chart-display.mjs";
import { mountChartToolbar } from "./chart-toolbar.mjs";
import { mountOrderFlowDesk } from "./order-flow-desk.mjs";
import { symbolButtonLabel } from "./desk-symbols.mjs";
import { liveIndicatorExtension, liveLegendNote, RESEARCH_LABEL_TEXT, researchIndicators } from "./research-indicators.mjs";
import { localTime } from "./freshness.mjs";
import { FUTURES_LIMIT, futuresChip, futuresRefreshView, futuresSource, markPoints, plainFacts, plainResearchLabel, readFutures, readFuturesTimeframes } from "./futures-data.mjs";
import { GOLD_LIMIT, GOLD_SYMBOL, goldDataToText, goldSource, readGold } from "./gold-data.mjs";
import { XAU_NOTE } from "./desk-symbols.mjs";
import { liveStatusLine, mountLiveView } from "./live-view.mjs";
import { contiguousLive } from "./live-candles.mjs";
import { createAutoRefresh, loadAutoRefresh, saveAutoRefresh } from "./auto-refresh.mjs";
import { COLLAPSED_PANE, createDeskChart, PANE_HEIGHT, ZOOM_STEP } from "./chart-engine.mjs";
import { barData, candleVolumeProfile, footprintBars, footprintInitialBars, FOOTPRINT_MIN_SLOT_PX, histogramData, lineData, seconds, TICK_STEPS, volumeData, volumeProfileGeometry, profileCandles, VP_TAG_GAP, vpStripWidth } from "./chart-series.mjs";
import { drawFootprint, drawLiquidation } from "./panel-layers.mjs";
import { CVD_RESETS, cvdDivergences, cvdPoints, EXTRAS_NOTE, loadExtras, saveExtras } from "./orderflow-extras.mjs";
import { createRecorderHistory, mergeRecordedFootprint, recordedStatusText } from "./recorder-history.mjs";
import { createBookmapView } from "./bookmap-panel.mjs";
import { createTimeAndSales } from "./time-and-sales.mjs";
import { afterWarmup, axisTitle, BOLLINGER_STYLE, legendPoint, loadLegendOpen, maPeriod, maWarmup, saveLegendOpen } from "./chart-readability.mjs";
import { attachDomLadder, createLadderNeedsCard, createPowerBox, depthStatus, drawLadderRows, LADDER_STRIP, PANEL_LADDER_STRIP, ladderFitsRange, loadLadderOn, saveLadderOn } from "./dom-ladder.mjs";
import { bookLevels } from "./live-feed.mjs";
// The visible price range of a chart host (top and bottom of its price pane).
const chartPriceRange = (host) => {
  const g = host.helpers();
  return { top: g.priceAt(0) ?? 0, bottom: g.priceAt(g.paneHeight) ?? 0 };
};
import { defaultPriceStep } from "./bookmap-data.mjs";
import { MODEL_LABEL } from "./panel-models.mjs";
import { LIVE_STUDY_IDS } from "./indicator-catalog.mjs";
import { mountSignalsPanel } from "./signals-panel.mjs";
import {
  createDrawing,
  DRAWING_ICONS,
  DRAWING_LABEL,
  drawingsKey,
  drawingTool,
  hitsDrawingPart,
  removeDrawing,
  SPOT_SHORT_NOTE,
  toolTitle,
  fibLevels,
  loadDrawings,
  positionSummary,
  priceRange,
  saveDrawings,
  toolsForMode,
} from "./chart-drawings.mjs";
import {
  axisTimeLabel,
  chartIndexAtPointer,
  candleInspectorText,
  chartRangeKey,
  displayDecimals,
  formatDisplayNumber,
  lastPriceTag,
  moveChartSelection,
  normaliseChartWindow,
  panChartWindow,
  priceScale,
  timeAxisIndexes,
  volumeReferenceLine,
  zoomChartWindow,
} from "./chart-interaction.mjs";
import {
  readSnapshot,
  readStrategyMarkers,
  refreshSnapshot,
  MAX_CANDLES,
  MAX_REFRESH_SECONDS,
  refreshRequestWithinBounds,
  TIMEFRAME_SECONDS,
} from "./research-api.mjs";
import {
  INDICATOR_IDS,
  indicatorBindingError,
  latestIndicatorValues,
  loadPreferences,
  plotValues,
  savePreferences,
  shownIndicators,
  activeSeries,
  volumeShown,
  withActiveSeries,
  snapshotCandles,
  snapshotLabels,
  spotAnalysisBindingError,
  SPOT_ANALYSIS_IDS,
  validateSnapshot,
} from "./workspace-state.mjs";
import { timeframeLabel } from "./desk-state.mjs";
import { intervalSeconds, LIVE_ONLY_REASON } from "./timeframes.mjs";
import { liveOnlyTimeframes } from "./served-timeframes.mjs";
import { change24h } from "./today-state.mjs";
import { markerStrategyOptions, parseStrategyKey, timeframeMismatch, verdictBanner } from "./strategy-studies.mjs";
import { movePane, niceTicks, orderedPanes, PANE_DEFINITIONS, paneRange } from "./chart-panes.mjs";
import { plainReading } from "./plain-reading.mjs";
import { boxOnChart, drawSignalBox } from "./signal-box.mjs";
import { drawEventMarkers, mountEvents } from "./events-panel.mjs";
import { chartSignals, practiceApi, PracticeError } from "./practice-signals.mjs";
import { PRICE_DECIMALS, placeOf } from "./signal-pages.mjs";
import { KEY_LEVEL_PRESETS, KEY_LEVELS, KEY_LEVELS_ROW, keyLabelsClearOfBox, keyLevelsView, loadKeyLevels, placeCloseLabels, presetText, saveKeyLevels } from "./key-levels.mjs";
import { mountPracticeSignals } from "./practice-signals-panel.mjs";
import { SIZES, columnWidth, drawPaperSignal, picture } from "./paper-signal-chart.mjs";
import { drawPracticeBoxes, underLayer } from "./practice-boxes.mjs";
import { focusWindow, loadShow, saveShow, showBars, SHOW_OPTIONS } from "./chart-show.mjs";
import { labelScale, loadDisplay, saveDisplay } from "./chart-view-settings.mjs";
import { drawSignalLevels, levelsSignal, signalLevels } from "./signal-levels.mjs";
import { drawSignalProfile, profileLimits, signalProfile } from "./signal-profile.mjs";
import { chartTips } from "./chart-tip.mjs";
import { CHART_VIEW_NOTE, CHART_VIEWS, loadChartView, noteToggles, saveChartView, targetSnapshot, toggleSnapshot, viewFlags, yieldOverlappingLabels } from "./chart-views.mjs";

// #516 Item 2: stacked imbalances and the CVD pane (Order flow menu toggles, default off).
export const ORDERFLOW_EXTRAS = { value: loadExtras(globalThis.localStorage), set(next) { this.value = { ...this.value, ...next }; saveExtras(globalThis.localStorage, this.value); } };

const EDUCATION = Object.freeze({
  "ema-20": {
    title: "EMA 20",
    group: "Trend",
    measure: "Exponential moving average of the closing price over 20 candles; recent closes receive more weight.",
    purpose: "Provides a smoothed, lagging description of recent price direction.",
    regimes: "May be useful for describing sustained trends; less useful in sideways or whipsaw conditions.",
    failures: "Lags abrupt changes, can whipsaw in ranges, and shares price-derived evidence with other moving averages.",
  },
  "ema-50": {
    title: "EMA 50",
    group: "Trend",
    measure: "Exponential moving average of the closing price over 50 candles; recent closes receive more weight.",
    purpose: "Provides a slower, lagging description of the broader price trend.",
    regimes: "May be useful for describing sustained trends; less useful in sideways or rapidly changing conditions.",
    failures: "Lags price changes, can whipsaw in ranges, needs 50 candles for warm-up, and is correlated with other price measures.",
  },
  "ema-500": {
    title: "EMA 500",
    group: "Trend",
    measure: "Exponential moving average of the closing price over 500 candles.",
    purpose: "Describes a very long-window smoothed price trend when sufficient history is returned.",
    regimes: "May help provide broad trend context over long histories; it is not a short-term timing measure.",
    failures: "Needs extensive contiguous history, responds slowly, and can be irrelevant after a regime change.",
  },
  "atr-14": {
    title: "ATR 14",
    group: "Volatility / risk",
    measure: "Average true range over 14 candles, including gaps relative to the prior close.",
    purpose: "Describes recent absolute price-range variability; it does not calculate a risk limit or position size.",
    regimes: "May help compare recent range conditions within the same instrument and timeframe.",
    failures: "Does not indicate direction, is in price units, is lagging, and is not comparable across instruments without context.",
  },
  "bollinger-bands-20": {
    title: "Bollinger Bands 20",
    group: "Volatility / risk",
    measure: "A 20-close mean and bands two population standard deviations above and below that mean.",
    purpose: "Describes recent dispersion around a moving average.",
    regimes: "May provide context during changing volatility; band expansion or compression is descriptive only.",
    failures: "Band contact is not a reversal or breakout guarantee; the bands lag and are derived from the same closes.",
  },
  "realized-volatility-20": {
    title: "Realized volatility 20",
    group: "Volatility / risk",
    measure: "Annualized sample dispersion of 20 close-to-close log returns using the backend's continuous-market convention.",
    purpose: "Summarizes historical return variability, not implied or forecast volatility.",
    regimes: "Useful as historical volatility context when the timeframe and annualization assumptions are understood.",
    failures: "Backward-looking, sensitive to the selected window, and not a forecast, percentile, or risk threshold.",
  },
  "rsi-14": {
    title: "RSI 14",
    group: "Momentum",
    measure: "A bounded momentum oscillator derived from recent gains and losses over 14 candles.",
    purpose: "Describes recent directional momentum, not a probability or standalone reversal signal.",
    regimes: "May be useful as context in range-bound conditions; trending markets can sustain extreme readings.",
    failures: "Can remain elevated or depressed during trends, is window-sensitive, and shares price-derived inputs.",
  },
  "macd-12-26-9": {
    title: "MACD 12/26/9",
    group: "Momentum",
    measure: "Difference between 12- and 26-period exponential averages, its 9-period signal average, and their histogram.",
    purpose: "Summarizes trend momentum at several smoothed horizons.",
    regimes: "May provide descriptive context in sustained trends; it can be noisy in ranges.",
    failures: "Lagging, parameter-dependent, and built from the same price history as moving averages.",
  },
  "stochastic-14-3": {
    title: "Stochastic 14/3",
    group: "Momentum",
    measure: "Compares the close with the recent 14-candle high/low range and smooths the result over 3 periods.",
    purpose: "Describes where recent closes sit within their observed range.",
    regimes: "May be useful for range-context; it can remain extreme in directional markets.",
    failures: "Sensitive to window and range boundaries, can whipsaw, and is not a guaranteed turning point.",
  },
  "cci-20": {
    title: "CCI 20",
    group: "Momentum",
    measure: "Compares a 20-period typical-price value with its mean deviation.",
    purpose: "Describes deviation from a recent typical-price baseline.",
    regimes: "May provide context for cyclical or range behavior; sustained trends can keep readings extreme.",
    failures: "Window-sensitive, price-derived and not a probability or independent confirmation.",
  },
});

// #614 B0b: the validated timeframes come from the readiness API (desk.served()).
const PRICE_UNIT_INDICATORS = new Set([
  "ema-20", "ema-50", "ema-500", "bollinger-bands-20", "atr-14", "macd-12-26-9",
]);
const HISTORY_LIMITS = new Set([50, 90, 100, 250, 501]);
const SPOT_ANALYSIS_LABELS = Object.freeze({
  // #660 C5: two VWAPs exist; each is named for what it is.
  vwap: "Backend VWAP (anchored to snapshot start)",
  "volume-profile": "Volume profile",
  "volume-confirmation": "Volume confirmation",
  "price-action-support-resistance": "Price-action candle geometry",
  "spot-market-structure": "Spot market structure",
});
// Overlay colours: one source for the line and its legend (UR2).
const OVERLAY_SERIES = Object.freeze({
  "ema-20": [{ className: "ema-20", field: "value", label: "EMA20", color: "#38bdf8" }],
  "ema-50": [{ className: "ema-50", field: "value", label: "EMA50", color: "#e2e8f0" }],
  "ema-500": [{ className: "ema-500", field: "value", label: "EMA500", color: "#facc15" }],
  // #635 C3: one neutral hue for both bands (thin, dashed) and a dotted mid,
  // so neither band reads as bullish or bearish.
  "bollinger-bands-20": [
    { className: "bollinger-upper", field: "upper", label: "BB upper", ...BOLLINGER_STYLE["bollinger-upper"] },
    { className: "bollinger-middle", field: "middle", label: "BB mid", ...BOLLINGER_STYLE["bollinger-middle"] },
    { className: "bollinger-lower", field: "lower", label: "BB lower", ...BOLLINGER_STYLE["bollinger-lower"] },
  ],
});
const VWAP_COLOR = "#f472b6";
// #663 X1: series whose value belongs to one exact candle (no carry-forward in the legend or tags).
const EXACT_SERIES = new Set(["supertrend-up", "supertrend-down", "ichimoku-lagging"]);
const VOLUME_AVERAGE_COLOR = "#38bdf8";
const $ = (selector) => document.querySelector(selector);
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const SVG_NS = "http://www.w3.org/2000/svg";
const svgNode = (tag, attributes = {}) => {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
  return node;
};
// #516 Item 2: Lightweight Charts joins a line across whitespace; the CVD
// never bridges a gap, so the segment out of the last point before one is transparent.
const cvdLine = (rows) => rows.map((row, index) => ("value" in row && rows[index + 1] && !("value" in rows[index + 1]) ? { ...row, color: "rgba(0,0,0,0)" } : row));
// #516 Item 2: an SVG node with optional text.
const svgElement = (tag, attributes = {}, text) => {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
  if (text !== undefined) node.textContent = text;
  return node;
};
const formatter = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" });
const isoText = (value) => {
  if (typeof value !== "string") return "Not reported";
  const instant = new Date(value);
  return Number.isNaN(instant.valueOf()) ? value : `${formatter.format(instant)} UTC · ${value}`;
};
const stringValue = (value) => typeof value === "string" ? value : value == null ? "Not reported" : String(value);
const pairLabel = (symbol) => String(symbol ?? "").replace(/USDT$/, "/USDT");

// U2j: "Record my decision" binds the journal (C-107v2) to the exact snapshot
// on screen. The quick form is ready as soon as the snapshot is eligible.
// #673: on Futures the decision records the research data the chart shows
// (C-107v3: its files' digests, symbol, interval and window), never a Spot
// snapshot that is not on screen. The chart's Futures read supplies it.
let futuresDecisionState = () => null;
let readFuturesAgain = () => {};
let futuresAutoView = () => null;
let showSignalOnChart = () => {};
// #713: the Gold view (PAXG research data) is not on the order-flow desk's market switch.
const goldShown = () => document.querySelector("#charts-workspace")?.dataset.view === "gold";
function renderDecisionPanel(snapshot) {
  $("#decision-body").replaceChildren();
  if (goldShown()) {
    const note = $("#decision-note");
    note.dataset.gate = "gold";
    note.textContent = "Record my decision — not on PAXG research data (a fixed gold-study snapshot); decisions are recorded on a Spot snapshot or the Futures research data.";
    note.dataset.state = "warning";
    return;
  }
  if (document.body.dataset.market === "futures") {
    const note = $("#decision-note");
    note.dataset.gate = "futures";
    const state = futuresDecisionState();
    const body = state?.source?.futures.body;
    const eligibility = body ? futuresDecisionTarget(body, state.source.futures.asOf) : null;
    note.textContent = !state || state.loading ? "Record my decision — reading the Futures research data…"
      : !body ? `Record my decision — the Futures research data could not be read, so no decision can be recorded on it${state.error?.code ? ` [${state.error.code}]` : ""}.`
      : eligibility.ok ? `For ${body.symbol} perpetual · ${body.interval} · research data (not current market data).` : eligibility.reason;
    note.dataset.state = eligibility?.ok ? "valid" : "warning";
    if (!eligibility?.ok) return;
    mountJournal(document, $("#decision-body"), null, globalThis.fetch, { futures: eligibility.target, readAgain: () => readFuturesAgain(), quick: true });
    return;
  }
  delete $("#decision-note").dataset.gate;
  const eligibility = snapshotDecisionEligibility(snapshot);
  $("#decision-note").textContent = eligibility.ok
    ? `For ${snapshot.symbol} · ${snapshot.timeframe} · snapshot ${eligibility.target.snapshot_id} (quality VALID).`
    : eligibility.reason;
  $("#decision-note").dataset.state = eligibility.ok ? "valid" : "warning";
  if (!eligibility.ok) return;
  mountJournal(document, $("#decision-body"), null, globalThis.fetch, {
    snapshot: eligibility.target, quick: true, subject: snapshot.symbol.replace(/USDT$/, ""),
  });
}

function setStatus(snapshot, errorMessage) {
  const panel = $("#snapshot-status");
  panel.replaceChildren();
  panel.title = "";
  if (errorMessage) {
    panel.dataset.state = "error";
    panel.append(element("strong", "Research request failed."), element("span", errorMessage, "status-detail"));
    panel.title = errorMessage;
    return;
  }
  const labels = snapshotLabels(snapshot);
  panel.dataset.state = labels.severity;
  panel.append(element("strong", `${labels.quality} · ${labels.temporal}`));
  panel.append(element("span", `Binance Spot · ${snapshot.candles.length} candles · source as of ${displayTime(snapshot.as_of)}`, "status-meta"));
  let detail;
  if (snapshot.temporal_context === "HISTORICAL") {
    detail = "This point-in-time research response is historical and is never represented as current.";
  } else if (labels.quality === "VALID") {
    detail = "Quality is reported VALID for this exact snapshot; this does not establish trading readiness or execution authority.";
  } else {
    detail = `The API reports ${labels.quality}; this is not promoted to valid or current evidence.`;
  }
  if (snapshot.data_quality?.report_status && snapshot.data_quality.report_status !== labels.quality) {
    detail += ` Underlying report status: ${snapshot.data_quality.report_status}.`;
  }
  panel.append(element("span", detail, "status-detail"));
  panel.title = `Snapshot ${snapshot.snapshot_id}. ${detail}`;
}

function indicatorAvailability(snapshot, id) {
  const supplied = Object.hasOwn(snapshot?.indicators ?? {}, id);
  const indicator = snapshot?.indicators?.[id];
  const bindingError = supplied ? indicatorBindingError(snapshot, id, indicator) : null;
  const available = supplied && indicator?.status === "AVAILABLE" && !bindingError;
  const reason = !supplied
    ? "not supplied in response"
    : indicator?.status === "UNAVAILABLE" && indicator?.reason_code
      ? indicator.reason_code
      : bindingError ?? indicator?.reason_code ?? indicator?.status ?? "unavailable";
  return { available, reason };
}

function analysisAvailability(snapshot, id) {
  const analysis = snapshot?.spot_analysis?.[id];
  if (!analysis) return { available: false, reason: "not supplied in response" };
  const bindingError = spotAnalysisBindingError(snapshot, id, analysis);
  if (bindingError) return { available: false, reason: bindingError };
  if (!["AVAILABLE", "PARTIAL"].includes(analysis.status)) {
    return { available: false, reason: analysis.reason_code ?? analysis.status ?? "unavailable" };
  }
  if (id === "vwap" && !analysis.result?.points?.some((point) => point.value?.status === "READY" && numberForPlot(point.value.value) !== null)) {
    return { available: false, reason: "No verified VWAP points for this snapshot." };
  }
  return { available: true };
}

// Indicators are switched only in the Indicators dialog (one control); the
// drawer keeps their education and provenance cards.
function renderIndicatorControls(snapshot, preferences) {
  refreshChartMenus();
  const details = $("#indicator-details");
  if (details) details.hidden = preferences.mode !== "pro";
}

function addIndicatorCard(container, id, snapshot) {
  const descriptor = EDUCATION[id];
  const indicator = snapshot?.indicators?.[id];
  const bindingError = indicatorBindingError(snapshot, id, indicator);
  const status = bindingError
    ? "UNAVAILABLE"
    : indicator.status;
  const card = element("article", undefined, "indicator-card");
  const heading = element("h4", descriptor.title);
  const badge = element("span", status, "state-badge");
  badge.dataset.state = status;
  heading.append(badge);
  card.append(heading);
  if (status === "AVAILABLE") {
    const latest = latestIndicatorValues(indicator.result);
    if (latest.values.length) {
      for (const [name, value] of latest.values) {
        const output = element("p", undefined, "indicator-value");
        output.append(element("span", `${name}: `), element("strong", value));
        card.append(output);
      }
    } else {
      card.append(element("p", "The backend reports an available series, but its latest point has no available value; no earlier or default value is substituted."));
    }
    for (const state of latest.unavailable) card.append(element("p", `Latest point state: ${state}`));
  } else {
    card.append(element("p", status === "WARMUP"
      ? "The backend has not returned a warmed-up value for this indicator."
      : "No usable value is available from this response."));
  }
  if (bindingError) card.append(element("p", `Display withheld: ${bindingError}.`));
  if (indicator?.reason_code) card.append(element("p", `Backend reason: ${indicator.reason_code}`));
  const result = indicator?.result;
  if (!bindingError && result && typeof result === "object") {
    const parameterEntries = Array.isArray(result.parameters)
      ? result.parameters.flatMap((item) => Array.isArray(item) && item.length === 2 ? [`${item[0]}=${stringValue(item[1])}`] : [])
      : ["period", "fast_period", "slow_period", "signal_period", "k_period", "d_period", "standard_deviation_multiplier"]
        .filter((key) => result[key] !== undefined)
        .map((key) => `${key}=${stringValue(result[key])}`);
    const details = [
      ["Method version", result.calculation_version],
      ["Metadata version", result.metadata_version],
      ["Parameters", parameterEntries.join(", ") || undefined],
      ["Output unit", result.unit],
      ["Price unit", result.price_unit],
      ["Timeframe", result.timeframe],
      ["Result as-of", result.as_of],
      ["Snapshot binding", result.snapshot_id],
      ["Quality report binding", result.quality_report_id],
    ];
    for (const [label, value] of details) {
      if (value !== undefined && value !== null) card.append(element("p", `${label}: ${stringValue(value)}`));
    }
  }
  for (const [label, text] of [
    ["Measures", descriptor.measure],
    ["Why it can matter", descriptor.purpose],
    ["Regimes where it may be useful", descriptor.regimes],
    ["Failure modes and limitations", descriptor.failures],
  ]) {
    const explanation = element("p");
    explanation.append(element("strong", `${label}: `), document.createTextNode(text));
    card.append(explanation);
  }
  if (snapshot) {
    const provenance = element("p", undefined, "indicator-provenance-link");
    const link = element("a", "View this response's snapshot and source provenance");
    link.href = "#snapshot-provenance";
    link.setAttribute(
      "aria-label",
      `View snapshot and source provenance for ${snapshot.symbol} (${snapshot.instrument_id}), ${snapshot.timeframe}; snapshot ${snapshot.snapshot_id}, quality report ${snapshot.data_quality.report_id}`,
    );
    provenance.append(link);
    card.append(provenance);
  }
  container.append(card);
}

function renderIndicators(snapshot, preferences) {
  const groups = $("#indicator-groups");
  groups.replaceChildren();
  const grouped = new Map();
  for (const id of shownIndicators(preferences)) {
    if (!EDUCATION[id]) continue;
    const group = EDUCATION[id].group;
    if (!grouped.has(group)) grouped.set(group, []);
    grouped.get(group).push(id);
  }
  if (!grouped.size) {
    groups.append(element("p", "No indicators are selected for display. The API response and analytical evidence are unchanged.", "empty-state"));
    return;
  }
  for (const [groupName, ids] of grouped) {
    const section = element("section", undefined, "indicator-group");
    section.append(element("h3", groupName));
    const cards = element("div", undefined, "indicator-cards");
    for (const id of ids) addIndicatorCard(cards, id, snapshot);
    section.append(cards);
    groups.append(section);
  }
}

function renderOrderFlow(snapshot) {
  const assessment = snapshot?.order_flow;
  const text = assessment
    ? `${stringValue(assessment.status)} · ${stringValue(assessment.reason_code)}. This API does not supply valid trade/book inputs. Footprint, bid/ask delta, CVD, depth and historical liquidity are never inferred from OHLCV candles.`
    : "No order-flow assessment was supplied by this API response. Footprint, bid/ask delta, CVD, depth and liquidity are not inferred from OHLCV candles.";
  $("#order-flow-reason").textContent = text;
}

function appendAnalysisField(container, label, value) {
  if (value === undefined || value === null) return;
  const row = element("div");
  row.append(element("dt", label), element("dd", stringValue(value)));
  container.append(row);
}

function renderAnalysisMetadata(card, result, snapshot) {
  const metadata = element("dl", undefined, "metadata-grid analysis-metadata");
  const parameters = Array.isArray(result.parameters)
    ? result.parameters.flatMap((item) =>
      Array.isArray(item) && item.length === 2
        ? [`${stringValue(item[0])}=${stringValue(item[1])}`]
        : [],
    ).join(", ")
    : undefined;
  for (const [label, value] of [
    ["Method", result.method_label],
    ["Method version", result.calculation_version ?? result.method_version],
    ["Metadata version", result.metadata_version],
    ["Parameters", parameters],
    ["Price unit", result.price_unit],
    ["Volume unit", result.volume_unit],
    ["Timeframe", result.timeframe],
    ["Anchor mode", result.anchor_mode],
    ["Anchor time", result.anchor_time],
    ["Window start", result.window_start],
    ["Window end", result.window_end],
    ["Result as-of", result.as_of],
    ["Snapshot freshness cutoff", snapshot.freshness_cutoff],
    ["Snapshot quality", snapshot.data_quality?.status],
    ["Snapshot binding", result.snapshot_id],
    ["Quality report binding", result.quality_report_id],
  ]) appendAnalysisField(metadata, label, value);
  if (metadata.childElementCount) card.append(metadata);
  const provenance = element("p", undefined, "indicator-provenance-link");
  const link = element("a", "View this response's snapshot and source lineage");
  link.href = "#snapshot-provenance";
  link.setAttribute(
    "aria-label",
    `View source lineage for ${snapshot.symbol} (${snapshot.instrument_id}), ${snapshot.timeframe}; snapshot ${snapshot.snapshot_id}, quality report ${snapshot.data_quality.report_id}`,
  );
  provenance.append(link);
  card.append(provenance);
}

function addReturnedFields(container, record, fields) {
  if (!record || typeof record !== "object") return;
  for (const [key, label] of fields) {
    if (record[key] !== undefined && record[key] !== null) {
      container.append(element("p", `${label}: ${stringValue(record[key])}`));
    }
  }
}

function renderVwap(card, result) {
  card.append(element(
    "p",
    "Backend VWAP: cumulative bar-based typical-price VWAP anchored to the first candle in this returned snapshot (an OHLCV approximation, not trade-by-trade). It is not the chart's VWAP line: the chart draws VWAP (UTC day), which restarts at each UTC day and is computed in the browser.",
  ));
  const table = element("table");
  const head = element("thead");
  const header = element("tr");
  for (const label of ["Candle end", "Point status", "Value", "Reason"]) {
    header.append(element("th", label));
  }
  head.append(header);
  table.append(head);
  const body = element("tbody");
  for (const point of result.points) {
    const value = point?.value;
    const state = value?.status ?? "MISSING";
    const exact = card.dataset.withholdValues !== "true" &&
        state === "READY" && typeof value?.value === "string" &&
        /^-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value.value) &&
        Number.isFinite(Number(value.value))
      ? `${value.value} ${stringValue(result.price_unit)}`
      : "Not available";
    const row = element("tr");
    row.append(
      element("td", stringValue(point?.candle_end)),
      element("td", stringValue(state)),
      element("td", exact),
      element("td", stringValue(value?.reason)),
    );
    body.append(row);
  }
  table.append(body);
  const scroll = element("div", undefined, "table-scroll");
  scroll.append(table);
  card.append(scroll);
}

function renderVolumeProfile(card, result) {
  card.append(element(
    "p",
    "Candle-assigned typical-price volume-profile proxy. It assigns each candle's volume to a typical-price bin and is not trade-level volume-at-price.",
  ));
  addReturnedFields(card, result, [
    ["status", "Profile result status"],
    ["reason", "Profile result reason"],
  ]);
  if (result.status !== "READY") {
    card.append(element(
      "p",
      `Profile result status is ${stringValue(result.status)}; returned levels are withheld.`,
    ));
    return;
  }
  addReturnedFields(card, result, card.dataset.withholdValues === "true" ? [] : [
    ["poc_bin_index", "Returned POC bin index"],
    ["value_area_low", `Returned VAL (${stringValue(result.price_unit)})`],
    ["value_area_high", `Returned VAH (${stringValue(result.price_unit)})`],
    ["value_area_volume", `Returned value-area volume (${stringValue(result.volume_unit)})`],
    ["value_area_share", "Returned value-area share"],
    ["value_area_bin_indices", "Returned value-area bin indices"],
    ["high_volume_node_bin_indices", "Returned HVN bin indices"],
    ["low_volume_node_bin_indices", "Returned LVN bin indices"],
  ]);
  const pocIndex = result.poc_bin_index;
  const pocBin = Array.isArray(result.bins)
    ? result.bins.find((bin) => bin?.index === pocIndex)
    : null;
  if (pocBin && card.dataset.withholdValues !== "true") {
    addReturnedFields(card, pocBin, [
      ["lower_bound", `POC bin lower bound (${stringValue(result.price_unit)})`],
      ["upper_bound", `POC bin upper bound (${stringValue(result.price_unit)})`],
      ["assigned_volume", `POC bin assigned volume (${stringValue(result.volume_unit)})`],
    ]);
  }
}

function renderVolumeConfirmation(card, result) {
  card.append(element(
    "p",
    "Raw and trailing volume observations are descriptive. Contextual event/comparison assessment needs caller context; volume exhaustion remains unavailable without reliable order-flow input.",
  ));
  const table = element("table");
  const head = element("thead");
  const header = element("tr");
  for (const label of [
    "Candle end", "Point status", "Raw volume", "Prior volume sum",
    "Trailing average", "Relative volume", "Reason",
  ]) header.append(element("th", label));
  head.append(header);
  table.append(head);
  const body = element("tbody");
  for (const point of result.points ?? []) {
    const row = element("tr");
    row.append(
      element("td", stringValue(point?.candle_end)),
      element("td", stringValue(point?.status)),
      element("td", card.dataset.withholdValues === "true" || point?.raw_volume == null ? "Not available" : `${point.raw_volume} ${stringValue(result.volume_unit)}`),
      element("td", card.dataset.withholdValues === "true" || point?.prior_volume_sum == null ? "Not available" : stringValue(point.prior_volume_sum)),
      element("td", card.dataset.withholdValues === "true" || point?.trailing_average == null ? "Not available" : stringValue(point.trailing_average)),
      element("td", card.dataset.withholdValues === "true" || point?.relative_volume == null ? "Not available" : stringValue(point.relative_volume)),
      element("td", stringValue(point?.reason)),
    );
    body.append(row);
  }
  table.append(body);
  const scroll = element("div", undefined, "table-scroll");
  scroll.append(table);
  card.append(scroll);
  addReturnedFields(card, result, [["lookback", "Lookback"]]);
  addReturnedFields(card, result.assessment, [
    ["status", "Contextual assessment status"],
    ["reason", "Contextual assessment reason"],
  ]);
  addReturnedFields(card, result.price_volume_comparison, [
    ["status", "Price/volume comparison status"],
    ["reason", "Price/volume comparison reason"],
  ]);
  addReturnedFields(card, result.assessment, [
    ["status", "Contextual assessment status"],
  ]);
  addReturnedFields(card, result.exhaustion_assessment, [
    ["status", "Exhaustion assessment status"],
    ["reason", "Exhaustion assessment reason"],
  ]);
  if (Array.isArray(result.limitations)) {
    for (const limitation of result.limitations) {
      card.append(element("p", `Backend limitation: ${stringValue(limitation)}`));
    }
  }
}

function renderPriceActionGeometry(card, result) {
  card.append(element(
    "p",
    "Only backend-supplied candle geometry is shown. Pattern labels, pivots, and support/resistance zones were not inferred because caller policies were not supplied.",
  ));
  const table = element("table");
  const head = element("thead");
  const header = element("tr");
  for (const label of [
    "Candle end", "Open", "High", "Low", "Close", "Signed body",
    "Absolute body", "Range", "Upper wick", "Lower wick", "Close location",
    "Close-location reason", "Range direction", "Range comparison reason",
  ]) header.append(element("th", label));
  head.append(header);
  table.append(head);
  const body = element("tbody");
  for (const geometry of result.geometry) {
    const row = element("tr");
    row.append(
      element("td", stringValue(geometry.candle_end)),
      ...["open", "high", "low", "close", "signed_body", "absolute_body", "range", "upper_wick", "lower_wick"]
        .map((field) => element("td", card.dataset.withholdValues === "true" ? "Not available" : stringValue(geometry[field]))),
      element("td", card.dataset.withholdValues === "true" || geometry.close_location == null
        ? "Not available" : stringValue(geometry.close_location)),
      element("td", stringValue(geometry.close_location_reason)),
      element("td", stringValue(geometry.range_direction)),
      element("td", stringValue(geometry.range_comparison_reason)),
    );
    body.append(row);
  }
  table.append(body);
  const scroll = element("div", undefined, "table-scroll");
  scroll.append(table);
  card.append(scroll);
  if (Array.isArray(result.limitations)) {
    for (const limitation of result.limitations) {
      card.append(element("p", `Backend limitation: ${stringValue(limitation)}`));
    }
  }
}

function renderSpotAnalyses(snapshot) {
  const target = $("#spot-analysis-cards");
  target.replaceChildren();
  const quality = snapshot?.data_quality?.status;
  const reportStatus = snapshot?.data_quality?.report_status;
  const qualityValid = quality === "VALID" && reportStatus === "VALID";
  const qualityMessage = qualityValid
    ? "Each result below is bound to this response's selected instrument, timeframe, snapshot, quality report, candle lineage, and cutoff."
    : `Analysis values withheld because snapshot quality is ${stringValue(quality)} (underlying report: ${stringValue(reportStatus)}); VALID quality is required.`;
  $("#spot-analysis-status").textContent = qualityMessage;
  $("#spot-analysis-status").dataset.state = qualityValid ? "valid" : quality === "STALE" ? "warning" : "error";
  if (!snapshot) {
    target.append(element("p", "No snapshot is loaded; no Spot analyses are displayed.", "empty-state"));
    return;
  }
  for (const id of SPOT_ANALYSIS_IDS) {
    const analysis = snapshot.spot_analysis?.[id];
    const card = element("article", undefined, "analysis-card");
    card.dataset.analysisKey = id;
    const status = analysis && ["AVAILABLE", "PARTIAL", "WARMUP", "UNAVAILABLE"].includes(analysis.status)
      ? analysis.status
      : analysis ? "UNKNOWN" : "MISSING";
    const heading = element("h3", SPOT_ANALYSIS_LABELS[id]);
    const badge = element("span", status, "state-badge");
    badge.dataset.state = status;
    heading.append(badge);
    card.append(heading);
    if (analysis?.reason_code) {
      card.append(element("p", `Backend reason: ${stringValue(analysis.reason_code)}`));
    } else if (!analysis) {
      card.append(element("p", "This response did not supply this spot_analysis entry."));
    }
    if (!analysis || status === "UNKNOWN") {
      target.append(card);
      continue;
    }
    const result = analysis.result;
    if (result == null) {
      card.append(element("p", "No result payload was supplied; result values are withheld."));
      target.append(card);
      continue;
    }
    if (!qualityValid) {
      card.append(element("p", "Result payload withheld because snapshot quality is not VALID."));
      target.append(card);
      continue;
    }
    const bindingError = spotAnalysisBindingError(snapshot, id, analysis);
    if (bindingError) {
      card.append(element("p", `Result payload withheld: ${bindingError}.`));
      target.append(card);
      continue;
    }
    card.dataset.withholdValues = String(status === "UNAVAILABLE");
    if (status === "UNAVAILABLE") {
      card.append(element("p", "Backend status is UNAVAILABLE; result values are withheld."));
    }
    renderAnalysisMetadata(card, result, snapshot);
    if (id === "vwap") renderVwap(card, result);
    if (id === "volume-profile") renderVolumeProfile(card, result);
    if (id === "volume-confirmation") renderVolumeConfirmation(card, result);
    if (id === "price-action-support-resistance") renderPriceActionGeometry(card, result);
    target.append(card);
  }
}

function svgText(svg, x, y, text, className = "axis-label") {
  const node = svgNode("text", { x, y, class: className });
  node.textContent = text;
  svg.append(node);
  return node;
}

function numberForPlot(exact) {
  const value = Number(exact);
  return Number.isFinite(value) ? value : null;
}


// Display-only chart view state (visible window, price scale, rendered
// width). It never changes which values are returned; the window resets when
// the snapshot changes.
const chartView = { key: null, window: null, scale: "auto", width: 0, replayEnd: null };
const MAIN_CHART = { id: "main", target: () => $("#chart-container"), view: chartView, compact: false };
// #516 owner-answer:default-zoom-candle-selector: the Single chart opens on the most recent
// candles ("Show: 50 · 100 · 200 · All", default 100); Reset returns to that view.
MAIN_CHART.show = loadShow(globalThis.localStorage);
MAIN_CHART.initialBars = showBars(MAIN_CHART.show);
MAIN_CHART.resetBars = showBars(MAIN_CHART.show);
// #516 fit-to-price: the Auto scale fits the candles and the drawn signal's levels, not the
// indicator overlays (unless "Scale includes indicators"); chart label size Normal / Large.
MAIN_CHART.display = loadDisplay(globalThis.localStorage);
const layoutState = { fullscreen: false };
let refreshChartMenus = () => {};
// Set by mountCharts: pane collapse/move actions.
let chartHandlers = { onPane: () => {}, onStudy: () => {} };
// #614 B3: the DOM side ladder toggle in the tool rail (set by mountCharts).
let ladderToggle = null;

// U4: the owner's own annotations (browser-only, never evidence or API data).
// #drawing fixes: `selected` is { key, index, drawing } for the Select tool's choice (one drawing).
const drawingState = { tool: "cursor", pending: [], selected: null };
// Removes only the selected drawing, from the key it was selected under.
function deleteSelectedDrawing() {
  const chosen = drawingState.selected;
  drawingState.selected = null;
  if (chosen) removeDrawing(localStorage, chosen.key, chosen.index, chosen.drawing);
  MAIN_CHART.host?.redraw();
}
// Delete / Backspace removes the selected drawing (not while typing); Escape unselects it.
globalThis.document?.addEventListener("keydown", (event) => {
  if (!drawingState.selected) return;
  const typing = event.target.closest?.("input, textarea, select, [contenteditable=true]");
  if (typing) return;
  if (event.key === "Delete" || event.key === "Backspace") { event.preventDefault(); deleteSelectedDrawing(); }
  else if (event.key === "Escape") { drawingState.selected = null; MAIN_CHART.host?.redraw(); }
});
// #516 signal position boxes: the position of the signal opened in the
// Signals panel (GET /api/signals/{id}/position), drawn on the main chart.
const signalBox = { view: null };
// #516 event calendar: the events module (chip, card, reactions, reminder, markers).
let events = null;
// #516 practice signals (owner-answer:beginner-signals-design): the panel, and its boxes on the Single chart (OFF by default).
let practice = null;
// #516 Key levels (signal engine): the last read of the #790 endpoint for the chart's coin
// (display only; refreshed a minute after each 15m close while the row is on).
const keyLevelsState = { coin: null, body: null, error: null, at: 0, loading: false };
let keyLevelsSettings = loadKeyLevels(globalThis.localStorage);
let keyLevelsRedraw = () => {};
// #516 chart views (owner-answer:chart-views-close-reasons-design): Clean / Standard / Full / Custom.
let chartViewState = loadChartView(globalThis.localStorage);
let chartViewApplying = false;
let paintChartView = () => {};
// The toggles as they are now (null until the practice panel and events are mounted).
const chartToggles = (preferences) => (practice && events ? toggleSnapshot({ preferences, keyLevels: keyLevelsSettings, practice: practice.settings(), markers: events.markersOn() }) : null);
// After a redraw: a toggle changed by hand switches the view to Custom (remembered).
function noteChartView(preferences) {
  if (chartViewApplying) return;
  const current = chartToggles(preferences);
  if (!current) return;
  const next = noteToggles(chartViewState, current);
  if (next === chartViewState) return;
  chartViewState = next;
  saveChartView(globalThis.localStorage, chartViewState);
  paintChartView();
}
// The Single chart's view flags (other charts: as today).
const chartViewFlags = (main) => viewFlags(main ? chartViewState.view : "Full");

const KEY_LEVELS_QUARTER = 15 * 60_000;
function keyLevelsDue(coin, now = Date.now()) {
  if (keyLevelsState.loading) return false;
  if (keyLevelsState.coin !== coin) return true;
  const lastClose = Math.floor((now - 60_000) / KEY_LEVELS_QUARTER) * KEY_LEVELS_QUARTER + 60_000;
  return keyLevelsState.at < lastClose;
}
async function loadKeyLevelsFor(coin) {
  const changed = keyLevelsState.coin !== coin;
  Object.assign(keyLevelsState, { coin, loading: true, ...(changed ? { body: null, error: null } : {}) });
  try {
    const body = await practiceApi(globalThis.fetch.bind(globalThis)).levels(coin);
    if (keyLevelsState.coin !== coin) return;
    Object.assign(keyLevelsState, { body, error: null });
  } catch (error) {
    if (keyLevelsState.coin !== coin) return;
    const served = !(error instanceof PracticeError && (error.status === 404 || error.status === 421));
    // Fail closed: a failed read draws nothing (an earlier read is not kept as current).
    Object.assign(keyLevelsState, { body: null, error: served ? (error.status === 422 ? `${coin} is not evaluated by the signal engine` : error.message) : "the running API does not serve key levels yet (#790: after the next API rebuild)" });
  } finally {
    if (keyLevelsState.coin === coin) Object.assign(keyLevelsState, { loading: false, at: Date.now() });
    keyLevelsRedraw();
  }
}
const markerState = { response: null, error: null, selected: 0, accountSize: null, riskPct: null, onSelect: null, choice: null };

function currentMarkers(snapshot, preferences) {
  if (!preferences?.signals) return null;
  const response = markerState.response;
  return response && !markersBindingError(response, snapshot) && response.status === "AVAILABLE"
    ? response
    : null;
}

function priceDecimalsFor(snapshot) {
  return displayDecimals(snapshot?.candles?.at(-1)?.metrics?.close?.value);
}

function renderStrategyMarkers(svg, snapshot, candles, xOf, priceY, preferences) {
  const response = currentMarkers(snapshot, preferences);
  if (!response) return;
  const group = svgNode("g", { class: "strategy-markers", "clip-path": "url(#price-pane-clip)" });
  for (const anchor of markerAnchors(response.markers, candles.map(({ source }) => source.open_time))) {
    const { values } = candles[anchor.candleIndex];
    const x = xOf(anchor.candleIndex);
    const buy = anchor.side === "BUY";
    const y = priceY(buy ? values.low.numeric : values.high.numeric);
    if (y === null) continue;
    const tip = buy ? y + 6 : y - 6;
    const base = buy ? tip + 10 : tip - 10;
    const shape = svgNode("polygon", {
      points: `${x},${tip} ${x - 6},${base} ${x + 6},${base}`,
      class: `strategy-marker strategy-marker-${buy ? "buy" : "sell"}${anchor.pending ? " pending" : ""}${anchor.markerIndex === markerState.selected ? " selected" : ""}`,
      "data-marker-index": String(anchor.markerIndex),
      tabindex: "0",
      role: "button",
      "aria-label": `${anchor.side} marker${anchor.pending ? " (pending fill)" : ""} of a FAILED strategy, illustration only — open its evidence`,
    });
    const select = (event) => {
      event.stopPropagation();
      markerState.onSelect?.(anchor.markerIndex);
    };
    shape.addEventListener("click", select);
    shape.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(event); }
    });
    group.append(shape);
  }
  svg.append(group);
}

// A labelled marker value at display precision; the exact backend string is
// kept on hover (U5b).
function labelledValue(field, key, priceDecimals) {
  const wrapper = element("span", undefined, "labelled-value");
  const shown = markerFieldDisplay(key, field.value, priceDecimals);
  const text = element("span", shown.text, "labelled-value-text");
  if (shown.exact !== null) {
    text.title = `Exact value: ${shown.exact}`;
    text.dataset.exact = shown.exact;
  }
  wrapper.append(
    text,
    element("span", MARKER_LABELS[field.label] ?? "Unlabelled", `label-badge label-${String(field.label).toLowerCase()}`),
  );
  if (field.reason) wrapper.append(element("span", field.reason, "labelled-value-reason"));
  return wrapper;
}

function displayTime(value) {
  const shown = markerFieldDisplay("time", value);
  return shown.text;
}

// SIGNALS controls (U5b): off by default; when on, the owner picks the
// strategy and its recorded verdict is shown as a banner on the chart and here.
function markerVerdictBanner(choice) {
  const response = markerState.response;
  const verdict = response?.study_verdict;
  if (verdict && typeof verdict.strategy_sha256 === "string" && /^[a-f0-9]{64}$/.test(verdict.strategy_sha256) && verdict.strategy_sha256 === response.strategy?.content_sha256 && typeof verdict.status === "string") {
    return {
      tone: verdict.status === "FAIL" ? "fail" : "warning",
      title: `${choice.strategy} v${choice.version} — imported ${verdict.status === "FAIL" ? "FAILED" : verdict.status} verdict (${verdict.report_created_at ?? "date unavailable"}). Illustration only, not a trade signal.`,
      summary: `Imported record ${verdict.verdict_id ?? "unavailable"} · ${verdict.protocol_id ?? "protocol unavailable"} v${verdict.protocol_version ?? "?"} · imported ${verdict.recorded_at ?? "date unavailable"}`,
      reasons: Array.isArray(verdict.reasons) ? verdict.reasons : [],
    };
  }
  // #613 F8: the recorded verdict and the import state, both kept, in one line.
  const recorded = verdictBanner(choice.strategy, choice.version);
  if (!recorded.verdict) return recorded;
  const notImported = verdict?.status === "NO_RESULT_RECORDED";
  const tail = notImported ? " · study report not imported into the platform" : "";
  return {
    ...recorded,
    title: `${choice.strategy} v${choice.version} — ${recorded.verdict}${tail}. Illustration only, not a trade signal.`,
    summary: `${recorded.summary ?? ""} Platform import: ${verdict?.status ?? "awaiting marker response"}${verdict?.reason ? ` — ${verdict.reason}` : ""}`.trim(),
  };
}

// #516 full signal pages: which paper signal the Single chart shows, and the way to take it off.
function showPaperBar(plan) {
  let bar = $("#paper-chart-bar");
  if (!plan) { bar?.remove(); return; }
  if (!bar) {
    bar = element("p", null, "paper-chart-bar");
    bar.id = "paper-chart-bar";
    bar.setAttribute("role", "status");
    $("#chart-signal-banner")?.after(bar);
  }
  const off = element("button", "Remove from chart ×");
  off.type = "button";
  off.addEventListener("click", () => practice?.removeFromChart());
  bar.replaceChildren(element("b", plan.said.head), element("span", "", "paper-chart-words"), off);
}
// The second line says what is in the picture now: `seen` = { frame, curves, own (the signal's own timeframe), turns }.
function showPaperWords(plan, seen) {
  const words = document.querySelector("#paper-chart-bar .paper-chart-words");
  if (!words) return;
  const { said } = plan;
  const text = [seen.frame ? said.frame : null, said.area, said.first, !seen.own ? said.elsewhere : said.always || !seen.curves ? said.averages : null, seen.turns ? null : said.turn].filter(Boolean).join(" ");
  if (words.textContent !== text) words.textContent = text;
}

function renderMarkerControls(snapshot, preferences, timeframe, { onSignals, onStrategy, onTimeframe }) {
  const controls = $("#markers-controls");
  const banner = $("#markers-banner");
  const chartBanner = $("#chart-signal-banner");
  if (!controls || !banner) return;
  controls.replaceChildren();
  banner.replaceChildren();
  if (!preferences.signals) {
    controls.append(element("p", "SIGNALS is off. Choose a strategy and version to inspect its replay and sourced study evidence. Illustration only, not a trade signal.", "card-note"));
    if (chartBanner) chartBanner.hidden = true;
    return;
  }
  const label = element("label", "Strategy");
  const select = element("select");
  select.id = "marker-strategy";
  const prompt = element("option", "Choose strategy / version…");
  prompt.value = "";
  select.append(prompt);
  for (const option of markerStrategyOptions(timeframe)) {
    const identity = `${option.strategy} v${option.version}`;
    const node = element("option", option.usable ? identity : `${identity} — ${option.reason}`);
    node.value = option.value;
    node.disabled = !option.usable;
    select.append(node);
  }
  select.value = markerState.choice?.key ?? "";
  select.addEventListener("change", () => onStrategy(select.value));
  label.append(select);
  const off = element("button", "Hide markers");
  off.type = "button";
  off.id = "signals-off";
  off.addEventListener("click", () => onSignals(false));
  controls.append(label, off);
  const choice = markerState.choice;
  if (!choice) {
    if (chartBanner) chartBanner.hidden = true;
    return;
  }
  const info = markerVerdictBanner(choice);
  const box = element("div", undefined, "verdict-banner");
  box.dataset.tone = info.tone;
  box.setAttribute("role", "note");
  box.append(element("strong", info.title));
  if (info.summary) box.append(element("p", info.summary));
  if (info.reasons.length) {
    const reasons = element("ul");
    for (const reason of info.reasons) reasons.append(element("li", reason));
    box.append(reasons);
  }
  banner.append(box);
  // #613 F8: markers replayed on another timeframe than the study are flagged.
  const mismatch = timeframeMismatch(choice.strategy, choice.version, snapshot?.timeframe ?? timeframe);
  const mismatchNote = () => {
    if (!mismatch) return null;
    const note = element("p", undefined, "timeframe-mismatch");
    note.dataset.studied = mismatch.studied;
    note.append(element("span", `⚠ ${mismatch.text}`));
    if (onTimeframe) {
      const switchButton = element("button", `Switch to ${timeframeLabel(mismatch.studied)}`, "ghost-button");
      switchButton.type = "button";
      switchButton.dataset.control = "switch-studied-timeframe";
      switchButton.addEventListener("click", () => onTimeframe(mismatch.studied));
      note.append(" ", switchButton);
    }
    return note;
  };
  if (mismatch) banner.prepend(mismatchNote());
  if (chartBanner) {
    chartBanner.hidden = false;
    chartBanner.dataset.tone = info.tone;
    chartBanner.replaceChildren(element("span", info.title, "chart-banner-title"));
    if (mismatch) chartBanner.append(mismatchNote());
  }
}

function renderMarkersPanel(snapshot, preferences) {
  const body = $("#markers-body");
  if (!body) return;
  body.replaceChildren();
  const response = markerState.response;
  if (!snapshot) {
    body.append(element("p", "No snapshot is loaded; no strategy markers are shown.", "empty-state"));
    return;
  }
  if (!preferences.signals) return;
  if (!markerState.choice) {
    body.append(element("p", "Choose a strategy and version to read its markers. No strategy is selected automatically.", "empty-state"));
    return;
  }
  if (markerState.error || !response) {
    body.append(element("p", markerState.error ?? "Loading strategy markers…", "empty-state"));
    return;
  }
  const bindingError = markersBindingError(response, snapshot);
  if (bindingError) {
    body.append(element("p", `${bindingError} No markers are shown.`, "empty-state"));
    return;
  }
  const decimals = priceDecimalsFor(snapshot);
  const strategy = response.strategy ?? {};
  const scope = element("p", `${strategy.strategy_id ?? "strategy"} v${strategy.version ?? "?"} · strategy sha256 ${String(strategy.content_sha256 ?? "").slice(0, 12)}… · ${response.evidence_scope ?? ""}`, "card-note");
  scope.title = `Strategy sha256 ${strategy.content_sha256 ?? "not reported"}`;
  body.append(scope);
  if (response.status !== "AVAILABLE") {
    body.append(element("p", `Strategy markers ${response.status}: ${response.reason_code ?? "no reason given"}. No markers are shown.`, "empty-state"));
    return;
  }
  body.append(element("p", `${response.markers.length} markers · position ${response.position ?? "unknown"}.`, "markers-summary"));
  if (!response.markers.length) {
    body.append(element("p", "No markers in this snapshot. An empty replay is not a recorded NO_TRADE decision.", "empty-state"));
    return;
  }
  const list = element("div", undefined, "marker-list");
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", "Strategy markers");
  response.markers.forEach((marker, index) => {
    const when = marker.status === "FILLED" ? marker.fill_time?.value : marker.time?.value;
    const button = element("button", `${marker.side === "BUY" ? "▲ BUY" : "▼ SELL"} ${when ? displayTime(when) : ""}${marker.status === "FILLED" ? "" : " · pending"}`, `marker-item marker-item-${String(marker.side).toLowerCase()}`);
    button.type = "button";
    button.dataset.markerIndex = String(index);
    if (when) button.title = `Exact time: ${when}`;
    button.setAttribute("aria-pressed", String(index === markerState.selected));
    button.addEventListener("click", () => markerState.onSelect?.(index));
    list.append(button);
  });
  body.append(list);
  const selectedIndex = Math.min(markerState.selected, response.markers.length - 1);
  const marker = response.markers[selectedIndex];
  // #613 F8: the selected marker stays in view in the list.
  const chosen = list.querySelector(`[data-marker-index="${selectedIndex}"]`);
  if (chosen) {
    const top = chosen.offsetTop - list.offsetTop;
    if (top < list.scrollTop || top + chosen.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = Math.max(0, top - list.clientHeight / 2 + chosen.offsetHeight / 2);
  }
  const detail = element("div", undefined, "marker-detail");
  detail.id = "marker-detail";
  // #613 F8: the details name their marker, with previous/next.
  const head = element("div", undefined, "marker-detail-head");
  const title = element("p", markerDetailHeader(marker, selectedIndex, response.markers.length), "marker-detail-title");
  title.id = "marker-detail-title";
  detail.setAttribute("aria-labelledby", title.id);
  const step = (delta, text, label) => {
    const button = element("button", text, "ghost-button marker-step");
    button.type = "button";
    button.dataset.control = delta < 0 ? "marker-previous" : "marker-next";
    button.setAttribute("aria-label", label);
    button.disabled = selectedIndex + delta < 0 || selectedIndex + delta >= response.markers.length;
    button.addEventListener("click", () => {
      markerState.onSelect?.(selectedIndex + delta);
      document.querySelector(`[data-control="${button.dataset.control}"]:not(:disabled)`)?.focus({ preventScroll: true });
    });
    return button;
  };
  head.append(title, step(-1, "◀ Previous", "Previous marker"), step(1, "Next ▶", "Next marker"));
  detail.append(head);
  const section = (title, open) => {
    const node = element("details", undefined, "marker-section");
    node.open = open;
    node.append(element("summary", title));
    return node;
  };
  const conditions = section("Conditions", true);
  const conditionList = element("ul", undefined, "condition-list");
  for (const condition of marker.conditions ?? []) {
    const item = element("li");
    item.append(element("strong", `${condition.met ? "✓" : "✗"} ${condition.condition ?? ""}`));
    for (const [key, value] of Object.entries(condition)) {
      if (value && typeof value === "object" && "label" in value) {
        const row = element("div", undefined, "marker-field");
        row.append(element("span", key.replaceAll("_", " "), "marker-field-name"), labelledValue(value, key, decimals));
        item.append(row);
      }
    }
    conditionList.append(item);
  }
  conditions.append(conditionList);
  const trade = section("Trade details", true);
  const table = element("dl", undefined, "marker-fields");
  for (const row of tradeDetails(marker)) {
    const value = element("dd");
    value.append(labelledValue(row, row.key, decimals));
    table.append(element("dt", row.name), value);
  }
  if (marker.position_size?.capped) table.append(element("dt", "Size cap"), element("dd", "Capped at account ÷ entry (Spot, no leverage)."));
  trade.append(table);
  const evidence = section("Evidence", false);
  const facts = element("dl", undefined, "marker-fields");
  const costs = response.costs ?? {};
  for (const [name, value, exact] of [
    ["Snapshot", String(response.snapshot_id ?? "—").slice(0, 8), response.snapshot_id],
    ["Quality report", String(response.quality_report_id ?? "—").slice(0, 8), response.quality_report_id],
    ["Data quality", response.data_quality_status ?? "—", null],
    ["As of", response.as_of ? displayTime(response.as_of) : "—", response.as_of],
    ["Costs", `${markerFieldDisplay("fee_bps_per_side", costs.fee_bps_per_side).text} bps fee + ${markerFieldDisplay("slippage_bps_per_side", costs.slippage_bps_per_side).text} bps slippage per side (${costs.label ?? "unlabelled"})`, costs.basis],
  ]) {
    const dd = element("dd", value);
    if (exact) dd.title = String(exact);
    facts.append(element("dt", name), dd);
  }
  for (const [name, field] of Object.entries(response.not_applicable ?? {})) {
    const value = element("dd");
    value.append(labelledValue(field, name, decimals));
    facts.append(element("dt", name.replaceAll("_", " ")), value);
  }
  evidence.append(facts);
  detail.append(conditions, trade, evidence);
  body.append(detail);
}

// #516 chart hover: the status texts over the chart's top, in overlay pixels (a practice badge keeps clear of them).
function legendRects(host) {
  const origin = host.overlay.getBoundingClientRect();
  return [...host.legend.querySelectorAll(":scope > :not(.legend-body), .legend-body > *")].map((node) => node.getBoundingClientRect())
    .filter((r) => r.width > 0 && r.height > 0).map((r) => ({ x: r.left - origin.left, y: r.top - origin.top, width: r.width, height: r.height }));
}
// The legend is written after the overlay and wraps with the window: when it now covers a badge, draw the badges again.
const watchedLegends = new WeakSet();
function watchLegend(host) {
  if (watchedLegends.has(host.legend) || typeof ResizeObserver !== "function") return;
  watchedLegends.add(host.legend);
  new ResizeObserver(() => {
    const badges = [...host.overlay.querySelectorAll(".practice-badge-bg")].map((node) => node.getBBox());
    if (badges.length && legendRects(host).some((a) => badges.some((b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height))) host.redraw();
  }).observe(host.legend);
}

function drawingStatusText() {
  const tool = drawingTool(drawingState.tool);
  if (!tool || tool.clicks === 0) return `${tool?.title ?? "Select / pan"} · ${DRAWING_LABEL}.`;
  const steps = {
    long: ["entry", "stop", "target"], short: ["entry", "stop", "target"],
    fib: ["swing start", "swing end"], range: ["from price", "to price"],
  }[tool.id];
  const next = drawingState.pending.length;
  const what = steps ? steps[next] : `point ${next + 1}`;
  return `${tool.title} — click ${what} (${next + 1} of ${tool.clicks}). ${DRAWING_LABEL}.`;
}

function renderDrawings(svg, ctx) {
  const group = svgNode("g", {
    class: "user-drawings",
    "clip-path": "url(#price-pane-clip)",
    "data-drawing-count": String(ctx.drawings.length),
    "aria-label": `${ctx.drawings.length} of your drawings. ${DRAWING_LABEL}.`,
  });
  const titled = (node, text) => {
    const title = svgNode("title");
    title.textContent = `${text} · ${DRAWING_LABEL}`;
    node.prepend(title);
    return node;
  };
  const hLine = (target, y, x1, className) =>
    target.append(svgNode("line", { x1, x2: ctx.right, y1: y, y2: y, class: className }));
  for (const [index, drawing] of ctx.drawings.entries()) {
    const points = drawing.anchors.map(({ time, price }) => ({ x: ctx.timeX(time), y: ctx.priceY(price), price }));
    if (points.some((point) => point.y === null || !Number.isFinite(point.y))) continue;
    if (drawing.type !== "hline" && points.some((point) => point.x === null)) continue;
    const selected = ctx.selected === index;
    const node = svgNode("g", { class: `user-drawing drawing-${drawing.type}${selected ? " selected" : ""}`, "data-drawing-type": drawing.type, "data-drawing-index": String(index) });
    const [a, b, c] = points;
    let description = "";
    if (drawing.type === "hline") {
      hLine(node, a.y, ctx.left, "drawing-line");
      svgText(node, ctx.right - 4, a.y - 4, ctx.formatPrice(a.price), "drawing-label").setAttribute("text-anchor", "end");
      description = `Horizontal line at ${ctx.formatPrice(a.price)}`;
    } else if (drawing.type === "trend") {
      node.append(svgNode("line", { x1: a.x, x2: b.x, y1: a.y, y2: b.y, class: "drawing-line" }));
      description = `Trend line ${ctx.formatPrice(a.price)} → ${ctx.formatPrice(b.price)}`;
    } else if (drawing.type === "rect") {
      node.append(svgNode("rect", {
        x: Math.min(a.x, b.x), y: Math.min(a.y, b.y),
        width: Math.max(1, Math.abs(b.x - a.x)), height: Math.max(1, Math.abs(b.y - a.y)), class: "drawing-zone",
      }));
      description = `Zone ${ctx.formatPrice(Math.min(a.price, b.price))}–${ctx.formatPrice(Math.max(a.price, b.price))}`;
    } else if (drawing.type === "range") {
      const range = priceRange(a.price, b.price);
      node.append(svgNode("line", { x1: a.x, x2: b.x, y1: a.y, y2: b.y, class: "drawing-line drawing-range" }));
      const sign = range.change >= 0 ? "+" : "−";
      description = `${sign}${ctx.formatPrice(Math.abs(range.change))} (${sign}${Math.abs(range.percent).toFixed(2)}%)`;
      svgText(node, b.x + 4, b.y - 4, description, "drawing-label");
      description = `Price range ${description}`;
    } else if (drawing.type === "fib") {
      for (const level of fibLevels(a.price, b.price)) {
        const y = ctx.priceY(level.price);
        if (y === null || !Number.isFinite(y)) continue;
        hLine(node, y, Math.min(a.x, b.x), "drawing-line drawing-fib-level");
        svgText(node, Math.min(a.x, b.x) + 4, y - 3, `${level.ratio} · ${ctx.formatPrice(level.price)}`, "drawing-label");
      }
      description = `Fibonacci retracement ${ctx.formatPrice(a.price)} → ${ctx.formatPrice(b.price)}`;
    } else if (drawing.type === "long" || drawing.type === "short") {
      const summary = positionSummary(drawing.type, a.price, b.price, c.price);
      const x1 = a.x;
      node.append(
        svgNode("rect", { x: x1, y: Math.min(a.y, c.y), width: Math.max(1, ctx.right - x1), height: Math.max(1, Math.abs(c.y - a.y)), class: "drawing-zone zone-reward" }),
        svgNode("rect", { x: x1, y: Math.min(a.y, b.y), width: Math.max(1, ctx.right - x1), height: Math.max(1, Math.abs(b.y - a.y)), class: "drawing-zone zone-risk" }),
      );
      hLine(node, a.y, x1, "drawing-line");
      const side = drawing.type === "long" ? "Long" : ctx.spot ? `Short (${SPOT_SHORT_NOTE})` : "Short";
      const label = summary.valid
        ? `${side} · R ${summary.rMultiple.toFixed(2)} · risk ${summary.riskPercent.toFixed(2)}% · reward ${summary.rewardPercent.toFixed(2)}%`
        : `${side} · ${summary.reason}`;
      svgText(node, x1 + 4, a.y - 4, label, "drawing-label");
      description = `${label}; entry ${ctx.formatPrice(a.price)}, stop ${ctx.formatPrice(b.price)}, target ${ctx.formatPrice(c.price)}`;
    } else if (drawing.type === "note") {
      svgText(node, a.x, a.y, drawing.text, "drawing-label drawing-note");
      description = `Note: ${drawing.text}`;
    }
    group.append(titled(node, description));
    // The selected drawing: a small × removes only it (Delete / Backspace too).
    if (selected) {
      const xs = points.map((point) => point.x).filter((x) => x !== null && Number.isFinite(x));
      const x = Math.min(ctx.right - 10, Math.max(10, (xs.length ? Math.max(...xs) : ctx.right - 10) + 10));
      const y = Math.max(10, Math.min(...points.map((point) => point.y)) - 10);
      const remove = svgNode("g", { class: "drawing-delete", role: "button", tabindex: "0", "aria-label": `Delete this drawing (${description}) — ${DRAWING_LABEL}`, "data-control": "drawing-delete" });
      const tip = svgNode("title");
      tip.textContent = "Delete this drawing (or press Delete)";
      remove.append(tip, svgNode("circle", { cx: x, cy: y, r: 8 }), svgText(remove, x, y + 3.5, "×", "drawing-delete-mark"));
      remove.querySelector("text")?.setAttribute("text-anchor", "middle");
      remove.addEventListener("click", (event) => { event.stopPropagation(); ctx.onDelete?.(); });
      remove.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); ctx.onDelete?.(); } });
      group.append(remove);
    }
  }
  for (const anchor of ctx.pending) {
    const x = ctx.timeX(anchor.time);
    const y = ctx.priceY(anchor.price);
    if (x !== null && y !== null) group.append(svgNode("circle", { cx: x, cy: y, r: 4, class: "drawing-pending" }));
  }
  svg.append(group);
}

function renderDrawingTools(mode, onChange, onClear) {
  const spot = document.body.dataset.market !== "futures";
  const nav = $("#drawing-tools");
  if (!nav) return;
  nav.replaceChildren();
  const tools = toolsForMode(mode);
  if (!tools.some((tool) => tool.id === drawingState.tool)) {
    drawingState.tool = "cursor";
    drawingState.pending = [];
  }
  for (const tool of tools) {
    const button = element("button", undefined, "drawing-tool");
    const icon = svgNode("svg", { viewBox: "0 0 24 24", width: 20, height: 20, "aria-hidden": "true", focusable: "false", class: "drawing-icon" });
    icon.append(svgNode("path", { d: DRAWING_ICONS[tool.id] ?? "", fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" }));
    button.append(icon);
    button.type = "button";
    button.dataset.drawingTool = tool.id;
    button.title = `${toolTitle(tool, { spot })} — ${DRAWING_LABEL}`;
    button.setAttribute("aria-label", button.title);
    if (tool.id !== "clear") button.setAttribute("aria-pressed", String(drawingState.tool === tool.id));
    button.addEventListener("click", () => {
      drawingState.pending = [];
      drawingState.selected = null;
      if (tool.id === "clear") onClear();
      else drawingState.tool = tool.id;
      renderDrawingTools(mode, onChange, onClear);
      onChange();
      // The Text tool: bring its note box into view and focus it, so it is clear where to type.
      if (tool.id === "note") {
        const input = $("#drawing-note-text");
        input?.focus({ preventScroll: true });
        // After the chart's redraw has settled the layout; a small margin keeps it clear of the window edge.
        requestAnimationFrame(() => requestAnimationFrame(() => {
          const box = input?.getBoundingClientRect?.();
          if (!box) return;
          const below = box.bottom - (globalThis.innerHeight - 12);
          if (below > 0) globalThis.scrollBy?.({ top: below });
          else if (box.top < 0) input.scrollIntoView?.({ block: "nearest" });
        }));
      }
    });
    nav.append(button);
  }
  // #614 B3: show or hide the DOM side ladder (live book) on every chart.
  if (ladderToggle) {
    const button = element("button", undefined, "drawing-tool rail-toggle");
    const icon = svgNode("svg", { viewBox: "0 0 24 24", width: 20, height: 20, "aria-hidden": "true", focusable: "false", class: "drawing-icon" });
    icon.append(svgNode("path", { d: "M14 5h6M11 9h9M15 13h5M9 17h11M4 3v18", fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round" }));
    button.append(icon);
    button.type = "button";
    button.dataset.control = "toggle-dom-ladder";
    button.setAttribute("aria-pressed", String(ladderToggle.on()));
    button.title = "DOM side ladder (live book at its prices) — Live view, not evidence";
    button.setAttribute("aria-label", button.title);
    button.addEventListener("click", () => {
      ladderToggle.toggle();
      button.setAttribute("aria-pressed", String(ladderToggle.on()));
    });
    nav.append(button);
  }
  const status = $("#drawing-status");
  if (status) status.textContent = drawingStatusText();
  const note = $("#drawing-note-label");
  if (note) note.hidden = drawingState.tool !== "note";
}






const VOLUME_PROFILE_COLOR = "#f59e0b";

// One chart component (TradingView Lightweight Charts, #598) for the main
// chart and the three desk panels (ctx). ctx: { id, target(), view, compact,
// height?, liveCandles?(), liveError?(), layer?(geometry), rerender?(),
// onInspect?(closeTime), onRange?(range), offerLive?(), initialBars? }. Live
// candles are display only: appended after the last validated candle, marked,
// never stored or sent.
function renderChart(snapshot, preferences, ctx = MAIN_CHART) {
  const target = ctx.target();
  if (!target) return;
  // #652 F1: Futures fails closed: while its research data is loading or the
  // API answered with an error, nothing is drawn and no old candles are kept.
  ctx.beforeRender?.();
  const blocked = ctx.blockedText?.();
  if (blocked) {
    ctx.host?.destroy();
    ctx.host = null;
    ctx.ladder?.destroy();
    ctx.ladder = null;
    const text = element("p", blocked.text, "empty-state futures-blocked");
    text.setAttribute("role", "status");
    if (blocked.code) {
      const code = element("small", blocked.code, "futures-code");
      if (blocked.detail) code.title = blocked.detail;
      text.append(code);
    }
    target.replaceChildren(text);
    target.dataset.futures = "blocked";
    ctx.drawingKey = null;
    return;
  }
  delete target.dataset.futures;
  // The drawings' storage key of the chart on screen (Spot, Futures, gold or live-only).
  ctx.drawingKey = null;
  // F7: on a live-only timeframe the main chart draws the public stream only.
  const override = ctx.liveOverride?.();
  if (override) snapshot = override;
  if (!snapshot) return;
  // Bundle 13: the footprint chart type (Single view) and the Footprint panel:
  // bid × ask cells from REAL trades since connect over the candles (no
  // indicator overlays or panes there; the full set is on the other chart
  // types), and the "VP" toggle's volume profile from those trades.
  const main = ctx === MAIN_CHART;
  const footprintView = main && preferences.chartStyle === "footprint";
  const footprintLayer = footprintView || ctx.id === "footprint";
  const footprintVp = footprintLayer && Boolean(ctx.vpOn?.());
  // The toolbar (Reset, Auto / Log / %) redraws with the caller's preferences,
  // so the footprint stays selected; only the drawing uses the candle copy.
  const toolbarPreferences = preferences;
  // Bundle 13b: the Single footprint keeps the indicators that read on a
  // footprint (FOOTPRINT_ROWS); the others are named in the legend, never
  // hidden silently. The volume profile is the footprint's own (real trades
  // since connect, VP toggle), so the candle-proxy one is not drawn twice.
  const footprintHidden = footprintView
    ? rowsForSet(preferences.mode === "pro" ? "pro" : "beginner").filter((row) => rowActive(row, activeSeries(preferences)) && !FOOTPRINT_ROWS.includes(row.id) && row.id !== "volume-profile" && row.kind !== "live")
    : [];
  if (footprintView) {
    const keep = new Set(rowsForSet("pro").filter((row) => FOOTPRINT_ROWS.includes(row.id) || row.kind === "live").flatMap((row) => row.ids));
    preferences = { ...preferences, visible: (preferences.visible ?? []).filter((id) => keep.has(id)), beginnerVisible: (preferences.beginnerVisible ?? []).filter((id) => keep.has(id)), chartStyle: "candles" };
  }
  const entering = footprintView !== Boolean(ctx.wasFootprint);
  ctx.wasFootprint = footprintView;
  const liveOnly = snapshot.data_quality?.status === "LIVE";
  target.dataset.liveOnly = String(liveOnly);
  const chartView = ctx.view;
  const uid = main ? "" : `-${ctx.id}`;
  const empty = (text) => {
    ctx.host?.destroy();
    ctx.host = null;
    ctx.ladder?.destroy();
    ctx.ladder = null;
    target.replaceChildren(element("p", text, "empty-state"));
  };
  const response = snapshot.candles?.length ? snapshotCandles(snapshot) : { candles: [], error: null };
  if (response.error) return empty(response.error);
  // Replay shows the closed candles up to the replay point only (no live candles).
  const validated = chartView.replayEnd === null ? response.candles : response.candles.slice(0, chartView.replayEnd + 1);
  const lastValidatedOpen = validated.length ? Date.parse(validated.at(-1).source.open_time) : -Infinity;
  const liveCandidates = chartView.replayEnd === null
    ? (ctx.liveCandles?.() ?? []).filter((candle) => Date.parse(candle.source.open_time) > lastValidatedOpen)
    : [];
  // No hidden time gaps: live candles are shown only while they continue the
  // last validated candle (or each other) without a missing interval.
  const { live, gap: liveGap } = contiguousLive(validated, liveCandidates, (intervalSeconds(snapshot.timeframe) ?? 0) * 1000, ctx.liveError?.());
  const allCandles = [...validated, ...live];
  const liveStart = validated.length;
  if (!allCandles.length) return empty((liveOnly && ctx.liveEmptyText?.()) || ctx.emptyText || "No candle observations were returned.");
  if (liveGap) target.dataset.liveGap = liveGap; else delete target.dataset.liveGap;
  // The last close (exact, live or validated) for the price line and readers.
  const lastCandle = allCandles.at(-1);
  target.dataset.lastPrice = lastCandle.values.close.exact;
  target.dataset.lastPriceTitle = lastCandle.source.live
    ? `Live forming close (not validated): ${lastCandle.values.close.exact} ${lastCandle.values.close.unit}`
    : `Exact returned close: ${lastCandle.values.close.exact} ${lastCandle.values.close.unit}`;
  const enabled = shownIndicators(preferences);
  const qualityValid = snapshot.data_quality?.status === "VALID" && snapshot.data_quality?.report_status === "VALID";
  // #660 A2: on Futures research data the chart indicators are computed in the
  // browser on the research candles (labelled "on research data"); on Spot
  // they are the backend's, bound to the snapshot.
  const research = snapshot.futures || snapshot.gold ? researchIndicators(validated) : null;
  const available = (id) => {
    if (research) return Boolean(research[id]);
    const indicator = snapshot.indicators?.[id];
    return indicator?.status === "AVAILABLE" && !indicatorBindingError(snapshot, id, indicator) && indicator.result;
  };
  // #667 M6: while live candles are shown the indicators continue over them
  // (display only): the served points stay as they are on the validated /
  // research candles; only the points after the last one are appended.
  // Computed once per render, only when a drawn indicator asks for it.
  let liveExtension;
  const extension = () => (liveExtension ??= live.length && validated.length ? liveIndicatorExtension(allCandles, TIMEFRAME_SECONDS[snapshot.timeframe]) : null);
  const lastValidatedEnd = validated.length ? Date.parse(validated.at(-1).source.close_time) : -Infinity;
  const servedPoints = (id, field) => (research ? research[id]?.[field] ?? [] : plotValues(snapshot.indicators[id].result, field));
  // Served indicators that actually received live points (for the legend note).
  const extendedIds = new Set();
  const indicatorPoints = (id, field) => {
    const served = servedPoints(id, field);
    const extra = (extension()?.[id]?.[field] ?? []).filter((point) => Date.parse(point.candleEnd) > lastValidatedEnd);
    if (extra.length) extendedIds.add(id);
    return extra.length ? [...served, ...extra] : served;
  };
  const studyData = qualityValid || Boolean(research);
  // #516 paper signals on the chart: a Futures coin is written with the decimals of its texts, on the scale and the labels too.
  const coinDecimals = main && snapshot.futures ? PRICE_DECIMALS[snapshot.symbol] ?? null : null;
  const priceDecimals = coinDecimals ?? displayDecimals(allCandles.at(-1).values.close.exact);
  const formatPrice = (value) => formatDisplayNumber(value, priceDecimals);
  const profileLegend = (shown, range) => (shown
    ? `POC ${formatPrice(Number(shown.pocLow))}–${formatPrice(Number(shown.pocHigh))} · VAH ${formatPrice(Number(shown.vah))} · VAL ${formatPrice(Number(shown.val))} (candle proxy, ${shown.rows} rows, ${range.toLowerCase()})`
    : `No validated candles in the ${range.toLowerCase()} to profile`);
  const style = preferences.chartStyle ?? "candles";

  // Price-pane overlays: backend series (bound to this snapshot) and browser
  // studies (VALID snapshot only; live candles are added on top of it).
  const overlays = [];
  for (const id of Object.keys(OVERLAY_SERIES)) {
    if (!enabled.includes(id) || !available(id)) continue;
    for (const series of OVERLAY_SERIES[id]) overlays.push({ ...series, id, points: indicatorPoints(id, series.field) });
  }
  // #652 F1: the Futures mark price as an optional line (closes as served).
  const futures = snapshot.futures ?? null;
  // #713: PAXG from the gold-study files (research only, a fixed snapshot).
  const gold = snapshot.gold ?? null;
  const mark = futures ? markPoints(futures.body) : null;
  // #516 full signal pages: one paper signal, on its own coin, only while it may be shown. On another timeframe without its averages.
  const paperShown = main && futures && document.querySelector("#charts-workspace")?.dataset.layout !== "panels" ? practice?.chartPlan?.() ?? null : null;
  const paperPlan = paperShown?.coin === snapshot.symbol ? paperShown : null;
  const paperOwn = paperPlan?.timeframe === snapshot.timeframe;
  // #660 A6: the tag says it is the research mark price (its line ends with the research data), not the live price.
  if (mark?.length && !paperPlan) overlays.push({ id: "futures-mark", className: "futures-mark", label: "Mark price (research)", axisTitle: "Mark (research)", color: "#c084fc", width: 1, lineStyle: "dotted", points: mark });
  for (const overlay of overlays) {
    const color = preferences.studySettings?.[overlay.id]?.color;
    if (color && OVERLAY_SERIES[overlay.id]?.length === 1) overlay.color = color;
  }
  const studies = studyData
    ? enabled.filter((id) => BROWSER_STUDY_IDS.includes(id)).map((id) => ({ id, ...browserStudy(id, allCandles, preferences.studySettings?.[id], TIMEFRAME_SECONDS[snapshot.timeframe]) }))
    : [];
  for (const study of studies) overlays.push(...study.overlays);
  // #516 Key levels (signal engine): drawn from the endpoint's numbers only (Single chart).
  const keyStudy = studies.find((study) => study.id === KEY_LEVELS_ROW);
  if (main) { const keyMenu = document.getElementById("key-levels-menu"); if (keyMenu) keyMenu.hidden = !enabled.includes(KEY_LEVELS_ROW); }
  let keyLevelPrices = [];
  if (keyStudy) {
    const coin = String(snapshot.symbol ?? "");
    if (!main) keyStudy.shapes = [];
    else {
      if (keyLevelsDue(coin)) void loadKeyLevelsFor(coin);
      const startAt = (iso) => { const at = Date.parse(iso ?? ""); const candle = Number.isFinite(at) ? allCandles.find((item) => Date.parse(item.source.open_time) >= at) : null; return candle?.source.close_time ?? null; };
      const view = keyLevelsState.coin === coin
        ? keyLevelsView(keyLevelsState.body, coin, keyLevelsSettings, { firstTime: allCandles[0]?.source.close_time, lastTime: allCandles.at(-1)?.source.close_time, startAt, error: keyLevelsState.error })
        : keyLevelsView(null, coin, keyLevelsSettings, {});
      keyStudy.shapes = view.shapes;
      keyStudy.legend = () => view.legend;
      keyLevelPrices = view.prices;
    }
  }
  // #635 C9: a moving average longer than about a third of the loaded candles
  // is still warming up: labelled so, its first 3 × period points not drawn.
  const closeTimes = allCandles.map((candle) => candle.source.close_time);
  for (const overlay of overlays) {
    const warmup = maWarmup(maPeriod(overlay.id, studySettings(overlay.id, preferences.studySettings?.[overlay.id])), allCandles.length);
    if (!warmup.warming) continue;
    overlay.points = afterWarmup(overlay.points, closeTimes, warmup.from);
    overlay.note = warmup.label;
  }
  const studyShapes = studies.flatMap((study) => study.shapes);
  const priceLines = studies.flatMap((study) => study.levels ?? []);
  const browserPanes = new Map(studies.filter((study) => study.pane).map((study) => [study.id, study.pane]));
  const volumeAnalysis = snapshot.spot_analysis?.["volume-confirmation"];
  const volumeReference = qualityValid && !spotAnalysisBindingError(snapshot, "volume-confirmation", volumeAnalysis)
    ? volumeReferenceLine(volumeAnalysis)
    : null;

  // Sub-panes: volume first, then the oscillators in the owner's order.
  const paneIds = ctx.compact ? [] : orderedPanes([...PANE_DEFINITIONS.map((definition) => definition.id)
    .filter((id) => enabled.includes(id) && available(id)), ...browserPanes.keys()], preferences.paneOrder);
  const panes = paneIds.map((id) => {
    if (browserPanes.has(id)) {
      const pane = browserPanes.get(id);
      return { definition: pane.definition, series: pane.series.filter((item) => item.points.length > 1), collapsed: preferences.collapsedPanes.includes(id) };
    }
    const definition = PANE_DEFINITIONS.find((item) => item.id === id);
    const color = preferences.studySettings?.[id]?.color;
    const series = definition.series
      .map((item) => ({ ...item, ...(color && definition.series.length === 1 ? { color } : {}), points: indicatorPoints(id, item.field) }))
      .filter((item) => item.points.length > 1);
    return { definition, series, collapsed: preferences.collapsedPanes.includes(id) };
  }).filter((pane) => pane.series.length);
  const volumeOn = volumeShown(preferences) && !ctx.compact;
  const paneModels = [
    ...(volumeOn ? [{ id: "volume", title: `Vol (${allCandles.at(-1).values.volume.unit})`, collapsed: false, series: [
      { key: "volume", className: "volume", label: "Vol", type: "histogram", volume: true, color: "#64748b", data: volumeData(allCandles, { liveStart }) },
      ...(volumeReference ? [{ key: "volume-average", className: "volume-average-line", label: `Prior-${volumeReference.lookback} average volume · backend`, color: VOLUME_AVERAGE_COLOR, width: 1, data: lineData(allCandles, volumeReference.points) }] : []),
    ] }] : []),
    ...panes.map((pane) => ({
      id: pane.definition.id, title: pane.definition.title, collapsed: pane.collapsed,
      series: pane.series.map((series, index) => ({
        key: `${pane.definition.id}:${series.className}`, className: series.className, label: series.label, color: series.color, percent: Boolean(series.percent),
        type: series.kind === "bars" ? "histogram" : "line", width: preferences.studyWidths?.[pane.definition.id] ?? 2,
        references: index === 0 ? pane.definition.reference : [],
        data: series.kind === "bars" ? histogramData(allCandles, series.points) : lineData(allCandles, series.points),
      })),
    })),
  ];
  // #516 chart views: Clean shows only the price on the right axis; Standard the price and VWAP.
  const viewFlagsNow = chartViewFlags(main);
  const axisTagShown = (overlay) => viewFlagsNow.axis === "all" || (viewFlagsNow.axis === "vwap" && overlay.id === "vwap");
  const overlayModels = overlays.map((overlay) => ({
    key: overlay.className, className: overlay.className, label: overlay.label, color: overlay.color,
    width: preferences.studyWidths?.[overlay.id] ?? (OVERLAY_SERIES[overlay.id] ? overlay.width : undefined) ?? (overlay.split ? 1.5 : 2), step: Boolean(overlay.step), lineStyle: overlay.lineStyle ?? null,
    data: lineData(allCandles, overlay.points, { split: overlay.split }), id: overlay.id,
    axisTitle: axisTagShown(overlay) ? overlay.axisTitle ?? axisTitle(overlay) : null, note: overlay.note ?? null, exactTag: EXACT_SERIES.has(overlay.className),
    ...(axisTagShown(overlay) ? {} : { noAxisTag: true }),
  }));

  // The chart host persists per target; it is rebuilt only when what is drawn changes.
  if (!ctx.host || !target.contains(ctx.host.stage)) {
    ctx.host?.destroy();
    ctx.inspector = element("p", "", "chart-inspector");
    ctx.inspector.setAttribute("aria-live", "polite");
    ctx.inspector.setAttribute("aria-atomic", "true");
    ctx.toolbar = element("div", undefined, "chart-toolbar");
    ctx.notes = element("div", undefined, "chart-notes");
    ctx.host = createDeskChart(target, {
      compact: ctx.compact,
      onCrosshair: (event) => ctx.crosshair?.(event),
      onRange: (range, logical) => { ctx.rangeChanged?.(); ctx.visibleChanged?.(); ctx.cvdRangeChanged?.(); if (range) ctx.onRange?.(range, logical); },
      onScale: () => ctx.scaleChanged?.(),
    });
    target.replaceChildren(ctx.notes, ctx.inspector, ctx.host.stage, ctx.toolbar);
  }
  const host = ctx.host;
  // #614 B3: the DOM side ladder keeps a strip free next to the price axis
  // while the live book of this chart's symbol is on screen.
  const ladderState = ctx.ladderBook?.(snapshot) ?? null;
  // #614 B6: the volume profile (candle proxy, the chosen rows) gets its own strip too.
  // #644 K6: "Visible range" (default) re-profiles the validated candles on
  // screen whenever the time range changes; "Whole snapshot" keeps all of them.
  const vpSettings = studySettings("volume-profile", preferences.studySettings?.["volume-profile"]);
  // #667 M6: the profile includes the live candles too while they are shown (display only).
  const wholeProfile = enabled.includes("volume-profile") && studyData && !ctx.compact && !footprintView ? candleVolumeProfile(allCandles, { rows: vpSettings.rows }) : null;
  const profileFor = (range) => (wholeProfile && vpSettings.range === "Visible range"
    ? candleVolumeProfile(profileCandles({ validated: allCandles, range, mode: vpSettings.range }), { rows: vpSettings.rows })
    : wholeProfile);
  const profile = wholeProfile ? profileFor(host.chart?.timeScale().getVisibleLogicalRange() ?? null) : null;
  // #516 on a phone a paper signal needs the room: the axis tags give up their names (the legend has them) and the profile's strip is narrow.
  const paperNarrow = Boolean(paperPlan) && (host.stage.clientWidth || target.clientWidth || 0) - 70 < 420;
  const vpStrip = paperNarrow ? 40 : vpStripWidth((host.stage.clientWidth || target.clientWidth || 0) - 70);
  const vpGap = paperNarrow ? 8 : VP_TAG_GAP;
  // #631 R0.2: on the main chart the ladder strip hides while the book spans
  // under ~10% of the visible price range (the Bookmap and footprint keep it).
  // Bundle 13b: the Single footprint keeps its DOM-at-price column (no
  // zoom-dependent hiding), reserved while the ladder is on, live or not, so
  // the live book arriving never moves the latest candle under the ladder.
  const ladderWide = Boolean(ladderState && main && !footprintView && ctx.host?.chart && !ladderFitsRange(chartPriceRange(ctx.host), bookLevels(ladderState.book)));
  const footprintColumn = footprintView && Boolean(ctx.ladderOn?.());
  ctx.ladderWide = ladderWide;
  const ladderShown = Boolean(ladderState) && !ladderWide;
  // #660 B4: panels draw their depth in a gutter outside the price axis, so their plot reserves nothing for it.
  // Bundle 13: the footprint's own profile strip (real trades since connect).
  const footprintVpStrip = footprintVp ? Math.max(60, Math.min(120, Math.round(((host.stage.clientWidth || target.clientWidth || 0) - 70) * 0.1))) : 0;
  const rightStrip = ((ladderShown || footprintColumn) && !ctx.compact ? LADDER_STRIP : 0) + (wholeProfile ? vpStrip + vpGap : 0) + footprintVpStrip;
  ctx.ladderStrip = ctx.compact ? PANEL_LADDER_STRIP : LADDER_STRIP;
  ctx.inspector.id = `chart-inspector${uid}`;
  host.stage.setAttribute("aria-describedby", ctx.inspector.id);
  host.stage.setAttribute("aria-label", `${snapshot.symbol} ${snapshot.timeframe} chart (TradingView Lightweight Charts). Left and right arrows inspect candles, plus and minus zoom, double-click resets.`);
  // #705: recorded (OF5) footprint for the candles on this chart (BTC / ETH), merged with the live cells.
  const recordedView = footprintLayer ? ctx.recordedFootprint?.(snapshot, { from: Date.parse(allCandles[0].source.open_time), to: Date.parse(lastCandle.source.close_time) }) ?? null : null;
  const footprintState = footprintLayer ? mergeRecordedFootprint(ctx.footprintState?.(snapshot) ?? null, recordedView) : null;
  // #516 Item 2: the CVD pane under the footprint (real trades only; gaps never bridged).
  const extras = ORDERFLOW_EXTRAS.value;
  let cvd = null;
  ctx.cvdRangeChanged = null;
  clearTimeout(ctx.cvdTimer);
  if (footprintLayer && extras.cvd && !ctx.compact) {
    const bounds = allCandles.map(({ source }) => ({ open: Date.parse(source.open_time), close: Date.parse(source.close_time) }));
    const firstVisible = () => { const visible = host.chart?.timeScale().getVisibleLogicalRange?.(); return visible ? Math.max(0, Math.ceil(visible.from)) : 0; };
    const fromIndex = firstVisible();
    // "Visible range": the sum restarts at the first visible candle, recomputed (debounced) after a pan or zoom.
    if (extras.reset === "visible") {
      ctx.cvdRangeChanged = () => {
        clearTimeout(ctx.cvdTimer);
        ctx.cvdTimer = setTimeout(() => { if (ORDERFLOW_EXTRAS.value.cvd && firstVisible() !== fromIndex) renderChart(snapshot, preferences, ctx); }, 200);
      };
    }
    const points = cvdPoints(bounds, footprintState?.footprint, { reset: extras.reset, fromIndex });
    const marks = cvdDivergences(allCandles.map(({ values }) => ({ high: values.high.numeric, low: values.low.numeric })), points);
    cvd = { points, marks };
    const resetText = CVD_RESETS.find((item) => item.id === extras.reset)?.label ?? "";
    // Directly under Volume (or first when Volume is off), above the owner's indicator panes, which keep their order.
    paneModels.splice(volumeOn ? 1 : 0, 0, { id: "of-cvd", title: `CVD · real trades · reset ${resetText}${points.length ? "" : " · Needs data"}`, collapsed: false, series: [
      { key: "of-cvd", className: "of-cvd-line", label: "CVD", color: "#60a5fa", type: "line", width: 2,
        references: [0], data: cvdLine(lineData(allCandles, points.map((point) => ({ candleEnd: new Date(point.close).toISOString(), value: point.value, segment: point.segment })), { split: true })) },
    ] });
  }
  // #516 practice signals: the boxes this chart draws (Single, Futures, the signal's own coin and timeframe).
  const practiceShown = main && futures && practice?.settings().boxes && document.querySelector("#charts-workspace")?.dataset.layout !== "panels"
    ? chartSignals(practice.body(), { market: "usdm", symbol: snapshot.symbol, timeframe: snapshot.timeframe }, practice.settings()) : [];
  if (main) ctx.practiceDrawn = practiceShown.length > 0;
  // Its averages from closed candles only, worked out as on its page; its names and prices stand in a column of their own.
  const paperRows = paperOwn ? allCandles.map(({ source, values }) => ({ at: Date.parse(source.open_time), open: values.open.exact, high: values.high.exact, low: values.low.exact, close: values.close.exact, volume: values.volume?.exact }))
    .filter((one) => one.at + (intervalSeconds(snapshot.timeframe) ?? 3600) * 1000 <= Date.now()) : [];
  const paperCurves = paperOwn ? paperPlan.curves(paperRows) : [];
  const paperGap = !paperNarrow && (overlayModels.some((model) => model.axisTitle) || priceLines.length || wholeProfile) ? Math.max(VP_TAG_GAP, ...overlayModels.map((model) => (model.axisTitle ? model.axisTitle.length * 7 + 16 : 0))) : 8;
  const paperSize = paperNarrow ? SIZES.phone : SIZES[ctx.display?.labels === "Large" ? "large" : "normal"];
  const paperLabels = paperPlan ? columnWidth({ levels: paperPlan.levels, curves: paperCurves, size: paperSize, stack: paperNarrow }) : 0;
  // Beside a paper signal the key levels are quiet: their short names have a column of their own at the far right. On a phone
  // with the volume profile there is no room for it: the lines stay, without names.
  const levelNames = !(paperNarrow && wholeProfile);
  const levelLetters = paperPlan && levelNames ? Math.max(0, ...studyShapes.filter((shape) => shape.title && shape.short).map((shape) => shape.short.length)) : 0;
  const levelColumn = levelLetters ? Math.ceil(levelLetters * paperSize.level * 0.62) + 8 : 0;
  // The entry can come later than the newest candle of the data: so many free places stand between them.
  const paperLater = paperPlan && allCandles.length ? Math.max(0, (placeOf(allCandles.map(({ source }) => Date.parse(source.open_time)), (intervalSeconds(snapshot.timeframe) ?? 3600) * 1000, paperPlan.from) ?? 0) - (allCandles.length - 0.5)) : 0;
  // The candles in view, and how high the signal makes their picture.
  const paperPicture = (range) => {
    const [from, to] = [Math.max(0, Math.floor(range.from)), Math.max(0, Math.ceil(range.to)) + 1];
    const candles = allCandles.slice(from, to).map(({ values }, at) => ({ at: from + at, high: values.high.numeric, low: values.low.numeric }));
    if (!candles.length) return null;
    const curved = paperCurves.flatMap((curve) => curve.parts.flat()).filter(({ at }) => at >= from && at < to).map((point) => point.value);
    return { candles, ...picture({ top: Math.max(...candles.map((one) => one.high)), low: Math.min(...candles.map((one) => one.low)), levels: paperPlan.levels, curved }) };
  };
  if (main) { ctx.paperDrawn = Boolean(paperPlan); showPaperBar(paperPlan); }
  // #516 chart views: a toggle changed by hand switches the view to Custom.
  if (main) noteChartView(toolbarPreferences);
  // #516 signal profile: the signal card works it out from the main chart's validated candles (no request).
  if (main) {
    const source = { futures: Boolean(futures), symbol: snapshot.symbol, timeframe: snapshot.timeframe, candles: validated, timeframeMs: (intervalSeconds(snapshot.timeframe) ?? 3600) * 1000 };
    const key = [source.futures, source.symbol, source.timeframe, validated.length, validated.at(-1)?.source.open_time].join("|");
    ctx.profileSource = source;
    if (ctx.profileKey !== key) { ctx.profileKey = key; practice?.profileChanged?.(); }
  }
  // #516 fit-to-price: the drawn signal's entry, stop, target and levels in the way stay inside the Auto scale.
  const scaleSignal = main && practiceShown.length ? levelsSignal(practiceShown, practice?.selected?.()) : null;
  const signalScalePrices = scaleSignal ? [scaleSignal.plan.entry, scaleSignal.plan.stop, scaleSignal.plan.target, ...(scaleSignal.plan.levels_in_the_way ?? []).map((level) => level?.price)]
    .map(Number).filter((value) => Number.isFinite(value) && value > 0) : [];
  if (main) target.dataset.labelSize = ctx.display?.labels === "Large" ? "large" : "normal";
  const structure = [snapshot.snapshot_id, snapshot.instrument_id, snapshot.timeframe, style, chartView.replayEnd === null ? "live" : "replay",
    overlayModels.map((item) => item.key).join(","), paneModels.map((pane) => `${pane.id}${pane.collapsed ? "-" : ""}:${pane.series.map((s) => s.key).join("+")}`).join("|"),
    // #516: the right strip is not part of the structure: showing or hiding the DOM ladder never rebuilds the chart (it kept resetting the zoom).
    ctx.transparent ? "t" : "", ctx.secondsVisible ? "s" : "", footprintView ? "footprint" : ""].join("#");
  // #516: the main chart keeps the owner's zoom across new data (a refresh or a Futures
  // re-read is a new snapshot) until the coin, venue or timeframe changes.
  const viewKey = main ? `${snapshot?.instrument_id ?? ""}|${snapshot?.venue_id ?? ""}|${snapshot?.timeframe ?? ""}` : chartRangeKey(snapshot);
  const sameSnapshot = ctx.lastSnapshot === viewKey;
  ctx.lastSnapshot = viewKey;
  // "Show on chart": the signal's target and stop stay inside the Auto scale on its own chart.
  if (main && ctx.focusPrices && ctx.focusPrices.key !== `${futures ? snapshot.symbol : ""}|${snapshot.timeframe}`) ctx.focusPrices = null;
  const scalePrices = main ? [...(ctx.focusPrices?.prices ?? []), ...signalScalePrices, ...(ctx.display?.scaleIndicators ? keyLevelPrices : [])] : null;
  const panesHeight = paneModels.reduce((sum, pane) => sum + (pane.collapsed ? COLLAPSED_PANE : PANE_HEIGHT), 0);
  const priceHeight = layoutState.fullscreen && main
    ? Math.max(280, window.innerHeight - 230 - panesHeight)
    : Math.max(ctx.compact ? 160 : 340, ctx.height ? ctx.height - panesHeight : Math.round(window.innerHeight * 0.55));
  const recordedText = recordedView ? recordedStatusText(recordedView, ctx.recordedDays?.()) : null;
  const barsFor = footprintLayer ? (rows, candles) => footprintBars(rows, candles, footprintState?.footprint) : ctx.barsFor;
  const bars = barsFor ? barsFor(barData(allCandles, { liveStart, style: "candles" }), allCandles) : barData(allCandles, { liveStart, style });
  // Bundle 13: about 15 candles on entering the footprint (fewer on a narrow plot); the user's zoom is kept after that.
  const footprintBarsShown = footprintLayer ? footprintInitialBars((host.stage.clientWidth || target.clientWidth || 0) - 70 - rightStrip - (ladderShown && ctx.compact ? PANEL_LADDER_STRIP : 0)) : null;
  ctx.footprintBarsShown = footprintBarsShown;
  // F1: the volume profile's POC, VAH and VAL are labelled lines on the axis.
  const profileLines = wholeProfile ? volumeProfileGeometry(profile ?? wholeProfile, { plotWidth: 0, priceY: () => null }).lines : [];
  host.render({
    structure, style, scaleMode: chartView.scale, bars,
    overlays: overlayModels, panes: paneModels, priceLines: [...priceLines, ...profileLines].map((line) => (viewFlagsNow.axis === "all" ? line : { ...line, axisLabel: false })),
    height: priceHeight + panesHeight + 30,
    transparent: Boolean(ctx.transparent), secondsVisible: Boolean(ctx.secondsVisible),
    // The boxes' zones sit under the canvas: a see-through background while any is drawn (the layer paints the same colour).
    clearBackground: practiceShown.length > 0 || Boolean(paperPlan),
    priceDecimals: coinDecimals, bareTags: paperNarrow,
    autoscalePrices: paperPlan ? () => { const range = host.chart?.timeScale().getVisibleLogicalRange(); const seen = range ? paperPicture(range) : null; return seen ? [...scalePrices, seen.hi, seen.lo] : scalePrices; } : scalePrices,
    // Indicator overlays in the Auto scale: the main chart follows its setting (default off); every other chart as before.
    overlaysInScale: main && !footprintLayer ? Boolean(ctx.display?.scaleIndicators) : true,
    keepRange: sameSnapshot && !(main && entering), initialBars: footprintBarsShown ?? ctx.initialBars, resetBars: footprintBarsShown ?? ctx.resetBars ?? null, rightStrip: rightStrip + (paperPlan ? paperGap + levelColumn + paperLabels : 0), padBars: paperLater,
    // #707 follow-up: the footprint's readable zoom follows new candles until the user moves it.
    refitOnNewBars: footprintLayer,
    initialBarsFor: footprintLayer ? footprintInitialBars : null,
    minBarSpacing: footprintLayer ? FOOTPRINT_MIN_SLOT_PX : null,
  });
  // "Show on chart" (owner, 2026-12-19): switching coin, timeframe and boxes redraws a few
  // times; for a few seconds after the click the signal's range is applied after each redraw.
  if (main && ctx.focus && Date.now() < ctx.focus.until && host.touchedAt < ctx.focus.at) host.focusRange(ctx.focus.range);
  if (ladderShown) {
    if (!ctx.ladder || ctx.ladder.host !== host) {
      ctx.ladder?.destroy();
      ctx.ladder = attachDomLadder(host, { document, onTape: () => ctx.onTape?.(), outside: Boolean(ctx.compact) });
      ctx.ladder.host = host;
    }
    // Bundle 13: on the footprint the ladder groups to the footprint's rows.
    ctx.ladderStep = (footprintLayer && ctx.footprintRowStep) || defaultPriceStep(Number(lastCandle.values.close.numeric));
    ctx.ladder.update(ladderState, { step: ctx.ladderStep, strip: ctx.ladderStrip });
  } else if (ctx.ladder) {
    ctx.ladder.destroy();
    ctx.ladder = null;
  }
  // Bundle 13: with the live view off, the DOM ladder says "Needs book" (BOOK /
  // AGGR "—" and a Live view button) above the chart: no empty or stale bars.
  const needsLive = Boolean(ctx.ladderNeedsLive?.());
  // Single footprint, live view off: the "Needs book" card in the column (screenshot 8).
  if (needsLive && footprintColumn) {
    if (!ctx.needsCard || !host.stage.contains(ctx.needsCard.root)) {
      ctx.needsCard?.root.remove();
      ctx.needsCard = createLadderNeedsCard({ document, onLive: () => ctx.offerLiveView?.() });
      host.stage.append(ctx.needsCard.root);
    }
  } else if (ctx.needsCard) {
    ctx.needsCard.root.remove();
    ctx.needsCard = null;
  }
  if (needsLive && !footprintColumn) {
    if (!ctx.needsBook || !target.contains(ctx.needsBook.root)) {
      ctx.needsBook?.root.remove();
      ctx.needsBook = createPowerBox({ document, onLive: () => ctx.offerLiveView?.() });
      ctx.needsBook.root.classList.add("dom-power-needs");
      ctx.needsBook.setNeedsBook(true);
      host.stage.before(ctx.needsBook.root);
    }
  } else if (ctx.needsBook) {
    ctx.needsBook.root.remove();
    ctx.needsBook = null;
  }

  // Overlay SVG (above the candles): clip, live boundary, gap, SMC shapes,
  // volume profile, drawings and strategy markers; then the panel layer.
  const closeIndex = new Map(allCandles.map(({ source }, index) => [Date.parse(source.close_time), index]));
  const timeframeMs = (intervalSeconds(snapshot.timeframe) ?? 3600) * 1000;
  host.setOverlay((g) => {
    const svg = host.overlay;
    const width = g.plotWidth;
    const top = 0;
    const height = g.paneHeight;
    const clip = svgNode("clipPath", { id: `price-pane-clip${uid}` });
    clip.append(svgNode("rect", { x: 0, y: top, width, height }));
    svg.append(clip);
    const clipUrl = `url(#price-pane-clip${uid})`;
    const xOfIndex = (index) => g.xOfIndex(index);
    const timeX = (time) => {
      const index = closeIndex.get(Date.parse(time));
      return index === undefined ? null : xOfIndex(index);
    };
    if (live.length) {
      const x = (xOfIndex(liveStart - 1) + xOfIndex(liveStart)) / 2;
      if (Number.isFinite(x)) {
        const group = svgNode("g", { class: "live-boundary", "data-live-from": allCandles[liveStart].source.open_time });
        group.append(svgNode("line", { x1: x, x2: x, y1: top, y2: height, class: "live-boundary-line" }));
        const nearEdge = x > width - 150;
        const label = svgNode("text", { x: nearEdge ? x - 4 : x + 4, y: height - 8, class: "live-boundary-label", "text-anchor": nearEdge ? "end" : "start" });
        label.textContent = "LIVE — not validated →";
        group.append(label);
        svg.append(group);
      }
    }
    if (liveGap && validated.length) {
      const x = xOfIndex(validated.length - 1) + Math.max(4, g.spacing / 2);
      if (Number.isFinite(x)) {
        const group = svgNode("g", { class: "live-gap", "data-gap": liveGap });
        group.append(svgNode("line", { x1: x, x2: x, y1: top, y2: height, class: "live-gap-line" }));
        const label = svgNode("text", { x: x - 4, y: top + 28, class: "live-gap-label", "text-anchor": "end" });
        label.textContent = `GAP — ${liveGap}`;
        group.append(label);
        svg.append(group);
      }
    }
    // #780 gap rule: right-end labels end left of the widest titled price-axis tag (e.g. "Mark (research)").
    const axisTagGap = Math.max(VP_TAG_GAP, ...overlayModels.map((model) => (model.axisTitle ? model.axisTitle.length * 7 + 16 : 0)));
    if (studyShapes.length) {
      const group = svgNode("g", { class: "smc-overlay", "clip-path": clipUrl });
      // #516: right-end hint labels are drawn only where they fit (no overlap); their lines always draw.
      const rightLabels = [];
      // #516 label size: Large labels (about +30%) keep the same no-overlap rules, scaled.
      const k = main ? labelScale(ctx.display) : 1;
      const fitsRight = (y) => { if (rightLabels.some((taken) => Math.abs(taken - y) < 11 * k)) return false; rightLabels.push(y); return true; };
      let lastPhaseX = -Infinity;
      // #516 chart hover: key-level names left out above their line get a second try below it (after the loop).
      const keyPlaced = [];
      const keyDropped = [];
      // Hint labels and lines end left of the widest titled price-axis tag (e.g. "Mark (research)"), never under it.
      const hintGap = paperPlan ? paperGap : axisTagGap;
      for (const shape of studyShapes) {
        const x1 = timeX(shape.from);
        const x2raw = timeX(shape.to);
        if (x1 === null || x2raw === null) continue;
        const x2 = Math.max(x1 + 2, x2raw);
        if (shape.kind === "box") {
          const y1 = g.priceY(shape.top);
          const y2 = g.priceY(shape.bottom);
          if (y1 === null || y2 === null) continue;
          group.append(svgNode("rect", { x: x1, y: Math.min(y1, y2), width: x2 - x1, height: Math.max(1, Math.abs(y2 - y1)), class: `smc-box ${shape.className}` }));
          // #516 hints: an optional box label (Auto Fib zone at the right end, Wyckoff range above its top right).
          if (shape.label && (shape.labelEnd || shape.labelTop)) {
            const textRight = width - rightStrip - hintGap;
            const y = shape.labelEnd ? Math.max(y1, y2) + 10 : Math.min(y1, y2) - 4;
            if (!shape.labelEnd || fitsRight(y)) {
              const label = svgNode("text", { x: shape.labelEnd ? textRight : x2 - 4, y, class: `hint-label ${shape.className}`, "text-anchor": "end" });
              label.textContent = shape.label;
              group.append(label);
            }
          }
        } else if (shape.kind === "level") {
          // #516 Auto Fibonacci: the line runs to the right edge of the plot
          // (left of the strips and price tags); its price label sits at the right end.
          const y = g.priceY(shape.price);
          const textRight = width - rightStrip - hintGap;
          if (y === null) continue;
          // A swing that starts near the right edge still gets a visible line: start it at least 80 px left of the label column.
          const quiet = paperPlan && shape.title && shape.short ? ` is-quiet${paperSize.key}` : "";
          group.append(svgNode("line", { x1: Math.min(x1, textRight - 80), x2: textRight, y1: y, y2: y, class: `hint-line ${shape.className}${quiet}` }));
          // #516 key levels: hover a line for how it is calculated, its UTC period and which setups use it.
          if (shape.title) {
            const hit = svgNode("line", { x1: Math.min(x1, textRight - 80), x2: textRight, y1: y, y2: y, class: `hint-hit ${shape.className}`, tabindex: "0", role: "img", "aria-label": shape.title.replace(/\n/g, " ") });
            const tip = svgNode("title", {});
            tip.textContent = shape.title;
            hit.append(tip);
            group.append(hit);
          }
          const keyLevel = Boolean(shape.title);
          if (quiet && !levelNames) continue;
          const fits = fitsRight(y - 3);
          if (!fits && !keyLevel) continue;
          const label = svgNode("text", { x: textRight, y: y - 3, class: `hint-label ${shape.className}${quiet}`, "text-anchor": "end" });
          const fullText = `${shape.label} ${formatPrice(shape.price)}${shape.suffix ? ` · ${shape.suffix}` : ""}`;
          // #516 chart views (Clean / Standard): a key level's label is a short tag; the full text shows on hover.
          if (quiet) {
            label.textContent = shape.short;
            label.classList.add("is-short-tag");
            label.dataset.full = fullText;
          } else if (viewFlagsNow.shortLabels && shape.short) {
            label.textContent = `${shape.short} ${formatPrice(shape.price)}`;
            label.classList.add("is-short-tag");
            label.dataset.full = fullText;
          } else label.textContent = fullText;
          if (keyLevel) {
            // The line's own words on its label too.
            const tip = svgNode("title", {});
            tip.textContent = shape.title;
            label.append(tip);
            (fits ? keyPlaced : keyDropped).push({ line: y, y: y - 3, label });
            if (!fits) continue;
          }
          group.append(label);
        } else if (shape.kind === "tag") {
          // #516 Wyckoff hint: a small label under the low (or over the high)
          // of its candle; the tooltip gives the rule and the candle.
          const y = g.priceY(shape.price);
          if (y === null) continue;
          const boxWidth = (shape.label.length * 6.2 + 8) * k;
          const centre = Math.min(height - 9 * k, Math.max(top + 9 * k, y + (shape.at === "low" ? 14 : -14) * k));
          const tag = svgNode("g", { class: shape.className, "data-hint": shape.label, tabindex: "0", role: "img", "aria-label": shape.title.replace(/\n/g, " ") });
          const tip = svgNode("title", {});
          tip.textContent = shape.title;
          tag.append(tip,
            svgNode("rect", { x: x1 - boxWidth / 2, y: centre - 7 * k, width: boxWidth, height: 14 * k, rx: 3, class: "wyckoff-tag-box" }));
          const label = svgNode("text", { x: x1, y: centre + 3.5 * k, class: "wyckoff-tag-text", "text-anchor": "middle" });
          label.textContent = shape.label;
          tag.append(label);
          group.append(tag);
        } else if (shape.kind === "phase") {
          // Skip a phase label that would overlap the previous one (its event label and tooltip still draw).
          if (x1 - lastPhaseX < 50 * k) continue;
          lastPhaseX = x1;
          const label = svgNode("text", { x: x1, y: height - 6, class: `hint-label ${shape.className}`, "text-anchor": "middle" });
          label.textContent = shape.label;
          group.append(label);
        } else {
          const y = g.priceY(shape.price);
          if (y === null) continue;
          group.append(svgNode("line", { x1, x2, y1: y, y2: y, class: `smc-line ${shape.className}` }));
          const label = svgNode("text", { x: (x1 + x2) / 2, y: y - 3, class: `smc-label ${shape.className}`, "text-anchor": "middle" });
          label.textContent = shape.label;
          group.append(label);
        }
      }
      if (keyDropped.length) {
        const own = new Set(keyPlaced.map((item) => item.y));
        const spots = placeCloseLabels(keyPlaced.map(({ line, y }) => ({ line, y })), keyDropped.map((item) => item.line), rightLabels.filter((y) => !own.has(y)), { gap: 11 * k, below: 10 * k, above: 3, bottom: height - 2 });
        for (const { index, y, move } of spots) {
          const { label } = keyDropped[index];
          label.setAttribute("y", String(y));
          group.append(label);
          if (move) keyPlaced[move.index].label.setAttribute("y", String(move.y));
        }
      }
      svg.append(group);
    }
    const shownProfile = wholeProfile ? profileFor(g.range) : null;
    if (wholeProfile) {
      // #644 K6: POC / VAH / VAL and the legend follow the profile on screen.
      host.setPriceLinePrices({ POC: Number(shownProfile?.pocLine), VAH: Number(shownProfile?.vah), VAL: Number(shownProfile?.val) });
      const legendText = host.legend.querySelector(".legend-volume-profile");
      if (legendText) legendText.textContent = profileLegend(shownProfile, vpSettings.range);
    }
    if (shownProfile) {
      // Its own strip (about 15% of the plot, left of the axis-tag gap and the DOM ladder's strip), in price coordinates.
      const stripRight = width - (ladderShown ? LADDER_STRIP : 0) - vpGap;
      const group = svgNode("g", { class: "volume-profile-overlay", "clip-path": clipUrl, "data-poc-low": shownProfile.pocLow, "data-poc-high": shownProfile.pocHigh, "data-vah": shownProfile.vah, "data-val": shownProfile.val,
        "data-range": vpSettings.range, "data-strip-left": stripRight - vpStrip, "data-strip-right": stripRight });
      group.append(svgNode("title", {}));
      group.firstChild.textContent = `Volume profile (candle proxy, ${vpSettings.range.toLowerCase()}): each candle's volume at its typical price`;
      for (const bar of volumeProfileGeometry(shownProfile, { plotWidth: width, priceY: g.priceY, strip: { right: stripRight, width: vpStrip } }).bars) {
        group.append(svgNode("rect", { x: bar.x, y: bar.y, width: bar.width, height: bar.height, class: bar.className, "fill-opacity": bar.opacity }));
      }
      svg.insertBefore(group, svg.firstChild?.nextSibling ?? null);
    }
    if (main) {
      const drawingKey = drawingsKey(snapshot.instrument_id, snapshot.timeframe);
      ctx.drawingKey = drawingKey;
      if (drawingState.selected && drawingState.selected.key !== drawingKey) drawingState.selected = null;
      renderDrawings(svg, { drawings: loadDrawings(localStorage, drawingKey), pending: drawingState.pending, timeX, priceY: g.priceY, formatPrice, left: 0, right: width,
        spot: !futures, selected: drawingState.selected?.index ?? null, onDelete: () => deleteSelectedDrawing() });
      if (!futures && !gold) renderStrategyMarkers(svg, snapshot, allCandles, xOfIndex, g.priceY, preferences);
      if (preferences.signals && boxOnChart(signalBox.view, { market: futures ? "usdm" : "spot", symbol: snapshot.symbol, timeframe: snapshot.timeframe })) {
        const openIndex = new Map(allCandles.map(({ source }, index) => [Date.parse(source.open_time), index]));
        drawSignalBox(svg, signalBox.view, { svgNode, clipUrl, priceY: g.priceY, right: width, spacing: g.spacing, formatPrice,
          openX: (time) => { const index = openIndex.get(Date.parse(time)); return index === undefined ? null : xOfIndex(index); } });
      }
      if (practiceShown.length) {
        const opens = allCandles.map(({ source }) => Date.parse(source.open_time));
        // The candle that holds a moment; after the last candle, null (drawn to the right edge).
        const xOfTime = (ms) => {
          if (!opens.length || !(ms >= opens[0]) || ms >= opens[opens.length - 1] + timeframeMs) return null;
          let lo = 0;
          let hi = opens.length - 1;
          while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (opens[mid] <= ms) lo = mid; else hi = mid - 1; }
          return xOfIndex(lo);
        };
        const boxGeometry = { svgNode, clipUrl, priceY: g.priceY, xOfTime, width: g.width, height: g.height, paneHeight: height, plotRight: width - rightStrip, textRight: width - rightStrip - VP_TAG_GAP, spacing: g.spacing, timeframeMs,
          onOpen: (id) => practice?.open(id), legendRects: legendRects(host) };
        const boxes = drawPracticeBoxes(svg, host.under, practiceShown, boxGeometry);
        // #516 signal levels: at most one signal's (the selected one, else the newest active one on this chart).
        const levelsFor = practice.settings().levels ? levelsSignal(practiceShown, practice.selected?.()) : null;
        // #516: the R ticks and level labels follow the #780 gap rule (left of the widest axis tag).
        if (levelsFor) drawSignalLevels(svg, host.under, levelsFor, signalLevels(levelsFor, practice.settings()), { ...boxGeometry, textRight: width - rightStrip - axisTagGap, labelScale: labelScale(ctx.display) }, boxes);
        // #516 signal profile (auto FRVP, OFF by default): one signal's (the selected one, else the newest on this chart), after its levels so its labels yield to them.
        const profileOf = practice.settings().profile ? levelsSignal(practiceShown, practice.selected?.()) : null;
        const profiled = profileOf ? signalProfile(validated, profileOf, timeframeMs, profileLimits(practice.settings())) : null;
        if (profiled?.ok) drawSignalProfile(svg, host.under, profileOf, profiled, { ...boxGeometry, xOfIndex, textRight: width - rightStrip - axisTagGap });
        // #516 polish: key-level labels end before the selected signal's box and badge (lines may cross it).
        const boxId = practice.selected?.() ?? levelsFor?.signal_id;
        const keyLabels = boxId ? [...svg.querySelectorAll(".smc-overlay text.hint-label.key-level")] : [];
        if (keyLabels.length) {
          const areas = [...(host.under?.querySelectorAll(`.practice-box[data-signal-id="${boxId}"] rect`) ?? []), ...(boxes?.querySelectorAll(`.practice-badge[data-signal-id="${boxId}"] rect`) ?? [])];
          const skipped = keyLabelsClearOfBox(areas, keyLabels, svg.querySelectorAll("text.signal-level-label"));
          svg.querySelector(".smc-overlay")?.setAttribute("data-key-labels-skipped", String(skipped));
        }
      }
      if (events) {
        const chart = { futures: Boolean(futures), gold: Boolean(gold), symbol: snapshot.symbol };
        events.chartChanged(chart);
        const markers = events.markers(chart);
        if (markers.length) {
          // A time inside (or after) the loaded candles, on the chart's own time scale.
          const opens = allCandles.map(({ source }) => Date.parse(source.open_time));
          const xOfTime = (ms) => {
            if (!opens.length || !(ms >= opens[0])) return null;
            let lo = 0;
            let hi = opens.length - 1;
            while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (opens[mid] <= ms) lo = mid; else hi = mid - 1; }
            const end = lo + 1 < opens.length ? opens[lo + 1] : opens[lo] + timeframeMs;
            const logical = ms >= end ? lo + 0.5 + (ms - end) / timeframeMs : lo - 0.5 + (ms - opens[lo]) / (end - opens[lo]);
            // The scale maps whole indexes reliably (a half index reads 0): whole index + fraction x spacing.
            const whole = Math.floor(logical);
            const x = g.chart?.timeScale().logicalToCoordinate(whole);
            return x === null || x === undefined || !Number.isFinite(x) ? null : x + (logical - whole) * g.spacing;
          };
          drawEventMarkers(svg, markers, { svgNode, clipUrl, xOfTime, width, height, ticks: viewFlagsNow.eventTicks });
        }
      }
      if (paperPlan && width > 0 && height > 0) { // no size while its tab is hidden: drawn again when it has one
        const opens = allCandles.map(({ source }) => Date.parse(source.open_time));
        const seen = paperPicture(g.range);
        // The scale maps whole indexes reliably (a half index reads 0): whole index + part of a candle.
        const xOf = (place) => { const whole = Math.floor(place); const x = xOfIndex(whole); return x + (place - whole) * g.spacing; };
        const zones = host.under?.querySelector(".practice-under .practice-zones") ?? underLayer(svg, host.under, { svgNode, width: g.width, height: g.height, paneHeight: height, plotRight: width - rightStrip });
        const group = svgNode("g", { class: "paper-plan", "clip-path": clipUrl, "data-paper-signal": paperPlan.key });
        svg.insertBefore(group, svg.querySelector(".event-markers")); // under the event markers
        const own = paperOwn ? opens.indexOf(paperPlan.own) : -1;
        const column = width - rightStrip - paperGap - levelColumn; // the right edge of the names' column, and of the box
        const right = column - paperLabels - 4;
        const from = placeOf(opens, timeframeMs, paperPlan.from);
        const boxOf = (node) => { const { x, y, width: w, height: h } = node.getBBox(); return { x, y, w, h }; };
        const texts = legendRects(host).map(({ x, y, width: w, height: h }) => ({ x, y, w, h }));
        // The event markers' own line of words, never covered, and the small tags that come with it.
        const noteOf = svg.querySelector(".event-markers-note");
        const marked = noteOf ? [{ ...boxOf(noteOf), firm: true }, ...[...svg.querySelectorAll(".event-markers .event-tag")].map(boxOf)] : [];
        const others = [...texts, ...marked, ...[...svg.querySelectorAll(".practice-badge, .practice-box-texts text")].map(boxOf)];
        if (seen) {
          drawPaperSignal({ zones, over: group }, paperPlan, { svgNode, xOf, yOf: g.priceY, left: 0, right, labels: { x: right + 4, right: column, far: width - rightStrip - paperGap, top: Math.max(0, ...texts.filter((one) => one.x + one.w > right).map((one) => one.y + one.h)) }, top: 0, bottom: height, hi: seen.hi, lo: seen.lo, turns: seen.turns,
            spacing: g.spacing, last: opens.length - 1, candles: seen.candles, curves: paperCurves, own: own < 0 ? null : own, from, to: placeOf(opens, timeframeMs, paperPlan.to ?? NaN), limit: placeOf(opens, timeframeMs, paperPlan.limit ?? NaN), cut: placeOf(opens, timeframeMs, paperPlan.cut ?? NaN), size: paperSize, narrow: paperNarrow, blocks: others, key: paperPlan.key,
            open: () => practice?.openPaper(paperPlan.key) });
          showPaperWords(paperPlan, { own: paperOwn, frame: own >= Math.floor(g.range.from) && own >= 0 && xOf(from) >= 0 && xOf(from) <= right, curves: paperCurves.length > 0, turns: seen.turns });
        }
        // A name of the chart's own lines that would touch one of the signal's, or a key level's name already there, is not written; its line stays.
        const taken = [...group.querySelectorAll(".paper-plan-label, .paper-ends, .paper-badge")].map(boxOf);
        for (const label of svg.querySelectorAll(".smc-overlay text")) {
          const at = boxOf(label);
          if (taken.some((one) => at.x < one.x + one.w && one.x < at.x + at.w && at.y < one.y + one.h && one.y < at.y + at.h)) label.remove(); else if (label.matches(".key-level")) taken.push(at);
        }
      }
      // #516 chart views: the overlap rule, after every label of the Single chart is drawn.
      yieldOverlappingLabels(svg);
    }
    if (ctx.layer || footprintLayer) {
      const from = Math.max(0, Math.floor(g.range.from));
      const to = Math.min(allCandles.length - 1, Math.ceil(g.range.to));
      const firstOpen = Date.parse(allCandles[0].source.open_time);
      const geometry = {
        svg, stage: host.under, over: host.over, width: g.width, height: g.height, left: 0, plotWidth: width, priceTop: top, priceHeight: height,
        priceY: g.priceY, xOf: (index) => xOfIndex(from + index), candles: allCandles.slice(from, to + 1), allCandles,
        view: { start: from }, liveStart, spacing: g.spacing, priceDecimals,
        priceMin: g.priceAt(height) ?? 0, priceMax: g.priceAt(top) ?? 0,
        timeX: (ms) => g.chart.timeScale().logicalToCoordinate((ms - firstOpen) / timeframeMs - 0.5),
      };
      if (footprintLayer) {
        const right = width - ((ladderShown || footprintColumn) && !ctx.compact ? LADDER_STRIP : 0);
        if (ctx.needsCard) Object.assign(ctx.needsCard.root.style, { left: `${Math.round(width - LADDER_STRIP)}px`, width: `${LADDER_STRIP}px` });
        const drawn = drawFootprint(document, geometry, footprintState, { step: ctx.footprintStep?.() ?? "auto", profile: footprintVp ? { right, width: footprintVpStrip } : null, label: main, recordedText,
          stacked: extras.stacked ? { minRows: extras.minRows, ratio: extras.ratio } : null });
        ctx.footprintRowStep = drawn.rowStep;
        // #516 Item 2: price/CVD divergences, information only (never a signal).
        for (const mark of cvd?.marks ?? []) {
          const x = geometry.xOf(mark.index - from);
          const candle = allCandles[mark.index];
          const y = mark.kind === "bearish" ? g.priceY(candle.values.high.numeric) : g.priceY(candle.values.low.numeric);
          if (!Number.isFinite(x) || x < 0 || x > width || y === null) continue;
          const flag = svgElement("text", { x, y: mark.kind === "bearish" ? y - 6 : y + 14, class: `cvd-divergence ${mark.kind}`, "text-anchor": "middle", "data-index": mark.index }, "⚑");
          const tip = svgElement("title", {}, `Price/CVD divergence (${mark.kind === "bearish" ? "higher high, lower CVD" : "lower low, higher CVD"}) — information only, never a signal`);
          flag.append(tip);
          svg.append(flag);
        }
        // The DOM ladder follows the footprint's row size.
        if (ctx.ladder && ladderState && ctx.ladderStep !== drawn.rowStep) {
          ctx.ladderStep = drawn.rowStep;
          ctx.ladder.update(ladderState, { step: ctx.ladderStep, strip: ctx.ladderStrip });
        }
      } else ctx.layer(geometry);
    }
    // #516 chart hover: the shared tip box, after everything is drawn.
    chartTips(host.stage, svg, { width, height });
  });
  if (main) watchLegend(host);

  // The Select tool: a click (not a drag) on a drawing selects it; elsewhere clears the selection.
  if (main) {
    let down = null;
    host.stage.onpointerdown = (event) => { down = drawingState.tool === "cursor" ? { x: event.clientX, y: event.clientY } : null; };
    host.stage.onpointerup = (event) => {
      if (!down || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 4) { down = null; return; }
      down = null;
      if (event.target.closest?.(".drawing-delete, .strategy-marker, .html-legend, .pane-headers")) return;
      const rect = host.overlay.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      const nodes = [...host.overlay.querySelectorAll(".user-drawing[data-drawing-index]")].reverse();
      const hit = nodes.find((node) => [...node.querySelectorAll("line, rect, text")].some((part) => hitsDrawingPart(part, x, y)));
      const key = ctx.drawingKey;
      const index = hit ? Number(hit.dataset.drawingIndex) : null;
      const next = hit && key ? { key, index, drawing: loadDrawings(localStorage, key)[index] } : null;
      if ((next?.index ?? null) === (drawingState.selected?.index ?? null) && next?.key === drawingState.selected?.key) return;
      drawingState.selected = next;
      host.redraw();
    };
  }

  // Drawing tools: while a tool is active the overlay takes the clicks.
  const tool = main ? drawingTool(drawingState.tool) : null;
  host.overlay.classList.toggle("drawing-active", Boolean(tool && tool.clicks > 0));
  host.overlay.onclick = (event) => {
    if (!main || !tool || tool.clicks === 0) return;
    const rect = host.overlay.getBoundingClientRect();
    const g = host.helpers();
    const index = g.indexAt(event.clientX - rect.left);
    const price = g.priceAt(event.clientY - rect.top);
    if (index === null || !Number.isFinite(price) || price <= 0 || event.clientY - rect.top > g.paneHeight) return;
    drawingState.pending.push({ time: allCandles[index].source.close_time, price });
    if (drawingState.pending.length >= tool.clicks) {
      const drawingKey = drawingsKey(snapshot.instrument_id, snapshot.timeframe);
      const drawing = createDrawing(tool.id, drawingState.pending, $("#drawing-note-text")?.value);
      drawingState.pending = [];
      if (drawing) saveDrawings(localStorage, drawingKey, [...loadDrawings(localStorage, drawingKey), drawing]);
    }
    const status = $("#drawing-status");
    if (status) status.textContent = drawingStatusText();
    host.redraw();
  };

  // Legend: one line that collapses ("N indicators ▸"). #635 C1: it opens
  // expanded (the owner's collapse choice is remembered) and shows each
  // series' latest value, or the hovered candle's value while hovering.
  const valueAt = new Map();
  const seriesKeys = [];
  let supertrendLegend = null;
  const legendLine = host.legend;
  legendLine.replaceChildren();
  const rowsChosen = rowsForSet(preferences.mode === "pro" ? "pro" : "beginner").filter((row) => rowActive(row, activeSeries(preferences)));
  // #652 L5: on live-only panels (and Futures research data) indicators are not
  // drawn, so their chips are not listed; one line says so instead.
  const drawnOnly = liveOnly || Boolean(futures) || Boolean(gold);
  const drawn = (row) => overlayModels.some((item) => row.ids.includes(item.id)) || paneModels.some((pane) => row.ids.includes(pane.id) || row.id === pane.id)
    || (row.id === "volume-profile" && Boolean(wholeProfile)) || (row.id === "prev-hl" && priceLines.length > 0)
    || (HINT_ROWS.has(row.id) && studies.some((study) => study.id === row.id && study.shapes.length > 0))
    || (row.id === KEY_LEVELS_ROW && main && studies.some((study) => study.id === row.id));
  const rowsActive = drawnOnly ? rowsChosen.filter(drawn) : rowsChosen;
  const notDrawn = rowsChosen.length - rowsActive.length;
  const toggle = element("button", "", "legend-toggle");
  toggle.type = "button";
  ctx.legendOpen ??= loadLegendOpen(globalThis.localStorage);
  const body = element("span", undefined, "legend-body");
  const setOpen = (open) => {
    ctx.legendOpen = open;
    body.hidden = !open;
    toggle.textContent = `${rowsActive.length} indicator${rowsActive.length === 1 ? "" : "s"} ${open ? "▾" : "▸"}`;
    toggle.setAttribute("aria-expanded", String(open));
  };
  toggle.addEventListener("click", () => { setOpen(!ctx.legendOpen); saveLegendOpen(globalThis.localStorage, ctx.legendOpen); });
  const valueSpan = (key, color, decimals, percent = false) => {
    const span = element("span", "—", "legend-value");
    span.dataset.series = key;
    span.style.color = color;
    seriesKeys.push({ key, decimals, percent });
    return span;
  };
  for (const row of rowsActive) {
    const group = element("span", undefined, "legend-study");
    group.dataset.study = row.id;
    const name = element("button", row.name, "legend-name");
    name.type = "button";
    name.title = `${row.name} settings`;
    name.setAttribute("aria-label", `${row.name} settings`);
    name.addEventListener("click", () => chartHandlers.onStudy("settings", row.id));
    group.append(name);
    // #660 C7: Supertrend shows only its active side at the legend's candle ("ST ▲ 45,502.02").
    if (row.id === "supertrend") {
      const up = overlayModels.find((item) => item.className === "supertrend-up");
      const down = overlayModels.find((item) => item.className === "supertrend-down");
      if (up || down) {
        group.append(element("span", "ST ", "legend-label legend-supertrend"));
        const span = element("span", "—", "legend-value legend-supertrend-value");
        span.dataset.supertrend = "1";
        group.append(span);
        supertrendLegend = { span, up: up?.data ?? [], down: down?.data ?? [], upColor: up?.color, downColor: down?.color };
      }
    }
    for (const overlay of overlayModels.filter((item) => row.ids.includes(item.id) && row.id !== "supertrend")) {
      const label = element("span", `${overlay.label} `, `legend-label legend-${overlay.className}`);
      label.style.color = overlay.color;
      group.append(label, valueSpan(overlay.className, overlay.color, priceDecimals));
      if (overlay.note) {
        const note = element("span", overlay.note, "legend-warmup");
        note.dataset.series = overlay.className;
        note.title = `${overlay.label}: the period is longer than about a third of the ${allCandles.length} loaded candles, so its first values are not comparable with a full-history chart. Points before 3 × period candles are not drawn.`;
        group.append(note);
      }
      valueAt.set(overlay.className, overlay.data);
    }
    if (row.id === "volume-profile" && wholeProfile) {
      const text = element("span", profileLegend(profile, vpSettings.range), "legend-label legend-volume-profile");
      text.style.color = VOLUME_PROFILE_COLOR;
      group.append(text);
    }
    const hintLegend = HINT_ROWS.has(row.id) ? studies.find((study) => study.id === row.id)?.legend : null;
    if (hintLegend) group.append(element("span", hintLegend(formatPrice), `legend-label legend-${row.id}`));
    if (row.id === "prev-hl" && priceLines.length) group.append(element("span", priceLines.map((line) => `${line.title} ${formatPrice(line.price)}`).join(" · "), "legend-label legend-levels"));
    const remove = element("button", "✕", "legend-remove");
    remove.type = "button";
    remove.dataset.control = `legend-remove-${row.id}`;
    remove.setAttribute("aria-label", `Remove ${row.name}`);
    remove.title = `Remove ${row.name}`;
    remove.addEventListener("click", () => chartHandlers.onStudy("remove", row.id));
    group.append(remove);
    body.append(group);
  }
  if (studies.some((study) => !HINT_ROWS.has(study.id) && study.shapes.length)) body.append(element("span", "SMC · visual aid, not evidence", "legend-label legend-smc"));
  // #667 M6 (review): one note, only when a drawn indicator received live
  // points; a drawn served indicator without live points is named (it keeps its
  // "at … (last …)" value note). Browser studies and the profile are computed on
  // every candle shown, live ones included; indicators not drawn are not counted.
  if (live.length) {
    const drawnIds = (row) => row.ids.filter((id) => enabled.includes(id) && (BROWSER_STUDY_IDS.includes(id) || overlayModels.some((item) => item.id === id) || paneModels.some((pane) => pane.id === id)));
    const liveRow = (row) => row.kind !== "backend" || (row.id === "volume-profile" ? Boolean(wholeProfile) : drawnIds(row).every((id) => BROWSER_STUDY_IDS.includes(id) || extendedIds.has(id)));
    const drawnRows = rowsActive.filter((row) => row.kind !== "candles" && (drawn(row) || (row.kind === "browser" && studyData)));
    const note = liveLegendNote({ live: drawnRows.filter(liveRow).map((row) => row.name), stale: drawnRows.filter((row) => !liveRow(row)).map((row) => row.name) });
    if (note) body.append(element("span", note, "legend-label legend-live-note"));
  }
  if (rowsActive.length) legendLine.append(toggle, body);
  setOpen(ctx.legendOpen);
  // #660 C9: which candle the legend, pane headers and axis tags describe, and
  // a way back to the latest candle when it is off-screen.
  const legendAt = element("span", "", "legend-label legend-at");
  legendAt.id = main ? "chart-legend-at" : "";
  const latestButton = element("button", "Latest ▸", "legend-latest");
  latestButton.type = "button";
  latestButton.dataset.control = "legend-latest";
  latestButton.title = "Show the latest candle (its values in the legend and on the axis)";
  latestButton.setAttribute("aria-label", latestButton.title);
  latestButton.hidden = true;
  latestButton.addEventListener("click", () => { ctx.pinned = null; host.chart?.timeScale().scrollToRealTime(); });
  if (rowsActive.length) legendLine.append(legendAt, latestButton);
  // #660 A2: on Futures the drawn indicators are computed on the research candles.
  if (research && rowsActive.length) {
    const tag = element("span", RESEARCH_LABEL_TEXT, "legend-label legend-research");
    tag.id = main ? "chart-legend-research" : "";
    tag.title = "Computed in the browser on the Futures research candles (display only, not evidence).";
    legendLine.append(tag);
  }
  if (footprintHidden.length) {
    const names = footprintHidden.map((row) => row.name);
    const note = element("span", `${names.length} indicator${names.length === 1 ? "" : "s"} hidden in Footprint view — switch to Candlesticks to see them: ${names.join(", ")}`, "legend-label legend-footprint-hidden");
    note.title = "These draw over candle bodies or need the candle chart; the footprint keeps moving averages, VWAP, Bollinger Bands, previous highs / lows, the volume profile (since connect) and the Volume, RSI, MACD and ATR panes.";
    legendLine.append(note);
  }
  if (notDrawn) {
    // Bundle 13: on live panels the note names them and says where the full set is.
    const missing = rowsChosen.filter((row) => !rowsActive.includes(row)).map((row) => row.name);
    const note = element("span", futures
      ? `${notDrawn} indicator${notDrawn === 1 ? "" : "s"} not drawn on Futures research data`
      : `Not drawn on live panels: ${missing.join(", ")}. The full set is in Single view.`, "legend-label legend-not-drawn");
    note.title = futures ? "MACD, Stochastic, CCI and realized volatility come from the backend for validated Spot snapshots only." : "Indicators need a validated snapshot; live-only candles are display only.";
    legendLine.append(note);
  }
  // #652 D1 (#651): the live book depth label, or why it is not drawn.
  const depth = main ? ctx.depthStatus?.({ symbol: snapshot.symbol, wide: ladderWide }) : null;
  if (depth) {
    const line = element("span", depth.text, "legend-label legend-depth");
    line.id = "chart-depth-status";
    line.dataset.shown = String(depth.shown);
    legendLine.append(line);
    ctx.depthLegend = line;
  }
  // #705: the recorded (OF5) state on the Single footprint (days drawn, not pulled, unverified).
  if (main && recordedText) {
    const line = element("span", recordedText, "legend-label legend-recorded");
    line.id = "chart-recorded-status";
    legendLine.append(line);
  }
  // #516 Item 2: what the footprint reading aids are (and are not).
  // Its own line, short and clipped (never wraps over the recorded line); the full wording is the hover title.
  const extrasText = main && footprintView && (extras.stacked || extras.cvd)
    ? `Reading aids — not evidence${extras.stacked ? ` · stacked: diagonal ≥ ${extras.ratio}:1, ≥ ${extras.minRows} rows` : ""}${extras.cvd ? " · CVD: real trades, gaps not bridged" : ""}` : "";
  if (extrasText) {
    const line = Object.assign(element("span", extrasText, "legend-label legend-orderflow-extras"), { id: "chart-orderflow-extras" });
    line.title = [
      EXTRAS_NOTE,
      extras.stacked ? `Stacked imbalance zones: diagonal rule — buy row ask ≥ ${extras.ratio}× the bid of the row below (sell: bid ≥ ${extras.ratio}× the ask above), ${extras.minRows}+ rows in a row. The cell colours keep their same-row rule. Hover a zone's edge for details.` : "",
      extras.cvd ? `CVD pane: running sum of real ask − bid volume per candle, reset ${CVD_RESETS.find((item) => item.id === extras.reset)?.label ?? extras.reset}. Candles without trades are gaps; the line is never bridged or estimated.` : "",
    ].filter(Boolean).join("\n");
    legendLine.append(line);
  }
  legendLine.hidden = !rowsActive.length && !notDrawn && !depth && !footprintHidden.length && !(main && recordedText) && !extrasText;

  // Pane headers: title, values and tools (collapse, move) on each sub-pane.
  host.paneHeaders = [];
  host.stage.querySelectorAll(".indicator-pane").forEach((node) => node.remove());
  const headers = host.stage.querySelector(".pane-headers");
  paneModels.forEach((pane, index) => {
    const header = element("div", undefined, `indicator-pane pane-${pane.id}${pane.collapsed ? " collapsed" : ""}`);
    header.dataset.pane = pane.id;
    header.dataset.collapsed = String(pane.collapsed);
    header.append(element("span", pane.title, "legend-title"));
    for (const series of pane.series) {
      const label = element("span", ` ${series.label} `, `legend-label legend-${series.className}`);
      label.style.color = series.color;
      header.append(label, valueSpan(series.key, series.color, pane.id === "volume" ? 2 : PRICE_UNIT_INDICATORS.has(pane.id) ? priceDecimals : 2, series.percent));
      valueAt.set(series.key, series.data);
    }
    // #516 Item 2: the CVD pane is not an indicator pane (no collapse / move tools, which also overprinted its title).
    if (main && pane.id !== "volume" && pane.id !== "of-cvd") {
      const tools = element("span", undefined, "pane-tools");
      for (const [action, glyph, label] of [
        ["collapse", pane.collapsed ? "▸" : "▾", `${pane.collapsed ? "Expand" : "Collapse"} the ${pane.title} pane`],
        ["up", "↑", `Move the ${pane.title} pane up`],
        ["down", "↓", `Move the ${pane.title} pane down`],
      ]) {
        const button = element("button", glyph, "pane-tool");
        button.type = "button";
        button.dataset.paneAction = action;
        button.dataset.pane = pane.id;
        button.title = label;
        button.setAttribute("aria-label", label);
        if (action === "collapse") button.setAttribute("aria-expanded", String(!pane.collapsed));
        button.addEventListener("click", () => chartHandlers.onPane(action, pane.id, panes.map((item) => item.definition.id)));
        tools.append(button);
      }
      header.append(tools);
    }
    headers.append(header);
    host.paneHeaders.push(header);
  });
  host.layoutPanes();

  // Crosshair: the readout (OHLC + values) follows it; other panels follow too.
  const inspect = (index, hovering = false) => {
    const candle = allCandles[Math.max(0, Math.min(allCandles.length - 1, index))];
    const time = seconds(candle.source.open_time);
    const exactReadouts = [];
    ctx.hovering = hovering;
    target.dataset.legendMode = hovering ? "hover" : "latest";
    // #660 C9: every legend and pane-header value is for this candle (the hovered
    // one, else the last on screen), the same candle the axis tags show.
    const lastIndex = allCandles.length - 1;
    const atIndex = allCandles.indexOf(candle);
    legendAt.textContent = `at ${candle.source.open_time.slice(0, 16).replace("T", " ")} UTC${hovering ? "" : atIndex === lastIndex ? " · latest" : " · last on screen"}`;
    latestButton.hidden = hovering || atIndex >= lastIndex;
    if (supertrendLegend) {
      const up = legendPoint(supertrendLegend.up, time);
      const down = legendPoint(supertrendLegend.down, time);
      const active = up ?? down;
      supertrendLegend.span.textContent = active ? `${up ? "▲" : "▼"} ${formatDisplayNumber(String(active.value), priceDecimals)}` : "—";
      supertrendLegend.span.style.color = (up ? supertrendLegend.upColor : supertrendLegend.downColor) ?? "";
      if (active) exactReadouts.push(`supertrend-${up ? "up" : "down"}: ${active.value}`);
    }
    const earlier = new Map();
    for (const node of host.stage.querySelectorAll(".legend-value[data-series]")) {
      const data = valueAt.get(node.dataset.series);
      // #663 X1: nothing hovered and no value at this candle (the indicator stops
      // at the last validated / research candle, e.g. under live candles): its
      // last value, named with its candle; the axis tag shows the same value.
      // Hovering shows the hovered candle's value or "—"; exact-only series stay "—".
      let point = legendPoint(data, time);
      let at = "";
      if (!point && !hovering && !EXACT_SERIES.has(node.dataset.series) && Array.isArray(data)) {
        for (let index = data.length - 1; index >= 0; index -= 1) {
          if (data[index].time <= time && "value" in data[index]) { point = data[index]; break; }
        }
        if (point) {
          const iso = new Date(point.time * 1000).toISOString();
          const when = iso.slice(0, 10) === candle.source.open_time.slice(0, 10) ? iso.slice(11, 16) : iso.slice(0, 16).replace("T", " ");
          at = `at ${when} UTC (${snapshot.futures || snapshot.gold ? "last research candle" : "last validated"})`;
        }
      }
      const meta = seriesKeys.find((item) => item.key === node.dataset.series);
      const decimals = meta?.decimals ?? 2;
      // #667 M6: the "at … (last research candle)" note once per indicator, after its values.
      node.textContent = point ? (meta?.percent ? `${(point.value * 100).toFixed(1)}%` : formatDisplayNumber(String(point.value), decimals)) : "—";
      node.dataset.at = at ? "earlier" : "";
      const study = node.closest(".legend-study, .indicator-pane");
      if (at && study && !earlier.has(study)) earlier.set(study, at);
      if (point) exactReadouts.push(`${node.dataset.series}: ${point.value}`);
    }
    for (const study of host.stage.querySelectorAll(".legend-study, .indicator-pane")) {
      let note = study.querySelector(":scope > .legend-earlier");
      const text = earlier.get(study);
      if (!text) { note?.remove(); continue; }
      if (!note) {
        note = element("span", "", "legend-label legend-earlier");
        study.insertBefore(note, study.querySelector(":scope > .legend-remove, :scope > .pane-tools"));
      }
      note.textContent = `· ${text}`;
    }
    const values = candle.values;
    const at = allCandles.indexOf(candle);
    const previous = at > 0 ? allCandles[at - 1].values.close.numeric : null;
    const change = previous ? ((values.close.numeric - previous) / previous) * 100 : null;
    ctx.inspector.replaceChildren(
      element("span", `${candle.source.open_time.slice(0, 16).replace("T", " ")} UTC${candle.source.live ? " · LIVE — not validated" : ""}`, "readout-time"),
      ...[["O", values.open], ["H", values.high], ["L", values.low], ["C", values.close]].flatMap(([label, metric]) => [
        element("span", label, "readout-key"), element("span", formatDisplayNumber(metric.exact, priceDecimals), "readout-value"),
      ]),
      ...(change === null ? [] : [element("span", `${change >= 0 ? "+" : "−"}${Math.abs(change).toFixed(2)}%`, `readout-change change-${change >= 0 ? "up" : "down"}`)]),
      element("span", `Vol ${formatDisplayNumber(values.volume.exact, displayDecimals(values.volume.exact))} ${values.volume.unit}`, "readout-volume"),
    );
    const exact = candleInspectorText(candle, exactReadouts);
    ctx.inspector.title = `Exact returned values: ${exact}`;
    ctx.inspector.dataset.exact = exact;
    target.dataset.inspectedIndex = String(at);
    return candle;
  };
  ctx.crosshair = ({ index, user, keyboard, leave }) => {
    if (leave) { inspect(ctx.pinned ?? host.lastVisibleIndex(), ctx.pinned != null); return; }
    if (keyboard) ctx.pinned = index;
    const candle = inspect(index, true);
    if (user) ctx.onInspect?.(candle.source.close_time);
  };
  ctx.inspectAt = (closeTime) => {
    const index = closeIndex.get(Date.parse(closeTime));
    if (index === undefined) return;
    inspect(index, true);
    host.showTime(seconds(allCandles[index].source.open_time));
  };
  // #660 C9: not hovering, the legend follows the last candle on screen as the view moves.
  ctx.visibleChanged = () => { if (!ctx.hovering && ctx.pinned == null) inspect(host.lastVisibleIndex()); };
  if (!ctx.inspected || ctx.inspectedSnapshot !== ctx.lastSnapshot) {
    ctx.inspectedSnapshot = ctx.lastSnapshot;
    ctx.pinned = null;
    inspect(host.lastVisibleIndex());
  } else {
    if (ctx.hovering || ctx.pinned != null) inspect(Number(target.dataset.inspectedIndex ?? allCandles.length - 1), Boolean(ctx.hovering));
    else inspect(host.lastVisibleIndex());
  }
  ctx.inspected = true;

  // Notes and the view toolbar.
  ctx.notes.replaceChildren();
  // #631 R0.2 / #660 A5: an unreadable ladder is hidden; how to get it back
  // is said once, in the legend's live book depth line (not here as well).
  // #652 F1: a research snapshot, never "fresh"; funding and basis as served.
  if (main && futures) {
    const note = element("p", undefined, "futures-research-note");
    note.id = "chart-futures-research";
    // #660 A3: plain words; exact served values on hover.
    note.append(element("strong", plainResearchLabel(futures.asOf)),
      ` · ${snapshot.symbol} perpetual ${timeframeLabel(snapshot.timeframe)} candles. Candles after the dashed LIVE line are live and not evidence. Strategy markers and Record my decision are Spot only.`);
    note.title = `${futures.label} (fetched_at ${futures.asOf ?? "not recorded"}; GET /api/research/futures/${snapshot.symbol})`;
    ctx.notes.append(note);
    // #713: the gold perpetual is not broker spot gold; at 1d the API says no mark is stored.
    if (snapshot.symbol === "XAUUSDT") {
      const xau = element("p", `${XAU_NOTE}.`, "futures-facts futures-xau-note");
      xau.id = "chart-xau-note";
      ctx.notes.append(xau);
    }
    const markReason = futures.body?.mark_unavailable_reason;
    if (typeof markReason === "string" && markReason.startsWith("MARK_NOT_STORED_AT_1D")) {
      const markNote = element("p", `No mark price at 1d: ${markReason}`, "futures-facts futures-mark-note");
      markNote.id = "chart-mark-note";
      ctx.notes.append(markNote);
    }
    const facts = plainFacts(futures.body);
    const details = element("p", facts.text, "futures-facts");
    details.id = "chart-futures-facts";
    details.title = `Exact values as served:\n${facts.title}`;
    ctx.notes.append(details);
  }
  if (main && gold) {
    const note = element("p", undefined, "futures-research-note gold-research-note");
    note.id = "chart-gold-research";
    note.append(element("strong", `RESEARCH ONLY · ${goldDataToText(gold.asOf)}`),
      ` · PAXG/USDT ${timeframeLabel(snapshot.timeframe)} candles from the gold-study files: a fixed snapshot that ends at its fetch time, not live data. Strategy markers and Record my decision are off here.`);
    note.title = `${gold.label} (fetched_at ${gold.asOf ?? "not recorded"}; file sha256 ${gold.body?.provenance?.file_sha256 ?? "not served"}; GET /api/research/gold/${GOLD_SYMBOL})`;
    ctx.notes.append(note);
  }
  if (main && liveOnly) {
    const note = element("p", undefined, "live-only-note");
    note.id = "chart-live-only";
    note.append(element("strong", "Live view — not evidence"),
      ` · ${timeframeLabel(snapshot.timeframe)} candles from the public Binance stream (REST history + kline stream). Indicators, plain reading, strategy markers and Record my decision need a validated snapshot (a served timeframe) and are off here.`);
    ctx.notes.append(note);
  }
  if (main && ctx.offerLive && !live.length && snapshot.data_quality?.status === "STALE") {
    const offer = element("p", `Snapshot is STALE: the last validated candle closed ${isoText(response.candles.at(-1).source.close_time)}. `, "stale-offer");
    offer.id = "chart-stale-offer";
    const button = element("button", "Turn on the live view", "ghost-button");
    button.type = "button";
    button.addEventListener("click", () => ctx.offerLive());
    offer.append(button, element("span", " (display only, never evidence)"));
    ctx.notes.append(offer);
  }
  renderChartToolbar(snapshot, toolbarPreferences, ctx);
}

// Zoom, pan, reset and price-scale mode for one chart (display only).
function renderChartToolbar(snapshot, preferences, ctx) {
  const toolbar = ctx.toolbar;
  const host = ctx.host;
  const chartView = ctx.view;
  toolbar.replaceChildren();
  toolbar.setAttribute("role", "toolbar");
  toolbar.setAttribute("aria-label", "Chart view controls (display only)");
  const button = (action, label, title, onClick, pressed) => {
    const node = element("button", label, "chart-tool");
    node.type = "button";
    node.dataset.chartAction = action;
    node.title = title;
    node.setAttribute("aria-label", title);
    if (pressed !== undefined) node.setAttribute("aria-pressed", String(pressed));
    node.addEventListener("click", () => { onClick(); updateRange(); });
    return node;
  };
  const range = element("span", "", "chart-view-range");
  if (ctx === MAIN_CHART) range.id = "chart-view-range";
  range.setAttribute("role", "status");
  // #660 B1: the scale text and the Auto button follow the chart's real
  // autoscale state (a price-axis drag turns it off, as in the Bookmap).
  const scaleText = () => {
    const word = chartView.scale === "percent" ? "%" : chartView.scale === "log" ? "Log" : "Linear";
    return host.autoScale() ? (word === "Linear" ? "Auto" : `${word} · Auto`) : `${word} · manual (Auto off)`;
  };
  const updateRange = () => {
    range.textContent = `${host.visibleText()} · scale: ${scaleText()}`;
    autoButton?.setAttribute("aria-pressed", String(chartView.scale === "auto" && host.autoScale()));
  };
  let autoButton = null;
  ctx.rangeChanged = updateRange;
  ctx.scaleChanged = updateRange;
  const zoomGroup = element("span", undefined, "chart-tool-group");
  zoomGroup.setAttribute("role", "group");
  zoomGroup.setAttribute("aria-label", "Zoom and pan");
  zoomGroup.append(
    button("zoom-in", "+", "Zoom in (also mouse wheel or + key on the chart)", () => host.zoom(1 / ZOOM_STEP)),
    button("zoom-out", "−", "Zoom out (also mouse wheel or - key on the chart)", () => host.zoom(ZOOM_STEP)),
    button("pan-left", "◀", "Show earlier candles (also drag the chart or Shift+←)", () => host.pan(-10)),
    button("pan-right", "▶", "Show later candles (also drag the chart or Shift+→)", () => host.pan(10)),
    button("reset", "Reset", (ctx.footprintBarsShown ?? ctx.resetBars) ? `Show the last ${ctx.footprintBarsShown ?? ctx.resetBars} candles with the Auto scale (also double-click the chart)` : "Show every candle with the Auto scale (also double-click the chart)", () => {
      chartView.scale = "auto";
      host.reset();
      renderChart(snapshot, preferences, ctx);
    }),
  );
  const scaleGroup = element("span", undefined, "chart-tool-group");
  scaleGroup.setAttribute("role", "group");
  scaleGroup.setAttribute("aria-label", "Price scale");
  for (const [mode, label, title] of [
    ["auto", "Auto", "Linear price scale fitted to the visible candles"],
    ["log", "Log", "Logarithmic price scale"],
    ["percent", "%", "Percent change from the first visible candle"],
  ]) {
    const node = button(`scale-${mode}`, label, title, () => {
      chartView.scale = mode;
      if (mode === "auto") host.setAutoScale(true);
      renderChart(snapshot, preferences, ctx);
    }, mode === "auto" ? chartView.scale === "auto" && host.autoScale() : chartView.scale === mode);
    if (mode === "auto") autoButton = node;
    scaleGroup.append(node);
  }
  const attribution = element("a", "Charts: TradingView Lightweight Charts™", "chart-attribution");
  attribution.href = "https://www.tradingview.com/";
  attribution.target = "_blank";
  attribution.rel = "noopener noreferrer";
  toolbar.append(zoomGroup, range, scaleGroup, attribution);
  updateRange();
}


function renderCandles(snapshot) {
  const tbody = $("#candle-rows");
  tbody.replaceChildren();
  const response = snapshotCandles(snapshot);
  if (response.error) {
    const row = element("tr");
    row.append(element("td", response.error));
    row.firstChild.colSpan = 7;
    tbody.append(row);
    return;
  }
  for (const { source, values } of response.candles) {
    const row = element("tr");
    row.append(
      element("td", source.open_time),
      element("td", `${values.open.exact} ${stringValue(values.open.unit)}`),
      element("td", `${values.high.exact} ${stringValue(values.high.unit)}`),
      element("td", `${values.low.exact} ${stringValue(values.low.unit)}`),
      element("td", `${values.close.exact} ${stringValue(values.close.unit)}`),
      element("td", `${values.volume.exact} ${stringValue(values.volume.unit)}`),
      element("td", stringValue(source.market_data_id)),
    );
    tbody.append(row);
  }
}

function renderMetadata(snapshot) {
  const metadata = $("#snapshot-metadata");
  const sources = $("#source-list");
  metadata.replaceChildren();
  sources.replaceChildren();
  if (!snapshot) {
    metadata.append(element("div"));
    metadata.firstChild.append(element("dt", "Instrument / venue"), element("dd", "No snapshot loaded"));
    return;
  }
  const entries = [
    ["Exact instrument / symbol", `${stringValue(snapshot.instrument_id)} · ${stringValue(snapshot.symbol)}`],
    ["Venue", snapshot.venue_id],
    ["Timeframe", snapshot.timeframe],
    ["Returned candles", String(snapshot.candles.length)],
    ["As of", isoText(snapshot.as_of)],
    ["Freshness cutoff", isoText(snapshot.freshness_cutoff)],
    ["Requested as-of cutoff", snapshot.requested_as_of ? isoText(snapshot.requested_as_of) : "None · current read"],
    ["Temporal context", snapshot.temporal_context === "HISTORICAL" ? "HISTORICAL — NOT CURRENT" : snapshot.temporal_context],
    ["Snapshot ID", snapshot.snapshot_id],
    ["Quality report ID", snapshot.data_quality?.report_id],
    ["Quality status", snapshot.data_quality?.status],
    ["Underlying report status", snapshot.data_quality?.report_status],
    ["Quality policy version", snapshot.data_quality?.policy_version],
    ["Quality policy SHA-256", snapshot.data_quality?.policy_sha256],
    ["Comparison assessment", snapshot.data_quality?.comparison_assessment],
    ["Persisted", typeof snapshot.persisted === "boolean" ? String(snapshot.persisted) : undefined],
    ["Adapter version", snapshot.lineage?.adapter_version],
  ];
  for (const [label, value] of entries) {
    const cell = element("div");
    cell.append(element("dt", label), element("dd", stringValue(value)));
    metadata.append(cell);
  }
  const report = snapshot.data_quality?.report;
  if (report && typeof report === "object") {
    for (const key of ["assessed_at", "required_data_cutoff", "snapshot_id", "status"]) {
      if (report[key] === undefined) continue;
      const cell = element("div");
      cell.append(element("dt", `Report ${key}`), element("dd", stringValue(report[key])));
      metadata.append(cell);
    }
  }
  // Raw source-record IDs: count in view, list and copy on demand (UR1).
  const sourceIds = Array.isArray(snapshot.lineage?.source_record_ids) ? snapshot.lineage.source_record_ids : [];
  const details = element("details", undefined, "nested-details source-records");
  details.append(element("summary", `Source records (${sourceIds.length})`));
  const copy = element("button", "Copy source record IDs", "ghost-button");
  copy.type = "button";
  copy.disabled = !sourceIds.length;
  const copied = element("span", "", "card-note");
  copied.setAttribute("role", "status");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(sourceIds.map(stringValue).join("\n"));
      copied.textContent = `Copied ${sourceIds.length} IDs.`;
    } catch {
      copied.textContent = "Copy is not available here; select the IDs below instead.";
    }
  });
  details.append(copy, copied, element("p", sourceIds.length ? sourceIds.map(stringValue).join(" · ") : "No source record IDs were supplied.", "id-list"));
  for (const source of snapshot.lineage?.sources ?? []) {
    const item = element("div", undefined, "source-item");
    item.append(element("strong", stringValue(source.provider_id ?? source.source_record_id ?? "Source record")));
    const fields = [
      "source_record_id",
      "provider_id",
      "provider_version",
      "provider_event_time",
      "retrieval_time",
      "availability_time",
      "raw_schema_version",
      "adapter_version",
      "content_sha256",
      "licensing_reference",
    ];
    for (const key of fields) {
      if (source[key] === undefined || source[key] === null) continue;
      item.append(element("div", `${key}: ${stringValue(source[key])}`));
    }
    details.append(item);
  }
  sources.append(details);
}

function renderPlainReading(snapshot) {
  const target = $("#plain-reading");
  if (!target) return;
  target.replaceChildren();
  const reading = plainReading(snapshot);
  if (!reading.items.length) {
    target.hidden = true;
    return;
  }
  target.hidden = false;
  const row = element("div", undefined, "plain-reading-row");
  row.append(element("strong", "Plain reading", "plain-reading-title"));
  for (const item of reading.items) {
    const chip = element("span", item.text, "reading-chip");
    chip.dataset.tone = item.tone;
    if (item.exact) chip.title = `Exact backend values: ${item.exact}`;
    row.append(chip);
  }
  target.append(row, element("p", reading.note, "card-note"));
}

export async function mountCharts({ desk }) {
  const history = $("#history-select");
  const cutoff = $("#as-of-input");
  const refreshButton = $("#refresh-button");
  const controlError = $("#control-error");
  const workspace = $("#charts-workspace");
  let symbols = [];
  let snapshot = null;
  let requestSequence = 0;
  let markerRequestSequence = 0;
  let refreshInFlight = false;
  let preferences = loadPreferences(localStorage);
  const selected = { instrumentId: null, timeframe: null };
  let autoRefresh = { schedule() {} };
  // The selection that already had its one stale-open refresh (#631 R0.3).
  let staleRefreshKey = null;
  // LV1: off until the owner turns it on with the toolbar chip.
  let onLiveFrame = () => {};
  let indicatorDialog = { open: () => {}, remove: () => {}, refresh: () => {} };
  const live = mountLiveView({ document, onFrame: () => onLiveFrame() });
  // Live candles for display only (never stored, never sent anywhere).
  const displayLive = (candle, symbol) => {
    const base = String(symbol).replace(/USDT$/, "");
    const metric = (key, unit) => ({ exact: String(candle[key]), numeric: candle[key], unit });
    return {
      source: { open_time: new Date(candle.openTime).toISOString(), close_time: new Date(candle.closeTime).toISOString(), live: true, closed: candle.closed, market_data_id: null },
      values: { open: metric("open", "USDT"), high: metric("high", "USDT"), low: metric("low", "USDT"), close: metric("close", "USDT"), volume: metric("volume", base) },
    };
  };
  const liveDisplayCandles = (market, symbol, interval = selected.timeframe) => {
    const state = live.state();
    if (!state || !symbol || state.market !== market || state.symbol !== symbol || state.interval !== interval) return [];
    return [...state.candles.values()].map((candle) => displayLive(candle, symbol));
  };
  // #613 F7: a live-only short timeframe (1m–30m) on the single chart. The
  // shared selection (other tabs) keeps its validated timeframe; only the
  // chart shows the public stream, labelled "Live view — not evidence".
  let liveTimeframe = null;
  const chartTimeframe = () => liveTimeframe ?? selected.timeframe;
  const selectedSymbol = () => symbols.find((item) => item.instrument_id === selected.instrumentId)?.symbol ?? null;
  const liveMainSource = () => {
    const symbol = selectedSymbol();
    return symbol ? { snapshot_id: `live-${liveTimeframe}`, instrument_id: selected.instrumentId, symbol, timeframe: liveTimeframe, venue_id: "BINANCE-SPOT",
      data_quality: { status: "LIVE" }, indicators: {}, spot_analysis: {}, candles: [] } : null;
  };
  // #652 F1: with Futures selected the Single chart reads the OF2 research API
  // (perpetual candles for the chart interval); the live view draws on top.
  let futuresState = { key: null, loading: false, error: null, source: null };
  let futuresNoData = () => null;
  let refusedForView = () => null;
  let goldDeskState = () => null;
  let futuresSymbol = () => null;
  const futuresView = () => document.body.dataset.market === "futures";
  const loadFutures = async () => {
    const symbol = futuresSymbol();
    const interval = chartTimeframe();
    if (!futuresView() || !symbol || !interval) return;
    const key = `${symbol}|${interval}`;
    const heading = $("#chart-heading");
    if (heading) heading.textContent = symbolButtonLabel("futures", symbol);
    if (futuresState.key === key) return;
    futuresState = { key, loading: true, error: null, source: null };
    showFuturesChip();
    renderDecisionPanel(snapshot);
    const result = await readFutures(globalThis.fetch, symbol, interval, FUTURES_LIMIT);
    if (futuresState.key !== key) return;
    const candles = result.body?.perp_candles;
    noteFuturesInterval(symbol, interval, result);
    futuresState = Array.isArray(candles) && candles.length
      ? { key, loading: false, error: null, source: futuresSource(result.body) }
      : { key, loading: false, source: null, error: result.error ?? { status: 200, code: null, reason: "The Futures research API returned no perpetual candles." } };
    redrawChart();
    showFuturesChip();
    refreshFuturesState();
    renderDecisionPanel(snapshot);
    scheduleFuturesReread();
    focusPendingSignal();
  };
  // "Show on chart" / "go" (owner, 2026-12-19): Futures, Single, the signal's coin and
  // timeframe; once that data is drawn, the chart shows the signal's candle with room
  // before it, and the page scrolls to the chart. Only on the owner's click.
  let pendingFocus = null;
  const focusPendingSignal = () => {
    const signal = pendingFocus;
    if (!signal || futuresState.key !== `${signal.coin}|${signal.timeframe}` || !futuresState.source) return;
    pendingFocus = null;
    const step = (TIMEFRAME_SECONDS[signal.timeframe] ?? 3600);
    const open = Date.parse(signal.candle_close_time) / 1000 - step;
    const last = Date.parse(futuresState.source.candles.at(-1)?.open_time ?? "") / 1000;
    if (!Number.isFinite(open) || !Number.isFinite(last)) return;
    // #516: the most recent candles of the "Show" choice, widened to keep the signal's candle in view.
    const first = Date.parse(futuresState.source.candles[0]?.open_time ?? "") / 1000;
    const range = focusWindow({ signalOpen: open, firstOpen: first, lastOpen: last, step, bars: showBars(MAIN_CHART.show) });
    if (!range) return;
    // A paper signal has its own height (picture): nothing of it is kept here.
    MAIN_CHART.focusPrices = signal.paper ? null : { key: `${signal.coin}|${signal.timeframe}`, prices: [signal.plan?.target, signal.plan?.stop, signal.plan?.entry].map(Number).filter((value) => Number.isFinite(value) && value > 0) };
    MAIN_CHART.focus = { range, at: Date.now(), until: Date.now() + 3000 };
    redrawChart();
    MAIN_CHART.host?.focusRange(range);
    // The chart card's top just below the sticky desk header.
    const card = document.querySelector(".chart-card");
    const header = document.querySelector(".desk-header")?.getBoundingClientRect().bottom ?? 0;
    if (card) globalThis.scrollTo({ top: Math.max(0, card.getBoundingClientRect().top + globalThis.scrollY - Math.max(0, header) - 8) });
  };
  showSignalOnChart = (signal) => {
    pendingFocus = signal;
    refreshOrderFlowDesk.setLayout?.("single");
    if (!futuresView() || futuresSymbol() !== signal.coin) refreshOrderFlowDesk.showPerp?.(signal.coin);
    if (selected.timeframe !== signal.timeframe) desk.select({ timeframe: signal.timeframe });
    // Already on screen: no new read, focus at once.
    setTimeout(() => { if (futuresState.key === `${signal.coin}|${signal.timeframe}` && !futuresState.loading) { redrawChart(); focusPendingSignal(); } }, 0);
  };
  // U4 + item 2 (#516): the research API refreshes the Futures files after each close
  // (#768) and says when it next expects new data. The desk reads the same symbol and
  // interval again a little after that time, quietly: the chart keeps its range, and a
  // failed or empty re-read keeps the data shown (the chip says so). The decision panel
  // is not redrawn (a note being typed stays); a decision on files that changed since
  // they were shown is refused with "read again", as before (fail-closed).
  let futuresTimer = null;
  const FUTURES_REREAD_AFTER_MS = 30_000;
  const scheduleFuturesReread = () => {
    clearTimeout(futuresTimer);
    futuresTimer = null;
    const next = Date.parse(futuresState.source?.futures.body?.next_update_expected_at ?? "");
    if (!futuresState.key || futuresState.error || !Number.isFinite(next)) { autoRefresh.schedule(); return; }
    // Not before 30 s from now; once the expected update is late, every 5 minutes (each
    // attempt re-judges the chip, so "overdue" shows within 5 minutes, no extra timer).
    const at = Math.max(next + FUTURES_REREAD_AFTER_MS, Date.now() + (Date.now() > next + FUTURES_REREAD_AFTER_MS ? 5 * 60_000 : FUTURES_REREAD_AFTER_MS));
    futuresTimer = setTimeout(() => { futuresTimer = null; void rereadFutures(); }, at - Date.now());
    autoRefresh.schedule();
  };
  const rereadFutures = async () => {
    const key = futuresState.key;
    if (!key || futuresState.loading || futuresState.error) return;
    if (document.hidden) { document.addEventListener("visibilitychange", () => { void rereadFutures(); }, { once: true }); return; }
    const [symbol, interval] = key.split("|");
    const result = await readFutures(globalThis.fetch, symbol, interval, FUTURES_LIMIT);
    if (futuresState.key !== key) return;
    const candles = result.body?.perp_candles;
    if (Array.isArray(candles) && candles.length) {
      futuresState = { ...futuresState, source: futuresSource(result.body), rereadError: null };
      if (futuresView()) redrawChart();
      showFuturesChip();
      refreshFuturesState();
    } else {
      futuresState = { ...futuresState, rereadError: result.error ?? { status: 200, code: null, reason: "The Futures research API returned no perpetual candles." } };
    }
    scheduleFuturesReread();
  };
  futuresAutoView = () => {
    if (!futuresView() || !futuresState.source) return null;
    const view = futuresRefreshView(futuresState.source.futures.body, futuresState.source.timeframe);
    if (!futuresState.rereadError) return view;
    return { state: "failed", text: "Auto-refresh: re-read failed", title: `Showing data as of ${localTime(futuresState.source.futures.body?.as_of) ?? "—"} (Colombo). ${futuresState.rereadError.reason} The data shown is kept, not current. ${view.title}` };
  };
  futuresDecisionState = () => (futuresView() && futuresState.key === `${futuresSymbol()}|${chartTimeframe()}` ? futuresState : null);
  // "Read again" (#673): the same read as the chart, from the server, never a cached body.
  readFuturesAgain = () => { futuresState = { key: null, loading: false, error: null, source: null }; void loadFutures(); };
  // #660 A4: which intervals have served Futures research data, per symbol, for
  // this session: the API's own answer per interval (200 = data; 404
  // FUTURES_DATA_NOT_FOUND = no file). Read once, small (limit 2); the chart
  // still fails closed on any interval.
  const futuresIntervals = new Map();
  // #713: an interval the API refuses for this symbol (XAUUSDT: FUTURES_INTERVAL_NOT_VALIDATED;
  // PAXG: GOLD_INTERVAL_NOT_VALIDATED) is disabled in the menus with the API's reason.
  const refusedIntervals = new Map();
  const REFUSED_CODES = ["FUTURES_INTERVAL_NOT_VALIDATED", "GOLD_INTERVAL_NOT_VALIDATED"];
  const noteRefused = (symbol, interval, result) => {
    if (!REFUSED_CODES.includes(result.error?.code)) return false;
    const refused = refusedIntervals.get(symbol) ?? new Map();
    refusedIntervals.set(symbol, refused);
    refused.set(interval, result.error.reason);
    return true;
  };
  const noteFuturesInterval = (symbol, interval, result) => {
    const known = futuresIntervals.get(symbol) ?? new Map();
    futuresIntervals.set(symbol, known);
    if (noteRefused(symbol, interval, result)) { known.set(interval, "refused"); return "refused"; }
    const status = Array.isArray(result.body?.perp_candles) && result.body.perp_candles.length ? "data"
      : result.error?.code === "FUTURES_DATA_NOT_FOUND" || result.error?.code === "FUTURES_INTERVAL_UNSUPPORTED" ? "none" : null;
    if (status) known.set(interval, status);
    return status;
  };
  // U3 (#516): one read of the timeframes the API serves for the symbol (GET
  // /api/research/futures/timeframes?symbol=, #768) instead of a probe per
  // timeframe (no expected 404s). Asked once per symbol per session, whatever
  // the answer. Not served (or unreadable): nothing is greyed out, and the chart
  // still fails closed on any interval it reads.
  const askedTimeframes = new Set();
  const probeFuturesIntervals = async () => {
    const symbol = futuresSymbol();
    if (!futuresView() || !symbol || askedTimeframes.has(symbol)) return;
    askedTimeframes.add(symbol);
    const view = await readFuturesTimeframes(globalThis.fetch, symbol);
    if (!view) return;
    const known = futuresIntervals.get(symbol) ?? new Map();
    futuresIntervals.set(symbol, known);
    for (const interval of Object.keys(TIMEFRAME_SECONDS)) {
      if (known.has(interval)) continue; // the chart's own read of an interval stays authoritative
      if (view.invalid.has(interval)) {
        // Files that fail validation: disabled in the menus with the API's reason.
        const refused = refusedIntervals.get(symbol) ?? new Map();
        refusedIntervals.set(symbol, refused);
        refused.set(interval, view.invalid.get(interval));
        known.set(interval, "refused");
      } else {
        known.set(interval, view.timeframes.has(interval) ? "data" : "none");
      }
    }
    // The menus mark what is available, and a fail-closed banner lists it.
    refreshChartMenus();
    if (futuresState.error) redrawChart();
  };
  // The intervals without data for the symbol on screen (Futures only).
  futuresNoData = () => {
    if (!futuresView()) return null;
    const known = futuresIntervals.get(futuresSymbol());
    return known ? new Set([...known].filter(([, status]) => status === "none").map(([interval]) => interval)) : null;
  };
  const futuresWithData = () => [...(futuresIntervals.get(futuresSymbol()) ?? new Map())].filter(([, status]) => status === "data").map(([interval]) => timeframeLabel(interval));
  // H1: on Futures the header chip shows the Futures research state, never the Spot snapshot's.
  const showFuturesChip = () => {
    if (!futuresView()) return;
    const status = $("#desk-freshness");
    if (!status) return;
    const chip = futuresChip(futuresState.loading || !futuresState.key ? { loading: true } : { error: futuresState.error, asOf: futuresState.source?.futures.asOf },
      String(futuresSymbol() ?? "").replace(/USDT$/, ""), chartTimeframe());
    status.textContent = chip.text;
    status.title = chip.title;
    status.dataset.state = chip.state;
    status.dataset.market = "futures";
    status.dataset.key = `futures|${futuresState.key}`;
  };
  globalThis.document?.addEventListener("desk:freshness", () => showFuturesChip());
  globalThis.document?.addEventListener("desk:market", () => {
    if (futuresView()) { renderChart(snapshot, preferences); showFuturesChip(); }
    // #652 review: the decision panel and heading follow the market (Spot restores the snapshot on screen).
    renderDecisionPanel(snapshot);
    if (liveTimeframe) applyLiveOnlyGates();
    syncSelectionLists();
  });
  // #713 item 2: the Gold view charts PAXGUSDT from the gold research API (1h, 4h):
  // RESEARCH ONLY, a fixed gold-study snapshot ("data to" its fetched_at), never live.
  let goldState = { key: null, loading: false, error: null, source: null };
  const goldView = () => !futuresView() && goldShown();
  const loadGold = async () => {
    const interval = chartTimeframe();
    if (!goldView() || !interval) return;
    const heading = $("#chart-heading");
    if (heading) heading.textContent = "PAXG/USDT";
    if (goldState.key === interval) return;
    goldState = { key: interval, loading: true, error: null, source: null };
    showGoldChip();
    const result = await readGold(globalThis.fetch, interval, GOLD_LIMIT);
    if (goldState.key !== interval) return;
    noteRefused(GOLD_SYMBOL, interval, result);
    goldState = Array.isArray(result.body?.candles) && result.body.candles.length
      ? { key: interval, loading: false, error: null, source: goldSource(result.body) }
      : { key: interval, loading: false, source: null, error: result.error ?? { status: 200, code: null, reason: "The gold research API returned no candles." } };
    redrawChart();
    showGoldChip();
    refreshFuturesState();
    refreshChartMenus();
  };
  // Each interval is asked once per session (limit 2) so the menus can disable the refused ones.
  const goldAsked = new Set();
  let goldProbing = false;
  const probeGoldIntervals = async () => {
    if (!goldView() || goldProbing) return;
    const missing = Object.keys(TIMEFRAME_SECONDS).filter((interval) => !goldAsked.has(interval));
    if (!missing.length) return;
    goldProbing = true;
    let learned = false;
    for (const interval of missing) {
      goldAsked.add(interval);
      if (noteRefused(GOLD_SYMBOL, interval, await readGold(globalThis.fetch, interval, 2))) learned = true;
    }
    goldProbing = false;
    if (learned) refreshChartMenus();
  };
  // The header chip in the Gold view: research only, data to the file's fetch time.
  const showGoldChip = () => {
    if (!goldView()) return;
    const status = $("#desk-freshness");
    if (!status) return;
    const asOf = goldState.source?.gold.asOf ?? null;
    status.textContent = goldState.loading || !goldState.key ? `Data: loading PAXG ${chartTimeframe()}…`
      : goldState.error ? `Data: PAXG unavailable · ${goldState.error.code ?? `HTTP ${goldState.error.status}`}`
        : `Data: RESEARCH · PAXG ${chartTimeframe()} · ${goldDataToText(asOf)}`;
    status.title = goldState.error ? goldState.error.reason : asOf ? `RESEARCH ONLY, a fixed gold-study snapshot (fetched_at ${asOf}); not live data` : "Reading the gold research data";
    status.dataset.state = goldState.error ? "error" : goldState.source ? "research" : "loading";
    status.dataset.market = "gold";
    status.dataset.key = `gold|${goldState.key}`;
  };
  globalThis.document?.addEventListener("desk:freshness", () => showGoldChip());
  // The intervals the API refused for the symbol on screen, with its reason.
  refusedForView = () => (futuresView() ? refusedIntervals.get(futuresSymbol()) : goldView() ? refusedIntervals.get(GOLD_SYMBOL) : null) ?? null;
  goldDeskState = () => (goldView() ? { loading: goldState.loading || !goldState.key, error: goldState.error, asOf: goldState.source?.gold.asOf ?? null, body: goldState.source?.gold.body ?? null } : null);
  MAIN_CHART.beforeRender = () => {
    if (futuresView()) { void loadFutures(); void probeFuturesIntervals(); }
    if (goldView()) { void loadGold(); void probeGoldIntervals(); }
  };
  // #660 A3: the fail-closed banner in plain words; the API's code stays, small.
  MAIN_CHART.blockedText = () => {
    if (goldView()) {
      if (goldState.source) return null;
      if (!goldState.error) return { text: `Reading the gold research data for PAXG/USDT ${timeframeLabel(chartTimeframe())}…` };
      const { code, reason, status } = goldState.error;
      const text = code === "GOLD_INTERVAL_NOT_VALIDATED" ? `${reason} Nothing is drawn.`
        : code === "GOLD_DATA_NOT_CONFIGURED" ? "The gold research data folder is not configured on this machine. Nothing is drawn."
          : code === "GOLD_DATA_NOT_FOUND" ? `No gold research file for PAXG/USDT ${timeframeLabel(chartTimeframe())}. Nothing is drawn.`
            : code === "GOLD_DATA_INVALID" ? `The gold research file for PAXG/USDT ${timeframeLabel(chartTimeframe())} failed validation. Nothing is drawn.`
              : `Gold research data unavailable: ${reason} Nothing is drawn.`;
      return { text, code: code ?? (status ? `HTTP ${status}` : null), detail: reason };
    }
    if (!futuresView() || futuresState.source) return null;
    const symbol = futuresSymbol();
    if (!symbol) return { text: "No perpetual is selected (the symbol list is unavailable). Nothing is drawn." };
    if (!futuresState.error) return { text: `Reading the Futures research data for ${symbol} ${timeframeLabel(chartTimeframe())}…` };
    const { code, reason, status } = futuresState.error;
    const available = futuresWithData();
    const text = code === "FUTURES_INTERVAL_NOT_VALIDATED" ? `${reason}${available.length ? ` Available here: ${available.join(", ")}.` : ""} Nothing is drawn.`
      : code === "FUTURES_DATA_NOT_FOUND"
      ? `No Futures research data for ${symbol} ${timeframeLabel(chartTimeframe())} yet.${available.length ? ` Available here: ${available.join(", ")}.` : ""} Nothing is drawn.`
      : code === "FUTURES_DATA_NOT_CONFIGURED" ? "The Futures research data folder is not configured on this machine. Nothing is drawn."
        : code === "FUTURES_DATA_INVALID" ? `The Futures research file for ${symbol} ${timeframeLabel(chartTimeframe())} failed validation. Nothing is drawn.`
          : code === "FUTURES_SYMBOL_NOT_RESEARCH" ? `${symbol} is not a Futures research symbol. Nothing is drawn.`
            : `Futures research data unavailable: ${reason} Nothing is drawn.`;
    return { text, code: code ?? (status ? `HTTP ${status}` : null), detail: reason };
  };
  MAIN_CHART.liveOverride = () => (futuresView() ? futuresState.source : goldView() ? goldState.source : liveTimeframe ? liveMainSource() : null);
  MAIN_CHART.liveCandles = () => (goldView() ? [] : futuresView()
    ? liveDisplayCandles("futures", futuresSymbol(), chartTimeframe())
    : liveDisplayCandles("spot", liveTimeframe ? selectedSymbol() : snapshot?.symbol, chartTimeframe()));
  MAIN_CHART.offerLive = () => live.setEnabled(true);
  // Bundle 13: the Single footprint's cells: the live trades of this chart's
  // market, symbol and timeframe only (else none: nothing is estimated).
  // #705: the recorded order-flow store (read-only API; redraws when a read lands).
  const recorder = createRecorderHistory({ onChange: () => redrawChart() });
  MAIN_CHART.recordedFootprint = (shown, range) => recorder.footprint({ market: futuresView() ? "futures" : "spot", symbol: shown?.symbol, timeframe: shown?.timeframe, ...range });
  MAIN_CHART.recordedDays = () => recorder.days();
  MAIN_CHART.footprintState = (shown) => {
    if (!live.enabled()) return null;
    const state = live.state();
    return state && state.market === (futuresView() ? "futures" : "spot") && state.symbol === shown?.symbol && state.interval === shown?.timeframe ? state : null;
  };
  MAIN_CHART.vpOn = () => shownIndicators(preferences).includes("volume-profile");
  MAIN_CHART.liveError = () => live.state()?.klineError ?? null;
  // #614 B3: the DOM side ladder (tool-rail toggle, remembered per browser):
  // the live book when it is this chart's market and symbol.
  let ladderOn = loadLadderOn(localStorage);
  const ladderBook = (market) => (shown) => {
    if (!ladderOn || !live.enabled()) return null;
    const state = live.state();
    return state && state.market === market() && state.symbol === shown?.symbol ? state : null;
  };
  const openTape = () => {
    singleTape.open();
    $("#ladder-slot")?.scrollIntoView({ block: "nearest" });
  };
  MAIN_CHART.ladderBook = ladderBook(() => (futuresView() ? "futures" : "spot"));
  MAIN_CHART.onTape = openTape;
  // Bundle 13: live view off → the ladder's "Needs book" state with a Live view button.
  const ladderNeedsLive = () => ladderOn && !live.enabled();
  MAIN_CHART.ladderNeedsLive = ladderNeedsLive;
  MAIN_CHART.ladderOn = () => ladderOn;
  MAIN_CHART.offerLiveView = () => live.setEnabled(true);
  MAIN_CHART.depthStatus = ({ symbol, wide }) => depthStatus({ on: ladderOn, liveEnabled: live.enabled(), state: live.state(), market: futuresView() ? "futures" : "spot", symbol, wide });
  ladderToggle = {
    on: () => ladderOn,
    toggle: () => {
      ladderOn = !ladderOn;
      saveLadderOn(localStorage, ladderOn);
      redrawChart();
    },
  };

  // The three desk panels: the same chart component, one shared time window
  // and a shared crosshair.
  const PANEL_IDS = ["liquidation", "heatmap", "footprint"];
  let footprintChoice = "auto";
  // Panels open on the latest candles (a count without a start follows the newest candle).
  const panelView = { key: null, window: null, defaultWindow: { count: 24 }, scale: "auto", width: 0, replayEnd: null };
  const panelHosts = {};
  const panelHost = (id) => {
    if (!panelHosts[id]) {
      const root = element("div", undefined, "panel-chart-host");
      root.dataset.panelHost = id;
      const label = element("p", "", "live-label");
      const note = element("p", "", "card-note panel-note");
      const chart = element("div", undefined, "chart-container panel-chart");
      chart.id = `panel-chart-${id}`;
      root.append(label, note);
      if (id === "footprint") {
        // CE4: tick aggregation for the footprint rows.
        const control = element("label", "Rows ", "footprint-step");
        const select = element("select");
        select.id = "footprint-step";
        select.setAttribute("aria-label", "Footprint price step (tick aggregation)");
        for (const value of TICK_STEPS) {
          const option = element("option", value === "auto" ? "Auto" : `${value} USDT`);
          option.value = value;
          select.append(option);
        }
        select.value = footprintChoice;
        select.addEventListener("change", () => { footprintChoice = select.value; renderPanelCharts(); });
        control.append(select);
        root.append(control);
      }
      root.append(chart);
      panelHosts[id] = { root, label, note, chart };
    }
    return panelHosts[id];
  };
  const panelMarket = () => (document.body.dataset.market === "futures" ? "futures" : "spot");
  // The panels' candle interval: live candles only (1m/5m/15m), or the chart's
  // timeframe (validated candles plus live ones). Remembered per browser.
  const PANEL_INTERVAL_KEY = "spot-research.panel-interval.v1";
  let panelChoice = "1m";
  try { panelChoice = ["1m", "5m", "15m", "chart"].includes(localStorage.getItem(PANEL_INTERVAL_KEY)) ? localStorage.getItem(PANEL_INTERVAL_KEY) : "1m"; } catch { panelChoice = "1m"; }
  const panelInterval = () => (panelChoice === "chart" ? chartTimeframe() : panelChoice);
  const panelsUseSnapshot = () => panelMarket() === "spot" && !liveTimeframe && panelInterval() === selected.timeframe;
  $("#panel-interval").value = panelChoice;
  $("#panel-interval").addEventListener("change", (event) => {
    panelChoice = event.target.value;
    try { localStorage.setItem(PANEL_INTERVAL_KEY, panelChoice); } catch { /* convenience only */ }
    refreshChartMenus();
  });
  // Live-only source (Futures, or a panel interval without validated candles).
  const liveSource = () => {
    const symbol = live.target().symbol;
    const futures = panelMarket() === "futures";
    return symbol ? { snapshot_id: `live-${panelInterval()}`, instrument_id: futures ? `${symbol}-PERP` : `${symbol}-LIVE`, symbol, timeframe: panelInterval(), venue_id: futures ? "BINANCE-USDM" : "BINANCE-SPOT",
      data_quality: { status: "LIVE" }, indicators: {}, spot_analysis: {}, candles: [] } : null;
  };
  const PANEL_NOTES = {
    heatmap: "Bookmap v2: resting book every 250 ms (blue → red, larger is hotter), the current book projected right of now, last-trade line, trade bubbles (green buy, red sell) and volume, since connect. Wheel zooms time (Shift or Ctrl + wheel zooms price), drag pans, drag the price axis to scale price, double-click resets.",
    footprint: "ATAS-style footprint for candles since connect: bid × ask per price row, 3:1 imbalances (green/red), the POC boxed, delta (Δ) and volume (V) under each bar. Candles without trades since connect are dimmed, with the reason beneath.",
    liquidation: `${MODEL_LABEL}. Dots are forced orders observed since connect.`,
  };
  // #614 B2: Time & Sales — one under the DOM ladder card, one beside the Bookmap.
  const singleTape = createTimeAndSales({ document, getState: () => (live.enabled() ? live.state() : null), open: true });
  const bookmapTape = createTimeAndSales({ document, getState: () => (live.enabled() ? live.state() : null), open: false });
  // Bookmap add-ons (Time & Sales, DOM side ladder): #614 B2 and B3.
  const bookmapPower = createPowerBox({ document, onTape: () => bookmapTape.open(), onLive: () => live.setEnabled(true) });
  const bookmapTabs = {
    // #614 B4: the approved research symbols (the API allowlist), Spot only.
    symbols: () => (panelMarket() === "spot" ? symbols.map((item) => ({ instrumentId: item.instrument_id, label: pairLabel(item.symbol) })) : []),
    current: () => selected.instrumentId,
    select: (instrumentId) => {
      desk.select({ instrumentId });
      document.querySelector(`[data-control="bookmap-tab-${instrumentId}"]`)?.focus();
    },
  };
  // #705: recorded book history (5 s snapshots) for the Bookmap's before-connect area.
  const bookmapExtras = () => ({ tape: bookmapTape, ladder: { drawRows: drawLadderRows, power: bookmapPower, on: () => ladderOn }, tabs: bookmapTabs,
    recordedBook: (range) => recorder.book(range) });
  const panelCtx = Object.fromEntries(PANEL_IDS.map((id) => [id, {
    id, view: panelView, compact: true, height: 0, initialBars: 24,
    // #660 B3: the footprint's Reset goes to a readable zoom, not every candle (Bundle 13: renderChart sizes it).
    resetBars: null,
    // #652 L2: the liquidation bands sit under the candles (transparent chart over them).
    transparent: id === "liquidation",
    // Bundle 13: the footprint layer, its cells and the VP toggle (renderChart).
    footprintState: id === "footprint" ? () => (live.enabled() ? live.state() : null) : undefined,
    recordedFootprint: id === "footprint" ? (shown, range) => recorder.footprint({ market: panelMarket(), symbol: shown?.symbol, timeframe: shown?.timeframe, ...range }) : undefined,
    recordedDays: id === "footprint" ? () => recorder.days() : undefined,
    ladderNeedsLive: id === "footprint" ? () => ladderOn && !live.enabled() : undefined,
    offerLiveView: () => live.setEnabled(true),
    footprintStep: id === "footprint" ? () => footprintChoice : undefined,
    vpOn: id === "footprint" ? () => shownIndicators(preferences).includes("volume-profile") : undefined,
    ladderBook: id === "heatmap" ? undefined : ladderBook(panelMarket),
    onTape: openTape,
    target: () => panelHosts[id]?.chart,
    liveCandles: () => liveDisplayCandles(panelMarket(), panelMarket() === "futures" ? live.target().symbol : snapshot?.symbol, panelInterval()),
    layer: id === "footprint" ? undefined : (geometry) => drawLiquidation(document, geometry, live.state()),
    rerender: () => renderPanelCharts(),
    liveError: () => live.state()?.klineError ?? null,
    // Shared crosshair and time range across the three panels.
    onInspect: (closeTime) => {
      for (const other of PANEL_IDS) {
        if (other === id) continue;
        panelCtx[other].inspectAt?.(closeTime);
        panelCtx[other].showSecond?.(Math.floor(Date.parse(closeTime) / 1000));
      }
    },
    onInspectSecond: (second) => { for (const other of PANEL_IDS) if (other !== id) panelCtx[other].host?.showTime(second); },
    onRange: (range) => {
      for (const other of PANEL_IDS) {
        if (other === id) continue;
        // The Bookmap follows "now" only while the shared range reaches the forming candle.
        const reach = other === "heatmap" && id !== "heatmap" ? { ...range, to: range.to + (intervalSeconds(panelInterval()) ?? 60) } : range;
        panelCtx[other].host?.setVisibleRange(reach);
      }
    },
  }]));
  const renderPanelCharts = () => {
    if (workspace.dataset.layout !== "panels") return;
    const market = panelMarket();
    const maximised = Boolean($("#of-panels")?.dataset.maximised);
    const status = live.enabled() ? live.state() : null;
    for (const id of PANEL_IDS) {
      const host = panelHosts[id];
      if (!host?.root.isConnected || host.root.closest(".of-panel")?.hidden) continue;
      host.label.replaceChildren(element("strong", "Live view — not evidence"), ` · ${liveStatusLine(status)}`);
      host.note.textContent = PANEL_NOTES[id];
      host.note.title = PANEL_NOTES[id];
      const source = panelsUseSnapshot() ? snapshot : liveSource();
      const ctx = panelCtx[id];
      // #660 C2: each panel fits the window (page scrolled to the top): its
      // chart shrinks or grows by how far the panel's own content ended past
      // (or short of) the window bottom on the last draw, within limits.
      const preferred = Math.round(window.innerHeight * (maximised ? 0.72 : 0.5));
      const smallest = maximised ? 320 : 160;
      const contentBottom = host.root.isConnected && ctx.height ? host.root.getBoundingClientRect().bottom + window.scrollY : null;
      const panelEl = host.root.closest(".of-panel");
      const padding = panelEl ? parseFloat(getComputedStyle(panelEl).paddingBottom) || 0 : 0;
      const overflow = contentBottom === null ? 0 : contentBottom + padding - (window.innerHeight - 6);
      const current = ctx.height || preferred;
      ctx.height = Math.abs(overflow) > 4 ? Math.max(smallest, Math.min(preferred, Math.round(current - overflow))) : current;
      host.root.dataset.fit = String(Math.round(overflow));
      if (id === "heatmap") {
        // #614 B1: the Bookmap v2 canvas (its own animation-frame loop).
        ctx.host ??= createBookmapView({
          document, getState: () => (live.enabled() ? live.state() : null), height: () => ctx.height,
          onRange: (range) => ctx.onRange(range), onCrosshair: (second) => ctx.onInspectSecond(second),
          extras: bookmapExtras(),
        });
        ctx.showSecond = (second) => ctx.host.showTime(second);
        if (!host.chart.contains(ctx.host.root)) host.chart.replaceChildren(ctx.host.root);
        ctx.host.update();
        continue;
      }
      ctx.emptyText = panelsUseSnapshot()
        ? "Load a snapshot first."
        : `${market === "futures" ? "Futures candles in these panels are live only (the OF2 research candles are on the Single chart)" : `${panelInterval()} candles here are live only, not validated`}: turn on the live view.`;
      if (!source) { host.chart.replaceChildren(element("p", ctx.emptyText, "empty-state")); continue; }
      // F5: the footprint panel shows no indicator overlays, panes or legend.
      renderChart(source, id === "footprint" ? { ...preferences, visible: [], beginnerVisible: [], volume: false, beginnerVolume: false, chartStyle: "candles" } : preferences, ctx);
    }
  };
  const panelBody = (id, market) => {
    if (id === "liquidation" && market !== "futures") return null;
    const host = panelHost(id);
    if (id === "liquidation") host.root.append(live.liquidationsBody());
    return host.root;
  };
  let liveCandleVersion = -1;
  let lastPanelDraw = 0;
  let panelTimer = null;
  onLiveFrame = () => {
    singleTape.update();
    // #614 B3: the DOM ladders follow the live book (the ladder throttles to ~10/s).
    for (const chartCtx of [MAIN_CHART, panelCtx.footprint]) if (chartCtx.ladder && chartCtx.ladderStep) chartCtx.ladder.update(live.state(), { step: chartCtx.ladderStep, strip: chartCtx.ladderStrip ?? LADDER_STRIP });
    // #652 D1: the depth line follows the live book (syncing, live, gap) without a redraw.
    if (MAIN_CHART.depthLegend?.isConnected) {
      const shownSymbol = futuresView() ? futuresState.source?.symbol : snapshot?.symbol;
      const depth = MAIN_CHART.depthStatus({ symbol: shownSymbol, wide: Boolean(MAIN_CHART.ladderWide) });
      if (MAIN_CHART.depthLegend.textContent !== depth.text) {
        MAIN_CHART.depthLegend.textContent = depth.text;
        MAIN_CHART.depthLegend.dataset.shown = String(depth.shown);
      }
    }
    // #631 R0.2: zooming in or out can make the main chart's ladder readable again (or not).
    const mainBook = snapshot && workspace.dataset.layout === "single" ? MAIN_CHART.ladderBook?.(snapshot) : null;
    if (mainBook && MAIN_CHART.host?.chart && !ladderFitsRange(chartPriceRange(MAIN_CHART.host), bookLevels(mainBook.book)) !== Boolean(MAIN_CHART.ladderWide)) renderChart(snapshot, preferences);
    const state = live.state();
    const version = state?.candleVersion ?? -1;
    if ((snapshot || liveTimeframe) && workspace.dataset.layout === "single" && version !== liveCandleVersion) renderChart(snapshot, preferences);
    liveCandleVersion = version;
    // Panels redraw at most every 450 ms, always including the latest state.
    const wait = 450 - (Date.now() - lastPanelDraw);
    if (wait <= 0) {
      lastPanelDraw = Date.now();
      renderPanelCharts();
    } else if (!panelTimer) {
      panelTimer = setTimeout(() => { panelTimer = null; lastPanelDraw = Date.now(); renderPanelCharts(); }, wait);
    }
    refreshDeskStatus();
  };
  let refreshDeskStatus = () => {};
  let refreshFuturesState = () => {};
  const renderLiveStudies = () => {
    const ids = shownIndicators(preferences).filter((id) => LIVE_STUDY_IDS.includes(id));
    const box = $("#live-studies");
    live.setStudies(ids);
    box.hidden = !ids.length;
    if (ids.length) box.replaceChildren(live.studiesBody()); else box.replaceChildren();
  };

  const selectedHistory = () => {
    const limit = Number(history.value);
    return HISTORY_LIMITS.has(limit) ? limit : MAX_CANDLES;
  };
  const updateRefreshAvailability = () => {
    const limit = selectedHistory();
    const timeframeSeconds = TIMEFRAME_SECONDS[selected.timeframe];
    const maxRefreshCandles = timeframeSeconds
      ? Math.min(MAX_CANDLES, Math.floor(MAX_REFRESH_SECONDS / timeframeSeconds))
      : 0;
    const outsideBounds = !refreshRequestWithinBounds(selected.timeframe, limit);
    refreshButton.disabled = refreshInFlight || Boolean(cutoff.value) || outsideBounds ||
      !symbols.some((item) => item.instrument_id === selected.instrumentId);
    $("#refresh-note").textContent = cutoff.value
      ? "Historical cutoffs are read-only. Clear the cutoff before requesting a current explicit refresh."
      : outsideBounds
        ? `The 90-day provider-window policy limits refresh to 2–${maxRefreshCandles} candles for ${selected.timeframe}. Stored historical reads remain available up to 501 candles.`
        : "Requests a bounded public Spot update now. Auto-refresh (header) does the same about 5 s after each candle close while you watch.";
  };

  const resolveChoice = (timeframe) => {
    const options = markerStrategyOptions(timeframe);
    const wanted = options.find((option) => option.value === preferences.strategy);
    const key = wanted?.usable ? wanted.value : null;
    const option = options.find((item) => item.value === key);
    const parsed = parseStrategyKey(key);
    return option && parsed
      ? { key, strategy: parsed.strategy, version: parsed.version, usable: option.usable, reason: option.reason }
      : null;
  };
  // F7: on a live-only timeframe the validated-only features say why they are off.
  const applyLiveOnlyGates = () => {
    const reason = liveTimeframe ? `Off on ${timeframeLabel(liveTimeframe)}: ${LIVE_ONLY_REASON}. Choose a validated (served) timeframe for research.` : null;
    workspace.dataset.liveOnly = String(Boolean(liveTimeframe));
    const signalsButton = $("#pro-signals");
    if (signalsButton) {
      signalsButton.disabled = Boolean(reason);
      signalsButton.title = reason ?? "";
    }
    if (!reason) return;
    const gate = (selector, text) => {
      const target = $(selector);
      if (!target) return;
      target.hidden = false;
      const note = element("p", text, "empty-state live-only-gate");
      note.dataset.gate = "live-only";
      target.replaceChildren(note);
    };
    gate("#plain-reading", `Plain reading — ${reason}`);
    gate("#markers-controls", `Strategy markers — ${reason}`);
    $("#markers-banner")?.replaceChildren();
    $("#markers-body")?.replaceChildren();
    const chartBanner = $("#chart-signal-banner");
    if (chartBanner) chartBanner.hidden = true;
    $("#decision-body")?.replaceChildren();
    const decisionNote = $("#decision-note");
    if (decisionNote && !futuresView()) {
      decisionNote.textContent = `Record my decision — ${reason}`;
      decisionNote.dataset.state = "warning";
    }
  };
  const applyLiveTimeframe = () => {
    syncSelectionLists();
    if (liveTimeframe) {
      applyLiveOnlyGates();
    } else if (snapshot) {
      renderLoaded(snapshot);
      renderMarkerArea(snapshot);
    }
    applyLiveOnlyGates();
    if (snapshot || liveTimeframe) renderChart(snapshot, preferences);
  };
  // Toolbar timeframes: validated ones go through the shared selection; the
  // live-only ones stay on this chart (and turn the live view on).
  const chooseTimeframe = (choice) => {
    const id = choice?.timeframe;
    if (liveOnlyTimeframes(desk.served()).includes(id)) {
      if (liveTimeframe === id) return;
      liveTimeframe = id;
      if (!live.enabled()) live.setEnabled(true);
      applyLiveTimeframe();
      return;
    }
    if (liveTimeframe) {
      liveTimeframe = null;
      applyLiveTimeframe();
    }
    desk.select(choice);
  };
  MAIN_CHART.liveEmptyText = () => (live.enabled()
    ? `${timeframeLabel(liveTimeframe)} is a live view (not evidence): waiting for candles from the public stream…`
    : `${timeframeLabel(liveTimeframe)} is drawn from the public live stream only: turn on the live view (toolbar chip).`);
  const renderMarkerArea = (loaded) => {
    renderMarkerControls(loaded, preferences, selected.timeframe, { onSignals: setSignals, onStrategy: setStrategy, onTimeframe: (timeframe) => chooseTimeframe({ timeframe }) });
    renderMarkersPanel(loaded, preferences);
    if (liveTimeframe) applyLiveOnlyGates();
  };
  const renderPreferences = (redraw = true) => {
    $("#beginner-button").setAttribute("aria-pressed", String(preferences.mode === "beginner"));
    $("#pro-button").setAttribute("aria-pressed", String(preferences.mode === "pro"));
    workspace.dataset.mode = preferences.mode;
    renderIndicatorControls(snapshot, preferences, setPreferences, setSignals);
    renderIndicators(snapshot, preferences);
    renderDrawingTools(preferences.mode, redrawChart, clearDrawings);
    renderLiveStudies();
    markerState.choice = resolveChoice(selected.timeframe);
    renderMarkerArea(snapshot);
    renderVpToggle();
    if (snapshot && redraw) renderChart(snapshot, preferences);
  };
  // Bundle 13: the "VP" toggle turns the volume profile indicator on or off
  // (the existing indicator state, Pro set): the candle-proxy profile on the
  // candle chart, the real-trade profile since connect on the footprint.
  function renderVpToggle() {
    const button = $("#vp-toggle");
    if (!button) return;
    const pro = preferences.mode === "pro";
    const on = pro && shownIndicators(preferences).includes("volume-profile");
    button.disabled = !pro;
    button.setAttribute("aria-pressed", String(on));
    button.replaceChildren("VP ", element("span", on ? "on" : "off", "vp-state"));
    button.title = pro
      ? `Volume profile ${on ? "on" : "off"} in the active view (candle chart: candle proxy; footprint: real trades since connect)`
      : "The volume profile is in the Pro set: switch to Pro to use it";
    button.setAttribute("aria-label", button.title);
  }
  $("#vp-toggle")?.addEventListener("click", () => {
    if (preferences.mode !== "pro") return;
    const ids = activeSeries(preferences);
    const next = ids.includes("volume-profile") ? ids.filter((id) => id !== "volume-profile") : [...ids, "volume-profile"];
    setPreferences(withActiveSeries(preferences, next), false);
    redrawChart();
  });
  const setPreferences = (next, redraw = true) => {
    preferences = next;
    savePreferences(localStorage, preferences);
    renderPreferences(redraw);
    // Other tabs (the Signal Center) follow the Beginner|Pro choice.
    document.dispatchEvent(new CustomEvent("desk:preferences"));
  };
  const redrawChart = () => { if (snapshot || liveTimeframe || futuresView() || goldShown()) renderChart(snapshot, preferences); renderPanelCharts(); };
  // Clears exactly the key the chart on screen draws from (Spot, Futures, gold or live-only).
  const clearDrawings = () => {
    if (MAIN_CHART.drawingKey) saveDrawings(localStorage, MAIN_CHART.drawingKey, []);
    drawingState.selected = null;
  };
  // The short tool's Spot-only note follows the market.
  globalThis.document?.addEventListener("desk:market", () => renderDrawingTools(preferences.mode, redrawChart, clearDrawings));

  let markerAsOf;
  const loadMarkers = async (loaded, { asOf } = {}) => {
    const sequence = requestSequence;
    const markerSequence = ++markerRequestSequence;
    markerState.response = null;
    markerState.error = null;
    markerState.selected = 0;
    markerState.choice = resolveChoice(loaded.timeframe);
    if (!preferences.signals) {
      renderMarkerArea(loaded);
      renderIndicatorControls(loaded, preferences, setPreferences, setSignals);
      renderChart(loaded, preferences);
      return;
    }
    const choice = markerState.choice;
    if (!choice?.usable) {
      markerState.error = choice?.reason ?? "No strategy is registered for markers on this timeframe.";
      renderMarkerArea(loaded);
      renderChart(loaded, preferences);
      return;
    }
    renderMarkerArea(loaded);
    try {
      const response = await readStrategyMarkers(globalThis.fetch, {
        instrumentId: loaded.instrument_id,
        timeframe: loaded.timeframe,
        limit: Math.min(MAX_CANDLES, Math.max(2, loaded.candles?.length ?? 2)),
        asOf,
        accountSize: markerState.accountSize,
        riskPct: markerState.riskPct,
        strategy: choice.strategy,
        version: choice.version,
      });
      if (markerSequence !== markerRequestSequence || sequence !== requestSequence || snapshot !== loaded || !preferences.signals || markerState.choice?.key !== choice.key) return;
      let bindingError = markersBindingError(response, loaded);
      if (!bindingError && (response.strategy?.strategy_id !== choice.strategy || String(response.strategy?.version) !== String(choice.version))) {
        bindingError = "Strategy markers do not match the requested strategy and version.";
      }
      markerState.response = bindingError ? null : response;
      markerState.error = bindingError;
    } catch (error) {
      if (markerSequence !== markerRequestSequence || sequence !== requestSequence || snapshot !== loaded || !preferences.signals || markerState.choice?.key !== choice.key) return;
      markerState.error = `Strategy markers could not be loaded: ${error.message} No markers are shown.`;
    }
    renderMarkerArea(loaded);
    renderIndicatorControls(loaded, preferences, setPreferences, setSignals);
    renderChart(loaded, preferences);
  };
  const setSignals = (on) => {
    preferences = { ...preferences, signals: on };
    savePreferences(localStorage, preferences);
    renderPreferences();
    if (on) { setDrawer(true); $("#marker-strategy")?.focus({ preventScroll: true }); }
    if (snapshot) void loadMarkers(snapshot, { asOf: markerAsOf });
  };
  const setStrategy = (key) => {
    if (key !== "" && !parseStrategyKey(key)) return;
    preferences = { ...preferences, strategy: key || null };
    savePreferences(localStorage, preferences);
    if (snapshot) void loadMarkers(snapshot, { asOf: markerAsOf });
  };
  markerState.onSelect = (index) => {
    markerState.selected = index;
    renderMarkersPanel(snapshot, preferences);
    if (snapshot) renderChart(snapshot, preferences);
    setDrawer(true);
    $("#marker-detail")?.scrollIntoView({ block: "nearest" });
  };
  chartHandlers = {
    onStudy: (action, rowId) => (action === "remove" ? indicatorDialog.remove(rowId) : indicatorDialog.open(rowId)),
    onPane: (action, id, shownIds) => {
      if (action === "collapse") {
        const collapsed = new Set(preferences.collapsedPanes);
        if (collapsed.has(id)) collapsed.delete(id);
        else collapsed.add(id);
        setPreferences({ ...preferences, collapsedPanes: [...collapsed] });
      } else {
        setPreferences({ ...preferences, paneOrder: movePane(shownIds, preferences.paneOrder, id, action === "up" ? -1 : 1) });
      }
      $(`#chart-container [data-pane-action="${action}"][data-pane="${id}"]`)?.focus();
    },
  };
  $("#sizing-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const parsed = sizingInputs($("#sizing-account").value, $("#sizing-risk").value);
    $("#sizing-error").hidden = parsed.ok;
    if (!parsed.ok) {
      $("#sizing-error").textContent = parsed.error;
      return;
    }
    markerState.accountSize = parsed.accountSize;
    markerState.riskPct = parsed.riskPct;
    if (snapshot) void loadMarkers(snapshot, { asOf: markerAsOf });
  });

  const renderLoaded = (loaded) => {
    setStatus(loaded);
    renderDecisionPanel(loaded);
    renderChart(loaded, preferences);
    renderPlainReading(loaded);
    renderCandles(loaded);
    renderMetadata(loaded);
    renderIndicatorControls(loaded, preferences, setPreferences, setSignals);
    renderIndicators(loaded, preferences);
    renderOrderFlow(loaded);
    renderSpotAnalyses(loaded);
    if (liveTimeframe) applyLiveOnlyGates();
  };

  const showFailure = (error, sequence) => {
    if (sequence !== requestSequence) return;
    snapshot = null;
    setStatus(null, error.message);
    renderDecisionPanel(null);
    markerState.response = null;
    markerState.error = null;
    renderMarkerArea(null);
    $("#chart-container").replaceChildren(element("p", error.message, "empty-state"));
    renderPlainReading(null);
    renderCandles(null);
    renderMetadata(null);
    renderIndicatorControls(null, preferences, setPreferences, setSignals);
    renderIndicators(null, preferences);
    renderOrderFlow(null);
    renderSpotAnalyses(null);
  };

  const loadSnapshot = async () => {
    const sequence = ++requestSequence;
    chartView.replayEnd = null;
    ++markerRequestSequence;
    controlError.hidden = true;
    snapshot = null;
    updateRefreshAvailability();
    markerState.response = null;
    markerState.error = null;
    renderMarkerArea(null);
    renderDecisionPanel(null);
    const statusPanel = $("#snapshot-status");
    statusPanel.dataset.state = "warning";
    statusPanel.replaceChildren(
      element("strong", `Loading ${selected.instrumentId} · ${selected.timeframe}.`),
      element("span", "Previous snapshot cleared; this read cannot trigger provider collection.", "status-detail"),
    );
    $("#chart-container").replaceChildren(element("p", "Loading exact API candle data…", "empty-state"));
    renderPlainReading(null);
    renderCandles(null);
    renderMetadata(null);
    renderIndicatorControls(null, preferences, setPreferences, setSignals);
    $("#indicator-groups").replaceChildren(element("p", "Loading backend indicator results…", "empty-state"));
    renderOrderFlow(null);
    renderSpotAnalyses(null);
    const instrumentId = selected.instrumentId;
    const selectedTimeframe = selected.timeframe;
    const limit = selectedHistory();
    if (!symbols.some((item) => item.instrument_id === instrumentId)) {
      showFailure(new Error("Select an instrument returned by the local API allowlist."), sequence);
      return;
    }
    const selectedSymbol = symbols.find((item) => item.instrument_id === instrumentId).symbol;
    if (!desk.served().includes(selectedTimeframe)) {
      showFailure(new Error("This timeframe is not supported by the local research API."), sequence);
      return;
    }
    let asOf;
    if (cutoff.value) {
      const instant = new Date(cutoff.value);
      if (!Number.isFinite(instant.valueOf())) {
        controlError.textContent = "Enter a valid historical cutoff.";
        controlError.hidden = false;
        return;
      }
      asOf = instant.toISOString();
    }
    updateRefreshAvailability();
    try {
      // The default current read (501 candles) is shared with Today, the
      // header and the markets list; other bounds and cutoffs read directly.
      let response = null;
      if (limit === MAX_CANDLES && !asOf) {
        const cached = await desk.entry({ instrument_id: instrumentId, symbol: selectedSymbol }, selectedTimeframe);
        if (sequence !== requestSequence) return;
        response = cached.snapshot;
      }
      response ??= await readSnapshot(globalThis.fetch, {
        instrumentId, timeframe: selectedTimeframe, limit, asOf,
      });
      if (sequence !== requestSequence) return;
      const validationError = validateSnapshot(response, {
        instrumentId,
        symbol: selectedSymbol,
        timeframe: selectedTimeframe,
        requestedAsOf: asOf,
      });
      if (validationError) throw new Error(validationError);
      snapshot = response;
      markerState.response = null;
      renderLoaded(snapshot);
      markerAsOf = asOf;
      void loadMarkers(snapshot, { asOf });
      autoRefresh.schedule();
      // #631 R0.3: opening a selection whose snapshot is STALE runs one validated
      // refresh now (auto-refresh on; the CE6 path with its retry handling).
      const openedKey = `${instrumentId}|${selectedTimeframe}`;
      if (!asOf && snapshot.data_quality?.status === "STALE" && staleRefreshKey !== openedKey) {
        staleRefreshKey = openedKey;
        void autoRefresh.run?.();
      }
    } catch (error) {
      showFailure(error, sequence);
    }
  };

  const syncSelectionLists = () => {
    for (const button of document.querySelectorAll("#timeframe-pills [data-timeframe]")) {
      button.setAttribute("aria-pressed", String(button.dataset.timeframe === chartTimeframe()));
    }
    const symbol = symbols.find((item) => item.instrument_id === selected.instrumentId)?.symbol;
    // #652 review: under Futures the heading names the perpetual, as the symbol button does.
    const perp = futuresView() ? futuresSymbol() : null;
    $("#chart-heading").textContent = perp ? symbolButtonLabel("futures", perp) : symbol ? pairLabel(symbol) : "Chart";
    refreshChartMenus();
  };
  // The symbol picker reads prices from the shared stored-snapshot read.
  const loadMarketPrices = () => { refreshChartMenus(); };

  const loadSymbols = async () => {
    document.querySelector(".retry-symbols")?.remove();
    $("#snapshot-status").dataset.state = "warning";
    $("#snapshot-status").replaceChildren(element("strong", "Loading supported instruments."), element("span", "Read-only local symbol-list request.", "status-detail"));
    try {
      const response = await desk.symbolsResponse();
      if (response?.provider !== "binance-spot-public" || response?.redistribution !== "NOT_AUTHORIZED") {
        throw new Error("The API did not return the approved local Spot symbol contract.");
      }
      symbols = Array.isArray(response?.instruments) ? response.instruments.filter((item) =>
        typeof item?.instrument_id === "string" && typeof item?.symbol === "string" &&
        item?.venue_id === "BINANCE-SPOT" && item?.eligibility === "CHECKED_ON_EACH_REFRESH",
      ) : [];
      if (!symbols.length) throw new Error("The API returned no supported instruments.");
      const selection = await desk.selection();
      selected.instrumentId = symbols.some((item) => item.instrument_id === selection.instrumentId)
        ? selection.instrumentId : symbols[0].instrument_id;
      const served = desk.served();
      selected.timeframe = served.includes(selection.timeframe) ? selection.timeframe : served.includes("4h") ? "4h" : served[0];
      syncSelectionLists();
      updateRefreshAvailability();
      renderPreferences();
      const loading = loadSnapshot();
      void loadMarketPrices();
      await loading;
    } catch {
      setStatus(null, "The supported-instrument list could not be loaded from the local research API.");
      const retry = element("button", "Retry supported-symbol read", "retry-symbols");
      retry.type = "button";
      retry.addEventListener("click", loadSymbols);
      $("#chart-container").replaceChildren(element("p", "Supported instruments could not be read; no chart values are shown.", "empty-state"), retry);
    }
  };

  // Shared coin/timeframe (UR3): every tab and reload agrees.
  desk.onChange((selection, change) => {
    if (change.invalidated) {
      void loadMarketPrices();
      return;
    }
    if (!symbols.length) return;
    const timeframeChanged = selection.timeframe !== selected.timeframe;
    const changed = timeframeChanged || selection.instrumentId !== selected.instrumentId;
    if (!changed) return;
    staleRefreshKey = null;
    selected.instrumentId = selection.instrumentId;
    selected.timeframe = selection.timeframe;
    syncSelectionLists();
    snapshot = null;
    void loadSnapshot();
    if (timeframeChanged) {
      void loadMarketPrices();
    }
  });

  // Layout controls: markets list, details drawer, full screen.
  const setDrawer = (open) => {
    workspace.dataset.drawer = open ? "open" : "closed";
    const toggle = $("#drawer-toggle");
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Hide details ▸" : "◂ Show details";
  };
  $("#drawer-toggle").addEventListener("click", () => {
    setDrawer(workspace.dataset.drawer !== "open");
    redrawChart();
  });
  let drawerBeforeFullscreen = "open";
  const applyFullscreen = (on) => {
    if (layoutState.fullscreen === on) return;
    layoutState.fullscreen = on;
    workspace.classList.toggle("is-fullscreen", on);
    document.body.classList.toggle("chart-fullscreen", on);
    const button = $("#fullscreen-button");
    button.setAttribute("aria-pressed", String(on));
    button.textContent = on ? "✕ Exit full screen" : "⛶ Full screen";
    if (on) {
      drawerBeforeFullscreen = workspace.dataset.drawer;
      setDrawer(false);
    } else {
      setDrawer(drawerBeforeFullscreen === "open");
    }
    redrawChart();
  };
  $("#fullscreen-button").addEventListener("click", async () => {
    if (layoutState.fullscreen) {
      if (document.fullscreenElement) await document.exitFullscreen().catch(() => {});
      applyFullscreen(false);
      return;
    }
    applyFullscreen(true);
    try {
      if (workspace.requestFullscreen) await workspace.requestFullscreen();
    } catch {
      // The fixed-overlay fallback (.is-fullscreen) stays in place.
    }
  });
  document.addEventListener("fullscreenchange", () => {
    if (!document.fullscreenElement && layoutState.fullscreen) applyFullscreen(false);
    else redrawChart();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !layoutState.fullscreen) return;
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    applyFullscreen(false);
    $("#fullscreen-button").focus({ preventScroll: true });
  });
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => {
      const width = Math.round($("#chart-container").clientWidth);
      if ((snapshot || liveTimeframe) && width > 0 && Math.abs(width - chartView.width) > 2) renderChart(snapshot, preferences);
    }).observe($("#chart-container"));
  }

  // Provenance links open the drawer section they point to.
  document.addEventListener("click", (event) => {
    if (!event.target.closest?.("a[href=\"#snapshot-provenance\"]")) return;
    setDrawer(true);
    const section = $("#snapshot-provenance");
    section.open = true;
    section.querySelector(".nested-details").open = true;
  });
  const refreshTimeframesAndStyles = mountChartToolbar({ document,
    state: () => ({ snapshot, preferences, selected, symbols, chartTimeframe: liveTimeframe }),
    update: setPreferences, select: chooseTimeframe, signals: setSignals,
    served: () => desk.served(), live: () => liveOnlyTimeframes(desk.served()),
    futuresNoData: () => futuresNoData(),
    refused: () => refusedForView(),
  });
  indicatorDialog = mountIndicatorDialog({ document,
    state: () => ({ snapshot, preferences }),
    update: setPreferences,
    availability: (id) => SPOT_ANALYSIS_IDS.includes(id) && id !== "vwap" ? analysisAvailability(snapshot, id)
      : INDICATOR_IDS.includes(id) ? indicatorAvailability(snapshot, id) : null,
  });
  const refreshToolbar = () => { refreshTimeframesAndStyles(); indicatorDialog.refresh(); };
  const refreshOrderFlowDesk = mountOrderFlowDesk({ document, desk, live, panelBody, slotExtra: () => singleTape.root,
    depth: { on: () => ladderToggle.on(), toggle: () => { ladderToggle.toggle(); document.querySelector('[data-control="toggle-dom-ladder"]')?.setAttribute("aria-pressed", String(ladderToggle.on())); } },
    state: () => ({ snapshot, preferences, selected, symbols, panelInterval: panelInterval(), chartTimeframe: liveTimeframe,
      futures: futuresView() ? { loading: futuresState.loading || !futuresState.key, error: futuresState.error, asOf: futuresState.source?.futures.asOf ?? null, body: futuresState.source?.futures.body ?? null } : null,
      gold: goldDeskState() }),
    select: (choice) => desk.select(choice),
    redraw: redrawChart,
    extras: { get: () => ORDERFLOW_EXTRAS.value, set: (next) => { ORDERFLOW_EXTRAS.set(next); redrawChart(); } },
    replay: {
      state: () => ({ active: chartView.replayEnd !== null, index: chartView.replayEnd, count: snapshot?.candles?.length ?? 0 }),
      start: () => {
        const count = snapshot?.candles?.length ?? 0;
        if (count < 3) return;
        chartView.replayEnd = Math.max(1, Math.floor(count * 0.6));
        redrawChart();
        refreshChartMenus();
      },
      step: (delta) => {
        if (chartView.replayEnd === null || !snapshot) return;
        chartView.replayEnd = Math.max(1, Math.min(snapshot.candles.length - 1, chartView.replayEnd + delta));
        redrawChart();
        refreshChartMenus();
      },
      stop: () => {
        chartView.replayEnd = null;
        redrawChart();
        refreshChartMenus();
      },
    },
  });
  refreshDeskStatus = () => refreshOrderFlowDesk.status?.();
  futuresSymbol = () => refreshOrderFlowDesk.perpSymbol?.() ?? null;
  refreshFuturesState = () => refreshOrderFlowDesk.futures?.();
  const refreshSignalsPanel = mountSignalsPanel({ document,
    state: () => ({ preferences, selected, symbols }),
    setSignals,
    onPosition: (view) => { signalBox.view = view; MAIN_CHART.host?.redraw(); },
  });
  events = mountEvents({ document, onMarkers: () => { MAIN_CHART.host?.redraw(); noteChartView(preferences); } });
  practice = mountPracticeSignals({ document, liveOn: () => live.enabled(),
    chart: () => (futuresView() ? { market: "usdm", symbol: futuresSymbol(), timeframe: chartTimeframe() } : { market: "spot", symbol: snapshot?.symbol ?? "", timeframe: chartTimeframe() }),
    // A full render (not only the overlay): the chart background follows whether boxes are drawn. Nothing to do while they are off.
    onChange: () => { if (practice?.settings().boxes || MAIN_CHART.practiceDrawn || MAIN_CHART.paperDrawn || practice?.chartPlan()) redrawChart(); noteChartView(preferences); },
    showOnChart: (signal) => showSignalOnChart(signal),
    // #516 signal profile for the card: only when the main chart shows the signal's own Futures coin and timeframe.
    profileFor: (signal) => {
      const source = MAIN_CHART.profileSource;
      if (!source?.futures || signal?.market !== "usdm" || source.symbol !== signal.coin || source.timeframe !== signal.timeframe) return null;
      return signalProfile(source.candles, signal, source.timeframeMs, profileLimits(practice?.settings()));
    } });
  // #516 owner-answer:default-zoom-candle-selector: "Show: 50 · 100 · 200 · All" in the chart's
  // title row. Display only: the view changes, never the history or what indicators use.
  const showGroup = document.createElement("div");
  showGroup.className = "chart-show segmented";
  showGroup.setAttribute("role", "group");
  showGroup.setAttribute("aria-label", "Candles shown on the chart");
  showGroup.append(Object.assign(document.createElement("span"), { className: "chart-show-label", textContent: "Show:" }));
  const showButtons = SHOW_OPTIONS.map((value) => {
    const button = Object.assign(document.createElement("button"), { type: "button", textContent: value });
    button.dataset.control = `chart-show-${value}`;
    button.title = value === "All" ? "Show every loaded candle (Auto scale)" : `Show the most recent ${value} candles (Auto scale); the history and the indicators are unchanged`;
    button.addEventListener("click", () => {
      MAIN_CHART.show = value;
      saveShow(localStorage, value);
      MAIN_CHART.initialBars = showBars(value);
      MAIN_CHART.resetBars = showBars(value);
      for (const other of showButtons) other.setAttribute("aria-pressed", String(other === button));
      redrawChart();
      MAIN_CHART.host?.reset();
    });
    button.setAttribute("aria-pressed", String(value === MAIN_CHART.show));
    return button;
  });
  showGroup.append(...showButtons);
  $(".chart-head #practice-menu")?.before(showGroup);
  // #516 fit-to-price: the price-scale setting and the label size, in the title row next to "Show"
  // (the chart toolbar has no free room at narrow widths: two more buttons there wrap it).
  // The Auto scale leaves the indicator overlays out unless "Scale includes indicators" is on. Both remembered.
  const displayGroup = document.createElement("div");
  displayGroup.className = "chart-display-settings segmented";
  displayGroup.setAttribute("role", "group");
  displayGroup.setAttribute("aria-label", "Price scale and label size");
  displayGroup.append(Object.assign(document.createElement("span"), { className: "chart-show-label", textContent: "Scale:" }));
  const displayButton = (control, text) => { const button = Object.assign(document.createElement("button"), { type: "button", textContent: text }); button.dataset.control = control; return button; };
  const indicatorsButton = displayButton("chart-scale-indicators", "+ indicators");
  const largeButton = displayButton("chart-label-size", "A+ labels");
  const paintDisplay = () => {
    const display = MAIN_CHART.display;
    indicatorsButton.setAttribute("aria-pressed", String(display.scaleIndicators));
    indicatorsButton.title = display.scaleIndicators
      ? "Scale includes indicators: on — the Auto scale also fits the indicator lines. Click to fit the candles and the signal's levels only."
      : "Scale includes indicators: off — the Auto scale fits the candles and the signal's levels; indicator lines may run off the chart. Click to include them.";
    largeButton.setAttribute("aria-pressed", String(display.labels === "Large"));
    largeButton.title = `Chart label size: ${display.labels} (signal levels, R ticks, Auto Fibonacci, Wyckoff). Click for ${display.labels === "Large" ? "Normal" : "Large (about +30%)"}.`;
  };
  const setDisplay = (next) => { MAIN_CHART.display = next; saveDisplay(localStorage, next); paintDisplay(); MAIN_CHART.host?.setAutoScale(true); redrawChart(); };
  indicatorsButton.addEventListener("click", () => setDisplay({ ...MAIN_CHART.display, scaleIndicators: !MAIN_CHART.display.scaleIndicators }));
  largeButton.addEventListener("click", () => setDisplay({ ...MAIN_CHART.display, labels: MAIN_CHART.display.labels === "Large" ? "Normal" : "Large" }));
  paintDisplay();
  displayGroup.append(indicatorsButton, largeButton);
  showGroup.after(displayGroup);
  // #516 Key levels (signal engine): "Key levels: All ▾" in the title row, only while the row is on.
  const keyMenu = document.createElement("details");
  keyMenu.id = "key-levels-menu";
  keyMenu.className = "chart-menu key-levels-menu";
  keyMenu.hidden = true;
  const keySummary = document.createElement("summary");
  const keyPanel = Object.assign(document.createElement("div"), { className: "chart-menu-panel key-levels-panel" });
  keyPanel.setAttribute("role", "group");
  keyPanel.setAttribute("aria-label", "Key levels shown");
  const paintKeyMenu = () => {
    keySummary.textContent = `Key levels: ${presetText(keyLevelsSettings)}`;
    keyPanel.replaceChildren();
    for (const [value, text] of KEY_LEVEL_PRESETS) {
      const label = Object.assign(document.createElement("label"), { className: "key-levels-row" });
      const input = Object.assign(document.createElement("input"), { type: "radio", name: "key-levels-preset", checked: keyLevelsSettings.preset === value });
      input.dataset.control = `key-levels-${value.toLowerCase().replace(/\s+/g, "-")}`;
      input.addEventListener("change", () => { keyLevelsSettings = { ...keyLevelsSettings, preset: value }; saveKeyLevels(localStorage, keyLevelsSettings); paintKeyMenu(); redrawChart(); });
      label.append(input, ` ${text}`);
      keyPanel.append(label);
    }
    if (keyLevelsSettings.preset === "Custom") {
      const custom = Object.assign(document.createElement("div"), { className: "key-levels-custom" });
      for (const [name, short, words] of KEY_LEVELS) {
        const label = Object.assign(document.createElement("label"), { className: "key-levels-row" });
        const input = Object.assign(document.createElement("input"), { type: "checkbox", checked: keyLevelsSettings.custom.includes(name) });
        input.dataset.control = `key-level-${name}`;
        input.addEventListener("change", () => {
          const set = new Set(keyLevelsSettings.custom);
          if (input.checked) set.add(name); else set.delete(name);
          keyLevelsSettings = { ...keyLevelsSettings, custom: KEY_LEVELS.map(([id]) => id).filter((id) => set.has(id)) };
          saveKeyLevels(localStorage, keyLevelsSettings);
          redrawChart();
        });
        label.append(input, ` ${short} — ${words}`);
        custom.append(label);
      }
      keyPanel.append(custom);
    }
    keyPanel.append(Object.assign(document.createElement("p"), { className: "card-note", textContent: "The signal engine's own levels as served (never recomputed here). Display only, not a signal." }));
  };
  paintKeyMenu();
  keyMenu.append(keySummary, keyPanel);
  displayGroup.after(keyMenu);
  // #516 chart views: "Chart view: Clean · Standard · Full · Custom" above the chart.
  const viewGroup = Object.assign(document.createElement("div"), { id: "chart-view-switch", className: "chart-view-switch", title: CHART_VIEW_NOTE });
  viewGroup.setAttribute("role", "group");
  viewGroup.setAttribute("aria-label", "Chart view");
  const applyChartView = (view) => {
    const current = chartToggles(preferences);
    if (!current) return;
    const target = targetSnapshot({ ...chartViewState, view }, current);
    chartViewApplying = true;
    try {
      chartViewState = { ...chartViewState, view };
      if (target) {
        setPreferences({ ...preferences, visible: [...target.visible], beginnerVisible: [...target.beginnerVisible], volume: target.volume, beginnerVolume: target.beginnerVolume }, false);
        keyLevelsSettings = { preset: target.keyPreset, custom: [...target.keyCustom] };
        saveKeyLevels(localStorage, keyLevelsSettings);
        paintKeyMenu();
        practice.setSettings({ boxes: target.boxes, levels: target.levels, profile: target.profile });
        events.setMarkers(target.markers);
      }
      saveChartView(localStorage, chartViewState);
    } finally {
      chartViewApplying = false;
    }
    paintChartView();
    redrawChart();
    // Standard: the volume profile sits in the right margin, so the candles are fitted left of its strip (as Reset does).
    if (view === "Standard" && MAIN_CHART.host) { chartView.scale = "auto"; MAIN_CHART.host.reset(); redrawChart(); }
  };
  paintChartView = () => {
    viewGroup.replaceChildren(Object.assign(document.createElement("span"), { className: "chart-view-label", textContent: "Chart view:" }));
    for (const view of CHART_VIEWS) {
      const button = Object.assign(document.createElement("button"), { type: "button", textContent: view });
      button.dataset.control = `chart-view-${view.toLowerCase()}`;
      button.setAttribute("aria-pressed", String(chartViewState.view === view));
      button.disabled = view === "Custom" && !chartViewState.custom;
      button.title = view === "Full" ? "Full: exactly today's chart (your toggles as they were)" : view === "Custom" ? "Custom: your own choice of toggles (remembered)"
        : view === "Clean" ? "Clean: candles, the active signal box and the four main key levels; price only on the right axis"
          : "Standard: all key levels, VWAP and the volume profile in the right margin; price and VWAP on the right axis";
      button.addEventListener("click", () => applyChartView(view));
      viewGroup.append(button);
    }
  };
  paintChartView();
  document.getElementById("chart-heading")?.after(viewGroup);
  document.addEventListener("click", (event) => { if (keyMenu.open && !keyMenu.contains(event.target)) keyMenu.open = false; });
  keyLevelsRedraw = () => redrawChart();
  // A minute after each 15m close: read the levels again while the row is on (the chart's own coin).
  const scheduleKeyLevels = () => {
    const now = Date.now();
    const next = Math.floor((now - 60_000) / KEY_LEVELS_QUARTER) * KEY_LEVELS_QUARTER + KEY_LEVELS_QUARTER + 60_000;
    setTimeout(() => {
      if (!keyMenu.hidden && document.visibilityState === "visible" && keyLevelsState.coin && keyLevelsDue(keyLevelsState.coin)) void loadKeyLevelsFor(keyLevelsState.coin);
      scheduleKeyLevels();
    }, Math.max(1000, next - now));
  };
  scheduleKeyLevels();
  refreshChartMenus = () => { refreshToolbar(); refreshOrderFlowDesk(); refreshSignalsPanel(); renderPanelCharts(); practice?.chartChanged?.(); };
  history.addEventListener("change", () => { void loadSnapshot(); });
  cutoff.addEventListener("change", () => { void loadSnapshot(); });
  $("#beginner-button").addEventListener("click", () => setPreferences({ ...preferences, mode: "beginner" }));
  $("#pro-button").addEventListener("click", () => setPreferences({ ...preferences, mode: "pro" }));
  refreshButton.addEventListener("click", () => { void runRefresh(); });
  // The one validated refresh path: the Refresh button and CE6 auto-refresh.
  // An auto-refresh failure keeps the data shown (stale, with the reason in
  // the auto-refresh status) instead of clearing the chart.
  async function runRefresh({ auto = false } = {}) {
    if (refreshInFlight || !selected.instrumentId || cutoff.value) return;
    const selectedInstrument = symbols.find((item) => item.instrument_id === selected.instrumentId);
    if (!selectedInstrument) return;
    const sequence = ++requestSequence;
    const instrumentId = selected.instrumentId;
    const symbol = selectedInstrument.symbol;
    const selectedTimeframe = selected.timeframe;
    refreshInFlight = true;
    updateRefreshAvailability();
    refreshButton.disabled = true;
    refreshButton.textContent = "Bounded refresh in progress…";
    controlError.hidden = true;
    try {
      const response = await refreshSnapshot(globalThis.fetch, {
        instrumentId,
        timeframe: selectedTimeframe,
        limit: selectedHistory(),
      });
      if (sequence !== requestSequence) return;
      const validationError = validateSnapshot(response, { instrumentId, symbol, timeframe: selectedTimeframe });
      if (validationError) throw new Error(validationError);
      snapshot = response;
      markerState.response = null;
      renderLoaded(snapshot);
      markerAsOf = undefined;
      void loadMarkers(snapshot);
      desk.seed(selectedInstrument, selectedTimeframe, response);
    } catch (error) {
      if (auto) throw error;
      showFailure(error, sequence);
    } finally {
      refreshInFlight = false;
      refreshButton.textContent = "Explicitly refresh from provider";
      updateRefreshAvailability();
    }
  }
  // CE6: refresh the on-screen Spot snapshot shortly after each candle close
  // while the desk is visible (default on; the header toggle turns it off).
  let autoOn = loadAutoRefresh(localStorage);
  const autoStatus = $("#auto-refresh-status");
  const autoToggle = $("#auto-refresh-toggle");
  const auto = autoRefresh = createAutoRefresh({
    refresh: () => runRefresh({ auto: true }),
    timeframeSeconds: () => (document.body.dataset.market === "futures" || cutoff.value ? 0 : TIMEFRAME_SECONDS[selected.timeframe] ?? 0),
    enabled: () => autoOn,
    // #660 C4: one visible chip with the state for the market on screen (the
    // status line stays for screen readers only, never a second, contrary chip).
    onStatus: ({ state, text }) => {
      // Item 2: on Futures the research API refreshes the data (#768); the chip says its
      // real state from the served freshness fields (fail-closed). Not a toggle there.
      // (whatever the Spot auto-refresh setting: the research API refreshes Futures on its own)
      const onFutures = document.body.dataset.market === "futures";
      const futuresAuto = onFutures ? (futuresAutoView() ?? (futuresState.error
        ? { state: "unavailable", text: "Auto-refresh: no data", title: futuresState.error.reason ?? "The Futures research data could not be read." }
        : { state: "unavailable", text: "Auto-refresh: reading…", title: "Reading the Futures research data. The chip shows the research API's refresh state once the data is read." })) : null;
      if (autoStatus) {
        autoStatus.textContent = text;
        autoStatus.dataset.state = state;
        autoStatus.classList.add("sr-only");
        // Owner, 2026-12-19: on Futures only the chip above says the state; the Spot
        // status line ("not available here") is taken out, also for screen readers.
        autoStatus.hidden = Boolean(futuresAuto);
      }
      if (!autoToggle) return;
      if (futuresAuto) {
        autoToggle.disabled = true;
        autoToggle.dataset.state = futuresAuto.state;
        autoToggle.textContent = futuresAuto.text;
        autoToggle.title = futuresAuto.title;
        autoToggle.setAttribute("aria-label", futuresAuto.title);
        autoToggle.dataset.futures = "true";
        return;
      }
      delete autoToggle.dataset.futures;
      autoToggle.removeAttribute("aria-label");
      const unavailable = state === "unavailable";
      autoToggle.disabled = unavailable;
      autoToggle.dataset.state = state;
      autoToggle.textContent = unavailable
        ? (document.body.dataset.market === "futures" ? "Auto-refresh: not on Futures research data" : "Auto-refresh: not for a historical cutoff")
        : state === "off" ? "Auto-refresh: off" : text.replace(/^Auto-refresh on/, "Auto-refresh: on");
      autoToggle.title = unavailable ? "Auto-refresh refreshes the current Spot snapshot; it does not apply here." : "Turn auto-refresh on or off";
    },
  });
  autoToggle?.setAttribute("aria-pressed", String(autoOn));
  autoToggle?.addEventListener("click", () => {
    autoOn = !autoOn;
    saveAutoRefresh(localStorage, autoOn);
    autoToggle.setAttribute("aria-pressed", String(autoOn));
    autoToggle.textContent = autoOn ? "Auto-refresh: on" : "Auto-refresh: off";
    auto.schedule();
  });
  if (autoToggle) autoToggle.textContent = autoOn ? "Auto-refresh: on" : "Auto-refresh: off";
  desk.onChange(() => auto.schedule());
  document.addEventListener("desk:market", () => auto.schedule());
  auto.schedule();
  renderPreferences();
  await loadSymbols();
}
