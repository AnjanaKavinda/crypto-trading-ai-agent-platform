// #631 Research results view (R1–R4): imported study verdicts, forward
// tracking per strategy, and stored research signals — read-only, research
// only. Failures are shown plainly; a field the API does not serve says
// "Unavailable: needs <API>". Your own decisions stay under "My results".
import { readStudyVerdicts } from "./forward-api.mjs";
import { readSignals } from "./signals-api.mjs";
import { signalsView } from "./signals-view.mjs";
import { forwardRecordError, stageText } from "./signal-center-state.mjs";
import {
  C2_PAXG, dateText, filterVerdicts, forwardCard, HURDLES_SHOWN, RESEARCH_LABEL, shortSha, SIGNALS_API, unavailable, VERDICT_NOTES, VERDICTS, VERDICTS_API, verdictRows, verdictSlug,
} from "./research-results-state.mjs";

export async function mountResearchResults({ document, desk, fetcher = globalThis.fetch, root = document.getElementById("research-results") }) {
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const section = (id, title, note) => {
    const box = node("section", undefined, "card research-section");
    box.id = id;
    box.setAttribute("aria-labelledby", `${id}-title`);
    const heading = node("h2", title, "card-title");
    heading.id = `${id}-title`;
    box.append(heading, node("p", note, "card-note"));
    const body = node("div", undefined, "research-body");
    body.setAttribute("aria-live", "polite");
    box.append(body);
    return { box, body };
  };
  const verdicts = section("research-verdicts", "Study verdicts", `Imported study verdicts (${VERDICTS_API}), newest first. FAIL and INCONCLUSIVE are shown as reported.`);
  const forward = section("research-forward", "Forward tracking", `Paper forward tracking per strategy (${"GET /api/research/forward/{strategy_id}"}). SIMULATED research evidence — not an order. About 30 s per strategy to build.`);
  const signals = section("research-signals", "Research signals", `Stored signal-engine records (${SIGNALS_API}). Research signals are labelled "${RESEARCH_LABEL}"; actionable ones are shown apart.`);
  root.replaceChildren(verdicts.box, forward.box, signals.box);

  // ---- R1 study verdicts ----
  const filters = { market: "all", verdict: "all" };
  let rows = null;
  const select = (label, key, options) => {
    const wrap = node("label", `${label} `, "research-filter");
    const input = node("select");
    input.dataset.control = `research-filter-${key}`;
    input.setAttribute("aria-label", `Filter verdicts by ${label.toLowerCase()}`);
    for (const [value, text] of options) {
      const option = node("option", text);
      option.value = value;
      input.append(option);
    }
    input.addEventListener("change", () => { filters[key] = input.value; drawVerdicts(); });
    wrap.append(input);
    return wrap;
  };
  const filterBar = node("div", undefined, "research-filters");
  filterBar.append(
    select("Market", "market", [["all", "All markets"], ["Spot", "Spot"], ["Futures", "Futures"]]),
    select("Verdict", "verdict", [["all", "All verdicts"], ...VERDICTS.map((value) => [value, value])]),
  );
  const copy = (sha, button) => {
    const done = (text) => { button.textContent = text; setTimeout(() => { button.textContent = shortSha(sha); }, 1500); };
    globalThis.navigator?.clipboard?.writeText?.(sha).then(() => done("copied"), () => done("select to copy")) ?? done("select to copy");
  };
  // The full hurdle text, with a line-break opportunity after each "_" (a
  // <wbr>, so copying gives the text exactly as reported).
  const hurdleItem = (text) => {
    const item = node("li");
    const parts = String(text).split("_");
    parts.forEach((part, index) => {
      item.append(index < parts.length - 1 ? `${part}_` : part);
      if (index < parts.length - 1) item.append(document.createElement("wbr"));
    });
    return item;
  };
  // #648 H1: one served hurdle row: ✓ met, ✗ failed, – not evaluated.
  const MARKS = { met: "✓", failed: "✗", "not evaluated": "–" };
  const hurdleRowItem = (row) => {
    const item = hurdleItem(`${row.name} · ${row.test} · ${row.value}`);
    item.className = `hurdle-row hurdle-${row.state.replace(" ", "-")}`;
    item.dataset.state = row.state;
    const mark = node("span", MARKS[row.state], "hurdle-mark");
    mark.setAttribute("aria-hidden", "true");
    item.prepend(mark, " ");
    item.append(" · ", node("span", row.state, "hurdle-state"));
    return item;
  };
  // H1 / H2: the served hurdle rows (first five, the rest behind "Show all"),
  // or the reason codes with "Hurdles not recorded in this report".
  const hurdleCell = (row) => {
    const cell = node("td", undefined, "hurdle-cell");
    const { rows: served, reasons, note } = row.structured;
    if (served) {
      cell.dataset.hurdles = String(served.length);
      const list = node("ul", undefined, "hurdle-list hurdle-rows");
      for (const item of served.slice(0, HURDLES_SHOWN)) list.append(hurdleRowItem(item));
      cell.append(list);
      if (served.length > HURDLES_SHOWN) {
        const more = node("details", undefined, "hurdle-more");
        const summary = node("summary", `Show all ${served.length} hurdles`);
        summary.dataset.control = "hurdles-show-all";
        const rest = node("ul", undefined, "hurdle-list hurdle-rows");
        for (const item of served.slice(HURDLES_SHOWN)) rest.append(hurdleRowItem(item));
        more.append(summary, rest);
        cell.append(more);
      }
      cell.title = served.map((item) => item.text).join("\n");
      return cell;
    }
    cell.dataset.hurdles = "0";
    const list = node("ul", undefined, "hurdle-list");
    for (const reason of reasons) list.append(hurdleItem(reason));
    if (reasons.length) cell.append(list);
    cell.append(node("p", note, "hurdle-note"));
    cell.title = [...reasons, note].join("\n");
    return cell;
  };
  // #642 T2: the per-set symbols (as served) on hover.
  const instrumentCell = (row) => {
    const cell = node("td", `${row.market} · ${row.instruments}`);
    if (row.instrumentsBySet) {
      cell.title = row.instrumentsBySet;
      cell.dataset.sets = row.instrumentsBySet;
    }
    return cell;
  };
  function drawVerdicts() {
    if (!rows) return;
    const shown = filterVerdicts(rows, filters);
    const wrap = node("div", undefined, "research-table-wrap");
    const table = node("table", undefined, "research-table verdict-table");
    table.setAttribute("aria-label", "Study verdicts, newest first");
    const head = node("tr");
    // #635 C5: fixed column widths, so long hurdles wrap inside their cell.
    const columns = node("colgroup");
    for (const name of ["study", "candidate", "market", "timeframe", "verdict", "hurdles", "sha", "recorded"]) columns.append(node("col", undefined, `col-${name}`));
    for (const title of ["Study / protocol", "Candidate", "Market · instrument", "Timeframe", "Verdict", "Hurdles (as served)", "Report sha256 · code commit", "Recorded"]) head.append(node("th", title));
    const thead = node("thead");
    thead.append(head);
    const tbody = node("tbody");
    for (const row of shown) {
      const slug = verdictSlug(row.verdict);
      const tr = node("tr", undefined, `verdict-row verdict-${slug}`);
      tr.dataset.verdict = row.verdict;
      const verdictCell = node("td");
      const chip = node("span", row.verdict, `verdict-chip verdict-${slug}`);
      verdictCell.append(chip);
      // #642 T1: PROVISIONAL PASS carries its meaning next to the badge.
      if (VERDICT_NOTES[row.verdict]) {
        chip.title = VERDICT_NOTES[row.verdict];
        verdictCell.append(node("span", VERDICT_NOTES[row.verdict], "verdict-note"));
      }
      const hurdles = hurdleCell(row);
      const sha = node("td");
      if (row.reportSha) {
        const button = node("button", shortSha(row.reportSha), "sha-copy");
        button.type = "button";
        button.title = row.reportSha;
        button.dataset.sha = row.reportSha;
        button.setAttribute("aria-label", `Copy report sha256 ${row.reportSha}`);
        button.addEventListener("click", () => copy(row.reportSha, button));
        sha.append(button);
      } else sha.append("Unavailable");
      // #648 H3: the report's code commit as served (or why it is missing).
      sha.append(node("span", row.codeCommit, "code-commit"));
      tr.append(node("td", row.study), node("td", row.candidate), instrumentCell(row), node("td", row.timeframe), verdictCell, hurdles, sha, node("td", dateText(row.recorded)));
      tbody.append(tr);
    }
    table.append(columns, thead, tbody);
    wrap.append(table);
    verdicts.body.replaceChildren(filterBar, wrap, node("p", `${shown.length} of ${rows.length} verdicts shown.`, "card-note"));
    if (!shown.length) verdicts.body.append(node("p", "No verdict matches these filters.", "empty-state"));
  }
  const loadVerdicts = async () => {
    verdicts.body.replaceChildren(node("p", "Reading imported verdicts…", "card-note"));
    try {
      const page = await readStudyVerdicts(fetcher);
      rows = verdictRows(page);
      drawVerdicts();
      if (page.protocolVerdicts === null) verdicts.body.append(node("p", unavailable(`protocol_verdicts in ${VERDICTS_API}`), "unavailable-note"));
    } catch (error) {
      verdicts.body.replaceChildren(node("p", `${unavailable(VERDICTS_API)} — ${error.message}`, "unavailable-note"));
    }
  };

  // ---- R2 forward tracking ----
  const field = (label, value, unavailableValue = false) => {
    const box = node("div", undefined, "forward-field");
    box.append(node("span", label, "forward-label"), node("strong", value, unavailableValue ? "forward-value unavailable-note" : "forward-value"));
    return box;
  };
  const drawCard = (card, candidate) => {
    const box = node("article", undefined, "forward-card");
    box.dataset.strategy = candidate.strategy;
    box.append(node("h3", `${card.strategy}${candidate.label ? ` (${candidate.label})` : ""}`), node("p", "SIMULATED research evidence — not an order", "forward-tag"));
    if (card.failed) {
      box.dataset.state = "failed";
      box.append(node("p", card.failed, "forward-failed"));
      return box;
    }
    box.dataset.stage = card.stage;
    const isUnavailable = (value) => String(value).startsWith("Unavailable");
    box.append(
      field("Instruments", card.instruments),
      field("Stage", `${card.stage} — ${stageText(card)}`),
      field("Trades", card.trades, isUnavailable(card.trades)),
      field("Months", card.months, true),
      ...(card.window ? [field("Forward window", card.window)] : []),
      field("Net result after costs", card.net, true),
      field("Expectancy", card.expectancy, isUnavailable(card.expectancy)),
      field("Max drawdown", card.drawdown, isUnavailable(card.drawdown)),
      field("Last evaluated close", card.lastClose, true),
      field("Time to review (estimate)", card.estimate, true),
    );
    return box;
  };
  // #635 C6: a card per strategy shows its own progress while the server
  // builds its forward record ("building… 12 s"), then the record.
  const buildingCard = (candidate) => {
    const box = node("article", undefined, "forward-card forward-building");
    box.dataset.strategy = candidate.strategy;
    box.dataset.state = "building";
    box.setAttribute("aria-busy", "true");
    const started = Date.now();
    const progress = node("p", "building… 0 s", "forward-progress");
    progress.dataset.control = `research-forward-progress-${candidate.strategy}`;
    box.append(node("h3", `${candidate.strategy} v${candidate.version}`), node("p", "SIMULATED research evidence — not an order", "forward-tag"),
      progress, node("p", "The server builds each forward record from the stored candles (about 30 s per strategy).", "card-note"));
    const tick = () => { progress.textContent = `building… ${Math.round((Date.now() - started) / 1000)} s`; };
    const timer = setInterval(tick, 1000);
    return { box, stop: () => clearInterval(timer) };
  };
  let forwardRun = 0;
  const loadForward = async (again = false) => {
    const run = ++forwardRun;
    const cards = node("div", undefined, "forward-cards");
    // C2 on PAXGUSDT is tracked by the signal engine; the forward API does not serve it.
    const c2 = drawCard({ strategy: `${C2_PAXG.strategy} v${C2_PAXG.version}`, failed: `${unavailable(`GET /api/research/forward/${C2_PAXG.strategy}`)} — C2 on ${C2_PAXG.instruments} is tracked by the signal engine; the forward API does not serve it yet.` }, { strategy: C2_PAXG.strategy, label: C2_PAXG.instruments });
    const reload = node("button", "Read again", "ghost-button");
    reload.type = "button";
    reload.dataset.control = "research-forward-reload";
    reload.addEventListener("click", () => { void loadForward(true); });
    reload.disabled = true;
    forward.body.replaceChildren(cards, reload);
    cards.append(c2);
    if (again) void desk.reloadForwardStages();
    await Promise.all(desk.forwardCandidates().map(async (candidate) => {
      const building = buildingCard(candidate);
      cards.append(building.box);
      const entry = await desk.forwardStage(candidate);
      building.stop();
      if (run !== forwardRun) return;
      const invalid = entry.record ? forwardRecordError(entry.record, entry.candidate) : null;
      const card = forwardCard({ candidate: entry.candidate, record: invalid ? null : entry.record, error: entry.error ?? invalid });
      building.box.replaceWith(drawCard(card, entry.candidate));
    }));
    if (run === forwardRun) reload.disabled = false;
  };

  // ---- R3 research signals ----
  const signalTable = (rowsList, actionable) => {
    const table = node("table", undefined, `research-table signal-table${actionable ? " signal-actionable" : ""}`);
    table.setAttribute("aria-label", actionable ? "Actionable simulated signals" : `Research signals — ${RESEARCH_LABEL}`);
    const head = node("tr");
    for (const title of ["Strategy", "Instrument · timeframe", "Market", "Side", "Stage", "Reason", "Candle close", "Label"]) head.append(node("th", title));
    const thead = node("thead");
    thead.append(head);
    const tbody = node("tbody");
    for (const row of rowsList) {
      const tr = node("tr", undefined, actionable ? "signal-row actionable" : "signal-row research");
      tr.dataset.signal = row.id;
      tr.append(node("td", row.strategy), node("td", row.symbol), node("td", row.market), node("td", row.side), node("td", row.stage), node("td", row.reason), node("td", row.close),
        node("td", actionable ? "ACTIONABLE — simulated, not an order" : RESEARCH_LABEL, actionable ? "label-actionable" : "label-research"));
      tbody.append(tr);
    }
    table.append(thead, tbody);
    const wrap = node("div", undefined, "research-table-wrap");
    wrap.append(table);
    return wrap;
  };
  const loadSignals = async () => {
    signals.body.replaceChildren(node("p", "Reading stored signals…", "card-note"));
    try {
      const view = signalsView(await readSignals(fetcher));
      const parts = [];
      parts.push(node("h3", `Actionable (${view.actionable.length})`, "research-subtitle"));
      if (view.actionable.length) parts.push(signalTable(view.actionable, true));
      else if (view.noTrade) parts.push(node("p", view.noTrade.headline, "no-trade-headline"));
      parts.push(node("h3", `Research (${view.research.length}) — ${RESEARCH_LABEL}`, "research-subtitle"));
      parts.push(view.research.length ? signalTable(view.research, false) : node("p", "No stored research signals.", "empty-state"));
      if (view.withheld) parts.push(node("p", `${view.withheld} record${view.withheld === 1 ? "" : "s"} withheld: not in the expected form.`, "unavailable-note"));
      if (view.notice) parts.push(node("p", view.notice, "card-note"));
      signals.body.replaceChildren(...parts);
    } catch (error) {
      signals.body.replaceChildren(node("p", `${unavailable(SIGNALS_API)} — ${error.message}`, "unavailable-note"));
    }
  };

  await Promise.all([loadVerdicts(), loadSignals(), loadForward()]);
  return { reload: () => Promise.all([loadVerdicts(), loadSignals(), loadForward(true)]) };
}

