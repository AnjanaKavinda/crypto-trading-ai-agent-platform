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
async function openDesk({ events, market = "spot", width = 1600 }) {
  const page = await browser.newPage({ viewport: { width, height: 1000 } });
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
    // Upcoming: six rows, then "Show all".
    assert.equal(await upcoming.count(), 6);
    for (const text of await upcoming.allInnerTexts()) assert.match(text, /^in [\s\S]*UTC[\s\S]*source: /);
    assert.match(await upcoming.first().innerText(), /in 4h 12m[\s\S]*Tue 15 Dec 19:00[\s\S]*13:30 UTC[\s\S]*Producer Price Index \(PPI\)[\s\S]*medium[\s\S]*source: bls\.gov/);
    assert.equal(await upcoming.first().locator("strong").getAttribute("title"), "Producer Price Index (PPI)");
    await page.locator("#events-show-all").click();
    assert.ok(await upcoming.count() > 6, "show all expands");
    await page.locator("#events-show-all").click();
    assert.equal(await upcoming.count(), 6);
    // Binance tab: tagged items first, labels, best-effort, News — not evidence.
    await page.locator("#events-tab-binance").click();
    const announcements = page.locator("#events-announcements li");
    assert.equal(await announcements.count(), 4);
    assert.deepEqual(await announcements.evaluateAll((rows) => rows.map((row) => row.classList.contains("highlighted"))), [true, true, true, false]);
    assert.match(await page.locator("#events-announcements").innerText(), /Margin Tiers of BTCUSDT and ETHUSDT[\s\S]*affects: BTCUSDT, ETHUSDT · open on binance\.com/);
    assert.match(await page.locator("#events-body").innerText(), /best-effort[\s\S]*News — not evidence/);
    await page.locator("#events-tab-upcoming").click();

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
    // #516 chart hover: a long URL wraps inside the box (SYNTHETIC address).
    await page.mouse.move(5, 5);
    await page.waitForFunction(() => document.querySelector("#chart-container .event-tip").hidden);
    await markers.locator("g.event-tag").first().evaluate((node) => { node.dataset.tip = `SYNTHETIC notice\nhttps://www.binance.com/en/support/announcement/${"synthetic-".repeat(12)}`; });
    await markers.locator("g.event-tag").first().hover();
    await page.waitForFunction(() => /SYNTHETIC notice/.test(document.querySelector("#chart-container .event-tip:not([hidden])")?.textContent ?? ""));
    const fit = await tip.evaluate((node) => ({ scroll: node.scrollWidth, client: node.clientWidth }));
    assert.ok(fit.scroll <= fit.client, JSON.stringify(fit));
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
    assert.match(await page.locator("#events-body").innerText(), /Event calendar not available yet/);
    await page.locator("#events-tab-binance").click();
    assert.match(await page.locator("#events-body").innerText(), /Announcements not available yet/);
    await page.locator("#of-tab-reactions").click();
    assert.match(await page.locator("#event-reactions").innerText(), /Event reactions not available yet/);
    await page.locator("#of-tab-decision").click();
    assert.match(await page.locator("#decision-event-warning").innerText(), /^Event calendar not available yet .*; no event reminder\.$/);
    assert.equal(await page.locator("#chart-container g.event-markers").count(), 0);
    assert.ok(await page.evaluate(() => document.querySelector("#chart-container")?.chartModel?.bars?.length > 0), "the chart still draws");
    const reads = requests.filter((request) => request.path.startsWith("/api/research/events/")).length;
    await page.waitForTimeout(2500);
    assert.equal(requests.filter((request) => request.path.startsWith("/api/research/events/")).length, reads, "no retry loop");
    // The Events panel's three routes (the #516 Fear & Greed chip reads its own route, /events/fear-greed, once).
    assert.equal(requests.filter((request) => request.path.startsWith("/api/research/events/") && !request.path.startsWith("/api/research/events/fear-greed")).length, 3);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
  const second = await openDesk({ events: served({ announcements: F.announcementsUnavailable }) });
  try {
    await second.page.locator("#events-upcoming li").first().waitFor();
    await second.page.locator("#events-tab-binance").click();
    await second.page.locator("#events-announcements-unavailable").waitFor();
    assert.equal(await second.page.locator("#events-announcements-unavailable").innerText(), "Announcements unavailable — catalog 48: HTTP 403 [ANNOUNCEMENTS_HTTP_ERROR]");
    await second.page.locator("#events-tab-upcoming").click();
    assert.ok(await second.page.locator("#events-upcoming li").count() > 0, "the calendar is unaffected");
    assert.deepEqual(second.errors, []);
  } finally {
    await second.page.close();
  }
});

test("Events panel: its own column beside the research panel (stacked under it below 1800 px) on Spot and Futures, Single and 3 panels; compact rows inside the card; the chip scrolls to it", async () => {
  const geometry = (page) => page.evaluate(() => {
    const box = (el) => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y + scrollY, w: r.width, h: r.height, right: r.right }; };
    const card = document.querySelector("#events-card");
    const research = document.querySelector("#of-research");
    const titles = [...card.querySelectorAll("#events-upcoming .events-title strong")];
    const links = [...card.querySelectorAll("#events-upcoming .events-meta a")];
    return { parent: card.parentElement.id, card: box(card), research: box(research), overflow: card.scrollWidth - card.clientWidth, pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      oneLine: titles.every((t) => t.getClientRects().length === 1 && t.getBoundingClientRect().height < 22), sources: links.map((a) => a.textContent), linksInside: links.every((a) => a.getBoundingClientRect().right <= card.getBoundingClientRect().right - 4 || getComputedStyle(a.parentElement).textOverflow === "ellipsis"),
      inDrawer: Boolean(document.querySelector("#chart-drawer #events-card")) };
  });
  for (const [width, market] of [[1920, "spot"], [1920, "futures"], [1440, "spot"], [1170, "futures"]]) {
    const { page, errors } = await openDesk({ events: served(), market, width });
    try {
      await page.locator("#events-upcoming li").first().waitFor();
      for (const layout of ["single", "panels"]) {
        await page.locator(`#layout-switch [data-layout=${layout}]`).click();
        await page.waitForTimeout(300);
        const g = await geometry(page);
        const where = `${width} ${market} ${layout}`;
        assert.equal(g.parent, "of-lower", where);
        assert.equal(g.inDrawer, false, where);
        assert.ok(g.card.w >= 420, `${where}: width ${g.card.w}`);
        if (width >= 1800) assert.ok(g.card.x >= g.research.right && Math.abs(g.card.y - g.research.y) < 2, `${where}: beside the research panel`);
        else assert.ok(g.card.y >= g.research.y + g.research.h, `${where}: under the research panel`);
        assert.ok(g.overflow <= 0 && g.pageOverflow <= 0, `${where}: no horizontal overflow (${g.overflow}, ${g.pageOverflow})`);
        assert.ok(g.oneLine, `${where}: one-line titles`);
        assert.ok(g.sources.length && g.sources.every((text) => /^(bls\.gov|federalreserve\.gov)$/.test(text)), `${where}: ${g.sources}`);
        assert.ok(g.linksInside, `${where}: sources inside the card`);
      }
      // The header chip scrolls to the panel; Reactions opens the Event reactions tab.
      await page.evaluate(() => scrollTo(0, 0));
      await page.locator("#desk-events").click();
      await page.waitForFunction(() => { const r = document.querySelector("#events-card").getBoundingClientRect(); return r.top >= -1 && r.top < innerHeight - 40; });
      await page.locator("#events-tab-reactions").click();
      await page.locator("#events-open-reactions").click();
      assert.equal(await page.locator("#of-tab-reactions").getAttribute("aria-selected"), "true");
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("header chip: the Events panel and its tabs land below the sticky header (3200 and 1170 px)", async () => {
  for (const width of [3200, 1170]) {
    const { page, errors } = await openDesk({ events: served(), width });
    try {
      await page.locator("#events-upcoming li").first().waitFor();
      // Room below the panel (as on a long page), so the scroll can bring it all the way up.
      await page.addStyleTag({ content: "body { padding-bottom: 3000px; }" });
      await page.evaluate(() => scrollTo(0, 0));
      await page.locator("#desk-events").click();
      // The smooth scroll settles: the same position on consecutive samples, after at least 750 ms.
      let last = null;
      for (let i = 0, still = 0; i < 40 && still < 2; i += 1) {
        await page.waitForTimeout(250);
        const now = await page.evaluate(() => Math.round(scrollY));
        still = i >= 2 && now === last ? still + 1 : 0;
        last = now;
      }
      const g = await page.evaluate(() => {
        const header = document.querySelector(".desk-header").getBoundingClientRect();
        const card = document.querySelector("#events-card").getBoundingClientRect();
        const tabs = document.querySelector(".events-tabs").getBoundingClientRect();
        const atTabs = document.elementFromPoint(tabs.left + 20, tabs.top + tabs.height / 2);
        return { headerBottom: header.bottom, cardTop: card.top, tabsTop: tabs.top, tabsBottom: tabs.bottom, sticky: getComputedStyle(document.querySelector(".desk-header")).position, tabsOnTop: Boolean(atTabs?.closest(".events-tabs")) };
      });
      assert.ok(g.cardTop >= g.headerBottom, `${width}: panel top ${g.cardTop} below the header ${g.headerBottom} (${g.sticky})`);
      assert.ok(g.tabsTop >= g.headerBottom && g.tabsBottom <= (await page.evaluate(() => innerHeight)), `${width}: tabs visible`);
      assert.ok(g.tabsOnTop, `${width}: nothing covers the tabs`);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});
