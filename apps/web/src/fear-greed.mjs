// #516 Fear & Greed on the desk (owner-answer:fear-greed-desk-design): a header
// chip and a "Market mood" card on Today, from GET /api/research/events/fear-greed
// only (#794, #795). The browser never calls the index vendor. Display only:
// nothing here changes a signal, its stars or a decision. Fails closed: a stale,
// failed, disabled or malformed answer shows no number, only the reason.
import { readEvents } from "./events-api.mjs";

export const FEAR_GREED_REFRESH_MS = 10 * 60 * 1000;
export const STUDY_DAYS = 180;
export const STUDY = "practice-signal-feargreed-v1";
const NOT_PROVEN = `this is not proven — ${STUDY} is testing it.`;

// Bands (owner design): ≤25 extreme fear, 26–45 fear, 46–54 neutral, 55–74 greed, ≥75 extreme greed.
export const BANDS = Object.freeze([
  { id: "extreme-fear", max: 25, colour: "#ef4444", meaning: "most traders are scared." },
  { id: "fear", max: 45, colour: "#f97316", meaning: "many traders are cautious." },
  { id: "neutral", max: 54, colour: "#eab308", meaning: "traders are neither scared nor greedy." },
  { id: "greed", max: 74, colour: "#84cc16", meaning: "many traders are confident." },
  { id: "extreme-greed", max: 100, colour: "#22c55e", meaning: "most traders are greedy." },
]);
export const bandOf = (value) => BANDS.find((band) => value <= band.max) ?? BANDS.at(-1);

const LABEL = /^[A-Za-z][A-Za-z ]{0,39}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
// A reading that passes the checks, or null.
function reading(item) {
  if (!item || typeof item !== "object") return null;
  const { value, label, day, stamped_at: stamped } = item;
  if (!Number.isInteger(value) || value < 0 || value > 100 || typeof label !== "string" || !LABEL.test(label) || typeof day !== "string" || !DAY.test(day)) return null;
  const at = typeof stamped === "string" ? Date.parse(stamped) : NaN;
  return { value, label, day, at: Number.isFinite(at) ? at : null };
}

// "21 Dec 05:30 Colombo (00:00 UTC)".
export function whenText(ms) {
  if (!Number.isFinite(ms)) return "time not given";
  const date = new Date(ms);
  const part = (zone) => Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: zone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(date).map(({ type, value }) => [type, value]));
  const c = part("Asia/Colombo");
  const u = part("UTC");
  return `${c.day} ${c.month} ${c.hour}:${c.minute} Colombo (${u.hour}:${u.minute} UTC)`;
}

function ownRecord(body) {
  const own = body?.own_record;
  const days = Number.isInteger(own?.days_stored) && own.days_stored >= 0 ? own.days_stored : null;
  if (days === null) return { days: null, text: `our own record: not available${typeof own?.reason === "string" ? ` (${own.reason})` : ""}` };
  return { days, text: `our own record: ${days} day${days === 1 ? "" : "s"} (study needs ${STUDY_DAYS})` };
}

// result: what readEvents returned. View: { state, chip: { text, band, title }, card }.
export function fearGreedView(result) {
  const closed = (state, word, reason) => ({ state, chip: { text: `Fear & Greed: ${word}`, short: [`F&G: ${word}`], band: "closed", title: reason }, card: { state, word, reason } });
  if (!result) return closed("READING", "reading…", "Reading the local research API…");
  if (!result.ok) return closed("UNAVAILABLE", "unavailable", `Fear & Greed ${result.text}`);
  const body = result.body;
  if (body?.authority?.execution_authorized !== false) return closed("UNAVAILABLE", "unavailable", "Fear & Greed unavailable — the answer failed checks (authority).");
  const detail = typeof body.detail === "string" ? body.detail : null;
  if (body.status === "UNAVAILABLE" && body.reason === "FEAR_GREED_DISABLED") return closed("OFF", "off", detail ?? "TRADING_PLATFORM_FEAR_GREED=disabled");
  if (body.status === "STALE") return closed("STALE", "stale", detail ?? "Fear & Greed not shown — the newest value is too old.");
  if (body.status !== "AVAILABLE") return closed("UNAVAILABLE", "unavailable", detail ?? "Fear & Greed unavailable.");
  const today = reading(body.today);
  if (!today) return closed("UNAVAILABLE", "unavailable", "Fear & Greed unavailable — the answer failed checks (today's value).");
  const previous = reading(body.previous);
  const band = bandOf(today.value);
  const source = typeof body.source?.name === "string" ? body.source.name : "Crypto Fear & Greed Index";
  const label = typeof body.label === "string" ? body.label : "Information only — not a signal; no proven edge";
  const own = ownRecord(body);
  const asOf = whenText(today.at);
  // The "Last 7 days" row only from the endpoint's `recent` list (#798); empty list: hidden.
  const items = body.recent?.items;
  const history = Array.isArray(items) ? items.map(reading).filter(Boolean).slice(0, 7) : [];
  const recentLabel = typeof body.recent?.label === "string" && body.recent.label.length <= 80 ? body.recent.label : "vendor history — display only";
  const title = [
    `${source}, today ${today.value} · ${today.label}${previous ? `, yesterday ${previous.value} (${previous.label})` : ""}.`,
    `Bitcoin mood from price, volatility, volume and other inputs. ${label}.`,
    `As of ${asOf} · updates daily · ${own.text}`,
  ].join("\n");
  return {
    state: "AVAILABLE",
    chip: { text: `Fear & Greed ${today.value} · ${today.label}`, short: [`F&G ${today.value} · ${today.label}`, `F&G ${today.value}`], band: band.id, title },
    card: { state: "AVAILABLE", today, previous, band, history, recentLabel, source, label, asOf, own, meaning: `What it means: ${band.meaning} But ${NOT_PROVEN}` },
  };
}

const SVG = "http://www.w3.org/2000/svg";
// A half-circle gauge, 0 at the left and 100 at the right, coloured by band.
function gauge(document, value, band) {
  const svg = document.createElementNS(SVG, "svg");
  const node = (tag, attrs) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v)); return n; };
  svg.setAttribute("viewBox", "0 0 180 110");
  svg.setAttribute("class", "mood-gauge");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Gauge: ${value} of 100, ${band.id.replace("-", " ")}`);
  const cx = 90, cy = 92, r = 70;
  const at = (v, radius = r) => [cx - radius * Math.cos((Math.PI * v) / 100), cy - radius * Math.sin((Math.PI * v) / 100)];
  let from = 0;
  for (const b of BANDS) {
    const [x1, y1] = at(from);
    const [x2, y2] = at(b.max);
    svg.append(node("path", { d: `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`, stroke: b.colour, "stroke-width": 12, fill: "none", opacity: b === band ? 1 : 0.35, class: `mood-arc mood-arc-${b.id}` }));
    from = b.max;
  }
  const [nx, ny] = at(value, r - 16);
  svg.append(node("line", { x1: cx, y1: cy, x2: nx.toFixed(2), y2: ny.toFixed(2), class: "mood-needle" }), node("circle", { cx, cy, r: 4, class: "mood-hub" }));
  const number = node("text", { x: cx, y: cy - 24, "text-anchor": "middle", class: `mood-value mood-${band.id}` });
  number.textContent = String(value);
  svg.append(number);
  for (const [v, text] of [[0, "0"], [100, "100"]]) {
    const [x] = at(v);
    const tick = node("text", { x: x.toFixed(2), y: cy + 14, "text-anchor": "middle", class: "mood-tick" });
    tick.textContent = text;
    svg.append(tick);
  }
  return svg;
}

export function renderMoodCard(document, card, view) {
  const el = (tag, text, className) => { const n = document.createElement(tag); if (text !== undefined && text !== null) n.textContent = text; if (className) n.className = className; return n; };
  const head = el("div", undefined, "mood-head");
  head.append(el("h2", "Market mood", "card-title"));
  card.replaceChildren(head);
  card.dataset.state = view.card.state;
  if (view.card.state !== "AVAILABLE") {
    const chip = el("span", view.chip.text, "status-chip chip-fear-greed");
    chip.dataset.band = "closed";
    chip.title = view.chip.title;
    const body = el("div", undefined, "mood-closed");
    body.append(chip, el("p", view.chip.title, "card-note mood-reason"));
    card.append(body);
    return;
  }
  const c = view.card;
  const grid = el("div", undefined, "mood-grid");
  const left = el("div", undefined, "mood-dial");
  left.append(gauge(document, c.today.value, c.band), el("span", c.today.label, `mood-band mood-${c.band.id}`));
  const right = el("div", undefined, "mood-words");
  if (c.previous) {
    const yesterday = el("p", undefined, "mood-line");
    yesterday.append("Yesterday: ", el("strong", String(c.previous.value)), ` (${c.previous.label})`);
    right.append(yesterday);
  }
  if (c.history.length) right.append(el("p", `Last ${c.history.length} days: ${c.history.map((h) => h.value).join(" · ")} (${c.recentLabel})`, "mood-line mood-history"));
  right.append(el("p", c.meaning, "mood-line mood-meaning"),
    el("p", `${c.label}.`, "mood-line mood-info"),
    el("p", `Source ${c.source} · Bitcoin only (not gold) · as of ${c.asOf}`, "card-note mood-source"),
    el("p", c.own.days === null ? c.own.text.replace(/^our own/, "Own") : `Own record: ${c.own.days} of ${STUDY_DAYS} days`, "card-note mood-own"));
  grid.append(left, right);
  card.append(grid);
}

// Mounts the chip (#desk-fear-greed) and the card (#today-mood); re-reads every 10 minutes.
export function mountFearGreed({ document, fetcher = globalThis.fetch?.bind(globalThis) }) {
  const chip = document.getElementById("desk-fear-greed");
  const card = document.getElementById("today-mood");
  const status = chip?.parentElement;
  const head = chip?.closest(".desk-header");
  let shown = null;
  // The header must not grow because of this chip (no extra line or chip row):
  // the longest form that keeps the header as tall as it is without the chip is
  // shown ("Fear & Greed 14 · Extreme Fear", "F&G 14 · Extreme Fear", "F&G 14");
  // the tooltip and the screen-reader label keep the full text. If even the shortest
  // form would grow the header, the chip is hidden (the reading stays in the Market
  // mood card) and comes back on the next fit that finds room.
  const height = () => head.getBoundingClientRect().height;
  const fit = () => {
    if (!chip || !shown || !status || !head) return;
    const variants = [shown.chip.text, ...(shown.chip.short ?? [])];
    const set = (text) => { if (chip.textContent !== text) chip.textContent = text; };
    chip.hidden = true;
    const without = height();
    chip.hidden = false;
    for (const text of variants) {
      set(text);
      if (height() <= without + 0.5) return;
    }
    chip.hidden = true;
  };
  const render = (view) => {
    shown = view;
    if (chip) {
      chip.hidden = false;
      chip.dataset.band = view.chip.band;
      chip.title = view.chip.title;
      chip.setAttribute("aria-label", view.chip.text);
      fit();
    }
    if (card) renderMoodCard(document, card, view);
  };
  // Re-fit when the other chips change (e.g. the Data chip after a read) or the window resizes.
  if (status && typeof ResizeObserver === "function") {
    let queued = false;
    const observer = new ResizeObserver(() => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; fit(); }); });
    observer.observe(status);
    for (const other of status.children) if (other !== chip) observer.observe(other);
    window.addEventListener("resize", () => fit());
  }
  render(fearGreedView(null));
  const load = async () => {
    render(fearGreedView(await readEvents(fetcher, "fear-greed")));
    setTimeout(() => { void load(); }, FEAR_GREED_REFRESH_MS);
  };
  void load();
}
