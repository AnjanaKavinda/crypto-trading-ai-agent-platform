// Test helpers for the Lightweight Charts engine (#598): candles and indicator
// lines are drawn on canvas, so tests read the engine's published model
// (target.chartModel) — the exact series, times and values that were drawn.

export function chartModel(page, selector = "#chart-container") {
  return page.locator(selector).evaluate((node) => {
    const model = node.chartModel;
    if (!model) return null;
    return JSON.parse(JSON.stringify({ style: model.style, bars: model.bars, overlays: model.overlays, panes: model.panes, priceLines: model.priceLines }));
  });
}

// Every drawn line/histogram (overlays and pane series) with its points.
export async function drawnSeries(page, selector = "#chart-container") {
  const model = await chartModel(page, selector);
  if (!model) return [];
  return [
    ...model.overlays.map((series) => ({ ...series, pane: null })),
    ...model.panes.flatMap((pane) => pane.series.map((series) => ({ ...series, pane: pane.id }))),
  ].map((series) => ({ ...series, values: series.data.filter((point) => "value" in point) }));
}

// Lines with at least two values for a class (the old SVG polyline count).
export async function lineCount(page, className, selector = "#chart-container") {
  return (await drawnSeries(page, selector)).filter((series) => series.className === className && series.values.length > 1).length;
}

export async function barCount(page, selector = "#chart-container") {
  return (await chartModel(page, selector))?.bars?.length ?? 0;
}
