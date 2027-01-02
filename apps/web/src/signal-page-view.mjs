// The full page of a paper signal, drawn from signalPage() (#516). It shows what it is
// given and works out nothing about a signal: what is hidden is not in the view, so it
// cannot reach the page in a text, a colour, a tooltip or the drawn chart.
import { SIZES, columnWidth, drawPaperSignal, picture, tenth } from "./paper-signal-chart.mjs";
import { NOT_IN_DATA, NO_CHART } from "./signal-pages.mjs";

const TONES = { win: "ps-result-win", loss: "ps-result-loss", warn: "ps-warn", muted: "ps-muted", stop: "ps-loss-total" };
export const NARROW = 700;

// Lit, dark, "?" or dashed squares; `spoken` is what a screen reader says for all of them.
export function pointSquares(el, squares, spoken) {
  const box = el("span", null, "ps-points", { role: "img", "aria-label": spoken });
  for (const one of squares) box.append(el("span", one === "unknown" ? "?" : null, `ps-point is-${one}`));
  return box;
}
// At the right of the coin's line on a card; null: nothing there.
export function cardStrength(el, view) {
  if (!view || view.state === "not-sent") return null;
  if (view.state !== "scored") return view.state === "after-note" ? el("span", `strength: ${view.beside}`, "ps-card-points ps-points-wait") : el("span", view.beside, "ps-card-points ps-stars-none");
  const box = el("span", null, "ps-card-points", { title: view.tip });
  box.append(pointSquares(el, view.squares, view.spoken), el("span", view.text, "ps-muted", { "aria-hidden": "true" }));
  return box;
}

// The picture of chartView() or markChart(): candles, the closed place of a hidden trade, and the signal. `right`: where the candles end;
// `words`: in the closed place, one under the other; `closed`: its width.
export function chartPicture(svg, view, { W, H, right, size, narrow, clear = false, label, words = ["hidden until", "your note"], closed = null }) {
  const [above, pad] = [clear ? size.badge.height + 20 : 16, 16]; // room for the badge over the highest candle
  const candles = view.candles.map((one) => ({ open: Number(one.open), high: Number(one.high), low: Number(one.low), close: Number(one.close) }));
  const top = Math.max(...candles.map((one) => one.high));
  const low = Math.min(...candles.map((one) => one.low));
  const { hi, lo, turns } = picture({ top, low, levels: view.shape.levels, curved: view.curves.flatMap((curve) => curve.parts.flat().map((point) => point.value)) });
  const y = (price) => tenth(above + (hi - price) / (hi - lo || 1) * (H - above - pad));
  const blank = view.hidden ? closed ?? Math.max(84, (right - 10) * 0.16) : 0;
  const step = Math.min(24, (right - 10 - blank) / (candles.length + (view.hidden ? 0.5 : 2)));
  const x = (index) => tenth(right - blank - (candles.length + (view.hidden ? 0.5 : 2) - index) * step + step / 2);
  const root = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "ps-minichart ps-page-chart", role: "img", "aria-label": `${label}: candles around the signal${view.hidden ? `, ${view.spoken ?? "up to the signal’s candle. Newer ones are hidden until your note."}` : ""}` });
  const zones = svg("g", { class: "paper-zones" });
  root.append(zones);
  candles.forEach((one, index) => {
    const up = one.close >= one.open;
    root.append(svg("line", { x1: x(index), x2: x(index), y1: y(one.high), y2: y(one.low), class: up ? "ps-mc-up" : "ps-mc-down" }),
      svg("rect", { x: tenth(x(index) - step * 0.35), width: tenth(step * 0.7), y: Math.min(y(one.open), y(one.close)), height: tenth(Math.max(1, Math.abs(y(one.open) - y(one.close)))), class: `${up ? "ps-mc-up-body" : "ps-mc-down-body"}` }));
  });
  if (view.hidden) {
    root.append(svg("rect", { x: tenth(right - blank + 4), y: pad - 6, width: tenth(blank - 8), height: H - 2 * pad + 12, class: "ps-mc-hidden" }));
    words.forEach((text, at) => { const node = svg("text", { x: right - blank / 2, y: H / 2 + (at - words.length / 2 + 1) * 14, "text-anchor": "middle", class: "ps-mc-hidden-label" }); node.textContent = text; root.append(node); });
  }
  drawPaperSignal({ zones, over: root }, view.shape, { svgNode: svg, xOf: x, yOf: y, left: 10, right, labels: { x: right + 6, right: clear ? W - 2 : W }, size, top: 4, bottom: H - 4, hi, lo, turns, spacing: step, last: candles.length - 1,
    candles: candles.map(({ high, low: least }, at) => ({ at, high, low: least })), curves: view.curves, own: view.own, from: view.from, to: view.to, limit: view.limit, cut: view.cut, short: true, narrow });
  return { root, turns };
}

// `narrow`: true while the panel is a phone's width.
export function pageView({ el, svg, narrow: isNarrow = () => false }) {
  const value = (tag, { text, title }, className) => el(tag, text, className, title && title !== text ? { title } : {});
  const words = ({ text, tone, strong }) => { const p = el("p", null, TONES[tone] ?? null); if (strong) p.append(el("b", `${strong} `)); p.append(text); return p; };
  const box = (view, name, ...more) => {
    const node = el("section", null, "ps-box ps-page-box", { "data-part": name, "aria-label": view.title });
    const head = el("div", null, "ps-head");
    head.append(el("h4", view.title));
    if (view.beside) head.append(el("span", view.beside, "ps-muted"));
    node.append(head, ...more);
    return node;
  };
  function strengthBox(view) {
    const node = el("section", null, "ps-box ps-page-box", { "data-part": "strength", "aria-label": view.title });
    const head = el("div", null, "ps-head");
    head.append(el("h4", view.title));
    if (view.squares) head.append(pointSquares(el, view.squares, view.spoken), el("b", view.text, null, { "aria-hidden": "true" }));
    head.append(el("span", null, "ps-grow"), el("span", view.beside, view.state === "after-note" ? "ps-points-wait" : "ps-muted"));
    node.append(head, el("p", view.note, "ps-muted"));
    for (const { key, name, squares, spoken, text } of view.rows) {
      const line = el("div", null, "ps-point-line", { "data-point": key });
      line.append(el("span", name), squares.length ? pointSquares(el, squares, spoken) : el("span"), el("span", text, "ps-muted"));
      node.append(line);
    }
    return node;
  }
  const rows = (list) => {
    const dl = el("dl", null, "ps-sizing-rows");
    for (const { name, value: said, tone, edge } of list) {
      const pair = [el("dt", name), value("dd", said, TONES[tone])];
      if (edge) { const box = el("div", null, "ps-loss-row"); box.append(...pair); dl.append(box); } else dl.append(...pair);
    }
    return dl;
  };
  function table({ columns, rows: list, missing }, label) {
    const scroll = el("div", null, "ps-table-scroll", { tabindex: "0", role: "region", "aria-label": `${label}: table, can be scrolled sideways` });
    const node = el("table", null, "ps-table ps-levels-table");
    const head = el("tr");
    for (const name of columns) head.append(el("th", name, null, { scope: "col" }));
    const thead = el("thead");
    thead.append(head);
    const body = el("tbody");
    for (const { cells, className } of list) { const tr = el("tr", null, className ? `ps-level-${className}` : null); cells.forEach((one, at) => tr.append(value("td", one, (columns[1] === "Price" ? at === 1 : at > 1) ? "ps-num" : null))); body.append(tr); }
    for (const [name, reason] of missing) { const tr = el("tr", null, "ps-level-missing"); tr.append(el("td", name), el("td", reason, "ps-muted", { colspan: String(columns.length - 1) })); body.append(tr); }
    node.append(thead, body);
    scroll.append(node);
    return scroll;
  }
  const tableBox = (view, name) => box(view, name, ...view.words.map(words), ...(view.columns ? [table(view, view.title), el("p", view.foot, "ps-muted")] : []));

  // actions: { show, retry, answer(name, value), save, toRecord, toDecision, toMark, change(name, value) }.
  function middle(view, chart, tag, label, actions) {
    const head = el("div", null, "ps-head");
    head.append(tag, el("h3", view.heading, "ps-title"), label);
    head.append(actions.showButton);
    const holder = el("div", null, "ps-minichart-holder", { "data-part": "chart" });
    if (view.locked) {
      const place = el("div", null, "ps-chart-place ps-warn", { "data-state": "after-note" });
      place.append(el("b", view.locked.title), el("span", view.locked.text));
      holder.append(place);
    } else holder.draw = () => draw(holder, chart, actions.retry);
    const plain = el("div", null, "ps-words");
    plain.append(el("h4", "What is happening (plain words)"), el("p", view.happening), el("h4", "The plan"));
    if (view.plan.intro) plain.append(el("p", view.plan.intro, "ps-warn"));
    const plan = el("div", null, "ps-plan");
    for (const one of view.plan.cells) { const cell = el("div", null, `ps-plan-cell ${one.className ?? ""}`.trim()); cell.append(el("span", one.name, "ps-muted"), value("b", one.value), el("span", one.note, "ps-muted")); plan.append(cell); }
    plain.append(plan, ...view.plan.lines.map(words));
    const amber = view.amber ? el("p", view.amber, "ps-page-amber", { "data-control": "page-amber" }) : null;
    const go = view.first && actions.toMark ? el("button", view.first.text, "ps-to-mark", { type: "button", "data-control": "to-mark", "data-focus": "to-mark" }) : null;
    go?.addEventListener("click", () => actions.toMark(view.first.key));
    return [...(amber ? [amber] : []), ...(go ? [go] : []), head, el("p", view.line, "ps-muted ps-paper-line"),
      ...view.notes.map((one) => el("p", one, "ps-warn")), holder, plain, tableBox(view.levels, "levels"), tableBox(view.volume, "volume")];
  }

  const checkRows = (checks) => checks.map(({ name, state, text }) => {
    const line = el("div", null, "ps-check", { "data-check": name });
    line.append(el("span", name), el("span", state, `ps-check-${{ "✓": "yes", "–": "no" }[state] ?? "unknown"}`, { role: "img", "aria-label": { "✓": "holds", "–": "does not hold" }[state] ?? "not known" }), el("span", text, "ps-muted"));
    return line;
  });
  function sizeForm(size, settings, change) {
    if (!size.inputs) return [];
    const fields = el("div", null, "ps-sizing-form");
    for (const [name, text] of [["account", "Account (USDT)"], ["risk", "Risk per trade (%)"]]) {
      const label = el("label", text);
      const off = name === "risk" && size.inputs === "account";
      const field = el("input", null, null, { inputmode: "decimal", autocomplete: "off", "data-sizing": name, value: off ? "not used: no stop" : settings[name] });
      field.disabled = off;
      field.addEventListener("change", () => { if (!change(name, field.value.trim())) field.setAttribute("aria-invalid", "true"); });
      label.append(field);
      fields.append(label);
    }
    return [fields];
  }

  function side(view, draft, settings, actions) {
    const { trade, answer, checks, size, times, others } = view;
    const note = box(answer, "answer");
    if (answer.kind === "ask") {
      const ready = typeof draft.seen === "boolean" && typeof draft.take === "boolean" && !draft.busy;
      for (const [name, title] of [["seen", "Did you see it in time?"], ["take", "Would you take it?"]]) {
        const group = el("div", null, "ps-question", { role: "group", "aria-label": title });
        const buttons = el("div", null, "ps-choices");
        for (const [said, text] of [[true, "Yes"], [false, "No"]]) {
          const button = el("button", text, draft[name] === said ? "ps-choice is-on" : "ps-choice", { type: "button", "aria-pressed": String(draft[name] === said), "data-focus": `answer|${name}|${said}` });
          button.disabled = Boolean(draft.busy);
          button.addEventListener("click", () => actions.answer(name, said));
          buttons.append(button);
        }
        group.append(el("p", title), buttons);
        note.append(group);
      }
      const save = el("button", draft.busy ? "Saving…" : "Save my note", "ps-choice ps-choice-follow", { type: "button", "data-action": "page-save-note", "data-focus": "answer|save" });
      save.disabled = !ready;
      save.addEventListener("click", actions.save);
      note.append(save);
    }
    if (draft?.message) { const said = el("p", null, "ps-warn", { role: "status", "data-control": "page-note-message" }); said.append(el("b", `${draft.message.title} `), draft.message.text); if (draft.message.link) { const go = el("button", draft.message.link.text, "ps-to-mark", { type: "button", "data-control": "to-mark" }); go.addEventListener("click", () => actions.toMark(draft.message.link.key)); said.append(go); } note.append(said); }
    note.append(...answer.lines.map(words));
    const go = (text, control, act) => { const button = el("button", text, null, { type: "button", "data-control": control }); button.addEventListener("click", act); return button; };
    if (answer.kind === "gold") note.append(go("Open “Record my decision” ›", "open-decision", actions.toDecision));
    if (view.toRecord) note.append(go("Open in the Paper record", "open-paper-record", actions.toRecord));

    const list = checkRows(checks.rows);
    const form = sizeForm(size, settings, actions.change);
    return [...(view.strength ? [strengthBox(view.strength)] : []), box(trade, "trade", rows(trade.rows), ...trade.lines.map(words)), note, box(checks, "checks", el("p", checks.note, "ps-muted"), ...list),
      box(size, "size", ...(size.first ? [el("p", size.first)] : []), ...form, ...(size.rows.length ? [rows(size.rows)] : []), ...size.lines.map(words)), box(times, "times", rows(times.rows)),
      box({ title: "The same coin in other lists" }, "others", ...others.said.map((one) => el("p", one)), el("p", others.note, "ps-muted"))];
  }

  // chart: { state: "loading" | "ready" | "off", label, view(room) -> chartView, notes }.
  function draw(holder, chart, retry) {
    const W = Math.max(240, Math.round(holder.clientWidth || 600));
    const narrow = isNarrow();
    const H = narrow ? 230 : 300;
    const size = narrow ? SIZES.phone : SIZES.normal;
    let right = W - (narrow ? 112 : 140);
    const { state } = chart;
    const read = () => (state === "ready" ? chart.view(Math.max(12, Math.floor((right - 10) / (narrow ? 8 : 9)) - (narrow ? 6 : 3))) : null);
    let view = read();
    // The names' column belongs to the signal's box; the candles end left of it. A page without a note keeps its own places.
    const clear = Boolean(view?.shape.badge);
    if (clear) { right = W - columnWidth({ levels: view.shape.levels, curves: view.curves, size }) - 8; view = read(); }
    if (!view) {
      const place = el("div", null, "ps-chart-place", { "data-state": state === "loading" ? "loading" : "chart-off" });
      place.append(el("span", { loading: "Reading the candles…", ready: NOT_IN_DATA }[state] ?? NO_CHART));
      if (state !== "loading") { const again = el("button", "Try again", null, { type: "button", "data-focus": "chart-again" }); again.addEventListener("click", retry); place.append(again); }
      holder.replaceChildren(place);
      return;
    }
    const { root, turns } = chartPicture(svg, view, { W, H, right, size, narrow, clear, label: chart.label, words: view.words });
    const outside = view.turn && !turns ? [view.turn] : [];
    holder.replaceChildren(root, ...[...chart.notes, ...(view.note ? [view.note] : []), ...outside].map((one) => el("p", one, "ps-muted ps-mc-note")));
  }
  return { middle, side, draw, box, rows, table, tableBox, words, checkRows, sizeForm, TONES };
}
