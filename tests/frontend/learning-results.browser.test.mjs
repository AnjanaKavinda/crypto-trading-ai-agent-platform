// #672 UI Bundle 12: learning screens in My results, in the browser. Every
// API response below is SYNTHETIC (labelled; not market data or real
// results). No network is used and nothing but GET is allowed through.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";

let server;
let origin;
let browser;
test.before(async () => {
  server = createServer(async (request, response) => {
    try {
      const raw = new URL(request.url, "http://localhost").pathname;
      const path = resolve(root, "." + (raw === "/" ? "/index.html" : raw));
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

import { ENTRY, ID, journal, links, outcomes, score, scoreboard } from "./learning-fixture.mjs";

async function openResults({ routes = {}, width = 1440 } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  await page.addInitScript(() => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", "spot");
    localStorage.setItem("spot-research.auto-refresh.v1", "off");
    sessionStorage.setItem("seeded", "1");
  });
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push({ method: request.method(), path: url.pathname });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (request.method() !== "GET") return json({ code: "TEST_WRITE_REFUSED" }, 405);
    for (const [pattern, reply] of Object.entries(routes)) if (url.pathname.endsWith(pattern)) return reply(json, url);
    if (url.pathname.endsWith("/owner-outcomes/score")) return json(score);
    if (url.pathname.endsWith("/signal-outcomes/scoreboard")) return json(scoreboard());
    if (url.pathname.endsWith("/signal-outcomes")) return json(outcomes());
    if (url.pathname.endsWith("/signal-links")) return json({ label: "RESEARCH — NOT PROVEN", items: links[url.pathname.split("/").at(-2)] ?? [], superseded: 0 });
    if (url.pathname.endsWith("/decision-journal")) return json(journal());
    if (url.pathname === `/api/signals/${ID.linkedNoOutcome}`) return json({ label: "RESEARCH_NOT_ACTIONABLE", signal: { signal_id: ID.linkedNoOutcome, strategy_id: "trend-daily-regime", strategy_version: "1", symbol: "BTCUSDT", timeframe: "1d", market: "spot", side: "BUY", qualification_authorized: false, approval_authorized: false, execution_authorized: false } });
    if (url.pathname.endsWith("/symbols")) return json({ instruments: [{ instrument_id: "PAXG-USDT-SPOT", symbol: "PAXGUSDT" }, { instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT" }] });
    return json({ code: "TEST_NOT_ROUTED" }, 404);
  });
  await page.goto(`${origin}/#my-results`);
  await page.waitForFunction(() => !/Reading from the local research API/.test(document.querySelector("#learning-decisions")?.textContent ?? "Reading from the local research API"));
  // The U8 score loads independently: wait for its own status too.
  await page.waitForFunction(() => !/Scoring|Loading/.test(document.querySelector("#results-status")?.textContent ?? "Loading"));
  return { page, requests };
}

test("#672 L1.1 scoreboard: one row per strategy × market × coin × TF, values and labels exactly as served, expandable BTC-trend / volatility / NO_TRADE splits", async () => {
  const { page, requests } = await openResults();
  try {
    assert.match(await page.locator("#results-status").innerText(), /Scored by the local research API/, "the U8 score stays at the top");
    const rows = page.locator("#learning-scoreboard tr.lr-group");
    assert.equal(await rows.count(), 2);
    const spot = rows.nth(0);
    const text = await spot.innerText();
    assert.match(text, /ema-cross-1d v1\s+Spot\s+PAXGUSDT\s+1d\s+BUY 4 · EXIT 3 · NO_TRADE 61/);
    assert.match(text, /66\.67%/);
    assert.equal(await spot.locator("span[title='Exact backend value: 0.6666666666666666666666666667']").count(), 1, "the exact value stays in the title");
    assert.equal(await spot.locator(".lr-label").innerText(), "research — not proven", "the served label, unchanged");
    assert.match(await rows.nth(1).innerText(), /Futures\s+XAUUSDT[\s\S]*SELL 1/, "Futures SELL appears where served");
    assert.match(await rows.nth(1).innerText(), /—/, "no trades: the served nulls show as —");
    // Splits.
    const detail = page.locator("#learning-scoreboard tr.lr-detail").first();
    assert.equal(await detail.isHidden(), true);
    await spot.locator(".lr-expand").click();
    const splits = await detail.innerText();
    assert.match(splits, /By BTC 200-day trend[\s\S]*Above 200d: 2 trades/);
    assert.match(splits, /By volatility[\s\S]*Mid: 2 trades/);
    assert.match(splits, /NO_TRADE \/ EXIT: what price did next, mean close-to-close, no costs \(64 signals\)[\s\S]*After 20 bars: 0\.88%/);
    assert.match(splits, /Above 200d: 2 trades \(net after costs and funding\)/);
    // Filters.
    await page.locator('[data-control="learning-board-market"]').selectOption("usdm");
    assert.equal(await rows.count(), 1);
    assert.ok(requests.every((request) => request.method === "GET"), "read only");
    assert.doesNotMatch(await page.locator("#panel-my-results").innerText(), /\b(proven edge|profitable)\b/i, "no 'proven'/'profitable' wording of our own");
  } finally {
    await page.close();
  }
});

test("#672 L1.2 settled outcomes: filters, detail, View on chart (Spot deep link), and the deferred flag / pending signals labelled 'not served yet'", async () => {
  const { page } = await openResults();
  try {
    const rows = page.locator("#learning-outcomes tr.lr-outcome");
    assert.equal(await rows.count(), 3);
    // #678 review: a neutral heading; each result states its basis.
    assert.deepEqual(await page.locator("#learning-outcomes th").allInnerTexts(), ["Signal time (UTC)", "Strategy", "Coin", "Side", "Outcome", "Result", "Flags", ""]);
    assert.match(await rows.nth(0).innerText(), /XAUUSDT 1d \(Futures\)\s+SELL\s+settled · SIGNAL_EXIT\s+-0\.45% net after costs and funding/);
    assert.match(await rows.nth(1).innerText(), /BUY\s+settled · SIGNAL_EXIT\s+1\.92% net after costs and funding/, "a TRADE row: net after costs and funding");
    assert.match(await rows.nth(2).innerText(), /NO_TRADE\s+settled · horizon\s+1 \/ 5 \/ 20 bars: 0\.13% \/ -2\.07% \/ 3\.18% close-to-close, no costs/, "a HORIZON row: close-to-close, no costs");
    assert.doesNotMatch(await rows.nth(2).innerText(), /net|after costs/, "a HORIZON row never claims costs or net");
    assert.equal(await page.locator("#learning-outcomes tr.lr-outcome .lr-not-served").count(), 3, "the replayed-exit flag is not served yet");
    assert.match(await page.locator("#learning-outcomes").innerText(), /Pending signals \(no outcome stored yet\): not served yet/);
    const link = rows.nth(1).locator("a.lr-chart-link");
    assert.equal(await link.getAttribute("href"), "./?instrument=PAXG-USDT-SPOT&timeframe=1d#charts");
    assert.match(await rows.nth(0).innerText(), /Futures: Charts › Futures/, "no deep link for Futures");
    // Detail.
    await rows.nth(1).click();
    const detail = await page.locator("#learning-outcomes .lr-outcome-detail").innerText();
    assert.match(detail, /Exit \(replayed rule\)\s+2026-12-03 00:00 UTC at 2702\.3 · SIGNAL_EXIT/);
    assert.match(detail, /Net return \(after costs and funding\)\s+1\.92%/);
    assert.match(detail, /Gross return \(price only, before costs and funding\)\s+2\.22%/, "gross states it is before costs");
    assert.match(detail, /Replayed exit vs the stored EXIT record: not served yet/);
    await rows.nth(1).click(); // close
    await rows.nth(2).click();
    const horizon = await page.locator("#learning-outcomes .lr-outcome-detail").innerText();
    assert.match(horizon, /After 20 bars \(close-to-close, no costs\)\s+3\.18%/, "the HORIZON detail states its basis");
    assert.doesNotMatch(horizon, /Net return|after costs/);
    // Filters.
    await page.locator('[data-control="learning-outcome-market"]').selectOption("usdm");
    assert.equal(await rows.count(), 1);
    await page.locator('[data-control="learning-outcome-market"]').selectOption("");
    await page.locator('[data-control="learning-outcome-coin"]').selectOption("PAXGUSDT");
    assert.equal(await rows.count(), 2);
    assert.deepEqual(await page.locator('[data-control="learning-outcome-status"] option').allInnerTexts(), ["all", "settled"], "only the served status");
  } finally {
    await page.close();
  }
});

test("#672 L1.3 decisions vs signals: served classification and outcome; comparison as served; the link dialog and the after-outcome mark are 'not served yet' and nothing is posted", async () => {
  const { page, requests } = await openResults();
  try {
    const rows = page.locator("#learning-decisions tr.lr-decision");
    assert.equal(await rows.count(), 3);
    const linked = await rows.nth(0).innerText();
    assert.match(linked, /2026-12-06 09:05\s+PAXG-USDT-SPOT 1d\s+TRADE_INTENT\s+ema-cross-1d v1 · PAXGUSDT 1d · BUY\s+FOLLOWED\s+1\.92% net after costs and funding\s+linked 2026-12-06 09:06 UTC · after outcome: not served yet/);
    assert.match(await rows.nth(1).innerText(), /NO_TRADE\s+trend-daily-regime v1 · BTCUSDT 1d · BUY\s+SKIPPED\s+no outcome stored/, "a linked signal without an outcome names its served C-110 record");
    assert.match(await rows.nth(2).innerText(), /TRADE_INTENT\s+—\s+—\s+—\s+Link to signal: not served yet/);
    assert.equal(await page.getByRole("button", { name: /Link to signal/ }).count(), 0, "no link dialog until the API serves its candidates");
    const comparison = await page.locator("#learning-decisions .lr-comparison").innerText();
    assert.match(comparison, /Current decision–signal links: 2 \(1 waiting for their signal's outcome\)/);
    assert.match(comparison, /ema-cross-1d v1 · Spot PAXGUSDT 1d\s+2 · mean net after costs and funding 8\.55%[^\n]*\s+1 · mean net after costs and funding 3\.10%\s+0\s+0 \(counted, not compared\)/);
    assert.match(comparison, /Links made after the outcome was known: not served yet/);
    assert.ok(requests.every((request) => request.method === "GET"), "read only: nothing is posted");
    assert.ok(requests.some((request) => request.path === `/api/research/decision-journal/${ENTRY.linked}/signal-links`), "links read through the served GET");
  } finally {
    await page.close();
  }
});

test("#672 L3 fail closed and empty: an API error shows its served code and reason and no figures; empty stores say what will appear", async () => {
  const failing = await openResults({ routes: {
    "/signal-outcomes/scoreboard": (json) => json({ code: "SIGNAL_OUTCOMES_STORAGE_UNAVAILABLE", title: "Signal outcome request rejected" }, 503),
    "/signal-outcomes": (json) => json({ label: "RESEARCH — NOT PROVEN", total: 0, items: [] }),
    "/decision-journal": (json) => json({ items: [], next_cursor: null }),
  } });
  try {
    const board = failing.page.locator("#learning-scoreboard");
    assert.match(await board.locator("[role=alert]").innerText(), /^Signal outcome request rejected \[SIGNAL_OUTCOMES_STORAGE_UNAVAILABLE\]$/);
    assert.equal(await board.locator("table").count(), 0, "no stale figures");
    assert.match(await failing.page.locator("#learning-outcomes").innerText(), /No settled signal outcomes yet\. A signal appears here once/);
    assert.match(await failing.page.locator("#learning-decisions").innerText(), /The scoreboard could not be read, so no comparison is shown[\s\S]*No journal decisions are recorded yet/);
    assert.doesNotMatch(await failing.page.locator("#learning-decisions").innerText(), /counts/, "no claim about counts that are not shown");
    assert.match(await failing.page.locator("#results-status").innerText(), /Scored by the local research API/, "the U8 score is unaffected");
  } finally {
    await failing.page.close();
  }
  // #678 review: a link without one of its served authority flags is not shown; that decision's row says so.
  const noFlag = await openResults({ routes: { "/signal-links": (json) => { const { approval_authorized, ...rest } = { ...links[ENTRY.linked][0] }; return json({ label: "RESEARCH — NOT PROVEN", items: [rest], superseded: 0 }); } } });
  try {
    const rows = noFlag.page.locator("#learning-decisions tr.lr-decision");
    for (let i = 0; i < await rows.count(); i += 1) assert.match(await rows.nth(i).innerText(), /Invalid decision–signal links response/, "fail closed: no link shown");
    assert.equal(await noFlag.page.locator("#learning-decisions .lr-class").count(), 0, "no classification from a non-conforming link");
  } finally {
    await noFlag.page.close();
  }
  const tampered = await openResults({ routes: { "/signal-outcomes": (json) => json({ ...outcomes(), items: [{ ...outcomes().items[0], approval_authorized: true }] }) } });
  try {
    assert.match(await tampered.page.locator("#learning-outcomes [role=alert]").innerText(), /Invalid signal outcomes response/, "a non-conforming response is not rendered");
    assert.equal(await tampered.page.locator("#learning-outcomes table").count(), 0);
  } finally {
    await tampered.page.close();
  }
});
