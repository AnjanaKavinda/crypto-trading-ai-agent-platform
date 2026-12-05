import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  DEFAULT_MARKET, DESK_MARKETS, FUTURES_BADGE, MARKET_KEY, readMarket, saveMarket,
} from "../../apps/web/src/desk-state.mjs";
import { futuresSizing } from "../../apps/web/src/futures-sizing.mjs";

const memoryStorage = () => {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
};

test("UF1: Spot | Futures switch defaults to Spot and is remembered per browser", () => {
  assert.deepEqual(DESK_MARKETS.map((market) => market.label), ["Spot", "Futures"]);
  assert.equal(DEFAULT_MARKET, "spot");
  const storage = memoryStorage();
  assert.equal(readMarket(storage), "spot");
  assert.equal(readMarket(null), "spot");
  assert.equal(saveMarket(storage, "futures"), true);
  assert.equal(readMarket(storage), "futures");
  assert.equal(saveMarket(storage, "options"), false, "unknown markets are never stored");
  storage.setItem(MARKET_KEY, "<script>");
  assert.equal(readMarket(storage), "spot", "an invalid stored value falls back to Spot");
  const throwing = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
  assert.equal(readMarket(throwing), "spot");
  assert.equal(saveMarket(throwing, "futures"), false);
});

test("UF1: one market switch (the Charts toolbar) and the Futures research-only badge; no order path", async () => {
  const html = await readFile(new URL("../../apps/web/index.html", import.meta.url), "utf8");
  // #590 review: the header switch was a duplicate; the toolbar switch is the only one.
  assert.doesNotMatch(html, /id="market-spot"|id="market-futures"/);
  assert.equal(html.match(/data-market="futures"/g)?.length, 1);
  assert.match(html, new RegExp(`id="desk-futures-badge"[^>]*hidden>${FUTURES_BADGE}<`));
  // Today, Strategy lab and My results have a Futures card; Charts shows the Order-flow desk's pending view.
  assert.equal(html.match(/class="card futures-view"/g)?.length, 3, "one Futures view per non-Charts tab");
  assert.match(html, /id="of-pending"/);
  assert.doesNotMatch(html, /place order|buy now|sell now|submit order/i);
});

// Synthetic inputs (not market data).
test("UF3: long sizing at 2× gives size, margin, liquidation and RESEARCH_PROPOSAL", () => {
  const result = futuresSizing({
    account: "1000", riskPct: "1", leverage: "2", side: "long", entry: "100", stop: "98", maintenancePct: "0.5",
  });
  assert.equal(result.ok, true);
  assert.equal(result.label, "RESEARCH_PROPOSAL");
  assert.equal(result.quantity, "5.00000000");
  assert.equal(result.notional, "500.00");
  assert.equal(result.margin, "250.00");
  assert.equal(result.riskAmount, "10.00");
  assert.equal(result.stopDistance, "2.00%");
  assert.equal(result.liquidationDistance, "49.50%");
  assert.equal(result.skip, false);
  assert.equal(result.fundingPer8h, null, "no funding data means funding is unavailable, never guessed");
});

test("UF3: liquidation within 3× the stop distance is flagged skip; margin is capped at the account", () => {
  const skip = futuresSizing({
    account: "1000", riskPct: "10", leverage: "3", side: "short", entry: "100", stop: "112", maintenancePct: "1",
  });
  assert.equal(skip.ok, true);
  assert.equal(skip.liquidationDistance, "32.33%");
  assert.equal(skip.skip, true);
  assert.match(skip.skipReason, /^Skip:/);
  assert.equal(skip.capped, false);
  const capped = futuresSizing({
    account: "100", riskPct: "50", leverage: "1", side: "long", entry: "100", stop: "99", maintenancePct: "0.4",
  });
  assert.equal(capped.capped, true);
  assert.equal(capped.margin, "100.00");
  assert.equal(capped.notional, "100.00");
});

test("UF3: funding per 8h follows the side; invalid inputs fail closed", () => {
  const base = { account: "1000", riskPct: "1", leverage: "1", entry: "100", stop: "95", maintenancePct: "0.4", fundingRatePct: "0.01" };
  assert.equal(futuresSizing({ ...base, side: "long" }).fundingPer8h, "-0.02");
  assert.equal(futuresSizing({ ...base, side: "short", stop: "105" }).fundingPer8h, "0.02");
  assert.equal(futuresSizing({ ...base, side: "long", leverage: "5" }).ok, false);
  assert.equal(futuresSizing({ ...base, side: "long", maintenancePct: "" }).ok, false);
  assert.equal(futuresSizing({ ...base, side: "long", stop: "101" }).ok, false);
  assert.equal(futuresSizing({ ...base, side: "short", stop: "99" }).ok, false);
  assert.equal(futuresSizing({ ...base, side: "long", account: "-5" }).ok, false);
});
