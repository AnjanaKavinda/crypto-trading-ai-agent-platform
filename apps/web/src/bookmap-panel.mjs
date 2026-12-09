// CE3 Bookmap-style panel (#598): the resting bid/ask size heatmap behind the
// last-trade price line, trade bubbles sized by quantity (green buy, red
// sell, labelled when large) and a volume strip, all from the public live
// stream since connect, on a per-second time axis. Zoom and pan like the
// main chart. Live view, not evidence: nothing is stored or sent.
import { createDeskChart } from "./chart-engine.mjs";
import { bucketSize } from "./panel-models.mjs";
import { heatmapBuckets, tradeBubbles, tradeSeconds } from "./chart-series.mjs";

const SVG_NS = "http://www.w3.org/2000/svg";
// #613 F4: the panel opens on a 10-minute window and follows the latest second.
export const BOOKMAP_WINDOW_SECONDS = 600;
// Heat ramp (low → high resting size): deep blue, cyan, yellow, orange, red.
const RAMP = [[8, 20, 60], [22, 78, 160], [56, 189, 248], [250, 204, 21], [249, 115, 22], [220, 38, 38]];

export function heatColor(level) {
  const t = Math.max(0, Math.min(1, level)) * (RAMP.length - 1);
  const low = Math.floor(t);
  const high = Math.min(RAMP.length - 1, low + 1);
  const mix = t - low;
  return RAMP[low].map((value, index) => Math.round(value + (RAMP[high][index] - value) * mix));
}

// Per-second last trade price from the first trade to the latest second: the
// price stays at the last trade until the next one (no interpolation). At
// most the kept window (30 minutes) before the latest second is drawn.
export const BOOKMAP_KEEP_SECONDS = 1800;
export function lastPriceSeconds(trades, untilSecond) {
  const rows = tradeSeconds(trades);
  if (!rows.length) return [];
  const out = [];
  const end = Math.max(rows.at(-1).time, untilSecond ?? 0);
  const start = Math.max(rows[0].time, end - BOOKMAP_KEEP_SECONDS);
  // The window starts on the last trade at or before it (rows[0].time <= start).
  let index = 0;
  let last = rows[0].last;
  for (let time = start; time <= end; time += 1) {
    while (index < rows.length && rows[index].time <= time) { last = rows[index].last; index += 1; }
    out.push({ time, value: last });
  }
  return out;
}

export function renderBookmap(ctx, state, { document = globalThis.document, height = 420 } = {}) {
  const target = ctx.target();
  if (!target) return;
  if (!state?.trades?.length) {
    ctx.host?.destroy();
    ctx.host = null;
    target.replaceChildren(Object.assign(document.createElement("p"), { className: "empty-state", textContent: ctx.emptyText ?? "Waiting for live trades." }));
    return;
  }
  if (!ctx.host || !target.contains(ctx.host.stage)) {
    ctx.host?.destroy();
    ctx.host = createDeskChart(target, {
      compact: true,
      onCrosshair: ({ time, user }) => { if (user && time) ctx.onInspectSecond?.(time); },
      onRange: (range, logical) => {
        if (!range) return;
        // The user moved the view: follow only while the latest second is in it.
        ctx.follow = Boolean(logical && logical.to >= (ctx.barCount ?? 0) - 1.5);
        ctx.updateLive?.();
        ctx.onRange?.(range);
      },
    });
    target.replaceChildren(ctx.host.stage);
    ctx.follow = true;
    const jump = document.createElement("button");
    jump.type = "button";
    jump.className = "bookmap-live";
    jump.dataset.control = "bookmap-live";
    jump.textContent = "Live ▸";
    jump.title = "Jump back to the latest second and follow it";
    jump.setAttribute("aria-label", "Jump to live: show the latest 10 minutes and follow them");
    jump.addEventListener("click", () => {
      ctx.follow = true;
      ctx.followLatest?.({ reset: true });
      ctx.updateLive?.();
    });
    ctx.host.stage.append(jump);
    ctx.updateLive = () => {
      jump.hidden = ctx.follow;
      target.dataset.follow = String(ctx.follow);
    };
    ctx.host.stage.setAttribute("aria-label", "Bookmap-style live view: resting book heatmap, last trade price line, trade bubbles and volume. Live view — not evidence.");
  }
  const host = ctx.host;
  const now = Math.floor(Date.now() / 1000);
  const bars = lastPriceSeconds(state.trades, now);
  const seconds = tradeSeconds(state.trades);
  const volume = seconds.map((row) => ({ time: row.time, value: row.buy + row.sell, color: row.buy >= row.sell ? "rgba(34,197,94,.7)" : "rgba(239,68,68,.7)" }));
  const first = !ctx.rendered;
  host.render({
    structure: "bookmap", style: "line", scaleMode: "auto", bars, overlays: [],
    panes: [{ id: "bookmap-volume", title: "Volume since connect", collapsed: false, series: [{ key: "bookmap-volume", className: "bookmap-volume", label: "Vol", type: "histogram", volume: true, color: "#64748b", data: volume }] }],
    priceLines: [], height, transparent: true, secondsVisible: true, keepRange: !first, initialBars: BOOKMAP_WINDOW_SECONDS, padLeft: true,
  });
  ctx.rendered = true;
  ctx.barCount = bars.length;
  // Auto-follow: the window keeps its width and ends at the latest second.
  ctx.followLatest = ({ reset = false } = {}) => {
    const time = host.chart?.timeScale();
    const range = time?.getVisibleLogicalRange();
    if (!time || !range) return;
    const span = reset ? BOOKMAP_WINDOW_SECONDS + 3 : range.to - range.from;
    time.setVisibleLogicalRange({ from: bars.length - 1 + 3 - span, to: bars.length - 1 + 3 });
  };
  if (ctx.follow && !first) ctx.followLatest();
  ctx.updateLive?.();
  const bubbles = tradeBubbles(state.trades);
  host.setOverlay((g) => {
    const time = g.chart.timeScale();
    const xOf = (second) => time.timeToCoordinate(second);
    const top = 0;
    const bottom = g.paneHeight;
    const priceMax = g.priceAt(top);
    const priceMin = g.priceAt(bottom);
    // Heatmap behind the line (canvas under the transparent chart).
    const canvas = document.createElement("canvas");
    canvas.className = "heatmap-layer bookmap-heatmap";
    canvas.width = g.width;
    canvas.height = g.height;
    canvas.style.width = `${g.width}px`;
    canvas.style.height = `${g.height}px`;
    canvas.setAttribute("aria-hidden", "true");
    const context = canvas.getContext?.("2d");
    if (context && Number.isFinite(priceMax) && Number.isFinite(priceMin) && state.heatmap?.length) {
      const priceStep = bucketSize(Math.max(1e-9, priceMax - priceMin), Math.max(20, Math.floor(bottom / 6)));
      const timeStep = Math.max(1, Math.ceil(2 / Math.max(0.01, g.spacing)));
      // Every stored level inside the visible seconds and price range.
      const visible = time.getVisibleRange();
      const cells = heatmapBuckets(state.heatmap, { priceStep, timeStep,
        from: (visible?.from ?? -Infinity) - timeStep, to: (visible?.to ?? Infinity) + timeStep,
        low: Math.min(priceMin, priceMax) - priceStep, high: Math.max(priceMin, priceMax) + priceStep });
      const largest = Math.max(1e-12, ...cells.map((cell) => cell.bid + cell.ask));
      context.save();
      context.beginPath();
      context.rect(0, top, g.plotWidth, bottom - top);
      context.clip();
      for (const cell of cells) {
        const x = xOf(cell.time);
        const y1 = g.priceY(cell.price + priceStep);
        const y2 = g.priceY(cell.price);
        if (x === null || y1 === null || y2 === null) continue;
        const [r, gr, b] = heatColor(Math.log1p(cell.bid + cell.ask) / Math.log1p(largest));
        context.fillStyle = `rgb(${r},${gr},${b})`;
        context.fillRect(x - g.spacing * timeStep / 2, Math.min(y1, y2), Math.max(1, g.spacing * timeStep), Math.max(1, Math.abs(y2 - y1)));
      }
      context.restore();
      host.under.append(canvas);
      target.dataset.heatCells = String(cells.length);
    }
    // Trade bubbles above the line.
    const svg = host.overlay;
    const group = document.createElementNS(SVG_NS, "g");
    group.setAttribute("class", "trade-bubbles");
    for (const bubble of bubbles) {
      const x = xOf(bubble.time);
      const y = g.priceY(bubble.price);
      if (x === null || y === null || y < top || y > bottom || x < 0 || x > g.plotWidth) continue;
      const circle = document.createElementNS(SVG_NS, "circle");
      circle.setAttribute("cx", String(x));
      circle.setAttribute("cy", String(y));
      circle.setAttribute("r", String(2.5 + bubble.size * 16));
      circle.setAttribute("class", `trade-bubble trade-${bubble.side}`);
      circle.dataset.quantity = String(bubble.quantity);
      group.append(circle);
      if (bubble.label) {
        const label = document.createElementNS(SVG_NS, "text");
        label.setAttribute("x", String(x));
        label.setAttribute("y", String(y + 3));
        label.setAttribute("text-anchor", "middle");
        label.setAttribute("class", "trade-bubble-label");
        label.textContent = bubble.quantity >= 100 ? bubble.quantity.toFixed(0) : bubble.quantity >= 1 ? bubble.quantity.toFixed(1) : bubble.quantity.toFixed(3);
        group.append(label);
      }
    }
    svg.append(group);
    target.dataset.bubbles = String(group.childElementCount);
    // Nothing exists before the connection.
    if (state.connectedAt) {
      const x = xOf(Math.floor(state.connectedAt / 1000)) ?? xOf(bars[0]?.time);
      if (x !== null && x !== undefined) {
        const line = document.createElementNS(SVG_NS, "line");
        for (const [key, value] of Object.entries({ x1: x, x2: x, y1: top, y2: bottom, class: "since-connect-line" })) line.setAttribute(key, String(value));
        svg.append(line);
      }
    }
  });
  host.redraw();
  ctx.showSecond = (second) => host.showTime(second);
}
