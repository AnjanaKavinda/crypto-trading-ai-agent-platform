// UF3: Futures sizing preview (research only). Pure, exact decimal arithmetic
// on scaled BigInts; no network, no DOM, never an order. Every output is a
// RESEARCH_PROPOSAL: isolated margin, leverage 1–3×.

export const FUTURES_LEVERAGES = Object.freeze(["1", "2", "3"]);
export const FUTURES_PROPOSAL_LABEL = "RESEARCH_PROPOSAL";
// A setup whose approximate liquidation is closer than this many stop
// distances is flagged "skip".
export const LIQUIDATION_STOP_MULTIPLE = 3n;

const SCALE = 10n ** 8n;
const DECIMAL = /^(?:0|[1-9]\d{0,14})(?:\.\d{1,8})?$/;

function scaled(text) {
  const value = String(text ?? "").trim();
  if (!DECIMAL.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole) * SCALE + BigInt(fraction.padEnd(8, "0"));
}

function signedScaled(text) {
  const value = String(text ?? "").trim();
  const negative = value.startsWith("-");
  const magnitude = scaled(negative ? value.slice(1) : value);
  return magnitude === null ? null : negative ? -magnitude : magnitude;
}

function plain(value, decimals) {
  const negative = value < 0n;
  const absolute = negative ? -value : value;
  const whole = absolute / SCALE;
  const fraction = (absolute % SCALE).toString().padStart(8, "0").slice(0, decimals);
  return `${negative ? "-" : ""}${decimals ? `${whole}.${fraction}` : whole}`;
}

const percent = (fraction) => `${plain(fraction * 100n, 2)}%`;

// Inputs are text as typed. side is "long" or "short". maintenancePct is the
// maintenance-margin rate (%) for the notional, taken by the owner from the
// exchange's tier table; it is required because it moves the liquidation
// price. fundingRatePct is the last settled 8h funding rate (%) from data, or
// null when no funding data is available (then funding is reported unavailable).
// #516 signal levels: maintenancePct === null (not given) still sizes the
// position; the liquidation fields are then null (unknown), never guessed.
export function futuresSizing({
  account, riskPct, leverage, side, entry, stop, maintenancePct, fundingRatePct = null,
}) {
  const a = scaled(account);
  const r = scaled(riskPct);
  const e = scaled(entry);
  const s = scaled(stop);
  const m = scaled(maintenancePct);
  if (a === null || a <= 0n) return { ok: false, reason: "Enter your account size in USDT, e.g. 1000." };
  if (r === null || r <= 0n || r > 100n * SCALE) return { ok: false, reason: "Risk per trade must be above 0% and at most 100%." };
  if (!FUTURES_LEVERAGES.includes(String(leverage))) return { ok: false, reason: "Leverage must be 1×, 2× or 3× (isolated)." };
  if (side !== "long" && side !== "short") return { ok: false, reason: "Choose long or short." };
  if (e === null || e <= 0n || s === null || s <= 0n) return { ok: false, reason: "Enter an entry and a stop price above 0." };
  if (side === "long" && s >= e) return { ok: false, reason: "For a long, the stop must be below the entry." };
  if (side === "short" && s <= e) return { ok: false, reason: "For a short, the stop must be above the entry." };
  const noMaintenance = maintenancePct === null;
  if (!noMaintenance && (m === null || m <= 0n || m >= 100n * SCALE)) {
    return { ok: false, reason: "Enter the maintenance-margin rate (%) from the exchange's tier table for this size; without it the liquidation distance is unknown." };
  }
  const lev = BigInt(leverage);
  const stopGap = side === "long" ? e - s : s - e;
  const risk = (a * r) / (100n * SCALE);
  let quantity = (risk * SCALE) / stopGap;
  let notional = (quantity * e) / SCALE;
  // Isolated margin can never exceed the account: cap the notional at account × leverage.
  const maxNotional = a * lev;
  const capped = notional / lev > a;
  if (capped) {
    notional = maxNotional;
    quantity = (notional * SCALE) / e;
  }
  const margin = notional / lev;
  // Fractions of the entry price, scaled. Approximate isolated liquidation
  // distance = 1/leverage − maintenance rate (fees and funding ignored).
  const stopFraction = (stopGap * SCALE) / e;
  const liquidationFraction = noMaintenance ? null : SCALE / lev - m / 100n;
  const skip = !noMaintenance && (liquidationFraction <= 0n || liquidationFraction < LIQUIDATION_STOP_MULTIPLE * stopFraction);
  const liquidationGap = noMaintenance || liquidationFraction <= 0n ? 0n : (e * liquidationFraction) / SCALE;
  let funding = null;
  if (fundingRatePct !== null && fundingRatePct !== undefined && String(fundingRatePct).trim() !== "") {
    const rate = signedScaled(fundingRatePct);
    if (rate === null) return { ok: false, reason: "The funding rate is not a valid number." };
    // Positive funding: longs pay shorts. Negative: shorts pay longs.
    const amount = (notional * rate) / (100n * SCALE);
    funding = side === "long" ? -amount : amount;
  }
  return {
    ok: true,
    label: FUTURES_PROPOSAL_LABEL,
    side,
    leverage: `${lev}×`,
    quantity: plain(quantity, 8),
    notional: plain(notional, 2),
    margin: plain(margin, 2),
    riskAmount: plain(risk, 2),
    capped,
    stopDistance: percent(stopFraction),
    liquidationDistance: noMaintenance ? null : liquidationFraction > 0n ? percent(liquidationFraction) : "0.00%",
    // Approximate liquidation price, and whether it comes at or before the stop.
    liquidationPrice: noMaintenance ? null : plain(side === "long" ? e - liquidationGap : e + liquidationGap, 8),
    liquidationBeforeStop: noMaintenance ? null : liquidationFraction <= stopFraction,
    skip,
    skipReason: skip
      ? `Skip: liquidation (≈${liquidationFraction > 0n ? percent(liquidationFraction) : "0.00%"} away) is within 3× the stop distance (${percent(stopFraction)}).`
      : null,
    fundingPer8h: funding === null ? null : plain(funding, 2),
  };
}
