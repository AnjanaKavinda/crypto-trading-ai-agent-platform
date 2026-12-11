// #672 UI Bundle 12 — learning screens in My results (LM1a–c, #650), read only.
// Three sections under the existing U8 score:
//   1. Signal scoreboard   GET /api/research/signal-outcomes/scoreboard (LM1b)
//   2. Signal outcomes     GET /api/research/signal-outcomes (C-111, settled)
//   3. Decisions vs signals GET /api/research/decision-journal (C-107) and
//      GET /api/research/decision-journal/{entry_id}/signal-links (C-112),
//      with the scoreboard's owner-decision comparison (LM1c).
// Values are shown exactly as served (decimal strings; display rounding keeps
// the exact value in the element title). Nothing is recalculated, and nothing
// is written: owner-answer:lm1c-after-outcome (#516) defers the link dialog,
// the "linked after outcome" mark, the "replayed exit differs" flag and pending
// signals until the API serves them (#676); each shows "not served yet".
import { API_ORIGIN } from "./runtime-config.mjs";
import { listSupportedSymbols } from "./research-api.mjs";
import { percent, plain } from "./owner-results.mjs";

export const SCOREBOARD_PATH = "/api/research/signal-outcomes/scoreboard";
export const OUTCOMES_PATH = "/api/research/signal-outcomes";
export const JOURNAL_PATH = "/api/research/decision-journal";
export const linksPath = (entryId) => `${JOURNAL_PATH}/${encodeURIComponent(entryId)}/signal-links`;
export const SIGNAL_PATH = (signalId) => `/api/signals/${encodeURIComponent(signalId)}`;
export const NOT_SERVED = "not served yet";
export const NOT_SERVED_TITLE = "The research API does not serve this yet (#676); nothing is computed in the browser.";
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
          && (item.compared === false || (optionalDecimal(item.mean_signal_net_return) && validHorizons(item.signal_horizons)))))));
  if (!ok) throw invalid("scoreboard");
  return board;
}
export function validateOutcomes(list) {
  const ok = list && typeof list.label === "string" && isCount(list.total) && Array.isArray(list.items)
    && list.items.every((item) => noAuthority(item) && ["TRADE", "HORIZON"].includes(item.kind)
      && ["signal_id", "strategy_id", "strategy_version", "market", "symbol", "timeframe", "signal_close_time", "side"].every((key) => isText(item[key]))
      && ["net_return", "gross_return", "funding_return", "return_1", "return_5", "return_20"].every((key) => optionalDecimal(item[key])));
  if (!ok) throw invalid("signal outcomes");
  return list;
}
export function validateJournalPage(page) {
  const ok = page && Array.isArray(page.items) && (page.next_cursor === null || isText(page.next_cursor))
    && page.items.every((entry) => noAuthority(entry) && isText(entry.entry_id) && isText(entry.recorded_at) && isText(entry.declared_action));
  if (!ok) throw invalid("decision journal");
  return page;
}
export function validateLinks(links) {
  const ok = links && Array.isArray(links.items)
    && links.items.every((link) => link && CLASSIFICATIONS.includes(link.classification) && isText(link.signal?.artifact_id)
      && isText(link.decision?.artifact_id) && isText(link.recorded_at) && isText(link.signal_side) && noAuthority(link));
  if (!ok) throw invalid("decision–signal links");
  return links;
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
export function notServed(document, what) {
  const node = el(document, "span", NOT_SERVED, "lr-not-served");
  node.title = `${what}: ${NOT_SERVED_TITLE}`;
  node.dataset.deferred = what;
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
  box.append(list);
  const flag = el(document, "p", "Replayed exit vs the stored EXIT record: ");
  flag.append(notServed(document, "Replayed exit differs flag"));
  box.append(flag, el(document, "p", item.label ?? "", "lr-foot"));
  return box;
}
export function renderOutcomes(document, parent, list, { filters = {}, symbols = [], selected = null, onSelect = () => {} } = {}) {
  validateOutcomes(list);
  parent.replaceChildren();
  const pending = el(document, "p", "Pending signals (no outcome stored yet): ");
  pending.append(notServed(document, "Pending signals"));
  pending.className = "lr-muted";
  if (!list.items.length) {
    parent.append(el(document, "p", "No settled signal outcomes yet. A signal appears here once the candles that decide it have closed and the daily check has stored its outcome.", "lr-empty"), pending);
    return;
  }
  const shown = list.items.filter((item) => (!filters.strategy || item.strategy_id === filters.strategy) && (!filters.symbol || item.symbol === filters.symbol)
    && (!filters.market || item.market === filters.market) && (!filters.status || filters.status === "settled"));
  const { wrap, body } = table(document, ["Signal time (UTC)", "Strategy", "Coin", "Side", "Outcome", "Result", "Flags", ""], "Signal outcomes");
  for (const item of shown) {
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
    cell(document, row, notServed(document, "Replayed exit differs flag"));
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
  if (!shown.length) parent.append(el(document, "p", "No settled outcome matches these filters.", "lr-empty"));
  parent.append(el(document, "p", `Showing ${shown.length} of ${list.items.length} read (${list.total} stored), newest signal first. ${list.label}`, "lr-foot"), pending);
}

// ---------- 3. my decisions vs signals ----------
function comparison(document, board) {
  const box = el(document, "div", undefined, "lr-comparison");
  const groups = (board?.groups ?? []).filter((group) => group.owner_decisions && Object.values(group.owner_decisions).some((item) => item.decisions > 0));
  const note = el(document, "p", "Links made after the outcome was known: ", "lr-muted");
  note.append(notServed(document, "Linked after outcome mark"));
  if (board === null) { box.append(el(document, "p", "The scoreboard could not be read, so no comparison is shown.", "lr-muted"), note); return box; }
  // Only where counts are shown: they are as served and include every current link.
  note.append(" — the counts are exactly as served and include every current link.");
  if (board.decision_links === null || board.decision_links === undefined) {
    box.append(el(document, "p", "The decision–signal link store is not available on this API, so no comparison is served.", "lr-muted"));
    return box;
  }
  box.append(el(document, "p", `Current decision–signal links: ${board.decision_links.current} (${board.decision_links.pending_outcome} waiting for their signal's outcome).`));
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
export function renderDecisions(document, parent, { entries, links, outcomes, signals = new Map(), board = null }) {
  parent.replaceChildren(comparison(document, board));
  if (!entries.length) {
    parent.append(el(document, "p", "No journal decisions are recorded yet. Record a decision from Charts or Today; it appears here with its linked signal and classification.", "lr-empty"));
    return;
  }
  const { wrap, body } = table(document, ["Decision (UTC)", "Coin", "My decision", "Linked signal", "Classification", "Outcome", "Link"], "My decisions vs signals");
  for (const entry of entries) {
    const coin = entry.snapshot_observation ? `${entry.snapshot_observation.instrument_id} ${entry.snapshot_observation.timeframe}` : "—";
    const served = links.get(entry.entry_id);
    const rows = served instanceof Error ? [served] : served?.length ? served : [null];
    for (const link of rows) {
      const row = el(document, "tr", undefined, "lr-decision");
      row.dataset.entry = entry.entry_id;
      cell(document, row, utc(entry.recorded_at));
      cell(document, row, coin);
      cell(document, row, entry.declared_action);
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
        const action = el(document, "span", "Link to signal: ");
        action.append(notServed(document, "Link to signal"));
        cell(document, row, action);
        body.append(row);
        continue;
      }
      const signalId = link.signal.artifact_id;
      const outcome = outcomes.get(signalId);
      const signal = outcome ?? signals.get(signalId) ?? null;
      cell(document, row, signal ? `${strategyName(signal)} · ${signal.symbol} ${signal.timeframe} · ${link.signal_side}` : `${link.signal_side} · ${signalId.slice(0, 8)}…`).title = `Signal ${signalId}`;
      cell(document, row, el(document, "span", link.classification, `lr-class lr-class-${link.classification.toLowerCase()}`));
      cell(document, row, outcomeText(document, outcome));
      const linked = el(document, "span", `linked ${utc(link.recorded_at)} UTC · after outcome: `);
      linked.append(notServed(document, "Linked after outcome mark"));
      cell(document, row, linked);
      row.dataset.classification = link.classification;
      body.append(row);
    }
  }
  parent.append(wrap, el(document, "p", "Classification is the backend's fixed rule (C-112), shown as served. Linking a decision to a signal is not served on this screen yet.", "lr-foot"));
}

// ---------- bootstrap ----------
export async function bootstrapLearning({ document, fetcher = globalThis.fetch }) {
  const boardBox = document.getElementById("learning-scoreboard");
  const outcomesBox = document.getElementById("learning-outcomes");
  const decisionsBox = document.getElementById("learning-decisions");
  if (!boardBox || !outcomesBox || !decisionsBox) return;
  for (const box of [boardBox, outcomesBox, decisionsBox]) box.replaceChildren(el(document, "p", "Reading from the local research API…", "lr-muted"));
  const symbolsRead = listSupportedSymbols(fetcher).then((body) => (Array.isArray(body?.instruments) ? body.instruments : [])).catch(() => []);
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
    const unique = (key) => [...new Set(outcomes.items.map((item) => item[key]))];
    const bar = el(document, "div", undefined, "lr-filters");
    bar.append(
      select(document, "Strategy", [["", "all"], ...unique("strategy_id").map((s) => [s, s])], (v) => { outcomeFilters.strategy = v; draw(); }, "learning-outcome-strategy"),
      select(document, "Coin", [["", "all"], ...unique("symbol").map((s) => [s, s])], (v) => { outcomeFilters.symbol = v; draw(); }, "learning-outcome-coin"),
      select(document, "Market", [["", "all"], ...unique("market").map((m) => [m, marketName(m)])], (v) => { outcomeFilters.market = v; draw(); }, "learning-outcome-market"),
      select(document, "Status", [["", "all"], ["settled", "settled"]], (v) => { outcomeFilters.status = v; draw(); }, "learning-outcome-status"),
    );
    outcomesBox.replaceChildren(bar, list);
    draw();
  }).catch((error) => failClosed(document, outcomesBox, error));
  // 3. Decisions vs signals (after the outcomes and the scoreboard, which it reads from).
  await Promise.all([boardRead, outcomesRead]);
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
    renderDecisions(document, decisionsBox, { entries: page.items, links, outcomes: byOutcome, signals, board });
    if (page.next_cursor) decisionsBox.append(el(document, "p", "Showing the 20 most recent decisions.", "lr-foot"));
  } catch (error) {
    failClosed(document, decisionsBox, error);
  }
}
