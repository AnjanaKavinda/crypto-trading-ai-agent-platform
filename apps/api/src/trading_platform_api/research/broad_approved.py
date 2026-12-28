"""`broad-signal-study-v1`: the whole approved library, its texts, and what may run.

56 entries, 126 signal-and-timeframe units. The texts are pinned by hash. Part 1 may
run. The run of part 2 with addendum 1, and the pick, each need their own yes from the
owner; the operator passes its address, and the report names it.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from trading_platform_api.research.broad_data import Market
from trading_platform_api.research.broad_library import Signal
from trading_platform_api.research.broad_signals import PART_1
from trading_platform_api.research.broad_signals_2 import PART_2
from trading_platform_api.research.broad_signals_3 import ADDENDUM_1
from trading_platform_api.research.read_only_report import ReadOnlyError

LIBRARY: tuple[Signal, ...] = PART_1 + PART_2 + ADDENDUM_1
PARTS = frozenset({1, 2, 3})

TEXTS = {
    "broad-signal-study-v1-prereg.md": (
        "issuecomment-8112502059",
        "0a0028e3ede8234c889eb24b7d774871e820b6c944a5bce2bb718d17f4e9b877",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-part-1.md": (
        "issuecomment-8112656566",
        "075fddd023eb752b2e6f6fb5815c2d46ced47080d5050c1183cca003647949e3",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-part-2.md": (
        "issuecomment-8112688179",
        "15c3785d983dbe6a3bcea67299349f1bdd2e2077eb8636c0dd97a78e82f15e5c",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-approval.md": (
        "issuecomment-8112758100",
        "c654559cf2da331b1025660cf775d05b50b42a36d27b9edc6a3f0768fafa47b4",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-addendum-1.md": (
        "issuecomment-8113909952",
        "d83650782f277473cd8cd79414d9dfb800f1aab68d4daeb0fc3541d87340ec8b",  # pragma: allowlist secret
    ),
    "broad-signal-library-v1-addendum-1-approval.md": (
        "issuecomment-8114013084",
        "df8b7ac1680275a39131b6234b08c497f8641e184bcb1e120327424303fb3c37",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-addendum-2.md": (
        "issuecomment-8119908102",
        "934b0919fab3823c1de221f8bb1dbea3c2a136114e385c7a4b0090f53a55741c",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-addendum-2-approval.md": (
        "issuecomment-8120765495",
        "6a83963379b9b4e42641c3c61f8c4a8e6df36849424207b6d3fd309af2232f6d",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-final-hold.md": (
        "issuecomment-8120727092",
        "0c63359cf08da2d698a8553d806ce48a47057d3e56b8fb0a0aaea872f3ca1a75",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-readings-2.md": (
        "issuecomment-8120727303",
        "eec237b4f95b65f784ea03b8d6e384bdd2fd559e859f555dd8199ca25f6f77de",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-final-hold-approval.md": (
        "issuecomment-8121600598",
        "9c18394f215d5b4daf4eeb4c937edb9c5a617ef492eee6e4e04cdf548882515a",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-addendum-3.md": (
        "issuecomment-8121647285",
        "8a53096c1ada175fde9abe52e699fce41cd0ce5198510fec85739233c16ab8a5",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-addendum-3-approval.md": (
        "issuecomment-8122220729",
        "353df57f04e127508777c65e192f107d8c19ead0a8da1402de9050f5556cba97",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-taker-few-candles-approval.md": (
        "issuecomment-8122349280",
        "e6a7e97dfe8943e27e8790baff8db9299743c09878612bca8cfc02cc0760e098",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-data-approval.md": (
        "issuecomment-8113529896",
        "da14a77c6b57ebd6e9be3aeceba0031b2dfc0f4f97e5b8992c87a5642c3b7844",  # pragma: allowlist secret
    ),
    "broad-signal-study-v1-readings-approval.md": (
        "issuecomment-8116745206",
        "d9788753459ceba59487f851e1ec3342e1aaef778bf7b39802549e56cebe74e0",  # pragma: allowlist secret
    ),
}
# The sealed read (``broad_sealed``). The study text and the readings are pinned as
# their approvals name them: the body with the line end that ``gh --jq`` prints.
SEALED_TEXTS = {
    "broad-signal-confirmation-study-v1.md": (
        "issuecomment-8136189251",
        "f7e2879671a95c03606ab4e5265e64f12d955a312a5d2867f334b4b67a2513d0",  # pragma: allowlist secret
    ),
    "broad-signal-sealed-m6-approval.md": (
        "issuecomment-8136922521",
        "e4575a01075a966ba5aea6aaeff754d9c455fcb0ead0dd5d68dc351cd9dabb09",  # pragma: allowlist secret
    ),
    "broad-signal-sealed-choice.md": (
        "issuecomment-8127493360",
        "2a75cd5f24c0c57dcb76ce8576720275a2dafadc849c2f4cc12b6d602f8d0685",  # pragma: allowlist secret
    ),
    "broad-signal-sealed-build-approval.md": (
        "issuecomment-8136789222",
        "1312562960634b3e45d1582a4e85ec5364e73ad6d4425554e0a4b082204b81b5",  # pragma: allowlist secret
    ),
    "broad-signal-sealed-book-l-approval.md": (
        "issuecomment-8138656825",
        "af72cd6ba79a0b7d42ef650a47758fc155c534996e641f82c6e93c50ce898f32",  # pragma: allowlist secret
    ),
    "broad-signal-sealed-limits-approval.md": (
        "issuecomment-8138505183",
        "20224a460bf7ba4c307c550e11b9be3884631156a224eaa0b0abcce41a872fe3",  # pragma: allowlist secret
    ),
    "broad-signal-sealed-readings.md": (
        "issuecomment-8138265103",
        "32f6d94b464bd8bc2db58c92c6c3425cfaaf6a1ad5e68e7ec68d847542479b14",  # pragma: allowlist secret
    ),
}
# The hand view and the old-years table (``broad_hand``, ``broad_hand_study``).
HAND_TEXTS = {
    "broad-signal-hand-plan-v2.md": (
        "issuecomment-8140887302",
        "95cccd18f9b437bb081198ab2e364d041053f2fdb5e38e276e47affda22c9ae4",  # pragma: allowlist secret
    ),
    "broad-signal-hand-plan-v2-approval.md": (
        "issuecomment-8141122448",
        "15d0a40441b5d3c215d3d854d98872a301208449241437ca378f3a37dffe5f25",  # pragma: allowlist secret
    ),
    "broad-signal-hand-plan-v2-addition-1.md": (
        "issuecomment-8141289282",
        "7609afae4470470ba34667fe1e751525ae4437fdf1e44e8c2af0e5623e61323d",  # pragma: allowlist secret
    ),
    "broad-signal-hand-plan-v2-addition-1-approval.md": (
        "issuecomment-8141342174",
        "4801e652ccd2edc9127cd856bf4ae7febfb07bd8a0789d953aad141dccf41e1e",  # pragma: allowlist secret
    ),
    "broad-signal-hand-answers.md": (
        "issuecomment-8141490245",
        "b2e1e660c47672123c899171d1b89923df67e3821e55c8b8038066cf2f694072",  # pragma: allowlist secret
    ),
}
# The one test of T1 on the check coins (``broad_t1_check``).
T1_TEXTS = {
    "broad-signal-t1-check-coins.md": (
        "issuecomment-8145708162",
        "ee281f2ba7e3fc3b16ced0fee2d038556c015940b9a15b8e2c484511b79e34b9",  # pragma: allowlist secret
    ),
    "broad-signal-t1-check-coins-approval.md": (
        "issuecomment-8145755054",
        "321c7b1eac7ad1299e4dc930175ce056b2aaa448835eb799f8d88c8f920a7753",  # pragma: allowlist secret
    ),
}
TEXTS_FOLDER = Path("docs/research/data")
_ADDRESS = re.compile(
    r"https://github\.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
    r"#issuecomment-\d+"
)


def require(folder: Path, texts: Mapping[str, tuple[str, str]] = TEXTS) -> None:
    """Before any real file is opened and any real result exists: every text is there,
    exactly as the owner approved it."""
    for name, (_, sha) in texts.items():
        path = folder / name
        if not path.is_file():
            raise ReadOnlyError(f"LIBRARY_NOT_APPROVED: {name} is not here")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ReadOnlyError(f"WRONG_LIBRARY: {name} is not the approved text")


def require_yes(address: str | None, what: str) -> str:
    if address is None or not _ADDRESS.fullmatch(address):
        raise ReadOnlyError(
            f"NEEDS_A_YES: {what} needs the owner's own yes: give the address of his"
            " comment on #516"
        )
    return address


def require_for(
    market: Market,
    signals: Sequence[Signal],
    folder: Path,
    run_approval: str | None = None,
    pick_approval: str | None = None,
    with_pick: bool = False,
) -> None:
    """The same guards inside the engine, whoever calls it."""
    if with_pick and {signal.part for signal in signals} != PARTS:
        raise ReadOnlyError("PICK_TOO_EARLY: the pick is made once, over all parts")
    if market.synthetic:
        return
    require(folder)
    if any(signal not in LIBRARY for signal in signals):
        raise ReadOnlyError("NOT_IN_LIBRARY: a signal outside the approved library")
    if any(signal.part > 1 for signal in signals):
        require_yes(run_approval, "the run of part 2 and addendum 1")
    if with_pick:
        require_yes(pick_approval, "the pick")
