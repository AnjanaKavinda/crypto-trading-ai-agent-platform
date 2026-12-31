// Browser-test default (#598 CE6): auto-refresh starts OFF in test pages, so a
// candle close during a run can never send a refresh. The CE6 test turns it
// back on (a later init script) and drives the clock itself.
export const AUTO_REFRESH_KEY = "spot-research.auto-refresh.v1";

export function quietAutoRefresh(browser) {
  const newPage = browser.newPage.bind(browser);
  browser.newPage = async (...args) => {
    const page = await newPage(...args);
    await page.addInitScript((key) => {
      try { if (localStorage.getItem(key) === null) localStorage.setItem(key, "off"); } catch { /* storage blocked */ }
    }, AUTO_REFRESH_KEY);
    return page;
  };
  return browser;
}

// A page says in a tooltip, to the second, when it read a source that serves no time. Two pages that are compared read it
// a moment apart: this one time is taken out, and nothing else.
export const withoutReadTime = (html) => html.replace(/title="\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC( \(when this page read it;)/g, 'title="TIME$1');
