"""Binance announcements reader, best-effort (#516 event calendar, PR 2).

``owner-answer:event-calendar-defaults`` on #516: Binance's only documented
announcement feed (the ``com_announcement_en`` WebSocket) needs an API key and
a signature, so it is not used. The owner accepted the **undocumented**
binance.com website list instead, as best-effort:

    GET https://www.binance.com/bapi/apex/v1/public/apex/cms/article/list/query
        ?type=1&catalogId=<id>&pageNo=1&pageSize=<n>

Public, keyless, read-only: no API key, no signature, no cookies, no account or
order route. The endpoint can change or disappear without notice, so every
problem fails closed as ``UNAVAILABLE`` with a reason (all catalogs or none:
a partial list is never served as complete) and never blocks anything else.

Each item is tagged with the owner's markets it affects, by a versioned rule
(``TAG_RULE_VERSION``): a ticker or coin-name match in the title gives those
markets; a USDⓈ-M futures maintenance notice with no ticker gives
``all USDⓈ-M``; a futures contract change that names none of the markets
(tick size, margin tiers, leverage, funding, settlement, contract
specifications, delisting or launch of contracts) and names no other pair gives
``USDⓈ-M — coins not named, open to check`` (v2, owner review of #736);
anything else is ``none of yours``. News — not evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

BASE_URL = "https://www.binance.com"
LIST_PATH = "/bapi/apex/v1/public/apex/cms/article/list/query"
ARTICLE_URL = BASE_URL + "/en/support/announcement/{code}"
# Catalogs that carry listings, delistings, maintenance and contract changes.
CATALOGS: dict[int, str] = {
    48: "listing",
    49: "news",  # Binance news: Futures contract launches and changes
    157: "maintenance",
    161: "delisting",
}
PAGE_SIZE = 20
TIMEOUT_SECONDS = 10.0
MAX_BYTES = 2_000_000
USER_AGENT = "trading-platform-research/1 (read-only announcements)"
SOURCE_LABEL = "binance.com website announcement list (undocumented; best-effort)"
SUCCESS_CODE = "000000"

TAG_RULE_VERSION = "announcement-tags-v2"
MARKETS = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "BNBUSDT",
    "DOGEUSDT",
    "XAUUSDT",
)
ALL_USDM = "all USDⓈ-M"
NONE_OF_YOURS = "none of yours"
USDM_UNNAMED = "USDⓈ-M — coins not named, open to check"
_BASES = {market.removesuffix("USDT"): market for market in MARKETS}
# A ticker on its own or as a pair (BTC, BTCUSDT, BTC/USDT), not inside a
# longer ticker (BTCDOM, 1000BTC, WBTC) and not as the quote of another pair
# (the BTC in DOGE/BTC). Tickers are matched case-sensitively.
_TICKER = re.compile(
    r"(?<![A-Za-z0-9/])(" + "|".join(_BASES) + r")(?:/?USD[TC])?(?![A-Za-z0-9])"
)
_NAMES = {
    "bitcoin": "BTCUSDT",
    "ethereum": "ETHUSDT",
    "solana": "SOLUSDT",
    "dogecoin": "DOGEUSDT",
    "gold": "XAUUSDT",
}
_NAME = re.compile(r"\b(" + "|".join(_NAMES) + r")\b", re.IGNORECASE)
_FUTURES = re.compile(
    r"USD[ⓈS][-‑ ]?(M|Margined)\b|\bFutures\b|\bDerivatives\b", re.IGNORECASE
)
_MAINTENANCE = re.compile(
    r"\bmaintenance\b|\bupgrade\b|\bsuspen(d|sion)\b|\bdowntime\b", re.IGNORECASE
)
# A contract change on USD-M futures (v2): it may touch the owner's markets
# even when the title names no coin.
_CONTRACT_CHANGE = re.compile(
    r"\btick sizes?\b|\bmargin tiers?\b|\bleverage\b|\bfunding\b|\bsettle"
    r"|\bcontract specifications?\b|\bdelist|\blaunch|\bmultiple\b|\bcontracts?\b",
    re.IGNORECASE,
)
# Any pair named in the title (XYZUSDT, 1000PEPEUSDC): a contract change that
# names only other coins' contracts is not open to check.
_ANY_PAIR = re.compile(r"(?<![A-Za-z0-9])[A-Z0-9]{2,20}USD[TC](?![A-Za-z0-9])")
_CODE = re.compile(r"^[A-Za-z0-9]{8,64}$")
_EARLIEST_MS = int(datetime(2017, 1, 1, tzinfo=UTC).timestamp() * 1000)


class AnnouncementsUnavailable(Exception):
    """The list could not be read in the expected form; nothing is served."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Announcement:
    code: str
    title: str
    published: datetime
    catalog_id: int
    catalog_name: str
    category: str
    affects: tuple[str, ...]

    @property
    def tag(self) -> str:
        if self.affects == (ALL_USDM,):
            return "all_usdm"
        if self.affects == (USDM_UNNAMED,):
            return "usdm_unnamed"
        return "markets" if self.affects else "none_of_yours"


def affected_markets(title: str) -> tuple[str, ...]:
    """The owner's markets an announcement title affects (TAG_RULE_VERSION)."""
    found = {_BASES[m.group(1)] for m in _TICKER.finditer(title)}
    found |= {_NAMES[m.group(1).lower()] for m in _NAME.finditer(title)}
    if found:
        return tuple(market for market in MARKETS if market in found)
    if _FUTURES.search(title):
        if _MAINTENANCE.search(title):
            return (ALL_USDM,)
        if _CONTRACT_CHANGE.search(title) and not _ANY_PAIR.search(title):
            return (USDM_UNNAMED,)
    return ()


def parse_catalog(payload: Any, catalog_id: int) -> list[Announcement]:
    """Validate one catalog response; anything unexpected refuses it."""

    def bad(detail: str) -> AnnouncementsUnavailable:
        return AnnouncementsUnavailable(
            "ANNOUNCEMENTS_UNEXPECTED_SHAPE", f"catalog {catalog_id}: {detail}"
        )

    if not isinstance(payload, dict) or payload.get("code") != SUCCESS_CODE:
        code = payload.get("code") if isinstance(payload, dict) else None
        raise bad(f"response code {code!r} is not {SUCCESS_CODE}")
    data = payload.get("data")
    catalogs = data.get("catalogs") if isinstance(data, dict) else None
    if not isinstance(catalogs, list):
        raise bad("no catalogs list")
    match = [
        c for c in catalogs if isinstance(c, dict) and c.get("catalogId") == catalog_id
    ]
    if len(match) != 1:
        raise bad("the requested catalog is not in the response")
    catalog = match[0]
    name = catalog.get("catalogName")
    articles = catalog.get("articles")
    if not isinstance(name, str) or not isinstance(articles, list):
        raise bad("catalog without a name or an articles list")
    items = []
    for article in articles:
        if not isinstance(article, dict):
            raise bad("an article is not an object")
        code, title, released = (
            article.get("code"),
            article.get("title"),
            article.get("releaseDate"),
        )
        if not isinstance(code, str) or not _CODE.match(code):
            raise bad(f"bad article code {code!r}")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise bad(f"article {code}: bad title")
        if (
            isinstance(released, bool)
            or not isinstance(released, int)
            or released < _EARLIEST_MS
        ):
            raise bad(f"article {code}: bad releaseDate {released!r}")
        title = " ".join(title.split())
        items.append(
            Announcement(
                code=code,
                title=title,
                published=datetime.fromtimestamp(released / 1000, tz=UTC),
                catalog_id=catalog_id,
                catalog_name=name,
                category=CATALOGS[catalog_id],
                affects=affected_markets(title),
            )
        )
    return items


async def fetch_announcements(client: httpx.AsyncClient) -> list[Announcement]:
    """Read every catalog (newest page only), newest first, de-duplicated."""
    items: dict[str, Announcement] = {}
    for catalog_id in CATALOGS:
        params: dict[str, str | int] = {
            "type": 1,
            "catalogId": catalog_id,
            "pageNo": 1,
            "pageSize": PAGE_SIZE,
        }
        try:
            response = await client.get(
                BASE_URL + LIST_PATH,
                params=params,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
        except httpx.TimeoutException as exc:
            raise AnnouncementsUnavailable(
                "ANNOUNCEMENTS_TIMEOUT", f"catalog {catalog_id}: no answer in time"
            ) from exc
        except httpx.RequestError as exc:
            raise AnnouncementsUnavailable(
                "ANNOUNCEMENTS_UNREACHABLE",
                f"catalog {catalog_id}: {type(exc).__name__}",
            ) from exc
        if response.status_code != 200:
            raise AnnouncementsUnavailable(
                "ANNOUNCEMENTS_HTTP_ERROR",
                f"catalog {catalog_id}: HTTP {response.status_code}",
            )
        if len(response.content) > MAX_BYTES:
            raise AnnouncementsUnavailable(
                "ANNOUNCEMENTS_UNEXPECTED_SHAPE",
                f"catalog {catalog_id}: response larger than {MAX_BYTES} bytes",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise AnnouncementsUnavailable(
                "ANNOUNCEMENTS_UNEXPECTED_SHAPE", f"catalog {catalog_id}: not JSON"
            ) from exc
        for item in parse_catalog(payload, catalog_id):
            items.setdefault(item.code, item)
    return sorted(items.values(), key=lambda a: (a.published, a.code), reverse=True)
