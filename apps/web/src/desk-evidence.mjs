// Strategy menu and "decision now" state for the Order-flow desk (UF1/UF2).
// Verdicts come from the verdict/forward APIs; results recorded only on #516
// are listed with that source. Signals show only for a strategy at
// FORWARD_PASS — today none, so the decision is NO_TRADE. No network or DOM.
import { STRATEGY_STUDIES } from "./strategy-studies.mjs";

export const STRATEGY_FOOTER = "Signals show only for a strategy at FORWARD_PASS.";

// Owner-recorded results on #516 that no API serves yet.
export const RECORDED_ELSEWHERE = Object.freeze([
  Object.freeze({ name: "Spot rule sets C1–C9 · tournament v1", market: "spot", status: "FAIL", source: "recorded on #516 (O5, 2026-11-27)" }),
  Object.freeze({ name: "C2 ema-cross-1d on PAXG", market: "gold", status: "TESTING", source: "forward paper tracking in the daily check; not served by the API" }),
  Object.freeze({ name: "funding-carry-8h v1 (Futures)", market: "futures", status: "SEE RESEARCH RESULTS", source: "imported protocol verdict, shown on Research results" }),
]);

const TONE = { FAIL: "fail", FORWARD_TESTING: "testing", TESTING: "testing", FORWARD_PASS: "pass", HISTORICAL_PASS: "testing" };

// verdicts: GET /api/research/forward/verdicts items, or null when the read failed.
export function strategyMenuItems(verdicts, error = null) {
  const items = [];
  const imported = new Set();
  for (const item of verdicts ?? []) {
    imported.add(`${item.strategy_id}@${item.strategy_version}`);
    items.push({ name: `${item.strategy_id} v${item.strategy_version}`, market: "spot", status: item.verdict_status,
      tone: TONE[item.verdict_status] ?? "neutral", source: "imported verdict (API)" });
  }
  for (const study of STRATEGY_STUDIES) {
    if (imported.has(`${study.strategy}@${study.version}`)) continue;
    items.push({ name: `${study.strategy} v${study.version}`, market: "spot", status: study.verdict,
      tone: TONE[study.verdict] ?? "neutral", source: `recorded on ${study.source}` });
  }
  for (const item of RECORDED_ELSEWHERE) items.push({ ...item, tone: TONE[item.status] ?? "neutral" });
  return { items, error, footer: STRATEGY_FOOTER };
}

// stages: [{ candidate, record, error }] from the forward-stage API.
export function decisionNow(stages) {
  const passing = (stages ?? []).filter((item) => item.record?.stage === "FORWARD_PASS");
  if (passing.length) {
    return { decision: "SEE SIGNAL CENTER", reason: `${passing.length} strategy at FORWARD_PASS — check its signal per coin.` };
  }
  return { decision: "NO_TRADE", reason: "No strategy has passed validation." };
}

export function forwardSummary(stages) {
  if (!stages) return [{ text: "Reading the forward tracker…", tone: "pending" }];
  return stages.map((item) => item.error
    ? { text: `${item.candidate.strategy} v${item.candidate.version}: unavailable — ${item.error}`, tone: "error" }
    : {
      text: `${item.candidate.strategy} v${item.candidate.version} · ${item.record.stage} · ${item.record.forward?.closed_trades ?? 0} simulated trades · review at ${item.record.forward?.review_point?.trades ?? "—"} trades or ${String(item.record.forward?.review_point?.date ?? "—").slice(0, 10)}`,
      tone: item.record.stage === "FAIL" ? "fail" : "neutral",
    });
}
