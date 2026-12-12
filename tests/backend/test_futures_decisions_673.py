"""#673: Futures decisions (C-107v3) with direction, and LM1c classification.

owner-answer:futures-decisions on #516: A2 (refused when the research data is
more than 26 hours old), b (research data only, never live candles), C1
(C-107 schema 3, no new contract). Every file, decision, signal and link here
is a labelled SYNTHETIC fixture; nothing is real market data.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_decision_journal import ORIGIN, client, snapshot_body
from test_futures_api import write_set
from test_lineage_postgresql import database_url as database_url
from trading_platform_api import futures_api
from trading_platform_api.journal_api import FuturesJournalRequest, JournalService
from trading_platform_api.learning.decision_journal import (
    FuturesDecisionJournalEntry,
    ResearchDecisionJournalEntry,
    SnapshotDecisionJournalEntry,
    SnapshotObservation,
    SourceObservation,
)
from trading_platform_api.learning.signal_link import (
    DecisionSignalLink,
    classify,
    link_action,
)
from trading_platform_api.lineage.codec import decode, encode
from trading_platform_api.strategy.contracts import VersionReference
from trading_platform_api.strategy_api import StrategySignalApiError

# SYNTHETIC files (test_futures_api.write_set): 48 hourly candles from
# 2026-01-01; the last closes 2026-01-03 00:00 UTC, fetched 01:00 UTC.
LAST_CLOSE = datetime(2026, 1, 3, tzinfo=UTC)
FRESH_UNTIL = LAST_CLOSE + timedelta(hours=26)
US = timedelta(microseconds=1)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    futures_api._CACHE.clear()


def _viewed(root: Path, symbol: str = "BTCUSDT") -> dict[str, str]:
    """The digests the Futures panel was shown (as the read API serves them)."""
    served = futures_api.futures_view(root, symbol, 24)
    return {item["dataset"]: item["file_sha256"] for item in served["provenance"]}


def _request(viewed: dict[str, str], **changes: object) -> FuturesJournalRequest:
    body: dict[str, object] = {
        "request_id": str(uuid4()),
        "market": "usdm",
        "symbol": "BTCUSDT",
        "interval": "1h",
        "limit": 24,
        "viewed_files": viewed,
        "declared_action": "EXTERNAL_TRADE_INTENT",
        "direction": "SHORT",
        "declared_at": (LAST_CLOSE + timedelta(hours=1)).isoformat(),
    }
    body.update(changes)
    return FuturesJournalRequest.model_validate(body)


def test_futures_decision_freshness_change_and_round_trip(
    database_url, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real PostgreSQL. Accepted at exactly 26 hours, refused just after,
    refused when a file changed after viewing; retries and reads are exact."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    write_set(tmp_path)
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    viewed = _viewed(tmp_path)
    assert set(viewed) == {"klines", "premium", "funding", "mark"}

    async def check() -> None:
        engine = create_async_engine(database_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:

            def service(at: datetime) -> JournalService:
                return JournalService(sessions, clock=lambda: at)

            async def refused(at: datetime, request: FuturesJournalRequest) -> str:
                with pytest.raises(StrategySignalApiError) as failure:
                    await service(at).save_futures(request)
                return failure.value.code

            # A2: more than 26 hours after the last research candle closed.
            assert await refused(FRESH_UNTIL + US, _request(viewed)) == (
                "JOURNAL_FUTURES_DATA_STALE"
            )
            # Exactly at the 26-hour boundary: accepted.
            request = _request(viewed)
            entry = await service(FRESH_UNTIL).save_futures(request)
            assert type(entry) is FuturesDecisionJournalEntry
            assert entry.schema_version == "3" and entry.direction == "SHORT"
            observed = entry.futures_observation
            assert observed.window_last_close == LAST_CLOSE
            assert observed.candle_count == 24
            assert observed.fresh_until == FRESH_UNTIL
            assert {f.dataset: f.file_sha256 for f in observed.files} == viewed
            assert decode(encode(entry)) == entry
            # Identical retry returns the original, even once the data is old.
            later = service(FRESH_UNTIL + timedelta(days=3))
            assert await later.save_futures(request) == entry
            assert await later.read(entry.entry_id, entry.content_sha256, "3") == entry
            page = await later.page(100, None)
            assert str(entry.entry_id) in {str(i["entry_id"]) for i in page["items"]}
            # Codex on #682: a directional decision is linked only to a signal
            # on its own market, symbol and interval (a Spot 1d signal here).
            from test_signal_outcome import FakeStrategy, signal_at, walk
            from trading_platform_api.signal_link_api import LinkBody, SignalLinkStore
            from trading_platform_api.signal_store import SignalStore

            spot = signal_at(FakeStrategy(), walk(60), 30)  # created in 2024
            await SignalStore(sessions).append(spot)
            links = SignalLinkStore(sessions, clock=lambda: FRESH_UNTIL)
            with pytest.raises(StrategySignalApiError) as scope:
                await links.link(entry.entry_id, LinkBody(signal_id=spot.signal_id))
            assert scope.value.code == "SIGNAL_SCOPE_MISMATCH"
            # A correction names the v3 parent.
            fixed = await service(FRESH_UNTIL).save_futures(
                _request(
                    viewed,
                    declared_action="ABSTAIN",
                    direction=None,
                    supersedes={
                        "contract_id": "C-107",
                        "artifact_id": str(entry.entry_id),
                        "schema_version": "3",
                        "content_sha256": entry.content_sha256,
                    },
                    correction_reason="synthetic correction",
                )
            )
            assert fixed.supersedes is not None and fixed.direction is None
            # b: a file that changed after viewing is refused, never re-bound.
            funding = tmp_path / "um-futures" / "BTCUSDT_funding_8h.csv"
            funding.write_text(
                funding.read_text(encoding="utf-8").replace("0.0001\n", "0.0002\n", 1),
                encoding="utf-8",
                newline="\n",
            )
            assert await refused(FRESH_UNTIL, _request(viewed)) in {
                "JOURNAL_FUTURES_DATA_CHANGED",
                "JOURNAL_FUTURES_DATA_INVALID",  # its recorded digest now differs
            }
        finally:
            await engine.dispose()

    asyncio.run(check())


def test_a_changed_file_with_a_valid_digest_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-fetched (valid) file differs from the one viewed: refused."""

    class NoSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def begin(self):
            return self

        async def execute(self, *args, **kwargs):
            class Empty:
                def mappings(self):
                    return self

                def one_or_none(self):
                    return None

            return Empty()

    write_set(tmp_path)
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    viewed = _viewed(tmp_path)
    # A newer SYNTHETIC fetch of the same symbol (a valid file, new digest).
    for path in (tmp_path / "um-futures").iterdir():
        path.unlink()
    (tmp_path / "um-futures").rmdir()
    import test_futures_api
    from test_futures_api import FETCHED

    test_futures_api.FETCHED = FETCHED + timedelta(hours=1)
    try:
        write_set(tmp_path)
    finally:
        test_futures_api.FETCHED = FETCHED
    futures_api._CACHE.clear()
    service = JournalService(lambda: NoSession(), clock=lambda: FRESH_UNTIL)  # type: ignore[arg-type,return-value]
    with pytest.raises(StrategySignalApiError) as failure:
        asyncio.run(service.save_futures(_request(viewed)))
    assert failure.value.code == "JOURNAL_FUTURES_DATA_CHANGED"


def test_request_shape_direction_rules() -> None:
    viewed = {"klines": "a" * 64}
    with pytest.raises(ValueError):
        _request(viewed, direction=None)  # an intent needs a direction
    with pytest.raises(ValueError):
        _request(viewed, declared_action="ABSTAIN")  # ABSTAIN has none
    with pytest.raises(ValueError):
        _request(viewed, direction="SIDEWAYS")
    assert _request(viewed, declared_action="ABSTAIN", direction=None).direction is None


def test_spot_short_is_refused_and_spot_long_changes_nothing() -> None:
    seen: list[object] = []

    class Journal:
        async def save_snapshot(self, request):
            seen.append(request)
            return None  # served as 404; the request reached the service

    path = "/api/research/decision-journal"
    with client() as c:
        c.app.state.journal_service = Journal()  # type: ignore[attr-defined]
        short = c.post(
            path, json=snapshot_body(direction="SHORT"), headers={"Origin": ORIGIN}
        )
        assert short.status_code == 422
        assert short.json()["code"] == "JOURNAL_SPOT_SHORT_REFUSED"
        abstain = snapshot_body(declared_action="ABSTAIN", direction="LONG")
        assert c.post(path, json=abstain, headers={"Origin": ORIGIN}).status_code == 422
        assert seen == []
        body = snapshot_body()
        c.post(path, json={**body, "direction": "LONG"}, headers={"Origin": ORIGIN})
        c.post(path, json=body, headers={"Origin": ORIGIN})
    # LONG on Spot adds nothing: the same request and digest as without it.
    assert len(seen) == 2 and seen[0] == seen[1]
    assert seen[0].digest() == seen[1].digest()


def _ref(contract: str, version: str) -> VersionReference:
    return VersionReference(contract, uuid4(), version, "e" * 64)


def test_directional_classification() -> None:
    long_, short = (link_action("EXTERNAL_TRADE_INTENT", d) for d in ("LONG", "SHORT"))
    assert classify("SELL", short) == "FOLLOWED"
    assert classify("SELL", long_) == "ACTED_AGAINST"
    assert classify("BUY", long_) == "FOLLOWED"
    assert classify("BUY", short) == "ACTED_AGAINST"
    assert classify("NO_TRADE", short) == classify("EXIT", long_) == "ACTED_AGAINST"
    # The owner's LM1c table for undirected entries is unchanged.
    assert classify("SELL", "EXTERNAL_TRADE_INTENT") == "DIRECTION_NOT_RECORDED"
    assert link_action("ABSTAIN", None) == "ABSTAIN"
    at = datetime(2026, 1, 3, tzinfo=UTC)
    link = DecisionSignalLink(
        decision=_ref("C-107", "3"),
        signal=_ref("C-110", "1"),
        declared_action=short,
        signal_side="SELL",
        decision_recorded_at=at,
        signal_created_at=at - timedelta(hours=1),
        recorded_at=at + timedelta(minutes=1),
    )
    assert link.classification == "FOLLOWED"
    assert decode(encode(link)) == link
    for version, action in (("2", short), ("3", "EXTERNAL_TRADE_INTENT")):
        with pytest.raises(ValueError, match="direction"):
            DecisionSignalLink(
                decision=_ref("C-107", version),
                signal=_ref("C-110", "1"),
                declared_action=action,
                signal_side="SELL",
                decision_recorded_at=at,
                signal_created_at=at,
                recorded_at=at,
            )


# ---- older entries unchanged: digests pinned on origin/dev before #673 ----
FIXED = datetime(2026, 1, 2, 12, tzinfo=UTC)  # SYNTHETIC


def _u(n: int) -> UUID:
    return UUID(int=n)


def _old_records() -> dict[str, object]:
    v1 = ResearchDecisionJournalEntry(
        _u(1),
        "a" * 64,
        VersionReference("C-026", _u(2), "2", "b" * 64),
        VersionReference("C-006", _u(3), "5", "c" * 64),
        SourceObservation("NO_TRADE", ("MISSING_DATA",), FIXED, None, None),
        "ABSTAIN",
        FIXED,
        FIXED + timedelta(minutes=1),
    )
    v2 = SnapshotDecisionJournalEntry(
        request_id=_u(4),
        request_sha256="d" * 64,
        source=VersionReference("C-002", _u(5), "1", "e" * 64),
        quality_report=VersionReference("C-003", _u(6), "1", "f" * 64),
        snapshot_observation=SnapshotObservation(
            instrument_id="BTC-USDT-SPOT",
            timeframe="4h",
            as_of=FIXED,
            last_candle_open_time=FIXED - timedelta(hours=4),
            candle_count=501,
            fresh_until=FIXED + timedelta(hours=1),
        ),
        declared_action="EXTERNAL_TRADE_INTENT",
        declared_at=FIXED,
        recorded_at=FIXED + timedelta(minutes=1),
    )
    link = DecisionSignalLink(
        decision=VersionReference("C-107", v2.entry_id, "2", v2.content_sha256),
        signal=VersionReference("C-110", _u(7), "1", "9" * 64),
        declared_action="EXTERNAL_TRADE_INTENT",
        signal_side="SELL",
        decision_recorded_at=v2.recorded_at,
        signal_created_at=FIXED - timedelta(hours=1),
        recorded_at=FIXED + timedelta(minutes=5),
    )
    return {"v1": v1, "v2": v2, "link": link}


# Computed on origin/dev 2d9e146 (before #673) and unchanged here.
GOLDEN = {  # pragma: allowlist secret
    "v1": "df9acaa0f6b295be4ff915ca899f21123825aae449af7802b3e4b2fbcec3969a",  # pragma: allowlist secret
    "v2": "dd19a3b90e68f4191f6f39ad0b490213dd87846d8f91d4bb18a091b0e3593107",  # pragma: allowlist secret
    "link": "79dfee54e5e873a3f16531794f70a1603eed906b237051bb18a638c259b4634a",  # pragma: allowlist secret
}


def test_older_entries_and_links_are_byte_identical() -> None:
    found = {
        name: hashlib.sha256(encode(record).encode("utf-8")).hexdigest()
        for name, record in _old_records().items()
    }
    assert found == GOLDEN
    assert _old_records()["link"].classification == "DIRECTION_NOT_RECORDED"  # type: ignore[attr-defined]
