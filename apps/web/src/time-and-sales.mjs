// #614 B2 Time & Sales: a collapsible list of live trades (time, price, size,
// side colour) with a minimum-size filter; large prints are highlighted and
// the list pauses while the pointer is over it. Live view — not evidence:
// read from the public stream's trade tape, never stored or sent.

const ROWS = 120;

// The newest trades (newest first) at or above minSize; "large" marks prints
// at least `largeFactor` × the median size of the recent trades.
export function tapeRows(tape, { minSize = 0, limit = ROWS, largeFactor = 5, sample = 400 } = {}) {
  if (!tape?.count) return [];
  const recent = [];
  for (let i = tape.count - 1; i >= 0 && recent.length < sample; i -= 1) recent.push(tape.quantities[tape.at(i)]);
  const sorted = [...recent].sort((a, b) => a - b);
  const median = sorted[Math.floor(sorted.length / 2)] ?? 0;
  const large = median > 0 ? median * largeFactor : Infinity;
  const rows = [];
  for (let i = tape.count - 1; i >= 0 && rows.length < limit; i -= 1) {
    const index = tape.at(i);
    const size = tape.quantities[index];
    if (size < minSize) continue;
    // #663 K11: Time & Sales shows the exchange trade time (the Bookmap places trades on receive time).
    rows.push({ time: tape.exchangeTimes?.[index] || tape.times[index], price: tape.prices[index], size, side: tape.sides[index] ? "buy" : "sell", large: size >= large });
  }
  return rows;
}

export function createTimeAndSales({ document, getState, label = "Time & Sales", open = false, onToggle = () => {} }) {
  const node = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const root = node("aside", "tape-panel");
  root.setAttribute("aria-label", `${label}. Live view — not evidence.`);
  const head = node("div", "tape-head");
  head.append(node("strong", undefined, label), node("span", "tape-tag", "Live view — not evidence"));
  const filter = node("label", "tape-filter");
  const input = node("input");
  input.type = "number";
  input.min = "0";
  input.step = "any";
  input.value = "0";
  input.dataset.control = "tape-min-size";
  input.setAttribute("aria-label", "Minimum trade size");
  filter.append("Min size ", input);
  const state = node("span", "tape-state", "");
  state.setAttribute("aria-live", "polite");
  const list = node("ol", "tape-list");
  list.setAttribute("aria-label", "Live trades, newest first");
  root.append(head, filter, state, list);
  const control = node("button", "bm-button tape-toggle", "T&S");
  control.type = "button";
  control.dataset.control = "tape-toggle";
  control.title = "Show or hide Time & Sales (live trades)";

  let paused = false;
  let lastDraw = 0;
  const setOpen = (value) => {
    root.hidden = !value;
    control.setAttribute("aria-expanded", String(value));
    control.setAttribute("aria-pressed", String(value));
    control.setAttribute("aria-label", `${value ? "Hide" : "Show"} Time & Sales`);
    onToggle(value);
    if (value) draw(true);
  };
  control.addEventListener("click", () => setOpen(root.hidden));
  list.addEventListener("pointerenter", () => { paused = true; root.dataset.paused = "true"; state.textContent = "Paused while you hover"; });
  list.addEventListener("pointerleave", () => { paused = false; root.dataset.paused = "false"; state.textContent = ""; draw(true); });
  input.addEventListener("input", () => draw(true));

  const fmt = (value) => (value >= 1000 ? value.toFixed(2) : value >= 1 ? value.toFixed(4) : value.toPrecision(4));
  function draw(force = false) {
    if (root.hidden || (paused && !force) || (!force && Date.now() - lastDraw < 250)) return;
    lastDraw = Date.now();
    const tape = getState()?.tape;
    const minSize = Math.max(0, Number(input.value) || 0);
    const rows = tapeRows(tape, { minSize });
    list.replaceChildren(...rows.map((row) => {
      const item = node("li", `tape-row tape-${row.side}${row.large ? " tape-large" : ""}`);
      item.append(
        node("span", "tape-time", new Date(row.time).toISOString().slice(11, 23)),
        node("span", "tape-price", fmt(row.price)),
        node("span", "tape-size", String(Number(row.size.toPrecision(6)))),
      );
      if (row.large) item.title = "Large print";
      return item;
    }));
    if (!rows.length) list.append(node("li", "tape-empty", tape?.count ? "No trades at this size yet." : "Waiting for trades since connect."));
    root.dataset.rows = String(rows.length);
  }
  setOpen(open);
  return { root, control, update: () => draw(), open: () => setOpen(true), toggle: () => setOpen(root.hidden), isOpen: () => !root.hidden };
}
