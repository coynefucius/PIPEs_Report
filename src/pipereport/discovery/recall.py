"""Recall of EDGAR discovery against PrivateRaise (SPEC §5.4–5.5).

Benchmark set: PrivateRaise placements whose Closing/Announced Date falls in the month, not
cancelled, on a U.S. exchange or OTC. A placement counts as found when EDGAR discovery alone (no vendor
input) produced a deal candidate for the same issuer with a filing inside the match window around the
placement's date. Every miss goes to `gap_queue` with a reason; every in-month candidate with no
PrivateRaise placement is listed for Phase 2 verification ("found by us, not listed by the vendor").
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from ..vendors.privateraise import VendorRecord, latest_placements, load_records

US_EXCHANGE_PREFIXES = ("NASDAQ", "NYSE", "OTC", "AMEX")
WINDOW_CLOSED = (timedelta(days=45), timedelta(days=14))      # announcement can precede closing
WINDOW_ANNOUNCED = (timedelta(days=7), timedelta(days=14))

_SUFFIX = re.compile(r"\b(inc|corp|corporation|co|company|ltd|limited|plc|holdings?|group|sa|nv|ag|lp|llc|"
                     r"incorporated|the)\b\.?", re.I)


def norm_name(s: str | None) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = _SUFFIX.sub(" ", s)
    return " ".join(s.split())


@dataclass
class Placement:
    key: str
    issuer: str | None
    ticker: str | None
    exchange: str | None
    status: str | None
    event_date: date | None
    deal_type: str | None
    security_type: str | None
    amount_usd: float | None
    section: str | None
    cik: int | None = None
    resolved_by: str | None = None
    matched_candidate: str | None = None
    days_from_event: int | None = None
    reason: str | None = None


@dataclass
class RecallResult:
    month: str
    benchmark: int = 0
    matched: int = 0
    excluded: dict[str, int] = field(default_factory=dict)
    misses_by_reason: dict[str, int] = field(default_factory=dict)
    by_deal_type: dict[str, list[int]] = field(default_factory=dict)  # type -> [found, total]
    placements: list[Placement] = field(default_factory=list)
    edgar_only: list[dict[str, Any]] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.matched / self.benchmark if self.benchmark else 0.0


def in_benchmark(r: VendorRecord, start: date, end: date) -> str | None:
    """None if the placement belongs in the benchmark, else the exclusion reason."""
    if r.status and r.status.lower().startswith("cancel"):
        return "cancelled"
    if not r.event_date:
        return "no_date"
    if not (start <= r.event_date <= end):
        return "outside_month"
    if not (r.exchange or "").upper().startswith(US_EXCHANGE_PREFIXES):
        return "non_us_exchange"
    return None


def resolve_cik(con, ticker: str | None, issuer: str | None) -> tuple[int | None, str | None]:
    if ticker:
        row = con.execute("SELECT cik FROM issuers WHERE list_contains(tickers, ?) LIMIT 1", [ticker]).fetchone()
        if row:
            return row[0], "ticker"
    n = norm_name(issuer)
    if n:
        for cik, name in con.execute("SELECT cik, name FROM issuers").fetchall():
            if norm_name(name) == n:
                return cik, "name"
    return None, None


def run(con, folder, start: date, end: date) -> RecallResult:
    res = RecallResult(month=start.strftime("%Y-%m"))
    placements = latest_placements(load_records(folder))
    cands = con.execute("""
        SELECT c.candidate_id, c.cik, c.accessions, c.signals, c.strength, list(f.filed_at) AS dates
        FROM deal_candidates c JOIN filings f ON list_contains(c.accessions, f.accession)
        GROUP BY ALL""").fetchall()
    by_cik: dict[int, list[tuple[str, list[date], str]]] = {}
    for cid, cik, _accs, _sigs, strength, dates in cands:
        by_cik.setdefault(cik, []).append((cid, sorted(dates), strength))

    matched_cids: set[str] = set()
    con.execute("DELETE FROM vendor_matches WHERE vendor = 'privateraise'")
    con.execute("DELETE FROM gap_queue WHERE vendor = 'privateraise' AND resolved_at IS NULL")
    for key, r in placements.items():
        why = in_benchmark(r, start, end)
        if why:
            res.excluded[why] = res.excluded.get(why, 0) + 1
            continue
        p = Placement(key, r.issuer_name, r.ticker, r.exchange, r.status, r.event_date, r.deal_type,
                      r.security_type, r.amount_usd, r.section)
        res.benchmark += 1
        p.cik, p.resolved_by = resolve_cik(con, r.ticker, r.issuer_name)
        closed = (r.status or "").lower().startswith("closed")
        before, after = WINDOW_CLOSED if closed else WINDOW_ANNOUNCED
        lo, hi = r.event_date - before, r.event_date + after
        if p.cik is None:
            p.reason = "issuer_not_resolved_to_cik"
        else:
            best = None
            for cid, dates, strength in by_cik.get(p.cik, []):
                inside = [d for d in dates if lo <= d <= hi]
                if inside:
                    dist = min(abs((d - r.event_date).days) for d in inside)
                    if best is None or dist < best[1]:
                        best = (cid, dist)
            if best:
                p.matched_candidate, p.days_from_event = best
                matched_cids.add(best[0])
            elif p.cik in by_cik:
                p.reason = "candidate_outside_window"
            else:
                bucket = con.execute("SELECT listing_bucket FROM issuers WHERE cik = ?", [p.cik]).fetchone()
                p.reason = ("issuer_listing_out_of_scope" if bucket and bucket[0] not in
                            ("nasdaq", "nyse", "nyse_american", "otc") else "no_financing_filing_found")
        t = p.deal_type or "unknown"
        res.by_deal_type.setdefault(t, [0, 0])
        res.by_deal_type[t][1] += 1
        if p.matched_candidate:
            res.matched += 1
            res.by_deal_type[t][0] += 1
            con.execute("INSERT OR REPLACE INTO vendor_matches VALUES ('privateraise', ?, ?, ?, ?, 'matched', ?, now())",
                        [key, p.cik, p.matched_candidate, p.resolved_by, f"{p.days_from_event} days from vendor date"])
        else:
            res.misses_by_reason[p.reason] = res.misses_by_reason.get(p.reason, 0) + 1
            con.execute("INSERT OR REPLACE INTO vendor_matches VALUES ('privateraise', ?, ?, NULL, ?, 'unmatched', ?, now())",
                        [key, p.cik, p.resolved_by, p.reason])
            con.execute("INSERT OR REPLACE INTO gap_queue (gap_id, kind, vendor, vendor_deal_key, cik, reason) "
                        "VALUES (?, 'vendor_not_found', 'privateraise', ?, ?, ?)",
                        [f"privateraise:{key}", key, p.cik, p.reason])
        res.placements.append(p)

    for cid, cik, accs, sigs, strength, dates in cands:
        if cid in matched_cids or not any(start <= d <= end for d in dates):
            continue
        name = con.execute("SELECT name, listing_bucket FROM issuers WHERE cik = ?", [cik]).fetchone()
        res.edgar_only.append({"candidate_id": cid, "cik": cik, "issuer": name[0] if name else None,
                               "listing": name[1] if name else None, "strength": strength,
                               "first_filed": min(dates).isoformat(), "filings": len(accs),
                               "rules": [s for s in sigs if re.fullmatch(r"R\d", s)]})
    return res
