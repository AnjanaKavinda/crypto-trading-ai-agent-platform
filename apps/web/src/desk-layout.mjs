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

// #613 F6: the 3-panel layout has draggable dividers and per-pane minimise;
// sizes (relative widths) and minimised panes are saved per browser.
export const PANEL_SIZES_KEY = "spot-research.panel-sizes.v1";
export const MIN_PANEL_SHARE = 0.15;
const defaultSizes = () => Object.fromEntries(PANELS.map((panel) => [panel.id, 1]));

export function loadPanelSizes(storage) {
  try {
    const saved = JSON.parse(storage?.getItem(PANEL_SIZES_KEY));
    const sizes = defaultSizes();
    for (const panel of PANELS) {
      const value = Number(saved?.sizes?.[panel.id]);
      if (Number.isFinite(value) && value > 0 && value < 100) sizes[panel.id] = value;
    }
    const minimised = Array.isArray(saved?.minimised) ? saved.minimised.filter((id) => PANELS.some((panel) => panel.id === id)) : [];
    // #614 B7: on Spot the Liquidation map (Futures only) stays minimised unless opened there.
    return { sizes, minimised: [...new Set(minimised)], spotLiquidationOpen: saved?.spotLiquidationOpen === true };
  } catch {
    return { sizes: defaultSizes(), minimised: [], spotLiquidationOpen: false };
  }
}

export function savePanelSizes(storage, state) {
  try {
    storage?.setItem(PANEL_SIZES_KEY, JSON.stringify({ sizes: state.sizes, minimised: state.minimised, spotLiquidationOpen: Boolean(state.spotLiquidationOpen) }));
    return true;
  } catch {
    return false;
  }
}

// Move `share` (a fraction of the pair's combined width) from the right pane
// to the left one (negative: the other way); each keeps MIN_PANEL_SHARE.
export function resizePanels(state, leftId, rightId, share) {
  const left = state.sizes[leftId];
  const right = state.sizes[rightId];
  const total = left + right;
  const leftShare = Math.max(MIN_PANEL_SHARE, Math.min(1 - MIN_PANEL_SHARE, left / total + share));
  return { ...state, sizes: { ...state.sizes, [leftId]: total * leftShare, [rightId]: total * (1 - leftShare) } };
}

export function toggleMinimised(state, id) {
  const minimised = state.minimised.includes(id) ? state.minimised.filter((item) => item !== id) : [...state.minimised, id];
  return { ...state, minimised };
}

// The grid columns: panes in their saved proportions, minimised panes as a
// narrow strip, an 8 px divider between neighbours.
export function panelColumns(state, ids) {
  return ids.map((id, index) => `${state.minimised.includes(id) ? "2.6rem" : `minmax(0, ${Number(state.sizes[id].toFixed(4))}fr)`}${index < ids.length - 1 ? " 8px" : ""}`).join(" ");
}

// #614 B7: the minimised panes for a market. The Liquidation map is a
// Futures tool: auto-minimised on Spot (unless opened there), restored on
// Futures to whatever the owner chose there.
export function effectiveMinimised(state, market) {
  const futuresChoice = state.minimised.filter((id) => id !== "liquidation" || market === "futures");
  if (market === "futures") return state.minimised;
  return state.spotLiquidationOpen ? futuresChoice : [...new Set([...futuresChoice, "liquidation"])];
}
export function toggleMinimisedFor(state, id, market) {
  if (id === "liquidation" && market !== "futures") return { ...state, spotLiquidationOpen: !state.spotLiquidationOpen };
  return toggleMinimised(state, id);
}
