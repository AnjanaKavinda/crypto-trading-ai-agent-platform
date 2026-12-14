// #705: recorded (OF5) order-flow history on the desk: the client, the
// limits, the merge with live cells and the footprint drawing. Every API
// body below is SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import {
  bookFromBody, bookPages, createRecorderHistory, footprintFromBody, MAX_BOOK_SNAPSHOTS, MAX_FOOTPRINT_BARS, MAX_FOOTPRINT_DAYS,
  mergeRecordedFootprint, RECORDER_LABEL, recordedStatusText, utcDays,
} from "../../apps/web/src/recorder-history.mjs";
import { drawFootprint } from "../../apps/web/src/panel-layers.mjs";

const H = 3_600_000;
const DAY = 24 * H;
const D0 = Date.UTC(2026, 11, 11); // SYNTHETIC days 2026-12-11 and -12
// SYNTHETIC footprint body shaped like GET /api/research/recorder/usdm/BTCUSDT/footprint (1h).
const footprintBody = (day, bars) => ({ label: RECORDER_LABEL, evidence: false, market: "usdm", symbol: "BTCUSDT", timeframe: "1h", row: "1",
  columns: ["price", "buy_volume", "sell_volume", "buy_trades", "sell_trades"], bars, provenance: [{ day }] });
const ok = (t, rows) => ({ t, status: "OK", rows, buy_volume: "0", sell_volume: "0" });

test("footprint body: cells exactly as served (bid = sell volume, ask = buy volume); GAP kept; anything off-contract draws nothing", () => {
  const body = footprintBody("2026-12-11", [ok(D0, [["100000", "1.25", "0.5", 3, 2], ["100001", "0", "2", 0, 1]]), { t: D0 + H, status: "GAP", gap_minutes: 12 }]);
  const parsed = footprintFromBody(body, { market: "futures", symbol: "BTCUSDT", timeframe: "1h" });
  assert.deepEqual([...parsed.bars[0].cells], [["100000", { bid: 0.5, ask: 1.25 }], ["100001", { bid: 2, ask: 0 }]]);
  assert.deepEqual(parsed.bars[1], { t: D0 + H, status: "GAP", gapMinutes: 12 });
  for (const broken of [{ ...body, label: "x" }, { ...body, evidence: true }, { ...body, market: "spot" }, { ...body, timeframe: "4h" }, { ...body, columns: ["price"] },
    { ...body, bars: [{ t: D0 + 1, status: "OK", rows: [] }] }, { ...body, bars: [{ t: D0, status: "GAP", gap_minutes: 0 }] }]) {
    assert.equal(footprintFromBody(broken, { market: "futures", symbol: "BTCUSDT", timeframe: "1h" }), null);
  }
});

test("book body: snapshots as served (size = bid + ask), GAP kept; pages never exceed the 4320-snapshot limit or a UTC day", () => {
  const body = { label: RECORDER_LABEL, evidence: false, market: "spot", symbol: "ETHUSDT", row: "0.5", every_seconds: 5, columns: ["price", "bid_size", "ask_size"],
    snapshots: [{ t: D0, status: "OK", bid: "1", ask: "2", lo: "1999", hi: "2001", rows: [["1999.5", "3", "0"], ["2000", "0", "4.5"]] }, { t: D0 + 5000, status: "GAP", reason: "BOOK_RESYNC" }] };
  const parsed = bookFromBody(body, { market: "spot", symbol: "ETHUSDT" });
  assert.deepEqual(parsed.snapshots[0].rows, [[1999.5, 3], [2000, 4.5]]);
  assert.deepEqual(parsed.snapshots[1], { t: D0 + 5000, status: "GAP", reason: "BOOK_RESYNC" });
  const pages = bookPages(D0 + 22.5 * H, D0 + DAY + 1.2 * H);
  assert.ok(pages.every((page) => (page.end - page.start) / 5000 <= MAX_BOOK_SNAPSHOTS && Math.floor(page.start / DAY) === Math.floor((page.end - 1) / DAY)), JSON.stringify(pages));
  assert.equal(pages[0].start, D0 + 22 * H);
  assert.deepEqual(utcDays(D0 - 40 * DAY, D0 + 1).length, MAX_FOOTPRINT_DAYS, "at most 31 days");
});

// A SYNTHETIC fetcher: records every request and answers from `routes`.
function fakeFetcher(routes) {
  const calls = [];
  const fetcher = async (url) => {
    const path = new URL(url).pathname + new URL(url).search;
    calls.push(path);
    const [status, body] = routes(new URL(url));
    return { ok: status === 200, status, json: async () => body };
  };
  return { fetcher, calls };
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("store: unlisted day = not pulled, listed unverified = unverified (no request); 404 / 422 answers too; one request per day, within the limits", async () => {
  const { fetcher, calls } = fakeFetcher((url) => {
    if (url.pathname.endsWith("/days")) return [200, { label: RECORDER_LABEL, evidence: false, days: [
      { day: "2026-12-09", verified: true, reason: null }, { day: "2026-12-10", verified: false, reason: "sha256 mismatch" },
      { day: "2026-12-11", verified: true, reason: null }, { day: "2026-12-12", verified: true, reason: null }] }];
    const start = url.searchParams.get("start");
    if (start.startsWith("2026-12-09")) return [404, { code: "RECORDER_DAY_MISSING" }];
    if (start.startsWith("2026-12-11")) return [422, { code: "RECORDER_DAY_UNVERIFIED" }];
    return [200, footprintBody("2026-12-12", [ok(D0 + DAY, [["100000", "1", "1", 1, 1]])])];
  });
  const store = createRecorderHistory({ fetcher });
  const ask = () => store.footprint({ market: "futures", symbol: "BTCUSDT", timeframe: "1h", from: D0 - 3 * DAY + H, to: D0 + 2 * DAY });
  ask();
  await settle(); ask(); await settle(); await settle();
  const view = ask();
  assert.deepEqual(view.days.map((item) => [item.day, item.state]), [["2026-12-08", "not-pulled"], ["2026-12-09", "not-pulled"], ["2026-12-10", "unverified"], ["2026-12-11", "unverified"], ["2026-12-12", "ok"]]);
  assert.equal(view.bars.length, 1);
  const footprintCalls = calls.filter((path) => path.includes("/footprint"));
  assert.deepEqual(footprintCalls.map((path) => decodeURIComponent(path).match(/start=(\d{4}-\d{2}-\d{2})/)[1]).sort(), ["2026-12-09", "2026-12-11", "2026-12-12"], "listed, verified days only; once each");
  for (const path of footprintCalls) {
    const url = new URL(path, "http://x");
    const span = Date.parse(url.searchParams.get("end")) - Date.parse(url.searchParams.get("start"));
    assert.ok(span === DAY && span / H <= MAX_FOOTPRINT_BARS, path);
  }
  assert.match(recordedStatusText(view, store.days()), /^recorded \(OF5\) — not evidence · 1 day drawn · 2 days not pulled yet — run recorder-pull · 2 days unverified \(nothing drawn\) · Recorded days: 3 \(last 2026-12-12\)$/);
  assert.equal(store.footprint({ market: "spot", symbol: "SOLUSDT", timeframe: "1h", from: D0, to: D0 + H }).status, "unsupported");
  assert.equal(store.footprint({ market: "spot", symbol: "BTCUSDT", timeframe: "2h", from: D0, to: D0 + H }).status, "unsupported");
});

test("merge: recorded bars as served; live cells only after connect or where nothing was recorded; GAP kept; handover at the last recorded bar's end", () => {
  const recordedCells = new Map([["100000", { bid: 1, ask: 2 }]]);
  const recorded = { status: "ready", minutes: 60, row: 1, days: [], bars: [{ t: D0, status: "OK", cells: recordedCells }, { t: D0 + H, status: "GAP", gapMinutes: 60 }, { t: D0 + 2 * H, status: "GAP", gapMinutes: 5 }] };
  const live = { connectedAt: D0 + 2 * H + 30 * 60_000, footprint: new Map([[D0, new Map([["1", { bid: 9, ask: 9 }]])], [D0 + 2 * H, new Map([["100002", { bid: 0.1, ask: 0.2 }]])], [D0 + 3 * H, new Map([["100003", { bid: 1, ask: 1 }]])]]) };
  const merged = mergeRecordedFootprint(live, recorded);
  assert.equal(merged.footprint.get(D0), recordedCells, "the recorded bar wins over a partial live one");
  assert.equal(merged.footprint.get(D0 + 3 * H), live.footprint.get(D0 + 3 * H), "after connect: live");
  assert.equal(merged.footprint.get(D0 + 2 * H), live.footprint.get(D0 + 2 * H), "nothing recorded there (GAP): the partial live cells");
  assert.deepEqual([...merged.recorded.gaps], [[D0 + H, 60]], "a GAP without live cells stays a GAP");
  assert.equal(merged.recorded.until, D0 + H);
  // Live view off: recorded only.
  const off = mergeRecordedFootprint(null, recorded);
  assert.equal(off.liveConnected, false);
  assert.equal(off.footprint.get(D0), recordedCells);
});

function fakeDocument() {
  const make = (tag) => ({ tag, attributes: {}, children: [], textContent: "", setAttribute(key, value) { this.attributes[key] = value; }, append(...items) { this.children.push(...items); }, prepend(...items) { this.children.unshift(...items); }, get firstChild() { return this.children[0]; } });
  return { createElementNS: (_, tag) => make(tag), make };
}
const all = (node) => [node, ...node.children.flatMap(all)];
const cls = (node) => String(node.attributes.class ?? "");

test("footprint drawing: recorded cells drawn exactly as served, GAP a hatched column with no cells, handover line, earlier candles keep 'never estimated'", () => {
  const document = fakeDocument();
  const svg = document.make("svg");
  const candle = (index, low, high) => ({ source: { open_time: new Date(D0 + index * H).toISOString(), close_time: new Date(D0 + (index + 1) * H - 1).toISOString() },
    values: { open: { numeric: low + 1 }, close: { numeric: high - 1 }, high: { numeric: high }, low: { numeric: low } } });
  const candles = [candle(-1, 99990, 100010), candle(0, 99995, 100008), candle(1, 99990, 100005), candle(2, 99992, 100006)];
  const priceY = (price) => (100020 - price) * 10;
  const g = { svg, candles, allCandles: candles, spacing: 100, left: 0, plotWidth: 400, priceTop: 0, priceHeight: 400, priceMin: 99980, priceMax: 100020,
    xOf: (index) => 50 + index * 100, priceY, timeX: (ms) => 50 + ((ms - (D0 - H)) / H - 0.5) * 100 };
  const recorded = { status: "ready", minutes: 60, row: 1, days: [], bars: [{ t: D0, status: "OK", cells: new Map([["100000", { bid: 1.5, ask: 2.25 }], ["100003", { bid: 0, ask: 4 }]]) }, { t: D0 + H, status: "GAP", gapMinutes: 17 }] };
  const live = { connectedAt: D0 + 2 * H, footprint: new Map([[D0 + 2 * H, new Map([["100001.5", { bid: 0.5, ask: 0.5 }]])]]) };
  drawFootprint(document, g, mergeRecordedFootprint(live, recorded), { step: "1", recordedText: "recorded (OF5) — not evidence · 1 day drawn" });
  const nodes = all(svg);
  const recordedCells = nodes.filter((node) => cls(node).includes("footprint-cell") && cls(node).includes("recorded"));
  assert.deepEqual(recordedCells.map((node) => [Number(node.attributes["data-low"]), Number(node.attributes["data-bid"]), Number(node.attributes["data-ask"])]).sort(), [[100000, 1.5, 2.25], [100003, 0, 4]], "served cells, unchanged");
  // Auto rows: rounded up to a multiple of the recorded row (an ETH-like 0.1 row here; the auto step alone would be 0.25).
  const eth = fakeDocument();
  const ethSvg = eth.make("svg");
  drawFootprint(eth, { ...g, svg: ethSvg, priceMin: 99999, priceMax: 100001, priceHeight: 112 }, mergeRecordedFootprint(null, { ...recorded, row: 0.1 }), { step: "auto" });
  const bucket = Number(all(ethSvg).find((node) => cls(node).startsWith("footprint-layer")).attributes["data-bucket"]);
  assert.ok(Math.abs(bucket / 0.1 - Math.round(bucket / 0.1)) < 1e-9, `rows ${bucket} are a multiple of the 0.1 recorded row`);
  const gap = nodes.find((node) => cls(node) === "recorded-gap");
  assert.equal(Number(gap.attributes["data-gap-minutes"]), 17);
  assert.match(gap.attributes.fill, /^url\(#recorded-gap-\d+\)$/, "hatched, never filled with values");
  assert.ok(!nodes.some((node) => cls(node).includes("footprint-cell") && Math.abs(Number(node.attributes.x) - 250) < 50), "no cell in the GAP slot");
  assert.ok(nodes.some((node) => cls(node) === "recorded-gap-label" && node.textContent === "GAP — 17 min not recorded"));
  const handover = nodes.find((node) => cls(node) === "recorded-until-label");
  assert.equal(handover.textContent, "recorded until 01:00 UTC | live");
  assert.equal(nodes.find((node) => node.attributes["data-reason"] === "before-connect")?.attributes["data-reason"], "before-connect", "the candle before the recorder keeps its label");
  assert.equal(nodes.find((node) => cls(node) === "footprint-recorded-status").textContent, "recorded (OF5) — not evidence · 1 day drawn");
});

// #705 review (Codex, bookmap-panel.mjs:402): the recorded book layer's cache key
// sampled priceToY(0) (NaN in log mode) and priceToY(1) only, so two log ranges
// with the same sample reused a stale canvas (levels at the wrong prices).
test("recorded book layer key: every projection change (log ranges with an equal old sample, linear vs log) gives a new key", async () => {
  const { recordedLayerKey } = await import("../../apps/web/src/bookmap-panel.mjs");
  const { priceProjection } = await import("../../apps/web/src/bookmap-view.mjs");
  const height = 400;
  const a = priceProjection({ center: 99.75, span: 0.5, height, mode: "log" }); // SYNTHETIC 99.5–100
  const ratio = Math.log(100) / (Math.log(100) - Math.log(99.5));
  const bottom = 101 * Math.exp(-Math.log(101) / ratio);
  const b = priceProjection({ center: (101 + bottom) / 2, span: 101 - bottom, height, mode: "log" }); // SYNTHETIC 100.49–101
  assert.equal(`${a.priceToY(0)}|${a.priceToY(1).toFixed(6)}`, `${b.priceToY(0)}|${b.priceToY(1).toFixed(6)}`, "the old samples collide");
  const key = (projection, heatH = height) => recordedLayerKey({ left: 0, connectedAt: 1, projection, heatH, width: 300, ref: 2, tableKey: "t", count: 10 });
  assert.notEqual(key(a), key(b), "the full projection keys apart");
  assert.notEqual(key(a), key(priceProjection({ center: 99.75, span: 0.5, height, mode: "linear" })), "log vs linear");
  assert.notEqual(key(a), key(priceProjection({ center: 99.75, span: 0.5, height: 380, mode: "log" }), 380), "pane height");
  assert.equal(key(a), key(priceProjection({ center: 99.75, span: 0.5, height, mode: "log" })), "the same projection reuses the canvas");
});
