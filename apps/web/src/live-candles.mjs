// LV1 live candles on the charts: display only, never stored or sent.
// No network or DOM here.

// Live candles that continue the validated ones without a hole. The first must
// open one interval after the last validated open; each next one interval
// later. A failed or truncated catch-up leaves a gap: those candles are not
// shown and the gap is named. Without validated candles (live-only charts) the
// newest contiguous run is kept.
export function contiguousLive(validated, candidates, intervalMs, error = null) {
  if (!candidates.length || !(intervalMs > 0)) {
    return { live: [], gap: candidates.length ? null : error && validated.length ? `live catch-up failed (${error})` : null };
  }
  const opens = candidates.map((candle) => Date.parse(candle.source.open_time));
  if (!validated.length) {
    let start = candidates.length - 1;
    while (start > 0 && opens[start] - opens[start - 1] === intervalMs) start -= 1;
    return { live: candidates.slice(start), gap: start > 0 ? "earlier live candles are not contiguous and are not shown" : null };
  }
  let expected = Date.parse(validated.at(-1).source.open_time) + intervalMs;
  const live = [];
  for (let index = 0; index < candidates.length; index += 1) {
    if (opens[index] !== expected) break;
    live.push(candidates[index]);
    expected += intervalMs;
  }
  if (live.length === candidates.length) return { live, gap: null };
  const missing = Math.round((opens[live.length] - expected) / intervalMs);
  const reason = error ? `live catch-up failed (${error})` : `${missing} candle${missing === 1 ? "" : "s"} missing after ${live.length ? "the live catch-up" : "the last validated candle"}`;
  return { live, gap: `${reason}; later live candles are not shown` };
}
