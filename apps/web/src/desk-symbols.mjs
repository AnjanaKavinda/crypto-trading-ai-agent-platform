// Symbol picker state (UF1). Lists ONLY symbols with validated data: the five
// approved Spot pairs, their USDⓈ-M perpetuals (validated research data) and
// PAXGUSDT (research only). Last price and 24h change come only from the
// latest stored snapshot; a venue without a data API says so instead.
import { displayDecimals, formatDisplayNumber } from "./chart-interaction.mjs";
import { change24h } from "./today-state.mjs";

export const SYMBOL_VENUES = Object.freeze([
  Object.freeze({ id: "spot", label: "Binance Spot", market: "spot" }),
  Object.freeze({ id: "perp", label: "Binance USDⓈ-M Perp", market: "futures" }),
  Object.freeze({ id: "gold", label: "Gold", market: "gold" }),
]);

// #652 F1: the perpetuals are served by the OF2 research API (not current market data).
export const PERP_NOTE = "Research data (OF2 API), not current market data";
// #713: PAXG is charted from the gold-study files (fixed snapshots, research
// only); the XAUUSDT perpetual from OF2 (the daily XAU forward check's files).
export const GOLD_NOTE = "Research only — fixed gold-study files (GET /api/research/gold), not live data";
export const XAU_NOTE = "Binance gold perpetual, 24/7, funding — not broker spot XAU/USD";

const base = (symbol) => String(symbol).replace(/USDT$/, "");

// spotSymbols: [{ instrument_id, symbol }] from /symbols; watch: readWatchlist() entries;
// deskPerps: deskPerpsView() of GET /api/research/futures/desk-perps (#762), or null.
export function symbolRows({ spotSymbols = [], watch = null, deskPerps = null } = {}) {
  const spot = spotSymbols.map((item) => {
    const entry = watch?.find((candidate) => candidate.symbol === item.symbol) ?? null;
    const change = entry?.snapshot ? change24h(entry.snapshot) : null;
    return {
      key: item.instrument_id,
      venue: "spot",
      market: "spot",
      instrumentId: item.instrument_id,
      symbol: item.symbol,
      pair: `${base(item.symbol)}/USDT`,
      venueLabel: "BINANCE SPOT",
      status: "Approved",
      price: entry?.row ? formatDisplayNumber(entry.row.close, displayDecimals(entry.row.close)) : null,
      exactPrice: entry?.row ? `${entry.row.close} ${entry.row.priceUnit}` : null,
      change: change?.text ?? null,
      direction: change?.direction ?? null,
      note: entry?.error ?? (entry?.row && entry.row.quality !== "VALID" ? `Data ${entry.row.quality}` : null),
    };
  });
  const perps = spotSymbols.map((item) => ({
    key: `${base(item.symbol)}-USDT-PERP`,
    venue: "perp",
    market: "futures",
    instrumentId: item.instrument_id,
    symbol: `${item.symbol}`,
    pair: `${base(item.symbol)}-USDT PERP`,
    venueLabel: "BINANCE USDⓈ-M",
    status: "Research data",
    price: null, exactPrice: null, change: null, direction: null,
    note: PERP_NOTE,
  }));
  // #762: the validated added perpetuals, after today's rows, shaped like the XAUUSDT row
  // (no Spot instrument). Hidden ones are not listed anywhere.
  const taken = new Set(perps.map((row) => row.key));
  const added = (deskPerps?.instruments ?? []).map((item) => ({
    key: `${base(item.symbol)}-USDT-PERP`,
    venue: "perp",
    market: "futures",
    instrumentId: null,
    symbol: item.symbol,
    pair: `${base(item.symbol)}-USDT PERP`,
    venueLabel: "BINANCE USDⓈ-M",
    status: "Research data",
    price: null, exactPrice: null, change: null, direction: null,
    note: PERP_NOTE,
  })).filter((row) => !taken.has(row.key));
  const gold = [{
    key: "XAU-USDT-PERP",
    venue: "gold",
    market: "futures",
    instrumentId: null,
    symbol: "XAUUSDT",
    pair: "XAU-USDT PERP",
    venueLabel: "BINANCE USDⓈ-M",
    status: "Research data",
    price: null, exactPrice: null, change: null, direction: null,
    note: `${XAU_NOTE}. ${PERP_NOTE}`,
  }, {
    key: "PAXG-USDT-SPOT",
    venue: "gold",
    market: "gold",
    instrumentId: "PAXG-USDT-SPOT",
    symbol: "PAXGUSDT",
    pair: "PAXG/USDT",
    venueLabel: "BINANCE SPOT",
    status: "Research only",
    price: null, exactPrice: null, change: null, direction: null,
    note: GOLD_NOTE,
  }];
  return [...spot, ...perps, ...added, ...gold];
}

const normalise = (text) => String(text ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "");

// Rows of one venue tab that match the search text (pair or symbol, ignoring "/", "-" and case).
export function filterRows(rows, venue, query = "") {
  const wanted = normalise(query);
  return rows.filter((row) => row.venue === venue &&
    (!wanted || normalise(row.pair).includes(wanted) || normalise(row.symbol).includes(wanted)));
}

export function venueForMarket(market) {
  return SYMBOL_VENUES.find((venue) => venue.market === market)?.id ?? "spot";
}

// Toolbar label for the current selection.
export function symbolButtonLabel(market, symbol) {
  if (market === "gold") return "PAXG/USDT";
  if (!symbol) return "Symbol";
  return market === "futures" ? `${base(symbol)}USDT PERP` : `${base(symbol)}/USDT`;
}
