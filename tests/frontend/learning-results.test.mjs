// #672: the learning screens render only well-formed, non-authorizing
// responses. Every input is SYNTHETIC (labelled; not real results).
import assert from "node:assert/strict";
import test from "node:test";
import { AUTHORITY_FLAGS, candidatesPath, CLASSIFICATIONS, linksPath, noAuthority, OUTCOMES_PATH, validateCandidates, validateJournalPage, validateLinks, validateOutcomes, validateSaved, validateScoreboard } from "../../apps/web/src/learning-results.mjs";
import { candidates, ENTRY, ID, journal, link as servedLink, outcomes, scoreboard } from "./learning-fixture.mjs";

const link = (changes = {}) => ({ items: [{ classification: "FOLLOWED", signal: { artifact_id: "s" }, decision: { artifact_id: "d" }, recorded_at: "2026-12-06T09:06:00Z", signal_side: "BUY", qualification_authorized: false, approval_authorized: false, execution_authorized: false, linked_after_outcome: null, outcome_known_at: null, ...changes }] });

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

// #672 part 2 (LM1d, #676): the served fields are required and must agree with
// each other as origin/dev serves them; nothing is derived when they are absent.
test("#672 LM1d validation: candidates, the saved link, the linked-after-outcome mark, the replayed-exit flag, pending rows and excluded counts fail closed", () => {
  assert.equal(OUTCOMES_PATH, "/api/research/signal-outcomes?include_pending=true", "the API's pending option");
  assert.equal(candidatesPath(ENTRY.unlinked), `/api/research/decision-journal/${ENTRY.unlinked}/signal-candidates`);
  assert.equal(validateCandidates(candidates()).items.length, 3);
  const badCandidate = (change) => { const body = candidates(); Object.assign(body.items[1], change); return () => validateCandidates(body); };
  for (const change of [{ qualification_authorized: true }, { approval_authorized: "false" }, { already_linked: undefined }, { outcome_status: "won" },
    { outcome_status: "open" }, { linked_after_outcome_if_linked_now: null }, { outcome_known_at: null }, { side: "LONG" }]) {
    assert.throws(badCandidate(change), /Invalid signal candidates/, JSON.stringify(change));
  }
  assert.doesNotThrow(badCandidate({ qualification_authorized: false }), "a flag served as exactly false is accepted");
  // Links: the mark is true / false with outcome_known_at, or null without it.
  assert.doesNotThrow(() => validateLinks({ items: [servedLink(ENTRY.linked, ID.trade, "FOLLOWED", "BUY", true), servedLink(ENTRY.linked, ID.trade, "FOLLOWED", "BUY", false)] }));
  for (const change of [{ linked_after_outcome: undefined }, { linked_after_outcome: "true" }, { outcome_known_at: null }, { linked_after_outcome: null }]) {
    assert.throws(() => validateLinks({ items: [{ ...servedLink(ENTRY.linked, ID.trade, "FOLLOWED", "BUY", true), ...change }] }), /Invalid decision–signal links/, JSON.stringify(change));
  }
  // The POST reply: the stored link for exactly this decision and signal.
  const reply = { label: "L", created: true, link: servedLink(ENTRY.unlinked, ID.trade, "FOLLOWED", "BUY") };
  assert.equal(validateSaved(reply, ENTRY.unlinked, ID.trade), reply);
  assert.throws(() => validateSaved(reply, ENTRY.unlinked, ID.open), /Invalid saved link/, "another signal");
  assert.throws(() => validateSaved({ ...reply, created: undefined }, ENTRY.unlinked, ID.trade), /Invalid saved link/);
  assert.throws(() => validateSaved({ ...reply, link: { ...reply.link, execution_authorized: true } }, ENTRY.unlinked, ID.trade), /Invalid saved link/);
  // Outcomes: the replayed-exit lookup and its flag agree; pending rows are served pending.
  const badOutcome = (index, change) => () => { const body = outcomes(); Object.assign(body.items[index], change); return validateOutcomes(body); };
  for (const [index, change] of [[1, { stored_exit_lookup: undefined }], [1, { replay_exit_differs: null }], [1, { stored_exit_time: null }], [1, { stored_exit_lookup: "NOT_APPLICABLE", replay_exit_differs: null, stored_exit_time: null }],
    [2, { stored_exit_lookup: "FOUND" }], [1, { stored_exit_lookup: "NONE_STORED" }]]) {
    assert.throws(badOutcome(index, change), /Invalid signal outcomes/, JSON.stringify(change));
  }
  assert.doesNotThrow(badOutcome(1, { stored_exit_lookup: "NOT_SCANNED", replay_exit_differs: null, stored_exit_time: null }));
  for (const change of [{ pending: undefined }, { pending_total: undefined }, { pending_scan_complete: "yes" }]) {
    assert.throws(() => validateOutcomes({ ...outcomes(), ...change }), /Invalid signal outcomes/, JSON.stringify(change));
  }
  for (const change of [{ status: "settled" }, { execution_authorized: true }, { signal_created_at: undefined }]) {
    assert.throws(() => { const body = outcomes(); Object.assign(body.pending[0], change); validateOutcomes(body); }, /Invalid signal outcomes/, JSON.stringify(change));
  }
  // Scoreboard: excluded_after_outcome per classification and in decision_links.
  const noExcluded = scoreboard();
  delete noExcluded.groups[0].owner_decisions.SKIPPED.excluded_after_outcome;
  assert.throws(() => validateScoreboard(noExcluded), /Invalid scoreboard/);
  assert.throws(() => validateScoreboard({ ...scoreboard(), decision_links: { current: 2, pending_outcome: 1 } }), /Invalid scoreboard/);
  assert.doesNotThrow(() => validateScoreboard({ ...scoreboard(), decision_links: null }), "no link store: null, as served");
});
