# Local Spot research workspace

## Chart engine (#598)

Charts are drawn with **TradingView Lightweight Charts™ v5.2.1** (Apache-2.0),
vendored as the standalone ES module (its one dependency, `fancy-canvas` 2.1.0,
MIT, is bundled inside it). Nothing is fetched at run time.

| File (`src/vendor/lightweight-charts/`) | sha256 |
| --- | --- |
| `lightweight-charts.standalone.production.mjs` | `1bb1ee79f9d4dd17261b53d930f7a8995748276f80e7ba0e24412b5068062f5f` |
| `LICENSE` (Apache-2.0, from the npm package) | `70c9d5382506dd184465425c08a99ad9bd6d9ac1313c252968ba0b585e5ef823` |
| `NOTICE` (from the v5.2.1 tag) | `f76c6afab94884448f0426e30d6e9d555ca7247894cd3484e477d2f87513036e` |

Source: npm `lightweight-charts@5.2.1` (shasum `5a27ead719573607d4d3483ad2728c055ccea8fd`).
`.gitattributes` keeps these files byte-for-byte. Every chart shows the
TradingView attribution logo (licence requirement) and a "Charts: TradingView
Lightweight Charts™" link under it. To upgrade: replace the three files from
the new release, update the hashes here and the version in `chart-engine.mjs`.

## Charts toolbar

The Market selector reads the API's approved Spot instruments; Futures feeds are
not exposed by this API. Timeframe offers only 1h, 4h and 1D. Stars independently
save interval/style favorites in the existing desk preference key. Menus and
stars do not read candles or reset the chart window.

Chart Type supports OHLC bars, candlesticks, hollow candles, closing-price line
and closing-price step line. Hollow bodies distinguish close versus open; their
color compares the close with the preceding close. All styles keep original OHLC
inspection, drawings, overlays and timestamp-bound markers. No transformed or
footprint values are manufactured.

Beginner retains SIGNALS, EMA20, EMA50, BB, RSI, ATR and VOL. Pro replaces the
expanded pill catalog with search, category and Active filters, a compact study
summary, and display-only line-width settings. Periods and calculations remain
backend supplied. Volume visibility is now shared by its pill and picker.
Reset display restores Beginner defaults; chart Reset still resets zoom/scale.

Display defaults (#635): a browser without saved preferences starts Beginner
with two overlays, EMA20 and EMA50, plus Volume; Pro starts with EMA20, EMA50
and Bollinger Bands and then keeps the owner's selection. Saved choices are
never rewritten. The chart legend opens expanded (the collapse choice is
remembered) and shows each series' latest value, or the hovered candle's value
while hovering. Each price-pane overlay is named on the price axis (EMA20, BB↑,
BB mid, BB↓, VWAP). Bollinger Bands use one neutral hue: thin dashed bands and a
dotted mid line. A moving average whose period exceeds about a third of the
loaded candles is labelled "warming up — limited history" and draws no points
before 3 × period candles, so EMA 500 on a 501-candle snapshot is never shown as
a normal line.

Bookmap and volume profile (#644): the Bookmap toolbar has +, − (time zoom),
◀ ▶ (pan), Reset, Auto, Log and %, like the Footprint. The wheel zooms time
(Shift or Ctrl + wheel zooms price), a drag on the plot pans, a drag on the
price axis scales price and a double-click resets. Auto (the default) fits the
price axis to the visible trades, the last price and the best bid / ask, with a
margin of at least 0.15% or 10 grouped rows; moving or scaling price turns it
off and Reset turns it back on. The volume profile (candle proxy) has its own strip, about 15% of the plot width, left of the DOM ladder's
strip. Its default "Visible range" re-profiles the validated candles on screen
whenever you zoom or pan ("Whole snapshot" is an option), and its bars and
POC / VAH / VAL lines follow the price scale. Research results maps tournament
statuses (#642): TOURNAMENT_PASS reads PASS, PROVISIONAL_PASS reads PROVISIONAL
PASS (passed development and holdout, not yet forward-tested), GOLD_PASS /
GOLD_FAIL read GOLD PASS / GOLD FAIL, and any other served status is shown as
served. Timeframe and instruments come from the served verdict scope.

Futures (#652): with Futures selected, the Single chart draws the perpetual
candles from `GET /api/research/futures/{symbol}` (OF2) for the chart
interval, labelled "RESEARCH DATA, as of <latest fetched_at>, not current market
data", with the mark price as an optional line and funding (settled rates) and
basis (premium index) as served. On FUTURES_DATA_NOT_CONFIGURED, _NOT_FOUND,
_INVALID or FUTURES_SYMBOL_NOT_RESEARCH it draws nothing and shows the API's code
and reason. The header data chip and the status bar show the Futures research
state, never the Spot snapshot's. The liquidation map's model bands are clipped
to the price plot and drawn under the candles (opacity at most 0.35); live-only
panels list no indicator chips. The Single chart shows the live book depth at
its price axis ("Live book depth — live, not evidence") only while the live
view's book is synced for that symbol and market, with a one-line reason
otherwise; it is toggled in the Order flow menu or the tool rail.

Bundle 10 (#660): on Futures, EMA, Bollinger, RSI, ATR, VWAP and the volume
profile are computed in the browser on the research candles and labelled "on
research data"; intervals without a served file say "no data"; the funding /
basis line and the fail-closed banner are plain words (exact values on hover).
Every chart (Single and the 3 panels) shares one engine: the wheel zooms, a
plot drag pans time, a price-axis drag scales price and switches Auto off (the
toolbar says "manual (Auto off)"), double-click resets, and "+" / "−" are a
fixed ×1.25 step (at least 5 candles). The panels' live book depth sits in its
own strip right of the price axis; the footprint opens and resets to about 12
candles, and its Auto rows are the finest step at least 14 px tall at the
current zoom (at most 40 rows on a candle), so bid × ask numbers show on every
row when the cells are wide enough (at 1170 px and maximised; three panels side
by side at 1570 px leave the cells too narrow for numbers). The page never
scrolls sideways; below about 1400 px the DOM ladder and Time & Sales wrap
under the panels, and each panel fits the window (the Bookmap's display
controls fold behind "Display" in a narrow panel). The legend, the pane headers
and the axis tags describe one candle: the hovered one, else the last on
screen, named in the legend ("at … UTC"), with "Latest ▸" when the latest is
off-screen; a tag outside the visible price range is an edge marker (▲ / ▼).
Supertrend shows its active side only; realized volatility is "Realized vol 20
(annualised)" in percent; true range starts at the second candle everywhere.

Bookmap readability (#663): the time window is the preset from the moment of
connecting (the area before connect is blank and labelled), so the heatmap
scrolls at a constant speed and only new columns are painted. The book is kept
in fine rows (about 1/50 000 of price: 1 USDT on BTC; 800 rows × 14 400
columns ≈ 46 MB). Grouping is Auto by default (whole rows grouped so a row is
2–4 px at the price range on screen; 1× / 5× / 10× stay manual), and colours
are scaled to about the 95th percentile of the visible cells (smoothed), not
the single largest wall (#667). Trades and the book share one
clock (this PC's receive time); Time & Sales shows the exchange's trade time,
and one chip says whether the clock is in sync or how far it is off (over 1 s).
Trade bubbles are 3D balls (green buys, red sells) whose area follows the
traded volume in the coin. Trades are added up per side in cells of about
10 × 10 px fixed to time and price, and each ball sits at the volume-weighted
time and price of its own trades; neighbours are not joined. The largest ball
is 9% of the plot height, at most 56 px, for about the 99th percentile of the
volumes on screen; the smallest is 4 px. "Bubble size" scales the balls and
that limit together, and "Min size" hides bubbles below a value in USDT. Up to
14 of the largest balls show their volume, a small key shows three sizes, and
pointing at a ball names its side, volume, value, price and time. With the live view on, the display indicators include the
live candles: the served EMA 20/50/500, Bollinger 20, RSI 14, ATR 14, MACD
12-26-9, Stochastic 14-3, CCI 20 and realized volatility 20 are continued with
the backend's formulas, and VWAP, the volume profile and the other browser
studies are computed on every candle shown. One note, "incl. live candles —
display only", appears only when a drawn indicator received live points (one
that did not, e.g. with too few candles, is named there and keeps its last
value); the values on validated / research candles are
unchanged, and evidence (strategy markers, signals, the journal, studies) never
uses live candles. A series that still has no value at the live candle shows its last value with
one "at … UTC" note per indicator (its axis tag shows the same value);
exact-only series such as Ichimoku Lagging show "—".

Order-flow Tools shares the same VWAP instance as Indicators in Pro. This is
the backend's snapshot-anchored candle approximation, not session/trade VWAP.
Unavailable snapshot inputs keep it disabled with a reason. Candle volume
profile remains a proxy in Details → Volume and candle structure. Trade CVD,
footprint, tape/bubbles/imbalance, order-book DOM/heatmap and liquidation tools
are not implemented in this chart; their source feeds are absent. No new feed
or analytical engine is part of this toolbar bundle.

SIGNALS starts off. Enabling it opens the existing evidence drawer and requires
an explicit strategy/version choice before reading markers. Imported study
verdicts come from that exact response/digest; separately recorded #516 studies
are labeled separately. Empty replay, unavailable/warm-up, errors and a recorded
NO_TRADE remain distinct. Selector changes clear evidence immediately; late
marker responses cannot overwrite a newer request. The source timestamp and
historical/current response context stay visible, including fullscreen.

At narrow widths, More chart controls exposes the labeled overflow. Escape
closes the active menu and returns focus before exiting fullscreen. The left
drawing rail and the existing chart gestures are retained.

For owner review against real stored data in the Docker deployment, run the
GET-only browser script (no fixtures, refresh or journal writes):

```powershell
$env:UI_SCREENSHOT_DIR = "research-output/charts-toolbar"
$env:TOOLBAR_PHASE = "before" # or "after" once the web service is rebuilt
node tests/frontend/charts-toolbar.preview.mjs
```

It reuses the screenshot helper and writes screenshots plus a JSON record of
served asset hashes, real request URLs and observed states. Backend and database
containers need no rebuild. Deterministic synthetic fixtures are confined to
the affected frontend tests.

This is a dependency-free, browser-native presentation for the local Spot
research API. It reads the API's supported symbols and exact snapshot payload;
it has no provider client, credentials, indicator calculations, signal logic,
approval, risk, order, or execution capability.

## Run locally

Start the API on its default loopback address and configure its exact allowed
frontend origin as described in [`../api/README.md`](../api/README.md):

```bash
TRADING_PLATFORM_FRONTEND_ORIGIN=http://127.0.0.1:5173 \
PYTHONPATH=apps/api/src python -m trading_platform_api
```

In a second terminal, serve this directory on loopback:

```bash
python -m http.server 5173 --bind 127.0.0.1 --directory apps/web
```

Open `http://127.0.0.1:5173/desk.html` for the trading desk: one page with
tabs Today (market overview), Charts (asset workspace), Strategy lab (evidence
reports) and My results (research records and decision journal), under a
status header showing RESEARCH mode, live trading OFF and 1h data freshness
from the stored snapshots. Each tab loads its existing page on first view.

My results also shows the learning screens (#672), under the owner score: the
signal scoreboard (per strategy version, market, coin and timeframe; trade
figures after costs and funding, BTC-trend, volatility and NO_TRADE/EXIT
splits, labels exactly as served), the signal outcomes (settled with filters,
detail, the served "replayed exit differs" flag and "View on chart" for Spot
coins; pending signals with no result) and my decisions vs signals (each
journal decision with its C-112 classification, the signal's outcome and the
served "linked after outcome" mark, and the scoreboard's comparison per group
with its excluded-after-outcome counts). "Link to signal" lists the API's
signal candidates (LM1d, #676) and saves through the existing C-112 POST only
after "Confirm link"; that is the screen's only write. Nothing is computed in
the browser: marks, flags, statuses and the classification are the API's.

Open `http://127.0.0.1:5173` for the read-only asset workspace, or
`http://127.0.0.1:5173/watchlist.html` for the Spot market overview. The
overview reads the API-supported approved instruments and their stored
timeframe snapshots only; each row links to the workspace with validated
instrument and timeframe parameters. Changing its timeframe performs bounded
snapshot reads but never triggers collection or refresh.

The workspace makes read-only requests to
`http://127.0.0.1:8000/api/research/spot`. Initial load, navigation, view
changes and history selection do not call refresh. Refresh is a separate,
explicit user action and remains subject to the API's local configuration,
quality policy and rate limit. A database/migration is required for persisted
snapshot reads; this UI does not enable or configure collection.

Historical cutoffs are read-only and presented as historical. Candle counts
are request bounds; the API response is never sliced in the browser. If the
bound is too small for the latest exact stored snapshot, the API returns
`SPOT_CANDLE_LIMIT_EXCEEDED` (422), never a truncated or smaller older snapshot.
The UI identifies the selected timeframe and maximum: choose a larger history
bound, or explicitly refresh the same selector when eligible. Only allowlisted
error codes select this guidance; raw server details are never displayed.
Snapshot metadata shows the actual returned candle count and timeframe.
Explicit refresh requests are limited to 2 through the smaller of 501 candles
or the number fitting in the provider's 90-day OHLCV window. For example, daily
refresh accepts at most 90 candles, while 501 four-hour candles fit. Reads may
still request up to 501 candles. The UI and API both enforce the refresh window;
refresh remains explicit and never retries automatically.
All six timeframes (1m, 5m, 15m, 1h, 4h, 1d) support stored reads with bounds
50, 90, 100, 250, and 501. Daily bounds above 90 disable refresh with an explicit
90-day policy explanation; they do not disable stored historical reads.

Presentation visibility and Beginner/Pro preferences are saved in this
browser's local storage under instrument/timeframe-specific keys. These
preferences do not change API inputs or backend evidence. Reset returns to the
Beginner display defaults.

Run the dependency-free frontend checks from this directory:

```bash
npm test
```

## Paper record (#516)

The Paper record tab shows `hand-paper-record-v1` as the owner approved it
(`owner-answer:paper-record-screen-design`): the state of the record, the signals
that need the owner's mark, the group result, the three rules, open and finished
trades, and the lines for information only. The label "Lead — followed on paper,
nothing passed" is always on screen. The screen never makes a judgement.

- **Reads:** `GET /api/research/hand-paper-record/desk`, once a minute while the tab
  is open and visible, never two at once. No value is shown as "No value", never as 0.
- **Hidden until marked:** the last price and result of every open trade without a
  note. They are not put in the page at all.
- **One write:** `POST /api/research/hand-paper-record/marks`, only from "Save my
  note". A note is final, never an order, and never changes the record. After a 504 or
  no answer the screen reads the desk again (up to about 3 minutes) before it says
  whether the note was saved.
- **Hide and show:** every section has a button. The group result and the open trades
  start open, the others hidden. The browser remembers each press
  (`spot-research.paper-record-sections.v1`); nothing is sent. "Your mark is needed" has
  no button while a note is missing, signals could not be checked, or the record differs
  from what the owner saw. The short line of a hidden section never holds a result.
- **Code:** `src/paper-record-state.mjs` (words and figures, no DOM) and
  `src/paper-record.mjs` (page, reading, saving).

## Local refresh diagnostics

An explicit refresh gets a UUID correlation ID in the browser. The local Nginx
proxy forwards a valid UUID unchanged; for a missing or malformed ID it uses
Nginx's per-request ID instead. The API returns the ID it received in
`X-Correlation-ID`. Proxy access records are emitted only for refresh responses.

Browser, API, and proxy lifecycle records are JSON and identify the component,
event, status, timestamp, correlation ID, and refresh selector
(`instrument_id`, `timeframe`, and `limit` where known). API records also use
the existing structured logging schema. The API records receipt, provider
start, persistence start/terminal outcome, and request terminal outcome.
Existing Binance adapter `fetch`/`fetch_failure` records provide normal provider
terminal evidence; the service records provider timeout/cancellation terminals.
Proxy completion includes HTTP status and request duration;
timeframe and limit are `null` there because the proxy does not inspect request
bodies.

When a provider or persistence deadline expires, the API requests cancellation
and returns the existing timeout response without waiting indefinitely for a
cancellation-resistant child to finish cleanup. That cleanup may complete later,
but its late result is consumed only for task hygiene and is never returned as a
successful refresh or accepted as a current snapshot.

These local diagnostics omit request and market-data payloads, candle/source
data, credentials, proxy secrets, authorization headers, environment values,
and raw exception text. Error codes are fixed safe codes. Browser refresh
fetching and response-body parsing share a 60-second deadline; a timeout clears
the in-flight UI state and displays the existing safe failure state without
accepting the response as a current snapshot. Refresh remains explicit and is
never retried automatically.

No account or trading capability is provided. Local research data remains
non-authoritative for any signal, risk assessment, approval, or trade.

## Spot volume and structure analyses

The workspace presents only the `spot_analysis` entries returned with the
currently selected candle response. Values and series are withheld unless the
snapshot and underlying quality report are both `VALID`, and each non-null
result's instrument, venue, timeframe, as-of, snapshot, quality report, and
input candle IDs bind to that exact response. Per-candle output is also matched
to the corresponding candle timestamp/ID. Selector changes clear the previous
snapshot before the next read; presentation changes do not issue API requests.

| API key | Result/status behavior and provenance | Limitation | UI destination |
|---|---|---|---|
| `vwap` | Shows the wrapper status/reason, backend method/version, parameters, price/volume units, first-candle anchor, window, as-of, snapshot/quality IDs, and each point's nested status/reason/value. Only `READY` values aligned to returned candle close times are drawn on the price chart. | Cumulative bar-based typical-price VWAP anchored to the first candle in the returned snapshot; OHLCV approximation, not trade-by-trade or session VWAP. | Price-chart overlay and exact point table in the volume/structure section. |
| `volume-profile` | Shows only supplied fields, including returned POC bin index, VAH/VAL, node-bin indices and other supplied value-area fields, with returned parameters, units, method/version, and snapshot provenance. | Candle-assigned typical-price volume-profile proxy; bins/value-area parameters are backend supplied and are never recalculated in the browser. A bin index is not presented as a computed price. | Volume/structure result card. |
| `volume-confirmation` | Shows raw volume and any supplied prior sum, trailing average, or relative volume with each point's status/reason, plus returned assessment/comparison/exhaustion states and reasons. | Uses the returned lookback (currently 20); contextual assessment/comparison remains indeterminate without caller context, and exhaustion is unavailable without reliable order-flow input. | Volume/structure result card with exact point table. |
| `price-action-support-resistance` | Shows supplied candle geometry and per-candle close-location/range-comparison reasons, along with wrapper status/reason and result provenance. | Caller policies are absent; patterns, pivots, and support/resistance zones are not inferred or described as detected. | Volume/structure geometry table. |
| `spot-market-structure` | Shows the backend wrapper status and exact reason; a null result is explicitly shown without annotations. | The current API returns `UNAVAILABLE` with `CALLER_PIVOT_AND_BREAK_POLICIES_NOT_SUPPLIED`; no structure is calculated or drawn. | Volume/structure result card. |

Missing entries, null result payloads, `PARTIAL`, `WARMUP`, `UNAVAILABLE`,
stale quality, and invalid/non-valid quality are visibly distinct. Backend
reason codes and nested point reasons are retained; unavailable values are not
replaced with zero or a browser-derived estimate. These read-only observations
are not signals, recommendations, probabilities, or trading instructions.
# Stored evidence reports

Open `evidence.html` from the workspace or market overview. It reads existing
PERSONAL_SPOT_RESEARCH C-024 schema-2 packages, 20 at a time with explicit
pagination, through the existing local Strategy/Signal API. Exact report links
pin package UUID, schema and digest. Native development uses the existing
loopback API origin; Docker uses its existing authenticated same-origin proxy.
No new service, credential, browser storage, provider collection or deployment
mode is needed.

The additive GET `/api/research/strategy-signals/C-024/{id}/evidence` requires
`schema_version=2` and `content_sha256`. It resolves the exact immutable package
and existing lineage/lifecycle projection, returning `artifact` metadata and
the typed `evidence` package. Existing list/detail responses stay unchanged.
Graphs over 256 nodes or 512 relationships are unavailable, not truncated.
Missing, unsupported and integrity-failed evidence remains explicit.

The page displays all recorded package references, supporting/contradicting
evidence, conflicts/uncertainties, adversarial availability and the complete
stored node/relationship graph. It preserves original reference versions;
the C-021 reference version is a strategy semantic version, not a contract
schema number. Full upstream source payloads and statistical validation are
not exposed by this report. No confidence, win rate or qualification is
inferred. Validity labels are browser-clock display information, not backend
revalidation. There is no background polling, evaluation POST, approval or
execution action. Report reads fail closed and clear prior selected content.

Focused checks:

```sh
python -m pytest -q tests/backend/test_evidence_report_api.py
node --test tests/frontend/evidence-report.test.mjs
node --test tests/frontend/evidence-report.browser.test.mjs
```

The browser check uses the repository's declared Playwright installation. A
local system Chromium can be selected for this focused check through
`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`; the product does not read that setting.

## Recorded research board

Open `signals.html` from the workspace, market overview or evidence page. It
reads existing candidate (C-023v1), NO_TRADE (C-026v2) and signal (C-070v2)
artifact metadata. Record kind and recorded lifecycle projection are separate:
a candidate record can have a later NO_TRADE, expired or superseded projection.
There is no inference from an empty list and no promotion into a trade.

Reads are bounded to 20 records, with explicit state/kind selection, manual
pagination and exact UUID/schema/digest detail links. Source/lifecycle references
are shown as returned by the server. Only returned C-024v2 references link to
the evidence page; a NO_TRADE record need not have an evidence package.
Unsupported WATCH/state, missing reason/as-of/validity and API errors stay
explicit. The current metadata API does not expose asset/timeframe or full
validation metrics, so this page does not invent those details.

Display-time validity hints use the browser clock and an explicit check time.
They never overwrite backend projection state and can become old while the
page stays open. All reads use the existing native loopback or Docker-local
proxy API target, omit credentials and use no-store. There is no polling,
evaluation/provider POST, browser persistence, risk editing, approval,
execution or manual-outcome writing. Returned text is inserted as text only.

Focused tests are `tests/frontend/signal-board.test.mjs` and
`tests/frontend/signal-board.browser.test.mjs` (the latter uses the existing
Playwright/Chromium test setup). These are separate from the #148 evidence
report checks. No new dependency or backend/domain/schema change is needed.
