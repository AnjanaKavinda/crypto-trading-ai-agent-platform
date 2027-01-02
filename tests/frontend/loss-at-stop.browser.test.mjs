// #516 "Loss at the stop with costs" in a real browser: the page and the card "Your mark is needed", and the big chart while its tab is
// hidden. Every trade, candle and figure is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { A, B, HOUR, asNewApi, at, keyOf, noted, olderWorld } from "./older-note-fixture.mjs";
import { cardOf, idle, lane, openPage, panel, record, sideways, small } from "./older-note-browser.mjs";
import { lossOf, withLoss } from "./loss-at-stop-fixture.mjs";
import { start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);
const SHOTS = process.env.LOSS_STATISTICS_SHOTS; // a folder: pictures are written there
const FORBIDDEN = /maximum|largest loss|full loss|lose at most|loss at most/i;
const MARK = (loss) => `Loss at the stop with costs: about ${loss.total} USDT (${loss.planned} and ${loss.costs} costs). Funding, or a price jump past the stop, can make it larger.`;
const onPage = (page) => page.locator('.ps-side-col [data-part="trade"]').evaluate((box) => ({ rows: [...box.querySelectorAll(".ps-loss-row")].map((row) => row.outerHTML), words: [...box.querySelectorAll("p")].map((p) => p.outerHTML).filter((html) => /price jump/.test(html)), text: box.innerText }));
const line = (card) => card.locator('[data-part="loss-with-costs"]');

test("each state on the page and on the mark card; the small cards are unchanged, letter by letter (SYNTHETIC)", async () => {
  const later = at("13:30");
  const STATES = [["waiting", [B], at("09:07"), true], ["passed", [B], at("09:20"), true], ["entered", [{ ...B, stage: "entered" }], later, true], ["open", [{ ...B, stage: "open" }], later, true],
    ["entered, noted", [noted({ ...B, stage: "entered" })], later, true], ["open, notes off", [{ ...B, stage: "open" }], later, true, (b) => { b.marks.status = "OFF"; }], ["left out", [{ ...B, stage: "left-out" }], at("09:07"), false],
    ["ended", [{ ...B, stage: "ended" }], later, false], ["ended, noted", [noted({ ...B, stage: "ended" })], later, false], ["closed, waiting", [{ ...A, stage: "open" }, B], at("09:07"), false],
    ["closed, entered", [{ ...A, stage: "open" }, { ...B, stage: "entered" }], later, false], ["closed, ended", [{ ...A, stage: "open" }, { ...B, stage: "ended" }], later, false]];
  await lane(STATES, async ([said, trades, now, shown, change = () => {}]) => {
    const one = olderWorld({ trades, now, change });
    const [a, b, bare] = await Promise.all([record(one, withLoss), panel(one, withLoss), panel(one)]);
    try {
      const own = lossOf(0);
      const card = cardOf(a.page, B);
      assert.equal(await card.count(), 1, said);
      assert.equal(await line(card).count(), shown ? 1 : 0, said);
      if (shown) {
        assert.equal((await line(card).innerText()).trim(), MARK(own), said);
        assert.equal(await card.evaluate((node) => node.querySelector(".pr-figures").nextElementSibling === node.querySelector('[data-part="loss-with-costs"]')), true, "right under the four figures");
      }
      assert.equal(await small(b.page, B).evaluate((node) => node.outerHTML), await small(bare.page, B).evaluate((node) => node.outerHTML), `${said}: the small card`);
      await openPage(b.page, B);
      const { rows, words, text } = await onPage(b.page);
      assert.deepEqual([rows.length, words.length], shown ? [2, 1] : [0, 0], said);
      if (shown) assert.match(text, new RegExp(`Costs, if the stop is hit\\s+about −${own.costs} USDT\\s+Loss at the stop with costs\\s+about −${own.total} USDT`));
      const closed = said.startsWith("closed");
      for (const html of [await card.evaluate((node) => node.outerHTML), await b.page.locator("#practice-signals").evaluate((node) => node.outerHTML)]) {
        assert.doesNotMatch(html, FORBIDDEN, said);
        if (closed) for (const value of Object.values(lossOf(1)).slice(0, 3)) assert.equal(html.includes(value), false, `${said}: ${value}`);
      }
      assert.deepEqual([a.errors, b.errors, a.posts, b.posts], [[], [], [], []]);
    } finally { await Promise.all([a, b, bare].map(({ page }) => page.close())); }
  }, 3);
});

test("a trade without a note, far up and far down, over two days: the line is equal, letter by letter (SYNTHETIC)", async () => {
  const seen = [];
  await lane([0.02, -0.02].flatMap((far) => [6, 26, 46].map((hours) => [far, hours])), async ([far, hours]) => {
    const one = olderWorld({ trades: [{ ...A, stage: "open" }], now: A.time + hours * HOUR, far });
    const [a, b] = await Promise.all([record(one, withLoss), panel(one, withLoss)]);
    try {
      await openPage(b.page, A);
      const { rows, words } = await onPage(b.page);
      seen.push(JSON.stringify([await line(cardOf(a.page, A)).evaluate((node) => node.outerHTML), rows, words]));
    } finally { await a.page.close(); await b.page.close(); }
  }, 3);
  assert.deepEqual([seen.length, new Set(seen).size], [6, 1]);
});

test("price past the stop without an exit: the line is unchanged; with its exit the line goes in the drawing that says it ended (SYNTHETIC)", async () => {
  const now = A.time + 6 * HOUR;
  const world = (given) => olderWorld({ now, ...given });
  const open = world({ trades: [{ ...A, stage: "entered" }] });
  const past = world({ trades: [{ ...A, stage: "entered" }], far: -0.03 });
  const ends = withLoss(world({ trades: [{ ...A, stage: "ended", exit: "stop" }], far: -0.03 }).paper);
  const exitOnly = withLoss(past.paper); // the exit stands in today.exits, the state still says ENTERED
  exitOnly.today.exits = ends.today.exits;
  const finished = withLoss(world({ trades: [{ ...A, stage: "finished", exit: "stop" }], far: -0.03 }).paper);
  // Every drawing of the page is looked at: the line, or the words that it has ended, never both and never neither.
  const WATCH = ([selector, id, words]) => {
    window.seenStates = [];
    const look = () => { const node = document.querySelector(selector); if (!node || (id && !node.textContent.includes(id))) return; const text = node.textContent; window.seenStates.push([/Loss at the stop with costs/.test(text), new RegExp(words).test(text)]); };
    new MutationObserver(look).observe(document.querySelector(selector.split(" ")[0]), { childList: true, subtree: true, characterData: true });
  };
  await lane([["state", ends], ["exit", exitOnly], ["finished", finished]], async ([said, after]) => {
    const [first, a, b] = await Promise.all([record(open, withLoss), record(past, withLoss), panel(past, withLoss)]);
    try {
      assert.equal(await line(cardOf(a.page, A)).evaluate((node) => node.outerHTML), await line(cardOf(first.page, A)).evaluate((node) => node.outerHTML));
      await openPage(b.page, A);
      assert.equal((await onPage(b.page)).rows.length, 2);
      await a.page.evaluate(WATCH, ["#paper-record", "", "Exit price|result is already known|Stop hit|Finished trades \\(1\\)"]);
      await b.page.evaluate(WATCH, ["#practice-signals .ps-grid", "This paper trade", "ended, result not in yet|closed · −4\\.90 USDT"]);
      a.api.paper = after;
      b.api.paper = after;
      for (const { page } of [a, b]) { await page.clock.runFor(70_000); }
      await a.page.waitForFunction(() => !document.querySelector('[data-part="loss-with-costs"]'));
      await b.page.waitForFunction(() => !document.querySelector('.ps-side-col [data-part="trade"] .ps-loss-row'));
      await Promise.all([idle(a.page), idle(b.page)]);
      assert.doesNotMatch(await b.page.locator("#practice-signals").innerText(), /with costs: |Costs, if the stop is hit/);
      assert.match(await b.page.locator("#practice-signals .ps-grid").innerText(), said === "finished" ? /closed · −4\.90 USDT after costs/ : /ended, result not in yet/);
      for (const { page } of [a, b]) {
        const states = await page.evaluate(() => window.seenStates);
        assert.deepEqual(states.at(-1), [false, true], said);
        for (const [shown, ended] of states) assert.notEqual(shown, ended, `${said}: one without the other`);
      }
      assert.deepEqual([a.errors, b.errors], [[], []]);
    } finally { await Promise.all([first, a, b].map(({ page }) => page.close())); }
  }, 2);
});

test("the running figures wait for a later note: the line stays; without the name: not sent yet; on a phone nothing is wider than the page (SYNTHETIC)", async () => {
  const one = olderWorld({ trades: [noted({ ...A, stage: "open" }), { ...B, stage: "open" }], now: at("13:30") });
  await lane([[1440, false], [390, false], [2600, false], [1440, true], [390, true]], async ([width, font]) => {
    const before = font ? async (page) => { await page.addInitScript(() => document.addEventListener("DOMContentLoaded", () => { const style = document.createElement("style"); style.textContent = "#paper-record *, #practice-signals * { font-family: 'Courier New', 'Liberation Mono', monospace !important; }"; document.head.append(style); })); } : null;
    const [a, b, old] = await Promise.all([record(one, (body, now) => asNewApi(withLoss(body), now), { width, before }), panel(one, (body, now) => asNewApi(withLoss(body), now), { width, before }), panel(one, undefined, { width, before })]);
    try {
      await openPage(b.page, A);
      assert.equal((await onPage(b.page)).rows.length, 2);
      assert.equal((await line(cardOf(a.page, B)).innerText()).trim(), MARK(lossOf(1)));
      await openPage(old.page, B);
      assert.match((await onPage(old.page)).text, /Loss at the stop with costs\s+not sent yet/);
      for (const { page } of [a, b, old]) assert.equal(await sideways(page), false, `${width} ${font}`);
      for (const box of [line(cardOf(a.page, B)), b.page.locator('.ps-side-col [data-part="trade"]')]) assert.equal(await box.evaluate((node) => node.scrollWidth > node.clientWidth + 1), false);
      const look = await b.page.locator(".ps-loss-row").last().evaluate((node) => [getComputedStyle(node).borderLeftColor, getComputedStyle(node.querySelector("dd")).color]);
      assert.deepEqual(look, ["rgb(239, 68, 68)", "rgb(252, 165, 165)"]);
      if (SHOTS && !font && width !== 2600) { await cardOf(a.page, B).screenshot({ path: `${SHOTS}/mark-card-${width}.png` }); await b.page.locator('.ps-side-col [data-part="trade"]').screenshot({ path: `${SHOTS}/paper-page-${width}.png` }); }
    } finally { await Promise.all([a, b, old].map(({ page }) => page.close())); }
  }, 2);
});

test("a paper signal on the big chart, to the Paper record tab and back: no console error, and the same drawing as before (SYNTHETIC)", async () => {
  await lane([[1440, false], [1440, true], [390, false]], async ([width, boxes]) => {
    const one = olderWorld({ trades: [noted({ ...A, stage: "open" })], now: at("13:30") });
    const said = [];
    const { page, errors } = await panel(one, withLoss, { width, boxes, chartShow: "50", visible: ["key-levels", "volume-profile"], before: (given) => { given.on("console", (message) => { if (message.type() === "error" && /attribute|negative/i.test(message.text())) said.push(message.text()); }); } });
    try {
      await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${keyOf(A)}"]`).click();
      await page.locator("#chart-container .paper-plan .paper-badge").waitFor();
      await page.waitForTimeout(400);
      const drawing = () => page.evaluate(() => [...document.querySelectorAll("#chart-container .paper-plan, #chart-container .practice-under")].map((node) => node.outerHTML.replace(/(clip|paper-[a-z]+)-\d+/g, "$1")).join("\n"));
      const before = await drawing();
      const go = (tab) => page.evaluate((name) => { location.hash = name; }, tab);
      await go("paper-record");
      await page.locator("#paper-record").waitFor({ state: "visible" });
      await page.clock.runFor(3_000);
      await idle(page);
      const hidden = await page.evaluate(() => [document.querySelector("#chart-container").clientWidth, ...[...document.querySelectorAll("#chart-container rect")].flatMap((node) => ["width", "height"].map((name) => Number(node.getAttribute(name)))).filter((value) => value < 0)]);
      assert.deepEqual(hidden, [0], "the chart has no width, and nothing in it a negative one");
      await go("charts");
      await page.locator("#chart-container .paper-plan .paper-badge").waitFor();
      await page.waitForTimeout(400);
      assert.equal(await drawing(), before);
      assert.deepEqual([said, errors], [[], []]);
    } finally { await page.close(); }
  }, 2);
});
