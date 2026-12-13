// #673 SYNTHETIC responses for Futures decisions (labelled; not market data or
// real results), shaped as origin/dev serves them:
//   GET  /api/research/futures/{symbol}  (futures_api.futures_view)
//   POST /api/research/decision-journal  -> C-107v3 (journal_api.save_futures)
const H = 3_600_000;
const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
// C-107 serialization: microseconds and "Z".
const served = (ms) => new Date(ms).toISOString().replace("Z", "000Z");
export const SHA = { klines: "1".repeat(64), premium: "2".repeat(64), funding: "3".repeat(64) };
export const STEP = 4 * H;
// The last close is the most recent 4h boundary, so the data is fresh "now".
export const lastCloseMs = (now = Date.now()) => Math.floor(now / STEP) * STEP;

export function futuresBody({ symbol = "BTCUSDT", interval = "4h", count = 30, now = Date.now(), digests = SHA } = {}) {
  const end = lastCloseMs(now);
  const start = end - count * STEP;
  const candle = (i, base = 100) => ({ open_time: iso(start + i * STEP), close_time: iso(start + (i + 1) * STEP), open: String(base + i * 0.1), high: String(base + i * 0.1 + 0.6),
    low: String(base + i * 0.1 - 0.4), close: String(base + i * 0.1 + 0.2), volume: "12.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval,
    window: { start: iso(start), end: iso(end), limit: 500 },
    perp_candles: Array.from({ length: count }, (_, i) => candle(i)),
    premium_index: Array.from({ length: count }, (_, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(start + 8 * H), funding_rate: "0.00010000" }],
    funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED (fetch with --include-mark)",
    provenance: ["klines", "premium", "funding"].map((dataset, i) => ({ dataset, interval: dataset === "funding" ? "8h" : interval, venue: "BINANCE-USDM",
      file_sha256: digests[dataset], fetched_at: iso(end + (i + 1) * 60_000), first: iso(start), last: iso(end - STEP), rows: count, accepted_exchange_events: [] })),
    authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}

// The C-107v3 entry the API stores for a request (as served by the POST).
export function futuresEntry(request, { now = Date.now(), changes = {} } = {}) {
  const end = lastCloseMs(now);
  const id = (n) => `${n}${n}${n}${n}${n}${n}${n}${n}-${n}${n}${n}${n}-4${n}${n}${n}-8${n}${n}${n}-${n.repeat(12)}`;
  return {
    request_id: request.request_id, request_sha256: "a".repeat(64),
    futures_observation: { symbol: request.symbol, interval: request.interval, window_first_open: served(end - 30 * STEP), window_last_close: served(end), candle_count: 30,
      files: Object.entries(request.viewed_files).sort().map(([dataset, file_sha256]) => ({ dataset, interval: dataset === "funding" ? "8h" : request.interval, file_sha256,
        fetched_at: served(end + 60_000), first_time: served(end - 30 * STEP), last_time: served(end - STEP), rows: 30 })),
      mark_status: "MARK_FILE_NOT_FETCHED", fresh_until: served(end + 26 * H), market: "usdm", quality_status: "VALID" },
    declared_action: request.declared_action, direction: request.direction, declared_at: served(Date.parse(request.declared_at)), recorded_at: served(Math.max(now, Date.parse(request.declared_at))),
    note: request.note, supersedes: null, correction_reason: null, entry_id: id("e"), content_sha256: "b".repeat(64), contract_id: "C-107", schema_version: "3",
    profile: "PERSONAL_RESEARCH", operating_mode: "RESEARCH", origin: "LOCAL_USER_DECLARATION", identity_assurance: "LOCAL_SESSION_UNAUTHENTICATED",
    qualification_authorized: false, approval_authorized: false, execution_authorized: false, trade_facts_verified: false, ...changes,
  };
}
