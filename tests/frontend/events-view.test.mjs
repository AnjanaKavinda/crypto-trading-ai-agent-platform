// Event calendar + Binance announcements (#516): pure views of the events API.
// events-fixture.json is SYNTHETIC: bodies produced by the #735-#738 backend
// code from the committed calendar and synthetic announcements and klines.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { readEvents } from "../../apps/web/src/events-api.mjs";
import {
  announcementApplies, announcementRows, chartMarket, chipView, colomboText, countdownText, decisionWarning, eventMarkers,
  reactionRows, upcomingRows, utcText,
} from "../../apps/web/src/events-view.mjs";

const F = JSON.parse(readFileSync(new URL("./events-fixture.json", import.meta.url), "utf8"));
const item = (prefix) => F.announcements.items.find((entry) => entry.id.startsWith(prefix));

test("countdown and times: Colombo (UTC+5:30) with UTC", () => {
  assert.deepEqual([countdownText(15120), countdownText(2700), countdownText(2 * 86400 + 5 * 3600 + 60), countdownText(6 * 86400 + 100), countdownText(0)],
    ["4h 12m", "45m", "2d 5h", "6d", "now"]);
  assert.equal(colomboText("2027-01-08T13:30:00Z"), "Fri 8 Jan 19:00");
  assert.equal(utcText("2027-01-08T13:30:00Z"), "13:30 UTC");
});

test("header chip: the next high-impact event, amber within 24h, red within 60m, ticking locally", () => {
  assert.deepEqual(({ ...chipView(F.upcomingAmber), title: undefined }), { text: "NFP in 4h 12m", level: "AMBER", title: undefined });
  assert.match(chipView(F.upcomingAmber).title, /Employment Situation.*Fri 8 Jan 19:00 Colombo \(13:30 UTC\).*Official schedule.*bls\.gov/);
  assert.deepEqual([chipView(F.upcomingRed).text, chipView(F.upcomingRed).level], ["NFP in 45m", "RED"]);
  assert.equal(chipView(F.upcomingAmber, 15120 - 1800).level, "RED", "30 minutes left after ticking");
  assert.equal(chipView(F.upcomingNone).level, "NONE");
});

test("upcoming rows carry countdown, local time, impact and source; Fed practice is labelled", () => {
  const rows = upcomingRows(F.upcomingNone);
  assert.ok(rows.length > 0 && rows.every((row) => row.source.startsWith("https://") && row.countdown.startsWith("in ")));
  const fed = upcomingRows(F.calendarAll, 0, 200).find((row) => /FOMC|Federal|press/i.test(row.name));
  assert.equal(fed.basis, "Fed practice, not official schedule");
});

test("announcements: none-of-yours is listed but not highlighted; Q1 which chart draws which item", () => {
  const rows = announcementRows(F.announcements);
  assert.deepEqual(rows.map((row) => row.highlighted), F.announcements.items.map((entry) => entry.tag !== "none_of_yours"));
  assert.deepEqual(announcementRows(F.announcementsUnavailable), []);
  const spotBtc = chartMarket({ symbol: "BTCUSDT" });
  const perpBtc = chartMarket({ symbol: "BTCUSDT", futures: true });
  const perpSol = chartMarket({ symbol: "SOLUSDT", futures: true });
  assert.deepEqual(["c", "a", "d", "b"].map((code) => announcementApplies(item(code), spotBtc)), [true, false, false, false]);
  assert.deepEqual(["c", "a", "d", "b"].map((code) => announcementApplies(item(code), perpBtc)), [true, true, true, false]);
  assert.equal(announcementApplies(item("c"), perpSol), false);
});

test("reactions: served status per event type for the chart's perpetual; PAXG reads XAUUSDT (Q3)", () => {
  assert.deepEqual(chartMarket({ symbol: "PAXGUSDT", gold: true }), { symbol: "PAXGUSDT", reactionSymbol: "XAUUSDT", label: "measured on XAUUSDT perpetual", futures: false });
  assert.equal(chartMarket({ symbol: "ETHUSDT" }).label, "measured on ETHUSDT perpetual");
  assert.equal(chartMarket({ symbol: "ETHUSDT", futures: true }).label, null);
  const rows = reactionRows(F.reactions, chartMarket({ symbol: "BTCUSDT" }));
  const ppi = rows.find((row) => row.type === "ppi");
  assert.deepEqual([ppi.label, ppi.n, ppi.average, ppi.baseline, ppi.status], ["US PPI", 1, "2.00%", "2.00% (n=1)", "too few to conclude (need 12)"]);
  assert.ok(reactionRows(F.reactions, chartMarket({ symbol: "PAXGUSDT", gold: true })).length > 0, "gold shows XAUUSDT rows");
});

test("markers: calendar events and the chart's Binance items, with the recorded reaction on hover", () => {
  const data = { calendar: F.calendarAll, announcements: F.announcements, reactions: F.reactions };
  const spot = eventMarkers(data, { symbol: "BTCUSDT" });
  assert.equal(spot.filter((marker) => marker.kind === "calendar").length, F.calendarAll.events.length);
  assert.deepEqual(spot.filter((marker) => marker.kind === "binance").map((marker) => marker.id), [`binance-${item("c").id}`]);
  const ppi = spot.find((marker) => marker.id === "ppi-2026-12-15");
  assert.equal(ppi.tag, "PPI");
  assert.match(ppi.lines.join("\n"), /Producer Price Index \(PPI\)\nTue 15 Dec 19:00 Colombo \(13:30 UTC\)\nsource: https:\/\/www\.bls\.gov\/[\s\S]*Recorded reaction \(BTCUSDT, measured on BTCUSDT perpetual\)\n\+5m return 0\.00% · range 2\.00%[\s\S]*\+1h return 0\.00% · range 2\.00%\nnormal-hour range \(median\) 2\.00%/);
  const fed = spot.find((marker) => marker.tag === "FED");
  assert.ok(fed.lines.includes("Fed practice, not official schedule"));
  const perp = eventMarkers(data, { symbol: "BTCUSDT", futures: true });
  assert.equal(perp.filter((marker) => marker.kind === "binance").length, 3);
  assert.equal(eventMarkers({ ...data, announcements: F.announcementsUnavailable }, { symbol: "BTCUSDT", futures: true }).filter((marker) => marker.kind === "binance").length, 3,
    "recorded Binance events still draw while the live list is unavailable");
});

test("decision reminder: amber/red high-impact events and Binance notices for this market (publish time)", () => {
  const amber = decisionWarning({ upcoming: F.upcomingAmber, announcements: F.announcements }, { symbol: "BTCUSDT" }, 0, Date.parse("2026-12-15T09:18:00Z"));
  assert.equal(amber.level, "AMBER");
  assert.match(amber.events[0].text, /^Employment Situation \(jobs report, NFP\) in 4h 12m — Fri 8 Jan 19:00 Colombo \(13:30 UTC\)\.$/);
  assert.deepEqual(amber.notices, [], "an all-USDⓈ-M notice does not apply to a Spot chart");
  assert.equal(decisionWarning({ upcoming: F.upcomingRed }, { symbol: "BTCUSDT" }).level, "RED");
  const perp = decisionWarning({ upcoming: F.upcomingNone, announcements: F.announcements }, { symbol: "BTCUSDT", futures: true }, 0, Date.parse("2026-12-15T09:18:00Z"));
  assert.equal(perp.level, "AMBER");
  assert.deepEqual(perp.notices.map((notice) => notice.text), [
    "Binance: Binance Futures Scheduled System Maintenance (affects all USDⓈ-M) — published 7h ago — check the notice for the exact window.",
  ]);
  assert.equal(decisionWarning({ upcoming: F.upcomingNone, announcements: F.announcements }, { symbol: "BTCUSDT", futures: true }, 0, Date.parse("2026-12-17T09:18:00Z")).level, "NONE", "older than 24h");
});

test("reads never throw: a missing route reads as not available yet", async () => {
  const reply = (status, body) => async () => ({ ok: status === 200, status, json: async () => body });
  assert.match((await readEvents(reply(404, { detail: "Not Found" }), "upcoming")).text, /^not available yet/);
  assert.match((await readEvents(reply(421, { code: "LOCAL_HOST_REQUIRED" }), "upcoming")).text, /^not available yet/);
  assert.match((await readEvents(reply(422, F.notCovered.body), "upcoming")).text, /^unavailable — EVENT_CALENDAR_NOT_COVERED — .*unknown, not absent/);
  assert.match((await readEvents(async () => { throw new TypeError("offline"); }, "upcoming")).text, /unreachable/);
  assert.equal((await readEvents(reply(200, F.upcomingNone), "upcoming")).ok, true);
});
