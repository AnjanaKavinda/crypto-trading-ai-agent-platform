"""One-way Telegram notifications for the owner's phone (#690).

``owner-answer:notifications`` and ``owner-answer:notifications-build`` on
#516. The API sends, PC to phone, and never reads anything back: there are no
inbound commands, and nothing on the phone can place, approve or change
anything. Off by default; research evidence only, never an order.

What is sent:

1. **Earned signals.** Each stored C-110 signal with side BUY, SELL or EXIT
   from a strategy at FORWARD_TESTING or FORWARD_PASS (``earned``). NO_TRADE,
   NOT_VALIDATED and FAIL are never sent. After every candle-close scheduler
   run the signals stored in the last 26 hours are scanned, so a signal from
   the daily check or a manual engine run is sent too, and a restart neither
   skips nor re-sends one.
2. **System alerts**, once per incident plus a "recovered" message: a missed
   close (scheduler gap), a failed engine run, stale or unavailable data at a
   scheduled run, and gold's latest stored evaluation more than 26 hours
   behind the last daily close (the daily check is not running;
   ``gold_freshness.py``), checked after each scheduler run.
3. **A daily summary** at a fixed UTC time. A missing summary is the owner's
   sign that the PC or the API is down; it is sent once the API is back, marked
   "late" (``owner-answer:practice-signal-telegram``).
4. **Practice signals** (``practice_alerts.py``): new, entered, closed and
   cancelled. They are sent beside the messages above and never delay them.
   Three or more NEW signals on one candle (same side and timeframe) go out
   as one group message; it is claimed once and closes its members' keys.
5. **The paper lists** (``paper_messages.py``), only those that
   ``TELEGRAM_SIGNAL_LISTS`` names. They run on their own and never delay the
   messages above. An earned gold signal is not sent when its first look was.

Every text starts with a line that says it is not an order. How it looks on the phone,
and which one has a sound, is decided at the moment of sending (``telegram_levels``).
With an evening summary (``holds``) what is only for the record waits for it.

Sending runs in the background with a bounded retry; a failure is recorded and never
fails or delays an engine run. The dispatch record (``notification_dispatches``,
append-only) claims each message before it is sent. When it is not certain whether
Telegram got a message, also after a crash, it is sent once more, marked "(possible
repeat)", and then never again.

The bot token is never logged, printed, stored or returned: the sender uses
the standard library (no request logging), failures are recorded as an error
type or HTTP status only, and every recorded text is scrubbed of the token.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import logging
import re
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from trading_platform_api.gold_freshness import GoldFreshness
from trading_platform_api.lineage.tables import notification_dispatches
from trading_platform_api.paper_texts import PAPER_PREFIX, at, not_new
from trading_platform_api.practice_alerts import (
    DIGEST_KEY,
    GROUP_KEY,
    LIVE,
    PRACTICE_PREFIX,
    S4_PREFIX,
    PracticeAlerts,
    digest,
    group_texts,
    groups,
)
from trading_platform_api.telegram_levels import (
    RED,
    Dressed,
    dress,
    new_until,
    repeated,
)

LOGGER = logging.getLogger(__name__)

ENABLE_ENV = "TELEGRAM_NOTIFICATIONS"
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
CHAT_ENV = "TELEGRAM_CHAT_ID"
SUMMARY_ENV = "TELEGRAM_DAILY_SUMMARY_UTC"
DEFAULT_SUMMARY_AT = time(3, 0)
PREFIX = "RESEARCH — not an order"
EARNED_STAGES = frozenset({"FORWARD_TESTING", "FORWARD_PASS"})
EARNED_SIDES = frozenset({"BUY", "SELL", "EXIT"})
SCAN_WINDOW = timedelta(hours=26)
SCAN_LIMIT = 1000
SUMMARY_LIMIT = 5000
# A summary sent later than this after its time says that it is late.
SUMMARY_GRACE = timedelta(hours=1)
# A late summary is sent only where summaries were sent before: not when
# notifications are turned on for the first time.
SUMMARY_HISTORY = timedelta(days=30)
PREFIXES = (PREFIX, PRACTICE_PREFIX, S4_PREFIX, PAPER_PREFIX)
MARK, EVENING, ALERT_KEY = "mark:", "evening:", "alert:"
HELD = "HELD_FOR_EVENING"
GOLD, GOLD_COIN = "gold:", "XAUUSDT"
PRACTICE_PAUSE_SECONDS = 1.0  # Telegram allows about one message a second
# Unconfirmed sends older than this are not looked at again after a restart.
RECOVERY_WINDOW = timedelta(days=7)
RETRY_DELAYS_SECONDS = (10.0, 60.0)
SEND_TIMEOUT_SECONDS = 10.0
SLEEP_CHUNK_SECONDS = 30.0
_TOKEN = re.compile(r"^[0-9]{3,20}:[A-Za-z0-9_-]{20,100}$")
_CHAT = re.compile(r"^-?[0-9]{1,20}$")
_SUMMARY = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")


def earned(signal: Any) -> bool:
    """FORWARD_TESTING or better, and a BUY, SELL or EXIT side."""
    return signal.side in EARNED_SIDES and signal.validation_stage in EARNED_STAGES


# --------------------------------------------------------------------------
# Config


@dataclass(frozen=True)
class TelegramConfig:
    token: str = field(repr=False)
    chat_id: str
    summary_at: time = DEFAULT_SUMMARY_AT


def telegram_config(
    env: Mapping[str, str],
) -> tuple[TelegramConfig | None, str | None]:
    """(config, None) when enabled and complete; otherwise (None, reason)."""
    if env.get(ENABLE_ENV, "disabled") != "enabled":
        return None, "NOTIFICATIONS_NOT_ENABLED"
    token = env.get(TOKEN_ENV, "").strip()
    chat = env.get(CHAT_ENV, "").strip()
    summary = env.get(SUMMARY_ENV, "").strip() or "03:00"
    if not token:
        return None, "TELEGRAM_BOT_TOKEN_MISSING"
    if not _TOKEN.fullmatch(token):
        return None, "TELEGRAM_BOT_TOKEN_INVALID"
    if not chat:
        return None, "TELEGRAM_CHAT_ID_MISSING"
    if not _CHAT.fullmatch(chat):
        return None, "TELEGRAM_CHAT_ID_INVALID"
    matched = _SUMMARY.fullmatch(summary)
    if matched is None:
        return None, "DAILY_SUMMARY_TIME_INVALID"
    return (
        TelegramConfig(
            token=token,
            chat_id=chat,
            summary_at=time(int(matched[1]), int(matched[2])),
        ),
        None,
    )


# --------------------------------------------------------------------------
# Transport


class SendFailed(Exception):
    """A send that did not succeed; ``code`` never contains the token. ``doubt``: it is
    not certain that Telegram did not get the message."""

    def __init__(self, code: str, doubt: bool = False) -> None:
        super().__init__(code)
        self.code, self.doubt = code, doubt


class Transport(Protocol):
    async def send(
        self, text: str, *, silent: bool = False, dressed: Dressed | None = None
    ) -> None: ...


class TelegramTransport:
    """``sendMessage`` through the standard library (which logs no URL)."""

    def __init__(self, config: TelegramConfig) -> None:
        self._config = config

    def __repr__(self) -> str:
        return "TelegramTransport(token=<redacted>)"

    async def send(
        self, text: str, *, silent: bool = False, dressed: Dressed | None = None
    ) -> None:
        """``dressed``: how ``text`` looks on the phone (``telegram_levels``)."""
        if dressed is None:
            await asyncio.to_thread(self._post, text, silent)
            return
        try:
            await asyncio.to_thread(self._post, dressed.html, silent, "HTML")
        except SendFailed as exc:
            if exc.code != "HTTP_400":
                raise
            # Telegram refused the tags, so nothing arrived: the same without them.
            await asyncio.to_thread(self._post, dressed.plain, silent)

    def _post(self, text: str, silent: bool = False, mode: str | None = None) -> None:
        message: dict[str, Any] = {
            "chat_id": self._config.chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if silent:
            message["disable_notification"] = True
        if mode is not None:
            message["parse_mode"] = mode
        body = json.dumps(message).encode()
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self._config.token}/sendMessage",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        # ``from None`` everywhere: a chained exception could carry the URL.
        try:
            with urllib.request.urlopen(  # noqa: S310 - fixed https host
                request, timeout=SEND_TIMEOUT_SECONDS
            ) as response:
                payload = json.loads(response.read(65536))
        except urllib.error.HTTPError as exc:
            raise SendFailed(f"HTTP_{exc.code}", doubt=exc.code >= 500) from None
        except urllib.error.URLError as exc:
            # The connection or the sending itself broke, before any answer.
            raise SendFailed(type(exc).__name__) from None
        except (OSError, http.client.HTTPException) as exc:
            raise SendFailed(type(exc).__name__, doubt=True) from None
        except ValueError:
            raise SendFailed("BAD_RESPONSE", doubt=True) from None
        if type(payload) is not dict or payload.get("ok") is not True:
            raise SendFailed("TELEGRAM_NOT_OK")


# --------------------------------------------------------------------------
# Dispatch record


class Dispatch(Protocol):
    async def claim(
        self,
        key: str,
        event: str,
        text: str,
        at: datetime,
        covers: Collection[str] = (),
        detail: str | None = None,
    ) -> bool: ...

    async def record(
        self, key: str, event: str, at: datetime, detail: str | None = None
    ) -> None: ...

    async def known(
        self, keys: Collection[str], events: Collection[str] | None = None
    ) -> set[str]: ...

    async def since(self, at: datetime) -> dict[str, dict[str, str | None]]: ...

    async def times(self, keys: Collection[str]) -> dict[str, dict[str, datetime]]: ...


class DispatchStore:
    """``notification_dispatches``: one append-only row per key and event."""

    def __init__(self, session_factory: Callable[[], AsyncSession]) -> None:
        self.sessions = session_factory

    async def claim(
        self,
        key: str,
        event: str,
        text: str,
        at: datetime,
        covers: Collection[str] = (),
        detail: str | None = None,
    ) -> bool:
        """Claim ``key``; with it, in the same transaction, close the keys whose
        news this message carries (a digest), so none is sent again."""
        async with self.sessions() as session, session.begin():
            result = await session.execute(
                pg_insert(notification_dispatches)
                .values(
                    message_key=key,
                    event=event,
                    occurred_at=at,
                    text=text,
                    detail=detail,
                )
                .on_conflict_do_nothing()
                .returning(notification_dispatches.c.message_key)
            )
            claimed = result.first() is not None
            if claimed and covers:
                await session.execute(
                    pg_insert(notification_dispatches)
                    .values(
                        [
                            {
                                "message_key": covered,
                                "event": "ABANDONED",
                                "occurred_at": at,
                                "detail": "IN_DIGEST",
                            }
                            for covered in covers
                        ]
                    )
                    .on_conflict_do_nothing()
                )
            return claimed

    async def record(
        self, key: str, event: str, at: datetime, detail: str | None = None
    ) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(
                pg_insert(notification_dispatches)
                .values(message_key=key, event=event, occurred_at=at, detail=detail)
                .on_conflict_do_nothing()
            )

    async def known(
        self, keys: Collection[str], events: Collection[str] | None = None
    ) -> set[str]:
        """The keys among ``keys`` with any row (or one of ``events``)."""
        if not keys:
            return set()
        query = select(notification_dispatches.c.message_key).where(
            notification_dispatches.c.message_key.in_(list(keys))
        )
        if events is not None:
            query = query.where(notification_dispatches.c.event.in_(list(events)))
        async with self.sessions() as session:
            rows = await session.execute(query.distinct())
            values: list[Any] = list(rows.scalars())
            return {str(value) for value in values}

    async def times(self, keys: Collection[str]) -> dict[str, dict[str, datetime]]:
        """Per key, when each of its events was written."""
        table = notification_dispatches.c
        found: dict[str, dict[str, datetime]] = {}
        if keys:
            query = select(table.message_key, table.event, table.occurred_at).where(
                table.message_key.in_(list(keys))
            )
            async with self.sessions() as session:
                for key, event, at in await session.execute(query):
                    found.setdefault(str(key), {})[str(event)] = at.astimezone(UTC)
        return found

    async def marks(self) -> list[tuple[str, datetime]]:
        """The lines that say when a paper list was switched on or off, oldest first."""
        table = notification_dispatches.c
        query = (
            select(table.message_key, table.occurred_at)
            .where(table.message_key.startswith(MARK), table.event == "CLAIMED")
            .order_by(table.occurred_at, table.message_key)
        )
        async with self.sessions() as session:
            rows = await session.execute(query)
            return [(str(key), at.astimezone(UTC)) for key, at in rows]

    async def since(self, at: datetime) -> dict[str, dict[str, str | None]]:
        """Per key, its events (event -> claimed text) of keys claimed since ``at``."""
        async with self.sessions() as session:
            recent = (
                select(notification_dispatches.c.message_key)
                .where(
                    notification_dispatches.c.event == "CLAIMED",
                    notification_dispatches.c.occurred_at >= at,
                )
                .scalar_subquery()
            )
            rows = await session.execute(
                select(
                    notification_dispatches.c.message_key,
                    notification_dispatches.c.event,
                    notification_dispatches.c.text,
                ).where(notification_dispatches.c.message_key.in_(recent))
            )
            result: dict[str, dict[str, str | None]] = {}
            for key, event, text in rows:
                result.setdefault(str(key), {})[str(event)] = text
            return result


# --------------------------------------------------------------------------
# Messages


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def chart_link(origin: str | None, signal: Any) -> str | None:
    """The desk's Charts view of the signal's coin and timeframe (Spot)."""
    if not origin or signal.market != "spot" or not signal.symbol.endswith("USDT"):
        return None
    instrument = f"{signal.symbol.removesuffix('USDT')}-USDT-SPOT"
    query = urlencode({"instrument": instrument, "timeframe": signal.timeframe})
    return f"{origin.rstrip('/')}/?{query}#charts"


def signal_text(signal: Any, origin: str | None) -> str:
    market = {"spot": "Spot", "usdm": "USD-M perpetual"}.get(
        signal.market, signal.market
    )
    close = next(
        (str(item.value) for item in signal.indicator_values if item.name == "close"),
        "not recorded",
    )
    lines = [
        PREFIX,
        f"Signal: {signal.side} · {signal.symbol} {market} · {signal.timeframe}",
        f"Candle close: {_iso(signal.candle_close_time)} · close {close}",
        f"Strategy: {signal.strategy_id} v{signal.strategy_version} · "
        f"stage {signal.validation_stage}",
    ]
    link = chart_link(origin, signal)
    lines.append(f"Chart: {link}" if link else "Chart: open Charts on the desk")
    lines.append(f"Signal id: {signal.signal_id}")
    return "\n".join(lines)


ALERT_LABELS = {
    "SCHEDULER_GAP": "scheduler gap",
    "ENGINE_FAILED": "engine run failed",
    "DATA_STALE": "data stale or unavailable",
    "GOLD_STALE": "gold not evaluated (daily check not running)",
}


def gold_key(signal: Any) -> str:
    """The name of the first look at the same gold signal (``paper_messages``)."""
    close = signal.candle_close_time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{GOLD}{signal.symbol}:{signal.side}:{close}:NEW"


def alert_text(kind: str, detail: str) -> str:
    return f"{PREFIX}\nALERT: {ALERT_LABELS[kind]}. {detail}"


def recovered_text(kind: str, opened: datetime, at: datetime) -> str:
    return (
        f"{PREFIX}\nRECOVERED: {ALERT_LABELS[kind]} (opened {_iso(opened)}) "
        f"cleared at {_iso(at)}."
    )


def summary_text(
    day: str,
    sides: Mapping[str, int],
    total: int,
    capped: bool,
    sent: int,
    health: str,
    next_close: datetime | None,
    open_alerts: Iterable[str],
    late: str = "",
    practice: str | None = None,
) -> str:
    count = f"{total}+" if capped else str(total)
    acting = [
        f"{side} {sides[side]}" for side in ("BUY", "SELL", "EXIT") if sides.get(side)
    ]
    if acting:
        head = (
            f"{count} signals in 24 h ({' · '.join(acting)} · NO_TRADE "
            f"{sides.get('NO_TRADE', 0)}); earned signals sent {sent}"
        )
    else:
        head = f"All quiet: {count} signals in 24 h, all NO_TRADE"
    alerts = sorted(open_alerts)
    nxt = "unknown" if next_close is None else _iso(next_close)
    return (
        f"{PREFIX}\nDaily summary {day}{late}: {head}; scheduler {health}; "
        f"open alerts: {', '.join(ALERT_LABELS[a] for a in alerts) or 'none'}; "
        f"next close {nxt}." + (f"\n{practice}" if practice else "")
    )


# --------------------------------------------------------------------------
# Notifier


class Notifier:
    def __init__(
        self,
        config: TelegramConfig,
        transport: Transport,
        dispatch: Dispatch,
        signals: Any,
        *,
        origin: str | None = None,
        scheduler: Any = None,
        practice: PracticeAlerts | None = None,
        practice_off: str | None = "PRACTICE_SIGNALS_NOT_RUNNING",
        gold: Callable[[datetime], Awaitable[GoldFreshness]] | None = None,
        quiet: Callable[[datetime], bool] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.config = config
        self.transport = transport
        self.dispatch = dispatch
        self.signals = signals
        self.origin = origin
        self.scheduler = scheduler
        self.practice = practice
        self.practice_off = None if practice is not None else practice_off
        self.gold = gold
        self.quiet = quiet  # true: no message has a sound now
        # With an evening summary, what is only for the record waits for it.
        self.holds = False
        self.holding = asyncio.Lock()
        self.papers: Any = None  # ``paper_messages.PaperMessages``, when it is on
        self.clock = clock
        self.sleep = sleep
        self.incidents: dict[str, datetime] = {}
        self.sent = 0
        self.failed = 0
        self.last_failure: str | None = None
        self.last_summary_date: str | None = None
        self._lock = asyncio.Lock()
        # Its own lock: a slow practice send never delays a signal or an alert.
        self._practice_lock = asyncio.Lock()
        self._recovered = asyncio.Event()
        self._tasks: set[asyncio.Task[None]] = set()

    def _scrub(self, text: str) -> str:
        return text.replace(self.config.token, "<redacted>")

    # -- sending ------------------------------------------------------------

    async def _deliver(
        self,
        key: str,
        text: str,
        *,
        repeat: bool = False,
        covers: Collection[str] = (),
        detail: str | None = None,
        late: tuple[datetime, str] | None = None,
        at: datetime | None = None,
    ) -> None:
        """Claim ``key``, then send with a bounded retry; record the outcome.
        ``late``: from that moment on the other text is sent. ``at``: the time to claim
        it with. ``repeat``: it may have arrived before, so it is marked.

        It is sent again as it is only when it is certain that Telegram did not get it.
        In doubt one marked copy follows, claimed by itself, and then nothing more."""

        def words() -> str:
            whole = text
            if late is not None and self.clock() >= late[0]:
                whole = late[1]
            return self._scrub(repeated(whole) if repeat else whole)

        extra: dict[str, Any] = {"covers": covers} if covers else {}
        if detail is not None:
            extra["detail"] = detail
        event = "REPEAT_CLAIMED" if repeat else "CLAIMED"
        if not await self.dispatch.claim(
            key, event, words(), at or self.clock(), **extra
        ):
            return
        waits = list(RETRY_DELAYS_SECONDS)
        while True:
            try:
                await self._send(key, words())
            except Exception as exc:  # noqa: BLE001 - recorded, never raised
                known = isinstance(exc, SendFailed)
                code = exc.code if isinstance(exc, SendFailed) else type(exc).__name__
                if not known or (isinstance(exc, SendFailed) and exc.doubt):
                    if repeat:
                        break
                    repeat = True
                    if not await self.dispatch.claim(
                        key, "REPEAT_CLAIMED", words(), self.clock()
                    ):
                        return
                    waits = waits or [RETRY_DELAYS_SECONDS[0]]
                elif not waits:
                    break
                await self.sleep(waits.pop(0))
            else:
                sent = "REPEAT_SENT" if repeat else "SENT"
                await self.dispatch.record(key, sent, self.clock())
                self.sent += 1
                return
        code = self._scrub(code)[:64]
        failed = "REPEAT_FAILED" if repeat else "FAILED"
        await self.dispatch.record(key, failed, self.clock(), code)
        self.failed += 1
        self.last_failure = code
        LOGGER.warning(
            "notification_send_failed", extra={"message_key": key, "code": code}
        )

    async def _send(self, key: str, text: str) -> None:
        """Only a red message has a sound, and none has one in the quiet hours."""
        dressed = dress(key, text)
        quiet = self.quiet is not None and self.quiet(self.clock())
        loud = dressed is not None and dressed.level == RED and not quiet
        await self.transport.send(text, silent=not loud, dressed=dressed)

    async def hold(
        self,
        key: str,
        line: str,
        covers: Collection[str] = (),
        detail: str | None = None,
    ) -> None:
        """Written down for the evening summary, not sent. ``line`` begins with "- "."""
        extra: dict[str, Any] = {"covers": covers} if covers else {}
        if detail is not None:
            extra["detail"] = detail
        async with self.holding:
            await self.dispatch.claim(
                key, "CLAIMED", self._scrub(line), self.clock(), **extra
            )
            await self.dispatch.record(key, "ABANDONED", self.clock(), HELD)

    def troubles(self) -> list[str]:
        """The open alerts, for the evening summary."""
        return [ALERT_LABELS[kind].split(" (")[0] for kind in sorted(self.incidents)]

    async def recover(self) -> None:
        """After a restart: restore open incidents, and re-send each
        unconfirmed signal or alert once."""
        try:
            async with self._lock:
                rows = await self.dispatch.since(self.clock() - RECOVERY_WINDOW)
                self._restore_incidents(rows)
                for key, events in sorted(rows.items()):
                    if key.startswith(MARK):  # a note of its own, never a message
                        continue
                    if {"SENT", "FAILED", "ABANDONED"} & events.keys():
                        continue
                    if "REPEAT_CLAIMED" in events:
                        if not {"REPEAT_SENT", "REPEAT_FAILED"} & events.keys():
                            # The one repeat was itself unconfirmed: never again.
                            await self.dispatch.record(
                                key, "ABANDONED", self.clock(), "REPEAT_UNCONFIRMED"
                            )
                        continue
                    text = events.get("CLAIMED") or ""
                    if not text.startswith(PREFIXES):  # held, or no message at all
                        await self.dispatch.record(
                            key, "ABANDONED", self.clock(), "UNCONFIRMED_NOT_RESENT"
                        )
                        continue
                    until = new_until(key)
                    late = None if until is None else (until, not_new(text))
                    await self._deliver(key, text, repeat=True, late=late)
        finally:
            self._recovered.set()

    def _restore_incidents(self, rows: Mapping[str, Any]) -> None:
        """An alert opened before a restart and not yet recovered is still open,
        so it is neither notified again nor left without its "recovered"."""
        opened: dict[str, datetime] = {}
        for key in rows:
            parts = key.split(":", 2)
            if len(parts) != 3 or parts[0] != "alert" or parts[1] not in ALERT_LABELS:
                continue
            stamp, _, state = parts[2].rpartition(":")
            if state != "open" or f"alert:{parts[1]}:{stamp}:recovered" in rows:
                continue
            try:
                moment = datetime.fromisoformat(stamp)
            except ValueError:
                continue
            if moment > opened.get(parts[1], datetime.min.replace(tzinfo=UTC)):
                opened[parts[1]] = moment
        for kind, moment in opened.items():
            self.incidents.setdefault(kind, moment)

    # -- after each scheduler tick -----------------------------------------

    def after_tick(
        self, runs: list[dict[str, Any]], missed: list[dict[str, Any]]
    ) -> None:
        """Called by the scheduler; the work runs in the background."""
        task = asyncio.get_running_loop().create_task(self.process(runs, missed))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def process(
        self, runs: list[dict[str, Any]], missed: list[dict[str, Any]]
    ) -> None:
        try:
            await self._recovered.wait()
            async with self._lock:
                for key, text in self._incident_messages(runs, missed):
                    await self._incident(key, text)
                for key, text in await self._gold_messages():
                    await self._incident(key, text)
                await self._send_earned()
        except Exception:  # noqa: BLE001 - never reaches the scheduler
            LOGGER.exception("notification_processing_failed")

    async def _incident(self, key: str, text: str) -> None:
        if self.holds and key.endswith(":recovered"):
            said = text.split("\n", 1)[1].removeprefix("RECOVERED: ")
            await self.hold(key, f"- {at(self.clock())} {said}")
        else:
            await self._deliver(key, text)

    def _open(self, kind: str, detail: str) -> list[tuple[str, str]]:
        if kind in self.incidents:
            return []
        opened = self.clock()
        self.incidents[kind] = opened
        return [(f"alert:{kind}:{opened.isoformat()}:open", alert_text(kind, detail))]

    def _clear(self, kind: str) -> list[tuple[str, str]]:
        opened = self.incidents.pop(kind, None)
        if opened is None:
            return []
        return [
            (
                f"alert:{kind}:{opened.isoformat()}:recovered",
                recovered_text(kind, opened, self.clock()),
            )
        ]

    def _incident_messages(
        self, runs: list[dict[str, Any]], missed: list[dict[str, Any]]
    ) -> list[tuple[str, str]]:
        messages: list[tuple[str, str]] = []
        if missed:
            closes = sorted({str(gap["candle_close_time"]) for gap in missed})
            messages += self._open(
                "SCHEDULER_GAP",
                f"{len(closes)} close(s) missed (latest {closes[-1]}); they are "
                "not run late. Check that the PC is awake and the API is running.",
            )
        for run in sorted(runs, key=lambda item: str(item.get("started_at"))):
            if run.get("kind") != "CLOSE":
                continue
            close = str(run.get("candle_close_time"))
            if not missed:
                messages += self._clear("SCHEDULER_GAP")
            engine = run.get("engine") or {}
            if "error" in engine:
                messages += self._open(
                    "ENGINE_FAILED",
                    f"The run at close {close} failed ({engine['error']}); "
                    "no signal was recorded for it.",
                )
            elif engine:
                messages += self._clear("ENGINE_FAILED")
            statuses = engine.get("statuses") or {}
            problems = (
                len(run.get("refresh_failed") or [])
                + int(statuses.get("UNAVAILABLE", 0))
                + int(engine.get("stale", 0))
            )
            if problems:
                messages += self._open(
                    "DATA_STALE",
                    f"At close {close}, {problems} pair(s) had stale or "
                    "unavailable data and gave no signal.",
                )
            elif engine and "error" not in engine:
                messages += self._clear("DATA_STALE")
        return messages

    async def _gold_messages(self) -> list[tuple[str, str]]:
        """GOLD_STALE opens when the daily check has not run and recovers once
        gold is evaluated again. A failed read changes nothing."""
        if self.gold is None:
            return []
        try:
            fresh = await self.gold(self.clock())
        except Exception:  # noqa: BLE001 - never stops the other messages
            LOGGER.exception("notification_gold_check_failed")
            return []
        if fresh.stale:
            return self._open("GOLD_STALE", fresh.alert_detail())
        return self._clear("GOLD_STALE")

    async def _send_earned(self) -> None:
        since = self.clock() - SCAN_WINDOW
        stored = await self.signals.created_since(since, SCAN_LIMIT)
        wanted = {f"signal:{item.signal_id}": item for item in stored if earned(item)}
        done = await self.dispatch.known(wanted.keys())
        told = await self.dispatch.known(
            [gold_key(item) for item in wanted.values() if item.symbol == GOLD_COIN],
            ("SENT", "REPEAT_SENT"),
        )
        for key, signal in wanted.items():
            if key not in done and gold_key(signal) not in told:
                await self._deliver(key, signal_text(signal, self.origin))

    # -- practice signals ----------------------------------------------------

    def after_practice(self) -> None:
        """Called by the practice engine after each run, every 5 minutes. A run
        still sending picks nothing up twice; the next one sees what is new."""
        if self.practice is None or self._practice_lock.locked():
            return
        task = asyncio.get_running_loop().create_task(self.process_practice())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def process_practice(self) -> None:
        if self.practice is None:
            return
        try:
            await self._recovered.wait()
            async with self._practice_lock:
                now = self.clock()
                found = await self.practice.changes(now)
                done = await self.dispatch.known([item.key for item in found])
                new = [item for item in found if item.key not in done]
                if self.holds:
                    for item in new:
                        if item.hold or now - item.at > LIVE:
                            await self.hold(item.key, item.held_line)
                            done.add(item.key)
                    new = [item for item in new if item.key not in done]
                old = [item for item in new if now - item.at > LIVE]
                if old:
                    keys = sorted(item.key for item in old)
                    name = hashlib.sha256("\n".join(keys).encode()).hexdigest()
                    await self._deliver(DIGEST_KEY + name, digest(old), covers=keys)
                live = [item for item in new if item not in old]
                grouped: set[str] = set()
                for members in groups(live):
                    keys = sorted(item.key for item in members)
                    grouped.update(keys)
                    name = (
                        GROUP_KEY + hashlib.sha256("\n".join(keys).encode()).hexdigest()
                    )
                    texts = group_texts(members)
                    for n, text in enumerate(texts, 1):
                        # The last part closes the members' keys: after a crash
                        # mid-way the next run sends the parts not yet claimed.
                        last = n == len(texts)
                        await self._deliver(
                            name if len(texts) == 1 else f"{name}:{n}of{len(texts)}",
                            text,
                            covers=keys if last else (),
                        )
                        await self.sleep(PRACTICE_PAUSE_SECONDS)
                for item in live:
                    if item.key not in grouped:
                        await self._deliver(item.key, item.text)
                        await self.sleep(PRACTICE_PAUSE_SECONDS)
        except Exception:  # noqa: BLE001 - never reaches the engine
            LOGGER.exception("notification_practice_failed")

    # -- daily summary -------------------------------------------------------

    async def run_forever(self) -> None:
        """Recover, then send the daily summary at its time (SCH1-style sleeps)."""
        while True:  # a database outage at start delays recovery, never skips it
            try:
                await self.recover()
                break
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - retried
                LOGGER.exception("notification_recovery_failed")
                await self.sleep(SLEEP_CHUNK_SECONDS)
        while True:
            try:
                await self.summary_if_due()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the timer alive
                LOGGER.exception("notification_summary_failed")
            await self.sleep(SLEEP_CHUNK_SECONDS)

    async def summary_if_due(self) -> bool:
        """The summary of the latest due time, once; "late" when the PC or the
        API was down at that time."""
        now = self.clock()
        due = datetime.combine(now.date(), self.config.summary_at, UTC)
        if now < due:
            due -= timedelta(days=1)
        day = due.date().isoformat()
        if self.last_summary_date == day:
            return False
        late = ""
        if now >= due + SUMMARY_GRACE:
            earlier = await self.dispatch.since(now - SUMMARY_HISTORY)
            known = {key for key in earlier if key.startswith("summary:")}
            if not known or f"summary:{day}" in known:
                self.last_summary_date = day
                return False
            late = f" (late: due {_iso(due)}, sent {_iso(now)})"
        async with self._lock:
            recent = await self.signals.created_since(
                now - timedelta(days=1), SUMMARY_LIMIT
            )
            sides: dict[str, int] = {}
            for item in recent:
                sides[item.side] = sides.get(item.side, 0) + 1
            keys = [f"signal:{item.signal_id}" for item in recent if earned(item)]
            sent = len(await self.dispatch.known(keys, ("SENT", "REPEAT_SENT")))
            health, next_close = "not running", None
            if self.scheduler is not None:
                health = self.scheduler.health()[0]
                next_close = self.scheduler.next_due_close
            text = summary_text(
                day,
                sides,
                len(recent),
                len(recent) >= SUMMARY_LIMIT,
                sent,
                health,
                next_close,
                self.incidents,
                late,
                await self._practice_summary(now),
            )
            await self._deliver(f"summary:{day}", text)
            # Marked only once the summary was claimed and sent (or recorded as
            # failed): a database error before that is retried in the grace.
            self.last_summary_date = day
        return True

    async def _practice_summary(self, now: datetime) -> str | None:
        """The summary is the owner's sign of life: it goes out without this."""
        if self.practice is None:
            return None
        try:
            return await self.practice.summary_line(now)
        except Exception:  # noqa: BLE001 - said in the message
            LOGGER.exception("notification_practice_summary_failed")
            return "Practice signals in 24 h: could not be read."

    def status(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "reason": None,
            "channel": "TELEGRAM_ONE_WAY",
            "daily_summary_utc": self.config.summary_at.strftime("%H:%M"),
            "sent": self.sent,
            "failed": self.failed,
            "last_failure": self.last_failure,
            "open_alerts": sorted(self.incidents),
            "practice_signals": {
                "enabled": self.practice is not None,
                "reason": self.practice_off,
                "min_stars": None if self.practice is None else self.practice.stars,
            },
            "paper_lists": None if self.papers is None else self.papers.status(),
            "last_summary_date": self.last_summary_date,
            "counts_scope": "IN_MEMORY_SINCE_API_START",
        }


def disabled_status(reason: str) -> dict[str, Any]:
    return {"enabled": False, "reason": reason, "channel": "TELEGRAM_ONE_WAY"}


async def send_test_message(config: TelegramConfig, transport: Transport) -> str:
    """``notify-test``: one message, nothing recorded; returns a safe status."""
    try:
        await transport.send(
            f"{PREFIX}\nTest message from your research platform: "
            "notifications reach this chat."
        )
    except SendFailed as exc:
        return f"NOT_SENT {exc.code}".replace(config.token, "<redacted>")
    except Exception as exc:  # noqa: BLE001 - reported by type only
        return f"NOT_SENT {type(exc).__name__}"
    return "SENT"
