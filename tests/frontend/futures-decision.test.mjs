// #673 Futures decisions: the request target is taken only from the served
// Futures view, and a C-107v3 entry is shown only when it is well formed and
// non-authorizing. Every input is SYNTHETIC (labelled; not real results).
import assert from "node:assert/strict";
import test from "node:test";
import { futuresDecisionTarget, futuresRecordsText, validateEntry } from "../../apps/web/src/decision-journal.mjs";
import { decisionCoin, decisionText, validateJournalPage } from "../../apps/web/src/learning-results.mjs";
import { futuresBody, futuresEntry, SHA } from "./futures-decision-fixture.mjs";

const NOW = Date.UTC(2026, 11, 12, 9, 30);
const target = (body) => futuresDecisionTarget(body, body.provenance.at(-1).fetched_at);

test("#673 target: viewed_files are the served file digests; symbol, interval and limit as served; the verbatim recording text", () => {
  const body = futuresBody({ now: NOW });
  const { ok, target: t } = target(body);
  assert.equal(ok, true);
  assert.deepEqual(t.viewedFiles, { klines: SHA.klines, premium: SHA.premium, funding: SHA.funding });
  assert.deepEqual([t.symbol, t.interval, t.limit, t.lastClose], ["BTCUSDT", "4h", 500, "2026-12-12T08:00:00Z"]);
  assert.equal(futuresRecordsText(t), "Your decision records the research data up to 2026-12-12 08:00 UTC (fetched 2026-12-12 08:03). Live candles after it are shown for context only and are not recorded.");
  const fails = [
    (b) => { delete b.provenance[0].file_sha256; }, (b) => { b.provenance[1].file_sha256 = "x"; }, (b) => { b.provenance.pop(); },
    (b) => { b.provenance.push({ ...b.provenance[0] }); }, (b) => { b.authority.execution_authorized = true; }, (b) => { delete b.authority.approval_authorized; },
    (b) => { delete b.window.limit; }, (b) => { b.market = "spot"; }, (b) => { b.provenance[0].dataset = "orderbook"; },
  ];
  for (const change of fails) {
    const bad = futuresBody({ now: NOW });
    change(bad);
    assert.equal(target(bad).ok, false, change.toString());
  }
});

test("#673 C-107v3 entry: direction, files and authority fail closed; My results shows coin and direction as served", () => {
  const request = { request_id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd", symbol: "BTCUSDT", interval: "4h", viewed_files: { ...SHA }, declared_action: "EXTERNAL_TRADE_INTENT",
    direction: "SHORT", declared_at: new Date(NOW).toISOString(), note: "" };
  const entry = futuresEntry(request, { now: NOW });
  assert.equal(validateEntry(entry), entry);
  const bad = [{ direction: null }, { direction: "BUY" }, { declared_action: "ABSTAIN" }, { execution_authorized: true }, { approval_authorized: undefined },
    { trade_facts_verified: true }, { profile: "PERSONAL_SPOT_RESEARCH" }, { recorded_at: "2026-12-14T00:00:00.000000Z" }];
  for (const changes of bad) assert.throws(() => validateEntry({ ...entry, ...changes }), /Invalid journal response/, JSON.stringify(changes));
  assert.doesNotThrow(() => validateEntry({ ...entry, declared_action: "ABSTAIN", direction: null }));
  const files = structuredClone(entry);
  files.futures_observation.files.pop();
  assert.throws(() => validateEntry(files), /Invalid journal response/, "a missing required file");
  // My results (C-107 page): coin and direction exactly as served.
  assert.equal(validateJournalPage({ items: [entry], next_cursor: null }).items.length, 1);
  assert.equal(decisionCoin(entry), "BTCUSDT 4h (Futures)");
  assert.equal(decisionText(entry), "EXTERNAL_TRADE_INTENT · SHORT");
  assert.throws(() => validateJournalPage({ items: [{ ...entry, direction: "UP" }], next_cursor: null }), /Invalid decision journal/);
  // #687 review (Codex): the action and direction must pair as served (ABSTAIN ⇔ none; a trade intent ⇔ LONG / SHORT).
  for (const changes of [{ declared_action: "ABSTAIN", direction: "LONG" }, { direction: null }, { direction: undefined }]) {
    assert.throws(() => validateJournalPage({ items: [{ ...entry, ...changes }], next_cursor: null }), /Invalid decision journal/, JSON.stringify(changes));
  }
  assert.doesNotThrow(() => validateJournalPage({ items: [{ ...entry, declared_action: "ABSTAIN", direction: null }], next_cursor: null }));
  const { futures_observation: _f, direction: _d, ...spot } = entry;
  assert.throws(() => validateJournalPage({ items: [{ ...spot, direction: "SHORT" }], next_cursor: null }), /Invalid decision journal/, "a Spot entry serves no direction");
});
