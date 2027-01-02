// The Practice signals panel in a real browser for the tests of the signal pages and of the paper signals on the chart (#516).
// Every answer and candle is SYNTHETIC and routed; no network.
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { AUTHORITY, NOW } from "./signal-lists-fixture.mjs";
import { futuresBody, paperPages, practicePages, vtPages } from "./signal-pages-fixture.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

const { chromium } = createRequire(new URL("../../apps/web/package.json", import.meta.url))("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
let server;
let origin;
let browser;
export async function start() {
  server = createServer(async (request, response) => {
    try {
      const raw = new URL(request.url, "http://localhost").pathname;
      const path = resolve(root, `.${raw === "/" ? "/index.html" : raw}`);
      const body = await readFile(path);
      response.writeHead(200, { "Content-Type": { ".html": "text/html", ".mjs": "application/javascript", ".css": "text/css" }[extname(path)] ?? "application/octet-stream" });
      response.end(body);
    } catch { response.writeHead(404); response.end(); }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  origin = `http://127.0.0.1:${server.address().port}`;
  browser = quietAutoRefresh(await chromium.launch({ headless: true }));
}
export async function stop() { await browser?.close(); server?.close(); }

// SYNTHETIC full detail of the practice signal P(2), with long prices.
const detail = (item) => (item.setup === "S4" ? item : { ...item, plan: { ...item.plan, entry: "180.123456", stop: "177.5", target: "185.25", levels_in_the_way: [{ name: "prior_day_high", price: "183.987654" }] },
  inputs: { candles: futuresBody(item.coin, item.timeframe).perp_candles.filter((one) => Date.parse(one.close_time) < Date.parse(item.candle_close_time)).slice(-60) },
  words: { what_is_happening: "SYNTHETIC words.", entry: "SYNTHETIC", stop: "SYNTHETIC", target: "SYNTHETIC", cancelled_if: "SYNTHETIC" }, strength: { parts: {} }, sizing: null });

// `flow`: the order-flow list's answer (null: not started); `filter`: more of the panel's filter; `visible`: the chart's indicators.
// `candles`: (coin, interval) -> body, in place of the usual wave; `chartShow`: the Show choice; `boxes`: practice boxes on; `now`: the page's time; `before`: more to do with the page before it is opened.
// `tab`: the tab it opens with; only Charts waits for the panel.
// `records`: (rules version) -> the track record's answer, null: not read; without it an empty one.
// `events`: (name, url) -> the answer of an events route (none: not served).
export async function openPanel({ paper = paperPages(), vt = vtPages(), moved = {}, width = 1440, futures = true, save = null, show = "ALL", keyLevels = null, candles = null, chartShow = null, boxes = false, practice = practicePages(), now = NOW, height = 1000, flow = null, filter = {}, visible = null, before = null, events = null, tab = "charts", records = null } = {}) {
  const page = await browser.newPage({ viewport: { width, height } });
  page.setDefaultTimeout(15_000);
  const api = { paper, vt, flow, futures, save, practice, records, wait: null, change: (body) => body };
  const errors = [];
  const posts = [];
  const reads = [];
  await page.clock.install({ time: now });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((filter) => {
    localStorage.setItem("spot-research.desk-market.v1", "futures");
    localStorage.setItem("spot-research.practice-signals.v1", filter);
  }, JSON.stringify({ filter: { show, ...filter }, ...(boxes ? { boxes: true } : {}) }));
  if (chartShow) await page.addInitScript((value) => localStorage.setItem("spot-research.chart-show.v1", value), chartShow);
  if (visible) await page.addInitScript((names) => localStorage.setItem("spot-research.desk-preferences.v1", JSON.stringify({ mode: "pro", visible: names, volume: false, signals: false })), visible);
  if (keyLevels && !visible) await page.addInitScript(() => localStorage.setItem("spot-research.desk-preferences.v1", JSON.stringify({ mode: "pro", visible: ["key-levels"], volume: false, signals: false })));
  await before?.(page);
  await page.route(/^https?:\/\/(?!127\.0\.0\.1)/, (route) => route.abort());
  await page.routeWebSocket(/.*/, () => {});
  await page.route(`${API}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers, body: JSON.stringify(body) });
    const at = url.pathname.replace("/api/research/", "");
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (request.method() === "POST") { posts.push([at, request.postDataJSON()]); return json(...api.save(request.postDataJSON())); }
    if (at === "hand-paper-record/desk") return json(api.paper);
    if (at === "vt-ema-paper-record") return json(api.vt);
    if (at === "readiness" && api.flow) return json({ served_intervals: { spot: ["15m", "1h", "4h", "1d"] } });
    if (at === "order-flow-paper" && api.flow) return json({ ...api.flow, feed: { ...api.flow.feed, as_of: await page.evaluate(() => Date.now()).catch(() => now) } });
    if (at === "practice-signals/watching") return json({ authority: AUTHORITY, label: "SYNTHETIC", note: "", as_of: "2027-01-12T08:00:00Z", stale: false, unavailable: {}, items: [] });
    if (at === "practice-signals/track-record" && api.records) { const body = api.records(url.searchParams.get("rules_version") ?? "practice-signals-v2"); return body ? json(body) : json({ code: "SYNTHETIC_UNAVAILABLE" }, 503); }
    if (at === "practice-signals/track-record") return json({ authority: AUTHORITY, by_setup: [], by_stars: [], notes: [] });
    if (at === "practice-signals") return json(api.practice);
    if (at === "practice-signals/levels") return keyLevels ? json(keyLevels) : json({ code: "SYNTHETIC_NOT_FOUND" }, 404);
    if (at.startsWith("practice-signals/")) return json({ authority: AUTHORITY, signal: detail(practice.items.find((one) => at.endsWith(one.signal_id))) });
    if (at.startsWith("events/") && events?.(at.slice(7), url)) return json(events(at.slice(7), url));
    const coin = /futures\/([A-Z]+USDT)$/.exec(url.pathname)?.[1];
    if (coin) await api.wait;
    if (coin && api.futures) { reads.push(`${coin} ${url.searchParams.get("interval")}`); return json(api.change(candles?.(coin, url.searchParams.get("interval")) ?? futuresBody(coin, url.searchParams.get("interval"), coin === "BTCUSDT" ? moved : {}))); }
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    return json({ code: "SYNTHETIC_NOT_FOUND" }, 404);
  });
  await page.goto(`${origin}/#${tab}`);
  if (tab !== "charts") return { page, api, errors, posts, reads };
  await page.locator("#practice-signals .ps-grid").waitFor({ state: "attached" });
  await page.locator("#of-tab-practice").click();
  await page.waitForFunction(() => { const line = document.querySelector("[data-control=practice-count]"); return line && !/being read/.test(line.textContent); });
  return { page, api, errors, posts, reads };
}
