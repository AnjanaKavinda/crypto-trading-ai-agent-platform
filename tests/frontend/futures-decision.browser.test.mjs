// #673 Futures decisions on Charts (C-107v3), in the browser. Every API
// response is SYNTHETIC (labelled; not market data or real results). No network
// is used; the only write routed is the journal POST, and only where a test routes it.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { createSnapshot } from "./spot-fixture.mjs";
import { futuresBody, futuresEntry, SHA } from "./futures-decision-fixture.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"], ["BNB-USDT-SPOT", "BNBUSDT"], ["SOL-USDT-SPOT", "SOLUSDT"], ["XRP-USDT-SPOT", "XRPUSDT"]];
const M = 60_000;

let server;
let origin;
let browser;
test.before(async () => {
  server = createServer(async (request, response) => {
    try {
      const raw = new URL(request.url, "http://localhost").pathname;
      const pathname = raw === "/" ? "/index.html" : raw;
      const path = resolve(root, "." + pathname);
      const rel = relative(root, path);
      if (rel.startsWith(".." + sep) || rel === "..") throw new Error("outside root");
      const body = await readFile(path);
      response.writeHead(200, { "Content-Type": { ".html": "text/html", ".mjs": "application/javascript", ".css": "text/css" }[extname(path)] ?? "application/octet-stream" });
      response.end(body);
    } catch { response.writeHead(404); response.end(); }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  origin = `http://127.0.0.1:${server.address().port}`;
  browser = quietAutoRefresh(await chromium.launch({ headless: true }));
});
test.after(async () => {
  await browser?.close();
  server?.close();
});

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, journal = null } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode, chosen]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", chosen);
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout, market]);
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push({ method: request.method(), path: url.pathname, search: url.search, body: request.postData() });
    if (url.pathname === "/api/research/decision-journal" && journal) return journal(request, url, (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) }), route);
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) {
      return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    }
    if (url.pathname.endsWith("/candles")) {
      const instrumentId = url.pathname.split("/").at(-2);
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count }));
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/forward/verdicts")) return json(verdicts);
    if (url.pathname.startsWith("/api/research/futures/") && futures) return futures(url, json);
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  // SYNTHETIC Binance public streams and REST.
  await page.routeWebSocket(/stream\.binance\.com/, (ws) => { sockets.push({ ws, url: ws.url() }); });
  // SYNTHETIC Spot and Futures REST (api. and fapi.binance.com): no network.
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => {
    const url = new URL(route.request().url());
    binance.push(url.pathname + url.search);
    const json = (body) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/klines")) {
      const interval = url.searchParams.get("interval");
      const ms = { "1m": M, "3m": 3 * M, "5m": 5 * M }[interval] ?? 4 * 3_600_000;
      const last = Math.floor(Date.now() / ms) * ms;
      return json(Array.from({ length: 20 }, (_, i) => {
        const t = last - (19 - i) * ms;
        const open = 100 + i * 0.1;
        return [t, String(open), String(open + 0.5), String(open - 0.5), String(open + 0.2), "3", t + ms - 1];
      }));
    }
    return json({ lastUpdateId: 100, bids: [["99.5", "2"]], asks: [["100.5", "3"]] });
  });
  await page.goto(`${origin}/${hash}`);
  return { page, requests, sockets, binance };
}

const posts = (requests) => requests.filter((request) => request.method === "POST");
async function openFuturesDecision(options = {}) {
  const reads = [];
  const futures = options.futures ?? ((url, json) => { reads.push(url.pathname + url.search); return json(futuresBody({ interval: url.searchParams.get("interval") })); });
  const desk = await openDesk({ market: "futures", futures, ...options });
  await desk.page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 30);
  await desk.page.locator("#of-tab-decision").click();
  await desk.page.locator("#decision-body .futures-decision").waitFor();
  return { ...desk, reads };
}
const save = async (page, action, direction) => {
  const form = page.locator("#decision-body .futures-decision");
  await form.locator(`.decision-choice [data-action="${action}"]`).click();
  if (direction) await form.locator(`.decision-direction [data-direction="${direction}"]`).click();
  await form.locator("textarea").fill("SYNTHETIC note");
  await form.getByRole("button", { name: "Save declaration" }).click();
  return form;
};

test("#673 F1: Futures 'Record my decision' records the served research files (viewed_files), symbol, interval and window; LONG/SHORT only on a trade intent; exactly one POST; the saved entry shows its direction", async () => {
  const { page, requests } = await openFuturesDecision({ journal: (request, url, json) => json(futuresEntry(JSON.parse(request.postData())), 201) });
  try {
    const form = page.locator("#decision-body .futures-decision");
    assert.match(await page.locator("#decision-note").innerText(), /^For BTCUSDT perpetual · 4h · research data \(not current market data\)\.$/);
    const body = futuresBody();
    const at = (iso) => iso.slice(0, 16).replace("T", " ");
    assert.equal(await form.locator(".futures-records").innerText(), `Your decision records the research data up to ${at(body.window.end)} UTC (fetched ${at(body.provenance[2].fetched_at)}). Live candles after it are shown for context only and are not recorded.`, "verbatim");
    assert.match(await form.locator(".futures-age").innerText(), new RegExp(`^Research data age \\(as served\\): last close ${at(body.window.end)} UTC · klines fetched .* · premium fetched .* · funding fetched .*`));
    assert.equal(await form.locator(".decision-direction").isVisible(), false, "no direction before a trade intent");
    await form.locator('.decision-choice [data-action="EXTERNAL_TRADE_INTENT"]').click();
    assert.deepEqual(await form.locator(".decision-direction button").allInnerTexts(), ["Long", "Short"]);
    await form.getByRole("button", { name: "Save declaration" }).click();
    assert.equal(await form.locator("[role=status]").innerText(), "Choose Long or Short for a trade intent.");
    assert.equal(posts(requests).length, 0, "nothing sent without a direction");
    await save(page, "EXTERNAL_TRADE_INTENT", "SHORT");
    await page.waitForFunction(() => /^Saved unverified research declaration/.test(document.querySelector("#decision-body .futures-decision [role=status]")?.textContent ?? ""));
    const sent = posts(requests);
    assert.equal(sent.length, 1, "exactly one POST");
    const request = JSON.parse(sent[0].body);
    assert.deepEqual(Object.keys(request).sort(), ["correction_reason", "declared_action", "declared_at", "direction", "interval", "limit", "market", "note", "request_id", "supersedes", "symbol", "viewed_files"]);
    assert.deepEqual({ ...request, request_id: "-", declared_at: "-" }, { request_id: "-", market: "usdm", symbol: "BTCUSDT", interval: "4h", limit: 500, viewed_files: SHA,
      declared_action: "EXTERNAL_TRADE_INTENT", direction: "SHORT", declared_at: "-", note: "SYNTHETIC note", supersedes: null, correction_reason: null });
    const saved = await page.locator("#decision-body .panel").first().innerText();
    assert.match(saved, /Direction: SHORT/);
    assert.match(saved, /Market: Futures \(USD-M\) · BTCUSDT perpetual · 4h · 30 candles/);
    assert.match(saved, /no qualification, approval or execution authority/);
  } finally {
    await page.close();
  }
});

for (const code of ["JOURNAL_FUTURES_DATA_STALE", "JOURNAL_FUTURES_DATA_CHANGED"]) {
  test(`#673 F2: ${code}: the API's code and reason, nothing saved, no retry; 'Read again' re-reads the Futures data and offers a new form`, async () => {
    const { page, requests, reads } = await openFuturesDecision({ journal: (request, url, json) => json({ code, title: "Research journal request rejected", detail: "SYNTHETIC detail." }, 422) });
    try {
      const form = await save(page, "ABSTAIN");
      await form.getByRole("button", { name: "Read again" }).waitFor();
      assert.equal(await form.locator("[role=status]").innerText(), `Not saved. API: Research journal request rejected — SYNTHETIC detail. [${code}]`);
      assert.equal(await form.getByRole("button", { name: /Save declaration|Retry/ }).isVisible(), false, "no retry of the same request");
      assert.doesNotMatch(await page.locator("#decision-body").innerText(), /Saved unverified/);
      assert.equal(JSON.parse(posts(requests)[0].body).direction, null, "ABSTAIN sends no direction");
      const before = reads.filter((path) => /limit=500/.test(path)).length;
      await form.getByRole("button", { name: "Read again" }).click();
      await page.waitForFunction((n) => document.querySelector("#decision-body .futures-decision [role=status]")?.textContent === "", null);
      assert.ok(reads.filter((path) => /limit=500/.test(path)).length > before, "the Futures data is read again from the API");
      assert.equal(await page.locator("#decision-body .futures-decision").getByRole("button", { name: "Save declaration" }).isVisible(), true, "a fresh form");
      assert.equal(posts(requests).length, 1);
    } finally {
      await page.close();
    }
  });
}

test("#673 F3: a lost reply or an invalid entry is 'not confirmed', never 'Saved'; the retry sends the identical request (same key)", async () => {
  let calls = 0;
  const { page, requests } = await openFuturesDecision({ journal: (request, url, json, route) => {
    calls += 1;
    if (calls === 1) return route.abort("failed");
    return json(futuresEntry(JSON.parse(request.postData()), { changes: { execution_authorized: true } }), 201);
  } });
  try {
    const form = await save(page, "EXTERNAL_TRADE_INTENT", "LONG");
    await page.waitForFunction(() => /^Not confirmed:/.test(document.querySelector("#decision-body .futures-decision [role=status]")?.textContent ?? ""));
    assert.match(await form.locator("[role=status]").innerText(), /^Not confirmed: Journal save\/read is unconfirmed/);
    await form.getByRole("button", { name: "Retry identical declaration" }).click();
    await page.waitForFunction(() => /^Not confirmed: Invalid journal response/.test(document.querySelector("#decision-body .futures-decision [role=status]")?.textContent ?? ""));
    const sent = posts(requests).map((request) => JSON.parse(request.body));
    assert.equal(sent.length, 2, "one POST per confirmed save");
    assert.deepEqual(sent[1], sent[0], "the identical request, same request key");
    assert.doesNotMatch(await page.locator("#decision-body").innerText(), /Saved unverified/);
  } finally {
    await page.close();
  }
});

test("#673 F4: Spot offers no SHORT; the API's JOURNAL_SPOT_SHORT_REFUSED is shown with its code if it ever comes back", async () => {
  const { page, requests } = await openDesk({ journal: (request, url, json) => json({ code: "JOURNAL_SPOT_SHORT_REFUSED", title: "Research journal request rejected", detail: "SYNTHETIC detail." }, 422) });
  try {
    // The desk wires its tabs with the chart: open the tab once the chart is drawn.
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length > 0);
    await page.locator("#of-tab-decision").click();
    await page.waitForFunction(() => document.querySelector("#of-tab-decision")?.getAttribute("aria-selected") === "true");
    await page.locator("#decision-body .decision-choice").waitFor();
    assert.equal(await page.locator("#decision-body").getByRole("button", { name: /short/i }).count(), 0, "no SHORT on Spot");
    assert.equal(await page.locator("#decision-body .decision-direction").count(), 0);
    await page.locator('#decision-body .decision-choice [data-action="EXTERNAL_TRADE_INTENT"]').click();
    await page.locator("#decision-body").getByRole("button", { name: "Save declaration" }).click();
    await page.waitForFunction(() => /JOURNAL_SPOT_SHORT_REFUSED/.test(document.querySelector("#decision-body form [role=status]")?.textContent ?? ""));
    assert.match(await page.locator("#decision-body form [role=status]").innerText(), /API: Research journal request rejected — SYNTHETIC detail\. \[JOURNAL_SPOT_SHORT_REFUSED\]$/);
    assert.equal(JSON.parse(posts(requests)[0].body).direction, undefined, "Spot sends no direction");
  } finally {
    await page.close();
  }
});

test("#673 F5: the journal history shows Futures entries with their direction and files; a non-conforming one fails the read closed", async () => {
  let entries = [];
  const { page } = await openFuturesDecision({ journal: (request, url, json) => json({ items: entries, next_cursor: null }) });
  try {
    const at = new Date().toISOString();
    const base = { symbol: "BTCUSDT", interval: "4h", viewed_files: { ...SHA }, declared_at: at, note: "" };
    entries = [futuresEntry({ ...base, request_id: "11111111-2222-4333-8444-555555555555", declared_action: "EXTERNAL_TRADE_INTENT", direction: "LONG" }),
      futuresEntry({ ...base, request_id: "66666666-7777-4888-8999-000000000000", declared_action: "ABSTAIN", direction: null })];
    await page.locator("#decision-body").getByRole("button", { name: "Read declaration history" }).click();
    await page.waitForFunction(() => /Stored declarations/.test(document.querySelector("#decision-body")?.textContent ?? ""));
    const text = await page.locator("#decision-body").innerText();
    assert.match(text, /User declaration: EXTERNAL_TRADE_INTENT[\s\S]*Direction: LONG/);
    assert.match(text, /User declaration: ABSTAIN[\s\S]*Direction: None \(ABSTAIN\)/);
    assert.match(text, /Files: funding 3{64} \(fetched/);
    assert.equal(await page.locator("#decision-body").getByRole("button", { name: "Append correction" }).count(), 0, "no correction offered for a Futures entry");
    entries = [{ ...entries[0], approval_authorized: true }];
    await page.locator("#decision-body").getByRole("button", { name: "Read declaration history" }).click();
    await page.waitForFunction(() => /Invalid journal response/.test(document.querySelector("#decision-body")?.textContent ?? ""));
  } finally {
    await page.close();
  }
});
