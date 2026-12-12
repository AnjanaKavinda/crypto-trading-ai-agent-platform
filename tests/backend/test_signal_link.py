"""Focused tests for LM1c: decision–signal links (C-112) and the scoreboard's
owner-decision comparison (#650, owner-answer:LM1c).

Every signal, outcome and decision here is a labelled SYNTHETIC fixture; no
figure is a research result.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from test_lineage_postgresql import database_url as database_url
from test_signal_scoreboard import outcome
from test_spot_research_api import INSTRUMENT, client_for, refresh_body
from test_spot_research_api import persisted_service as persisted_service
from trading_platform_api.journal_api import JournalService, SnapshotJournalRequest
from trading_platform_api.learning.signal_link import DecisionSignalLink, classify
from trading_platform_api.lineage.codec import decode, encode, key_for
from trading_platform_api.research.signal_scoreboard import scoreboard
from trading_platform_api.signal_link_api import LinkBody, SignalLinkStore, current
from trading_platform_api.signal_store import SignalStore
from trading_platform_api.strategy.contracts import VersionReference
from trading_platform_api.strategy_api import StrategySignalApiError

D = Decimal
T0 = datetime(2026, 12, 1, tzinfo=UTC)


def ref(contract: str, version: str, artifact_id: UUID | None = None):
    return VersionReference(contract, artifact_id or uuid4(), version, "e" * 64)


def link(
    *,
    side: str = "BUY",
    action: str = "EXTERNAL_TRADE_INTENT",
    signal_id: UUID | None = None,
    signal_at: datetime = T0,
    decided_at: datetime = T0 + timedelta(hours=1),
    **changes: object,
) -> DecisionSignalLink:
    """A SYNTHETIC C-112 link."""
    arguments: dict[str, object] = dict(
        decision=ref("C-107", "2"),
        signal=ref("C-110", "1", signal_id),
        declared_action=action,
        signal_side=side,
        decision_recorded_at=decided_at,
        signal_created_at=signal_at,
        recorded_at=decided_at + timedelta(minutes=5),
    )
    arguments.update(changes)
    return DecisionSignalLink(**arguments)  # type: ignore[arg-type]


def test_classification_is_the_owner_table() -> None:
    table = {
        ("BUY", "ABSTAIN"): "SKIPPED",
        ("BUY", "EXTERNAL_TRADE_INTENT"): "FOLLOWED",
        ("NO_TRADE", "ABSTAIN"): "FOLLOWED",
        ("NO_TRADE", "EXTERNAL_TRADE_INTENT"): "ACTED_AGAINST",
        ("EXIT", "ABSTAIN"): "FOLLOWED",
        ("EXIT", "EXTERNAL_TRADE_INTENT"): "ACTED_AGAINST",
        ("SELL", "ABSTAIN"): "SKIPPED",
        ("SELL", "EXTERNAL_TRADE_INTENT"): "DIRECTION_NOT_RECORDED",
    }
    for (side, action), expected in table.items():
        assert classify(side, action) == expected
        assert link(side=side, action=action).classification == expected
    with pytest.raises(ValueError, match="Unsupported"):
        classify("BUY", "EXECUTED")


def test_link_rules_identity_and_lineage_round_trip() -> None:
    item = link()
    assert key_for(item).contract_id == "C-112"
    assert decode(encode(item)) == item
    assert item == link(decision=item.decision, signal=item.signal)  # deterministic
    assert (
        not item.execution_authorized and item.evidence_label == "RESEARCH_NOT_PROVEN"
    )
    with pytest.raises(ValueError, match="created after the decision"):
        link(signal_at=T0 + timedelta(hours=2))
    with pytest.raises(ValueError, match="C-107"):
        link(decision=ref("C-108", "1"))
    with pytest.raises(ValueError, match="C-110"):
        link(signal=ref("C-111", "1"))
    with pytest.raises(ValueError, match="both be supplied"):
        link(supersedes=ref("C-112", "1"))
    fixed = link(supersedes=ref("C-112", "1"), correction_reason="wrong signal")
    assert current([item, fixed]) == [item, fixed]  # different parent
    child = replace(
        fixed,
        supersedes=VersionReference("C-112", item.link_id, "1", item.content_sha256),
    )
    assert current([item, child]) == [child]


def test_scoreboard_compares_decisions_with_signal_outcomes() -> None:
    """SYNTHETIC: two BUY trades and one NO_TRADE horizon, three decisions."""
    won, lost = outcome(0, net="0.04"), outcome(1, net="-0.02")
    flat = outcome(2, side="NO_TRADE")
    other = outcome(3, net="0.05", symbol="ETHUSDT")
    links = [
        link(signal_id=won.signal_id, action="EXTERNAL_TRADE_INTENT"),  # FOLLOWED
        link(signal_id=lost.signal_id, action="ABSTAIN"),  # SKIPPED
        link(signal_id=flat.signal_id, side="NO_TRADE"),  # ACTED_AGAINST
        link(signal_id=uuid4(), side="SELL"),  # DIRECTION_NOT_RECORDED, no outcome
    ]
    rows = {row["symbol"]: row for row in scoreboard([won, lost, flat, other], links)}
    mine = rows["BTCUSDT"]["owner_decisions"]
    assert mine["FOLLOWED"]["decisions"] == 1
    assert mine["FOLLOWED"]["mean_signal_net_return"] == D("0.04")
    assert mine["SKIPPED"]["mean_signal_net_return"] == D("-0.02")
    assert mine["ACTED_AGAINST"]["signal_trades"] == 0
    assert mine["ACTED_AGAINST"]["signal_horizons"]["mean_return_20"] == D("-0.03")
    assert mine["DIRECTION_NOT_RECORDED"] == {
        "decisions": 0,
        "compared": False,
        "excluded_after_outcome": 0,
    }
    eth = rows["ETHUSDT"]["owner_decisions"]
    assert all(eth[tag]["decisions"] == 0 for tag in eth)  # group-only links
    assert scoreboard([won])[0]["owner_decisions"] is None  # links not read


class FakeLinks:
    def __init__(self, items: list[DecisionSignalLink]):
        self.items = items
        self.calls: list[tuple[UUID, LinkBody]] = []

    async def all(self) -> list[DecisionSignalLink]:
        return self.items

    async def for_decision(self, entry_id: UUID) -> list[DecisionSignalLink]:
        return [i for i in self.items if i.decision.artifact_id == entry_id]

    async def link(self, entry_id: UUID, body: LinkBody):
        self.calls.append((entry_id, body))
        return self.items[0], True


class FakeOutcomes:
    def __init__(self, items):
        self.items = items

    async def all(self):
        return self.items


def test_api_links_locally_lists_current_links_and_feeds_the_scoreboard() -> None:
    from test_signal_engine import FakeSpot

    won = outcome(0, net="0.04")
    saved = link(signal_id=won.signal_id)
    entry = saved.decision.artifact_id
    path = f"/api/research/decision-journal/{entry}/signal-links"
    origin = "http://127.0.0.1:5173"
    with client_for(FakeSpot(), allowed_origin=origin) as client:  # type: ignore[arg-type]
        app = client.app
        app.state.signal_link_store = None  # type: ignore[attr-defined]
        assert client.get(path).status_code == 503
        fake = FakeLinks([saved])
        app.state.signal_link_store = fake  # type: ignore[attr-defined]
        body = {"signal_id": str(won.signal_id)}
        assert client.post(path, json=body).status_code == 403  # no Origin
        headers = {"Origin": origin}
        bad = client.post(
            path, json={**body, "correction_reason": "x"}, headers=headers
        )
        assert bad.status_code == 422
        created = client.post(path, json=body, headers=headers)
        assert created.status_code == 201, created.text
        assert created.json()["link"]["classification"] == "FOLLOWED"
        assert fake.calls[0][0] == entry
        listed = client.get(path).json()
        assert [item["link_id"] for item in listed["items"]] == [str(saved.link_id)]
        assert "never actionable" in listed["label"]
        app.state.signal_store = object()  # type: ignore[attr-defined]
        app.state.signal_outcome_store = FakeOutcomes([won])  # type: ignore[attr-defined]
        board = client.get("/api/research/signal-outcomes/scoreboard").json()
        assert board["decision_links"] == {
            "current": 1,
            "pending_outcome": 0,
            "excluded_after_outcome": 0,
        }
        followed = board["groups"][0]["owner_decisions"]["FOLLOWED"]
        assert followed["mean_signal_net_return"] == "0.04"


def test_store_links_a_real_decision_to_a_stored_signal(persisted_service) -> None:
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
    # The shared test database keeps signals from earlier runs: a SYNTHETIC
    # symbol per run keeps this run's signals its own.
    symbol = f"T{uuid4().hex[:8].upper()}USDT"
    bars = walk(60)
    before = signal_at(FakeStrategy(), bars, 30, symbol=symbol)  # created 2024
    other = signal_at(FakeStrategy(), bars, 29, symbol=symbol)  # also before
    after = signal_at(
        FakeStrategy(), bars, 31, symbol=symbol, now=now + timedelta(days=1)
    )

    async def rejected(entry_id: UUID, body: LinkBody) -> tuple[int, str]:
        with pytest.raises(StrategySignalApiError) as failure:
            await links.link(entry_id, body)
        return failure.value.status, failure.value.code

    async def check() -> None:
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
        for record in (before, other, after):
            await signals.append(record)
        stored = await signals.get(str(before.signal_id))
        body = LinkBody(signal_id=stored.signal_id)
        first, created = await links.link(decision.entry_id, body)
        assert created and first.decision.artifact_id == decision.entry_id
        assert first.classification == "FOLLOWED"  # NO_TRADE + ABSTAIN
        assert await links.link(decision.entry_id, body) == (first, False)
        assert await links.for_decision(decision.entry_id) == [first]
        assert await rejected(
            decision.entry_id, LinkBody(signal_id=after.signal_id)
        ) == (
            422,
            "SIGNAL_AFTER_DECISION",
        )
        assert await rejected(uuid4(), body) == (404, "JOURNAL_ENTRY_NOT_FOUND")
        assert await rejected(decision.entry_id, LinkBody(signal_id=uuid4())) == (
            404,
            "SIGNAL_NOT_FOUND",
        )
        stale = LinkBody(
            signal_id=stored.signal_id,
            supersedes_link_id=uuid4(),
            correction_reason="synthetic",
        )
        assert await rejected(decision.entry_id, stale) == (
            409,
            "SIGNAL_LINK_NOT_CURRENT",
        )
        fix = LinkBody(
            signal_id=other.signal_id,
            note="re-linked (synthetic)",
            supersedes_link_id=first.link_id,
            correction_reason="synthetic correction",
        )
        second, created = await links.link(decision.entry_id, fix)
        assert created and second.supersedes is not None
        assert current(await links.for_decision(decision.entry_id)) == [second]
        # Codex on #658: a delayed retry of the corrected-away link is refused,
        # so the decision is never counted twice.
        assert await rejected(decision.entry_id, body) == (
            409,
            "SIGNAL_LINK_SUPERSEDED",
        )
        assert current(await links.for_decision(decision.entry_id)) == [second]

    asyncio.run(check())
