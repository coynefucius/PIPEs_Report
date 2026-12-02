"""Issuer universe: EDGAR submissions JSON per CIK, plus the Nasdaq Trader symbol directories.

EDGAR's `exchanges` field is the issuer's *current* listing and reports NYSE American as "NYSE", so:
  * NYSE vs NYSE American is split using the Nasdaq Trader `otherlisted.txt` exchange code (A = NYSE American);
  * every row carries `listing_status_note` saying the bucket reflects the fetch date, not the deal date.
Historical listing status (issuers delisted since) is rebuilt from Form 25 / 8-K 3.01 in Phase 4b.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from ..edgar.client import EdgarClient

NASDAQ_LISTED = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"
OTHER_EXCHANGE_CODES = {"N": "nyse", "A": "nyse_american", "P": "nyse_arca", "Z": "cboe", "V": "iex"}
FPI_FORMS = {"20-F", "20-F/A", "40-F", "40-F/A", "6-K", "6-K/A", "F-1", "F-3", "F-4"}


@dataclass(frozen=True)
class SymbolRow:
    symbol: str
    name: str
    bucket: str                 # nasdaq / nyse / nyse_american / nyse_arca / cboe / iex
    market_category: str | None  # Nasdaq: Q/G/S
    financial_status: str | None  # Nasdaq: N/D/E/Q/H/J/K
    etf: bool
    test_issue: bool


def parse_nasdaq_listed(text: str) -> list[SymbolRow]:
    rows = []
    for line in text.splitlines()[1:]:
        p = line.split("|")
        if len(p) < 8 or line.startswith("File Creation Time"):
            continue
        rows.append(SymbolRow(p[0], p[1], "nasdaq", p[2] or None, p[4] or None, p[6] == "Y", p[3] == "Y"))
    return rows


def parse_other_listed(text: str) -> list[SymbolRow]:
    rows = []
    for line in text.splitlines()[1:]:
        p = line.split("|")
        if len(p) < 8 or line.startswith("File Creation Time"):
            continue
        rows.append(SymbolRow(p[0], p[1], OTHER_EXCHANGE_CODES.get(p[2], "other"), None, None,
                              p[4] == "Y", p[6] == "Y"))
    return rows


def load_symbol_directory(snapshot_dir: Path, http: httpx.Client | None = None,
                          today: date | None = None) -> dict[str, SymbolRow]:
    """Today's symbol directories, saved once per day under snapshot_dir/<date>/ (kept for §11 history)."""
    today = today or date.today()
    day_dir = snapshot_dir / today.isoformat()
    day_dir.mkdir(parents=True, exist_ok=True)
    texts = {}
    own = http is None
    http = http or httpx.Client(headers={"User-Agent": "pipereport/0.1 (market research data pipeline)"},
                                timeout=30, follow_redirects=True)
    try:
        for name, url in (("nasdaqlisted.txt", NASDAQ_LISTED), ("otherlisted.txt", OTHER_LISTED)):
            p = day_dir / name
            if not p.exists():
                r = http.get(url)
                r.raise_for_status()
                p.write_bytes(r.content)
            texts[name] = p.read_text(encoding="utf-8", errors="replace")
    finally:
        if own:
            http.close()
    out: dict[str, SymbolRow] = {}
    for row in parse_nasdaq_listed(texts["nasdaqlisted.txt"]) + parse_other_listed(texts["otherlisted.txt"]):
        if not row.test_issue:
            out[row.symbol.upper()] = row
    return out


def listing_bucket(exchanges: list[str] | None, tickers: list[str] | None,
                   symdir: dict[str, SymbolRow] | None) -> str:
    """nasdaq / nyse / nyse_american / otc / other / none."""
    for t in tickers or []:
        row = (symdir or {}).get(t.upper().replace("-", "."))
        if row is None:
            row = (symdir or {}).get(t.upper())
        if row and row.bucket in ("nasdaq", "nyse", "nyse_american"):
            return row.bucket
    ex = [e.lower() for e in exchanges or [] if e]
    if any("nasdaq" in e for e in ex):
        return "nasdaq"
    if any(e in ("nyse american", "nyse mkt", "amex") for e in ex):
        return "nyse_american"
    if any(e.startswith("nyse") for e in ex):
        return "nyse"
    if any("otc" in e for e in ex):
        return "otc"
    if ex:
        return "other"
    return "none"


def issuer_record(sub: dict[str, Any], symdir: dict[str, SymbolRow] | None) -> dict[str, Any]:
    recent = sub.get("filings", {}).get("recent", {})
    forms = set(recent.get("form", []))
    biz = (sub.get("addresses") or {}).get("business") or {}
    return {
        "cik": int(sub["cik"]),
        "name": sub.get("name"),
        "tickers": list(sub.get("tickers") or []),
        "exchanges": [e for e in (sub.get("exchanges") or []) if e],
        "listing_bucket": listing_bucket(sub.get("exchanges"), sub.get("tickers"), symdir),
        "sic": sub.get("sic") or None,
        "sic_description": sub.get("sicDescription") or None,
        "is_blank_check": (sub.get("sic") or "") == "6770",
        "is_fpi": bool(forms & FPI_FORMS) and not ({"10-K", "10-Q"} & forms),
        "state_of_incorporation": sub.get("stateOfIncorporation") or None,
        "business_state_or_country": biz.get("stateOrCountry"),
        "business_is_foreign": bool(biz.get("isForeignLocation")),
        "entity_type": sub.get("entityType"),
        "filer_category": (sub.get("category") or "").replace("<br>", "; ").strip("; ") or None,
        "fiscal_year_end": sub.get("fiscalYearEnd"),
        "former_names": json.dumps(sub.get("formerNames") or []),
        "submissions_fetched_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "listing_status_note": "listing as reported at fetch date, not as of the deal date",
    }


def upsert_issuer(con, rec: dict[str, Any]) -> None:
    cols = list(rec.keys())
    placeholders = ", ".join("?" for _ in cols)
    updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "cik")
    con.execute(f"INSERT INTO issuers ({', '.join(cols)}) VALUES ({placeholders}) "
                f"ON CONFLICT (cik) DO UPDATE SET {updates}", [rec[c] for c in cols])


def filings_from_submissions(client: EdgarClient, sub: dict[str, Any], start: date, end: date
                             ) -> list[dict[str, Any]]:
    """All filings of this issuer filed in [start, end], from `recent` plus older pages when needed."""
    out = []

    def take(block: dict[str, Any]) -> None:
        n = len(block.get("accessionNumber", []))
        for i in range(n):
            fd = date.fromisoformat(block["filingDate"][i])
            if start <= fd <= end:
                out.append({
                    "accession": block["accessionNumber"][i], "form": block["form"][i], "filed_at": fd,
                    "accepted_at": block.get("acceptanceDateTime", [None] * n)[i],
                    "period": block.get("reportDate", [None] * n)[i] or None,
                    "items": [x.strip() for x in (block.get("items", [""] * n)[i] or "").split(",") if x.strip()],
                    "primary_document": block.get("primaryDocument", [None] * n)[i],
                })

    recent = sub.get("filings", {}).get("recent", {})
    take(recent)
    dates = recent.get("filingDate", [])
    oldest_recent = date.fromisoformat(min(dates)) if dates else None
    if oldest_recent is None or oldest_recent > start:
        for f in sub.get("filings", {}).get("files", []) or []:
            if date.fromisoformat(f["filingTo"]) >= start and date.fromisoformat(f["filingFrom"]) <= end:
                take(client.submissions_page(f["name"]))
    return out
