// SYNTHETIC: the block loss_at_stop_usdt on every trade and signal of an invented Paper record (#516), as the API sends it: null without a
// trade, and still there for an ended one. The figures are invented and differ for each trade, by its place in time.
export const lossOf = (place) => ({ planned: `4.${91 + place}`, costs: `0.${31 + place}`, total: `5.${22 + 2 * place}`, cost_multiple: "1.5", about_entry: true, funding_included: false });
export function withLoss(body, { block = (row, place) => lossOf(place) } = {}) {
  const b = structuredClone(body);
  const rows = [...b.open_trades, ...b.today.signals, ...(b.finished_trades?.trades ?? []), ...(b.signals_not_taken ?? [])].filter((row) => row.page?.status === "SHOWN");
  const times = [...new Set(rows.map((row) => row.signal_at))].sort();
  for (const row of rows) row.page.loss_at_stop_usdt = row.reason || row.state === "NOT_TAKEN" || (row.likely_reason && !row.about) ? null : block(row, times.indexOf(row.signal_at));
  return b;
}
