// #516 Signal profile: auto FRVP around a signal (owner-answer:signal-profile-design).
// A candle-volume profile over the range from the latest confirmed swing on the
// far side of the setup level to the signal candle, with POC / VAH / VAL and
// high- and low-volume zones, worked out in the browser from the validated
// candles on screen. Display only: nothing here changes a signal, its rules,
// stars, outcome, the track record or a decision.
//
// Rules (also in PROFILE_RULES, the tooltip):
// - Range: the latest swing from swingPoints (the same swing rule as Auto
//   Fibonacci / SMC, no new swing logic) on the far side of the setup level —
//   a swing high above it for a LONG, a swing low below it for a SHORT —
//   confirmed by the signal candle, to the signal candle.
// - Profile: candleVolumeProfile (each candle's volume at its typical price),
//   PROFILE_ROWS rows; value area = the 70% of volume grown from the POC.
// - High-volume zones: the rows in the top 20% by volume (ZONE_SHARE of the rows),
//   counting only rows with volume > 0 (an empty row is never a high-volume zone).
// - Low-volume zones: the rows in the bottom 20% by volume that lie between two
//   high-volume areas (a high-volume row below and one above).
// - Adjacent rows of the same kind are merged into one zone. Ties in volume
//   are broken by the lower row first, so the result is deterministic.
// - Minimum for zones: at least MIN_ZONE_CANDLES candles in the range and at least
//   MIN_ZONE_ROWS rows with volume > 0. A shorter range shows POC / VAH / VAL only,
//   and the card says "range too short for zones".
// - #516 owner-answer:signal-profile-range: the swing-to-signal range is kept between
//   two limits, user settings remembered in this browser (defaults 48 hours and 1 week,
//   matching the engine's 48-hour and prior-week levels): shorter than the last 48 hours
//   before the signal → extended back to 48 hours (to the first loaded candle if fewer
//   are on screen); longer than one week → only the last week before the signal. The
//   card says which applied ("range extended to 48 hours" / "range limited to the last
//   week"), or nothing for the natural range. The zone minimums above stay.
import { candleVolumeProfile } from "./chart-series.mjs";
import { swingPoints } from "./indicator-studies.mjs";
import { localTime } from "./freshness.mjs";

export const PROFILE_ROWS = 40;
export const VALUE_AREA = 0.7;
export const ZONE_SHARE = 0.2;
export const SWING_WIDTH = 2;
export const MIN_ZONE_CANDLES = 10;
export const MIN_ZONE_ROWS = 10;
export const ZONES_TOO_SHORT = "range too short for zones";
const HOUR = 3_600_000;
// The settings' choices (hours) and how the card names them; defaults 48 hours and 1 week.
export const RANGE_MIN_HOURS = Object.freeze([24, 48, 72, 96]);
export const RANGE_MAX_HOURS = Object.freeze([72, 168, 336]);
export const RANGE_DEFAULTS = Object.freeze({ minHours: 48, maxHours: 168 });
export const minText = (hours) => `${hours} hours`;
export const maxText = (hours) => ({ 72: "3 days", 168: "week", 336: "2 weeks" })[hours] ?? `${hours} hours`;
// The saved settings as limits (unknown values fall back to the defaults; the minimum never exceeds the maximum).
export function profileLimits(settings) {
  const maxHours = RANGE_MAX_HOURS.includes(settings?.profileMaxHours) ? settings.profileMaxHours : RANGE_DEFAULTS.maxHours;
  const minHours = Math.min(maxHours, RANGE_MIN_HOURS.includes(settings?.profileMinHours) ? settings.profileMinHours : RANGE_DEFAULTS.minHours);
  return { minHours, maxHours };
}
export const PROFILE_RULES = "Signal profile (auto FRVP, candle volume): from the latest confirmed swing on the far side of the setup level (same swing rule as Auto Fibonacci / SMC) to the signal candle; "
  + `each candle's volume at its typical price, ${PROFILE_ROWS} rows. Value area 70% around the POC. High-volume zones: rows with volume in the top 20% by volume; `
  + "low-volume zones: rows in the bottom 20% lying between two high-volume areas; adjacent rows merged. "
  + `The range is kept between the two limits in the menu (default: at least the last 48 hours, at most the last week before the signal). Zones need at least ${MIN_ZONE_CANDLES} candles and ${MIN_ZONE_ROWS} rows with volume. Display only: not a signal rule, not used in stars.`;
export const PROFILE_LEGEND = "high volume = accepted price, stalls/targets · low volume = rejected price, fast moves or sharp turns at the edge";
export const PROFILE_NOTE = "Information only: not a signal rule, not used in stars; levels from the candles on screen (candle-volume profile).";

const price = (text) => (typeof text === "string" && /^\d+(\.\d+)?$/.test(text) ? Number(text) : null);

// The profile for one signal from validated candles ({ source: { open_time }, values }).
// Returns { ok: true, from, to, swing, profile, zones, rowSize, decimals } or { ok: false, reason }.
export function signalProfile(candles, signal, timeframeMs, limits = RANGE_DEFAULTS) {
  const entry = price(signal?.plan?.entry);
  const level = price(signal?.level?.price) ?? entry;
  if (level === null || !(timeframeMs > 0)) return { ok: false, reason: "This signal has no stored setup level." };
  const signalOpen = Date.parse(signal.candle_close_time) - timeframeMs;
  const to = (candles ?? []).findIndex(({ source }) => Date.parse(source.open_time) === signalOpen);
  if (to < 0) return { ok: false, reason: "The signal's candle is not in the candles on screen." };
  const long = signal.side !== "SHORT";
  // swingPoints over the candles up to the signal candle: every swing found is confirmed by then.
  const swing = swingPoints(candles.slice(0, to + 1), SWING_WIDTH)
    .filter((s) => (long ? s.type === "high" && s.price > level : s.type === "low" && s.price < level))
    .at(-1);
  if (!swing) return { ok: false, reason: `No confirmed swing ${long ? "high above" : "low below"} the setup level in the candles on screen.` };
  // The limits, measured back from the signal candle's close.
  const close = signalOpen + timeframeMs;
  const { minHours, maxHours } = profileLimits({ profileMinHours: limits.minHours, profileMaxHours: limits.maxHours });
  const openAt = (index) => Date.parse(candles[index].source.open_time);
  const firstFrom = (startMs) => { const index = candles.findIndex(({ source }) => Date.parse(source.open_time) >= startMs); return index < 0 || index > to ? to : index; };
  let from = swing.index;
  let applied = null;
  if (close - openAt(from) < minHours * HOUR) { from = firstFrom(close - minHours * HOUR); applied = "extended"; }
  else if (close - openAt(from) > maxHours * HOUR) { from = firstFrom(close - maxHours * HOUR); applied = "limited"; }
  // "only N hours loaded" only when the candles on screen start inside the limit (none earlier is loaded).
  const short = applied === "extended" && from === 0 && openAt(from) > close - minHours * HOUR ? Math.round((close - openAt(from)) / HOUR) : null;
  const profile = candleVolumeProfile(candles.slice(from, to + 1), { rows: PROFILE_ROWS, valueArea: VALUE_AREA });
  if (!profile) return { ok: false, reason: "No usable volume in the profile range." };
  // Prices are shown with the most decimals of the signal's own prices, and enough to tell one profile row from the next.
  const rowSize = profile.bins[0].upper - profile.bins[0].lower;
  const stored = [signal.plan.entry, signal.plan.stop, signal.plan.target, signal.level?.price].filter((text) => price(text) !== null).map((text) => (text.split(".")[1] ?? "").length);
  const decimals = Math.min(8, Math.max(...stored, Math.ceil(-Math.log10(rowSize)) + 1));
  const zones = to - from + 1 >= MIN_ZONE_CANDLES ? profileZones(profile) : null;
  return { ok: true, from, to, swing, profile, zones: zones ?? [], zonesTooShort: zones === null, rowSize, decimals,
    applied, minHours, maxHours, loadedHours: short, fromTime: candles[from].source.open_time,
    swingTime: candles[swing.index].source.open_time, signalTime: candles[to].source.open_time };
}

// High- and low-volume zones (see the rules at the top), lowest price first; null when
// fewer than minRows rows have volume (too short a range for zones).
export function profileZones(profile, { minRows = MIN_ZONE_ROWS } = {}) {
  const bins = profile.bins;
  const count = Math.max(1, Math.round(bins.length * ZONE_SHARE));
  const ranked = bins.map((bin, index) => ({ volume: bin.volume, index }));
  if (ranked.filter((row) => row.volume > 0).length < minRows) return null;
  const high = new Set(ranked.filter((row) => row.volume > 0).sort((a, b) => b.volume - a.volume || a.index - b.index).slice(0, count).map((row) => row.index));
  const highRows = [...high];
  const low = new Set([...ranked].sort((a, b) => a.volume - b.volume || a.index - b.index).slice(0, count).map((row) => row.index)
    .filter((index) => !high.has(index) && highRows.some((h) => h < index) && highRows.some((h) => h > index)));
  const zones = [];
  for (let index = 0; index < bins.length; index += 1) {
    const kind = high.has(index) ? "high" : low.has(index) ? "low" : null;
    const last = zones.at(-1);
    if (!kind) continue;
    if (last && last.kind === kind && last.toRow === index - 1) { last.upper = bins[index].upper; last.toRow = index; } else zones.push({ kind, lower: bins[index].lower, upper: bins[index].upper, fromRow: index, toRow: index });
  }
  return zones.map(({ kind, lower, upper }) => ({ kind, lower, upper }));
}

export const formatProfilePrice = (value, decimals) => value.toFixed(Math.min(8, decimals));
const ZONE_NAME = { high: "high-volume zone", low: "low-volume zone" };
const ZONE_MEANS = { high: "price often stalls or settles here", low: "price often moves fast here" };

// Where one price sits, in plain words: against the value area, then a zone it is
// inside, or at the edge of (within one profile row of it).
export function whereIs(value, sp) {
  const { profile, zones, rowSize, decimals } = sp;
  const f = (v) => formatProfilePrice(v, decimals);
  const area = value > profile.vah ? "above VAH: outside the value area" : value < profile.val ? "below VAL: outside the value area" : "inside the value area";
  const inside = zones.find((zone) => value >= zone.lower && value <= zone.upper);
  const near = inside ? null : zones.map((zone) => ({ zone, gap: Math.min(Math.abs(value - zone.lower), Math.abs(value - zone.upper)) }))
    .filter((item) => item.gap <= rowSize).sort((a, b) => a.gap - b.gap)[0]?.zone ?? null;
  const zone = inside ?? near;
  if (!zone) return { text: area, zone: null };
  const range = `${f(zone.lower)}–${f(zone.upper)}`;
  const words = inside
    ? `inside a ${ZONE_NAME[zone.kind]} (${range}): ${ZONE_MEANS[zone.kind]}`
    : `at the edge of a ${ZONE_NAME[zone.kind]} (${range}): ${zone.kind === "low" ? "price often moves fast here or turns at the edge" : ZONE_MEANS.high}`;
  return { text: `${area} · ${words}`, zone: zone.kind };
}

// The card rows: entry, stop, target and each level in the way.
export function profileRows(signal, sp, levelName = (name) => name) {
  const plan = signal.plan ?? {};
  const rows = [
    ["Entry", plan.entry], ["Stop", plan.stop], ["Target", plan.target],
    ...(Array.isArray(plan.levels_in_the_way) ? plan.levels_in_the_way : []).map((level) => [`In the way · ${levelName(level?.name)}`, level?.price]),
  ];
  return rows.map(([role, text]) => ({ role, price: text, value: price(text) })).filter((row) => row.value !== null)
    .map((row) => ({ ...row, ...whereIs(row.value, sp) }));
}

// Which limit applied, in the card's words (nothing for the natural range).
export function rangeNote(sp) {
  if (sp.applied === "extended") return ` · range extended to ${minText(sp.minHours)}${sp.loadedHours !== null ? ` (only ${sp.loadedHours} hours loaded)` : ""}`;
  if (sp.applied === "limited") return ` · range limited to the last ${maxText(sp.maxHours)}`;
  return "";
}
export function profileRangeText(sp, now = Date.now()) {
  const f = (v) => formatProfilePrice(v, sp.decimals);
  return `Range: swing ${sp.swing.type} ${localTime(sp.swingTime, now)} → signal candle ${localTime(sp.signalTime, now)} (Colombo)${rangeNote(sp)} · POC ${f(sp.profile.pocLine)} · VAH ${f(sp.profile.vah)} · VAL ${f(sp.profile.val)}${sp.zonesTooShort ? ` · ${ZONES_TOO_SHORT}` : ""}`;
}

// ---- the chart ----
// g: { svgNode, clipUrl, priceY, xOfIndex, spacing, plotRight, textRight, labelScale }.
// Shapes go under the candles (with the practice boxes); labels go on the overlay and
// never cover the price-axis tags (they end at textRight), any practice box or badge,
// or the TARGET / STOP / ENTRY (and in-the-way) level labels: each label tries the
// right edge, then just left of the signal's box; if both are taken it is skipped
// (its line or zone stays).
export function drawSignalProfile(svg, under, signal, sp, g) {
  const yOf = (value) => { const y = g.priceY(value); return y === null || !Number.isFinite(y) ? null : y; };
  const xLeft = g.xOfIndex(sp.from);
  const xSignal = g.xOfIndex(sp.to);
  if (![xLeft, xSignal].every(Number.isFinite)) return null;
  const left = xLeft - g.spacing / 2;
  const span = Math.max(g.spacing, xSignal + g.spacing / 2 - left);
  const zonesLayer = [...(under?.querySelectorAll(".practice-under .practice-zones") ?? [])].at(-1);
  const shapes = g.svgNode("g", { class: "signal-profile-shapes", "data-signal-id": signal.signal_id, "data-from": sp.from, "data-to": sp.to });
  const title = g.svgNode("title");
  title.textContent = PROFILE_RULES;
  const top = yOf(sp.profile.bins.at(-1).upper);
  const bottom = yOf(sp.profile.bins[0].lower);
  if (top !== null && bottom !== null) shapes.append(g.svgNode("rect", { x: left, y: Math.min(top, bottom), width: span, height: Math.abs(bottom - top), class: "signal-profile-range" }));
  shapes.append(title);
  const widest = Math.max(...sp.profile.bins.map((bin) => bin.volume));
  for (const bin of sp.profile.bins) {
    const a = yOf(bin.upper);
    const b = yOf(bin.lower);
    if (a === null || b === null || !(bin.volume > 0)) continue;
    shapes.append(g.svgNode("rect", { x: left, y: Math.min(a, b), width: (bin.volume / widest) * span * 0.6, height: Math.max(1, Math.abs(b - a) - 1),
      class: `signal-profile-bin${bin.inValueArea ? " is-value-area" : ""}${bin.poc ? " is-poc" : ""}` }));
  }
  const f = (v) => formatProfilePrice(v, sp.decimals);
  const labels = [];
  for (const zone of sp.zones) {
    const a = yOf(zone.upper);
    const b = yOf(zone.lower);
    if (a === null || b === null) continue;
    shapes.append(g.svgNode("rect", { x: left, y: Math.min(a, b), width: Math.max(0, g.plotRight - left), height: Math.max(1, Math.abs(b - a)), class: `signal-profile-zone signal-profile-zone-${zone.kind}` }));
    labels.push({ kind: zone.kind, y: (a + b) / 2 + 3.5, text: `${ZONE_NAME[zone.kind]} ${f(zone.lower)}–${f(zone.upper)}`, order: zone.kind === "high" ? 3 : 4 });
  }
  for (const [name, value, order] of [["POC", sp.profile.pocLine, 0], ["VAH", sp.profile.vah, 1], ["VAL", sp.profile.val, 2]]) {
    const y = yOf(value);
    if (y === null) continue;
    shapes.append(g.svgNode("line", { x1: left, x2: g.plotRight, y1: y, y2: y, class: `signal-profile-line signal-profile-${name.toLowerCase()}` }));
    labels.push({ kind: name.toLowerCase(), y: y - 3, text: `${name} ${f(value)} (signal profile)`, order });
  }
  if (zonesLayer) zonesLayer.insertBefore(shapes, zonesLayer.firstChild); else svg.insertBefore(shapes, svg.firstChild?.nextSibling ?? null);

  // Labels: the protected areas are the practice boxes and badges and the signal-level labels.
  const group = g.svgNode("g", { class: "signal-profile-labels", "data-signal-id": signal.signal_id, "clip-path": g.clipUrl });
  svg.append(group);
  const rect = (node) => { const b = node.getBBox?.(); return b && b.width > 0 ? { x: b.x, y: b.y, width: b.width, height: b.height } : null; };
  const attr = (node) => ({ x: Number(node.getAttribute("x")), y: Number(node.getAttribute("y")), width: Number(node.getAttribute("width")), height: Number(node.getAttribute("height")) });
  const boxRects = [...(under?.querySelectorAll(".practice-box rect") ?? []), ...svg.querySelectorAll(".practice-badge rect")].map(attr).filter((r) => r.width > 0);
  const taken = [...boxRects, ...[...svg.querySelectorAll("text.signal-level-label")].map(rect).filter(Boolean)];
  const signalBoxes = [...(under?.querySelectorAll(`.practice-box[data-signal-id="${signal.signal_id}"] rect`) ?? []), ...svg.querySelectorAll(`.practice-badge[data-signal-id="${signal.signal_id}"] rect`)].map(attr);
  const boxLeft = Math.min(g.textRight, ...signalBoxes.map((r) => r.x)) - 6;
  const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  let hidden = 0;
  for (const label of labels.sort((a, b) => a.order - b.order)) {
    const text = g.svgNode("text", { y: label.y, "text-anchor": "end", class: `signal-profile-label signal-profile-label-${label.kind}` });
    text.textContent = label.text;
    const tip = g.svgNode("title");
    tip.textContent = PROFILE_RULES;
    text.append(tip);
    group.append(text);
    const placed = [g.textRight - 4, boxLeft].find((x) => {
      text.setAttribute("x", String(x));
      const box = rect(text);
      return box && box.x >= 0 && box.x + box.width <= g.textRight && !taken.some((other) => hit(box, other));
    });
    if (placed === undefined) { text.remove(); hidden += 1; continue; }
    taken.push(rect(text));
  }
  group.dataset.hidden = String(hidden);
  return group;
}
