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

// #660 B2: a toolbar / key zoom step is a fixed factor of the visible candles.
export const ZOOM_STEP = 1.25;
export const MIN_VISIBLE_BARS = 5;
// #660 B3: the latest candle sits this far from the right edge (plus any strip).
export const RIGHT_GAP_PX = 24;
// #660 B2: the next visible window for a zoom by `factor` (< 1 zooms in),
// counted in real candles (the empty space right of the latest one is kept,
// not scaled). Returns { from, to } in logical units.
export function zoomedRange(range, factor, count, minBars = MIN_VISIBLE_BARS) {
  const lastEdge = count - 0.5;
  const rightGap = Math.max(0, range.to - lastEdge);
  const barsTo = Math.min(range.to, lastEdge);
  const bars = Math.max(1e-9, barsTo - range.from);
  const next = Math.max(Math.min(minBars, count), Math.min(count + 3, bars * factor));
  return { from: barsTo - next, to: barsTo + rightGap };
}

export function createDeskChart(target, { document = globalThis.document, compact = false, onCrosshair = () => {}, onRange = () => {}, onLayout = () => {}, onScale = () => {} } = {}) {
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
  // Polish #3: the DOM ladder strip drawn inside the plot next to the price
  // axis (px, 0 = none). While it shows, the axis tags keep their coloured
  // value but drop the in-pane name box (the legend names them), and edge
  // markers sit left of the strip, so neither covers the other.
  let ladderStrip = 0;
  // #516: a paper signal on a phone's width asks for the same (model.bareTags): its own names stand there.
  const noNames = () => ladderStrip > 0 || Boolean(model?.bareTags);
  // #644 K6: overlays follow the price scale too (axis drag, wheel, autoscale),
  // not only the time range: a cheap per-frame check of the price mapping
  // redraws them when it changed.
  let priceSignature = "";
  let lastAutoScale = null;
  let lastScaleMode = null;
  let destroyed = false;
  const scaleSignature = () => (main ? `${main.coordinateToPrice(0)}|${main.coordinateToPrice(100)}` : "");
  const watchScale = () => {
    if (destroyed) return;
    if (chart && main && stage.isConnected && !document.hidden) {
      const signature = scaleSignature();
      if (signature !== priceSignature) redrawOverlay();
      // #660 B1: a price-axis drag turns Lightweight Charts' autoscale off; say so.
      const auto = host.autoScale();
      if (auto !== lastAutoScale) { lastAutoScale = auto; target.dataset.autoScale = String(auto); onScale(auto); }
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
  // Opt-in (model.refitOnNewBars, the footprint only): while the fit made on
  // entering is untouched (no pan, zoom, key, toolbar or synced range), new
  // candles and a change of the plot's width (e.g. the panels' depth gutter,
  // which does not resize the stage) re-fit, counting the candles from the
  // plot width at that moment (model.initialBarsFor), so the readable zoom
  // cannot be widened after the fit. Every other chart keeps the rule above.
  let followFit = false;
  let fewerBars = null;
  // The last visible range seen, kept if a rebuilt chart cannot read its own
  // yet (the user's zoom survives every rebuild that keeps the range).
  let lastLogical = null;
  // The right strip in pixels (DOM ladder, volume profile) the chart reserves.
  let appliedStrip = null;
  let appliedClear = false;
  // #516: how many decimals the price scale writes (model.priceDecimals); null: the library's own, as before.
  let appliedDecimals = null;
  const priceFormat = (places) => (places === null ? { type: "price", precision: 2, minMove: 0.01 } : { type: "price", precision: places, minMove: Number((10 ** -places).toFixed(places)) });
  // #516 "Show on chart": the range asked for, until the user moves or zooms the chart.
  let focused = null;
  const touched = () => { userInput = Date.now(); pendingFit = false; autoFit = false; followFit = false; focused = null; };
  // Every candle from its first one on, with the right strip left free as in applyFit.
  const applyFocus = () => {
    if (!chart || !model?.bars?.length) return;
    const count = model.bars.length;
    const from = Math.max(0, model.bars.findIndex((bar) => bar.time >= focused.range.from));
    const plot = chart.timeScale().width();
    focused.placed = plot > 0; // a chart just built has no width yet: placed on its next frame
    const strip = (model.rightStrip ?? 0) + RIGHT_GAP_PX;
    syncing = true;
    // padBars: free places after the last candle, for a paper signal whose entry comes later than the data.
    chart.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: from - 0.5 + (count - from + (model.padBars ?? 0)) / Math.max(0.2, 1 - (plot > 0 ? strip / plot : 0)) });
    syncing = false;
    redrawOverlay();
  };
  const applyFit = ({ all = false } = {}) => {
    if (!chart || !model?.bars?.length || root.clientWidth <= 0) return;
    const count = model.bars.length;
    const plot = chart.timeScale().width();
    // #614: a right strip (DOM ladder, volume profile) stays free of candles.
    // #660 B3: a small fixed pixel gap (plus the strip), never a share of a narrow plot.
    const strip = (model.rightStrip ?? 0) + RIGHT_GAP_PX;
    // The footprint counts its candles from the plot width when the fit runs
    // (fewer if its real bar spacing proved too narrow, see below).
    const following = model.refitOnNewBars && model.initialBarsFor && plot > 0;
    const initialBars = following ? Math.min(model.initialBarsFor(plot - strip), fewerBars ?? Infinity) : model.initialBars;
    // padLeft: a fixed window (e.g. 10 minutes) even before that much data exists.
    const from = initialBars && !all ? (model.padLeft ? count - initialBars : Math.max(0, count - initialBars)) : 0;
    const span = (count - from + (model.padBars ?? 0)) / Math.max(0.2, 1 - (plot > 0 ? strip / plot : 0));
    chart.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: from - 0.5 + span });
    // The footprint (model.minBarSpacing): the chart applies the range on its
    // next frame; if the real bar spacing is under the readable minimum, fit
    // one candle fewer (never under 6) while the view is still untouched.
    if (following && !all && followFit && model.minBarSpacing && initialBars > 6) {
      requestAnimationFrame?.(() => {
        if (!chart || !followFit || chart.timeScale().options().barSpacing >= model.minBarSpacing - 0.5) { redrawOverlay(); return; }
        fewerBars = initialBars - 1;
        applyFit();
      });
    }
  };
  for (const type of ["wheel", "pointerdown", "keydown", "touchstart"]) stage.addEventListener(type, touched, { passive: true, capture: true });
  stage.addEventListener("pointermove", (event) => { if (event.buttons) touched(); }, { passive: true, capture: true });

  const build = (next) => {
    chart?.remove();
    chart = createChart(root, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: next.transparent || next.clearBackground ? "rgba(0,0,0,0)" : "#0b0f14" },
        textColor: "#9aa7b5", fontSize: compact ? 10 : 11, attributionLogo: true,
        panes: { separatorColor: "#2a3441", separatorHoverColor: "#3a4656", enableResize: true },
      },
      grid: { vertLines: { color: "#161d27" }, horzLines: { color: "#161d27" } },
      rightPriceScale: { borderColor: "#2a3441", minimumWidth: 70 },
      timeScale: { borderColor: "#2a3441", timeVisible: true, secondsVisible: Boolean(next.secondsVisible), shiftVisibleRangeOnNewBar: true,
        rightOffsetPixels: (next.rightStrip ?? 0) + RIGHT_GAP_PX },
      crosshair: { mode: CrosshairMode.Normal },
      handleScroll: true,
      handleScale: { axisPressedMouseMove: { time: true, price: true }, axisDoubleClickReset: { time: true, price: true }, mouseWheel: true, pinch: true },
    });
    chart.timeScale().subscribeSizeChange(() => {
      if (!followFit || !model?.refitOnNewBars) return;
      fewerBars = null;
      applyFit();
      // The new bar spacing applies on the chart's next frame: draw the overlay (cells) then.
      requestAnimationFrame?.(() => redrawOverlay());
    });
    series = new Map();
    main = next.style === "none" ? null : mainSeriesFor(chart, next.style);
    // #516 "Show on chart": the Auto scale also takes in the signal's target and stop
    // (model.autoscalePrices); without them it is the series' own scale, unchanged.
    main?.applyOptions({ autoscaleInfoProvider: (original) => {
      const info = original();
      if (!info?.priceRange) return info;
      const wanted = model?.autoscalePrices ?? [];
      const extra = (typeof wanted === "function" ? wanted(info.priceRange) : wanted).filter(Number.isFinite);
      if (!extra.length) return info;
      return { ...info, priceRange: { minValue: Math.min(info.priceRange.minValue, ...extra), maxValue: Math.max(info.priceRange.maxValue, ...extra) } };
    } });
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
      lastLogical = chart.timeScale().getVisibleLogicalRange() ?? lastLogical;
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
      host.zoom(["+", "="].includes(event.key) ? 1 / ZOOM_STEP : ZOOM_STEP);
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
  // #667 M7: pane headers are placed again a frame later, once the chart has
  // laid out its panes for the new size (placed earlier, they sat at the top,
  // over the legend's "N indicators" button).
  if (typeof ResizeObserver === "function") new ResizeObserver(() => { if (autoFit) applyFit(); redrawOverlay(); host.layoutPanes(); requestAnimationFrame?.(() => host.layoutPanes()); }).observe(stage);

  // #660 C9: price-pane axis tags show the value at the last candle on screen
  // (Lightweight Charts' last visible value). A tag whose value is outside the
  // visible price range is not pinned to the edge as if it were a level: it is
  // drawn as an edge marker with an arrow (▲ above, ▼ below).
  const drawEdgeTags = () => {
    if (!chart || !main || !model?.bars?.length) return;
    const paneHeight = chart.panes()[0]?.getHeight() ?? root.clientHeight;
    const a = main.coordinateToPrice(0);
    const b = main.coordinateToPrice(paneHeight);
    if (!Number.isFinite(a) || !Number.isFinite(b)) return;
    const high = Math.max(a, b);
    const low = Math.min(a, b);
    const lastTime = model.bars[host.lastVisibleIndex()]?.time;
    const tags = [];
    for (const item of model.overlays ?? []) {
      const api = series.get(item.key);
      if (!api) continue;
      // #516 chart views: an overlay drawn without its axis tag (Clean / Standard) shows no last value there.
      if (!item.axisTitle) { if (item.noAxisTag) api.applyOptions({ lastValueVisible: false, title: "" }); continue; }
      // #663 X1: a series without a value at that candle (it stops at the last
      // validated or research candle) tags its last value at or before it, as
      // the legend shows it. Exact-only series (Supertrend's sides, Ichimoku
      // Lagging) have no tag there, as the legend shows "—".
      const data = item.data ?? [];
      const exact = data.find((point) => point.time === lastTime);
      let value = exact && "value" in exact ? exact.value : null;
      if (value === null && !item.exactTag) {
        for (let index = data.length - 1; index >= 0; index -= 1) if (data[index].time <= lastTime && "value" in data[index]) { value = data[index].value; break; }
      }
      const outside = value !== null && (value > high || value < low);
      // A hidden tag hides its title too (no name without a value on the axis).
      const tagShown = value !== null && !outside;
      api.applyOptions({ lastValueVisible: tagShown, title: tagShown && !noNames() ? item.axisTitle : "" });
      if (outside) tags.push({ title: item.axisTitle, value, above: value > high, color: item.color });
    }
    if (host.priceLinesOf === main) {
      for (const line of host.priceLines ?? []) {
        const options = line.options();
        if (options.lineVisible === false) continue;
        // #516 chart views: a price line without its axis label (Clean / Standard): no tag, no edge tag.
        if (line.axisLabel === false) { line.applyOptions({ axisLabelVisible: false, title: "" }); continue; }
        const outside = options.price > high || options.price < low;
        const title = line.axisTitle ?? options.title;
        line.applyOptions({ axisLabelVisible: !outside, title: noNames() ? "" : title });
        if (outside) tags.push({ title, value: options.price, above: options.price > high, color: options.color });
      }
    }
    const format = (value) => main.priceFormatter?.().format(value) ?? String(value);
    let above = 0;
    let below = 0;
    for (const tag of tags) {
      const node = element(document, "span", "edge-tag", `${tag.above ? "▲" : "▼"} ${tag.title} ${format(tag.value)}`);
      node.style.color = tag.color;
      node.dataset.edge = tag.above ? "above" : "below";
      node.style.right = `${(parseFloat(root.style.right) || 0) + (chart.priceScale("right").width?.() ?? 70) + 4 + ladderStrip}px`;
      node.title = `${tag.title} ${format(tag.value)} is ${tag.above ? "above" : "below"} the visible price range`;
      if (tag.above) { node.style.top = `${2 + above * 16}px`; above += 1; } else { node.style.top = `${paneHeight - 18 - below * 16}px`; below += 1; }
      over.append(node);
    }
    target.dataset.edgeTags = String(tags.length);
    target.dataset.tagNames = ladderStrip ? "legend" : "axis";
  };

  const host = {
    stage, overlay, under, over, legend,
    get chart() { return chart; },
    get mainSeries() { return main; },
    // model: { structure, style, scaleMode, bars, volume, overlays, panes,
    // priceLines, height, transparent, secondsVisible, keepRange }
    render(next) {
      const previous = chart ? chart.timeScale().getVisibleLogicalRange() ?? lastLogical : null;
      const previousBars = model?.bars ?? [];
      const rebuilt = !chart || next.structure !== structure;
      if (!next.keepRange) focused = null; // another coin, venue or timeframe
      if (rebuilt) { build(next); appliedStrip = (next.rightStrip ?? 0) + RIGHT_GAP_PX; appliedClear = Boolean(next.transparent || next.clearBackground); }
      // #516 practice boxes: a see-through background (the layer under the
      // canvas paints the same colour) without a rebuild, so the zoom stays.
      const decimals = next.priceDecimals ?? null;
      const newDecimals = decimals !== (rebuilt ? null : appliedDecimals);
      appliedDecimals = decimals;
      if (newDecimals) main?.applyOptions({ priceFormat: priceFormat(decimals) });
      const clear = Boolean(next.transparent || next.clearBackground);
      if (!rebuilt && clear !== appliedClear) {
        appliedClear = clear;
        chart.applyOptions({ layout: { background: { type: ColorType.Solid, color: clear ? "rgba(0,0,0,0)" : "#0b0f14" } } });
      }
      // #516: a new right strip (the DOM ladder shown or hidden, the volume
      // profile) only moves the free space on the right; the chart is not
      // rebuilt and the user's visible candles stay exactly as they were.
      const strip = (next.rightStrip ?? 0) + RIGHT_GAP_PX;
      if (!rebuilt && strip !== appliedStrip) {
        appliedStrip = strip;
        chart.timeScale().applyOptions({ rightOffsetPixels: strip });
        if (previous) chart.timeScale().setVisibleLogicalRange(previous);
        if (focused) focused.placed = false;
      }
      model = next;
      stage.style.height = `${next.height}px`;
      if (main) {
        main.setData(next.bars);
        // #660 B1: autoscale is (re)applied only for a new chart or a new scale
        // mode, never on a data update, so a manual price scale stays put.
        const mode = SCALE_MODES[next.scaleMode] ?? PriceScaleMode.Normal;
        if (rebuilt || lastScaleMode !== next.scaleMode) main.priceScale().applyOptions({ mode, autoScale: true });
        lastScaleMode = next.scaleMode;
        if (host.priceLinesOf === main) for (const line of host.priceLines ?? []) main.removePriceLine(line);
        host.priceLinesOf = main;
        host.priceLines = (next.priceLines ?? []).map((line) => Object.assign(main.createPriceLine({
          price: line.price, color: line.color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: line.axisLabel !== false, title: noNames() || line.axisLabel === false ? "" : line.title,
        }), { axisTitle: line.title, axisLabel: line.axisLabel }));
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
          const options = { color: item.color, lineWidth: item.width ?? 2, priceLineVisible: false, lastValueVisible: item.pane > 0 || Boolean(item.axisTitle), crosshairMarkerVisible: item.pane > 0, title: item.axisTitle ?? "",
            // #660 C8: a fraction shown as a percentage (realized volatility), the axis tag included.
            ...(item.percent ? { priceFormat: { type: "custom", minMove: 0.0001, formatter: (value) => `${(value * 100).toFixed(1)}%` } } : {}),
            // #516 fit-to-price: a price-pane overlay is left out of the Auto scale when the
            // chart says so (model.overlaysInScale === false); otherwise unchanged.
            ...(item.pane === 0 ? { autoscaleInfoProvider: (original) => (model?.overlaysInScale === false ? null : original()) } : {}) };
          if (item.type === "histogram") api = chart.addSeries(HistogramSeries, { color: item.color, priceLineVisible: false, lastValueVisible: false, ...(item.volume ? { priceFormat: { type: "volume" } } : {}) }, item.pane);
          else api = chart.addSeries(LineSeries, { ...options, lineType: item.step ? LineType.WithSteps : LineType.Simple, lineStyle: LINE_STYLES[item.lineStyle] ?? (item.dashed ? LineStyle.Dashed : LineStyle.Solid) }, item.pane);
          for (const price of item.references ?? []) api.createPriceLine({ price, color: "#3a4656", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false });
          series.set(item.key, api);
        } else {
          api.applyOptions({ color: item.color, ...(item.type === "histogram" ? {} : { lineWidth: item.width ?? 2, ...(item.axisTitle ? { title: item.axisTitle } : {}) }) });
        }
        if (item.pane === 0 && !item.percent && item.type !== "histogram" && (newDecimals || (decimals !== null && api.options().priceFormat?.precision !== decimals))) api.applyOptions({ priceFormat: priceFormat(decimals) });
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
        else { pendingFit = true; autoFit = true; followFit = Boolean(next.refitOnNewBars); fewerBars = null; applyFit(); }
      } else if (next.refitOnNewBars && followFit && (previousBars.length !== next.bars.length || previousBars.at(-1)?.time !== next.bars.at(-1)?.time)) applyFit();
      if (focused && (rebuilt || !focused.placed)) applyFocus(); // the strip changed: the same candles, left of it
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
      target.priceText = (price) => main?.priceFormatter().format(price) ?? null; // as the axis writes it
      // #516 chart views (tests): where a candle index sits on the time axis.
      target.indexToX = (index) => host.helpers().xOfIndex(index);
      requestAnimationFrame?.(() => { if (pendingFit && root.clientWidth > 0) { pendingFit = false; applyFit(); } if (focused && !focused.placed) applyFocus(); redrawOverlay(); host.layoutPanes(); onLayout(); });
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
        try { drawEdgeTags(); } catch { /* a chart mid-rebuild: tags are drawn on the next redraw */ }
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
    // "Show on chart" (owner, 2026-12-19): a range the owner asked for, kept like a
    // zoom of their own (no pending or resize fit puts the whole history back). It runs to
    // the newest candle, which ends left of the right strip.
    focusRange(range) {
      if (!chart || !range) return;
      pendingFit = false;
      autoFit = false;
      followFit = false;
      focused = { range, placed: false };
      target.dataset.syncedFrom = String(range.from);
      applyFocus();
      requestAnimationFrame?.(() => { if (focused && !focused.placed) applyFocus(); });
    },
    // When the user last moved or zoomed the chart.
    get touchedAt() { return userInput; },
    setVisibleRange(range) {
      if (!chart || !range) return;
      syncing = true;
      followFit = false;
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
      time.setVisibleLogicalRange(zoomedRange(range, factor, model?.bars?.length ?? 0));
    },
    pan(bars) {
      touched();
      const time = chart.timeScale();
      const range = time.getVisibleLogicalRange();
      if (range) time.setVisibleLogicalRange({ from: range.from + bars, to: range.to + bars });
    },
    // #660 B3: Reset shows every candle, or a chart's readable default
    // (model.resetBars, e.g. the footprint's last ~12 candles), Auto scale on.
    reset() {
      if (!chart) return;
      touched();
      const fit = () => (model?.resetBars ? applyFit() : applyFit({ all: true }));
      fit();
      // #516: fit again once the layout has settled (as the first load does), so "All" starts at candle 1.
      requestAnimationFrame?.(() => { if (chart) fit(); });
      for (const pane of chart.panes()) for (const item of pane.getSeries()) item.priceScale().applyOptions({ autoScale: true });
    },
    // #660 B1: the real autoscale state (a price-axis drag turns it off) and the Auto button.
    // (During a rebuild the series is not attached to a pane yet: read as Auto.)
    autoScale: () => { try { return main ? Boolean(main.priceScale().options().autoScale) : true; } catch { return true; } },
    setAutoScale(on) { try { main?.priceScale().applyOptions({ autoScale: Boolean(on) }); } catch { /* rebuilt: autoscale is on */ } },
    // #660 B4: a gutter right of the price axis (the panels' depth strip), in px.
    setRightGutter(px) { root.style.right = px ? `${px}px` : ""; },
    // Polish #3: the inside ladder strip's width while it shows (0 when hidden).
    setLadderStrip(px) {
      const next = px > 0 ? px : 0;
      if (next === ladderStrip) return;
      ladderStrip = next;
      redrawOverlay();
    },
    get ladderStrip() { return ladderStrip; },
    // #660 C9: the last candle on screen (index into the bars), and whether the latest is visible.
    lastVisibleIndex() {
      const count = model?.bars?.length ?? 0;
      const range = chart?.timeScale().getVisibleLogicalRange();
      if (!count || !range) return count - 1;
      // Lightweight Charts counts a partly visible right-edge bar as visible (its tags show it).
      return Math.max(0, Math.min(count - 1, Math.ceil(range.to)));
    },
    visibleText() {
      const range = chart?.timeScale().getVisibleLogicalRange();
      const count = model?.bars?.length ?? 0;
      if (!range || !count) return `Showing 0 of ${count}`;
      const from = Math.max(1, Math.ceil(range.from) + 1);
      const to = Math.min(count, Math.ceil(range.to) + 1);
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
