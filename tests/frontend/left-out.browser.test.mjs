// #516 "Signals the record did not take" in a real browser: each reason opens its signals in place. Every signal is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { REASONS, UPDATED, leftBody, several } from "./left-out-fixture.mjs";
import { A, B, HOUR, noted, olderWorld } from "./older-note-fixture.mjs";
import { lane, record, sideways } from "./older-note-browser.mjs";
import { NOW } from "./signal-lists-fixture.mjs";
import { start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);
const SHOTS = process.env.LOSS_STATISTICS_SHOTS; // a folder: pictures are written there
const left = (page) => page.locator('#paper-record [data-section="left"]');
const button = (page, reason) => left(page).locator(`[data-reason="${reason}"] button`);
const listed = (page) => left(page).locator("li").evaluateAll((all) => all.map((one) => one.dataset.signal));
const open = (body, options = {}) => record({ paper: body, now: NOW }, undefined, options);
const focus = (page) => page.evaluate(() => document.activeElement?.dataset?.focus ?? null);

test("0, 1, 10, 11, 18 and 25 signals: closed at first, the ten newest, then more; by mouse and by keyboard (SYNTHETIC)", async () => {
  const sizes = [0, 1, 10, 11, 18, 25];
  const body = leftBody({ record: REASONS.flatMap((reason, at) => several(reason, sizes[at], { from: 1 + at * 30 })) });
  await lane([1440, 390], async (width) => {
    const { page, errors, posts } = await open(body, { width });
    try {
      const rows = await left(page).locator("tbody tr:not(.pr-left-signals)").evaluateAll((all) => all.map((one) => [one.cells[1].textContent, Boolean(one.querySelector("button"))]));
      assert.deepEqual(rows, sizes.map((size) => [String(size), size > 0]));
      assert.equal(await left(page).locator("li").count(), 0);
      assert.equal(await left(page).locator('[data-part="left-foot"]').textContent(), "65 signals, last check 12 Jan, 13:31. The numbers can grow after each check. Press a row to see its signals.");
      for (const [at, size] of sizes.entries()) {
        if (!size) continue;
        const own = button(page, REASONS[at]);
        assert.equal(await own.getAttribute("aria-expanded"), "false");
        await own.focus();
        await page.keyboard.press(at % 2 ? "Enter" : "Space");
        assert.deepEqual([await own.getAttribute("aria-expanded"), await focus(page)], ["true", `left|${REASONS[at]}`]);
        const area = page.locator(`#${await own.getAttribute("aria-controls")}`);
        assert.equal(await area.locator("li").count(), Math.min(10, size));
        assert.equal(await area.locator(".pr-left-more").count(), size > 10 ? 1 : 0);
        if (size > 10) {
          const said = () => area.locator(".pr-left-more").innerText().then((text) => text.replace(/\s+/g, " ").trim());
          assert.equal(await said(), `Show ${Math.min(10, size - 10)} more 10 of ${size} shown, newest first`);
          const next = await area.locator(".pr-left-more button").getAttribute("data-focus");
          await area.locator(".pr-left-more button").focus();
          await page.keyboard.press("Enter");
          assert.equal(await area.locator("li").count(), Math.min(20, size));
          assert.equal(await focus(page), size > 20 ? next : `left-page|${await area.locator("li").nth(10).getAttribute("data-signal")}`, "the focus stays in the list");
          if (size > 20) await area.locator(".pr-left-more button").click();
          assert.equal(await said(), `${size} of ${size} shown, newest first`);
        }
      }
      assert.equal(await left(page).locator("li").count(), 65, "several rows are open at once");
      // A press anywhere on the row closes it.
      await left(page).locator(`[data-reason="${REASONS[1]}"] td`).click({ force: true }); // the button's own area covers the row
      assert.equal(await button(page, REASONS[1]).getAttribute("aria-expanded"), "false");
      const spoken = await left(page).locator("li button").first().getAttribute("aria-label");
      assert.match(spoken, /^Open [A-Z]+ (Buy|Sell), \d+ Jan, \d\d:\d\d$/);
      const sizesNow = await left(page).evaluate((node) => [...node.querySelectorAll(".pr-left-row, li button, .pr-left-more button")].map((one) => one.getBoundingClientRect().height));
      assert.ok(Math.min(...sizesNow) >= (width === 390 ? 44 : 32), String(Math.min(...sizesNow)));
      if (width === 390) assert.equal(await left(page).locator("li").first().evaluate((one) => one.querySelector(".pr-left-time").getBoundingClientRect().top >= one.querySelector(".pr-left-rule").getBoundingClientRect().bottom - 1), true, "the time stands under the rule");
      assert.equal(await sideways(page), false);
      assert.deepEqual([errors, posts], [[], []]);
    } finally { await page.close(); }
  });
});

test("new data while a row is open: it stays open, and the focus too (SYNTHETIC)", async () => {
  const first = several(REASONS[2], 12);
  const { page, api, errors } = await open(leftBody({ record: first }));
  try {
    await button(page, REASONS[2]).click();
    const third = left(page).locator("li button").nth(2);
    const own = await third.getAttribute("data-focus");
    await third.focus();
    api.paper = leftBody({ record: first, today: several(REASONS[2], 2, { end: UPDATED + 6 * HOUR }), checked: "2027-01-12T08:16:00Z" });
    await page.clock.runFor(65_000);
    await left(page).getByText("14 signals, last check 12 Jan, 13:46.").waitFor();
    assert.deepEqual([await focus(page), await button(page, REASONS[2]).getAttribute("aria-expanded"), (await listed(page)).length], [own, "true", 10]);
    assert.match(await left(page).innerText(), /Show 4 more\s+10 of 14 shown, newest first/);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the names are not there: the number stays and the row says so (SYNTHETIC)", async () => {
  const { page } = await open(leftBody({ counts: { [REASONS[2]]: 17, [REASONS[0]]: 18 }, named: false, today: several(REASONS[2], 1, { end: UPDATED + 3 * HOUR }) }));
  try {
    await button(page, REASONS[2]).click();
    await button(page, REASONS[0]).click();
    assert.deepEqual(await left(page).locator('[data-part="left-unnamed"]').allTextContents(), ["These 18 signals can’t be named now. The number itself is right.", "1 of 18 signals is listed. The other 17 can’t be named now. The number itself is right."]);
    assert.equal(await left(page).locator("li").count(), 1);
  } finally { await page.close(); }
});

test("a later signal in a coin whose trade waits for a note: the same card far up and far down; its page is closed; after the note the amber line is gone (SYNTHETIC)", async () => {
  const reason = "over 2% at risk on this side";
  const later = { ...B, stage: "not-taken" };
  const world = (far, older = { ...A, stage: "open" }) => olderWorld({ trades: [older, later, { ...B, coin: "SOLUSDT", stage: "not-taken" }], now: B.time + 5 * HOUR, far, change: (b) => { b.record.main_result.group.skipped = { [reason]: 2 }; } });
  await lane([1440, 390], async (width) => {
    const seen = [];
    for (const far of [0.02, -0.02]) {
      const { page, api, errors, posts } = await record(world(far), undefined, { width });
      try {
        await button(page, reason).click();
        seen.push(await left(page).evaluate((node) => node.outerHTML));
        const own = left(page).locator("li").filter({ hasText: "ETH" });
        assert.match((await own.innerText()).replace(/\s+/g, " "), /^ETH Buy Back to the average · R2 · 1-hour 12 Jan, 14:30 Open › Its page opens after your note on the older ETH trade\.$/);
        assert.equal(await left(page).locator(".pr-left-closed").count(), 1, "only in the coin of that trade");
        assert.doesNotMatch(await left(page).evaluate((node) => node.outerHTML), /\d[.,]\d|USDT\b(?!:)|%(?! at risk| of the account in open trades)|would have made|win|loss/i, "no price and no result in any text, tooltip, attribute or spoken text");
        if (SHOTS && far > 0) await left(page).screenshot({ path: `${SHOTS}/not-taken-open-${width}.png`, style: "header,.desk-header{visibility:hidden}" });
        if (far > 0) {
          const { now } = world(far);
          api.paper = world(far, noted({ ...A, stage: "open" }, 200)).paper;
          await page.clock.runFor(65_000);
          await page.waitForFunction(() => !document.querySelector(".pr-left-closed"));
          assert.equal(await left(page).locator("li").count(), 2);
          assert.ok(now);
        } else {
          await own.getByRole("button", { name: "Open ETH Buy, 12 Jan, 14:30" }).click();
          await page.locator(".ps-detail .ps-title").waitFor();
          assert.match(await page.locator(".ps-detail").innerText(), /The chart opens after your note\./);
        }
        assert.deepEqual([errors, posts], [[], []]);
      } finally { await page.close(); }
    }
    assert.equal(seen[0], seen[1]);
  });
});

test("'Open ›' opens the right page, also when another coin and strategy are chosen there; no sideways scrolling, also in another font (SYNTHETIC)", async () => {
  const body = leftBody({ record: several(REASONS[2], 3) });
  const font = (page) => page.addInitScript(() => document.addEventListener("DOMContentLoaded", () => { const style = document.createElement("style"); style.textContent = "#paper-record * { font-family: 'Courier New', 'Liberation Mono', monospace !important; }"; document.head.append(style); }));
  await lane([[1440, null], [390, font], [1440, font], [2600, font]], async ([width, before]) => {
    const { page, errors } = await open(body, { width, before, filter: { show: "WIN", list: "T1", coin: "BNBUSDT", timeframe: "15m" } });
    try {
      await button(page, REASONS[2]).click();
      assert.equal(await sideways(page), false);
      assert.equal(await left(page).evaluate((node) => node.scrollWidth > node.clientWidth), false);
      const row = left(page).locator("li").nth(1);
      const [, coin] = (await row.getAttribute("data-signal")).split(":");
      await row.getByRole("button").click();
      await page.locator(".ps-detail .ps-title").waitFor();
      assert.match(await page.locator(".ps-detail .ps-title").first().innerText(), new RegExp(`^${coin} PERP`));
      assert.match(await page.locator(".ps-detail").innerText(), /not taken · signal candle closed 12 Jan, 03:30/);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }, 2);
});
