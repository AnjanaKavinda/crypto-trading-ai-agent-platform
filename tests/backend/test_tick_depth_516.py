"""Tick-level order-book acquisition: key gate, secrecy, endpoints, coverage (#516).

Every key, answer, link and file here is SYNTHETIC and every HTTP call is mocked:
nothing reaches Binance.
"""

from __future__ import annotations

import ast
import gzip
import hashlib
import hmac
import io
import json
import logging
import re
import tarfile
import traceback
import zlib
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from trading_platform_api.research import __main__ as cli
from trading_platform_api.research import tick_depth as td

KEY = "SyntheticKeyForTests" * 3
SECRET = "SyntheticOtherHalf" * 3  # pragma: allowlist secret
LINK_PASS = "synthetic-link-pass"
HOST = "synthetic-bucket.s3.ap-northeast-1.amazonaws.com"
SAFE: dict[str, Any] = {
    "ipRestrict": True,
    "createTime": 1700000000000,
    "enableReading": True,
    "enableFixReadOnly": False,
    **dict.fromkeys(td.MUST_BE_FALSE, False),
}
DAY = date(2026, 12, 1)


@pytest.fixture
def env_file(tmp_path: Path) -> Path:
    path = tmp_path / ".env"
    path.write_text(f"{td.KEY_NAME}={KEY}\n{td.SECRET_NAME}={SECRET}\n", "utf-8")
    return path


def tar_gz(text: bytes = b"SYNTHETIC,header\n1,2\n") -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as archive:
        info = tarfile.TarInfo("synthetic.csv")
        info.size = len(text)
        archive.addfile(info, io.BytesIO(text))
    return raw.getvalue()


class OneShot(httpx.SyncByteStream):
    """A response body read once, as from a real connection."""

    def __init__(self, parts: list[bytes]) -> None:
        self.parts = parts

    def __iter__(self) -> Iterator[bytes]:
        yield from self.parts


class Fake:
    """Mocked Binance and file host; records every request."""

    def __init__(self, restrictions: Any = None) -> None:
        self.restrictions = SAFE if restrictions is None else restrictions
        self.requests: list[httpx.Request] = []
        self.files: dict[str, httpx.Response | bytes] = {}
        self.no_link: set[str] = set()
        self.link_answer: Callable[[str], httpx.Response | None] = lambda symbol: None
        self.url = f"https://{HOST}/synthetic/{{name}}?X-Amz-Signature={LINK_PASS}"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == HOST:
            return self.file(request)
        if request.url.path == td.RESTRICTIONS_PATH:
            return httpx.Response(200, json=self.restrictions)
        symbol = request.url.params["symbol"]
        answer = self.link_answer(symbol)
        if answer is not None:
            return answer
        day = datetime.fromtimestamp(
            int(request.url.params["startTime"]) // 1000, UTC
        ).date()
        rows = []
        while td._ms(day) <= int(request.url.params["endTime"]):
            if day.isoformat() not in self.no_link:
                name = td.file_name(symbol, day)
                url = self.url.format(name=name)
                rows.append({"day": day.isoformat(), "url": url})
            day += timedelta(days=1)
        return httpx.Response(200, json={"data": rows})

    def file(self, request: httpx.Request) -> httpx.Response:
        found = self.files.get(request.url.path.rsplit("/", 1)[-1], b"x" * 1234)
        if isinstance(found, httpx.Response):
            return found
        if "range" in request.headers:
            total = {"content-range": f"bytes 0-0/{len(found)}"}
            return httpx.Response(206, headers=total, content=found[:1])
        size = {"content-length": str(len(found))}
        return httpx.Response(200, headers=size, stream=OneShot([found]))

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


def run(argv: list[str], fake: Fake, **kwargs: Any) -> int:
    args = cli._parser().parse_args(argv)
    return td.run_command(
        args, transport=fake.transport, sleep=lambda _: None, **kwargs
    )


def coverage_args(env_file: Path, out: Path, symbols: str = "BTCUSDT") -> list[str]:
    return (
        f"tick-coverage --symbols {symbols} --from 2026-12-01 --to 2026-12-09".split()
        + ["--env-file", str(env_file), "--out", str(out)]
    )


def assert_no_secret(text: str) -> None:
    for secret in (KEY, SECRET, LINK_PASS, "signature=", "X-Amz"):
        assert secret not in text


# ---- the safety gate ---------------------------------------------------------------


def without(name: str) -> dict[str, Any]:
    return {k: v for k, v in SAFE.items() if k != name}


@pytest.mark.parametrize(
    ("restrictions", "named"),
    [
        *[({**SAFE, name: True}, name) for name in td.MUST_BE_FALSE],
        *[(without(name), name) for name in td.MUST_BE_FALSE],
        *[({**SAFE, name: "false"}, name) for name in td.MUST_BE_FALSE[:1]],
        ({**SAFE, "ipRestrict": False}, "ipRestrict"),
        (without("ipRestrict"), "ipRestrict"),
        ({**SAFE, "enableReading": False}, "enableReading"),
        ({**SAFE, "enableSomethingNew": True}, "enableSomethingNew"),
        ({**SAFE, "enableSomethingNew": None}, "enableSomethingNew"),
        ({**SAFE, "somethingNew": True}, "somethingNew"),
        ([], "unreadable"),
    ],
)
def test_gate_refuses_an_unsafe_key_before_any_data_call(
    restrictions: Any,
    named: str,
    env_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for argv in (
        coverage_args(env_file, tmp_path / "out"),
        ["tick-reduce", "--symbol", "BTCUSDT", "--day", "2026-12-01"]
        + ["--env-file", str(env_file), "--data", str(tmp_path / "data")],
    ):
        fake = Fake(restrictions)
        assert run(argv, fake) == 2
        captured = capsys.readouterr()
        assert "KEY_REFUSED" in captured.err and named in captured.err
        assert_no_secret(captured.out + captured.err)
        assert fake.paths() == [td.RESTRICTIONS_PATH]
    assert not (tmp_path / "out").exists() and not (tmp_path / "data").exists()


def test_a_safe_key_passes_and_only_booleans_are_returned() -> None:
    booleans = td.check_restrictions({**SAFE, "enableFixReadOnly": True})
    assert booleans["enableReading"] and booleans["ipRestrict"]
    assert all(isinstance(value, bool) for value in booleans.values())
    assert "createTime" not in booleans


def test_links_are_refused_without_a_passed_gate() -> None:
    fake = Fake()
    client = td.TickClient(td.Credentials(KEY, SECRET), fake.transport)
    with pytest.raises(td.TickDataError, match="permissions were not checked"):
        client.links("BTCUSDT", DAY, DAY)
    assert fake.requests == []


def test_key_comes_only_from_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(td.KEY_NAME, KEY)
    monkeypatch.setenv(td.SECRET_NAME, SECRET)
    with pytest.raises(td.TickDataError, match="is not set"):
        td.load_credentials(tmp_path / ".env")
    bad = tmp_path / "bad.env"
    bad.write_text(f"{td.KEY_NAME}={KEY}é\n{td.SECRET_NAME}={SECRET}\n", "utf-8")
    with pytest.raises(td.TickDataError, match="malformed") as caught:
        td.load_credentials(bad)
    assert_no_secret(str(caught.value))


# ---- secrets -----------------------------------------------------------------------


def test_requests_are_signed_and_the_key_stays_off_the_file_host(
    env_file: Path, tmp_path: Path
) -> None:
    fake = Fake()
    assert run(coverage_args(env_file, tmp_path / "out"), fake) == 0
    for request in fake.requests:
        if request.url.host == HOST:
            assert KEY not in str(request.headers)
            assert request.headers["range"] == "bytes=0-0"
            continue
        assert request.headers["x-mbx-apikey"] == KEY
        query, _, signature = request.url.query.decode().rpartition("&signature=")
        expected = hmac.new(SECRET.encode(), query.encode(), hashlib.sha256)
        assert signature == expected.hexdigest()


def test_secrets_never_reach_output_logs_or_the_report(
    env_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Another test's logging set-up may have disabled it; start from enabled.
    monkeypatch.setattr(logging.getLogger("httpx"), "disabled", False)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="httpx")
    assert run(coverage_args(env_file, tmp_path / "out"), Fake()) == 0
    captured = capsys.readouterr()
    written = "".join(p.read_text("utf-8") for p in (tmp_path / "out").iterdir())
    assert_no_secret(captured.out + captured.err + caplog.text + written)
    assert not logging.getLogger("httpx").disabled  # restored afterwards


def _chain(exc: BaseException | None) -> list[BaseException]:
    chain = []
    while exc is not None:
        chain.append(exc)
        exc = exc.__cause__ or exc.__context__
    return chain


@pytest.mark.parametrize("stage", ["gate", "links", "probe", "download"])
def test_exceptions_hold_no_secret_and_no_original_request(
    stage: str, tmp_path: Path
) -> None:
    fake = Fake()

    def boom(request: httpx.Request) -> httpx.Response:
        target = {"gate": td.RESTRICTIONS_PATH, "links": td.LINK_PATH}.get(stage)
        if request.url.path == target or (target is None and request.url.host == HOST):
            raise httpx.ConnectError(f"failed {request.url} {KEY}", request=request)
        return fake(request)

    creds = td.Credentials(KEY, SECRET)
    client = td.TickClient(creds, httpx.MockTransport(boom), lambda _: None)
    with pytest.raises(td.TickDataError, match="NETWORK_ERROR") as caught:
        client.check_key()
        link = client.links("BTCUSDT", DAY, DAY)[DAY]
        assert_no_secret(repr(link))
        if stage == "probe":
            client.probe(link)
        client.download(link, tmp_path / "raw", 0)
    assert_no_secret("".join(traceback.format_exception(caught.value)))
    assert [type(item) for item in _chain(caught.value)] == [td.TickDataError]
    assert_no_secret(repr(creds) + str(creds) + repr(client))


def test_a_download_broken_midway_holds_no_request(tmp_path: Path) -> None:
    class Broken(httpx.SyncByteStream):
        def __iter__(self) -> Any:
            yield b"x"
            raise httpx.ReadError(f"broken {KEY}")

    fake = Fake()
    fake.files[td.file_name("BTCUSDT", DAY)] = httpx.Response(
        200, headers={"content-length": "9"}, stream=Broken()
    )
    client = td.TickClient(td.Credentials(KEY, SECRET), fake.transport, lambda _: None)
    client.check_key()
    link = client.links("BTCUSDT", DAY, DAY)[DAY]
    with pytest.raises(td.TickDataError, match="ReadError") as caught:
        client.download(link, tmp_path / "raw", 0)
    assert [type(item) for item in _chain(caught.value)] == [td.TickDataError]


def test_binance_error_text_is_not_repeated(
    env_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = Fake()
    fake.link_answer = lambda symbol: httpx.Response(
        401, json={"code": -2015, "msg": f"bad {KEY}"}
    )
    assert run(coverage_args(env_file, tmp_path / "out"), fake) == 2
    captured = capsys.readouterr()
    assert "HTTP 401, code -2015" in captured.err
    assert_no_secret(captured.out + captured.err)


# ---- endpoints ---------------------------------------------------------------------


def test_module_names_no_forbidden_endpoint() -> None:
    source = Path(td.__file__).read_text("utf-8")
    allowed = {"/sapi/v1/account/apiRestrictions", "/sapi/v1/futures/histDataLink"}
    assert set(td.SIGNED_PATHS) == allowed
    assert set(re.findall(r"/(?:sapi|api|fapi|dapi|eapi|papi)/[\w/]+", source)) == (
        allowed
    )
    for forbidden in (
        "/order",
        "/withdraw",
        "/transfer",
        "/leverage",
        "/margin",
        "/capital",
        "/sub-account",
        "/ipRestriction",
        "listenKey",
        "ws-api",
        "wss:",
    ):
        assert forbidden.lower() not in source.lower(), forbidden
    tree = ast.parse(source)
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not called & {"post", "put", "patch", "delete", "request", "send"}
    streams = re.findall(r"\.stream\(\s*\"(\w+)\"", source)
    assert streams == ["GET"]


def test_client_refuses_any_other_path() -> None:
    fake = Fake()
    client = td.TickClient(td.Credentials(KEY, SECRET), fake.transport)
    client.check_key()
    with pytest.raises(td.TickDataError, match="two read-only paths"):
        client._signed_get("/sapi/v1/account/info", {})
    assert fake.paths() == [td.RESTRICTIONS_PATH]


# ---- coverage ----------------------------------------------------------------------


def test_coverage_report_shape(
    env_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = Fake()
    fake.no_link = {"2026-12-02"}
    fake.files["BTCUSDT_T_DEPTH_2026-12-03.tar.gz"] = httpx.Response(403)
    fake.files["BTCUSDT_T_DEPTH_2026-12-04.tar.gz"] = httpx.Response(503)
    fake.link_answer = lambda symbol: (
        httpx.Response(400, json={"code": -1121, "msg": "x"})
        if symbol == "XAUUSDT"
        else None
    )
    argv = coverage_args(env_file, tmp_path / "out", "BTCUSDT,XAUUSDT")
    assert run(argv, fake) == 0
    path = tmp_path / "out" / "tick-coverage-2026-12-01-2026-12-09.json"
    report = json.loads(path.read_text("utf-8"))
    assert set(report) == {"data_type", "from", "to", "summary", "days"}
    assert report["data_type"] == "T_DEPTH" and len(report["days"]) == 18
    rows = {(r["symbol"], r["day"]): r for r in report["days"]}
    assert rows["BTCUSDT", "2026-12-01"] == {
        "symbol": "BTCUSDT",
        "day": "2026-12-01",
        "status": "AVAILABLE",
        "bytes": 1234,
        "reason": None,
    }
    expected = {2: ("NOT_AVAILABLE", "NO_LINK"), 3: ("NOT_AVAILABLE", "HTTP_403")}
    expected[4] = ("UNKNOWN", "HTTP_503")  # never reported as "not available"
    for number, (status, reason) in expected.items():
        row = rows["BTCUSDT", f"2026-12-0{number}"]
        assert (row["status"], row["reason"], row["bytes"]) == (status, reason, None)
    assert report["summary"]["BTCUSDT"] == {
        "days": 9,
        "available": 6,
        "not_available": 2,
        "unknown": 1,
        "bytes": 6 * 1234,
        "first_available": "2026-12-01",
        "last_available": "2026-12-09",
    }
    assert report["summary"]["XAUUSDT"]["unknown"] == 9
    assert "code -1121" in rows["XAUUSDT", "2026-12-01"]["reason"]
    # 9 days = two requests (7 + 2) a symbol, each for T_DEPTH.
    asked = [r for r in fake.requests if r.url.path == td.LINK_PATH]
    assert len(asked) == 4
    assert {r.url.params["dataType"] for r in asked} == {"T_DEPTH"}
    assert "BTCUSDT: 6 of 9 days available" in capsys.readouterr().out


@pytest.mark.parametrize(
    "url",
    [
        "http://" + HOST + "/{name}",
        "https://example.invalid/{name}",
        "https://" + HOST + "/ETHUSDT_T_DEPTH_2026-12-01.tar.gz",
    ],
)
def test_an_unexpected_link_is_refused(url: str) -> None:
    fake = Fake()
    fake.url = url
    client = td.TickClient(td.Credentials(KEY, SECRET), fake.transport, lambda _: None)
    client.check_key()
    with pytest.raises(td.TickDataError, match="UNEXPECTED_LINK"):
        client.links("BTCUSDT", DAY, DAY)


def test_unfinished_days_and_bad_symbols_make_no_request(env_file: Path) -> None:
    for extra in (
        "--symbols BTCUSDT --from 2026-12-02 --to 2026-12-01",
        "--symbols BTCUSDT --from 2026-12-01 --to 2999-01-01",
        "--symbols BTC/USDT --from 2026-12-01 --to 2026-12-01",
    ):
        fake = Fake()
        argv = ["tick-coverage", *extra.split(), "--env-file", str(env_file)]
        assert run(argv, fake) == 2 and fake.requests == []


# ---- one day -----------------------------------------------------------------------


def reduce_args(env_file: Path, data: Path) -> list[str]:
    return ["tick-reduce", "--symbol", "BTCUSDT", "--day", "2026-12-01"] + [
        "--env-file",
        str(env_file),
        "--data",
        str(data),
    ]


def test_one_day_is_verified_recorded_and_deleted(
    env_file: Path, tmp_path: Path
) -> None:
    fake, data, raw = Fake(), tmp_path / "data", tar_gz()
    fake.files[td.file_name("BTCUSDT", DAY)] = raw
    assert run(reduce_args(env_file, data), fake, floor=0) == 0
    (line,) = td.manifest_path(data).read_text("utf-8").splitlines()
    assert_no_secret(line)
    entry = json.loads(line)
    assert entry["status"] == "VERIFIED_NOT_REDUCED" and entry["features"] is None
    assert entry["raw_bytes"] == len(raw)
    assert entry["raw_sha256"] == hashlib.sha256(raw).hexdigest()
    assert entry["members"] == [
        {"name": "synthetic.csv", "bytes": 21, "first_line": "SYNTHETIC,header"}
    ]
    assert list((data / "tmp").iterdir()) == []


def _bad_crc() -> bytes:
    raw = bytearray(tar_gz())
    raw[-8] ^= 0xFF  # the gzip trailer's checksum
    return bytes(raw)


def _bad_stream() -> bytes:
    """A whole archive and padding, then an invalid block (raises zlib.error)."""
    packer = zlib.compressobj(wbits=31)
    good = packer.compress(gzip.decompress(tar_gz()) + bytes(1 << 20))
    return good + packer.flush(zlib.Z_FULL_FLUSH) + b"\xff" * 32


@pytest.mark.parametrize(
    "content",
    [
        b"not an archive",
        tar_gz()[:-30],
        _bad_crc(),
        _bad_stream(),
        gzip.compress(b""),
        tar_gz(b""),
    ],
    ids=["not-gzip", "cut-short", "bad-crc", "bad-stream", "empty", "empty-member"],
)
def test_a_bad_file_is_refused_and_deleted(
    content: bytes, env_file: Path, tmp_path: Path
) -> None:
    fake, data = Fake(), tmp_path / "data"
    fake.files[td.file_name("BTCUSDT", DAY)] = content
    assert run(reduce_args(env_file, data), fake, floor=0) == 2
    assert not td.manifest_path(data).exists()
    assert list((data / "tmp").iterdir()) == []


def test_free_space_floor_stops_the_download(
    env_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(reduce_args(env_file, tmp_path), Fake(), floor=10**18) == 2
    assert "FREE_SPACE_FLOOR" in capsys.readouterr().err
    assert list((tmp_path / "tmp").iterdir()) == []
