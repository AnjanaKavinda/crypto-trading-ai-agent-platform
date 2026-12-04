// Today tab: the position-sizing form and the glossary terms that used to sit
// with the Signal Center cards (the cards moved to Charts › Signals, UF3).
// Pure browser arithmetic on the owner's own inputs (exact decimals, no
// floating point); nothing is sent anywhere and nothing is an order.
import { GLOSSARY, positionSize } from "./signal-center-state.mjs";

export function sizingText(inputs) {
  const size = positionSize(inputs);
  return size.ok
    ? `Position size: ${size.quantity} (risking ${size.riskAmount} USDT${size.capped ? ", capped at what the account can buy" : ""}).`
    : `Position size: ${size.reason}`;
}

export function mountTodaySizing({ document }) {
  const form = document.querySelector("#signal-sizing");
  const result = document.querySelector("#signal-size-result");
  const glossary = document.querySelector("#signal-glossary");
  if (!form || !result) return;
  const value = (id) => document.querySelector(`#${id}`)?.value ?? "";
  const render = () => {
    result.textContent = sizingText({ account: value("signal-account"), riskPct: value("signal-risk"), entry: value("signal-entry"), stop: value("signal-stop") });
  };
  form.addEventListener("input", render);
  form.addEventListener("submit", (event) => event.preventDefault());
  render();
  if (glossary) {
    glossary.replaceChildren(...Object.entries(GLOSSARY).map(([name, text]) => {
      const item = document.createElement("li");
      const term = document.createElement("dfn");
      term.className = "term";
      term.textContent = name;
      term.tabIndex = 0;
      term.title = text;
      term.setAttribute("aria-label", `${name}: ${text}`);
      item.append(term, document.createTextNode(` — ${text}`));
      return item;
    }));
  }
}
