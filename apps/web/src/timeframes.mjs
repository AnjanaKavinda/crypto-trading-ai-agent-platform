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

// served = intervals the stored, validated snapshot path returns today;
// live = short intervals drawn from the public stream only (#613 F7).
export function timeframeOptions({ served = DESK_TIMEFRAMES, favorites = DEFAULT_FAVORITE_TIMEFRAMES, selected = null, live = [] } = {}) {
  return BINANCE_INTERVALS.map((id) => {
    const validated = served.includes(id);
    const liveOnly = !validated && live.includes(id);
    const available = validated || liveOnly;
    return Object.freeze({
      id,
      label: intervalLabel(id),
      name: liveOnly ? `${intervalName(id)} (live view — not evidence)` : intervalName(id),
      group: intervalGroup(id),
      available,
      liveOnly,
      reason: available ? null : TF_PENDING,
      favorite: favorites.includes(id),
      selected: id === selected,
    });
  });
}

// #613 F7: short intervals the single chart draws from the public live stream
// only ("Live view — not evidence"); validated-only features stay off there.
export const LIVE_ONLY_TIMEFRAMES = Object.freeze(["1m", "3m", "5m", "15m", "30m"]);
export const LIVE_ONLY_REASON = "Live view — not evidence: no validated snapshot for this timeframe";

export function intervalSeconds(id) {
  const match = /^(\d+)([mhdw])$/.exec(String(id ?? ""));
  return match ? Number(match[1]) * { m: 60, h: 3600, d: 86400, w: 604800 }[match[2]] : null;
}
