// Paper record tab in the browser, on SYNTHETIC answers only (paper-record-fixture.mjs).
// No network: the desk answer and the save are routed. The clock is the page's own.
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { screenshotDir } from "./screenshots.mjs";
import { BTC, desk, LABEL, longDesk, note, NOW, signal, STATES, XRP } from "./paper-record-fixture.mjs";

const { chromium } = createRequire(new URL("../../apps/web/package.json", import.meta.url))("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const HEADERS = { "access-control-allow-origin": "*", "access-control-allow-headers": "content-type", "access-control-allow-methods": "GET, POST, OPTIONS" };
let server;
let origin;
let browser;
test.before(async () => {
  server = createServer(async (request, response) => {
    try {
      const pathname = new URL(request.url, "http://localhost").pathname;
      const path = resolve(root, "." + (pathname === "/" ? "/index.html" : pathname));
      if (relative(root, path).split(sep)[0] === "..") throw new Error("outside root");
      const body = await readFile(path);
      response.writeHead(200, { "Content-Type": { ".html": "text/html", ".mjs": "application/javascript", ".css": "text/css" }[extname(path)] ?? "application/octet-stream" });
      response.end(body);
    } catch { response.writeHead(404); response.end(); }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  origin = `http://127.0.0.1:${server.address().port}`;
  browser = quietAutoRefresh(await chromium.launch({ headless: true }));
});
test.after(async () => { await browser?.close(); server?.close(); });

const json = (status, body) => ({ status, contentType: "application/json", headers: HEADERS, body: JSON.stringify(body) });
const GATEWAY = { status: 504, contentType: "text/html", headers: HEADERS, body: "<html>504 Gateway Time-out</html>" };

// `api.desk` is the answer of the next read, `api.save` answers a POST.
// `stored`: the browser's stored choices before the first load; here every section open, null is a first visit.
const KEY = "spot-research.paper-record-sections.v1";
const ALL = ["need", "group", "rules", "open", "finished", "marks", "left", "extra", "judged"];
const ALL_OPEN = JSON.stringify(Object.fromEntries(ALL.map((key) => [key, true])));
async function openTab({ body = desk(), now = NOW, width = 1440, save = () => json(500, {}), stored = ALL_OPEN, hold = null } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.setDefaultTimeout(15_000);
  const api = { desk: body, save, reads: 0, posts: [], hold, errors: [] };
  page.on("pageerror", (error) => api.errors.push(String(error)));
  await page.clock.install({ time: now });
  if (stored !== null) await page.addInitScript(([key, text]) => { if (localStorage.getItem(key) === null) localStorage.setItem(key, text); }, [KEY, stored]);
  await page.route(`${API}/**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: HEADERS });
    if (path === "/api/research/hand-paper-record/desk") {
      api.reads += 1;
      if (api.hold) await api.hold;
      return route.fulfill(typeof api.desk === "number" ? json(api.desk, { code: "SYNTHETIC" }) : api.desk === null ? GATEWAY : json(200, api.desk));
    }
    if (path === "/api/research/hand-paper-record/marks") {
      api.posts.push(request.postDataJSON());
      return route.fulfill(await api.save(api.posts.at(-1)));
    }
    return route.fulfill(json(503, {}));
  });
  await page.goto(`${origin}/#paper-record`);
  return { page, api };
}
const part = (page, name) => page.locator(`#paper-record [data-part="${name}"]`);
const cardOf = (page, id) => page.locator(`#paper-record .pr-card[data-signal="${id}"]`);
const ready = (page, kind) => page.waitForFunction((want) => document.querySelector("#paper-record")?.dataset.state === want, kind);
const answer = async (page, id) => {
  await cardOf(page, id).getByRole("button", { name: "Yes, I saw it" }).click();
  await cardOf(page, id).getByRole("button", { name: "No", exact: true }).click();
};
const press = (page, id) => cardOf(page, id).locator('[data-action="save-note"]').click();
const marked = (mark) => desk((b) => { Object.assign(b.open_trades[2], { mark, can_mark: false }); });
const shot = async (page, name, fullPage = true) => {
  if (!screenshotDir()) return;
  await mkdir(screenshotDir(), { recursive: true });
  if (fullPage) await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: join(screenshotDir(), `paper-record-${name}.png`), fullPage });
};

test("every state of the board: its words at the top, the label always there, no figures when there are none", async () => {
  for (const [kind, state] of Object.entries(STATES)) {
    const { page, api } = await openTab({ body: desk(state.change), now: state.now ? Date.parse(state.now) : NOW });
    try {
      await ready(page, kind);
      const top = await part(page, "top").innerText();
      assert.ok(top.includes(state.title), `${kind}: ${top}`);
      for (const says of state.says) assert.match(top, says, kind);
      assert.equal(await page.locator("#paper-record .pr-label").innerText(), LABEL, kind);
      const all = await page.locator("#paper-record").innerText();
      if (["first-day", "first-missing"].includes(kind)) {
        assert.match(await part(page, "group").innerText(), /No result yet/);
        assert.doesNotMatch(all, /0\.00/, `${kind}: no zeros`);
      }
      if (["not-started", "faulty"].includes(kind)) for (const name of ["group", "rules", "open", "finished", "extra"]) assert.equal(await part(page, name).isHidden(), true, `${kind}: ${name}`);
      if (kind === "no-trade") {
        assert.match(await part(page, "group").innerText(), /1,000\.00 of 1,000 USDT/);
        assert.match(await part(page, "rules").innerText(), /No trade yet/);
      }
      if (kind.startsWith("ended")) assert.equal(await page.locator('[data-action="save-note"]').count(), 0, kind);
      assert.deepEqual(api.errors, [], kind);
      await shot(page, `state-${kind}`, false);
    } finally { await page.close(); }
  }
});

test("API away: no figures, one button, and it works again after “Try again”", async () => {
  for (const down of [403, null]) {
    const { page, api } = await openTab({ body: down });
    try {
      await ready(page, "unreachable");
      assert.match(await page.locator("#paper-record").innerText(), new RegExp(`${LABEL}[\\s\\S]*The paper record cannot be reached\\.[\\s\\S]*Your marks are safe`));
      assert.equal(await page.locator("#paper-record button").count(), 1);
      if (down) await shot(page, "state-unreachable", false);
      api.desk = desk();
      await page.getByRole("button", { name: "Try again" }).click();
      await ready(page, "recording");
    } finally { await page.close(); }
  }
});

test("the last price and result of an open trade are nowhere in the page until its note is saved", async () => {
  const { page, api } = await openTab({ save: () => { api.desk = marked(note(true, false, "2027-01-12T08:07:30Z")); return json(201, { label: LABEL, signal_id: BTC, mark: note(true, false, "2027-01-12T08:07:30Z") }); } });
  try {
    await ready(page, "recording");
    const html = () => page.locator("#paper-record").evaluate((node) => node.outerHTML);
    assert.doesNotMatch(await html(), /45,?390|0\.87/);
    assert.equal(await part(page, "open").getByText("Hidden until you mark it").count(), 2);
    assert.match(await part(page, "marks").innerText(), /Your mark is needed: 2/);
    const save = cardOf(page, BTC).locator('[data-action="save-note"]');
    assert.equal(await save.isDisabled(), true, "both answers first");
    await cardOf(page, BTC).getByRole("button", { name: "Yes, I saw it" }).click();
    assert.equal(await save.isDisabled(), true);
    assert.equal(await cardOf(page, BTC).getByRole("button", { name: "Yes, I saw it" }).evaluate((node) => node === document.activeElement), true, "the focus stays");
    await shot(page, "main");
    await cardOf(page, BTC).getByRole("button", { name: "No", exact: true }).click();
    await press(page, BTC);
    await cardOf(page, BTC).getByText("Note saved 12 Jan, 13:37,").waitFor();
    assert.deepEqual(api.posts, [{ signal_id: BTC, seen_in_time: true, would_take: false }]);
    await page.waitForFunction(() => /45,390\.5/.test(document.querySelector('[data-part="open"]').textContent));
    assert.match(await cardOf(page, BTC).innerText(), /before the result was known\. Result so far, up to 05:30: −0\.87 USDT/);
    assert.match(await part(page, "marks").innerText(), /Your mark is needed: 1/);
    assert.equal(await cardOf(page, BTC).getByRole("button", { name: "Yes, I saw it" }).isDisabled(), true);
    await shot(page, "note-saved");
  } finally { await page.close(); }
});

test("a second press while saving sends nothing, and “saved” appears only after the server said so", async () => {
  let release;
  const held = new Promise((resolve_) => { release = resolve_; });
  const { page, api } = await openTab({ save: async () => { await held; api.desk = marked(note(true, false, "2027-01-12T08:07:30Z")); return json(201, { signal_id: BTC, mark: note(true, false, "2027-01-12T08:07:30Z") }); } });
  try {
    await ready(page, "recording");
    await answer(page, BTC);
    const save = cardOf(page, BTC).locator('[data-action="save-note"]');
    await save.evaluate((node) => { node.click(); node.click(); });
    await cardOf(page, BTC).getByRole("button", { name: "Saving…" }).waitFor();
    assert.equal(await save.isDisabled(), true);
    await save.evaluate((node) => node.click());
    assert.doesNotMatch(await cardOf(page, BTC).innerText(), /Note saved/);
    release();
    await cardOf(page, BTC).getByText("Note saved 12 Jan, 13:37,").waitFor();
    assert.equal(api.posts.length, 1);
  } finally { release(); await page.close(); }
});

test("each refusal has its own words; after NOT_CHECKED both answers stay and pressing again works", async () => {
  const detail = { NOTES_OFF: "Not saved. Saving notes is not set up here.", NOTES_UNREADABLE: "Not saved. The file with the notes is damaged.", NOT_SAVED: "Not saved. The note could not be written.",
    UNKNOWN_SIGNAL: "Not saved. The record has no such signal.", SIGNAL_NOT_TAKEN: "Not saved. The record did not take this signal.", RECORD_ENDED: "The paper record has ended. No new notes.",
    NOTE_INVALID: "Both questions need a yes or a no.", JSON_REQUIRED: "A note is sent as JSON.", NOTE_TOO_LARGE: "The request is too large.", ORIGIN_REQUIRED: "Notes are saved from the app only." };
  const status = { NOTES_OFF: 503, NOTES_UNREADABLE: 503, NOT_SAVED: 503, UNKNOWN_SIGNAL: 404, SIGNAL_NOT_TAKEN: 409, RECORD_ENDED: 409, NOTE_INVALID: 422, JSON_REQUIRED: 415, NOTE_TOO_LARGE: 413, ORIGIN_REQUIRED: 403 };
  const { page, api } = await openTab();
  try {
    await ready(page, "recording");
    await answer(page, BTC);
    for (const [code, text] of Object.entries(detail)) {
      api.save = () => json(status[code], { label: LABEL, code, detail: text });
      await press(page, BTC);
      const wanted = code === "NOT_SAVED" ? "Not saved. Please try again." : text.startsWith("Not saved") ? text : `Not saved. ${text}`;
      await cardOf(page, BTC).getByText(wanted).first().waitFor();
      assert.equal(await cardOf(page, BTC).locator('[data-action="save-note"]').isEnabled(), true, `${code}: the answers stay`);
    }
    api.save = () => json(503, { code: "NOT_CHECKED", detail: "Not saved.", reason: "BTCUSDT: the newest 15m candle is not in yet." });
    await press(page, BTC);
    await cardOf(page, BTC).getByText("Press “Save my note” again in about a minute.").waitFor();
    assert.match(await cardOf(page, BTC).innerText(), /Nothing was stored\.[\s\S]*the newest 15m candle is not in yet/);
    await shot(page, "note-not-checked");
    // Already marked elsewhere: the saved answers are shown, not these.
    api.save = () => { api.desk = marked(note(false, true, "2027-01-12T08:01:00Z")); return json(409, { code: "ALREADY_MARKED", detail: "This signal has a note. It cannot be changed.", mark: note(false, true, "2027-01-12T08:01:00Z") }); };
    await press(page, BTC);
    await cardOf(page, BTC).getByText("Note saved 12 Jan, 13:31,").waitFor();
    assert.equal(await cardOf(page, BTC).getByRole("button", { name: "No, I missed it" }).getAttribute("aria-pressed"), "true");
  } finally { await page.close(); }
});

test("the trade finished while answering: not saved, and the trade stands as ended", async () => {
  const { page, api } = await openTab({ save: () => {
    api.desk = desk((b) => { b.today.exits = [{ signal_id: BTC, exit_at: "2027-01-12T08:00:00Z", exit_price: "44069", exit_reason: "stop" }]; b.open_trades[2].can_mark = false; });
    return json(409, { code: "TRADE_ENDED", detail: "Not saved. This trade has already finished." });
  } });
  try {
    await ready(page, "recording");
    await answer(page, BTC);
    await press(page, BTC);
    await cardOf(page, BTC).getByText("No mark. The result is already known.").waitFor();
    const text = await cardOf(page, BTC).innerText();
    assert.match(text, /Not saved\. This trade has just finished\.[\s\S]*Stop was hit, 12 Jan, between 13:30 and 13:45\. Exit price 44,069\.0\. The result in USDT comes with the next update at 07:40\./);
    assert.equal(await cardOf(page, BTC).getByRole("button").count(), 0);
    assert.match(await part(page, "open").innerText(), /Stop was hit[\s\S]*between 13:30 and 13:45/);
    assert.doesNotMatch(await page.locator("#paper-record").innerHTML(), /45,390|0\.87/, "the old figures are not shown as its result");
    await shot(page, "trade-ended");
  } finally { await page.close(); }
});

test("a 504 that is not JSON: looks first; saved already, saved a little later, or not saved", async () => {
  const mark = note(true, false, "2027-01-12T08:07:30Z");
  for (const when of ["already", "later", "never"]) {
    const { page, api } = await openTab({ save: () => { if (when === "already") api.desk = marked(mark); return GATEWAY; } });
    try {
      await ready(page, "recording");
      await answer(page, BTC);
      await press(page, BTC);
      if (when !== "already") {
        await cardOf(page, BTC).getByText("No clear answer yet.").waitFor();
        await page.waitForTimeout(300);
        assert.doesNotMatch(await cardOf(page, BTC).innerText(), /not saved/i, "never “not saved” at once");
        assert.equal(await cardOf(page, BTC).locator('[data-action="save-note"]').isDisabled(), true);
        if (when === "later") api.desk = marked(mark);
        // The page looks again after 20 s, 80 s and 190 s.
        for (let k = 0; k < 24 && await cardOf(page, BTC).getByText("No clear answer yet.").count(); k += 1) { await page.clock.runFor(10_000); await page.waitForTimeout(30); }
      }
      if (when === "never") {
        await cardOf(page, BTC).getByText("Not saved. Please try again.").waitFor();
        assert.equal(await cardOf(page, BTC).locator('[data-action="save-note"]').isEnabled(), true, "both answers are still there");
      } else await cardOf(page, BTC).getByText("Note saved 12 Jan, 13:37,").waitFor();
      assert.equal(api.posts.length, 1, "the note is sent once");
    } finally { await page.close(); }
  }
});

test("reads once a minute, only while the tab is open, never two at once; unsaved answers stay", async () => {
  const { page, api } = await openTab();
  try {
    await ready(page, "recording");
    assert.equal(api.reads, 1);
    await answer(page, BTC);
    await page.clock.runFor(50_000);
    assert.equal(api.reads, 1);
    let release;
    api.hold = new Promise((resolve_) => { release = resolve_; });
    await page.clock.runFor(15_000);
    await page.waitForTimeout(100);
    assert.equal(api.reads, 2);
    await page.clock.runFor(40_000);
    await page.waitForTimeout(100);
    assert.equal(api.reads, 2, "no new read while the last one runs");
    api.hold = null;
    release();
    await page.waitForTimeout(200);
    assert.equal(await cardOf(page, BTC).locator('[data-action="save-note"]').isEnabled(), true);
    await page.getByRole("tab", { name: "Research results" }).click();
    await page.clock.runFor(180_000);
    assert.equal(api.reads, 2, "nothing is read while another tab is open");
    await page.getByRole("tab", { name: "Paper record" }).click();
    await page.waitForTimeout(200);
    assert.equal(api.reads, 3);
    assert.equal(api.posts.length, 0, "nothing is saved without the button");
  } finally { await page.close(); }
});

test("signals and notes on the page: not checked, probably left out, left out, a difference, damaged notes", async () => {
  const { page, api } = await openTab({ body: desk((b) => { Object.assign(b.today, { status: "NOT_CHECKED", reason: "SOLUSDT: the newest 15m candle is not in yet.", checked_at: "2027-01-12T06:01:00Z" }); b.today.signals = []; b.open_trades[2].can_mark = false; }) });
  const again = async (body) => { api.desk = body; const reads = api.reads; await page.clock.runFor(65_000); await page.waitForTimeout(200); assert.ok(api.reads > reads); };
  try {
    await ready(page, "recording");
    const text = await part(page, "marks").innerText();
    assert.match(text, /New signals: not checked\.[\s\S]*Last checked today at 11:31\. Reason: SOLUSDT: the newest 15m candle is not in yet\./);
    assert.doesNotMatch(text, /Nothing to mark/);
    assert.equal(await cardOf(page, BTC).getByRole("button").count(), 0);
    assert.equal(await part(page, "open").getByText("Hidden until you mark it").count(), 2);
    await shot(page, "not-checked");
    await again(desk((b) => {
      b.today.signals = [signal("WAITING_FOR_ENTRY", { likely_reason: "a trade was open", can_mark: true }), { ...signal("NOT_TAKEN", { reason: "over 2% at risk on this side" }), signal_id: "t3-4h:ADAUSDT:short:2027-01-12T04:00:00Z", member_key: "t3-4h", coin: "ADAUSDT", side: "short", signal_at: "2027-01-12T04:00:00Z" }];
      b.differences = [{ signal_id: "t1-4h:DOGEUSDT:long:2027-01-11T08:00:00Z", check: { entry_price: "0.3155" }, record: null }];
    }));
    assert.match(await cardOf(page, XRP).innerText(), /The record will probably leave this signal out\. Reason: this rule already had a trade in this coin/);
    assert.match(await part(page, "notes").innerText(), /ADA[\s\S]*The record did not take this signal\.[\s\S]*over 2% at risk on one side/);
    assert.match(await part(page, "marks").innerText(), /The record differs from what you saw\.[\s\S]*Shown on 11 Jan: DOGE buy, entry 0\.31550\. In the record: no trade/);
    await shot(page, "signals");
    await again(desk((b) => { b.marks = { status: "UNREADABLE", saved: null, summary: null, without_trade: null }; for (const row of [...b.open_trades, ...b.finished_trades.trades, ...b.today.signals]) Object.assign(row, { mark: null, can_mark: false }); }));
    assert.match(await part(page, "notes").innerText(), /Your notes cannot be read now\.[\s\S]*does not mean that you have no notes/);
    assert.doesNotMatch(await part(page, "finished").innerText(), /No mark/);
  } finally { await page.close(); }
});

test("shown in Futures mode too, never wider than the page, and other tabs are as before", async () => {
  for (const width of [1440, 800, 390]) {
    const { page, api } = await openTab({ width });
    try {
      await ready(page, "recording");
      const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
      assert.ok(fits, `${width}: no sideways scroll`);
      if (width === 390) await shot(page, "narrow");
      await page.evaluate(() => document.dispatchEvent(new CustomEvent("desk:set-market", { detail: { market: "futures" } })));
      assert.equal(await page.locator("#paper-record").isVisible(), true, "Futures mode");
      await page.evaluate(() => document.dispatchEvent(new CustomEvent("desk:set-market", { detail: { market: "spot" } })));
      await part(page, "group").locator(".pr-point").nth(7).hover();
      assert.equal(await part(page, "group").locator(".pr-point").nth(7).locator(".pr-tip").evaluate((node) => getComputedStyle(node).opacity), "1");
      await page.getByRole("tab", { name: "Today" }).click();
      assert.equal(await page.locator("#panel-paper-record").isHidden(), true);
      assert.deepEqual(api.errors, []);
    } finally { await page.close(); }
  }
});

// ---------- hide and show ----------
const section = (page, key) => page.locator(`#paper-record [data-section="${key}"]`);
const toggle = (page, key) => section(page, key).locator(".pr-toggle");
const lineOf = (page, key) => section(page, key).locator(".pr-section-top .pr-note");
const openOnes = (page) => page.locator("#paper-record [data-section]").evaluateAll((nodes) => nodes.filter((node) => node.querySelector(".pr-section-body").childElementCount).map((node) => node.dataset.section));
const storedNow = (page) => page.evaluate((key) => localStorage.getItem(key), KEY);
const quiet = (change = () => {}) => desk((b) => { Object.assign(b.open_trades[2], { mark: note(true, true, "2027-01-11T11:20:00Z"), can_mark: false }); b.today.signals = []; change(b); });
const readAgain = async (page, api, body) => { api.desk = body; const { reads } = api; await page.clock.runFor(65_000); await page.waitForTimeout(200); assert.ok(api.reads > reads); };

test("hide and show: the first visit, and a press is remembered after loading the page again", async () => {
  const { page, api } = await openTab({ stored: null });
  try {
    await ready(page, "recording");
    assert.deepEqual(await openOnes(page), ["need", "group", "open"]);
    assert.equal(await storedNow(page), null, "nothing is stored without a press");
    assert.equal(await lineOf(page, "marks").innerText(), "5 of 6 finished trades have your mark");
    assert.equal(await lineOf(page, "extra").innerText(), "8 extra lines");
    assert.equal(await lineOf(page, "group").count(), 0, "no line while it is open");
    await shot(page, "first-visit");
    await toggle(page, "rules").click();
    assert.match(await lineOf(page, "rules").innerText(), /^Each rule’s part of the group result/, "the grey text is back");
    await toggle(page, "group").click();
    assert.equal(await lineOf(page, "group").innerText(), "Result, largest fall, safety stop and the account chart");
    assert.deepEqual(JSON.parse(await storedNow(page)), { rules: true, group: false });
    await page.reload();
    await ready(page, "recording");
    assert.deepEqual(await openOnes(page), ["need", "rules", "open"]);
    for (const key of ALL.slice(1)) if (!(await openOnes(page)).includes(key)) await toggle(page, key).click();
    assert.deepEqual(await openOnes(page), ALL);
    await shot(page, "all-open");
    assert.equal(api.posts.length, 0);
    assert.deepEqual(api.errors, []);
  } finally { await page.close(); }
});

test("hide and show: a stored choice that cannot be read, and a browser that stores nothing", async () => {
  for (const stored of ["{broken", '{"group":"no","rules":1}']) {
    const { page, api } = await openTab({ stored });
    try {
      await ready(page, "recording");
      assert.deepEqual(await openOnes(page), ["need", "group", "open"], stored);
      assert.equal(await storedNow(page), stored, "only a press changes it");
      await toggle(page, "judged").click();
      assert.deepEqual(JSON.parse(await storedNow(page)), { judged: true });
      assert.deepEqual(api.errors, []);
    } finally { await page.close(); }
  }
  const { page, api } = await openTab({ stored: null });
  try {
    await page.addInitScript((key) => { for (const name of ["getItem", "setItem"]) { const real = Storage.prototype[name]; Storage.prototype[name] = function blocked(one, ...rest) { if (one === key) throw new Error("synthetic: storage blocked"); return real.call(this, one, ...rest); }; } }, KEY);
    await page.reload();
    await ready(page, "recording");
    await toggle(page, "rules").click();
    assert.deepEqual(await openOnes(page), ["need", "group", "rules", "open"]);
    assert.deepEqual(api.errors, []);
  } finally { await page.close(); }
});

test("“Your mark is needed” cannot be hidden while the owner must see it, and opens by itself for a new note", async () => {
  const need = JSON.stringify({ need: false });
  const must = { "a note is missing": desk(), "not checked": quiet((b) => { b.today.status = "NOT_CHECKED"; b.today.reason = "SYNTHETIC."; }),
    "a difference": quiet((b) => { b.differences = [{ signal_id: "t1-4h:DOGEUSDT:long:2027-01-11T08:00:00Z", check: { entry_price: "0.3155" }, record: null }]; }) };
  for (const [why, body] of Object.entries(must)) {
    const { page } = await openTab({ body, stored: need });
    try {
      await ready(page, "recording");
      assert.equal(await toggle(page, "need").count(), 0, why);
      assert.ok((await openOnes(page)).includes("need"), why);
      assert.equal(await storedNow(page), need, why);
    } finally { await page.close(); }
  }
  const mark = note(true, false, "2027-01-12T08:07:30Z");
  const { page, api } = await openTab({ body: quiet(), stored: null, save: () => { api.desk = marked(mark); api.desk.today.signals = []; return json(201, { signal_id: BTC, mark }); } });
  try {
    await ready(page, "recording");
    assert.equal(await lineOf(page, "need").innerText(), "Your own note about each signal. It is not an order and it never changes the record.", "it starts open");
    await toggle(page, "need").click();
    assert.equal(await lineOf(page, "need").innerText(), "No note is missing");
    await shot(page, "need-hidden", false);
    await readAgain(page, api, quiet((b) => { b.today.status = "CHECKING"; }));
    assert.equal(await lineOf(page, "need").count(), 0, "no line while a check is running");
    assert.equal(await toggle(page, "need").getAttribute("aria-expanded"), "false");
    await readAgain(page, api, quiet((b) => { b.open_trades[2].mark = null; b.today.exits = [{ signal_id: BTC, exit_at: "2027-01-12T08:00:00Z", exit_price: "44069", exit_reason: "stop" }]; }));
    assert.equal(await lineOf(page, "need").count(), 0, "no line when a trade ended without a note");
    assert.equal(await toggle(page, "need").getAttribute("aria-expanded"), "false", "it may stay hidden");
    await readAgain(page, api, desk((b) => { b.today.signals = []; }));
    assert.equal(await toggle(page, "need").count(), 0);
    assert.equal(await cardOf(page, BTC).isVisible(), true);
    assert.equal(await page.evaluate(() => document.activeElement.textContent), "Your mark is needed: 1", "the focus stays in the section");
    assert.deepEqual(JSON.parse(await storedNow(page)), { need: false }, "only a press changes the stored choice");
    await answer(page, BTC);
    await press(page, BTC);
    await cardOf(page, BTC).getByText("Note saved 12 Jan, 13:37,").waitFor();
    await toggle(page, "need").waitFor();
    assert.equal(await toggle(page, "need").getAttribute("aria-expanded"), "true", "saving the last note does not hide it");
    assert.equal(await cardOf(page, BTC).isVisible(), true);
  } finally { await page.close(); }
});

test("the reading once a minute changes no section and does not move the focus; without figures the choice stays", async () => {
  const { page, api } = await openTab({ stored: null });
  try {
    await ready(page, "recording");
    await toggle(page, "finished").click();
    await toggle(page, "open").click();
    const before = await openOnes(page);
    await toggle(page, "extra").focus();
    const scroll = await page.evaluate(() => window.scrollY);
    await readAgain(page, api, desk((b) => { b.record.main_result.group.skipped["a trade was open"] = 5; b.finished_trades.count = 7; b.record.review.judgement = "2028-12-30"; b.record.main_result.lines.pop(); }));
    assert.equal(await lineOf(page, "left").innerText(), "40 signals so far");
    assert.equal(await lineOf(page, "extra").innerText(), "7 extra lines");
    assert.deepEqual(await openOnes(page), before);
    assert.equal(await toggle(page, "extra").evaluate((node) => node === document.activeElement), true);
    assert.equal(await page.evaluate(() => window.scrollY), scroll);
    const said = await storedNow(page);
    await readAgain(page, api, desk(STATES.faulty.change));
    assert.equal(await toggle(page, "finished").count(), 0);
    await readAgain(page, api, desk());
    assert.deepEqual(await openOnes(page), before);
    assert.equal(await storedNow(page), said);
  } finally { await page.close(); }
});

test("hide and show with the keyboard and for a screen reader; beside the title on a narrow screen", async () => {
  const { page, api } = await openTab({ stored: null, width: 390 });
  try {
    await ready(page, "recording");
    const names = await page.locator("#paper-record .pr-toggle").evaluateAll((nodes) => nodes.map((node) => node.getAttribute("aria-label")));
    assert.deepEqual(names, ["Hide: The group’s result so far", "Show: The three rules", "Hide: Open trades (3)", "Show: Finished trades (6)", "Show: What your marks show", "Show: Signals the record did not take",
      "Show: Extra lines, for information only (never judged)", "Show: How it will be judged"]);
    assert.equal(await page.locator("#paper-record .pr-toggle").evaluateAll((nodes) => nodes.every((node) => node.tagName === "BUTTON" && document.getElementById(node.getAttribute("aria-controls")) && node.firstElementChild.getAttribute("aria-hidden") === "true")), true);
    // Tab goes from one hidden section's button straight to the next one's.
    await toggle(page, "finished").focus();
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.dataset.focus), "toggle|marks");
    for (const [key, open] of [["Enter", "true"], ["Space", "false"], ["Space", "true"]]) {
      await page.keyboard.press(key);
      assert.equal(await toggle(page, "marks").getAttribute("aria-expanded"), open, key);
      assert.equal(await toggle(page, "marks").evaluate((node) => node === document.activeElement), true, "the focus stays on the button");
    }
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.className), "pr-scroll", "the open section's table is reached");
    assert.match(await toggle(page, "marks").innerText(), /▾\s*Hide/);
    await section(page, "judged").locator("h3").click();
    assert.equal(await toggle(page, "judged").getAttribute("aria-expanded"), "false", "only the button reacts");
    for (const key of ["rules", "extra", "judged"]) {
      const [title, button, line] = await Promise.all([section(page, key).locator("h3").boundingBox(), toggle(page, key).boundingBox(), lineOf(page, key).boundingBox()]);
      assert.ok(button.x >= title.x + title.width && button.y < title.y + title.height, `${key}: beside the title`);
      assert.ok(line.y >= title.y + title.height - 1, `${key}: the line under the title`);
    }
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await shot(page, "narrow-first-visit");
    assert.deepEqual(api.errors, []);
  } finally { await page.close(); }
});

// ---------- the chart and the day table ----------
const summary = (page) => part(page, "group").locator("summary");
const daysBox = (page) => part(page, "group").locator(".pr-days");
const daysLine = (page) => part(page, "group").locator(".pr-days + .pr-note");
const chartNow = (page) => part(page, "group").locator(".pr-chart").evaluate((box) => {
  const svg = box.querySelector("svg");
  if (!svg) return null;
  const labels = [...svg.querySelectorAll(":scope > text")];
  const rect = svg.getBoundingClientRect();
  return { view: svg.getAttribute("viewBox"), wide: Math.floor(box.clientWidth), scale: svg.getScreenCTM().a, high: rect.height, sizes: [...new Set(labels.map((one) => one.getAttribute("font-size")))],
    dates: labels.filter((one) => one.getAttribute("y") === "222").map((one) => ({ text: one.textContent, left: one.getBoundingClientRect().left - rect.left, right: one.getBoundingClientRect().right - rect.left })).sort((a, b) => a.left - b.left) };
});

test("14 and 395 days, wide and narrow: the page is just as long, letters keep their size, dates do not touch", async () => {
  for (const width of [1440, 390]) {
    const heights = [];
    for (const count of [14, 395]) {
      const { now, body } = longDesk(count);
      const { page, api } = await openTab({ body, now, width, stored: null });
      const why = `${count} days at ${width}`;
      try {
        await page.waitForFunction(() => document.querySelector(".pr-chart svg"));
        const drawn = await chartNow(page);
        assert.equal(drawn.view, `0 0 ${drawn.wide} 230`, why);
        assert.ok(Math.abs(drawn.scale - 1) < 0.001 && drawn.high === 230, `${why}: one unit is one pixel`);
        assert.deepEqual(drawn.sizes, ["12"]);
        assert.deepEqual(drawn.dates.map((one) => one.text), count === 14 ? ["29 Dec", "5 Jan", "12 Jan"] : ["29 Dec 2026", "14 Jul 2027", "28 Jan 2028"], why);
        assert.ok(drawn.dates[0].right + 4 < drawn.dates[1].left && drawn.dates[1].right + 4 < drawn.dates[2].left, `${why}: the dates do not touch`);
        await shot(page, `days-${count}-${width}-closed`);
        const tops = () => part(page, "group").locator(".pr-group > div").evaluateAll((nodes) => nodes.map((node) => Math.round(node.getBoundingClientRect().top + scrollY)));
        const before = await tops();
        await summary(page).click();
        await daysLine(page).waitFor();
        assert.deepEqual(await tops(), before, `${why}: nothing slides down`);
        if (width === 1440) assert.equal(before[0], before[1], "both parts start at the top");
        assert.ok(await daysBox(page).evaluate((node) => node.offsetHeight) <= 360, why);
        assert.equal(await daysBox(page).locator("tbody tr").count(), count);
        assert.equal(await daysLine(page).innerText(), `${count} days, newest first. Scroll inside the table for older days.`);
        assert.equal(await daysBox(page).locator("tbody th").first().innerText(), count === 14 ? "12 Jan, 05:30" : "28 Jan 2028, 05:30");
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${why}: no sideways scroll`);
        heights.push(await part(page, "group").evaluate((node) => node.offsetHeight));
        await shot(page, `days-${count}-${width}-open`);
        assert.deepEqual(api.errors, [], why);
      } finally { await page.close(); }
    }
    assert.equal(heights[0], heights[1], `${width}: just as long`);
  }
});

test("the day table by keyboard: Tab, arrows, pages, End to the oldest day, Home; the headings stay in view", async () => {
  const { now, body } = longDesk(395);
  const { page } = await openTab({ body, now, stored: null });
  try {
    await page.waitForFunction(() => document.querySelector(".pr-chart svg"));
    await summary(page).focus();
    await page.keyboard.press("Enter");
    await daysLine(page).waitFor();
    await page.keyboard.press("Tab");
    const at = () => daysBox(page).evaluate((node) => ({ focus: node === document.activeElement, top: node.scrollTop, end: node.scrollHeight - node.clientHeight, outline: getComputedStyle(node).outline, name: node.getAttribute("aria-label"), role: node.getAttribute("role"), bar: getComputedStyle(node).scrollbarColor + " " + getComputedStyle(node).scrollbarWidth }));
    const start = await at();
    assert.deepEqual([start.focus, start.name, start.role], [true, "All days, newest first. Can be scrolled.", "region"]);
    assert.match(start.outline, /rgb\(255, 220, 114\) solid 3px/);
    assert.equal(start.bar, "rgb(71, 85, 105) rgb(11, 18, 32) thin");
    // The scrolling is the browser's own, so the test waits for where it ends.
    const press = async (key, want) => { const { top } = await at(); await page.keyboard.press(key); await page.waitForFunction(([was, way]) => { const node = document.querySelector(".pr-days"); const end = node.scrollHeight - node.clientHeight; return { down: node.scrollTop > was, up: node.scrollTop < was, end: node.scrollTop >= end - 1, home: node.scrollTop === 0 }[way]; }, [top, want]); await page.waitForTimeout(250); };
    await press("ArrowDown", "down");
    await press("PageDown", "down");
    await press("PageUp", "up");
    await press("End", "end");
    const seen = await daysBox(page).evaluate((node) => { const box = node.getBoundingClientRect(); const inside = (one) => { const r = one.getBoundingClientRect(); return r.top >= box.top - 1 && r.bottom <= box.bottom + 1; }; const last = node.querySelector("tbody tr:last-child"); return { last: inside(last), text: last.cells[0].textContent, head: inside(node.querySelector("thead th")), back: getComputedStyle(node.querySelector("thead th")).backgroundColor }; });
    assert.deepEqual(seen, { last: true, text: "30 Dec 2026, 05:30", head: true, back: "rgb(11, 18, 32)" });
    await press("ArrowUp", "up");
    await press("Home", "home");
  } finally { await page.close(); }
});

test("the day table: no line when all days fit; the reading once a minute keeps both scroll places and the focus", async () => {
  const few = longDesk(5);
  const { page: small } = await openTab({ ...few, stored: null });
  try {
    await small.waitForFunction(() => document.querySelector(".pr-chart svg"));
    await summary(small).click();
    await daysBox(small).waitFor();
    await small.waitForTimeout(200);
    assert.equal(await daysLine(small).isHidden(), true);
    assert.equal(await daysBox(small).evaluate((node) => node.scrollHeight <= node.clientHeight), true);
  } finally { await small.close(); }
  const { now, body } = longDesk(40);
  const { page, api } = await openTab({ body, now, width: 390, stored: null });
  try {
    await page.waitForFunction(() => document.querySelector(".pr-chart svg"));
    await summary(page).click();
    await daysLine(page).waitFor();
    await daysBox(page).evaluate((node) => { node.focus(); node.scrollTop = 500; node.scrollLeft = 60; });
    const old = await page.evaluate(() => { document.querySelector(".pr-days").old = true; document.querySelector(".pr-chart svg").old = true; return scrollY; });
    // Only one value in the middle of the chart is new.
    await readAgain(page, api, longDesk(40, (b) => { b.record.days[20].group_value_usdt = "1011.11"; }).body);
    const after = await daysBox(page).evaluate((node) => ({ same: node.old === true, top: node.scrollTop, left: node.scrollLeft, focus: node === document.activeElement, chart: document.querySelector(".pr-chart svg").old === true, page: scrollY }));
    assert.deepEqual(after, { same: false, top: 500, left: 60, focus: true, chart: false, page: old });
    assert.match(await part(page, "group").innerHTML(), /1,011\.11/);
    assert.equal(await daysLine(page).isVisible(), true);
  } finally { await page.close(); }
});

test("the chart is drawn again when its width changes and when section or tab is shown, never while hidden", async () => {
  const { now, body } = longDesk(395);
  const { page, api } = await openTab({ body, now, stored: null });
  const fits = async (why) => { await page.waitForFunction(() => { const box = document.querySelector(".pr-chart"); return box?.clientWidth && box.querySelector("svg")?.getAttribute("viewBox") === `0 0 ${Math.floor(box.clientWidth)} 230`; }, null, { timeout: 5_000 }).catch(() => assert.fail(why)); return (await chartNow(page)).wide; };
  try {
    const wide = await fits("first");
    await page.setViewportSize({ width: 390, height: 844 });
    const narrow = await fits("made narrower");
    assert.ok(narrow < 390 && narrow < wide);
    // The small box stays inside the chart, at both ends.
    for (const place of [0, 200, 395]) {
      const inside = await part(page, "group").locator(".pr-point").nth(place).evaluate((node) => { const chart = node.ownerSVGElement.getBoundingClientRect(); const tip = node.querySelector(".pr-tip"); const parts = [...tip.querySelectorAll("rect, text")].map((one) => one.getBoundingClientRect()); const [frame, ...texts] = parts; return parts.every((r) => r.left >= chart.left && r.right <= chart.right && r.top >= chart.top && r.bottom <= chart.bottom) && texts.every((r) => r.right <= frame.right); });
      assert.equal(inside, true, `point ${place}`);
    }
    assert.match(await part(page, "group").locator(".pr-point").last().textContent(), /28 Jan 2028, 05:30/);
    await toggle(page, "group").click();
    await page.setViewportSize({ width: 844, height: 390 });
    await toggle(page, "group").click();
    assert.ok(await fits("section shown again") > narrow);
    await page.getByRole("tab", { name: "Today" }).click();
    await page.evaluate(() => { document.querySelector(".pr-chart svg").old = true; });
    await page.setViewportSize({ width: 1000, height: 800 });
    await page.waitForTimeout(200);
    assert.equal(await page.evaluate(() => document.querySelector(".pr-chart svg").old), true, "not drawn while hidden");
    await page.getByRole("tab", { name: "Paper record" }).click();
    await fits("tab shown again");
    assert.deepEqual(api.errors, []);
  } finally { await page.close(); }
  // The tab is left while its first read runs: nothing is drawn until it is shown.
  let release;
  const held = new Promise((resolve_) => { release = resolve_; });
  const later = await openTab({ body, now, stored: null, hold: held });
  try {
    await ready(later.page, "reading");
    await later.page.getByRole("tab", { name: "Today" }).click();
    release();
    await ready(later.page, "report");
    assert.equal(await chartNow(later.page), null);
    await later.page.getByRole("tab", { name: "Paper record" }).click();
    await later.page.waitForFunction(() => document.querySelector(".pr-chart svg"));
    assert.equal((await chartNow(later.page)).scale, 1);
    assert.deepEqual(later.api.errors, []);
  } finally { release(); await later.page.close(); }
});
