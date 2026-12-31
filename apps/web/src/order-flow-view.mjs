// The order-flow list, cards and page of the Practice signals panel, drawn from
// order-flow-paper.mjs (#516). It shows what it is given and works out nothing.
const EDGE = { with: "with", unknown: "unknown", late: "late", price: "price" };
const PILL = { yes: "is-yes", no: "is-no", unknown: "is-warn", warn: "is-warn" };

export function flowView({ el, pages }) {
  const { TONES, box: pageBox, rows, table, tableBox, words, checkRows, sizeForm, draw } = pages;
  const titled = (title, text) => (title && title !== text ? { title } : {});
  const p = ({ text, tone, strong, title }, tag = "p") => { const node = el(tag, null, tone === "strong" ? null : TONES[tone] ?? null, titled(title, text)); if (strong) node.append(el("b", `${strong} `)); node.append(tone === "strong" ? el("b", text) : text); return node; };
  const span = (one) => p(one, "span");
  const money = ({ text, title }, className) => el("b", text, className, titled(title, text));
  const tag = (view) => el("span", view.tag, `ps-flow-tag is-${view.look}`);
  const pill = (text, look) => el("span", text, `ps-flow-pill ${PILL[look] ?? ""}`.trim());

  // One amber box in the feed box. `Needs you.` is the only amber part of its grey line.
  function warning(name, { title, text, look, needsYou }) {
    const node = el("div", null, "ps-flow-box is-warn", { "data-control": name });
    const words = el("p", null, "ps-warn");
    words.append(el("b", `${title} `), text);
    node.append(words);
    if (look) { const grey = el("p", null, "ps-muted"); grey.append(...(needsYou ? [el("b", "Needs you.", "ps-warn"), " "] : []), look); node.append(grey); }
    return node;
  }
  function repairs({ repairs: list, more }, showAll) {
    const nodes = list.map((one) => warning("flow-repair", one));
    if (more) {
      const button = el("button", `Show ${more} more`, "ps-show-left", { type: "button", "data-control": "flow-more-repairs", "data-focus": "flow-more-repairs" });
      button.addEventListener("click", showAll);
      nodes.push(button);
    }
    return nodes;
  }

  // actions: { hours, change(hours), showRepairs }
  function box(view, marks, actions) {
    const node = el("section", null, `ps-flow-box is-${view.state}`, { "aria-label": "Order flow: the live feed", "data-state": view.state });
    const head = el("div", null, "ps-head");
    if (view.feed) head.append(el("b", "Order flow"), el("span", "●", `ps-flow-dot is-${view.state}`, { "aria-hidden": "true" }), el("span", view.title));
    else head.append(el("b", view.title));
    node.append(head);
    if (view.live) node.append(el("p", view.live, "ps-muted"));
    for (const one of view.lines) { if (one.rules) { node.append(...one.rules.map((rule) => warning("flow-no-rules", rule))); continue; } if (one.repairs) { node.append(...repairs(one, actions.showRepairs)); continue; } const { title, text, tone } = one; const line = el("p", null, tone === "warn" ? "ps-warn" : "ps-muted"); if (title) line.append(el("b", `${title} `)); line.append(text); node.append(line); }
    if (view.notice) node.append(el("p", view.notice, "ps-muted"));
    if (view.switch) {
      const group = el("div", null, "segmented ps-show", { role: "group", "aria-label": "Order flow: hours" });
      for (const [value, text] of [["mine", "Your hours"], ["all", "All 24 hours"]]) {
        const button = el("button", text, null, { type: "button", "data-focus": `flow-hours|${value}`, "aria-pressed": String(actions.hours === value) });
        button.addEventListener("click", () => actions.change(value));
        group.append(button);
      }
      node.append(group, el("p", view.hoursText, "ps-muted"));
    }
    for (const text of marks) node.append(el("p", text, "ps-warn", { "data-control": "flow-mark-needed" }));
    return node;
  }

  function group(name, view, count, toggle) {
    const node = el("div", null, "ps-flow-group", { "data-group-name": name });
    node.append(el("h4", `${view.title} (${count})`));
    if (toggle && count) {
      const button = el("button", toggle.open ? "Hide" : "Show", "ps-show-left", { type: "button", "data-focus": "flow-price-only", "aria-expanded": String(toggle.open) });
      button.addEventListener("click", toggle.press);
      node.append(button);
    }
    node.append(el("p", view.note, "ps-muted"));
    return node;
  }

  function seen(view, press, where) {
    if (view.at) return [el("b", view.at, "ps-flow-seen-at")];
    const said = view.problem ? [el("span", `Not saved. ${view.problem}`, "ps-warn", { role: "status" })] : [];
    if (!view.ask) return said;
    const button = el("button", view.busy ? "Saving…" : "Seen", null, { type: "button", "data-action": "flow-seen", "data-focus": `flow-seen|${where}` });
    button.disabled = view.busy;
    button.addEventListener("click", press);
    return [button, ...said];
  }

  // The two stops as lines: one signal is always one card.
  function lines(list) {
    const node = el("span", null, "ps-flow-lines");
    for (const name of ["", "stop", "target", "result, USDT", "costs"]) node.append(el("span", name, "ps-muted"));
    for (const one of list) {
      node.append(el("b", one.name));
      if (one.refused) node.append(el("span", one.refused, "ps-flow-refused ps-muted"));
      else {
        const result = el("span", null, "ps-flow-result");
        result.append(el("b", one.result, TONES[one.tone] ?? null, titled(one.full)), el("span", one.sub, "ps-muted"));
        node.append(money(one.stop, "ps-stop"), money(one.target, "ps-target"), result);
      }
      node.append(el("b", one.costs, "ps-flow-costs"));
    }
    return node;
  }

  // actions: { chosen, open, chart: the "Show on chart" button, seen }
  function card(item, view, actions) {
    const wrap = el("div", null, `ps-flow is-${EDGE[view.look]}`, { "data-flow-group": item.group });
    const button = el("button", null, `ps-card${actions.chosen ? " is-selected" : ""}${item.active ? "" : " is-closed"}`, { type: "button", "data-signal-id": item.key, "aria-pressed": String(actions.chosen) });
    const head = el("span", null, "ps-card-head");
    head.append(el("b", view.coin), el("span", view.side, `ps-side ps-side-${view.side.toLowerCase()}`), ...(view.outside ? [pill("outside your hours")] : []), el("span", null, "ps-grow"), el("span", view.age, "ps-muted"));
    const tags = el("span", null, "ps-card-setup");
    tags.append(tag(view), pill("Research paper, unvalidated", "dashed"));
    const pills = el("span", null, "ps-card-setup");
    pills.append(...view.pills.map(([text, look]) => pill(text, look)));
    button.append(head, tags, el("b", view.name), el("span", view.why), pills);
    if (view.notTaken) button.append(el("span", view.notTaken, "ps-warn"));
    else {
      const plan = el("span", null, "ps-card-head");
      const left = el("span", "entry ", "ps-muted");
      left.append(money(view.entry, "ps-flow-value"));
      const right = el("span", `${view.time[0]} `, "ps-muted");
      right.append(el("b", view.time[1], "ps-flow-value"));
      plan.append(left, el("span", null, "ps-grow"), right);
      button.append(plan, lines(view.lines), ...view.status.map(span));
    }
    if (view.late) button.append(el("span", view.late, "ps-warn"));
    if (view.marks.length) { const marks = el("span", null, "ps-card-setup"); marks.append(...view.marks.map((text) => pill(text, "warn"))); button.append(marks); }
    button.append(el("span", view.foot, "ps-muted ps-card-line"), el("span", `Other lists: ${view.others}`, `ps-card-group${view.others === "—" ? " ps-muted" : ""}`, { "data-control": "other-lists" }));
    button.addEventListener("click", actions.open);
    wrap.append(button, ...(actions.chart ? [actions.chart] : []));
    if (view.seen) {
      const row = el("div", null, "ps-flow-seen");
      row.append(...seen(view.seen, actions.seen, item.key), ...(view.seen.ask ? [el("span", "Saves your time. It changes nothing in the record.", "ps-muted")] : []));
      wrap.append(row);
    }
    return wrap;
  }

  // Tables of numbers: the month, and the rehearsal. A cell is a text or { text, title }.
  function numbers(name, title, { line, tables, last, payments }, note) {
    const node = el("section", null, "ps-flow-box is-plain", { "aria-label": title, "data-control": name });
    node.append(el("h4", title));
    if (last) { const words = el("p", null, null, { "data-control": "flow-last-table" }); words.append(el("b", "The last table of this record."), " It does not change any more."); node.append(words); }
    if (line) node.append(el("p", line, "ps-muted"));
    for (const one of tables) node.append(table({ columns: one.columns, rows: one.rows.map((cells) => ({ cells: cells.map((one) => (typeof one === "string" ? { text: one } : one)) })), missing: [] }, one.title));
    if (!tables.length) node.append(el("p", "No row yet.", "ps-muted"));
    if (payments) node.append(el("p", payments, "ps-muted"));
    if (note) node.append(el("p", note, "ps-muted"));
    return node;
  }

  // ---------- the page ----------
  function stopBox(view) {
    const node = el("section", null, "ps-plan-cell ps-flow-stop", { "aria-label": view.title });
    const head = el("div", null, "ps-head");
    head.append(el("b", view.title), el("span", null, "ps-grow"), el("span", view.state, "ps-muted"));
    node.append(head, rows(view.rows));
    if (view.bar) {
      // From the stop to the target: where the price is, never as a number.
      const bar = el("div", null, "ps-flow-bar", { role: "img", "aria-label": `Between the stop and the target: ${Math.round(view.bar.place * 100)} of 100 on the way to the target` });
      bar.style.setProperty("--entry", `${view.bar.entry * 100}%`);
      bar.style.setProperty("--place", `${view.bar.place * 100}%`);
      bar.append(el("i", null, "is-entry"), el("i", null, "is-place"));
      const names = el("div", null, "ps-flow-bar-names ps-muted");
      names.style.setProperty("--entry", `${view.bar.entry * 100}%`);
      names.append(el("span", "stop"), el("span", "entry"), el("span", "target"));
      node.append(bar, names);
    }
    if (view.result) { const said = el("p", view.result.text, "ps-flow-said"); if (view.result.value) said.append(el("b", view.result.value, TONES[view.result.tone] ?? null, titled(view.result.title))); node.append(said); }
    if (view.note) node.append(el("p", view.note, "ps-muted"));
    return node;
  }
  const block = (className, attrs, ...children) => { const node = el("div", null, className, attrs); node.append(...children); return node; };

  // actions: { page() -> flowPage(), live(name, make), chart, retry, showButton, settings(), change, seen, faster }
  function middle({ page, live, chart, retry, showButton, faster }) {
    const first = page();
    const head = el("div", null, "ps-head");
    head.append(tag(first), el("h3", first.heading, "ps-title"), ...(showButton ? [showButton] : []));
    const holder = el("div", null, "ps-minichart-holder", { "data-part": "chart" });
    holder.draw = () => draw(holder, chart, retry);
    return [...(first.amber ? [el("p", first.amber, "ps-page-amber", { "data-control": "page-amber" })] : []), head, el("p", first.label, "ps-muted ps-paper-label", { "data-control": "flow-page-label" }),
      live("line", () => { const view = page(); return block("ps-flow-stack", {}, el("p", view.line, "ps-paper-line"), ...view.notes.map((text) => el("p", text, "ps-warn"))); }), holder,
      live("words", () => {
        const view = page();
        const plan = el("div", null, "ps-plan ps-flow-pair");
        for (const { name, value, note } of view.plan) plan.append(block("ps-plan-cell", {}, el("span", name, "ps-muted"), money(value), el("span", note, "ps-muted")));
        const marks = view.marks.length ? [block("ps-card-setup", {}, ...view.marks.map((text) => pill(text, "warn")))] : [];
        return block("ps-words", { "data-part": "trade" }, el("h4", "What is happening (plain words)"), el("p", view.happening), el("h4", "The order flow"),
          ...(view.parts.length ? view.parts.map(words) : [el("p", "The parts of the order flow: not sent yet.", "ps-muted")]), plan, ...(view.stops.length ? [block("ps-plan ps-flow-pair", {}, ...view.stops.map(stopBox))] : []),
          ...marks, ...view.said.map((one) => p(one)), el("p", view.costs, "ps-muted"));
      }),
      live("faster", () => {
        const view = page();
        const node = el("details", null, "ps-flow-faster");
        if (faster.open()) node.open = true;
        node.addEventListener("toggle", () => faster.set(node.open));
        node.append(el("summary", "Results with a faster entry: 2, 30 and 60 seconds", null, { "data-focus": "flow-faster" }), table(view.faster, "Results with a faster entry"), el("p", view.byHand, "ps-muted"));
        return node;
      }),
      live("levels", () => tableBox(page().levels, "levels")), live("volume", () => tableBox(page().volume, "volume"))];
  }
  function side({ page, live, settings, change, seen: press }) {
    return [live("answer", () => { const view = page(); return pageBox(view.answer, "answer", ...(view.seen ? [block("ps-flow-seen", {}, ...seen(view.seen, press, "page"))] : []), ...view.answer.lines.map(words)); }),
      live("checks", () => { const { checks } = page(); return pageBox(checks, "checks", el("p", checks.note, "ps-muted"), ...checkRows(checks.rows)); }),
      live("size", () => { const { size } = page(); return pageBox(size, "size", ...sizeForm(size, settings(), change), ...(size.rows.length ? [rows(size.rows)] : []), ...size.lines.map(words)); }),
      live("times", () => { const { times } = page(); return pageBox(times, "times", rows(times.rows), ...times.lines.map(words)); }),
      live("others", () => { const { others } = page(); return pageBox({ title: "The same coin in other lists" }, "others", ...others.said.map((text) => el("p", text)), el("p", others.note, "ps-muted")); })];
  }
  return { box, group, card, numbers, middle, side };
}
