"""`trade-anatomy-v1`: the self-check, and the one run on the old years.

In this order: the self-check on synthetic data; the seven design coins and the six check
coins are loaded; the lists are read, made again where they are missing, and checked
(``broad_anatomy_lists``); every trade's path is measured (``broad_anatomy``); the report
(``broad_anatomy_report``).

The study measures finished trades. It tests no change, ranks nothing, counts no trial
and opens nothing from 2025 on.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as check
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_t1_check as t1
from trading_platform_api.research import broad_t1_ideas_study as ideas
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.broad_anatomy import (
    CLOCKS,
    NO_ACCOUNT,
)
from trading_platform_api.research.broad_anatomy_lists import (
    SEVEN,
    SIX,
    SOURCES,
    T1_SIX,
    VIEW_NAMES,
    NotAvailable,
    Source,
    View,
    read_saved,
    the_views,
)
from trading_platform_api.research.broad_anatomy_report import (
    REPORT,
    STUDY,
    decide,
    write,
)
from trading_platform_api.research.broad_check_coins import _need
from trading_platform_api.research.broad_data import Market, load
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_trades import (
    STRESS,
    cost_a_side,
)
from trading_platform_api.research.long_run import low_priority, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
)

D = Decimal
ZERO = D(0)
TEXTS = {
    "broad-signal-trade-anatomy.md": (
        "issuecomment-8219164110",
        "7ce798d1ae1df126b06c525919e9cf01b7f57d3c89290373f03cdebed8893906",  # pragma: allowlist secret
    ),
    "broad-signal-trade-anatomy-approval.md": (
        "issuecomment-8228558852",
        "a29e389e805d6151ac019346d591b25068e44ccd6ddb83f6e2e64a3331acadf9",  # pragma: allowlist secret
    ),
    "broad-signal-trade-anatomy-build-approval.md": (
        "issuecomment-8228665670",
        "48f97a8953a020d96883bc4a40a1e68804904ec22f0352166282ad71092bb648",  # pragma: allowlist secret
    ),
}
# The programs that made the old lists, as they were at the commits of the old reports
# (153c8606 for the seven coins, 9c00ad31 for the six). A run refuses if one differs.
PARENTS = {
    "broad_hand_study": "e6cc4272b6f553d1f91db9b397b7f6e63d59baf9fb06772507913f3a21ff216b",  # pragma: allowlist secret
    "broad_hand": "3b29f90f3caa03dde9cff5db24a6465de8c7dcf22c0762886626a704d8fa07ff",  # pragma: allowlist secret
    "broad_trades": "3ca61421d5fcde8ce3ddf1d28a72ab00a84d9062e24fd38814563f527000d3e2",  # pragma: allowlist secret
    "broad_data": "0f7ffb674ae5481382ef778b1376aad898cf49aa01125365f5bd2006c5722cc0",  # pragma: allowlist secret
    "broad_table": "b9261cd6904079e20a2b2e4e2c8c9de2bd901d571872520cbaaebb0006ec84e1",  # pragma: allowlist secret
    "broad_market": "00f50a06162267aad51640ffe3515da0c572bdb3262dcbd9937c4c31ed12681b",  # pragma: allowlist secret
    "broad_library": "d364e14df664b1acc432cdb8940c8036b2d55b1a7348cac6c754823768f06d49",  # pragma: allowlist secret
    "broad_signals": "e61c9f74699a4fe58b35b499ba948ac09afc06f0760c882e8676b6b3831e45d5",  # pragma: allowlist secret
    "broad_signals_2": "c519dbf92e27300009ad0314ec301b0ae09660842307cd45ab6994adc4d2b63f",  # pragma: allowlist secret
    "broad_signals_3": "5fc3b3ce826db5c809285ca0ef9bd37224ab1b8840d28daa194d4b9358b21342",  # pragma: allowlist secret
    "broad_times": "438448a1bf5008f0a5b0a67c380967353b9687fd5d071661213b0c20583a6e20",  # pragma: allowlist secret
    "broad_files": "b00f26fb315a47041c33052b4faaf1496a344f72d0034747f20136c13bcf3ca8",  # pragma: allowlist secret
    "broad_check_coins": "f1b0c834104fb1bc9a6c68fe94bea55d0049dc0673c3eb1d115f2d95218d29b4",  # pragma: allowlist secret
    "broad_t1_check": "3c8d2a89f6cf250b9040ecf3bd9dc9c002298445c9d170d8fe4657834e027e25",  # pragma: allowlist secret
    "intraday_futures": "90c38330fc41d1d0c767526ffd35c984cc5acb085febb272070ac5b6207329b3",  # pragma: allowlist secret
}


# ---- the self-check ---------------------------------------------------------------------------------------------


def synthetic_earlier(
    markets: Mapping[str, Market], folder: Path
) -> tuple[dict[str, Path], list[Source]]:
    """What the older programs save on these made-up prices: the seven coins' table with
    its hand lists alone, and both reads of the six coins."""
    rules = ideas.SYNTHETIC_MINIMUMS
    old = hs.Study(markets[SEVEN], rules, lambda text: None)
    old.both(f"lead: {t1.THE_UNIT}", "lead", hs.AS_IS, [t1.the_unit(markets[SEVEN])])
    old.both(
        check.THE_BOOK, "chosen", hs.AS_IS, check.the_members(markets[SEVEN]),
        lambda member, now, enter: old.allows(
            hs.NOT_FALLING, member.timeframe, now, enter
        ),
    )  # fmt: skip
    folders = {name: folder / name for name in (SEVEN, "t1-six", "book-six")}
    lists = hs.tables(old, {"choice": (), "four_way": ()})
    for name, data in lists.items():
        write_whole(folders[SEVEN] / name, data)
    whole = {
        "tables": {n: hashlib.sha256(d).hexdigest() for n, d in lists.items()},
        "rows": [
            {
                "row": r.name, "form": r.form, "view": r.view,
                "years": {str(y): hs._show(v, 3) for y, v in r.years.items()},
                "types": {one: hs._show(v, 3) for one, v in r.types.items()},
                "figures": r.figures, "by": r.by,
            }
            for r in old.rows
        ],
    }  # fmt: skip
    write_whole(folders[SEVEN] / "hand-report.json", json.dumps(whole).encode())
    nothing = {
        "known_before": (), "readings": (), "file_check_sha256": "",
        "order_minimums_sha256": "", "code_commit": "", "ledger_trials_before": 0,
    }  # fmt: skip
    study, beside = t1.run(markets[SIX], rules)
    t1.write(folders["t1-six"], study, beside, nothing, "", "")
    study, beside = check.run(markets[SIX], rules)
    check.write(folders["book-six"], study, beside, nothing, "", "")
    known = []
    for source in SOURCES:
        raw = (folders[source.folder] / source.report).read_bytes()
        stated = {
            one["view"]: one["figures"]
            for one in json.loads(raw)["rows"]
            if (one["row"], one["form"]) == (source.row, source.form)
        }
        known.append(
            replace(
                source,
                sha256=hashlib.sha256(raw).hexdigest(),
                posted={
                    view: (one["trades"], one["after_costs_1_5x"])
                    for view, one in stated.items()
                },
            )
        )
    return folders, known


def _recount(view: View, tapes: Market) -> None:
    """The highest and lowest value of every trade once more, from the candles alone and
    in another way: the value moves with the price between two payments."""
    for t in view.trades:
        case, data = t.case, tapes.coins[t.case.coin]
        tape, rate = data.tapes["15m"], cost_a_side(case.coin)
        paid, found = ZERO, []
        due = [one for one in data.funding if case.entry < one[0] < case.out]
        for at in range(case.entry + 900_000, case.out, 900_000):
            while due and due[0][0] <= at:
                when, share = due.pop(0)
                price = D(tape.open[tape.index(when)]).scaleb(-8)
                paid -= case.side * case.quantity * share * price
            price = D(tape.close[tape.index(at) - 1]).scaleb(-8)
            fees = STRESS * rate * case.quantity * (case.price_in + price)
            move = case.quantity * (price - case.price_in)
            found.append(case.side * move - fees + paid)
        one = t.clocks[CLOCKS[1]]
        near = D("1e-12")
        _need(one.marks == len(found), "the number of marks")
        if found:
            _need(
                one.best is not None
                and one.low is not None
                and abs(one.best - max(found)) < near
                and abs(one.low - min(found)) < near,
                "the highest and lowest value",
            )


def self_check() -> str:
    """The whole way on synthetic data, before any data file is opened: what the older
    programs save, the checks of their lists, the remade ones, the paths and the report;
    and that a changed list is refused for its own account and view alone."""
    markets = ideas.synthetic_markets()
    rules = ideas.SYNTHETIC_MINIMUMS
    with tempfile.TemporaryDirectory() as name:
        folders, sources = synthetic_earlier(markets, Path(name))
        views = the_views(markets, rules, folders, sources)
        for view in views:
            _need(view.why_not is None, f"{view.name}: {view.why_not}")
            _need(len(view.trades) > 20, f"{view.name}: too few trades")
            _recount(view, markets[SEVEN if "seven" in view.account else SIX])
        wrong = [
            replace(one, posted={**one.posted, hs.HAND: (0, "0.000")})
            if one.name == T1_SIX
            else one
            for one in sources
        ]
        again = the_views(markets, rules, folders, wrong)
        lacks = [view.name for view in again if view.why_not]
        _need(lacks == [f"{T1_SIX}, {VIEW_NAMES[hs.HAND]}"], "one view left out")
        _need(set(decide(again).values()) == {NO_ACCOUNT}, "no direction without T1")
        _, text = write(Path(name) / "out", views, {}, True)
    _need("SYNTHETIC" in text and "The four lines" in text, "the report")
    count = sum(len(view.trades) for view in views)
    return f"self-check on synthetic data passed: {count} trades recounted"


# ---- the command ------------------------------------------------------------------------------------------------


def texts(folder: Path) -> None:
    ideas.texts(folder)
    library.require(folder, TEXTS)


def require_parents(folder: Path = Path(__file__).parent) -> None:
    """The programs that made the old lists stand as they stood."""
    for name, sha in PARENTS.items():
        data = (folder / f"{name}.py").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != sha:
            raise ReadOnlyError(
                f"CHANGED_PROGRAM: {name} is not the one of the old runs"
            )


def require_lists(folders: Mapping[str, Path]) -> None:
    """A wrong folder is found before a price file is opened and costs nothing."""
    for source in SOURCES:
        try:
            read_saved(folders[source.folder], source)
        except NotAvailable as exc:
            raise ReadOnlyError(
                f"WRONG_LISTS: {source.name}: {exc}. If a file is lost for good, only"
                " --go-on-without-lists runs the others"
            ) from exc


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "trade-anatomy",
        help=f"{STUDY} (#516): what happened between entry and exit of the old years'"
        " trades of T1 and the shared book. It only measures.",
    )
    command.add_argument("--stage", choices=("self-check", "run"), required=True)
    broad = Path(f"research-output/{BROAD}")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=broad / f"{FILES_REPORT}.json")
    command.add_argument("--files-sha256", help="Of the file check's json, as posted")
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    for name, folder, what in (
        ("--seven-lists", hs.STUDY, "both accounts on the seven coins"),
        ("--t1-six-lists", t1.STUDY, "T1 on the six coins"),
        ("--book-six-lists", f"{hs.STUDY}-layer-1", "the shared book on the six coins"),
    ):
        command.add_argument(
            name,
            type=Path,
            default=Path(f"research-output/{folder}"),
            help=f"The folder with the saved lists of {what}",
        )
    command.add_argument(
        "--go-on-without-lists",
        action="store_true",
        help="Measure the other accounts if an old list is lost or changed for good",
    )
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=Path(f"research-output/{STUDY}"))
    command.add_argument(
        "--run-approval", help="Address of the owner's yes to this run on #516"
    )


def run_command(args: Any) -> int:
    lists = {
        SEVEN: args.seven_lists,
        "t1-six": args.t1_six_lists,
        "book-six": args.book_six_lists,
    }

    def work(commit: str) -> None:
        texts(args.texts)
        if args.stage == "run":
            library.require_yes(args.run_approval, "the run on the old trades")
            require_parents()
            if not args.files_sha256 or not args.rules_sha256:
                raise ReadOnlyError(
                    "NEEDS_HASHES: give --files-sha256 and --rules-sha256"
                )
            if (args.out / f"{REPORT}.json").exists():
                raise ReadOnlyError("RUN_BEFORE: the output folder has a report")
            if not args.go_on_without_lists:
                require_lists(lists)
        low_priority()
        started = time.monotonic()
        print(self_check(), flush=True)
        if args.stage == "self-check":
            return
        minimums, read_on = read_rules(args.rules, args.rules_sha256)
        ledger, ledger_sha256 = trial_ledger.load()
        held = check.read_check(args.files, args.files_sha256)
        markets: dict[str, Market] = {
            SEVEN: load(args.data, args.files, args.files_sha256),
            SIX: check.load(args.data, held),
        }
        print(f"files read: {time.monotonic() - started:.0f} s", flush=True)
        views = the_views(
            markets, minimums, lists, say=lambda text: print(text, flush=True)
        )
        facts = {
            "code_commit": commit,
            "run_approval": args.run_approval,
            "file_check_sha256": args.files_sha256,
            "order_minimums_sha256": args.rules_sha256,
            "order_minimums_read_on": read_on,
            "ledger_sha256": ledger_sha256,
            "ledger_trials_before": trial_ledger.trial_count(ledger),
            "old_reports_sha256": {one.name: one.sha256 for one in SOURCES},
            "files_sha256": dict(markets[SEVEN].files) | dict(markets[SIX].files),
            "texts_sha256": {f"{n} ({at})": sha for n, (at, sha) in TEXTS.items()},
        }
        digest, _ = write(args.out, views, facts, False)
        lacks = sum(view.why_not is not None for view in views)
        sys.stdout.write(
            f"{len(views) - lacks} of {len(views)} accounts and views measured."
            f" {time.monotonic() - started:.0f} s. Wrote {REPORT}.md, {REPORT}.json"
            f" (sha256 {digest}) and four lists in the output folder.\n"
        )

    folders = (args.data, args.files, args.rules, *lists.values(), args.texts, args.out)
    return guarded(work, folders)
