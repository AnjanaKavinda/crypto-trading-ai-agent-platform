// Order-flow desk status bar (UF2). PRICE, BAR VOL and DATA come from the
// loaded validated snapshot; BAR Δ, CVD and SPREAD show their readiness until
// their data exists; in Futures, FUNDING and BASIS wait for OF2. No values are
// ever invented. No network or DOM here.
import { displayDecimals, formatDisplayNumber } from "./chart-interaction.mjs";
import { badgeFor, STATUS_READINESS } from "./readiness.mjs";
import { PERP_PENDING } from "./desk-symbols.mjs";

const pending = (key, label) => {
  const readiness = STATUS_READINESS[key];
  return { key, label, value: badgeFor(readiness.status), state: "pending", title: `Needs: ${readiness.needs}` };
};

// The one data status (header chip and status bar): quality and freshness
// of the validated snapshot the chart shows.
export function dataItem(snapshot) {
  if (!snapshot) return { key: "data", label: "DATA", value: "no snapshot", state: "error", title: "No snapshot is loaded." };
  const quality = snapshot.data_quality?.status ?? "UNAVAILABLE";
  const current = snapshot.temporal_context === "CURRENT";
  const word = quality === "VALID" && current ? "fresh" : current ? quality.toLowerCase() : "historical";
  return {
    key: "data",
    label: "DATA",
    value: `${quality} · ${word}`,
    state: quality === "VALID" && current ? "valid" : "warning",
    title: `Snapshot ${snapshot.snapshot_id} as of ${snapshot.as_of}; freshness cutoff ${snapshot.freshness_cutoff}.`,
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

export function statusItems({ snapshot = null, market = "spot", live = null } = {}) {
  if (live?.candle && market !== "gold") {
    return [...liveItems(live), market === "futures"
      ? { key: "data", label: "DATA", value: "LIVE · not validated", state: "live", title: LIVE_TITLE }
      : dataItem(snapshot)];
  }
  if (market !== "spot") {
    const note = market === "futures" ? PERP_PENDING : "No snapshot API serves PAXG yet";
    const items = [
      { key: "price", label: "PRICE", value: "—", state: "pending", title: note },
      { key: "bar-vol", label: "BAR VOL", value: "—", state: "pending", title: note },
    ];
    if (market === "futures") items.push(pending("funding", "FUNDING"), pending("basis", "BASIS"));
    items.push({ key: "data", label: "DATA", value: market === "futures" ? "API pending (OF2)" : "research only", state: "pending", title: note });
    return items;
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
