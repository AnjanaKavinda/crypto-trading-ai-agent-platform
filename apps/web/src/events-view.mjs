// Event calendar + Binance announcements (#516 owner-answer:calendar-design):
// pure views (no DOM, no network) of GET /api/research/events/upcoming,
// /announcements and /reactions (#735-#738). Only served fields are shown;
// a countdown ticks locally from the served seconds_to_event. Times are shown
// in Colombo (UTC+5:30) with UTC. News — not evidence; markers show when
// things happened, they are not signals.
import { percentText } from "./signal-center-state.mjs";

export const WARN_SECONDS = 24 * 3600;
export const URGENT_SECONDS = 3600;
export const MARKERS_NOTE = "Markers show when things happened — not signals";
const DAY_MS = 24 * 3600 * 1000;

const TYPE_LABELS = Object.freeze({
  cpi: "US CPI", nfp: "US jobs report (NFP)", ppi: "US PPI", fomc_decision: "FOMC rate decision", fomc_press: "Fed chair press conference",
  binance_maintenance: "Binance maintenance", binance_listing: "Binance listing", binance_news: "Binance futures news", binance_delisting: "Binance delisting",
});
const SHORT = Object.freeze({ cpi: "CPI", nfp: "NFP", ppi: "PPI", fomc_decision: "FED", fomc_press: "FED" });

const colomboFormat = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Colombo", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const utcFormat = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const valid = (iso) => typeof iso === "string" && Number.isFinite(Date.parse(iso));

export const typeLabel = (type) => TYPE_LABELS[type] ?? type;
export const shortName = (type) => SHORT[type] ?? (String(type).startsWith("binance_") ? "BNB" : String(type).toUpperCase());
export const colomboText = (iso) => valid(iso) ? colomboFormat.format(new Date(iso)).replace(",", "") : "—";
export const utcText = (iso) => valid(iso) ? `${utcFormat.format(new Date(iso))} UTC` : "—";
export const bothTimes = (iso) => `${colomboText(iso)} Colombo (${utcText(iso)})`;

// "4h 12m", "2d 5h", "6d", "12m"; past events say "now".
export function countdownText(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  if (seconds <= 0) return "now";
  // Rounded up: "in 45m" until 44m 01s are left.
  const minutes = Math.ceil(seconds / 60);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  if (days >= 3) return `${days}d`;
  if (days >= 1) return `${days}d ${hours % 24}h`;
  if (hours >= 1) return `${hours}h ${minutes % 60}m`;
  return `${Math.max(1, minutes)}m`;
}

export const levelFor = (seconds) => seconds <= URGENT_SECONDS ? "RED" : seconds <= WARN_SECONDS ? "AMBER" : "NONE";
const left = (event, elapsed) => Number(event?.seconds_to_event) - elapsed;

// The header chip: the next high-impact event, ticking locally.
export function chipView(upcoming, elapsed = 0) {
  const next = upcoming?.next_high_impact;
  if (!next) return { text: "Events: no high-impact event in the calendar", level: "NONE", title: "" };
  const seconds = left(next, elapsed);
  return {
    text: `${shortName(next.type)} ${seconds > 0 ? `in ${countdownText(seconds)}` : "now"}`,
    level: levelFor(seconds),
    title: `${next.name} — ${bothTimes(next.scheduled_utc)} · ${next.time_basis_label} · source ${next.source_url}`,
  };
}

export function upcomingRows(upcoming, elapsed = 0, limit = 6) {
  return (upcoming?.events ?? []).filter((event) => left(event, elapsed) > 0).slice(0, limit).map((event) => ({
    id: event.id, countdown: `in ${countdownText(left(event, elapsed))}`, local: colomboText(event.scheduled_utc), utc: utcText(event.scheduled_utc),
    name: event.name, impact: event.impact, source: event.source_url,
    basis: event.time_basis === "fed_practice" ? event.time_basis_label : null,
    level: event.impact === "high" ? levelFor(left(event, elapsed)) : "NONE",
  }));
}

export function announcementRows(body, limit = 8) {
  if (!body || body.status !== "AVAILABLE") return [];
  return (body.items ?? []).slice(0, limit).map((item) => ({
    id: item.id, title: item.title, time: colomboText(item.published_utc), utc: utcText(item.published_utc), link: item.link,
    affects: item.tag_label, tag: item.tag, highlighted: item.tag !== "none_of_yours", category: item.category,
  }));
}

// The chart's market for reactions and announcements. Reactions are measured
// on the USDⓈ-M perpetual (#738): Spot charts are labelled so; the PAXG gold
// chart reads XAUUSDT (owner, Q3).
export function chartMarket(chart) {
  if (!chart?.symbol) return null;
  if (chart.gold) return { symbol: chart.symbol, reactionSymbol: "XAUUSDT", label: "measured on XAUUSDT perpetual", futures: false };
  if (chart.futures) return { symbol: chart.symbol, reactionSymbol: chart.symbol, label: null, futures: true };
  return { symbol: chart.symbol, reactionSymbol: chart.symbol, label: `measured on ${chart.symbol} perpetual`, futures: false };
}

// Q1: Spot draws announcements naming its coin; Futures also all-USDⓈ-M and
// unnamed USDⓈ-M contract changes. "none of yours" is never drawn.
export function announcementApplies(item, market) {
  if (!market || item?.tag === "none_of_yours") return false;
  if ((item.affects ?? []).includes(market.symbol)) return true;
  return market.futures && (item.tag === "all_usdm" || item.tag === "usdm_unnamed");
}

export function reactionRows(reactions, market) {
  if (!reactions || !market) return [];
  return (reactions.summary ?? []).filter((group) => group.market === market.reactionSymbol).map((group) => ({
    type: group.event_type, label: typeLabel(group.event_type), n: group.n,
    average: group.average_1h_range === null || group.average_1h_range === undefined ? "—" : percentText(group.average_1h_range),
    averageValue: Number(group.average_1h_range),
    baseline: group.baseline_median === null ? "—" : `${percentText(group.baseline_median)} (n=${group.baseline_n})`,
    status: group.status,
  }));
}

// The recorded reaction lines for one event and market (hover), or null.
export function reactionLines(record, market) {
  const data = record?.markets?.[market?.reactionSymbol];
  if (!data) return null;
  const lines = [`Recorded reaction (${market.reactionSymbol}${market.label ? `, ${market.label}` : " perpetual"})`];
  for (const name of ["+5m", "+15m", "+1h"]) {
    const window = data.windows?.[name];
    if (!window) continue;
    lines.push(window.status === "COMPLETE"
      ? `${name} return ${percentText(window.return)} · range ${percentText(window.range)}`
      : `${name} ${window.status.toLowerCase()}${window.reason ? ` — ${window.reason}` : ""}`);
  }
  const baseline = data.baseline;
  lines.push(baseline?.status === "AVAILABLE" ? `normal-hour range (median) ${percentText(baseline.median_1h_range)}` : `normal-hour range ${baseline?.status?.toLowerCase() ?? "unavailable"}`);
  return lines;
}

// Every marker the chart could draw (calendar amber, Binance blue), with its
// hover lines. Calendar events come from the calendar's own list; Binance
// items from the live list and the recorded reaction log (dedupe by code).
export function eventMarkers({ calendar, announcements, reactions }, chart) {
  const market = chartMarket(chart);
  if (!market) return [];
  const records = new Map((reactions?.events ?? []).map((record) => [record.event_id, record]));
  const out = [];
  for (const event of calendar?.events ?? []) {
    if (!valid(event.scheduled_utc)) continue;
    const lines = [event.name, bothTimes(event.scheduled_utc), `source: ${event.source_url}`];
    if (event.time_basis === "fed_practice") lines.push(event.time_basis_label);
    const reaction = reactionLines(records.get(event.id), market);
    if (reaction) lines.push(...reaction);
    out.push({ id: event.id, kind: "calendar", time: event.scheduled_utc, tag: shortName(event.type), name: event.name, lines });
  }
  const binance = new Map();
  for (const item of announcements?.status === "AVAILABLE" ? announcements.items ?? [] : []) {
    binance.set(item.id, { id: item.id, title: item.title, time: item.published_utc, link: item.link, affects: item.affects, tag: item.tag, tagLabel: item.tag_label });
  }
  for (const record of records.values()) {
    if (record.source !== "binance") continue;
    const code = String(record.event_id).replace(/^binance-/, "");
    if (!binance.has(code)) binance.set(code, { id: code, title: record.name, time: record.event_time_utc, link: null, affects: record.affects, tag: record.tag, tagLabel: (record.affects ?? []).join(", ") });
  }
  for (const item of binance.values()) {
    if (!valid(item.time) || !announcementApplies(item, market)) continue;
    const lines = [`Binance · ${item.title}`, `affects: ${item.tagLabel}`, `published ${bothTimes(item.time)}`];
    if (item.link) lines.push(`open on binance.com: ${item.link}`);
    const reaction = reactionLines(records.get(`binance-${item.id}`), market);
    if (reaction) lines.push(...reaction);
    out.push({ id: `binance-${item.id}`, kind: "binance", time: item.time, tag: "BNB", name: item.title, lines });
  }
  return out.sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
}

// The "Record my decision" reminder: high-impact events within 24h (amber)
// or 60m (red), and Binance maintenance / all-USDⓈ-M notices for this market
// published in the last 24h (publish time only). Never blocking.
export function decisionWarning({ upcoming, announcements }, chart, elapsed = 0, nowMs = Date.now()) {
  const market = chartMarket(chart);
  const events = (upcoming?.decision_warning?.within_24h ?? [])
    .map((event) => ({ event, seconds: left(event, elapsed) }))
    .filter(({ seconds }) => seconds > 0 && seconds <= WARN_SECONDS)
    .map(({ event, seconds }) => ({
      id: event.id, level: levelFor(seconds),
      text: `${event.name} in ${countdownText(seconds)} — ${bothTimes(event.scheduled_utc)}${event.time_basis === "fed_practice" ? ` · ${event.time_basis_label}` : ""}.`,
    }));
  const notices = (announcements?.status === "AVAILABLE" ? announcements.items ?? [] : [])
    .filter((item) => (item.category === "maintenance" || item.tag === "all_usdm") && announcementApplies(item, market))
    .map((item) => ({ item, age: nowMs - Date.parse(item.published_utc) }))
    .filter(({ age }) => age >= 0 && age <= DAY_MS)
    .map(({ item, age }) => ({
      id: item.id, link: item.link,
      text: `Binance: ${item.title} (affects ${item.tag_label}) — published ${age < 3600000 ? `${Math.max(1, Math.floor(age / 60000))}m` : `${Math.floor(age / 3600000)}h`} ago — check the notice for the exact window.`,
    }));
  const level = events.some((item) => item.level === "RED") ? "RED" : events.length || notices.length ? "AMBER" : "NONE";
  return { level, events, notices, beyondCoverage: upcoming?.decision_warning?.window_beyond_coverage === true };
}
