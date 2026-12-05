"""Order-book diff sequence checks (Binance's documented sync procedure).

The recorder keeps every raw message; this module only decides whether the
diff stream is continuous from a REST snapshot, so a reader can rebuild the
book exactly, and names the point where it is not.

Spot (``U`` first id, ``u`` final id): drop events with ``u <= L``; the first
kept event must have ``U <= L + 1 <= u``; then every event ``U == prev_u + 1``.
USDⓈ-M (also ``pu`` = previous final id): drop events with ``u < L``; the
first kept event must have ``U <= L <= u``; then every event ``pu == prev_u``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

AWAITING_SNAPSHOT = "AWAITING_SNAPSHOT"
SYNCING = "SYNCING"
LIVE = "LIVE"
MAX_BUFFER = 20_000


@dataclass
class DepthSequencer:
    market: str  # "spot" | "usdm"
    status: str = AWAITING_SNAPSHOT
    snapshot_id: int | None = None
    last_u: int | None = None
    buffer: list[tuple[int, int, int | None]] = field(default_factory=list)

    def reset(self) -> None:
        """Forget continuity (after a disconnect or a gap); wait for a snapshot."""
        self.status = AWAITING_SNAPSHOT
        self.snapshot_id = None
        self.last_u = None
        self.buffer.clear()

    def on_event(self, first: int, final: int, previous: int | None) -> str | None:
        """Check one diff event; return a gap reason, or None when consistent."""
        if self.status == AWAITING_SNAPSHOT:
            self.buffer.append((first, final, previous))
            if len(self.buffer) > MAX_BUFFER:
                self.buffer.pop(0)
            return None
        if self.status == SYNCING:
            return self._bridge(first, final)
        assert self.last_u is not None
        if self.market == "usdm":
            continuous = previous == self.last_u
        else:
            continuous = first == self.last_u + 1
        if not continuous:
            expected = self.last_u if self.market == "usdm" else self.last_u + 1
            got = previous if self.market == "usdm" else first
            self.reset()
            return f"SEQUENCE_GAP expected {expected} got {got}"
        self.last_u = final
        return None

    def apply_snapshot(self, last_update_id: int) -> str | None:
        """Start from a REST snapshot; replay buffered events against it."""
        buffered = list(self.buffer)
        self.buffer.clear()
        self.snapshot_id = last_update_id
        self.last_u = None
        self.status = SYNCING
        for first, final, previous in buffered:
            reason = self.on_event(first, final, previous)
            if reason is not None:
                return reason
        return None

    def _bridge(self, first: int, final: int) -> str | None:
        snapshot = self.snapshot_id
        assert snapshot is not None
        if self.market == "usdm":
            if final < snapshot:
                return None  # older than the snapshot: not part of the book
            bridges = first <= snapshot <= final
        else:
            if final <= snapshot:
                return None
            bridges = first <= snapshot + 1 <= final
        if not bridges:
            self.reset()
            return f"SNAPSHOT_NOT_BRIDGED snapshot {snapshot} first event {first}"
        self.status = LIVE
        self.last_u = final
        return None
