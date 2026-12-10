"""Signal-engine registry: what the engine evaluates (SE2c, #592).

``claude-correction:se2-review-followups`` on #516. One registry, each entry
with its strategy id/version/sha256, market, instruments, timeframe and the
source of its validation stage:

- ``PROTOCOL_V2``: the protocol v2 forward candidates (``FORWARD_STRATEGIES``)
  on the approved Spot pairs. Stage from the C-109 verdict store and the
  forward tracker (unchanged from SE2).
- ``TOURNAMENT_V1_SHADOW``: the Spot candidate tournament v1 candidates C1-C8
  as shadow research on the approved Spot pairs, so forward evidence keeps
  accruing. Their stage is the recorded tournament v1 verdict: every candidate
  FAIL (operator run on #516, comment 7213649154, report
  ``spot-candidate-tournament-v1-1d-20261127T082915Z``). FAIL is never
  actionable under C-110. C9 is ``trend-daily-regime`` v1, the same strategy,
  version, timeframe and pairs as the protocol v2 entry, so it is evaluated
  once, under that entry (same record identity).

- ``PAXG_FORWARD_E2V`` (SE-G1, #625, ``claude-correction:se-paxg-c2``): C2
  ``ema-cross-1d`` v1 on PAXGUSDT 1d (a research symbol since EX1). Its stage
  is the E2v forward tracker's (``paxg_forward_record``) on the persisted
  PAXG snapshots: FORWARD_TESTING until its pre-registered review point, and
  never actionable before FORWARD_PASS (C-110). It shares the C2 shadow
  entry's strategy identity but not its instruments, so it is kept as its own
  entry.
- ``XAU_FORWARD_R1`` (#633, ``owner-answer:xau-r1-engine``): C2 ``ema-cross-1d``
  v1 on the XAUUSDT USD-M perpetual (market ``usdm``), 1d. Its candles and stage
  come from the validated files the daily check writes to the Futures research
  folder (``xau-forward/``); the candle-close scheduler refreshes Spot only, so
  this entry is evaluated by the daily check's engine run.
Research evidence only: no order path, no exchange keys, no authority.
"""

from __future__ import annotations

from dataclasses import dataclass

from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.research.forward import FORWARD_STRATEGIES
from trading_platform_api.research.signal_engine import EngineStrategy
from trading_platform_api.research.strategy import TOURNAMENT_CANDIDATES
from trading_platform_api.research.walk_forward import V2_STRATEGIES
from trading_platform_api.spot_symbols import BY_SYMBOL

PROTOCOL_V2 = "PROTOCOL_V2"
TOURNAMENT_V1_SHADOW = "TOURNAMENT_V1_SHADOW"
PAXG_FORWARD_E2V = "PAXG_FORWARD_E2V"
XAU_FORWARD_R1 = "XAU_FORWARD_R1"
XAU_INSTRUMENT = "XAUUSDT"
XAU_FORWARD_EVIDENCE = (
    "R1 forward tracker (xau_forward.xau_forward_record): C2 ema-cross-1d v1 on "
    "the XAUUSDT perpetual, 1x isolated, prospective start 2026-12-06, "
    "claude-question:EX3 on #516"
)
PAXG_INSTRUMENT = BY_SYMBOL["PAXGUSDT"].instrument_id
PAXG_FORWARD_EVIDENCE = (
    "E2v forward tracker (paxg_forward_record): C2 ema-cross-1d v1 on PAXGUSDT "
    "1d, prospective start 2026-11-27, #516 comment 7213649154"
)

# Recorded result of the pre-registered tournament v1 run (#516 comment
# 7213649154, 2026-11-27): all nine candidates FAIL.
TOURNAMENT_V1_VERDICT = "FAIL"
TOURNAMENT_V1_REASON = "TOURNAMENT_V1_RECORDED_FAIL"
TOURNAMENT_V1_EVIDENCE = (
    "spot-candidate-tournament v1 operator run, "
    "research-output/spot-candidate-tournament-v1-1d-20261127T082915Z.json, "
    "#516 comment 7213649154"
)
_TOURNAMENT_TIMEFRAME = "1d"


@dataclass(frozen=True, slots=True)
class EngineEntry:
    strategy: EngineStrategy
    market: str
    instruments: tuple[str, ...]
    timeframe: str
    stage_source: str
    candidate_id: str | None = None

    @property
    def key(self) -> tuple[str, int, str, str]:
        return (
            self.strategy.strategy_id,
            self.strategy.version,
            self.market,
            self.timeframe,
        )

    def describe(self) -> dict[str, object]:
        return {
            "strategy_id": self.strategy.strategy_id,
            "version": self.strategy.version,
            "strategy_sha256": self.strategy.content_sha256,
            "candidate_id": self.candidate_id,
            "market": self.market,
            "instruments": list(self.instruments),
            "timeframe": self.timeframe,
            "stage_source": self.stage_source,
        }


def build_registry() -> tuple[EngineEntry, ...]:
    """The registry in a fixed order; duplicate strategy identities collapse
    to the first (protocol v2) entry."""
    pairs = tuple(sorted(PERSONAL_SPOT_INSTRUMENTS))
    entries = [
        EngineEntry(
            strategy=strategy,
            market="spot",
            instruments=pairs,
            timeframe=V2_STRATEGIES[strategy_id][0],
            stage_source=PROTOCOL_V2,
        )
        for strategy_id, strategy in sorted(FORWARD_STRATEGIES.items())
    ]
    seen = {entry.key: entry for entry in entries}
    for candidate_id, candidate in TOURNAMENT_CANDIDATES:
        entry = EngineEntry(
            strategy=candidate,
            market="spot",
            instruments=pairs,
            timeframe=_TOURNAMENT_TIMEFRAME,
            stage_source=TOURNAMENT_V1_SHADOW,
            candidate_id=candidate_id,
        )
        known = seen.get(entry.key)
        if known is not None:
            if known.strategy.content_sha256 != candidate.content_sha256:
                raise ValueError(
                    f"{candidate_id} shares a strategy identity with a "
                    "different digest."
                )
            continue
        seen[entry.key] = entry
        entries.append(entry)
    # SE-G1: C2 on PAXGUSDT, staged by the E2v tracker (other instruments
    # than the C2 shadow entry, so no record identity is shared).
    entries.append(
        EngineEntry(
            strategy=dict(TOURNAMENT_CANDIDATES)["C2"],
            market="spot",
            instruments=(PAXG_INSTRUMENT,),
            timeframe="1d",
            stage_source=PAXG_FORWARD_E2V,
            candidate_id="C2",
        )
    )
    entries.append(
        EngineEntry(
            strategy=dict(TOURNAMENT_CANDIDATES)["C2"],
            market="usdm",
            instruments=(XAU_INSTRUMENT,),
            timeframe="1d",
            stage_source=XAU_FORWARD_R1,
            candidate_id="C2",
        )
    )
    return tuple(entries)


ENGINE_REGISTRY = build_registry()
