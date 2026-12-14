// Compact controls for the existing SVG renderer. No fetching or calculations.
import { CHART_STYLES } from "./chart-display.mjs";
import { TF_PENDING, timeframeOptions } from "./timeframes.mjs";

export function mountChartToolbar({ document, state, update, select, signals, served, live = () => [], futuresNoData = () => null, refused = () => null }) {
  const $ = (id) => document.getElementById(id);
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const button = (text, label, action, key) => {
    const el = node("button", text);
    el.type = "button";
    if (label) el.setAttribute("aria-label", label);
    if (key) el.dataset.control = key;
    el.addEventListener("click", action);
    return el;
  };
  const menus = [];
  const menu = (id, label, parent) => {
    const el = node("details", undefined, "chart-menu");
    el.id = id;
    const summary = node("summary", label);
    const panel = node("div", undefined, "chart-menu-panel");
    panel.setAttribute("role", "group");
    panel.setAttribute("aria-label", label);
    el.append(summary, panel);
    parent.append(el);
    el.addEventListener("toggle", () => {
      if (el.open) for (const other of menus) if (other !== el) other.open = false;
    });
    menus.push(el);
    return { el, summary, panel };
  };
  const favorite = (field, id, label) => {
    const on = state().preferences[field].includes(id);
    const star = button(on ? "★" : "☆", `Favorite ${label}`, () => {
      const preferences = state().preferences;
      const current = preferences[field];
      update({ ...preferences, [field]: on ? current.filter((value) => value !== id) : [...current, id] }, false);
    }, `favorite-${field}-${id}`);
    star.className = "favorite-star";
    star.setAttribute("aria-pressed", String(on));
    return star;
  };
  $("pro-signals").addEventListener("click", () => signals(!state().preferences.signals));
  const timeframeShortcuts = node("span", undefined, "toolbar-shortcuts");
  $("timeframe-pills").append(timeframeShortcuts);
  const timeframe = menu("timeframe-menu", "More", $("timeframe-pills"));
  timeframe.panel.classList.add("timeframe-panel");
  const styles = menu("chart-type-menu", "Candlesticks", $("chart-style-control"));
  const styleShortcuts = node("span", undefined, "toolbar-shortcuts");
  $("chart-style-control").append(styleShortcuts);
  const overflow = $("chart-overflow");
  const narrow = matchMedia("(max-width: 1050px)");
  const adapt = () => { overflow.open = !narrow.matches; };
  narrow.addEventListener("change", adapt);
  adapt();
  document.addEventListener("pointerdown", (event) => {
    for (const el of menus) if (el.open && !el.contains(event.target)) el.open = false;
    if (narrow.matches && overflow.open && !overflow.contains(event.target)) overflow.open = false;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const opened = menus.find((el) => el.open) ?? (narrow.matches && overflow.open ? overflow : null);
    if (!opened) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    opened.open = false;
    opened.querySelector("summary").focus();
  }, true);
  return () => {
    const { preferences, selected, symbols } = state();
    const focused = document.activeElement?.dataset.control;
    const current = state().chartTimeframe ?? selected.timeframe;
    const options = timeframeOptions({ served: served(), live: live(), favorites: preferences.favoriteTimeframes, selected: current });
    const chosen = options.find((option) => option.selected);
    timeframe.summary.textContent = chosen && !chosen.favorite ? chosen.label : "More";
    timeframe.summary.setAttribute("aria-label", `More timeframes${chosen ? `, current ${chosen.name}` : ""}`);
    timeframe.panel.replaceChildren(node("p", "Binance intervals · validated Spot snapshots; short ones as live view", "menu-section"));
    timeframeShortcuts.replaceChildren();
    const intervalButton = (option, short) => {
      const el = button(short ? option.label : option.label, option.available ? option.name : `${option.name}: ${TF_PENDING}`,
        () => { select({ timeframe: option.id }); timeframe.el.open = false; }, `interval-${short ? "shortcut" : "menu"}-${option.id}`);
      el.classList.add("interval-button");
      if (short) el.dataset.timeframe = option.id;
      el.setAttribute("aria-pressed", String(option.selected));
      if (!option.available) {
        el.disabled = true;
        el.classList.add("interval-unavailable");
        el.title = `${option.name}: ${TF_PENDING}`;
      }
      if (option.liveOnly) {
        el.classList.add("interval-live");
        el.dataset.live = "true";
        el.title = `${option.name}: drawn from the public live stream; validated-only features are off`;
      }
      // #660 A4: on Futures, an interval the research API has no file for says so (still selectable; it fails closed).
      if (futuresNoData()?.has(option.id)) {
        el.classList.add("interval-no-data");
        el.dataset.futuresData = "none";
        el.append(node("span", "no data", "interval-no-data-tag"));
        el.title = `${option.name}: no Futures research data served for this interval`;
      }
      // #713: an interval the research API refuses for this symbol (XAUUSDT, PAXG) is disabled with the API's reason.
      const refusedReason = refused()?.get(option.id);
      if (refusedReason !== undefined) {
        el.disabled = true;
        el.classList.add("interval-unavailable", "interval-refused");
        el.dataset.refused = "true";
        el.title = `${option.name}: ${refusedReason}`;
        el.setAttribute("aria-label", `${option.name}: ${refusedReason}`);
      }
      return el;
    };
    let group;
    let grid;
    for (const option of options) {
      if (option.group !== group) {
        timeframe.panel.append(node("p", group = option.group, "menu-subsection"));
        grid = node("div", undefined, "interval-grid");
        timeframe.panel.append(grid);
      }
      const cell = node("span", undefined, "interval-cell");
      cell.append(intervalButton(option, false), favorite("favoriteTimeframes", option.id, option.name));
      grid.append(cell);
      if (option.favorite) timeframeShortcuts.append(intervalButton(option, true));
    }
    timeframe.panel.append(node("p", `Cyan: live view — not evidence (public stream; indicators, plain reading, markers and decisions stay off). Crossed out: ${TF_PENDING}. Candles are never resampled in the browser.`, "card-note"));
    styles.summary.textContent = CHART_STYLES.find((style) => style.id === preferences.chartStyle).label;
    styles.panel.replaceChildren();
    styleShortcuts.replaceChildren();
    let currentGroup;
    for (const style of CHART_STYLES) {
      if (style.group !== currentGroup) styles.panel.append(node("p", currentGroup = style.group, "menu-section"));
      const choose = (short = false) => {
        const el = button(style.label, null, () => { update({ ...state().preferences, chartStyle: style.id }); styles.el.open = false; }, `style-${short ? "shortcut" : "menu"}-${style.id}`);
        el.setAttribute("aria-pressed", String(style.id === preferences.chartStyle));
        return el;
      };
      const line = node("div", undefined, "menu-choice");
      line.append(choose(), favorite("favoriteStyles", style.id, style.label));
      styles.panel.append(line);
      if (preferences.favoriteStyles.includes(style.id)) styleShortcuts.append(choose(true));
    }
    // Bundle 13: Footprint is a chart type (live view, real trades since connect; never estimated).
    styles.panel.append(node("p", "Footprint: live view — not evidence. Cells come from real trades since connect; earlier candles have none (never estimated).", "card-note menu-reason"),
      node("p", "Volume candles, Heikin Ashi, Renko and Range are not implemented.", "card-note"));
    if (focused) [...document.querySelectorAll("[data-control]")].find((el) => el.dataset.control === focused)?.focus({ preventScroll: true });
    $("pro-signals").setAttribute("aria-pressed", String(preferences.signals));
  };
}
