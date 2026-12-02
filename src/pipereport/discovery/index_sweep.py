"""Daily index sweep (SPEC §5.1): every filing of the discovery forms, plus issuer profiles and 8-K items.

1. For each weekday in [start, end], read `master.YYYYMMDD.idx` and keep SWEEP_FORMS.
2. Record every (accession, filer CIK) pair in `filings` / `filing_entities`.
3. For each CIK that filed an ISSUER_PROFILE_FORMS filing, fetch its submissions JSON once: this gives
   the issuer profile (`issuers`) and the 8-K item numbers for all its filings in the window, without
   fetching one header per filing.
4. Record item and form signals in `discovery_hits`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from ..config import Settings
from ..edgar.client import EdgarClient, EdgarError, NotFoundError, filing_index_url
from ..edgar.index import IndexEntry, parse_master_index
from ..storage import db as dbmod
from . import forms as F
from .universe import filings_from_submissions, issuer_record, load_symbol_directory, upsert_issuer


def weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def add_hit(con, accession: str, route: str, signal: str, cik: int | None, form: str | None,
            filed_at: date | None, detail: str | None = None) -> None:
    con.execute("""INSERT INTO discovery_hits (accession, route, signal, cik, form, filed_at, detail)
                   VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                [accession, route, signal, cik, form, filed_at, detail])


@dataclass
class SweepResult:
    days: int = 0
    days_without_index: list[str] = field(default_factory=list)
    filings: int = 0
    filings_by_form: dict[str, int] = field(default_factory=dict)
    issuers_profiled: int = 0
    issuer_errors: int = 0
    structured_note_ciks: list[int] = field(default_factory=list)


def sweep(settings: Settings, client: EdgarClient, start: date, end: date,
          progress: Callable[[str], None] = print) -> SweepResult:
    res = SweepResult()
    con = dbmod.connect(settings.db_path)
    try:
        entries: list[IndexEntry] = []
        for d in weekdays(start, end):
            res.days += 1
            text = client.daily_index(d, "master")
            if text is None:
                res.days_without_index.append(d.isoformat())
                continue
            day = [e for e in parse_master_index(text) if e.form in F.SWEEP_FORMS]
            entries.extend(day)
            progress(f"{d}: {len(day)} filings of discovery forms")

        by_acc: dict[str, list[IndexEntry]] = defaultdict(list)
        for e in entries:
            by_acc[e.accession].append(e)
        res.filings = len(by_acc)
        res.filings_by_form = dict(Counter(v[0].form for v in by_acc.values()).most_common())

        # Structured-note programs: many 424B2s from one CIK in the window.
        b2 = Counter(e.cik for e in entries if e.form == "424B2")
        res.structured_note_ciks = sorted(c for c, n in b2.items() if n > F.STRUCTURED_NOTE_THRESHOLD)

        for acc, es in by_acc.items():
            e0 = es[0]
            dbmod.upsert_filing(con, accession=acc, cik=e0.cik, form=e0.form, company_name=e0.company,
                                filed_at=e0.date_filed, url=filing_index_url(e0.cik, acc),
                                discovered_via="daily_index")
            for e in es:
                con.execute("""INSERT INTO filing_entities (accession, role, cik, name) VALUES (?, 'index_filer', ?, ?)
                               ON CONFLICT DO NOTHING""", [acc, e.cik, e.company])
            add_hit(con, acc, "form", f"form:{e0.form}", e0.cik, e0.form, e0.date_filed)

        profile_ciks = sorted({e.cik for e in entries if e.form in F.ISSUER_PROFILE_FORMS})
        symdir = load_symbol_directory(settings.data_dir / "universe" / "symdir")
        progress(f"profiling {len(profile_ciks)} issuers from EDGAR submissions JSON")
        wanted = {acc for acc, es in by_acc.items()}
        for i, cik in enumerate(profile_ciks, 1):
            try:
                sub = client.submissions(cik)
            except NotFoundError:
                res.issuer_errors += 1
                continue
            except EdgarError as exc:
                res.issuer_errors += 1
                progress(f"  submissions failed for CIK {cik}: {exc}")
                continue
            upsert_issuer(con, issuer_record(sub, symdir))
            res.issuers_profiled += 1
            for f in filings_from_submissions(client, sub, start, end):
                if f["accession"] not in wanted:
                    continue
                if f["items"]:
                    con.execute("UPDATE filings SET items = ?, primary_document = COALESCE(primary_document, ?), "
                                "period_of_report = COALESCE(period_of_report, TRY_CAST(? AS DATE)) "
                                "WHERE accession = ?",
                                [f["items"], f["primary_document"], f["period"], f["accession"]])
                    for it in f["items"]:
                        add_hit(con, f["accession"], "items", f"item:{it}", cik, f["form"], f["filed_at"])
                elif f["primary_document"]:
                    con.execute("UPDATE filings SET primary_document = COALESCE(primary_document, ?) WHERE accession = ?",
                                [f["primary_document"], f["accession"]])
            if i % 250 == 0:
                progress(f"  {i}/{len(profile_ciks)} issuers profiled")
        return res
    finally:
        con.close()
