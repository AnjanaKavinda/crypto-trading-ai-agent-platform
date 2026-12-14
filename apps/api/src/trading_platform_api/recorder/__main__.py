"""``python -m trading_platform_api.recorder run|summary --out <folder>``.

``run`` records until stopped (Ctrl+C / ``docker stop``); ``summary --day
YYYY-MM-DD`` prints the measured storage and gap count for one UTC day from
its manifest, for the first-day storage estimate (OF5, #603).

``summarize --day`` builds one day's summaries; ``maintain`` builds every
finished day that has none, then deletes raw days older than the retention
setting (``--keep-days`` or ``RECORDER_RAW_KEEP_DAYS``, default 14; 7 when the
disk has under 10 GB free) whose summaries verify (``--dry-run`` lists what it would do). Both run beside the
recorder (``docker exec``) and never change raw recording (#699).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
from pathlib import Path

from trading_platform_api.recorder.retention import RetentionSettingError, maintain
from trading_platform_api.recorder.runner import Recorder, httpx_snapshot_fetcher
from trading_platform_api.recorder.storage import RecorderStore, day_summary
from trading_platform_api.recorder.summaries import (
    SummaryError,
    build_day,
    code_commit_from_env,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m trading_platform_api.recorder")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Record Binance public streams.")
    run.add_argument("--out", type=Path, required=True)
    run.add_argument(
        "--symbols", default=None, help="Perpetual symbols (default $RECORDER_SYMBOLS)"
    )
    run.add_argument(
        "--spot-symbols",
        default=None,
        help="Spot symbols (default $RECORDER_SPOT_SYMBOLS or BTCUSDT,ETHUSDT)",
    )
    ticks = commands.add_parser(
        "ticks", help="Write the sourced symbol tick/row file (#516, decision A)."
    )
    ticks.add_argument(
        "--symbols", required=True, help="Extra symbols, comma separated"
    )
    ticks.add_argument(
        "--klines-root",
        type=Path,
        default=Path("research-data/futures"),
        help="E11a folder with um-futures/<SYMBOL>_klines_1d.csv (2021-2023 window)",
    )
    ticks.add_argument(
        "--since-listing",
        action="append",
        default=[],
        metavar="SYMBOL=ROOT",
        help="Reference close since listing from ROOT (e.g. "
        "XAUUSDT=research-data/futures/xau-forward)",
    )
    ticks.add_argument(
        "--exchange-info", type=Path, help="A saved exchangeInfo response"
    )
    ticks.add_argument(
        "--out",
        type=Path,
        default=Path("apps/api/src/trading_platform_api/recorder/data")
        / "recorder-symbol-ticks.json",
    )
    gauge = commands.add_parser("measure", help="One day's cost per symbol (#516).")
    gauge.add_argument("--out", type=Path, required=True)
    gauge.add_argument("--day", required=True, help="UTC day, YYYY-MM-DD")
    gauge.add_argument("--stats-log", type=Path, help="docker stats sampler log")
    gauge.add_argument("--keep-days", type=int, default=14)
    gauge.add_argument(
        "--archive-free-gb", default=None, help="Free GB on the PC drive"
    )
    summary = commands.add_parser("summary", help="Measured storage for one day.")
    summary.add_argument("--out", type=Path, required=True)
    summary.add_argument("--day", required=True, help="UTC day, YYYY-MM-DD")
    build = commands.add_parser("summarize", help="Build one day's summaries.")
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--day", required=True, help="UTC day, YYYY-MM-DD")
    build.add_argument("--code-commit", help="Default: $RECORDER_CODE_COMMIT")
    upkeep = commands.add_parser(
        "maintain", help="Build missing summaries, then apply raw retention."
    )
    upkeep.add_argument(
        "--keep-days",
        type=int,
        default=None,
        help="Raw days to keep (default: $RECORDER_RAW_KEEP_DAYS or 14; 7 when"
        " under 10 GB free)",
    )
    upkeep.add_argument("--out", type=Path, required=True)
    upkeep.add_argument("--dry-run", action="store_true")
    upkeep.add_argument("--code-commit", help="Default: $RECORDER_CODE_COMMIT")
    args = parser.parse_args(argv)
    if args.command == "ticks":
        return _ticks(args)
    if args.command == "measure":
        from decimal import Decimal

        from trading_platform_api.recorder.measure import measure

        report = measure(
            args.out,
            args.day,
            stats_log=args.stats_log,
            keep_days=args.keep_days,
            archive_free_gb=None
            if args.archive_free_gb is None
            else Decimal(args.archive_free_gb),
        )
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    if args.command == "summary":
        print(json.dumps(day_summary(args.out, args.day), indent=2))
        return 0
    if args.command in ("summarize", "maintain"):
        try:
            commit = code_commit_from_env(args.code_commit)
            if args.command == "summarize":
                result = build_day(args.out, args.day, commit)
            else:
                result = maintain(
                    args.out, commit, dry_run=args.dry_run, keep_days=args.keep_days
                )
        except (SummaryError, RetentionSettingError) as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2, sort_keys=True))
        return (
            1 if result.get("summary_errors") or result.get("liquidation_errors") else 0
        )
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    from trading_platform_api.recorder.symbols import SymbolError, configured

    try:
        chosen = configured(symbols=args.symbols, spot_symbols=args.spot_symbols)
    except SymbolError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    recorder = Recorder(
        RecorderStore(args.out),
        httpx_snapshot_fetcher(),
        symbols=chosen["usdm"],
        spot_symbols=chosen["spot"],
    )

    def stop(*_: object) -> None:
        # docker stop sends SIGTERM: stop like Ctrl+C so open files are closed
        # and get their manifest lines.
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        asyncio.run(recorder.run())
    except KeyboardInterrupt:
        pass
    return 0


def _ticks(args: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from trading_platform_api.recorder.symbols import SymbolError
    from trading_platform_api.recorder.ticks import (
        KlineSource,
        build_document,
        fetch_exchange_info,
        write_document,
    )

    sources = {
        s.strip().upper(): KlineSource(args.klines_root)
        for s in args.symbols.split(",")
        if s.strip()
    }
    for item in args.since_listing:
        symbol, _, root = item.partition("=")
        if not root:
            print(
                f"refused: --since-listing needs SYMBOL=ROOT, not {item}",
                file=sys.stderr,
            )
            return 2
        sources[symbol.strip().upper()] = KlineSource(Path(root), since_listing=True)
    now = datetime.now(UTC)
    try:
        text = (
            args.exchange_info.read_text("utf-8")
            if args.exchange_info
            else fetch_exchange_info()
        )
        document = build_document(text, now, sources, now)
    except (SymbolError, OSError, ValueError) as exc:
        print(f"refused (nothing written): {exc}", file=sys.stderr)
        return 1
    digest = write_document(document, args.out)
    for symbol, entry in document["symbols"].items():
        print(
            f"{symbol}: tick {entry['tick_size']} footprint {entry['footprint_row']}"
            f" book {entry['book_row']}"
        )
    print(f"wrote {args.out} sha256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
