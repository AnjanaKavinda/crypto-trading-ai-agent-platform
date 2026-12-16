// Layers for the 3-panel desk, drawn into the same chart component as the
// main chart (geometry from renderChart). Live view only: never evidence.
//   heatmap     resting book since connect, on a canvas behind the candles
//   footprint   wick + body strip and bid × ask cells per candle since connect
//   liquidation the MODEL ESTIMATE map (Futures) and observed forced orders
import { bucketSize, liquidationModel, liquidationRows } from "./panel-models.mjs";
import { FOOTPRINT_BEFORE_CONNECT, FOOTPRINT_VP_LABEL, footprintCandle, footprintCoverage, footprintLayout, footprintProfile } from "./chart-series.mjs";
import { roundHalfAway } from "./chart-readability.mjs";
import { RECORDER_LABEL } from "./recorder-history.mjs";
import { stackedImbalances, zoneExtent } from "./orderflow-extras.mjs";

const SHORT_REASON = Object.freeze({ "before-connect": "before connect", partial: "partial", "outside-buffer": "outside buffer" });
// Bundle 13: the before-connect label, on two lines.
export const FOOTPRINT_BEFORE_CONNECT_LINES = Object.freeze(["before connect — no trades recorded,", "so no footprint (never estimated)"]);

const SVG_NS = "http://www.w3.org/2000/svg";

function svg(document, tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (text !== undefined) node.textContent = text;
  return node;
}

// #635 C7: footprint numbers round half away from zero to the shown
// precision (toFixed alone mis-rounds binary halves such as 5.85 → "5.8").
export const footprintShort = (value) => {
  if (value === 0) return "0";
  const number = Math.abs(value);
  return number >= 1000 ? `${roundHalfAway(value / 1000, 1)}k` : number >= 10 ? roundHalfAway(value, 0) : number >= 1 ? roundHalfAway(value, 1) : roundHalfAway(value, 3);
};
const short = footprintShort;
const utc = (ms) => new Date(ms).toISOString().slice(11, 19);
// The forming candle spans half a candle past the last centre (the plot edge).
const rightEdge = (g) => g.left + g.plotWidth + g.spacing / 2;

// The "since connect" line: nothing is drawn before it.
// Bundle 13: the footprint labels it "connected HH:MM UTC" at the top (clear of the live-candle label).
function connectLine(document, g, state, label = (ms) => `since connect ${utc(ms)} UTC`, top = false) {
  if (!state?.connectedAt) return;
  const x = g.timeX(state.connectedAt);
  if (!(x >= g.left && x <= rightEdge(g))) return;
  const group = svg(document, "g", { class: "since-connect" });
  group.append(
    svg(document, "line", { x1: x, x2: x, y1: g.priceTop, y2: g.priceTop + g.priceHeight, class: "since-connect-line" }),
    svg(document, "text", { x: x - 4, y: top ? g.priceTop + 12 : g.priceTop + g.priceHeight - 6, class: "since-connect-label", "text-anchor": "end" }, label(state.connectedAt)),
  );
  g.svg.append(group);
}


// CE4 ATAS-style footprint: per live candle since connect, bid × ask at each
// price row (tick step selectable), 3:1 imbalances, the POC box, and the
// candle's delta and volume under it. Earlier candles stay plain.
// #667 M8 (fixes #660 B5, which aimed at 20–40 rows per candle with no pixel
// check: about 30 rows of 2–4 px, too thin for numbers): "Auto" is the finest
// 1-2-2.5-5 step whose row is at least FOOTPRINT_MIN_ROW_PX tall at the
// current price zoom (zoom in: finer rows; zoom out: coarser), never more
// than FOOTPRINT_MAX_ROWS rows on the widest candle with trades on screen
// (an upper bound, not a target).
export const FOOTPRINT_MIN_ROW_PX = 14;
export const FOOTPRINT_MAX_ROWS = 40;
const niceUp = (value) => {
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 2.5, 5, 10].map((unit) => unit * power).find((step) => step >= value * (1 - 1e-9));
};
export function footprintAutoStep(ranges, fallbackRange, pxPerPrice = 0) {
  const widest = Math.max(0, ...ranges.filter((value) => Number.isFinite(value) && value > 0));
  const byPixels = pxPerPrice > 0 ? FOOTPRINT_MIN_ROW_PX / pxPerPrice : bucketSize(Math.max(1e-9, fallbackRange), 24);
  return niceUp(Math.max(byPixels, widest / FOOTPRINT_MAX_ROWS, 1e-9));
}
export function footprintStep(choice, g, footprint = null) {
  if (choice && choice !== "auto" && Number(choice) > 0) return Number(choice);
  const traded = footprint ? g.candles.filter(({ source }) => footprint.get(Date.parse(source.open_time))?.size) : [];
  const range = g.priceMax - g.priceMin;
  return footprintAutoStep(traded.map(({ values }) => values.high.numeric - values.low.numeric), range, range > 0 ? g.priceHeight / range : 0);
}

// Bundle 13: how many characters fit in a cell at the 10 px footprint font.
export const FOOTPRINT_FONT_PX = 10;
const CHAR_PX = 6;
// Compact cell text ("12×34", ".36×.12"): the same rounded values, no spaces or leading zeros.
export const footprintCellText = (bid, ask) => `${short(bid).replace(/^0\./, ".")}×${short(ask).replace(/^0\./, ".")}`;
export const footprintTextFits = (text, width, rowHeight) => rowHeight >= FOOTPRINT_FONT_PX + 1 && text.length * CHAR_PX + 4 <= width;

// #613 F5: each candle with trades since connect is a thin wick and a narrow
// body strip at the left edge of its slot; the bid × ask cells fill the rest.
// Rows follow the tick step (never shorter than a readable minimum; numbers
// hide where they do not fit at 10 px, colours stay). Candles without trades
// are not drawn as bodies.
// Bundle 13: cells shaded by volume, the POC cell boxed (yellow), the 70%
// value area outlined (dashed teal), the candle's cells bordered green / red
// by close vs open, a dashed "connected HH:MM" line where real cells begin,
// and (options.profile: { right, width }) the volume profile from the real
// traded volume since connect of the candles on screen. Before connect:
// one label, never estimated cells. Returns { rowStep } (the DOM ladder
// groups its rows to it).
export const FOOTPRINT_LIVE_LABEL = "Footprint — Live view — not evidence · cells = real trades since connect";
export const FOOTPRINT_NEEDS_LIVE = "Footprint: turn on Live view — cells are drawn from real trades since connect (never estimated)";
// #705: recorded history (state.recorded, from mergeRecordedFootprint): past
// candles get their REAL recorded cells (exactly as served); a GAP bar is a
// hatched column labelled "GAP — N min not recorded", never filled; a dashed
// "recorded until HH:MM | live" line marks the handover. Rows are a multiple
// of the recorded row (1 USDT BTC, 0.1 USDT ETH) while recorded cells are
// drawn. options.recordedText: the recorded state line (days, 404 / 422).
export const RECORDED_GAP_TEXT = (minutes) => `GAP — ${minutes} min not recorded`;
let gapPatternCount = 0;
export function drawFootprint(document, g, state, { step: choice = "auto", profile = null, label = false, recordedText = null, stacked = null } = {}) {
  const liveOn = Boolean(state) && state.liveConnected !== false;
  const recorded = state?.recorded ?? null;
  // Bundle 13 (Single view): the live label, or what the footprint needs.
  if (label) g.svg.append(svg(document, "text", { x: g.left + 48, y: g.priceTop + g.priceHeight - 8, class: `footprint-live-label${liveOn ? "" : " needs-live"}` }, liveOn ? FOOTPRINT_LIVE_LABEL : FOOTPRINT_NEEDS_LIVE));
  // The recorded state line (the Single chart shows it in its legend instead).
  if (recordedText && !label) g.svg.append(svg(document, "text", { x: g.left + 48, y: g.priceTop + g.priceHeight - 8, class: "footprint-recorded-status" }, recordedText));
  connectLine(document, g, state, (ms) => `connected ${utc(ms).slice(0, 5)} UTC`, true);
  const footprint = state?.footprint ?? new Map();
  const auto = footprintStep(choice, g, footprint);
  const step = recorded?.row > 0 ? Number((Math.ceil(auto / recorded.row - 1e-9) * recorded.row).toPrecision(12)) : auto;
  const pxPerPrice = g.priceHeight / Math.max(1e-12, g.priceMax - g.priceMin);
  const layout = footprintLayout({ slot: Math.max(4, g.spacing * 0.92), pxPerPrice, step });
  const group = svg(document, "g", { class: "footprint-layer", "data-bucket": layout.rowStep, "data-numbers": layout.numbers });
  const traded = [...footprint.values()];
  const largest = Math.max(1e-12, ...traded.map((cells) => Math.max(0, ...[...cells.values()].map((cell) => cell.bid + cell.ask))));
  // #614 B5 / #631 R0.4: candles without cells are dimmed normal candles
  // (footprintBars); their reason is shown once, at the boundary candle (the
  // last one of that reason). The straddling candle's "partial" sits above
  // it, clear of its Δ / V line.
  const quiet = new Map();
  const boundary = new Map();
  const context = { connectedAt: state?.connectedAt ?? null, keptFrom: state?.minuteCells?.keys?.().next?.().value ?? null };
  const wide = g.spacing >= 44;
  const reasonLabel = (coverage, x, y, anchor = "middle") => {
    const label = svg(document, "text", { x, y, class: `footprint-quiet ${coverage.kind}`, "data-reason": coverage.kind, "text-anchor": anchor }, SHORT_REASON[coverage.kind]);
    label.prepend(svg(document, "title", {}, coverage.label));
    group.append(label);
  };
  let before = null;
  const shownCells = [];
  let shownRecorded = 0;
  let patternId = null;
  const slots = new Map(); // candle open → centre (the handover is placed on the candle slots)
  g.candles.forEach((candle, index) => {
    const center = g.xOf(index);
    if (!Number.isFinite(center)) return;
    const open = Date.parse(candle.source.open_time);
    slots.set(open, center);
    const cells = footprint.get(open);
    const isRecorded = Boolean(cells && recorded?.cells?.get(open) === cells);
    const gapMinutes = !cells?.size ? recorded?.gaps?.get(open) : undefined;
    if (gapMinutes) {
      // A recorded GAP: a hatched column, never filled.
      if (!patternId) {
        gapPatternCount += 1;
        patternId = `recorded-gap-${gapPatternCount}`;
        const pattern = svg(document, "pattern", { id: patternId, width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
        pattern.append(svg(document, "line", { x1: 0, y1: 0, x2: 0, y2: 6, class: "recorded-gap-hatch" }));
        group.append(pattern);
      }
      const left = center - g.spacing * 0.46;
      const column = svg(document, "rect", { x: left, y: g.priceTop, width: Math.max(1, g.spacing * 0.92), height: g.priceHeight, class: "recorded-gap", fill: `url(#${patternId})`, "data-gap-minutes": gapMinutes, "data-open": open });
      column.append(svg(document, "title", {}, `${RECORDED_GAP_TEXT(gapMinutes)} · ${RECORDER_LABEL}`));
      group.append(column);
      if (g.spacing >= 18) {
        const text = svg(document, "text", { x: center, y: g.priceTop + 30, class: "recorded-gap-label", "text-anchor": "end", transform: `rotate(-90 ${center} ${g.priceTop + 30})` }, RECORDED_GAP_TEXT(gapMinutes));
        group.append(text);
      }
      return;
    }
    const coverage = isRecorded ? { kind: "full", label: null } : footprintCoverage({ openTime: open, closeTime: Date.parse(candle.source.close_time) }, context);
    if (!cells?.size) {
      if (coverage.kind === "before-connect") before = { center };
      else if (coverage.label) (wide ? boundary : quiet).set(coverage.kind, wide ? { candle, center, coverage } : { center, label: coverage.label });
      return;
    }
    if (center >= g.left && center <= g.left + g.plotWidth) { shownCells.push(cells); if (isRecorded) shownRecorded += 1; }
    // A candle that started before connect: its cells only cover the time since.
    // Bundle 13b: on wide slots it is placed after the cells, above the top cell.
    const partial = coverage.kind === "partial";
    if (partial && !wide) quiet.set(coverage.kind, { center, label: coverage.label });
    const left = center - g.spacing * 0.46;
    const { values } = candle;
    const up = values.close.numeric >= values.open.numeric;
    // Wick and body strip at the left edge.
    const wickTop = g.priceY(values.high.numeric);
    const wickBottom = g.priceY(values.low.numeric);
    const bodyTop = g.priceY(Math.max(values.open.numeric, values.close.numeric));
    const bodyBottom = g.priceY(Math.min(values.open.numeric, values.close.numeric));
    if (wickTop !== null && wickBottom !== null) {
      group.append(svg(document, "line", { x1: left + layout.wickX, x2: left + layout.wickX, y1: wickTop, y2: wickBottom, class: `footprint-wick ${up ? "up" : "down"}` }));
    }
    if (bodyTop !== null && bodyBottom !== null) {
      group.append(svg(document, "rect", { x: left, y: bodyTop, width: layout.strip, height: Math.max(1, bodyBottom - bodyTop), class: `footprint-body ${up ? "up" : "down"}` }));
    }
    const x = left + layout.cellsX;
    const { rows, delta, volume, vaHigh, vaLow } = footprintCandle(cells, layout.rowStep);
    let cellsTop = Infinity;
    let cellsBottom = -Infinity;
    for (const row of rows) {
      const top = g.priceY(row.high);
      const bottom = g.priceY(row.low);
      if (top === null || bottom === null) continue;
      cellsTop = Math.min(cellsTop, top);
      cellsBottom = Math.max(cellsBottom, bottom);
      const h = Math.max(1, bottom - top - (layout.rowHeight >= 6 ? 1 : 0));
      const shade = (0.14 + 0.55 * Math.sqrt((row.bid + row.ask) / largest)).toFixed(3);
      const cell = svg(document, "rect", {
        x, y: top, width: layout.cellsWidth, height: h, style: `fill: rgba(59,130,246,${shade})`,
        class: `footprint-cell${row.imbalance ? ` imbalance-${row.imbalance}` : ""}${row.poc ? " footprint-poc" : ""}${isRecorded ? " recorded" : ""}`,
        "data-bid": row.bid, "data-ask": row.ask, "data-low": row.low,
      });
      // Hover: the row's bid × ask (real trades since connect).
      cell.append(svg(document, "title", {}, `${row.low}–${row.high}: bid ${row.bid} × ask ${row.ask} (${isRecorded ? RECORDER_LABEL : "trades since connect; live view, not evidence"})`));
      group.append(cell);
      const text = footprintCellText(row.bid, row.ask);
      if (footprintTextFits(text, layout.cellsWidth, layout.rowHeight)) {
        group.append(svg(document, "text", { x: x + layout.cellsWidth / 2, y: top + h / 2 + 3.5, class: `footprint-text${row.imbalance ? ` imbalance-${row.imbalance}` : ""}`, "text-anchor": "middle" }, text));
      }
    }
    // The 70% value area (dashed teal) and the candle's border (green / red by close vs open).
    const vaTop = vaHigh === null ? null : g.priceY(vaHigh);
    const vaBottom = vaLow === null ? null : g.priceY(vaLow);
    if (vaTop !== null && vaBottom !== null && layout.cellsWidth >= 6) {
      group.append(svg(document, "rect", { x: x + 1, y: vaTop + 1, width: Math.max(1, layout.cellsWidth - 2), height: Math.max(1, vaBottom - vaTop - 2), class: "footprint-va", "data-va-high": vaHigh, "data-va-low": vaLow }));
    }
    if (Number.isFinite(cellsTop) && Number.isFinite(cellsBottom)) {
      group.append(svg(document, "rect", { x: x - 1, y: cellsTop - 1, width: layout.cellsWidth + 2, height: cellsBottom - cellsTop + 1, class: `footprint-border ${up ? "up" : "down"}` }));
    }
    if (partial && wide) {
      const top = Math.min(wickTop ?? Infinity, cellsTop);
      if (Number.isFinite(top)) reasonLabel(coverage, center, Math.max(g.priceTop + 11, top - 6));
    }
    // Delta and volume under the lowest row (or the candle low).
    const lowest = Math.max(...rows.map((row) => g.priceY(row.low) ?? -Infinity), wickBottom ?? -Infinity);
    if (Number.isFinite(lowest) && layout.cellsWidth >= 24) {
      const y = Math.min(g.priceTop + g.priceHeight - 16, lowest + 12);
      const middle = x + layout.cellsWidth / 2;
      group.append(
        svg(document, "text", { x: middle, y, class: `footprint-delta delta-${delta >= 0 ? "up" : "down"}`, "text-anchor": "middle" }, `Δ ${delta >= 0 ? "+" : "−"}${short(Math.abs(delta))}`),
        svg(document, "text", { x: middle, y: y + 12, class: "footprint-volume", "text-anchor": "middle" }, `V ${short(volume)}`),
      );
    }
  });
  // Before connect: one label at the last candle before connect, never estimated cells.
  if (before) {
    const [first, second] = FOOTPRINT_BEFORE_CONNECT_LINES;
    const end = Math.min(g.left + g.plotWidth - 4, before.center + g.spacing / 2 - 4);
    const room = end - g.left > second.length * 6 + 8;
    const x = room ? end : g.left + 4;
    const y = g.priceTop + g.priceHeight - 44;
    const label = svg(document, "text", { x, y, class: "footprint-quiet before-connect", "data-reason": "before-connect", "text-anchor": room ? "end" : "start" });
    label.append(svg(document, "title", {}, FOOTPRINT_BEFORE_CONNECT));
    label.append(svg(document, "tspan", { x, dy: 0 }, first), svg(document, "tspan", { x, dy: 13 }, second));
    group.append(label);
  }
  // Wide slots: each other reason once, beneath its boundary (last) candle.
  for (const { candle, center, coverage } of boundary.values()) {
    const low = g.priceY(candle.values.low.numeric);
    if (low !== null) reasonLabel(coverage, center, Math.min(g.priceTop + g.priceHeight - 4, low + 13));
  }
  // Narrow slots: one label per reason, at the last such candle.
  [...quiet].forEach(([kind, { center, label }], row) => {
    // Ends at its candle when the text fits to the left; otherwise starts at the plot edge.
    const room = center - g.left > label.length * 6 + 14;
    const x = room ? Math.min(center, g.left + g.plotWidth - 4) : g.left + 4;
    group.append(svg(document, "text", { x, y: g.priceTop + 18 + row * 14, class: `footprint-quiet ${kind}`, "data-reason": kind, "text-anchor": room ? "end" : "start" }, room ? `${label} ←` : `← ${label}`));
  });
  // The recorded → live handover: where the last recorded bar ends.
  if (recorded?.until) {
    const step = (recorded.minutes ?? 0) * 60_000;
    const x = slots.has(recorded.until) ? slots.get(recorded.until) - g.spacing / 2
      : slots.has(recorded.until - step) ? slots.get(recorded.until - step) + g.spacing / 2 : NaN;
    if (x >= g.left && x <= rightEdge(g)) {
      const handover = svg(document, "g", { class: "recorded-until", "data-until": recorded.until });
      const text = `recorded until ${utc(recorded.until).slice(0, 5)} UTC${liveOn ? " | live" : ""}`;
      handover.append(
        svg(document, "line", { x1: x, x2: x, y1: g.priceTop, y2: g.priceTop + g.priceHeight, class: "recorded-until-line" }),
        svg(document, "text", { x: x + 4, y: g.priceTop + g.priceHeight - 62, class: "recorded-until-label" }, text),
      );
      handover.firstChild.append(svg(document, "title", {}, `${text} · ${RECORDER_LABEL}`));
      group.append(handover);
    }
  }
  group.setAttribute("data-recorded", String(shownRecorded));
  g.svg.append(group);
  // #516 Item 2: stacked imbalance zones: a translucent outlined band over the cells.
  if (stacked) g.svg.append(drawStackedZones(document, g, footprint, stackedZoneStep(g, recorded), stacked, recorded));
  if (profile) drawFootprintProfile(document, g, footprintProfile(shownCells, layout.rowStep), { ...profile, rowStep: layout.rowStep, label: shownRecorded ? FOOTPRINT_VP_RECORDED_LABEL : FOOTPRINT_VP_LABEL });
  return { rowStep: layout.rowStep };
}

// #516 Item 2: zones use a fixed fine row (about 0.02% of the last price,
// 1-2-2.5-5 rounded, a multiple of the recorded row), so they do not appear
// or vanish as the zoom changes the footprint rows.
export function stackedZoneStep(g, recorded = null) {
  const close = (g.allCandles ?? g.candles).at(-1)?.values.close.numeric ?? 0;
  const step = niceUp(Math.max(1e-9, close * 0.0002));
  return recorded?.row > 0 ? Number((Math.ceil(step / recorded.row - 1e-9) * recorded.row).toPrecision(12)) : step;
}
// #516 Item 2: stacked imbalance zones (diagonal rule, orderflow-extras.mjs)
// for every candle with real cells, from that candle to the right until a
// later candle trades through. Hover: range, candle time, buy vs sell,
// ratio, tested / untested. Reading aid, not evidence.
// The text label shows on hover only (owner fix a: labels never collide with
// each other or with the candle numbers). Zones of the forming (last) candle
// are dashed and marked "forming": they can change until it closes.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const hhmm = (ms) => { const d = new Date(ms); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.toISOString().slice(11, 16)}`; };
const zoneNumber = (value) => (Math.abs(value) >= 100 ? Math.round(value).toLocaleString("en-US") : String(Number(value.toPrecision(4))));
export function drawStackedZones(document, g, footprint, step, { minRows = 3, ratio = 3 } = {}, recorded = null) {
  const layer = svg(document, "g", { class: "stacked-zones", "data-min-rows": minRows, "data-ratio": ratio });
  const all = g.allCandles ?? g.candles;
  const start = g.view?.start ?? 0;
  const bars = all.map((candle) => ({ open: Date.parse(candle.source.open_time), high: candle.values.high.numeric, low: candle.values.low.numeric }));
  const last = bars.at(-1);
  const right = g.left + g.plotWidth;
  let count = 0;
  bars.forEach((bar, index) => {
    const cells = footprint.get(bar.open);
    if (!cells?.size) return;
    for (const zone of stackedImbalances(cells, step, { minRows, ratio })) {
      const extent = zoneExtent(zone, bars, index);
      const x0 = g.xOf(index - start) - g.spacing * 0.46;
      const x1 = extent.end === null ? right : g.xOf(extent.end - start);
      if (!Number.isFinite(x0) || !Number.isFinite(x1) || x1 <= g.left || x0 >= right) continue;
      const top = g.priceY(zone.high);
      const bottom = g.priceY(zone.low);
      if (top === null || bottom === null) continue;
      const left = Math.max(g.left, x0);
      const width = Math.max(1, Math.min(right, x1) - left);
      const height = Math.max(3, bottom - top);
      const where = zone.side === "buy" ? (last.low > zone.high ? "price above zone" : "price in zone") : (last.high < zone.low ? "price below zone" : "price in zone");
      const state = extent.through !== null ? `Traded through ${hhmm(extent.through)} UTC`
        : extent.tested !== null ? `Tested ${hhmm(extent.tested)} UTC · ${where}` : `Untested · ${where}`;
      const source = recorded?.cells?.get(bar.open) === cells ? RECORDER_LABEL : "trades since connect; live view, not evidence";
      const ratioValue = zone.side === "buy" ? zone.buy / Math.max(zone.sell, 1e-12) : zone.sell / Math.max(zone.buy, 1e-12);
      const forming = index === bars.length - 1;
      const node = svg(document, "g", { class: `stacked-zone ${zone.side}${extent.end === null ? " open" : " closed"}${forming ? " forming" : ""}`, "data-side": zone.side, "data-rows": zone.rows, "data-low": zone.low, "data-high": zone.high, "data-open": bar.open });
      const fill = svg(document, "rect", { x: left, y: top, width, height, class: "stacked-zone-fill" });
      fill.append(svg(document, "title", {}, [
        `Stacked ${zone.side} imbalance · ${zone.rows} rows of ${step} (diagonal ≥ ${ratio}:1)${forming ? " · forming candle, may change until it closes" : ""}`,
        `${zoneNumber(zone.high)} – ${zoneNumber(zone.low)} · candle ${hhmm(bar.open)} UTC`,
        `buy ${zoneNumber(zone.buy)} vs sell ${zoneNumber(zone.sell)} (ratio ${ratioValue.toFixed(1)})`,
        state,
        `${source} · reading aid, not evidence of an edge`,
      ].join("\n")));
      // Hover on the edge bar (the fill lets the cells beneath keep their own hover).
      const edge = svg(document, "rect", { x: left, y: top, width: Math.min(4, width), height: Math.max(6, height), class: "stacked-zone-edge" });
      edge.append(fill.firstChild.cloneNode(true));
      node.append(fill, edge);
      node.append(svg(document, "text", { x: left + 7, y: zone.side === "buy" ? top + height + 10 : top - 3, class: "stacked-zone-label" }, `stacked ${zone.side} · ${zone.rows} rows${forming ? " · forming" : ""}`));
      layer.append(node);
      count += 1;
    }
  });
  layer.setAttribute("data-zones", String(count));
  return layer;
}

// Bundle 13: the footprint's volume profile in its strip ({ right, width }),
// bars growing from the right, the POC row orange, the value area brighter,
// POC / VAH / VAL lines labelled, and "VP since connect" beneath. Nothing is
// drawn without real cells (never estimated).
// Bundle 13b: when the value area is the POC row alone (VAH and VAL within
// one row) only POC is labelled; otherwise the tags stack at least
// VP_TAG_SPACING px apart (the lines stay at their prices).
export const VP_TAG_SPACING = 11;
export const FOOTPRINT_VP_RECORDED_LABEL = "VP · recorded (OF5) + since connect";
export function drawFootprintProfile(document, g, vp, { right, width, rowStep = 0, label = FOOTPRINT_VP_LABEL }) {
  const group = svg(document, "g", { class: "footprint-profile", "data-strip-left": right - width, "data-strip-right": right });
  group.append(svg(document, "title", {}, `${label}: real traded volume (bid + ask) per row, candles on screen. ${label === FOOTPRINT_VP_LABEL ? "Live view" : "Recorded (OF5) and live view"} — not evidence.`));
  group.append(svg(document, "text", { x: right - 4, y: g.priceTop + g.priceHeight - 24, class: "footprint-vp-label", "text-anchor": "end" }, label));
  if (!vp) { g.svg.append(group); return null; }
  group.setAttribute("data-poc", vp.poc);
  group.setAttribute("data-vah", vp.vah);
  group.setAttribute("data-val", vp.val);
  const widest = Math.max(...vp.rows.map((row) => row.volume));
  for (const row of vp.rows) {
    const top = g.priceY(row.high);
    const bottom = g.priceY(row.low);
    if (top === null || bottom === null) continue;
    const length = Math.max(1, (row.volume / widest) * (width - 4));
    group.append(svg(document, "rect", {
      x: right - length, y: Math.min(top, bottom), width: length, height: Math.max(1, Math.abs(bottom - top) - 1),
      class: `footprint-vp-bin${row.inValueArea ? " vp-value-area" : ""}${row.poc ? " vp-poc" : ""}`, "data-volume": row.volume,
    }));
  }
  // All three lines are drawn (the value-area bounds stay visible); with a
  // one-row value area only POC gets a text tag.
  const onlyPoc = rowStep > 0 && vp.vah - vp.val <= rowStep * (1 + 1e-9);
  const marks = [["VAH", vp.vah, "vp-line-va"], ["POC", vp.poc, "vp-line-poc"], ["VAL", vp.val, "vp-line-va"]]
    .map(([title, price, className]) => ({ title, className, y: g.priceY(price) }))
    .filter(({ y }) => y !== null && y >= g.priceTop && y <= g.priceTop + g.priceHeight)
    .sort((a, b) => a.y - b.y);
  for (const { className, y } of marks) group.append(svg(document, "line", { x1: right - width, x2: right, y1: y, y2: y, class: `footprint-vp-line ${className}` }));
  // Tags stack downward VP_TAG_SPACING apart; a stack that would pass the
  // pane bottom is laid out upward from it instead (never clipped).
  const tagged = marks.filter(({ title }) => !onlyPoc || title === "POC");
  const lowest = g.priceTop + g.priceHeight - 2;
  const tops = [];
  tagged.forEach(({ y }, index) => tops.push(Math.max(y - 3, index ? tops[index - 1] + VP_TAG_SPACING : -Infinity)));
  for (let index = tops.length - 1; index >= 0; index -= 1) {
    tops[index] = Math.min(tops[index], index === tops.length - 1 ? lowest : tops[index + 1] - VP_TAG_SPACING);
  }
  tagged.forEach(({ title, className }, index) => {
    group.append(svg(document, "text", { x: right - width + 2, y: Math.max(g.priceTop + 9, tops[index]), class: `footprint-vp-tag ${className}` }, title));
  });
  g.svg.append(group);
  return vp;
}

// #652 L1/L2: the bands are clipped to the price plot and drawn UNDER the
// candles (their own SVG in the chart's under layer; the chart background is
// transparent there), at most LIQ_MAX_OPACITY, so candles stay readable.
export const LIQ_MAX_OPACITY = 0.35;
export const liqOpacity = (weight) => Math.min(LIQ_MAX_OPACITY, 0.06 + Math.max(0, Math.min(1, weight)) * (LIQ_MAX_OPACITY - 0.06));
let clipCount = 0;
export function drawLiquidation(document, g, state) {
  const inputs = g.allCandles.map(({ values }) => ({ high: values.high.numeric, low: values.low.numeric, close: values.close.numeric, volume: values.volume.numeric }));
  const rows = liquidationRows(liquidationModel(inputs), bucketSize(g.priceMax - g.priceMin, 70));
  const host = g.stage ?? null;
  const layer = host ? svg(document, "svg", { class: "liquidation-under", width: g.width, height: g.height, viewBox: `0 0 ${g.width} ${g.height}` }) : g.svg;
  clipCount += 1;
  const clipId = `liq-plot-clip-${clipCount}`;
  const clip = svg(document, "clipPath", { id: clipId });
  clip.append(svg(document, "rect", { x: g.left, y: g.priceTop, width: g.plotWidth, height: g.priceHeight }));
  const group = svg(document, "g", { class: "liquidation-model", "clip-path": `url(#${clipId})`, "data-plot": `${g.left},${g.priceTop},${g.plotWidth},${g.priceHeight}` });
  for (const row of rows) {
    const top = g.priceY(row.high);
    const bottom = g.priceY(row.low);
    if (top === null || bottom === null || row.weight < 0.04) continue;
    const from = Math.max(g.left, g.xOf(row.from - g.view.start));
    group.append(svg(document, "rect", { x: from, y: top, width: Math.max(1, g.left + g.plotWidth - from), height: Math.max(1, bottom - top), class: `liq-band liq-${row.side}`, opacity: liqOpacity(row.weight).toFixed(3) }));
  }
  if (host) {
    layer.append(clip, group);
    host.append(layer);
  } else {
    g.svg.append(clip);
    g.svg.insertBefore(group, g.svg.querySelector(".candle-wick, .close-price-line") ?? null);
  }
  for (const item of state?.liquidations ?? []) {
    const x = g.timeX(item.time);
    const y = g.priceY(Number(item.price));
    // #667 M4: inside the price plot on all four sides.
    if (y === null || !(x >= g.left && x <= rightEdge(g)) || !(y >= g.priceTop && y <= g.priceTop + g.priceHeight)) continue;
    g.svg.append(svg(document, "circle", { cx: x, cy: y, r: 4, class: `forced-order forced-${item.side === "SELL" ? "long" : "short"}` }));
  }
  connectLine(document, g, state);
}
