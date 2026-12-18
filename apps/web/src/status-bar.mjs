// Order-flow desk status bar (UF2). PRICE, BAR VOL and DATA come from the
// loaded validated snapshot; BAR Δ, CVD and SPREAD show their readiness until
// their data exists; in Futures, PRICE, BAR VOL, FUNDING, BASIS and DATA come
// from the OF2 research API (#652), labelled research data. No values are
// ever invented. No network or DOM here.
import { displayDecimals, formatDisplayNumber } from "./chart-interaction.mjs";
import { badgeFor, STATUS_READINESS } from "./readiness.mjs";
import { PERP_NOTE } from "./desk-symbols.mjs";
import { snapshotStale } from "./freshness.mjs";

const pending = (key, label, title = null) => {
  const readiness = STATUS_READINESS[key];
  return { key, label, value: badgeFor(readiness.status), state: "pending", title: title ?? `Needs: ${readiness.needs}` };
};

// The one data status (header chip and status bar): quality and freshness
// of the validated snapshot the chart shows.
export function dataItem(snapshot, nowMs = Date.now()) {
  if (!snapshot) return { key: "data", label: "DATA", value: "no snapshot", state: "error", title: "No snapshot is loaded." };
  const quality = snapshot.data_quality?.status ?? "UNAVAILABLE";
  const current = snapshot.temporal_context === "CURRENT";
  const title = `Snapshot ${snapshot.snapshot_id} as of ${snapshot.as_of}; freshness cutoff ${snapshot.freshness_cutoff}.`;
  // U1 (fail-closed): the served VALID holds only while a new candle is not overdue
  // (the server's freshness rule, re-applied as time passes); after that the chip
  // says STALE, also when auto-refresh is off or failed.
  const stale = quality === "VALID" ? snapshotStale(snapshot, nowMs) : null;
  if (stale) return { key: "data", label: "DATA", value: "STALE · no new candle", state: "warning", stale: true, title: `${title} Stale: ${stale}. Refresh, or wait for auto-refresh.` };
  const word = quality === "VALID" && current ? "fresh" : current ? quality.toLowerCase() : "historical";
  return {
    key: "data",
    label: "DATA",
    value: `${quality} · ${word}`,
    state: quality === "VALID" && current ? "valid" : "warning",
    title,
  };
}

const LIVE_TITLE = "LIVE — not validated: Binance public stream, display only, never evidence.";
const signed = (value) => `${value >= 0 ? "+" : "−"}${formatDisplayNumber(String(Math.abs(value)), 4)}`;

// live (optional): { candle, delta, cvd, spread } from the live view.
function liveItems(live) {
  const { candle } = live;
  return [
    { key: "price", label: "PRICE", value: formatDisplayNumber(candle.exact.close, displayDecimals(candle.exact.close)), state: "live", title: `${LIVE_TITLE} Forming candle close ${candle.exact.close}.` },
    { key: "bar-vol", label: "BAR VOL", value: formatDisplayNumber(String(candle.volume), 4), state: "live", title: LIVE_TITLE },
    live.delta === null ? pending("bar-delta", "BAR Δ") : { key: "bar-delta", label: "BAR Δ", value: signed(live.delta), state: "live", title: `${LIVE_TITLE} Trades since connect in this candle.` },
    { key: "cvd", label: "CVD", value: signed(live.cvd), state: "live", title: `${LIVE_TITLE} Since connect.` },
    live.spread === null ? pending("spread", "SPREAD") : { key: "spread", label: "SPREAD", value: formatDisplayNumber(String(live.spread), 6), state: "live", title: LIVE_TITLE },
  ];
}

// #652 F1: Futures readings from the OF2 research API state
// { loading, error: { code, reason }, asOf, body }, values as served.
function futuresItems(futures) {
  if (!futures || futures.loading) {
    const note = "Reading the Futures research data";
    return [pending("funding", "FUNDING", note), pending("basis", "BASIS", note), { key: "data", label: "DATA", value: "loading", state: "pending", title: note }];
  }
  if (futures.error) {
    const title = `${futures.error.code ?? `HTTP ${futures.error.status}`}: ${futures.error.reason}`;
    return [
      { key: "funding", label: "FUNDING", value: "—", state: "error", title },
      { key: "basis", label: "BASIS", value: "—", state: "error", title },
      { key: "data", label: "DATA", value: futures.error.code ?? "unavailable", state: "error", title },
    ];
  }
  const funding = Array.isArray(futures.body?.funding) ? futures.body.funding.at(-1) : null;
  const premium = Array.isArray(futures.body?.premium_index) ? futures.body.premium_index.at(-1) : null;
  const research = `RESEARCH DATA, as of ${futures.asOf}, not current market data.`;
  return [
    funding ? { key: "funding", label: "FUNDING", value: funding.funding_rate, state: "research", title: `${research} Last settled funding rate at ${funding.funding_time}.` }
      : { key: "funding", label: "FUNDING", value: "—", state: "pending", title: `${research} No settlement in this window.` },
    premium ? { key: "basis", label: "BASIS", value: premium.close, state: "research", title: `${research} Premium index close for ${premium.open_time}.` }
      : { key: "basis", label: "BASIS", value: "—", state: "pending", title: `${research} No premium index in this window.` },
    { key: "data", label: "DATA", value: `RESEARCH · as of ${String(futures.asOf).slice(0, 16).replace("T", " ")}`, state: "research", title: research },
  ];
}

export function statusItems({ snapshot = null, market = "spot", live = null, futures = null, gold = null } = {}) {
  if (live?.candle && market !== "gold") {
    return market === "futures"
      ? [...liveItems(live), ...futuresItems(futures).filter((item) => item.key !== "data"), { key: "data", label: "DATA", value: "LIVE · not validated", state: "live", title: LIVE_TITLE }]
      : [...liveItems(live), dataItem(snapshot)];
  }
  if (market === "futures") {
    const last = !futures?.error && Array.isArray(futures?.body?.perp_candles) ? futures.body.perp_candles.at(-1) : null;
    const note = last ? `RESEARCH DATA, as of ${futures.asOf}, not current market data. Last perpetual candle ${last.open_time}.` : PERP_NOTE;
    return [
      last ? { key: "price", label: "PRICE", value: formatDisplayNumber(last.close, displayDecimals(last.close)), state: "research", title: `${note} Exact close ${last.close}.` }
        : { key: "price", label: "PRICE", value: "—", state: "pending", title: note },
      last ? { key: "bar-vol", label: "BAR VOL", value: formatDisplayNumber(last.volume, displayDecimals(last.volume)), state: "research", title: `${note} Exact volume ${last.volume}.` }
        : { key: "bar-vol", label: "BAR VOL", value: "—", state: "pending", title: note },
      ...futuresItems(futures),
    ];
  }
  if (market !== "spot") {
    // #713: PAXG from the gold-study files (a fixed snapshot): "data to" its fetched_at, never live.
    const last = !gold?.error && Array.isArray(gold?.body?.candles) ? gold.body.candles.at(-1) : null;
    if (last) {
      const note = `RESEARCH ONLY, a fixed gold-study snapshot, data to ${gold.asOf ?? "an unrecorded time"}; not live data. Last candle ${last.open_time}.`;
      return [
        { key: "price", label: "PRICE", value: formatDisplayNumber(last.close, displayDecimals(last.close)), state: "research", title: `${note} Exact close ${last.close}.` },
        { key: "bar-vol", label: "BAR VOL", value: formatDisplayNumber(last.volume, displayDecimals(last.volume)), state: "research", title: `${note} Exact volume ${last.volume}.` },
        { key: "data", label: "DATA", value: `RESEARCH · data to ${String(gold.asOf ?? "—").slice(0, 16).replace("T", " ")}`, state: "research", title: note },
      ];
    }
    const note = gold?.error ? `Gold research data unavailable: ${gold.error.reason}` : "Reading the gold research data";
    return [
      { key: "price", label: "PRICE", value: "—", state: "pending", title: note },
      { key: "bar-vol", label: "BAR VOL", value: "—", state: "pending", title: note },
      { key: "data", label: "DATA", value: "research only", state: "pending", title: note },
    ];
  }
  const last = snapshot?.candles?.at(-1);
  const close = last?.metrics?.close;
  const volume = last?.metrics?.volume;
  return [
    close
      ? { key: "price", label: "PRICE", value: formatDisplayNumber(close.value, displayDecimals(close.value)), state: "value", title: `Exact last close ${close.value} ${close.unit} (candle closed ${last.close_time})` }
      : { key: "price", label: "PRICE", value: "—", state: "pending", title: "No snapshot is loaded." },
    volume
      ? { key: "bar-vol", label: "BAR VOL", value: formatDisplayNumber(volume.value, displayDecimals(volume.value)), state: "value", title: `Exact last-candle volume ${volume.value} ${volume.unit}` }
      : { key: "bar-vol", label: "BAR VOL", value: "—", state: "pending", title: "No snapshot is loaded." },
    pending("bar-delta", "BAR Δ"),
    pending("cvd", "CVD"),
    pending("spread", "SPREAD"),
    dataItem(snapshot),
  ];
}
