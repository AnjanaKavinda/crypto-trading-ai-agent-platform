// #516 owner-answer:chart-views-close-reasons-design (item B): "Chart view: Clean ·
// Standard · Full · Custom". One click sets the EXISTING toggles (indicators and
// overlays, Key levels, the practice boxes / levels / signal profile, event
// markers); a toggle changed by hand switches the view to Custom. "Full" is
// exactly today's chart: the toggles as they were before any view was chosen,
// drawn as today. Clean and Standard also draw key-level labels as short tags
// (full text on hover), event markers as small ticks (the line on hover) and
// fewer right-axis tags. Display only: never a signal, rule or data change.

export const CHART_VIEW_KEY = "spot-research.chart-view.v1";
export const CHART_VIEWS = Object.freeze(["Clean", "Standard", "Full", "Custom"]);
export const CHART_VIEW_NOTE = "One click sets the existing toggles; any toggle you change switches to \"Custom\". Your Custom choice is remembered.";
// Clean's key levels: the four main ones.
export const CLEAN_KEY_LEVELS = Object.freeze(["prior_day_high", "prior_day_low", "prior_week_high", "prior_week_low"]);

const list = (value) => (Array.isArray(value) ? value.filter((id) => typeof id === "string") : []);
const sorted = (value) => [...list(value)].sort();

// The toggles a view sets, read from today's state: { preferences, keyLevels, practice, markers }.
export function toggleSnapshot({ preferences, keyLevels, practice, markers }) {
  return {
    visible: list(preferences?.visible),
    beginnerVisible: list(preferences?.beginnerVisible),
    volume: preferences?.volume !== false,
    beginnerVolume: preferences?.beginnerVolume !== false,
    keyPreset: typeof keyLevels?.preset === "string" ? keyLevels.preset : "All",
    keyCustom: list(keyLevels?.custom),
    boxes: practice?.boxes === true,
    levels: practice?.levels === true,
    profile: practice?.profile === true,
    markers: markers !== false,
  };
}

// The preset's toggles (Clean / Standard). Key levels and Volume profile are in the Pro set
// (Beginner shows candles, plus VWAP in Standard). The key-level Custom list is kept for Standard.
export function presetSnapshot(view, current) {
  const base = { volume: false, beginnerVolume: false, boxes: true, levels: true, profile: false, markers: true };
  if (view === "Clean") return { ...base, visible: ["key-levels"], beginnerVisible: [], keyPreset: "Custom", keyCustom: sorted(CLEAN_KEY_LEVELS) };
  if (view === "Standard") return { ...base, visible: sorted(["key-levels", "volume-profile", "vwap"]), beginnerVisible: ["vwap"], keyPreset: "All", keyCustom: sorted(current?.keyCustom) };
  return null;
}

// A snapshot in a fixed key order (for comparison and storage).
const toggleSnapshot0 = (s) => normaliseSnapshot(s);
// Compared as sets (order aside); stored in their own order, so Full restores them exactly.
const compared = (s) => ({ ...normaliseSnapshot(s), visible: sorted(s.visible), beginnerVisible: sorted(s.beginnerVisible), keyCustom: sorted(s.keyCustom) });
export const sameToggles = (a, b) => Boolean(a && b) && JSON.stringify(compared(a)) === JSON.stringify(compared(b));
function normaliseSnapshot(s) {
  return { visible: list(s.visible), beginnerVisible: list(s.beginnerVisible), volume: s.volume !== false, beginnerVolume: s.beginnerVolume !== false,
    keyPreset: typeof s.keyPreset === "string" ? s.keyPreset : "All", keyCustom: list(s.keyCustom), boxes: s.boxes === true, levels: s.levels === true, profile: s.profile === true, markers: s.markers !== false };
}

// The toggles the chosen view should have: a preset, the saved Full (today's) set, or the saved Custom set.
export function targetSnapshot(state, current) {
  if (state.view === "Clean" || state.view === "Standard") return presetSnapshot(state.view, current);
  if (state.view === "Full") return state.full;
  return state.custom;
}

// After any redraw: the view the toggles now match. Full's set is captured the first
// time (today's chart, no change); a hand-made change switches to Custom, remembered.
export function noteToggles(state, current) {
  if (!state.full) return { ...state, full: current };
  if (state.view === "Custom") return sameToggles(state.custom, current) ? state : { ...state, custom: current };
  const target = targetSnapshot(state, current);
  return target && !sameToggles(target, current) ? { ...state, view: "Custom", custom: current } : state;
}

export function loadChartView(storage) {
  let raw = null;
  try { raw = JSON.parse(storage?.getItem(CHART_VIEW_KEY) ?? "null"); } catch { raw = null; }
  const r = raw && typeof raw === "object" ? raw : {};
  const snapshot = (value) => (value && typeof value === "object" ? toggleSnapshot0(value) : null);
  const full = snapshot(r.full);
  const custom = snapshot(r.custom);
  // Default (and anything unreadable): Full, today's chart. Custom needs its saved set.
  const view = CHART_VIEWS.includes(r.view) && (r.view !== "Custom" || custom) ? r.view : "Full";
  return { view, full, custom };
}
export function saveChartView(storage, state) {
  try { storage?.setItem(CHART_VIEW_KEY, JSON.stringify(state)); } catch { /* storage blocked: this page keeps it */ }
}

// How the chosen view draws (Full and Custom: exactly as today).
// axis: "all" (today) | "vwap" (price + VWAP) | "price" (price only).
export function viewFlags(view) {
  if (view === "Clean") return { shortLabels: true, eventTicks: true, axis: "price" };
  if (view === "Standard") return { shortLabels: true, eventTicks: true, axis: "vwap" };
  return { shortLabels: false, eventTicks: false, axis: "all" };
}

// The overlap rule (every view): when two labels collide, the lower-priority one hides
// until hover. 0 = signal ENTRY/STOP/TARGET (never hidden), 1 = key levels, 2 = profile,
// 3 = Fibonacci, 4 = tags. rects: [{ priority, x, y, width, height }] → indexes to hide.
export function labelsToHide(rects) {
  const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  const order = rects.map((rect, index) => ({ ...rect, index })).sort((a, b) => a.priority - b.priority || a.index - b.index);
  const kept = [];
  const hidden = [];
  for (const rect of order) {
    if (rect.priority > 0 && kept.some((other) => other.priority < rect.priority && hit(rect, other))) hidden.push(rect.index);
    else kept.push(rect);
  }
  return hidden.sort((a, b) => a - b);
}

// The same rule on the chart overlay (DOM): each hidden label gets "label-yielded" (shown on hover).
export const LABEL_PRIORITIES = Object.freeze([
  [0, "text.signal-level-label"],
  [1, ".smc-overlay text.hint-label.key-level"],
  [2, ".signal-profile-labels text"],
  [3, ".smc-overlay text.hint-label.auto-fib-level, .smc-overlay text.hint-label.auto-fib-zone"],
  [4, ".smc-overlay g.wyckoff-tag, .smc-overlay text.smc-label, .smc-overlay text.hint-label.wyckoff-range, .smc-overlay text.hint-label.wyckoff-phase"],
].map(Object.freeze));
export function yieldOverlappingLabels(svg) {
  const nodes = [];
  const rects = [];
  for (const [priority, selector] of LABEL_PRIORITIES) {
    for (const node of svg.querySelectorAll(selector)) {
      let box = null;
      try { box = node.getBBox(); } catch { box = null; }
      if (!box || !(box.width > 0)) continue;
      nodes.push(node);
      rects.push({ priority, x: box.x, y: box.y, width: box.width, height: box.height });
    }
  }
  const hidden = labelsToHide(rects);
  for (const index of hidden) nodes[index].classList.add("label-yielded");
  svg.dataset.labelsYielded = String(hidden.length);
  return hidden.length;
}
