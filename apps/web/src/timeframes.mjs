// UI-TF: every Binance kline interval, with favourites on the toolbar. Only
// intervals the validated snapshot path serves can be chosen; the others are
// disabled until TF1 adds them. Nothing is resampled or invented here.
import { DESK_TIMEFRAMES } from "./desk-state.mjs";

export const BINANCE_INTERVALS = Object.freeze([
  "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w", "1M",
]);
export const DEFAULT_FAVORITE_TIMEFRAMES = Object.freeze(["15m", "1h", "4h", "1d"]);
export const TF_PENDING = "data not available yet (TF1)";

const UNITS = Object.freeze({ m: "minute", h: "hour", d: "day", w: "week", M: "month" });

// Short toolbar label: minutes and hours lowercase, days/weeks/months upper.
export function intervalLabel(id) {
  return /[dwM]$/.test(id) ? id.toUpperCase() : id;
}

export function intervalName(id) {
  const count = Number.parseInt(id, 10);
  const unit = UNITS[id.at(-1)];
  return `${count} ${unit}${count === 1 ? "" : "s"}`;
}

export function intervalGroup(id) {
  return ({ m: "Minutes", h: "Hours" })[id.at(-1)] ?? "Days and longer";
}

// served = intervals the stored, validated snapshot path returns today.
export function timeframeOptions({ served = DESK_TIMEFRAMES, favorites = DEFAULT_FAVORITE_TIMEFRAMES, selected = null } = {}) {
  return BINANCE_INTERVALS.map((id) => {
    const available = served.includes(id);
    return Object.freeze({
      id,
      label: intervalLabel(id),
      name: intervalName(id),
      group: intervalGroup(id),
      available,
      reason: available ? null : TF_PENDING,
      favorite: favorites.includes(id),
      selected: id === selected,
    });
  });
}
