// The two screens with a SYNTHETIC world of older-note-fixture.mjs, in a real browser (#516).
import { withoutReadTime } from "./browser-defaults.mjs";
import { keyOf } from "./older-note-fixture.mjs";
import { openPanel } from "./signal-pages-browser.mjs";

export const SHOTS = process.env.OLDER_NOTE_SHOTS; // a folder: pictures are written there
const OPEN = JSON.stringify(Object.fromEntries(["need", "group", "rules", "open", "finished", "marks", "left", "extra", "judged"].map((key) => [key, true])));
const clean = (html) => withoutReadTime(html.replace(/(paper-curves|paper-fade)-\d+/g, "$1"));
export const idle = (page) => page.evaluate(() => new Promise((done) => { requestAnimationFrame(() => requestAnimationFrame(done)); }));

export async function record(one, shape = (body) => body, options = {}) {
  const opened = await openPanel({ ...one, paper: shape(one.paper, one.now), tab: "paper-record", ...options, before: async (page) => { await page.addInitScript((text) => localStorage.setItem("spot-research.paper-record-sections.v1", text), OPEN); await options.before?.(page); } });
  await opened.page.locator('#paper-record [data-section="open"]').waitFor();
  return opened;
}
export const panel = (one, shape = (body) => body, options = {}) => openPanel({ ...one, paper: shape(one.paper, one.now), filter: { show: "ALL", list: "paper" }, ...options });
export const cardOf = (page, trade) => page.locator(`#paper-record .pr-card[data-signal="${keyOf(trade).slice(6)}"]`);
export const small = (page, trade) => page.locator(`.ps-card[data-signal-id="${keyOf(trade)}"]`);
export const showButton = (page, trade) => page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${keyOf(trade)}"]`);
export const markLink = (page, trade) => page.locator(`.ps-mark-first[data-mark-first="${keyOf(trade)}"]`);
export async function openPage(page, trade, chart = false) {
  await small(page, trade).click();
  await page.locator('.ps-side-col [data-part="answer"]').waitFor();
  if (chart) await page.locator(".ps-detail svg.ps-page-chart").waitFor();
  await idle(page);
}
// The whole Paper record but for its own sums, which are left out by name: "group" is the record's result, account and curve.
export const recordHtml = (page) => page.evaluate(() => [...document.querySelectorAll("#paper-record > .pr-place")].filter((one) => one.dataset.part !== "group").map((one) => one.outerHTML).join("")).then(clean);
export const panelHtml = (page) => page.locator("#practice-signals").evaluate((node) => node.outerHTML).then(clean);
export const onBigChart = (page) => page.locator("#paper-chart-bar, #chart-container .paper-plan, #chart-container .paper-box").count();
export const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
export const focusOf = (page) => page.evaluate(() => { const one = document.activeElement; const box = one.getBoundingClientRect(); return { focus: one.dataset.focus ?? null, seen: box.top >= 0 && box.bottom <= innerHeight && box.height > 0 }; });
export const lane = (jobs, run, lanes = 4) => Promise.all(Array.from({ length: lanes }, async (_, at) => { for (const job of jobs.filter((__, index) => index % lanes === at)) await run(job); }));
