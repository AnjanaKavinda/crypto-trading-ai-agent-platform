// #614 B0b: the validated timeframes come from the readiness API's
// served_intervals (TF1), not a hard-coded 1h/4h/1D. Every served interval is
// validated; the live-only mode (F7) is left for short intervals the backend
// does not serve; anything else stays crossed out with its reason.
import { DESK_TIMEFRAMES } from "./desk-state.mjs";
import { BINANCE_INTERVALS, LIVE_ONLY_TIMEFRAMES } from "./timeframes.mjs";
import { TIMEFRAME_SECONDS } from "./research-api.mjs";

// The served Spot intervals in Binance order; the known validated set when
// the readiness response is missing or malformed (nothing is guessed).
export function servedTimeframes(readiness, market = "spot") {
  const listed = readiness?.served_intervals?.[market];
  if (!Array.isArray(listed)) return [...DESK_TIMEFRAMES];
  const served = BINANCE_INTERVALS.filter((id) => listed.includes(id) && Object.hasOwn(TIMEFRAME_SECONDS, id));
  return served.length ? served : [...DESK_TIMEFRAMES];
}

// "validated" | "live-only" | "unavailable" for one interval.
export function timeframeMode(id, served) {
  if (served.includes(id)) return "validated";
  if (LIVE_ONLY_TIMEFRAMES.includes(id)) return "live-only";
  return "unavailable";
}

export function liveOnlyTimeframes(served) {
  return LIVE_ONLY_TIMEFRAMES.filter((id) => !served.includes(id));
}
