// LV1 live order-flow view: owns the public live feed for the symbol and
// timeframe on screen. The charts (main and 3-panel) read its candles, book
// heatmap and footprint; this module draws the DOM ladder slot, the recent
// liquidations list and the live Volume delta / CVD indicators. Every panel says
// "Live view — not evidence". Off until the owner turns it on; nothing from
// here reaches the backend, the signal engine or the journal.
import { createLiveFeed, LIVE_LABEL, LIVE_STATUS } from "./live-feed.mjs";
import { topLevels } from "./live-book.mjs";

const BUY = "#4ade80";
const SELL = "#f87171";
const WINDOW_SECONDS = 180;

export function liveChipText(status, { retryInSeconds = null } = {}) {
  if (status === LIVE_STATUS.LIVE) return "● Live view: connected";
  if (status === LIVE_STATUS.CONNECTING || status === LIVE_STATUS.SYNCING) return "◐ Live view: connecting…";
  if (status === LIVE_STATUS.GAP) return "◐ Live view: GAP — re-syncing";
  return `○ Live view: DISCONNECTED${retryInSeconds !== null ? ` · retry in ${retryInSeconds}s` : ""}`;
}

export function liveStatusLine(state, now = Date.now()) {
  if (!state || state.status === LIVE_STATUS.OFF) return "DISCONNECTED · turn on the live view to draw";
  const since = state.connectedAt ? ` · since ${new Date(state.connectedAt).toISOString().slice(11, 19)} UTC` : "";
  if (state.status === LIVE_STATUS.LIVE) return `LIVE${since}`;
  if (state.status === LIVE_STATUS.GAP) return `GAP — order book re-syncing (${state.reason ?? "sequence break"}); nothing is drawn across the gap`;
  if (state.status === LIVE_STATUS.DISCONNECTED) {
    const wait = state.retryAt ? Math.max(0, Math.ceil((state.retryAt - now) / 1000)) : null;
    return `DISCONNECTED${state.reason ? ` (${state.reason})` : ""}${wait !== null ? ` · reconnecting in ${wait}s` : ""}`;
  }
  return state.status === LIVE_STATUS.SYNCING ? `SYNCING order book${since}` : "CONNECTING…";
}

export function mountLiveView({ document, createFeed = createLiveFeed, onStatus = () => {}, onFrame = () => {}, requestFrame = globalThis.requestAnimationFrame?.bind(globalThis) }) {
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  let enabled = false;
  let target = { market: null, symbol: null, interval: null, since: null };
  let feed = null;
  let framePending = false;
  let studies = [];

  const block = (kind, title) => {
    const root = node("div", undefined, `live-block live-${kind}`);
    root.dataset.live = kind;
    const head = node("p", undefined, "live-label");
    head.append(node("strong", LIVE_LABEL), " · ", node("span", "", "live-status"));
    head.querySelector(".live-status").dataset.liveStatus = "";
    root.append(head);
    if (title) root.append(node("p", title, "card-note"));
    return root;
  };
  const canvasBlock = (kind, title, height) => {
    const root = block(kind, title);
    const canvas = node("canvas", undefined, "live-canvas");
    canvas.height = height;
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `${title}. ${LIVE_LABEL}.`);
    root.append(canvas);
    return { root, canvas };
  };
  // #652 L3: what the map above actually is.
  const liquidations = block("liquidations", "Liquidation map: model estimate drawn from live candles since connect; forced-order dots are observed since connect; no history before connect (needs a recorder). Below: forced orders as they arrive.");
  const liquidationList = node("ol", undefined, "live-liquidations");
  liquidations.append(liquidationList);
  const ladder = block("ladder", null);
  const ladderTable = node("table", undefined, "live-ladder");
  ladderTable.setAttribute("aria-label", "Live DOM ladder: asks above, bids below");
  ladder.append(ladderTable);
  const studyBlock = canvasBlock("studies", "Live indicators", 150);
  const studyNote = node("p", "", "card-note");
  studyBlock.root.append(studyNote);

  const off = () => !enabled || !feed;
  const status = () => feed?.state ?? null;

  const sizeCanvas = (canvas) => {
    const width = Math.max(200, Math.round(canvas.clientWidth || canvas.parentElement?.clientWidth || 320));
    if (canvas.width !== width) canvas.width = width;
    const context = canvas.getContext?.("2d");
    if (context) context.clearRect(0, 0, canvas.width, canvas.height);
    return context;
  };

  const drawStudies = () => {
    const context = sizeCanvas(studyBlock.canvas);
    const state = feed?.state;
    if (!context || !state) return;
    const { width, height } = studyBlock.canvas;
    const lanes = studies.length;
    const laneHeight = height / Math.max(lanes, 1);
    const nowSecond = Math.floor((state.trades.at(-1)?.time ?? Date.now()) / 1000);
    studies.forEach((id, lane) => {
      const top = lane * laneHeight;
      context.fillStyle = "#cbd5e1";
      context.font = "11px system-ui, sans-serif";
      if (id === "live-delta") {
        const seconds = [...state.deltaSeconds].filter(([second]) => second > nowSecond - WINDOW_SECONDS);
        const largest = Math.max(...seconds.map(([, value]) => Math.abs(value)), 1e-12);
        const middle = top + laneHeight / 2;
        for (const [second, value] of seconds) {
          const x = ((second - (nowSecond - WINDOW_SECONDS)) / WINDOW_SECONDS) * width;
          const barHeight = (Math.abs(value) / largest) * (laneHeight / 2 - 8);
          context.fillStyle = value >= 0 ? BUY : SELL;
          context.fillRect(x, value >= 0 ? middle - barHeight : middle, Math.max(1, width / WINDOW_SECONDS - 1), barHeight);
        }
        context.fillStyle = "#cbd5e1";
        context.fillText("Volume delta per second (live view, not evidence)", 4, top + 12);
      } else {
        const points = state.cvdPoints.filter((point) => point.time >= (nowSecond - WINDOW_SECONDS) * 1000);
        if (points.length > 1) {
          const values = points.map((point) => point.value);
          const min = Math.min(...values, 0);
          const range = Math.max(...values, 0) - min || 1;
          context.strokeStyle = state.cvd >= 0 ? BUY : SELL;
          context.beginPath();
          points.forEach((point, index) => {
            const x = ((point.time / 1000 - (nowSecond - WINDOW_SECONDS)) / WINDOW_SECONDS) * width;
            const y = top + 16 + (laneHeight - 22) * (1 - (point.value - min) / range);
            (index ? context.lineTo : context.moveTo).call(context, x, y);
          });
          context.stroke();
        }
        context.fillStyle = "#cbd5e1";
        context.fillText(`CVD since connect ${state.cvd.toPrecision(6)} (live view, not evidence)`, 4, top + 12);
      }
    });
  };

  const renderLadder = () => {
    ladderTable.replaceChildren();
    const state = feed?.state;
    if (!state || state.book.status !== "LIVE") return;
    const { bids, asks } = topLevels(state.book, 12);
    const largest = Math.max(...[...bids, ...asks].map((level) => level.quantity), 1e-12);
    const head = node("tr");
    head.append(node("th", "Price"), node("th", "Size"));
    const body = node("tbody");
    const line = (level, side) => {
      const tr = node("tr", undefined, `ladder-${side}`);
      tr.style.setProperty("--depth", `${Math.round((level.quantity / largest) * 100)}%`);
      const price = node("td", level.exact.replace(/\.?0+$/, ""));
      price.title = `Exact: ${level.exact}`;
      tr.append(price, node("td", String(level.quantity)));
      return tr;
    };
    for (const level of [...asks].reverse()) body.append(line(level, "ask"));
    if (bids[0] && asks[0]) {
      const spread = node("tr", undefined, "ladder-spread");
      const cell = node("td", `Spread ${(asks[0].price - bids[0].price).toPrecision(6)}${state.markPrice ? ` · mark ${state.markPrice}` : ""}`);
      cell.colSpan = 2;
      spread.append(cell);
      body.append(spread);
    }
    for (const level of bids) body.append(line(level, "bid"));
    const thead = node("thead");
    thead.append(head);
    ladderTable.append(thead, body);
  };

  const renderLiquidations = () => {
    const state = feed?.state;
    liquidationList.replaceChildren(...(state?.liquidations ?? []).slice(0, 15).map((item) => {
      const li = node("li", `${new Date(item.time).toISOString().slice(11, 19)} UTC · ${item.side === "SELL" ? "long liquidated" : "short liquidated"} · ${item.quantity} @ ${item.price}`);
      li.dataset.side = item.side;
      return li;
    }));
    if (state && target.market === "futures" && !state.liquidations.length) liquidationList.append(node("li", "No forced orders since connect.", "card-note"));
    if (target.market !== "futures") liquidationList.append(node("li", "Forced orders are a USDⓈ-M stream: switch to Futures.", "card-note"));
  };

  const updateLabels = () => {
    const line = enabled ? liveStatusLine(status()) : liveStatusLine(null);
    for (const root of [liquidations, ladder, studyBlock.root]) {
      const span = root.querySelector(".live-status");
      span.textContent = line;
      root.dataset.status = enabled ? status()?.status ?? LIVE_STATUS.OFF : LIVE_STATUS.OFF;
    }
    studyNote.textContent = enabled ? "" : "Turn on the live view (toolbar chip) to draw Volume delta and CVD.";
    const state = status();
    const retry = state?.status === LIVE_STATUS.DISCONNECTED && state.retryAt ? Math.max(0, Math.ceil((state.retryAt - Date.now()) / 1000)) : null;
    const current = enabled ? state?.status ?? LIVE_STATUS.DISCONNECTED : LIVE_STATUS.OFF;
    const chip = document.getElementById("live-chip");
    if (chip) {
      chip.textContent = liveChipText(current, { retryInSeconds: retry });
      chip.dataset.state = current;
      chip.setAttribute("aria-pressed", String(enabled));
      chip.title = enabled
        ? "Public Binance streams for the symbol on screen. Display only — not evidence. Click to disconnect."
        : "Connect the live view: public Binance streams, no keys. Display only — not evidence.";
    }
    onStatus({ enabled, status: current });
  };

  const draw = () => {
    framePending = false;
    updateLabels();
    // Keep the reconnect countdown current while waiting for the next try.
    if (enabled && status()?.status === LIVE_STATUS.DISCONNECTED) setTimeout(schedule, 1000);
    if (off()) {
      sizeCanvas(studyBlock.canvas);
      ladderTable.replaceChildren();
      renderLiquidations();
      onFrame();
      return;
    }
    onFrame();
    if (studyBlock.root.isConnected && studies.length) drawStudies();
    if (ladder.isConnected) renderLadder();
    if (liquidations.isConnected) renderLiquidations();
  };
  let lastDraw = 0;
  const schedule = () => {
    if (framePending) return;
    framePending = true;
    const run = () => {
      const now = Date.now();
      if (now - lastDraw < 250) { setTimeout(run, 250 - (now - lastDraw)); return; }
      lastDraw = now;
      draw();
    };
    if (requestFrame) requestFrame(run); else setTimeout(run, 0);
  };

  document.getElementById("live-chip")?.addEventListener("click", () => {
    enabled = !enabled;
    restart();
  });

  const restart = () => {
    feed?.stop();
    feed = null;
    if (enabled && target.symbol && ["spot", "futures"].includes(target.market)) {
      feed = createFeed({ market: target.market, symbol: target.symbol, interval: target.interval, since: target.since, onChange: schedule });
      feed.start();
    }
    schedule();
  };

  return {
    // The symbol and market on screen; gold (research only) has no live view.
    // The symbol, market and timeframe on screen; since = last validated
    // close (ms) so live candles start after it. Gold has no live view.
    sync({ market, symbol, interval = null, since = null }) {
      if (market === target.market && symbol === target.symbol && interval === target.interval && since === target.since) return;
      const sameStream = market === target.market && symbol === target.symbol;
      target = { market, symbol, interval, since };
      // #613 F3: a layout or timeframe change keeps the running connection and
      // what it has drawn; only a symbol or market change reconnects.
      if (enabled && sameStream && feed?.setInterval) {
        feed.setInterval(interval, since);
        schedule();
        return;
      }
      if (enabled) restart();
    },
    target: () => ({ ...target }),
    // For the status bar: the forming candle, its delta since connect, CVD and spread.
    summary() {
      const state = enabled ? feed?.state : null;
      if (!state || state.status === LIVE_STATUS.OFF) return null;
      const candle = [...state.candles.values()].at(-1) ?? null;
      if (!candle) return null;
      const cells = state.footprint.get(candle.openTime);
      const delta = cells ? [...cells.values()].reduce((sum, cell) => sum + cell.ask - cell.bid, 0) : null;
      const { bids, asks } = state.book.status === "LIVE" ? topLevels(state.book, 1) : { bids: [], asks: [] };
      return { candle, delta, cvd: state.cvd, spread: bids[0] && asks[0] ? asks[0].price - bids[0].price : null };
    },
    setEnabled(value) {
      enabled = Boolean(value);
      restart();
    },
    enabled: () => enabled,
    available: () => ["spot", "futures"].includes(target.market) && Boolean(target.symbol),
    setStudies(ids) {
      studies = ids.filter((id) => ["live-delta", "live-cvd"].includes(id));
      schedule();
    },
    liquidationsBody: () => liquidations,
    ladderBody: () => ladder,
    studiesBody: () => studyBlock.root,
    redraw: schedule,
    state: () => (enabled ? status() : null),
  };
}
