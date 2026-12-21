// #516 Fear & Greed on the desk: the view from GET /api/research/events/fear-greed.
// Every body below is SYNTHETIC (shaped like the #794/#795 endpoint; not real readings).
import assert from "node:assert/strict";
import test from "node:test";
import { bandOf, fearGreedView, STUDY_DAYS, whenText } from "../../apps/web/src/fear-greed.mjs";

const AUTHORITY = { qualification_authorized: false, approval_authorized: false, execution_authorized: false };
const body = (extra = {}) => ({
  label: "Information only — not a signal; no proven edge", source: { name: "alternative.me Crypto Fear & Greed Index", endpoint: "https://api.alternative.me/fng/", keyless: true },
  stale_after_hours: 25, fetched_at: "2026-12-21T08:51:36Z", as_of: "2026-12-21T08:51:38Z", authority: AUTHORITY, status: "AVAILABLE", reason: null, detail: null,
  today: { value: 14, label: "Extreme Fear", day: "2026-12-21", stamped_at: "2026-12-21T00:00:00Z" },
  previous: { value: 13, label: "Extreme Fear", day: "2026-12-20", stamped_at: "2026-12-20T00:00:00Z" },
  own_record: { status: "RECORDING", reason: null, days_stored: 1, first_day: "2026-12-21", last_day: "2026-12-21" }, ...extra,
});
const ok = (b) => ({ ok: true, status: 200, body: b });

test("bands: ≤25 extreme fear, 26–45 fear, 46–54 neutral, 55–74 greed, ≥75 extreme greed", () => {
  assert.deepEqual([0, 25, 26, 45, 46, 54, 55, 74, 75, 100].map((v) => bandOf(v).id),
    ["extreme-fear", "extreme-fear", "fear", "fear", "neutral", "neutral", "greed", "greed", "extreme-greed", "extreme-greed"]);
});

test("available: chip with value and the endpoint's label, coloured by band; tooltip with source, as-of in Colombo and UTC, yesterday, info-only line, own record of 180", () => {
  const view = fearGreedView(ok(body()));
  assert.equal(view.state, "AVAILABLE");
  assert.deepEqual([view.chip.text, view.chip.band], ["Fear & Greed 14 · Extreme Fear", "extreme-fear"]);
  assert.deepEqual(view.chip.short, ["F&G 14 · Extreme Fear", "F&G 14"], "shorter forms, used only when the header would wrap");
  assert.equal(view.chip.title, [
    "alternative.me Crypto Fear & Greed Index, today 14 · Extreme Fear, yesterday 13 (Extreme Fear).",
    "Bitcoin mood from price, volatility, volume and other inputs. Information only — not a signal; no proven edge.",
    `As of 21 Dec 05:30 Colombo (00:00 UTC) · updates daily · our own record: 1 day (study needs ${STUDY_DAYS})`,
  ].join("\n"));
  assert.equal(view.card.meaning, "What it means: most traders are scared. But this is not proven — practice-signal-feargreed-v1 is testing it.");
  assert.deepEqual(view.card.history, [], "no history served: the Last 7 days row stays hidden");
  assert.doesNotMatch(`${view.chip.title} ${view.card.meaning}`, /\b(buy|sell)\b/i, "no buy/sell wording");
  assert.equal(fearGreedView(ok(body({ today: { value: 80, label: "Extreme Greed", day: "2026-12-21", stamped_at: "2026-12-21T00:00:00Z" } }))).chip.band, "extreme-greed");
  assert.equal(whenText(Date.parse("2026-12-21T18:45:00Z")), "22 Dec 00:15 Colombo (18:45 UTC)");
});

test("Last 7 days only from the endpoint's recent.items (SYNTHETIC); an empty list hides the row", () => {
  const items = [14, 13, 22, 25, 29, 31, 28].map((value, i) => ({ value, label: "Fear", day: `2026-12-${String(21 - i).padStart(2, "0")}`, stamped_at: null }));
  const card = fearGreedView(ok(body({ recent: { label: "vendor history — display only", items } }))).card;
  assert.deepEqual(card.history.map((h) => h.value), [14, 13, 22, 25, 29, 31, 28]);
  assert.equal(card.recentLabel, "vendor history — display only");
  assert.deepEqual(fearGreedView(ok(body({ recent: { label: "vendor history — display only", items: [] } }))).card.history, []);
  assert.deepEqual(fearGreedView(ok(body({ recent: { label: "vendor history — display only", items: [{ value: 140, label: "Fear", day: "2026-12-21" }] } }))).card.history, [], "same per-value checks");
});

test("fail closed: stale, unavailable, disabled, unreachable or a malformed answer show no number; the reason goes in the tooltip", () => {
  const cases = [
    [body({ status: "STALE", reason: "FEAR_GREED_STALE", detail: "Fear & Greed not shown — SYNTHETIC stale", today: null, previous: null }), "Fear & Greed: stale", /SYNTHETIC stale/],
    [body({ status: "UNAVAILABLE", reason: "FEAR_GREED_HTTP", detail: "Fear & Greed unavailable — SYNTHETIC vendor down", today: null, previous: null }), "Fear & Greed: unavailable", /SYNTHETIC vendor down/],
    [body({ status: "UNAVAILABLE", reason: "FEAR_GREED_DISABLED", detail: "Fear & Greed unavailable — TRADING_PLATFORM_FEAR_GREED is disabled; nothing was read.", today: null, previous: null }), "Fear & Greed: off", /TRADING_PLATFORM_FEAR_GREED is disabled/],
    [body({ today: { value: 140, label: "Extreme Fear", day: "2026-12-21" } }), "Fear & Greed: unavailable", /failed checks/],
    [body({ today: { value: "14", label: "Extreme Fear", day: "2026-12-21" } }), "Fear & Greed: unavailable", /failed checks/],
    [body({ authority: { ...AUTHORITY, execution_authorized: true } }), "Fear & Greed: unavailable", /failed checks \(authority\)/],
  ];
  for (const [b, text, reason] of cases) {
    const view = fearGreedView(ok(b));
    assert.equal(view.chip.text, text);
    assert.equal(view.chip.band, "closed");
    assert.match(view.chip.title, reason);
    assert.doesNotMatch(view.chip.text, /\d/, "no number");
  }
  const down = fearGreedView({ ok: false, status: 0, code: null, text: "not available — the local research API is unreachable" });
  assert.deepEqual([down.chip.text, down.chip.title], ["Fear & Greed: unavailable", "Fear & Greed not available — the local research API is unreachable"]);
});
