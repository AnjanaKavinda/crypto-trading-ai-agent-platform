// #516 fit-to-price (owner, 2026-12-20): two display settings of the main chart,
// remembered in this browser. Display only.
// - scaleIndicators: the Auto scale also fits the indicator overlays (the old
//   behaviour). Default off: it fits the candles and the drawn signal's levels.
// - labels: chart label size, "Normal" (current) or "Large" (about +30%).
export const DISPLAY_KEY = "spot-research.chart-display.v1";
export const LABEL_SIZES = Object.freeze(["Normal", "Large"]);
export const LARGE_LABEL_SCALE = 1.3;
export const DEFAULT_DISPLAY = Object.freeze({ scaleIndicators: false, labels: "Normal" });

export function loadDisplay(storage) {
  let raw = null;
  try { raw = JSON.parse(storage?.getItem(DISPLAY_KEY) ?? "null"); } catch { raw = null; }
  const r = raw && typeof raw === "object" ? raw : {};
  return { scaleIndicators: r.scaleIndicators === true, labels: LABEL_SIZES.includes(r.labels) ? r.labels : DEFAULT_DISPLAY.labels };
}

export function saveDisplay(storage, display) {
  try { storage?.setItem(DISPLAY_KEY, JSON.stringify(display)); } catch { /* storage blocked: this session keeps it */ }
}

export const labelScale = (display) => (display?.labels === "Large" ? LARGE_LABEL_SCALE : 1);
