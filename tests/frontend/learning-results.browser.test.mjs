// #672 UI Bundle 12: learning screens in My results, in the browser. Every
// API response below is SYNTHETIC (labelled; not market data or real
// results). No network is used. Only GET is allowed through, except the one
// C-112 link POST in the tests that route it (`post`).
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

import { candidates, ENTRY, ID, journal, link, links, outcomes, score, scoreboard } from "./learning-fixture.mjs";
import { futuresEntry, SHA } from "./futures-decision-fixture.mjs";

async function openResults({ routes = {}, post = null, width = 1440 } = {}) {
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
    requests.push({ method: request.method(), path: url.pathname, search: url.search, body: request.postData() });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (request.method() === "POST" && post && url.pathname.endsWith("/signal-links")) return post(json, url, JSON.parse(request.postData()));
    if (request.method() !== "GET") return json({ code: "TEST_WRITE_REFUSED" }, 405);
    for (const [pattern, reply] of Object.entries(routes)) if (url.pathname.endsWith(pattern)) return reply(json, url);
    if (url.pathname.endsWith("/owner-outcomes/score")) return json(score);
    if (url.pathname.endsWith("/signal-outcomes/scoreboard")) return json(scoreboard());
    if (url.pathname.endsWith("/signal-outcomes")) return json(outcomes());
    if (url.pathname.endsWith("/signal-links")) return json({ label: "RESEARCH — NOT PROVEN", items: links[url.pathname.split("/").at(-2)] ?? [], superseded: 0 });
    if (url.pathname.endsWith("/signal-candidates")) return json(candidates());
    if (url.pathname.endsWith("/decision-journal")) return json(journal());
    if (url.pathname === `/api/signals/${ID.linkedNoOutcome}`) return json({ label: "RESEARCH_NOT_ACTIONABLE", signal: { signal_id: ID.linkedNoOutcome, strategy_id: "trend-daily-regime", strategy_version: "1", symbol: "BTCUSDT", timeframe: "1d", market: "spot", side: "BUY", qualification_authorized: false, approval_authorized: false, execution_authorized: false } });
    if (url.pathname.endsWith("/symbols")) return json({ instruments: [{ instrument_id: "PAXG-USDT-SPOT", symbol: "PAXGUSDT" }, { instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT" }] });
    return json({ code: "TEST_NOT_ROUTED" }, 404);
  });
  await page.goto(`${origin}/#my-results`);
  // The decisions section is drawn last (after the scoreboard and outcomes). It starts empty, before
  // My results loads its module, so wait for real content, not just the absence of "Reading…" (CI race).
  await page.waitForFunction(() => { const text = document.querySelector("#learning-decisions")?.textContent ?? ""; return text.trim().length > 0 && !/Reading from the local research API/.test(text); });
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

test("#672 L1.2 outcomes: settled and pending (LM1d include_pending) with filters, detail, View on chart, and the served replayed-exit flag", async () => {
  const { page, requests } = await openResults();
  try {
    assert.ok(requests.some((request) => request.path === "/api/research/signal-outcomes" && request.search === "?include_pending=true"), "the API's pending option");
    const rows = page.locator("#learning-outcomes tr.lr-outcome");
    const pending = page.locator("#learning-outcomes tr.lr-pending");
    assert.equal(await rows.count(), 3);
    assert.equal(await pending.count(), 1);
    // #678 review: a neutral heading; each result states its basis.
    assert.deepEqual(await page.locator("#learning-outcomes th").allInnerTexts(), ["Signal time (UTC)", "Strategy", "Coin", "Side", "Outcome", "Result", "Flags", ""]);
    // Pending (newest signal first): status "pending" as served, no result, no flag.
    assert.match(await page.locator("#learning-outcomes tbody tr").first().innerText(), /2026-12-11 00:00\s+ema-cross-1d v1\s+PAXGUSDT 1d\s+NO_TRADE\s+pending\s+—\s+—\s+View on chart/);
    assert.doesNotMatch(await pending.innerText(), /%|net|after costs/, "a pending signal shows no result");
    assert.match(await rows.nth(0).innerText(), /XAUUSDT 1d \(Futures\)\s+SELL\s+settled · SIGNAL_EXIT\s+-0\.45% net after costs and funding\s+replayed exit differs/);
    assert.match(await rows.nth(1).innerText(), /BUY\s+settled · SIGNAL_EXIT\s+1\.92% net after costs and funding\s+—/, "a TRADE row: net after costs and funding; served flag false shows —");
    assert.match(await rows.nth(2).innerText(), /NO_TRADE\s+settled · horizon\s+1 \/ 5 \/ 20 bars: 0\.13% \/ -2\.07% \/ 3\.18% close-to-close, no costs/, "a HORIZON row: close-to-close, no costs");
    assert.doesNotMatch(await rows.nth(2).innerText(), /net|after costs/, "a HORIZON row never claims costs or net");
    assert.equal(await page.locator("#learning-outcomes .lr-flag").count(), 1, "only the served replay_exit_differs: true is flagged");
    assert.equal(await page.locator("#learning-outcomes .lr-not-served").count(), 0, "nothing is 'not served yet' any more");
    const link = rows.nth(1).locator("a.lr-chart-link");
    assert.equal(await link.getAttribute("href"), "./?instrument=PAXG-USDT-SPOT&timeframe=1d#charts");
    assert.match(await rows.nth(0).innerText(), /Futures: Charts › Futures/, "no deep link for Futures");
    assert.match(await page.locator("#learning-outcomes").innerText(), /Showing 3 settled of 3 read \(3 stored\) and 1 pending of 1 read \(1 found\)/);
    // Detail: both served exit times, nothing compared in the browser.
    await rows.nth(0).click();
    assert.match(await page.locator("#learning-outcomes .lr-outcome-detail").innerText(), /Replayed exit vs the stored EXIT record: differs — stored EXIT signal closed 2026-12-09 00:00 UTC; replayed exit 2026-12-10 00:00 UTC\./);
    await rows.nth(0).click(); // close
    await rows.nth(1).click();
    const detail = await page.locator("#learning-outcomes .lr-outcome-detail").innerText();
    assert.match(detail, /Exit \(replayed rule\)\s+2026-12-03 00:00 UTC at 2702\.3 · SIGNAL_EXIT/);
    assert.match(detail, /Net return \(after costs and funding\)\s+1\.92%/);
    assert.match(detail, /Gross return \(price only, before costs and funding\)\s+2\.22%/, "gross states it is before costs");
    assert.match(detail, /Replayed exit vs the stored EXIT record: the same — stored EXIT signal closed 2026-12-03 00:00 UTC; replayed exit 2026-12-03 00:00 UTC\./);
    await rows.nth(1).click(); // close
    await rows.nth(2).click();
    const horizon = await page.locator("#learning-outcomes .lr-outcome-detail").innerText();
    assert.match(horizon, /After 20 bars \(close-to-close, no costs\)\s+3\.18%/, "the HORIZON detail states its basis");
    assert.match(horizon, /Replayed exit vs the stored EXIT record: not applicable/);
    assert.doesNotMatch(horizon, /Net return|after costs/);
    // Filters.
    await page.locator('[data-control="learning-outcome-market"]').selectOption("usdm");
    assert.equal(await rows.count(), 1);
    assert.equal(await pending.count(), 0);
    await page.locator('[data-control="learning-outcome-market"]').selectOption("");
    await page.locator('[data-control="learning-outcome-coin"]').selectOption("PAXGUSDT");
    assert.equal(await rows.count(), 2);
    assert.equal(await pending.count(), 1);
    assert.deepEqual(await page.locator('[data-control="learning-outcome-status"] option').allInnerTexts(), ["all", "settled", "pending"], "the served statuses");
    await page.locator('[data-control="learning-outcome-status"]').selectOption("pending");
    assert.equal(await rows.count(), 0);
    assert.equal(await pending.count(), 1);
  } finally {
    await page.close();
  }
});

test("#672 L1.3 decisions vs signals: served classification, outcome and linked-after-outcome mark; comparison with the served excluded counts; nothing posted without a click", async () => {
  const { page, requests } = await openResults();
  try {
    const rows = page.locator("#learning-decisions tr.lr-decision");
    await rows.nth(2).waitFor();
    assert.equal(await rows.count(), 3);
    const linked = await rows.nth(0).innerText();
    assert.match(linked, /2026-12-06 09:05\s+PAXG-USDT-SPOT 1d\s+TRADE_INTENT\s+ema-cross-1d v1 · PAXGUSDT 1d · BUY\s+FOLLOWED\s+1\.92% net after costs and funding\s+linked 2026-12-06 09:06 UTC linked after outcome not counted\s+Link another/);
    assert.equal(await rows.nth(0).getAttribute("data-after-outcome"), "true", "the served mark");
    assert.match(await rows.nth(1).innerText(), /NO_TRADE\s+trend-daily-regime v1 · BTCUSDT 1d · BUY\s+SKIPPED\s+no outcome stored\s+linked 2026-12-06 09:06 UTC · after-outcome check once its outcome is stored/, "served null: decided once the outcome is stored");
    assert.match(await rows.nth(2).innerText(), /TRADE_INTENT\s+—\s+—\s+—\s+Link to signal/);
    assert.equal(await page.locator("#learning-decisions .lr-not-served").count(), 0);
    const comparison = await page.locator("#learning-decisions .lr-comparison").innerText();
    assert.match(comparison, /Current decision–signal links: 2 \(1 waiting for their signal's outcome; 1 linked after the outcome was known, shown but not counted\)/);
    assert.match(comparison, /ema-cross-1d v1 · Spot PAXGUSDT 1d\s+2 · mean net after costs and funding 8\.55%[^\n]* · 1 linked after outcome, not counted\s+1 · mean net after costs and funding 3\.10%\s+0\s+0 \(counted, not compared\)/);
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is posted until a link is confirmed");
    assert.ok(!requests.some((request) => request.path.endsWith("/signal-candidates")), "candidates are read only when the dialog opens");
  } finally {
    await page.close();
  }
});

test("#672 L2 link dialog: served candidates (time, side, status, already linked, after-outcome warning); one POST only after Confirm; the served classification is shown and the section re-read", async () => {
  const posts = [];
  let linkedNow = false;
  const { page, requests } = await openResults({
    routes: { "/signal-outcomes/scoreboard": (json) => (linkedNow ? json({ code: "SIGNAL_OUTCOMES_STORAGE_UNAVAILABLE", title: "Unavailable" }, 503) : json(scoreboard())),
      "/signal-links": (json, url) => {
      const entry = url.pathname.split("/").at(-2);
      const items = entry === ENTRY.unlinked && linkedNow ? [link(ENTRY.unlinked, ID.open, "FOLLOWED", "BUY")] : links[entry] ?? [];
      return json({ label: "RESEARCH — NOT PROVEN", items, superseded: 0 });
    } },
    post: (json, url, body) => {
      posts.push({ path: url.pathname, body });
      linkedNow = true;
      return json({ label: "RESEARCH — NOT PROVEN", created: true, link: link(ENTRY.unlinked, body.signal_id, "FOLLOWED", "BUY") }, 201);
    },
  });
  try {
    await page.locator(`#learning-decisions button.lr-link-button[data-entry="${ENTRY.unlinked}"]`).click();
    const dialog = page.getByRole("dialog", { name: "Link decision to a signal" });
    await dialog.locator(".lr-candidate").first().waitFor();
    assert.ok(requests.some((request) => request.method === "GET" && request.path === `/api/research/decision-journal/${ENTRY.unlinked}/signal-candidates`));
    assert.match(await dialog.locator(".lr-dialog-decision").innerText(), /Decision: TRADE_INTENT · no instrument recorded · recorded 2026-12-04 08:30 UTC/);
    const options = dialog.locator(".lr-candidate");
    assert.equal(await options.count(), 3);
    assert.match(await options.nth(0).innerText(), /ema-cross-1d v1 · BUY Spot PAXGUSDT 1d · 2026-12-04 00:00 UTC open$/);
    assert.match(await options.nth(1).innerText(), /BUY Spot PAXGUSDT 1d · 2026-11-27 00:00 UTC settled outcome already known — will not count in the comparison/);
    assert.match(await options.nth(2).innerText(), /trend-daily-regime v1 · BUY Spot BTCUSDT 1d · 2026-11-25 00:00 UTC open already linked/);
    assert.equal(await dialog.locator(".lr-after-outcome").count(), 1, "only the served linked_after_outcome_if_linked_now: true is marked");
    assert.equal(await options.nth(2).locator("input").isDisabled(), true, "already linked: not selectable");
    const confirm = dialog.getByRole("button", { name: "Confirm link" });
    assert.equal(await confirm.isDisabled(), true, "nothing to confirm before a choice");
    assert.equal(posts.length, 0);
    await options.nth(1).locator("input").check();
    await confirm.click();
    await dialog.locator(".lr-dialog-status .lr-class").waitFor();
    assert.deepEqual(posts, [{ path: `/api/research/decision-journal/${ENTRY.unlinked}/signal-links`, body: { signal_id: ID.trade } }], "exactly one POST, the chosen signal only");
    assert.match(await dialog.locator(".lr-dialog-status").innerText(), /^Saved\. Classification: FOLLOWED · after-outcome check once its outcome is stored\.$/, "the served classification and mark");
    assert.equal(await confirm.isDisabled(), true, "no second POST from the same dialog");
    await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
    await page.waitForFunction(() => document.querySelectorAll("#learning-decisions tr.lr-decision").length === 3 && /FOLLOWED/.test(document.querySelectorAll("#learning-decisions tr.lr-decision")[2].innerText));
    assert.equal(await page.locator("dialog.lr-dialog").count(), 0);
    assert.ok(requests.filter((request) => request.method === "POST").length === 1);
    // The re-read scoreboard failed: the comparison says so; the scoreboard section keeps its own read and filters.
    assert.match(await page.locator("#learning-decisions .lr-comparison").innerText(), /The scoreboard could not be read, so no comparison is shown/);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.locator('[data-control="learning-board-market"]').selectOption("usdm");
    assert.equal(await page.locator("#learning-scoreboard tr.lr-group").count(), 1);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("#672 L2 fail closed: a refused POST shows its served code and never 'Saved'; invalid candidates (an authority flag, a missing field) list nothing", async () => {
  const { page } = await openResults({ post: (json) => json({ code: "SIGNAL_LINK_ORIGIN_REQUIRED", title: "Signal link request rejected" }, 403) });
  try {
    await page.locator(`#learning-decisions button.lr-link-button[data-entry="${ENTRY.unlinked}"]`).click();
    const dialog = page.getByRole("dialog");
    await dialog.locator(".lr-candidate input").first().check();
    await dialog.getByRole("button", { name: "Confirm link" }).click();
    await dialog.locator(".lr-dialog-status.lr-error").waitFor();
    assert.equal(await dialog.locator(".lr-dialog-status").innerText(), "Signal link request rejected [SIGNAL_LINK_ORIGIN_REQUIRED]");
    assert.doesNotMatch(await dialog.innerText(), /Saved/);
  } finally {
    await page.close();
  }
  for (const [name, change] of [["an authority flag", { execution_authorized: true }], ["already_linked missing", { already_linked: undefined }], ["a status the API does not serve", { outcome_status: "won" }]]) {
    const bad = await openResults({ routes: { "/signal-candidates": (json) => { const body = candidates(); Object.assign(body.items[1], change); return json(body); } } });
    try {
      await bad.page.locator(`#learning-decisions button.lr-link-button[data-entry="${ENTRY.unlinked}"]`).click();
      const dialog = bad.page.getByRole("dialog");
      assert.match(await dialog.locator("[role=alert]").innerText(), /Invalid signal candidates response/, name);
      assert.equal(await dialog.locator(".lr-candidate").count(), 0, `${name}: no candidate is listed`);
      assert.equal(await dialog.getByRole("button", { name: "Confirm link" }).isDisabled(), true);
    } finally {
      await bad.page.close();
    }
  }
});

test("#672 L3 fail closed and empty: an API error shows its served code and reason and no figures; empty stores say what will appear", async () => {
  const failing = await openResults({ routes: {
    "/signal-outcomes/scoreboard": (json) => json({ code: "SIGNAL_OUTCOMES_STORAGE_UNAVAILABLE", title: "Signal outcome request rejected" }, 503),
    "/signal-outcomes": (json) => json({ label: "RESEARCH — NOT PROVEN", total: 0, items: [], pending: [], pending_total: 0, pending_scan_complete: true }),
    "/decision-journal": (json) => json({ items: [], next_cursor: null }),
  } });
  try {
    const board = failing.page.locator("#learning-scoreboard");
    assert.match(await board.locator("[role=alert]").innerText(), /^Signal outcome request rejected \[SIGNAL_OUTCOMES_STORAGE_UNAVAILABLE\]$/);
    assert.equal(await board.locator("table").count(), 0, "no stale figures");
    assert.match(await failing.page.locator("#learning-outcomes").innerText(), /No signal outcomes and no pending signals yet\. A signal appears here once/);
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
  // LM1d fields are required: an outcome without its served replayed-exit lookup is not shown.
  const noLookup = await openResults({ routes: { "/signal-outcomes": (json) => { const body = outcomes(); delete body.items[1].stored_exit_lookup; return json(body); } } });
  try {
    assert.match(await noLookup.page.locator("#learning-outcomes [role=alert]").innerText(), /Invalid signal outcomes response/);
  } finally {
    await noLookup.page.close();
  }
  // 1170 px: wide learning tables scroll inside their card, never the page.
  const narrow = await openResults({ width: 1170 });
  try {
    const { scrollW, clientW } = await narrow.page.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth }));
    assert.ok(scrollW <= clientW, `no sideways page scroll at 1170 (${scrollW} > ${clientW})`);
  } finally {
    await narrow.page.close();
  }
});

test("#673 My results: a Futures decision (C-107v3) shows its coin and direction as served, in the table and the link dialog", async () => {
  const entry = futuresEntry({ request_id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd", symbol: "BTCUSDT", interval: "4h", viewed_files: { ...SHA }, declared_action: "EXTERNAL_TRADE_INTENT",
    direction: "SHORT", declared_at: new Date().toISOString(), note: "" });
  const { page } = await openResults({ routes: { "/decision-journal": (json) => json({ items: [entry], next_cursor: null }) } });
  try {
    const row = page.locator("#learning-decisions tr.lr-decision");
    assert.equal(await row.count(), 1);
    assert.match(await row.innerText(), /BTCUSDT 4h \(Futures\)\s+EXTERNAL_TRADE_INTENT · SHORT\s+—\s+—\s+—\s+Link to signal/);
    await row.locator("button.lr-link-button").click();
    assert.match(await page.getByRole("dialog").locator(".lr-dialog-decision").innerText(), /^Decision: EXTERNAL_TRADE_INTENT · SHORT · BTCUSDT 4h \(Futures\) · recorded /);
  } finally {
    await page.close();
  }
});
