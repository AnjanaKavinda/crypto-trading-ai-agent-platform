// UF3: renders the Futures sizing preview from the form. Research only: the
// result is a RESEARCH_PROPOSAL, there is no order button or account.
import { futuresSizing } from "./futures-sizing.mjs";

const ROWS = [
  ["Size", (result) => `${result.quantity} (${result.side}, ${result.leverage} isolated)`],
  ["Notional (USDT)", (result) => result.notional],
  ["Margin (USDT)", (result) => result.margin],
  ["Risk if stopped (USDT)", (result) => result.riskAmount],
  ["Stop distance", (result) => result.stopDistance],
  ["Approx. liquidation distance", (result) => result.liquidationDistance],
  ["Funding per 8h (USDT)", (result) => result.fundingPer8h ?? "unavailable — no funding data from the local research API"],
];

export function renderFuturesSizing(document, target, result) {
  target.replaceChildren();
  if (!result.ok) {
    target.append(Object.assign(document.createElement("p"), { className: "card-note", textContent: result.reason }));
    return;
  }
  target.append(Object.assign(document.createElement("p"), { className: "status-chip", textContent: result.label }));
  const list = document.createElement("dl");
  for (const [name, value] of ROWS) {
    list.append(
      Object.assign(document.createElement("dt"), { textContent: name }),
      Object.assign(document.createElement("dd"), { textContent: value(result) }),
    );
  }
  target.append(list);
  if (result.capped) {
    target.append(Object.assign(document.createElement("p"), {
      className: "card-note", textContent: "Capped: the margin would exceed the account, so the size is limited to account × leverage.",
    }));
  }
  if (result.skip) {
    target.append(Object.assign(document.createElement("p"), { className: "skip-flag", textContent: result.skipReason }));
  }
}

export function mountFuturesSizing(document) {
  const form = document.querySelector("#futures-sizing");
  const target = document.querySelector("#futures-sizing-result");
  if (!form || !target) return;
  const value = (id) => document.querySelector(`#${id}`).value;
  const update = () => {
    if (!value("futures-account").trim() || !value("futures-entry").trim() || !value("futures-stop").trim()) return;
    renderFuturesSizing(document, target, futuresSizing({
      account: value("futures-account"),
      riskPct: value("futures-risk"),
      leverage: value("futures-leverage"),
      side: value("futures-side"),
      entry: value("futures-entry"),
      stop: value("futures-stop"),
      maintenancePct: value("futures-maintenance"),
      fundingRatePct: null,
    }));
  };
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  form.addEventListener("submit", (event) => event.preventDefault());
}
