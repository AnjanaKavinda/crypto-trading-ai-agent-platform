// Chart engine (#598 CE1): TradingView Lightweight Charts™ v5.2.1 (Apache-2.0,
// vendored with LICENSE and NOTICE in ./vendor/lightweight-charts). One host
// per chart container: candles and indicator series on canvas, an overlay SVG
// for drawings, markers and labelled shapes (positioned with the chart's own
// coordinates), optional under/over canvases for live layers, an HTML legend
// that collapses, and pane headers. The TradingView attribution logo is kept
// on every chart, as its licence requires. Display only: nothing is sent.
import {
  BarSeries, CandlestickSeries, ColorType, CrosshairMode, createChart, HistogramSeries, LineSeries, LineStyle, LineType, PriceScaleMode,
} from "./vendor/lightweight-charts/lightweight-charts.standalone.production.mjs";

export const ENGINE = Object.freeze({ name: "TradingView Lightweight Charts", version: "5.2.1", licence: "Apache-2.0" });
const SVG_NS = "http://www.w3.org/2000/svg";
const SCALE_MODES = Object.freeze({ auto: PriceScaleMode.Normal, log: PriceScaleMode.Logarithmic, percent: PriceScaleMode.Percentage });
export const PANE_HEIGHT = 110;
export const COLLAPSED_PANE = 30;

const element = (document, tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

function mainSeriesFor(chart, style) {
  if (style === "bars") return chart.addSeries(BarSeries, { upColor: "#22c55e", downColor: "#ef4444", thinBars: false });
  if (style === "line" || style === "step") {
    return chart.addSeries(LineSeries, { color: "#e6edf3", lineWidth: 2, lineType: style === "step" ? LineType.WithSteps : LineType.Simple });
  }
  const hollow = style === "hollow";
  return chart.addSeries(CandlestickSeries, {
    upColor: hollow ? "rgba(0,0,0,0)" : "#22c55e", downColor: "#ef4444", borderVisible: hollow,
    borderUpColor: "#22c55e", borderDownColor: "#ef4444", wickUpColor: "#22c55e", wickDownColor: "#ef4444",
  });
}

// host.render(model) draws; host.helpers() gives coordinates; host.destroy().
const LINE_STYLES = Object.freeze({ dashed: LineStyle.Dashed, dotted: LineStyle.Dotted, solid: LineStyle.Solid });

export function createDeskChart(target, { document = globalThis.document, compact = false, onCrosshair = () => {}, onRange = () => {}, onLayout = () => {} } = {}) {
  const stage = element(document, "div", "chart-stage lw-stage");
  const under = element(document, "div", "chart-layer chart-under");
  const root = element(document, "div", "lw-root");
  const overlay = document.createElementNS(SVG_NS, "svg");
  overlay.setAttribute("class", "chart-overlay");
  overlay.setAttribute("aria-hidden", "false");
  const over = element(document, "div", "chart-layer chart-over");
  const legend = element(document, "div", "chart-legend overlay-legend html-legend");
  const panes = element(document, "div", "pane-headers");
  stage.append(under, root, overlay, over, panes, legend);
  stage.tabIndex = 0;
  stage.setAttribute("role", "group");

  let chart = null;
  let structure = null;
  let main = null;
  let series = new Map();
  let model = null;
  let syncing = false;
  let inspected = null;
  let redrawOverlay = () => {};
  // #644 K6: overlays follow the price scale too (axis drag, wheel, autoscale),
  // not only the time range: a cheap per-frame check of the price mapping
  // redraws them when it changed.
  let priceSignature = "";
  let destroyed = false;
  const scaleSignature = () => (main ? `${main.coordinateToPrice(0)}|${main.coordinateToPrice(100)}` : "");
  const watchScale = () => {
    if (destroyed) return;
    if (chart && main && stage.isConnected && !document.hidden) {
      const signature = scaleSignature();
      if (signature !== priceSignature) redrawOverlay();
    }
    requestAnimationFrame(watchScale);
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(watchScale);
  // Range sync follows the user (wheel, drag, keys, toolbar), never a data
  // update such as a new live second or candle.
  let userInput = 0;
  // #613 F2: a fresh chart fits its data once it has its real size (the
  // container can still be 0 px wide when it is built), until the user moves it.
  // A resize keeps fitting (autoFit) until the user zooms or pans; live
  // bars arriving later never re-fit, so they cannot stretch the range.
  let pendingFit = false;
  let autoFit = false;
  const touched = () => { userInput = Date.now(); pendingFit = false; autoFit = false; };
  const applyFit = ({ all = false } = {}) => {
    if (!chart || !model?.bars?.length || root.clientWidth <= 0) return;
    const count = model.bars.length;
    // padLeft: a fixed window (e.g. 10 minutes) even before that much data exists.
    const from = model.initialBars && !all ? (model.padLeft ? count - model.initialBars : Math.max(0, count - model.initialBars)) : 0;
    // #614: a right strip (DOM ladder, volume profile) stays free of candles.
    const strip = model.rightStrip ?? 0;
    const plot = chart.timeScale().width();
    const span = (count + 3 - from) / Math.max(0.2, 1 - (plot > 0 ? strip / plot : 0));
    chart.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: from - 0.5 + span });
  };
  for (const type of ["wheel", "pointerdown", "keydown", "touchstart"]) stage.addEventListener(type, touched, { passive: true, capture: true });
  stage.addEventListener("pointermove", (event) => { if (event.buttons) touched(); }, { passive: true, capture: true });

  const build = (next) => {
    chart?.remove();
    chart = createChart(root, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: next.transparent ? "rgba(0,0,0,0)" : "#0b0f14" },
        textColor: "#9aa7b5", fontSize: compact ? 10 : 11, attributionLogo: true,
        panes: { separatorColor: "#2a3441", separatorHoverColor: "#3a4656", enableResize: true },
      },
      grid: { vertLines: { color: "#161d27" }, horzLines: { color: "#161d27" } },
      rightPriceScale: { borderColor: "#2a3441", minimumWidth: 70 },
      timeScale: { borderColor: "#2a3441", timeVisible: true, secondsVisible: Boolean(next.secondsVisible), rightOffset: 3, shiftVisibleRangeOnNewBar: true,
        ...(next.rightStrip > 0 ? { rightOffsetPixels: next.rightStrip + 24 } : {}) },
      crosshair: { mode: CrosshairMode.Normal },
      handleScroll: true,
      handleScale: { axisPressedMouseMove: { time: true, price: true }, axisDoubleClickReset: { time: true, price: true }, mouseWheel: true, pinch: true },
    });
    series = new Map();
    main = next.style === "none" ? null : mainSeriesFor(chart, next.style);
    chart.subscribeCrosshairMove((param) => {
      // The pointer left the chart: the readout goes back to the pinned candle.
      if (!param?.point) { onCrosshair({ leave: true }); return; }
      // Only real pointer moves (a data update under a still mouse is not one).
      if (param.sourceEvent && param.logical !== undefined && param.logical !== null) {
        inspected = Math.round(param.logical);
        onCrosshair({ index: inspected, time: param.time, user: true });
      }
    });
    chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
      const visible = chart.timeScale().getVisibleRange();
      if (visible) { target.dataset.visibleFrom = String(visible.from); target.dataset.visibleTo = String(visible.to); }
      redrawOverlay();
      if (!syncing && Date.now() - userInput < 1500) onRange(chart.timeScale().getVisibleRange(), chart.timeScale().getVisibleLogicalRange());
      else if (!syncing) onRange(null, null);
    });
    structure = next.structure;
  };

  // Keyboard: ← → inspect the previous/next candle, Shift+← → pan, + − zoom,
  // Home/End jump, 0 resets. The chart area also resets on double-click.
  stage.addEventListener("keydown", (event) => {
    if (!chart || !model?.bars?.length) return;
    const count = model.bars.length;
    const time = chart.timeScale();
    const range = time.getVisibleLogicalRange();
    if (["+", "=", "-", "_"].includes(event.key)) {
      event.preventDefault();
      host.zoom(["+", "="].includes(event.key) ? 0.5 : 2);
      return;
    }
    if (event.key === "0") { event.preventDefault(); host.reset(); return; }
    if (event.shiftKey && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      host.pan(event.key === "ArrowLeft" ? -Math.max(1, Math.round((range.to - range.from) / 4)) : Math.max(1, Math.round((range.to - range.from) / 4)));
      return;
    }
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    const jump = { Home: 0, End: count - 1 }[event.key];
    if (step === undefined && jump === undefined) return;
    event.preventDefault();
    const next = Math.max(0, Math.min(count - 1, jump ?? (inspected ?? count - 1) + step));
    host.inspect(next, { user: true, keyboard: true });
    if (range && (next < range.from || next > range.to)) time.scrollToPosition(next - count + 1 + Math.floor((range.to - range.from) / 2), false);
  });
  stage.addEventListener("dblclick", (event) => {
    if (event.target.closest?.(".html-legend, .pane-headers")) return;
    host.reset();
  });
  if (typeof ResizeObserver === "function") new ResizeObserver(() => { if (autoFit) applyFit(); redrawOverlay(); host.layoutPanes(); }).observe(stage);

  const host = {
    stage, overlay, under, over, legend,
    get chart() { return chart; },
    get mainSeries() { return main; },
    // model: { structure, style, scaleMode, bars, volume, overlays, panes,
    // priceLines, height, transparent, secondsVisible, keepRange }
    render(next) {
      const previous = chart ? chart.timeScale().getVisibleLogicalRange() : null;
      const rebuilt = !chart || next.structure !== structure;
      if (rebuilt) build(next);
      model = next;
      stage.style.height = `${next.height}px`;
      if (main) {
        main.setData(next.bars);
        main.priceScale().applyOptions({ mode: SCALE_MODES[next.scaleMode] ?? PriceScaleMode.Normal, autoScale: true });
        if (host.priceLinesOf === main) for (const line of host.priceLines ?? []) main.removePriceLine(line);
        host.priceLinesOf = main;
        host.priceLines = (next.priceLines ?? []).map((line) => main.createPriceLine({
          price: line.price, color: line.color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: line.title,
        }));
      }
      // Overlays (price pane) and sub-pane series; created once per structure.
      let paneIndex = 1;
      const wanted = [];
      for (const item of next.overlays ?? []) wanted.push({ ...item, pane: 0 });
      for (const pane of next.panes ?? []) {
        for (const item of pane.series) wanted.push({ ...item, pane: paneIndex, paneId: pane.id });
        paneIndex += 1;
      }
      for (const item of wanted) {
        let api = series.get(item.key);
        if (!api) {
          // #635 C2: each price-pane overlay names itself on the price axis.
          const options = { color: item.color, lineWidth: item.width ?? 2, priceLineVisible: false, lastValueVisible: item.pane > 0 || Boolean(item.axisTitle), crosshairMarkerVisible: item.pane > 0, title: item.axisTitle ?? "" };
          if (item.type === "histogram") api = chart.addSeries(HistogramSeries, { color: item.color, priceLineVisible: false, lastValueVisible: false, ...(item.volume ? { priceFormat: { type: "volume" } } : {}) }, item.pane);
          else api = chart.addSeries(LineSeries, { ...options, lineType: item.step ? LineType.WithSteps : LineType.Simple, lineStyle: LINE_STYLES[item.lineStyle] ?? (item.dashed ? LineStyle.Dashed : LineStyle.Solid) }, item.pane);
          for (const price of item.references ?? []) api.createPriceLine({ price, color: "#3a4656", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false });
          series.set(item.key, api);
        } else {
          api.applyOptions({ color: item.color, ...(item.type === "histogram" ? {} : { lineWidth: item.width ?? 2, ...(item.axisTitle ? { title: item.axisTitle } : {}) }) });
        }
        api.setData(item.data);
      }
      // Pane sizes as stretch factors: the price pane gets its height, each
      // sub-pane PANE_HEIGHT px (COLLAPSED_PANE px when collapsed).
      const panesApi = chart.panes();
      const subHeights = (next.panes ?? []).map((pane) => (pane.collapsed ? COLLAPSED_PANE : PANE_HEIGHT));
      panesApi[0]?.setStretchFactor(Math.max(1, next.height - 30 - subHeights.reduce((sum, value) => sum + value, 0)));
      subHeights.forEach((height, index) => panesApi[index + 1]?.setStretchFactor(height));
      if (rebuilt) {
        if (next.keepRange && previous) chart.timeScale().setVisibleLogicalRange(previous);
        else { pendingFit = true; autoFit = true; applyFit(); }
      }
      // A test- and assistive-tech-readable summary of what is drawn.
      target.chartModel = {
        engine: ENGINE,
        style: next.style,
        bars: next.bars,
        overlays: (next.overlays ?? []).map(({ key, label, className, data, color, width, axisTitle, lineStyle, note }) => ({ key, label, className, data, color, width, axisTitle, lineStyle, note })),
        panes: (next.panes ?? []).map(({ id, title, series: items, collapsed }) => ({ id, title, collapsed, series: items.map(({ key, label, className, data, color, width }) => ({ key, label, className, data, color, width })) })),
        priceLines: next.priceLines ?? [],
      };
      target.dataset.chartStyle = next.style;
      target.dataset.engine = `${ENGINE.name} ${ENGINE.version}`;
      // The price scale (the axis's own mapping) for overlays, readers and tests.
      target.priceToY = (price) => host.helpers().priceY(price);
      requestAnimationFrame?.(() => { if (pendingFit && root.clientWidth > 0) { pendingFit = false; applyFit(); } redrawOverlay(); host.layoutPanes(); onLayout(); });
      redrawOverlay();
      return rebuilt;
    },
    setOverlay(draw) {
      redrawOverlay = () => {
        if (!chart) return;
        priceSignature = scaleSignature();
        const width = root.clientWidth;
        const height = root.clientHeight;
        overlay.setAttribute("width", String(width));
        overlay.setAttribute("height", String(height));
        overlay.setAttribute("viewBox", `0 0 ${width} ${height}`);
        overlay.replaceChildren();
        under.replaceChildren();
        over.replaceChildren();
        draw(host.helpers());
      };
    },
    // Coordinates for overlays: bar index → x, price → y on the price pane.
    helpers() {
      const time = chart.timeScale();
      const bars = model?.bars ?? [];
      const plotWidth = time.width();
      const paneHeight = chart.panes()[0]?.getHeight() ?? root.clientHeight;
      const range = time.getVisibleLogicalRange() ?? { from: 0, to: bars.length - 1 };
      const spacing = time.options().barSpacing;
      const xOfIndex = (index) => time.logicalToCoordinate(index);
      const priceY = (price) => {
        const y = main?.priceToCoordinate(price);
        return y === null || y === undefined || !Number.isFinite(y) ? null : y;
      };
      return {
        chart, main, bars, plotWidth, paneHeight, spacing, range, width: root.clientWidth, height: root.clientHeight, strip: model?.rightStrip ?? 0,
        xOfIndex, priceY,
        priceAt: (y) => main?.coordinateToPrice(y) ?? null,
        indexAt: (x) => {
          const logical = time.coordinateToLogical(x);
          return logical === null ? null : Math.max(0, Math.min(bars.length - 1, Math.round(logical)));
        },
      };
    },
    // Pane headers: title, values and tools sit at the top of each sub-pane.
    paneHeaders: [],
    layoutPanes() {
      if (!chart) return;
      const stageRect = stage.getBoundingClientRect();
      const panesApi = chart.panes();
      host.paneHeaders.forEach((header, index) => {
        const element = panesApi[index + 1]?.getHTMLElement?.();
        if (!element) { header.hidden = true; return; }
        const rect = element.getBoundingClientRect();
        header.hidden = false;
        header.style.top = `${rect.top - stageRect.top + 2}px`;
      });
    },
    inspect(index, { user = false, keyboard = false } = {}) {
      if (!chart || !main || !model?.bars?.[index]) return;
      inspected = index;
      const bar = model.bars[index];
      chart.setCrosshairPosition(bar.close ?? bar.value, bar.time, main);
      onCrosshair({ index, time: bar.time, user, keyboard });
    },
    // Other panels: move the crosshair to the same time (no event back).
    showTime(time) {
      if (!chart || !main || !model?.bars?.length) return;
      let index = model.bars.findIndex((bar) => bar.time >= time);
      if (index < 0) index = model.bars.length - 1;
      const bar = model.bars[index];
      chart.setCrosshairPosition(bar.close ?? bar.value, bar.time, main);
      target.dataset.crosshairTime = String(bar.time);
    },
    clearCrosshair() { chart?.clearCrosshairPosition(); },
    setVisibleRange(range) {
      if (!chart || !range) return;
      syncing = true;
      target.dataset.syncedFrom = String(range.from);
      try { chart.timeScale().setVisibleRange(range); } catch { /* range outside data */ }
      syncing = false;
      redrawOverlay();
    },
    zoom(factor) {
      touched();
      const time = chart.timeScale();
      const range = time.getVisibleLogicalRange();
      if (!range) return;
      const span = Math.max(5, (range.to - range.from) * factor);
      time.setVisibleLogicalRange({ from: range.to - span, to: range.to });
    },
    pan(bars) {
      touched();
      const time = chart.timeScale();
      const range = time.getVisibleLogicalRange();
      if (range) time.setVisibleLogicalRange({ from: range.from + bars, to: range.to + bars });
    },
    reset() {
      if (!chart) return;
      touched();
      applyFit({ all: true });
      for (const pane of chart.panes()) for (const item of pane.getSeries()) item.priceScale().applyOptions({ autoScale: true });
    },
    visibleText() {
      const range = chart?.timeScale().getVisibleLogicalRange();
      const count = model?.bars?.length ?? 0;
      if (!range || !count) return `Showing 0 of ${count}`;
      const from = Math.max(1, Math.ceil(range.from) + 1);
      const to = Math.min(count, Math.floor(range.to) + 1);
      return `Showing candles ${from}–${to} of ${count}`;
    },
    redraw() { redrawOverlay(); },
    // #644 K6: move labelled price lines (by title) without rebuilding them;
    // a line without a finite price is hidden.
    setPriceLinePrices(prices) {
      // Only lines of the current series (an overlay redraw during a rebuild
      // can run before the new lines exist).
      if (!main || host.priceLinesOf !== main) return;
      for (const line of host.priceLines ?? []) {
        const title = line.options().title;
        if (!Object.hasOwn(prices, title)) continue;
        const price = prices[title];
        line.applyOptions(Number.isFinite(price) ? { price, lineVisible: true, axisLabelVisible: true } : { lineVisible: false, axisLabelVisible: false });
      }
    },
    destroy() { destroyed = true; chart?.remove(); chart = null; stage.remove(); },
  };
  return host;
}

export function svgNode(document, tag, attributes = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  return node;
}
