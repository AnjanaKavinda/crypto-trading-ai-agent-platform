// #516 live-check fixes (items 1-4). SYNTHETIC data, no network.
import assert from "node:assert/strict";
import test from "node:test";
import { chartCoverage, researchContext } from "../../apps/web/src/practice-signals.mjs";
import { futuresRefreshView } from "../../apps/web/src/futures-data.mjs";
import { drawPracticeBoxes } from "../../apps/web/src/practice-boxes.mjs";

test("item 1: before the chart's perpetual or timeframe is resolved, nothing is said about it (never 'null is not evaluated')", () => {
  const body = { coins: ["BTCUSDT"] };
  assert.deepEqual(chartCoverage(body, { market: "usdm", symbol: null, timeframe: "4h" }), { evaluated: false, text: null });
  assert.deepEqual(chartCoverage(body, { market: "usdm", symbol: "BTCUSDT", timeframe: null }), { evaluated: false, text: null });
  assert.deepEqual(chartCoverage(body, { market: "usdm", symbol: "BTCUSDT", timeframe: "4h" }), { evaluated: true, text: null });
});

test("item 2: the Futures auto-refresh chip from the API's freshness fields, fail-closed (on / stale / off / overdue / not reported)", () => {
  const now = Date.parse("2026-12-18T18:20:00Z"); // 23:50 Colombo
  const body = { as_of: "2026-12-18T18:00:00Z", next_update_expected_at: "2026-12-18T19:00:40Z", stale: false, stale_reason: null };
  const on = futuresRefreshView(body, "1h", now);
  assert.equal(on.state, "on");
  // Short chip text (the header row has no room to spare); the full state is in the title.
  assert.equal(on.text, "Auto-refresh: on · next 19 Dec 00:30");
  assert.match(on.title, /^Auto-refresh on · Futures 1h · as of 23:30 · next 19 Dec 00:30 \(Colombo\)\./);
  assert.match(on.title, /Data as of 2026-12-18T18:00:00Z; next update expected 2026-12-18T19:00:40Z \(UTC\)/);
  const stale = futuresRefreshView({ ...body, stale: true, stale_reason: "OUT_OF_DATE: the 1h candles end at 2026-12-18 12:00 UTC. Last refresh failed: SYNTHETIC." }, "1h", now);
  assert.equal(stale.state, "failed");
  assert.equal(stale.text, "Auto-refresh: data stale");
  assert.match(stale.title, /^Futures 1h data stale, as of 23:30 \(Colombo\)\. OUT_OF_DATE: .*Last refresh failed: SYNTHETIC\./);
  assert.equal(futuresRefreshView({ ...body, next_update_expected_at: null }, "1h", now).state, "off");
  const overdue = futuresRefreshView(body, "1h", Date.parse("2026-12-18T19:16:00Z"));
  assert.equal(overdue.state, "failed");
  assert.equal(overdue.text, "Auto-refresh: overdue");
  assert.equal(futuresRefreshView(body, "1h", Date.parse("2026-12-18T19:14:00Z")).state, "on", "within 15 minutes of the expected update");
  assert.equal(futuresRefreshView({ perp_candles: [] }, "1h", now).state, "unavailable", "fields not served: never 'on'");
});

test("item 3: mini-chart context from the Futures research data: up to 50 candles around the signal, ending 10 after it; nothing when the signal is older than the served window", async () => {
  const H = 3_600_000;
  const start = Date.parse("2026-12-10T00:00:00Z");
  const rows = Array.from({ length: 200 }, (_, i) => ({ open_time: new Date(start + i * 4 * H).toISOString(), open: "100", high: "101", low: "99", close: "100.5" })); // SYNTHETIC
  const asked = [];
  const readFutures = async (_fetcher, coin, interval, limit) => { asked.push([coin, interval, limit]); return { body: { perp_candles: rows, as_of: "2026-12-18T16:00:00Z" } }; };
  const signal = { coin: "BTCUSDT", timeframe: "4h", candle_close_time: new Date(start + 101 * 4 * H).toISOString() }; // the candle at index 100
  const context = await researchContext(readFutures, null, signal);
  assert.deepEqual(asked, [["BTCUSDT", "4h", 500]]);
  assert.equal(context.candles.length, 50);
  assert.equal(context.candles.at(-1).open_time, rows[110].open_time, "ends 10 candles after the signal");
  assert.equal(context.asOf, "2026-12-18T16:00:00Z");
  const recent = await researchContext(readFutures, null, { ...signal, candle_close_time: new Date(start + 200 * 4 * H).toISOString() });
  assert.equal(recent.candles.at(-1).open_time, rows[199].open_time, "a recent signal: up to the newest served candle");
  assert.equal(await researchContext(readFutures, null, { ...signal, candle_close_time: new Date(start - 10 * 4 * H).toISOString() }), null);
  assert.equal(await researchContext(async () => ({ error: { status: 503 } }), null, signal), null, "not readable: stored candles only");
});

// A minimal SVG DOM, enough for drawPracticeBoxes.
class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.dataset = {}; this.textContent = ""; this.ownerDocument = DOC; }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return this.attrs[name] ?? null; }
  append(...nodes) { this.children.push(...nodes); }
  addEventListener() {}
  all(test) { return this.children.flatMap((child) => [...(test(child) ? [child] : []), ...child.all(test)]); }
}
const DOC = { createElementNS: (_, tag) => new Node(tag) };

test("item 4: a box narrower than its labels draws no label over the candles; the numbers are in the badge tooltip", () => {
  const svg = new Node("svg");
  const under = new Node("div");
  const g = {
    svgNode: (tag, attrs = {}) => { const node = new Node(tag); for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v); return node; },
    clipUrl: "url(#c)", priceY: (price) => 500 - Number(price), xOfTime: (ms) => (ms === Date.parse("2026-12-18T12:00:00Z") ? 760 : ms === Date.parse("2026-12-18T00:00:00Z") ? 100 : null),
    plotRight: 800, textRight: 740, spacing: 8, timeframeMs: 4 * 3_600_000, width: 900, height: 600, paneHeight: 500, onOpen() {},
  };
  const plan = { entry: "100", stop: "60", target: "180", reward_to_risk: "2.0" };
  const signal = (id, close) => ({ signal_id: id, status: "TRIGGERED", setup: "S1", setup_name: "SYNTHETIC", side: "LONG", stars: 2, label: "Practice — not validated", coin: "BTCUSDT", timeframe: "4h", candle_close_time: close, plan });
  drawPracticeBoxes(svg, under, [signal("narrow", "2026-12-18T16:00:00Z"), signal("wide", "2026-12-18T04:00:00Z")], g);
  const groups = svg.all((node) => String(node.attrs.class ?? "").startsWith("practice-box-texts"));
  const byId = Object.fromEntries(groups.map((node) => [node.attrs["data-signal-id"], node]));
  assert.equal(byId.narrow.children.length, 0, "narrow box (40 px): no label drawn left of it over the candles");
  assert.equal(byId.narrow.dataset.hidden, "3");
  assert.ok(byId.wide.children.length > 0, "wide box: labels inside");
  assert.ok(byId.wide.children.every((text) => text.attrs["text-anchor"] === "start" && Number(text.attrs.x) >= 100));
  const titles = svg.all((node) => node.tag === "title").map((node) => node.textContent);
  assert.ok(titles.every((title) => /entry 100 · stop 60 · target 180 \(\+2\.0R\)/.test(title)), JSON.stringify(titles));
});
