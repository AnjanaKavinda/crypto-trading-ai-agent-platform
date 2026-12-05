"""``python -m trading_platform_api.recorder run|summary --out <folder>``.

``run`` records until stopped (Ctrl+C / ``docker stop``); ``summary --day
YYYY-MM-DD`` prints the measured storage and gap count for one UTC day from
its manifest, for the first-day storage estimate (OF5, #603).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
from pathlib import Path

from trading_platform_api.recorder.runner import Recorder, httpx_snapshot_fetcher
from trading_platform_api.recorder.storage import RecorderStore, day_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m trading_platform_api.recorder")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Record Binance public streams.")
    run.add_argument("--out", type=Path, required=True)
    summary = commands.add_parser("summary", help="Measured storage for one day.")
    summary.add_argument("--out", type=Path, required=True)
    summary.add_argument("--day", required=True, help="UTC day, YYYY-MM-DD")
    args = parser.parse_args(argv)
    if args.command == "summary":
        print(json.dumps(day_summary(args.out, args.day), indent=2))
        return 0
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
