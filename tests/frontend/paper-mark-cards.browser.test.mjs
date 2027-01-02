// #516 the cards "Your mark is needed" with their reasons, and the small card of a signal the record leaves out, in a real
// browser. Every candle, price, event and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { withoutReadTime } from "./browser-defaults.mjs";
import { note } from "./paper-record-fixture.mjs";
import { SENTENCES, laterSignal, markWorld, onCandlesOf, withValues } from "./paper-mark-fixture.mjs";
import { SIGNAL_AT } from "./paper-signals-clear-fixture.mjs";
import { openPanel, start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);
const OPEN = JSON.stringify(Object.fromEntries(["need", "group", "rules", "open", "finished", "marks", "left", "extra", "judged"].map((key) => [key, true])));
const SECTIONS = (page) => page.addInitScript((text) => localStorage.setItem("spot-research.paper-record-sections.v1", text), OPEN);
const cardOf = (page, key) => page.locator(`#paper-record .pr-card[data-signal="${key.replace(/^paper:/, "")}"]`);
async function record(one, options = {}) {
  const opened = await openPanel({ ...one, tab: "paper-record", ...options, before: async (page) => { await SECTIONS(page); await options.before?.(page); } });
  await opened.page.locator("#paper-record .pr-card").first().waitFor();
  return opened;
}
const drawn = (page, key) => cardOf(page, key).locator(".pr-mark-chart svg").waitFor();
const clips = (html) => html.replace(/(paper-curves|paper-fade)-\d+/g, "$1");
const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
const lane = (jobs, run, lanes = 4) => Promise.all(Array.from({ length: lanes }, async (_, at) => { for (const job of jobs.filter((__, index) => index % lanes === at)) await run(job); }));

test("one trade without a note, far up and far down, over two days: the Paper record and the small card are the same letter by letter (SYNTHETIC)", async () => {
  for (const minutes of [1, 26 * 60, 50 * 60]) {
    const seen = await Promise.all([0.006, -0.006].map(async (far) => {
      const stage = minutes === 1 ? "entered" : "open";
      const one = withValues(markWorld({ rule: "t1-4h", stage, minutes, far, change: (b) => { if (stage === "open") Object.assign(b.open_trades[0], { last_price: far > 0 ? "61234.5" : "31234.5", open_result_after_entry_cost_usdt: far > 0 ? "9.17" : "-9.17" }); } }));
      const a = await record(one);
      const b = await openPanel(one);
      try {
        await drawn(a.page, one.key);
        const whole = clips(withoutReadTime(await a.page.locator("#paper-record").evaluate((node) => node.outerHTML)));
        const small = await b.page.locator(`.ps-card[data-signal-id="${one.key}"]`).evaluate((node) => node.outerHTML);
        assert.doesNotMatch(whole + small, /61,?234|31,?234|9\.17/);
        assert.deepEqual([a.errors, b.errors, a.posts, b.posts], [[], [], [], []]);
        return [whole, withoutReadTime(small)];
      } finally { await a.page.close(); await b.page.close(); }
    }));
    assert.equal(seen[0][0], seen[1][0], `the Paper record after ${minutes} minutes`);
    assert.equal(seen[0][1], seen[1][1], `the small card after ${minutes} minutes`);
  }
});

test("no candle after the signal's close is in the page, and the chart is the same while it waits, a minute and a day after the entry; 60 candles, 26 on a phone (SYNTHETIC)", async () => {
  for (const width of [1440, 390]) for (const rule of ["r2-1h", "t1-4h", "t3-4h"]) {
    const charts = [];
    await lane([["waiting", -8], ["entered", 1], ["open", 1440]], async ([stage, minutes]) => {
      const late = markWorld({ rule, stage: "open", minutes: 1440, far: 0.004 });
      const one = withValues(onCandlesOf(markWorld({ rule, stage, minutes }), late));
      const { page, errors } = await record(one, { width });
      try {
        await drawn(page, one.key);
        const chart = await cardOf(page, one.key).locator(".pr-mark-chart").evaluate((node) => ({ html: node.innerHTML, bodies: node.querySelectorAll("rect.ps-mc-up-body, rect.ps-mc-down-body").length, frame: Number(node.querySelector(".paper-plan-own").getAttribute("x")), last: Math.max(...[...node.querySelectorAll("rect.ps-mc-up-body, rect.ps-mc-down-body")].map((one) => Number(one.getAttribute("x")))), closed: Number(node.querySelector(".ps-mc-hidden").getAttribute("x")), text: node.textContent, curves: node.querySelectorAll(".ps-mc-curve").length, red: node.querySelectorAll(".paper-risk, .paper-free, .paper-gain, .paper-badge, .paper-limit, .ps-mc-mark").length }));
        assert.equal(chart.bodies, width === 390 ? 26 : 60);
        assert.ok(chart.last >= chart.frame && chart.last < chart.closed, "the signal's candle is the last one, and its frame is on it");
        assert.match(chart.text, /newercandlesafteryour note/);
        assert.equal(chart.curves > 0, rule !== "t3-4h");
        assert.equal(chart.red, 0);
        // Not a price of a later candle anywhere in the page, in any form.
        const later = one.candles("BTCUSDT", one.interval).perp_candles.filter((row) => Date.parse(row.open_time) >= SIGNAL_AT);
        const html = await page.locator("#paper-record").evaluate((node) => node.outerHTML);
        for (const row of later) for (const value of [row.high, row.low, row.close]) assert.equal(html.includes(value) || html.includes(Number(value).toFixed(1)), false, `${stage}: ${value}`);
        assert.deepEqual(errors, []);
        charts.push(clips(chart.html));
      } finally { await page.close(); }
    }, 3);
    assert.equal(new Set(charts).size, 1, `${rule} ${width}`);
  }
});

test("a later signal in the coin of a hidden trade: no price, strength or check in text, tooltip or attribute; the same whether that trade is up or down (SYNTHETIC)", async () => {
  await lane([["left-out", false], ["left-out", true], ["not-taken", false], ["not-taken", true]], async ([state, sent]) => {
    const seen = [];
    for (const far of [0.006, -0.006]) {
      let later;
      const one = withValues(markWorld({ stage: "open", minutes: 5 * 60, far, change: (b, given) => { later = laterSignal(b, given, { state, sent }); if (sent) later.page.strength.parts.costs.reason = far > 0 ? "SYNTHETIC far up" : "SYNTHETIC far down"; } }));
      const key = `paper:${later.signal_id}`;
      const a = await record(one);
      const b = await openPanel({ ...one, filter: { show: "ALL", list: "paper" } });
      try {
        await drawn(a.page, one.key);
        const close = (Number(one.start.toFixed(2)) * 1.0137).toFixed(2);
        const whole = clips(await a.page.locator("#paper-record").evaluate((node) => node.outerHTML));
        const small = await b.page.locator(`.ps-card[data-signal-id="${key}"]`).evaluate((node) => node.outerHTML);
        for (const html of [whole, small]) { assert.doesNotMatch(html, /SYNTHETIC far/); assert.equal([close, Number(close).toFixed(1), Number(close).toLocaleString("en-US")].some((text) => html.includes(text)), false); }
        const text = await b.page.locator(`.ps-card[data-signal-id="${key}"]`).innerText();
        assert.match(text, /signal close\s*after your note\s*stop would be\s*after your note\s*size, USDT\s*–\s*loss at stop\s*–/);
        assert.match(text, /cost: after your note/);
        assert.doesNotMatch(text, /For information|Result hidden/);
        assert.match(text, state === "left-out" ? /Will probably be left out: over 2% at risk on one side\. Certain just after 18:00\./ : /Not taken, signal 12 Jan, 17:30\. Over 2% at risk on one side\. No result\./);
        if (state === "left-out") {
          const card = cardOf(a.page, key);
          const said = await card.innerText();
          assert.match(said, /Mark the older BTC trade first\s+You have an open BTC trade without a note: R2, Buy, today 13:30\. This signal came later, so its chart and prices would show how that trade is doing\. Chart, prices, strength, checks and the two questions open here as soon as that note is saved\./);
          assert.match(said, /^BTC\s+Sell[\s\S]*A trend has just become strong \(ADX above 25\) and points down\. The rule expects a fall\. It ends after 48 hours, or at the stop\./);
          assert.match(said, /The record will probably leave this signal out\. Reason: over 2% at risk on one side/);
          assert.ok(said.includes(SENTENCES.T3));
          assert.equal(await card.locator(".pr-mark-chart, .pr-figures, [data-box=strength], [data-box=checks], svg").count(), 0);
          assert.equal(await card.getByRole("button", { name: /^(Save my note|Yes|No)/ }).count(), 0, "its two questions wait too");
          await card.getByRole("button", { name: "Mark the older BTC trade ›" }).click();
          assert.equal(await cardOf(a.page, one.key).evaluate((node) => node.contains(document.activeElement)), true, "the trade that comes first");
        }
        assert.deepEqual([a.errors, b.errors, a.posts, b.posts], [[], [], [], []]);
        seen.push([await cardOf(a.page, key).count() ? await cardOf(a.page, key).evaluate((node) => node.outerHTML) : "", small]);
      } finally { await a.page.close(); await b.page.close(); }
    }
    assert.deepEqual(seen[0], seen[1], `${state} ${sent}`);
  });
});

test("R2, T1 and T3, buy and sell: sentence, checks and squares are those of the full page (SYNTHETIC)", async () => {
  await lane(["r2-1h", "t1-4h", "t3-4h"].flatMap((rule) => ["long", "short"].map((side) => [rule, side])), async ([rule, side]) => {
    const one = withValues(markWorld({ rule, side, stage: "waiting", minutes: -8 }));
    const { page, errors, posts } = await record(one);
    try {
      const card = cardOf(page, one.key);
      const why = await card.locator("[data-part=why]").innerText();
      const marks = await card.locator("[data-check]").evaluateAll((rows) => rows.map((row) => [row.dataset.check, row.firstChild.textContent, row.lastChild.textContent.replace(row.dataset.check, "").replace(/\. For information$/, "").trim()]));
      const squares = (from) => from.evaluate((node) => [...node.querySelectorAll(".ps-point")].map((point) => point.className));
      const own = await squares(card.locator(".pr-box-points"));
      const points = await card.locator("[data-point]").evaluateAll((rows) => rows.map((row) => [row.dataset.point, [...row.querySelectorAll(".ps-point")].map((point) => point.className).join()]));
      assert.deepEqual(points.map(([name]) => name), ["costs", "trend", "event_risk"]);
      const words = { "r2-1h long": /^The 1-hour candle closed at [\d,]+\.\d\. That is 2\.1 hourly moves below the average price of the day, [\d,]+\.\d\. The rule buys when it is more than 2\. It expects the price to come back up\. It ends after 24 hours, or at the stop\.$/,
        "r2-1h short": /2\.1 hourly moves above the average price of the day, [\d,]+\.\d\. The rule sells when it is more than 2\. It expects the price to come back down\./,
        "t1-4h long": /^The fast average price \(EMA20, [\d,]+\.\d\) crossed above the slow one \(EMA50, [\d,]+\.\d\) at this 4-hour candle\. The rule expects a rise\. It ends when they cross back, at the stop, or after 10 days\.$/, "t1-4h short": /crossed below the slow one .* The rule expects a fall\./,
        "t3-4h long": /^The trend strength \(ADX\) rose from 23\.10 to 26\.40\. The rule needs a rise above 25\. The up side leads, 28 against 14\. The rule expects a rise\. It ends after 48 hours, or at the stop\.$/, "t3-4h short": /The down side leads, 28 against 14\. The rule expects a fall\./ };
      assert.match(why, words[`${rule} ${side}`]);
      assert.doesNotMatch(await card.innerText(), /\bstrong signal|\bgood\b/i);
      await card.getByRole("button", { name: "Open the full signal page ›" }).click();
      await page.locator(".ps-detail svg.ps-page-chart").waitFor();
      const full = await page.locator(".ps-detail .ps-words p").first().innerText();
      assert.ok(why.startsWith(`${full} It ends`), `${why}\n${full}`);
      const pageMarks = await page.locator("[data-part=checks] [data-check]").evaluateAll((rows) => rows.map((row) => [...row.children].map((one) => one.textContent)));
      assert.deepEqual(marks, pageMarks.filter(([name]) => !["Costs", "Event risk"].includes(name)));
      assert.deepEqual(own, await squares(page.locator("[data-part=strength] .ps-head .ps-points")));
      const pagePoints = await page.locator("[data-part=strength] [data-point]").evaluateAll((rows) => rows.map((row) => [row.dataset.point, [...row.querySelectorAll(".ps-point")].map((point) => point.className).join()]));
      assert.deepEqual(points, pagePoints.filter(([name]) => ["costs", "trend", "event_risk"].includes(name)));
      assert.deepEqual([errors, posts], [[], []]);
    } finally { await page.close(); }
  });
});

test("probably left out, before and after the entry time, with and without a note: the two prices for information, the reason, never 'Result hidden' (SYNTHETIC)", async () => {
  await lane([[-8, false], [4, false], [4, true], [-8, true]], async ([minutes, mark]) => {
    const one = withValues(markWorld({ stage: "left-out", minutes, mark, page: {} }));
    const a = await record(one, { before: async () => {} });
    const b = await openPanel(one);
    try {
      const small = b.page.locator(`.ps-card[data-signal-id="${one.key}"]`);
      const text = await small.innerText();
      const close = one.start.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
      assert.match(text, /signal close\s*[\d,]+\.\d\s*stop would be\s*[\d,]+\.\d\s*size, USDT\s*–\s*loss at stop\s*–\s*For information, from the signal’s close\. No paper trade yet\./);
      assert.ok(text.includes(close), `${close}: ${text}`);
      assert.match(text, /Will probably be left out: this rule already had a trade in this coin\. Certain just after 14:00\./);
      assert.doesNotMatch(text, /≈|Result hidden|Followed on paper only|entry/);
      assert.equal(/Your mark is needed/.test(text), !mark);
      assert.equal(await b.page.locator(`.ps-show-chart[data-show-chart="${one.key}"]`).first().isDisabled(), minutes > 0 && !mark, "closed from the entry time until it is certain");
      await small.click();
      await b.page.locator("[data-part=trade]").waitFor();
      assert.match(await b.page.locator("[data-part=trade]").innerText(), /Result\s+Will probably be left out: this rule already had a trade in this coin\. Certain just after 14:00\./);
      assert.match(await b.page.locator(".ps-words").innerText(), /For information, from the signal’s close\. No paper trade yet\.\s+Signal close\s+[\d,]+\.\d[\s\S]*Stop would be\s+[\d,]+\.\d/);
      const card = cardOf(a.page, one.key);
      const said = await card.innerText();
      if (mark) assert.match(said, /Note saved/); else {
        assert.match(said, /For information: price at the close\s+[\d,]+\.\d\s+For information: stop would be\s+[\d,]+\.\d\s+Paper size\s+–\s+Stop loss before costs\s+–/);
        assert.match(said, /The record will probably leave this signal out\. Reason: this rule already had a trade in this coin\. This is certain just after 14:00\./);
        assert.equal(await card.getByRole("button", { name: "Yes, I saw it" }).isDisabled(), false);
        await drawn(a.page, one.key);
        assert.match(await card.locator(".pr-mark-chart svg").textContent(), /close [\d,]+\.\d/);
      }
      if (mark) assert.equal(await card.locator(".pr-mark-chart, .pr-boxes, .pr-old, [data-action=open-page]").count(), 0, "a saved note: today's texts only");
      assert.deepEqual([a.errors, b.errors], [[], []]);
    } finally { await a.page.close(); await b.page.close(); }
  });
});

test("not taken; 'page' null; the stop not worked out; the reason goes away; an expected trade after its entry time (SYNTHETIC)", async () => {
  const small = async (one, check) => { const { page, errors } = await openPanel({ ...one, filter: { show: "ALL", list: "paper" } }); try { await check(await page.locator(`.ps-card[data-signal-id="${one.key}"]`).innerText(), page); assert.deepEqual(errors, []); } finally { await page.close(); } };
  await Promise.all([
    small(withValues(markWorld({ stage: "not-taken", minutes: 30 })), (text) => {
      assert.match(text, /signal close\s*[\d,]+\.\d\s*stop would be\s*[\d,]+\.\d\s*size, USDT\s*–\s*loss at stop\s*–\s*For information, from the signal’s close\. There is no paper trade\./);
      assert.match(text, /Not taken, signal 12 Jan, 13:30\. This rule already had a trade in this coin\. No result\./);
      assert.doesNotMatch(text, /≈|Your mark is needed|entry/);
    }),
    small(markWorld({ stage: "left-out", minutes: -8, change: (b) => { b.today.signals[0].page = null; } }), (text) => assert.match(text, /signal close\s*not sent yet\s*stop would be\s*not sent yet\s*size, USDT\s*–/)),
    small(withValues(markWorld({ stage: "left-out", minutes: -8, change: (b) => { b.today.signals[0].page.for_information.stop_price = null; } })), (text) => assert.match(text, /signal close\s*[\d,]+\.\d\s*stop would be\s*not worked out/)),
    small(withValues(markWorld({ stage: "passed", minutes: 3 })), (text) => { assert.match(text, /Result hidden until you mark it[\s\S]*Your mark is needed/); assert.doesNotMatch(text, /left out|For information/); }),
    (async () => {
      const one = withValues(markWorld({ stage: "left-out", minutes: -12 }));
      const { page, api, errors } = await openPanel(one);
      try {
        const card = page.locator(`.ps-card[data-signal-id="${one.key}"]`);
        assert.match(await card.innerText(), /Will probably be left out/);
        api.paper = withValues(markWorld({ stage: "waiting", minutes: -12 })).paper;
        await page.clock.fastForward(61_000);
        await page.clock.runFor(2_000);
        await page.waitForFunction((key) => /Waiting for the entry, 13:45/.test(document.querySelector(`.ps-card[data-signal-id="${key}"]`)?.textContent), one.key);
        assert.match(await card.innerText(), /entry\s*≈[\d,]+\.\d\s*stop\s*≈[\d,]+\.\d\s*size, USDT\s*≈137\.00/);
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    })(),
  ]);
});

test("nothing sent, a missing old sentence, a part of the strength not known, no candles: words, never a zero or a tick; the questions stay (SYNTHETIC)", async () => {
  const bare = markWorld({ stage: "waiting", minutes: -8, change: (b) => { b.today.signals[0].page = null; delete b.rule_sentences_on_old_years; } });
  const a = await record(bare, { futures: false });
  try {
    const card = cardOf(a.page, bare.key);
    await card.getByText("The chart is not available now. Try again.").waitFor();
    for (const box of ["strength", "checks"]) { assert.match(await card.locator(`[data-box=${box}]`).innerText(), /^[^\n]+\s+not sent yet$/); assert.equal(await card.locator(`[data-box=${box}] .ps-point, [data-box=${box}] [role=img]`).count(), 0); }
    assert.match(await card.locator("[data-part=old-result]").innerText(), /^The rule’s old result\s+not sent yet$/);
    assert.match(await card.locator("[data-part=why]").innerText(), /^Price was far below the average price of the day\. The rule expects it to come back up\. It ends after 24 hours, or at the stop\.$/);
    assert.equal(await card.getByRole("button", { name: "Yes, I saw it" }).isDisabled(), false);
    // Not again every minute; the button reads again.
    a.api.futures = true;
    await a.page.clock.fastForward(61_000);
    await a.page.clock.runFor(2_000);
    await card.getByText("The chart is not available now. Try again.").waitFor();
    assert.deepEqual(a.reads, []);
    await card.getByRole("button", { name: "Try again" }).click();
    await drawn(a.page, bare.key);
    assert.deepEqual([a.reads, a.errors], [["BTCUSDT 1h"], []]);
  } finally { await a.page.close(); }
  const one = withValues(markWorld({ stage: "waiting", minutes: -8, change: (b) => { Object.assign(b.today.signals[0].page.strength, { points: 1 }); b.today.signals[0].page.strength.parts.event_risk = { state: "NOT_KNOWN", points: 0, max: 1, reason: "SYNTHETIC: the calendar was not read" }; } }));
  const b = await record(one);
  try {
    const row = cardOf(b.page, one.key).locator("[data-point=event_risk]");
    assert.equal(await row.locator(".ps-point").innerText(), "?");
    assert.match(await row.innerText(), /SYNTHETIC: the calendar was not read/);
    assert.match(await cardOf(b.page, one.key).locator("[data-box=strength]").innerText(), /1 of 3/);
  } finally { await b.page.close(); }
});

test("prices on the whole tab have the coin's decimals, the full value in the tooltip (SYNTHETIC)", async () => {
  const world = (coin, entry, stop, last) => markWorld({ coin, stage: "open", minutes: 300, change: (b) => { Object.assign(b.open_trades[0], { entry_price: entry, stop_price: stop, last_price: last, can_mark: true }); b.finished_trades = { count: 1, gained: 1, trades: [{ ...b.open_trades[0], signal_id: `r2-1h:${coin}:long:2027-01-02T08:00:00Z`, signal_at: "2027-01-02T08:00:00Z", mark: note(true, true, "2027-01-02T08:10:00Z"), exit_at: "2027-01-03T08:00:00Z", exit_price: last, exit_reason: "time", result_after_costs_1_5x_usdt: "1.11" }] }; } });
  for (const [coin, [entry, stop, last], shown] of [["ETHUSDT", ["437.75392649", "421.10999999", "451.98765432"], ["437.75", "421.11", "451.99"]], ["DOGEUSDT", ["0.31239817", "0.30011111", "0.33334444"], ["0.31240", "0.30011", "0.33334"]]]) {
    const one = world(coin, entry, stop, last);
    const { page, errors } = await record(one);
    try {
      const figures = await cardOf(page, one.key).locator(".pr-figures b").evaluateAll((all) => all.slice(0, 2).map((node) => [node.textContent, node.title]));
      assert.deepEqual(figures, [[shown[0], entry], [shown[1], stop]]);
      const text = await page.locator("#paper-record").innerText();
      for (const value of [entry, stop, last]) assert.equal(text.includes(value), false, value);
      const prices = await page.locator('#paper-record [data-section="finished"] tbody .pr-mono').evaluateAll((all) => all.map((node) => [node.textContent, node.title]));
      for (const [at, value] of [entry, last, stop].entries()) assert.deepEqual(prices.find(([, title]) => title === value)?.[0], [shown[0], shown[2], shown[1]][at]);
      assert.match(await page.locator('#paper-record [data-section="open"]').innerText(), /Hidden until you mark it/);
      assert.equal((await page.locator('#paper-record [data-section="open"]').evaluate((node) => node.outerHTML)).includes(last), false);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
});

test("pressed answers stay when the minute's reading comes and when he opens the full page and returns; opening it sends no note; the Charts tab may be new (SYNTHETIC)", async () => {
  for (const before of [[], ["charts"]]) {
    const one = withValues(markWorld({ stage: "waiting", minutes: -8 }));
    const { page, api, errors, posts } = await record(one, { filter: { show: "WIN", list: "vt" } });
    try {
      if (before.length) { await page.locator("#tab-charts").click(); await page.locator("#practice-signals .ps-grid").waitFor({ state: "attached" }); await page.locator("#tab-paper-record").click(); }
      const card = cardOf(page, one.key);
      await card.getByRole("button", { name: "Yes, I saw it" }).click();
      await card.getByRole("button", { name: "No", exact: true }).click();
      const pressed = () => card.locator(".pr-question [aria-pressed=true]").allInnerTexts();
      assert.deepEqual(await pressed(), ["Yes, I saw it", "No"]);
      api.paper = { ...api.paper, today: { ...api.paper.today, checked_at: "2027-01-12T08:08:00Z" } };
      await page.clock.fastForward(61_000);
      await page.clock.runFor(2_000);
      assert.deepEqual(await pressed(), ["Yes, I saw it", "No"]);
      await card.getByRole("button", { name: "Open the full signal page ›" }).click();
      await page.locator(".ps-detail svg.ps-page-chart").waitFor();
      assert.equal(await page.evaluate(() => document.body.dataset.tab), "charts");
      assert.equal(await page.locator("#of-tab-practice").getAttribute("aria-selected"), "true");
      // The opened page stands just below the sticky header, also when the Charts tab is built only now.
      await page.waitForTimeout(1200);
      const under = await page.evaluate(() => document.querySelector(".ps-detail").getBoundingClientRect().top - document.querySelector(".desk-header").getBoundingClientRect().bottom);
      assert.ok(under >= 0 && under < 40, `${under} px below the header`);
      assert.equal(await page.locator(`.ps-card[data-signal-id="${one.key}"]`).getAttribute("aria-pressed"), "true");
      await page.locator("#tab-paper-record").click();
      assert.deepEqual(await pressed(), ["Yes, I saw it", "No"]);
      assert.equal(await card.getByRole("button", { name: "Save my note" }).isDisabled(), false);
      assert.deepEqual([errors, posts], [[], []]);
    } finally { await page.close(); }
  }
});

test("the notes table: two parts since the day of the new cards, with date and time in Colombo; else the table of today (SYNTHETIC)", async () => {
  const part = (...counts) => Object.fromEntries(["seen_would_take", "seen_would_not_take", "missed", "no_mark", "all"].map((key, at) => [key, { count: counts[at][0], result_after_costs_1_5x_usdt: counts[at][1] }]));
  const before = part([2, "-3.10"], [1, "0.85"], [1, "-0.60"], [1, "1.11"], [5, "-1.74"]);
  const after = part([1, "-0.18"], [0, "0.00"], [0, "0.00"], [0, "0.00"], [1, "-5.71"]);
  const plain = [["Seen in time, would take", "3", "−3.28"], ["Seen in time, would not take", "1", "−5.39"], ["Missed", "1", "−1.26"], ["No mark", "1", "+2.48"], ["All finished trades", "6", "−7.45"]];
  const since = "2027-01-05T08:50:00Z";
  for (const [with_reasons, width] of [[{ status: "ON_SINCE", since, before, after }, 1440], [{ status: "ON_SINCE", since, before, after }, 390], [{ status: "ON_SINCE", since, before: null, after: null }, 1440], [{ status: "NEVER_ON", since: null, before: null, after: null }, 1440], [{ status: "NOT_KNOWN", since: null, before: null, after: null }, 1440], [undefined, 1440]]) {
    const one = markWorld({ stage: "waiting", minutes: -8, change: (b) => { b.marks.with_reasons = with_reasons; } });
    const { page, errors } = await record(one, { width });
    try {
      const section = page.locator('#paper-record [data-section="marks"]');
      const rows = await section.locator("tbody tr").evaluateAll((all) => all.map((row) => [...row.children].map((cell) => cell.textContent)));
      const parts = with_reasons?.before;
      if (parts) {
        assert.deepEqual(await section.locator("thead tr").evaluateAll((all) => all.map((row) => [...row.children].map((cell) => cell.textContent))), [["Your mark", "Signals before 5 Jan, 14:20", "Signals since 5 Jan, 14:20"], ["Finished trades", "Result, USDT", "Finished trades", "Result, USDT"]]);
        assert.deepEqual(rows, [["Seen in time, would take", "2", "−3.10", "1", "−0.18"], ["Seen in time, would not take", "1", "+0.85", "0", "No trade yet"], ["Missed", "1", "−0.60", "0", "No trade yet"], ["No mark", "1", "+1.11", "0", "No trade yet"], ["All finished trades", "5", "−1.74", "1", "−5.71"]]);
      } else { assert.deepEqual(rows, plain); assert.deepEqual(await section.locator("thead th").allInnerTexts(), ["Your mark", "Finished trades", "Result, USDT"]); }
      assert.equal(/The day of the new cards is not known\./.test(await section.innerText()), with_reasons?.status === "NOT_KNOWN");
      if (!parts && with_reasons?.status !== "NOT_KNOWN") assert.doesNotMatch(await section.innerText(), /new cards|Signals (before|since)/);
      assert.equal(await sideways(page), false);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
});

test("two signals in one coin and timeframe: one reading of the candles, and not again every minute (SYNTHETIC)", async () => {
  const other = `r2-1h:BTCUSDT:short:2027-01-12T07:00:00Z`;
  const one = withValues(markWorld({ stage: "waiting", minutes: -8, change: (b) => { const row = structuredClone(b.today.signals[0]); b.today.signals.push({ ...row, signal_id: other, side: "short", signal_at: "2027-01-12T07:00:00Z", entry_at: "2027-01-12T08:20:00Z" }); } }));
  const { page, reads, errors } = await record(one);
  try {
    await drawn(page, one.key);
    await drawn(page, other);
    assert.deepEqual(reads, ["BTCUSDT 1h"]);
    for (let minute = 0; minute < 3; minute += 1) { await page.clock.fastForward(61_000); await page.clock.runFor(1_000); }
    assert.deepEqual([reads, errors], [["BTCUSDT 1h"], []]);
  } finally { await page.close(); }
});

test("390 and 1440 px, also with another font: nothing moves sideways, no name on the chart is cut off or on another (SYNTHETIC)", async () => {
  const jobs = [1440, 390].flatMap((width) => [null, "Courier New, Liberation Mono"].flatMap((font) => [{ stage: "waiting", minutes: -8 }, { stage: "left-out", minutes: -8 }, { rule: "t1-4h", stage: "open", minutes: 1440 }, { stage: "open", minutes: 300, change: (b, given) => laterSignal(b, given) }].map((more) => [width, font, more])));
  await lane(jobs, async ([width, font, more]) => {
    const one = withValues(markWorld(more));
    const { page, errors } = await record(one, { width });
    try {
      if (font) await page.addStyleTag({ content: `#paper-record, #paper-record * { font-family: ${font.split(", ").map((name) => `"${name}"`).join(", ")} !important; }` });
      await drawn(page, one.key);
      const said = `${width} ${font} ${more.stage}`;
      assert.equal(await sideways(page), false, said);
      const { names, width: wide } = await cardOf(page, one.key).locator(".pr-mark-chart svg").evaluate((node) => ({ width: node.clientWidth, names: [...node.querySelectorAll(".paper-plan-label")].map((name) => { const box = name.getBBox(); return { text: name.textContent, x: box.x, y: box.y + 2, r: box.x + box.width, b: box.y + box.height - 2 }; }) }));
      names.forEach((a, at) => { assert.ok(a.r <= wide, `${said}: ${a.text} is cut off`); for (const b of names.slice(at + 1)) assert.ok(a.b <= b.y || b.b <= a.y, `${said}: ${a.text} on ${b.text}`); });
      for (const card of await page.locator("#paper-record .pr-card").all()) assert.equal(await card.evaluate((node) => node.scrollWidth > node.clientWidth), false, said);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
});
