// #672 UI Bundle 12 — learning screens in My results (LM1a–d, #650 / #676).
// Three sections under the existing U8 score:
//   1. Signal scoreboard   GET /api/research/signal-outcomes/scoreboard (LM1b;
//      LM1d: excluded_after_outcome counts)
//   2. Signal outcomes     GET /api/research/signal-outcomes?include_pending=true
//      (C-111 settled, LM1d: replayed-exit flag and pending signals)
//   3. Decisions vs signals GET /api/research/decision-journal (C-107) and
//      GET /api/research/decision-journal/{entry_id}/signal-links (C-112, LM1d:
//      linked_after_outcome), with the scoreboard's owner-decision comparison.
//      "Link to signal" lists GET .../signal-candidates (LM1d) and saves with the
//      existing POST .../signal-links after an explicit confirmation — the only write.
// Values are shown exactly as served (decimal strings; display rounding keeps
// the exact value in the element title). Nothing is recalculated in the
// browser: the after-outcome marks, the replayed-exit flag, outcome statuses
// and the classification are the API's.
import { API_ORIGIN } from "./runtime-config.mjs";
import { listSupportedSymbols } from "./research-api.mjs";
import { percent, plain } from "./owner-results.mjs";

export const SCOREBOARD_PATH = "/api/research/signal-outcomes/scoreboard";
export const OUTCOMES_PATH = "/api/research/signal-outcomes?include_pending=true";
export const JOURNAL_PATH = "/api/research/decision-journal";
export const linksPath = (entryId) => `${JOURNAL_PATH}/${encodeURIComponent(entryId)}/signal-links`;
export const candidatesPath = (entryId) => `${JOURNAL_PATH}/${encodeURIComponent(entryId)}/signal-candidates`;
export const SIGNAL_PATH = (signalId) => `/api/signals/${encodeURIComponent(signalId)}`;
export const AFTER_OUTCOME_WARNING = "outcome already known — will not count in the comparison";
export const CLASSIFICATIONS = Object.freeze(["FOLLOWED", "SKIPPED", "ACTED_AGAINST", "DIRECTION_NOT_RECORDED"]);
const SIDES = Object.freeze(["BUY", "SELL", "EXIT", "NO_TRADE"]);
const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
const DECIMAL = /^-?\d+(\.\d+)?(E[+-]?\d+)?$/i;
const isDecimal = (value) => typeof value === "string" && DECIMAL.test(value);
const optionalDecimal = (value) => value === null || value === undefined || isDecimal(value);
const isText = (value) => typeof value === "string" && value.length > 0;
const isCount = (value) => Number.isInteger(value) && value >= 0;
// #678 review (AGENTS.md, fail closed): a C-107 / C-110 / C-111 / C-112 record
// is shown only when every authority flag it serves is present and exactly
// false. All four records serve all three flags (their dataclass fields are
// serialized in full). The scoreboard serves none, so none is required there.
export const AUTHORITY_FLAGS = Object.freeze(["qualification_authorized", "approval_authorized", "execution_authorized"]);
export const noAuthority = (record) => Boolean(record) && AUTHORITY_FLAGS.every((flag) => record[flag] === false);
// LM1d rows that are views, not records (a candidate, a pending signal) serve no
// authority flags; one that appears anyway must still be exactly false.
const noServedAuthority = (row) => Boolean(row) && AUTHORITY_FLAGS.every((flag) => !(flag in row) || row[flag] === false);
const isFlag = (value) => value === null || typeof value === "boolean";
const optionalText = (value) => value === null || isText(value);

// ---------- reads (GET only; a failed read keeps the served code and reason) ----------
export class LearningReadError extends Error {
  constructor(status, code, reason) {
    super(code ? `${reason} [${code}]` : `${reason} [HTTP ${status}]`);
    this.status = status;
    this.code = code;
  }
}
export async function readJson(fetcher, path) {
  let response;
  try {
    response = await fetcher(API_ORIGIN + path, { method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" } });
  } catch {
    throw new LearningReadError(0, null, "The local research API is unreachable. Nothing is shown");
  }
  return served(response);
}
// The one write: POST .../signal-links (C-112), sent only from the dialog's
// explicit "Confirm link". A failure keeps the served code; a lost reply is
// reported as unconfirmed, never as saved.
export async function postLink(fetcher, entryId, signalId) {
  let response;
  try {
    response = await fetcher(API_ORIGIN + linksPath(entryId), { method: "POST", credentials: "omit", cache: "no-store",
      headers: { Accept: "application/json", "Content-Type": "application/json" }, body: JSON.stringify({ signal_id: signalId }) });
  } catch {
    throw new LearningReadError(0, null, "No reply from the local research API: the link is not confirmed. Re-open My results to see whether it was stored");
  }
  return served(response);
}
async function served(response) {
  if (!response.ok) {
    let code = null;
    let reason = response.status === 403 ? "Available only in the local research environment"
      : response.status === 404 ? "Not found" : response.status >= 500 ? "The local research API or its storage is unavailable" : "The local research API rejected this read";
    try {
      const problem = await response.json();
      if (typeof problem?.code === "string" && CODE.test(problem.code)) code = problem.code;
      if (typeof problem?.title === "string" && problem.title.length <= 120) reason = problem.title;
    } catch { /* an unreadable problem keeps the generic reason */ }
    throw new LearningReadError(response.status, code, reason);
  }
  try {
    return await response.json();
  } catch {
    throw new LearningReadError(response.status, null, "The local research API returned an unreadable response");
  }
}
const invalid = (what) => new LearningReadError(0, null, `Invalid ${what} response. Nothing is shown`);

// ---------- validation: only well-formed, non-authorizing responses render ----------
function validStats(stats) {
  return stats && isCount(stats.trades) && isCount(stats.wins)
    && ["win_rate", "average_win", "average_loss", "expectancy", "profit_factor", "max_drawdown"].every((key) => optionalDecimal(stats[key]));
}
function validHorizons(item) {
  return item && isCount(item.signals) && ["mean_return_1", "mean_return_5", "mean_return_20"].every((key) => optionalDecimal(item[key]));
}
export function validateScoreboard(board) {
  const ok = board && typeof board.label === "string" && Array.isArray(board.groups)
    && board.groups.every((group) => group
      && ["strategy_id", "strategy_version", "market", "symbol", "timeframe", "label", "first_signal_close", "last_signal_close"].every((key) => isText(group[key]))
      && isCount(group.signals) && group.signals_by_side && SIDES.every((side) => isCount(group.signals_by_side[side] ?? 0))
      && validStats(group.trades)
      && group.by_btc_trend && Object.values(group.by_btc_trend).every(validStats)
      && group.by_volatility && Object.values(group.by_volatility).every(validStats)
      && validHorizons(group.no_trade_horizons)
      && (group.owner_decisions === null || group.owner_decisions === undefined || (typeof group.owner_decisions === "object"
        && Object.entries(group.owner_decisions).every(([tag, item]) => CLASSIFICATIONS.includes(tag) && isCount(item?.decisions)
          && isCount(item.excluded_after_outcome)
          && (item.compared === false || (optionalDecimal(item.mean_signal_net_return) && validHorizons(item.signal_horizons)))))))
    && (board.decision_links === null || board.decision_links === undefined
      || ["current", "pending_outcome", "excluded_after_outcome"].every((key) => isCount(board.decision_links[key])));
  if (!ok) throw invalid("scoreboard");
  return board;
}
// LM1d: why a replayed-exit flag is or is not served (signal_outcome_api.replay_exit).
export const EXIT_LOOKUPS = Object.freeze(["FOUND", "NONE_STORED", "NOT_SCANNED", "NOT_APPLICABLE"]);
const validReplay = (item) => EXIT_LOOKUPS.includes(item.stored_exit_lookup)
  && (item.kind === "TRADE") === (item.stored_exit_lookup !== "NOT_APPLICABLE")
  && (item.stored_exit_lookup === "FOUND"
    ? typeof item.replay_exit_differs === "boolean" && isText(item.stored_exit_time)
    : item.replay_exit_differs === null && item.stored_exit_time === null);
const SIGNAL_KEYS = ["signal_id", "strategy_id", "strategy_version", "market", "symbol", "timeframe"];
const validPending = (row) => noServedAuthority(row) && row.status === "pending" && SIDES.includes(row.side) && isText(row.label)
  && [...SIGNAL_KEYS, "signal_close_time", "signal_created_at"].every((key) => isText(row[key]));
export function validateOutcomes(list) {
  const ok = list && typeof list.label === "string" && isCount(list.total) && Array.isArray(list.items)
    && list.items.every((item) => noAuthority(item) && ["TRADE", "HORIZON"].includes(item.kind) && SIDES.includes(item.side)
      && [...SIGNAL_KEYS, "signal_close_time"].every((key) => isText(item[key]))
      && ["net_return", "gross_return", "funding_return", "return_1", "return_5", "return_20"].every((key) => optionalDecimal(item[key]))
      && validReplay(item))
    && Array.isArray(list.pending) && isCount(list.pending_total) && typeof list.pending_scan_complete === "boolean"
    && list.pending.every(validPending);
  if (!ok) throw invalid("signal outcomes");
  return list;
}
export function validateJournalPage(page) {
  const ok = page && Array.isArray(page.items) && (page.next_cursor === null || isText(page.next_cursor))
    && page.items.every((entry) => noAuthority(entry) && isText(entry.entry_id) && isText(entry.recorded_at) && isText(entry.declared_action)
      // C-107v3 (#673): a Futures entry serves its symbol, interval and a direction paired with its
      // action (ABSTAIN: none; a trade intent: LONG or SHORT). A Spot entry serves no direction (#687 review).
      && (entry.futures_observation === undefined
        ? entry.direction === undefined || entry.direction === null
        : isText(entry.futures_observation?.symbol) && isText(entry.futures_observation.interval)
          && (entry.declared_action === "ABSTAIN" ? entry.direction === null : ["LONG", "SHORT"].includes(entry.direction))));
  if (!ok) throw invalid("decision journal");
  return page;
}
// LM1d: linked_after_outcome is true / false once the signal's outcome is
// stored (with outcome_known_at), null while none is.
const validLink = (link) => noAuthority(link) && CLASSIFICATIONS.includes(link.classification) && isText(link.signal?.artifact_id)
  && isText(link.decision?.artifact_id) && isText(link.recorded_at) && SIDES.includes(link.signal_side)
  && isFlag(link.linked_after_outcome) && optionalText(link.outcome_known_at)
  && (link.linked_after_outcome === null) === (link.outcome_known_at === null);
export function validateLinks(links) {
  const ok = links && Array.isArray(links.items) && links.items.every(validLink);
  if (!ok) throw invalid("decision–signal links");
  return links;
}
// LM1d candidates: the signals the POST would accept. Each status, the
// "if linked now" mark and already_linked are the API's; none is derived here.
export const OUTCOME_STATUSES = Object.freeze(["settled", "open", "pending"]);
const validCandidate = (row) => noServedAuthority(row) && SIDES.includes(row.side) && OUTCOME_STATUSES.includes(row.outcome_status)
  && [...SIGNAL_KEYS, "candle_close_time", "created_at"].every((key) => isText(row[key]))
  && typeof row.already_linked === "boolean" && isFlag(row.linked_after_outcome_if_linked_now) && optionalText(row.outcome_known_at)
  && (row.outcome_status === "settled") === (row.outcome_known_at !== null)
  && (row.linked_after_outcome_if_linked_now === null) === (row.outcome_known_at === null);
export function validateCandidates(body) {
  const ok = body && isText(body.label) && isText(body.decision_recorded_at) && isCount(body.limit) && Array.isArray(body.items)
    && (body.match === null || (body.match && isText(body.match.market) && optionalText(body.match.symbol) && isText(body.match.timeframe)))
    && body.items.every(validCandidate);
  if (!ok) throw invalid("signal candidates");
  return body;
}
// The POST reply: the stored link for exactly this decision and signal.
export function validateSaved(body, entryId, signalId) {
  const ok = body && typeof body.created === "boolean" && body.link && validLink(body.link)
    && body.link.decision.artifact_id === entryId && body.link.signal.artifact_id === signalId;
  if (!ok) throw invalid("saved link");
  return body;
}

// ---------- display helpers ----------
function el(document, tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}
// A served decimal shown rounded, exact value kept in the title; null shows "—".
function value(document, served, format = percent, className = "lr-num") {
  if (served === null || served === undefined) return el(document, "span", "—", `${className} lr-none`);
  const node = el(document, "span", format(served), className);
  node.title = `Exact backend value: ${served}`;
  if (format === percent) node.classList.add(Number(served) > 0 ? "lr-up" : Number(served) < 0 ? "lr-down" : "lr-flat");
  return node;
}
export const marketName = (market) => (market === "usdm" ? "Futures" : market === "spot" ? "Spot" : market);
const utc = (iso) => (typeof iso === "string" ? iso.slice(0, 16).replace("T", " ") : "—");
const human = (tag) => String(tag).replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());
const strategyName = (item) => `${item.strategy_id} v${item.strategy_version}`;
function cell(document, row, content, className) {
  const td = el(document, "td", undefined, className);
  if (content instanceof Object && "nodeType" in content) td.append(content); else td.textContent = content ?? "—";
  row.append(td);
  return td;
}
function table(document, headers, caption) {
  const wrap = el(document, "div", undefined, "lr-table-wrap");
  const node = el(document, "table", undefined, "lr-table");
  if (caption) node.append(el(document, "caption", caption, "sr-only"));
  const head = el(document, "tr");
  for (const text of headers) head.append(el(document, "th", text));
  const thead = el(document, "thead");
  thead.append(head);
  const body = el(document, "tbody");
  node.append(thead, body);
  wrap.append(node);
  return { wrap, body };
}
function select(document, label, options, onChange, control) {
  const wrap = el(document, "label", undefined, "lr-filter");
  wrap.append(el(document, "span", label));
  const input = el(document, "select");
  input.dataset.control = control;
  for (const [optionValue, text] of options) {
    const option = el(document, "option", text);
    option.value = optionValue;
    input.append(option);
  }
  input.addEventListener("change", () => onChange(input.value));
  wrap.append(input);
  return wrap;
}
// SELL exists only on Futures (USD-M): shown there always, on Spot only if served non-zero.
const sides = (counts, market) => SIDES.filter((side) => side !== "SELL" || market === "usdm" || counts.SELL > 0).map((side) => `${side} ${counts[side] ?? 0}`).join(" · ");
export function failClosed(document, parent, error) {
  parent.replaceChildren(el(document, "p", error.message, "lr-error"));
  parent.firstChild.setAttribute("role", "alert");
}

// ---------- 1. scoreboard ----------
function stats(document, item) {
  if (!item.trades) return el(document, "span", "0 trades", "lr-none");
  const node = el(document, "span", `${item.trades} trade${item.trades === 1 ? "" : "s"} (${TRADE_BASIS}) · win rate `);
  node.append(value(document, item.win_rate), " · expectancy ", value(document, item.expectancy));
  return node;
}
function splitRows(document, group) {
  const box = el(document, "div", undefined, "lr-splits");
  const column = (title, entries) => {
    const part = el(document, "div", undefined, "lr-split");
    part.append(el(document, "h4", title));
    for (const [label, node] of entries) {
      const line = el(document, "p", `${label}: `);
      line.append(node);
      part.append(line);
    }
    box.append(part);
  };
  column("By BTC 200-day trend", Object.entries(group.by_btc_trend).map(([tag, item]) => [human(tag), stats(document, item)]));
  column("By volatility (own 1-year terciles)", Object.entries(group.by_volatility).map(([tag, item]) => [human(tag), stats(document, item)]));
  const horizons = group.no_trade_horizons;
  column(`NO_TRADE / EXIT: what price did next, mean ${HORIZON_BASIS} (${horizons.signals} signal${horizons.signals === 1 ? "" : "s"})`,
    [["After 1 bar", value(document, horizons.mean_return_1)], ["After 5 bars", value(document, horizons.mean_return_5)], ["After 20 bars", value(document, horizons.mean_return_20)]]);
  return box;
}
export function renderScoreboard(document, parent, board, filters = { market: "", timeframe: "" }) {
  validateScoreboard(board);
  parent.replaceChildren();
  if (!board.groups.length) {
    parent.append(el(document, "p", "No signal outcomes are stored yet. Groups appear here once the daily check has stored the outcome of closed signals (C-111): a trade after its exit, a NO_TRADE or EXIT after 20 bars.", "lr-empty"));
    return;
  }
  const shown = board.groups.filter((group) => (!filters.market || group.market === filters.market) && (!filters.timeframe || group.timeframe === filters.timeframe));
  const { wrap, body } = table(document, ["", "Strategy", "Market", "Coin", "TF", "Signals by side", "First → last", "Trades", "Win rate", "Avg win / loss", "Expectancy", "Profit factor", "Max DD", "Label"], "Signal scoreboard");
  for (const group of shown) {
    const row = el(document, "tr", undefined, "lr-group");
    row.dataset.group = `${group.strategy_id}|${group.strategy_version}|${group.market}|${group.symbol}|${group.timeframe}`;
    const toggle = el(document, "button", "▸", "lr-expand");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", `Show the splits for ${strategyName(group)} ${group.symbol} ${group.timeframe}`);
    cell(document, row, toggle);
    cell(document, row, strategyName(group), "lr-strong");
    cell(document, row, marketName(group.market));
    cell(document, row, group.symbol);
    cell(document, row, group.timeframe);
    cell(document, row, sides(group.signals_by_side, group.market));
    cell(document, row, `${group.first_signal_close.slice(0, 10)} → ${group.last_signal_close.slice(0, 10)}`);
    const t = group.trades;
    cell(document, row, String(t.trades));
    cell(document, row, value(document, t.win_rate));
    const avg = el(document, "span");
    avg.append(value(document, t.average_win), " / ", value(document, t.average_loss));
    cell(document, row, avg);
    cell(document, row, value(document, t.expectancy));
    cell(document, row, value(document, t.profit_factor, plain));
    cell(document, row, value(document, t.max_drawdown === null ? null : t.max_drawdown, (v) => `−${percent(v)}`, "lr-num lr-dd"));
    const label = cell(document, row, el(document, "span", group.label, "lr-label"));
    label.title = `Latest validation stage: ${group.latest_validation_stage ?? "—"}`;
    const detail = el(document, "tr", undefined, "lr-detail");
    detail.hidden = true;
    const detailCell = el(document, "td");
    detailCell.colSpan = 14;
    detailCell.append(splitRows(document, group));
    detail.append(detailCell);
    toggle.addEventListener("click", () => {
      detail.hidden = !detail.hidden;
      toggle.textContent = detail.hidden ? "▸" : "▾";
      toggle.setAttribute("aria-expanded", String(!detail.hidden));
    });
    body.append(row, detail);
  }
  parent.append(wrap);
  if (!shown.length) parent.append(el(document, "p", "No group matches these filters.", "lr-empty"));
  parent.append(el(document, "p", `Labels are exactly as served ("research — not proven" unless the strategy reached FORWARD_PASS). ${board.rule ?? ""} The API serves no minimum-signal threshold: figures are shown as served, and "—" means it served no value (for example no trades).`, "lr-foot"));
}

// ---------- 2. signal outcomes (settled, C-111) ----------
// #678 review: each result states its basis. A trade is net after its costs and
// funding; a NO_TRADE / EXIT horizon is close to close, with no costs (nothing traded).
export const TRADE_BASIS = "net after costs and funding";
export const HORIZON_BASIS = "close-to-close, no costs";
function outcomeResult(document, item) {
  if (item.kind === "TRADE") {
    const node = el(document, "span", undefined, "lr-result");
    node.append(value(document, item.net_return), el(document, "span", ` ${TRADE_BASIS}`, "lr-basis"));
    return node;
  }
  const node = el(document, "span", "1 / 5 / 20 bars: ", "lr-result");
  node.append(value(document, item.return_1), " / ", value(document, item.return_5), " / ", value(document, item.return_20), el(document, "span", ` ${HORIZON_BASIS}`, "lr-basis"));
  return node;
}
// The existing desk deep link (?instrument&timeframe#charts, UR3) for Spot coins on the desk; Futures has none.
export function chartLink(document, item, symbols) {
  const listing = item.market === "spot" ? symbols.find((entry) => entry.symbol === item.symbol) : null;
  if (!listing) {
    const note = el(document, "span", item.market === "usdm" ? "Futures: Charts › Futures" : "not on the desk", "lr-muted");
    note.title = "The desk has no deep link for this market or coin.";
    return note;
  }
  const link = el(document, "a", "View on chart", "lr-chart-link");
  link.href = `./?${new URLSearchParams({ instrument: listing.instrument_id, timeframe: item.timeframe })}#charts`;
  link.title = `Opens Charts on ${item.symbol} ${item.timeframe} (read only); the signal candle closed ${utc(item.signal_close_time)} UTC.`;
  return link;
}
function outcomeDetail(document, item) {
  const box = el(document, "div", undefined, "lr-outcome-detail");
  box.append(el(document, "h4", `${strategyName(item)} · ${marketName(item.market)} ${item.symbol} ${item.timeframe} · ${item.side} · signal ${utc(item.signal_close_time)} UTC`));
  const facts = item.kind === "TRADE"
    ? [["Entry", `${utc(item.entry_time)} UTC at ${item.entry_fill ?? "—"}`], ["Exit (replayed rule)", `${utc(item.exit_time)} UTC at ${item.exit_fill ?? "—"} · ${item.exit_reason ?? "—"}`], ["Bars held", item.bars_held ?? "—"],
      ["Gross return (price only, before costs and funding)", value(document, item.gross_return)], ["Funding (USD-M; included in net)", value(document, item.funding_return)], [`Net return (${TRADE_BASIS.replace("net ", "")})`, value(document, item.net_return)]]
    : [[`After 1 bar (${HORIZON_BASIS})`, value(document, item.return_1)], [`After 5 bars (${HORIZON_BASIS})`, value(document, item.return_5)], [`After 20 bars (${HORIZON_BASIS})`, value(document, item.return_20)]];
  facts.push(["Max adverse / favourable excursion", (() => { const n = el(document, "span"); n.append(value(document, item.max_adverse_excursion), " / ", value(document, item.max_favourable_excursion)); return n; })()],
    ["Costs", `fee ${item.fee_bps ?? "—"} bps · slippage ${item.slippage_bps ?? "—"} bps`], ["Regime at the signal", `BTC ${human(item.regime_btc_trend ?? "—")} · volatility ${human(item.regime_volatility ?? "—")}`],
    ["Validation stage", item.validation_stage ?? "—"], ["Candles", `${utc(item.candles_first_open)} → ${utc(item.candles_last_open)} UTC · ${item.candles_sha256 ?? "—"}`], ["Computed", `${utc(item.computed_at)} UTC`], ["Signal", item.signal_id]);
  const list = el(document, "dl", undefined, "lr-facts");
  for (const [name, shown] of facts) {
    const value_ = el(document, "dd");
    if (shown instanceof Object && "nodeType" in shown) value_.append(shown); else value_.textContent = String(shown);
    list.append(el(document, "dt", name), value_);
  }
  box.append(list, el(document, "p", `Replayed exit vs the stored EXIT record: ${exitText(item)}`, "lr-exit-check"), el(document, "p", item.label ?? "", "lr-foot"));
  return box;
}
// LM1d replayed-exit flag, as served (stored_exit_lookup says why it is absent).
// Both times are the API's; the browser compares nothing.
function exitText(item) {
  switch (item.stored_exit_lookup) {
    case "FOUND": return `${item.replay_exit_differs ? "differs" : "the same"} — stored EXIT signal closed ${utc(item.stored_exit_time)} UTC; replayed exit ${utc(item.exit_time)} UTC.`;
    case "NONE_STORED": return "no stored EXIT signal after this entry.";
    case "NOT_SCANNED": return "not checked — the API's bounded scan of later signals stopped before finding one.";
    default: return "not applicable (a NO_TRADE / EXIT horizon).";
  }
}
function exitFlag(document, item) {
  if (item.replay_exit_differs === true) {
    const chip = el(document, "span", "replayed exit differs", "lr-flag");
    chip.title = `Replayed exit vs the stored EXIT record: ${exitText(item)}`;
    return chip;
  }
  const node = el(document, "span", item.stored_exit_lookup === "NOT_SCANNED" ? "not checked" : "—", "lr-muted");
  node.title = `Replayed exit vs the stored EXIT record: ${exitText(item)}`;
  return node;
}
// A pending signal (no outcome stored yet): its served facts and no result.
function pendingRow(document, row, symbols) {
  const tr = el(document, "tr", undefined, "lr-pending");
  tr.dataset.signal = row.signal_id;
  cell(document, tr, utc(row.signal_close_time));
  cell(document, tr, strategyName(row));
  cell(document, tr, `${row.symbol} ${row.timeframe}${row.market === "usdm" ? " (Futures)" : ""}`);
  cell(document, tr, row.side);
  cell(document, tr, el(document, "span", row.status, "lr-status lr-status-pending"));
  cell(document, tr, el(document, "span", "—", "lr-none")).title = "No outcome is stored yet, so there is no result.";
  cell(document, tr, "—");
  cell(document, tr, chartLink(document, row, symbols));
  return tr;
}
export function renderOutcomes(document, parent, list, { filters = {}, symbols = [], selected = null, onSelect = () => {} } = {}) {
  validateOutcomes(list);
  parent.replaceChildren();
  if (!list.items.length && !list.pending.length) {
    parent.append(el(document, "p", "No signal outcomes and no pending signals yet. A signal appears here once it is stored, and settles once the candles that decide it have closed and the daily check has stored its outcome.", "lr-empty"));
    return;
  }
  const match = (item) => (!filters.strategy || item.strategy_id === filters.strategy) && (!filters.symbol || item.symbol === filters.symbol)
    && (!filters.market || item.market === filters.market);
  const settled = filters.status === "pending" ? [] : list.items.filter(match);
  const pending = filters.status === "settled" ? [] : list.pending.filter(match);
  // Newest signal first across both lists (display order only; each list is served newest first).
  const shown = [...settled.map((item) => ({ item })), ...pending.map((row) => ({ row }))]
    .sort((a, b) => Date.parse((b.item ?? b.row).signal_close_time) - Date.parse((a.item ?? a.row).signal_close_time));
  const { wrap, body } = table(document, ["Signal time (UTC)", "Strategy", "Coin", "Side", "Outcome", "Result", "Flags", ""], "Signal outcomes");
  for (const { item, row: waiting } of shown) {
    if (waiting) { body.append(pendingRow(document, waiting, symbols)); continue; }
    const row = el(document, "tr", undefined, "lr-outcome");
    row.dataset.signal = item.signal_id;
    row.tabIndex = 0;
    row.setAttribute("aria-selected", String(selected === item.signal_id));
    cell(document, row, utc(item.signal_close_time));
    cell(document, row, strategyName(item));
    cell(document, row, `${item.symbol} ${item.timeframe}${item.market === "usdm" ? " (Futures)" : ""}`);
    cell(document, row, item.side);
    cell(document, row, el(document, "span", item.kind === "TRADE" ? `settled · ${item.exit_reason ?? "exit"}` : "settled · horizon", "lr-status"));
    cell(document, row, outcomeResult(document, item));
    cell(document, row, exitFlag(document, item));
    cell(document, row, chartLink(document, item, symbols));
    const open = () => onSelect(item.signal_id);
    row.addEventListener("click", (event) => { if (!event.target.closest("a")) open(); });
    row.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); } });
    body.append(row);
    if (selected === item.signal_id) {
      const detail = el(document, "tr", undefined, "lr-detail");
      const td = el(document, "td");
      td.colSpan = 8;
      td.append(outcomeDetail(document, item));
      detail.append(td);
      body.append(detail);
    }
  }
  parent.append(wrap);
  if (!shown.length) parent.append(el(document, "p", "No signal matches these filters.", "lr-empty"));
  const scan = list.pending_scan_complete ? "" : " The API scanned only the newest signals without an outcome; older ones are not counted here.";
  parent.append(
    el(document, "p", `Showing ${settled.length} settled of ${list.items.length} read (${list.total} stored) and ${pending.length} pending of ${list.pending.length} read (${list.pending_total} found), newest signal first.${scan} ${list.label}`, "lr-foot"),
    el(document, "p", "\"Replayed exit differs\": the API's outcome replay found a different exit than the stored EXIT signal (LM1d); both are shown in the signal's detail. \"Pending\": no outcome is stored yet, so there is no result.", "lr-foot"),
  );
}

// ---------- 3. my decisions vs signals ----------
function comparison(document, board) {
  const box = el(document, "div", undefined, "lr-comparison");
  const groups = (board?.groups ?? []).filter((group) => group.owner_decisions
    && Object.values(group.owner_decisions).some((item) => item.decisions > 0 || item.excluded_after_outcome > 0));
  if (board === null) { box.append(el(document, "p", "The scoreboard could not be read, so no comparison is shown.", "lr-muted")); return box; }
  if (board.decision_links === null || board.decision_links === undefined) {
    box.append(el(document, "p", "The decision–signal link store is not available on this API, so no comparison is served.", "lr-muted"));
    return box;
  }
  const served = board.decision_links;
  box.append(el(document, "p", `Current decision–signal links: ${served.current} (${served.pending_outcome} waiting for their signal's outcome; ${served.excluded_after_outcome} linked after the outcome was known, shown but not counted).`));
  // Only where counts are shown: they are exactly as served.
  const note = el(document, "p", "Counts and means are exactly as served. The API leaves out of every comparison a link made after its signal's outcome was known (\"linked after outcome\").", "lr-muted");
  if (!groups.length) {
    box.append(el(document, "p", "No linked decision has a settled signal outcome yet. The comparison appears once a linked signal's outcome is stored.", "lr-empty"), note);
    return box;
  }
  const { wrap, body } = table(document, ["Strategy · coin", ...CLASSIFICATIONS], "Owner-decision comparison");
  for (const group of groups) {
    const row = el(document, "tr");
    cell(document, row, `${strategyName(group)} · ${marketName(group.market)} ${group.symbol} ${group.timeframe}`);
    for (const tag of CLASSIFICATIONS) {
      const item = group.owner_decisions[tag];
      const content = el(document, "span", `${item?.decisions ?? 0}`);
      if (item?.compared === false) content.append(el(document, "span", " (counted, not compared)", "lr-muted"));
      else if (item) {
        if (item.signal_trades) { content.append(` · mean ${TRADE_BASIS} `); content.append(value(document, item.mean_signal_net_return)); }
        if (item.signal_horizons?.signals) { content.append(` · mean after 20 bars, ${HORIZON_BASIS} `); content.append(value(document, item.signal_horizons.mean_return_20)); }
      }
      if (item?.excluded_after_outcome) content.append(el(document, "span", ` · ${item.excluded_after_outcome} linked after outcome, not counted`, "lr-excluded"));
      cell(document, row, content).dataset.classification = tag;
    }
    body.append(row);
  }
  box.append(wrap, note);
  return box;
}
function outcomeText(document, outcome) {
  if (!outcome) return el(document, "span", "no outcome stored", "lr-muted");
  return outcomeResult(document, outcome);
}
// LM1d mark on a link, as served: true → shown, not counted; null → decided once the outcome is stored.
function linkMark(document, link) {
  const node = el(document, "span", `linked ${utc(link.recorded_at)} UTC`);
  if (link.linked_after_outcome === true) {
    const chip = el(document, "span", "linked after outcome", "lr-flag");
    chip.title = `The signal's outcome was known at ${utc(link.outcome_known_at)} UTC, before this link was recorded.`;
    node.append(" ", chip, el(document, "span", " not counted", "lr-muted"));
  } else if (link.linked_after_outcome === null) {
    node.append(el(document, "span", " · after-outcome check once its outcome is stored", "lr-muted"));
  }
  return node;
}
function linkButton(document, entry, text, onLink) {
  const button = el(document, "button", text, "lr-link-button");
  button.type = "button";
  button.dataset.entry = entry.entry_id;
  button.setAttribute("aria-haspopup", "dialog");
  button.addEventListener("click", () => onLink(entry));
  return button;
}
// The decision's coin and action as served: Spot (C-107v2 snapshot) or Futures
// (C-107v3, #673: research data with its direction).
export function decisionCoin(entry) {
  if (entry.snapshot_observation) return `${entry.snapshot_observation.instrument_id} ${entry.snapshot_observation.timeframe}`;
  if (entry.futures_observation) return `${entry.futures_observation.symbol} ${entry.futures_observation.interval} (Futures)`;
  return null;
}
export const decisionText = (entry) => (entry.direction ? `${entry.declared_action} · ${entry.direction}` : entry.declared_action);
export function renderDecisions(document, parent, { entries, links, outcomes, signals = new Map(), board = null, onLink = null }) {
  parent.replaceChildren(comparison(document, board));
  if (!entries.length) {
    parent.append(el(document, "p", "No journal decisions are recorded yet. Record a decision from Charts or Today; it appears here with its linked signal and classification.", "lr-empty"));
    return;
  }
  const { wrap, body } = table(document, ["Decision (UTC)", "Coin", "My decision", "Linked signal", "Classification", "Outcome", "Link"], "My decisions vs signals");
  for (const entry of entries) {
    const coin = decisionCoin(entry) ?? "—";
    const served = links.get(entry.entry_id);
    const rows = served instanceof Error ? [served] : served?.length ? served : [null];
    for (const [index, link] of rows.entries()) {
      const row = el(document, "tr", undefined, "lr-decision");
      row.dataset.entry = entry.entry_id;
      cell(document, row, utc(entry.recorded_at));
      cell(document, row, coin);
      cell(document, row, decisionText(entry));
      if (link instanceof Error) {
        const td = cell(document, row, link.message, "lr-error");
        td.colSpan = 4;
        body.append(row);
        continue;
      }
      if (!link) {
        cell(document, row, "—");
        cell(document, row, "—");
        cell(document, row, "—");
        cell(document, row, onLink ? linkButton(document, entry, "Link to signal", onLink) : el(document, "span", "no link yet", "lr-muted"));
        body.append(row);
        continue;
      }
      const signalId = link.signal.artifact_id;
      const outcome = outcomes.get(signalId);
      const signal = outcome ?? signals.get(signalId) ?? null;
      cell(document, row, signal ? `${strategyName(signal)} · ${signal.symbol} ${signal.timeframe} · ${link.signal_side}` : `${link.signal_side} · ${signalId.slice(0, 8)}…`).title = `Signal ${signalId}`;
      cell(document, row, el(document, "span", link.classification, `lr-class lr-class-${link.classification.toLowerCase()}`));
      cell(document, row, outcomeText(document, outcome));
      const linked = cell(document, row, linkMark(document, link));
      // A decision may be linked to more than one signal: the last row offers another.
      if (onLink && index === rows.length - 1) { const more = el(document, "div", undefined, "lr-link-more"); more.append(linkButton(document, entry, "Link another", onLink)); linked.append(more); }
      row.dataset.classification = link.classification;
      if (link.linked_after_outcome === true) row.dataset.afterOutcome = "true";
      body.append(row);
    }
  }
  parent.append(wrap, el(document, "p", "Classification is the backend's fixed rule (C-112), shown as served. A link records when it was made; the API marks a link made after its signal's outcome was known and leaves it out of the comparison.", "lr-foot"));
}

// ---------- link dialog (LM1d candidates; the existing C-112 POST) ----------
function candidateLabel(document, row) {
  const label = el(document, "span", undefined, "lr-candidate-text");
  label.append(el(document, "strong", `${strategyName(row)} · ${row.side}`), ` ${marketName(row.market)} ${row.symbol} ${row.timeframe} · ${utc(row.candle_close_time)} UTC `,
    el(document, "span", row.outcome_status, `lr-status lr-status-${row.outcome_status}`));
  if (row.already_linked) label.append(" ", el(document, "span", "already linked", "lr-label"));
  if (row.linked_after_outcome_if_linked_now === true) {
    const warn = el(document, "span", AFTER_OUTCOME_WARNING, "lr-flag lr-after-outcome");
    warn.title = `Outcome known at ${utc(row.outcome_known_at)} UTC (served).`;
    label.append(" ", warn);
  }
  return label;
}
// Opens the dialog for one decision. Reads the served candidates; nothing is
// sent until "Confirm link"; the reply's classification and mark are shown as served.
export async function openLinkDialog({ document, fetcher, entry, onSaved = () => {} }) {
  const dialog = el(document, "dialog", undefined, "lr-dialog");
  dialog.setAttribute("aria-labelledby", "lr-dialog-title");
  const head = el(document, "div", undefined, "lr-dialog-head");
  const close = el(document, "button", "✕", "lr-dialog-close");
  close.type = "button";
  close.setAttribute("aria-label", "Close");
  const title = el(document, "h3", "Link decision to a signal");
  title.id = "lr-dialog-title";
  head.append(title, close);
  const coin = decisionCoin(entry) ?? "no instrument recorded";
  const list = el(document, "div", undefined, "lr-candidates");
  list.setAttribute("role", "radiogroup");
  list.setAttribute("aria-label", "Signal candidates");
  list.append(el(document, "p", "Reading the signal candidates…", "lr-muted"));
  const status = el(document, "p", undefined, "lr-dialog-status");
  status.setAttribute("role", "status");
  const cancel = el(document, "button", "Cancel");
  cancel.type = "button";
  const confirm = el(document, "button", "Confirm link", "primary lr-confirm");
  confirm.type = "button";
  confirm.disabled = true;
  const actions = el(document, "div", undefined, "lr-dialog-actions");
  actions.append(cancel, confirm);
  dialog.append(head, el(document, "p", `Decision: ${decisionText(entry)} · ${coin} · recorded ${utc(entry.recorded_at)} UTC`, "lr-dialog-decision"), list,
    el(document, "p", "Linking time: now (stored with the link). Classification is set by the backend's fixed rule, not chosen here. A link made after the selected signal's outcome is known is shown but does not count as a prospective decision.", "lr-muted"),
    status, actions);
  document.body.append(dialog);
  let saved = false;
  let sent = false; // a POST was sent: on close the decisions are re-read, even if its reply was lost
  const finish = () => { dialog.close?.(); dialog.remove(); if (sent) onSaved(); };
  close.addEventListener("click", finish);
  cancel.addEventListener("click", finish);
  dialog.addEventListener("close", () => { if (dialog.isConnected) finish(); });
  if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
  let candidates;
  try {
    candidates = validateCandidates(await readJson(fetcher, candidatesPath(entry.entry_id)));
  } catch (error) {
    list.replaceChildren(el(document, "p", error.message, "lr-error"));
    list.firstChild.setAttribute("role", "alert");
    return dialog;
  }
  list.replaceChildren();
  if (!candidates.items.length) list.append(el(document, "p", "No signal the API would accept for this decision (signals stored at or before the decision, on its coin and timeframe).", "lr-empty"));
  let chosen = null;
  for (const row of candidates.items) {
    const option = el(document, "label", undefined, "lr-candidate");
    option.dataset.signal = row.signal_id;
    const radio = el(document, "input");
    radio.type = "radio";
    radio.name = "lr-candidate";
    radio.value = row.signal_id;
    radio.disabled = row.already_linked;
    radio.addEventListener("change", () => { chosen = row.signal_id; confirm.disabled = false; status.textContent = ""; });
    option.append(radio, candidateLabel(document, row));
    list.append(option);
  }
  confirm.addEventListener("click", async () => {
    if (!chosen || saved) return;
    confirm.disabled = true;
    status.className = "lr-dialog-status";
    status.textContent = "Saving the link…";
    sent = true;
    try {
      const reply = validateSaved(await postLink(fetcher, entry.entry_id, chosen), entry.entry_id, chosen);
      saved = true;
      const link = reply.link;
      status.replaceChildren(`${reply.created ? "Saved" : "Already stored (nothing new written)"}. Classification: `,
        el(document, "span", link.classification, `lr-class lr-class-${link.classification.toLowerCase()}`),
        link.linked_after_outcome === true ? " · linked after outcome — not counted in the comparison." : link.linked_after_outcome === null ? " · after-outcome check once its outcome is stored." : ".");
      for (const radio of list.querySelectorAll("input")) radio.disabled = true;
      cancel.textContent = "Close";
    } catch (error) {
      status.className = "lr-dialog-status lr-error";
      status.textContent = error.message.startsWith("Invalid saved link") ? "The API's reply could not be confirmed. Re-open My results to see whether the link was stored." : error.message;
      confirm.disabled = false;
    }
  });
  return dialog;
}

// ---------- bootstrap ----------
// symbols (U3): the desk's shared /symbols read, so the page asks it once.
export async function bootstrapLearning({ document, fetcher = globalThis.fetch, symbols = null }) {
  const boardBox = document.getElementById("learning-scoreboard");
  const outcomesBox = document.getElementById("learning-outcomes");
  const decisionsBox = document.getElementById("learning-decisions");
  if (!boardBox || !outcomesBox || !decisionsBox) return;
  for (const box of [boardBox, outcomesBox, decisionsBox]) box.replaceChildren(el(document, "p", "Reading from the local research API…", "lr-muted"));
  const symbolsRead = (symbols ? symbols() : listSupportedSymbols(fetcher)).then((body) => (Array.isArray(body?.instruments) ? body.instruments : [])).catch(() => []);
  let board = null;
  let outcomes = null;
  // 1. Scoreboard.
  const boardFilters = { market: "", timeframe: "" };
  const boardRead = readJson(fetcher, SCOREBOARD_PATH).then(validateScoreboard).then((served) => {
    board = served;
    const draw = () => renderScoreboard(document, boardTable, board, boardFilters);
    const bar = el(document, "div", undefined, "lr-filters");
    const markets = [...new Set(board.groups.map((group) => group.market))];
    const timeframes = [...new Set(board.groups.map((group) => group.timeframe))];
    bar.append(select(document, "Market", [["", "all"], ...markets.map((m) => [m, marketName(m)])], (v) => { boardFilters.market = v; draw(); }, "learning-board-market"),
      select(document, "Timeframe", [["", "all"], ...timeframes.map((t) => [t, t])], (v) => { boardFilters.timeframe = v; draw(); }, "learning-board-timeframe"));
    const boardTable = el(document, "div");
    boardBox.replaceChildren(bar, boardTable);
    draw();
  }).catch((error) => failClosed(document, boardBox, error));
  // 2. Outcomes.
  const outcomeFilters = { strategy: "", symbol: "", market: "", status: "" };
  let selected = null;
  const outcomesRead = Promise.all([readJson(fetcher, OUTCOMES_PATH).then(validateOutcomes), symbolsRead]).then(([served, symbols]) => {
    outcomes = served;
    const list = el(document, "div");
    const draw = () => renderOutcomes(document, list, outcomes, { filters: outcomeFilters, symbols, selected, onSelect: (id) => { selected = selected === id ? null : id; draw(); } });
    const unique = (key) => [...new Set([...outcomes.items, ...outcomes.pending].map((item) => item[key]))];
    const bar = el(document, "div", undefined, "lr-filters");
    bar.append(
      select(document, "Strategy", [["", "all"], ...unique("strategy_id").map((s) => [s, s])], (v) => { outcomeFilters.strategy = v; draw(); }, "learning-outcome-strategy"),
      select(document, "Coin", [["", "all"], ...unique("symbol").map((s) => [s, s])], (v) => { outcomeFilters.symbol = v; draw(); }, "learning-outcome-coin"),
      select(document, "Market", [["", "all"], ...unique("market").map((m) => [m, marketName(m)])], (v) => { outcomeFilters.market = v; draw(); }, "learning-outcome-market"),
      select(document, "Status", [["", "all"], ["settled", "settled"], ["pending", "pending"]], (v) => { outcomeFilters.status = v; draw(); }, "learning-outcome-status"),
    );
    outcomesBox.replaceChildren(bar, list);
    draw();
  }).catch((error) => failClosed(document, outcomesBox, error));
  // 3. Decisions vs signals (after the outcomes and the scoreboard, which it reads from).
  await Promise.all([boardRead, outcomesRead]);
  let comparisonBoard = board; // the comparison keeps its own read; section 1 is never redrawn from a re-read
  await loadDecisions();
  // After a link is saved, the decisions and the comparison are re-read (the scoreboard
  // section above keeps its own read; nothing is patched in the browser).
  async function reloadDecisions() {
    decisionsBox.replaceChildren(el(document, "p", "Reading from the local research API…", "lr-muted"));
    try { comparisonBoard = validateScoreboard(await readJson(fetcher, SCOREBOARD_PATH)); } catch { comparisonBoard = null; }
    await loadDecisions();
  }
  async function loadDecisions() {
    try {
      const page = validateJournalPage(await readJson(fetcher, `${JOURNAL_PATH}?limit=20`));
      const links = new Map();
      await Promise.all(page.items.map(async (entry) => {
        try {
          links.set(entry.entry_id, validateLinks(await readJson(fetcher, linksPath(entry.entry_id))).items);
        } catch (error) {
          links.set(entry.entry_id, error);
        }
      }));
      const byOutcome = new Map((outcomes?.items ?? []).map((item) => [item.signal_id, item]));
      // Linked signals without a stored outcome: their served C-110 record names the strategy and coin.
      const missing = [...new Set([...links.values()].flatMap((items) => (Array.isArray(items) ? items : []).map((link) => link.signal.artifact_id)).filter((id) => !byOutcome.has(id)))];
      const signals = new Map();
      await Promise.all(missing.map(async (id) => {
        try {
          const served = await readJson(fetcher, SIGNAL_PATH(id));
          const record = served?.signal;
          // Same rule for the C-110 record: a non-conforming one is not used (the row keeps the link's side and id).
          if (noAuthority(record) && isText(record.strategy_id) && isText(record.symbol) && isText(record.timeframe)) signals.set(id, record);
        } catch { /* the row keeps the link's own side and id */ }
      }));
      const onLink = (entry) => openLinkDialog({ document, fetcher, entry, onSaved: reloadDecisions });
      renderDecisions(document, decisionsBox, { entries: page.items, links, outcomes: byOutcome, signals, board: comparisonBoard, onLink });
      if (page.next_cursor) decisionsBox.append(el(document, "p", "Showing the 20 most recent decisions.", "lr-foot"));
    } catch (error) {
      failClosed(document, decisionsBox, error);
    }
  }
}
