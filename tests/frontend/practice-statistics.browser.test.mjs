// #516 the clearer statistics of the practice signals in a real browser. Every signal, result and track record is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { idle, lane, sideways } from "./older-note-browser.mjs";
import { ITEMS, NOTES, both, listOf, recordOf, signalOf } from "./practice-statistics-fixture.mjs";
import { openPanel, start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);
const SHOTS = process.env.LOSS_STATISTICS_SHOTS; // a folder: pictures are written there
const S2 = { filter: { list: "S2" } };
const control = (page, name) => page.locator(`#practice-signals [data-control="${name}"]`);
const words = (page, name) => control(page, name).allTextContents();
const ready = (page) => page.locator(".ps-record-setups tbody tr").first().waitFor();
const version = async (page, name) => { await control(page, `practice-record-${name}`).click(); await idle(page); };
const table = (page, which) => page.locator(`.ps-record-${which}`).evaluate((node) => [[...node.querySelectorAll("th")].map((one) => one.textContent), ...[...node.querySelectorAll("tbody tr")].map((row) => [...row.cells].map((one) => one.textContent))]);
const font = (page) => page.addInitScript(() => document.addEventListener("DOMContentLoaded", () => { const style = document.createElement("style"); style.textContent = "#practice-signals * { font-family: 'Courier New', 'Liberation Mono', monospace !important; }"; document.head.append(style); }));
const shoot = async (page, selector, name) => { if (SHOTS) await page.locator(selector).first().screenshot({ path: `${SHOTS}/${name}.png`, style: "header,.desk-header{visibility:hidden}" }); };

test("above the list: the button changes the first line only; 'Ended' with its words; 1440 and 390 px (SYNTHETIC)", async () => {
  await lane([1440, 390], async (width) => {
    const { page, errors } = await openPanel({ ...S2, practice: listOf(), records: both(), width });
    try {
      const sums = "With these filters: 29 win · 15 loss · 25 cancelled · 0 open";
      for (const [show, line] of [["ALL", "Shown: 69 practice (v1 32, v2 37)"], ["CLOSED", "Shown: 69 practice (v1 32, v2 37)"], ["LOSS", "Shown: 15 practice, losses only (v1 11, v2 4)"], ["WIN", "Shown: 29 practice, wins only (v1 10, v2 19)"]]) {
        await page.locator(`#practice-signals [data-show="${show}"]`).click();
        assert.deepEqual([await words(page, "practice-count"), await words(page, "practice-sums")], [[line], [sums]], show);
      }
      assert.deepEqual(await words(page, "practice-one-side"), ["You see only the wins. This does not show how a list is doing."]);
      const button = page.locator('#practice-signals [data-show="CLOSED"]');
      assert.deepEqual([await button.textContent(), await button.getAttribute("title")], ["Ended", "Closed with a result, cancelled before the entry, or not taken."]);
      assert.equal(await sideways(page), false);
      await shoot(page, ".ps-list", `above-the-list-win-${width}`);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
});

test("the tables of v1 and v2: the counts, what is left out, both versions together; each version is read once (SYNTHETIC)", async () => {
  await lane([1440, 390, 2600], async (width) => {
    const { page, errors } = await openPanel({ ...S2, practice: listOf(), records: both(), width });
    try {
      await ready(page);
      await control(page, "practice-record-both").waitFor();
      const together = "S2 in both versions: 69 signals = 25 cancelled + 44 closed (29 win, 15 loss). The same 69 as in the list. No average for both together, because their targets differ.";
      const LAST = ["Won (95% range)", "Average after costs", "Can it be judged?"];
      for (const [name, only, row] of [["v2", "This table shows only v2: 37 of the 69 S2 signals. The other 32 are in v1.", ["37", "0", "14", "23", "19", "4", "—", "—", "too few to judge: 23 / 30 closed"]],
        ["v1", "This table shows only v1: 32 of the 69 S2 signals. The other 37 are in v2.", ["32", "0", "11", "21", "10", "11", "—", "—", "too few to judge: 21 / 30 closed"]]]) {
        await version(page, name);
        assert.deepEqual([await words(page, "practice-record-only"), await words(page, "practice-record-both")], [[only], [together]]);
        const setups = await table(page, "setups");
        assert.deepEqual(setups[0], ["Setup", "Label", "Signals", "Open", "Cancelled", "Closed", "Win", "Loss", ...LAST]);
        assert.deepEqual(setups[2].slice(2), row);
        const stars = await table(page, "stars");
        assert.deepEqual(stars[0], ["Stars", "Closed", "Win", "Loss", ...LAST]);
        assert.deepEqual(stars[4].slice(1), ["6", "2", "4", "—", "—", "too few to judge: 6 / 30 closed"]);
        const amber = [await words(page, "practice-record-break-even-note"), await words(page, "practice-record-target-note")];
        assert.deepEqual(amber, name === "v2" ? [[NOTES.break_even_note], [NOTES.target_note]] : [[], []]);
        const text = await page.locator(".ps-record").innerText();
        assert.match(text, name === "v2" ? /SYNTHETIC break-even words\.\s+SYNTHETIC target words\.\s+Signals = open/ : /30 closed\s+Signals = open \+ cancelled \+ closed\. Closed = win \+ loss\. Win: above zero after costs\. Cancelled: never entered, so no win and no loss\.\s+S2 in both/);
        assert.match(text, /too few to judge\) · grouped \d+ \(too few to judge\)\s+SYNTHETIC note one\.\s+SYNTHETIC note two\.$/);
        const places = await page.evaluate(() => [".ps-record-setups", ".ps-record-stars"].map((one) => { const box = document.querySelector(one).getBoundingClientRect(); return [box.top, box.width, document.querySelector(one).scrollWidth - document.querySelector(one).clientWidth]; }));
        assert.equal(places[0][0] === places[1][0], width === 2600, "side by side only when there is room");
        for (const [, , over] of places) assert.ok(over <= 1, `${width}: nothing to scroll in a table`);
        assert.equal(await sideways(page), false);
        await shoot(page, ".ps-record", `table-${name}-${width}`);
      }
      if (width === 390) {
        const row = page.locator(".ps-record-setups tbody tr");
        const empty = await row.nth(0).evaluate((node) => [...node.cells].filter((one) => one.getClientRects().length).map((one) => one.textContent));
        assert.deepEqual(empty, ["S1 Failed selling/buying at a level", "too few to judge: 0 / 30 closed"]);
        const tops = await row.nth(1).evaluate((node) => [...node.cells].map((one) => Math.round(one.getBoundingClientRect().top)));
        assert.ok(tops[2] === tops[3] && tops[3] === tops[4] && tops[5] === tops[7] && tops[5] > tops[4], "three figures in a row");
        assert.equal(await row.nth(1).evaluate((node) => getComputedStyle(node.cells[5], "::before").content), '"Closed"');
      }
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }, 3);
});

test("below 30 no percent, range or average anywhere, also when the answer has them; from 30 on they stand there, in USDT for his account and risk (SYNTHETIC)", async () => {
  const sent = { judgement: "judgeable", win_percent: "55.5", win_percent_range: ["40.1", "70.9"], average_r_after_costs: "0.77" };
  const few = recordOf("v2", { s2: { win: 16, loss: 13, zero: 0, cancelled: 2 }, stars: { 3: { win: 16, loss: 13 } } });
  for (const row of [few.by_setup[1], few.by_stars[2]]) Object.assign(row, sent);
  const many = recordOf("v2", { s2: { win: 17, loss: 13, cancelled: 13, open: 1 }, stars: { 3: { win: 17, loss: 13 } }, gold: { n: 30, wins: 20, losses: 10, signals: 30, judgement: "judgeable", win_percent: "66.7", win_percent_range: ["48.8", "80.8"], average_net_return_percent: "0.31" } });
  const before = (page) => page.addInitScript(() => { const key = "spot-research.practice-signals.v1"; const now = JSON.parse(localStorage.getItem(key) ?? "{}"); if (!now.account) localStorage.setItem(key, JSON.stringify({ ...now, account: "2000", risk: "1" })); });
  await lane([1440, 390], async (width) => {
    const a = await openPanel({ ...S2, practice: listOf(), records: () => few, width });
    const b = await openPanel({ ...S2, practice: listOf(), records: () => many, width, before });
    try {
      await Promise.all([ready(a.page), ready(b.page)]);
      assert.deepEqual((await table(a.page, "setups"))[2].slice(5), ["29", "16", "13", "—", "—", "too few to judge: 29 / 30 closed"]);
      const html = await a.page.locator(".ps-record").evaluate((node) => node.outerHTML);
      assert.doesNotMatch(html, /55\.5|40\.1|70\.9|0\.77|\d%(?! range)|USDT at/);
      assert.deepEqual((await table(b.page, "setups"))[2].slice(5), ["30", "17", "13", "56.7% (39.2–72.6%)", "+0.12Rabout +2.40 USDT at 20 USDT risk", "judgeable"]);
      assert.deepEqual((await table(b.page, "stars"))[3].slice(1), ["30", "17", "13", "56.7% (39.2–72.6%)", "+0.12Rabout +2.40 USDT at 20 USDT risk", "judgeable"]);
      assert.deepEqual((await table(b.page, "setups"))[4].slice(5), ["30", "20", "10", "66.7% (48.8–80.8%)", "+0.31%", "judgeable"], "gold's average is in percent: no USDT");
      for (const { page, errors } of [a, b]) { assert.equal(await sideways(page), false); assert.deepEqual(errors, []); }
      await shoot(b.page, ".ps-record", `table-30-closed-${width}`);
    } finally { await a.page.close(); await b.page.close(); }
  });
});

test("one version not read, a filter, a list that is not complete, an exact zero, a missing field (SYNTHETIC)", async () => {
  const cases = [
    ["v1 not read", { records: (name) => (name.endsWith("v1") ? null : recordOf("v2")) }, [0, 0]],
    ["a coin", { records: both(), filter: { list: "S2", coin: "ETHUSDT" } }, [1, 1, false]],
    ["a timeframe", { records: both(), filter: { list: "S2", timeframe: "1h" } }, [1, 1, false]],
    ["stars", { records: both(), filter: { list: "S2", minStars: 2 } }, [1, 1, false]],
    ["not complete", { records: both(), practice: listOf(ITEMS, { complete: false }) }, [1, 1, false]],
    ["one more in the list", { records: both(), practice: listOf([...ITEMS, signalOf("v2", "ACTIVE")]) }, [1, 1, false]],
    ["zero and open", { records: both({ s2: { win: 1, loss: 1, zero: 1, open: 1 } }, { s2: { win: 1 } }) }, [1, 1, false]],
    ["empty", { records: both({ s2: {} }, { s2: {} }), practice: listOf([]) }, [0, 0]],
    ["no counts", { records: (name) => { const body = recordOf(name.slice(-2)); for (const row of [...body.by_setup, ...body.by_stars]) for (const field of ["wins", "losses", "zeros"]) delete row[field]; return body; } }, [1, 0]],
  ];
  await lane(cases, async ([said, given, [only, together, same]]) => {
    const { page, errors } = await openPanel({ ...S2, practice: listOf(), ...given });
    try {
      await ready(page);
      await page.waitForTimeout(150);
      const lines = [await words(page, "practice-record-only"), await words(page, "practice-record-both")];
      assert.deepEqual(lines.map((one) => one.length), [only, together], said);
      if (together) assert.equal(/The same \d+ as in the list\./.test(lines[1][0]), same, said);
      const [sums] = await words(page, "practice-sums");
      if (said === "not complete") assert.equal(sums, "Of the newest signals loaded: 29 win · 15 loss · 25 cancelled · 0 open");
      if (said === "empty") assert.equal(sums, undefined);
      if (said === "a coin") assert.match(sums, /^With these filters: \d+ win · /);
      if (said === "zero and open") { assert.equal(lines[1][0], "S2 in both versions: 5 signals = 0 cancelled + 4 closed (2 win, 1 loss, 1 zero), 1 open. No average for both together, because their targets differ."); await version(page, "v1"); assert.equal((await table(page, "setups"))[2][5], "3 · 1 zero"); }
      if (said === "no counts") assert.deepEqual((await table(page, "setups"))[2].slice(2, 8), ["37", "0", "14", "23", "–", "–"]);
      if (said === "v1 not read") { await version(page, "v1"); await page.waitForFunction(() => /Not available/.test(document.querySelector(".ps-record").innerText)); }
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }, 3);
});

test("another font: no sideways scrolling of the page at 390, 1440 and 2600 px (SYNTHETIC)", async () => {
  await lane([390, 1440, 2600], async (width) => {
    const { page } = await openPanel({ practice: listOf(), records: both(), width, before: font });
    try {
      await ready(page);
      assert.equal(await sideways(page), false, String(width));
      assert.match((await words(page, "practice-sums"))[0], /^Practice only: 29 win/);
    } finally { await page.close(); }
  }, 3);
});
