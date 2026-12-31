"""Command line for the lean Spot strategy research lane.

python -m trading_platform_api.research fetch --start 2019-01-01
python -m trading_platform_api.research run
python -m trading_platform_api.research run --strategy trend-daily-regime \
    --protocol v2 --timeframe 1d
python -m trading_platform_api.research run --strategy range-reversion-4h \
    --protocol v2 --timeframe 4h
python -m trading_platform_api.research tournament --protocol tournament-v1
python -m trading_platform_api.research gold-study --protocol gold-study-v1
python -m trading_platform_api.research intraday-futures --protocol intraday-futures-v1 \
    --margin-tiers research-data/futures/if1-margin-tiers.json --stage development
python -m trading_platform_api.research futures-xs --protocol futures-xs-trend-v1 \
    --margin-tiers research-data/futures/if1-margin-tiers.json --stage development
python -m trading_platform_api.research daily-check
python -m trading_platform_api.research signal-engine
python -m trading_platform_api.research record-verdict research-output/<report>.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from trading_platform_api.research import (
    all_hours_record,
    broad_anatomy_study,
    broad_check_coins,
    broad_confirm,
    broad_counts,
    broad_extra,
    broad_files,
    broad_hand_study,
    broad_sealed,
    broad_study,
    broad_t1_check,
    broad_t1_ideas_study,
    broad_t1_new_years,
    broad_t1_paper_record,
    daily_check,
    design_coin,
    execution_costs,
    execution_counts,
    flow_paper_record,
    hand_paper_record,
    l2_pilot0,
    l2_pilot1,
    l2_read,
    l2_trade_check,
    orderflow0,
    orderflow0_diagnostics,
    orderflow1,
    orderflow23,
    signal_runners,
)
from trading_platform_api.research.candles import (
    APPROVED_SPOT_SYMBOLS,
    CandleDataError,
    parse_candle_csv,
)
from trading_platform_api.research.carry import run_carry_study
from trading_platform_api.research.fetch import (
    DEFAULT_BASE_URL,
    EXCHANGE_SHORT_ALLOWED,
    fetch_klines,
    scan_spot_document,
    write_dataset,
)
from trading_platform_api.research.futures_data import (
    FUTURES_INTERVALS,
    fetch_futures_data,
    keep_stored_funding,
)
from trading_platform_api.research.gold_study import (
    GoldStudyProtocol,
    gold_informational,
    load_paxg,
    run_gold_study,
    to_markdown_gold,
)
from trading_platform_api.research.intraday_futures import (
    build_margin_tiers,
    run_intraday_study,
)
from trading_platform_api.research.report import (
    StudyError,
    run_study,
    to_json,
    to_markdown,
)
from trading_platform_api.research.strategy import RangeReversion4h, TrendDailyRegime
from trading_platform_api.research.tournament import (
    load_tournament_data,
    run_tournament,
    to_markdown_tournament,
)
from trading_platform_api.research.walk_forward import (
    run_walk_forward_study,
    to_markdown_v2,
)

# Only these pre-registered strategy/protocol pairs can be run.
STUDIES = {
    ("ema-trend-atr-stop", "v1"): "4h",
    ("trend-daily-regime", "v2"): "1d",
    ("range-reversion-4h", "v2"): "4h",
}
V2_STRATEGIES = {
    "trend-daily-regime": TrendDailyRegime,
    "range-reversion-4h": RangeReversion4h,
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m trading_platform_api.research")
    commands = parser.add_subparsers(dest="command", required=True)
    symbols = ",".join(APPROVED_SPOT_SYMBOLS)

    fetch = commands.add_parser("fetch", help="Download closed public klines.")
    fetch.add_argument("--symbols", default=symbols)
    fetch.add_argument("--market", choices=("spot", "um-futures"), default="spot")
    fetch.add_argument(
        "--include-mark",
        action="store_true",
        help="Also fetch public 1h mark prices for the approved carry simulation.",
    )
    fetch.add_argument(
        "--perp-only",
        action="store_true",
        help=(
            "um-futures only: fetch the perpetual datasets without the carry "
            "Spot leg and cross-market halt rule (IF1; studies that read no Spot)."
        ),
    )
    fetch.add_argument(
        "--no-premium",
        action="store_true",
        help=(
            "um-futures with --perp-only only: skip the premium-index download and "
            "its checks; every file records premium=skipped (F-VT, #679)."
        ),
    )
    fetch.add_argument(
        "--scan-only",
        action="store_true",
        help="List every data anomaly for each symbol; write nothing.",
    )
    fetch.add_argument(
        "--accept-exchange-short",
        action="store_true",
        help=(
            "Gold Amendment 1 only (PAXGUSDT 4h/1h, with --research-only): accept "
            "candles the exchange closed early, unchanged, if the next candle "
            "opens on schedule."
        ),
    )
    fetch.add_argument("--timeframe", default="4h")
    fetch.add_argument("--start", default="2019-01-01")
    fetch.add_argument("--data", default="research-data", type=Path)
    fetch.add_argument("--base-url", default=DEFAULT_BASE_URL)
    fetch.add_argument(
        "--research-only",
        action="store_true",
        help="Also allow the tournament's research-only symbols (never the UI).",
    )

    tournament = commands.add_parser(
        "tournament", help="Run the pre-registered candidate tournament."
    )
    carry = commands.add_parser(
        "carry", help="Run the pre-registered Futures carry simulation once."
    )
    carry.add_argument("--protocol", required=True, choices=("futures-carry-v1",))
    carry.add_argument("--data", type=Path, default=Path("research-data/futures"))
    carry.add_argument("--out", type=Path, default=Path("research-output/carry"))
    carry.add_argument(
        "--capital",
        type=Decimal,
        required=True,
        help="Total starting USDT per set; split equally across its symbols.",
    )
    carry.add_argument(
        "--margin-tiers",
        type=Path,
        help="Sourced, dated historical margin-tier JSON; missing input yields UNAVAILABLE.",
    )
    intraday = commands.add_parser(
        "intraday-futures",
        help="Run the pre-registered IF1 intraday Futures study once.",
    )
    intraday.add_argument("--protocol", required=True, choices=("intraday-futures-v1",))
    intraday.add_argument(
        "--stage",
        required=True,
        choices=("development", "holdout"),
        help="development first (written once); then holdout (claimed once).",
    )
    intraday.add_argument("--data", type=Path, default=Path("research-data/futures"))
    intraday.add_argument(
        "--out", type=Path, default=Path("research-output/intraday-futures")
    )
    intraday.add_argument(
        "--margin-tiers",
        type=Path,
        required=True,
        help="Sourced tier-1 margin JSON for the 13 perpetuals (carry Amendment 1 rule).",
    )
    xs = commands.add_parser(
        "futures-xs",
        help="Run the pre-registered F-XS cross-sectional Futures study once.",
    )
    xs.add_argument("--protocol", required=True, choices=("futures-xs-trend-v1",))
    xs.add_argument(
        "--stage",
        required=True,
        choices=("development", "holdout"),
        help="development first (written once); then holdout (claimed once).",
    )
    xs.add_argument("--data", type=Path, default=Path("research-data/futures"))
    xs.add_argument("--out", type=Path, default=Path("research-output/futures-xs"))
    xs.add_argument(
        "--margin-tiers",
        type=Path,
        required=True,
        help="The 13-perpetual margin file (if1-margin-tiers; carry Amendment 1).",
    )
    xs.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="This repository checkout (its clean commit is recorded; V2 4A).",
    )
    vt = commands.add_parser(
        "futures-vt",
        help="Run the pre-registered F-VT study: validate (check (a)), development, holdout.",
    )
    vt.add_argument("--protocol", required=True, choices=("futures-vt-trend-v1",))
    vt.add_argument(
        "--stage",
        required=True,
        choices=("validate", "development", "holdout"),
        help="validate (check (a), no result); development (written once); then "
        "holdout (claimed once, only with a passing validate and a qualifying base).",
    )
    vt.add_argument(
        "--margin-tiers",
        type=Path,
        default=None,
        help="Margin file covering BTCUSDT and ETHUSDT (development and holdout).",
    )
    vt.add_argument(
        "--fxs-report",
        type=Path,
        default=None,
        help="The F-XS development report, for the information-only correlation.",
    )
    vt.add_argument(
        "--daily", type=Path, default=Path("research-data/futures/fvt/daily")
    )
    vt.add_argument(
        "--hourly", type=Path, default=Path("research-data/futures/fvt/hourly")
    )
    vt.add_argument("--out", type=Path, default=Path("research-output/futures-vt"))
    vt.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="This repository checkout (its clean commit is recorded; V2 4A).",
    )
    short = commands.add_parser(
        "short-term",
        help="#711 short-term Futures signal quality: sandbox screens, then graduate.",
    )
    short.add_argument(
        "--protocol", required=True, choices=("futures-short-term-quality-v1",)
    )
    short.add_argument(
        "--stage",
        required=True,
        choices=("sandbox", "graduate", "sealed"),
        help="sandbox: screen the named ideas on 2021-2023 only (up to 12 in all); "
        "graduate: apply the selection rule once and write the graduation record; "
        "sealed: test the graduate once on 2024-01-01 -> 2026-12-04 (claimed once).",
    )
    short.add_argument(
        "--data", type=Path, default=Path("research-data/futures/short-term")
    )
    short.add_argument("--ideas", type=Path, help="The named idea file (sandbox).")
    short.add_argument("--margin-tiers", type=Path, help="IF1's margin file (sandbox).")
    short.add_argument("--out", type=Path, default=Path("research-output/short-term"))
    short.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="This repository checkout (its clean commit is recorded; V2 4A).",
    )
    tiers = commands.add_parser(
        "if1-margin-tiers",
        help="Write the IF1 margin file from the carry file and the 8 perps' tier 1.",
    )
    tiers.add_argument(
        "--carry-margin-tiers",
        type=Path,
        default=Path("research-data/futures/margin-tiers.json"),
    )
    tiers.add_argument(
        "--research-perp-tiers",
        type=Path,
        default=Path("docs/research/data/if1-research-perp-tier1.json"),
    )
    tiers.add_argument(
        "--out", type=Path, default=Path("research-data/futures/if1-margin-tiers.json")
    )
    tiers.add_argument(
        "--effective-from",
        default=None,
        help="Optional YYYY-MM-DD before 2020-06-01: same values, earlier start (F-VT).",
    )
    gold = commands.add_parser(
        "gold-study", help="Run the pre-registered gold study (EX3) once."
    )
    gold.add_argument("--protocol", required=True)
    gold.add_argument(
        "--paxg-4h", default="research-data/gold/PAXGUSDT_4h.csv", type=Path
    )
    gold.add_argument(
        "--paxg-1h", default="research-data/gold/PAXGUSDT_1h.csv", type=Path
    )
    gold.add_argument("--futures-root", default="research-data/gold", type=Path)
    gold.add_argument("--out", default="research-output/gold", type=Path)
    tournament.add_argument("--protocol", required=True)
    tournament.add_argument("--data", default="research-data", type=Path)
    tournament.add_argument("--early-data", default="research-data/early", type=Path)
    tournament.add_argument("--out", default="research-output", type=Path)

    run = commands.add_parser("run", help="Run the pre-registered study.")
    run.add_argument("--symbols", default=symbols)
    run.add_argument("--strategy", default="ema-trend-atr-stop")
    run.add_argument("--protocol", default="v1")
    run.add_argument("--timeframe", default=None)
    run.add_argument("--data", default="research-data", type=Path)
    run.add_argument("--out", default="research-output", type=Path)

    check = commands.add_parser(
        "daily-check", help="Refresh and verify the local stack (read/refresh only)."
    )
    check.add_argument("--base-url", default=daily_check.DEFAULT_BASE_URL)
    check.add_argument("--out", default="research-output", type=Path)
    check.add_argument(
        "--xau-data",
        default=Path("research-data/xau-forward"),
        type=Path,
        help="Folder for the validated XAUUSDT R1 forward files (um-futures/ inside).",
    )
    check.add_argument(
        "--desk-futures-data",
        default=Path("research-data/futures"),
        type=Path,
        help="The desk's Futures research folder (um-futures/ inside), refreshed "
        "at 1h/4h/1d from each stored file's start (#675).",
    )
    check.add_argument(
        "--events-data",
        default=Path("research-data/events"),
        type=Path,
        help="Forward event-reaction log and captured Binance announcements "
        "(#516; the API reads it through its research-data mount).",
    )
    check.add_argument(
        "--xau-margin-tiers",
        default=Path("docs/research/data/xau-margin-tiers.json"),
        type=Path,
        help="Sourced XAUUSDT maintenance-margin file (carry-study format; "
        "owner-supplied values, owner-answer:xau-r1-tracker).",
    )
    check.add_argument(
        "--vt-record-data",
        default=Path("research-data/vt-ema-paper-record"),
        type=Path,
        help="Folder for the vt-ema-paper-record-v1 files (um-futures/ inside; "
        "the API reads it through its research-data mount).",
    )
    check.add_argument(
        "--vt-margin-tiers",
        default=Path("research-data/futures/if1-margin-tiers.json"),
        type=Path,
        help="The margin file F-VT used (if1-margin-tiers, carry-study format); "
        "copied next to the record's files.",
    )
    check.add_argument(
        "--hand-record-data",
        default=Path("research-data/hand-paper-record"),
        type=Path,
        help="Folder of hand-paper-record-v1 (freeze.json from hand-record-freeze; "
        "um-futures/ inside); the check runs only once freeze.json exists.",
    )
    check.add_argument(
        "--t1-paper-data",
        default=None,
        type=Path,
        help="Folder of t1-10-against-30-paper-v1, in its own checkout (freeze.json "
        "inside). Only its status file is read. Not given: no line.",
    )
    check.add_argument(
        "--order-flow-data",
        default=Path("research-data/order-flow-paper-v1"),
        type=Path,
        help="Folder of order-flow-paper-v1; one line, only once start.json exists.",
    )
    check.add_argument(
        "--all-hours-data",
        default=Path("research-data/all-hours-paper-record-v1"),
        type=Path,
        help="Folder of all-hours-paper-record-v1; one line, only once start.json "
        "exists. Only its status file is read.",
    )

    check.add_argument(
        "--backup-dir",
        default=None,
        type=Path,
        help="Backup root of the nightly database backup (daily/YYYY/MM/DD/ inside); "
        "only names and sizes are read. Needs --backup-log.",
    )
    check.add_argument(
        "--backup-log",
        default=None,
        type=Path,
        help="Log of the nightly backup, one line per attempt with status= and exit=.",
    )
    check.add_argument(
        "--records-log",
        default=None,
        type=Path,
        help="The own log of the nightly record files backup (record-files/ in "
        "--backup-dir), in the same form.",
    )
    check.add_argument(
        "--recorder-dest",
        default=None,
        type=Path,
        help="Where recorder-pull puts OF5 summaries (default: "
        "<TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR or research-data>/recorder, "
        "the folder the desk API reads); the pull runs only when "
        "RECORDER_SSH_HOST/USER/KEY are set (environment or .env) (#699).",
    )

    reducer = commands.add_parser(
        "orderflow-reduce",
        help="Track A part 1: reduce Binance aggTrades day files (futures-orderflow-a-v1).",
    )
    reducer.add_argument(
        "--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,BNBUSDT,DOGEUSDT"
    )
    reducer.add_argument("--start", default="2020-12-31")
    reducer.add_argument("--end", default="2023-12-31", help="Inclusive UTC day")
    reducer.add_argument(
        "--data-dir", type=Path, default=None, help="Default: $ORDERFLOW_A_DATA_DIR"
    )
    reducer.add_argument(
        "--klines-root",
        type=Path,
        default=Path("research-data/recorder-ticks"),
        help="E11a folder with um-futures/<SYMBOL>_klines_1d.csv (previous closes)",
    )
    reducer.add_argument("--graduation-record", type=Path, default=None)
    reducer.add_argument("--graduation-sha256", default=None)
    storage = commands.add_parser(
        "orderflow-storage", help="Track A: reduced bytes per coin-day, from the files."
    )
    storage.add_argument("--data-dir", type=Path, default=None)
    sweep_fetch = commands.add_parser(
        "sweep-fetch",
        help="futures-sweep-reclaim-v1 step 1: fetch and validate BTC/ETH USD-M 1m"
        " klines, 2020-12 to 2023-12 (public archive; no 2024+ month).",
    )
    sweep_fetch.add_argument(
        "--data", type=Path, default=Path("research-data/futures/sweep-1m")
    )
    sweep_fetch.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    sweep_count = commands.add_parser(
        "sweep-count",
        help="futures-sweep-reclaim-v1 step 1: counts only (A, B events; C fills)"
        " per year and coin; no returns, no outcomes.",
    )
    sweep_count.add_argument(
        "--data", type=Path, default=Path("research-data/futures/sweep-1m")
    )
    sweep_count.add_argument(
        "--footprints", type=Path, default=None, help="Default: $ORDERFLOW_A_DATA_DIR"
    )
    sweep_count.add_argument(
        "--out", type=Path, default=Path("research-output/sweep-reclaim")
    )
    lfa_count = commands.add_parser(
        "lfa-count",
        help="futures-level-failed-aggression-v1 step 1: counts only (levels,"
        " touches, aggression bars, entries, B0 events); no returns, no outcomes.",
    )
    lfa_count.add_argument(
        "--data", type=Path, default=Path("research-data/futures/sweep-1m")
    )
    lfa_count.add_argument(
        "--footprints", type=Path, default=None, help="Default: $ORDERFLOW_A_DATA_DIR"
    )
    lfa_count.add_argument(
        "--out", type=Path, default=Path("research-output/level-failed-aggression")
    )
    signal_targets = commands.add_parser(
        "signal-targets",
        help="practice-signal-targets-v1: nearer-target rules A, B, C against v1"
        " on v1's own signal list (fetch, counts, bands, development, freeze, sealed).",
    )
    signal_targets.add_argument(
        "--stage",
        required=True,
        choices=("fetch", "counts", "bands", "development", "freeze", "sealed"),
    )
    signal_targets.add_argument(
        "--data", type=Path, default=Path("research-data/signal-targets")
    )
    signal_targets.add_argument(
        "--out", type=Path, default=Path("research-output/signal-targets")
    )
    signal_targets.add_argument(
        "--freeze-sha256",
        default="",
        help="sealed: the sha256 the freeze stage printed and that was posted on #516",
    )
    fear_greed = commands.add_parser(
        "fear-greed",
        help="practice-signal-feargreed-v1: v1's results at Fear & Greed extremes"
        " (poll, history, revisions, counts, development, sealed, own-record).",
    )
    fear_greed.add_argument(
        "--stage",
        required=True,
        choices=(
            "poll",
            "history",
            "revisions",
            "counts",
            "development",
            "sealed",
            "own-record",
        ),
    )
    fear_greed.add_argument(
        "--data", type=Path, default=Path("research-data/fear-greed")
    )
    fear_greed.add_argument(
        "--out", type=Path, default=Path("research-output/fear-greed")
    )
    fear_greed.add_argument(
        "--targets-out",
        type=Path,
        default=Path("research-output/signal-targets"),
        help="the practice-signal-targets-v1 output folder (its v1 results)",
    )
    fear_greed.add_argument(
        "--no-web-archive",
        action="store_true",
        help="revisions: use only the dated copies already in <data>/copies",
    )
    sweep_develop = commands.add_parser(
        "sweep-develop",
        help="futures-sweep-reclaim-v1 step 2: the development run of A, B and C"
        " (2021-01-01 to 2023-12-31; once; no 2024+ row).",
    )
    sweep_develop.add_argument(
        "--data", type=Path, default=Path("research-data/futures/sweep-1m")
    )
    sweep_develop.add_argument(
        "--footprints", type=Path, default=None, help="Default: $ORDERFLOW_A_DATA_DIR"
    )
    sweep_develop.add_argument(
        "--inputs",
        type=Path,
        default=Path("research-output/orderflow-a/sandbox-inputs"),
        help="Cut copies (no 2024 row) with um-futures/<SYM>_mark_1h.csv and funding",
    )
    sweep_develop.add_argument(
        "--margin-tiers",
        type=Path,
        default=Path("research-data/futures/if1-margin-tiers.json"),
    )
    sweep_develop.add_argument(
        "--counts",
        type=Path,
        default=Path("research-output/sweep-reclaim/counts-2223fd10a260f1a0.json"),
    )
    sweep_develop.add_argument(
        "--out", type=Path, default=Path("research-output/sweep-reclaim")
    )
    gate = commands.add_parser(
        "orderflow-gate",
        help="Track A: re-reduce the fixed sample days and require identical sha256.",
    )
    gate.add_argument("--data-dir", type=Path, default=None)
    screen = commands.add_parser(
        "orderflow-screen",
        help="Track A part 2: sandbox screens (2021-2023 only), then graduate.",
    )
    screen.add_argument(
        "--stage",
        required=True,
        choices=("sandbox", "graduate", "diagnose-absorption"),
        help="sandbox: gate, identity check, then screen the named ideas (12 in "
        "all); graduate: apply the selection rule once and write the record; "
        "diagnose-absorption: the read-only absorption diagnostic (not an idea).",
    )
    screen.add_argument(
        "--data",
        type=Path,
        default=Path("research-data/futures"),
        help="IF1's validated data folder (um-futures/ 1h klines, mark, funding)",
    )
    screen.add_argument(
        "--ideas",
        type=Path,
        default=Path("docs/research/data/orderflow-a-ideas-1.json"),
        help="The named idea file (default: the first run, six features at base)",
    )
    screen.add_argument("--margin-tiers", type=Path, help="IF1's margin file.")
    screen.add_argument(
        "--if1-report",
        type=Path,
        default=Path("research-output/intraday-futures/intraday-futures-v1.json"),
    )
    screen.add_argument(
        "--data-dir", type=Path, default=None, help="Default: $ORDERFLOW_A_DATA_DIR"
    )
    screen.add_argument("--out", type=Path, default=Path("research-output/orderflow-a"))
    screen.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="This repository checkout (its clean commit is recorded; V2 4A).",
    )

    crowded = commands.add_parser(
        "crowded-positioning",
        help="futures-crowded-positioning-v1: universe, counts, development run.",
    )
    crowded.add_argument(
        "--stage", required=True, choices=("universe", "counts", "development")
    )
    crowded.add_argument(
        "--counts",
        type=Path,
        default=None,
        help="development: the step-1 counts JSON (default: in <out>)",
    )
    crowded.add_argument(
        "--margin-tiers",
        type=Path,
        default=Path("docs/research/data/if1-research-perp-tier1.json"),
        help="development: recorded tier-1 maintenance rates (others use 2.5%%)",
    )
    crowded.add_argument(
        "--out", type=Path, default=Path("research-output/crowded-positioning")
    )
    crowded.add_argument(
        "--universe",
        type=Path,
        default=None,
        help="counts: the universe JSON (default: <out>/crowded-positioning-universe.json)",
    )

    ofi_reduce = commands.add_parser(
        "ofi-l1-reduce",
        help="futures-ofi-l1-v1: reduce bookTicker days and fetch 1m klines, one raw"
        " day at a time (development window only; never a 2024 day).",
    )
    ofi_reduce.add_argument(
        "--data", type=Path, default=Path("research-data/futures/ofi-l1")
    )
    ofi_reduce.add_argument("--coins", default="BTCUSDT,ETHUSDT")
    ofi_reduce.add_argument("--start", default="2023-05-16")
    ofi_reduce.add_argument("--end", default="2023-12-31", help="Inclusive UTC day")
    ofi_study = commands.add_parser(
        "ofi-l1",
        help="futures-ofi-l1-v1: develop (calibration + development), freeze, or"
        " sealed (once, with the posted freeze record).",
    )
    ofi_study.add_argument(
        "--stage", required=True, choices=("develop", "freeze", "sealed")
    )
    ofi_study.add_argument(
        "--data", type=Path, default=Path("research-data/futures/ofi-l1")
    )
    ofi_study.add_argument("--out", type=Path, default=Path("research-output/ofi-l1"))
    ofi_study.add_argument("--report", type=Path, help="freeze: the develop report")
    ofi_study.add_argument(
        "--freeze-record", type=Path, help="sealed: <out>/freeze-record.json"
    )
    ofi_study.add_argument("--freeze-sha256", help="sealed: the sha256 posted on #516")

    orderflow0.add_command(commands)
    orderflow0_diagnostics.add_command(commands)
    orderflow1.add_command(commands)
    orderflow23.add_command(commands)
    signal_runners.add_command(commands)
    design_coin.add_command(commands)
    execution_counts.add_command(commands)
    execution_costs.add_command(commands)
    l2_pilot0.add_command(commands)
    l2_pilot1.add_command(commands)
    l2_read.add_command(commands)
    l2_trade_check.add_command(commands)
    broad_files.add_command(commands)
    broad_study.add_command(commands)
    broad_sealed.add_command(commands)
    broad_confirm.add_command(commands)
    broad_hand_study.add_command(commands)
    broad_check_coins.add_command(commands)
    broad_t1_check.add_command(commands)
    broad_t1_ideas_study.add_command(commands)
    broad_anatomy_study.add_command(commands)
    broad_t1_new_years.add_command(commands)
    broad_t1_paper_record.add_command(commands)
    flow_paper_record.add_command(commands)
    all_hours_record.add_command(commands)
    hand_paper_record.add_command(commands)
    broad_extra.add_command(commands)
    broad_counts.add_command(commands)

    puller = commands.add_parser(
        "recorder-pull",
        help="Copy verified OF5 recorder summaries from the server over SSH (#699).",
    )
    puller.add_argument(
        "--dest",
        default=None,
        type=Path,
        help="Default: <TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR or "
        "research-data>/recorder, the folder the desk API reads.",
    )
    puller.add_argument("--host", default=None, help="Default: RECORDER_SSH_HOST")
    puller.add_argument("--user", default=None, help="Default: RECORDER_SSH_USER")
    puller.add_argument("--key", default=None, help="Default: RECORDER_SSH_KEY")
    puller.add_argument(
        "--remote-dir", default=None, help="Default: RECORDER_REMOTE_DIR"
    )
    puller.add_argument("--env-file", default=Path(".env"), type=Path)
    puller.add_argument(
        "--archive-dir",
        default=None,
        type=Path,
        help="Also archive finished raw days here (default: "
        "RECORDER_RAW_ARCHIVE_DIR, environment or .env; unset = no archive).",
    )

    engine = commands.add_parser(
        "signal-engine",
        help="Run the signal engine once through the local API (SIMULATED records).",
    )
    engine.add_argument("--base-url", default=daily_check.DEFAULT_BASE_URL)

    commands.add_parser(
        "notify-test",
        help=(
            "Send one Telegram test message with the TELEGRAM_* settings (#690); "
            "prints SENT or NOT_SENT with a reason, never the token."
        ),
    )

    verdict = commands.add_parser(
        "record-verdict",
        help=(
            "Import one study report (protocol v2, funding-carry-8h v1, "
            "gold-study v1, the tournament or futures-xs-trend v1) into the "
            "local API (append-only)."
        ),
    )
    verdict.add_argument("report", type=Path)
    verdict.add_argument("--base-url", default=daily_check.DEFAULT_BASE_URL)
    return parser


def record_verdict(
    report: Path,
    *,
    base_url: str,
    transport: daily_check.Transport = daily_check.urllib_transport,
) -> int:
    """POST the exact report bytes; the API checks digests and stores them."""
    try:
        body = report.read_bytes()
    except OSError as exc:
        print(f"Verdict not recorded (fail closed): {exc}", file=sys.stderr)
        return 2
    base = base_url.rstrip("/")
    parts = urlsplit(base)
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": f"{parts.scheme}://{parts.netloc}",
    }
    try:
        status, payload = transport(
            "POST", f"{base}/api/research/forward/verdicts", headers, body
        )
    except OSError as exc:
        print(f"Verdict not recorded: API unreachable: {exc}", file=sys.stderr)
        return 1
    try:
        result = json.loads(payload)
    except ValueError:
        result = {}
    if status != 200 or not isinstance(result, dict):
        detail = result.get("detail") or result.get("code") if result else None
        print(f"Verdict not recorded: HTTP {status} {detail or ''}", file=sys.stderr)
        return 1
    if result.get("schema_version") in ("2", "4"):  # protocol / V2 (F-XS)
        for item in result.get("candidates") or ():
            print(
                f"Recorded {result.get('protocol_id')} v{result.get('protocol_version')}"
                f" {item.get('candidate_id')} {item.get('strategy_id')}: "
                f"{item.get('status')} (report sha256 {result.get('report_sha256')})"
            )
        return 0
    print(
        f"Recorded {result.get('strategy_id')} v{result.get('strategy_version')}: "
        f"{result.get('verdict_status')} (report sha256 {result.get('report_sha256')})"
    )
    return 0


def run_tournament_command(args: argparse.Namespace) -> int:
    if args.protocol != "tournament-v1":
        print(
            f"Tournament not run (fail closed): protocol {args.protocol} is not "
            "pre-registered; use tournament-v1.",
            file=sys.stderr,
        )
        return 2
    try:
        data = load_tournament_data(args.data, args.early_data)
        report = run_tournament(data)
    except StudyError as exc:
        print(f"Tournament not run (fail closed): {exc}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path = args.out / f"spot-candidate-tournament-v1-1d-{stamp}.json"
    md_path = json_path.with_suffix(".md")
    json_path.write_text(to_json(report), encoding="utf-8")
    md_path.write_text(to_markdown_tournament(report), encoding="utf-8")
    for row in report["candidates"]:
        print(
            f"{row['candidate_id']} {row['strategy']['strategy_id']}: "
            f"{row['verdict']['status']} (gold {row['gold_verdict']['status']})"
        )
    print(report["summary"]["conclusion"])
    print(f"wrote {json_path}\nwrote {md_path}")
    return 0


def run_gold_study_command(args: argparse.Namespace) -> int:
    if args.protocol != "gold-study-v1":
        print(
            f"Gold study not run (fail closed): protocol {args.protocol} is not "
            "pre-registered; use gold-study-v1.",
            file=sys.stderr,
        )
        return 2
    protocol = GoldStudyProtocol()
    try:
        paxg = load_paxg(args.paxg_4h, protocol)
    except StudyError as exc:
        print(f"Gold study not run (fail closed): {exc}", file=sys.stderr)
        return 2
    informational = gold_informational(args.futures_root, args.paxg_1h, protocol)
    report = run_gold_study(paxg, informational=informational, protocol=protocol)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path = args.out / f"gold-study-v1-4h-{stamp}.json"
    md_path = json_path.with_suffix(".md")
    json_path.write_text(to_json(report), encoding="utf-8")
    md_path.write_text(to_markdown_gold(report), encoding="utf-8")
    for row in report["candidates"]:
        print(
            f"{row['candidate_id']} {row['strategy']['strategy_id']}: "
            f"{row['verdict']['status']}"
        )
    print(report["summary"]["conclusion"])
    print(f"wrote {json_path}\nwrote {md_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "carry":
        try:
            report = run_carry_study(
                args.data, args.out, args.capital, args.margin_tiers
            )
        except (OSError, ValueError) as exc:
            print(f"Carry not run (fail closed): {exc}", file=sys.stderr)
            return 2
        print(
            f"Carry: {report['verdict']['status']}; wrote {args.out / 'futures-carry-v1.json'} and Markdown"
        )
        return 0
    if args.command == "if1-margin-tiers":
        try:
            margin_file = build_margin_tiers(
                args.carry_margin_tiers,
                args.research_perp_tiers,
                args.out,
                effective_from=args.effective_from,
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"IF1 margin file not written (fail closed): {exc}", file=sys.stderr)
            return 2
        combined = margin_file["provenance"]["combined"]
        print(
            f"wrote {args.out}: tier-1 rate {combined['maintenance_rate']},"
            f" cap {combined['notional_cap']} USDT for all 13 symbols"
        )
        return 0
    if args.command == "intraday-futures":
        try:
            report = run_intraday_study(
                args.data, args.out, args.margin_tiers, stage=args.stage
            )
        except (OSError, ValueError, KeyError) as exc:
            print(f"IF1 not run or stopped (fail closed): {exc}", file=sys.stderr)
            return 2
        if report["preflight_problems"]:
            print("IF1 not evaluated (fail closed): input preflight failed:")
            for problem in report["preflight_problems"]:
                print(f"  - {problem}")
            return 1
        if args.stage == "development":
            print("IF1 development written; review it, then run --stage holdout once.")
        for test_id, item in report["verdicts"].items():
            print(f"IF1 {test_id}: {item['verdict']}")
        print(f"wrote {args.out / 'intraday-futures-v1.json'} and Markdown")
        return 0
    if args.command == "futures-xs":
        from trading_platform_api.research.provenance import ProvenanceError
        from trading_platform_api.research.trial_ledger import LedgerError
        from trading_platform_api.research.xs_study import run_xs_study

        try:
            report = run_xs_study(
                args.data, args.out, args.margin_tiers, repo=args.repo, stage=args.stage
            )
        except (StudyError, ProvenanceError, LedgerError) as exc:
            print(f"F-XS not run or stopped (fail closed): {exc}", file=sys.stderr)
            return 1
        print(
            f"F-XS trial ledger N = {report['provenance']['ledger_n']}; deflated-"
            f"Sharpe N used = {report['deflated_sharpe_trials']} (ledger + F-XS's 3)"
        )
        if args.stage == "development":
            print("F-XS development written; review it, then run --stage holdout once.")
        for candidate_id, item in report["verdicts"].items():
            print(f"F-XS {candidate_id}: {item['status']} ({item['reason']})")
        print(f"wrote {args.out / 'futures-xs-trend-v1.json'} and Markdown")
        return 0
    if args.command == "short-term":
        return run_short_term_command(args)
    if args.command == "futures-vt":
        from trading_platform_api.research.provenance import ProvenanceError
        from trading_platform_api.research.vt_study import VALIDATE_NAME, run_validate

        if args.stage != "validate":
            from trading_platform_api.research.trial_ledger import LedgerError
            from trading_platform_api.research.vt_study import run_vt_study

            if args.margin_tiers is None:
                print("--margin-tiers is required for this stage.", file=sys.stderr)
                return 2
            try:
                report = run_vt_study(
                    args.daily,
                    args.hourly,
                    args.out,
                    args.margin_tiers,
                    repo=args.repo,
                    stage=args.stage,
                    fxs_report=args.fxs_report,
                )
            except (StudyError, ProvenanceError, LedgerError) as exc:
                print(f"F-VT not run or stopped (fail closed): {exc}", file=sys.stderr)
                return 1
            print(
                f"F-VT trial ledger N = {report['provenance']['ledger_n']}; trials used"
                f" = {report['deflated_sharpe_trials']} (ledger + F-VT's 4)"
            )
            print(f"F-VT holdout: {report['holdout'].get('status', 'RUN')}")
            for candidate_id, item in report["verdicts"].items():
                print(f"F-VT {candidate_id}: {item['status']} ({item['reason']})")
            print(f"wrote {args.out / 'futures-vt-trend-v1.json'} and Markdown")
            return 0
        try:
            record = run_validate(args.daily, args.hourly, args.out, repo=args.repo)
        except (StudyError, ProvenanceError) as exc:
            print(f"F-VT validate FAILED (fail closed): {exc}", file=sys.stderr)
            return 1
        print(
            f"F-VT validate PASS at commit {record['code_commit']}: "
            f"{len(record['inputs'])} files checked, no result computed"
        )
        print(f"wrote {args.out / VALIDATE_NAME}; post the outcome on #516 (check (a))")
        return 0
    if args.command == "notify-test":
        import asyncio
        import os

        from trading_platform_api.notifications import (
            TelegramTransport,
            send_test_message,
            telegram_config,
        )

        config, reason = telegram_config(os.environ)
        if config is None:
            print(f"NOT_SENT {reason}")
            return 2
        result = asyncio.run(send_test_message(config, TelegramTransport(config)))
        print(result)
        return 0 if result == "SENT" else 1
    if args.command == "record-verdict":
        return record_verdict(args.report, base_url=args.base_url)
    if args.command == "signal-engine":
        base = args.base_url.rstrip("/")
        parts = urlsplit(base)
        results = daily_check.signal_engine_checks(
            base, f"{parts.scheme}://{parts.netloc}", daily_check.urllib_transport
        )
        for item in results:
            print(f"{'READY' if item.ready else 'PROBLEM'} {item.name}: {item.detail}")
        return 0 if all(item.ready for item in results) else 1
    if args.command == "orderflow-step0":
        return orderflow0.run_command(args)
    if args.command == "orderflow-step0-diagnostics":
        return orderflow0_diagnostics.run_command(args)
    if args.command == "orderflow-step1":
        return orderflow1.run_command(args)
    if args.command == "orderflow-step23":
        return orderflow23.run_command(args)
    if args.command == "signal-runners":
        return signal_runners.run_command(args)
    if args.command == "design-coin":
        return design_coin.run_command(args)
    if args.command == "execution-counts":
        return execution_counts.run_command(args)
    if args.command == "execution-costs":
        return execution_costs.run_command(args)
    if args.command == "l2-pilot-stage0":
        return l2_pilot0.run_command(args)
    if args.command == "l2-pilot-stage1":
        return l2_pilot1.run_command(args)
    if args.command == "l2-pilot-read":
        return l2_read.run_command(args)
    if args.command == "l2-pilot-trade-check":
        return l2_trade_check.run_command(args)
    if args.command == "broad-files":
        return broad_files.run_command(args)
    if args.command == "broad-f2-count":
        return broad_counts.run_command(args)
    if args.command == "broad-extra":
        return broad_extra.run_command(args)
    if args.command == "hand-table":
        return broad_hand_study.run_command(args)
    if args.command == "check-coins-read":
        return broad_check_coins.run_command(args)
    if args.command == "t1-check-coins-read":
        return broad_t1_check.run_command(args)
    if args.command == "t1-ideas-old-years":
        return broad_t1_ideas_study.run_command(args)
    if args.command == "trade-anatomy":
        return broad_anatomy_study.run_command(args)
    if args.command == "t1-new-years":
        return broad_t1_new_years.run_command(args)
    if args.command == "t1-paper":
        return broad_t1_paper_record.run_command(args)
    if args.command == "order-flow-paper":
        return flow_paper_record.run_command(args)
    if args.command == "all-hours-paper":
        return all_hours_record.run_command(args)
    if args.command == "confirmation-study":
        return broad_confirm.run_command(args)
    if args.command == "broad-sealed":
        return broad_sealed.run_command(args)
    if args.command == "broad-study":
        return broad_study.run_command(args)
    if args.command == "hand-record-freeze":
        return hand_paper_record.run_command(args)
    if args.command == "recorder-pull":
        return run_recorder_pull_command(args)
    if args.command == "crowded-positioning":
        return run_crowded_positioning_command(args)
    if args.command in ("ofi-l1-reduce", "ofi-l1"):
        return run_ofi_l1_command(args)
    if args.command == "orderflow-reduce":
        return run_orderflow_reduce_command(args)
    if args.command == "orderflow-gate":
        from trading_platform_api.research.orderflow_reduce import (
            ReduceError,
            consistency_gate,
            data_dir,
        )

        try:
            print(json.dumps(consistency_gate(data_dir(args.data_dir)), indent=2))
        except ReduceError as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "orderflow-screen":
        return run_orderflow_screen_command(args)
    if args.command in ("sweep-fetch", "sweep-count"):
        return run_sweep_command(args)
    if args.command == "sweep-develop":
        return run_sweep_develop_command(args)
    if args.command == "lfa-count":
        return run_lfa_count_command(args)
    if args.command == "signal-targets":
        return run_signal_targets_command(args)
    if args.command == "fear-greed":
        return run_fear_greed_command(args)
    if args.command == "orderflow-storage":
        from trading_platform_api.research.orderflow_reduce import (
            ReduceError,
            data_dir,
            storage_report,
        )

        try:
            print(json.dumps(storage_report(data_dir(args.data_dir)), indent=2))
        except ReduceError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.command == "daily-check":
        generated_at = datetime.now(UTC)
        from trading_platform_api.recorder.archive import archive_dir
        from trading_platform_api.recorder.pull import (
            SshTransport,
            default_dest,
            load_config,
        )

        pull_config = load_config()
        recorder_dest = args.recorder_dest or default_dest()
        raw_archive = archive_dir()
        recorder_pull = (
            None
            if pull_config is None
            else lambda: daily_check.recorder_pull_check(
                recorder_dest, SshTransport(pull_config)
            )
        )
        results = daily_check.run_daily_check(
            base_url=args.base_url,
            xau_data=args.xau_data,
            xau_margin_tiers=args.xau_margin_tiers,
            desk_futures=args.desk_futures_data,
            events_data=args.events_data,
            vt_record_data=args.vt_record_data,
            vt_margin_tiers=args.vt_margin_tiers,
            hand_record_data=args.hand_record_data,
            t1_paper_data=args.t1_paper_data,
            order_flow_data=args.order_flow_data,
            all_hours_data=args.all_hours_data,
            recorder_pull=recorder_pull,
            recorder_archive=(
                None
                if pull_config is None or raw_archive is None
                else lambda: daily_check.recorder_archive_check(
                    raw_archive, SshTransport(pull_config)
                )
            ),
            backup=lambda: daily_check.backup_check(
                args.backup_dir, args.backup_log, datetime.now(UTC)
            ),
            record_files=lambda: daily_check.record_files_check(
                args.backup_dir, args.records_log, datetime.now(UTC)
            ),
        )
        path = daily_check.write_report(
            results, out=args.out, generated_at=generated_at, base_url=args.base_url
        )
        problems = [item for item in results if not item.ready]
        print(f"Daily check: {'PROBLEM' if problems else 'READY'}")
        for item in problems:
            print(f"  - PROBLEM {item.name}: {item.detail}")
        print(f"wrote {path}")
        return 1 if problems else 0
    if args.command == "tournament":
        return run_tournament_command(args)
    if args.command == "gold-study":
        return run_gold_study_command(args)
    chosen = [item.strip() for item in args.symbols.split(",") if item.strip()]
    if args.command == "fetch":
        start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
        if args.market == "um-futures":
            supplied_start = datetime.fromisoformat(args.start)
            start = (
                supplied_start.replace(tzinfo=UTC)
                if supplied_start.tzinfo is None
                else supplied_start.astimezone(UTC)
            )
            if not chosen:
                print("Futures research requires at least one symbol.", file=sys.stderr)
                return 2
            if args.accept_exchange_short:
                print(
                    "--accept-exchange-short is for Spot gold-study fetches only.",
                    file=sys.stderr,
                )
                return 2
            if (
                args.timeframe not in FUTURES_INTERVALS
                or args.base_url != DEFAULT_BASE_URL
            ):
                print(
                    "Futures research requires --timeframe in "
                    f"{', '.join(FUTURES_INTERVALS)} and fixed public endpoints.",
                    file=sys.stderr,
                )
                return 2
            if args.no_premium and not args.perp_only:
                print("--no-premium requires --perp-only.", file=sys.stderr)
                return 2
            if args.no_premium:
                print(
                    "premium index skipped (--no-premium); files record premium=skipped"
                )
            failed = 0
            now = datetime.now(UTC)
            if args.scan_only:
                for symbol in chosen:
                    findings: list[str] = []
                    try:
                        fetch_futures_data(
                            symbol=symbol,
                            start=start,
                            now=now,
                            include_mark=args.include_mark,
                            scan=findings,
                            interval=args.timeframe,
                            perp_only=args.perp_only,
                            no_premium=args.no_premium,
                        )
                    except (CandleDataError, ValueError, httpx.HTTPError) as exc:
                        findings.append(f"WOULD FAIL: download error: {exc}")
                    blocked = [f for f in findings if f.startswith("WOULD FAIL")]
                    failed += bool(blocked)
                    for finding in findings:
                        print(f"SCAN {finding}")
                    print(
                        f"RESULT {symbol}: "
                        + ("would FAIL closed" if blocked else "would be accepted")
                        + f" ({len(findings)} finding(s)); nothing written"
                    )
                return 1 if failed else 0
            for symbol in chosen:
                try:
                    documents = fetch_futures_data(
                        symbol=symbol,
                        start=start,
                        now=now,
                        include_mark=args.include_mark,
                        interval=args.timeframe,
                        perp_only=args.perp_only,
                        no_premium=args.no_premium,
                    )
                except (CandleDataError, ValueError, httpx.HTTPError) as exc:
                    failed += 1
                    print(
                        f"{symbol} {now.isoformat()} not written (fail closed): {exc}",
                        file=sys.stderr,
                    )
                    continue
                directory = args.data / "um-futures"
                # The funding interval is the one recorded in the file's
                # provenance (EX2: as Binance reports it).
                paths = {
                    dataset: directory / f"{symbol}_{dataset}_"
                    f"{document.split(' interval=', 1)[1].split()[0]}.csv"
                    for dataset, document in documents.items()
                    if dataset != "spot"
                }
                try:
                    # #671: decided before any file of this symbol is written.
                    keep = "funding" in documents and keep_stored_funding(
                        paths["funding"], documents["funding"]
                    )
                except CandleDataError as exc:
                    failed += 1
                    print(
                        f"{symbol} {now.isoformat()} not written (fail closed): {exc}",
                        file=sys.stderr,
                    )
                    continue
                for dataset, document in documents.items():
                    if dataset == "spot":
                        path = write_dataset(document, args.data / "spot", symbol, "1h")
                    elif dataset == "funding" and keep:
                        print(
                            f"kept {paths[dataset]} (it already holds every "
                            "settlement of this fetch, and more)"
                        )
                        continue
                    else:
                        directory.mkdir(parents=True, exist_ok=True)
                        path = paths[dataset]
                        path.write_text(document, encoding="utf-8", newline="\n")
                    print(f"wrote {path}")
            return 1 if failed else 0
        if args.include_mark:
            print("--include-mark requires --market um-futures.", file=sys.stderr)
            return 2
        if args.perp_only:
            print("--perp-only requires --market um-futures.", file=sys.stderr)
            return 2
        if args.no_premium:
            print(
                "--no-premium requires --market um-futures --perp-only.",
                file=sys.stderr,
            )
            return 2
        short = args.accept_exchange_short
        if short and not (
            args.research_only
            and chosen
            and all((s, args.timeframe) in EXCHANGE_SHORT_ALLOWED for s in chosen)
        ):
            print(
                "--accept-exchange-short is only for the gold-study fetches: "
                "--research-only --symbols PAXGUSDT --timeframe 4h or 1h.",
                file=sys.stderr,
            )
            return 2
        failed = 0
        if args.scan_only:
            for symbol in chosen:
                try:
                    document = fetch_klines(
                        symbol=symbol,
                        timeframe=args.timeframe,
                        start=start,
                        base_url=args.base_url,
                        research_only=args.research_only,
                        validate=False,
                    )
                    findings = scan_spot_document(
                        document,
                        research_only=args.research_only,
                        allow_exchange_short=short,
                    )
                except (
                    CandleDataError,
                    ValueError,
                    TypeError,
                    IndexError,
                    httpx.HTTPError,
                ) as exc:
                    findings = [f"WOULD FAIL: download error: {exc}"]
                blocked = [f for f in findings if f.startswith("WOULD FAIL")]
                failed += bool(blocked)
                for finding in findings:
                    print(f"SCAN {finding}")
                print(
                    f"RESULT {symbol} {args.timeframe}: "
                    + ("would FAIL closed" if blocked else "would be accepted")
                    + f" ({len(findings)} finding(s)); nothing written"
                )
            return 1 if failed else 0
        for symbol in chosen:
            try:
                document = fetch_klines(
                    symbol=symbol,
                    timeframe=args.timeframe,
                    start=start,
                    base_url=args.base_url,
                    research_only=args.research_only,
                    allow_exchange_short=short,
                )
            except (CandleDataError, ValueError) as exc:
                failed += 1
                print(f"{symbol} not written (fail closed): {exc}", file=sys.stderr)
                continue
            path = write_dataset(document, args.data, symbol, args.timeframe)
            print(f"wrote {path}")
        return 1 if failed else 0
    study = (args.strategy, args.protocol)
    if study not in STUDIES:
        print(
            f"Study not run (fail closed): {args.strategy} with protocol "
            f"{args.protocol} is not pre-registered.",
            file=sys.stderr,
        )
        return 2
    timeframe = args.timeframe or STUDIES[study]
    if timeframe != STUDIES[study]:
        print(
            f"Study not run (fail closed): {args.strategy} is pre-registered for "
            f"{STUDIES[study]}, not {timeframe}.",
            file=sys.stderr,
        )
        return 2
    try:
        series = [
            parse_candle_csv(
                (args.data / f"{symbol}_{timeframe}.csv").read_text("utf-8")
            )
            for symbol in chosen
        ]
        if args.protocol == "v2":
            report = run_walk_forward_study(
                series, strategy=V2_STRATEGIES[args.strategy]()
            )
        else:
            report = run_study(series)
    except (OSError, CandleDataError, StudyError) as exc:
        print(f"Study not run (fail closed): {exc}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"{report['strategy']['strategy_id']}-v{report['strategy']['version']}"
    if args.protocol != "v1":
        name = f"{name}-protocol-{args.protocol}"
    json_path = args.out / f"{name}-{timeframe}-{stamp}.json"
    md_path = json_path.with_suffix(".md")
    render = to_markdown_v2 if args.protocol == "v2" else to_markdown
    json_path.write_text(to_json(report), encoding="utf-8")
    md_path.write_text(render(report), encoding="utf-8")
    print(f"Verdict: {report['verdict']['status']}")
    for reason in report["verdict"]["reasons"]:
        print(f"  - {reason}")
    print(f"wrote {json_path}\nwrote {md_path}")
    return 0


def _print_list_attempts(attempts: list[dict[str, object]]) -> None:
    """A retried summaries listing, one line per attempt (no address or path)."""
    if len(attempts) < 2:
        return
    for item in attempts:
        print(
            f"Listing the server's summaries: attempt {item['attempt']} of "
            f"{item['of']}: {item['outcome']} after {item['seconds']} s "
            f"(limit {item['limit_seconds']} s)",
            file=sys.stderr,
        )


def run_recorder_pull_command(args: argparse.Namespace) -> int:
    """#699: copy and verify OF5 summaries; the server is never named in output."""
    from trading_platform_api.recorder.pull import (
        PullError,
        SshTransport,
        default_dest,
        load_config,
        pull,
    )

    config = load_config(
        host=args.host,
        user=args.user,
        key=args.key,
        remote_dir=args.remote_dir,
        env_file=args.env_file,
    )
    if config is None:
        print(
            "recorder-pull not configured: set RECORDER_SSH_HOST, RECORDER_SSH_USER "
            "and RECORDER_SSH_KEY (environment or .env) or pass --host/--user/--key.",
            file=sys.stderr,
        )
        return 2
    transport = SshTransport(config)
    try:
        results = pull(transport, args.dest or default_dest(args.env_file))
    except PullError as exc:
        _print_list_attempts(transport.list_attempts)
        print(f"recorder-pull failed (nothing changed): {exc}", file=sys.stderr)
        return 1
    _print_list_attempts(transport.list_attempts)
    for item in results:
        detail = f" {item['detail']}" if item.get("detail") else ""
        print(f"{item['status']} {item['day']}{detail}")
    failed = any(item["status"] == "REJECTED" for item in results)
    from trading_platform_api.recorder.archive import archive_dir
    from trading_platform_api.research.daily_check import recorder_archive_check

    raw_archive = archive_dir(args.archive_dir, args.env_file)
    if raw_archive is not None:
        line = recorder_archive_check(raw_archive, SshTransport(config))
        print(f"{'READY' if line.ready else 'PROBLEM'} {line.name}: {line.detail}")
        failed = failed or not line.ready
    print("Recorded (OF5) — not evidence.")
    return 1 if failed else 0


def run_sweep_command(args: argparse.Namespace) -> int:
    """futures-sweep-reclaim-v1 step 1: fetch (stops at the first refusal) or
    the counts-only event counter. A clean code commit is required."""
    from trading_platform_api.research import provenance
    from trading_platform_api.research import sweep_reclaim as sw
    from trading_platform_api.research.orderflow_reduce import (
        ReduceError,
        data_dir,
        manifest_path,
    )

    try:
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
        if args.command == "sweep-fetch":
            symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
            for symbol in symbols:
                for month in sw.months():
                    result = sw.fetch_month(
                        args.data, symbol, month, code_commit=commit
                    )
                    print(
                        f"{result['status']} {symbol} {month}: {result['rows']} rows,"
                        f" sha256 {result['zip_sha256']}"
                    )
            return 0
        root = data_dir(args.footprints)
        minutes = {s: sw.load_minutes(args.data, s) for s in sw.COINS}
        counts = sw.count(minutes, sw.Footprints(root))
        path, digest = sw.write_counts(
            args.out,
            counts,
            code_commit=commit,
            klines_manifest_sha256=provenance.file_sha256(args.data / "manifest.jsonl"),
            footprint_manifest_sha256=provenance.file_sha256(manifest_path(root)),
        )
    except (sw.SweepError, ReduceError, provenance.ProvenanceError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {path} sha256 {digest} (and the .md beside it); post both on #516")
    return 0


def run_lfa_count_command(args: argparse.Namespace) -> int:
    """futures-level-failed-aggression-v1 step 1: the counts-only counter on
    the sweep study's 1m klines and the Track A footprints (clean commit)."""
    from trading_platform_api.research import level_failed_aggression as lfa
    from trading_platform_api.research import provenance
    from trading_platform_api.research import sweep_reclaim as sw
    from trading_platform_api.research.orderflow_reduce import (
        ReduceError,
        data_dir,
        manifest_path,
    )

    try:
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
        root = data_dir(args.footprints)
        minutes = {s: sw.load_minutes(args.data, s) for s in lfa.COINS}
        path, digest = lfa.write_counts(
            args.out,
            lfa.count(minutes, sw.Footprints(root)),
            code_commit=commit,
            klines_manifest_sha256=provenance.file_sha256(args.data / "manifest.jsonl"),
            footprint_manifest_sha256=provenance.file_sha256(manifest_path(root)),
        )
    except (
        lfa.LfaError,
        sw.SweepError,
        ReduceError,
        provenance.ProvenanceError,
    ) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    document = json.loads(path.read_text("utf-8"))
    print(f"go/no-go: {document['go_no_go']['status']}")
    print(f"wrote {path} sha256 {digest} (and the .md beside it); post both on #516")
    return 0


def run_sweep_develop_command(args: argparse.Namespace) -> int:
    """futures-sweep-reclaim-v1 step 2: the one development run (clean commit)."""
    from trading_platform_api.research import provenance
    from trading_platform_api.research import sweep_reclaim as sw
    from trading_platform_api.research.intraday_futures import StudyError
    from trading_platform_api.research.orderflow_reduce import ReduceError, data_dir
    from trading_platform_api.research.trial_ledger import LedgerError

    try:
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
        path, digest, document = sw.development_run(
            args.data,
            sw.Footprints(data_dir(args.footprints)),
            args.inputs,
            args.margin_tiers,
            args.counts,
            args.out,
            code_commit=commit,
        )
    except (
        sw.SweepError,
        ReduceError,
        StudyError,
        LedgerError,
        provenance.ProvenanceError,
    ) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    for idea, report in document["ideas"].items():
        gate = report["gate"]
        print(f"idea {idea}: {gate['result']} ({gate['deciding_condition']})")
    print(f"wrote {path} sha256 {digest} (and the .md beside it); post both on #516")
    return 0


def run_fear_greed_command(args: argparse.Namespace) -> int:
    """practice-signal-feargreed-v1, one stage at a time; a clean commit and the
    approved protocol text. Exit 0: done; 1: a check or count did not pass; 2: refused."""
    from trading_platform_api.research import fear_greed as study
    from trading_platform_api.research import provenance
    from trading_platform_api.research import signal_targets as targets
    from trading_platform_api.research.crowded_positioning import CrowdedError, http_get

    def say(text: str) -> None:
        print(text, flush=True)

    data, out, upstream = args.data, args.out, args.targets_out
    try:
        git = provenance.run_git(Path(__file__).resolve().parent)
        commit = provenance.code_commit(git)
        study.check_protocol(Path(git(["rev-parse", "--show-toplevel"]).strip()))
        if args.stage == "poll":
            report = study.run_poll(data, out, commit, say=say)
        elif args.stage == "history":
            report = study.run_history(data, out, commit, http_get)
        elif args.stage == "revisions":
            get = None if args.no_web_archive else http_get
            report = study.run_revisions(data, out, commit, get, say=say)
        elif args.stage == "counts":
            report = study.run_counts(data, out, upstream, commit)
        elif args.stage == "development":
            report = study.run_development(data, out, upstream, commit)
        elif args.stage == "sealed":
            report = study.run_sealed(data, out, upstream, commit)
        else:
            report = study.run_own_record(data, out, commit, http_get)
    except (
        study.FearGreedError,
        targets.TargetsError,
        provenance.ProvenanceError,
        CrowdedError,
        OSError,
    ) as exc:
        print(f"refused (fail closed): {exc}", file=sys.stderr)
        return 2
    stage = "publication" if args.stage == "poll" else args.stage
    print(f"{report['status']}: wrote {out}/fear-greed-{stage}. {study.LABEL}")
    return 0 if report["status"] in ("OK", "PASS", "USABLE") else 1


def run_signal_targets_command(args: argparse.Namespace) -> int:
    """practice-signal-targets-v1, one stage at a time; a clean commit and the
    approved protocol text. Exit 0: done; 1: UNDERPOWERED or UNAVAILABLE; 2: refused."""
    from trading_platform_api.research import provenance
    from trading_platform_api.research import signal_targets as targets
    from trading_platform_api.research import signal_targets_run as stages
    from trading_platform_api.research.crowded_positioning import CrowdedError, http_get

    def say(text: str) -> None:
        print(text, flush=True)

    try:
        git = provenance.run_git(Path(__file__).resolve().parent)
        commit = provenance.code_commit(git)
        targets.check_protocol(Path(git(["rev-parse", "--show-toplevel"]).strip()))
        status = "OK"
        if args.stage == "fetch":
            status = stages.run_fetch(args.data, args.out, commit, http_get, say=say)[
                "status"
            ]
        elif args.stage == "counts":
            status = stages.run_counts(args.data, args.out, commit, say)["status"]
        elif args.stage == "bands":
            stages.run_bands(args.data, args.out, commit, say)
        elif args.stage == "development":
            stages.run_development(args.data, args.out, commit, say)
        elif args.stage == "freeze":
            _, digest = stages.run_freeze(args.data, args.out, commit)
            print(
                f"freeze record sha256 {digest}\nPost this sha256 on #516 before "
                f"the sealed test, then run the sealed stage with --freeze-sha256."
            )
        else:
            if not args.freeze_sha256:
                raise targets.TargetsError("the sealed stage needs --freeze-sha256")
            stages.run_sealed(args.data, args.out, commit, args.freeze_sha256, say)
    except (
        targets.TargetsError,
        provenance.ProvenanceError,
        CrowdedError,
        OSError,
    ) as exc:
        print(f"refused (fail closed): {exc}", file=sys.stderr)
        return 2
    name = "data" if args.stage == "fetch" else args.stage
    print(f"{status}: wrote {args.out}/signal-targets-{name}. {targets.LABEL}")
    return 0 if status == "OK" else 1


def run_crowded_positioning_command(args: argparse.Namespace) -> int:
    """Step 1 (universe, counts) and step 2 (the development run, 2021-2023).
    No stage reads the holdout."""
    from trading_platform_api.research import crowded_positioning as crowded
    from trading_platform_api.research import provenance, trial_ledger

    try:
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
        source = args.universe or args.out / "crowded-positioning-universe.json"
        if args.stage == "universe":
            report = crowded.run_universe(args.out, commit)
            print(crowded.universe_markdown(report))
        elif args.stage == "counts":
            report = crowded.run_counts(source, args.out, commit)
            print(crowded.counts_markdown(report))
        else:
            counts = args.counts or args.out / "crowded-positioning-counts.json"
            report = crowded.run_development(
                source, counts, args.margin_tiers, args.out, commit
            )
            print(crowded.development_markdown(report))
    except (
        crowded.CrowdedError,
        provenance.ProvenanceError,
        trial_ledger.LedgerError,
        OSError,
    ) as exc:
        print(f"refused (fail closed): {exc}", file=sys.stderr)
        return 2
    label = crowded.DEV_LABEL if args.stage == "development" else crowded.LABEL
    print(f"wrote {args.out}. {label}")
    return 0 if report.get("status", "OK") == "OK" else 1


def run_ofi_l1_command(args: argparse.Namespace) -> int:
    """futures-ofi-l1-v1: the reducer and the three stages; a clean commit."""
    from datetime import date as date_type

    from trading_platform_api.research import ofi_l1, provenance

    try:
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
        if args.command == "ofi-l1-reduce":
            coins = [c.strip().upper() for c in args.coins.split(",") if c.strip()]
            ofi_l1.reduce_range(
                args.data,
                coins,
                date_type.fromisoformat(args.start),
                date_type.fromisoformat(args.end),
                code_commit=commit,
            )
            return 0
        if args.stage == "develop":
            path, digest, document = ofi_l1.develop(
                args.data, args.out, code_commit=commit
            )
            print(f"development gate: {document['development_gate']['result']}")
        elif args.stage == "freeze":
            if args.report is None:
                raise ofi_l1.OfiError("freeze needs --report (the develop report)")
            path, digest = ofi_l1.freeze(args.report, args.out, code_commit=commit)
            print(
                f"freeze record sha256 {digest}: post it on #516 before the sealed stage"
            )
            return 0
        else:
            if args.freeze_record is None or not args.freeze_sha256:
                raise ofi_l1.OfiError(
                    "sealed needs --freeze-record and the posted --freeze-sha256"
                )
            path, digest, document = ofi_l1.sealed(
                args.data,
                args.out,
                args.freeze_record,
                args.freeze_sha256,
                code_commit=commit,
            )
            print(f"outcome: {document['outcome']}")
    except (ofi_l1.OfiError, ofi_l1.of.ReduceError, provenance.ProvenanceError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {path} sha256 {digest} (and the .md beside it); post both on #516")
    return 0


def run_orderflow_reduce_command(args: argparse.Namespace) -> int:
    """Track A part 1: one day at a time; stops at the first refusal."""
    from datetime import date as date_type
    from datetime import timedelta as delta

    import httpx

    from trading_platform_api.research import provenance
    from trading_platform_api.research.orderflow_reduce import (
        COINS,
        FIXED_ROWS,
        ReduceError,
        archive_day,
        data_dir,
        previous_closes,
    )

    try:
        root = data_dir(args.data_dir)
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
    except (ReduceError, provenance.ProvenanceError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    unknown = [s for s in symbols if s not in COINS]
    if unknown:
        print(f"refused: not study coins: {', '.join(unknown)}", file=sys.stderr)
        return 2
    first, last = date_type.fromisoformat(args.start), date_type.fromisoformat(args.end)
    days = [(first + delta(days=i)).isoformat() for i in range((last - first).days + 1)]
    for symbol in symbols:
        closes = (
            {}
            if symbol in FIXED_ROWS
            else previous_closes(args.klines_root, symbol, days)
        )
        for day in days:
            try:
                result = archive_day(
                    root,
                    symbol,
                    day,
                    None if symbol in FIXED_ROWS else closes.get(day),
                    graduation=args.graduation_record,
                    graduation_sha256=args.graduation_sha256,
                    code_commit=commit,
                )
            except (ReduceError, OSError, ValueError, httpx.HTTPError) as exc:
                # a non-transient HTTP error (e.g. 404) is a clean refusal too
                print(f"REFUSED {symbol} {day}: {exc}", file=sys.stderr)
                return 1
            print(
                f"{result['status']} {symbol} {day} row {result['row']}"
                f" {result['output_bytes']} bytes, gap minutes {result['minutes_gap']}"
            )
    print("Research data only (futures-orderflow-a-v1); not evidence by itself.")
    return 0


def run_orderflow_screen_command(args: argparse.Namespace) -> int:
    """Track A part 2: research only; no screen is a verdict or actionable."""
    from trading_platform_api.research.orderflow_reduce import ReduceError, data_dir
    from trading_platform_api.research.orderflow_screen import (
        run_graduate,
        run_sandbox,
    )
    from trading_platform_api.research.provenance import ProvenanceError

    if args.stage == "diagnose-absorption":
        from trading_platform_api.research.orderflow_diagnose import run_diagnose

        try:
            json_path, md_path, digest = run_diagnose(args.out, repo=args.repo)
        except (StudyError, ProvenanceError, OSError, ValueError) as exc:
            print(
                f"orderflow-screen diagnose-absorption refused (fail closed): {exc}",
                file=sys.stderr,
            )
            return 1
        print(f"wrote {json_path} (sha256 {digest}) and {md_path}")
        print(
            "RESEARCH_SIMULATION_ONLY - descriptive diagnostic, not an idea;"
            " N unchanged, no verdict"
        )
        return 0
    try:
        if args.stage == "sandbox":
            if args.margin_tiers is None:
                print("--margin-tiers is required.", file=sys.stderr)
                return 2
            result = run_sandbox(
                args.data,
                args.out,
                args.margin_tiers,
                args.ideas,
                args.if1_report,
                data_dir(args.data_dir),
                repo=args.repo,
            )
            for item in result["screened"]:
                print(
                    f"screened {item['name']} ({item['key']}): {item['trades']} trades"
                )
            print(
                f"events {result['events']}, excluded {result['excluded']} (listed in"
                " each screen)"
            )
            print(
                f"distinct ideas screened: {result['distinct_ideas']} of"
                f" {result['cap']}; N = {result['trials_n']}"
            )
            print(
                f"wrote {args.out / 'screens'} and {args.out / 'screened-ideas.jsonl'}"
            )
            print(
                "RESEARCH_SIMULATION_ONLY - sandbox screen, no verdict, never actionable"
            )
            return 0
        record, digest = run_graduate(args.out, repo=args.repo)
    except (StudyError, ProvenanceError, ReduceError) as exc:
        print(
            f"orderflow-screen {args.stage} refused (fail closed): {exc}",
            file=sys.stderr,
        )
        return 1
    if record["graduates"]:
        filters = ", ".join(item["idea"] for item in record["filters"]) or "none"
        print(f"graduates: score {record['score']['idea']}; filters {filters}")
    else:
        print(f"nothing graduates ({record['selection']['reason']})")
    print(
        f"graduation record sha256 {digest}: post it on #516 before any 2024+ download"
    )
    return 0


def run_short_term_command(args: argparse.Namespace) -> int:
    """#711 part 1: research only; nothing here is a verdict or actionable."""
    from trading_platform_api.research.provenance import ProvenanceError
    from trading_platform_api.research.short_term import run_graduate, run_sandbox

    try:
        if args.stage == "sandbox":
            if args.ideas is None or args.margin_tiers is None:
                print("--ideas and --margin-tiers are required.", file=sys.stderr)
                return 2
            result = run_sandbox(
                args.data, args.out, args.margin_tiers, args.ideas, repo=args.repo
            )
            for item in result["screened"]:
                print(
                    f"screened {item['name']} ({item['key']}): {item['trades']} trades"
                )
            print(
                f"distinct ideas screened: {result['distinct_ideas']} of {result['cap']}"
            )
            print(
                f"wrote {args.out / 'screens'} and {args.out / 'screened-ideas.jsonl'}"
            )
            return 0
        if args.stage == "sealed":
            from trading_platform_api.research.short_term_sealed import run_sealed

            needed = (
                args.margin_tiers,
                args.graduation_record,
                args.graduation_sha256,
                args.if1_report,
            )
            if any(item is None for item in needed):
                print(
                    "--margin-tiers, --graduation-record, --graduation-sha256 and"
                    " --if1-report are required.",
                    file=sys.stderr,
                )
                return 2
            report = run_sealed(
                args.data,
                args.out,
                args.margin_tiers,
                args.graduation_record,
                args.graduation_sha256,
                args.if1_report,
                repo=args.repo,
            )
            print(f"sealed verdict: {report['verdict']} {report['reasons']}")
            print("research only: never actionable; a pass needs forward confirmation")
            print(f"wrote {args.out / 'futures-short-term-quality-v1-sealed.json'}")
            return 0
        record, digest = run_graduate(args.out, repo=args.repo)
    except (StudyError, ProvenanceError) as exc:
        print(f"short-term {args.stage} refused (fail closed): {exc}", file=sys.stderr)
        return 1
    if record["graduates"]:
        filters = ", ".join(item["idea"] for item in record["filters"]) or "none"
        print(f"graduates: score {record['score']['idea']}; filters {filters}")
    else:
        print(f"nothing graduates ({record['selection']['reason']})")
    print(f"graduation record sha256 {digest}: post it on #516 before any 2024+ run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
