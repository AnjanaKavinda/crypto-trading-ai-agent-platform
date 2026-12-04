// Today tab sizing form (restored after UF3). Inputs below are SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { sizingText } from "../../apps/web/src/today-sizing.mjs";

test("Today sizing: exact size from account, risk %, entry and stop; clear messages otherwise", () => {
  assert.equal(sizingText({ account: "1000", riskPct: "1", entry: "100", stop: "95" }), "Position size: 2.00000000 (risking 10.00 USDT).");
  assert.equal(sizingText({ account: "100", riskPct: "10", entry: "100", stop: "99" }), "Position size: 1.00000000 (risking 10.00 USDT, capped at what the account can buy).");
  assert.match(sizingText({ account: "", riskPct: "1", entry: "100", stop: "95" }), /Enter your account size/);
  assert.match(sizingText({ account: "1000", riskPct: "1", entry: "100", stop: "105" }), /stop is not below the entry/);
});
