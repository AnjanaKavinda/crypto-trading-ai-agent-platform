// Event calendar + Binance announcements on the desk (#516): header chip,
// Events card, chart markers with hover, Event reactions tab, the reminder
// above Record my decision, and clean degradation while the API has no events
// routes. Every API response and candle is SYNTHETIC: the events bodies were
// produced by the #735-#738 backend code (events-fixture.json); the spot
// candles are the usual synthetic fixture moved onto 2026-12-13..15.
// Each test page has its own fresh storage. No network is used.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"]];
const F = JSON.parse(readFileSync(new URL("./events-fixture.json", import.meta.url), "utf8"));
// The spot fixture's last close (2026-10-16T00:00Z) moved to 2026-12-15T16:00Z.
const SHIFT = Date.parse("2026-12-15T16:00:00Z") - Date.parse("2026-10-16T00:00:00Z");
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$/;
const shift = (value) => typeof value === "string" && ISO.test(value) ? new Date(Date.parse(value) + SHIFT).toISOString()
  : Array.isArray(value) ? value.map(shift) : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, shift(item)])) : value;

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

// events: (name, url) => [status, body] for /api/research/events/<name>.
async function openDesk({ events, market = "spot" }) {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((chosen) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: "1h" }));
    localStorage.setItem("spot-research.desk-market.v1", chosen);
    localStorage.setItem("spot-research.auto-refresh.v1", "off");
    sessionStorage.setItem("seeded", "1");
  }, market);
  await page.route(`${API}/**`, (route) => {
    const url = new URL(route.request().url());
    requests.push({ method: route.request().method(), path: url.pathname, search: url.search });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) {
      return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    }
    if (url.pathname.endsWith("/candles")) {
      const instrumentId = url.pathname.split("/").at(-2);
      return json(shift(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count: 60 })));
    }
    if (url.pathname.startsWith("/api/research/events/")) {
      const [status, body] = events(url.pathname.split("/").at(-1), url);
      return json(body, status);
    }
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  if (market === "spot") await page.locator("#chart-container svg.chart-overlay").waitFor();
  return { page, requests, errors };
}

const served = ({ upcoming = F.upcomingNone, announcements = F.announcements, reactions = F.reactions } = {}) => (name, url) => {
  if (name === "upcoming") return [200, url.searchParams.has("at") ? F.calendarAll : upcoming];
  if (name === "announcements") return [200, announcements];
  return [200, reactions];
};

test("chip, Events card, markers with the recorded reaction on hover, toggle, reactions tab", async () => {
  const { page, requests, errors } = await openDesk({ events: served() });
  try {
    await page.locator("#events-upcoming").waitFor();
    assert.match(await page.locator("#desk-events").innerText(), /^(CPI|NFP|PPI|FED) in \d/);
    assert.equal(await page.locator("#desk-events").getAttribute("data-level"), "NONE");
    const upcoming = page.locator("#events-upcoming li");
    assert.ok(await upcoming.count() > 0);
    for (const text of await upcoming.allInnerTexts()) assert.match(text, /^in [\s\S]*Colombo|^in [\s\S]*UTC\)[\s\S]*source: /);
    assert.match(await upcoming.first().innerText(), /in 4h 12m[\s\S]*Tue 15 Dec 19:00 \(13:30 UTC\)[\s\S]*Producer Price Index \(PPI\)[\s\S]*medium[\s\S]*source: www\.bls\.gov/);
    const announcements = page.locator("#events-announcements li");
    assert.equal(await announcements.count(), 4);
    assert.equal(await page.locator("#events-announcements li.highlighted").count(), 3);
    assert.match(await announcements.nth(1).innerText(), /Margin Tiers of BTCUSDT and ETHUSDT[\s\S]*affects: BTCUSDT, ETHUSDT · open on binance\.com/);
    assert.match(await page.locator("#events-body").innerText(), /best-effort[\s\S]*News — not evidence/);

    // Markers: PPI (amber) and the BTCUSDT notice (blue) on this Spot chart.
    const markers = page.locator("#chart-container g.event-markers");
    await page.waitForFunction(() => Number(document.querySelector("#chart-container g.event-markers")?.dataset.count) >= 2);
    assert.deepEqual(await markers.locator("g.event-marker").evaluateAll((nodes) => nodes.map((node) => node.dataset.eventId)), ["binance-" + "c".repeat(32), "ppi-2026-12-15"]);
    // Placed on the chart's time scale (a time on a candle boundary once read x = 0), far-future events skipped.
    const placed = await page.evaluate(() => ["binance-" + "c".repeat(32), "ppi-2026-12-15"].map((id) => Number(document.querySelector(`#chart-container g.event-marker[data-event-id="${id}"] line`).getAttribute("x1"))));
    assert.ok(placed[0] > 100 && placed[1] > placed[0], JSON.stringify(placed));
    assert.match(await markers.locator("text.event-markers-note").textContent(), /Markers show when things happened — not signals/);
    await markers.locator('g.event-marker[data-event-id="ppi-2026-12-15"] g.event-tag').hover();
    const tip = page.locator("#chart-container .event-tip");
    await tip.waitFor();
    assert.match(await tip.innerText(), /Producer Price Index \(PPI\)\nTue 15 Dec 19:00 Colombo \(13:30 UTC\)\nsource: https:\/\/www\.bls\.gov\/[\s\S]*Recorded reaction \(BTCUSDT, measured on BTCUSDT perpetual\)\n\+5m return 0\.00% · range 2\.00%/);
    if (process.env.UI_SCREENSHOT_DIR) await page.locator("#charts-workspace").screenshot({ path: `${process.env.UI_SCREENSHOT_DIR}/events-desk-SYNTHETIC.png` });
    await page.mouse.move(5, 5);
    await page.locator("#event-markers-toggle").click();
    await page.waitForFunction(() => !document.querySelector("#chart-container g.event-markers"));
    assert.equal(await page.evaluate(() => localStorage.getItem("spot-research.event-markers.v1")), "off");
    await page.locator("#event-markers-toggle").click();
    await markers.waitFor();

    // Event reactions tab (Signals stays first and selected by default).
    assert.equal(await page.locator("#of-tab-signals").getAttribute("aria-selected"), "true");
    await page.locator("#of-tab-reactions").click();
    const table = page.locator("#events-reactions-table");
    await table.waitFor();
    assert.match(await page.locator("#event-reactions").innerText(), /market: BTCUSDT \(measured on BTCUSDT perpetual\) · window: first 1h/);
    assert.match(await table.innerText(), /US PPI\s+n=1\s+2\.00%\s+2\.00% \(n=1\)\s+too few to conclude \(need 12\)/);
    // No reminder: no high-impact event within 24h and no notice for Spot BTCUSDT.
    await page.locator("#of-tab-decision").click();
    assert.equal(await page.locator("#events-warning").count(), 0);
    assert.ok(requests.every((request) => request.method === "GET"), "read-only");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Record my decision reminder: amber within 24h, red within 60m; nothing disabled", async () => {
  for (const [upcoming, level, text] of [[F.upcomingAmber, "AMBER", /in 4h 12m — Fri 8 Jan 19:00 Colombo \(13:30 UTC\)/], [F.upcomingRed, "RED", /in 45m — Fri 8 Jan 19:00 Colombo/]]) {
    const { page, errors } = await openDesk({ events: served({ upcoming }) });
    try {
      await page.locator("#of-tab-decision").click();
      const warning = page.locator("#decision-panel #events-warning");
      await warning.waitFor();
      assert.equal(await warning.getAttribute("data-level"), level);
      assert.match(await warning.innerText(), text);
      assert.match(await warning.innerText(), /reminder, not a rule: nothing is blocked and nothing extra is saved/);
      assert.equal(await page.locator("#decision-body #events-warning").count(), 0, "outside the decision form");
      assert.equal(await page.locator("#desk-events").getAttribute("data-level"), level);
      if (process.env.UI_SCREENSHOT_DIR && level === "AMBER") await page.locator("#decision-panel").screenshot({ path: `${process.env.UI_SCREENSHOT_DIR}/events-warning-SYNTHETIC.png` });
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("before the API is rebuilt: short 'not available yet' lines, no errors, no retry loop; announcements UNAVAILABLE alone", async () => {
  const { page, requests, errors } = await openDesk({ events: () => [404, { detail: "Not Found" }] });
  try {
    await page.waitForFunction(() => /not available yet/.test(document.querySelector("#desk-events")?.textContent ?? ""));
    assert.equal(await page.locator("#desk-events").innerText(), "Events: not available yet");
    assert.match(await page.locator("#events-body").innerText(), /Event calendar not available yet[\s\S]*Announcements not available yet/);
    await page.locator("#of-tab-reactions").click();
    assert.match(await page.locator("#event-reactions").innerText(), /Event reactions not available yet/);
    await page.locator("#of-tab-decision").click();
    assert.match(await page.locator("#decision-event-warning").innerText(), /^Event calendar not available yet .*; no event reminder\.$/);
    assert.equal(await page.locator("#chart-container g.event-markers").count(), 0);
    assert.ok(await page.evaluate(() => document.querySelector("#chart-container")?.chartModel?.bars?.length > 0), "the chart still draws");
    const reads = requests.filter((request) => request.path.startsWith("/api/research/events/")).length;
    await page.waitForTimeout(2500);
    assert.equal(requests.filter((request) => request.path.startsWith("/api/research/events/")).length, reads, "no retry loop");
    assert.equal(reads, 3);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
  const second = await openDesk({ events: served({ announcements: F.announcementsUnavailable }) });
  try {
    await second.page.locator("#events-announcements-unavailable").waitFor();
    assert.equal(await second.page.locator("#events-announcements-unavailable").innerText(), "Announcements unavailable — catalog 48: HTTP 403 [ANNOUNCEMENTS_HTTP_ERROR]");
    assert.ok(await second.page.locator("#events-upcoming li").count() > 0, "the calendar is unaffected");
    assert.deepEqual(second.errors, []);
  } finally {
    await second.page.close();
  }
});

test("Futures and 3 panels: the same Events card sits under the DOM ladder and Time & Sales; Spot Single keeps it in the details column", async () => {
  // SYNTHETIC: no Futures research routes are served here, so the Futures chart is blocked; the card still shows.
  const { page, errors } = await openDesk({ events: served(), market: "futures" });
  try {
    await page.waitForFunction(() => document.querySelector("#charts-workspace")?.dataset.view === "futures");
    const card = page.locator("#events-side > #events-card");
    await card.waitFor();
    assert.equal(await page.locator("#events-card").count(), 1, "one card, moved, not copied");
    await page.locator("#events-upcoming").waitFor();
    const [ladder, events] = [await page.locator("#ladder-slot").boundingBox(), await card.boundingBox()];
    assert.ok(events.width > 100 && Math.abs(events.x - ladder.x) < 1 && events.y >= ladder.y + ladder.height, JSON.stringify({ ladder, events }));
    assert.match(await card.innerText(), /Upcoming[\s\S]*Producer Price Index \(PPI\)[\s\S]*Binance announcements[\s\S]*News — not evidence/);
    await page.locator("#of-market [data-market=spot]").click();
    await page.waitForFunction(() => document.querySelector("#chart-drawer")?.firstElementChild?.id === "events-card");
    assert.ok(await page.locator("#chart-drawer > #events-card").isVisible());
    await page.locator("#layout-switch [data-layout=panels]").click();
    await page.locator("#events-side > #events-card").waitFor();
    assert.ok(await page.locator("#events-card").isVisible(), "3 panels on Spot");
    await page.locator("#layout-switch [data-layout=single]").click();
    await page.waitForFunction(() => document.querySelector("#chart-drawer")?.firstElementChild?.id === "events-card");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
