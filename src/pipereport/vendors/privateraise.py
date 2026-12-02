"""PrivateRaise PIPE Daily ingest (discovery and cross-check only; SPEC §2.4).

Input: JSONL written by the Gmail extraction step under
    data/vendor/privateraise/pipe_daily/records_*.jsonl
one object per placement profile per daily issue. Observed email layout (Oct 2026 issues):
  * sections "NEW Profiles", "UPDATED Profiles", "Profiles With Newly Effective Registration";
  * one combined "Closing/Announced Date" (MM/DD/YY) whose meaning depends on "Placement Status"
    (Closed -> closing date; Definitive Agreement -> announcement date; Cancelled);
  * "Placement Type" such as "PIPE (Unregistered)", "PIPE (Registered Direct)", "Rule 144A";
  * investors are never listed; agents and counsel are.
The same placement appears in several issues (NEW, then UPDATED when it closes), so placements are
de-duplicated on PrivateRaise's own `placementid` and the latest issue wins.

PrivateRaise content stays internal: it is never copied into client deliverables.
"""

from __future__ import annotations

import glob
import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

FEED = "pipe_daily"
VENDOR = "privateraise"


def _first(v: Any) -> str | None:
    if isinstance(v, list):
        v = v[0] if v else None
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def parse_mmddyy(s: str | None) -> date | None:
    if not s:
        return None
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _list(v: Any) -> list[str]:
    if v is None:
        return []
    items = v if isinstance(v, list) else [v]
    out = []
    for x in items:
        s = str(x).strip()
        if s and s.lower() not in ("no placement agent", "not yet disclosed", "none", "n/a"):
            out.append(s)
    return out


@dataclass
class VendorRecord:
    record_id: str
    received_date: date | None
    source_ref: str | None
    section: str | None
    issuer_name: str | None
    ticker: str | None
    exchange: str | None
    status: str | None
    event_date: date | None
    announce_date: date | None
    close_date: date | None
    security_type: str | None
    deal_type: str | None
    amount_usd: float | None
    placement_agents: list[str]
    legal_counsel: list[str]
    vendor_deal_id: str | None
    vendor_deal_key: str
    raw: dict[str, Any]


def normalize(rec: dict[str, Any]) -> VendorRecord:
    rf = rec.get("raw_fields") or {}
    status = _first(rf.get("Placement Status"))
    event = parse_mmddyy(_first(rf.get("Closing/Announced Date")))
    announce = parse_mmddyy(rec.get("announce_date")) if rec.get("announce_date") else None
    close = parse_mmddyy(rec.get("close_date")) if rec.get("close_date") else None
    if event and status:
        if status.lower().startswith("closed"):
            close = close or event
        elif status.lower().startswith(("definitive", "announced", "pending")):
            announce = announce or event
    ticker = (rec.get("ticker") or _first(rf.get("Symbol")) or "").strip().upper() or None
    pid = rec.get("privateraise_id")
    key = f"pr:{pid}" if pid else f"pr:{ticker or rec.get('issuer_name')}:{event}:{_first(rf.get('Security Type'))}"
    counsel = [c for c in (rec.get("legal_counsel") or []) if c]
    blob = json.dumps(rec, sort_keys=True, default=str).encode()
    return VendorRecord(
        record_id=hashlib.sha256(blob).hexdigest()[:32],
        received_date=parse_mmddyy(rec.get("email_date")),
        source_ref=rec.get("gmail_message_id"),
        section=rec.get("section"),
        issuer_name=rec.get("issuer_name") or _first(rf.get("Issuer")),
        ticker=ticker,
        exchange=rec.get("exchange") or _first(rf.get("Exchange")),
        status=status,
        event_date=event,
        announce_date=announce,
        close_date=close,
        security_type=rec.get("security_type") or _first(rf.get("Security Type")),
        deal_type=rec.get("deal_type") or _first(rf.get("Placement Type")),
        amount_usd=rec.get("amount_usd"),
        placement_agents=_list(rec.get("placement_agents")),
        legal_counsel=counsel,
        vendor_deal_id=str(pid) if pid else None,
        vendor_deal_key=key,
        raw=rec,
    )


def load_records(folder: Path) -> list[VendorRecord]:
    out = []
    for path in sorted(glob.glob(str(folder / "records_*.jsonl"))):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    out.append(normalize(json.loads(line)))
    return out


def ingest(con, folder: Path) -> int:
    """Load every record into `vendor_records` (idempotent on record_id). Returns rows loaded."""
    n = 0
    for r in load_records(folder):
        con.execute("""
            INSERT INTO vendor_records (record_id, vendor, feed, received_date, source_ref, section, issuer_name,
                ticker, exchange, announce_date, close_date, pricing_date, security_type, deal_type, amount_usd,
                price_per_share, investors, placement_agents, legal_counsel, vendor_deal_id, vendor_deal_key, raw)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL, [], ?, ?, ?, ?, ?)
            ON CONFLICT (record_id) DO NOTHING""",
            [r.record_id, VENDOR, FEED, r.received_date, r.source_ref, r.section, r.issuer_name, r.ticker,
             r.exchange, r.announce_date, r.close_date, r.security_type, r.deal_type, r.amount_usd,
             r.placement_agents, r.legal_counsel, r.vendor_deal_id, r.vendor_deal_key,
             json.dumps(r.raw, default=str)])
        n += 1
    return n


def latest_placements(records: list[VendorRecord]) -> dict[str, VendorRecord]:
    """One record per placement: the most recent issue's version, keeping the earliest announce date seen."""
    best: dict[str, VendorRecord] = {}
    first_announce: dict[str, date] = {}
    first_seen: dict[str, date] = {}
    for r in sorted(records, key=lambda x: (x.received_date or date.min)):
        if r.announce_date:
            first_announce.setdefault(r.vendor_deal_key, r.announce_date)
        if r.received_date:
            first_seen.setdefault(r.vendor_deal_key, r.received_date)
        best[r.vendor_deal_key] = r
    for k, r in best.items():
        if r.announce_date is None and k in first_announce:
            r.announce_date = first_announce[k]
        r.raw = {**r.raw, "_first_seen_issue": str(first_seen.get(k))}
    return best
