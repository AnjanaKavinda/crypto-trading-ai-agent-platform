// #614 B1 Bookmap v2: one persistent canvas drawn on requestAnimationFrame.
// The resting book (250 ms columns from the full live book, typed arrays, 60
// minutes) is a heatmap kept in an ImageData buffer: while the scale is steady
// only new columns are painted and the rest is scrolled by copying pixels.
// The current book is projected right of "now". The last-trade line, volume,
// axes and the DOM side ladder are drawn on the same canvas; the trade bubbles
// and what lies over them are on a second one at the screen's pixel density.
// The window starts at the time since connect and grows to the preset; there
// is no history before connect ("History needs the recorder (OF5)"). Live
// view — not evidence: nothing is stored or sent.
import { bookLevels } from "./live-feed.mjs";
import { NOT_PULLED_TEXT, OUTSIDE_BOOK_TEXT, RECORDER_LABEL, UNVERIFIED_TEXT } from "./recorder-history.mjs";
import { autoGroupMultiple, GROUPINGS, groupStep, heatReference, ladderRows, nextHeatReference, shortSize } from "./bookmap-data.mjs";
import { autoPriceRange, axisLabel, MIN_WINDOW_MS, needsRefit, panTime, priceProjection, scaleSpanByDrag, wheelZoom, zoomTime } from "./bookmap-view.mjs";
import { ballSprites, BUBBLE_CELL_PX, BUBBLE_MIN_NOTIONALS, bubbleAt, bubbleDiameter, bubbleText, bubbleTopPx, cellStep, createBubbleCells, drawBalls, drawBubbleLabels, drawSizeKey, nextBubbleReference, SIZE_KEY_MIN_WIDTH } from "./bookmap-bubbles.mjs";

export const PRESETS = Object.freeze([
  Object.freeze({ id: "scalp", label: "Scalp", minutes: 2 }),
  Object.freeze({ id: "bookmap", label: "Bookmap", minutes: 15 }),
  Object.freeze({ id: "swing", label: "Swing", minutes: 60 }),
]);
export const RAMPS = Object.freeze({
  bookmap: [[8, 20, 60], [22, 78, 160], [56, 189, 248], [250, 204, 21], [249, 115, 22], [220, 38, 38]],
  heat: [[10, 10, 14], [120, 20, 20], [220, 60, 20], [250, 190, 40], [255, 250, 220]],
  mono: [[12, 16, 22], [235, 240, 245]],
});
const RAMP_NAMES = Object.freeze({ bookmap: "Bookmap (blue → red)", heat: "Heat (black → white)", mono: "Mono" });
const SETTINGS_KEY = "spot-research.bookmap.v2";
// Which sizing the saved "Bubble size" was set for; an older one starts at 1 once.
const BUBBLE_SIZING = 2;
const BG = [11, 15, 20];
const AXIS_W = 64;
const VOLUME_H = 54;
const TIME_H = 18;
export const DISPLAY_OPEN_WIDTH = 600;

// #663 K11: the clock chip from the smoothed offset (receive − exchange time,
// ms; network delay included). Over CLOCK_WARN_MS the PC clock is called out.
export const CLOCK_WARN_MS = 1000;
export function clockChip(offsetMs) {
  if (!Number.isFinite(offsetMs)) return null;
  const seconds = Math.abs(offsetMs / 1000).toFixed(1);
  // receive − exchange time mixes PC clock skew and network delay, so neither is named as the cause.
  if (Math.abs(offsetMs) <= CLOCK_WARN_MS) {
    return { state: "sync", text: `Clock in sync · offset ${seconds} s (incl. network delay)`, title: "Trades and the book are placed on this PC's receive time; Time & Sales shows the exchange's trade time." };
  }
  return { state: "offset", text: `Exchange time ${seconds} s ${offsetMs < 0 ? "ahead of" : "behind"} this PC (clock or network delay) · trades placed on receive time`,
    title: "Trades and the book are placed on this PC's receive time (one time base); Time & Sales shows the exchange's trade time. The offset is receive time minus exchange time: PC clock skew plus network delay." };
}

export function rampColor(ramp, level) {
  const stops = RAMPS[ramp] ?? RAMPS.bookmap;
  const t = Math.max(0, Math.min(1, level)) * (stops.length - 1);
  const low = Math.floor(t);
  const high = Math.min(stops.length - 1, low + 1);
  const mix = t - low;
  return stops[low].map((value, index) => Math.round(value + (stops[high][index] - value) * mix));
}

// 256-entry colour table (little-endian ABGR) with contrast and brightness.
export function rampTable(ramp, contrast = 1, brightness = 0) {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i += 1) {
    const level = Math.max(0, Math.min(1, (i / 255 - 0.5) * contrast + 0.5 + brightness));
    const [r, g, b] = rampColor(ramp, level);
    table[i] = ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0;
  }
  return table;
}

// #663 K12: the visible time window is the preset from the moment of
// connecting (not the time since connect, which grew every frame, forced a
// full repaint each frame and squeezed the heatmap to the left). The part
// before connect is blank and labelled.
export function bookmapWindow({ presetMs }) {
  return Math.max(MIN_WINDOW_MS, presetMs);
}
// #667 M3: the "before connect" label in a blank area x px wide: "across"
// (with "no history" under it when that fits too), "upright", or "none"
// (narrower than one text line).
export const BEFORE_CONNECT_TEXT = "before connect";
// #705 (review): the recorded book layer's cache key: the window step, the
// connect time, the full price projection (mode, top, bottom) and the pane,
// so any projection change (log, linear or %; pan, zoom or scale) redraws it.
export function recordedLayerKey({ left, connectedAt, projection, heatH, width, ref, tableKey, count }) {
  return [Math.floor(left / 5000), connectedAt, projection.effective, projection.top, projection.bottom, heatH, width, ref, tableKey, count].join("|");
}
export function beforeConnectLabel(context, x, heatH) {
  context.fillStyle = "#9aa7b5";
  context.font = "14px system-ui, sans-serif";
  context.textAlign = "center";
  if (x >= context.measureText(BEFORE_CONNECT_TEXT).width + 12) {
    context.fillText(BEFORE_CONNECT_TEXT, x / 2, heatH / 2);
    context.font = "12px system-ui, sans-serif";
    if (x >= context.measureText("no history (needs the recorder)").width + 12) {
      context.fillStyle = "#64748b";
      context.fillText("no history (needs the recorder)", x / 2, heatH / 2 + 20);
    }
    return "across";
  }
  context.font = "12px system-ui, sans-serif";
  if (x < 16 || heatH < context.measureText(BEFORE_CONNECT_TEXT).width + 8) return "none";
  context.save();
  context.translate(x / 2 + 4, heatH / 2);
  context.rotate(-Math.PI / 2);
  context.fillText(BEFORE_CONNECT_TEXT, 0, 0);
  context.restore();
  return "upright";
}

function loadSettings(storage) {
  try {
    const saved = JSON.parse(storage?.getItem(SETTINGS_KEY)) ?? {};
    return {
      preset: PRESETS.some((item) => item.id === saved.preset) ? saved.preset : "bookmap",
      // #667 M1: Auto by default; a manual 1× / 5× / 10× choice is kept (1× was
      // the saved default before Auto existed, so it is kept only when chosen).
      grouping: GROUPINGS.includes(saved.grouping) && (saved.grouping !== 1 || saved.groupingManual) ? saved.grouping : "auto",
      groupingManual: GROUPINGS.includes(saved.grouping) && (saved.grouping !== 1 || saved.groupingManual),
      contrast: Number.isFinite(saved.contrast) ? Math.max(0.5, Math.min(3, saved.contrast)) : 1.2,
      brightness: Number.isFinite(saved.brightness) ? Math.max(-0.5, Math.min(0.5, saved.brightness)) : 0,
      ramp: Object.hasOwn(RAMPS, saved.ramp) ? saved.ramp : "bookmap",
      tape: saved.tape !== false,
      ladder: saved.ladder !== false,
      bubbleMin: BUBBLE_MIN_NOTIONALS.includes(saved.bubbleMin) ? saved.bubbleMin : 0,
      bubbleSizing: BUBBLE_SIZING,
      bubbleScale: saved.bubbleSizing === BUBBLE_SIZING && Number.isFinite(saved.bubbleScale) ? Math.max(0.5, Math.min(2, saved.bubbleScale)) : 1,
    };
  } catch {
    return { preset: "bookmap", grouping: "auto", groupingManual: false, contrast: 1.2, brightness: 0, ramp: "bookmap", tape: true, ladder: true, bubbleMin: 0, bubbleSizing: BUBBLE_SIZING, bubbleScale: 1 };
  }
}

export function createBookmapView({ document, getState, height = 460, storage = globalThis.localStorage, now = () => Date.now(),
  requestFrame = globalThis.requestAnimationFrame?.bind(globalThis), onRange = () => {}, onCrosshair = () => {}, extras = {} }) {
  const settings = loadSettings(storage);
  const save = () => { try { storage?.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch { /* convenience only */ } };
  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const button = (text, label, onClick, control) => {
    const el = node("button", "bm-button", text);
    el.type = "button";
    el.setAttribute("aria-label", label);
    el.title = label;
    if (control) el.dataset.control = control;
    el.addEventListener("click", onClick);
    return el;
  };

  const root = node("div", "bookmap-v2");
  const toolbar = node("div", "bm-toolbar");
  toolbar.setAttribute("role", "toolbar");
  toolbar.setAttribute("aria-label", "Bookmap view controls (display only)");
  const body = node("div", "bm-body");
  const stage = node("div", "bm-stage");
  const canvas = node("canvas", "bm-canvas");
  canvas.tabIndex = 0;
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "Bookmap-style live view: resting book heatmap with the current book projected right of now, last-trade line, trade bubbles and volume. Live view — not evidence. Wheel zooms time, Shift or Ctrl plus wheel zooms price, drag pans, drag the price axis to scale price, double-click resets. Left and right arrows pan time, up and down move price, plus and minus zoom time, L follows live, C centers price.");
  // The bubble layer lies over the heatmap and lets the pointer through.
  const overlay = node("canvas", "bm-bubbles");
  overlay.setAttribute("aria-hidden", "true");
  stage.append(canvas, overlay);
  body.append(stage);
  const note = node("p", "bm-note card-note");
  note.append(node("strong", undefined, "Live view — not evidence"), " · drawn from the public stream since connect; no history before connect. History needs the recorder (OF5).");
  const summary = node("p", "bm-summary sr-only");
  // #663 K11: one clock chip: in sync, or how far the PC clock is from the exchange's.
  const clock = node("span", "bm-clock");
  clock.setAttribute("role", "status");
  clock.hidden = true;
  summary.setAttribute("aria-live", "polite");
  // #614 B4: symbol tabs (approved research symbols only); a tab switches the
  // desk's symbol, so the one live connection follows it.
  const tabs = node("div", "bm-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "Bookmap symbol (approved research symbols)");
  let tabsKey = "";
  function renderTabs() {
    const list = extras.tabs?.symbols?.() ?? [];
    const current = extras.tabs?.current?.() ?? null;
    const key = `${list.map((item) => item.instrumentId).join(",")}|${current}`;
    tabs.hidden = list.length < 2;
    if (key === tabsKey) return;
    tabsKey = key;
    tabs.replaceChildren(...list.map((item) => {
      const tab = node("button", "bm-tab", item.label);
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.dataset.control = `bookmap-tab-${item.instrumentId}`;
      tab.setAttribute("aria-selected", String(item.instrumentId === current));
      tab.tabIndex = item.instrumentId === current ? 0 : -1;
      tab.addEventListener("click", () => extras.tabs.select(item.instrumentId));
      tab.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        const index = list.findIndex((entry) => entry.instrumentId === item.instrumentId);
        const next = list[(index + (event.key === "ArrowRight" ? 1 : -1) + list.length) % list.length];
        extras.tabs.select(next.instrumentId);
      });
      return tab;
    }));
  }
  root.append(tabs, toolbar, body, note, summary);
  renderTabs();

  // View state (time follows "now" until the user pans; price is automatic
  // until the user moves or scales it). windowMs null = the preset window.
  const view = { follow: true, rightTime: null, auto: true, center: null, span: null, windowMs: null, scale: "linear", pointer: null, syncedTime: null, geometry: null };
  const presetMs = () => PRESETS.find((item) => item.id === settings.preset).minutes * 60_000;

  // Rendering state.
  let context = null;
  let image = null;
  let pixels = null;
  let last = null;
  let running = false;
  let ref = 0;
  let heatTarget = null;
  let heatSampledAt = -Infinity;
  let heatScratch = new Float32Array(0);
  let over = null;
  let sprites = null;
  const cells = createBubbleCells();
  let cellMs = null;
  let cellPrice = null;
  let bubbleReference = null;
  let keyCorner = 0;
  let tableKey = "";
  let table = null;
  let groupSizes = new Float32Array(0);
  let yToGroup = new Int32Array(0);
  let frameMs = 0;
  let frames = 0;
  let lastSummary = 0;
  let dirty = true;
  const invalidate = () => { last = null; dirty = true; };

  // Controls.
  const presetButtons = PRESETS.map((item) => button(`${item.label} ${item.minutes}m`, `${item.label} window: ${item.minutes} minutes`, () => {
    settings.preset = item.id;
    save();
    view.follow = true;
    view.windowMs = null;
    syncControls();
    invalidate();
  }, `bookmap-preset-${item.id}`));
  const live = button("Live ▸", "Follow the latest time (live)", () => { view.follow = true; view.rightTime = null; syncControls(); invalidate(); }, "bookmap-live");
  const centre = button("Center", "Center the price on the last trade", () => { view.auto = false; view.center = view.geometry?.lastPrice ?? null; syncControls(); invalidate(); }, "bookmap-center");
  // #644 K1: zoom / pan / scale controls like the Footprint chart's.
  const act = (fn) => () => { fn(); syncControls(); invalidate(); };
  const currentWindow = () => view.windowMs ?? view.geometry?.windowMs ?? presetMs();
  const zoomBy = (factor) => { view.windowMs = zoomTime(currentWindow(), factor); };
  const panBy = (fraction) => Object.assign(view, panTime({ rightTime: view.follow ? null : view.rightTime, now: now(), windowMs: currentWindow(), fraction }));
  const reset = () => Object.assign(view, { follow: true, rightTime: null, windowMs: null, auto: true, center: null, span: null, scale: "linear" });
  const setScale = (mode) => { view.scale = view.scale === mode ? "linear" : mode; };
  const zoomIn = button("+", "Zoom in: a shorter time window (also mouse wheel or + key)", act(() => zoomBy(0.8)), "bookmap-zoom-in");
  const zoomOut = button("−", "Zoom out: a longer time window (also mouse wheel or - key)", act(() => zoomBy(1.25)), "bookmap-zoom-out");
  const panLeft = button("◀", "Show earlier time (also drag the plot or ←)", act(() => panBy(-0.2)), "bookmap-pan-left");
  const panRight = button("▶", "Show later time (also drag the plot or →)", act(() => panBy(0.2)), "bookmap-pan-right");
  const resetButton = button("Reset", "Live time, preset window and Auto price scale (also double-click the plot)", act(reset), "bookmap-reset");
  const autoButton = button("Auto", "Auto price scale: fit the visible trades, last price and book", act(() => { view.auto = !view.auto; if (view.auto) view.span = null; }), "bookmap-auto");
  const logButton = button("Log", "Logarithmic price scale", act(() => setScale("log")), "bookmap-scale-log");
  const percentButton = button("%", "Percent change from the first visible trade", act(() => setScale("percent")), "bookmap-scale-percent");
  const viewGroup = node("span", "bm-group");
  viewGroup.setAttribute("role", "group");
  viewGroup.setAttribute("aria-label", "Zoom, pan and price scale");
  viewGroup.append(zoomIn, zoomOut, panLeft, panRight, resetButton, autoButton, logButton, percentButton);
  const groupButtons = ["auto", ...GROUPINGS].map((multiple) => button(multiple === "auto" ? "Auto" : `${multiple}×`,
    multiple === "auto" ? "Price grouping Auto: rows of about 2–4 px at the current price range" : `Price grouping ${multiple}× the base step`, () => {
      settings.grouping = multiple;
      settings.groupingManual = multiple !== "auto";
      view.span = null;
      save();
      syncControls();
      invalidate();
    }, `bookmap-group-${multiple}`));
  const slider = (label, key, min, max, step, control, unit = null) => {
    const wrap = node("label", "bm-slider");
    wrap.append(node("span", undefined, label));
    const input = node("input");
    input.type = "range";
    Object.assign(input, { min: String(min), max: String(max), step: String(step), value: String(settings[key]) });
    input.dataset.control = control;
    input.setAttribute("aria-label", label);
    const shown = unit === null ? null : node("output", undefined, `${settings[key]}${unit}`);
    input.addEventListener("input", () => { settings[key] = Number(input.value); if (shown) shown.textContent = `${settings[key]}${unit}`; save(); invalidate(); });
    wrap.append(input);
    if (shown) wrap.append(shown);
    return wrap;
  };
  const rampSelect = node("select", "bm-ramp");
  rampSelect.dataset.control = "bookmap-ramp";
  rampSelect.setAttribute("aria-label", "Colour ramp");
  for (const [id, name] of Object.entries(RAMP_NAMES)) {
    const option = node("option", undefined, name);
    option.value = id;
    rampSelect.append(option);
  }
  rampSelect.value = settings.ramp;
  rampSelect.addEventListener("change", () => { settings.ramp = rampSelect.value; save(); invalidate(); });
  // Bubble "min size" filter (smaller bubbles are not drawn) and size scale.
  const bubbleMinSelect = node("select", "bm-bubble-min");
  bubbleMinSelect.dataset.control = "bookmap-bubble-min";
  bubbleMinSelect.setAttribute("aria-label", "Bubble min size: smaller bubbles are hidden");
  bubbleMinSelect.title = "Bubble min size (value in USDT): smaller bubbles are hidden, not added to another one";
  for (const value of BUBBLE_MIN_NOTIONALS) {
    const option = node("option", undefined, value ? `Min ${shortSize(value)} USDT` : "Min size: all");
    option.value = String(value);
    bubbleMinSelect.append(option);
  }
  bubbleMinSelect.value = String(settings.bubbleMin);
  bubbleMinSelect.addEventListener("change", () => { settings.bubbleMin = Number(bubbleMinSelect.value); bubbleReference = null; save(); invalidate(); });
  const groupLabel = node("span", "bm-group-label");
  const presetGroup = node("span", "bm-group");
  presetGroup.append(...presetButtons);
  const priceGroup = node("span", "bm-group");
  priceGroup.append(node("span", "bm-caption", "Group"), ...groupButtons, groupLabel);
  // #660 C2: the secondary display controls sit behind one "Display" toggle,
  // closed while the panel is narrower than DISPLAY_OPEN_WIDTH (the owner's
  // own open / close choice wins until the next layout).
  const display = node("details", "bm-display");
  const displaySummary = node("summary", "bm-button", "Display");
  displaySummary.dataset.control = "bookmap-display";
  displaySummary.title = "Contrast, brightness, colour ramp, bubble size and min size";
  const displayBody = node("div", "bm-display-body");
  displayBody.append(slider("Contrast", "contrast", 0.5, 3, 0.1, "bookmap-contrast"), slider("Brightness", "brightness", -0.5, 0.5, 0.05, "bookmap-brightness"), rampSelect,
    bubbleMinSelect, slider("Bubble size", "bubbleScale", 0.5, 2, 0.1, "bookmap-bubble-scale", "×"));
  display.append(displaySummary, displayBody);
  let displayChosen = false;
  displaySummary.addEventListener("click", () => { displayChosen = true; });
  const fitDisplay = () => {
    if (displayChosen) return;
    const wide = (root.clientWidth || stage.clientWidth || 0) >= DISPLAY_OPEN_WIDTH;
    if (display.open !== wide) display.open = wide;
    root.dataset.display = display.open ? "open" : "closed";
  };
  if (typeof ResizeObserver === "function") new ResizeObserver(fitDisplay).observe(root);
  toolbar.append(clock, presetGroup, viewGroup, live, centre, priceGroup, display);
  for (const extra of Object.values(extras)) if (extra?.control) toolbar.append(extra.control);
  if (extras.tape?.root) body.append(extras.tape.root);
  // #614 B3: the DOM ladder follows the tool-rail toggle; its power box sits over the plot.
  const ladderOn = () => extras.ladder?.on?.() ?? settings.ladder;
  // #631 R0.1: the power strip sits in the toolbar row, never over the heatmap.
  if (extras.ladder?.power) { extras.ladder.power.root.classList.add("bm-power"); toolbar.append(extras.ladder.power.root); }
  let lastPower = 0;
  let ladderCache = null;

  function syncControls() {
    dirty = true;
    for (const [index, item] of PRESETS.entries()) presetButtons[index].setAttribute("aria-pressed", String(item.id === settings.preset));
    for (const [index, multiple] of ["auto", ...GROUPINGS].entries()) groupButtons[index].setAttribute("aria-pressed", String(multiple === settings.grouping));
    live.setAttribute("aria-pressed", String(view.follow));
    autoButton.setAttribute("aria-pressed", String(view.auto));
    logButton.setAttribute("aria-pressed", String(view.scale === "log"));
    percentButton.setAttribute("aria-pressed", String(view.scale === "percent"));
    root.dataset.follow = String(view.follow);
    root.dataset.auto = String(view.auto);
    root.dataset.scale = view.scale;
    root.dataset.preset = settings.preset;
    root.dataset.grouping = String(settings.grouping);
  }
  syncControls();

  const resize = () => {
    const width = Math.max(320, Math.round(stage.clientWidth || 640));
    const tall = Math.max(180, Math.round(typeof height === "function" ? height() : height));
    if (canvas.width !== width || canvas.height !== tall || !context) {
      canvas.width = width;
      canvas.height = tall;
      canvas.style.height = `${tall}px`;
      context = canvas.getContext?.("2d") ?? null;
      image = null;
      invalidate();
    }
    // The same box as the heatmap, at the screen's real pixels.
    const density = Math.min(3, globalThis.devicePixelRatio || 1);
    const overWidth = Math.round((canvas.clientWidth || width) * density);
    const overHeight = Math.round((canvas.clientHeight || tall) * density);
    if (overlay.width !== overWidth || overlay.height !== overHeight || !over) {
      overlay.width = overWidth;
      overlay.height = overHeight;
      overlay.style.height = `${tall}px`;
      over = overlay.getContext?.("2d") ?? null;
    }
    if (over) {
      over.setTransform(overWidth / width, 0, 0, overHeight / tall, 0, 0);
      over.clearRect(0, 0, width, tall);
    }
  };

  const layout = () => {
    const width = canvas.width;
    const heightPx = canvas.height;
    const ladderW = ladderOn() ? Math.min(110, Math.round(width * 0.12)) : 0;
    const plotRight = width - AXIS_W - ladderW;
    const heatH = heightPx - VOLUME_H - TIME_H;
    const nowX = Math.round(plotRight * 0.84);
    return { width, height: heightPx, ladderW, plotRight, heatH, nowX };
  };

  // One heat column (pixel x) from a book column (or blank).
  const paintColumn = (x, column, g, width) => {
    if (column < 0) {
      for (let y = 0; y < g.heatH; y += 1) pixels[y * width + x] = g.bg;
      return;
    }
    const sizes = g.columns.groups(column, g.groupLow, g.groupCount, g.step, groupSizes);
    // Square-root scale against the newest column's largest group: walls stand out, thin levels stay dark.
    const scale = 1 / (ref || 1);
    for (let y = 0; y < g.heatH; y += 1) {
      const size = sizes[yToGroup[y]] ?? 0;
      pixels[y * width + x] = size > 0 ? table[Math.min(255, Math.floor(Math.sqrt(size * scale) * 255))] : g.bg;
    }
  };
  const copyColumn = (x, width, heatH) => {
    for (let y = 0; y < heatH; y += 1) pixels[y * width + x] = pixels[y * width + x - 1];
  };

  // #705: recorded book snapshots in [left, connectedAt), painted on an
  // offscreen canvas (rebuilt when the window moves a 5 s step, the scale or
  // the data change) and copied in; returns whether any snapshot was drawn.
  let recordedLayer = null;
  const drawRecordedBook = ({ x, left, connectedAt, timeToX, projection, heatH, market, symbol }) => {
    const { priceToY } = projection;
    const view = extras.recordedBook?.({ market, symbol, from: Math.floor(left / 5000) * 5000, to: connectedAt });
    root.dataset.recordedBook = view?.status ?? "none";
    if (!view || view.status !== "ready") return false;
    const states = new Set(view.pages.map((page) => page.state));
    const ok = view.snapshots.filter((item) => item.status === "OK");
    root.dataset.recordedSnapshots = String(ok.length);
    root.dataset.recordedGaps = String(view.snapshots.length - ok.length);
    root.dataset.recordedPages = view.pages.map((page) => page.state).join(",");
    const width = Math.max(1, Math.ceil(x));
    const key = recordedLayerKey({ left, connectedAt, projection, heatH, width, ref, tableKey, count: view.snapshots.length });
    if (!recordedLayer || recordedLayer.key !== key) {
      const canvasEl = recordedLayer?.canvas ?? document.createElement("canvas");
      canvasEl.width = width;
      canvasEl.height = Math.max(1, Math.round(heatH));
      const layer = canvasEl.getContext?.("2d");
      if (layer && table) {
        layer.clearRect(0, 0, canvasEl.width, canvasEl.height);
        const scale = 1 / (ref || 1);
        const every = 5000;
        for (const snap of ok) {
          const x0 = timeToX(snap.t);
          const x1 = Math.min(x, timeToX(snap.t + every));
          if (x1 <= 0 || x0 >= x) continue;
          for (const [price, size] of snap.rows) {
            if (!(size > 0)) continue;
            const yTop = priceToY(price + view.row);
            const yBottom = priceToY(price);
            const v = table[Math.min(255, Math.floor(Math.sqrt(size * scale) * 255))];
            layer.fillStyle = `rgb(${v & 255},${(v >>> 8) & 255},${(v >>> 16) & 255})`;
            layer.fillRect(Math.max(0, x0), Math.min(yTop, yBottom), Math.max(1, x1 - Math.max(0, x0)), Math.max(1, Math.abs(yBottom - yTop)));
          }
        }
      }
      recordedLayer = { key, canvas: canvasEl };
      root.dataset.recordedProjection = `${projection.effective}|${projection.top}|${projection.bottom}`;
    }
    if (ok.length) context.drawImage?.(recordedLayer.canvas, 0, 0);
    // Labels: what this is, rows outside the recorded range, and the not-pulled / unverified pages.
    context.font = "11px system-ui, sans-serif";
    context.textAlign = "left";
    const lines = [];
    if (ok.length) lines.push([RECORDER_LABEL, "#c4b5fd"]);
    if (states.has("not-pulled")) lines.push([`Recorded book: ${NOT_PULLED_TEXT}`, "#94a3b8"]);
    if (states.has("unverified")) lines.push([`Recorded book: ${UNVERIFIED_TEXT}`, "#fca5a5"]);
    if (states.has("error")) lines.push(["Recorded book: unreadable; nothing is drawn", "#fca5a5"]);
    if (view.snapshots.length > ok.length) lines.push([`${view.snapshots.length - ok.length} GAP snapshot(s) left blank`, "#94a3b8"]);
    const latest = ok.at(-1);
    if (latest) {
      const topY = priceToY(latest.hi + view.row);
      const bottomY = priceToY(latest.lo);
      if (Math.min(topY, bottomY) > 44) { context.fillStyle = "#64748b"; context.fillText(OUTSIDE_BOOK_TEXT, 6, Math.min(topY, bottomY) - 6); }
      if (heatH - Math.max(topY, bottomY) > 18) { context.fillStyle = "#64748b"; context.fillText(OUTSIDE_BOOK_TEXT, 6, Math.max(topY, bottomY) + 14); }
      root.dataset.recordedRange = `${latest.lo}-${latest.hi}`;
    }
    lines.forEach(([text, color], row) => {
      context.fillStyle = "rgba(11,15,20,0.85)";
      context.fillRect(4, 4 + row * 15, Math.min(x - 8, context.measureText(text).width + 8), 14);
      context.fillStyle = color;
      context.fillText(text, 8, 15 + row * 15);
    });
    return ok.length > 0 || lines.length > 0;
  };
  const drawEmpty = (width, heightPx, text) => {
    context.fillStyle = "#0b0f14";
    context.fillRect(0, 0, width, heightPx);
    context.fillStyle = "#9aa7b5";
    context.font = "13px system-ui, sans-serif";
    context.textAlign = "left";
    context.fillText(text, 16, 28);
    root.dataset.columns = "0";
  };

  const draw = () => {
    resize();
    if (!context || !over) return;
    const state = getState();
    const columns = state?.columns;
    const tape = state?.tape;
    const L = layout();
    const width = L.width;
    if (!columns?.count || !columns.step) {
      // Bundle 13: no stale BOOK / AGGR bars: "—", and "Needs book" while the live view is off.
      const emptyPower = extras.ladder?.power;
      if (emptyPower) { emptyPower.root.hidden = !ladderOn(); emptyPower.setNeedsBook?.(!state); if (state) emptyPower.clear?.(); }
      drawEmpty(width, L.height, state ? "Waiting for the live order book since connect…" : "Turn on the live view: the Bookmap is drawn from the public stream since connect.");
      return;
    }
    const nowMs = now();
    const windowMs = view.windowMs ?? bookmapWindow({ presetMs: presetMs() });
    const right = view.follow ? nowMs : view.rightTime ?? nowMs;
    const chip = clockChip(state.clockOffsetMs);
    clock.hidden = !chip;
    if (chip && clock.textContent !== chip.text) { clock.textContent = chip.text; clock.dataset.state = chip.state; clock.title = chip.title; }
    const pxPerMs = L.nowX / windowMs;
    // #667 M1: the Auto price range is fitted on the base step (as 1× was);
    // Auto grouping then follows the range on screen.
    const fitStep = settings.grouping === "auto" ? columns.step : groupStep(columns.step, settings.grouping);
    const latest = columns.latest();
    const lastPrice = tape?.count ? tape.prices[tape.at(tape.count - 1)] : (columns.bidTop[latest] + columns.askTop[latest]) / 2;
    // #644 K3 Auto: fit the visible trades, last price and best bid / ask
    // (with a margin and hysteresis) until the user moves or scales price.
    if (view.auto) {
      const prices = [columns.bidTop[latest], columns.askTop[latest]];
      if (tape?.count) {
        for (let i = tape.from(right - windowMs); i < tape.count; i += 1) {
          const index = tape.at(i);
          if (tape.times[index] > right) break;
          prices.push(tape.prices[index]);
        }
      }
      const fitted = autoPriceRange({ prices, last: lastPrice, step: fitStep });
      const current = view.span === null || view.center === null ? null : { low: view.center - view.span / 2, high: view.center + view.span / 2 };
      if (needsRefit(current, fitted)) { view.center = fitted.center; view.span = fitted.span; }
    }
    view.span ??= fitStep * 90;
    view.center ??= lastPrice;
    const step = settings.grouping === "auto" ? Number((columns.step * autoGroupMultiple(columns.step, view.span, L.heatH)).toPrecision(12)) : fitStep;
    const projection = priceProjection({ center: view.center, span: view.span, height: L.heatH, mode: view.scale });
    const { top, priceToY, yToPrice } = projection;
    const perPx = view.span / L.heatH;
    const groupLow = Math.floor(projection.bottom / step) * step - step;
    const groupCount = Math.ceil(view.span / step) + 3;
    // % axis base: the first visible trade (else the last price).
    const firstVisible = tape?.count ? tape.from(right - windowMs) : -1;
    const base = firstVisible >= 0 && firstVisible < tape.count ? tape.prices[tape.at(firstVisible)] : lastPrice;
    if (groupSizes.length !== groupCount) groupSizes = new Float32Array(groupCount);
    const key = `${width}|${L.height}|${L.ladderW}|${step}|${groupLow}|${view.span}|${view.center}|${projection.effective}|${settings.ramp}|${settings.contrast}|${settings.brightness}|${windowMs}|${view.follow}`;
    if (`${settings.ramp}|${settings.contrast}|${settings.brightness}` !== tableKey) {
      tableKey = `${settings.ramp}|${settings.contrast}|${settings.brightness}`;
      table = rampTable(settings.ramp, settings.contrast, settings.brightness);
    }
    if (!image || image.width !== L.plotRight || image.height !== L.heatH) {
      image = context.createImageData(L.plotRight, L.heatH);
      pixels = new Uint32Array(image.data.buffer);
      last = null;
    }
    if (yToGroup.length !== L.heatH || !last || last.key !== key) {
      yToGroup = new Int32Array(L.heatH);
      for (let y = 0; y < L.heatH; y += 1) yToGroup[y] = Math.floor((yToPrice(y) - groupLow) / step);
    }
    const g = { columns, heatH: L.heatH, step, groupLow, groupCount, bg: ((255 << 24) | (BG[2] << 16) | (BG[1] << 8) | BG[0]) >>> 0 };
    const columnAt = (x) => {
      const time = right - (L.nowX - x) / pxPerMs;
      return time < (state.connectedAt ?? -Infinity) ? -1 : columns.find(time);
    };
    // #667 M1 intensity reference: about the 95th percentile of the non-zero
    // visible cells (24 columns across the window plus the newest), sampled
    // twice a second and smoothed; a change of more than ~25% repaints.
    if (nowMs - heatSampledAt >= 500 || heatTarget === null) {
      heatSampledAt = nowMs;
      if (heatScratch.length !== groupCount) heatScratch = new Float32Array(groupCount);
      const values = [];
      const seen = new Set();
      for (let k = 0; k <= 24; k += 1) {
        const column = k === 24 ? latest : columnAt(Math.floor(((k + 0.5) * L.nowX) / 24));
        if (column < 0 || seen.has(column)) continue;
        seen.add(column);
        for (const value of columns.groups(column, groupLow, groupCount, step, heatScratch)) if (value > 0) values.push(value);
      }
      heatTarget = nextHeatReference(heatTarget, heatReference(values));
    }
    if (heatTarget > 0 && (!ref || heatTarget > ref * 1.25 || heatTarget < ref * 0.8)) { ref = heatTarget; last = null; }
    root.dataset.heatReference = String(Number(ref.toPrecision(4)));
    root.dataset.rowPx = (L.heatH / (view.span / step)).toFixed(2);
    // History (left of now): scroll and paint only new columns while the scale is steady.
    const steady = last && last.key === key && last.right <= right;
    let shift = steady ? Math.floor((right - last.right) * pxPerMs) : 0;
    if (steady && shift < L.nowX) {
      if (shift > 0) {
        for (let y = 0; y < L.heatH; y += 1) pixels.copyWithin(y * L.plotRight, y * L.plotRight + shift, y * L.plotRight + L.nowX);
        let previous = -2;
        for (let x = L.nowX - shift; x < L.nowX; x += 1) {
          const column = columnAt(x);
          if (column !== previous) { paintColumn(x, column, g, L.plotRight); previous = column; } else copyColumn(x, L.plotRight, L.heatH);
        }
        last.right += shift / pxPerMs;
      }
      // The newest column keeps changing within its 250 ms slot.
      paintColumn(L.nowX - 1, columnAt(L.nowX - 1), g, L.plotRight);
    } else {
      let previous = -2;
      for (let x = 0; x < L.nowX; x += 1) {
        const column = columnAt(x);
        if (column !== previous || x === 0) { paintColumn(x, column, g, L.plotRight); previous = column; } else copyColumn(x, L.plotRight, L.heatH);
      }
      last = { key, right };
      shift = -1;
    }
    // The current book projected right of now (the live book, not history).
    paintColumn(L.nowX, latest, g, L.plotRight);
    for (let y = 0; y < L.heatH; y += 1) pixels.fill(pixels[y * L.plotRight + L.nowX], y * L.plotRight + L.nowX + 1, (y + 1) * L.plotRight);
    context.putImageData(image, 0, 0);
    context.fillStyle = "rgba(11,15,20,0.28)";
    context.fillRect(L.nowX, 0, L.plotRight - L.nowX, L.heatH);

    const left = right - windowMs;
    const timeToX = (time) => L.nowX - (right - time) * pxPerMs;
    context.save();
    context.beginPath();
    context.rect(0, 0, L.plotRight, L.heatH);
    context.clip();
    // #663 K12: before connect nothing exists: blank, hatched and labelled.
    let recordedShown = false;
    const taken = []; // labels the size key must not cover
    root.dataset.beforeConnect = "0";
    root.dataset.beforeConnectLabel = "none";
    if (state.connectedAt && state.connectedAt > left) {
      const x = Math.min(L.nowX, timeToX(state.connectedAt));
      root.dataset.beforeConnect = String(Math.round(x));
      context.fillStyle = "#0b0f14";
      context.fillRect(0, 0, x, L.heatH);
      context.strokeStyle = "rgba(148,163,184,0.12)";
      context.lineWidth = 1;
      context.beginPath();
      for (let k = -L.heatH; k < x; k += 12) { context.moveTo(k, L.heatH); context.lineTo(k + L.heatH, 0); }
      context.save();
      context.beginPath();
      context.rect(0, 0, x, L.heatH);
      context.clip();
      context.stroke();
      context.restore();
      // #705: recorded (OF5) book history before connect (5 s snapshots, rows
      // exactly as served, same colour scale as the live heat); GAP snapshots
      // and rows outside the recorded range stay blank and labelled.
      recordedShown = drawRecordedBook({ x, left, connectedAt: state.connectedAt, timeToX, projection, heatH: L.heatH, market: state.market, symbol: state.symbol });
      context.strokeStyle = "#5eead4";
      context.setLineDash([3, 3]);
      context.beginPath();
      context.moveTo(x, 0);
      context.lineTo(x, L.heatH);
      context.stroke();
      context.setLineDash([]);
      context.font = "12px system-ui, sans-serif";
      const connected = `connected ${new Date(state.connectedAt).toISOString().slice(11, 19)}`;
      // Clear of the "book now →" label (same top row): one row lower when they would meet.
      const chipWidth = context.measureText(connected).width + 10;
      context.font = "11px system-ui, sans-serif";
      const bookWidth = context.measureText("book now →").width;
      context.font = "12px system-ui, sans-serif";
      const bookFits = L.nowX + 5 + bookWidth <= L.plotRight - 2;
      const bookLeft = bookFits ? L.nowX + 5 : L.nowX - 5 - bookWidth;
      const chipTop = x + 2 + chipWidth + 4 > bookLeft && x + 2 < bookLeft + bookWidth + 4 ? 22 : 3;
      root.dataset.connectedChipTop = String(chipTop);
      context.fillStyle = "rgba(11,15,20,0.85)";
      context.fillRect(x + 2, chipTop, chipWidth, 16);
      taken.push({ x: x + 2, y: chipTop, w: chipWidth, h: 16 });
      if (recordedShown) taken.push({ x: 0, y: 0, w: x, h: 80 });
      context.fillStyle = "#5eead4";
      context.textAlign = "left";
      context.fillText(connected, x + 7, chipTop + 12);
      // #667 M3: labelled whenever the blank area is there (it was only drawn
      // wider than 150 px, so in Scalp 2m or a narrow panel it vanished):
      // across when the words fit, else upright along the blank strip.
      root.dataset.beforeConnectLabel = recordedShown ? "recorded" : beforeConnectLabel(context, x, L.heatH);
    }
    // Last-trade line from the tape.
    const balls = [];
    if (tape?.count) {
      context.strokeStyle = "#f8fafc";
      context.lineWidth = 1.5;
      context.beginPath();
      let lastY = null;
      for (let i = tape.from(left); i < tape.count; i += 1) {
        const index = tape.at(i);
        const time = tape.times[index];
        if (time > right) break;
        const x = timeToX(time);
        const y = priceToY(tape.prices[index]);
        if (lastY === null) context.moveTo(x, y); else { context.lineTo(x, lastY); context.lineTo(x, y); }
        lastY = y;
      }
      if (lastY !== null && view.follow) context.lineTo(L.nowX, lastY);
      context.stroke();
      // Bubbles: cells of about 10 × 10 px fixed to time and price; whole cells
      // only, so nothing changes at the edges while the chart scrolls.
      cellMs = cellStep(cellMs, BUBBLE_CELL_PX / pxPerMs);
      cellPrice = cellStep(cellPrice, BUBBLE_CELL_PX * perPx);
      if (cells.update(tape, cellMs, cellPrice)) bubbleReference = null;
      const topPx = bubbleTopPx(L.heatH, settings.bubbleScale);
      const reach = topPx / 2;
      for (const item of cells.list(left - reach / pxPerMs, right, settings.bubbleMin)) {
        const x = timeToX(item.time);
        const y = priceToY(item.price);
        if (x > -reach && y > -reach && y < L.heatH + reach) balls.push({ ...item, x, y });
      }
      const onScreen = balls.filter((ball) => ball.x >= 0 && ball.y >= 0 && ball.y <= L.heatH);
      const before = bubbleReference;
      bubbleReference = nextBubbleReference(before, onScreen.map((ball) => ball.quantity));
      // Keep drawing until the sizes have settled, also when no new data comes.
      if (before && Math.abs(bubbleReference / before - 1) > 0.001) dirty = true;
      for (const ball of balls) ball.d = bubbleDiameter(ball.quantity, bubbleReference, topPx);
      balls.sort((a, b) => b.quantity - a.quantity || a.time - b.time); // large first, small on top
      root.dataset.bubbleReference = String(Number((bubbleReference ?? 0).toPrecision(4)));
      root.dataset.bubbleLimitPx = topPx.toFixed(1);
      root.dataset.bubbleCell = `${cellMs}|${cellPrice}`;
      root.dataset.bubbleMinPx = balls.length ? balls.at(-1).d.toFixed(1) : "";
      root.dataset.bubbleMaxPx = balls.length ? balls[0].d.toFixed(1) : "";
    }
    context.restore();
    // From here to the crosshair: the bubble layer, over the heatmap.
    sprites ??= ballSprites(document);
    over.save();
    over.beginPath();
    over.rect(0, 0, L.plotRight, L.heatH);
    over.clip();
    drawBalls(over, sprites, balls);
    root.dataset.bubbleLabels = String(drawBubbleLabels(over, balls, { width: L.nowX, height: L.heatH }).length);
    // Now line.
    over.strokeStyle = "#e2e8f0";
    over.setLineDash([4, 4]);
    over.beginPath();
    over.moveTo(L.nowX + 0.5, 0);
    over.lineTo(L.nowX + 0.5, L.heatH);
    over.stroke();
    over.setLineDash([]);
    over.fillStyle = "#cbd5e1";
    over.font = "11px system-ui, sans-serif";
    // #660 B7: the label stays whole: right of the now line when it fits,
    // otherwise ending just left of it (the arrow still points at the book).
    const bookLabel = "book now →";
    const fits = L.nowX + 5 + over.measureText(bookLabel).width <= L.plotRight - 2;
    over.textAlign = fits ? "left" : "right";
    over.fillText(bookLabel, fits ? L.nowX + 5 : L.nowX - 5, 14);
    root.dataset.bookLabel = fits ? "right" : "left";
    if (view.syncedTime !== null) {
      const x = timeToX(view.syncedTime);
      over.strokeStyle = "rgba(148,163,184,0.7)";
      over.beginPath();
      over.moveTo(x, 0);
      over.lineTo(x, L.heatH);
      over.stroke();
    }
    const coin = String(state.symbol ?? "").replace(/(USDT|USDC|USD)$/i, "").toUpperCase();
    const corner = balls.length && width >= SIZE_KEY_MIN_WIDTH
      ? drawSizeKey(over, sprites[1], { reference: bubbleReference, top: bubbleTopPx(L.heatH, settings.bubbleScale), coin, plotWidth: L.nowX, plotHeight: L.heatH, balls, taken, current: keyCorner })
      : null;
    if (corner) keyCorner = corner.index;
    root.dataset.bubbleKey = corner ? String(corner.index) : "hidden";
    over.restore();

    // Volume strip (buy green / sell red, stacked) under the heatmap.
    context.fillStyle = "#0b0f14";
    context.fillRect(0, L.heatH, width, L.height - L.heatH);
    if (tape?.count) {
      const bin = 3;
      const volume = new Map();
      for (let i = tape.from(left); i < tape.count; i += 1) {
        const index = tape.at(i);
        if (tape.times[index] > right) break;
        const x = Math.floor(timeToX(tape.times[index]) / bin);
        const entry = volume.get(x) ?? [0, 0];
        entry[tape.sides[index] ? 0 : 1] += tape.quantities[index];
        volume.set(x, entry);
      }
      let largest = 1e-12;
      for (const [buy, sell] of volume.values()) if (buy + sell > largest) largest = buy + sell;
      for (const [x, [buy, sell]] of volume) {
        const total = ((buy + sell) / largest) * (VOLUME_H - 6);
        const buyHeight = (buy / largest) * (VOLUME_H - 6);
        context.fillStyle = "rgba(34,197,94,0.75)";
        context.fillRect(x * bin, L.heatH + VOLUME_H - total, bin - 1, buyHeight);
        context.fillStyle = "rgba(239,68,68,0.75)";
        context.fillRect(x * bin, L.heatH + VOLUME_H - total + buyHeight, bin - 1, total - buyHeight);
      }
    }
    // Time labels.
    context.fillStyle = "#9aa7b5";
    context.font = "11px system-ui, sans-serif";
    context.textAlign = "center";
    const every = Math.max(1, Math.ceil(windowMs / 1000 / Math.max(1, L.nowX / 110)));
    const nice = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800].find((value) => value >= every) ?? 1800;
    for (let t = Math.ceil(left / 1000 / nice) * nice; t * 1000 <= right; t += nice) {
      const x = timeToX(t * 1000);
      if (x < 20 || x > L.nowX - 20) continue;
      context.fillText(new Date(t * 1000).toISOString().slice(11, nice >= 60 ? 16 : 19), x, L.height - 5);
    }
    // Price axis (right) with the last price.
    const axisX = width - AXIS_W;
    context.fillStyle = "#0b0f14";
    context.fillRect(axisX, 0, AXIS_W, L.heatH);
    context.strokeStyle = "#2a3441";
    context.beginPath();
    context.moveTo(axisX + 0.5, 0);
    context.lineTo(axisX + 0.5, L.heatH);
    context.stroke();
    const decimals = step >= 1 ? 0 : Math.min(6, Math.ceil(-Math.log10(step)));
    const tickStep = step * Math.max(1, Math.ceil(36 * perPx / step));
    context.textAlign = "left";
    context.fillStyle = "#9aa7b5";
    for (let price = Math.ceil(projection.bottom / tickStep) * tickStep; price <= top; price += tickStep) {
      const y = priceToY(price);
      if (!(y >= 8 && y <= L.heatH - 4)) continue;
      context.fillText(axisLabel(price, { mode: projection.effective, base, decimals }), axisX + 6, y + 4);
    }
    if (Number.isFinite(lastPrice)) {
      const y = priceToY(lastPrice);
      context.fillStyle = "#f8fafc";
      context.fillRect(axisX + 1, y - 8, AXIS_W - 2, 16);
      context.fillStyle = "#0b0f14";
      context.fillText(lastPrice.toFixed(Math.max(decimals, 2)), axisX + 4, y + 4);
    }
    // DOM side ladder (B3) between the plot and the price axis.
    let ladder = [];
    if (L.ladderW && state.book) {
      // Book rows refresh at most ~10 times a second (or when the price scale moves).
      const scaleKey = `${top}|${perPx}|${projection.effective}|${step}|${L.ladderW}`;
      if (!ladderCache || ladderCache.key !== scaleKey || nowMs - ladderCache.at > 100) ladderCache = { key: scaleKey, at: nowMs, rows: ladderRows({ ...bookLevels(state.book), step, priceToY, width: L.ladderW - 4, top: 0, bottom: L.heatH }) };
      ladder = ladderCache.rows;
      root.dataset.ladderLabels = String(extras.ladder?.drawRows?.(context, ladder, { x: L.plotRight, width: L.ladderW, height: L.heatH, lastY: Number.isFinite(lastPrice) ? priceToY(lastPrice) : null }) ?? 0);
    }
    // Crosshair readout at the pointer.
    if (view.pointer && view.pointer.x < L.plotRight && view.pointer.y < L.heatH) {
      const { x, y } = view.pointer;
      over.strokeStyle = "rgba(226,232,240,0.6)";
      over.beginPath();
      over.moveTo(x, 0); over.lineTo(x, L.heatH);
      over.moveTo(0, y); over.lineTo(L.plotRight, y);
      over.stroke();
      // A ball under the pointer: ringed, and named in the crosshair text.
      const ball = bubbleAt(balls, x, y);
      if (ball) {
        over.strokeStyle = "#ffffff";
        over.lineWidth = 2;
        over.beginPath();
        over.arc(ball.x, ball.y, ball.d / 2 + 2, 0, Math.PI * 2);
        over.stroke();
        over.lineWidth = 1;
      }
      const price = yToPrice(y);
      const time = right - (L.nowX - x) / pxPerMs;
      const column = x >= L.nowX ? latest : columnAt(x);
      const size = column >= 0 ? columns.groups(column, groupLow, groupCount, step, groupSizes)[Math.floor((price - groupLow) / step)] ?? 0 : 0;
      const text = ball ? bubbleText(ball, { coin, decimals: Math.max(decimals, 2) }) : `${price.toFixed(Math.max(decimals, 2))} · ${x >= L.nowX ? "book now" : `${new Date(time).toISOString().slice(11, 19)} UTC`} · resting ${shortSize(size)}`;
      over.font = "12px system-ui, sans-serif";
      over.fillStyle = "rgba(11,15,20,0.85)";
      over.fillRect(8, L.heatH - 26, over.measureText(text).width + 12, 20);
      over.fillStyle = ball ? (ball.side ? "#86efac" : "#fca5a5") : "#f8fafc";
      over.textAlign = "left";
      over.fillText(text, 14, L.heatH - 12);
      root.dataset.pointed = ball ? text : "";
    } else root.dataset.pointed = "";
    // Readers and tests.
    root.dataset.columns = String(columns.count);
    root.dataset.bubbles = String(balls.length);
    root.dataset.windowSeconds = String(Math.round(windowMs / 1000));
    root.dataset.step = String(step);
    root.dataset.redraw = shift === -1 ? "full" : "incremental";
    root.dataset.ladderRows = String(ladder.length);
    root.dataset.visibleFrom = String(Math.floor(left / 1000));
    root.dataset.visibleTo = String(Math.floor(right / 1000));
    groupLabel.textContent = `${settings.grouping === "auto" ? "Auto · " : ""}${shortSize(step)} USDT`;
    root.dataset.windowMs = String(Math.round(windowMs));
    root.dataset.priceSpan = String(view.span);
    root.dataset.priceTop = String(top);
    root.dataset.priceBottom = String(projection.bottom);
    view.geometry = { L, top, perPx, right, pxPerMs, priceToY, yToPrice, step, windowMs, lastPrice };
    extras.tape?.update?.();
    const power = extras.ladder?.power;
    if (power) {
      power.root.hidden = !L.ladderW;
      power.setNeedsBook?.(false);
      if (L.ladderW && nowMs - lastPower > 100) { lastPower = nowMs; power.update({ book: state.book, tape }); }
    }
    if (nowMs - lastSummary > 1000) {
      lastSummary = nowMs;
      summary.textContent = `Live view — not evidence. Last ${Number.isFinite(lastPrice) ? lastPrice : "—"}; window ${Math.round(windowMs / 1000)} s; grouping ${step} USDT.`;
    }
  };

  // A frame is drawn only when something changed: new book or trade data, a
  // view change, a resize, or "now" moving at least a pixel while following.
  let lastSignature = "";
  let lastDrawAt = 0;
  let ticks = 0;
  let resized = 0;
  if (typeof ResizeObserver === "function") new ResizeObserver(() => { resized += 1; }).observe(stage);
  const changed = () => {
    const state = getState();
    const signature = `${state?.status}|${state?.bookVersion}|${state?.tape?.count}|${state?.tape?.head}|${state?.columns?.count}|${resized}|${typeof height === "function" ? height() : height}|${dirty}`;
    const moved = view.follow && view.geometry && (now() - lastDrawAt) * view.geometry.pxPerMs >= 1;
    if (signature === lastSignature && !moved && !dirty) return false;
    lastSignature = signature;
    return true;
  };
  const loop = () => {
    if (!root.isConnected) { running = false; return; }
    ticks += 1;
    root.dataset.ticks = String(ticks);
    if (!changed()) {
      // Idle without a live book: stop until the next update() (no frame loop at all).
      const state = getState();
      if (!state || state.status === "OFF") { running = false; return; }
      requestFrame(loop);
      return;
    }
    dirty = false;
    lastDrawAt = now();
    const started = globalThis.performance?.now?.() ?? Date.now();
    draw();
    const spent = (globalThis.performance?.now?.() ?? Date.now()) - started;
    frameMs = frames ? frameMs * 0.9 + spent * 0.1 : spent;
    frames += 1;
    root.dataset.frameMs = frameMs.toFixed(2);
    root.dataset.frames = String(frames);
    requestFrame(loop);
  };
  const start = () => {
    if (running || !requestFrame) return;
    running = true;
    requestFrame(loop);
  };

  // #644 K2 pointer: drag on the plot pans time (stops following) and price
  // (Auto off); drag on the price axis scales price (Auto off); wheel zooms
  // time, Shift/Ctrl+wheel zooms price; double-click resets.
  let drag = null;
  const onAxis = (x) => view.geometry && x >= view.geometry.L.width - AXIS_W;
  const localX = (event) => event.clientX - canvas.getBoundingClientRect().left;
  canvas.addEventListener("pointerdown", (event) => {
    if (!view.geometry) return;
    canvas.setPointerCapture?.(event.pointerId);
    drag = { x: event.clientX, y: event.clientY, right: view.geometry.right, center: view.center, span: view.span, axis: onAxis(localX(event)), moved: false };
  });
  canvas.addEventListener("pointermove", (event) => {
    const rect = canvas.getBoundingClientRect();
    view.pointer = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    canvas.style.cursor = (drag?.axis ?? onAxis(view.pointer.x)) ? "ns-resize" : drag ? "grabbing" : "crosshair";
    dirty = true;
    const geometry = view.geometry;
    if (geometry && view.pointer.x < geometry.L.nowX) onCrosshair(Math.floor((geometry.right - (geometry.L.nowX - view.pointer.x) / geometry.pxPerMs) / 1000));
    if (!drag || !geometry) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) < 3 && !drag.moved) return;
    drag.moved = true;
    if (drag.axis) {
      view.auto = false;
      view.span = scaleSpanByDrag(drag.span, dy, geometry.L.heatH);
      syncControls();
      invalidate();
      return;
    }
    if (Math.abs(dx) > 2) {
      view.follow = false;
      view.rightTime = Math.min(now(), drag.right - dx / geometry.pxPerMs);
    }
    if (Math.abs(dy) > 2) {
      view.auto = false;
      view.center = drag.center + dy * geometry.perPx;
    }
    syncControls();
    const windowMs = geometry.L.nowX / geometry.pxPerMs;
    const rightTime = view.rightTime ?? now();
    onRange({ from: Math.floor((rightTime - windowMs) / 1000), to: Math.floor(rightTime / 1000) });
  });
  const endDrag = () => { drag = null; };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("pointerleave", () => { view.pointer = null; dirty = true; });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    const zoom = wheelZoom(event);
    if (!zoom) return;
    if (zoom.target === "time") zoomBy(zoom.factor);
    else if (view.span) { view.auto = false; view.span *= zoom.factor; }
    syncControls();
    invalidate();
  }, { passive: false });
  canvas.addEventListener("dblclick", act(reset));
  canvas.addEventListener("keydown", (event) => {
    const geometry = view.geometry;
    if (!geometry) return;
    // #644 K1: + / − zoom time, ← / → pan time, ↑ / ↓ move price, L live, C center.
    const toLive = () => { view.follow = true; view.rightTime = null; };
    const toCentre = () => { view.auto = false; view.center = geometry.lastPrice; };
    const actions = {
      ArrowLeft: () => panBy(-0.1),
      ArrowRight: () => panBy(0.1),
      ArrowUp: () => { view.auto = false; view.center += view.span * 0.1; },
      ArrowDown: () => { view.auto = false; view.center -= view.span * 0.1; },
      "+": () => zoomBy(0.8), "=": () => zoomBy(0.8),
      "-": () => zoomBy(1.25), _: () => zoomBy(1.25),
      l: toLive, L: toLive, c: toCentre, C: toCentre,
    };
    if (!actions[event.key]) return;
    event.preventDefault();
    act(actions[event.key])();
  });

  return {
    root,
    canvas,
    settings,
    update() { renderTabs(); start(); },
    // Other panels: the same time window (stops following unless it reaches now).
    setVisibleRange(range) {
      if (!range) return;
      view.rightTime = range.to * 1000;
      view.follow = view.rightTime >= now() - 2000;
      root.dataset.syncedFrom = String(range.from);
      syncControls();
    },
    showTime(second) {
      view.syncedTime = second * 1000;
      dirty = true;
      root.dataset.crosshairTime = String(second);
    },
    geometry: () => view.geometry,
    redraw: () => { invalidate(); start(); },
    destroy() { running = false; root.remove(); },
  };
}
