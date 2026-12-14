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
    recorder = Recorder(RecorderStore(args.out), httpx_snapshot_fetcher())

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


if __name__ == "__main__":
    raise SystemExit(main())
