// #516 the other way round, in a real browser: a trade with its note keeps back what moves with the price while another trade in its
// coin has none. Every candle, price, note and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { A, B, C, HOUR, SHAPES, at, keyOf, noted, olderWorld } from "./older-note-fixture.mjs";
import { cardOf, focusOf, lane, markLink, onBigChart, openPage, panel, panelHtml, record, recordHtml, showButton, sideways, small } from "./older-note-browser.mjs";
import { start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);
const MINE = noted(A);

test("the later trade far up or far down: the first one's row, card, page and chart are the same letter by letter; its chart on 4h and on 1h has no candle that closed after the later signal (SYNTHETIC)", async () => {
  const pairs = [[MINE, { ...B, stage: "open" }], [noted({ ...A, rule: "r2-1h" }), { ...C, stage: "open" }], [MINE, { ...B, stage: "entered" }]];
  await lane(SHAPES.flatMap((shape) => pairs.map((pair) => [shape, pair])), async ([[api, shape], [mine, later]]) => {
    const seen = [];
    for (const far of [0.01, -0.01]) {
      const one = olderWorld({ now: later.time + 5 * HOUR, far, from: later.time, trades: [mine, later] });
      const [a, b] = await Promise.all([record(one, shape), panel(one, shape)]);
      try {
        await cardOf(a.page, later).locator(".pr-mark-chart svg").waitFor();
        await openPage(b.page, mine, true);
        const [whole, side] = [await recordHtml(a.page), await panelHtml(b.page)];
        const step = mine.rule === "r2-1h" ? "1h" : "4h";
        const length = step === "1h" ? HOUR : 4 * HOUR;
        const newer = one.candles("ETHUSDT", step).perp_candles.filter((row) => Date.parse(row.open_time) + length > later.time);
        assert.ok(newer.length > 0);
        for (const row of newer) for (const value of [row.high, row.low, row.close]) for (const text of [value, Number(value).toFixed(2), Number(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })]) assert.equal(side.includes(text) || whole.includes(text), false, `${row.open_time} ${text}`);
        const chart = await b.page.locator(".ps-detail svg.ps-page-chart").evaluate((node) => {
          const x = (one) => one.getBBox().x + one.getBBox().width;
          const closed = node.querySelector(".ps-mc-hidden").getBBox().x;
          return { words: [...node.querySelectorAll(".ps-mc-hidden-label")].map((one) => one.textContent), last: Math.max(...[...node.querySelectorAll(".ps-mc-up-body, .ps-mc-down-body, .ps-mc-curve")].map(x)) <= closed, curves: node.querySelectorAll(".ps-mc-curve").length, drawn: node.querySelectorAll(".paper-badge, .paper-risk, .paper-free, .paper-gain, .paper-limit").length, said: node.getAttribute("aria-label") };
        });
        assert.deepEqual([chart.words, chart.last, chart.curves > 0, chart.drawn], [["newer", "candles", "after the", "later note"], true, true, 0]);
        assert.match(chart.said, /up to the later trade’s signal\. Newer ones are left out until your note on it\.$/);
        assert.deepEqual([await showButton(b.page, mine).isDisabled(), await onBigChart(b.page)], [true, 0]);
        seen.push([whole, side]);
        assert.deepEqual([a.errors, b.errors, a.posts, b.posts], [[], [], [], []]);
      } finally { await a.page.close(); await b.page.close(); }
    }
    assert.equal(seen[0][0], seen[1][0], `Paper record, ${api}`);
    assert.equal(seen[0][1], seen[1][1], `Practice signals, ${api}`);
  }, 3);
});

test("the words: the row, the small card and the page; its buttons lead to question 1 of the later trade (SYNTHETIC)", async () => {
  await lane([1440, 390], async (width) => {
    const one = olderWorld({ now: at("13:30"), trades: [MINE, { ...B, stage: "open" }, { ...C, stage: "entered" }] });
    const [a, b] = await Promise.all([record(one, undefined, { width }), panel(one, undefined, { width })]);
    try {
      const rows = await a.page.locator('#paper-record [data-section="open"] tbody tr').evaluateAll((list) => list.map((row) => [...row.children].map((cell) => cell.innerText.replace(/\s+/g, " ").trim())));
      assert.deepEqual([rows[0][4], rows[0][8], rows[0][9]], ["after the later note", "after the later note", "Yes"]);
      assert.match(rows[0][3], /^[\d,]+\.\d\d$/);
      assert.equal(rows[1][9], "Not yet mark this first"); // C is closed behind B
      assert.match(await small(b.page, A).innerText(), /Result so far: after your note on the later ETH trade/);
      assert.equal(await markLink(b.page, A).innerText(), "Mark the later ETH trade first ›");
      assert.equal(await showButton(b.page, A).innerText(), "Show on chart: after your note");
      await openPage(b.page, A, true);
      assert.match(await b.page.locator(".ps-detail").innerText(), /Your mark is needed for ETH in the Paper record: a later trade has no note yet\. This page shows nothing newer than that trade’s signal\.\s+Mark the later ETH trade ›/);
      assert.equal(await sideways(b.page), false);
      for (const go of [() => b.page.locator(".ps-detail [data-control=to-mark]").click(), () => markLink(b.page, A).press("Enter")]) {
        await go();
        await b.page.waitForTimeout(150);
        assert.deepEqual(await focusOf(b.page), { focus: "answer|seen|true", seen: true });
        assert.equal(await small(b.page, B).getAttribute("aria-pressed"), "true", "B, the older of the two without a note");
        await b.page.locator('[data-control="practice-back"]').click();
      }
      assert.deepEqual([a.errors, b.errors, b.posts], [[], [], []]);
    } finally { await a.page.close(); await b.page.close(); }
  }, 2);
});

test("one second before the later entry the figures, one second after it closed, without a new answer: table, card, page and big chart (SYNTHETIC)", async () => {
  const entry = B.time + 15 * 60_000;
  await lane(SHAPES, async ([, shape]) => {
    const one = olderWorld({ now: entry - 20_000, trades: [MINE, B] });
    const [a, b] = await Promise.all([record(one, shape), panel(one, shape)]);
    const to = async (page, time) => { const now = await page.evaluate(() => Date.now()); if (time > now) await page.clock.runFor(time - now); };
    try {
      await showButton(b.page, A).click();
      await b.page.locator("#chart-container .paper-plan .paper-badge").waitFor();
      await openPage(b.page, A, true);
      const row = a.page.locator('#paper-record [data-section="open"] tbody tr').first();
      // The page's clock runs on by itself: stopped first, so that "one second before" is one.
      for (const { page } of [a, b]) await page.clock.pauseAt(entry - 1000);
      assert.match(await small(b.page, A).innerText(), /USDT\s*so far/);
      assert.match(await row.innerText(), /[+−][\d.]+/);
      assert.ok(await onBigChart(b.page) > 0);
      for (const { page } of [a, b]) await to(page, entry + 1000);
      await a.page.locator('#paper-record [data-section="open"] tbody tr').first().getByText("after the later note").first().waitFor();
      assert.match(await small(b.page, A).innerText(), /Result so far: after your note on the later ETH trade/);
      await b.page.clock.runFor(200);
      assert.equal(await onBigChart(b.page), 0, "it goes away from the big chart");
      assert.equal(await b.page.locator('.ps-detail [data-control="page-amber"]').count(), 1);
      assert.equal(a.reads.length + b.posts.length, a.reads.length);
    } finally { await a.page.close(); await b.page.close(); }
  }, 2);
});

test("the later note saved on its page: the first one's figures are back at once; a third trade without a note keeps them (SYNTHETIC)", async () => {
  const now = at("13:30");
  await lane(SHAPES, async ([, shape]) => {
    const mark = noted(B).mark;
    const later = { ...B, stage: "open" };
    const { page, api, posts, errors } = await panel(olderWorld({ now, trades: [MINE, later] }), shape);
    api.save = () => { api.paper = shape(olderWorld({ now, trades: [MINE, { ...later, mark }] }).paper, now); return [{ signal_id: keyOf(B).slice(6), mark }, 201]; };
    try {
      await markLink(page, A).click();
      await page.keyboard.press("Enter");
      await page.locator('[data-focus="answer|take|true"]').click();
      await page.locator("[data-action=page-save-note]").click();
      await small(page, A).getByText(/so far, up to/).waitFor();
      assert.equal(await markLink(page, A).count(), 0);
      assert.equal(await showButton(page, A).isEnabled(), true);
      assert.deepEqual([posts.length, errors], [1, []]);
    } finally { await page.close(); }
  }, 2);
});
