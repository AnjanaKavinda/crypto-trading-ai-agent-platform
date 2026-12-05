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
