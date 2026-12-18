import assert from "node:assert/strict";
import test from "node:test";
import { badgeFor, READINESS, READINESS_STATUSES, toolsForMarket } from "../../apps/web/src/readiness.mjs";
import { filterRows, PERP_NOTE, symbolButtonLabel, symbolRows } from "../../apps/web/src/desk-symbols.mjs";
import { loadLayout, PANELS, panelState, saveLayout } from "../../apps/web/src/desk-layout.mjs";
import { statusItems } from "../../apps/web/src/status-bar.mjs";
import { decisionNow, strategyMenuItems, STRATEGY_FOOTER } from "../../apps/web/src/desk-evidence.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

const SPOT = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"], ["BNB-USDT-SPOT", "BNBUSDT"], ["SOL-USDT-SPOT", "SOLUSDT"], ["XRP-USDT-SPOT", "XRPUSDT"]]
  .map(([instrument_id, symbol]) => ({ instrument_id, symbol }));
const memory = () => {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
};

test("readiness: the plan's statuses exactly, one badge each; only Live / candle proxy are usable", () => {
  assert.deepEqual(Object.keys(READINESS_STATUSES),
    ["LIVE", "CANDLE_PROXY", "RESEARCH_DATA", "NEEDS_TRADES", "NEEDS_BOOK", "NEEDS_LIQUIDATIONS", "TO_BUILD"]);
  assert.deepEqual(Object.values(READINESS_STATUSES).map((status) => status.badge),
    ["Live", "Live · candle proxy", "Research data", "Needs trades", "Needs book", "Needs liq. stream", "To build"]);
  for (const tool of READINESS) {
    assert.ok(READINESS_STATUSES[tool.status], tool.id);
    assert.ok(tool.needs.length > 10 && tool.description.length > 10, tool.id);
  }
  assert.deepEqual(READINESS.filter((tool) => READINESS_STATUSES[tool.status].usable).map((tool) => tool.id), ["vwap", "volume-profile", "bar-stats"]);
  assert.equal(badgeFor("NEEDS_TRADES"), "Needs trades");
});

test("order-flow menu: favourites VWAP, Volume Profile, CVD first; Futures-only rows only in Futures", () => {
  const spot = toolsForMarket("spot");
  assert.deepEqual(spot.favourites.map((tool) => tool.name), ["VWAP", "Volume Profile", "CVD"]);
  const futuresOnly = ["funding-basis", "open-interest", "liquidation-map"];
  assert.ok(spot.all.every((tool) => !futuresOnly.includes(tool.id)));
  const futures = toolsForMarket("futures");
  assert.deepEqual(futures.all.filter((tool) => futuresOnly.includes(tool.id)).map((tool) => tool.name), ["Funding & basis", "Open interest", "Liquidation map"]);
});

test("symbol picker: only validated symbols, prices only from the snapshot, search and venues", () => {
  // SYNTHETIC watchlist entry; not market data.
  const snapshot = createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: "4h", count: 60 });
  const watch = [{ symbol: "BTCUSDT", snapshot, row: { close: "101.0900", priceUnit: "USDT", quality: "VALID" }, error: null },
    { symbol: "ETHUSDT", snapshot: null, row: null, error: "The local research API is unreachable." }];
  const rows = symbolRows({ spotSymbols: SPOT, watch });
  assert.deepEqual(rows.map((row) => row.venue).reduce((count, venue) => ({ ...count, [venue]: (count[venue] ?? 0) + 1 }), {}), { spot: 5, perp: 5, gold: 2 });
  const btc = rows.find((row) => row.key === "BTC-USDT-SPOT");
  assert.equal(btc.status, "Approved");
  assert.equal(btc.price, "101.09");
  assert.equal(btc.exactPrice, "101.0900 USDT");
  assert.match(btc.change, /^[+−]\d+\.\d{2}%$/);
  assert.equal(rows.find((row) => row.key === "ETH-USDT-SPOT").price, null, "no price is invented when the read failed");
  for (const perp of rows.filter((row) => row.venue === "perp")) {
    assert.equal(perp.status, "Research data");
    assert.equal(perp.price, null);
    assert.equal(perp.note, PERP_NOTE);
  }
  // #713: Gold lists the XAUUSDT perpetual (OF2 research data) and PAXG (research only).
  assert.deepEqual(rows.filter((row) => row.venue === "gold").map((row) => [row.pair, row.market, row.symbol, row.status]),
    [["XAU-USDT PERP", "futures", "XAUUSDT", "Research data"], ["PAXG/USDT", "gold", "PAXGUSDT", "Research only"]]);
  assert.match(rows.find((row) => row.key === "XAU-USDT-PERP").note, /^Binance gold perpetual, 24\/7, funding — not broker spot XAU\/USD\./);
  assert.deepEqual(filterRows(rows, "gold", "xau").map((row) => row.pair), ["XAU-USDT PERP"]);
  assert.deepEqual(filterRows(rows, "spot", "eth").map((row) => row.pair), ["ETH/USDT"]);
  assert.deepEqual(filterRows(rows, "perp", "sol-usdt").map((row) => row.pair), ["SOL-USDT PERP"]);
  assert.deepEqual(filterRows(rows, "gold", "btc"), []);
  assert.equal(symbolButtonLabel("spot", "BTCUSDT"), "BTC/USDT");
  assert.equal(symbolButtonLabel("futures", "BTCUSDT"), "BTCUSDT PERP");
});

test("layout: Single | 3 panels, remembered; a panel without data shows its readiness, never values", () => {
  const storage = memory();
  assert.deepEqual(loadLayout(storage), { layout: "single", maximised: null });
  saveLayout(storage, { layout: "panels", maximised: "heatmap" });
  assert.deepEqual(loadLayout(storage), { layout: "panels", maximised: "heatmap" });
  assert.deepEqual(PANELS.map((panel) => panel.title), ["Liquidation map", "Book heatmap", "Footprint"]);
  const heatmap = panelState(PANELS[1], "spot");
  assert.equal(heatmap.badge, "Needs book");
  assert.match(heatmap.message, /Not available yet\. Needs: .*Nothing is drawn/);
  assert.equal(panelState(PANELS[0], "spot").badge, "Futures only");
  assert.equal(panelState(PANELS[0], "futures").badge, "Needs liq. stream");
});

test("status bar: PRICE, BAR VOL and DATA from the snapshot; Δ, CVD, SPREAD show readiness; Futures reads the OF2 research API (#652)", () => {
  const snapshot = createSnapshot({ count: 60 });
  const items = Object.fromEntries(statusItems({ snapshot, market: "spot" }).map((item) => [item.key, item]));
  assert.equal(items.price.value, Number(snapshot.candles.at(-1).metrics.close.value).toFixed(2));
  assert.match(items.price.title, new RegExp(snapshot.candles.at(-1).metrics.close.value));
  assert.equal(items["bar-delta"].value, "Needs trades");
  assert.equal(items.cvd.value, "Needs trades");
  assert.equal(items.spread.value, "Needs book");
  // U1 (fail-closed): the SYNTHETIC snapshot's last candle is long past its freshness limit.
  assert.equal(items.data.value, "STALE · no new candle");
  const futures = statusItems({ snapshot, market: "futures" }).map((item) => `${item.label} ${item.value}`);
  assert.deepEqual(futures, ["PRICE —", "BAR VOL —", "FUNDING Research data", "BASIS Research data", "DATA loading"], "while the research data is read");
  const failed = statusItems({ snapshot, market: "futures", futures: { error: { status: 404, code: "FUTURES_DATA_NOT_FOUND", reason: "SYNTHETIC" } } }).map((item) => `${item.label} ${item.value}`);
  assert.deepEqual(failed, ["PRICE —", "BAR VOL —", "FUNDING —", "BASIS —", "DATA FUTURES_DATA_NOT_FOUND"], "never the Spot snapshot's status");
});

test("strategy menu: imported verdicts, #516 records with their source, and NO_TRADE until FORWARD_PASS", () => {
  const menu = strategyMenuItems([{ strategy_id: "trend-daily-regime", strategy_version: "1", verdict_status: "FAIL" }]);
  assert.equal(menu.items[0].source, "imported verdict (API)");
  assert.ok(menu.items.some((item) => item.name === "ema-trend-atr-stop v1" && item.source.startsWith("recorded on #516")));
  assert.ok(!menu.items.some((item) => item.name === "trend-daily-regime v1" && item.source.startsWith("recorded")), "no duplicate of an imported verdict");
  assert.ok(menu.items.some((item) => item.name.startsWith("funding-carry-8h") && item.status === "SEE RESEARCH RESULTS" && !/OF2/.test(item.source)), "#652: the carry verdict is served (no stale OF2 text)");
  assert.equal(menu.footer, STRATEGY_FOOTER);
  assert.match(STRATEGY_FOOTER, /only for a strategy at FORWARD_PASS/);
  assert.equal(decisionNow(null).decision, "NO_TRADE");
  assert.equal(decisionNow([{ record: { stage: "FAIL" } }]).decision, "NO_TRADE");
  assert.notEqual(decisionNow([{ record: { stage: "FORWARD_PASS" } }]).decision, "NO_TRADE");
});
