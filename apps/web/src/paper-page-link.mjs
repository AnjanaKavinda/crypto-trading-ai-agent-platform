// From a card of the Paper record to the signal's page in Practice signals (#516). The Charts tab may not be there yet:
// the wish waits until its panel takes it. It sends nothing and saves nothing.
const WANTED = "desk:paper-page";
let wanted = null;
export function openPaperPage(document, key) {
  wanted = key;
  document.getElementById("tab-charts")?.click();
  document.dispatchEvent(new CustomEvent(WANTED));
}
// `open`(key): true when the page could be opened. The panel calls the answer when its list has been read: what is not in it then is given up.
export function takePaperPage(document, open) {
  const take = (read) => { if (wanted && (open(wanted) || read)) wanted = null; };
  document.addEventListener(WANTED, () => take(false));
  take(false);
  return () => take(true);
}
// Brings a part of the page to just below the sticky header (its height read now: it wraps on narrow windows). What loads above it
// may still push it away: for three seconds it is brought back, until the reader moves the page. `inside`: a place in it that must be
// seen too, when the part is higher than the window.
const HOLD_MS = 3000;
export function landOn(document, find, inside = () => null) {
  const window = document.defaultView;
  const land = () => {
    const node = find();
    if (!node) return;
    node.style.scrollMarginTop = `${Math.ceil(document.querySelector(".desk-header")?.getBoundingClientRect().height ?? 0) + 8}px`;
    node.scrollIntoView({ block: "start" });
    const place = inside();
    if (place) { place.style.scrollMarginBottom = "12px"; place.scrollIntoView({ block: "nearest" }); } // not on the very edge of the window
  };
  const watch = new window.ResizeObserver(land);
  const reader = ["wheel", "touchstart", "pointerdown", "keydown"];
  const stop = () => { watch.disconnect(); window.clearTimeout(timer); for (const name of reader) window.removeEventListener(name, stop, true); };
  const timer = window.setTimeout(stop, HOLD_MS);
  for (const name of reader) window.addEventListener(name, stop, { capture: true, passive: true });
  watch.observe(document.body);
  land();
}
