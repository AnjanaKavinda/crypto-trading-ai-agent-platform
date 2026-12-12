"""LM1d (#676): learning API additions for My results.

Every signal, outcome, decision and link here is a labelled SYNTHETIC
fixture; no figure is a research result.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from test_lineage_postgresql import database_url as database_url
from test_signal_link import FakeLinks, FakeOutcomes, link
from test_signal_scoreboard import DAY, outcome
from test_spot_research_api import INSTRUMENT, client_for, refresh_body
from test_spot_research_api import persisted_service as persisted_service
from trading_platform_api import signal_link_api
from trading_platform_api.journal_api import JournalService, SnapshotJournalRequest
from trading_platform_api.research.signal_scoreboard import (
    linked_after_outcome,
    outcome_known_at,
    scoreboard,
)
from trading_platform_api.signal_link_api import (
    LinkBody,
    SignalLinkStore,
    decision_match,
)
from trading_platform_api.signal_outcome_api import replay_exit, stored_exits
from trading_platform_api.signal_store import SignalStore

US = timedelta(microseconds=1)


def test_after_outcome_mark_at_the_boundary() -> None:
    """SYNTHETIC: a trade is known at its replayed exit; a horizon when its
    20th bar closes. At the instant counts as after; just before does not."""
    trade = outcome(0, net="0.04")
    assert outcome_known_at(trade) == trade.exit_time
    horizon = outcome(1, side="NO_TRADE")
    assert outcome_known_at(horizon) == horizon.signal_close_time + 20 * DAY
    for item in (trade, horizon):
        known = outcome_known_at(item)
        at = link(signal_id=item.signal_id, recorded_at=known)
        before = link(signal_id=item.signal_id, recorded_at=known - US)
        assert linked_after_outcome(at, item) is True
        assert linked_after_outcome(before, item) is False
        assert linked_after_outcome(at, None) is None  # no outcome stored yet


def test_after_outcome_links_are_left_out_of_the_comparison() -> None:
    won, lost = outcome(0, net="0.04"), outcome(1, net="-0.02")
    late = link(
        signal_id=lost.signal_id,
        action="EXTERNAL_TRADE_INTENT",
        recorded_at=outcome_known_at(lost),
    )
    links = [link(signal_id=won.signal_id, action="EXTERNAL_TRADE_INTENT"), late]
    followed = scoreboard([won, lost], links)[0]["owner_decisions"]["FOLLOWED"]
    assert followed["decisions"] == 1
    assert followed["excluded_after_outcome"] == 1
    assert str(followed["mean_signal_net_return"]) == "0.04"  # the late one is out


@dataclass
class Signal:
    """SYNTHETIC stand-in with the C-110 fields the list reads."""

    side: str
    candle_close_time: datetime
    symbol: str = "BTCUSDT"
    strategy_id: str = "synthetic-strategy"
    strategy_version: str = "1"
    market: str = "spot"
    timeframe: str = "1d"
    created_at: datetime | None = None
    signal_id: UUID = field(default_factory=uuid4)

    def natural_key(self) -> tuple[str, str, str, str, str, datetime]:
        return (
            self.strategy_id,
            self.strategy_version,
            self.market,
            self.symbol,
            self.timeframe,
            self.candle_close_time,
        )


def test_replayed_exit_against_the_stored_exit() -> None:
    trade = outcome(0)  # SYNTHETIC: signal at T0, replayed exit at T0 + 1 day
    assert trade.exit_time is not None
    same = stored_exits([Signal("EXIT", trade.exit_time)])
    assert replay_exit(trade, same) == {
        "replay_exit_differs": False,
        "stored_exit_time": trade.exit_time.isoformat(),
        "stored_exit_lookup": "FOUND",
    }
    later = trade.exit_time + 2 * DAY
    older = trade.signal_close_time - DAY  # before the entry: not this trade's
    other = stored_exits([Signal("EXIT", later), Signal("EXIT", older)])
    assert replay_exit(trade, other)["replay_exit_differs"] is True
    assert replay_exit(trade, other)["stored_exit_time"] == later.isoformat()
    unknown = {"replay_exit_differs": None, "stored_exit_time": None}
    assert replay_exit(trade, {}) == {**unknown, "stored_exit_lookup": "NONE_STORED"}
    # Codex on #681: a capped scan that found no EXIT says so, never "none".
    assert replay_exit(trade, {}, complete=False) == {
        **unknown,
        "stored_exit_lookup": "NOT_SCANNED",
    }
    assert replay_exit(outcome(1, side="NO_TRADE"), same) == {
        **unknown,
        "stored_exit_lookup": "NOT_APPLICABLE",
    }


class FakeSignals:
    def __init__(self, items: list[Signal]):
        self.items = {str(item.signal_id): item for item in items}
        self.since: list[datetime] = []

    async def created_since(self, since: datetime, limit: int) -> list[Signal]:
        self.since.append(since)
        return list(self.items.values())[:limit]

    async def get(self, signal_id: str) -> Signal:
        return self.items[signal_id]


class FakeOutcomeStore(FakeOutcomes):
    def __init__(self, items, pending: list[str]):
        super().__init__(items)
        self.pending = pending

    async def pending_signal_ids(
        self, limit: int, *, newest_first: bool = False
    ) -> list[str]:
        assert newest_first  # Codex on #681: the newest pending are scanned
        return self.pending[:limit]


def test_outcomes_list_serves_the_flag_and_pending_rows_on_request() -> None:
    from test_signal_engine import FakeSpot

    trade = outcome(0)
    assert trade.exit_time is not None
    exit_signal = Signal("EXIT", trade.exit_time)
    waiting = Signal("BUY", trade.signal_close_time + 5 * DAY)
    waiting.created_at = waiting.candle_close_time + timedelta(minutes=2)
    elsewhere = Signal("BUY", waiting.candle_close_time, symbol="ETHUSDT")
    elsewhere.created_at = waiting.created_at
    with client_for(FakeSpot()) as client:  # type: ignore[arg-type]
        app = client.app
        fake = FakeSignals([exit_signal, waiting, elsewhere])
        app.state.signal_store = fake  # type: ignore[attr-defined]
        app.state.signal_outcome_store = FakeOutcomeStore(  # type: ignore[attr-defined]
            [trade], [str(waiting.signal_id), str(elsewhere.signal_id)]
        )
        plain = client.get("/api/research/signal-outcomes").json()
        assert set(plain) == {"label", "total", "items"}  # unchanged by default
        assert plain["items"][0]["replay_exit_differs"] is False
        assert plain["items"][0]["net_return"] == "0.01"
        assert fake.since == [trade.signal_close_time]  # only later signals
        served = client.get(
            "/api/research/signal-outcomes",
            params={"include_pending": "true", "symbol": "BTCUSDT"},
        ).json()
    assert served["pending_total"] == 1  # the ETHUSDT signal is filtered out
    assert served["pending_scan_complete"] is True
    row = served["pending"][0]
    assert row["status"] == "pending" and row["signal_id"] == str(waiting.signal_id)
    assert row["signal_created_at"] == waiting.created_at.isoformat()
    assert served["items"] == plain["items"]


def test_link_responses_carry_the_mark() -> None:
    from test_signal_engine import FakeSpot

    won = outcome(0, net="0.04")
    late = link(signal_id=won.signal_id, recorded_at=outcome_known_at(won))
    path = f"/api/research/decision-journal/{late.decision.artifact_id}/signal-links"
    origin = "http://127.0.0.1:5173"
    with client_for(FakeSpot(), allowed_origin=origin) as client:  # type: ignore[arg-type]
        app = client.app
        app.state.signal_link_store = FakeLinks([late])  # type: ignore[attr-defined]
        app.state.signal_outcome_store = None  # type: ignore[attr-defined]
        unknown = client.get(path).json()["items"][0]
        assert unknown["linked_after_outcome"] is None
        assert unknown["outcome_known_at"] is None

        class Outcomes:
            async def find(self, signal_id: str):
                return won if signal_id == str(won.signal_id) else None

        app.state.signal_outcome_store = Outcomes()  # type: ignore[attr-defined]
        listed = client.get(path).json()["items"][0]
        assert listed["linked_after_outcome"] is True
        assert listed["outcome_known_at"] == outcome_known_at(won).isoformat()
        posted = client.post(
            path, json={"signal_id": str(won.signal_id)}, headers={"Origin": origin}
        )
        assert posted.status_code == 201
        assert posted.json()["link"]["linked_after_outcome"] is True

        class Broken:
            async def find(self, signal_id: str):
                raise ConnectionError("SYNTHETIC driver failure")

        # Codex on #681: the link is stored, so a failed outcome read after it
        # serves the mark as undetermined, never the stored link as failed.
        app.state.signal_outcome_store = Broken()  # type: ignore[attr-defined]
        saved = client.post(
            path, json={"signal_id": str(won.signal_id)}, headers={"Origin": origin}
        )
        assert saved.status_code == 201
        assert saved.json()["link"]["linked_after_outcome"] is None


def test_candidates_are_the_signals_the_post_accepts(
    persisted_service, monkeypatch
) -> None:
    """Real PostgreSQL: a C-107v2 decision on the SYNTHETIC provider snapshot."""
    from test_signal_outcome import FakeStrategy, signal_at, walk

    research, _, repository, now = persisted_service
    with client_for(research) as c:
        response = c.post(
            f"/api/research/spot/{INSTRUMENT}/refresh",
            json=refresh_body(timeframe="1m", limit=50, now=now),
        )
    assert response.status_code == 200, response.text
    viewed = response.json()
    sessions = repository._session_factory
    journal = JournalService(sessions, clock=lambda: now, research=research)
    signals, links = SignalStore(sessions), SignalLinkStore(sessions, clock=lambda: now)
    symbol = f"T{uuid4().hex[:8].upper()}USDT"  # this run's own signals
    bars = walk(60)
    older = signal_at(FakeStrategy(), bars, 29, symbol=symbol)
    newer = signal_at(FakeStrategy(), bars, 30, symbol=symbol)
    after = signal_at(
        FakeStrategy(), bars, 31, symbol=symbol, now=now + timedelta(days=1)
    )
    foreign = signal_at(FakeStrategy(), bars, 30, symbol=f"{symbol[:-4]}XUSDT")

    async def setup():
        decision = await journal.save_snapshot(
            SnapshotJournalRequest.model_validate(
                {
                    "request_id": str(uuid4()),
                    "instrument_id": INSTRUMENT,
                    "timeframe": "1m",
                    "snapshot_id": viewed["snapshot_id"],
                    "quality_report_id": viewed["data_quality"]["report_id"],
                    "declared_action": "ABSTAIN",
                    "declared_at": now.isoformat(),
                }
            )
        )
        for record in (older, newer, after, foreign):
            await signals.append(record)
        await links.link(decision.entry_id, LinkBody(signal_id=older.signal_id))
        return decision

    decision = asyncio.run(setup())
    # The decision's own instrument and timeframe (SYNTHETIC signals carry no
    # 1m timeframe, so the listing below is pointed at this run's symbol).
    assert decision_match(decision) == ("spot", "BTCUSDT", "1m")
    monkeypatch.setattr(
        signal_link_api, "decision_match", lambda _: ("spot", symbol, "1d")
    )
    path = f"/api/research/decision-journal/{decision.entry_id}/signal-candidates"
    with client_for(research) as c:
        c.app.state.signal_link_store = links  # type: ignore[attr-defined]
        c.app.state.signal_outcome_store = None  # type: ignore[attr-defined]
        served = c.get(path).json()
        bounded = c.get(path, params={"limit": 1}).json()
        assert c.get(path, params={"limit": 201}).status_code == 422
    ids = [item["signal_id"] for item in served["items"]]
    assert ids == [str(newer.signal_id), str(older.signal_id)]  # newest first
    assert str(after.signal_id) not in ids  # created after the decision
    assert str(foreign.signal_id) not in ids  # another instrument
    first = served["items"][0]
    assert first["outcome_status"] == (
        "open" if newer.side in {"BUY", "SELL"} else "pending"
    )
    assert first["linked_after_outcome_if_linked_now"] is None
    assert first["created_at"] == newer.created_at.isoformat()
    assert [item["already_linked"] for item in served["items"]] == [False, True]
    assert served["match"] == {"market": "spot", "symbol": symbol, "timeframe": "1d"}
    assert [item["signal_id"] for item in bounded["items"]] == ids[:1]
