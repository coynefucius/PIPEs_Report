import gzip
from datetime import date

import httpx
import pytest

from pipereport.edgar.client import (EdgarClient, EdgarHTTPError, EdgarThrottledError, NotFoundError,
                                     UndeclaredUserAgentError)
from pipereport.ratelimit import RateLimiter
from pipereport.storage.rawstore import HttpCache, RawStore

UA = "Test Org ops@example.org"


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def make_client(tmp_path, handler, ua=UA, **kw):
    """Client whose backoff sleeps go to `sleeps` and whose limiter runs on a fake clock."""
    sleeps = []
    clk = FakeClock()
    lim = RateLimiter(rate=1000, burst=1, clock=clk, sleep=clk.sleep)
    c = EdgarClient(ua, lim, HttpCache(tmp_path / "cache"), RawStore(tmp_path / "raw"),
                    transport=httpx.MockTransport(handler), sleep=sleeps.append,
                    fetch_log_dir=tmp_path / "logs", today=lambda: date(2026, 12, 1), **kw)
    c.clock = clk
    return c, sleeps


def test_sends_declared_user_agent_and_decodes_gzip(tmp_path):
    seen = {}

    def handler(req):
        seen["ua"] = req.headers["user-agent"]
        seen["ae"] = req.headers["accept-encoding"]
        return httpx.Response(200, content=gzip.compress(b'{"cik": "1"}'), headers={"content-encoding": "gzip"})

    c, _ = make_client(tmp_path, handler)
    assert c.submissions(1) == {"cik": "1"}
    assert seen["ua"] == UA and "gzip" in seen["ae"]
    assert (tmp_path / "logs").exists()


def test_refuses_www_without_declared_ua(tmp_path):
    calls = []
    c, _ = make_client(tmp_path, lambda r: calls.append(r) or httpx.Response(200), ua=None)
    with pytest.raises(UndeclaredUserAgentError):
        c.daily_index(date(2026, 11, 30))
    assert calls == []  # never even sent


def test_sec_undeclared_403_is_not_retried(tmp_path):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(403, content=b"<title>Your Request Originates from an Undeclared Automated Tool</title>")

    c, _ = make_client(tmp_path, handler)
    with pytest.raises(UndeclaredUserAgentError):
        c.submissions(1)
    assert len(calls) == 1


def test_throttle_pauses_for_full_cooldown_then_resumes(tmp_path):
    responses = iter([httpx.Response(429, headers={"retry-after": "7"}),
                      httpx.Response(403, content=b"Request Rate Threshold Exceeded"),
                      httpx.Response(503), httpx.Response(200, content=b"{}")])
    c, sleeps = make_client(tmp_path, lambda r: next(responses))
    assert c.submissions(1) == {}
    assert c.stats["cooldowns"] == 2
    # each throttle waits out the full 600 s cooldown on the shared limiter, not the 7 s Retry-After
    assert sum(1 for s in c.clock.sleeps if s >= 599) == 2
    assert len(sleeps) == 1 and c.stats["retries"] == 1  # the 503 uses ordinary short backoff


def test_stops_after_max_cooldowns(tmp_path):
    c, _ = make_client(tmp_path, lambda r: httpx.Response(429), max_cooldowns=3)
    with pytest.raises(EdgarThrottledError):
        c.submissions(1)
    assert c.stats["cooldowns"] == 3


def test_gives_up_after_max_retries(tmp_path):
    c, sleeps = make_client(tmp_path, lambda r: httpx.Response(503), max_retries=3)
    with pytest.raises(EdgarHTTPError):
        c.submissions(1)
    assert len(sleeps) == 3
    assert all(s <= 120 for s in sleeps)


def test_404_daily_index_returns_none(tmp_path):
    c, _ = make_client(tmp_path, lambda r: httpx.Response(404))
    assert c.daily_index(date(2026, 11, 28)) is None
    with pytest.raises(NotFoundError):
        c.submissions(1)


def test_caching(tmp_path, fixtures):
    calls = []
    body = (fixtures / "master.20261130.idx").read_bytes()

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(200, content=body)

    c, _ = make_client(tmp_path, handler)
    old = date(2026, 11, 20)
    assert c.daily_index(old) == c.daily_index(old)  # immutable past index: one request
    assert len(calls) == 1
    assert calls[0].endswith("/daily-index/2026/QTR4/master.20261120.idx")


def test_filing_files_go_to_raw_store_once(tmp_path, fixtures):
    calls = []
    body = (fixtures / "0000000001-26-000001.hdr.sgml").read_bytes()

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(200, content=body)

    c, _ = make_client(tmp_path, handler)
    t1 = c.filing_header_sgml(1, "0000000001-26-000001")
    t2 = c.filing_header_sgml("0000000001", "000000000126000001")
    assert t1 == t2 and "<ITEMS>3.02" in t1
    assert calls == ["https://www.sec.gov/Archives/edgar/data/1/000000000126000001/0000000001-26-000001.hdr.sgml"]
    assert c.stats["raw_hits"] == 1
    assert (tmp_path / "raw/edgar/1/0000000001-26-000001/0000000001-26-000001.hdr.sgml").exists()


def test_efts_params(tmp_path):
    seen = []

    def handler(req):
        seen.append(req.url)
        return httpx.Response(200, content=b'{"hits": {"hits": [], "total": {"value": 0}}}')

    c, _ = make_client(tmp_path, handler)
    c.efts(forms=["8-K"], startdt=date(2026, 11, 30), enddt=date(2026, 11, 30), from_=100)
    q = dict(seen[0].params)
    assert q == {"forms": "8-K", "dateRange": "custom", "startdt": "2026-11-30", "enddt": "2026-11-30", "from": "100"}
