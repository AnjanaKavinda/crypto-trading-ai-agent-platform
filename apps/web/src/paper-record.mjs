// Paper record tab (#516, owner-answer:paper-record-screen-design). One read,
// GET .../hand-paper-record/desk, and one write, POST .../marks: the owner's own
// note on a signal, sent only by "Save my note". A note is final, never an order
// and never changes the record. Read again once a minute while the tab is open and
// visible, never while a read is still running. What it says: paper-record-state.mjs.
// Each section can be hidden; the choice stays in this browser only.
import { API_ORIGIN } from "./runtime-config.mjs";
import {
  cardsView, checkView, coinName, clock, day, dayClock, daysView, dayYear, dayYearClock, differenceCards, endingText, extraLines, figure,
  groupView, isDecimal, LABEL, leftOutView, longDate, markCells, ms, openEnding, openNote, openTrades, progressView,
  readDesk, RESULT_LATER, rule, RULES, sectionOpen, SECTIONS_KEY,
  shortLines, sideName, signed, statusView, storedSections, summaryView, unreachable,
} from "./paper-record-state.mjs";

export const DESK_PATH = "/api/research/hand-paper-record/desk";
export const MARKS_PATH = "/api/research/hand-paper-record/marks";
const READ_EVERY = 60_000;
const READ_LIMIT = 45_000;
const SAVE_LIMIT = 75_000; // the web server gives up after 60 s
// After an unclear answer the note may still be saved: the API's own check can take 3 minutes.
export const LOOK_AGAIN = Object.freeze([20_000, 60_000, 110_000]);
const NS = "http://www.w3.org/2000/svg";

async function request(fetcher, path, init, limit) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), limit);
  try {
    const response = await fetcher(API_ORIGIN + path, { credentials: "omit", cache: "no-store", signal: controller.signal, ...init });
    const body = await response.json(); // not JSON (a 504 of the web server): thrown
    return { status: response.status, ok: response.ok, body };
  } finally {
    clearTimeout(timer);
  }
}

export async function readRecord(fetcher) {
  const { ok, status, body } = await request(fetcher, DESK_PATH, { method: "GET", headers: { Accept: "application/json" } }, READ_LIMIT);
  if (!ok) throw new Error(`The paper record answered ${status}.`);
  return readDesk(body);
}

// {mark} saved; {code, ...} refused; {unclear: true}: nobody knows yet.
export async function sendNote(fetcher, note) {
  try {
    const { status, body } = await request(fetcher, MARKS_PATH, { method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(note) }, SAVE_LIMIT);
    if (status === 201 && body?.signal_id === note.signal_id && body.mark) return { mark: body.mark };
    if (status !== 201 && typeof body?.code === "string") return { code: body.code, detail: body.detail, reason: body.reason, held: body.mark };
  } catch { /* no answer, or not JSON */ }
  return { unclear: true };
}

// The owner's two answers and their saving: the same in the Paper record tab and on a
// signal's page. `readNewly`: a read that starts now, true when it succeeded;
// `markedNow`: the note in the last answer, or null.
export function paperNotes({ fetcher, render, readNewly, markedNow, lookAgain = LOOK_AGAIN, wait = (time) => new Promise((resolve) => { setTimeout(resolve, time); }) }) {
  const drafts = new Map(); // signal -> { seen, take, busy, message }
  const saved = new Map(); // signal -> the note the server confirmed in this visit
  const draft = (id) => { if (!drafts.has(id)) drafts.set(id, {}); return drafts.get(id); };

  async function save(id) {
    const mine = draft(id);
    if (mine.busy || typeof mine.seen !== "boolean" || typeof mine.take !== "boolean") return;
    mine.busy = true;
    mine.message = { title: "Saving…", text: "This can take some seconds, because the prices are checked first." };
    render();
    const answer = await sendNote(fetcher, { signal_id: id, seen_in_time: mine.seen, would_take: mine.take });
    if (answer.mark || (answer.code === "ALREADY_MARKED" && answer.held)) {
      saved.set(id, answer.mark ?? answer.held);
      mine.message = answer.mark ? null : { title: "This signal already has a note.", text: "It cannot be changed. The saved answers are shown." };
      mine.busy = false;
      render();
      await readNewly();
      return;
    }
    if (answer.unclear) return lookWhether(id, mine);
    mine.message = refusal(answer);
    mine.busy = false;
    render();
    if (answer.code !== "NOT_CHECKED") await readNewly();
  }

  // No clear answer: the note may be saved, now or in a moment. Never "not saved" at once.
  async function lookWhether(id, mine) {
    mine.message = { title: "No clear answer yet.", text: "Your note may be saved already. The app is looking again. This can take up to 3 minutes. Please do not leave this page." };
    render();
    let good = await readNewly();
    for (const time of lookAgain) {
      if (markedNow(id)) break;
      await wait(time);
      good = await readNewly();
    }
    const found = markedNow(id);
    if (found) {
      saved.set(id, found);
      mine.message = null;
    } else {
      mine.message = good ? { title: "Not saved. Please try again.", text: "Your two answers are still here. Press “Save my note” again." }
        : { title: "It is not known whether your note was saved.", text: "The research service does not answer. Your two answers are still here. You can press “Save my note” again: a note is never stored twice." };
    }
    mine.busy = false;
    render();
  }

  function refusal({ code, detail, reason }) {
    if (code === "NOT_CHECKED") {
      return { title: "Not saved yet. Press “Save my note” again in about a minute.",
        text: `Nothing was stored. Just after each full and half hour the newest prices are still coming in. Your two answers are still here.${reason ? ` Reason: ${reason}` : ""}` };
    }
    if (code === "TRADE_ENDED") return { title: "Not saved. This trade has just finished.", text: "Nothing was stored. The trade is counted under “No mark”." };
    if (code === "NOT_SAVED") return { title: "Not saved. Please try again.", text: `${detail ?? ""} Your two answers are still here.`.trim() };
    return { title: /^Not saved/.test(detail ?? "") ? detail : `Not saved. ${detail ?? "The app refused the note."}`, text: "Nothing was stored." };
  }
  return { drafts, saved, draft, save };
}

export function mountPaperRecord({ document, fetcher = globalThis.fetch.bind(globalThis), now = () => Date.now(), lookAgain = LOOK_AGAIN,
  every = READ_EVERY, wait }) {
  const root = document.querySelector("#paper-record");
  const h = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "on") node.addEventListener("click", value);
      else if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false && child !== ""));
    return node;
  };
  const svg = (tag, props = {}, ...children) => {
    const node = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(props)) node.setAttribute(key, String(value));
    node.append(...children);
    return node;
  };

  let desk = null;
  let failed = false;
  let reading = null;
  let readAt = -Infinity;
  let daysOpen = false;
  let lines = {}; // the short line of each hidden section

  // ---------- hide and show ----------
  const stored = () => { try { return storedSections(globalThis.localStorage.getItem(SECTIONS_KEY)); } catch { return {}; } };
  const choices = stored(); // as stored, then as pressed or opened in this visit
  // Only a press is stored, and only for its own section.
  function choose(key, shown) {
    choices[key] = shown;
    try { globalThis.localStorage.setItem(SECTIONS_KEY, JSON.stringify({ ...stored(), [key]: shown })); } catch { /* this visit only */ }
    render();
  }
  // `fixed`: always open, without the button. The body element is always there; what is hidden is not in the page.
  function section(key, { title, note, fixed = false, look = "pr-panel pr-section" }, ...children) {
    const shown = fixed || sectionOpen(key, choices);
    const beside = shown ? note : lines[key];
    const id = `paper-record-${key}`;
    return h("section", { class: look, "data-section": key },
      h("div", { class: "pr-section-top" },
        h("div", { class: "pr-head" }, h("h3", { tabindex: "-1", text: title }), beside && h("span", { class: "pr-note", text: beside })),
        !fixed && h("button", { type: "button", class: "pr-btn pr-toggle", "aria-expanded": String(shown), "aria-controls": id, "aria-label": `${shown ? "Hide" : "Show"}: ${title}`,
          "data-focus": `toggle|${key}`, on: () => choose(key, !shown) }, h("span", { "aria-hidden": "true", text: shown ? "▾" : "▸" }), shown ? "Hide" : "Show")),
      h("div", { id, class: "pr-section-body" }, shown ? children.flat() : []));
  }

  // ---------- reading ----------
  // One read at a time; a second caller gets the one that is running.
  function read() {
    reading ??= (async () => {
      let good = false;
      try {
        desk = await readRecord(fetcher);
        failed = false;
        good = true;
      } catch {
        failed = true;
      }
      readAt = now();
      reading = null;
      render();
      return good;
    })();
    return reading;
  }
  // A read that starts after this moment (after a save).
  async function readNewly() {
    if (reading) await reading;
    return read();
  }
  const rowsOf = () => [...(desk?.today.signals ?? []), ...(desk?.open_trades ?? []), ...(desk?.finished_trades?.trades ?? []), ...(desk?.marks.without_trade ?? [])];
  const markedNow = (id) => {
    const row = rowsOf().find((one) => one.signal_id === id && (one.mark || one.marked_at));
    return row ? row.mark ?? row : null;
  };
  const { drafts, saved, draft, save } = paperNotes({ fetcher, render: () => render(), readNewly, markedNow, lookAgain, wait });

  // ---------- parts ----------
  const message = (view, ...more) => h("div", { class: `pr-panel pr-message pr-${view.tone ?? "plain"}`, "data-kind": view.kind },
    h("strong", { text: view.title }), view.text && h("div", { text: view.text }), ...more);
  const amount = (value) => (value.text === undefined ? value : h("span", { class: `pr-mono pr-${value.tone}`, text: value.text }));
  const mono = (text) => h("span", { class: "pr-mono", text });
  const sub = (text) => text && h("span", { class: "pr-sub", text });
  const sideTag = (side) => h("span", { class: `pr-tag pr-${side === "long" ? "buy" : "sell"}`, text: sideName(side) });
  const empty = (text) => h("p", { class: "pr-empty", text });
  // columns: [title, width]; rows: cells, the first is the row's own heading.
  const table = (width, columns, rows, box = {}) => h("div", { class: "pr-scroll", tabindex: "0", role: "region", "aria-label": "Table, can be scrolled sideways", ...box },
    h("table", { style: `min-width:${width}px` },
      h("thead", {}, h("tr", {}, columns.map(([title, share]) => h("th", { scope: "col", style: `width:${share}%`, text: title })))),
      h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((cell, place) => h(place ? "td" : "th", place ? {} : { scope: "row" }, ...[cell].flat())))))));

  function topPanel(view) {
    const progress = view.figures ? progressView(desk.record) : null;
    return h("section", { class: `pr-panel pr-top pr-${view.tone}`, "data-kind": view.kind, role: "status" },
      h("div", { class: "pr-top-line" }, h("strong", { text: view.title }), h("span", { text: view.text })),
      view.updated && h("div", { class: "pr-text", text: view.updated }),
      view.more && h("div", { class: "pr-text", text: view.more }),
      view.reason && h("div", { class: "pr-note", text: view.reason }),
      view.note && h("div", { class: "pr-note" }, view.note, view.link && " ", view.link && h("a", { href: view.link, target: "_blank", rel: "noreferrer noopener", text: "Your decision on #516" })),
      view.retry && h("div", {}, h("button", { type: "button", class: "pr-btn pr-on", "data-focus": "retry", on: () => { void read(); }, text: "Try again" })),
      progress && h("div", {},
        h("div", { class: "pr-bar", role: "img", "aria-label": progress.text }, h("div", { class: "pr-bar-done", style: `width:${(progress.share * 100).toFixed(2)}%` }), h("div", { class: "pr-bar-mark", style: `left:${(progress.reportShare * 100).toFixed(2)}%` })),
        h("div", { class: "pr-bar-text" },
          h("span", {}, progress.text, h("br"), h("span", { class: "pr-quiet", text: `started ${progress.started}` })),
          h("span", {}, progress.report, h("br"), h("span", { class: "pr-quiet", text: "report, for information" })),
          h("span", {}, progress.judgement, h("br"), h("span", { class: "pr-quiet", text: "the one judgement" })))));
  }

  function question(card, { name, title, hint, yes, no }) {
    const mine = drafts.get(card.id) ?? {};
    const value = card.mark ? card.mark[name === "seen" ? "seen_in_time" : "would_take"] : mine[name];
    const locked = card.kind !== "ask" || Boolean(mine.busy);
    const button = (answer, text) => h("button", { type: "button", class: value === answer ? "pr-btn pr-on" : "pr-btn", "aria-pressed": String(value === answer), disabled: locked,
      "data-focus": `${card.id}|${name}|${answer}`, on: () => { const now_ = draft(card.id); if (now_.busy) return; now_[name] = answer; now_.message = null; render(); }, text });
    return h("div", { role: "group", "aria-label": title.slice(3), class: "pr-question" }, h("b", { text: title }), h("span", { class: "pr-note", text: hint }), h("div", { class: "pr-buttons" }, button(true, yes), button(false, no)));
  }

  function cardNode(card) {
    const mine = drafts.get(card.id) ?? {};
    const about = card.about ? "about " : "";
    const units = ["", "", " USDT", " USDT"];
    const names = [`Paper entry, ${card.entryTime}`, "Stop price", "Paper size", "Stop loss before costs"];
    const ready = typeof mine.seen === "boolean" && typeof mine.take === "boolean" && !mine.busy;
    const asked = card.kind === "ask" || card.kind === "saved";
    return h("article", { class: "pr-panel pr-card", "data-signal": card.id, "data-kind": card.kind, "aria-label": `${card.coin} ${card.sideName}, ${card.age}` },
      h("div", { class: "pr-card-top" }, h("strong", { text: card.coin }), sideTag(card.side), h("span", { class: "pr-card-rule", text: card.rule }), h("span", { class: "pr-tag", text: card.age })),
      card.why && h("div", { class: "pr-text", text: card.why }),
      card.figures && h("div", { class: "pr-figures" }, card.figures.map((value, place) => h("span", {}, names[place], h("br"), h("b", { class: "pr-mono", text: isDecimal(value) ? `${about}${figure(value)}${units[place]}` : figure(value) })))),
      card.estimate && h("div", { class: "pr-amber", text: card.estimate }),
      card.likely && h("div", { class: "pr-amber", text: card.likely }),
      asked && h("div", { class: "pr-questions" },
        question(card, { name: "seen", title: "1. Did you see it in time?", hint: `In time means before ${card.entryTime}.`, yes: "Yes, I saw it", no: "No, I missed it" }),
        question(card, { name: "take", title: "2. Would you take it?", hint: "If you missed it: would you have taken it?", yes: "Yes", no: "No" })),
      card.kind === "ask" && h("div", { class: "pr-save" },
        h("button", { type: "button", class: ready ? "pr-btn pr-on" : "pr-btn", disabled: !ready, "data-focus": `${card.id}|save`, "data-action": "save-note", on: () => { void save(card.id); }, text: mine.busy ? "Saving…" : "Save my note" }),
        h("span", { class: "pr-note", text: "Once saved, it cannot be changed. The result so far is hidden until then." })),
      mine.message && h("div", { class: "pr-text pr-said", role: "status" }, h("b", { text: mine.message.title }), " ", mine.message.text),
      card.kind === "saved" && h("div", { class: "pr-text", role: "status" }, h("b", { text: card.title }), " ", card.text, " ", card.fixed),
      ["too-late", "late-note"].includes(card.kind) && h("div", { class: "pr-text" }, h("b", { text: card.title }), " ", card.text),
      card.kind === "blocked" && h("div", { class: "pr-amber", text: card.text }),
      card.how && h("div", { class: "pr-text", text: card.how }));
  }

  function marksSection(at) {
    const { cards, waiting } = cardsView(desk, at, saved);
    const check = checkView(desk, waiting, at);
    const differs = differenceCards(desk, saved);
    if (!cards.length && !check && !differs.length) return null;
    // Never hidden while the owner must see it. Opened by itself, it stays open in this visit; the stored choice stays as it is.
    const fixed = waiting > 0 || check?.kind === "not-checked" || differs.length > 0;
    if (fixed) choices.need = true;
    return section("need", { title: `Your mark is needed: ${waiting}`, note: "Your own note about each signal. It is not an order and it never changes the record.", fixed, look: "pr-need" },
      check && message(check),
      cards.length + differs.length > 0 && h("div", { class: "pr-cards" }, cards.map(cardNode), differs.map((one) => h("article", { class: "pr-panel pr-message pr-warn", "data-kind": "differs", "data-signal": one.id }, h("strong", { text: one.title }), h("div", { text: one.text }), h("div", { class: "pr-note", text: one.rule })))));
  }

  // The account at each day close. The scale is for the drawing only; the texts are the API's.
  // One unit is one pixel, so the letters have the same size on every screen.
  function chart({ points, years }, width) {
    const [left, right, top, bottom] = [52, width - 14, 16, 200];
    const [date, dateClock] = years ? [dayYear, dayYearClock] : [day, dayClock];
    const values = points.map((one) => Number(one.value));
    const spread = Math.max(...values) - Math.min(...values) || 1;
    const step = [0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200].find((one) => spread / one <= 4) ?? 500;
    const low = Math.floor(Math.min(...values) / step) * step;
    const high = Math.max(low + step, Math.ceil(Math.max(...values) / step) * step);
    const x = (place) => left + ((right - left) * place) / (points.length - 1);
    const y = (value) => bottom - ((bottom - top) * (value - low)) / (high - low);
    const book = Number(points[0].value);
    const node = svg("svg", { viewBox: `0 0 ${width} 230`, role: "img", "aria-label": `Value of the paper account at each day close, from ${figure(points[0].value)} to ${figure(points.at(-1).value)} USDT in ${points.length - 1} ${points.length === 2 ? "day" : "days"}` });
    for (let value = low; value <= high + step / 1000; value += step) {
      node.append(svg("line", { x1: left, x2: right, y1: y(value), y2: y(value), stroke: value === book ? "#64748b" : "#1e293b" }),
        svg("text", { x: 44, y: y(value) + 4, "text-anchor": "end", "font-size": 12, fill: "#94a3b8" }, value.toLocaleString("en-US")));
    }
    const label = (place, anchor) => svg("text", { x: x(place), y: 222, "text-anchor": anchor, "font-size": 12, fill: "#94a3b8" }, date(points[place].at));
    node.append(label(0, "start"), label(points.length - 1, "end"));
    if (points.length > 4) node.append(label(Math.floor((points.length - 1) / 2), "middle"));
    node.append(svg("polyline", { points: points.map((one, place) => `${x(place).toFixed(1)},${y(Number(one.value)).toFixed(1)}`).join(" "), fill: "none", stroke: "#3b82f6", "stroke-width": 2, "stroke-linejoin": "round" }),
      svg("circle", { cx: x(points.length - 1), cy: y(values.at(-1)), r: 4.5, fill: "#3b82f6", stroke: "#0b1220", "stroke-width": 2 }));
    const wide = (right - left) / (points.length - 1);
    points.forEach((one, place) => {
      const [px, py] = [x(place), y(Number(one.value))];
      const box = Math.max(left, Math.min(right - 144, px - 72));
      const above = py - top > 50 ? py - 46 : py + 12;
      node.append(svg("g", { class: "pr-point" }, svg("rect", { x: px - wide / 2, y: top, width: wide, height: bottom - top, fill: "transparent" }),
        svg("g", { class: "pr-tip", "pointer-events": "none" }, svg("line", { x1: px, x2: px, y1: top, y2: bottom, stroke: "#475569" }), svg("circle", { cx: px, cy: py, r: 4, fill: "#3b82f6" }),
          svg("rect", { x: box, y: above, width: 144, height: 36, rx: 5, fill: "#0f172a", stroke: "#334155" }),
          svg("text", { x: box + 8, y: above + 15, "font-size": 11.5, fill: "#94a3b8" }, dateClock(one.at)),
          svg("text", { x: box + 8, y: above + 30, "font-size": 12.5, "font-weight": 700, fill: "#f8fafc" }, `${figure(one.value)} USDT`))));
    });
    return node;
  }

  // Drawn when it is on the page, as wide as its place; a hidden place is 0 wide.
  function drawChart() {
    const box = root.querySelector(".pr-chart");
    const width = Math.floor(box?.clientWidth ?? 0);
    if (!width || box.drawn === width) return;
    box.drawn = width;
    box.replaceChildren(chart(box.view, width));
  }
  // The line under the day table, only while some days are outside its box.
  function sayMoreDays() {
    const box = root.querySelector(".pr-days");
    if (box?.clientHeight) box.nextElementSibling.hidden = box.scrollHeight <= box.clientHeight;
  }
  const sizes = typeof ResizeObserver === "function" ? new ResizeObserver(() => { drawChart(); sayMoreDays(); }) : null;

  const daysTable = (...children) => {
    const node = h("details", { open: daysOpen, class: "pr-details-days" }, h("summary", { "data-focus": "days", text: "Show the days as a table" }), ...children);
    node.addEventListener("toggle", () => { daysOpen = node.open; });
    return node;
  };

  function groupSection() {
    const view = groupView(desk);
    const title = "The group’s result so far";
    if (!view) return section("group", { title }, empty("No result yet"));
    const { days, points, years } = daysView(desk.record);
    const chartBox = points.length > 1 && h("div", { class: "pr-chart" });
    if (chartBox) chartBox.view = { points, years };
    const fact = (name, value, note) => h("div", { class: "pr-fact" }, h("span", { class: "pr-fact-name", text: name }), h("span", { class: "pr-mono pr-fact-value", text: value }), h("span", { class: "pr-note", text: note }));
    return section("group", { title }, h("div", { class: "pr-group" },
      h("div", { class: "pr-stack" },
        h("div", { class: "pr-fact" }, h("span", { class: "pr-fact-name", text: "Result after costs (1.5 times the normal costs)" }), h("span", { class: `pr-mono pr-big pr-${view.result.tone}`, text: view.result.text }), h("span", { class: "pr-note", text: view.account })),
        h("div", { class: "pr-facts" }, fact("Largest fall so far", view.fall, "From the highest day close"), fact("Trades", view.trades, view.gained), fact("Safety stop", view.stop, view.stopNote))),
      h("div", {}, h("div", { class: "pr-chart-title", text: "Account value at each day close, USDT" }), chartBox || empty("No result yet"),
        days.length > 0 && daysTable(table(420, [["Day closed (Colombo)", 40], ["Value, USDT", 30], ["How the day was recorded", 30]],
          days.map((one) => [(years ? dayYearClock : dayClock)(one.at), mono(figure(one.value)), one.source]),
          { class: "pr-scroll pr-days", "aria-label": "All days, newest first. Can be scrolled.", "data-focus": "days-table" }),
        h("div", { class: "pr-note", text: `${days.length} days, newest first. Scroll inside the table for older days.` })))));
  }

  function rulesSection() {
    const members = desk.record.main_result?.members ?? null;
    const rows = (members ?? Object.keys(RULES).map((key) => ({ key }))).map((one) => {
      const words = rule(one.key);
      const none = members && one.trades_closed + one.trades_open === 0;
      const last = !members ? ["No result yet"] : none ? ["No trade yet"] : [amount(signed(one.result_after_costs_1_5x_usdt))];
      return [[words.name, sub([words.code, words.frame].filter(Boolean).join(" · "))], words.waits, words.ends, members ? String(one.trades_closed) : "–", members ? String(one.trades_open) : "–", last];
    });
    return section("rules", { title: "The three rules", note: "Each rule’s part of the group result. Only the group is judged, never one rule alone. A stop works at any hour. Any other exit that falls at night waits until 08:30." },
      table(980, [["Rule", 14], ["What it waits for", 34], ["When a trade ends", 26], ["Finished", 7], ["Open", 6], ["Result so far, USDT", 13]], rows));
  }

  const missingTrades = (key, title) => section(key, { title }, desk.record.main_result
    ? h("div", { class: "pr-text" }, h("b", { text: "The trades cannot be shown now." }), " ", desk.trades_problem ?? "") : empty("No result yet"));
  const TRADE_COLUMNS = (last, how, result) => [["Coin and rule", 14], ["Side", 6], ["Signal (Colombo)", 12], ["Entry price", 8], [last, 8], ["Stop price", 8], ["Size, USDT", 8], [how, 15], [result, 9], ["Seen in time?", 6], ["Would take?", 6]];
  const noteCells = (row) => {
    const cells = markCells(row, desk);
    const cell = (text) => h("span", { class: cells.quiet ? "pr-quiet" : null, text });
    return [[cell(cells.seen), sub(cells.note)], cell(cells.take)];
  };
  const tradeCells = (row, last, ending, result) => {
    const words = rule(row.member_key);
    return [[coinName(row.coin), sub(`${words.name} · ${words.code}`)], sideTag(row.side), [dayClock(ms(row.signal_at)), sub(`entry ${clock(ms(row.entry_at))}`)], mono(figure(row.entry_price)), last,
      mono(figure(row.stop_price)), [mono(figure(row.size_usdt)), sub(`risk ${figure(row.risk_usdt)}`)], [ending.title, sub(ending.sub)], result, ...noteCells(row)];
  };

  function openSection(at) {
    const trades = openTrades(desk, saved);
    if (!trades) return missingTrades("open", "Open trades");
    const hidden = () => h("span", { class: "pr-amber", text: "Hidden until you mark it" });
    return section("open", { title: `Open trades (${trades.length})`, note: openNote(desk, trades) }, trades.length
      ? table(1180, TRADE_COLUMNS("Last price", "How it ends", "Result so far, USDT"), trades.map((row) => tradeCells(row,
        row.exit ? [mono(figure(row.exit.exit_price)), sub("exit price")] : row.hidden ? hidden() : mono(figure(row.last_price)),
        openEnding(row, at),
        row.exit ? h("span", { class: "pr-quiet", text: RESULT_LATER }) : row.hidden ? hidden() : amount(signed(row.open_result_after_entry_cost_usdt)))))
      : empty(noTrade() ? "No trade yet" : "No open trade"));
  }
  const noTrade = () => { const { group } = desk.record.main_result; return group.trades_closed + group.trades_open === 0; };

  function finishedSection() {
    const finished = desk.finished_trades;
    if (!finished) return missingTrades("finished", "Finished trades");
    return section("finished", { title: `Finished trades (${finished.count})`, note: "Newest first. Results are after fees, slippage and funding." }, finished.trades.length
      ? table(1180, TRADE_COLUMNS("Exit price", "How it ended", "Result, USDT"), finished.trades.map((row) => tradeCells(row, mono(figure(row.exit_price)),
        { title: endingText(row.exit_reason), sub: dayClock(ms(row.exit_at)) }, amount(signed(row.result_after_costs_1_5x_usdt)))))
      : empty(noTrade() ? "No trade yet" : "No finished trade yet"));
  }

  function notesPair(at) {
    const mine = summaryView(desk, at);
    const left = leftOutView(desk);
    return h("div", { class: "pr-pair" },
      section("marks", { title: "What your marks show", note: "Your notes, kept apart from the record." },
        mine.rows ? table(380, [["Your mark", 52], ["Finished trades", 22], ["Result, USDT", 26]], mine.rows.map((row) => [row.name, String(row.count ?? "No value"), row.value ? amount(row.value) : h("span", { class: "pr-quiet", text: "No trade yet" })]))
          : h("div", { class: "pr-text" }, h("b", { text: mine.problem }), mine.text && ` ${mine.text}`),
        mine.note && h("div", { class: "pr-note", text: mine.note })),
      section("left", { title: "Signals the record did not take", note: "No trade, so no mark is needed." },
        left.cards.map((card) => h("article", { class: "pr-left-out", "data-signal": card.id }, h("div", { class: "pr-card-top" }, h("strong", { text: card.coin }), sideTag(card.side), h("span", { class: "pr-card-rule", text: card.rule }), h("span", { class: "pr-tag", text: card.at })), h("div", { class: "pr-text" }, h("b", { text: card.title }), " ", card.text))),
        left.rows.length ? table(380, [["Why the record did not take it", 76], ["Signals", 24]], left.rows.map((row) => [row.text, String(row.count)])) : empty("No result yet"),
        left.notes.map((note) => h("div", { class: "pr-note", "data-signal": note.id, text: note.text }))));
  }

  function extraSection() {
    const rows = extraLines(desk.record);
    const cell = (part) => [part.count, part.value && amount(part.value), part.tail].filter(Boolean);
    return section("extra", { title: "Extra lines, for information only (never judged)" }, rows
      ? table(760, [["Extra line", 46], ["Result so far, USDT", 24], ["What it shows", 30]], rows.map((row) => [row.name, cell(row.result), row.without ? ["Without: ", ...cell(row.without)] : row.shows]))
      : empty("No result yet"));
  }

  function judgedSection() {
    const { review, freeze } = desk.record;
    if (!review || !freeze) return null;
    return section("judged", { title: "How it will be judged", note: "Fixed before the start. Nobody can change it now." }, h("div", { class: "pr-judged" },
      h("div", { text: `Once, after 24 months, on ${longDate(ms(`${review.judgement}T00:00:00Z`))}. The group passes only if it is above zero in total, above zero in at least 4 of the 7 coins, and has a score of at least 1.0. All after 1.5 times the normal costs.` }),
      h("div", { text: "Until then, a good month or a bad month proves nothing. If the safety stop is reached first, the record ends and cannot pass." }),
      h("div", { class: "pr-note" }, "Coins: BTC, ETH, BNB, SOL, XRP, DOGE, ADA. Freeze record: ", h("span", { class: "pr-mono", title: freeze.sha256, text: `${String(freeze.sha256).slice(0, 8)}…${String(freeze.sha256).slice(-6)}` }), ", posted on #516 before the start.")));
  }

  // ---------- the page ----------
  // Each part is replaced only when it says something else, so that a read once a
  // minute never takes away the focus, the scroll place or an open list.
  const places = new Map();
  function place(name, node) {
    let holder = places.get(name);
    if (!holder) {
      holder = h("div", { class: "pr-place", "data-part": name });
      places.set(name, holder);
      root.append(holder);
    }
    const view = node?.querySelector(".pr-chart")?.view; // drawn later, so not in the text
    const html = (node?.outerHTML ?? "") + (view ? JSON.stringify(view) : "");
    if (holder.said === html) return;
    const focus = holder.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    const scrolled = [...holder.querySelectorAll(".pr-scroll")].map((one) => [one.scrollLeft, one.scrollTop]);
    holder.said = html;
    holder.replaceChildren(...(node ? [node] : []));
    holder.hidden = !node;
    [...holder.querySelectorAll(".pr-scroll")].forEach((one, index) => { [one.scrollLeft, one.scrollTop] = scrolled[index] ?? [0, 0]; });
    if (view) {
      drawChart();
      sayMoreDays();
      const box = holder.querySelector(".pr-days");
      if (box) sizes?.observe(box); // opened, or its rows wrap differently
    }
    if (!focus) return;
    const same = [...holder.querySelectorAll("[data-focus]")].find((one) => one.dataset.focus === focus);
    // The button went away because a note is needed: stay at its section.
    (same ?? (focus.startsWith("toggle|") ? holder.querySelector("h3") : null))?.focus({ preventScroll: true });
  }

  function render() {
    const at = now();
    const label = desk?.label ?? LABEL;
    place("title", h("div", {}, h("div", { class: "pr-title" }, h("h2", { text: "Paper record" }), h("span", { class: "pr-label", text: label })),
      h("div", { class: "pr-intro", text: "Three trading rules, seven coins, followed on paper as you could trade them by hand: 08:30 to 22:30, a 1,000 USDT account, about 5 USDT at risk per trade. No order is ever placed." })));
    const top = failed ? unreachable() : desk ? statusView(desk, at) : null;
    place("top", top ? topPanel(top) : h("p", { class: "pr-empty", role: "status", text: "Reading the paper record…" }));
    root.dataset.state = top?.kind ?? "reading";
    const answered = Boolean(top) && !failed;
    lines = answered ? shortLines(desk, at, saved) : {};
    place("marks", answered && desk.record.freeze ? marksSection(at) : null);
    const figures = answered && top.figures;
    place("group", figures ? groupSection() : null);
    place("rules", figures ? rulesSection() : null);
    place("open", figures ? openSection(at) : null);
    place("finished", figures ? finishedSection() : null);
    place("notes", figures ? notesPair(at) : null);
    place("extra", figures ? extraSection() : null);
    place("judged", figures ? judgedSection() : null);
  }

  const shown = () => document.visibilityState === "visible" && document.body.dataset.tab === "paper-record";
  const readIfDue = () => { if (shown() && !reading && now() - readAt >= every) void read(); };
  const timer = setInterval(readIfDue, Math.min(every, 5_000));
  document.addEventListener("visibilitychange", readIfDue);
  document.addEventListener("desk:tab", readIfDue);
  render();
  sizes?.observe(places.get("title")); // the width of the page, and 0 while the tab is hidden
  return { first: read(), read, stop: () => { clearInterval(timer); sizes?.disconnect(); } };
}
