// #762 follow-up: the added perpetuals in the symbol picker. Every body below is
// SYNTHETIC (labelled; not real data-validation results).
import assert from "node:assert/strict";
import test from "node:test";
import { deskPerpsView, readDeskPerps } from "../../apps/web/src/futures-data.mjs";
import { symbolRows, PERP_NOTE } from "../../apps/web/src/desk-symbols.mjs";

const SPOT = ["BTC", "ETH", "BNB", "SOL", "XRP"].map((coin) => ({ instrument_id: `${coin}-USDT-SPOT`, symbol: `${coin}USDT` }));
const FLOW = { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED (the recorder does not record this symbol)" };
const entry = (symbol) => ({ symbol, shown: true, instrument_id: `${symbol.replace(/USDT$/, "")}-USDT-PERP`, venue: "BINANCE-USDM", intervals: ["1h", "4h", "1d"], fetched_at: "2026-12-18T00:00:00Z", last_1h_close: "2026-12-18T00:00:00Z", order_flow: FLOW });
const BODY = { label: "SYNTHETIC", market: "usdm", research_only: true,
  instruments: [entry("DOGEUSDT"), entry("LINKUSDT"), entry("AVAXUSDT")],
  hidden: [{ symbol: "ADAUSDT", shown: false, code: "FUTURES_DATA_NOT_FOUND", reason: "ADAUSDT klines 4h: no file fetched yet" }] };

test("desk-perps view: only the four added symbols, listed once, each with its own order_flow; malformed bodies give null", () => {
  const view = deskPerpsView({ ...BODY, instruments: [...BODY.instruments, entry("DOGEUSDT"), entry("PEPEUSDT"), { ...entry("BTCUSDT") }] });
  assert.deepEqual(view.instruments.map((item) => item.symbol), ["DOGEUSDT", "LINKUSDT", "AVAXUSDT"]);
  assert.deepEqual(view.instruments[0].orderFlow, FLOW);
  assert.deepEqual(view.hidden, [{ symbol: "ADAUSDT", code: "FUTURES_DATA_NOT_FOUND", reason: "ADAUSDT klines 4h: no file fetched yet" }]);
  assert.equal(deskPerpsView({ instruments: "x", hidden: [] }), null);
  assert.equal(deskPerpsView(null), null);
});

test("picker rows: today's rows unchanged; validated added perps after the five, shaped like the XAUUSDT row; hidden ones nowhere", () => {
  const today = symbolRows({ spotSymbols: SPOT });
  const rows = symbolRows({ spotSymbols: SPOT, deskPerps: deskPerpsView(BODY) });
  assert.deepEqual(rows.filter((row) => !["DOGEUSDT", "LINKUSDT", "AVAXUSDT"].includes(row.symbol)), today, "Spot, the five perps and Gold exactly as today");
  const perps = rows.filter((row) => row.venue === "perp");
  assert.deepEqual(perps.map((row) => row.pair), ["BTC-USDT PERP", "ETH-USDT PERP", "BNB-USDT PERP", "SOL-USDT PERP", "XRP-USDT PERP", "DOGE-USDT PERP", "LINK-USDT PERP", "AVAX-USDT PERP"]);
  assert.deepEqual(perps.at(-1), { key: "AVAX-USDT-PERP", venue: "perp", market: "futures", instrumentId: null, symbol: "AVAXUSDT", pair: "AVAX-USDT PERP", venueLabel: "BINANCE USDⓈ-M", status: "Research data", price: null, exactPrice: null, change: null, direction: null, note: PERP_NOTE });
  assert.equal(rows.some((row) => /ADA/.test(row.symbol)), false, "a hidden coin is not listed");
  assert.deepEqual(symbolRows({ spotSymbols: SPOT, deskPerps: null }), today, "a failed read adds nothing");
});

test("desk-perps read: a refused or failed read is null (the picker keeps today's rows)", async () => {
  const answer = (status, body) => async () => ({ ok: status === 200, status, json: async () => body });
  assert.deepEqual((await readDeskPerps(answer(200, BODY))).instruments.length, 3);
  assert.equal(await readDeskPerps(answer(421, { code: "LOCAL_HOST_REQUIRED" })), null);
  assert.equal(await readDeskPerps(answer(503, { code: "FUTURES_DATA_NOT_CONFIGURED" })), null);
  assert.equal(await readDeskPerps(async () => { throw new Error("offline"); }), null);
});
