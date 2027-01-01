// #516 two repairs of the chart: the upright line of the latest end leaves out the signal's names, and on a phone the badge
// never covers the event markers' line of words. Every candle, price, event and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { allItems, withNotes } from "../../apps/web/src/signal-lists.mjs";
import { chartPlan } from "../../apps/web/src/signal-pages.mjs";
import { practicePages } from "./signal-pages-fixture.mjs";
import { allLevels, world } from "./paper-signals-clear-fixture.mjs";
import { openPanel, start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);
const F = JSON.parse(readFileSync(new URL("./events-fixture.json", import.meta.url), "utf8"));
const iso = (at) => new Date(at).toISOString();
// SYNTHETIC events at the given times, and nothing else.
const eventsAt = (times) => (name) => (name === "upcoming" ? { ...F.calendarAll, events: F.calendarAll.events.slice(0, times.length).map((one, at) => ({ ...one, scheduled_utc: iso(times[at]) })) } : null);
const panel = (one, { labels = "Large", ...more } = {}) => openPanel({ ...one, keyLevels: allLevels("BTCUSDT", one.start, one.now), chartShow: "50", visible: ["key-levels", "vwap", "volume-profile"], ...more,
  before: (page) => page.addInitScript((size) => localStorage.setItem("spot-research.chart-display.v1", JSON.stringify({ scaleIndicators: false, labels: size })), labels) });
async function show(page, key) {
  await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${key}"]`).click();
  await page.locator(`#chart-container .paper-plan[data-paper-signal="${key}"] .paper-badge`).waitFor();
  await page.waitForTimeout(400);
}
const RULES = ["t1-4h", "r2-1h", "t3-4h"];
const SIDES = ["long", "short"];
// No piece of the line stands on a name (its letters, without the empty part of a text's box), and all pieces are on one x.
function clearOfNames({ pieces, names }, said) {
  for (const piece of pieces) {
    assert.equal(piece.x1, piece.x2, said);
    assert.equal(piece.x1, pieces[0].x1, `${said}: every piece at the exact time`);
    for (const name of names) assert.ok(piece.x1 < name.x - 1 || piece.x1 > name.x + name.w + 1 || piece.y2 <= name.y + 1 || piece.y1 >= name.y + name.h - 1, `${said}: the line on ${name.text} ${JSON.stringify([piece, name])}`);
  }
}

test("large labels and 50 candles, the latest end at ten places across the names' column: the line never touches a name; T1, R2 and T3, buy and sell (SYNTHETIC)", async () => {
  const plans = RULES.flatMap((rule) => SIDES.map((side) => {
    const one = world({ rule, side, stage: "open", minutes: 300 });
    const items = allItems({ practice: practicePages(), paper: withNotes(one.paper), vt: one.vt, now: one.now });
    const { curves: _, ...plan } = chartPlan(items.find((item) => item.key === one.key), items, one.now);
    return { said: `${rule} ${side}`, plan, start: one.start };
  }));
  const { page, errors } = await openPanel({});
  try {
    const seen = await page.evaluate(async (given) => {
      const { drawPaperSignal, SIZES, columnWidth } = await import("/src/paper-signal-chart.mjs");
      const svgNode = (tag, attributes = {}) => { const node = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value); return node; };
      const [W, H, spacing] = [1100, 420, 14];
      const out = [];
      for (const { said, plan, start } of given) {
        const size = SIZES.large;
        const curves = plan.averages.map(({ className, name }, at) => ({ className, day: name === "day avg", text: `${name} ${(start * (1.006 - at * 0.004)).toFixed(1)}`, parts: [Array.from({ length: 50 }, (_, index) => ({ at: index, value: start * (1.006 - at * 0.004) }))] }));
        const wide = columnWidth({ levels: plan.levels, curves, size });
        const right = W - wide - 4;
        for (let step = 0; step < 10; step += 1) {
          const root = svgNode("svg", { width: W, height: H });
          const zones = svgNode("g");
          const over = svgNode("g");
          root.append(zones, over);
          document.querySelector("#chart-container").append(root);
          const at = right + 4 + (wide * (step + 0.5)) / 10;
          const xOf = (place) => (place === 999 ? at : right - 40 - (49 - place) * spacing);
          const [hi, lo] = [start * 1.02, start * 0.98];
          drawPaperSignal({ zones, over }, plan, { svgNode, xOf, yOf: (value) => 20 + ((hi - value) / (hi - lo)) * (H - 40), left: 0, right, labels: { x: right + 4, right: W, far: W, top: 0 }, top: 0, bottom: H, hi, lo, turns: false, spacing, last: 49,
            candles: Array.from({ length: 50 }, (_, index) => ({ at: index, high: start * 1.004, low: start * 0.996 })), curves, own: 40, from: 41.25, to: null, limit: 999, cut: null, size, narrow: false, blocks: [], key: plan.key, open: null });
          const pieces = [...zones.querySelectorAll(".paper-limit")].map((line) => Object.fromEntries(["x1", "x2", "y1", "y2"].map((name) => [name, Number(line.getAttribute(name))])));
          const names = [...over.querySelectorAll(".paper-plan-label, .paper-ends")].map((node) => { const box = node.getBBox(); return { text: node.textContent, x: box.x, w: box.width, y: box.y + 3, h: box.height - 6 }; });
          const risk = zones.querySelector(".paper-risk").getBBox();
          const free = zones.querySelector(".paper-free").getBBox();
          out.push({ said: `${said}, place ${step}`, at, pieces, names, top: Math.min(risk.y, free.y), bottom: Math.max(risk.y + risk.height, free.y + free.height), size: size.name });
          root.remove();
        }
      }
      return out;
    }, plans);
    assert.equal(seen.length, 60);
    for (const one of seen) {
      clearOfNames(one, one.said);
      assert.ok(Math.abs(one.pieces[0].x1 - one.at) < 0.06, one.said);
      // Above, between and below the names it goes on: what is missing is no more than the names on it with 2 px on each side.
      const on = one.names.filter((name) => one.at > name.x - 3 && one.at < name.x + name.w + 3);
      const drawn = one.pieces.reduce((sum, { y1, y2 }) => sum + y2 - y1, 0);
      assert.ok(one.bottom - one.top - drawn <= on.length * (one.size + 7) + 1, `${one.said}: ${one.bottom - one.top - drawn} px are missing for ${on.length} names`);
      if (!on.length) assert.equal(one.pieces.length, 1, one.said);
    }
    assert.ok(seen.filter((one) => one.pieces.length > 1).length >= 12, "it was cut in many of them");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the same on his chart and on the signal's own page, hour after hour (SYNTHETIC)", async () => {
  const cut = { big: 0, own: 0 };
  await Promise.all([0, 1, 2, 3].map(async (lane) => {
    for (const hours of [6, 7, 8, 9, 10, 11, 12, 13].filter((_, at) => at % 4 === lane)) {
      const one = world({ stage: "open", side: hours % 2 ? "short" : "long", minutes: hours * 60 });
      const { page, errors } = await panel(one);
      const look = (big) => page.evaluate((single) => {
        const over = document.querySelector(single ? "#chart-container .paper-plan" : ".ps-detail svg.ps-page-chart");
        const under = single ? document.querySelector("#chart-container .chart-under") : over;
        return { pieces: [...under.querySelectorAll(".paper-limit")].map((line) => Object.fromEntries(["x1", "x2", "y1", "y2"].map((name) => [name, Number(line.getAttribute(name))]))),
          names: [...over.querySelectorAll(".paper-plan-label, .paper-ends")].map((node) => { const box = node.getBBox(); return { text: node.textContent, x: box.x, w: box.width, y: box.y + 3, h: box.height - 6 }; }) };
      }, big);
      try {
        await show(page, one.key);
        const big = await look(true);
        clearOfNames(big, `chart, ${hours} h`);
        if (big.pieces.length > 1) cut.big += 1;
        await page.locator(`.ps-card[data-signal-id="${one.key}"]`).click();
        await page.locator(".ps-detail svg.ps-page-chart").waitFor();
        const own = await look(false);
        clearOfNames(own, `page, ${hours} h`);
        if (own.pieces.length > 1) cut.own += 1;
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    }
  }));
  assert.ok(cut.big > 0, "the line was cut on the chart");
});

test("390 px with event markers: the badge never covers their line of words, for a buy and a sell, also when no place is free (SYNTHETIC)", async () => {
  await Promise.all(SIDES.flatMap((side) => [["open", 1200], ["entered", 1]].map(async ([stage, minutes]) => {
    const one = world({ side, stage, minutes });
    const { page, errors } = await panel(one, { width: 390, labels: "Normal", events: eventsAt([one.now - 5 * 3600e3, one.now - 12 * 3600e3]) });
    try {
      await show(page, one.key);
      await page.locator("#chart-container .event-markers-note").waitFor();
      const { badge, note, noteX, tags, text } = await page.evaluate(() => {
        const box = (node) => { const { x, y, width: w, height: h } = node.getBBox(); return { x, y, w, h }; };
        const c = document.querySelector("#chart-container");
        return { badge: box(c.querySelector(".paper-badge rect")), note: box(c.querySelector(".event-markers-note")), noteX: c.querySelector(".event-markers-note").getAttribute("x"), tags: [...c.querySelectorAll(".event-tag")].map(box), text: c.querySelector(".event-markers-note").textContent };
      });
      const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
      assert.equal(text, "Markers show when things happened — not signals");
      assert.equal(noteX, "6", "the line of words stays where it was");
      assert.ok(tags.length >= 1);
      for (const other of [note, ...tags]) assert.equal(hit(badge, other), false, `${side} ${stage}: ${JSON.stringify([badge, other])}`);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  })));
  const { badgePlace } = await import("../../apps/web/src/paper-signal-chart.mjs");
  const area = { left: 2, right: 300, top: 2, bottom: 200 };
  const full = { x: 0, y: 0, w: 300, h: 200 };
  assert.deepEqual(badgePlace(10, 100, [full], area, 21), { x: 10, y: 2 }, "no place at all: as before");
  const note = { x: 6, y: 1, w: 250, h: 14, loose: true, firm: true };
  assert.equal(badgePlace(10, 100, [full, note], area, 21).y, 20, "but never on the line of words");
});
