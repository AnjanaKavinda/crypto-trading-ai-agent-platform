// U3 (#516 owner-answer:desk-live-updates): read again a minute after each
// candle close, on the timeframe's own UTC grid (the same maths as CE6
// auto-refresh). Paused while the page is hidden; on return, one run if a
// close passed meanwhile. Reads only: what `run` does decides what is read.
import { closeMissed, nextRefreshAt } from "./auto-refresh.mjs";

export const REREAD_DELAY_MS = 60_000;

export function afterEachClose({
  seconds, run, delayMs = REREAD_DELAY_MS, now = () => Date.now(),
  setTimeout: later = globalThis.setTimeout, clearTimeout: cancel = globalThis.clearTimeout, document = globalThis.document,
}) {
  let timer = null;
  let lastRun = now();
  const fire = () => { lastRun = now(); void run(); };
  const schedule = () => {
    if (timer) cancel(timer);
    timer = null;
    const length = seconds();
    if (!length) return;
    const at = nextRefreshAt(now(), length, delayMs);
    timer = later(() => { timer = null; if (!document?.hidden) fire(); schedule(); }, Math.max(1000, at - now()));
  };
  const onVisibility = () => {
    const length = seconds();
    if (document.hidden || !length) return;
    if (closeMissed(lastRun - delayMs, now() - delayMs, length)) fire();
    schedule();
  };
  document?.addEventListener?.("visibilitychange", onVisibility);
  schedule();
  return { schedule, stop() { if (timer) cancel(timer); timer = null; document?.removeEventListener?.("visibilitychange", onVisibility); } };
}
