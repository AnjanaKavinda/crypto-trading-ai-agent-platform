// UF3 Signals panel state (pure; no network or DOM). Splits the signal-engine
// records into Actionable (ACTIONABLE_SIMULATED: FORWARD_PASS + VALID + fresh,
// not NO_TRADE) and Research, shows NO_TRADE with its reason codes when nothing
// qualifies, flags an incomplete scan, and lays out one record's evidence.
// A record whose label disagrees with C-110's rule, or that claims any
// authority, is withheld rather than shown.

const SIDES = new Set(["BUY", "SELL", "EXIT", "NO_TRADE"]);
const STAGES = new Set(["NOT_VALIDATED", "HISTORICAL_PASS", "FORWARD_TESTING", "FORWARD_PASS", "FAIL"]);
const HEX64 = /^[0-9a-f]{64}$/;
const CODE = /^[A-Z][A-Z0-9_]{0,63}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const DECIMAL = /^-?(?:\d+(?:\.\d*)?|\.\d+)$/;

export const NO_FORWARD_PASS = "NO_TRADE — no strategy has reached FORWARD_PASS";
export const NO_FRESH_PASS = "NO_TRADE — no FORWARD_PASS signal has VALID, fresh data";
export const MARKET_LABELS = Object.freeze({ spot: "Spot", usdm: "USDⓈ-M" });

const time = (value) => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));

// C-110: actionable only at FORWARD_PASS with VALID, fresh data and a side.
export function derivedActionable(item) {
  return item.validation_stage === "FORWARD_PASS" && item.data_quality_status === "VALID" &&
    item.data_fresh === true && item.side !== "NO_TRADE";
}

export function signalError(item) {
  if (!item || typeof item !== "object") return "not a record";
  if (!UUID.test(item.signal_id ?? "")) return "signal id";
  if (typeof item.strategy_id !== "string" || !item.strategy_id || typeof item.strategy_version !== "string") return "strategy";
  if (!HEX64.test(item.strategy_sha256 ?? "") || !HEX64.test(item.dataset_sha256 ?? "")) return "digest";
  if (!MARKET_LABELS[item.market] || typeof item.symbol !== "string" || typeof item.timeframe !== "string") return "market";
  if (!time(item.candle_close_time)) return "candle close";
  if (!SIDES.has(item.side) || !STAGES.has(item.validation_stage)) return "side or stage";
  if (typeof item.data_fresh !== "boolean" || typeof item.data_quality_status !== "string") return "data state";
  if (!Array.isArray(item.reason_codes) || item.reason_codes.some((code) => !CODE.test(code))) return "reason codes";
  if (item.qualification_authorized !== false || item.approval_authorized !== false || item.execution_authorized !== false) return "authority";
  const actionable = derivedActionable(item);
  if (item.actionable !== actionable || item.label !== (actionable ? "ACTIONABLE_SIMULATED" : "RESEARCH_NOT_ACTIONABLE")) return "label";
  if (!actionable && !item.reason_codes.length) return "missing reason";
  return null;
}

export function closeText(value) {
  return time(value) ? `${new Date(value).toISOString().slice(0, 16).replace("T", " ")} UTC` : "—";
}

export function signalRow(item) {
  const [first, ...rest] = item.reason_codes;
  return {
    id: item.signal_id,
    strategy: `${item.strategy_id} v${item.strategy_version}`,
    symbol: `${item.symbol} · ${item.timeframe}`,
    market: MARKET_LABELS[item.market],
    side: item.side,
    stage: item.validation_stage,
    reason: first ? `${first}${rest.length ? ` +${rest.length}` : ""}` : "—",
    close: closeText(item.candle_close_time),
    actionable: item.actionable,
  };
}

// The whole panel from one GET /api/signals page.
export function signalsView(page) {
  const items = Array.isArray(page?.items) ? page.items : [];
  const valid = items.filter((item) => !signalError(item));
  const byClose = (a, b) => Date.parse(b.candle_close_time) - Date.parse(a.candle_close_time);
  const actionable = valid.filter((item) => item.actionable).sort(byClose);
  const research = valid.filter((item) => !item.actionable).sort(byClose);
  const scanned = Number.isInteger(page?.scanned) ? page.scanned : null;
  const scanLimit = Number.isInteger(page?.scan_limit) ? page.scan_limit : null;
  const incomplete = page?.complete === false || (scanned !== null && scanLimit !== null && scanned >= scanLimit);
  let noTrade = null;
  if (!actionable.length) {
    const counts = new Map();
    for (const item of research) for (const code of item.reason_codes) counts.set(code, (counts.get(code) ?? 0) + 1);
    noTrade = {
      headline: research.some((item) => item.validation_stage === "FORWARD_PASS") ? NO_FRESH_PASS : NO_FORWARD_PASS,
      reasons: [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([code, count]) => ({ code, count })),
    };
  }
  return {
    actionable: actionable.map(signalRow),
    research: research.map(signalRow),
    withheld: items.length - valid.length,
    noTrade,
    incomplete,
    scanned,
    scanLimit,
    notice: incomplete
      ? `List may be incomplete: the API built it from the ${scanLimit ?? "most recent"} most recently created records${scanned !== null ? ` (${scanned} scanned)` : ""}.`
      : null,
  };
}

const decimal = (value) => typeof value === "string" && DECIMAL.test(value) ? value : null;

// One record's evidence, in display order. Levels are SIMULATED.
export function evidenceView(signal) {
  const error = signalError(signal);
  if (error) return { error: `This record failed validation (${error}); nothing is shown.` };
  const simulated = [
    ["Entry", signal.simulated_entry], ["Stop", signal.simulated_stop], ["Target", signal.simulated_target],
    ["Size (fraction of account)", signal.simulated_size_fraction],
  ].map(([label, value]) => [label, decimal(value) ?? "—"]);
  const indicators = Array.isArray(signal.indicator_values)
    ? signal.indicator_values.filter((item) => typeof item?.name === "string" && decimal(item.value)).map((item) => [item.name, item.value])
    : null;
  return {
    error: null,
    title: `${signal.strategy_id} v${signal.strategy_version} · ${signal.symbol} · ${signal.timeframe} · ${signal.side}`,
    label: signal.actionable ? "ACTIONABLE_SIMULATED" : "RESEARCH_NOT_ACTIONABLE",
    strategy: [
      ["Strategy", `${signal.strategy_id} v${signal.strategy_version}`],
      ["Strategy sha256", signal.strategy_sha256],
      ["Validation stage", signal.validation_stage],
      ["Reason codes", signal.reason_codes.length ? signal.reason_codes.join(", ") : "none"],
    ],
    data: [
      ["Market", `${MARKET_LABELS[signal.market]} · ${signal.symbol} · ${signal.timeframe}`],
      ["Candle close", closeText(signal.candle_close_time)],
      ["Data quality", `${signal.data_quality_status} · ${signal.data_fresh ? "fresh" : "not fresh"}`],
      ["Snapshot", signal.snapshot_id ?? "none recorded"],
      ["Dataset sha256", signal.dataset_sha256],
    ],
    indicators,
    simulated,
    costs: `Fees ${decimal(signal.fee_bps) ?? "—"} bps · slippage ${decimal(signal.slippage_bps) ?? "—"} bps`,
    record: [["Signal id", signal.signal_id], ["Content sha256", signal.content_sha256 ?? "—"], ["Contract", `${signal.contract_id ?? "C-110"} v${signal.schema_version ?? "1"}`]],
  };
}
