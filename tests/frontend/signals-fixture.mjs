// SYNTHETIC signal-engine records shaped like GET /api/signals items (C-110).
// Test fixtures only: not market data, not real strategy results.
let counter = 0;
export function syntheticSignal(overrides = {}) {
  counter += 1;
  const stage = overrides.validation_stage ?? "FORWARD_TESTING";
  const side = overrides.side ?? "NO_TRADE";
  const quality = overrides.data_quality_status ?? "VALID";
  const fresh = overrides.data_fresh ?? true;
  const actionable = stage === "FORWARD_PASS" && quality === "VALID" && fresh && side !== "NO_TRADE";
  return {
    signal_id: `00000000-0000-4000-8000-${String(counter).padStart(12, "0")}`,
    strategy_id: "synthetic-strategy",
    strategy_version: "1",
    strategy_sha256: "a".repeat(64),
    market: "spot",
    symbol: "BTCUSDT",
    timeframe: "4h",
    candle_close_time: "2026-10-15T23:59:59.999000Z",
    side,
    validation_stage: stage,
    data_quality_status: quality,
    data_fresh: fresh,
    reason_codes: actionable ? [] : ["STAGE_NOT_FORWARD_PASS"],
    snapshot_id: "synthetic-snapshot-1",
    dataset_sha256: "b".repeat(64),
    simulated_entry: side === "NO_TRADE" ? null : "100.00",
    simulated_stop: side === "NO_TRADE" ? null : "95.00",
    simulated_target: side === "NO_TRADE" ? null : "110.00",
    simulated_size_fraction: side === "NO_TRADE" ? null : "0.02",
    fee_bps: "10",
    slippage_bps: "5",
    created_at: "2026-10-16T00:05:00Z",
    actionable,
    content_sha256: "c".repeat(64),
    contract_id: "C-110",
    schema_version: "1",
    simulation_label: "SIMULATED",
    qualification_authorized: false,
    approval_authorized: false,
    execution_authorized: false,
    label: actionable ? "ACTIONABLE_SIMULATED" : "RESEARCH_NOT_ACTIONABLE",
    ...overrides,
  };
}

export function syntheticPage(items, { scanned = items.length, scanLimit = 5000 } = {}) {
  return { label: "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER", view: "LATEST_PER_STRATEGY_MARKET_SYMBOL_TIMEFRAME", scanned, scan_limit: scanLimit, items };
}
