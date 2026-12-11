import { timeframeAnchorMs } from "./research-api.mjs";
// CE6 auto-refresh while viewing (#598 "598-ce6"). While the desk is visible,
// one validated refresh (the Refresh button's path) runs about 5 s after each
// candle close of the timeframe on screen. Busy or rate-limited: wait and
// retry at most twice (backoff ≥ 1.5 s). Other failures keep the data shown
// as stale with the reason. Hidden: paused; on return, one refresh if a close
// was missed. Timers are injected so tests run without real time.

export const CLOSE_DELAY_MS = 5000;
export const RETRY_CODES = Object.freeze(["REFRESH_ALREADY_RUNNING", "REFRESH_RATE_LIMITED"]);
export const RETRY_DELAYS_MS = Object.freeze([1500, 3000]);
// #667 M5: another refresh already running (e.g. the owner's own) is not a
// failure: "Refresh already in progress, retrying" and one retry a few seconds later.
export const ALREADY_RUNNING_RETRY_MS = 5000;
export const ALREADY_RUNNING_TEXT = "Refresh already in progress, retrying";
export const AUTO_REFRESH_KEY = "spot-research.auto-refresh.v1";

// UTC candle closes are multiples of the timeframe from its grid anchor (the
// epoch; 3d: epoch + 1 day; weekly: Mondays, epoch + 4 days).
export function nextRefreshAt(nowMs, timeframeSeconds, delayMs = CLOSE_DELAY_MS) {
  const length = timeframeSeconds * 1000;
  if (!(length > 0)) return null;
  const offset = timeframeAnchorMs(timeframeSeconds);
  const close = Math.floor((nowMs - delayMs - offset) / length) * length + length + offset;
  return close + delayMs;
}

// A close between the two moments, on the timeframe's own grid (weekly and
// 3-day candles are anchored like nextRefreshAt; #628 review).
export function closeMissed(sinceMs, nowMs, timeframeSeconds) {
  const length = timeframeSeconds * 1000;
  const offset = timeframeAnchorMs(timeframeSeconds);
  return length > 0 && Math.floor((nowMs - offset) / length) > Math.floor((sinceMs - offset) / length);
}

const clock = (ms) => new Date(ms).toISOString().slice(11, 19);

export function createAutoRefresh({
  refresh, timeframeSeconds, enabled, onStatus = () => {}, now = () => Date.now(),
  setTimeout: later = globalThis.setTimeout, clearTimeout: cancel = globalThis.clearTimeout, document = globalThis.document,
}) {
  let timer = null;
  let hiddenAt = null;
  let running = false;
  const status = (state, text) => onStatus({ state, text });

  const schedule = () => {
    if (timer) cancel(timer);
    timer = null;
    const seconds = timeframeSeconds();
    if (!enabled()) { status("off", "Auto-refresh off"); return; }
    if (!seconds) { status("unavailable", "Auto-refresh: not available here"); return; }
    if (document?.hidden) { status("paused", "Auto-refresh paused (tab hidden)"); return; }
    const at = nextRefreshAt(now(), seconds);
    status("on", `Auto-refresh on · next ${clock(at)} UTC`);
    timer = later(() => { timer = null; void run(); }, Math.max(0, at - now()));
  };

  async function run(attempt = 0) {
    if (running || !enabled()) return;
    // #667 M5: not where it does not apply (Futures research data, a cutoff):
    // the state for the market on screen instead of a Spot refresh's error.
    if (!timeframeSeconds()) { schedule(); return; }
    running = true;
    status("running", "Auto-refresh: refreshing…");
    try {
      await refresh();
      running = false;
      schedule();
    } catch (error) {
      running = false;
      if (error?.code === "REFRESH_ALREADY_RUNNING") {
        if (attempt < 1 && timeframeSeconds()) {
          status("waiting", ALREADY_RUNNING_TEXT);
          timer = later(() => { timer = null; void run(attempt + 1); }, ALREADY_RUNNING_RETRY_MS);
          return;
        }
      } else if (RETRY_CODES.includes(error?.code) && attempt < RETRY_DELAYS_MS.length) {
        status("waiting", `Auto-refresh: ${error.code}, retrying`);
        timer = later(() => { timer = null; void run(attempt + 1); }, RETRY_DELAYS_MS[attempt]);
        return;
      }
      const seconds = timeframeSeconds();
      // Switched away from Spot meanwhile: the state for the market on screen.
      if (!seconds) { schedule(); return; }
      const at = nextRefreshAt(now(), seconds);
      const reason = error?.code === "REFRESH_ALREADY_RUNNING" ? "refresh still in progress elsewhere" : error?.code ?? error?.message ?? "unknown error";
      status("failed", `Auto-refresh failed: ${reason} · next ${clock(at)} UTC`);
      timer = later(() => { timer = null; void run(); }, Math.max(0, at - now()));
    }
  }

  const onVisibility = () => {
    if (document.hidden) {
      hiddenAt = now();
      if (timer) cancel(timer);
      timer = null;
      status("paused", "Auto-refresh paused (tab hidden)");
      return;
    }
    const seconds = timeframeSeconds();
    const missed = hiddenAt !== null && seconds && closeMissed(hiddenAt - CLOSE_DELAY_MS, now() - CLOSE_DELAY_MS, seconds);
    hiddenAt = null;
    if (missed && enabled()) void run(); else schedule();
  };
  document?.addEventListener?.("visibilitychange", onVisibility);

  return {
    schedule,
    run,
    stop() { if (timer) cancel(timer); timer = null; document?.removeEventListener?.("visibilitychange", onVisibility); },
  };
}

export function loadAutoRefresh(storage) {
  try { return storage?.getItem(AUTO_REFRESH_KEY) !== "off"; } catch { return true; }
}

export function saveAutoRefresh(storage, on) {
  try { storage?.setItem(AUTO_REFRESH_KEY, on ? "on" : "off"); } catch { /* convenience only */ }
}
