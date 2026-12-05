// UF3 Signals panel state on SYNTHETIC records (signals-fixture.mjs).
import assert from "node:assert/strict";
import test from "node:test";
import { readSignal, readSignals, signalsQuery } from "../../apps/web/src/signals-api.mjs";
import { evidenceView, NO_FORWARD_PASS, NO_FRESH_PASS, signalError, signalsView } from "../../apps/web/src/signals-view.mjs";
import { syntheticPage, syntheticSignal } from "./signals-fixture.mjs";

test("actionable and research signals are split; only C-110-actionable records count as actionable", () => {
  const buy = syntheticSignal({ validation_stage: "FORWARD_PASS", side: "BUY", candle_close_time: "2026-10-16T03:59:59.999Z" });
  const research = syntheticSignal({ validation_stage: "FORWARD_TESTING", side: "BUY", reason_codes: ["STAGE_NOT_FORWARD_PASS", "PAPER_ONLY"] });
  const view = signalsView(syntheticPage([research, buy]));
  assert.deepEqual(view.actionable.map((row) => [row.side, row.stage]), [["BUY", "FORWARD_PASS"]]);
  assert.deepEqual(view.research.map((row) => [row.strategy, row.symbol, row.reason, row.close]),
    [["synthetic-strategy v1", "BTCUSDT · 4h", "STAGE_NOT_FORWARD_PASS +1", "2026-10-15 23:59 UTC"]]);
  assert.equal(view.noTrade, null);
  // A label that disagrees with the rule, or any authority, is withheld.
  const forged = syntheticSignal({ validation_stage: "FORWARD_TESTING", side: "BUY", actionable: true, label: "ACTIONABLE_SIMULATED", reason_codes: [] });
  const authority = syntheticSignal({ execution_authorized: true });
  const withheld = signalsView(syntheticPage([forged, authority, research]));
  assert.equal(withheld.withheld, 2);
  assert.equal(withheld.actionable.length, 0);
  assert.equal(signalError(forged), "label");
  assert.equal(signalError(authority), "authority");
});

test("NO_TRADE with reason codes when nothing qualifies; a stale FORWARD_PASS says why", () => {
  const view = signalsView(syntheticPage([
    syntheticSignal({ reason_codes: ["STAGE_NOT_FORWARD_PASS", "DATA_STALE"] }),
    syntheticSignal({ reason_codes: ["STAGE_NOT_FORWARD_PASS"] }),
  ]));
  assert.equal(view.noTrade.headline, NO_FORWARD_PASS);
  assert.deepEqual(view.noTrade.reasons, [{ code: "STAGE_NOT_FORWARD_PASS", count: 2 }, { code: "DATA_STALE", count: 1 }]);
  const stalePass = signalsView(syntheticPage([syntheticSignal({ validation_stage: "FORWARD_PASS", side: "BUY", data_fresh: false, reason_codes: ["DATA_NOT_FRESH"] })]));
  assert.equal(stalePass.noTrade.headline, NO_FRESH_PASS);
  const empty = signalsView(syntheticPage([], { scanned: 0 }));
  assert.deepEqual([empty.noTrade.headline, empty.noTrade.reasons, empty.notice], [NO_FORWARD_PASS, [], null]);
});

test("an incomplete scan says the list may be incomplete instead of hiding it", () => {
  const full = signalsView(syntheticPage([syntheticSignal()], { scanned: 5000, scanLimit: 5000 }));
  assert.equal(full.incomplete, true);
  assert.match(full.notice, /^List may be incomplete: the API built it from the 5000 most recently created records \(5000 scanned\)\.$/);
  assert.equal(signalsView({ ...syntheticPage([syntheticSignal()]), complete: false }).incomplete, true);
  assert.equal(signalsView(syntheticPage([syntheticSignal()], { scanned: 12 })).incomplete, false);
});

test("evidence view: strategy and sha256, stage, reasons, dataset and snapshot, indicators and SIMULATED levels", () => {
  const signal = { ...syntheticSignal({ validation_stage: "FORWARD_PASS", side: "BUY" }), indicator_values: [{ name: "ema_20", value: "101.5" }, { name: "atr_14", value: "2.25" }] };
  const view = evidenceView(signal);
  assert.equal(view.label, "ACTIONABLE_SIMULATED");
  assert.deepEqual(view.strategy, [["Strategy", "synthetic-strategy v1"], ["Strategy sha256", "a".repeat(64)], ["Validation stage", "FORWARD_PASS"], ["Reason codes", "none"]]);
  assert.deepEqual(view.data.slice(2), [["Data quality", "VALID · fresh"], ["Snapshot", "synthetic-snapshot-1"], ["Dataset sha256", "b".repeat(64)]]);
  assert.deepEqual(view.indicators, [["ema_20", "101.5"], ["atr_14", "2.25"]]);
  assert.deepEqual(view.simulated, [["Entry", "100.00"], ["Stop", "95.00"], ["Target", "110.00"], ["Size (fraction of account)", "0.02"]]);
  assert.equal(view.costs, "Fees 10 bps · slippage 5 bps");
  assert.match(evidenceView({ ...signal, approval_authorized: true }).error, /failed validation \(authority\)/);
});

test("signals client: allowlisted filters, GET only, id checked against the response", async () => {
  assert.equal(signalsQuery({ market: "usdm", symbol: "ETHUSDT", timeframe: "8h", stage: "FAIL", actionable: false }),
    "?market=usdm&symbol=ETHUSDT&timeframe=8h&stage=FAIL&actionable=false");
  assert.equal(signalsQuery({ market: "perp", symbol: "eth/usdt", timeframe: "15m", stage: "PASS" }), "");
  const calls = [];
  const signal = syntheticSignal();
  const fetcher = async (url, options) => {
    calls.push([url, options.method, options.credentials]);
    return { ok: true, json: async () => (url.endsWith(signal.signal_id) ? { signal } : syntheticPage([signal])) };
  };
  assert.equal((await readSignals(fetcher, { market: "spot" })).items.length, 1);
  assert.equal((await readSignal(fetcher, signal.signal_id)).signal_id, signal.signal_id);
  assert.deepEqual(calls.map(([url, method, credentials]) => [url.replace(/^.*\/api/, "/api"), method, credentials]),
    [["/api/signals?market=spot", "GET", "omit"], [`/api/signals/${signal.signal_id}`, "GET", "omit"]]);
  await assert.rejects(readSignal(fetcher, "../etc"), /canonical UUID/);
  const failing = async () => ({ ok: false, status: 422, json: async () => ({ code: "SIGNALS_FILTER_INVALID" }) });
  await assert.rejects(readSignals(failing, {}), /rejected the filter[\s\S]*\[SIGNALS_FILTER_INVALID\]/);
});
