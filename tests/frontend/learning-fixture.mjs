// #672 SYNTHETIC API responses for the learning screens (labelled; not market
// data or real results). LM1d (#676) fields are shaped as origin/dev serves them.
export const ID = { trade: "11111111-1111-4111-8111-111111111111", horizon: "22222222-2222-4222-8222-222222222222", sell: "33333333-3333-4333-8333-333333333333", linkedNoOutcome: "44444444-4444-4444-8444-444444444444", pending: "55555555-5555-4555-8555-555555555555",
  open: "66666666-6666-4666-8666-666666666666" };
export const ENTRY = { linked: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", unlinked: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", second: "cccccccc-cccc-4ccc-8ccc-cccccccccccc" };
const NOT_PROVEN = "research — not proven";
const stats = (trades, extra = {}) => ({ trades, wins: trades ? 1 : 0, win_rate: trades ? "0.6666666666666666666666666667" : null, average_win: trades ? "0.0192" : null,
  average_loss: trades ? "-0.0084" : null, expectancy: trades ? "0.0099" : null, profit_factor: trades ? "3.05" : null, max_drawdown: trades ? "0.011" : null, ...extra });
const horizons = (signals) => ({ signals, mean_return_1: signals ? "0.0004" : null, mean_return_5: signals ? "0.0021" : null, mean_return_20: signals ? "0.0088" : null });
export const scoreboard = () => ({
  label: "RESEARCH — NOT PROVEN (simulated outcome; never makes a signal actionable)",
  rule: "A scoreboard is for learning and for proposing pre-registered studies; it never makes a signal actionable. Only a pre-registered forward pass does.",
  outcomes: 3,
  decision_links: { current: 2, pending_outcome: 1, excluded_after_outcome: 1 },
  groups: [
    { strategy_id: "ema-cross-1d", strategy_version: "1", strategy_sha256: "a".repeat(64), market: "spot", symbol: "PAXGUSDT", timeframe: "1d", label: NOT_PROVEN, latest_validation_stage: "FAIL",
      first_signal_close: "2026-09-14T00:00:00Z", last_signal_close: "2026-12-11T00:00:00Z", signals: 68, signals_by_side: { BUY: 4, SELL: 0, EXIT: 3, NO_TRADE: 61 },
      trades: stats(3), by_btc_trend: { ABOVE_200D: stats(2), BELOW_200D: stats(1) }, by_volatility: { HIGH: stats(0), LOW: stats(1), MID: stats(2) }, no_trade_horizons: horizons(64),
      owner_decisions: { FOLLOWED: { decisions: 2, compared: true, signal_trades: 1, mean_signal_net_return: "0.0855", signal_horizons: horizons(1), excluded_after_outcome: 1 },
        SKIPPED: { decisions: 1, compared: true, signal_trades: 1, mean_signal_net_return: "0.031", signal_horizons: horizons(0), excluded_after_outcome: 0 },
        ACTED_AGAINST: { decisions: 0, compared: true, signal_trades: 0, mean_signal_net_return: null, signal_horizons: horizons(0), excluded_after_outcome: 0 },
        DIRECTION_NOT_RECORDED: { decisions: 0, compared: false, excluded_after_outcome: 0 } } },
    { strategy_id: "ema-cross-1d", strategy_version: "1", strategy_sha256: "b".repeat(64), market: "usdm", symbol: "XAUUSDT", timeframe: "1d", label: NOT_PROVEN, latest_validation_stage: "RESEARCH",
      first_signal_close: "2026-12-06T00:00:00Z", last_signal_close: "2026-12-11T00:00:00Z", signals: 6, signals_by_side: { BUY: 0, SELL: 1, EXIT: 0, NO_TRADE: 5 },
      trades: stats(0), by_btc_trend: { ABOVE_200D: stats(0), BELOW_200D: stats(0) }, by_volatility: { HIGH: stats(0), LOW: stats(0), MID: stats(0) }, no_trade_horizons: horizons(5),
      owner_decisions: { FOLLOWED: { decisions: 0, compared: true, signal_trades: 0, mean_signal_net_return: null, signal_horizons: horizons(0), excluded_after_outcome: 0 },
        SKIPPED: { decisions: 0, compared: true, signal_trades: 0, mean_signal_net_return: null, signal_horizons: horizons(0), excluded_after_outcome: 0 },
        ACTED_AGAINST: { decisions: 0, compared: true, signal_trades: 0, mean_signal_net_return: null, signal_horizons: horizons(0), excluded_after_outcome: 0 },
        DIRECTION_NOT_RECORDED: { decisions: 0, compared: false, excluded_after_outcome: 0 } } },
  ],
});
const outcome = (id, changes) => ({ signal_id: id, strategy_id: "ema-cross-1d", strategy_version: "1", market: "spot", symbol: "PAXGUSDT", timeframe: "1d", side: "BUY", kind: "TRADE",
  signal_close_time: "2026-11-27T00:00:00.000000Z", validation_stage: "FAIL", entry_time: "2026-11-27T00:00:00.000000Z", entry_fill: "2650.1", exit_time: "2026-12-03T00:00:00.000000Z",
  exit_fill: "2702.3", exit_reason: "SIGNAL_EXIT", bars_held: 6, gross_return: "0.0222", funding_return: null, net_return: "0.0192", return_1: null, return_5: null, return_20: null,
  max_adverse_excursion: "-0.004", max_favourable_excursion: "0.031", fee_bps: "10", slippage_bps: "5", regime_btc_trend: "BELOW_200D", regime_volatility: "MID",
  candles_sha256: "c".repeat(64), candles_first_open: "2026-01-01T00:00:00.000000Z", candles_last_open: "2026-12-03T00:00:00.000000Z", computed_at: "2026-12-04T05:00:00.000000Z",
  qualification_authorized: false, approval_authorized: false, execution_authorized: false, label: "RESEARCH — NOT PROVEN (simulated outcome; never makes a signal actionable)",
  replay_exit_differs: false, stored_exit_time: "2026-12-03T00:00:00+00:00", stored_exit_lookup: "FOUND", ...changes });
export const outcomes = () => ({
  label: "RESEARCH — NOT PROVEN (simulated outcome; never makes a signal actionable)", total: 3,
  items: [
    outcome(ID.sell, { market: "usdm", symbol: "XAUUSDT", side: "SELL", signal_close_time: "2026-12-08T00:00:00.000000Z", net_return: "-0.0045", funding_return: "-0.0003",
      exit_time: "2026-12-10T00:00:00.000000Z", replay_exit_differs: true, stored_exit_time: "2026-12-09T00:00:00+00:00" }),
    outcome(ID.trade, {}),
    outcome(ID.horizon, { side: "NO_TRADE", kind: "HORIZON", symbol: "PAXGUSDT", signal_close_time: "2026-11-19T00:00:00.000000Z", entry_time: null, entry_fill: null, exit_time: null,
      exit_fill: null, exit_reason: null, bars_held: null, gross_return: null, net_return: null, return_1: "0.0013", return_5: "-0.0207", return_20: "0.0318",
      replay_exit_differs: null, stored_exit_time: null, stored_exit_lookup: "NOT_APPLICABLE" }),
  ],
  pending_scan_complete: true, pending_total: 1,
  pending: [{ label: "RESEARCH — NOT PROVEN (simulated outcome; never makes a signal actionable)", status: "pending", signal_id: ID.pending, strategy_id: "ema-cross-1d", strategy_version: "1",
    market: "spot", symbol: "PAXGUSDT", timeframe: "1d", side: "NO_TRADE", signal_close_time: "2026-12-11T00:00:00+00:00", signal_created_at: "2026-12-11T00:10:00+00:00" }],
});
const ref = (type, id) => ({ artifact_type: type, artifact_id: id, version: "1", content_sha256: "d".repeat(64) });
export const journal = () => ({ next_cursor: null, items: [
  { entry_id: ENTRY.linked, schema_version: "2", recorded_at: "2026-12-06T09:05:00Z", declared_action: "TRADE_INTENT", qualification_authorized: false, approval_authorized: false, execution_authorized: false,
    snapshot_observation: { instrument_id: "PAXG-USDT-SPOT", timeframe: "1d" } },
  { entry_id: ENTRY.second, schema_version: "1", recorded_at: "2026-11-25T18:40:00Z", declared_action: "NO_TRADE", qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  { entry_id: ENTRY.unlinked, schema_version: "1", recorded_at: "2026-12-04T08:30:00Z", declared_action: "TRADE_INTENT", qualification_authorized: false, approval_authorized: false, execution_authorized: false },
] });
export const link = (entry, signal, classification, side, after = null) => ({ link_id: `${entry.slice(0, 8)}-0000-4000-8000-000000000000`, decision: ref("C-107", entry), signal: ref("C-110", signal),
  declared_action: "TRADE_INTENT", signal_side: side, classification, decision_recorded_at: "2026-12-06T09:05:00Z", signal_created_at: "2026-11-27T00:10:00Z",
  recorded_at: "2026-12-06T09:06:00Z", note: "", supersedes: null, correction_reason: null, qualification_authorized: false, approval_authorized: false, execution_authorized: false,
  linked_after_outcome: after, outcome_known_at: after === null ? null : "2026-12-03T00:00:00+00:00" });
export const links = { [ENTRY.linked]: [link(ENTRY.linked, ID.trade, "FOLLOWED", "BUY", true)], [ENTRY.second]: [link(ENTRY.second, ID.linkedNoOutcome, "SKIPPED", "BUY")], [ENTRY.unlinked]: [] };
export const score = { protocol: { protocol_id: "owner-results", version: 1, min_trades: 30, max_drawdown: "0.30", min_profit_factor: "1.20", no_trade_horizon_days: 7 },
  protocol_sha256: "e".repeat(64), verdict: { status: "INCONCLUSIVE", reasons: ["INSUFFICIENT_SAMPLE: 2 closed trades < 30"] },
  trades: { counted: 2, win_rate: "0.5", expectancy: "0.01", profit_factor: null, total_return: "0.02", max_drawdown: "0.01", net_result_usdt: "12", items: [], excluded: [] },
  baselines: { CASH: { status: "AVAILABLE", total_return: "0" }, BUY_AND_HOLD: { status: "UNAVAILABLE", reason: "NO_TRADES", total_return: null } },
  no_trade_decisions: { status: "UNAVAILABLE", reason: "NONE_YET", horizon_days: 7, decisions: 0, items: [] }, trade_facts_verified: false, qualification_authorized: false, approval_authorized: false, execution_authorized: false };


// LM1d candidates (GET .../signal-candidates), as origin/dev serves them.
const candidate = (id, changes) => ({ signal_id: id, strategy_id: "ema-cross-1d", strategy_version: "1", market: "spot", symbol: "PAXGUSDT", timeframe: "1d", side: "BUY",
  candle_close_time: "2026-11-27T00:00:00+00:00", created_at: "2026-11-27T00:10:00+00:00", outcome_status: "settled", outcome_known_at: "2026-12-03T00:00:00+00:00",
  linked_after_outcome_if_linked_now: true, already_linked: false, ...changes });
export const candidates = () => ({ label: "RESEARCH — NOT PROVEN (owner decision vs research signal; never actionable)", decision_recorded_at: "2026-12-04T08:30:00+00:00",
  match: null, limit: 50, items: [
    candidate(ID.open, { candle_close_time: "2026-12-04T00:00:00+00:00", created_at: "2026-12-04T00:10:00+00:00", outcome_status: "open", outcome_known_at: null, linked_after_outcome_if_linked_now: null }),
    candidate(ID.trade, {}),
    candidate(ID.linkedNoOutcome, { strategy_id: "trend-daily-regime", symbol: "BTCUSDT", candle_close_time: "2026-11-25T00:00:00+00:00", outcome_status: "open", outcome_known_at: null,
      linked_after_outcome_if_linked_now: null, already_linked: true }),
  ] });
