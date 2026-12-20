// UI-IND Indicators dialog: one toolbar button opens it. Search, a category
// nav (only categories with items in the current set), rows with ADD/REMOVE,
// per-indicator settings and a "N of M indicators active" footer. Active
// indicators appear on the legend line with a ✕ to remove them. Choices are
// kept per set (Beginner | Pro). Adding an indicator never creates a signal.
import {
  COLOR_OPTIONS, dialogFooter, dialogRows, navForSet, rowActive, rowsForSet, SERIES_LABELS, SET_LABELS,
  STUDY_PARAMS, studySettings, toggleRow,
} from "./indicator-catalog.mjs";
import { activeSeries, withActiveSeries } from "./workspace-state.mjs";

const WIDTH_IDS = /^(ema-(20|50|500)|atr-14|bollinger-bands-20|rsi-14|macd-12-26-9|stochastic-14-3|vwap)$/;

export function mountIndicatorDialog({ document, state, update, availability }) {
  const $ = (id) => document.getElementById(id);
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const dialog = $("indicators-dialog");
  const opener = $("indicators-button");
  const search = $("indicators-search");
  let category = "All";
  let openSettings = null;
  let openLegend = null;

  const set = () => (state().preferences.mode === "pro" ? "pro" : "beginner");
  const active = () => activeSeries(state().preferences);
  const write = (ids) => update(withActiveSeries(state().preferences, ids));

  const open = (rowId = null) => {
    if (rowId) {
      category = "All";
      search.value = "";
      openSettings = rowId;
    }
    render();
    if (!dialog.open) dialog.showModal();
    (rowId ? dialog.querySelector(`[data-row="${rowId}"] .study-settings > summary`) : search)?.focus();
  };
  const close = () => {
    dialog.close();
  };
  opener.addEventListener("click", () => open());
  $("indicators-close").addEventListener("click", close);
  dialog.addEventListener("close", () => opener.focus({ preventScroll: true }));
  dialog.addEventListener("click", (event) => { if (event.target === dialog) close(); });
  search.addEventListener("input", () => render());

  // Why a series cannot be drawn now (it can still be added).
  const seriesNote = (id) => {
    const { snapshot } = state();
    if (id === "live-delta" || id === "live-cvd") return "Live view, not evidence. Draws while Live view is connected.";
    if (!snapshot) return "Load a snapshot first.";
    if (id === "volume") return null;
    const backend = availability(id);
    if (backend && !backend.available) return `Unavailable for this snapshot: ${backend.reason}.`;
    return snapshot.data_quality?.status !== "VALID" ? `Withheld: snapshot quality ${snapshot.data_quality?.status ?? "unknown"} (needs VALID).` : null;
  };

  const settingsFor = (item) => {
    const details = node("details", undefined, "study-settings");
    details.open = openSettings === item.id;
    details.addEventListener("toggle", () => { openSettings = details.open ? item.id : openSettings === item.id ? null : openSettings; });
    details.append(node("summary", `⚙ Settings for ${item.name}`));
    const { preferences } = state();
    const current = active();
    for (const id of item.ids) {
      const group = node("fieldset", undefined, "study-setting-group");
      group.append(node("legend", SERIES_LABELS[id] ?? item.name));
      if (item.ids.length > 1) {
        const label = node("label", undefined, "setting-check");
        const box = node("input");
        box.type = "checkbox";
        box.checked = current.includes(id);
        box.dataset.control = `series-${id}`;
        box.addEventListener("change", () => {
          const ids = active().filter((value) => value !== id);
          write(box.checked ? [...ids, id] : ids);
        });
        label.append(box, ` Show ${SERIES_LABELS[id] ?? id}`);
        group.append(label);
      }
      const values = studySettings(id, preferences.studySettings?.[id]);
      for (const param of STUDY_PARAMS[id] ?? []) {
        const label = node("label", `${param.label} `, "setting-field");
        let input;
        if (param.type === "datetime") {
          input = node("input");
          input.type = "datetime-local";
        } else if (param.type === "int") {
          input = node("input");
          input.type = "number";
          input.min = String(param.min);
          input.max = String(param.max);
          input.step = "1";
        } else {
          input = node("select");
          for (const option of param.options) {
            const element = node("option", param.key === "color" ? COLOR_OPTIONS.find((item) => item.value === option)?.label ?? option : option);
            element.value = option;
            input.append(element);
          }
        }
        input.value = String(values[param.key]);
        input.dataset.control = `setting-${id}-${param.key}`;
        input.setAttribute("aria-label", `${SERIES_LABELS[id] ?? item.name} ${param.label.toLowerCase()}`);
        if (param.hint) label.title = param.hint;
        input.addEventListener("change", () => {
          const prefs = state().preferences;
          const next = studySettings(id, { ...values, [param.key]: param.type === "int" ? Number(input.value) : input.value.slice(0, 16) });
          update({ ...prefs, studySettings: { ...prefs.studySettings, [id]: next } });
        });
        label.append(input);
        group.append(label);
      }
      if (WIDTH_IDS.test(id)) {
        const label = node("label", "Line width ", "setting-field");
        const input = node("select");
        input.setAttribute("aria-label", `${SERIES_LABELS[id] ?? item.name} line width`);
        input.dataset.control = `width-${id}`;
        for (const value of [1, 2, 3]) {
          const option = node("option", `${value} px`);
          option.value = String(value);
          input.append(option);
        }
        input.value = String(preferences.studyWidths?.[id] ?? 2);
        input.addEventListener("change", () => {
          const prefs = state().preferences;
          update({ ...prefs, studyWidths: { ...prefs.studyWidths, [id]: Number(input.value) } });
        });
        label.append(input);
        group.append(label);
      }
      if (item.kind === "backend" && !STUDY_PARAMS[id]?.some((param) => param.key === "period") && id !== "ma-custom") {
        group.append(node("p", "Method and period are the backend's fixed calculation.", "card-note"));
      }
      if (group.children.length > 1) details.append(group);
    }
    return details;
  };

  const rowNode = (item) => {
    const el = node("div", undefined, "indicator-row");
    el.dataset.row = item.id;
    el.dataset.study = item.id;
    const icon = node("span", item.placement === "overlay" ? "∿" : "≡", "indicator-icon");
    icon.setAttribute("aria-hidden", "true");
    const body = node("div", undefined, "indicator-body");
    body.append(node("strong", item.name), node("p", item.description, "indicator-description"));
    if (set() === "beginner" && item.plain) body.append(node("p", item.plain, "indicator-plain"));
    body.append(node("small", `${item.category} · ${item.placement}`, "indicator-meta"));
    // #516: a small plain-words legend for rows that draw labels (Wyckoff hints).
    if (item.legend) {
      const legend = node("details", undefined, "indicator-legend");
      legend.dataset.control = `legend-${item.id}`;
      legend.open = openLegend === item.id;
      legend.addEventListener("toggle", () => { openLegend = legend.open ? item.id : openLegend === item.id ? null : openLegend; });
      legend.append(node("summary", "What the labels mean"));
      for (const [code, meaning] of item.legend) {
        const line = node("p");
        line.append(node("strong", code), ` ${meaning}`);
        legend.append(line);
      }
      legend.append(node("p", "Hover a label on the chart for its rule and the candle it came from. Hints only — not validated, never a signal.", "card-note"));
      body.append(legend);
    }
    if (item.active) {
      const notes = [...new Set(item.ids.filter((id) => active().includes(id)).map(seriesNote).filter(Boolean))];
      for (const note of notes) body.append(node("p", note, "indicator-note"));
    }
    el.append(icon, body);
    if (!item.addable) {
      const badge = node("span", "Needs data", "readiness-badge");
      badge.dataset.tone = "blocked";
      badge.title = `${item.readiness.full}. Needs: ${item.readiness.needs}.`;
      const button = node("button", "ADD", "indicator-action");
      button.type = "button";
      button.disabled = true;
      button.dataset.control = `toggle-study-${item.id}`;
      button.setAttribute("aria-label", `${item.name} cannot be added yet: needs ${item.readiness.needs}`);
      el.append(badge, button);
      return el;
    }
    if (item.kind === "live") {
      const badge = node("span", "Live view", "readiness-badge");
      badge.dataset.tone = "live";
      el.append(badge);
    }
    const button = node("button", item.active ? "REMOVE" : "ADD", `indicator-action${item.active ? " remove" : ""}`);
    button.type = "button";
    button.dataset.control = `toggle-study-${item.id}`;
    button.setAttribute("aria-pressed", String(item.active));
    button.setAttribute("aria-label", `${item.active ? "Remove" : "Add"} ${item.name}`);
    button.addEventListener("click", () => {
      write(toggleRow(item, active()));
      dialog.querySelector(`[data-control="toggle-study-${item.id}"]`)?.focus();
    });
    el.append(button);
    if (item.active && (item.ids.length > 1 || item.ids.some((id) => STUDY_PARAMS[id] || WIDTH_IDS.test(id)))) el.append(settingsFor(item));
    return el;
  };

  function render() {
    const current = set();
    const nav = navForSet(current);
    if (!nav.some((group) => group.items.includes(category))) category = "All";
    $("indicators-set").textContent = `${SET_LABELS[current]} set`;
    const navBox = $("indicators-nav");
    navBox.replaceChildren();
    for (const group of nav) {
      navBox.append(node("p", group.heading, "indicator-nav-heading"));
      for (const name of group.items) {
        const button = node("button", name, "indicator-nav-item");
        button.type = "button";
        button.dataset.control = `filter-${name}`;
        button.setAttribute("aria-pressed", String(name === category));
        button.addEventListener("click", () => { category = name; render(); dialog.querySelector(`[data-control="filter-${name}"]`)?.focus(); });
        navBox.append(button);
      }
    }
    const rows = dialogRows({ set: current, category, query: search.value, active: active() });
    const list = $("indicators-rows");
    const focused = document.activeElement?.dataset?.control;
    list.replaceChildren(...rows.map(rowNode));
    if (!rows.length) list.append(node("p", category === "Active" ? "No indicators active." : "No matching indicators.", "card-note"));
    if (focused && dialog.contains(document.activeElement) === false) {
      dialog.querySelector(`[data-control="${focused}"]`)?.focus();
    }
    // #660 A2: on Futures the indicators are computed on the research data.
    const source = document.body?.dataset.market === "futures"
      ? "computed in the browser on the Futures research candles on screen (research data, not current market data)"
      : "computed from the validated candles on screen";
    $("indicators-footer").textContent = `${dialogFooter(current, active())} · ${source}; adding an indicator never creates a signal.`;
  }

  // The chart's legend line carries each active indicator's name (settings)
  // and ✕ (remove); here only the toolbar count.
  const remove = (rowId) => {
    const item = rowsForSet(set()).find((row) => row.id === rowId);
    if (item) write(active().filter((id) => !item.ids.includes(id)));
    opener.focus({ preventScroll: true });
  };
  const renderLegend = () => {
    const ids = active();
    const rows = rowsForSet(set()).filter((item) => rowActive(item, ids));
    const count = rows.length;
    // Icon + label, like the other toolbar buttons.
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("width", "16");
    icon.setAttribute("height", "16");
    icon.setAttribute("aria-hidden", "true");
    icon.setAttribute("class", "toolbar-icon");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", "M3 17l5-6 4 4 8-9M3 21h18");
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "2");
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
    icon.append(path);
    opener.replaceChildren(icon, `Indicators ${count}`);
    opener.setAttribute("aria-label", `Indicators: ${count} active. Open the indicators dialog.`);
  };

  return {
    open,
    remove,
    refresh() {
      renderLegend();
      if (dialog.open) render();
    },
  };
}
