// LV1 order-book sync for the live view (display only, never evidence).
// Binance's documented procedure: buffer depth diffs, take a REST snapshot,
// drop diffs it already covers, then apply diffs only while their sequence
// numbers chain exactly. Any break is a GAP: the book is cleared and must be
// re-synced from a new snapshot. A book is never patched across a gap.
//   Spot:     first diff U <= lastUpdateId + 1 <= u; then U === previous u + 1.
//   USDⓈ-M:   first diff U <= lastUpdateId <= u;     then pu === previous u.
// No network or DOM here.

export const BOOK_STATUS = Object.freeze({ SYNCING: "SYNCING", LIVE: "LIVE", GAP: "GAP" });
const MAX_BUFFER = 5000;

export function createBook(market) {
  return { market: market === "futures" ? "futures" : "spot", status: BOOK_STATUS.SYNCING, lastUpdateId: null,
    previousFinal: null, bids: new Map(), asks: new Map(), buffer: [], gaps: 0, reason: null };
}

function applyLevels(side, levels) {
  for (const [price, quantity] of levels) {
    if (Number(quantity) === 0) side.delete(price);
    else side.set(price, quantity);
  }
}

function gap(book, reason) {
  book.status = BOOK_STATUS.GAP;
  book.reason = reason;
  book.gaps += 1;
  book.bids.clear();
  book.asks.clear();
  book.buffer = [];
  book.lastUpdateId = null;
  book.previousFinal = null;
  return book.status;
}

// Start over after a GAP or a reconnect: buffer diffs until a new snapshot.
export function resetBook(book) {
  book.status = BOOK_STATUS.SYNCING;
  book.reason = null;
  book.bids.clear();
  book.asks.clear();
  book.buffer = [];
  book.lastUpdateId = null;
  book.previousFinal = null;
  return book;
}

function applyDiff(book, event) {
  const first = book.previousFinal === null;
  if (book.market === "futures") {
    if (event.u < book.lastUpdateId) return book.status;
    if (first) {
      if (!(event.U <= book.lastUpdateId && event.u >= book.lastUpdateId)) return gap(book, "first update does not cover the snapshot");
    } else if (event.pu !== book.previousFinal) {
      return gap(book, `sequence break: pu ${event.pu} ≠ previous u ${book.previousFinal}`);
    }
  } else {
    if (event.u <= book.lastUpdateId) return book.status;
    if (first) {
      if (!(event.U <= book.lastUpdateId + 1 && event.u >= book.lastUpdateId + 1)) return gap(book, "first update does not follow the snapshot");
    } else if (event.U !== book.previousFinal + 1) {
      return gap(book, `sequence break: U ${event.U} ≠ previous u + 1 (${book.previousFinal + 1})`);
    }
  }
  applyLevels(book.bids, event.b ?? []);
  applyLevels(book.asks, event.a ?? []);
  book.previousFinal = event.u;
  book.status = BOOK_STATUS.LIVE;
  return book.status;
}

// A depth diff from the stream (fields U, u, pu, b, a).
export function bookDiff(book, event) {
  if (!Number.isInteger(event?.U) || !Number.isInteger(event?.u)) return book.status;
  if (book.status === BOOK_STATUS.GAP) return book.status;
  if (book.lastUpdateId === null) {
    book.buffer.push(event);
    if (book.buffer.length > MAX_BUFFER) book.buffer.shift();
    return book.status;
  }
  return applyDiff(book, event);
}

// The REST depth snapshot: replaces the book, then replays buffered diffs.
export function bookSnapshot(book, snapshot) {
  if (!Number.isInteger(snapshot?.lastUpdateId)) return gap(book, "snapshot without lastUpdateId");
  book.bids = new Map();
  book.asks = new Map();
  applyLevels(book.bids, snapshot.bids ?? []);
  applyLevels(book.asks, snapshot.asks ?? []);
  book.lastUpdateId = snapshot.lastUpdateId;
  book.previousFinal = null;
  book.status = BOOK_STATUS.SYNCING;
  const buffered = book.buffer;
  book.buffer = [];
  for (const event of buffered) {
    if (applyDiff(book, event) === BOOK_STATUS.GAP) return book.status;
  }
  return book.status;
}

// Best levels for drawing: bids high→low, asks low→high, as numbers.
export function topLevels(book, depth = 20) {
  const side = (map, direction) => [...map].map(([price, quantity]) => ({ price: Number(price), quantity: Number(quantity), exact: price }))
    .sort((a, b) => direction * (a.price - b.price)).slice(0, depth);
  return { bids: side(book.bids, -1), asks: side(book.asks, 1) };
}
