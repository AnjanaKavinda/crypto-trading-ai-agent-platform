// Order-flow desk layout (UF1): Single chart, or three panels (Liquidation map
// | Book heatmap | Footprint) with one panel maximisable. A panel whose data
// is not available shows its readiness and the data it needs — never values.
import { badgeFor, READINESS_STATUSES, readinessFor } from "./readiness.mjs";

export const LAYOUTS = Object.freeze([
  Object.freeze({ id: "single", label: "Single" }),
  Object.freeze({ id: "panels", label: "3 panels" }),
]);

export const PANELS = Object.freeze([
  Object.freeze({ id: "liquidation", title: "Liquidation map", tool: "liquidation-map" }),
  Object.freeze({ id: "heatmap", title: "Book heatmap", tool: "book-heatmap" }),
  Object.freeze({ id: "footprint", title: "Footprint", tool: "footprint" }),
]);

export const LAYOUT_KEY = "spot-research.desk-layout.v1";

export function loadLayout(storage) {
  try {
    const saved = JSON.parse(storage?.getItem(LAYOUT_KEY));
    return {
      layout: LAYOUTS.some((item) => item.id === saved?.layout) ? saved.layout : "single",
      maximised: PANELS.some((panel) => panel.id === saved?.maximised) ? saved.maximised : null,
    };
  } catch {
    return { layout: "single", maximised: null };
  }
}

export function saveLayout(storage, state) {
  try {
    storage?.setItem(LAYOUT_KEY, JSON.stringify({ layout: state.layout, maximised: state.maximised ?? null }));
    return true;
  } catch {
    return false;
  }
}

// What a panel shows for a market: its readiness badge and the data it needs.
export function panelState(panel, market) {
  const tool = readinessFor(panel.tool);
  if (!tool.markets.includes(market)) {
    return { title: panel.title, status: null, badge: "Futures only", ready: false,
      message: `${panel.title} is a Futures tool. Switch to Futures to see its readiness.` };
  }
  const ready = READINESS_STATUSES[tool.status].usable;
  return {
    title: panel.title,
    status: tool.status,
    badge: badgeFor(tool.status),
    ready,
    message: ready ? null : `Not available yet. Needs: ${tool.needs}. Nothing is drawn until that data exists.`,
  };
}
