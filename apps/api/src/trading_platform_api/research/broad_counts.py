"""`broad-signal-study-v1`: the count for F2, without any outcome.

F2 is the 28-day rule with a funding condition. At the daily 14:00 moments at which the
28-day condition holds, how often does the funding condition hold too? Above half, F2
would be a near twin of the 28-day rule by the library's own definition
(issuecomment-8120727303). Counts only: no trade is made and no later price is read.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research.broad_data import Market, load
from trading_platform_api.research.broad_files import STUDY
from trading_platform_api.research.broad_library import FIXED
from trading_platform_api.research.broad_signals_2 import F2, PART_2
from trading_platform_api.research.broad_trades import counts_from, listen
from trading_platform_api.research.long_run import low_priority
from trading_platform_api.research.read_only_report import guarded, write_pair

REPORT = "broad-signal-f2-count"
NAMES = {1: "buys", -1: "sells"}


def count(market: Market) -> dict[str, Any]:
    """Coin and side -> moments with the 28-day condition, and with both."""
    signal = next(one for one in PART_2 if one.code == "F2")
    first = counts_from(market, signal, FIXED)
    found = {coin: {name: [0, 0] for name in NAMES.values()} for coin in market.coins}

    class Counting(F2):
        def decide(self, now: int) -> int:
            trend, funded = self.conditions(now)
            if trend and now >= first[self.coin]:
                pair = found[self.coin][NAMES[trend]]
                pair[0] += 1
                pair[1] += funded
            return super().decide(now)

    counting = type(signal)(
        signal.code, signal.name, signal.timeframes, Counting, warm_up=signal.warm_up
    )
    listen(market, [counting], FIXED)
    total = {
        name: [sum(coin[name][k] for coin in found.values()) for k in (0, 1)]
        for name in NAMES.values()
    }
    return {"coins": found, "total": total}


def share(pair: list[int]) -> str:
    return f"{pair[1] / pair[0]:.1%}" if pair[0] else "-"


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    lines = [
        f"# `{STUDY}`: F2 beside the 28-day rule",
        "",
        "Counts of daily 14:00 UTC moments, 2020-07 to 2024-12. No outcome.",
        "",
        "| | Side | 28-day condition holds | Funding condition holds too | Share |",
        "|---|---|---:|---:|---:|",
    ]
    for name, sides in (("**All**", report["total"]), *report["coins"].items()):
        for side, pair in sides.items():
            lines.append(
                f"| {name} | {side} | {pair[0]:,} | {pair[1]:,} | {share(pair)} |"
            )
    lines += [""]
    for side, pair in report["total"].items():
        over = 2 * pair[1] > pair[0]
        lines.append(
            f"- {side}: {share(pair)}, "
            + (
                "ABOVE half: a near twin by the library's definition"
                if over
                else "not above half"
            )
        )
    lines += [
        "",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "broad-f2-count",
        help=f"{STUDY} (#516): how often F2's funding condition holds beside the"
        " 28-day rule. Counts only, no outcome.",
    )
    out = Path(f"research-output/{STUDY}")
    command.add_argument("--data", type=Path, required=True)
    command.add_argument("--files", type=Path, required=True)
    command.add_argument("--files-sha256", required=True)
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=out)


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        library.require(args.texts)
        low_priority()
        found = count(load(args.data, args.files, args.files_sha256))
        report = {"study": STUDY, "code_commit": commit, **found}
        print(write_pair(args.out, REPORT, report, to_markdown)[1])

    return guarded(work, (args.data, args.files, args.texts, args.out))
