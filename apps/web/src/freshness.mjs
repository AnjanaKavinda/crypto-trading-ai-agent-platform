// Live-update basics (U1, owner-answer:desk-live-updates on #516): one way to
// say how old the data on screen is. "as of HH:MM (Colombo)" with the exact
// UTC time in the tooltip, taken from the server's own time (as_of,
// fetched_at, updated_at), never the browser clock. A panel whose source
// serves no time says when it was read instead ("read HH:MM"). Fail-closed:
// data past its served cutoff is marked stale with the reason; nothing here
// ever upgrades data to current.

import { TIMEFRAME_SECONDS } from "./research-api.mjs";

const valid = (iso) => typeof iso === "string" && Number.isFinite(Date.parse(iso));
const colomboTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Colombo", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const colomboDay = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Colombo", day: "numeric", month: "short" });
const colomboDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Colombo", year: "numeric", month: "2-digit", day: "2-digit" });

// "HH:MM" in Colombo; "18 Dec HH:MM" when it is not today there.
export function localTime(iso, nowMs = Date.now()) {
  if (!valid(iso)) return null;
  const at = new Date(iso);
  const time = colomboTime.format(at);
  return colomboDate.format(at) === colomboDate.format(new Date(nowMs)) ? time : `${colomboDay.format(at)} ${time}`;
}

// The exact served moment for the tooltip: "2026-12-18 15:00:00 UTC".
export function utcTitle(iso) {
  return valid(iso) ? `${new Date(iso).toISOString().slice(0, 19).replace("T", " ")} UTC` : "no time served";
}

export const asOfText = (iso, nowMs = Date.now()) => (valid(iso) ? `as of ${localTime(iso, nowMs)} (Colombo)` : "as of: not served");
export const readText = (ms, nowMs = Date.now()) => `read ${localTime(new Date(ms).toISOString(), nowMs)} (Colombo)`;

// A stored Spot snapshot on screen: the server's own rule (spot_research.py), re-applied
// as time passes: stale once the time since its last candle closed exceeds the
// quality policy's freshness_seconds (the timeframe's length when not served).
// The served freshness_cutoff is when the server judged it, not a "valid until".
// Fail-closed: the header chip and the status bar say STALE from that moment,
// even if the server said VALID when it was read.
export function snapshotStale(snapshot, nowMs = Date.now()) {
  if (!snapshot || snapshot.temporal_context !== "CURRENT") return null;
  const lastClose = snapshot.candles?.at?.(-1)?.close_time;
  const served = Number(snapshot.data_quality?.policy?.freshness_seconds);
  const seconds = served > 0 ? served : TIMEFRAME_SECONDS[snapshot.timeframe];
  if (!valid(lastClose) || !(seconds > 0)) return null;
  const until = Date.parse(lastClose) + seconds * 1000;
  if (nowMs <= until) return null;
  return `no new candle since ${localTime(lastClose, nowMs)} (Colombo); stale since ${localTime(new Date(until).toISOString(), nowMs)}`;
}

// Research data (Futures / gold files): never current, so the marker is its age.
export function researchAge(iso, nowMs = Date.now()) {
  if (!valid(iso)) return "research data: fetch time not served";
  const hours = (nowMs - Date.parse(iso)) / 3_600_000;
  const age = hours < 1 ? "under an hour" : hours < 48 ? `${Math.floor(hours)} h` : `${Math.floor(hours / 24)} days`;
  return `research data fetched ${localTime(iso, nowMs)} (Colombo), ${age} ago; not refreshed automatically`;
}

// The small "as of" line a panel shows: { text, title, state }.
// stale: a reason string (marked) or null.
export function stampView({ asOf = null, readAt = null, stale = null, nowMs = Date.now() } = {}) {
  const base = asOf !== null ? asOfText(asOf, nowMs) : readAt !== null ? readText(readAt, nowMs) : "not read yet";
  const title = asOf !== null ? utcTitle(asOf) : readAt !== null ? `${utcTitle(new Date(readAt).toISOString())} (when this page read it; the source serves no time)` : "";
  return stale ? { text: `${base} · stale: ${stale}`, title, state: "stale" } : { text: base, title, state: "ok" };
}

// Puts (or updates) a stamp as the last child of `host`: one element per host,
// updated in place so nothing around it moves.
export function stamp(document, host, view) {
  if (!host) return null;
  let node = [...host.children].find((child) => child.classList?.contains("as-of-stamp"));
  if (!node) {
    node = document.createElement("p");
    node.className = "as-of-stamp";
    host.append(node);
  }
  node.textContent = view.text;
  node.title = view.title;
  node.dataset.state = view.state;
  return node;
}

// Next candle closes on the UTC grid (15m, 1h, 4h line up with 00:00 UTC).
export function nextClose(nowMs, minutes) {
  const step = minutes * 60_000;
  return Math.floor(nowMs / step) * step + step;
}

export function countdown(ms) {
  if (!(ms > 0)) return "now";
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return "in <1 min";
  if (minutes < 60) return `in ${minutes} min`;
  return `in ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

// Same, placed right after `ref` (its own line under an existing status line).
export function stampAfter(document, ref, view) {
  if (!ref) return null;
  let node = ref.nextElementSibling?.classList?.contains("as-of-stamp") ? ref.nextElementSibling : null;
  if (!node) {
    node = document.createElement("p");
    node.className = "as-of-stamp";
    ref.after(node);
  }
  node.textContent = view.text;
  node.title = view.title;
  node.dataset.state = view.state;
  return node;
}

// Several stored snapshots (Today, the picker): the oldest served as_of, and
// which coins have no new candle within their freshness limit (or are not VALID).
export function snapshotsView(entries, nowMs = Date.now()) {
  const shown = entries.filter((entry) => entry?.snapshot);
  if (!shown.length) return stampView({ nowMs });
  const oldest = shown.map((entry) => entry.snapshot.as_of).filter(valid).sort((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null;
  const stale = shown.filter((entry) => entry.snapshot.data_quality?.status !== "VALID" || snapshotStale(entry.snapshot, nowMs));
  const names = stale.map((entry) => String(entry.symbol ?? entry.snapshot.symbol ?? "").replace(/USDT$/, "")).join(", ");
  return stampView({ asOf: oldest, nowMs, stale: stale.length ? `${names} no new candle within the freshness limit, or not VALID` : null });
}
