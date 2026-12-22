// #516 Fear & Greed on the desk (owner-answer:fear-greed-desk-design) in the browser: the
// header chip on every tab (one row at 1479 and 1570 px), the Market mood card on Today,
// fail-closed states, and only the local endpoint is read (never the index vendor).
// Every API response below is SYNTHETIC (shaped like #794/#795; not real readings). No network.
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

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const AUTHORITY = { qualification_authorized: false, approval_authorized: false, execution_authorized: false };
const BODY = {
  label: "Information only — not a signal; no proven edge", source: { name: "alternative.me Crypto Fear & Greed Index", endpoint: "https://api.alternative.me/fng/", keyless: true },
  stale_after_hours: 25, fetched_at: "2026-12-21T08:51:36Z", as_of: "2026-12-21T08:51:38Z", authority: AUTHORITY, status: "AVAILABLE", reason: null, detail: null,
  today: { value: 14, label: "Extreme Fear", day: "2026-12-21", stamped_at: "2026-12-21T00:00:00Z" },
  previous: { value: 16, label: "Extreme Fear", day: "2026-12-20", stamped_at: "2026-12-20T00:00:00Z" },
  recent: { label: "vendor history — display only", items: [] },
  own_record: { status: "RECORDING", reason: null, days_stored: 1, first_day: "2026-12-21", last_day: "2026-12-21" },
};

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

async function openDesk({ width = 1570, fearGreed = BODY, status = 200, hash = "today", market = null } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  if (market) await page.addInitScript((value) => localStorage.setItem("spot-research.desk-market.v1", value), market);
  page.setDefaultTimeout(15_000);
  const errors = [];
  const writes = [];
  const outside = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => { const host = new URL(request.url()).hostname; if (host !== "127.0.0.1") outside.push(host); });
  await page.route(/^https?:\/\/(?!127\.0\.0\.1)/, (route) => route.fulfill({ status: 599, body: "" }));
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body, code = 200) => route.fulfill({ status: code, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (request.method() !== "GET") writes.push(url.pathname);
    if (url.pathname === "/api/research/events/fear-greed") return json(fearGreed, status);
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "TEST_NOT_ROUTED" }, 404);
  });
  await page.goto(`${origin}/#${hash}`);
  await page.waitForFunction(() => !/reading/.test(document.querySelector("#desk-fear-greed")?.textContent ?? "reading"));
  return { page, errors, writes, outside };
}
const header = (page) => page.evaluate(() => {
  const chips = [...document.querySelectorAll(".desk-status > *")].filter((n) => !n.hidden && n.getBoundingClientRect().width > 0);
  const chip = document.querySelector("#desk-fear-greed");
  return { rows: new Set(chips.map((n) => Math.round(n.getBoundingClientRect().top))).size, height: Math.round(document.querySelector(".desk-header").getBoundingClientRect().height),
    text: chip.textContent, label: chip.getAttribute("aria-label"), band: chip.dataset.band, title: chip.title, colour: getComputedStyle(chip).color };
});
// SYNTHETIC Data chip texts: a typical settled one, and a long one that wraps the header by itself.
const setData = async (page, text) => {
  await page.waitForFunction(() => !/loading|reading/.test(document.querySelector("#desk-freshness").textContent));
  await page.evaluate((value) => { document.querySelector("#desk-freshness").textContent = value; }, text);
  await page.waitForTimeout(300);
};
const FULL = "Fear & Greed 14 · Extreme Fear";
// The rule, checked in the page (independent of fonts): the chip shows the longest of its forms that
// keeps the header as tall as it is without the chip; hidden (null) if none does.
const fitRule = (page, variants) => page.evaluate((forms) => {
  const chip = document.querySelector("#desk-fear-greed");
  const head = document.querySelector(".desk-header");
  const wasHidden = chip.hidden;
  const text = chip.textContent;
  const shown = wasHidden ? null : text;
  chip.hidden = true;
  const without = head.getBoundingClientRect().height;
  chip.hidden = false;
  let expected = null;
  for (const form of forms) { chip.textContent = form; if (head.getBoundingClientRect().height <= without + 0.5) { expected = form; break; } }
  chip.textContent = text;
  chip.hidden = wasHidden;
  return { shown, expected, without, height: head.getBoundingClientRect().height };
}, variants);

test("header chip: value · band label coloured by band; tooltip with source, Colombo + UTC as-of, yesterday, info-only and own record; never wraps the header at 1479 / 1570 px (shortened in steps, full text kept in the tooltip)", async () => {
  for (const width of [1479, 1570, 3200]) {
    const { page, errors, writes, outside } = await openDesk({ width });
    try {
      await setData(page, "Data: VALID · fresh · BTC 4h · as of 13:30");
      const h = await header(page);
      const rule = await fitRule(page, [FULL, "F&G 14 · Extreme Fear", "F&G 14"]);
      assert.equal(rule.shown, rule.expected, `the longest form that does not grow the header at ${width} px (${JSON.stringify(rule)})`);
      assert.equal(rule.height, rule.without, "the header is as tall as without the chip");
      if (width === 3200) assert.equal(h.text, FULL, "full text on a wide window");
      assert.equal(h.label, FULL, "the full text for screen readers");
      assert.equal(h.band, "extreme-fear");
      assert.equal(h.colour, "rgb(252, 165, 165)", "extreme fear: red");
      assert.match(h.title, /^alternative\.me Crypto Fear & Greed Index, today 14 · Extreme Fear, yesterday 16 \(Extreme Fear\)\.\n.*Information only — not a signal; no proven edge\.\nAs of 21 Dec 05:30 Colombo \(00:00 UTC\) · updates daily · our own record: 1 day \(study needs 180\)$/);
      assert.equal(h.rows, 1, `the status chips stay on one row at ${width} px`);
      // A Data chip long enough to wrap the header by itself: the chip goes back to its full text (it adds no row).
      await setData(page, "Data: STALE · no new candle · BTC 4h · as of 16 Oct 05:30 · SYNTHETIC long chip text for the wrap case");
      const after = await fitRule(page, [FULL, "F&G 14 · Extreme Fear", "F&G 14"]);
      assert.equal(after.shown, after.expected, `re-fitted after the Data chip changed (${JSON.stringify(after)})`);
      assert.equal(after.height, after.without);
      assert.deepEqual(outside, [], "only the local API is read (never alternative.me)");
      assert.deepEqual(writes, []);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("Market mood card on Today: gauge, yesterday, plain words with 'not proven', Bitcoin only, source, as-of, own record; no Last 7 days without served history; the rest of Today unchanged", async () => {
  const { page, errors } = await openDesk();
  try {
    await page.waitForSelector("#today-mood .mood-gauge");
    const card = await page.evaluate(() => ({
      text: document.querySelector("#today-mood").innerText,
      value: document.querySelector("#today-mood .mood-value").textContent,
      order: [...document.querySelector("#panel-today").children].map((n) => n.id || n.className.split(" ")[1] || n.className),
    }));
    assert.equal(card.value, "14");
    for (const line of ["Market mood", "Yesterday: 16 (Extreme Fear)", "What it means: most traders are scared. But this is not proven — practice-signal-feargreed-v1 is testing it.",
      "Information only — not a signal; no proven edge.", "Source alternative.me Crypto Fear & Greed Index · Bitcoin only (not gold) · as of 21 Dec 05:30 Colombo (00:00 UTC)", "Own record: 1 of 180 days"]) {
      assert.ok(card.text.includes(line), `${line} — in: ${card.text}`);
    }
    assert.doesNotMatch(card.text, /Last \d+ days/);
    assert.doesNotMatch(card.text, /\b(buy|sell)\b/i);
    assert.deepEqual(card.order.slice(0, 3), ["today-mood", "futures-view", "today-grid"], "the card is added first; the existing sections follow in their order");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
  // With the endpoint's `recent` list (#798 shape, SYNTHETIC values), the row appears with 7 values and its label.
  const items = [14, 16, 22, 25, 29, 31, 28].map((value, i) => ({ value, label: "Fear", day: `2026-12-${String(21 - i).padStart(2, "0")}`, stamped_at: `2026-12-${String(21 - i).padStart(2, "0")}T00:00:00Z` }));
  const withHistory = await openDesk({ fearGreed: { ...BODY, recent: { label: "vendor history — display only", items } } });
  try {
    await withHistory.page.waitForSelector("#today-mood .mood-history");
    const row = await withHistory.page.locator("#today-mood .mood-history").textContent();
    assert.equal(row, "Last 7 days: 14 · 16 · 22 · 25 · 29 · 31 · 28 (vendor history — display only)");
    assert.equal(row.split(":")[1].split("·").length, 7, "7 values");
  } finally {
    await withHistory.page.close();
  }
});

test("fail closed: stale / unavailable / off show no number, the reason in the tooltip and on the card; the chip shows on Charts too", async () => {
  const cases = [
    [{ ...BODY, status: "STALE", reason: "FEAR_GREED_STALE", detail: "Fear & Greed not shown — SYNTHETIC stale day", today: null, previous: null }, 200, "Fear & Greed: stale", /SYNTHETIC stale day/],
    [{ ...BODY, status: "UNAVAILABLE", reason: "FEAR_GREED_DISABLED", detail: "Fear & Greed unavailable — TRADING_PLATFORM_FEAR_GREED is disabled; nothing was read.", today: null, previous: null }, 200, "Fear & Greed: off", /disabled/],
    [{ code: "LOCAL_HOST_REQUIRED", detail: "SYNTHETIC unknown route" }, 421, "Fear & Greed: unavailable", /not available yet/],
  ];
  for (const [body, status, text, reason] of cases) {
    const { page, errors } = await openDesk({ fearGreed: body, status });
    try {
      const h = await header(page);
      assert.ok([text, text.replace("Fear & Greed", "F&G")].includes(h.text), h.text);
      assert.equal(h.label, text, "full text for screen readers");
      assert.equal(h.band, "closed");
      assert.match(h.title, reason);
      await page.waitForSelector("#today-mood .mood-reason");
      const card = await page.locator("#today-mood").innerText();
      assert.doesNotMatch(card, /\d{1,3}\s*(·|\()/, "no value on the card");
      assert.equal(await page.locator("#today-mood .mood-gauge").count(), 0);
      assert.match(card, reason);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
  const charts = await openDesk({ hash: "charts" });
  try {
    const h = await header(charts.page);
    assert.equal(h.label, FULL);
    assert.ok([FULL, "F&G 14 · Extreme Fear", "F&G 14"].includes(h.text), h.text);
  } finally {
    await charts.page.close();
  }
});

test("Futures mode: the Market mood card stays on Today, first, above the Futures sizing preview; the other Spot-only cards stay hidden (SYNTHETIC sample)", async () => {
  const { page, errors, writes } = await openDesk({ market: "futures" });
  try {
    await page.waitForSelector("#today-mood .mood-gauge");
    const today = await page.evaluate(() => {
      const shown = (n) => getComputedStyle(n).display !== "none" && n.getBoundingClientRect().height > 0;
      return {
        market: document.body.dataset.market,
        children: [...document.querySelector("#panel-today").children].map((n) => ({ id: n.id || n.className, shown: shown(n) })),
        moodTop: document.querySelector("#today-mood").getBoundingClientRect().top,
        futuresTop: document.querySelector("#panel-today .futures-view").getBoundingClientRect().top,
      };
    });
    assert.equal(today.market, "futures");
    assert.deepEqual(today.children.filter((c) => c.shown).map((c) => c.id), ["today-mood", "card futures-view"], JSON.stringify(today.children));
    assert.ok(today.children.filter((c) => !c.shown).length >= 1, "the Spot-only cards stay hidden");
    assert.ok(today.moodTop < today.futuresTop, "Market mood above the Futures sizing preview");
    assert.equal(await page.locator("#today-mood .mood-value").textContent(), "14");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("1479 px Spot: when even 'F&G 14' would wrap the header, the chip is hidden (header stays one row, the reading stays in the Market mood card) and comes back when there is room; 1570 px: chip visible (SYNTHETIC Data chip texts)", async () => {
  const { page, errors, writes } = await openDesk({ width: 1479 });
  try {
    await setData(page, "Data: VALID · fresh · BTC 4h · as of 13:30");
    // Measured, not a fixed width: the longest SYNTHETIC Data chip text that still keeps the header
    // (without the F&G chip) on one row, so no room is left for even "F&G 14".
    const room = await page.evaluate(() => {
      const chip = document.querySelector("#desk-fear-greed");
      const data = document.querySelector("#desk-freshness");
      const head = document.querySelector(".desk-header");
      const base = "Data: SYNTHETIC";
      chip.hidden = true;
      const oneRow = head.getBoundingClientRect().height;
      let lo = 0, hi = 400;
      while (lo < hi) { const mid = Math.ceil((lo + hi) / 2); data.textContent = base + " ".padEnd(mid, "x"); if (head.getBoundingClientRect().height <= oneRow + 0.5) lo = mid; else hi = mid - 1; }
      data.textContent = base + " ".padEnd(lo, "x");
      chip.hidden = false;
      return { oneRow, pad: lo };
    });
    assert.ok(room.pad > 0, JSON.stringify(room));
    await page.waitForTimeout(300);
    const tight = await fitRule(page, [FULL, "F&G 14 · Extreme Fear", "F&G 14"]);
    assert.equal(tight.expected, null, `no form fits (${JSON.stringify(tight)})`);
    assert.equal(tight.shown, null, "the chip is hidden");
    let h = await header(page);
    assert.equal(h.rows, 1, "the header stays on one row");
    assert.equal(h.height, Math.round(room.oneRow));
    assert.equal(await page.locator("#today-mood .mood-value").textContent(), "14", "the reading stays in the Market mood card");
    // Room again: the chip comes back.
    await setData(page, "Data: VALID · fresh · BTC 4h · as of 13:30");
    const back = await fitRule(page, [FULL, "F&G 14 · Extreme Fear", "F&G 14"]);
    assert.notEqual(back.shown, null, `the chip returns (${JSON.stringify(back)})`);
    assert.equal(back.shown, back.expected);
    h = await header(page);
    assert.equal(h.rows, 1);
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
  const wide = await openDesk({ width: 1570 });
  try {
    await setData(wide.page, "Data: VALID · fresh · BTC 4h · as of 21 Dec 13:30");
    const rule = await fitRule(wide.page, [FULL, "F&G 14 · Extreme Fear", "F&G 14"]);
    assert.notEqual(rule.shown, null, `chip visible at 1570 px (${JSON.stringify(rule)})`);
    assert.equal(rule.shown, rule.expected);
    assert.equal((await header(wide.page)).rows, 1);
    assert.deepEqual(wide.errors, []);
  } finally {
    await wide.page.close();
  }
});
