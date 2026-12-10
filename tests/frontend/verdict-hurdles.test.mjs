// #648 Research results: structured verdict hurdles (C-109 schema 3) and the
// code commit, as served. Every verdict below is SYNTHETIC (labelled; not
// real results).
import assert from "node:assert/strict";
import test from "node:test";
import { candidateHurdles, CODE_COMMIT_NOT_RECORDED, codeCommitText, hurdleRows, HURDLES_NOT_RECORDED, verdictRows } from "../../apps/web/src/research-results-state.mjs";

const row = (candidate_id, hurdle, comparator, threshold, value, met, data_set = "S1") => ({ candidate_id, hurdle, comparator, threshold, value, met, data_set });

test("H1 hurdle rows: name · comparator threshold · value · met / failed / not evaluated; failed first; values exactly as served", () => {
  const rows = hurdleRows([
    row("C1", "MIN_TRADES", ">=", "30", "51", true),
    row("C1", "PROFIT_FACTOR", ">=", "1.20", "2.668626765469665166973176667", null),
    row("C1", "EXPECTANCY_AFTER_COSTS", ">", "0", "-0.004288919473798301982440246471", false),
    row("C1", "BOOTSTRAP_LOWER_BOUND", ">", null, null, null),
    row("C1", "PORTFOLIO_MAX_DRAWDOWN", "<=", "0.30", "0.3842", false),
  ]);
  assert.deepEqual(rows.map((item) => item.text), [
    "EXPECTANCY_AFTER_COSTS (S1) · > 0 · -0.004288919473798301982440246471 · failed",
    "PORTFOLIO_MAX_DRAWDOWN (S1) · <= 0.30 · 0.3842 · failed",
    "PROFIT_FACTOR (S1) · >= 1.20 · 2.668626765469665166973176667 · not evaluated",
    "BOOTSTRAP_LOWER_BOUND (S1) · > not reported · not reported · not evaluated",
    "MIN_TRADES (S1) · >= 30 · 51 · met",
  ], "failed, then not evaluated, then met; served order within each; nothing rounded or filled in");
});

test("H1/H2/H3 per candidate: a protocol verdict's rows by candidate_id; no rows → reason codes + 'Hurdles not recorded in this report'; code commit as served", () => {
  const verdict = {
    verdict_id: "synthetic-t", protocol_id: "spot-candidate-tournament", protocol_version: "1", recorded_at: "2026-12-10T17:53:00Z",
    files: [], timeframe: "1d", instruments: ["BTCUSDT"], instruments_by_set: {},
    hurdles: [row("C1", "MIN_TRADES", ">=", "30", "12", false), row("C1-S5", "GOLD_RETURN", ">", "0", "0.1", true, "S5")],
    hurdles_unavailable: null, code_commit: null, code_commit_note: "not recorded in report",
    candidates: [
      { candidate_id: "C1", strategy_id: "synthetic-a", strategy_version: "1", status: "FAIL", reasons: ["H1_NOT_MET"] },
      { candidate_id: "C1-S5", strategy_id: "synthetic-a", strategy_version: "1", status: "GOLD_PASS", reasons: ["ALL_GOLD_CRITERIA_MET"] },
      { candidate_id: "C2", strategy_id: "synthetic-b", strategy_version: "1", status: "FAIL", reasons: ["H1_NOT_MET"] },
    ],
  };
  const [c1, c1s5, c2] = verdictRows({ protocolVerdicts: [verdict] });
  assert.deepEqual(c1.structured.rows.map((item) => item.text), ["MIN_TRADES (S1) · >= 30 · 12 · failed"]);
  assert.deepEqual(c1s5.structured.rows.map((item) => item.text), ["GOLD_RETURN (S5) · > 0 · 0.1 · met"]);
  assert.deepEqual(c2.structured, { rows: null, reasons: ["H1_NOT_MET"], note: HURDLES_NOT_RECORDED }, "no rows for C2: its reasons + the note");
  assert.equal(c1.codeCommit, CODE_COMMIT_NOT_RECORDED);
  // An older import: hurdles null (with the API's reason) → the fallback, never a blank.
  assert.equal(candidateHurdles({ hurdles: null, hurdles_unavailable: "imported before C-109v3" }, null, ["FAIL_REASON"]).note, HURDLES_NOT_RECORDED);
  // A field the API does not serve at all says what it needs.
  assert.equal(candidateHurdles({}, null, []).note, "Unavailable: needs hurdles in GET /api/research/forward/verdicts");
  assert.equal(codeCommitText({}), "Unavailable: needs code_commit in GET /api/research/forward/verdicts");
  assert.equal(codeCommitText({ code_commit: "0c4469c2facb866b095a4e971176ca1b3b30cdab" }), "code commit: 0c4469c2facb866b095a4e971176ca1b3b30cdab");
});
