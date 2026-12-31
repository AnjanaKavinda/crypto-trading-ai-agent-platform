"""`all-hours-paper-record-v1`: the file that the API reads, ``counted.json.gz``.

After each round the record's own program writes all it knows into this one file, whole
or not at all: every signal with its mark, and the four accounts trade by trade. The API
needs neither the prices nor the journal, and counts nothing again.

**The file holds everything, also what must stay hidden.** Only ``all_hours_shown`` may
read it for a screen, a list or a message.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Mapping
from dataclasses import dataclass, fields
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from trading_platform_api.research import all_hours_paper as ah
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.all_hours_rounds import (
    ENTRY,
    Program,
    provisional_from,
)
from trading_platform_api.research.broad_hand import HandLeg, HandTrade
from trading_platform_api.research.long_run import write_whole
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
COUNTED = "counted.json.gz"
_FIELDS = [one.name for one in fields(HandTrade)]
_MONEY = {"size", "risk", "gross", "funding", "cost_in", "cost_out", "market"}


@dataclass(frozen=True)
class Counted:
    """What one round knew."""

    facts: Mapping[str, Any]  # what the freeze and the start fix, for the head
    at: int  # when the round had counted
    end: int  # up to this 15m close
    provisional_from: str | None
    signals: Mapping[str, Mapping[str, Any]]  # name -> the signal with its mark
    accounts: Mapping[str, ah.Account]  # empty before the first count

    @property
    def start(self) -> int:
        return rec._parse(self.facts["start"])

    @property
    def last(self) -> int:
        return rec._parse(self.facts["end"])


# ---- there ---------------------------------------------------------------------------------


def _trade(trade: HandTrade) -> list[Any]:
    found: list[Any] = []
    for name in _FIELDS:
        value = getattr(trade, name)
        if name == "legs":
            value = [
                [x.coin, x.side, str(x.quantity), str(x.price_in), str(x.price_out)]
                for x in value
            ]
        elif name == "marks":
            value = [[day, str(one)] for day, one in value]
        found.append(str(value) if name in _MONEY else value)
    return found


def _account(account: ah.Account) -> dict[str, Any]:
    own = account.own_money
    return {
        "answers": [
            [
                a.key, a.entry, a.what, a.trade and _trade(a.trade),
                None if a.size is None else str(a.size),
                None if a.risk is None else str(a.risk), a.held,
            ]
            for a in account.answers
        ],
        "days": [[at, str(value)] for at, value in account.days],
        "no_more_from": account.no_more_from,
        "own_money": {
            "trades": sorted(own.trades),
            "highest": None if own.highest is None else str(own.highest),
            "nothing_left": own.nothing_left,
        },
    }  # fmt: skip


def signals_of(program: Program) -> dict[str, Any]:
    """Each signal with its mark, its evidence and how its answers came."""
    saved = program.saved
    found: dict[str, Any] = {}
    for name, row in saved.signals.items():
        found[name] = {
            **row,
            **saved.marks[name],
            "gone": name in saved.gone,
            "page": saved.pages.get(name),
            "told": {},
        }
    for (account, name, stage), told in saved.answers.items():
        found[name]["told"].setdefault(account, {})[stage] = {
            "first_at": rec._iso_ms(told[0][0]),
            "at": rec._iso_ms(told[-1][0]),
            "now": told[-1][1],
            "first": told[0][1] if stage == ENTRY and len(told) > 1 else None,
        }
    return found


def write(folder: Path, facts: Mapping[str, Any], program: Program) -> None:
    state, now = program.state, program.clock()
    end = program.terms.start if state is None else state.end
    body = {
        "record_id": ah.RECORD_ID,
        "facts": facts,
        "at": now,
        "end": end,
        "provisional_from": provisional_from(program.saved.store, end, now),
        "signals": signals_of(program),
        "accounts": {}
        if state is None
        else {key: _account(one) for key, one in state.accounts.items()},
    }
    raw = json.dumps(body, separators=(",", ":")).encode()
    write_whole(folder / COUNTED, gzip.compress(raw, 3, mtime=0))


# ---- and back ---------------------------------------------------------------------------------


def _key(raw: Any) -> ah.Key:
    member, coin, side, now = raw
    return member, coin, side, now


def _made(raw: list[Any]) -> HandTrade:
    given = dict(zip(_FIELDS, raw, strict=True))
    given |= {name: D(given[name]) for name in _MONEY}
    given["legs"] = tuple(
        HandLeg(coin, side, D(a), D(b), D(c)) for coin, side, a, b, c in given["legs"]
    )
    given["marks"] = tuple((day, D(value)) for day, value in given["marks"])
    return HandTrade(**given)


def _plan(key: str) -> ah.Plan:
    """The account's hours and the names of its rules. Its rules themselves are not
    needed where nothing is counted again."""
    names = [one.key for one in rec.MEMBERS] if key in "AB" else ["t1-4h"]
    members = cast(Mapping[str, ah.Member], dict.fromkeys(names))
    return ah.Plan(key, ah.HIS_HOURS if key == "B" else ah.ALL_HOURS, members, {})


def read(folder: Path) -> Counted:
    """Raises if the file is not there or not whole."""
    try:
        body = json.loads(gzip.decompress((folder / COUNTED).read_bytes()))
        if body["record_id"] != ah.RECORD_ID:
            raise ValueError
        start, last = (rec._parse(body["facts"][name]) for name in ("start", "end"))
        accounts = {}
        for name, one in body["accounts"].items():
            own = one["own_money"]
            accounts[name] = ah.Account(
                _plan(name), start, last, body["end"],
                [
                    ah.Answer(
                        _key(key), entry, what, trade and _made(trade),
                        None if size is None else D(size),
                        None if risk is None else D(risk),
                        tuple(_key(k) for k in held),
                    )
                    for key, entry, what, trade, size, risk, held in one["answers"]
                ],
                [(at, D(value)) for at, value in one["days"]],
                one["no_more_from"],
                ah.OwnMoney(
                    {_key(k) for k in own["trades"]}, [],
                    None if own["highest"] is None else D(own["highest"]),
                    own["nothing_left"],
                ),
            )  # fmt: skip
        return Counted(
            body["facts"], body["at"], body["end"], body["provisional_from"],
            body["signals"], accounts,
        )  # fmt: skip
    except FileNotFoundError:
        raise ReadOnlyError(f"NOT_COUNTED: {COUNTED} is not here") from None
    except (OSError, EOFError, ValueError, KeyError, TypeError):
        raise ReadOnlyError(f"BROKEN: {COUNTED}") from None
