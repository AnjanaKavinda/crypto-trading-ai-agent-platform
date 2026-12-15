// Signal position boxes (#516 owner-answer:signal-boxes-design): one C-110
// signal's SIMULATED position from GET /api/signals/{id}/position (#733),
// drawn on the main chart and listed in the Signals panel. Only what the
// endpoint serves is drawn: entry at the backtest's fill, the strategy's own
// stop (or "no stop"), 1R/2R reference lines (never targets), the exit rule,
// the live rule-exit level, the trailed stop and the outcome. Anything the
// endpoint marks UNAVAILABLE is shown with its reason and nothing is drawn
// for it. BUY only: the engine has no short entries. No target box: no
// engine strategy defines a target. RESEARCH — not an order.
import { percentText } from "./signal-center-state.mjs";

const DECIMAL = /^-?(?:\d+(?:\.\d*)?|\.\d+)$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const STATUSES = new Set(["OPEN", "CLOSED", "AWAITING_ENTRY", "UNAVAILABLE"]);
const OUTCOME_TEXT = Object.freeze({ STOPPED: "stopped", EXITED_BY_RULE: "exited by rule", TIME_EXIT: "time exit" });
const MARKET_TEXT = Object.freeze({ spot: "Spot", usdm: "USDⓈ-M" });

const decimal = (value) => typeof value === "string" && DECIMAL.test(value) ? value : null;
const timeOk = (value) => typeof value === "string" && Number.isFinite(Date.parse(value));
const utc = (value) => timeOk(value) ? `${new Date(value).toISOString().slice(0, 16).replace("T", " ")} UTC` : "—";
const count = (value) => Number.isInteger(value) && value >= 0 ? value : null;
const signed = (fraction) => {
  const text = percentText(fraction);
  return text !== "—" && Number(fraction) > 0 ? `+${text}` : text;
};
const unavailable = (reason, detail) => `UNAVAILABLE — ${reason ?? "no reason given"}${detail ? ` (${detail})` : ""}`;

// The endpoint's body as a plain view (no DOM). A body that is not in the
// served form draws nothing.
export function positionView(body, signalId) {
  const signal = body?.signal;
  const position = body?.position;
  if (!signal || signal.signal_id !== signalId || !UUID.test(signalId ?? "") || !position || !STATUSES.has(position.status)
    || body.authority?.execution_authorized !== false) {
    return { error: "The position response is not in the expected form; nothing is drawn." };
  }
  const strategy = body.strategy ?? {};
  const facts = strategy.status === "AVAILABLE";
  const view = {
    error: null,
    signalId,
    notice: typeof body.notice === "string" ? body.notice : "RESEARCH — not an order",
    label: typeof position.label === "string" ? position.label : "",
    market: signal.market, symbol: signal.symbol, timeframe: signal.timeframe, side: signal.side,
    stage: signal.validation_stage,
    status: position.status,
    reason: position.reason ?? null,
    detail: position.detail ?? null,
    levelsReason: position.levels_reason ?? null,
    exitRule: facts && typeof strategy.exit_rule_text === "string" ? strategy.exit_rule_text : null,
    strategyReason: facts ? null : strategy.reason ?? "no reason given",
    targetDefined: facts ? strategy.target_defined === true : null,
    stopless: null, entry: null, open: null, exit: null,
  };
  const entry = position.entry;
  if (entry && decimal(entry.entry_fill) && timeOk(entry.entry_time)) {
    const r = entry.r_levels && typeof entry.r_levels === "object" ? entry.r_levels : null;
    view.entry = {
      time: entry.entry_time, fill: entry.entry_fill, convention: entry.fill_convention ?? null,
      // A CLOSED view whose levels could not be replayed has no stop fields at all.
      hasLevels: Object.hasOwn(entry, "stopless"),
      stopless: entry.stopless === true,
      stop: decimal(entry.stop_at_fill),
      rLevels: r ? ["1R", "2R"].filter((name) => decimal(r[name])).map((name) => ({ name, price: r[name] })) : [],
      rLabel: entry.r_levels_label ?? null,
    };
    view.stopless = view.entry.hasLevels ? view.entry.stopless : null;
  }
  const open = position.open;
  if (position.status === "OPEN" && open) {
    view.open = {
      bars: count(open.bars_held),
      latestClose: decimal(open.latest_close), latestTime: open.latest_candle_open_time ?? null,
      unrealised: decimal(open.unrealised_return), unrealisedLabel: open.unrealised_label ?? null,
      trailing: decimal(open.trailing_stop_now), trailingLabel: open.trailing_stop_label ?? null,
      exitLevel: decimal(open.rule_exit_level), exitLevelTime: open.rule_exit_level_candle_open_time ?? null,
      exitLevelReason: open.rule_exit_reason ?? null,
      indicators: open.rule_indicators_now && typeof open.rule_indicators_now === "object"
        ? Object.entries(open.rule_indicators_now).filter(([, value]) => decimal(value)) : [],
      pending: open.exit_pending_next_open === true,
    };
  }
  const exit = position.exit;
  if (position.status === "CLOSED" && exit && timeOk(exit.exit_time)) {
    view.exit = {
      outcome: exit.outcome, reason: exit.exit_reason, time: exit.exit_time, fill: decimal(exit.exit_fill),
      bars: count(exit.bars_held), netReturn: decimal(exit.net_return), source: exit.source ?? null,
    };
  }
  view.expectations = expectationsView(body.tested_expectations);
  return view;
}

function expectationsView(tested) {
  if (!tested || tested.status !== "AVAILABLE") {
    return { available: false, text: unavailable(tested?.reason, tested?.detail), label: tested?.label ?? null };
  }
  const period = tested.period ?? {};
  return {
    available: true,
    label: tested.label ?? null,
    rows: [
      ["Trades", String(count(tested.trades) ?? "—")],
      ["Win rate", percentText(tested.win_rate)],
      ["Average win", signed(tested.average_win)],
      ["Average loss", signed(tested.average_loss)],
      ["Expectancy", `${signed(tested.expectancy)} per trade${tested.expectancy_definition ? ` (${tested.expectancy_definition})` : ""}`],
      ["Set", `${tested.candidate_id ?? "—"} · ${tested.set ?? "—"} (${(tested.set_symbols ?? []).join(", ") || "—"})`],
      ["Period", `${period.development_start ?? "—"} to ${period.development_end ?? "—"}`],
      ["Report", `${tested.report_path ?? "—"} · sha256 ${String(tested.report_sha256 ?? "—").slice(0, 12)}…`],
      ["Ledger", `#${tested.ledger?.seq ?? "—"} ${tested.ledger?.study_id ?? "—"} · ${tested.ledger?.verdict ?? "—"}`],
    ],
    source: typeof tested.ledger?.source === "string" && /^https:\/\//.test(tested.ledger.source) ? tested.ledger.source : null,
  };
}

// The chart shows the box only for the signal's own market, symbol and timeframe.
export function boxOnChart(view, chart) {
  return Boolean(view && !view.error && view.entry && (view.status === "OPEN" || view.status === "CLOSED") && chart
    && view.market === chart.market && view.symbol === chart.symbol && view.timeframe === chart.timeframe);
}

export function chartHint(view) {
  if (view.status !== "OPEN" && view.status !== "CLOSED") return "Nothing is drawn on the chart for this signal.";
  return `Drawn on the main chart when it shows ${MARKET_TEXT[view.market] ?? view.market} · ${view.symbol} · ${view.timeframe}.`;
}

// The status line on the box.
export function pillText(view) {
  if (view.status === "OPEN" && view.open) {
    const bars = view.open.bars === null ? "" : ` · ${view.open.bars} bar${view.open.bars === 1 ? "" : "s"} held`;
    return `Open · ${view.open.unrealised ? `${signed(view.open.unrealised)} now` : "P/L unavailable"}${bars}${view.open.pending ? " · exits at the next open" : ""}`;
  }
  if (view.status === "CLOSED" && view.exit) {
    const bars = view.exit.bars === null ? "" : ` · ${view.exit.bars} bar${view.exit.bars === 1 ? "" : "s"} held`;
    return `Closed · ${OUTCOME_TEXT[view.exit.outcome] ?? view.exit.outcome} ${view.exit.netReturn ? `${signed(view.exit.netReturn)} net` : ""}${bars}`;
  }
  return view.status;
}

// Rows for the Signals panel, in display order.
export function positionRows(view) {
  if (view.status === "UNAVAILABLE") return [["Position", unavailable(view.reason, view.detail)]];
  if (view.status === "AWAITING_ENTRY") return [["Position", "AWAITING_ENTRY — the candle after the signal has not closed yet; no fill yet"]];
  const rows = [["Position", pillText(view)]];
  const entry = view.entry;
  if (entry) {
    rows.push(["Entry (long)", `${entry.fill} at ${utc(entry.time)}${entry.convention ? ` — ${entry.convention}` : ""}`]);
    if (!entry.hasLevels) rows.push(["Stop and R levels", unavailable(view.levelsReason)]);
    else if (entry.stopless) rows.push(["Stop", "No stop: exit by rule"]);
    else rows.push(["Stop at fill", entry.stop ?? "—"]);
    for (const level of entry.rLevels) rows.push([level.name, `${level.price} — ${entry.rLabel ?? "reference, not a target"}`]);
  }
  rows.push(["Exit rule", view.exitRule ?? `Strategy facts ${unavailable(view.strategyReason)}`]);
  if (view.targetDefined === false) rows.push(["Target", "None: the strategy defines no target"]);
  const open = view.open;
  if (open) {
    if (open.unrealised) rows.push(["P/L now", `${signed(open.unrealised)} — ${open.unrealisedLabel ?? ""}`]);
    if (open.latestClose) rows.push(["Last closed candle", `${open.latestClose} (opened ${utc(open.latestTime)})`]);
    if (open.exitLevel) rows.push(["Rule-exit level now", `${open.exitLevel} (candle opened ${utc(open.exitLevelTime)})`]);
    else if (open.exitLevelReason) {
      const values = open.indicators.map(([name, value]) => `${name} ${value}`).join(" · ");
      rows.push(["Rule-exit level now", `${open.exitLevelReason === "NOT_A_PRICE_LEVEL" ? "not a price level" : open.exitLevelReason}${values ? ` — now ${values}` : ""}`]);
    }
    if (open.trailing) rows.push(["Trailed stop now", `${open.trailing} — ${open.trailingLabel ?? ""}`]);
    if (open.pending) rows.push(["Exit", "The rule exits at the next open"]);
  }
  const exit = view.exit;
  if (exit) {
    rows.push(["Outcome", `${OUTCOME_TEXT[exit.outcome] ?? exit.outcome} (${exit.reason}) — from ${exit.source ?? "C-111"}`]);
    rows.push(["Exit", `${exit.fill ?? "—"} at ${utc(exit.time)}`]);
    rows.push(["Net return", exit.netReturn ? signed(exit.netReturn) : "—"]);
  }
  return rows;
}

// Draws one box into the chart overlay. `g`: { svgNode, openX(time) -> x|null,
// priceY(price) -> y|null, right, spacing, formatPrice, clipUrl }.
export function drawSignalBox(svg, view, g) {
  const group = g.svgNode("g", { class: "signal-box", "clip-path": g.clipUrl, "data-signal-id": view.signalId, "data-status": view.status });
  const title = g.svgNode("title");
  title.textContent = `${view.label} · ${view.notice}`;
  group.append(title);
  const entry = view.entry;
  const x1 = g.openX(entry.time);
  const yEntry = g.priceY(Number(entry.fill));
  if (x1 === null || !Number.isFinite(x1) || yEntry === null || !Number.isFinite(yEntry)) {
    const note = g.svgNode("text", { x: 8, y: 18, class: "signal-box-note" });
    note.textContent = "Signal box: its entry candle is not on this chart's loaded history.";
    group.append(note);
    group.dataset.drawn = "false";
    svg.append(group);
    return group;
  }
  const exitX = view.exit ? g.openX(view.exit.time) : null;
  const x2 = view.exit ? Math.max((exitX ?? g.right), x1 + Math.max(4, g.spacing)) : g.right;
  const width = Math.max(1, x2 - x1);
  const y = (value) => {
    if (value === null) return null;
    const out = g.priceY(Number(value));
    return out === null || !Number.isFinite(out) ? null : out;
  };
  const text = (x, yy, content, className, anchor = "start") => {
    const node = g.svgNode("text", { x, y: yy, class: className, "text-anchor": anchor });
    node.textContent = content;
    group.append(node);
    return node;
  };
  // A label starts inside the box, or ends at its left edge when it would
  // run past the plot (a recent signal's box is narrow at the right).
  // Too long for either side, it is shortened; the full text is its title.
  const label = (yy, content, className) => {
    const fits = x1 + 6 + content.length * 6.4 <= g.right;
    const room = Math.floor((fits ? g.right - x1 - 6 : x1 - 8) / 6.4);
    const shown = content.length > room && room > 8 ? `${content.slice(0, room - 1)}…` : content;
    const node = text(fits ? x1 + 6 : x1 - 8, yy, shown, className, fits ? "start" : "end");
    if (shown !== content) {
      const full = g.svgNode("title");
      full.textContent = content;
      node.append(full);
    }
    return node;
  };
  const line = (yy, className) => group.append(g.svgNode("line", { x1, x2, y1: yy, y2: yy, class: className }));
  // Exit by rule: a fading zone above the entry (no target is defined).
  const fadeHeight = Math.min(140, Math.max(0, yEntry - 4));
  if (fadeHeight > 0) {
    const fade = g.svgNode("linearGradient", { id: "signal-box-fade", x1: "0", y1: "1", x2: "0", y2: "0" });
    fade.append(g.svgNode("stop", { offset: "0", "stop-color": "#22c55e", "stop-opacity": ".18" }), g.svgNode("stop", { offset: "1", "stop-color": "#22c55e", "stop-opacity": "0" }));
    const defs = g.svgNode("defs");
    defs.append(fade);
    group.append(defs, g.svgNode("rect", { x: x1, y: yEntry - fadeHeight, width, height: fadeHeight, class: "signal-box-rule-zone", fill: "url(#signal-box-fade)" }));
  }
  const ruleText = entry.stopless ? `No stop · ${view.exitRule ?? "exit rule unavailable"}` : `Exit by rule: ${view.exitRule ?? "exit rule unavailable"}`;
  label(Math.max(12, yEntry - fadeHeight + 14), ruleText, "signal-box-rule");
  const yStop = y(entry.stop);
  if (yStop !== null) {
    group.append(g.svgNode("rect", { x: x1, y: Math.min(yEntry, yStop), width, height: Math.max(1, Math.abs(yStop - yEntry)), class: "signal-box-stop-zone" }));
    line(yStop, "signal-box-stop");
    label(yStop + 14, `Stop ${g.formatPrice(Number(entry.stop))} · the strategy's stop at fill`, "signal-box-stop-label");
  }
  for (const level of entry.rLevels) {
    const yy = y(level.price);
    if (yy === null) continue;
    line(yy, "signal-box-r");
    text(x2 - 4, yy - 4, `${level.name} ${g.formatPrice(Number(level.price))} · ${entry.rLabel ?? "reference, not a target"}`, "signal-box-r-label", "end");
  }
  const open = view.open;
  if (open?.exitLevel) {
    const yy = y(open.exitLevel);
    if (yy !== null) {
      line(yy, "signal-box-exit-level");
      text(x2 - 4, yy + 14, `rule-exit level now ${g.formatPrice(Number(open.exitLevel))} (moves with price)`, "signal-box-exit-level-label", "end");
    }
  }
  if (open?.trailing) {
    const yy = y(open.trailing);
    if (yy !== null) {
      line(yy, "signal-box-trail");
      text(x2 - 4, yy - 4, `trailed stop now ${g.formatPrice(Number(open.trailing))}`, "signal-box-trail-label", "end");
    }
  }
  line(yEntry, "signal-box-entry");
  group.append(g.svgNode("polygon", { points: `${x1 - 6},${yEntry + 14} ${x1 + 6},${yEntry + 14} ${x1},${yEntry + 4}`, class: "signal-box-long" }));
  label(yEntry - 4, `Long ${g.formatPrice(Number(entry.fill))} · fill at next open`, "signal-box-entry-label");
  if (view.exit) {
    const yy = y(view.exit.fill);
    if (yy !== null && exitX !== null) group.append(g.svgNode("circle", { cx: x2, cy: yy, r: 5, class: "signal-box-exit" }));
  }
  const pill = label(Math.max(12, yEntry - fadeHeight - 6), pillText(view), `signal-box-pill signal-box-pill-${view.status.toLowerCase()}`);
  if (open?.unrealisedLabel) {
    const tip = g.svgNode("title");
    tip.textContent = open.unrealisedLabel;
    pill.append(tip);
  }
  label((yStop !== null ? Math.max(yStop, yEntry) : yEntry) + 30, `${view.notice} · ${view.stage}`, "signal-box-notice");
  group.dataset.drawn = "true";
  svg.append(group);
  return group;
}
