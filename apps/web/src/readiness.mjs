// Data readiness for the Order-flow desk (UF1/UF2). Until the backend
// readiness API (OF1, #516 order-flow-desk plan) merges, this module is the
// single frontend source for every readiness badge. Its statuses are exactly
// the plan's: LIVE / CANDLE_PROXY / RESEARCH_DATA / NEEDS_TRADES / NEEDS_BOOK /
// NEEDS_LIQUIDATIONS / TO_BUILD. No network or DOM here.

export const READINESS_STATUSES = Object.freeze({
  LIVE: Object.freeze({ badge: "Live", usable: true, tone: "live" }),
  CANDLE_PROXY: Object.freeze({ badge: "Live · candle proxy", usable: true, tone: "live" }),
  RESEARCH_DATA: Object.freeze({ badge: "Research data", usable: false, tone: "research" }),
  NEEDS_TRADES: Object.freeze({ badge: "Needs trades", usable: false, tone: "blocked" }),
  NEEDS_BOOK: Object.freeze({ badge: "Needs book", usable: false, tone: "blocked" }),
  NEEDS_LIQUIDATIONS: Object.freeze({ badge: "Needs liq. stream", usable: false, tone: "blocked" }),
  TO_BUILD: Object.freeze({ badge: "To build", usable: false, tone: "blocked" }),
});

const TRADES = "Public Binance aggTrades, validated and stored (OF3, data decision #355)";
const BOOK = "Order-book data: a point-in-time REST depth snapshot (OF4); a heatmap needs a 24/7 book recorder (owner infrastructure decision)";
const tool = (fields) => Object.freeze({ markets: Object.freeze(["spot", "futures"]), favourite: false, ...fields });

// One row per desk tool. `markets` lists where the row appears; Futures-only
// rows (funding & basis, open interest, liquidation map) never show in Spot.
export const READINESS = Object.freeze([
  tool({ id: "vwap", name: "VWAP", description: "Volume-weighted average price from the snapshot's first candle", status: "CANDLE_PROXY", needs: "Validated candles (typical price × volume); exact VWAP needs trades", favourite: true }),
  tool({ id: "volume-profile", name: "Volume Profile", description: "Volume at price with value area and POC", status: "CANDLE_PROXY", needs: "Validated candles (each candle's volume at its typical price); exact profile needs trades", favourite: true }),
  tool({ id: "cvd", name: "CVD", description: "Cumulative volume delta, in its own strip", status: "NEEDS_TRADES", needs: TRADES, favourite: true }),
  tool({ id: "bar-stats", name: "Bar statistics", description: "Volume under each bar (delta needs trades)", status: "LIVE", needs: "Validated candle volume" }),
  tool({ id: "footprint", name: "Footprint", description: "Bid × ask volume at every price in each bar", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "bubbles", name: "Order-flow bubbles", description: "Large executed trades at time and price", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "tape", name: "Tape", description: "Time and sales, newest print first", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "imbalance", name: "Imbalance", description: "Diagonal / stacked bid × ask imbalance", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "absorption", name: "Absorption / exhaustion", description: "Aggression absorbed at a price", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "delta-profile", name: "Delta profile", description: "Executed delta (ask − bid) by price", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "unfinished-auction", name: "Unfinished auction", description: "Two-sided trade at a bar high or low", status: "NEEDS_TRADES", needs: TRADES }),
  tool({ id: "book-heatmap", name: "Book heatmap", description: "Resting size at every level, over time", status: "NEEDS_BOOK", needs: BOOK }),
  tool({ id: "dom-ladder", name: "DOM ladder", description: "Bid / ask size at each price level", status: "NEEDS_BOOK", needs: BOOK }),
  tool({ id: "funding-basis", name: "Funding & basis", description: "Settled 8h funding and perpetual − spot basis", status: "RESEARCH_DATA", needs: "Served as research data by GET /api/research/futures/{symbol} (OF2); not current market data", markets: Object.freeze(["futures"]) }),
  tool({ id: "open-interest", name: "Open interest", description: "Open contracts over time", status: "TO_BUILD", needs: "Open-interest history is not collected yet", markets: Object.freeze(["futures"]) }),
  tool({ id: "liquidation-map", name: "Liquidation map", description: "Where leveraged positions would be liquidated", status: "NEEDS_LIQUIDATIONS", needs: "A recorded liquidation stream (not collected)", markets: Object.freeze(["futures"]) }),
]);

// Status-bar readings that are not desk tools.
export const STATUS_READINESS = Object.freeze({
  "bar-delta": Object.freeze({ status: "NEEDS_TRADES", needs: TRADES }),
  cvd: Object.freeze({ status: "NEEDS_TRADES", needs: TRADES }),
  spread: Object.freeze({ status: "NEEDS_BOOK", needs: BOOK }),
  funding: Object.freeze({ status: "RESEARCH_DATA", needs: "GET /api/research/futures/{symbol} (research data)" }),
  basis: Object.freeze({ status: "RESEARCH_DATA", needs: "GET /api/research/futures/{symbol} (research data)" }),
});

export function readinessFor(id) {
  return READINESS.find((row) => row.id === id) ?? null;
}

export function badgeFor(status) {
  return READINESS_STATUSES[status]?.badge ?? status;
}

// Rows shown for a market, favourites first (in table order), then the rest.
export function toolsForMarket(market) {
  const rows = READINESS.filter((row) => row.markets.includes(market));
  return {
    favourites: rows.filter((row) => row.favourite),
    all: rows.filter((row) => !row.favourite),
  };
}
