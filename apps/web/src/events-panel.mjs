// Event calendar + Binance announcements on the desk (#516
// owner-answer:calendar-design): the header countdown chip, the Events card
// (Upcoming + Binance announcements), the Event reactions tab, the reminder
// above Charts "Record my decision" and the chart's event markers.
// Read-only: three GETs, re-read every 10 minutes; countdowns tick locally.
// A missing route or an error shows one short line and nothing else breaks.
// The reminder never blocks anything and nothing is saved with a decision.
import { readEvents } from "./events-api.mjs";
import {
  announcementRows, chartMarket, chipView, decisionWarning, eventMarkers, MARKERS_NOTE, reactionRows, upcomingRows,
} from "./events-view.mjs";

// The short source domain (bls.gov, federalreserve.gov).
export const hostOf = (url) => { try { return new URL(url).host.replace(/^www\./, ""); } catch { return String(url); } };
const REFRESH_MS = 10 * 60 * 1000;
const TICK_MS = 30 * 1000;
export const MARKERS_KEY = "spot-research.event-markers.v1";

export function mountEvents({ document, fetcher = globalThis.fetch, storage = globalThis.localStorage, onMarkers = () => {} }) {
  const $ = (id) => document.getElementById(id);
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined && text !== null) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const link = (text, href, className) => {
    const a = node("a", text, className);
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  };
  const state = { upcoming: null, upcomingAt: 0, calendar: null, calendarSha: null, announcements: null, reactions: null, errors: {}, chart: null, tab: "upcoming", showAll: false };
  let markersOn = (() => { try { return storage?.getItem(MARKERS_KEY) !== "off"; } catch { return true; } })();
  const elapsed = () => (performance.now() - state.upcomingAt) / 1000;
  const data = () => ({ upcoming: state.upcoming, calendar: state.calendar ?? state.upcoming, announcements: state.announcements, reactions: state.reactions });

  const renderChip = () => {
    const chip = $("desk-events");
    if (!chip) return;
    chip.hidden = false;
    if (!state.upcoming) {
      chip.textContent = `Events: ${state.errors.upcoming ? (state.errors.upcoming.text.startsWith("not available yet") ? "not available yet" : "unavailable") : "reading…"}`;
      chip.dataset.level = "NONE";
      chip.title = state.errors.upcoming?.text ?? "";
      return;
    }
    const view = chipView(state.upcoming, elapsed());
    chip.textContent = view.text;
    chip.dataset.level = view.level;
    chip.title = view.title;
  };

  const tabsNode = () => {
    const tabs = node("div", undefined, "events-tabs");
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "Events");
    for (const [id, label] of [["upcoming", "Upcoming"], ["binance", "Binance"], ["reactions", "Reactions"]]) {
      const tab = node("button", label);
      tab.type = "button";
      tab.id = `events-tab-${id}`;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", String(state.tab === id));
      tab.addEventListener("click", () => { state.tab = id; renderCard(); $(`events-tab-${id}`)?.focus({ preventScroll: true }); });
      tabs.append(tab);
    }
    return tabs;
  };
  // One event: countdown | local time (+ UTC) | title + impact | source domain.
  const upcomingPart = () => {
    const parts = [];
    const head = node("div", undefined, "events-head");
    head.append(node("h3", "Upcoming"));
    if (state.upcoming) head.append(node("span", `${state.upcoming.calendar?.version ?? "calendar"} · official sources · times in Colombo`, "card-note"));
    parts.push(head);
    if (!state.upcoming) {
      parts.push(node("p", `Event calendar ${state.errors.upcoming?.text ?? "reading…"}.`, "card-note events-unavailable"));
      return parts;
    }
    const all = upcomingRows(state.upcoming, elapsed(), 200);
    const rows = state.showAll ? all : all.slice(0, 6);
    const list = node("ul", undefined, "events-list");
    list.id = "events-upcoming";
    for (const row of rows) {
      const item = node("li", undefined, "events-row");
      item.dataset.level = row.level;
      const title = node("div", undefined, "events-title");
      const name = node("strong", row.name);
      name.title = row.name;
      title.append(name, node("span", row.impact, `events-impact events-impact-${row.impact}`));
      const meta = node("small", undefined, "events-meta");
      meta.append("source: ", link(hostOf(row.source), row.source));
      if (row.basis) meta.append(` · ${row.basis}`);
      meta.title = `${row.source}${row.basis ? ` · ${row.basis}` : ""}`;
      const local = node("span", `${row.local}`, "events-local");
      local.title = `${row.local} Colombo (${row.utc})`;
      const wideLocal = node("span", ` (${row.utc})`, "events-utc-inline");
      local.append(wideLocal);
      item.append(node("span", row.countdown, "events-countdown"), local, node("span", row.utc, "events-utc"), title, meta);
      list.append(item);
    }
    parts.push(rows.length ? list : node("p", "No upcoming events in the calendar's coverage.", "card-note"));
    if (all.length > 6) {
      const more = node("button", state.showAll ? "Show the next 6" : `Show all upcoming (${all.length})`, "events-more");
      more.type = "button";
      more.id = "events-show-all";
      more.addEventListener("click", () => { state.showAll = !state.showAll; renderCard(); $("events-show-all")?.focus({ preventScroll: true }); });
      parts.push(more);
    }
    return parts;
  };
  const binancePart = () => {
    const head = node("div", undefined, "events-head");
    head.append(node("h3", "Binance announcements"), node("span", "best-effort · items that touch your 7 markets first", "card-note"));
    const parts = [head];
    const announcements = state.announcements;
    if (!announcements) {
      parts.push(node("p", `Announcements ${state.errors.announcements?.text ?? "reading…"}.`, "card-note events-unavailable"));
    } else if (announcements.status !== "AVAILABLE") {
      const text = node("p", `${announcements.detail ?? `Announcements unavailable — ${announcements.reason}`}`, "card-note events-unavailable");
      text.id = "events-announcements-unavailable";
      if (announcements.reason) text.append(node("small", ` [${announcements.reason}]`));
      parts.push(text);
    } else {
      const rows = announcementRows(announcements);
      const ordered = [...rows.filter((row) => row.highlighted), ...rows.filter((row) => !row.highlighted)];
      const list = node("ul", undefined, "events-list");
      list.id = "events-announcements";
      for (const row of ordered) {
        const item = node("li", undefined, `events-announcement${row.highlighted ? " highlighted" : ""}`);
        const title = node("div", undefined, "events-title");
        const name = node("strong", row.title);
        name.title = row.title;
        title.append(name);
        const meta = node("small", `affects: ${row.affects} · `, "events-meta");
        meta.title = `affects: ${row.affects}`;
        meta.append(link("open on binance.com ↗", row.link));
        const local = node("span", row.time, "events-local");
        local.title = `${row.time} Colombo (${row.utc})`;
        local.append(node("span", ` (${row.utc})`, "events-utc-inline"));
        item.append(local, node("span", row.utc, "events-utc"), title, meta);
        list.append(item);
      }
      parts.push(list.childElementCount ? list : node("p", "No announcements in the latest read.", "card-note"));
    }
    return parts;
  };
  const reactionsPart = () => {
    const open = node("button", "Open the Event reactions tab", "events-more");
    open.type = "button";
    open.id = "events-open-reactions";
    open.addEventListener("click", () => { $("of-tab-reactions")?.click(); $("of-research")?.scrollIntoView({ block: "start", behavior: "smooth" }); });
    return [node("p", "Average 1-hour range after each event type, for this chart's market, with n and \"too few to conclude\" as recorded.", "card-note"), open];
  };
  const renderCard = () => {
    const body = $("events-body");
    if (!body) return;
    const parts = [tabsNode(), ...(state.tab === "binance" ? binancePart() : state.tab === "reactions" ? reactionsPart() : upcomingPart())];
    parts.push(node("p", "News — not evidence. Shown for awareness only.", "events-news-note"));
    body.replaceChildren(...parts);
  };

  const renderReactions = () => {
    const root = $("event-reactions");
    if (!root) return;
    const market = chartMarket(state.chart);
    const head = node("div", undefined, "events-head");
    head.append(node("h3", "Event reactions — recorded live"));
    if (market) head.append(node("span", `market: ${market.reactionSymbol}${market.label ? ` (${market.label})` : " perpetual"} · window: first 1h`, "card-note"));
    const parts = [head];
    const reactions = state.reactions;
    if (!reactions) {
      parts.push(node("p", `Event reactions ${state.errors.reactions?.text ?? "reading…"}.`, "card-note events-unavailable"));
    } else if (reactions.status === "NO_RECORDS_YET") {
      parts.push(node("p", "No event reactions recorded yet. The daily check records each event about 24 hours after it.", "card-note"));
    } else if (!market) {
      parts.push(node("p", "Load a chart to see its market's recorded reactions.", "card-note"));
    } else {
      const rows = reactionRows(reactions, market);
      if (!rows.length) parts.push(node("p", `No reactions recorded for ${market.reactionSymbol} yet.`, "card-note"));
      else {
        const max = Math.max(...rows.map((row) => row.averageValue).filter(Number.isFinite), 0);
        const table = node("table", undefined, "events-reactions-table");
        table.id = "events-reactions-table";
        const headRow = node("tr");
        for (const title of ["Event type", "Count", "Average 1h range", "Normal hour (median)", "Status"]) {
          const th = node("th", title);
          th.scope = "col";
          headRow.append(th);
        }
        const thead = node("thead");
        thead.append(headRow);
        const tbody = node("tbody");
        for (const row of rows) {
          const tr = node("tr");
          const average = node("td", undefined, "events-average");
          const bar = node("span", undefined, "events-bar");
          bar.style.width = max > 0 && Number.isFinite(row.averageValue) ? `${Math.round((row.averageValue / max) * 60)}px` : "0";
          average.append(node("span", row.average), bar);
          tr.append(node("td", row.label), node("td", `n=${row.n}`), average, node("td", row.baseline), node("td", row.status, "events-status"));
          tbody.append(tr);
        }
        table.append(thead, tbody);
        const wrap = node("div", undefined, "table-scroll");
        wrap.append(table);
        parts.push(wrap);
      }
      parts.push(node("p", `Windows recorded: ${(reactions.windows ?? []).join(", ")} · ${reactions.note ?? ""} ${reactions.time_note ?? ""}`.trim(), "card-note"));
    }
    root.replaceChildren(...parts);
  };

  const renderWarning = () => {
    const slot = $("decision-event-warning");
    if (!slot) return;
    if (!state.upcoming) {
      slot.replaceChildren(node("p", `Event calendar ${state.errors.upcoming?.text ?? "reading…"}; no event reminder.`, "card-note events-unavailable"));
      return;
    }
    const warning = decisionWarning(data(), state.chart, elapsed());
    if (warning.level === "NONE") {
      slot.replaceChildren(...(warning.beyondCoverage ? [node("p", "The event calendar does not cover the whole next 24 hours.", "card-note")] : []));
      return;
    }
    const box = node("div", undefined, "events-warning");
    box.id = "events-warning";
    box.dataset.level = warning.level;
    box.setAttribute("role", "note");
    for (const item of warning.events) box.append(node("p", `⚠ ${item.text} Prices often move sharply around this release; stops can be hit fast.`, "events-warning-line"));
    for (const item of warning.notices) {
      const line = node("p", `⚠ ${item.text} `, "events-warning-line");
      if (item.link) line.append(link("open on binance.com ↗", item.link));
      box.append(line);
    }
    box.append(node("p", "This is a reminder, not a rule: nothing is blocked and nothing extra is saved with your decision.", "events-warning-foot"));
    if (warning.beyondCoverage) box.append(node("p", "The event calendar does not cover the whole next 24 hours.", "events-warning-foot"));
    slot.replaceChildren(box);
  };

  const renderToggle = () => {
    const button = $("event-markers-toggle");
    if (button) button.setAttribute("aria-pressed", String(markersOn));
  };

  const renderAll = () => { renderChip(); renderCard(); renderReactions(); renderWarning(); renderToggle(); };

  let loading = false;
  const load = async () => {
    if (loading) return;
    loading = true;
    try {
      const [upcoming, announcements, reactions] = await Promise.all([
        readEvents(fetcher, "upcoming"), readEvents(fetcher, "announcements"), readEvents(fetcher, "reactions", { limit: 200 }),
      ]);
      state.errors = {};
      if (upcoming.ok) {
        state.upcoming = upcoming.body;
        state.upcomingAt = performance.now();
        const sha = upcoming.body.calendar?.sha256 ?? null;
        if (sha !== state.calendarSha && upcoming.body.calendar?.coverage_start) {
          // Every calendar event from the start of coverage (the markers).
          const all = await readEvents(fetcher, "upcoming", { at: upcoming.body.calendar.coverage_start, limit: 200 });
          if (all.ok) { state.calendar = all.body; state.calendarSha = sha; }
        }
      } else { state.upcoming = null; state.errors.upcoming = upcoming; }
      if (announcements.ok) state.announcements = announcements.body; else { state.announcements = null; state.errors.announcements = announcements; }
      if (reactions.ok) state.reactions = reactions.body; else { state.reactions = null; state.errors.reactions = reactions; }
    } finally {
      loading = false;
    }
    renderAll();
    onMarkers();
  };

  $("event-markers-toggle")?.addEventListener("click", () => {
    markersOn = !markersOn;
    try { storage?.setItem(MARKERS_KEY, markersOn ? "on" : "off"); } catch { /* storage unavailable: the choice lasts this page */ }
    renderToggle();
    onMarkers();
  });
  // The header countdown chip opens Charts and scrolls to the Events panel.
  const chip = $("desk-events");
  if (chip) {
    chip.tabIndex = 0;
    const go = () => {
      if ($("panel-charts")?.hidden) $("tab-charts")?.click();
      state.tab = "upcoming";
      renderCard();
      requestAnimationFrame(() => {
        const card = $("events-card");
        if (!card) return;
        // Land below the sticky header (its height read now: it wraps on narrow windows).
        const header = document.querySelector(".desk-header");
        card.style.scrollMarginTop = `${Math.ceil(header?.getBoundingClientRect().height ?? 0) + 8}px`;
        card.scrollIntoView({ block: "start", behavior: "smooth" });
      });
    };
    chip.addEventListener("click", go);
    chip.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); go(); } });
  }
  renderAll();
  void load();
  setInterval(() => { void load(); }, REFRESH_MS);
  setInterval(() => { renderChip(); renderCard(); renderWarning(); }, TICK_MS);

  return {
    markers: (chart) => markersOn ? eventMarkers(data(), chart) : [],
    // #516 chart views: read and set the existing Event markers toggle (as its button does).
    markersOn: () => markersOn,
    setMarkers: (on) => {
      if (markersOn === Boolean(on)) return;
      markersOn = Boolean(on);
      try { storage?.setItem(MARKERS_KEY, markersOn ? "on" : "off"); } catch { /* storage unavailable: the choice lasts this page */ }
      renderToggle();
      onMarkers();
    },
    chartChanged: (chart) => {
      const same = state.chart && chart && state.chart.symbol === chart.symbol && state.chart.futures === chart.futures && state.chart.gold === chart.gold;
      if (same) return;
      state.chart = chart;
      renderReactions();
      renderWarning();
    },
  };
}

// The markers on the chart overlay: amber (calendar) and blue (Binance)
// dashed lines with a tag at the time axis; hovering or focusing the tag
// shows its lines. Only markers inside the plot are drawn.
export function drawEventMarkers(svg, markers, g) {
  // #516 chart views: g.ticks (Clean / Standard) draws a small tick at the bottom; the full-height line shows on hover.
  const group = g.svgNode("g", { class: `event-markers${g.ticks ? " is-ticks" : ""}`, "clip-path": g.clipUrl });
  let drawn = 0;
  g.tipHost.querySelector(".event-tip")?.setAttribute("hidden", "");
  const tipFor = () => {
    let tip = g.tipHost.querySelector(".event-tip");
    if (!tip) {
      tip = g.tipHost.ownerDocument.createElement("div");
      tip.className = "event-tip";
      tip.setAttribute("role", "tooltip");
      tip.hidden = true;
      g.tipHost.append(tip);
    }
    return tip;
  };
  for (const marker of markers) {
    const x = g.xOfTime(Date.parse(marker.time));
    if (x === null || !Number.isFinite(x) || x < 0 || x > g.width) continue;
    drawn += 1;
    const item = g.svgNode("g", { class: `event-marker event-marker-${marker.kind}`, "data-event-id": marker.id });
    item.append(g.svgNode("line", { x1: x, x2: x, y1: 0, y2: g.height - 16, class: "event-line" }));
    const tag = g.svgNode("g", { class: "event-tag", tabindex: "0", role: "img", "aria-label": marker.lines.join(". ") });
    if (g.ticks) {
      tag.append(g.svgNode("rect", { x: x - 4, y: g.height - 12, width: 8, height: 10, class: "event-tick-hit" }));
      tag.append(g.svgNode("line", { x1: x, x2: x, y1: g.height - 10, y2: g.height - 3, class: "event-tick" }));
    } else {
      const width = 8 + marker.tag.length * 7;
      tag.append(g.svgNode("rect", { x: x - width / 2, y: g.height - 16, width, height: 14, rx: 2 }));
      const label = g.svgNode("text", { x, y: g.height - 5, "text-anchor": "middle" });
      label.textContent = marker.tag;
      tag.append(label);
    }
    const show = () => {
      const tip = tipFor();
      tip.replaceChildren(...marker.lines.map((line, index) => {
        const p = g.tipHost.ownerDocument.createElement(index ? "div" : "strong");
        p.textContent = line;
        return p;
      }));
      tip.dataset.kind = marker.kind;
      tip.hidden = false;
      tip.style.left = `${Math.round(Math.min(Math.max(4, x - 140), g.width - 290))}px`;
      tip.style.top = `${Math.round(g.height - 22)}px`;
    };
    const hide = () => { tipFor().hidden = true; };
    tag.addEventListener("pointerenter", show);
    tag.addEventListener("pointerleave", hide);
    tag.addEventListener("focus", show);
    tag.addEventListener("blur", hide);
    item.append(tag);
    group.append(item);
  }
  if (drawn && !g.ticks) {
    const note = g.svgNode("text", { x: 6, y: g.height - 22, class: "event-markers-note" });
    note.textContent = MARKERS_NOTE;
    group.append(note);
  }
  group.dataset.count = String(drawn);
  svg.append(group);
  return drawn;
}
