// #516 paper signals drawn on both charts, measured in a real browser. Every candle, price and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { AUTHORITY, K, NOW, P } from "./signal-lists-fixture.mjs";
import { note } from "./paper-record-fixture.mjs";
import { practicePages, walkWorld } from "./signal-pages-fixture.mjs";
import { openPanel, start, stop } from "./signal-pages-browser.mjs";

test.before(start);
test.after(stop);

const VT = "vt:ETHUSDT";
const card = (page, key) => page.locator(`.ps-card[data-signal-id="${key}"]`);
const bar = (page) => page.locator("#paper-chart-bar");
async function show(page, key) {
  await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${key}"]`).click();
  await page.locator(`#chart-container .paper-plan[data-paper-signal="${key}"] .paper-badge`).waitFor();
  await page.waitForTimeout(350); // the range asked for is applied a frame later
}
async function open(page, key) {
  await card(page, key).click();
  await page.locator(".ps-detail svg.ps-page-chart").waitFor();
}
const back = (page) => page.locator("[data-control=practice-back]").click();

// Everything drawn, in the chart's own pixels: { badge, zone, lines, curves, candles, points, labels, frame }.
const drawn = (page, big) => page.evaluate((single) => {
  const c = document.querySelector("#chart-container");
  const over = single ? c.querySelector(".paper-plan") : document.querySelector(".ps-detail svg.ps-page-chart");
  const under = single ? c.querySelector(".chart-under") : over;
  const origin = (single ? c.querySelector(".chart-overlay") : over).getBoundingClientRect();
  const box = (node) => { if (!node) return null; const r = node.getBBox(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  const all = (from, what) => [...from.querySelectorAll(what)];
  const pane = single ? Number(c.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("height")) : origin.height;
  let candles;
  if (single) {
    const step = c.indexToX(1) - c.indexToX(0);
    candles = c.chartModel.bars.map((one, at) => ({ x: c.indexToX(at) - step / 2, y: c.priceToY(one.high), w: step, h: c.priceToY(one.low) - c.priceToY(one.high) })).filter((one) => one.x + one.w > 0 && one.x < origin.width);
  } else candles = all(over, ".ps-mc-up, .ps-mc-down").map((one) => { const r = one.getBBox(); return { x: r.x - 3, y: r.y, w: 6, h: r.height }; });
  const [badge, zone, frame] = [over.querySelector(".paper-badge"), under.querySelector(".paper-box .paper-risk, .paper-box-time-zone"), over.querySelector(".paper-plan-own")];
  const clip = box(over.querySelector('clipPath[id^="paper-curves"] rect'));
  return { width: origin.width, pane, clip, badge: box(badge?.querySelector("rect")), text: badge?.querySelector("text").textContent ?? null, quiet: badge?.classList.contains("is-closed") ?? null,
    zone: box(zone), zoneClass: zone?.getAttribute("class") ?? null, free: under.querySelectorAll(".paper-free").length, limit: Number(under.querySelector(".paper-limit")?.getAttribute("x1") ?? NaN), faded: Boolean(under.querySelector(".paper-box.is-closed")), frame: box(frame),
    lines: all(under, ".paper-box line:not(.paper-limit)").map((one) => ({ name: one.getAttribute("class"), x1: Number(one.getAttribute("x1")), x2: Number(one.getAttribute("x2")), y: Number(one.getAttribute("y1")) })),
    curves: all(over, ".ps-mc-curve").map((one) => one.getAttribute("points").split(" ").map((point) => point.split(",").map(Number))), candles,
    entry: box(over.querySelector(".paper-entry")), exit: box(over.querySelector(".paper-exit")), turns: over.querySelectorAll("line.ps-mc-turns").length,
    labels: all(over, ".paper-plan-label").map((one) => ({ text: [...one.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join(""), ...box(one) })) };
}, big);
const middle = (one) => one.x + one.w / 2;
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
function badgeIsFree(one, said) {
  const { badge } = one;
  assert.ok(badge.x >= 0 && badge.x + badge.w <= one.width && badge.y >= 0 && badge.y + badge.h <= one.pane, `${said}: inside the picture ${JSON.stringify(badge)}`);
  assert.equal(one.candles.some((candle) => hit(badge, candle)), false, `${said}: a candle`);
  for (const line of one.lines) assert.equal(hit(badge, { x: line.x1, w: line.x2 - line.x1, y: line.y, h: 0.1 }), false, `${said}: ${line.name}`);
  for (const points of one.curves) for (let at = 1; at < points.length; at += 1) for (let part = 0; part <= 1; part += 0.1) {
    const [x, y] = [0, 1].map((axis) => points[at - 1][axis] + (points[at][axis] - points[at - 1][axis]) * part);
    if (y >= one.clip.y && y <= one.clip.y + one.clip.h) assert.equal(hit(badge, { x, y, w: 0.1, h: 0.1 }), false, `${said}: a curve`);
  }
  for (const label of one.labels) assert.equal(hit(badge, label), false, `${said}: ${label.text}`);
  one.labels.forEach((a, at) => one.labels.slice(at + 1).forEach((b) => assert.equal(hit({ ...a, h: 9 }, { ...b, h: 9 }), false, `${said}: ${a.text} on ${b.text}`)));
}
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

for (const [width, chartShow] of [[1440, "50"], [1440, "200"], [390, "50"], [1920, "100"]]) {
  test(`${width} px, Show ${chartShow}: the badge of a LONG and a SHORT touches nothing, on both charts; nothing moves sideways`, async () => {
    const { page, errors } = await openPanel({ ...walkWorld(), width, chartShow });
    try {
      for (const key of [VT, K.sol, K.ada, K.eth, K.busy, K.xrp]) {
        await show(page, key);
        const big = await drawn(page, true);
        badgeIsFree(big, `${key} big`);
        assert.equal(big.quiet, [K.eth, K.busy].includes(key), key);
        if (big.entry) assert.ok(big.badge.x <= middle(big.entry) + 0.6 && big.badge.x + big.badge.w >= middle(big.entry) - 6, `${key}: the badge stands at its entry`);
        assert.ok(await noSideways(page), `${key} ${width}`);
        await open(page, key);
        const own = await drawn(page, false);
        badgeIsFree(own, `${key} page`);
        assert.match(own.text, /^(VT-EMA|T1|T3) (LONG|SHORT)$/);
        assert.equal(await page.locator(".ps-detail .paper-badge[role=button]").count(), 0, "no click on the page");
        assert.ok(await noSideways(page), `${key} page ${width}`);
        await back(page);
      }
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
}

test("the turning price far away or 0.6 of the range away: the picture is as high as without one, at Show 50 and 200", async () => {
  for (const chartShow of ["50", "200"]) {
    const world = walkWorld();
    const rows = world.candles("ETHUSDT", "1d").perp_candles.slice(-Number(chartShow));
    const [top, low, last] = [Math.max(...rows.map((one) => Number(one.high))), Math.min(...rows.map((one) => Number(one.low))), Number(rows.at(-2).close)];
    const seen = [];
    const { page, api, errors } = await openPanel({ ...world, chartShow });
    try {
      for (const [turning, side] of [[null, "short"], [last * 2.26, "short"], [last * 0.38, "long"], [top + (top - low) * 0.6, "short"]]) {
        api.vt = walkWorld({ vt: (b) => { Object.assign(b.coins[1].page, { turning_price: turning === null ? null : turning.toFixed(5), turns_when_close_is: side === "long" ? "below" : "above" }); b.coins[1].at_last_daily_close.position = side; } }).vt;
        await page.clock.fastForward(16 * 60_000); // the list is read again
        await page.clock.runFor(1_000);
        await show(page, VT);
        seen.push(await page.evaluate(([a, b]) => { const c = document.querySelector("#chart-container"); return [a, b].map((one) => Math.round(c.priceToY(one) * 10) / 10); }, [top, low]));
        const said = await bar(page).textContent();
        if (turning === null) assert.doesNotMatch(said, /It turns/);
        else assert.match(said, side === "long" ? /It turns if a daily close is below [\d,.]+\. That is 62% down from the last close, outside this picture\./ : /It turns if a daily close is above [\d,.]+\. That is [\d.]+% up from the last close, outside this picture\./);
        assert.equal((await drawn(page, true)).turns, 0);
      }
      for (const one of seen) assert.deepEqual(one, seen[0], chartShow);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
});

test("the red part reaches from entry to stop and from the entry's time to the names or to the exit; VT-EMA grey; waiting red too, not taken not", async () => {
  const { page, errors } = await openPanel({ ...walkWorld(), chartShow: "100" });
  try {
    const x = (place) => page.evaluate((at) => { const c = document.querySelector("#chart-container"); const whole = Math.floor(at); return c.indexToX(whole) + (at - whole) * (c.indexToX(1) - c.indexToX(0)); }, place);
    const near = (a, b, said) => assert.ok(Math.abs(a - b) <= 0.6, `${said}: ${a} and ${b}`);
    const line = (one, name) => one.lines.find((item) => item.name.startsWith(`practice-box-${name}`));
    await show(page, K.sol);
    let one = await drawn(page, true);
    // Its entry is 15 minutes into the candle that opened at 16:00 on 9 Jan: 16 candles of 4 hours before the last one.
    near(one.zone.x, await x(499 - 16 - 0.5 + 1 / 16), "the entry's own time");
    assert.ok(one.zone.x + one.zone.w > Math.max(...one.labels.map((label) => label.x + label.w)) && Number.isNaN(one.limit), "as far as the names: its ten days are not in the picture");
    near(one.zone.y, line(one, "stop").y, "the stop of a SHORT is above");
    near(one.zone.y + one.zone.h, line(one, "entry").y, "the entry");
    assert.deepEqual([one.zoneClass, one.faded, one.exit], ["paper-risk", false, null]);
    near(middle(one.entry), one.zone.x, "the light point");
    await show(page, K.eth);
    one = await drawn(page, true);
    near(one.zone.x + one.zone.w, middle(one.exit), "the exit");
    assert.deepEqual([one.faded, line(one, "entry").x2 === line(one, "stop").x2], [true, true]);
    near(line(one, "entry").x2, one.zone.x + one.zone.w, "the lines end there too");
    await show(page, VT);
    one = await drawn(page, true);
    assert.deepEqual([one.zoneClass, one.zone.y, Math.round(one.zone.h) === Math.round(one.pane), one.lines.length], ["paper-box-time-zone", 0, true, 1]);
    near(one.zone.x, await x(499 - 15 - 0.5), "00:00 UTC is the border between two candles");
    // The frame is on the candle of 27 Dec, the point on its right border.
    near(one.frame.x + one.frame.w, middle(one.entry), "the frame's right border");
    near(middle(one.frame), await x(499 - 16), "the candle of 27 Dec");
    for (const key of [K.busy, K.xrp]) {
      await show(page, key);
      one = await drawn(page, true);
      assert.deepEqual([one.zoneClass, one.free, one.lines.every((item) => item.name.endsWith("is-dashed")), one.lines.length], [...(key === K.xrp ? ["paper-risk", 1] : [null, 0]), true, 2], key);
    }
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("two trades, one far up and one far down (SYNTHETIC): the same colours, badge, labels and words", async () => {
  const seen = [];
  for (const way of [1, -1]) {
    const world = walkWorld({ steer: (coin, at) => (coin === "SOLUSDT" && at >= Date.parse("2027-01-09T20:00:00Z") ? way * 0.01 : 0), change: (b) => Object.assign(b.open_trades.find((row) => row.coin === "SOLUSDT"), { last_price: way > 0 ? "210" : "160", open_result_after_entry_cost_usdt: way > 0 ? "-9.11" : "9.11" }) });
    const { page } = await openPanel({ ...world, chartShow: "50" });
    try {
      await show(page, K.sol);
      const { text, quiet, zoneClass, faded, labels } = await drawn(page, true); // the averages follow the candles, so their numbers do too
      seen.push(JSON.stringify([text, quiet, zoneClass, faded, labels.map((one) => one.text.replace(/^(EMA\d+) .*/, "$1")).sort(), await bar(page).textContent(), await page.locator("#chart-container .paper-badge").evaluate((node) => [node.getAttribute("class"), node.getAttribute("aria-label"), node.dataset.tip])]));
    } finally { await page.close(); }
  }
  assert.equal(seen[0], seen[1]);
  assert.match(seen[0], /paper signal, not an order/);
});

test("on another timeframe: no curve, no frame, the badge and the grey area stay; an entry left of the view has its badge at the edge", async () => {
  const long = new Date(Math.floor(NOW / 864e5) * 864e5 - 120 * 864e5).toISOString();
  const world = walkWorld({ vt: (b) => { b.coins[0].at_last_daily_close.entry_date = long; } });
  const { page, errors } = await openPanel({ ...world, chartShow: "50" });
  try {
    await show(page, VT);
    await page.locator('#timeframe-pills [data-timeframe="4h"]').click();
    await page.waitForFunction(() => /The averages are shown on 1d\./.test(document.querySelector("#paper-chart-bar")?.textContent ?? ""));
    await page.waitForTimeout(350);
    let one = await drawn(page, true);
    assert.deepEqual([one.curves.length, one.frame, one.zoneClass, one.lines.length], [0, null, "paper-box-time-zone", 1]);
    assert.doesNotMatch(await bar(page).textContent(), /Yellow frame/);
    badgeIsFree(one, "1d on 4h");
    // Open for 120 days: on its page the last 90 candles, the entry left of them.
    await open(page, "vt:BTCUSDT");
    one = await drawn(page, false);
    assert.deepEqual([one.candles.length, one.text, one.entry, one.frame], [90, "← VT-EMA LONG", null, null]);
    assert.ok(Math.abs(one.zone.x - 10) < 0.6 && one.badge.x < 20, JSON.stringify(one.zone));
    badgeIsFree(one, "120 days");
    await back(page);
    // The same on the big chart, once he has zoomed past it.
    await show(page, "vt:BTCUSDT");
    for (let press = 0; press < 5; press += 1) await page.locator("#chart-container .chart-stage").press("+");
    await page.waitForTimeout(350);
    one = await drawn(page, true);
    assert.match(one.text, /^← VT-EMA LONG · entered · open ›$/);
    assert.deepEqual([one.entry, one.frame, Math.round(one.zone.x)], [null, null, 0]);
    assert.doesNotMatch(await bar(page).textContent(), /Yellow frame/);
    badgeIsFree(one, "zoomed");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the badge opens the right page by mouse and by keyboard; gold opens its own", async () => {
  const { page, errors, posts } = await openPanel({ ...walkWorld(), show: "ACTIVE" });
  const title = () => page.locator(".ps-detail h3").textContent();
  try {
    for (const [key, press, expected] of [[K.sol, null, /^SOLUSDT PERP · 4h · T1/], [VT, "Enter", /^ETHUSDT PERP · 1d · VT-EMA/], [K.xrp, " ", /^XRPUSDT PERP · 4h · T1/], [P(7), null, /^XAUUSDT PERP · 1d · S4/]]) {
      await show(page, key);
      const badge = page.locator("#chart-container .paper-badge");
      if (press) { await badge.focus(); await page.keyboard.press(press); } else await badge.click();
      await page.locator(".ps-detail h3").waitFor();
      assert.match(await title(), expected);
      await back(page);
    }
    assert.deepEqual([errors, posts], [[], []]);
  } finally { await page.close(); }
});

test("a hidden trade, up and down, with other costs: page, card and big chart the same letter by letter, no cost in USDT", async () => {
  const costs = (value) => ({ in: value, out: value, out_is_about: true, round_trip: value, counted_round_trip: value, funding_included: false });
  const seen = [];
  for (const [way, cost, last] of [[1, "0.1177", "48111.5"], [-1, "0.2299", "43222.5"]]) {
    const world = walkWorld({ steer: (coin, at) => (coin === "BTCUSDT" && at >= Date.parse("2027-01-11T11:00:00Z") ? way * 0.004 : 0),
      change: (b) => { const row = b.open_trades.find((one) => one.coin === "BTCUSDT"); Object.assign(row, { last_price: last, open_result_after_entry_cost_usdt: way > 0 ? "4.31" : "-3.89" }); row.page.costs_usdt = costs(cost); } });
    const { page, errors } = await openPanel(world);
    try {
      const button = page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${K.btc}"]`);
      assert.deepEqual([await button.textContent(), await button.isDisabled()], ["Show on chart: after your note", true]);
      await open(page, K.btc);
      const one = await drawn(page, false);
      assert.deepEqual([one.badge, one.zone, one.entry, one.exit], [null, null, null, null]);
      const texts = await page.evaluate(([key]) => [document.querySelector(`.ps-card[data-signal-id="${key}"]`).outerHTML, document.querySelector(".ps-detail").outerHTML, document.querySelector(".ps-side-col").outerHTML, document.querySelectorAll("#chart-container .paper-plan, #chart-container .paper-box, #paper-chart-bar").length], [K.btc]);
      const text = JSON.stringify(texts).replace(/paper-curves-\d+/g, "paper-curves");
      assert.doesNotMatch(text, /0\.1177|0\.2299|0\.177|0\.345|48,?111|43,?222|costs_usdt/);
      seen.push(text);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
  assert.equal(seen[0], seen[1]);
});

// SYNTHETIC: a practice signal in the coin and timeframe of the ended T1 trade, both with prices inside the candles.
function both() {
  const world = walkWorld();
  const rows = world.candles("ETHUSDT", "4h").perp_candles;
  const at = rows.findIndex((one) => one.open_time === "2027-01-03T08:00:00.000Z");
  const low = Math.min(...rows.slice(-40).map((one) => Number(one.low)));
  const entry = Number(rows[at].open);
  const paper = walkWorld({ change: (b) => Object.assign(b.finished_trades.trades.find((row) => row.coin === "ETHUSDT"), { stop_price: ((entry + Math.min(low, entry * 0.995)) / 2).toFixed(5) }) }).paper;
  const practice = practicePages(practicePages().items.map((one) => (one.signal_id === P(1) ? { ...one, status: "TRIGGERED", candle_close_time: "2027-01-10T04:00:00Z", plan: { entry: "2330", stop: "2350", target: "2290", reward_to_risk: "2.00" } } : one)));
  return { ...world, paper, practice };
}
const attributes = (page) => page.evaluate(() => [...document.querySelectorAll("#chart-container .practice-box, #chart-container .practice-box-texts, #chart-container .practice-badge")].map((node) => node.outerHTML.replace(/data-tip-id="[^"]*"/g, "")));

test("a practice signal is the same with a paper signal beside it, attribute by attribute; with the practice boxes off the red part is seen", async () => {
  const { page, errors } = await openPanel({ ...both(), boxes: true, chartShow: "100" });
  try {
    const counts = () => page.locator("[data-control=practice-count]").textContent();
    const before = await counts();
    await show(page, K.eth);
    // One step of his own zoom: from then on the candles stay where he put them.
    await page.locator("#chart-container .chart-stage").press("+");
    await page.waitForTimeout(350);
    const beside = await attributes(page);
    assert.equal(beside.length, 3, "box, texts and badge");
    assert.equal(await page.locator("#chart-container .practice-under-bg").count(), 1, "one background for both");
    badgeIsFree(await drawn(page, true), "beside a practice signal");
    assert.equal(hit((await drawn(page, true)).badge, await page.locator("#chart-container .practice-badge rect").evaluate((node) => { const r = node.getBBox(); return { x: r.x, y: r.y, w: r.width, h: r.height }; })), false, "not on the practice badge");
    await bar(page).locator("button").click();
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, #chart-container .paper-plan, #chart-container .paper-box, #chart-container .paper-badge"));
    await page.waitForTimeout(350);
    assert.deepEqual(await attributes(page), beside);
    assert.equal(await counts(), before);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
  const off = await openPanel({ ...both(), chartShow: "100" });
  try {
    const background = () => off.page.evaluate(() => document.querySelector("#chart-container").textContent !== null && document.querySelectorAll("#chart-container .practice-under-bg").length);
    await show(off.page, K.sol);
    assert.equal(await off.page.locator("#chart-container .practice-box, #chart-container .practice-badge").count(), 0);
    // The canvas lets the red part through: a point of it, away from the candles, is not the chart's own dark colour.
    const { zone } = await drawn(off.page, true);
    const picture = await off.page.locator("#chart-container .chart-stage").screenshot();
    const color = await off.page.evaluate(async ([data, x, y]) => { const image = new Image(); image.src = `data:image/png;base64,${data}`; await image.decode(); const canvas = document.createElement("canvas"); canvas.width = image.width; canvas.height = image.height; const paint = canvas.getContext("2d"); paint.drawImage(image, 0, 0); return [...paint.getImageData(x, y, 1, 1).data]; }, [picture.toString("base64"), Math.round(zone.x + zone.w - 3), Math.round(zone.y + 5)]);
    assert.ok(color[0] > color[1] + 15, `red is seen: ${color}`);
    await bar(off.page).locator("button").click();
    await off.page.waitForFunction(() => !document.querySelector("#paper-chart-bar"));
    assert.equal(await background(), 0);
  } finally { await off.page.close(); }
});

test("Key levels 'All' with a level at the entry price: its short name stands in its own column, every line stays; the full name is back after 'Remove from chart'. The purple line goes and comes", async () => {
  const world = walkWorld();
  const day = Math.floor(NOW / 864e5) * 864e5;
  const entry = world.vt.coins[1].at_last_daily_close.entry_price;
  const level = (name, price) => ({ name, group: name.replace(/_(high|low|poc|vah|val)$/, ""), label: `SYNTHETIC ${name}`, calculation: "SYNTHETIC", period: { start: new Date(day - 864e5).toISOString(), end: new Date(day).toISOString() }, price, used_by: { trigger: [], second_level: [], target: [] }, inputs_sha256: "0".repeat(64) });
  const { page, errors } = await openPanel({ ...world, chartShow: "50", keyLevels: { notice: "SYNTHETIC", authority: AUTHORITY, label: "Key levels (signal engine)", note: "SYNTHETIC", rules_version: "practice-signals-v1", as_of: "2027-01-12T03:00:00Z",
    items: [{ coin: "ETHUSDT", status: "CURRENT", reason: null, levels: [level("prior_day_high", String(Number(entry) + 0.4)), level("prior_day_low", "2290"), level("prior_day_poc", "2291")], left_out: [], today_forming: null }] } });
  const purple = () => page.evaluate(() => document.querySelector("#chart-container").chartModel.overlays.filter((one) => one.key.includes("futures-mark")).length);
  const levels = () => page.evaluate(() => { const boxes = (what) => [...document.querySelectorAll(`#chart-container ${what}`)].map((node) => { const r = node.getBBox(); return { level: node.getAttribute("class").match(/key-level-(high|low|poc)/)?.[1], x: r.x, y: r.y, w: r.width, h: r.height }; }); return { names: boxes(".smc-overlay text.key-level"), lines: document.querySelectorAll("#chart-container .smc-overlay line.hint-line").length, own: boxes(".paper-plan-label, #chart-container .paper-badge") }; });
  try {
    await show(page, VT);
    await page.locator("#chart-container .smc-overlay line.hint-line").first().waitFor({ state: "attached" });
    await page.waitForTimeout(350);
    const with_ = await levels();
    assert.equal(with_.lines, 3, "every line stays");
    // Whether both close names fit depends on the machine's font; the rule does not.
    const written = (one) => one.names.map((name) => name.level);
    assert.equal(written(with_).includes("high"), true, "the entry's own name is not in its way");
    assert.ok(written(with_).some((name) => ["low", "poc"].includes(name)), "at least one of the two close names is written");
    for (const [at, a] of with_.names.entries()) for (const b of [...with_.own, ...with_.names.slice(at + 1)]) assert.equal(hit(a, b), false, "no name touches another name or the signal's own");
    assert.equal(await purple(), 0);
    const removed = async () => { await bar(page).locator("button").click(); await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan")); await page.waitForTimeout(350); };
    await removed();
    assert.deepEqual([written(await levels()).includes("high"), await purple()], [true, 1], "the name at the entry stays");
    await show(page, VT);
    assert.equal(await purple(), 0);
    // Another coin: everything of the signal is gone, the purple line is there.
    await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${P(2)}"]`).click();
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.overlays.some((one) => one.key.includes("futures-mark")) && !document.querySelector("#paper-chart-bar, .paper-plan"));
    await page.reload();
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.overlays.some((one) => one.key.includes("futures-mark")));
    assert.equal(await bar(page).count(), 0);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the price scale: DOGE with 5 decimals, then BTC with 1, without a reload; no name is cut off", async () => {
  const marked = (b) => { b.open_trades.find((row) => row.coin === "BTCUSDT").mark = note(true, true, "2027-01-11T11:20:00Z"); };
  const { page, errors } = await openPanel({ ...walkWorld({ change: marked }), chartShow: "50" });
  const format = (value) => page.evaluate((price) => { const c = document.querySelector("#chart-container"); return c.priceText(price); }, value);
  try {
    for (const [key, value, expected] of [[K.doge, 0.3119, "0.31190"], ["vt:BTCUSDT", 45600.123, "45600.1"], [K.eth, 2300.5, "2300.50"]]) {
      await show(page, key);
      assert.equal(await format(value), expected);
      const one = await drawn(page, true);
      for (const label of one.labels) assert.ok(label.x >= 0 && label.x + label.w <= one.width - 60 && label.y >= 0 && label.y + label.h <= one.pane, `${key} ${JSON.stringify(label)}`);
    }
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});
