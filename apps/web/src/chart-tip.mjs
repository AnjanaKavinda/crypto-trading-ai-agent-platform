// #516 chart hover text: ONE tip box per chart (the .event-tip style) for the overlay
// items that explain themselves: event tags, key-level lines and tags, practice badges,
// ENTRY / STOP / TARGET labels, signal-profile labels, Wyckoff tags and stacked zones.
// The drawing modules keep adding an SVG <title>; adoptTips() moves its text to data-tip,
// so the browser never shows a second, delayed tooltip. The pointer is only read (never
// captured): pan, zoom, the crosshair, badge clicks and the drawing tools are untouched.

export const TIP_DELAY_MS = 80;
export const TIP_WIDTH = 280;
const LINE_REACH = 4.5; // px either side of a level line (its hit stroke is 9 px wide)
const EDGE = 4;
// Items whose <title> becomes our tip. Everything else keeps its own title.
export const TIP_ITEMS = ".smc-overlay .hint-hit, .smc-overlay text.key-level, .smc-overlay g.wyckoff-tag, .practice-badge, .paper-badge, text.signal-level-label, text.signal-profile-label, .stacked-zone-edge";

export function adoptTips(svg) {
  for (const node of svg.querySelectorAll(TIP_ITEMS)) {
    const titles = [...node.children].filter((child) => child.localName === "title");
    if (!titles.length) continue;
    node.dataset.tip = titles[0].textContent;
    for (const title of titles) title.remove();
    // Signal labels had no keyboard stop: they get one, with the same words.
    if (node.matches("text.signal-level-label, text.signal-profile-label")) {
      node.setAttribute("tabindex", "0");
      node.setAttribute("role", "img");
      node.setAttribute("aria-label", `${node.textContent}. ${node.dataset.tip}`);
    }
  }
}

// Where the box goes: above the anchor, else below it, always inside the chart.
export function tipPosition({ x, top, bottom }, size, bounds) {
  const clamp = (value, room) => Math.max(EDGE, Math.min(value, room - EDGE));
  const above = top - 8 - size.height;
  const below = bottom + 8;
  const y = above >= EDGE ? above : below + size.height <= bounds.height - EDGE ? below : clamp(above, bounds.height - size.height);
  return { left: Math.round(clamp(x - size.width / 2, bounds.width - size.width)), top: Math.round(y) };
}

// The item under a point: labels, tags and badges before lines, then the nearest line; a
// label hidden by the overlap rule only when nothing visible is there. On a tie, the last drawn.
export function tipAt(items, x, y) {
  let best = null;
  for (const item of items) {
    const reach = item.line ? LINE_REACH : 0;
    const { left, right, top, bottom } = item.rect;
    if (x < left || x > right || y < top - reach || y > bottom + reach) continue;
    const rank = item.line ? 2 : item.yielded ? 1 : 0;
    const far = item.line ? Math.abs(y - (top + bottom) / 2) : 0;
    if (!best || rank < best.rank || (rank === best.rank && far <= best.far)) best = { item, rank, far };
  }
  return best?.item ?? null;
}

const controllers = new WeakMap();
// Called after each overlay redraw. `plot`: { width, height } of the price pane.
export function chartTips(stage, svg, plot) {
  adoptTips(svg);
  let tips = controllers.get(stage);
  if (!tips) controllers.set(stage, tips = createTips(stage, svg));
  tips.refresh(plot);
  return tips;
}

function createTips(stage, svg) {
  const document = stage.ownerDocument;
  const box = document.createElement("div");
  box.className = "event-tip";
  box.setAttribute("role", "tooltip");
  box.hidden = true;
  stage.append(box);
  let plot = { width: 0, height: 0 };
  let items = null; // measured once per redraw, when first needed
  let pointer = null; // the last pointer position over the chart
  let shown = null; // { node, by: "pointer" | "focus" }
  let timer = null;

  const local = (event) => { const r = svg.getBoundingClientRect(); return { x: event.clientX - r.left, y: event.clientY - r.top }; };
  const rectOf = (node) => {
    const origin = svg.getBoundingClientRect();
    const r = node.getBoundingClientRect();
    return { left: r.left - origin.left, right: r.right - origin.left, top: r.top - origin.top, bottom: r.bottom - origin.top };
  };
  const measured = () => items ??= [...svg.querySelectorAll("[data-tip]")].map((node) => {
    const line = node.localName === "line";
    // A line's client box may include its stroke: use its own coordinates.
    const n = (name) => Number(node.getAttribute(name));
    return { node, line, yielded: node.classList.contains("label-yielded"), rect: line ? { left: Math.min(n("x1"), n("x2")), right: Math.max(n("x1"), n("x2")), top: n("y1"), bottom: n("y1") } : rectOf(node) };
  });
  const hide = () => { clearTimeout(timer); timer = null; shown = null; box.hidden = true; };
  const show = (item, by) => {
    clearTimeout(timer);
    timer = null;
    const { node, line, rect } = item;
    if (shown?.node !== node || box.hidden) {
      const lines = node.dataset.tip.split("\n");
      box.replaceChildren(...lines.map((text, index) => {
        const row = document.createElement(index || lines.length === 1 ? "div" : "strong");
        row.textContent = text;
        return row;
      }));
      box.dataset.kind = node.dataset.tipKind ?? "level";
      box.hidden = false;
    }
    shown = { node, by };
    const left = Math.max(0, rect.left);
    const right = Math.min(plot.width, rect.right);
    const x = by === "pointer" && (line || right - left > TIP_WIDTH) ? pointer.x : (left + right) / 2;
    const at = tipPosition({ x, top: rect.top, bottom: rect.bottom }, { width: box.offsetWidth, height: box.offsetHeight }, { width: stage.clientWidth, height: stage.clientHeight });
    box.style.left = `${at.left}px`;
    box.style.top = `${at.top}px`;
  };
  const consider = () => {
    const inside = pointer && pointer.x <= plot.width && pointer.y <= plot.height;
    const item = inside ? tipAt(measured(), pointer.x, pointer.y) : null;
    if (!item) { if (shown?.by !== "focus") hide(); return; }
    if (shown) { show(item, "pointer"); return; }
    timer ??= setTimeout(() => {
      timer = null;
      const now = pointer && tipAt(measured(), pointer.x, pointer.y);
      if (now) show(now, "pointer");
    }, TIP_DELAY_MS);
  };
  const leave = () => { pointer = null; if (shown?.by !== "focus") hide(); };

  // Capture: read before the chart library handles the event; nothing is prevented.
  stage.addEventListener("pointermove", (event) => {
    if (event.buttons) { pointer = null; hide(); return; } // a drag pans or draws
    if (event.target.closest?.(".html-legend, .pane-headers, button")) { leave(); return; }
    pointer = local(event);
    consider();
  }, { passive: true, capture: true });
  stage.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "touch") { pointer = null; hide(); return; }
    pointer = local(event);
    consider();
  }, { passive: true, capture: true });
  stage.addEventListener("pointerleave", leave);
  svg.addEventListener("focusin", (event) => {
    const node = event.target.closest?.("[data-tip]");
    if (!node || !node.matches(":focus-visible")) return;
    const item = measured().find((entry) => entry.node === node);
    if (item) show(item, "focus");
  });
  svg.addEventListener("focusout", () => { if (shown?.by === "focus") hide(); });
  stage.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); });

  return {
    refresh(nextPlot) {
      plot = nextPlot;
      items = null;
      // The overlay was redrawn under a resting pointer: keep the tip of what is there now.
      if (shown && !shown.node.isConnected && shown.by === "focus") hide();
      if (pointer) consider(); else if (shown?.by === "pointer") hide();
    },
  };
}
