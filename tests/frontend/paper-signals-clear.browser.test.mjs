// #516 the clearer drawing of the paper signals (board PaperSignalsClear), measured in a real browser. Every candle, price and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import test from "node:test";
import { NOW } from "./signal-lists-fixture.mjs";
import { practicePages, walkWorld } from "./signal-pages-fixture.mjs";
import { flowBody, flowSignal, keyOf } from "./order-flow-fixture.mjs";
import { allLevels, world } from "./paper-signals-clear-fixture.mjs";
import { openPanel, start, stop } from "./signal-pages-browser.mjs";

const SHOTS = process.env.PAPER_CLEAR_SHOTS; // a folder: pictures are written there
const FONT = process.env.PAPER_CLEAR_FONT; // another font for every name on the chart
test.before(async () => { if (SHOTS) await mkdir(SHOTS, { recursive: true }); await start(); });
test.after(stop);

async function panel(one, { large = false, levels = true, coin = "BTCUSDT", ...more } = {}) {
  const opened = await openPanel({ ...one, keyLevels: levels ? allLevels(coin, one.start, one.now) : null, chartShow: "50", ...more,
    before: (page) => page.addInitScript((size) => localStorage.setItem("spot-research.chart-display.v1", JSON.stringify({ scaleIndicators: false, labels: size })), large ? "Large" : "Normal") });
  if (FONT) await opened.page.addStyleTag({ content: `.paper-plan-label, .practice-badge-text, .paper-ends, .hint-label { font-family: "${FONT}" !important; }` });
  return opened;
}
async function show(page, key) {
  await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${key}"]`).click();
  await page.locator(`#chart-container .paper-plan[data-paper-signal="${key}"] .paper-badge`).waitFor();
  await page.waitForTimeout(400); // the range asked for is applied a frame later
}
// He zooms in until about 5 candles are in view.
async function few(page) {
  const count = () => page.evaluate(() => { const c = document.querySelector("#chart-container"); const step = c.indexToX(1) - c.indexToX(0); return c.chartModel.bars.filter((_, at) => c.indexToX(at) + step / 2 > 0).length; });
  for (let press = 0; press < 24 && await count() > 6; press += 1) { await page.locator("#chart-container .chart-stage").press("+"); await page.waitForTimeout(40); }
  await page.waitForTimeout(350);
}
const shot = (page, name) => (SHOTS ? page.locator("#chart-container").screenshot({ path: `${SHOTS}/${name}.png` }) : null);
const visible = ["key-levels", "vwap", "volume-profile"]; // the view of the owner
const badge = (page) => page.locator("#chart-container .paper-badge text").textContent();

// Everything of the signal on the big chart (or on its page), in the chart's own pixels.
const drawn = (page, big = true) => page.evaluate((single) => {
  const c = document.querySelector("#chart-container");
  const over = single ? c.querySelector(".paper-plan") : document.querySelector(".ps-detail svg.ps-page-chart");
  const under = single ? c.querySelector(".chart-under") : over;
  const origin = (single ? c.querySelector(".chart-overlay") : over).getBoundingClientRect();
  const all = (from, what) => [...from.querySelectorAll(what)];
  const box = (node) => { if (!node) return null; const r = node.getBBox(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  const text = (node) => ({ ...box(node), text: [...node.childNodes].filter((one) => one.nodeName !== "title").map((one) => one.textContent).join(""), size: Number.parseFloat(getComputedStyle(node).fontSize) });
  const part = (name) => { const node = under.querySelector(".paper-box ." + name); return node && { ...box(node), alpha: Number(getComputedStyle(node).fillOpacity), color: getComputedStyle(node).fill, over: node.classList.contains("is-over") }; };
  const step = single ? c.indexToX(1) - c.indexToX(0) : 0;
  const stop = under.querySelector(".paper-free-stop:not(.is-gone)");
  return { width: origin.width, pane: single ? Number(c.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("height")) : origin.height,
    risk: part("paper-risk"), free: part("paper-free"), gain: part("paper-gain"), fade: stop && Number(getComputedStyle(stop).stopOpacity), faded: Boolean(under.querySelector(".paper-box.is-closed")),
    lines: all(under, ".paper-box line").map((one) => ({ name: one.getAttribute("class"), x1: Number(one.getAttribute("x1")), x2: Number(one.getAttribute("x2")), y1: Number(one.getAttribute("y1")), y2: Number(one.getAttribute("y2")), wide: Number.parseFloat(getComputedStyle(one).strokeWidth), color: getComputedStyle(one).stroke })),
    names: all(over, ".paper-plan-label").map(text), ends: all(over, ".paper-ends").map(text), badge: box(over.querySelector(".paper-badge rect")), badgeText: over.querySelector(".paper-badge text") && text(over.querySelector(".paper-badge text")),
    column: { left: Number(over.querySelector(".paper-plan-label")?.getAttribute("x")), strip: single ? Number(c.querySelector(".volume-profile-overlay")?.dataset.stripLeft ?? NaN) : NaN },
    levels: single ? all(c, ".smc-overlay text.hint-label.key-level").map((one) => ({ ...text(one), full: one.dataset.full ?? null })).filter((one, at, all, pane = Number(c.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("height"))) => one.y > 0 && one.y + one.h < pane) : [], // those outside the picture's prices are not seen
     levelLines: single ? all(c, ".smc-overlay line.hint-line.key-level").map((one) => Number(getComputedStyle(one).strokeOpacity)) : [],
    candles: single ? c.chartModel.bars.map((one, at) => ({ x: c.indexToX(at) - step / 2, y: c.priceToY(one.high), w: step, h: c.priceToY(one.low) - c.priceToY(one.high) })).filter((one) => one.x + one.w > 0 && one.x < origin.width) : [], step };
}, big);
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const near = (a, b, said, by = 0.7) => assert.ok(Math.abs(a - b) <= by, said + ": " + a + " and " + b);
const lineOf = (one, name) => one.lines.find((line) => line.name.startsWith("practice-box-" + name));
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
const low = ({ h, y, ...one }) => ({ ...one, y: y + 2, h: h - 4 }); // a text's box is higher than its letters

// Nothing covers a name, no name is cut off, and the signal's letters are larger than the key levels'.
function readable(one, said) {
  const texts = [...one.names, ...one.ends];
  const names = [...texts, ...one.levels];
  names.forEach((a, at) => {
    assert.ok(a.x >= 0 && a.x + a.w <= one.width && a.y >= -1 && a.y + a.h <= one.pane + 1, said + ": cut off " + JSON.stringify(a));
    for (const b of names.slice(at + 1)) assert.equal(hit(low(a), low(b)), false, said + ": " + a.text + " on " + b.text);
    assert.equal(hit(low(a), one.badge), false, said + ": the badge on " + a.text);
  });
  assert.ok(one.badge.x >= 0 && one.badge.x + one.badge.w <= one.width && one.badge.y >= 0 && one.badge.y + one.badge.h <= one.pane, said + ": the badge is cut off");
  assert.ok(one.badgeText.x + one.badgeText.w <= one.badge.x + one.badge.w, said + ": the words leave the badge " + JSON.stringify([one.badge, one.badgeText]));
  for (const candle of one.candles) for (const name of [...texts.map(low), one.badge]) assert.equal(hit(candle, name), false, said + ": a candle under " + (name.text ?? "the badge"));
  for (const own of [...one.names, one.badgeText]) for (const level of one.levels) assert.ok(own.size > level.size, said + ": " + own.size + " and " + level.size);
}

const HIS = { large: true, visible };
for (const [name, more] of [["R2 waiting", { stage: "waiting", minutes: -8 }], ["R2 one minute after the entry", {}], ["R2 SHORT, 20 hours later", { stage: "open", side: "short", minutes: 1200 }], ["T3 open", { rule: "t3-4h", stage: "open", minutes: 600 }], ["T1 ended", { rule: "t1-4h", stage: "ended", minutes: 2400, exit: 20 * 3600e3 }]])
  test(name + ": every name is readable, with his own settings and at Show 50, 100 and 200 (SYNTHETIC)", async () => {
    await Promise.all([["his", HIS], ["50", { visible }], ["100", { visible, chartShow: "100" }], ["200", { visible, chartShow: "200" }]].map(async ([how, options]) => {
      const one = world(more);
      const { page, errors } = await panel(one, options);
      try {
        await show(page, one.key);
        if (how === "his") await few(page);
        const seen = await drawn(page);
        await shot(page, name + " " + how);
        readable(seen, name + " " + how);
        assert.deepEqual([...new Set(seen.names.map(({ size }) => size)), seen.badgeText.size], how === "his" ? [14.5, 15] : [12.5, 13]);
        const limit = seen.lines.find((line) => line.name === "paper-limit");
        if (how === "his" && limit) assert.ok(seen.names.every((label) => limit.x1 < label.x || limit.x1 > label.x + label.w), "the upright line is not in the names");
        if (how === "his") assert.ok(seen.candles.length <= 7, seen.candles.length + " candles");
        assert.ok(seen.levels.length >= 6, "the key levels keep names: " + seen.levels.length);
        for (const level of seen.levels) { assert.match(level.text, /^[A-Z0-9 ]+$/); assert.match(level.full, /\d/); assert.equal(level.size, how === "his" ? 12 : 11); }
        assert.deepEqual([...new Set(seen.levelLines)], [0.45], "quieter lines");
        assert.ok(seen.names.every((label) => label.x + label.w < seen.column.strip), "left of the volume profile");
        assert.ok(await noSideways(page));
        await page.locator("#paper-chart-bar button").click();
        await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan, .is-quiet"));
        await page.waitForTimeout(350);
        assert.equal(await page.locator("#chart-container .smc-overlay line.hint-line.key-level").count(), seen.levelLines.length, "no line was left out");
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    }));
  });

const WIDTHS = [["R2 waiting", { stage: "waiting", minutes: -8 }], ["R2 entered", {}], ["R2 left out", { stage: "left-out", minutes: -8 }], ["T1 SHORT open", { rule: "t1-4h", side: "short", stage: "open", minutes: 900 }]];
test("390 px, with and without the volume profile, and the pages at 390 and 1440 px: readable, nothing moves sideways (SYNTHETIC)", async () => {
  await Promise.all(WIDTHS.map(async ([name, more]) => {
    for (const [width, list] of [[390, visible], [390, ["key-levels"]], [1440, visible]]) {
      const one = world(more);
      const { page, errors } = await panel(one, { visible: list, width });
      try {
        await show(page, one.key);
        const seen = await drawn(page);
        if (width === 390) {
          readable(seen, name + " " + list);
          assert.deepEqual([seen.names[0].size, seen.badgeText.size], [11, 11.5]);
          assert.equal(seen.levels.length > 0, list.length === 1, "the key levels' names need the room of the profile");
        }
        assert.ok(await noSideways(page), name);
        await page.locator('.ps-card[data-signal-id="' + one.key + '"]').click();
        await page.locator(".ps-detail svg.ps-page-chart").waitFor();
        const own = await drawn(page, false);
        readable(own, name + " page " + width);
        assert.equal(await page.locator(".ps-detail .paper-badge[role=button]").count(), 0);
        if (SHOTS) await page.locator(".ps-detail svg.ps-page-chart").screenshot({ path: SHOTS + "/" + name + " page " + width + ".png" });
        assert.ok(await noSideways(page), name + " page");
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    }
  }));
});

test("waiting: red at once, light, dashed, with ≈; after the entry time with a note other words only; then the exact price (SYNTHETIC)", async () => {
  const look = {};
  for (const [name, more] of [["waiting", { stage: "waiting", minutes: -8 }], ["passed", { stage: "passed", minutes: 3 }], ["entered", {}]]) for (const side of ["long", "short"]) {
    const one = world({ ...more, side });
    const { page, errors } = await panel(one);
    try {
      await show(page, one.key);
      const seen = await drawn(page);
      look[name] = { alpha: seen.risk.alpha, fade: seen.fade, dashed: seen.lines.filter((line) => line.name.startsWith("practice-box")).map((line) => line.name.endsWith("is-dashed")), about: seen.names.slice(0, 2).map((label) => label.text.includes("≈")), words: (await badge(page)).split(" · ")[1] };
      const [entry, stop] = [lineOf(seen, "entry"), lineOf(seen, "stop")];
      assert.equal(stop.y1 > entry.y1, side === "long");
      near(Math.min(entry.y1, stop.y1), seen.risk.y, "red from the entry");
      near(Math.abs(entry.y1 - stop.y1), seen.risk.h, "to the stop");
      assert.ok(seen.free.h <= seen.risk.h + 0.7 && (side === "long" ? Math.abs(seen.free.y + seen.free.h - entry.y1) < 0.7 : Math.abs(seen.free.y - entry.y1) < 0.7), "grey-blue on the other side");
      assert.deepEqual([entry.wide, stop.wide], [2, 2]);
      // The box begins at the entry's own time, 15 minutes into its candle.
      const x = await page.evaluate(() => { const c = document.querySelector("#chart-container"); const last = c.chartModel.bars.length - 1; return c.indexToX(last) + (0.25 - 0.5) * (c.indexToX(1) - c.indexToX(0)); });
      near(seen.risk.x, x, "it begins at the entry time");
      assert.doesNotMatch(await page.locator("#chart-container").evaluate((node) => [...node.querySelectorAll(".paper-plan, .paper-box")].map((one) => one.outerHTML).join("")), /target|gain/);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
  const light = { alpha: 0.09, fade: 0.12, dashed: [true, true], about: [true, true] };
  assert.deepEqual(look, { waiting: { ...light, words: "waiting for entry" }, passed: { ...light, words: "entry time passed" }, entered: { alpha: 0.2, fade: 0.22, dashed: [false, false], about: [false, false], words: "entered" } });
});

// The whole chart as it stands in the page, without the running numbers of its clips.
const whole = (page) => page.evaluate(() => { const c = document.querySelector("#chart-container"); return [...[...c.querySelectorAll(".chart-under, .chart-overlay")].map((one) => one.innerHTML), c.dataset.labelSize, JSON.stringify(c.chartModel.overlays.map((one) => one.key)), document.querySelectorAll("#paper-chart-bar").length, JSON.stringify(["spot-research.desk-preferences.v1", "spot-research.chart-display.v1"].map((key) => localStorage.getItem(key)))].join("\n").replace(/(price-pane-clip|paper-curves|paper-fade)[-\w]*/g, "$1"); });
test("after the entry time without a note the chart is as if there were no signal, letter by letter, also when he had it on the chart; 'Remove from chart' and his settings (SYNTHETIC)", async () => {
  const one = world({ stage: "waiting", minutes: -8 });
  const { page, api, errors, posts } = await panel(one, HIS);
  try {
    await show(page, one.key);
    const kept = () => page.evaluate(() => JSON.stringify(Object.entries(localStorage).filter(([key]) => /desk-preferences|chart-display|chart-view|chart-show/.test(key)).sort()));
    const settings = await kept();
    await page.locator("#paper-chart-bar button").click();
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan, .paper-box, .is-quiet"));
    await page.waitForTimeout(400);
    const without = await whole(page);
    assert.equal(await kept(), settings, "his settings are not touched");
    assert.match(without, /SYNTHETIC|Prior|PD/);
    await show(page, one.key);
    assert.notEqual(await whole(page), without);
    // 08:16: the entry time has come, he saved no note.
    await page.clock.fastForward(9 * 60_000);
    await page.clock.runFor(2_000);
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan, .paper-box, .is-quiet"));
    await page.waitForTimeout(400);
    const strip = (text) => text.replace(/<title>[^<]*<\/title>/g, "");
    assert.equal(strip(await whole(page)), strip(without));
    // The record has the trade now: still nothing, and no button to draw it.
    api.paper = world({ mark: false }).paper;
    await page.clock.fastForward(60 * 60_000);
    await page.clock.runFor(2_000);
    const button = page.locator('#practice-signals .ps-cards .ps-show-chart[data-show-chart="' + one.key + '"]');
    assert.equal(await button.isDisabled(), true);
    assert.equal(await page.locator("#chart-container .paper-plan, #chart-container .paper-box, #chart-container .is-quiet").count(), 0);
    assert.deepEqual([errors, posts], [[], []]);
  } finally { await page.close(); }
});

test("one trade far up and one far down, note saved: the same words, colours and right end (SYNTHETIC)", async () => {
  const seen = [];
  for (const far of [0.004, -0.004]) {
    const one = world({ stage: "open", minutes: 600, far, change: (b) => Object.assign(b.open_trades[0], { last_price: far > 0 ? "61234" : "31234", open_result_after_entry_cost_usdt: far > 0 ? "9.17" : "-9.17" }) });
    const { page } = await panel(one);
    try {
      await show(page, one.key);
      const now = await drawn(page);
      const chart = await page.evaluate(() => [...document.querySelectorAll("#chart-container .paper-plan, #chart-container .paper-box")].map((node) => node.outerHTML).join(""));
      assert.doesNotMatch(chart, /61,?234|31,?234|9\.17/);
      seen.push(JSON.stringify([now.risk.x, now.risk.w, now.risk.alpha, now.fade, now.lines.map((line) => [line.name, line.x1, line.x2, line.color]), now.names.map((label) => label.text).filter((text) => !text.startsWith("day avg")), await page.locator("#paper-chart-bar").textContent(), await page.locator("#chart-container .paper-badge").evaluate((node) => [node.getAttribute("class"), node.getAttribute("aria-label"), node.dataset.tip ?? "", node.textContent])]));
    } finally { await page.close(); }
  }
  assert.equal(seen[0], seen[1]);
});

test("the right end: at the latest end in view with its words, at the names, or at the exit; R2, T3 and T1, LONG and SHORT (SYNTHETIC)", async () => {
  const HOUR = 3600e3;
  await Promise.all(["long", "short"].map(async (side) => {
    for (const [rule, stage, minutes, words, inView] of [["r2-1h", "entered", 1, "ends after 24 h", false], ["r2-1h", "open", 20 * 60, "ends after 24 h", true], ["t3-4h", "open", 40 * 60, "ends after 48 h", true], ["t1-4h", "open", 9 * 1440, "ends after 10 days at the latest", true], ["t1-4h", "entered", 1, "ends after 10 days at the latest", false], ["r2-1h", "ended", 20 * 60, null, false]]) {
      const said = [rule, stage, minutes, side].join(" ");
      const one = world({ rule, side, stage, minutes });
      const { page, errors } = await panel(one, { levels: false, visible: [] });
      try {
        await show(page, one.key);
        const seen = await drawn(page);
        const right = seen.risk.x + seen.risk.w;
        const limit = seen.lines.find((line) => line.name === "paper-limit");
        if (stage === "ended") {
          assert.ok(seen.faded, said);
          near(right, await page.locator("#chart-container .paper-exit").evaluate((node) => Number(node.getAttribute("cx"))), said + ": the exit");
          near(seen.risk.w, 7 * seen.step, said + ": seven hours");
          assert.equal(limit, undefined);
        } else if (inView) {
          near(seen.risk.w, { "r2-1h": 24, "t3-4h": 12, "t1-4h": 60 }[rule] * seen.step, said + ": the rule's time", 1);
          assert.ok(limit && limit.x1 === limit.x2, said + ": an upright line");
          near(limit.x1, right, said);
        } else {
          assert.ok(seen.risk.w >= 160, said + ": " + seen.risk.w + " px wide");
          assert.ok(right > seen.names[0].x + seen.names[0].w, said + ": the names are inside");
          assert.equal(limit, undefined, said);
        }
        assert.deepEqual(seen.ends.map((label) => label.text), words && !(rule === "t1-4h" && !seen.ends.length) ? [words] : [], said);
        for (const label of seen.ends) assert.ok(label.y >= seen.risk.y && label.y + label.h <= seen.risk.y + seen.risk.h && label.x + label.w <= right, said + ": in the red part");
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    }
  }));
  // On a phone at least 90 px.
  const one = world({ rule: "t1-4h", stage: "entered" });
  const { page } = await panel(one, { levels: false, visible: [], width: 390 });
  try { await show(page, one.key); const seen = await drawn(page); assert.ok(seen.risk.w >= 90, String(seen.risk.w)); } finally { await page.close(); }
});

test("no target and nothing green at T1, R2 and T3; the picture is not higher for the grey-blue part; VT-EMA and gold have no red (SYNTHETIC)", async () => {
  for (const rule of ["r2-1h", "t3-4h", "t1-4h"]) {
    const one = world({ rule, stage: "open", minutes: 600 });
    const { page } = await panel(one);
    try {
      await show(page, one.key);
      const seen = await drawn(page);
      assert.equal(seen.gain, null);
      assert.ok(seen.free.y >= 0, "cut at the edge of the picture");
      for (const { color } of seen.lines) assert.ok(["rgb(226, 232, 240)", "rgb(239, 68, 68)", "rgb(148, 163, 184)"].includes(color), color);
      assert.doesNotMatch([await page.locator("#paper-chart-bar").textContent(), ...seen.names.map((label) => label.text)].join(), /target/i);
    } finally { await page.close(); }
  }
  const one = world({});
  const { page, errors } = await panel(one, { levels: false, visible: [] });
  try {
    for (const key of ["vt:BTCUSDT", "00000000-0000-4000-8000-000000000207"]) {
      await show(page, key);
      const seen = await drawn(page);
      assert.deepEqual([seen.risk, seen.free, seen.gain], [null, null, null], key);
      assert.equal(seen.lines.length, 1);
      assert.ok(lineOf(seen, "entry").x2 > seen.column.left + 100, key + ": the entry line runs to the names' end");
      readable(seen, key);
    }
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("probably left out: dashed lines without colour, before and after the entry time; without prices or behind a hidden trade nothing (SYNTHETIC)", async () => {
  for (const [minutes, mark] of [[-8, false], [4, true]]) {
    const one = world({ stage: "left-out", minutes, mark });
    const { page, errors } = await panel(one);
    try {
      await show(page, one.key);
      const seen = await drawn(page);
      assert.match(await badge(page), /^R2 LONG [■□]+ · will probably be left out · open ›$/);
      assert.deepEqual([seen.risk, seen.free, seen.ends.length], [null, null, 0]);
      assert.deepEqual(seen.lines.map((line) => line.name).sort(), ["practice-box-entry is-dashed", "practice-box-stop is-dashed"]);
      assert.deepEqual(seen.names.slice(0, 2).map((label) => label.text.replace(/[\d,.]+/, "N")), ["close N", "stop N"], "no entry, and no ≈: two prices of the signal");
      readable(seen, "left out");
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
  const hidden = (b, { own, prices, page }) => { const row = { ...own, ...prices, signal_id: "t3-4h:BTCUSDT:long:2027-01-12T04:00:00Z", member_key: "t3-4h", signal_at: "2027-01-12T04:00:00Z", entry_at: "2027-01-12T04:15:00Z", mark: null, can_mark: true, size_usdt: "1.00", risk_usdt: "1.00", last_price: "1", open_result_after_entry_cost_usdt: "0.11", latest_exit_at: "2027-01-14T04:15:00Z" }; row.page = page(row); b.open_trades.push(row); };
  for (const more of [{ information: false }, { change: hidden }, { minutes: 4, mark: false }]) {
    const one = world({ stage: "left-out", minutes: -8, ...more });
    const { page, errors } = await panel(one);
    try {
      assert.equal(await page.locator('#practice-signals .ps-cards .ps-show-chart[data-show-chart="' + one.key + '"]').isDisabled(), true, JSON.stringify(more));
      assert.equal(await page.locator("#chart-container .paper-plan, #chart-container .paper-box, #chart-container .is-quiet").count(), 0);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
});

// A practice signal with prices inside the candles of the walk.
const PRACTICE = "00000000-0000-4000-8000-000000000201";
const practiceWorld = () => ({ ...walkWorld(), start: 2300, now: NOW, practice: practicePages(practicePages().items.map((one) => (one.signal_id === PRACTICE ? { ...one, status: "TRIGGERED", candle_close_time: "2027-01-10T04:00:00Z", plan: { entry: "2330", stop: "2350", target: "2290", reward_to_risk: "2.00" } } : one))) });
async function showPractice(page) {
  await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${PRACTICE}"], .ps-card[data-signal-id="${PRACTICE}"] .ps-show-chart`).first().click();
  await page.locator(`#chart-container .practice-badge[data-signal-id="${PRACTICE}"]`).waitFor();
  await page.waitForTimeout(400);
}
test("a practice signal without a paper signal, and the page of a trade without a note, have nothing of the new look (SYNTHETIC)", async () => {
  const { page, errors } = await panel(practiceWorld(), { ...HIS, boxes: true, coin: "ETHUSDT" });
  try {
    await showPractice(page);
    await shot(page, "practice his");
    const seen = await page.evaluate(() => {
      const c = document.querySelector("#chart-container");
      const [rect, text] = ["rect", "text"].map((tag) => c.querySelector(".practice-badge " + tag));
      const number = (node, name) => Number(node.getAttribute(name));
      return { rect: rect.getAttributeNames(), height: number(rect, "height"), text: [number(text, "x") - number(rect, "x"), number(text, "y") - number(rect, "y")], size: getComputedStyle(text).fontSize,
        lines: [...c.querySelectorAll(".practice-box line")].map((line) => getComputedStyle(line).strokeWidth), levels: [...c.querySelectorAll(".smc-overlay text.key-level")].map((one) => [one.textContent.length > 12, getComputedStyle(one).fontSize]), fresh: c.querySelectorAll(".paper-clear, .is-clear, .is-quiet, .paper-risk").length };
    });
    assert.deepEqual([seen.rect, seen.height, seen.text.map((one) => Math.round(one * 10) / 10), seen.size, seen.fresh], [["x", "y", "width", "height", "rx", "class"], 18, [6, 13], "10.5px", 0]);
    assert.ok(seen.lines.length > 0 && seen.lines.every((wide) => wide === "1.5px"));
    assert.ok(seen.levels.length > 0 && seen.levels.every(([full, size]) => full && size === "13px"), JSON.stringify(seen.levels));
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
  const one = world({ mark: false });
  const own = await panel(one);
  try {
    await own.page.locator('.ps-card[data-signal-id="' + one.key + '"]').click();
    await own.page.locator(".ps-detail svg.ps-page-chart").waitFor();
    const page_ = await own.page.locator(".ps-detail svg.ps-page-chart").evaluate((node) => ({ fresh: node.querySelectorAll(".paper-badge, .is-clear, .paper-risk, .paper-free, .paper-limit, .paper-ends, .paper-curve-edge, .paper-lead").length + Number(node.matches(".paper-clear")), names: [...node.querySelectorAll(".paper-plan-label")].map((name) => [name.textContent.split(" ")[0], getComputedStyle(name).fontSize]) }));
    assert.deepEqual(page_, { fresh: 0, names: [["entry", "10.5px"], ["stop", "10.5px"], ["day", "10.5px"]] });
  } finally { await own.page.close(); }
});

if (SHOTS) test("pictures of VT-EMA, gold and an order-flow signal (made-up data)", async () => {
  const signals = [flowSignal("both", { minutes: 90 })];
  const one = world({ minutes: 5 * 60 });
  const { page } = await panel({ ...one, flow: flowBody((b) => { const share = one.start / 45600; b.signals = b.signals.map((row) => ({ ...row, trades: row.trades.map((trade) => ({ ...trade, ...Object.fromEntries(["entry", "stop", "target"].map((name) => [name, (Number(trade[name]) * share).toFixed(2)])) })) })); }, signals) }, { ...HIS, filter: { list: "" } });
  try {
    for (const [name, key] of [["VT-EMA his", "vt:BTCUSDT"], ["gold his", "00000000-0000-4000-8000-000000000207"], ["order flow his", keyOf("both")]]) { await show(page, key); await shot(page, name); }
  } finally { await page.close(); }
});
