import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { DESK_TABS } from "../../apps/web/src/desk-state.mjs";
import { captureScreenshot, SCREENSHOT_VIEWPORTS, screenshotDir } from "./screenshots.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";

async function startServer() {
  const server = createServer(async (request, response) => {
    try {
      const pathname = new URL(request.url, "http://localhost").pathname;
      const path = resolve(root, "." + (pathname === "/" ? "/index.html" : pathname));
      const rel = relative(root, path);
      if (rel.startsWith(".." + sep) || rel === "..") throw new Error("outside root");
      const body = await readFile(path);
      response.writeHead(200, { "Content-Type": { ".html": "text/html", ".mjs": "application/javascript",
        ".css": "text/css" }[extname(path)] ?? "application/octet-stream" });
      response.end(body);
    } catch { response.writeHead(404); response.end(); }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return { server, origin: `http://127.0.0.1:${server.address().port}` };
}

test("UF1/UF3: Spot | Futures switch is shared by every tab, remembered, badged and order-free", async () => {
  const { server, origin } = await startServer();
  let browser;
  try {
    browser = quietAutoRefresh(await chromium.launch({ headless: true }));
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const apiCalls = [];
    // The local API is down: Futures views fail closed, nothing is invented.
    await page.route(`${API}/**`, (route) => {
      apiCalls.push(route.request().method());
      return route.fulfill({ status: 503, contentType: "application/json", body: "{}" });
    });
    await page.goto(`${origin}/`);
    // #590 review: one market switch, in the Charts toolbar.
    assert.equal(await page.evaluate(() => document.body.dataset.market), "spot");
    assert.equal(await page.locator("#desk-futures-badge").isHidden(), true);
    assert.equal(await page.locator("#futures-sizing").isHidden(), true);

    await page.getByRole("tab", { name: "Charts" }).click();
    await page.locator('#of-market [data-market="futures"]').click();
    assert.equal(await page.locator('#of-market [data-market="futures"]').getAttribute("aria-pressed"), "true");
    await page.getByRole("tab", { name: "Today" }).click();
    assert.equal(await page.locator("#desk-futures-badge").innerText(), "Research only — simulation, no account, live OFF");
    assert.equal(await page.locator("#today-rows").isHidden(), true, "Spot content is hidden in Futures mode");
    await page.locator("#futures-account").fill("1000");
    await page.locator("#futures-leverage").selectOption("3");
    await page.locator("#futures-entry").fill("100");
    await page.locator("#futures-stop").fill("88");
    await page.locator("#futures-maintenance").fill("1");
    await page.waitForFunction(() => /RESEARCH_PROPOSAL/.test(document.querySelector("#futures-sizing-result").textContent));
    const result = await page.locator("#futures-sizing-result").innerText();
    assert.match(result, /Margin \(USDT\)\s+27\.77/);
    assert.match(result, /Skip: liquidation/);
    assert.match(result, /Funding per 8h \(USDT\)\s+unavailable/);

    await page.getByRole("tab", { name: "Charts" }).click();
    // #652 F1: with the API down the Futures Single chart fails closed (an empty state, no candles).
    await page.locator("#chart-container .empty-state").first().waitFor();
    assert.equal(await page.locator("#chart-container .lw-root").count(), 0, "nothing drawn");
    assert.doesNotMatch(await page.locator("body").innerText(), /pending \(OF2\)/);
    assert.doesNotMatch(await page.locator("#desk-freshness").innerText(), /\bVALID\b|fresh/, "no Spot status under Futures");
    await page.reload();
    assert.equal(await page.evaluate(() => document.body.dataset.market), "futures", "remembered per browser");
    assert.equal(await page.locator("#desk-futures-badge").isVisible(), true);
    assert.equal(await page.getByRole("button", { name: /order|buy|sell/i }).count(), 0);
    assert.ok(apiCalls.every((method) => method === "GET" || method === "OPTIONS"), "desk never writes");

    if (screenshotDir()) {
      for (const viewport of SCREENSHOT_VIEWPORTS) {
        await page.setViewportSize(viewport);
        for (const tab of DESK_TABS) {
          await page.goto(`${origin}/index.html#${tab.id}`);
          await page.waitForLoadState("networkidle");
          assert.ok(await captureScreenshot(page, `futures-${tab.id}`, viewport));
        }
      }
    }
    await page.goto(`${origin}/index.html#charts`);
    await page.locator('#of-market [data-market="spot"]').click();
    assert.equal(await page.locator("#desk-futures-badge").isHidden(), true);
  } finally {
    await browser?.close();
    server.close();
  }
});
