// LV1 live order-flow view: draws the public live feed for the symbol on
// screen into the 3-panel layout (Book heatmap, Footprint → trade bubbles and
// CVD since connect, Liquidation map → recent liquidations), the DOM ladder
// slot and the live Volume delta / CVD indicators. Every panel says
// "Live view — not evidence". Off until the owner turns it on; nothing from
// here reaches the backend, the signal engine or the journal.
import { createLiveFeed, LIVE_LABEL, LIVE_STATUS } from "./live-feed.mjs";
import { topLevels } from "./live-book.mjs";

const BUY = "#4ade80";
const SELL = "#f87171";
const BID = [56, 189, 248];
const ASK = [251, 146, 60];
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

export function mountLiveView({ document, createFeed = createLiveFeed, onStatus = () => {}, requestFrame = globalThis.requestAnimationFrame?.bind(globalThis) }) {
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  let enabled = false;
  let target = { market: null, symbol: null };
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
  const heatmap = canvasBlock("heatmap", "Resting bid and ask size at each price since connect (brighter = larger)", 240);
  const bubbles = canvasBlock("trades", "Trade bubbles (size = quantity, green buy / red sell) and CVD since connect, last 3 minutes", 240);
  const liquidations = block("liquidations", "Liquidation map — model estimate: not built (needs a recorded liquidation stream). Below: forced orders as they arrive.");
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

  const drawHeatmap = () => {
    const context = sizeCanvas(heatmap.canvas);
    const columns = feed?.state.heatmap ?? [];
    if (!context || !columns.length) return;
    const last = columns.at(-1);
    const prices = [...last.bids, ...last.asks].map((level) => level.price);
    if (!prices.length) return;
    const low = Math.min(...prices);
    const high = Math.max(...prices);
    const span = high - low || 1;
    const { width, height } = heatmap.canvas;
    const columnWidth = width / Math.max(columns.length, 60);
    const largest = Math.max(...columns.flatMap((column) => [...column.bids, ...column.asks].map((level) => level.quantity)), 1e-12);
    const y = (price) => height - ((price - low) / span) * height;
    columns.forEach((column, index) => {
      const x = width - (columns.length - index) * columnWidth;
      for (const [levels, rgb] of [[column.bids, BID], [column.asks, ASK]]) {
        for (const level of levels) {
          if (level.price < low || level.price > high) continue;
          const alpha = Math.min(1, 0.08 + Math.log1p(level.quantity) / Math.log1p(largest));
          context.fillStyle = `rgba(${rgb.join(",")},${alpha.toFixed(3)})`;
          context.fillRect(x, y(level.price) - 1, Math.ceil(columnWidth), 2);
        }
      }
      const bestBid = column.bids[0]?.price;
      const bestAsk = column.asks[0]?.price;
      if (bestBid && bestAsk) {
        context.fillStyle = "#e2e8f0";
        context.fillRect(x, y((bestBid + bestAsk) / 2), Math.ceil(columnWidth), 1);
      }
    });
    context.fillStyle = "#cbd5e1";
    context.font = "11px system-ui, sans-serif";
    context.fillText(String(high), 4, 12);
    context.fillText(String(low), 4, height - 4);
  };

  const drawBubbles = () => {
    const context = sizeCanvas(bubbles.canvas);
    const state = feed?.state;
    if (!context || !state?.trades.length) return;
    const end = state.trades.at(-1).time;
    const start = end - WINDOW_SECONDS * 1000;
    const trades = state.trades.filter((trade) => trade.time >= start);
    const { width, height } = bubbles.canvas;
    const priceHeight = height * 0.68;
    const low = Math.min(...trades.map((trade) => trade.price));
    const high = Math.max(...trades.map((trade) => trade.price));
    const span = high - low || 1;
    const largest = Math.max(...trades.map((trade) => trade.quantity));
    const x = (time) => ((time - start) / (end - start || 1)) * (width - 8) + 4;
    const shown = trades.length > 800 ? [...trades].sort((a, b) => b.quantity - a.quantity).slice(0, 800) : trades;
    for (const trade of shown) {
      const radius = Math.max(1.5, Math.sqrt(trade.quantity / largest) * 14);
      context.beginPath();
      context.arc(x(trade.time), 6 + (priceHeight - 12) * (1 - (trade.price - low) / span), radius, 0, Math.PI * 2);
      context.fillStyle = trade.side === "buy" ? "rgba(74,222,128,0.45)" : "rgba(248,113,113,0.45)";
      context.fill();
    }
    const cvd = state.cvdPoints.filter((point) => point.time >= start);
    if (cvd.length > 1) {
      const values = cvd.map((point) => point.value);
      const min = Math.min(...values, 0);
      const max = Math.max(...values, 0);
      const range = max - min || 1;
      const top = priceHeight + 8;
      const strip = height - top - 4;
      const yOf = (value) => top + strip * (1 - (value - min) / range);
      context.strokeStyle = "rgba(148,163,184,0.4)";
      context.beginPath();
      context.moveTo(0, yOf(0));
      context.lineTo(width, yOf(0));
      context.stroke();
      context.strokeStyle = state.cvd >= 0 ? BUY : SELL;
      context.beginPath();
      cvd.forEach((point, index) => (index ? context.lineTo : context.moveTo).call(context, x(point.time), yOf(point.value)));
      context.stroke();
      context.fillStyle = "#cbd5e1";
      context.font = "11px system-ui, sans-serif";
      context.fillText(`CVD since connect ${state.cvd >= 0 ? "+" : ""}${state.cvd.toPrecision(6)} ${state.symbol.replace(/USDT$/, "")}`, 4, top + 11);
    }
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
    for (const root of [heatmap.root, bubbles.root, liquidations, ladder, studyBlock.root]) {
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
      for (const canvas of [heatmap.canvas, bubbles.canvas, studyBlock.canvas]) sizeCanvas(canvas);
      ladderTable.replaceChildren();
      renderLiquidations();
      return;
    }
    if (heatmap.root.isConnected) drawHeatmap();
    if (bubbles.root.isConnected) drawBubbles();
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
      feed = createFeed({ market: target.market, symbol: target.symbol, onChange: schedule });
      feed.start();
    }
    schedule();
  };

  return {
    // The symbol and market on screen; gold (research only) has no live view.
    sync({ market, symbol }) {
      if (market === target.market && symbol === target.symbol) return;
      target = { market, symbol };
      if (enabled) restart();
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
    panelBody(panelId) {
      return ({ heatmap: heatmap.root, footprint: bubbles.root, liquidation: liquidations })[panelId] ?? null;
    },
    ladderBody: () => ladder,
    studiesBody: () => studyBlock.root,
    redraw: schedule,
    state: () => (enabled ? status() : null),
  };
}
