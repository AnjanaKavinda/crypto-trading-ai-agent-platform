// #631 Research results view: pure mapping (no network, no DOM). Every
// figure comes from the read APIs as served; nothing is recomputed. A field
// the API does not serve is shown as "Unavailable: needs <API>".
//   R1 GET /api/research/forward/verdicts      imported study verdicts
//   R2 GET /api/research/forward/{strategy_id} forward-tracking records
//   R3 GET /api/signals                        stored research signals

export const VERDICTS_API = "GET /api/research/forward/verdicts";
export const FORWARD_API = "GET /api/research/forward/{strategy_id}";
export const SIGNALS_API = "GET /api/signals";
export const VERDICTS = Object.freeze(["PASS", "PROVISIONAL PASS", "GOLD PASS", "GOLD FAIL", "GOLD INCONCLUSIVE", "FAIL", "INCONCLUSIVE", "UNAVAILABLE"]);
export const RESEARCH_LABEL = "research — not proven";

export const unavailable = (api) => `Unavailable: needs ${api}`;
const HEX64 = /^[0-9a-f]{64}$/;
const time = (value) => (typeof value === "string" && Number.isFinite(Date.parse(value)) ? value : null);
const unique = (values) => [...new Set(values.filter(Boolean))];

// The verdict word for a served status (#642 T1: tournament statuses). Any
// other status the API serves is shown verbatim; only a missing one is
// UNAVAILABLE (never guessed).
const STATUS_WORDS = Object.freeze({
  PASS: "PASS", HISTORICAL_PASS: "PASS", GOLD_HIST_PASS: "PASS", TOURNAMENT_PASS: "PASS",
  PROVISIONAL_PASS: "PROVISIONAL PASS", GOLD_PASS: "GOLD PASS", GOLD_FAIL: "GOLD FAIL", GOLD_INCONCLUSIVE: "GOLD INCONCLUSIVE",
  FAIL: "FAIL", INCONCLUSIVE: "INCONCLUSIVE",
});
export function verdictWord(status) {
  if (typeof status !== "string" || !status.trim()) return "UNAVAILABLE";
  return STATUS_WORDS[status] ?? status.trim();
}
export const VERDICT_NOTES = Object.freeze({ "PROVISIONAL PASS": "passed development and holdout, not yet forward-tested" });
// A class-name-safe form of the word ("PROVISIONAL PASS" → "provisional-pass").
export const verdictSlug = (word) => String(word).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "unavailable";

// "spot_4h" → { market: "Spot", timeframe: "4h" }; the C-109v1 datasets carry both apart.
function datasetParts(dataset) {
  const match = /^(spot|usdm|futures|perp)_([0-9]+[mhdwM])$/.exec(String(dataset ?? ""));
  if (!match) return { market: null, timeframe: null };
  return { market: match[1] === "spot" ? "Spot" : "Futures", timeframe: match[2] };
}
const profileMarket = (profile) => (/SPOT/.test(String(profile ?? "")) ? "Spot" : /FUTURES|PERP|USDM/.test(String(profile ?? "")) ? "Futures" : null);

// R1: one row per study verdict (C-109v1) and per candidate of a protocol
// verdict (C-109v2), newest first. Hurdle values are the reasons as reported.
export function verdictRows({ items = [], protocolVerdicts = [] } = {}) {
  const rows = [];
  for (const item of items) {
    if (!item || typeof item !== "object") continue;
    const datasets = Array.isArray(item.datasets) ? item.datasets : [];
    const drawdown = typeof item.development_max_drawdown === "string" && Number.isFinite(Number(item.development_max_drawdown))
      ? `Development max drawdown ${(Number(item.development_max_drawdown) * 100).toFixed(2)}%` : null;
    rows.push({
      id: item.verdict_id ?? `${item.strategy_id}@${item.recorded_at}`,
      study: `${item.protocol_id ?? "protocol unavailable"} v${item.protocol_version ?? "?"}`,
      candidate: `${item.strategy_id ?? "strategy unavailable"} v${item.strategy_version ?? "?"}`,
      market: profileMarket(item.profile) ?? "Unavailable",
      instruments: unique(datasets.map((dataset) => dataset?.symbol)).join(", ") || "Unavailable",
      timeframe: unique(datasets.map((dataset) => dataset?.timeframe)).join(", ") || "Unavailable",
      verdict: verdictWord(item.verdict_status),
      hurdles: [...(Array.isArray(item.verdict_reasons) ? item.verdict_reasons : []), ...(drawdown ? [drawdown] : [])],
      structured: candidateHurdles(item, null, [...(Array.isArray(item.verdict_reasons) ? item.verdict_reasons : []), ...(drawdown ? [drawdown] : [])]),
      codeCommit: codeCommitText(item),
      reportSha: HEX64.test(item.report_sha256 ?? "") ? item.report_sha256 : null,
      recorded: time(item.recorded_at),
    });
  }
  for (const verdict of protocolVerdicts ?? []) {
    if (!verdict || typeof verdict !== "object") continue;
    const files = Array.isArray(verdict.files) ? verdict.files : [];
    const parts = files.map((file) => datasetParts(file?.dataset));
    // #642 T2: the verdict's scope as served (timeframe, instruments and the
    // symbols of each judged set), never inferred from `files`.
    const served = Array.isArray(verdict.instruments) ? verdict.instruments.filter((symbol) => typeof symbol === "string" && symbol) : [];
    const bySet = verdict.instruments_by_set && typeof verdict.instruments_by_set === "object" ? verdict.instruments_by_set : {};
    const setLines = Object.entries(bySet).filter(([, symbols]) => Array.isArray(symbols)).map(([set, symbols]) => `${set}: ${symbols.join(", ")}`);
    for (const candidate of Array.isArray(verdict.candidates) ? verdict.candidates : []) {
      rows.push({
        id: `${verdict.verdict_id}:${candidate.candidate_id}`,
        study: `${verdict.protocol_id ?? "protocol unavailable"} v${verdict.protocol_version ?? "?"}`,
        candidate: `${candidate.candidate_id ? `${candidate.candidate_id} · ` : ""}${candidate.strategy_id ?? "strategy unavailable"} v${candidate.strategy_version ?? "?"}`,
        market: verdict.report_kind === "FUTURES_CARRY" ? "Futures" : unique(parts.map((part) => part.market))[0] ?? profileMarket(verdict.profile) ?? "Unavailable",
        instruments: served.join(", ") || "Unavailable",
        instrumentsBySet: setLines.join("\n") || null,
        timeframe: typeof verdict.timeframe === "string" && verdict.timeframe ? verdict.timeframe : "Unavailable",
        verdict: verdictWord(candidate.status),
        hurdles: Array.isArray(candidate.reasons) ? candidate.reasons : [],
        structured: candidateHurdles(verdict, candidate.candidate_id ?? null, Array.isArray(candidate.reasons) ? candidate.reasons : []),
        codeCommit: codeCommitText(verdict),
        reportSha: HEX64.test(verdict.report_sha256 ?? "") ? verdict.report_sha256 : null,
        recorded: time(verdict.recorded_at),
      });
    }
  }
  return rows.sort((a, b) => (Date.parse(b.recorded ?? 0) || 0) - (Date.parse(a.recorded ?? 0) || 0));
}

export function filterVerdicts(rows, { market = "all", verdict = "all" } = {}) {
  return rows.filter((row) => (market === "all" || row.market === market) && (verdict === "all" || row.verdict === verdict));
}

export const shortSha = (sha) => (sha ? `${sha.slice(0, 12)}…` : "Unavailable");
export const dateText = (value) => (value ? `${value.slice(0, 10)} ${value.slice(11, 16)} UTC` : "Unavailable");

// R2: one card per strategy in forward tracking. Fields the forward API does
// not serve say so, never a browser estimate.
export const C2_PAXG = Object.freeze({ strategy: "ema-cross-1d", version: "1", label: "C2 ema-cross-1d v1", instruments: "PAXGUSDT" });
export function forwardCard({ candidate, record, error }) {
  const api = FORWARD_API.replace("{strategy_id}", candidate.strategy);
  const base = { strategy: `${candidate.strategy} v${candidate.version}`, timeframe: candidate.timeframe ?? null, api };
  if (error || !record) return { ...base, failed: error ?? "No forward record was returned." };
  const forward = record.forward ?? {};
  const review = forward.review_point ?? {};
  const percent = (value) => (Number.isFinite(Number(value)) && value !== null ? `${(Number(value) * 100).toFixed(2)}%` : null);
  return {
    ...base,
    failed: null,
    instruments: Object.keys(record.signals ?? {}).join(", ") || "Unavailable",
    stage: record.stage,
    reason: record.reason ?? null,
    trades: Number.isInteger(forward.closed_trades) && Number.isInteger(review.trades) ? `${forward.closed_trades} of ${review.trades} required` : unavailable(`closed_trades and review_point.trades in ${api}`),
    months: unavailable(`forward months and the required months in ${api}`),
    window: record.protocol?.prospective_start && review.date ? `${dateText(record.protocol.prospective_start)} → review ${dateText(review.date)}${review.reached ? " (reached)" : ""}` : null,
    net: unavailable(`the forward net result after costs in ${api}`),
    expectancy: percent(forward.expectancy) ? `${percent(forward.expectancy)} per closed trade, after modelled costs` : "Unavailable: no closed trades yet",
    drawdown: percent(forward.max_drawdown) ?? "Unavailable: no forward candles yet",
    lastClose: unavailable(`the last evaluated close in ${api}`),
    estimate: unavailable(`a trade rate or review estimate in ${api}`),
  };
}

// #648 H1–H3: structured hurdles (C-109 schema 3) and the code commit, as
// served. Nothing is computed or filled in: a null value or threshold reads
// "not reported", a null `met` reads "not evaluated".
export const HURDLES_NOT_RECORDED = "Hurdles not recorded in this report";
export const CODE_COMMIT_NOT_RECORDED = "code commit: not recorded in report";
export const HURDLES_SHOWN = 5;
const served = (value) => (value === null || value === undefined ? "not reported" : String(value));
const metState = (met) => (met === true ? "met" : met === false ? "failed" : "not evaluated");
const RANK = { failed: 0, "not evaluated": 1, met: 2 };

// One display row per served hurdle row; failed first, then not evaluated,
// then met (served order kept within each group).
export function hurdleRows(rows) {
  return rows
    .filter((row) => row && typeof row === "object")
    .map((row, index) => {
      const state = metState(row.met);
      const name = `${served(row.hurdle)}${row.data_set ? ` (${row.data_set})` : ""}`;
      const test = `${served(row.comparator)} ${served(row.threshold)}`;
      const value = served(row.value);
      return { name, test, value, state, index, text: `${name} · ${test} · ${value} · ${state}` };
    })
    .sort((a, b) => RANK[a.state] - RANK[b.state] || a.index - b.index);
}

// The hurdles of one candidate: { rows } when served, else the fallback
// (the reason codes plus HURDLES_NOT_RECORDED), or "Unavailable: needs …"
// when the API does not serve the field at all.
export function candidateHurdles(source, candidateId, reasons = []) {
  if (!source || !Object.hasOwn(source, "hurdles")) return { rows: null, reasons, note: unavailable(`hurdles in ${VERDICTS_API}`) };
  const all = Array.isArray(source.hurdles) ? source.hurdles : [];
  const mine = candidateId === null ? all : all.filter((row) => row?.candidate_id === candidateId);
  return mine.length ? { rows: hurdleRows(mine), reasons, note: null } : { rows: null, reasons, note: HURDLES_NOT_RECORDED };
}

export function codeCommitText(source) {
  if (!source || !Object.hasOwn(source, "code_commit")) return unavailable(`code_commit in ${VERDICTS_API}`);
  return typeof source.code_commit === "string" && source.code_commit ? `code commit: ${source.code_commit}` : CODE_COMMIT_NOT_RECORDED;
}
