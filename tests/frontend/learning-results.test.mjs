// #672: the learning screens render only well-formed, non-authorizing
// responses. Every input is SYNTHETIC (labelled; not real results).
import assert from "node:assert/strict";
import test from "node:test";
import { CLASSIFICATIONS, linksPath, validateJournalPage, validateLinks, validateOutcomes, validateScoreboard } from "../../apps/web/src/learning-results.mjs";
import { journal, outcomes, scoreboard } from "./learning-fixture.mjs";

const link = (changes = {}) => ({ items: [{ classification: "FOLLOWED", signal: { artifact_id: "s" }, decision: { artifact_id: "d" }, recorded_at: "2026-12-06T09:06:00Z", signal_side: "BUY", execution_authorized: false, ...changes }] });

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
  assert.throws(() => validateJournalPage({ items: [{ entry_id: "x", recorded_at: "t", declared_action: "BUY", execution_authorized: true }], next_cursor: null }), /Invalid decision journal/);
  assert.deepEqual(CLASSIFICATIONS, ["FOLLOWED", "SKIPPED", "ACTED_AGAINST", "DIRECTION_NOT_RECORDED"]);
  assert.equal(linksPath("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"), "/api/research/decision-journal/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/signal-links", "the served GET path");
});
