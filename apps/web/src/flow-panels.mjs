// Order-flow menu rows: the order-flow panels only. Each has one badge:
// green "Validated" (validated data), cyan "Live view" (public stream, display
// only, never evidence) or grey "Needs data". No network or DOM here.
import { readinessFor } from "./readiness.mjs";

export const FLOW_PANELS = Object.freeze([
  Object.freeze({ id: "book-heatmap", name: "Book heatmap", description: "Resting size at each price over time", live: true, panel: "heatmap", tool: "book-heatmap" }),
  Object.freeze({ id: "trade-bubbles", name: "Trade bubbles & CVD", description: "Each trade at time and price; CVD since connect", live: true, panel: "footprint", tool: "bubbles" }),
  Object.freeze({ id: "dom-ladder", name: "DOM ladder", description: "Bid and ask size at the best levels", live: true, panel: "ladder", tool: "dom-ladder" }),
  Object.freeze({ id: "liquidations", name: "Recent liquidations", description: "Forced orders as they arrive (USDⓈ-M)", live: true, panel: "liquidation", futuresOnly: true }),
  // #660 B6: these three are drawn from the live view in the 3-panel layout (and the tape under the DOM ladder).
  Object.freeze({ id: "liquidation-map", name: "Liquidation map", description: "Model estimate from live candles since connect, plus forced orders", live: true, panel: "liquidation", tool: "liquidation-map", futuresOnly: true }),
  Object.freeze({ id: "footprint", name: "Footprint", description: "Bid × ask volume per price row, since connect", live: true, panel: "footprint", tool: "footprint" }),
  Object.freeze({ id: "tape", name: "Tape", description: "Time and sales since connect", live: true, panel: "ladder", tool: "tape" }),
]);

// Futures-only rows appear only in Futures.
export function flowPanelRows(market, { liveEnabled = false } = {}) {
  return FLOW_PANELS.filter((panel) => !panel.futuresOnly || market === "futures").map((panel) => {
    const tool = panel.tool ? readinessFor(panel.tool) : null;
    const wrongMarket = panel.futuresOnly && market !== "futures";
    if (market === "gold") {
      return { ...panel, badge: "Needs data", tone: "blocked", showable: false, reason: "PAXG/USDT is research only; no live view.", title: null };
    }
    if (panel.live) {
      return { ...panel, badge: "Live view", tone: "live-view", showable: !wrongMarket,
        reason: wrongMarket ? "Futures only: switch to Futures." : liveEnabled ? null : "Turn on the live view to draw it.",
        title: `Live view — not evidence.${tool ? ` Validated history: needs ${tool.needs}.` : ""}` };
    }
    return { ...panel, badge: "Needs data", tone: "blocked", showable: false,
      reason: wrongMarket ? "Futures only." : `Needs: ${tool?.needs ?? "data not collected"}.`, title: tool ? `Needs: ${tool.needs}` : null };
  });
}
