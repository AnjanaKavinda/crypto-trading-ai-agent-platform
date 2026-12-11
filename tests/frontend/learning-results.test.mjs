// #672: the learning screens render only well-formed, non-authorizing
// responses. Every input is SYNTHETIC (labelled; not real results).
import assert from "node:assert/strict";
import test from "node:test";
import { AUTHORITY_FLAGS, CLASSIFICATIONS, linksPath, noAuthority, validateJournalPage, validateLinks, validateOutcomes, validateScoreboard } from "../../apps/web/src/learning-results.mjs";
import { journal, outcomes, scoreboard } from "./learning-fixture.mjs";

const link = (changes = {}) => ({ items: [{ classification: "FOLLOWED", signal: { artifact_id: "s" }, decision: { artifact_id: "d" }, recorded_at: "2026-12-06T09:06:00Z", signal_side: "BUY", qualification_authorized: false, approval_authorized: false, execution_authorized: false, ...changes }] });

test("#672 validation fails closed on shape, authority and number tampering; served shapes pass", () => {
  assert.equal(validateScoreboard(scoreboard()).groups.length, 2);
  assert.equal(validateOutcomes(outcomes()).items.length, 3);
  assert.equal(validateJournalPage(journal()).items.length, 3);
  assert.equal(validateLinks(link()).items.length, 1);
  const board = scoreboard();
  board.groups[0].trades.expectancy = 0.0099; // a float instead of the served decimal string
  assert.throws(() => validateScoreboard(board), /Invalid scoreboard response/);
  const unknown = scoreboard();
  unknown.groups[0].owner_decisions.PROFITABLE = { decisions: 1, compared: true };
  assert.throws(() => validateScoreboard(unknown), /Invalid scoreboard response/);
  assert.throws(() => validateOutcomes({ ...outcomes(), items: [{ ...outcomes().items[0], execution_authorized: true }] }), /Invalid signal outcomes/);
  assert.throws(() => validateOutcomes({ ...outcomes(), items: [{ ...outcomes().items[0], kind: "OPEN" }] }), /Invalid signal outcomes/);
  assert.throws(() => validateLinks(link({ classification: "PROVEN" })), /Invalid decision–signal links/);
  assert.throws(() => validateLinks(link({ execution_authorized: true })), /Invalid decision–signal links/);
  assert.deepEqual(CLASSIFICATIONS, ["FOLLOWED", "SKIPPED", "ACTED_AGAINST", "DIRECTION_NOT_RECORDED"]);
  assert.equal(linksPath("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"), "/api/research/decision-journal/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/signal-links", "the served GET path");
});

// #678 review: every served authority flag must be present and exactly false, for each record type.
test("#672 authority flags: for outcomes, journal entries, links and the signal record, one flag missing or true is rejected; all false is shown", () => {
  assert.deepEqual(AUTHORITY_FLAGS, ["qualification_authorized", "approval_authorized", "execution_authorized"]);
  const cases = {
    outcomes: [(item) => validateOutcomes({ ...outcomes(), items: [item] }), outcomes().items[0], /Invalid signal outcomes/],
    journal: [(item) => validateJournalPage({ items: [item], next_cursor: null }), journal().items[0], /Invalid decision journal/],
    links: [(item) => validateLinks({ items: [item] }), link().items[0], /Invalid decision–signal links/],
  };
  for (const [name, [check, good, message]] of Object.entries(cases)) {
    assert.doesNotThrow(() => check(good), `${name}: all three false is shown`);
    for (const flag of AUTHORITY_FLAGS) {
      const { [flag]: _dropped, ...missing } = good;
      assert.throws(() => check(missing), message, `${name}: ${flag} missing is rejected`);
      assert.throws(() => check({ ...good, [flag]: true }), message, `${name}: ${flag} true is rejected`);
      assert.throws(() => check({ ...good, [flag]: "false" }), message, `${name}: ${flag} not a boolean is rejected`);
    }
  }
  // The C-110 signal record (GET /api/signals/{id}) uses the same rule.
  const signal = { strategy_id: "s", symbol: "BTCUSDT", timeframe: "1d", qualification_authorized: false, approval_authorized: false, execution_authorized: false };
  assert.equal(noAuthority(signal), true);
  for (const flag of AUTHORITY_FLAGS) {
    const { [flag]: _dropped, ...missing } = signal;
    assert.equal(noAuthority(missing), false);
    assert.equal(noAuthority({ ...signal, [flag]: true }), false);
  }
});
