"""Focused tests for the #711 level-1atr exit (owner-answer:711-levelstop).

Definition in claude-question:711-levelstop. All prices are SYNTHETIC.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from pathlib import Path

from test_short_term_exits_711 import _bar, _book, _step
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import short_term as st

D = Decimal
RULE = st.MANAGED_EXITS["level-1atr"]


def _enter(book: if1.Book, level: str, side: int = 1, at: str = "100") -> dict:
    book.enter("BTCUSDT", _bar(0, at, at, at, at), side, D(2))  # A = 1
    held = book.positions["BTCUSDT"]
    return st.new_state(held.fill, D(2), held.stop, D(level))


def test_level_stop_tightens_from_the_entry_bar_and_never_loosens(
    tmp_path: Path,
) -> None:
    with localcontext() as context:
        context.prec = st.PRECISION
        # Tighter: L = 99.5, so L - A = 98.5 sits above S0 = fill - 2 = 98.03.
        book = _book(tmp_path)
        state = _enter(book, "99.5")
        assert st.managed_stop(1, state, RULE) == D("98.5")
        out = _step(book, state, RULE, _bar(0, "100", "100.2", "98.4", "99"))
        assert out is not None and out.reason == "STOP"  # active in the entry bar
        # Looser: L = 98.5, L - A = 97.5 is below S0, so S0 applies.
        book = _book(tmp_path)
        state = _enter(book, "98.5")
        assert st.managed_stop(1, state, RULE) == state["s0"]
        assert _step(book, state, RULE, _bar(0, "100", "100.2", "98.1", "99")) is None
        # Shorts mirror: min(S0, L + A).
        book = _book(tmp_path)
        state = _enter(book, "100.5", side=-1)
        assert st.managed_stop(-1, state, RULE) == D("101.5")


def test_fill_beyond_the_level_stop_uses_only_s0(tmp_path: Path) -> None:
    with localcontext() as context:
        context.prec = st.PRECISION
        # The bar after the signal opens far back through the level: the fill
        # (about 100.03) is below L - A = 101, so only S0 = fill - 2 applies.
        book = _book(tmp_path)
        state = _enter(book, "102")
        assert st.managed_stop(1, state, RULE) == state["s0"]
        assert _step(book, state, RULE, _bar(0, "100", "100.5", "98.5", "99")) is None
        # Exactly at the level stop counts as beyond it.
        book = _book(tmp_path)
        state = _enter(book, "101")
        state["fill"] = D(100)  # pin the fill exactly at L - A
        assert st.managed_stop(1, state, RULE) == state["s0"]


def test_same_bar_new_high_and_level_stop_takes_the_stop(tmp_path: Path) -> None:
    with localcontext() as context:
        context.prec = st.PRECISION
        book = _book(tmp_path)
        state = _enter(book, "99.5")
        held = book.positions["BTCUSDT"]
        expected = if1.Book.value(held, D("98.5"))
        out = _step(book, state, RULE, _bar(0, "100", "104", "98.5", "103"))
        assert out is not None and out.reason == "STOP"
        assert out.net_return == expected  # out at the stop, costs included
        # A bar opening through the level stop exits at the open.
        book = _book(tmp_path)
        state = _enter(book, "99.5")
        assert _step(book, state, RULE, _bar(0, "100", "100.5", "99", "100")) is None
        out = _step(book, state, RULE, _bar(1, "98", "98.6", "97.9", "98.2"))
        assert out is not None and out.reason == "STOP_GAP"
