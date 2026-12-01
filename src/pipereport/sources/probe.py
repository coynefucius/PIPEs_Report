"""Probe every SPEC §4 source and record whether it is reachable, and by what method.

Writes docs/source_probe.json and docs/source_probe.md (generated; do not edit by hand).
docs/SOURCE_ACCESS.md is the hand-maintained narrative that interprets these results.

Status values:
  reachable           the probe returned the expected content
  blocked_input       reachable in principle; blocked on an input from Brian (User-Agent, key, login)
  not_reachable       HTTP error, bot protection or timeout from this environment
  manual              not probeable from Python (MCP connector, emailed exports); see SOURCE_ACCESS.md
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx

from ..config import Settings
from ..edgar.client import EdgarClient, EdgarError, UndeclaredUserAgentError
from ..ratelimit import RateLimiter


@dataclass
class ProbeResult:
    source: str
    group: str
    method: str
    url: str
    status: str
    http_status: int | None
    detail: str
    checked_at: str


@dataclass
class Probe:
    source: str
    group: str
    method: str
    url: str
    expect: str | None = None          # substring expected in the body
    kind: str = "web"                  # web / sec / manual
    note: str = ""


SEC_PROBES = [
    Probe("EDGAR daily index", "SEC EDGAR", "HTTPS, declared User-Agent",
          "https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/", kind="sec"),
    Probe("EDGAR full index", "SEC EDGAR", "HTTPS, declared User-Agent",
          "https://www.sec.gov/Archives/edgar/full-index/2026/QTR3/", kind="sec"),
    Probe("EDGAR filing archives (8-K, 6-K, 424B, S-1/F-1, Form D XML, 13D/G, Forms 3/4, Form 25, EFFECT)",
          "SEC EDGAR", "HTTPS, declared User-Agent",
          "https://www.sec.gov/Archives/edgar/data/320193/", kind="sec"),
    Probe("EDGAR submissions API", "SEC EDGAR", "JSON (data.sec.gov)",
          "https://data.sec.gov/submissions/CIK0000320193.json", expect='"cik"', kind="sec"),
    Probe("EDGAR XBRL companyfacts API", "SEC EDGAR", "JSON (data.sec.gov)",
          "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json", expect='"facts"', kind="sec"),
    Probe("EDGAR full-text search (EFTS)", "SEC EDGAR", "JSON GET (undocumented)",
          "https://efts.sec.gov/LATEST/search-index?q=%22standby%20equity%20purchase%20agreement%22",
          expect='"hits"', kind="sec"),
    Probe("SEC SRO rule filings and rulemaking pages", "Regulatory", "HTTPS, declared User-Agent",
          "https://www.sec.gov/rules-regulations/self-regulatory-organization-rulemaking", kind="sec"),
]

WEB_PROBES = [
    Probe("Nasdaq Trader symbol directory: Nasdaq-listed", "Exchanges", "Pipe-delimited text file",
          "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", expect="Financial Status"),
    Probe("Nasdaq Trader symbol directory: other-listed (NYSE, NYSE American, Arca, Cboe)", "Exchanges",
          "Pipe-delimited text file", "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
          expect="ACT Symbol"),
    Probe("Nasdaq trading halts", "Exchanges", "RSS", "https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts",
          expect="<rss"),
    Probe("Nasdaq non-compliant company list (page shell only; data API needs parameters, Phase 4b)",
          "Exchanges", "Web page (JS-rendered; moved to nasdaq.com)",
          "https://www.nasdaq.com/market-activity/stocks/non-compliant-company-list"),
    Probe("Nasdaq Listing Center", "Exchanges", "Web", "https://listingcenter.nasdaq.com/"),
    Probe("Nasdaq rulebook (5000 series)", "Exchanges", "Web",
          "https://listingcenter.nasdaq.com/rulebook/nasdaq/rules/nasdaq-5000-series"),
    Probe("NYSE delistings / regulation", "Exchanges", "Web", "https://www.nyse.com/regulation/delistings"),
    Probe("NYSE rule filings", "Regulatory", "Web", "https://www.nyse.com/regulation/rule-filings"),
    Probe("NYSE Listed Company Manual", "Exchanges", "Web", "https://nyseguide.srorules.com/listed-company-manual"),
    Probe("NYSE American Company Guide", "Exchanges", "Web", "https://nyseamericanguide.srorules.com/company-guide"),
    Probe("Federal Register API", "Regulatory", "JSON API",
          "https://www.federalregister.gov/api/v1/documents.json?per_page=1", expect='"results"'),
    Probe("FINRA regulatory notices", "Regulatory", "Web", "https://www.finra.org/rules-guidance/notices"),
    Probe("DTCC important notices", "Regulatory", "Web", "https://www.dtcc.com/legal/important-notices"),
    Probe("OTC Markets", "Post-delisting venue", "Web (licensed data needed for prices)",
          "https://www.otcmarkets.com/"),
    Probe("GlobeNewswire", "Press releases", "Web (prefer EDGAR EX-99.1)", "https://www.globenewswire.com/"),
    Probe("PR Newswire", "Press releases", "Web (prefer EDGAR EX-99.1)", "https://www.prnewswire.com/"),
    Probe("Business Wire", "Press releases", "Web (prefer EDGAR EX-99.1)", "https://www.businesswire.com/"),
    Probe("ACCESS Newswire (formerly ACCESSWIRE)", "Press releases", "Web (prefer EDGAR EX-99.1)",
          "https://www.accessnewswire.com/"),
    Probe("U.S. Treasury daily par yield curve", "Rates (Black-Scholes inputs)", "Web table / CSV",
          "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView"
          "?type=daily_treasury_yield_curve&field_tdr_date_value=2026", expect="Treasury"),
    Probe("FRED (Treasury constant-maturity series)", "Rates (Black-Scholes inputs)", "CSV",
          "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10", expect="DGS10"),
    Probe("Anthropic API", "Extraction", "HTTPS API (key in env ANTHROPIC_API_KEY)", "https://api.anthropic.com/"),
    Probe("PrivateRaise (The Deal) website", "Vendors", "Web login / CSV export / PIPE Daily email",
          "https://www.thedeal.com/solutions/privateraise/"),
    Probe("DilutionTracker website", "Vendors", "Web login / export", "https://dilutiontracker.com/"),
    Probe("ListingTrack website", "Vendors", "Web login / Excel export / newsletter", "https://www.listingtrack.io/"),
    Probe("SPACInsider website", "Vendors", "Web login / export / MCP", "https://www.spacinsider.com/"),
    Probe("SPAC Research website", "Vendors", "Web login / export", "https://www.spacresearch.com/"),
    Probe("Boardroom Alpha website", "Vendors", "Web login / export / API", "https://www.boardroomalpha.com/"),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _probe_sec(p: Probe, client: EdgarClient) -> ProbeResult:
    try:
        res = client.fetch(p.url, use_cache=False)
        body = res.content[:200_000].decode("utf-8", "replace")
        ok = p.expect is None or p.expect in body
        return ProbeResult(p.source, p.group, p.method, p.url, "reachable" if ok else "not_reachable",
                           res.status, "" if ok else f"expected {p.expect!r} not in body", _now())
    except UndeclaredUserAgentError:
        return ProbeResult(p.source, p.group, p.method, p.url, "blocked_input", None,
                           "not sent: www.sec.gov answers 403 'Undeclared Automated Tool' to any User-Agent "
                           "without a contact email; set SEC_USER_AGENT (SPEC §0)", _now())
    except EdgarError as exc:
        return ProbeResult(p.source, p.group, p.method, p.url, "not_reachable",
                           getattr(exc, "status", None), str(exc)[:200], _now())


def _probe_web(p: Probe, http: httpx.Client, limiter: RateLimiter) -> ProbeResult:
    limiter.acquire()
    try:
        r = http.get(p.url)
    except httpx.HTTPError as exc:
        return ProbeResult(p.source, p.group, p.method, p.url, "not_reachable", None,
                           f"{type(exc).__name__} (timeout or connection refused from this environment)", _now())
    body = r.content[:200_000].decode("utf-8", "replace")
    if r.status_code == 200 and (p.expect is None or p.expect in body):
        status, detail = "reachable", ""
    elif r.status_code == 200:
        status, detail = "not_reachable", f"200 but expected {p.expect!r} not in body"
    else:
        status = "not_reachable"
        detail = {403: "403: bot protection or access denied for automated clients",
                  404: "404: URL moved"}.get(r.status_code, f"HTTP {r.status_code}")
    if p.source == "Anthropic API":
        # Root path answers 404; reachability is what matters. Key presence is reported separately.
        status = "reachable" if r.status_code < 500 else "not_reachable"
        detail = ""
    return ProbeResult(p.source, p.group, p.method, str(r.url), status, r.status_code, detail, _now())


def run_probes(settings: Settings, client: EdgarClient | None = None,
               http: httpx.Client | None = None, progress: Callable[[str], None] | None = None
               ) -> list[ProbeResult]:
    own_client = client is None
    client = client or EdgarClient.from_settings(settings)
    web_cfg = settings.get("web", {}) or {}
    own_http = http is None
    http = http or httpx.Client(headers={"User-Agent": web_cfg.get("user_agent", "pipereport/0.1")},
                                timeout=25, follow_redirects=True)
    limiter = RateLimiter(rate=float(web_cfg.get("max_requests_per_second", 1)))
    results: list[ProbeResult] = []
    try:
        for p in SEC_PROBES:
            results.append(_probe_sec(p, client))
            if progress:
                progress(f"{results[-1].status:14s} {p.source}")
        for p in WEB_PROBES:
            results.append(_probe_web(p, http, limiter))
            if progress:
                progress(f"{results[-1].status:14s} {p.source}")
    finally:
        if own_client:
            client.close()
        if own_http:
            http.close()

    # Inputs that gate access regardless of network reachability.
    for r in results:
        if r.source == "Anthropic API" and r.status == "reachable" and not settings.anthropic_api_key_set:
            r.status, r.detail = "blocked_input", "endpoint reachable; ANTHROPIC_API_KEY not set"
        if r.group == "Vendors":
            vendor_key = {"PrivateRaise": "privateraise", "DilutionTracker": "dilutiontracker",
                          "ListingTrack": "listingtrack", "SPACInsider": "spacinsider",
                          "SPAC Research": "spac_research", "Boardroom Alpha": "boardroom_alpha"}
            key = next((v for k, v in vendor_key.items() if r.source.startswith(k)), None)
            cfg = (settings.get("vendors", {}) or {}).get(key or "", {}) or {}
            site = "website reachable" if r.status == "reachable" else f"website: {r.detail or r.http_status}"
            access = cfg.get("access")
            r.status = "blocked_input" if not access else "manual"
            r.detail = f"{site}; data access: {access or 'no login/export provided yet'}"
    return results


def write_outputs(results: list[ProbeResult], docs_dir: Path) -> tuple[Path, Path]:
    docs_dir.mkdir(parents=True, exist_ok=True)
    jpath = docs_dir / "source_probe.json"
    jpath.write_text(json.dumps([asdict(r) for r in results], indent=2))
    mpath = docs_dir / "source_probe.md"
    lines = ["# Source probe results (generated by `make probe`; do not edit)", "",
             f"Run at {results[0].checked_at if results else _now()} UTC. "
             "Interpretation and next steps: `docs/SOURCE_ACCESS.md`.", "",
             "| Group | Source | Method | Status | HTTP | Detail |", "|---|---|---|---|---|---|"]
    for r in results:
        detail = r.detail.replace("|", "/")
        lines.append(f"| {r.group} | {r.source} | {r.method} | **{r.status}** | {r.http_status or ''} | {detail} |")
    mpath.write_text("\n".join(lines) + "\n")
    return jpath, mpath
