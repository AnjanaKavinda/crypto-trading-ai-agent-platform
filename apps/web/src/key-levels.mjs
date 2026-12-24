// #516 Key levels (signal engine) overlay (owner-answer:key-levels-design).
// Lines and labels from GET /api/research/practice-signals/levels only (#790):
// never recomputed in the browser. Fails closed: a stale, failed or "engine not
// run" response draws nothing and says why; a level the endpoint leaves out is not
// drawn and the legend says why. Display only: never a signal, stars, the track
// record or a decision.

export const KEY_LEVELS_KEY = "spot-research.key-levels.v1";
export const KEY_LEVELS_ROW = "key-levels";

// [name, short, label words] — the endpoint's level names. Labels say "prior-day" /
// "prior-week" so they are not confused with the Volume Profile's POC / VAH / VAL.
export const KEY_LEVELS = Object.freeze([
  ["prior_day_high", "PDH", "prior-day high"], ["prior_day_low", "PDL", "prior-day low"],
  ["prior_day_poc", "PD POC", "prior-day POC"], ["prior_day_vah", "PD VAH", "prior-day VAH"], ["prior_day_val", "PD VAL", "prior-day VAL"],
  ["hours48_high", "48H H", "48-hour high"], ["hours48_low", "48H L", "48-hour low"],
  ["prior_week_high", "PWH", "prior-week high"], ["prior_week_low", "PWL", "prior-week low"],
  ["prior_week_poc", "PW POC", "prior-week POC"], ["prior_week_vah", "PW VAH", "prior-week VAH"], ["prior_week_val", "PW VAL", "prior-week VAL"],
  ["today_high", "T H", "today forming high"], ["today_low", "T L", "today forming low"], ["today_poc", "T POC", "today forming POC"],
].map(Object.freeze));
const NAMES = KEY_LEVELS.map(([name]) => name);
const byName = Object.fromEntries(KEY_LEVELS.map(([name, short, words]) => [name, { short, words }]));

export const KEY_LEVEL_PRESETS = Object.freeze([
  ["All", "All"],
  ["Prior week", "Prior week only — targets and strength bonus"],
  ["Triggers", "Trigger levels only — prior day + 48-hour"],
  ["Custom", "Custom"],
].map(Object.freeze));
const PRESET_NAMES = Object.freeze({
  All: NAMES,
  "Prior week": NAMES.filter((name) => name.startsWith("prior_week")),
  Triggers: NAMES.filter((name) => name.startsWith("prior_day") || name.startsWith("hours48")),
});
export const DEFAULT_KEY_LEVELS = Object.freeze({ preset: "All", custom: Object.freeze([...NAMES]) });

export function loadKeyLevels(storage) {
  let raw = null;
  try { raw = JSON.parse(storage?.getItem(KEY_LEVELS_KEY) ?? "null"); } catch { raw = null; }
  const r = raw && typeof raw === "object" ? raw : {};
  return {
    preset: KEY_LEVEL_PRESETS.some(([value]) => value === r.preset) ? r.preset : DEFAULT_KEY_LEVELS.preset,
    custom: Array.isArray(r.custom) ? NAMES.filter((name) => r.custom.includes(name)) : [...NAMES],
  };
}
export function saveKeyLevels(storage, settings) {
  try { storage?.setItem(KEY_LEVELS_KEY, JSON.stringify(settings)); } catch { /* storage blocked: this session keeps it */ }
}
export const chosenLevels = (settings) => new Set(settings?.preset === "Custom" ? settings.custom : PRESET_NAMES[settings?.preset] ?? NAMES);
export const presetText = (settings) => KEY_LEVEL_PRESETS.find(([value]) => value === settings?.preset)?.[0] ?? "All";

const PRICE = /^\d{1,15}(?:\.\d{1,12})?$/;
const plainTime = (iso) => (typeof iso === "string" ? iso.replace("T", " ").replace(/:\d\d(\.\d+)?Z$/, " UTC") : "—");
const setupsText = (uses) => (Array.isArray(uses) ? uses : [])
  .map((use) => `${use.setup}${Array.isArray(use.sides) && use.sides.length === 1 ? ` (${use.sides[0]})` : ""}`).join(", ");

// The role words of a level: trigger / target / bonus (today forming: info only).
export function roleText(level) {
  if (level.group === "today_forming") return "info only";
  const used = level.used_by ?? {};
  return [used.trigger?.length ? "trigger" : null, used.target?.length ? "target" : null, used.second_level?.length ? "bonus" : null].filter(Boolean).join(" · ") || "—";
}

// What the chart draws for one coin: { shapes, prices, legend, reason, leftOut }.
// `shape` = the Auto Fib "level" kind (#780 gap rule, crowded labels skipped, lines always drawn),
// with a hover title. `from` is the first candle's close time (or today's UTC start).
// `startAt(iso)`: the close time of the first candle that opens at or after a UTC time (today's start).
export function keyLevelsView(body, coin, settings, { firstTime, lastTime, startAt = () => null, error = null } = {}) {
  const none = (reason) => ({ shapes: [], prices: [], reason, leftOut: [], legend: `not drawn: ${reason}` });
  if (error) return none(error);
  if (!body) return none("reading the signal engine's levels…");
  const item = Array.isArray(body.items) ? body.items.find((entry) => entry?.coin === coin) : null;
  if (!item) return none(`${coin} is not evaluated by the signal engine`);
  const chosen = chosenLevels(settings);
  const leftOut = [];
  const shapes = [];
  const prices = [];
  const add = (level, from) => {
    if (!chosen.has(level.name) || !byName[level.name] || !PRICE.test(String(level.price ?? ""))) return;
    const { short, words } = byName[level.name];
    const price = Number(level.price);
    const role = roleText(level);
    const used = level.used_by ?? {};
    const period = level.period ?? {};
    const title = [
      `${short} — ${level.label ?? words} ${level.price} (${role})`,
      level.calculation ?? "",
      `UTC period: ${plainTime(period.start)} to ${plainTime(period.end)}`,
      level.group === "today_forming"
        ? "Still forming — information only, never used by signals."
        : [used.trigger?.length ? `Trigger for ${setupsText(used.trigger)}` : null, used.second_level?.length ? `strength bonus (second level) for ${setupsText(used.second_level)}` : null, used.target?.length ? `target for ${setupsText(used.target)}` : null].filter(Boolean).join("; ") + ".",
      level.group === "hours48" ? `As of the latest 15m close (${plainTime(body.as_of)}). ${body.note ?? ""}`.trim() : null,
      "Signal engine levels — display only, not a signal.",
    ].filter(Boolean).join("\n");
    const group = level.group === "today_forming" ? "today" : level.group;
    shapes.push({ kind: "level", from, to: lastTime, price, className: `key-level key-level-${group} key-level-${level.name.split("_").at(-1)}`, label: `${short} ${words}`, short, suffix: role, title });
    prices.push(price);
  };
  const status = item.status === "CURRENT";
  if (status) for (const level of item.levels ?? []) add(level, firstTime);
  for (const level of item.left_out ?? []) if (chosen.has(level.name)) leftOut.push(`${byName[level.name]?.short ?? level.name}: ${level.reason ?? "left out"}`);
  const forming = item.today_forming ?? {};
  if (forming.status === "FORMING") {
    for (const level of forming.levels ?? []) add(level, startAt(level.period?.start) ?? firstTime);
  } else if (NAMES.filter((name) => name.startsWith("today_")).some((name) => chosen.has(name)) && forming.reason) {
    leftOut.push(`today forming: ${forming.reason}`);
  }
  if (!status && !shapes.length) return { ...none(item.reason ?? "no current levels"), leftOut };
  const parts = [`${presetText(settings)} · signal engine${body.as_of ? `, as of ${plainTime(body.as_of)}` : ""}${status ? "" : ` · not drawn: ${item.reason ?? "no current levels"}`}`];
  if (leftOut.length) parts.push(`left out — ${leftOut.join("; ")}`);
  return { shapes, prices, reason: status ? null : item.reason ?? null, leftOut, legend: parts.join(" · ") };
}

// #516 chart hover: two levels too close for two labels above their lines. `placed`: the
// key-level labels already drawn above ({ line, y }); `dropped`: the lines left without one;
// `others`: other right-end label baselines. A dropped name goes below its own line; if the
// level under it holds that spot, that label moves below and the dropped one goes above.
// Returns [{ index of dropped, y, move: { index of placed, y } | null }]; no room: left out (hover the line).
export function placeCloseLabels(placed, dropped, others, { gap, below, above, bottom }) {
  const spots = placed.map((label) => ({ ...label }));
  const taken = [...others];
  const free = (y, except = null) => y <= bottom && ![...spots.filter((spot) => spot !== except).map((spot) => spot.y), ...taken].some((other) => Math.abs(other - y) < gap);
  const out = [];
  for (const [index, line] of dropped.entries()) {
    if (free(line + below)) { taken.push(line + below); out.push({ index, y: line + below, move: null }); continue; }
    const swap = spots.find((spot) => spot.line >= line && spot.y === spot.line - above && free(line - above, spot) && free(spot.line + below, spot) && spot.line + below - (line - above) >= gap);
    if (!swap) continue;
    swap.y = swap.line + below;
    taken.push(line - above);
    out.push({ index, y: line - above, move: { index: spots.indexOf(swap), y: swap.y } });
  }
  return out;
}

// #516 polish: key-level labels never sit on the selected signal's box or badge
// (the signal-levels rule). A label that would overlap them ends before the box
// instead; if it does not fit there (or would cover a signal-level label) it is
// skipped. Lines are left as drawn and may still cross the box.
// `areas`: the box's and badge's rects; `labels`: the key-level label nodes;
// `others`: label nodes already placed (signal levels). Returns how many were skipped.
export function keyLabelsClearOfBox(areas, labels, others = [], gap = 6) {
  const boxes = [...areas].map((n) => ({ x: Number(n.getAttribute("x")), y: Number(n.getAttribute("y")), width: Number(n.getAttribute("width")), height: Number(n.getAttribute("height")) }))
    .filter((r) => [r.x, r.y, r.width, r.height].every(Number.isFinite));
  if (!boxes.length) return 0;
  const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  const left = Math.min(...boxes.map((r) => r.x)) - gap;
  const placed = [...others].map((n) => n.getBBox());
  let skipped = 0;
  for (const label of labels) {
    const at = label.getBBox();
    if (!boxes.some((r) => hit(at, r))) continue;
    const moved = { x: left - at.width, y: at.y, width: at.width, height: at.height };
    if (moved.x < 0 || placed.some((r) => hit(moved, r))) { label.remove(); skipped += 1; continue; }
    label.setAttribute("x", String(left));
    label.classList.add("key-level-moved");
    placed.push(moved);
  }
  return skipped;
}
