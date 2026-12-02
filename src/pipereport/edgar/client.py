"""EDGAR HTTP client.

- Declared User-Agent on every request (SEC fair access); refuses to call www.sec.gov without one.
- One shared token bucket (≤ 8 req/s by default) across all SEC hosts and all processes.
- gzip/deflate accepted and decoded by httpx.
- Exponential backoff with jitter on 429 / 5xx / rate-limit 403, honouring Retry-After.
- Filing files go to the immutable RawStore (fetched once, ever); everything else goes through
  the TTL HttpCache.
- Every network request is appended to logs/fetch_YYYYMMDD.jsonl for request accounting.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from ..config import Settings, user_agent_is_declared
from ..ratelimit import RateLimiter
from ..storage.rawstore import HttpCache, RawStore, normalize_accession

WWW = "https://www.sec.gov"
DATA = "https://data.sec.gov"
EFTS = "https://efts.sec.gov/LATEST/search-index"

RETRYABLE = {429, 500, 502, 503, 504}


class EdgarError(Exception):
    pass


class UndeclaredUserAgentError(EdgarError):
    """SEC rejected (or would reject) the request because the User-Agent has no contact email."""


class EdgarThrottledError(EdgarError):
    """SEC kept throttling us after the configured number of cooldowns; stop the run."""


class EdgarHTTPError(EdgarError):
    def __init__(self, url: str, status: int, detail: str = "") -> None:
        super().__init__(f"HTTP {status} for {url} {detail}".strip())
        self.url, self.status = url, status


class NotFoundError(EdgarHTTPError):
    pass


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: int
    content: bytes
    from_cache: bool
    fetched_at: float

    def text(self, encoding: str = "utf-8") -> str:
        return self.content.decode(encoding, errors="replace")

    def json(self) -> Any:
        return json.loads(self.content)


def archive_dir_url(cik: int | str, accession: str) -> str:
    acc = normalize_accession(accession)
    return f"{WWW}/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"


def archive_file_url(cik: int | str, accession: str, filename: str) -> str:
    return f"{archive_dir_url(cik, accession)}/{filename}"


def filing_index_url(cik: int | str, accession: str) -> str:
    acc = normalize_accession(accession)
    return f"{archive_dir_url(cik, accession)}/{acc}-index.htm"


def quarter_of(d: date) -> int:
    return (d.month - 1) // 3 + 1


class EdgarClient:
    def __init__(self, user_agent: str | None, limiter: RateLimiter, http_cache: HttpCache,
                 raw_store: RawStore, *, max_retries: int = 6, backoff_base: float = 1.0,
                 backoff_max: float = 120.0, timeout: float = 30.0,
                 cache_ttl: dict[str, float] | None = None,
                 throttle_cooldown: float = 600.0, max_cooldowns: int = 3,
                 fetch_log_dir: Path | None = None,
                 transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 today: Callable[[], date] = date.today) -> None:
        self.user_agent = user_agent or "pipereport/0.1 (SEC_USER_AGENT not set)"
        self.limiter = limiter
        self.http_cache = http_cache
        self.raw_store = raw_store
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self.cache_ttl = cache_ttl or {}
        self.throttle_cooldown = throttle_cooldown
        self.max_cooldowns = max_cooldowns
        self.fetch_log_dir = fetch_log_dir
        self._sleep = sleep
        self._today = today
        self.stats = {"network": 0, "cache_hits": 0, "raw_hits": 0, "retries": 0, "cooldowns": 0}
        self._client = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout, follow_redirects=True, transport=transport,
        )

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> "EdgarClient":
        settings.ensure_dirs()
        sec = settings.get("sec", {}) or {}
        limiter = RateLimiter(rate=float(sec.get("max_requests_per_second", 8)),
                              burst=float(sec.get("burst", 1)),
                              state_path=settings.state_dir / "sec_ratelimit.json")
        return cls(
            settings.sec_user_agent, limiter, HttpCache(settings.http_cache_dir), RawStore(settings.raw_dir),
            max_retries=int(sec.get("max_retries", 6)),
            backoff_base=float(sec.get("backoff_base_seconds", 1.0)),
            backoff_max=float(sec.get("backoff_max_seconds", 120)),
            timeout=float(sec.get("timeout_seconds", 30)),
            cache_ttl={k: float(v) for k, v in (sec.get("cache_ttl_seconds") or {}).items()},
            throttle_cooldown=float(sec.get("throttle_cooldown_seconds", 600)),
            max_cooldowns=int(sec.get("max_cooldowns_per_run", 3)),
            fetch_log_dir=settings.logs_dir,
            **kwargs,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "EdgarClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def ua_declared(self) -> bool:
        return user_agent_is_declared(self.user_agent)

    # -- low level ---------------------------------------------------------------------
    def fetch(self, url: str, *, params: dict[str, Any] | None = None, max_age: float | None = None,
              use_cache: bool = True) -> FetchResult:
        """GET with caching. max_age=None caches forever (immutable resources)."""
        full_url = str(httpx.URL(url, params=params)) if params else url
        if use_cache:
            cached = self.http_cache.get(full_url, max_age)
            if cached is not None:
                self.stats["cache_hits"] += 1
                return FetchResult(full_url, cached.status, cached.content, True, cached.fetched_at)
        resp = self._request(full_url)
        if use_cache:
            self.http_cache.put(full_url, resp.content, resp.status_code, resp.headers.get("content-type"))
        return FetchResult(full_url, resp.status_code, resp.content, False, time.time())

    def _request(self, url: str) -> httpx.Response:
        host = urlsplit(url).hostname or ""
        if host == "www.sec.gov" and not self.ua_declared:
            raise UndeclaredUserAgentError(
                "www.sec.gov requires a declared User-Agent with a contact email; set SEC_USER_AGENT")
        attempt = 0
        while True:
            self.limiter.acquire()
            t0 = time.time()
            try:
                resp = self._client.get(url)
            except httpx.TransportError as exc:
                self._log(url, None, 0, t0, error=type(exc).__name__)
                if attempt >= self.max_retries:
                    raise EdgarError(f"transport error for {url}: {exc}") from exc
                self._backoff(attempt, None)
                attempt += 1
                continue
            self.stats["network"] += 1
            self._log(url, resp.status_code, len(resp.content), t0)
            status = resp.status_code
            if status == 200:
                return resp
            if status == 404:
                raise NotFoundError(url, status)
            if status == 403 and b"Undeclared Automated Tool" in resp.content:
                raise UndeclaredUserAgentError(f"SEC rejected User-Agent {self.user_agent!r} for {url}")
            if status in (403, 429):
                # Throttled (SEC answers 403 "Request Rate Threshold Exceeded" or 429). Brian's rule:
                # pause everything and wait out a full cooldown, never retry into the limit.
                self._cooldown(url, status, resp.headers.get("retry-after"))
                continue
            if status in RETRYABLE and attempt < self.max_retries:
                self._backoff(attempt, resp.headers.get("retry-after"))
                attempt += 1
                continue
            raise EdgarHTTPError(url, status, resp.text[:200].replace("\n", " "))

    def _cooldown(self, url: str, status: int, retry_after: str | None) -> None:
        if self.stats["cooldowns"] >= self.max_cooldowns:
            raise EdgarThrottledError(
                f"SEC throttled us (HTTP {status}) after {self.stats['cooldowns']} cooldowns; stopping. Last URL: {url}")
        self.stats["cooldowns"] += 1
        seconds = self.throttle_cooldown
        try:
            seconds = max(seconds, float(retry_after)) if retry_after else seconds
        except ValueError:
            pass
        self._log(url, status, 0, time.time(), error=f"throttled: cooling down {seconds:.0f}s")
        self.limiter.cooldown(seconds)  # every process sharing the bucket pauses
        self.limiter.acquire(0)          # block here until the cooldown has passed

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        self.stats["retries"] += 1
        delay: float | None = None
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                delay = None
        if delay is None:
            delay = min(self.backoff_max, self.backoff_base * (2 ** attempt))
            delay *= 0.5 + random.random() / 2  # jitter
        self._sleep(min(delay, self.backoff_max))

    def _log(self, url: str, status: int | None, size: int, t0: float, error: str | None = None) -> None:
        if not self.fetch_log_dir:
            return
        self.fetch_log_dir.mkdir(parents=True, exist_ok=True)
        rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "url": url,
               "status": status, "bytes": size, "ms": int((time.time() - t0) * 1000)}
        if error:
            rec["error"] = error
        path = self.fetch_log_dir / f"fetch_{datetime.now(timezone.utc):%Y%m%d}.jsonl"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    # -- filing files (immutable) ------------------------------------------------------
    def filing_file(self, cik: int | str, accession: str, filename: str) -> bytes:
        """Return a file from a filing's folder, from the raw store if we already have it."""
        cached = self.raw_store.get(cik, accession, filename)
        if cached is not None:
            self.stats["raw_hits"] += 1
            return cached
        res = self.fetch(archive_file_url(cik, accession, filename), use_cache=False)
        self.raw_store.put(cik, accession, filename, res.content)
        return res.content

    def filing_header_sgml(self, cik: int | str, accession: str) -> str:
        acc = normalize_accession(accession)
        return self.filing_file(cik, acc, f"{acc}.hdr.sgml").decode("latin-1")

    def filing_index_json(self, cik: int | str, accession: str) -> dict[str, Any]:
        return json.loads(self.filing_file(cik, accession, "index.json"))

    # -- indexes -----------------------------------------------------------------------
    def daily_index(self, d: date, kind: str = "master") -> str | None:
        """Raw text of the daily index for date d, or None if SEC has none (weekend/holiday/not yet)."""
        url = f"{WWW}/Archives/edgar/daily-index/{d.year}/QTR{quarter_of(d)}/{kind}.{d:%Y%m%d}.idx"
        age_days = (self._today() - d).days
        max_age = None if age_days >= 3 else self.cache_ttl.get("current_index", 3600)
        try:
            return self.fetch(url, max_age=max_age).content.decode("latin-1")
        except NotFoundError:
            return None

    def full_index(self, year: int, qtr: int, kind: str = "master") -> str:
        url = f"{WWW}/Archives/edgar/full-index/{year}/QTR{qtr}/{kind}.idx"
        current = (year, qtr) == (self._today().year, quarter_of(self._today()))
        return self.fetch(url, max_age=self.cache_ttl.get("current_index", 3600) if current else None
                          ).content.decode("latin-1")

    # -- JSON APIs ---------------------------------------------------------------------
    def submissions(self, cik: int | str) -> dict[str, Any]:
        url = f"{DATA}/submissions/CIK{int(cik):010d}.json"
        return self.fetch(url, max_age=self.cache_ttl.get("submissions", 86400)).json()

    def submissions_page(self, name: str) -> dict[str, Any]:
        """Older filings pages listed in submissions['filings']['files']."""
        return self.fetch(f"{DATA}/submissions/{name}", max_age=self.cache_ttl.get("submissions", 86400)).json()

    def companyfacts(self, cik: int | str) -> dict[str, Any]:
        url = f"{DATA}/api/xbrl/companyfacts/CIK{int(cik):010d}.json"
        return self.fetch(url, max_age=self.cache_ttl.get("companyfacts", 86400)).json()

    def efts(self, *, q: str | None = None, forms: list[str] | None = None,
             startdt: date | None = None, enddt: date | None = None,
             ciks: list[str] | None = None, from_: int = 0) -> dict[str, Any]:
        """One page (100 hits) of EDGAR full-text search. Undocumented API: never the only source."""
        params: dict[str, Any] = {}
        if q:
            params["q"] = q
        if forms:
            params["forms"] = ",".join(forms)
        if startdt or enddt:
            params["dateRange"] = "custom"
            params["startdt"] = (startdt or enddt).isoformat()  # type: ignore[union-attr]
            params["enddt"] = (enddt or startdt).isoformat()  # type: ignore[union-attr]
        if ciks:
            params["ciks"] = ",".join(ciks)
        if from_:
            params["from"] = from_
        return self.fetch(EFTS, params=params, max_age=self.cache_ttl.get("efts", 3600)).json()
