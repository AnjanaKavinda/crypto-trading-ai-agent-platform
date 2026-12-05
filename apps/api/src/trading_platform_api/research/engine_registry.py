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

C2 ``ema-cross-1d`` on PAXGUSDT (E2v tracker) joins once EX1 makes PAXG a
research symbol with validated snapshots; it is not registered yet.
Research evidence only: no order path, no exchange keys, no authority.
"""

from __future__ import annotations

from dataclasses import dataclass

from trading_platform_api.lineage.policy import PERSONAL_SPOT_INSTRUMENTS
from trading_platform_api.research.forward import FORWARD_STRATEGIES
from trading_platform_api.research.signal_engine import EngineStrategy
from trading_platform_api.research.strategy import TOURNAMENT_CANDIDATES
from trading_platform_api.research.walk_forward import V2_STRATEGIES

PROTOCOL_V2 = "PROTOCOL_V2"
TOURNAMENT_V1_SHADOW = "TOURNAMENT_V1_SHADOW"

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
    return tuple(entries)


ENGINE_REGISTRY = build_registry()
