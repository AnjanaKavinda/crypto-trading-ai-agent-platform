"""``futures-short-term-quality-v1`` (#711): short-term Futures signal quality.

Pre-registration: #516 ``claude-question:short-term-prereg`` (comment
7676986156), approved in ``owner-answer:short-term-prereg``; working rule
``owner-answer:exploration-sandbox``. Research only: nothing here is
actionable, and live trading stays disabled.

This module holds the parts the draft fixes exactly:

- **Base trades:** IF1's I1-1h breakout, unchanged, replayed on BTCUSDT and
  ETHUSDT separately with IF1's own :func:`intraday_futures.replay` (one coin
  and the I1 rule per run). IF1's protocol digest, which is its strategy
  digest, must equal :data:`IF1_PROTOCOL_SHA256`, or nothing runs. A per-coin
  replay differs from the 13-coin IF1 run only where IF1 skipped an entry for
  lack of free margin (``skipped_no_margin``): every trade's net return is per
  USDT of notional, so a capped entry has the same return.
- **Costs:** IF1's major-coin costs, 5 bps taker fee and 3 bps slippage per
  side: 0.16 % a round trip, 0.24 % in the 1.5x run.
- **The frozen list:** coin, side, signal close, entry and exit time, exit
  reason and net return at 1x and 1.5x, hashed (sha256 of canonical JSON).
"""

from __future__ import annotations

import bisect
import json
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research.carry import digest
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError

D = Decimal
STUDY_ID = "futures-short-term-quality-v1"
PREREGISTRATION = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7676986156"
)
COINS = ("BTCUSDT", "ETHUSDT")
BASE_RULE = "I1"
BASE_INTERVAL = "1h"
# digest(asdict(intraday_futures.PROTOCOL)) at IF1's run commit e879cfa.
IF1_PROTOCOL_SHA256 = "1192c1ecd6974562f0875d6f88c1d167edfe80c43100489bab86632ddef136dd"
SANDBOX_START = "2021-01-01"
SANDBOX_END_EXCLUSIVE = "2024-01-01"
SEALED_START = "2024-01-01"
SEALED_END_EXCLUSIVE = "2026-12-05"  # through 2026-12-04, 1,069 days


def _ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def round_trip_cost(multiplier: Decimal = D(1)) -> Decimal:
    """Fees and slippage on both sides for BTCUSDT or ETHUSDT (IF1's majors)."""
    fee, slippage = if1.costs(if1.PROTOCOL, "BTCUSDT", multiplier)
    return 2 * (fee + slippage)


def check_base_rule(protocol: if1.IntradayProtocol = if1.PROTOCOL) -> str:
    """IF1's frozen protocol digest; any change to the rule stops the study."""
    found = digest(asdict(protocol))
    if found != IF1_PROTOCOL_SHA256:
        raise StudyError(
            f"IF1's protocol digest is {found}, not the frozen {IF1_PROTOCOL_SHA256}:"
            " the I1-1h base rule changed, so the base trades cannot be replayed."
        )
    return found


def coin_protocol(coin: str) -> if1.IntradayProtocol:
    """IF1's protocol with one coin and the I1 rule; every rule parameter kept."""
    if coin not in COINS:
        raise StudyError(f"{coin} is not a study coin ({', '.join(COINS)}).")
    return replace(if1.PROTOCOL, symbols=(coin,), rules=(BASE_RULE,))


@dataclass(frozen=True)
class BaseTrade:
    coin: str
    side: int  # +1 long, -1 short
    signal_close_ms: int  # close of the bar whose close gave the signal
    entry_ms: int  # the fill: the open of the next available bar
    exit_ms: int
    reason: str
    net_1x: Decimal  # per USDT of notional: fees, slippage and funding included
    net_15x: Decimal

    def record(self) -> dict[str, Any]:
        return {
            "coin": self.coin,
            "side": self.side,
            "signal_close_ms": self.signal_close_ms,
            "entry_ms": self.entry_ms,
            "exit_ms": self.exit_ms,
            "reason": self.reason,
            "net_1x": str(self.net_1x),
            "net_1_5x": str(self.net_15x),
        }


def trades_sha256(trades: list[BaseTrade]) -> str:
    text = json.dumps(
        [t.record() for t in trades], sort_keys=True, separators=(",", ":")
    )
    return sha256(text.encode("utf-8")).hexdigest()


def base_trades(
    root: Path,
    coin: str,
    files: dict[str, if1.FileCheck],
    window: if1.SetWindow,
    margins: MarginSchedule,
) -> list[BaseTrade]:
    """I1-1h on one coin over ``window`` (IF1's replay; rows at or after the
    window end are hashed, never parsed)."""
    check_base_rule()
    protocol = coin_protocol(coin)
    checks = {coin: files}
    starts = if1.symbol_starts(checks, window.start_ms, BASE_INTERVAL)
    run = if1.replay(root, checks, starts, window, BASE_INTERVAL, margins, protocol)
    base = run["books"][(BASE_RULE, D(1))].trades
    stressed = run["books"][(BASE_RULE, protocol.cost_stress)].trades
    if [(t.side, t.entry_ms, t.exit_ms) for t in base] != [
        (t.side, t.entry_ms, t.exit_ms) for t in stressed
    ]:
        raise StudyError(f"{coin}: the 1x and 1.5x replays disagree on trade times.")
    opens = [
        bar.open_ms
        for bar in if1.bars(
            if1.kline_path(root, coin, "klines", BASE_INTERVAL),
            files[f"klines_{BASE_INTERVAL}"].sha256,
            window.end_ms,
        )
    ]
    out = []
    for one, more in zip(base, stressed, strict=True):
        index = bisect.bisect_left(opens, one.entry_ms) - 1
        if index < 0 or opens[index + 1] != one.entry_ms:
            raise StudyError(f"{coin}: no signal bar before the fill {one.entry_ms}.")
        out.append(
            BaseTrade(
                coin,
                one.side,
                opens[index] + HOUR_MS,
                one.entry_ms,
                one.exit_ms,
                one.reason,
                one.net_return,
                more.net_return,
            )
        )
    return out
