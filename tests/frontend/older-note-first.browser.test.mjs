// #516 the older note first, in a real browser: a later trade of the same coin is closed in every place until the older one has its
// note. Every candle, price, note and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { mkdir } from "node:fs/promises";
import { A, B, C, SHAPES, at, idOf, keyOf, noted, olderWorld } from "./older-note-fixture.mjs";
import { SHOTS, cardOf, focusOf, idle, lane, markLink, onBigChart, openPage, panel, panelHtml, record, recordHtml, showButton, sideways, small } from "./older-note-browser.mjs";
import { note } from "./paper-record-fixture.mjs";
import { start, stop } from "./signal-pages-browser.mjs";

test.before(async () => { if (SHOTS) await mkdir(SHOTS, { recursive: true }); await start(); });
test.after(stop);
const LATE = at("13:30");
const STATES = [["waiting", at("09:07"), { stage: "waiting" }], ["entered", at("09:20"), { stage: "entered" }], ["open", LATE, { stage: "open" }], ["ended by its stop", LATE, { stage: "ended", exit: "stop" }], ["ended by time", LATE, { stage: "ended", exit: "time" }],
  ["finished by its stop", LATE, { stage: "finished", exit: "stop" }], ["finished by time", LATE, { stage: "finished", exit: "time" }], ["left out", at("09:07"), { stage: "left-out" }], ["not taken", LATE, { stage: "not-taken" }]];

for (const [api, shape] of SHAPES) {
  test(`the later trade with ${api}: Paper record, tables, small card, full page and big chart are the same letter by letter, the older trade far up or far down, in every state (SYNTHETIC)`, async () => {
    const jobs = STATES.flatMap(([name, now, state]) => (state.stage === "not-taken" ? [false] : [false, true]).map((mark) => [name, now, mark ? noted({ ...B, ...state }) : { ...B, ...state }]));
    const ends = new Map();
    await lane(jobs, async ([name, now, trade]) => {
      const where = `${name}, note ${Boolean(trade.mark)}`;
      const seen = [];
      for (const far of [0.01, -0.01]) {
        const one = olderWorld({ now, far, trades: [A, trade] });
        const [a, b] = await Promise.all([record(one, shape), panel(one, shape)]);
        try {
          await cardOf(a.page, A).locator(".pr-mark-chart svg").waitFor();
          await openPage(b.page, trade);
          assert.equal(await showButton(b.page, trade).isDisabled(), true, where);
          assert.equal(await onBigChart(b.page), 0);
          assert.equal(await b.page.locator(".ps-detail svg").count(), 0, where);
          for (const box of [cardOf(a.page, trade), b.page.locator(".ps-side-col")]) assert.equal(await box.getByRole("button", { name: /^(Save my note|Yes|No)/ }).count(), 0, `${where}: no way to save`);
          seen.push([await recordHtml(a.page), await panelHtml(b.page)]);
          assert.deepEqual([a.errors, b.errors, a.posts, b.posts], [[], [], [], []], where);
        } finally { await a.page.close(); await b.page.close(); }
      }
      assert.equal(seen[0][0], seen[1][0], `Paper record: ${where}`);
      assert.equal(seen[0][1], seen[1][1], `Practice signals: ${where}`);
      if (trade.exit) ends.set(`${trade.stage} ${Boolean(trade.mark)} ${trade.exit}`, seen[0]);
    });
    for (const key of ["ended true", "ended false", "finished true", "finished false"]) assert.deepEqual(ends.get(`${key} stop`), ends.get(`${key} time`), `${key}: the way and the time of its end are not said`);
  });
}

test("the two tables: a closed trade open and finished, and the words under 'Seen in time?' (SYNTHETIC)", async () => {
  const rows = (page, name) => page.locator(`#paper-record [data-section="${name}"] tbody tr`).evaluateAll((list) => list.map((row) => [...row.children].map((cell) => cell.innerText.replace(/\s+/g, " ").trim())));
  await lane(SHAPES, async ([, shape]) => {
    const { page } = await record(olderWorld({ now: LATE, trades: [A, { ...B, stage: "open" }, { ...C, stage: "finished", exit: "stop" }, noted({ ...B, coin: "SOLUSDT", stage: "finished", exit: "stop" })] }), shape);
    try {
      const [older, later] = await rows(page, "open");
      assert.deepEqual(older.slice(-2), ["Not yet mark this first", "Not yet"]);
      assert.deepEqual(later, ["ETH Back to the average · R2", "Buy", "12 Jan, 14:30 entry 14:45", "after your note", "after your note", "after your note", "after your note risk after your note", "Ends when time is up 13 Jan, 14:45, or at the stop", "after your note", "Not yet After the older one", "Not yet"]);
      const finished = await rows(page, "finished");
      assert.deepEqual(finished[0], ["ETH Strong trend · T3", "Sell", "12 Jan, 17:30 entry 17:45", "after your note", "after your note", "after your note", "after your note risk after your note", "Ended, the rest after your note", "after your note", "No mark", "No mark"]);
      assert.match(finished[1].join("|"), /Stop was hit 12 Jan, 16:00\|−4\.90/);
    } finally { await page.close(); }
  }, 2);
});

test("saving the older note opens the later card at once, the cards keep their places, the button leads to question 1; pressed answers stay (SYNTHETIC)", async () => {
  const sol = { ...B, coin: "SOLUSDT", time: at("09:00"), stage: "waiting" };
  await lane(SHAPES.flatMap((shape) => [["waiting", at("09:07")], ["entered", at("09:22")]].map((state) => [shape, state])), async ([[, shape], [stage, now]]) => {
    const trades = (first) => [first, { ...B, stage }, stage === "waiting" ? sol : { ...sol, stage: "entered" }];
    const world = (first) => olderWorld({ now, trades: trades(first) });
    const mark = note(true, true, new Date(now + 1000).toISOString());
    const { page, api, posts, errors } = await record(world(A), shape);
    api.save = () => { api.paper = shape(world({ ...A, mark }).paper, now); return [{ signal_id: idOf(A), mark }, 201]; };
    const order = () => page.locator("#paper-record .pr-card").evaluateAll((cards) => cards.map((card) => card.dataset.signal));
    try {
      const closed = cardOf(page, B);
      assert.equal(await closed.getAttribute("data-kind"), "closed");
      assert.match(await cardOf(page, A).innerText(), stage === "waiting" ? /^Mark this one first\. A newer ETH signal waits for this note\. Its entry is at 14:45\./ : /^Mark this one first\. A newer ETH signal waits for this note\. Its entry was at 14:45\./);
      assert.match(await page.locator("#paper-record").innerText(), /Your mark is needed: 3/);
      const places = await order();
      assert.ok(places.indexOf(idOf(A)) + 1 === places.indexOf(idOf(B)));
      await cardOf(page, sol).getByRole("button", { name: "Yes, I saw it" }).click();
      await closed.getByRole("button", { name: "Mark the older ETH trade ›" }).press("Enter");
      assert.deepEqual(await focusOf(page), { focus: `${idOf(A)}|seen|true`, seen: true });
      assert.deepEqual(posts, [], "the button answers and sends nothing");
      await page.keyboard.press("Enter");
      await cardOf(page, A).getByRole("button", { name: "Yes", exact: true }).click();
      await cardOf(page, A).getByRole("button", { name: "Save my note" }).click();
      await cardOf(page, B).locator('[data-focus$="|seen|true"]').waitFor();
      await cardOf(page, B).locator(".pr-mark-chart svg").waitFor();
      assert.deepEqual(await order(), places, "the cards keep their places");
      assert.equal(await cardOf(page, sol).getByRole("button", { name: "Yes, I saw it" }).getAttribute("aria-pressed"), "true");
      const text = await cardOf(page, A).innerText();
      if (stage === "waiting") {
        assert.match(text, /Result so far, up to 05:30: [+−][\d.]+ USDT\./);
        await cardOf(page, A).getByRole("button", { name: "Now mark the newer ETH signal ›" }).click();
        assert.doesNotMatch(await cardOf(page, B).innerText(), /This card opened/);
      } else {
        assert.match(text, /Result so far: after your other note\s+A later ETH trade \(R2, Buy, today 14:30\) is open and has no note yet\. This result would show how that trade is doing\. Save that note, and the figures are back\.\s+Mark the later ETH trade ›/);
        assert.doesNotMatch(text, /Now mark the newer|USDT\.$|up to 05:30/m);
        await cardOf(page, A).getByRole("button", { name: "Mark the later ETH trade ›" }).click();
        assert.match(await cardOf(page, B).innerText(), /In time means before 14:45\. This card opened at 14:52, with your note on the older trade\./);
      }
      assert.deepEqual(await focusOf(page), { focus: `${idOf(B)}|seen|true`, seen: true });
      assert.equal(await cardOf(page, B).locator('[aria-pressed="true"]').count(), 0, "the screen chooses no answer");
      assert.deepEqual([posts.length, errors], [1, []]);
    } finally { await page.close(); }
  });
});

test("the older trade ends: the later card opens with the next read; notes damaged: closed, without a button, and pressed answers are kept (SYNTHETIC)", async () => {
  await lane(SHAPES, async ([, shape]) => {
    const now = at("09:07");
    const world = (first, marks = "ON") => shape(olderWorld({ now, trades: [first, B], change: (b) => { b.marks.status = marks; } }).paper, now);
    const { page, api, errors } = await record(olderWorld({ now, trades: [A, B] }), shape);
    const next = async (paper) => { api.paper = paper; await page.clock.fastForward(61_000); await page.clock.runFor(1_000); };
    try {
      await next(world({ ...A, stage: "ended" }));
      await cardOf(page, B).getByRole("button", { name: "Yes, I saw it" }).click();
      await next(world(noted(A), "UNREADABLE"));
      await page.waitForFunction((id) => document.querySelector(`.pr-card[data-signal="${id}"]`).dataset.kind === "closed", idOf(B));
      const text = await cardOf(page, B).innerText();
      assert.match(text, /Figures after your note\s+A note cannot be saved now: the file with your notes is damaged\.[\s\S]*Until then this card stays closed\.$/);
      assert.equal(await cardOf(page, B).locator("button, svg, .pr-figures").count(), 0);
      await next(world({ ...A, stage: "ended" }));
      assert.equal(await cardOf(page, B).getByRole("button", { name: "Yes, I saw it" }).getAttribute("aria-pressed"), "true", "the pressed answer was kept");
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }, 2);
});

test("the small card's link and the page's button lead to question 1 of the right trade, by mouse and keyboard, at 1440 and 390 px; with three trades to the oldest (SYNTHETIC)", async () => {
  await lane([[1440, [A, { ...B, stage: "open" }], B, A], [390, [A, { ...B, stage: "open" }], B, A], [1440, [{ ...C, stage: "open" }, { ...B, stage: "open" }, A], C, A], [390, [noted(A), { ...B, stage: "open" }, { ...C, stage: "open" }], C, B]], async ([width, trades, from, to]) => {
    const { page, posts, errors } = await panel(olderWorld({ now: LATE, trades }), undefined, { width });
    try {
      const link = markLink(page, from);
      assert.equal(await link.innerText(), "Mark the older ETH trade first ›");
      assert.equal(await small(page, from).evaluate((card) => card.contains(document.querySelector(".ps-mark-first"))), false, "beside the card, not in it");
      const there = async () => {
        await page.locator('.ps-side-col [data-focus="answer|seen|true"]').waitFor();
        await page.waitForTimeout(150);
        assert.deepEqual(await focusOf(page), { focus: "answer|seen|true", seen: true }, `${width}`);
        assert.equal(await small(page, to).getAttribute("aria-pressed"), "true");
      };
      await link.click();
      await there();
      await page.locator('[data-control="practice-back"]').click();
      await link.focus();
      await page.keyboard.press("Enter");
      await there();
      await page.locator('[data-control="practice-back"]').click();
      await openPage(page, from);
      assert.equal(await page.locator(".ps-detail [data-control=to-mark]").count(), 1, "one button only");
      assert.doesNotMatch(await page.locator(".ps-detail").innerText(), /Open the trade that needs your note/);
      await page.locator(".ps-detail [data-control=to-mark]").press("Enter");
      await there();
      assert.equal(await sideways(page), false);
      assert.deepEqual([posts, errors], [[], []]);
    } finally { await page.close(); }
  });
});

test("a signal on the big chart that becomes closed goes away by itself, and its button too (SYNTHETIC)", async () => {
  await lane(SHAPES, async ([, shape]) => {
    const now = at("09:07");
    const { page, api, errors } = await panel(olderWorld({ now, trades: [B] }), shape);
    try {
      await showButton(page, B).click();
      await page.locator("#chart-container .paper-plan .paper-badge").waitFor();
      api.paper = shape(olderWorld({ now, trades: [A, B] }).paper, now);
      await page.clock.fastForward(61_000);
      await page.clock.runFor(16_000);
      await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, #chart-container .paper-plan, #chart-container .paper-box"));
      assert.equal(await showButton(page, B).innerText(), "Show on chart: after your note");
      assert.equal(await showButton(page, B).isDisabled(), true);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }, 2);
});

test("a note refused because the older one comes first: the words and the button; after the next read the card itself is closed (SYNTHETIC)", async () => {
  const now = at("09:07");
  const refused = [{ code: "OLDER_NOTE_FIRST", detail: "SYNTHETIC", signal_id_to_mark: idOf(A) }, 409];
  await lane([false, true], async (known) => {
    const { page, api, errors } = await record(olderWorld({ now, trades: [B] }));
    api.save = () => { if (known) api.paper = olderWorld({ now, trades: [A, B] }).paper; return refused; };
    try {
      await cardOf(page, B).getByRole("button", { name: "Yes, I saw it" }).click();
      await cardOf(page, B).getByRole("button", { name: "Yes", exact: true }).click();
      await cardOf(page, B).getByRole("button", { name: "Save my note" }).click();
      if (known) {
        await page.waitForFunction((id) => document.querySelector(`.pr-card[data-signal="${id}"]`).dataset.kind === "closed", idOf(B));
        assert.doesNotMatch(await cardOf(page, B).innerText(), /Not saved/);
      } else {
        await cardOf(page, B).getByText("Not saved. Mark the older ETH trade first.").waitFor();
        assert.equal(await cardOf(page, B).getByRole("button", { name: "Mark the older ETH trade ›" }).count(), 1);
      }
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }, 2);
});

test("390 and 1440 px, also with another font: no sideways scrolling in the Paper record, the cards and the closed page (SYNTHETIC)", async () => {
  const jobs = [1440, 390].flatMap((width) => [null, "Courier New, Liberation Mono"].flatMap((font) => [[width, font, { ...B, stage: "waiting" }, at("09:07")], [width, font, { ...B, stage: "finished", exit: "stop" }, LATE]]));
  await lane(jobs, async ([width, font, trade, now]) => {
    const one = olderWorld({ now, trades: [A, trade] });
    const [a, b] = await Promise.all([record(one, undefined, { width }), panel(one, undefined, { width })]);
    try {
      for (const { page } of [a, b]) if (font) await page.addStyleTag({ content: `#paper-record, #paper-record *, #practice-signals, #practice-signals * { font-family: ${font.split(", ").map((name) => `"${name}"`).join(", ")} !important; }` });
      await openPage(b.page, trade);
      for (const { page } of [a, b]) { await idle(page); assert.equal(await sideways(page), false, `${width} ${font}`); }
      const wide = await b.page.evaluate(() => [...document.querySelectorAll(".ps-card, .ps-page-box, .ps-to-mark, .ps-mark-first, .ps-page-amber, .pr-card, .pr-wait")].filter((node) => node.scrollWidth > node.clientWidth + 1 || node.getBoundingClientRect().right > innerWidth + 1).map((node) => node.className));
      assert.deepEqual(wide, [], `${width} ${font}`);
      assert.deepEqual([a.errors, b.errors], [[], []]);
    } finally { await a.page.close(); await b.page.close(); }
  });
});

test("the button to the older trade: question 1 is wholly in sight with every height of a line, also when it is not a whole pixel (SYNTHETIC)", async () => {
  await lane([18, 18.7, 19.1, 19.9, 20.3, 21.2, 21.7, 23.1], async (line) => {
    const before = (page) => page.addInitScript((height) => document.addEventListener("DOMContentLoaded", () => { const style = document.createElement("style"); style.textContent = `#paper-record .pr-card * { line-height: ${height}px !important; }`; document.head.append(style); }), line);
    const { page } = await record(olderWorld({ now: at("09:22"), trades: [A, { ...B, stage: "entered" }] }), undefined, { before });
    try {
      await cardOf(page, B).getByRole("button", { name: "Mark the older ETH trade ›" }).press("Enter");
      assert.deepEqual(await focusOf(page), { focus: `${idOf(A)}|seen|true`, seen: true }, `${line} px`);
    } finally { await page.close(); }
  });
});
