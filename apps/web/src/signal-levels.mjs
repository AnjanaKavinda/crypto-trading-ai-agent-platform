// #516 Signal levels on the chart (owner-answer:signal-levels-design): the
// selected practice signal's own stored levels — target, each level in the way,
// entry (setup level) and stop — each named by its source, with R, % move and
// the profit if price reaches it after costs. Display only: nothing is
// recomputed from candles, and nothing here changes a signal, its stars, the
// track record or a decision. Exact decimal arithmetic on scaled BigInts.
import { futuresSizing } from "./futures-sizing.mjs";
import { isActive, isS4 } from "./practice-signals.mjs";

// Short names of the v1 levels (practice_signals/rules.py LEVEL_NAMES keys).
export const LEVEL_SHORT = Object.freeze({
  prior_day_high: "prior-day high", prior_day_low: "prior-day low", prior_day_poc: "prior-day POC",
  prior_day_vah: "prior-day VAH", prior_day_val: "prior-day VAL",
  hours48_high: "48h high", hours48_low: "48h low",
  prior_week_high: "last week's high", prior_week_low: "last week's low", prior_week_poc: "last week's POC",
  prior_week_vah: "last week's VAH", prior_week_val: "last week's VAL",
});
// An unknown key is shown as served (underscores as spaces), never guessed.
export const levelSource = (name) => LEVEL_SHORT[name] ?? (typeof name === "string" && /^[a-z0-9_]{1,40}$/.test(name) ? name.replaceAll("_", " ") : "—");
// #516: a stored prior-day / prior-week level is the one known when the signal
// formed; after a day or week rollover the Key levels overlay shows a newer one.
export const atSignalTime = (name) => typeof name === "string" && /^prior_(day|week)_/.test(name);

export const LEVELS_FOOTNOTE = "* profit if price reaches the level, after costs (0.16% round trip; 0.20% altcoins, per v1); funding not included. Leverage changes the margin, not the profit.";
export const LEVELS_WHY = "Why this target: the nearest level giving at least 1.5R; nearer levels are 'in the way'. Profit if reached is not a forecast.";

const DIGITS = 18;
export const SCALE = 10n ** BigInt(DIGITS);
const PRICE = /^(?:0|[1-9]\d{0,14})(?:\.\d+)?$/;
export function exact(text) {
  if (typeof text !== "string" || !PRICE.test(text)) return null;
  const [whole, fraction = ""] = text.split(".");
  return BigInt(whole) * SCALE + BigInt(fraction.slice(0, DIGITS).padEnd(DIGITS, "0"));
}
// value / SCALE rounded half away from zero to `places` decimals, as text.
export function fixed(value, places) {
  const unit = 10n ** BigInt(DIGITS - places);
  const negative = value < 0n;
  const rounded = ((negative ? -value : value) + unit / 2n) / unit;
  const text = rounded.toString().padStart(places + 1, "0");
  const body = places ? `${text.slice(0, -places)}.${text.slice(-places)}` : text;
  return `${negative && rounded !== 0n ? "-" : ""}${body}`;
}
const signed = (text) => (text.startsWith("-") ? text.replace("-", "−") : `+${text}`);
export const ratio = (a, b) => (a * SCALE) / b; // a / b, scaled

// The signal whose levels the chart draws (at most one): the selected one if it
// is on this chart, else the newest active signal on this chart.
export function levelsSignal(shown, selectedId) {
  const usable = (shown ?? []).filter((signal) => !isS4(signal) && exact(signal?.plan?.target) !== null && exact(signal?.plan?.entry) !== null && exact(signal?.plan?.stop) !== null);
  return usable.find((signal) => signal.signal_id === selectedId)
    ?? usable.filter(isActive).sort((a, b) => Date.parse(b.candle_close_time) - Date.parse(a.candle_close_time))[0] ?? null;
}

// Rows (Level, Source, Price, R, Move, USDT*), the sizing line and the R ticks.
// settings: { account, risk, leverage, maintenance } as saved in this browser.
export function signalLevels(signal, settings) {
  const plan = signal?.plan ?? {};
  const entry = exact(plan.entry);
  const stop = exact(plan.stop);
  const target = exact(plan.target);
  const sign = signal?.side === "SHORT" ? -1n : 1n;
  const riskGap = entry !== null && stop !== null ? sign * (entry - stop) : 0n;
  if (target === null || riskGap <= 0n || sign * (target - entry) <= 0n) return null;
  const futures = signal.market === "usdm";
  const sizing = futuresSizing({
    account: settings?.account, riskPct: settings?.risk, leverage: futures ? settings?.leverage ?? "1" : "1",
    side: sign > 0n ? "long" : "short", entry: plan.entry, stop: plan.stop,
    maintenancePct: futures && settings?.maintenance ? settings.maintenance : null,
  });
  const quantity = sizing.ok ? exact(sizing.quantity) : null;
  const cost = exact(signal.costs?.round_trip_percent ?? "");
  // Profit if price reaches `price`: quantity × move − round-trip cost on the entry notional.
  const usdt = (price) => (quantity === null || cost === null ? null
    : (quantity * sign * (price - entry)) / SCALE - (((quantity * entry) / SCALE) * cost) / (100n * SCALE));
  const row = (role, source, priceText, className, name = null) => {
    const price = exact(priceText);
    if (price === null) return null;
    const move = sign * (price - entry);
    const atEntry = role === "Entry";
    const profit = atEntry ? null : usdt(price);
    return {
      role, source, price: priceText, className, atSignalTime: atSignalTime(name),
      value: Number(priceText),
      r: atEntry ? "0" : `${signed(fixed(ratio(move, riskGap), 1))}R`,
      move: atEntry ? "—" : `${signed(fixed(ratio(move, entry) * 100n, 1))}%`,
      usdt: atEntry || profit === null ? "—" : signed(fixed(profit, 1)),
    };
  };
  const extreme = sign > 0n ? "low" : "high";
  const rows = [
    row("Target", levelSource(plan.target_level), plan.target, "target", plan.target_level),
    ...(Array.isArray(plan.levels_in_the_way) ? plan.levels_in_the_way : [])
      .map((level) => row("In the way", levelSource(level?.name), level?.price, "way", level?.name))
      .sort((a, b) => (a && b ? Math.abs(b.value - Number(plan.entry)) - Math.abs(a.value - Number(plan.entry)) : 0)),
    row("Entry", `setup level: ${levelSource(signal.level?.name)}`, plan.entry, "entry", signal.level?.name),
    row("Stop", `beyond the setup's ${extreme}`, plan.stop, "stop"),
  ].filter(Boolean);
  // 1R / 2R / 3R, only those up to the target.
  const ticks = [1n, 2n, 3n].filter((k) => k * riskGap <= sign * (target - entry))
    .map((k) => ({ label: `${k}R`, value: Number(fixed(entry + sign * k * riskGap, 8)) }));
  return { rows, ticks, sizing, futures };
}

// The sizing line in words: risk, position, margin and the liquidation estimate.
export function sizingWords(view) {
  const z = view?.sizing;
  if (!z?.ok) return { text: z?.reason ?? "Sizing not available.", warn: false };
  const base = `→ risk ${z.riskAmount} USDT · position ${z.notional} USDT${view.futures ? ` · margin ${z.margin} USDT (${z.leverage} isolated)` : " · Spot: no leverage"}${z.capped ? " · capped at account × leverage" : ""}`;
  if (!view.futures) return { text: base, warn: false };
  if (z.liquidationPrice === null) return { text: `${base} · liquidation: enter the maintenance-margin rate (%) from the exchange's tier table`, warn: false };
  return z.liquidationBeforeStop
    ? { text: `${base} · liquidation ≈ ${z.liquidationPrice} comes BEFORE the stop: lower the leverage`, warn: true }
    : { text: `${base} · liquidation ≈ ${z.liquidationPrice} ✓ beyond the stop`, warn: false };
}

// A level label, full (step 0) or shortened in steps: 1 drops the % move, 2 the
// source name, 3 shortens "(at signal time)" to "(signal)". The tooltip keeps the full text.
export function labelText(row, step = 0) {
  const role = row.role === "In the way" ? "in the way" : row.role.toUpperCase();
  const at = row.atSignalTime ? (step >= 3 ? " (signal)" : " (at signal time)") : "";
  const head = step >= 2 ? `${role} ${row.price}${at}` : `${role} · ${row.source} ${row.price}${at}`;
  if (row.className === "entry") return head;
  return [head, row.r, step >= 1 ? null : row.move, row.usdt === "—" ? null : `${row.usdt} USDT`].filter(Boolean).join(" · ");
}

// The chart: lines under the canvas (with the boxes), labels at the left,
// ending before the signal's box and badge and left of the price-axis tags.
// `g` is the practice boxes' geometry; `boxes` the group drawPracticeBoxes returned.
export function drawSignalLevels(svg, under, signal, view, g, boxes) {
  const x1 = g.xOfTime(Date.parse(signal.candle_close_time) - g.timeframeMs);
  if (!view || x1 === null || !Number.isFinite(x1) || x1 >= g.plotRight) return null;
  const ended = signal.outcome?.at ? g.xOfTime(Date.parse(signal.outcome.at)) : null;
  const x2 = Math.min(g.plotRight, Math.max(x1 + Math.max(6, g.spacing), ended ?? g.plotRight));
  const badge = boxes?.querySelector(`.practice-badge[data-signal-id="${signal.signal_id}"] rect`);
  const leftOfBox = Math.min(x1, badge ? Number(badge.getAttribute("x")) : x1, g.textRight) - 6;
  const yOf = (value) => { const y = g.priceY(value); return y === null || !Number.isFinite(y) ? null : y; };
  const zones = [...(under?.querySelectorAll(".practice-under") ?? [])].at(-1);
  const lines = g.svgNode("g", { class: "signal-levels-lines", "data-signal-id": signal.signal_id, "clip-path": zones?.querySelector(".practice-zones")?.getAttribute("clip-path") ?? "" });
  const labels = g.svgNode("g", { class: "signal-levels", "data-signal-id": signal.signal_id, "clip-path": g.clipUrl });
  const yEntry = yOf(Number(signal.plan.entry));
  // #516 label size: Large (about +30%) scales the label widths and spacing.
  const k = g.labelScale ?? 1;
  const taken = [];
  let hidden = 0;
  // Priority: target, stop, entry, then the levels in the way.
  const order = { target: 0, stop: 1, entry: 2, way: 3 };
  for (const row of [...view.rows].sort((a, b) => order[a.className] - order[b.className])) {
    const y = yOf(row.value);
    if (y === null) { hidden += 1; continue; }
    lines.append(g.svgNode("line", { x1: 0, x2, y1: y, y2: y, class: `signal-level-line signal-level-${row.className}` }));
    const content = labelText(row, 0);
    const ly = yEntry !== null && y > yEntry ? y + 11 * k : y - 4; // outside the box: above a level over the entry, below one under it
    // #516 label priority: TARGET, STOP and ENTRY always draw, shortened in steps
    // until they fit before the box; a level in the way is shortened first and
    // skipped only if even its shortest form does not fit or is crowded.
    const must = row.className !== "way";
    const fits = (text) => 6 + text.length * 6.1 * k <= leftOfBox;
    const shown = [0, 1, 2, 3].map((step) => labelText(row, step)).find(fits) ?? (must ? labelText(row, 3) : null);
    if (shown === null || (!must && taken.some((other) => Math.abs(other - ly) < 12 * k))) { hidden += 1; continue; }
    taken.push(ly);
    const text = g.svgNode("text", { x: 6, y: ly, class: `signal-level-label signal-level-${row.className}${shown === content ? "" : " is-short"}`, "text-anchor": "start" });
    text.textContent = shown;
    const title = g.svgNode("title");
    title.textContent = `${content} — the signal's stored level; profit if reached after costs, not a forecast`;
    text.append(title);
    labels.append(text);
  }
  // 1R / 2R / 3R ticks on the box's right edge (left of the price-axis tags).
  const edge = Math.min(x2, g.textRight);
  for (const tick of view.ticks) {
    const y = yOf(tick.value);
    if (y === null) continue;
    labels.append(g.svgNode("line", { x1: edge - 6, x2: edge, y1: y, y2: y, class: "signal-level-tick" }));
    const text = g.svgNode("text", { x: edge - 8, y: y + 3.5 * k, class: "signal-level-tick-label", "text-anchor": "end" });
    text.textContent = tick.label;
    labels.append(text);
  }
  labels.dataset.hidden = String(hidden);
  zones?.append(lines);
  svg.append(labels);
  // #516 label priority: key-level, Auto Fib and Wyckoff labels yield to TARGET, STOP and ENTRY (their lines stay).
  const kept = [...labels.querySelectorAll("text.signal-level-target, text.signal-level-stop, text.signal-level-entry")].map((node) => node.getBBox?.()).filter(Boolean);
  const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  let yielded = 0;
  for (const node of svg.querySelectorAll(".smc-overlay text.hint-label, .smc-overlay g[data-hint]")) {
    const box = node.getBBox?.();
    if (box && kept.some((other) => hit(box, other))) { node.remove(); yielded += 1; }
  }
  labels.dataset.yielded = String(yielded);
  return labels;
}
