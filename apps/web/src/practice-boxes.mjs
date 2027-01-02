// Practice signal boxes on the Single chart (#516 owner-answer:beginner-signals-design):
// entry / stop / target zones in the colours of the existing signal position
// boxes, with a badge that opens the signal. Closed and cancelled signals are
// faded with their outcome. Practice signals, not orders. OFF unless turned on.
//
// Layers (owner answer 4): the zones and lines are drawn UNDER the chart
// canvas, so the candles and the price-axis / indicator tags stay on top of
// them. The texts sit at the LEFT side inside the box (a label that does not fit
// stays in the badge tooltip, item 4), so they never meet the right-edge tags; the badge stays
// out of the axis-tag gap. Only the badge takes clicks: pan and zoom work
// everywhere else.
import { isActive, outcomeText, starsView } from "./practice-signals.mjs";

export const CHAR = 6.4; // px per character of the 10.5px mono label font
const SVG_NS = "http://www.w3.org/2000/svg";
let clipCount = 0;

// The under layer: an SVG of the overlay's size, clipped to the price pane, on the chart's own background colour
// (the canvas above it is see-through while boxes are drawn). One for the practice boxes and a paper signal together:
// a second background would cover the zones of the first.
export function underLayer(svg, under, g) {
  const below = svg.ownerDocument.createElementNS(SVG_NS, "svg");
  below.setAttribute("class", "practice-under");
  below.setAttribute("width", String(g.width));
  below.setAttribute("height", String(g.height));
  const clipId = `practice-under-clip-${clipCount += 1}`;
  const clip = g.svgNode("clipPath", { id: clipId });
  clip.append(g.svgNode("rect", { x: 0, y: 0, width: Math.max(0, g.plotRight), height: Math.max(0, g.paneHeight) }));
  below.append(clip, g.svgNode("rect", { x: 0, y: 0, width: g.width, height: g.height, class: "practice-under-bg" }));
  const zones = g.svgNode("g", { class: "practice-zones", "clip-path": `url(#${clipId})` });
  below.append(zones);
  under?.append(below);
  return zones;
}
// One badge, for a practice and a paper signal. `open`: what a click, Enter or Space does; null: nothing to press.
// `size`: a paper signal's larger one, in px: { height, pad (left of the words), base (from the top to their foot) }.
export const BADGE_HEIGHT = 18;
export function badgeNode(svgNode, { x, y, width, content, tip, attributes, open, size = { height: BADGE_HEIGHT, pad: 6, base: 13 } }) {
  const badge = svgNode("g", attributes);
  const title = svgNode("title");
  title.textContent = tip;
  badge.append(title, svgNode("rect", { x, y, width, height: size.height, rx: 4, class: "practice-badge-bg" }));
  const label = svgNode("text", { x: x + size.pad, y: y + size.base, class: "practice-badge-text" });
  label.textContent = content;
  badge.append(label);
  if (!open) return badge;
  const openIt = (event) => { event.preventDefault(); event.stopPropagation(); open(); };
  badge.addEventListener("click", openIt);
  badge.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") openIt(event); });
  return badge;
}

// `g`: { svgNode, clipUrl, priceY(price), xOfTime(ms) -> x|null, plotRight, textRight,
// spacing, timeframeMs, width, height, paneHeight, onOpen(id), legendRects }.
// `legendRects`: the status texts over the chart's top; a badge under one moves below it. `under`: the chart's layer below its canvas.
export function drawPracticeBoxes(svg, under, signals, g) {
  const zones = underLayer(svg, under, g);
  const group = g.svgNode("g", { class: "practice-boxes", "clip-path": g.clipUrl });
  const badges = [];
  let drawn = 0;
  let offHistory = 0;
  for (const signal of signals) {
    const plan = signal.plan ?? {};
    const yEntry = y(g, plan.entry);
    const yStop = y(g, plan.stop);
    const yTarget = y(g, plan.target);
    const x1 = g.xOfTime(Date.parse(signal.candle_close_time) - g.timeframeMs);
    if (x1 === null || !Number.isFinite(x1) || yEntry === null || x1 >= g.plotRight) { offHistory += 1; continue; }
    const ended = signal.outcome?.at ? g.xOfTime(Date.parse(signal.outcome.at)) : null;
    const x2 = Math.min(g.plotRight, Math.max(x1 + Math.max(6, g.spacing), ended ?? g.plotRight));
    const width = x2 - x1;
    const active = isActive(signal);
    const attrs = { "data-signal-id": signal.signal_id, "data-status": signal.status, "data-setup": signal.setup };
    const box = g.svgNode("g", { class: `practice-box${active ? "" : " is-closed"}`, ...attrs });
    const rect = (y1, y2, className) => box.append(g.svgNode("rect", { x: x1, width, y: Math.min(y1, y2), height: Math.max(1, Math.abs(y2 - y1)), class: className }));
    const line = (yy, className) => box.append(g.svgNode("line", { x1, x2, y1: yy, y2: yy, class: className }));
    if (yTarget !== null) rect(yEntry, yTarget, "practice-box-target-zone");
    if (yStop !== null) rect(yEntry, yStop, "practice-box-stop-zone");
    if (yTarget !== null) line(yTarget, "practice-box-target");
    line(yEntry, "practice-box-entry");
    if (yStop !== null) line(yStop, "practice-box-stop");
    zones.append(box);
    // Texts (active signals only; a closed box carries its outcome on the badge).
    const texts = g.svgNode("g", { class: `practice-box-texts${active ? "" : " is-closed"}`, ...attrs });
    // Item 4 (#516 live check): a label is drawn only when it fits inside the box; a
    // box narrower than its label keeps the number in the badge's tooltip only (never
    // over the candles left of it).
    let hidden = 0;
    const text = (yy, content, className) => {
      if (x1 + 4 + content.length * CHAR > Math.min(x2, g.textRight)) { hidden += 1; return; }
      const node = g.svgNode("text", { x: x1 + 4, y: yy, class: className, "text-anchor": "start" });
      node.textContent = content;
      texts.append(node);
    };
    const room = (yy) => yy !== null && Math.abs(yy - yEntry) >= 13;
    if (active) {
      const up = (yy) => yy < yEntry; // the level is above the entry
      if (room(yTarget)) text(yTarget + (up(yTarget) ? 13 : -4), `target ${plan.target} · +${plan.reward_to_risk ?? "?"}R`, "practice-box-target-label");
      text(yEntry + (yStop !== null && yStop > yEntry ? -4 : 13), `entry ${plan.entry}`, "practice-box-entry-label");
      if (room(yStop)) text(yStop + (up(yStop) ? 13 : -4), `stop ${plan.stop} · −1R`, "practice-box-stop-label");
    }
    if (hidden) texts.dataset.hidden = String(hidden);
    group.append(texts);
    // The badge: above the box's top edge, inside the plot, never on another badge.
    const stars = starsView(signal.stars);
    const status = active ? (signal.status === "TRIGGERED" ? "entered" : "waiting for entry") : outcomeText(signal) ?? "closed";
    const content = `${signal.setup} ${signal.side} ${stars ? stars.on + stars.off.replace(/★/g, "☆") : ""} · ${status} · ${active ? "open ›" : "details ›"}`;
    const badgeWidth = [...content].length * CHAR + 12;
    const top = Math.min(yEntry, yStop ?? yEntry, yTarget ?? yEntry);
    const bx = Math.max(2, Math.min(x1, g.textRight - badgeWidth - 2));
    let by = Math.max(2, top - 22);
    while (badges.some((b) => bx < b.x + b.w && bx + badgeWidth > b.x && by < b.y + 18 && by + 18 > b.y)) by += 20;
    // #516 chart hover: the status text at the top never covers the badge (nor the badge its box's own texts then).
    const covering = (yy) => (g.legendRects ?? []).find((r) => bx < r.x + r.width && bx + badgeWidth > r.x && yy < r.y + r.height && yy + 18 > r.y);
    if (covering(by)) {
      const own = [...texts.children].map((node) => ({ x: Number(node.getAttribute("x")), y: Number(node.getAttribute("y")) - 11, w: node.textContent.length * CHAR, h: 14 }));
      const blocker = (yy) => {
        const legend = covering(yy);
        if (legend) return legend.y + legend.height;
        const other = [...badges.map((b) => ({ ...b, h: 18 })), ...own].find((b) => bx < b.x + b.w && bx + badgeWidth > b.x && yy < b.y + b.h && yy + 18 > b.y);
        return other ? other.y + other.h : null;
      };
      let moved = by;
      for (let end = blocker(moved); end !== null; end = blocker(moved)) moved = end + 2;
      if (moved + 18 <= g.paneHeight) by = moved;
    }
    badges.push({ x: bx, y: by, w: badgeWidth });
    const numbers = [`entry ${plan.entry ?? "—"}`, `stop ${plan.stop ?? "—"}`, `target ${plan.target ?? plan.target_text ?? "—"}${plan.reward_to_risk ? ` (+${plan.reward_to_risk}R)` : ""}`].join(" · ");
    const badge = badgeNode(g.svgNode, { x: bx, y: by, width: badgeWidth, content, tip: `${signal.setup} ${signal.setup_name} · ${numbers} · ${signal.label} · practice signal, not an order`,
      attributes: { class: `practice-badge${active ? "" : " is-closed"}`, "data-signal-id": signal.signal_id, role: "button", tabindex: "0", "aria-label": `Open practice signal ${signal.setup} ${signal.side} ${signal.coin} ${signal.timeframe}` },
      open: () => g.onOpen(signal.signal_id) });
    group.append(badge);
    drawn += 1;
  }
  group.dataset.drawn = String(drawn);
  group.dataset.offHistory = String(offHistory);
  svg.append(group);
  return group;
}

function y(g, value) {
  if (typeof value !== "string" || !/^-?\d+(\.\d+)?$/.test(value)) return null;
  const out = g.priceY(Number(value));
  return out === null || !Number.isFinite(out) ? null : out;
}
