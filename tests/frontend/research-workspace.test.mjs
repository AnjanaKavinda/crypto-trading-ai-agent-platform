import test from "node:test";
import { normaliseToolbarPreferences } from "../../apps/web/src/chart-display.mjs";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import {
  chartIndexAtPointer,
  candleInspectorText,
  moveChartSelection,
  priceAxisTicks,
} from "../../apps/web/src/chart-interaction.mjs";
import {
  listSupportedSymbols,
  readSnapshot,
  REFRESH_DEADLINE_MS,
  refreshRequestWithinBounds,
  refreshSnapshot,
  TIMEFRAME_SECONDS,
  timeframeAnchorMs,
} from "../../apps/web/src/research-api.mjs";
import {
  BEGINNER_DEFAULT,
  DEFAULT_VISIBILITY,
  displayCandle,
  indicatorBindingError,
  latestIndicatorValues,
  loadPreferences,
  plotValues,
  PREFERENCES_KEY,
  savePreferences,
  shownIndicators,
  snapshotCandles,
  snapshotLabels,
  validateSnapshot,
} from "../../apps/web/src/workspace-state.mjs";

const API_ORIGIN = "http://127.0.0.1:8000";
const instrumentId = "BTC-USDT-SPOT";
const timeframe = "1m";

function fakeFetch(responses = []) {
  const calls = [];
  const fetcher = async (url, options) => {
    calls.push({ url, options });
    const next = responses.shift() ?? { ok: true, json: async () => ({}) };
    return next;
  };
  return { fetcher, calls };
}

test("initial reads use only the loopback Spot API and supported-symbol response", async () => {
  const symbols = {
    provider: "binance-spot-public",
    redistribution: "NOT_AUTHORIZED",
    instruments: [
      ["BTC-USDT-SPOT", "BTCUSDT"],
      ["ETH-USDT-SPOT", "ETHUSDT"],
      ["BNB-USDT-SPOT", "BNBUSDT"],
      ["SOL-USDT-SPOT", "SOLUSDT"],
      ["XRP-USDT-SPOT", "XRPUSDT"],
    ].map(([instrument_id, symbol]) => ({
      instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH",
    })),
  };
  const client = fakeFetch([
    { ok: true, json: async () => symbols },
    { ok: true, json: async () => ({ candles: [] }) },
  ]);
  const supported = await listSupportedSymbols(client.fetcher);
  await readSnapshot(client.fetcher, { instrumentId, timeframe, limit: 250 });
  assert.deepEqual(supported, symbols);
  assert.deepEqual(client.calls.map(({ options }) => options.method ?? "GET"), ["GET", "GET"]);
  assert.ok(client.calls.every(({ url }) => url.startsWith(`${API_ORIGIN}/api/research/spot/`)));
  assert.ok(client.calls.every(({ options }) => options.credentials === "omit"));
  assert.equal(client.calls[0].url, `${API_ORIGIN}/api/research/spot/symbols`);
  assert.match(client.calls[1].url, /\/BTC-USDT-SPOT\/candles\?timeframe=1m&limit=250$/);
});

test("only an explicit refresh request issues the bounded POST", async () => {
  const client = fakeFetch([{ ok: true, json: async () => ({ snapshot_id: "fixture" }) }]);
  const now = Date.parse("2026-10-09T15:19:36.042Z");
  await refreshSnapshot(client.fetcher, { instrumentId, timeframe, limit: 50, now });
  assert.equal(client.calls.length, 1);
  const [{ url, options }] = client.calls;
  assert.equal(url, `${API_ORIGIN}/api/research/spot/${instrumentId}/refresh`);
  assert.equal(options.method, "POST");
  assert.equal(options.credentials, "omit");
  assert.deepEqual(JSON.parse(options.body), {
    timeframe: "1m",
    coverage_start: "2026-10-09T14:29:00.000Z",
    coverage_end: "2026-10-09T15:19:00.000Z",
    limit: 50,
  });
  assert.equal(Date.parse(JSON.parse(options.body).coverage_end) % 60_000, 0);
});

test("explicit refresh sends a validated correlation ID and logs only safe lifecycle fields", async () => {
  const correlationId = "00000000-0000-4000-8000-000000000360";
  const client = fakeFetch([{ ok: true, json: async () => ({ snapshot_id: "fixture" }) }]);
  const events = [];
  const originalInfo = console.info;
  console.info = (record) => events.push(JSON.parse(record));
  try {
    await refreshSnapshot(client.fetcher, {
      instrumentId,
      timeframe,
      limit: 50,
      correlationId,
      now: Date.parse("2026-10-09T15:19:36.042Z"),
    });
  } finally {
    console.info = originalInfo;
  }

  assert.equal(client.calls[0].options.headers["X-Correlation-ID"], correlationId);
  assert.deepEqual(events.map(({ event, status }) => [event, status]), [
    ["browser_refresh_started", "STARTED"],
    ["browser_refresh_terminal", "SUCCEEDED"],
  ]);
  assert.ok(events.every((entry) =>
    entry.correlation_id === correlationId &&
    entry.instrument_id === instrumentId &&
    entry.timeframe === timeframe &&
    entry.limit === 50
  ));
  assert.equal(REFRESH_DEADLINE_MS, 60_000);
});

test("invalid refresh correlation IDs are replaced before request or logging", async () => {
  const canary = "secret-canary-not-a-valid-uuid";
  const client = fakeFetch([{ ok: true, json: async () => ({}) }]);
  const events = [];
  const originalInfo = console.info;
  console.info = (record) => events.push(record);
  try {
    await refreshSnapshot(client.fetcher, {
      instrumentId, timeframe, limit: 50, correlationId: canary,
    });
  } finally {
    console.info = originalInfo;
  }
  const correlationId = client.calls[0].options.headers["X-Correlation-ID"];
  assert.match(correlationId, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i);
  assert.notEqual(correlationId, canary);
  assert.ok(events.every((record) => !record.includes(canary)));
});

test("refresh deadline bounds a never-resolving fetch and aborts it", async () => {
  let requestOptions;
  const events = [];
  const originalInfo = console.info;
  console.info = (record) => events.push(JSON.parse(record));
  try {
    await assert.rejects(
      refreshSnapshot(async (_url, options) => {
        requestOptions = options;
        return new Promise(() => {});
      }, {
        instrumentId, timeframe, limit: 50, deadlineMs: 5,
      }),
      (error) => error.code === "BROWSER_REFRESH_TIMEOUT" &&
        /No current snapshot was accepted/.test(error.message),
    );
  } finally {
    console.info = originalInfo;
  }
  assert.equal(requestOptions.signal.aborted, true);
  assert.equal(events.at(-1).status, "FAILED");
  assert.equal(events.at(-1).error_code, "BROWSER_REFRESH_TIMEOUT");
});

test("refresh deadline also bounds a never-resolving response body", async () => {
  let requestOptions;
  await assert.rejects(
    refreshSnapshot(async (_url, options) => {
      requestOptions = options;
      return { ok: true, json: () => new Promise(() => {}) };
    }, {
      instrumentId, timeframe, limit: 50, deadlineMs: 5,
    }),
    (error) => error.code === "BROWSER_REFRESH_TIMEOUT",
  );
  assert.equal(requestOptions.signal.aborted, true);
});

test("refresh and read selectors reject unbounded or unsupported inputs before fetch", async () => {
  const client = fakeFetch();
  assert.throws(
    () => refreshSnapshot(client.fetcher, { instrumentId, timeframe: "2m", limit: 50 }),
    /Unsupported API timeframe/,
  );
  assert.throws(
    () => readSnapshot(client.fetcher, { instrumentId, timeframe, limit: 502 }),
    /outside the API limit/,
  );
  assert.equal(client.calls.length, 0);
});

test("refresh limits match the API's 90-day provider window and 501-candle bound", async () => {
  const client = fakeFetch([
    { ok: true, json: async () => ({}) },
    { ok: true, json: async () => ({}) },
  ]);
  const now = Date.parse("2026-10-09T15:19:36.042Z");
  await refreshSnapshot(client.fetcher, {
    instrumentId, timeframe: "1d", limit: 90, now,
  });
  const dailyBody = JSON.parse(client.calls[0].options.body);
  assert.equal(dailyBody.limit, 90);
  assert.equal(dailyBody.timeframe, "1d");
  assert.equal(
    Date.parse(dailyBody.coverage_end) - Date.parse(dailyBody.coverage_start),
    90 * 24 * 60 * 60 * 1000,
  );
  assert.equal(refreshRequestWithinBounds("1d", 90), true);
  assert.equal(refreshRequestWithinBounds("1d", 91), false);
  assert.throws(
    () => refreshSnapshot(client.fetcher, {
      instrumentId, timeframe: "1d", limit: 91, now,
    }),
    /select 90 or fewer candles for 1d/,
  );
  await refreshSnapshot(client.fetcher, {
    instrumentId, timeframe: "4h", limit: 501, now,
  });
  const fourHourBody = JSON.parse(client.calls[1].options.body);
  assert.equal(fourHourBody.limit, 501);
  assert.equal(fourHourBody.timeframe, "4h");
  assert.ok(
    Date.parse(fourHourBody.coverage_end) - Date.parse(fourHourBody.coverage_start)
      <= 90 * 24 * 60 * 60 * 1000,
  );
  assert.equal(refreshRequestWithinBounds("4h", 501), true);
  assert.throws(
    () => refreshSnapshot(client.fetcher, { instrumentId, timeframe: "4h", limit: 502 }),
    /outside the API limit/,
  );
  assert.equal(refreshRequestWithinBounds("4h", 502), false);
  assert.equal(client.calls.length, 2);
});

test("historical cutoffs prevent refresh before fetch", async () => {
  const client = fakeFetch();
  assert.equal(
    refreshRequestWithinBounds("1d", 501, { historical: true }),
    false,
  );
  assert.throws(
    () => refreshSnapshot(client.fetcher, {
      instrumentId,
      timeframe: "1d",
      limit: 501,
      asOf: "2026-10-01T00:00:00Z",
    }),
    /Historical cutoffs cannot be refreshed/,
  );
  assert.equal(client.calls.length, 0);
});

for (const selectedTimeframe of Object.keys(TIMEFRAME_SECONDS)) {
  for (const limit of [50, 90, 100, 250, 501]) {
    test(`selector ${selectedTimeframe}/${limit}: safe read and explicit refresh bounds`, async () => {
      const client = fakeFetch();
      await readSnapshot(client.fetcher, { instrumentId, timeframe: selectedTimeframe, limit });
      assert.equal(client.calls.length, 1);
      const url = new URL(client.calls[0].url);
      assert.equal(url.searchParams.get("timeframe"), selectedTimeframe);
      assert.equal(url.searchParams.get("limit"), String(limit));
      assert.equal(client.calls[0].options.method, undefined);
      // The 90-day provider window bounds every interval (TF1 serves 1m–1w, #614 B0b).
      const maximum = Math.min(501, Math.floor((90 * 86400) / TIMEFRAME_SECONDS[selectedTimeframe]));
      const eligible = limit <= maximum;
      assert.equal(refreshRequestWithinBounds(selectedTimeframe, limit), eligible);
      if (!eligible) {
        assert.throws(() => refreshSnapshot(client.fetcher, {
          instrumentId, timeframe: selectedTimeframe, limit,
        }), new RegExp(`select ${maximum} or fewer`));
        assert.equal(client.calls.length, 1);
        return;
      }
      await refreshSnapshot(client.fetcher, {
        instrumentId, timeframe: selectedTimeframe, limit, now: Date.parse("2026-10-16T07:59:30Z"),
      });
      const { options } = client.calls[1];
      const body = JSON.parse(options.body);
      const seconds = TIMEFRAME_SECONDS[selectedTimeframe];
      assert.equal(options.method, "POST");
      assert.equal(body.timeframe, selectedTimeframe);
      assert.equal(body.limit, limit);
      // Aligned to the interval's grid (3d: epoch + 1 day; 1w: Mondays).
      assert.equal((Date.parse(body.coverage_end) - timeframeAnchorMs(seconds)) % (seconds * 1000), 0);
      assert.equal(Date.parse(body.coverage_end) - Date.parse(body.coverage_start), limit * seconds * 1000);
      assert.ok(limit <= Math.min(501, Math.floor(90 * 86400 / seconds)));
    });
  }
}

test("only the exact allowlisted oversized code selects actionable local guidance", async () => {
  for (const problem of [
    { code: "SPOT_CANDLE_LIMIT_EXCEEDED", detail: "PRIVATE detail", title: "<script>PRIVATE</script>" },
    { code: "PRIVATE" },
    { code: ["SPOT_CANDLE_LIMIT_EXCEEDED"] },
    null,
    "PRIVATE",
    { code: "SPOT_CANDLE_LIMIT_EXCEEDED PRIVATE" },
  ]) {
    const client = fakeFetch([{ ok: false, status: 422, json: async () => problem }]);
    await assert.rejects(readSnapshot(client.fetcher, { instrumentId, timeframe: "4h", limit: 100 }), (error) => {
      assert.doesNotMatch(error.message, /PRIVATE|script/);
      if (problem?.code === "SPOT_CANDLE_LIMIT_EXCEEDED") {
        assert.match(error.message, /stored 4h snapshot.*maximum of 100/);
        assert.match(error.message, /larger history bound.*explicitly refresh this same selector/);
      } else {
        assert.match(error.message, /rejected the selector or history bound/);
      }
      return true;
    });
  }
  for (const selector of [
    { timeframe: "1d", limit: 100 },
    { timeframe: "1m", limit: 50, asOf: "2026-10-01T00:00:00Z" },
  ]) {
    const client = fakeFetch([{
      ok: false, status: 422, json: async () => ({ code: "SPOT_CANDLE_LIMIT_EXCEEDED" }),
    }]);
    await assert.rejects(readSnapshot(client.fetcher, { instrumentId, ...selector }), (error) => {
      assert.match(error.message, /read-only.*refresh is not eligible/);
      assert.doesNotMatch(error.message, /explicitly refresh this same selector/);
      return true;
    });
  }
  const unreadable = fakeFetch([{ ok: false, status: 422, json: async () => { throw new Error("PRIVATE"); } }]);
  await assert.rejects(readSnapshot(unreadable.fetcher, { instrumentId, timeframe, limit: 50 }),
    /rejected the selector or history bound/);
});

test("API failure output is sanitized and does not expose server problem details", async () => {
  const client = fakeFetch([{
    ok: false,
    status: 503,
    json: async () => { throw new Error("SECRET server detail"); },
  }]);
  await assert.rejects(readSnapshot(client.fetcher, { instrumentId, timeframe, limit: 50 }), (error) => {
    assert.match(error.message, /local research API or its configured provider\/storage/);
    assert.doesNotMatch(error.message, /SECRET/);
    return true;
  });
});

test("historical and stale evidence remain explicitly distinct", () => {
  const staleHistorical = {
    temporal_context: "HISTORICAL",
    data_quality: { status: "STALE" },
  };
  assert.deepEqual(snapshotLabels(staleHistorical), {
    temporal: "HISTORICAL — NOT CURRENT",
    quality: "STALE",
    severity: "warning",
  });
  assert.equal(snapshotLabels({
    temporal_context: "CURRENT",
    data_quality: { status: "DEGRADED" },
  }).severity, "error");
  assert.equal(snapshotLabels({
    data_quality: { status: "VALID" },
  }).temporal, "UNKNOWN TEMPORAL CONTEXT");
});

test("candle fixtures preserve exact API strings, scientific notation, and valid zero volume", () => {
  const candle = {
    market_data_id: "market-1",
    source_record_id: "source-1",
    open_time: "2026-10-09T15:00:00Z",
    close_time: "2026-10-09T15:01:00Z",
    finalization: "FINAL",
    metrics: {
      open: { value: "1E-18", unit: "USDT" },
      high: { value: "1.2E-18", unit: "USDT" },
      low: { value: "9E-19", unit: "USDT" },
      close: { value: "1.1E-18", unit: "USDT" },
      volume: { value: "0", unit: "BTC" },
    },
  };
  assert.equal(displayCandle(candle).open.exact, "1E-18");
  assert.equal(displayCandle(candle).volume.exact, "0");
  assert.equal(snapshotCandles({ candles: [candle] }).candles.length, 1);
});

test("partial and invalid candle fixtures render no plausible fallback values", () => {
  const incomplete = {
    finalization: "FINAL",
    metrics: {
      open: { value: "0", unit: "USDT" },
      high: { value: "0", unit: "USDT" },
      low: { value: "0", unit: "USDT" },
      close: { value: "0", unit: "USDT" },
      volume: { value: "0", unit: "BTC" },
    },
  };
  assert.equal(displayCandle(incomplete), null);
  assert.match(snapshotCandles({ candles: [incomplete] }).error, /incomplete or invalid/);
  assert.match(snapshotCandles({ candles: [] }).error, /No candle observations/);
});

test("complete snapshots must preserve the exact candle-to-lineage and source binding", () => {
  const candle = {
    market_data_id: "market-1",
    source_record_id: "source-1",
    open_time: "2026-10-09T15:00:00Z",
    close_time: "2026-10-09T15:01:00Z",
    finalization: "FINAL",
    metrics: {
      open: { value: "10", unit: "USDT" },
      high: { value: "12", unit: "USDT" },
      low: { value: "9", unit: "USDT" },
      close: { value: "11", unit: "USDT" },
      volume: { value: "2", unit: "BTC" },
    },
  };
  const snapshot = {
    instrument_id: instrumentId,
    symbol: "BTCUSDT",
    venue_id: "BINANCE-SPOT",
    timeframe,
    as_of: "2026-10-09T15:01:00Z",
    freshness_cutoff: "2026-10-09T15:02:00Z",
    temporal_context: "CURRENT",
    snapshot_id: "snapshot-1",
    data_quality: {
      report_id: "report-1",
      status: "VALID",
      report_status: "VALID",
      policy_version: "personal-binance-spot-ohlcv-v1",
      policy_sha256: "a".repeat(64),
      report: {
        report_id: "report-1",
        snapshot_id: "snapshot-1",
        status: "VALID",
      },
    },
    lineage: {
      source_record_ids: ["source-1"],
      market_data_ids: ["market-1"],
      adapter_version: "binance-spot-adapter-v1",
      sources: [{ source_record_id: "source-1" }],
    },
    persisted: true,
    candles: [candle],
    indicators: {},
    order_flow: {
      status: "UNAVAILABLE",
      reason_code: "REQUIRED_TRADE_AND_BOOK_INPUTS_NOT_AVAILABLE",
      result: null,
    },
  };
  assert.equal(validateSnapshot(snapshot, { instrumentId, symbol: "BTCUSDT", timeframe }), null);
  assert.match(validateSnapshot(snapshot, { instrumentId, symbol: "ETHUSDT", timeframe }), /required snapshot identity or provenance/);
  assert.match(validateSnapshot({
    ...snapshot,
    order_flow: { status: "AVAILABLE", reason_code: "UNVALIDATED", result: {} },
  }, { instrumentId, symbol: "BTCUSDT", timeframe }), /required snapshot identity or provenance/);
  assert.match(validateSnapshot({
    ...snapshot,
    data_quality: { ...snapshot.data_quality, report_status: "STALE" },
  }, { instrumentId, symbol: "BTCUSDT", timeframe }), /required snapshot identity or provenance/);
  assert.equal(validateSnapshot({
    ...snapshot,
    temporal_context: "HISTORICAL",
    requested_as_of: "2026-10-09T15:02:00Z",
  }, {
    instrumentId,
    symbol: "BTCUSDT",
    timeframe,
    requestedAsOf: "2026-10-09T15:02:00.000Z",
  }), null);
  assert.match(validateSnapshot({
    ...snapshot,
    temporal_context: "CURRENT",
    requested_as_of: "2026-10-09T15:02:00Z",
  }, {
    instrumentId,
    symbol: "BTCUSDT",
    timeframe,
    requestedAsOf: "2026-10-09T15:02:00Z",
  }), /does not match the requested historical cutoff/);
  const validServedStale = {
    ...snapshot,
    data_quality: { ...snapshot.data_quality, status: "STALE" },
  };
  assert.equal(validateSnapshot(validServedStale, { instrumentId, symbol: "BTCUSDT", timeframe }), null);
  assert.match(validateSnapshot({
    ...snapshot,
    candles: [{ ...candle, market_data_id: "unbound-market" }],
  }, { instrumentId, symbol: "BTCUSDT", timeframe }), /exact snapshot lineage/);

  const result = {
    indicator_id: "rsi",
    parameters: [["period", 14]],
    snapshot_id: snapshot.snapshot_id,
    quality_report_id: snapshot.data_quality.report_id,
    instrument_id: snapshot.instrument_id,
    venue_id: snapshot.venue_id,
    timeframe: snapshot.timeframe,
    as_of: snapshot.as_of,
    metadata_version: "1",
    calculation_version: "fixture-v1",
    input_market_data_ids: ["market-1"],
    points: [{
      candle_end: candle.close_time,
      value: { value: "42.5", status: "READY", reason: null },
    }],
  };
  const rsi = { status: "AVAILABLE", reason_code: null, result };
  assert.equal(indicatorBindingError(snapshot, "rsi-14", rsi), null);
  assert.equal(indicatorBindingError({
    ...snapshot,
    data_quality: { ...snapshot.data_quality, status: "STALE" },
  }, "rsi-14", rsi), "QUALITY_NOT_VALID");
  assert.equal(indicatorBindingError({
    ...snapshot,
    data_quality: {
      ...snapshot.data_quality,
      status: "INVALID",
      report_status: "INVALID",
      report: { ...snapshot.data_quality.report, status: "INVALID" },
    },
  }, "rsi-14", rsi), "QUALITY_NOT_VALID");
  assert.equal(indicatorBindingError(snapshot, "rsi-14", {
    ...rsi,
    result: { ...result, snapshot_id: "different-snapshot" },
  }), "INDICATOR_PROVENANCE_MISMATCH");
  assert.equal(indicatorBindingError(snapshot, "rsi-14", {
    ...rsi,
    result: {
      ...result,
      points: [{ ...result.points[0], candle_end: "2026-10-09T15:01:00.000000Z" }],
    },
  }), "INDICATOR_PROVENANCE_MISMATCH");
  const warmup = {
    status: "WARMUP",
    reason_code: "INSUFFICIENT_WARMUP",
    result: {
      ...result,
      indicator_id: "ema",
      parameters: [["period", 50]],
      points: [{ ...result.points[0], value: null }],
    },
  };
  assert.equal(indicatorBindingError(snapshot, "ema-50", warmup), null);
  assert.equal(warmup.reason_code, "INSUFFICIENT_WARMUP");
  const bollinger = {
    status: "AVAILABLE",
    result: {
      ...result,
      indicator_id: "bollinger-bands",
      parameters: undefined,
      period: 20,
      standard_deviation_multiplier: "2",
    },
  };
  assert.equal(indicatorBindingError(snapshot, "bollinger-bands-20", bollinger), null);
  assert.equal(indicatorBindingError(snapshot, "bollinger-bands-20", {
    ...bollinger,
    result: { ...bollinger.result, standard_deviation_multiplier: "3" },
  }), "INDICATOR_PROVENANCE_MISMATCH");
  assert.equal(indicatorBindingError(snapshot, "rsi-14", {
    ...rsi,
    result: { ...result, parameters: [["period", 14], ["period", 50]] },
  }), "INDICATOR_PROVENANCE_MISMATCH");
  assert.equal(indicatorBindingError(snapshot, "rsi-14", {
    ...rsi,
    result: { ...result, indicator_id: "cci" },
  }), "INDICATOR_PROVENANCE_MISMATCH");
  assert.deepEqual(latestIndicatorValues(result), {
    values: [["value", "42.5"]],
    unavailable: [],
  });
  assert.deepEqual(latestIndicatorValues({ points: [{
    line: { value: null, status: "WARMUP", reason: "WARMUP" },
    signal: { value: null, status: "UNDEFINED", reason: "ZERO_RANGE" },
  }] }), {
    values: [],
    unavailable: ["line: WARMUP (WARMUP)", "signal: UNDEFINED (ZERO_RANGE)"],
  });
});

test("chart coordinate maps to a bounded candle index across the displayed plot", () => {
  const scale = { boundsLeft: 100, boundsWidth: 1000, viewWidth: 1000, plotLeft: 150, plotWidth: 725, candleCount: 501 };
  assert.equal(chartIndexAtPointer({ ...scale, clientX: 250 }), 0);
  assert.equal(chartIndexAtPointer({ ...scale, clientX: 612.5 }), 250);
  assert.equal(chartIndexAtPointer({ ...scale, clientX: 975 }), 500);
  assert.equal(chartIndexAtPointer({ ...scale, clientX: -500 }), 0);
  assert.equal(chartIndexAtPointer({ ...scale, clientX: 2500 }), 500);
  assert.equal(chartIndexAtPointer({ ...scale, boundsWidth: 0, clientX: 500 }), null);
});

test("chart keyboard navigation stays within the candle window", () => {
  assert.equal(moveChartSelection(10, "ArrowLeft", 20), 9);
  assert.equal(moveChartSelection(10, "ArrowRight", 20), 11);
  assert.equal(moveChartSelection(10, "Home", 20), 0);
  assert.equal(moveChartSelection(10, "End", 20), 19);
  assert.equal(moveChartSelection(0, "ArrowLeft", 20), 0);
  assert.equal(moveChartSelection(19, "ArrowRight", 20), 19);
  assert.equal(moveChartSelection(4, "Tab", 20), null);
});

test("price axis returns evenly spaced labels across the display range", () => {
  assert.deepEqual(priceAxisTicks(100, 200, 4), [
    { fraction: 0, value: 200 },
    { fraction: 0.25, value: 175 },
    { fraction: 0.5, value: 150 },
    { fraction: 0.75, value: 125 },
    { fraction: 1, value: 100 },
  ]);
  assert.deepEqual(priceAxisTicks(1, 1, 0), []);
});

test("candle inspection preserves exact API strings and units", () => {
  assert.equal(candleInspectorText({
    source: { open_time: "2026-10-22T18:28:00Z" },
    values: {
      open: { exact: "81308.04000000", unit: "USDT" },
      high: { exact: "81338.33000000", unit: "USDT" },
      low: { exact: "81298.00000000", unit: "USDT" },
      close: { exact: "81300.08000000", unit: "USDT" },
      volume: { exact: "6.05375000", unit: "BTC" },
    },
  }, ["EMA 20: 81301.25"]), "2026-10-22T18:28:00Z · Open: 81308.04000000 USDT · High: 81338.33000000 USDT · Low: 81298.00000000 USDT · Close: 81300.08000000 USDT · Volume: 6.05375000 BTC · EMA 20: 81301.25");
});

test("indicator charts use only returned, non-null backend points", () => {
  const result = { points: [
    { candle_end: "2026-10-09T15:00:00Z", value: null },
    { candle_end: "2026-10-09T15:01:00Z", value: "6.125" },
    { candle_end: "2026-10-09T15:02:00Z", value: "UNDEFINED" },
  ] };
  assert.deepEqual(plotValues(result), [
    { candleEnd: "2026-10-09T15:01:00Z", value: "6.125" },
  ]);
  assert.deepEqual(plotValues({ points: [{ candle_end: "2026-10-09T15:00:00Z", value: null }] }), []);
  assert.deepEqual(plotValues({ points: [
    { candle_end: "2026-10-09T15:00:00Z", value: { status: "WARMUP", value: null } },
    { candle_end: "2026-10-09T15:01:00Z", value: { status: "READY", value: "51.25" } },
  ] }), [{ candleEnd: "2026-10-09T15:01:00Z", value: "51.25" }]);
});

test("UR1/UR3: preferences are display-only, desk-wide and default to Beginner with SIGNALS off", () => {
  const values = new Map();
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  };
  const defaults = loadPreferences(storage);
  assert.deepEqual(defaults, {
    mode: "beginner", visible: [...DEFAULT_VISIBILITY], signals: false, strategy: null, collapsedPanes: [], paneOrder: [],
    beginnerVisible: [...BEGINNER_DEFAULT], beginnerVolume: true, studySettings: {},
    ...normaliseToolbarPreferences(),
  });
  savePreferences(storage, {
    mode: "pro",
    visible: ["ema-20", "rsi-14", "macd-12-26-9", "vwap", "unsupported-input"],
    signals: true,
    strategy: "range-reversion-4h@1",
    collapsedPanes: ["rsi-14", "nope"],
    paneOrder: ["macd-12-26-9", "rsi-14"],
  });
  const saved = loadPreferences(storage);
  assert.deepEqual(saved, {
    mode: "pro", visible: ["ema-20", "rsi-14", "macd-12-26-9", "vwap"], signals: true,
    strategy: "range-reversion-4h@1", collapsedPanes: ["rsi-14"], paneOrder: ["macd-12-26-9", "rsi-14"],
    beginnerVisible: ["ema-20", "rsi-14", "vwap"], beginnerVolume: true, studySettings: {},
    ...normaliseToolbarPreferences(),
  });
  assert.equal([...values.keys()].join(), PREFERENCES_KEY, "one desk-wide key, not per coin or timeframe");
  // Beginner draws only its set (VWAP is in it since UI-IND); Pro draws everything chosen.
  assert.deepEqual(shownIndicators(saved), ["ema-20", "rsi-14", "macd-12-26-9", "vwap"]);
  assert.deepEqual(shownIndicators({ ...saved, mode: "beginner" }), ["ema-20", "rsi-14", "vwap"]);
  savePreferences(storage, { ...saved, strategy: "../evil@1" });
  assert.equal(loadPreferences(storage).strategy, null);
  values.set(PREFERENCES_KEY, "{broken");
  assert.deepEqual(loadPreferences(storage), defaults);
});

test("workspace source contains no polling or external provider path", async () => {
  const source = await readFile(new URL("../../apps/web/src/app.mjs", import.meta.url), "utf8");
  const html = await readFile(new URL("../../apps/web/index.html", import.meta.url), "utf8");
  assert.doesNotMatch(source, /setInterval|WebSocket|binance\.com|api\.binance/i);
  assert.match(html, /<option value="90">90 candles<\/option>/);
  assert.match(html, /<option value="501" selected>/);
  assert.match(source, /refreshButton\.addEventListener\("click"/);
  assert.equal((source.match(/refreshSnapshot\(/g) ?? []).length, 1);
  assert.match(source, /snapshot = null;\s*updateRefreshAvailability\(\)/);
  const refreshStart = source.indexOf("const response = await refreshSnapshot(");
  const staleGuard = source.indexOf("if (sequence !== requestSequence) return;", refreshStart);
  const responseAssignment = source.indexOf("snapshot = response;", refreshStart);
  assert.ok(refreshStart < staleGuard && staleGuard < responseAssignment);
  assert.match(source, /refreshInFlight \|\| !selected\.instrumentId \|\| cutoff\.value/);
  assert.match(source, /Historical cutoffs are read-only/);
  assert.match(source, /MAX_REFRESH_SECONDS/);
  assert.match(source, /90-day provider-window policy limits refresh to 2–\$\{maxRefreshCandles\} candles/);
  const failureHandler = source.slice(source.indexOf("const showFailure ="), source.indexOf("const loadSnapshot ="));
  assert.match(failureHandler, /snapshot = null;\s*setStatus\(null, error\.message\)/);
  const refreshHandler = source.slice(source.indexOf('refreshButton.addEventListener("click"'));
  assert.match(refreshHandler, /finally\s*{\s*refreshInFlight = false;\s*refreshButton\.textContent = "Explicitly refresh from provider";\s*updateRefreshAvailability\(\);/);
});
