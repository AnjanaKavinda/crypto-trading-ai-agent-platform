// #516 an order-flow signal drawn on both charts, measured in a real browser. Every candle, price and answer is SYNTHETIC; no network.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import test from "node:test";
import { K, NOW } from "./signal-lists-fixture.mjs";
import { walkBody, walkWorld } from "./signal-pages-fixture.mjs";
import { ended, flowBody, flowSignal, keyOf, notTaken, open as stillOpen, refused, waiting } from "./order-flow-fixture.mjs";
import { openPanel, start, stop } from "./signal-pages-browser.mjs";

const SHOTS = process.env.ORDER_FLOW_SHOTS; // a folder: pictures are written there
const FONT = process.env.ORDER_FLOW_FONT; // another font for the names, to look at their width
test.before(async () => { if (SHOTS) await mkdir(SHOTS, { recursive: true }); await start(); });
test.after(stop);

const MINUTE = 60_000;
const at = (minutes) => NOW - minutes * MINUTE;
// Every trade starts at the walk's own price at its entry time.
function onTheWalk(signal, bodies) {
  const row = bodies[`${signal.coin} 15m`].perp_candles.findLast((one) => Date.parse(one.open_time) <= signal.trades.find((trade) => trade.delay_seconds === 120).planned_entry_at);
  const share = Number(row.open) / (signal.coin === "BTCUSDT" ? 45600 : 2300);
  return { ...signal, trades: signal.trades.map((trade) => ({ ...trade, ...Object.fromEntries(["entry", "stop", "target"].map((name) => [name, trade[name] === null ? null : (Number(trade[name]) * share).toFixed(2)])) })) };
}
const SIGNALS = [
  flowSignal("one-ended", { strategy: "OF2", side: "sell", minutes: 300, close: ended("6.27", "target", at(200)), wide: stillOpen("1.27", 0.6) }),
  flowSignal("both-open", { minutes: 241 }),
  flowSignal("ended", { coin: "ETHUSDT", minutes: 500, close: ended("-4.99", "stop", at(380)), wide: ended("-4.96", "stop", at(240)) }),
  flowSignal("same", { strategy: "OF2", coin: "ETHUSDT", minutes: 330, same: true, close: stillOpen("0.88"), in_his_hours: false }),
  flowSignal("wide-refused", { minutes: 180, close: stillOpen("0.06"), wide: refused }),
  flowSignal("none", { strategy: "OF2", minutes: 400, close: notTaken("stop too far"), wide: notTaken("stop too far") }),
  flowSignal("not-confirmed", { coin: "ETHUSDT", side: "sell", minutes: 700, confirmed: false, close: ended("6.66", "target", at(500), "6.66"), wide: ended("7.77", "time", at(420), "7.77") }),
  flowSignal("late", { coin: "ETHUSDT", minutes: 150, group: "COULD_NOT_HAVE_TAKEN", alert: "late", can_be_seen: false }),
  flowSignal("price-only", { minutes: 210, side: "sell", group: "PRICE_PATTERN_ONLY", can_be_seen: false }),
];
function world(signals = SIGNALS, more = {}) {
  const bodies = Object.fromEntries(["BTCUSDT", "ETHUSDT"].map((coin) => [`${coin} 15m`, { ...walkBody(coin, "15m", { size: 0.004 }), next_update_expected_at: new Date(NOW + MINUTE).toISOString() }]));
  return { ...walkWorld({ bodies, ...more }), flow: flowBody((b) => { b.signals = b.signals.map((one) => onTheWalk(one, bodies)); }, signals) };
}
const bar = (page) => page.locator("#paper-chart-bar");
async function show(page, name) {
  const key = keyOf(name);
  await page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${key}"]`).click();
  await page.locator(`#chart-container .paper-plan[data-paper-signal="${key}"] .paper-badge`).waitFor();
  await page.waitForTimeout(350); // the range asked for is applied a frame later
}
async function open(page, name) {
  await page.locator(`.ps-card[data-signal-id="${keyOf(name)}"]`).click();
  await page.locator(".ps-detail svg.ps-page-chart").waitFor();
}
const back = (page) => page.locator("[data-control=practice-back]").click();
async function panel(more = {}) {
  const opened = await openPanel({ ...world(), filter: { list: "flow" }, chartShow: "50", ...more });
  const { page } = opened;
  if (FONT) await page.addStyleTag({ content: `.paper-plan-label, .practice-badge-text, .paper-badge text, .key-level { font-family: "${FONT}" !important; }` });
  if (await page.locator('[data-focus="flow-hours|all"]').count()) await page.locator('[data-focus="flow-hours|all"]').click();
  if (await page.locator("[data-focus=flow-price-only]").count()) await page.locator("[data-focus=flow-price-only]").click();
  return opened;
}
const drawn = (page, big) => page.evaluate((single) => {
  const c = document.querySelector("#chart-container");
  const over = single ? c.querySelector(".paper-plan") : document.querySelector(".ps-detail svg.ps-page-chart");
  const under = single ? c.querySelector(".chart-under") : over;
  const origin = (single ? c.querySelector(".chart-overlay") : over).getBoundingClientRect();
  const box = (node) => { if (!node) return null; const r = node.getBBox(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  const all = (from, what) => [...from.querySelectorAll(what)];
  const pane = single ? Number(c.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("height")) : origin.height;
  const step = single ? c.indexToX(1) - c.indexToX(0) : 0;
  const candles = single ? c.chartModel.bars.map((one, index) => ({ x: c.indexToX(index) - step / 2, y: c.priceToY(one.high), w: step, h: c.priceToY(one.low) - c.priceToY(one.high) })).filter((one) => one.x + one.w > 0 && one.x < origin.width)
    : all(over, ".ps-mc-up, .ps-mc-down").map((one) => { const r = one.getBBox(); return { x: r.x - 3, y: r.y, w: 6, h: r.height }; });
  const badge = over.querySelector(".paper-badge");
  return { width: origin.width, pane, candles, badge: box(badge?.querySelector("rect")), text: badge?.querySelector("text").textContent ?? null, quiet: badge?.classList.contains("is-closed") ?? null, said: badge ? [badge.getAttribute("aria-label"), badge.dataset.tip ?? ""].join(" | ") : "",
    frame: box(over.querySelector(".paper-plan-own")), entry: box(over.querySelector(".paper-entry")), exits: all(over, ".paper-exit").length, areas: all(under, ".paper-box rect").map((node) => ({ name: node.getAttribute("class"), alpha: Number(getComputedStyle(node).fillOpacity) * Number(getComputedStyle(node).opacity), ...box(node) })), other: all(under, ".practice-box-stop-zone, .practice-box-target-zone, .paper-box-time-zone, .paper-free").length, faded: Boolean(under.querySelector(".paper-box.is-closed")), limit: Number(under.querySelector(".paper-limit")?.getAttribute("x1") ?? NaN), curves: all(over, ".ps-mc-curve").length,
    strip: single ? Number(c.querySelector(".volume-profile-overlay")?.dataset.stripLeft ?? NaN) : NaN,
    lines: all(under, ".paper-box line:not(.paper-limit)").map((one) => ({ name: one.getAttribute("class"), x1: Number(one.getAttribute("x1")), x2: Number(one.getAttribute("x2")), y: Number(one.getAttribute("y1")) })),
    labels: all(over, ".paper-plan-label").map((one) => ({ text: [...one.childNodes].filter((n) => n.nodeName !== "title").map((n) => n.textContent).join(""), ...box(one) })) };
}, big);
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const middle = (one) => one.x + one.w / 2;
// The badge touches no candle, line or name; the names touch no other name and are not cut off; nothing of a result is drawn.
function clean(one, said, edge = one.width) {
  const { badge } = one;
  assert.ok(badge.x >= 0 && badge.x + badge.w <= one.width && badge.y >= 0 && badge.y + badge.h <= one.pane, `${said}: the badge is inside ${JSON.stringify(badge)}`);
  assert.equal(one.candles.some((candle) => hit(badge, candle)), false, `${said}: the badge on a candle`);
  for (const line of one.lines) assert.equal(hit(badge, { x: line.x1, w: line.x2 - line.x1, y: line.y, h: 0.1 }), false, `${said}: the badge on ${line.name}`);
  for (const label of one.labels) assert.equal(hit(badge, label), false, `${said}: the badge on ${label.text}`);
  one.labels.forEach((a, index) => { assert.ok(a.x >= 0 && a.x + a.w <= edge && a.y >= 0 && a.y + a.h <= one.pane + 1, `${said}: ${a.text} is cut off ${JSON.stringify([a, edge])}`);
    one.labels.slice(index + 1).forEach((b) => assert.equal(hit({ ...a, h: a.h - 3 }, { ...b, h: b.h - 3 }), false, `${said}: ${a.text} on ${b.text}`)); });
  assert.deepEqual([one.areas.map((area) => area.name.split(" ")[0]).sort(), one.other, one.curves, one.exits], [["paper-gain", "paper-risk"], 0, 0, 0], `${said}: one red and one green part, no other, no curve, no point at an exit`);
  assert.match(one.said, /paper signal, not an order/);
  assert.doesNotMatch(`${one.text} ${one.said}`, /[■□?]|result|\d USDT/);
}
const names = (one) => one.labels.map((label) => label.text).sort();
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
const LINES = { "one-ended": 5, "both-open": 5, ended: 5, same: 3, "wide-refused": 3, "not-confirmed": 5, late: 5, "price-only": 5 };

for (const width of [1440, 390]) {
  test(`${width} px: every state on the big chart and on its page: the same names and prices, nothing on another, nothing sideways`, async () => {
    const { page, errors, posts } = await panel({ width });
    try {
      for (const [name, count] of Object.entries(LINES)) {
        await show(page, name);
        const big = await drawn(page, true);
        clean(big, `${name} big`, big.width - 50);
        assert.equal(big.lines.length, count, name);
        assert.equal(big.lines.filter((line) => line.name.endsWith("is-dotted")).length, count === 5 ? 2 : 0, name);
        const over = ["ended", "not-confirmed"].includes(name);
        assert.equal(big.quiet, over, name);
        assert.match(big.text, over ? /^OF\d (LONG|SHORT) · ended/ : /^OF\d (LONG|SHORT) · entered/);
        assert.ok(Math.abs(middle(big.entry) - big.lines[0].x1) < 0.6, "the light point stands at the entry's own time");
        assert.ok(big.lines.every((line) => line.y >= 0 && line.y <= big.pane), `${name}: every line is in the picture`);
        assert.ok(big.candles.at(-1).x + big.candles.at(-1).w - Math.max(0, big.candles[0].x) > (width === 390 ? 85 : 600), `${name}: the candles have room`);
        assert.ok(big.frame.x < middle(big.entry), "the frame is on the signal's own candle");
        assert.ok(await noSideways(page), name);
        const shown = await bar(page).textContent();
        assert.equal(/Dotted lines: the wide stop and its target\./.test(shown), count === 5, name);
        assert.doesNotMatch(shown, /result|USDT|last price/i);
        await open(page, name);
        const own = await drawn(page, false);
        clean(own, `${name} page`);
        assert.match(own.text, /^OF\d (LONG|SHORT)$/);
        assert.deepEqual(names(own), names(big), name);
        assert.ok(own.candles.length <= 90 && own.lines.length === count);
        assert.equal(await page.locator(".ps-detail .paper-badge[role=button]").count(), 0, "no click on the page");
        // Order flow is not scored: no square and no word about it.
        assert.equal(await page.locator("#practice-signals [data-part=strength], .ps-flow .ps-points, .ps-side-col .ps-points").count(), 0);
        assert.doesNotMatch(await page.locator(".ps-side-col").textContent(), /not scored|Signal strength/);
        assert.ok(await noSideways(page), `${name} page`);
        await back(page);
      }
      const cards = (await page.locator(".ps-flow").allTextContents()).join(" ");
      assert.doesNotMatch(cards, /not scored|not sent yet|\d of 3/);
      // No trade taken: no button on its card or page, and no line.
      const none = keyOf("none");
      assert.equal(await page.locator(`[data-show-chart="${none}"]`).count(), 0);
      await open(page, "none");
      assert.equal(await page.locator(`[data-show-chart="${none}"]`).count(), 0);
      const empty = await drawn(page, false);
      assert.deepEqual([empty.lines, empty.labels, empty.badge], [[], [], null]);
      assert.deepEqual([errors, posts], [[], []]);
    } finally { await page.close(); }
  });
}

test("the lines end at the 12 hours or at the names, or at the exit of the trade that ended last", async () => {
  const { page } = await panel({ chartShow: "100" });
  try {
    const x = (time) => page.evaluate((moment) => { const c = document.querySelector("#chart-container"); const opens = c.chartModel.bars.map((one) => one.time * 1000); const i = opens.findLastIndex((one) => one <= moment); return c.indexToX(i) + ((moment - opens[i]) / 900_000 - 0.5) * (c.indexToX(1) - c.indexToX(0)); }, time);
    await show(page, "ended");
    let one = await drawn(page, true);
    for (const line of one.lines) { assert.ok(Math.abs(line.x1 - await x(at(498))) < 1, "the entry: 120 seconds after the signal"); assert.ok(Math.abs(line.x2 - await x(at(240))) < 1, "the wide stop ended last"); }
    await show(page, "one-ended");
    one = await drawn(page, true);
    const names = Math.max(...one.labels.map((label) => label.x + label.w));
    for (const line of one.lines) assert.ok(Number.isFinite(one.limit) ? Math.abs(line.x2 - one.limit) < 1 && Math.abs(line.x2 - await x(at(298) + 12 * 60 * MINUTE)) < 1 : line.x2 > names, "one is open: to its 12 hours, or as far as the names");
  } finally { await page.close(); }
});

test("red to the close stop and green to the close target: waiting, both open, the close trade ended, both ended, one trade, the wide stop refused, no trade (SYNTHETIC)", async () => {
  const later = (one) => ({ ...one, trades: one.trades.map((trade) => ({ ...trade, planned_entry_at: NOW + MINUTE, limit_at: NOW + 721 * MINUTE })) });
  const { page, errors } = await panel({ ...world([...SIGNALS, later(flowSignal("waits", { minutes: 1, close: waiting, wide: waiting }))]), chartShow: "100" });
  const x = (time) => page.evaluate((moment) => { const c = document.querySelector("#chart-container"); const opens = c.chartModel.bars.map((one) => one.time * 1000); const i = opens.findLastIndex((one) => one <= moment); return c.indexToX(i) + ((moment - opens[i]) / 900_000 - 0.5) * (c.indexToX(1) - c.indexToX(0)); }, time);
  try {
    for (const [name, alpha, lines] of [["waits", [0.09, 0.07], 5], ["both-open", [0.2, 0.13], 5], ["one-ended", [0.08, 0.052], 5], ["ended", [0.2, 0.13], 5], ["same", [0.2, 0.13], 3], ["wide-refused", [0.2, 0.13], 3]]) {
      await show(page, name);
      const one = await drawn(page, true);
      const area = (what) => one.areas.find((part) => part.name.startsWith(what));
      const [red, green] = [area("paper-risk"), area("paper-gain")];
      assert.deepEqual([red.alpha, green.alpha].map((value) => Math.round(value * 1000) / 1000), alpha, name);
      assert.equal(one.faded, name === "ended", name);
      const y = (line) => one.lines.find((item) => item.name === line)?.y;
      const [entry, stop, target] = ["entry", "stop", "target"].map((line) => y("practice-box-" + line + (name === "waits" ? " is-dashed" : "")));
      for (const [part, line] of [[red, stop], [green, target]]) { assert.ok(Math.abs(part.y - Math.min(entry, line)) < 0.7 && Math.abs(part.h - Math.abs(entry - line)) < 0.7, name + ": from the entry to its line"); assert.ok(Math.abs(part.x - one.lines[0].x1) < 0.7); }
      assert.equal(red.w, green.w, name);
      if (["one-ended", "ended"].includes(name)) assert.ok(Math.abs(red.x + red.w - await x(at(name === "ended" ? 380 : 200))) < 1, name + ": the colours end with the close trade");
      if (name === "one-ended") assert.ok(one.lines.every((line) => line.x2 > red.x + red.w + 5), "the lines run on");
      if (name === "waits") { assert.ok(one.labels.every((label) => / ≈ /.test(label.text)), names(one).join()); assert.match(one.text, /waiting for entry/); assert.ok(Math.abs(red.x - await x(NOW + MINUTE)) < 1, "from the planned entry time"); }
      assert.deepEqual([one.lines.length, one.lines.filter((line) => line.name.endsWith("is-dotted")).length], [lines, lines === 5 ? 2 : 0], name);
    }
    assert.equal(await page.locator('[data-show-chart="' + keyOf("none") + '"]').count(), 0, "no trade: nothing to draw");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

for (const profile of [false, true]) for (const side of ["buy", "sell"]) {
  test(`a signal of the last three candles, ${side === "buy" ? "LONG" : "SHORT"}, volume profile ${profile ? "on" : "off"}: all in the picture at Show 50, 200 and All, after a new candle, and gone after 'Remove from chart'`, async () => {
    const signals = [3, 18, 33].map((minutes) => flowSignal(`new-${minutes}`, { side, minutes }));
    for (const chartShow of ["50", "200", "All"]) {
      const { page, api, errors } = await panel({ ...world(signals), chartShow, visible: profile ? ["volume-profile"] : [] });
      try {
        const height = () => page.evaluate(() => { const c = document.querySelector("#chart-container"); return Math.round((c.priceToY(45000) - c.priceToY(45100)) * 10) / 10; });
        const whole = (one, said) => {
          clean(one, said, profile ? one.strip : one.width - 50);
          assert.equal(one.lines.length, 5, said);
          assert.ok(one.frame.x >= 0 && one.frame.x + one.frame.w <= one.width, `${said}: its own candle`);
          assert.ok(one.lines.every((line) => line.y >= 0 && line.y <= one.pane && line.x1 >= 0), `${said}: the lines`);
          const last = one.candles.at(-1);
          assert.ok(last.x + last.w <= (profile ? one.strip : one.width - 50), `${said}: the newest candle is left of the strip`);
          const ys = [...one.lines.map((line) => line.y), ...one.candles.flatMap((candle) => [candle.y, candle.y + candle.h])];
          assert.ok((Math.max(...ys) - Math.min(...ys)) / one.pane > 0.6, `${said}: the height is used`);
          assert.ok(Math.max(...one.candles.map((candle) => candle.h)) > 4, `${said}: the candles are not flat`);
        };
        for (const minutes of [3, 18, 33]) {
          await show(page, `new-${minutes}`);
          if (profile) await page.locator("#chart-container .volume-profile-overlay").waitFor();
          whole(await drawn(page, true), `${minutes} min, Show ${chartShow}`);
        }
        // SYNTHETIC: the next candle comes with the next read of the data.
        const before = await page.evaluate(() => document.querySelector("#chart-container").chartModel.bars.length);
        api.change = (body) => (body.interval !== "15m" ? body : { ...body, ...Object.fromEntries(["perp_candles", "mark_candles"].map((list) => { const last = body[list].at(-1); return [list, [...body[list], { ...last, open_time: new Date(Date.parse(last.open_time) + 900_000).toISOString(), close_time: new Date(Date.parse(last.close_time) + 900_000).toISOString() }]]; })) });
        await page.clock.fastForward(16 * MINUTE);
        await page.waitForFunction((count) => document.querySelector("#chart-container").chartModel.bars.length > count, before);
        await page.waitForTimeout(350);
        whole(await drawn(page, true), `after a new candle, Show ${chartShow}`);
        const drawnHeight = await height();
        await bar(page).locator("button").click();
        await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, #chart-container .paper-plan, #chart-container .paper-box, #chart-container .paper-badge"));
        await page.waitForTimeout(350);
        if (chartShow === "50") assert.ok(await height() > drawnHeight, "without the lines the candles have the height again");
        assert.equal(await page.evaluate(() => document.querySelector("#chart-container").chartModel.overlays.filter((one) => one.key.includes("futures-mark")).length), 1, "the purple line is back");
        assert.deepEqual(errors, []);
      } finally { await page.close(); }
    }
  });
}

test("on another timeframe the badge and the lines stay; the frame and its sentence go; the purple line is away on both", async () => {
  const { page } = await panel({ chartShow: "50" });
  const purple = () => page.evaluate(() => document.querySelector("#chart-container").chartModel.overlays.filter((one) => one.key.includes("futures-mark")).length);
  try {
    await show(page, "one-ended");
    assert.equal(await purple(), 0);
    assert.equal(await bar(page).textContent(), "OF2: SHORT since 12 Jan, 08:39 (Colombo), open for 4 hoursYellow frame: the 15-minute candle in which the signal came, 12 Jan, 08:37 (Colombo). Dotted lines: the wide stop and its target.Remove from chart ×");
    await page.locator('#timeframe-pills [data-timeframe="1h"]').click();
    await page.waitForFunction(() => !/Yellow frame/.test(document.querySelector("#paper-chart-bar")?.textContent ?? "Yellow frame"));
    await page.waitForTimeout(350);
    const one = await drawn(page, true);
    clean(one, "1h");
    assert.deepEqual([one.lines.length, one.frame, await purple()], [5, null, 0]);
    assert.equal(await page.locator(".paper-chart-words").textContent(), "Dotted lines: the wide stop and its target.");
  } finally { await page.close(); }
});

test("the badge opens the right page by mouse and by keyboard, and its card is listed, from Active, Closed, 'Paper record' and one coin", async () => {
  const tries = [["both-open", { show: "ACTIVE" }, { show: "CLOSED" }, null], ["ended", { show: "CLOSED" }, { show: "ACTIVE" }, "Enter"], ["one-ended", {}, { list: "paper" }, " "], ["same", {}, { coin: "BTCUSDT", list: "" }, null], ["late", {}, { list: "" }, "Enter"], ["price-only", {}, { list: "VT", coin: "ETHUSDT" }, null]];
  for (const [name, , away, press] of tries) {
    const { page, errors, posts } = await panel();
    try {
      await show(page, name);
      // He looks at something else meanwhile.
      if (away.show) await page.locator(`#practice-signals [data-show="${away.show}"]`).click();
      for (const which of ["coin", "list"]) if (which in away) await page.locator(`#practice-signals select[data-filter="${which}"]`).selectOption(away[which]);
      const badge = page.locator("#chart-container .paper-badge");
      if (press) { await badge.focus(); await page.keyboard.press(press); } else await badge.click();
      await page.locator(".ps-detail h3").waitFor();
      assert.match(await page.locator(".ps-detail h3").textContent(), new RegExp(`^${["ended", "same", "late"].includes(name) ? "ETH" : "BTC"}USDT PERP · ${["one-ended", "same"].includes(name) ? "OF2" : "OF1"} `), name);
      assert.equal(await page.locator(`.ps-card.is-selected[data-signal-id="${keyOf(name)}"]`).count(), 1, `${name}: its card is listed`);
      assert.deepEqual([errors, posts], [[], []]);
    } finally { await page.close(); }
  }
});

test("a hidden trade of the Paper record in BTC, far up and far down: card, page and big chart of the order flow are the same, letter by letter", async () => {
  const seen = [];
  for (const [last, result] of [["48111.5", "4.31"], ["43222.5", "-3.89"]]) {
    const { page, errors } = await panel(world(SIGNALS, { change: (b) => { Object.assign(b.open_trades.find((one) => one.coin === "BTCUSDT"), { last_price: last, open_result_after_entry_cost_usdt: result }); } }));
    try {
      await show(page, "one-ended");
      const words = await bar(page).textContent();
      const big = await page.evaluate(() => [...document.querySelectorAll("#chart-container .paper-plan, #chart-container .paper-box")].map((node) => node.outerHTML));
      await open(page, "one-ended");
      assert.match(await page.locator("[data-control=page-amber]").textContent(), /^Your mark is needed for BTC in the Paper record\./);
      assert.equal(await page.evaluate(() => document.querySelector(".ps-detail [data-control=page-amber]").compareDocumentPosition(document.querySelector(".ps-detail h3")) & Node.DOCUMENT_POSITION_FOLLOWING), 4, "at the top");
      const own = await page.evaluate(() => [...document.querySelectorAll(".ps-flow, .ps-detail, .ps-side-col")].map((node) => node.outerHTML));
      const text = JSON.stringify([words, big, own]).replace(/(paper-curves|price-pane-clip)-\d+/g, "$1").replace(/data-tip-id=\\"[^"]*\\"/g, "");
      assert.doesNotMatch(text, /48,?111|43,?222|4\.31|3\.89/);
      seen.push(text);
      // And the other way round: the hidden trade's card says nothing of the order flow.
      await back(page);
      await page.locator('#practice-signals select[data-filter="list"]').selectOption("paper");
      assert.doesNotMatch(await page.locator(`.ps-card[data-signal-id="${K.btc}"]`).textContent(), /OF\d/);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
  assert.equal(seen[0], seen[1]);
});

if (SHOTS) test("pictures (made-up data)", async () => {
  for (const [width, chartShow] of [[1440, "50"], [1440, "200"], [390, "50"]]) {
    const { page } = await panel({ width, chartShow });
    try {
      for (const name of ["both-open", "one-ended"]) {
        await show(page, name);
        await page.mouse.move(2, 2);
        await page.locator("#chart-container").screenshot({ path: `${SHOTS}/${name}-big-${width}-${chartShow}.png`, style: "header,.desk-header{visibility:hidden}" });
        if (chartShow !== "50") continue;
        await open(page, name);
        await page.locator(".ps-detail svg.ps-page-chart").screenshot({ path: `${SHOTS}/${name}-page-${width}.png`, style: "header,.desk-header{visibility:hidden}" });
        await back(page);
      }
    } finally { await page.close(); }
  }
});
