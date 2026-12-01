"""Phase 0 acceptance test: pull one day's 8-Ks and list those reporting Item 3.02.

Three independent routes, reconciled against each other:
  A. daily index (`master.YYYYMMDD.idx`) + each filing's `.hdr.sgml` header   (www.sec.gov; needs
     a declared User-Agent; this is the SPEC §5.1 discovery route)
  B. EDGAR full-text search (efts.sec.gov), which returns item numbers per filing
  C. data.sec.gov submissions JSON for each filer, which also returns item numbers per filing
Route A is skipped (and reported as blocked) until SEC_USER_AGENT carries a contact email.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .edgar.client import (EdgarClient, EdgarError, UndeclaredUserAgentError, archive_file_url,
                           filing_index_url)
from .edgar.efts import EftsFiling, group_hits, iter_all_hits
from .edgar.headers import parse_sgml_header
from .edgar.index import filter_forms, parse_master_index, unique_filings
from .storage import db as dbmod

FORMS_8K = {"8-K", "8-K/A"}
TARGET_ITEM = "3.02"
_DISPLAY_RE = re.compile(r"^(?P<name>.*?)\s+(?:\((?P<tickers>[^)]*)\)\s+)?\(CIK (?P<cik>\d+)\)\s*$")


def parse_display_name(s: str) -> tuple[str, str | None]:
    m = _DISPLAY_RE.match(s.strip())
    if not m:
        return s.strip(), None
    return m.group("name").strip(), (m.group("tickers") or None)


@dataclass
class Row:
    accession: str
    cik: int
    company: str
    tickers: str | None
    form: str
    filed: str | None
    items_efts: list[str] | None = None
    items_submissions: list[str] | None = None
    items_header: list[str] | None = None
    in_daily_index: bool = False
    filing_index_url: str = ""
    primary_document_url: str | None = None
    notes: list[str] = field(default_factory=list)

    def has_target(self, route: str) -> bool | None:
        items = getattr(self, f"items_{route}")
        return None if items is None else TARGET_ITEM in items


@dataclass
class Phase0Result:
    date: str
    run_at: str
    user_agent_declared: bool
    route_a_status: str
    route_b_status: str
    route_c_status: str
    filings_total: int = 0
    filings_by_route: dict[str, int] = field(default_factory=dict)
    item_302_by_route: dict[str, int] = field(default_factory=dict)
    item_302_union: int = 0
    disagreements: list[dict[str, Any]] = field(default_factory=list)
    requests: dict[str, int] = field(default_factory=dict)
    csv_path: str = ""
    rows_302: list[dict[str, Any]] = field(default_factory=list)


def run(settings: Settings, d: date, client: EdgarClient | None = None) -> Phase0Result:
    own_client = client is None
    client = client or EdgarClient.from_settings(settings)
    con = dbmod.connect(settings.db_path)
    rows: dict[str, Row] = {}
    res = Phase0Result(date=d.isoformat(), run_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       user_agent_declared=client.ua_declared, route_a_status="not run",
                       route_b_status="not run", route_c_status="not run")
    try:
        # ---- Route B: EDGAR full-text search ------------------------------------------
        try:
            hits = list(iter_all_hits(client.efts, forms=["8-K"], startdt=d, enddt=d))
            efts_filings: dict[str, EftsFiling] = group_hits(hits)
            for acc, f in efts_filings.items():
                if f.form not in FORMS_8K or f.file_date != d:
                    continue
                cik = f.ciks[0] if f.ciks else 0
                name, tickers = parse_display_name(f.display_names[0]) if f.display_names else ("", None)
                r = rows.setdefault(acc, Row(acc, cik, name, tickers, f.form, d.isoformat(),
                                             filing_index_url=filing_index_url(cik, acc)))
                r.items_efts = sorted(f.items)
                if f.primary_document:
                    r.primary_document_url = archive_file_url(cik, acc, f.primary_document)
            res.route_b_status = f"ok: {len(hits)} hits"
        except EdgarError as exc:
            res.route_b_status = f"failed: {exc}"

        # ---- Route A: daily index + headers (www.sec.gov) -----------------------------
        if not client.ua_declared:
            res.route_a_status = "blocked: SEC_USER_AGENT has no contact email (www.sec.gov returns 403)"
        else:
            try:
                text = client.daily_index(d, "master")
                if text is None:
                    res.route_a_status = "no daily index for this date (weekend, holiday or not yet published)"
                else:
                    entries = unique_filings(filter_forms(parse_master_index(text), FORMS_8K))
                    for e in entries:
                        r = rows.setdefault(e.accession, Row(e.accession, e.cik, e.company, None, e.form,
                                                             e.date_filed.isoformat(),
                                                             filing_index_url=filing_index_url(e.cik, e.accession)))
                        r.in_daily_index = True
                        sgml = client.filing_header_sgml(e.cik, e.accession)
                        hdr = parse_sgml_header(sgml)
                        r.items_header = sorted(hdr.items)
                        stored = client.raw_store.path_for(e.cik, e.accession, f"{e.accession}.hdr.sgml")
                        dbmod.upsert_filing(con, accession=e.accession, cik=e.cik, form=e.form,
                                            company_name=e.company, items=r.items_header,
                                            filed_at=hdr.filed or e.date_filed, accepted_at=hdr.accepted,
                                            period_of_report=hdr.period, url=r.filing_index_url,
                                            header_path=str(stored), discovered_via="daily_index")
                        for ent in hdr.entities:
                            if ent.cik:
                                dbmod.upsert_entity(con, accession=e.accession, role=ent.role, cik=ent.cik,
                                                    name=ent.name, sic=ent.sic,
                                                    state_of_incorporation=ent.state_of_incorporation,
                                                    business_state=ent.business_state)
                    res.route_a_status = f"ok: {len(entries)} 8-K/8-K/A filings in daily index"
            except UndeclaredUserAgentError as exc:
                res.route_a_status = f"blocked: {exc}"
            except EdgarError as exc:
                res.route_a_status = f"failed: {exc}"

        # ---- Route C: submissions JSON, every filer seen in A or B ---------------------
        try:
            by_cik: dict[int, list[Row]] = {}
            for r in rows.values():
                by_cik.setdefault(r.cik, []).append(r)
            missing = 0
            for cik, rs in by_cik.items():
                sub = client.submissions(cik)
                recent = sub.get("filings", {}).get("recent", {})
                acc_list = recent.get("accessionNumber", [])
                pos = {a: i for i, a in enumerate(acc_list)}
                for r in rs:
                    i = pos.get(r.accession)
                    if i is None:
                        r.notes.append("not in filer's submissions JSON (may be filed under another CIK)")
                        missing += 1
                        continue
                    items_s = recent.get("items", [""] * len(acc_list))[i] or ""
                    r.items_submissions = sorted(x.strip() for x in items_s.split(",") if x.strip())
                    if not r.company:
                        r.company = sub.get("name") or ""
                    if not r.tickers and sub.get("tickers"):
                        r.tickers = ", ".join(sub["tickers"])
                    prim = recent.get("primaryDocument", [None] * len(acc_list))[i]
                    if prim and not r.primary_document_url:
                        r.primary_document_url = archive_file_url(cik, r.accession, prim)
            res.route_c_status = f"ok: {len(by_cik)} filers checked; {missing} filings not found in filer JSON"
        except EdgarError as exc:
            res.route_c_status = f"failed: {exc}"

        # ---- persist B/C results ------------------------------------------------------
        for r in rows.values():
            if r.items_efts is not None or r.items_submissions is not None:
                items = r.items_header or r.items_submissions or r.items_efts
                via = "efts" if r.items_efts is not None else "submissions"
                dbmod.upsert_filing(con, accession=r.accession, cik=r.cik, form=r.form, company_name=r.company,
                                    items=items, filed_at=d, url=r.filing_index_url,
                                    primary_document=(r.primary_document_url or "").rsplit("/", 1)[-1] or None,
                                    discovered_via=via)
                if r.items_submissions is not None and via != "submissions":
                    dbmod.upsert_filing(con, accession=r.accession, cik=r.cik, form=r.form,
                                        discovered_via="submissions")

        # ---- reconcile ------------------------------------------------------------------
        routes = {"daily_index_header": "header", "efts": "efts", "submissions": "submissions"}
        res.filings_total = len(rows)
        for label, key in routes.items():
            res.filings_by_route[label] = sum(1 for r in rows.values() if getattr(r, f"items_{key}") is not None)
            res.item_302_by_route[label] = sum(1 for r in rows.values() if r.has_target(key))
        union = [r for r in rows.values() if any(r.has_target(k) for k in routes.values())]
        res.item_302_union = len(union)
        for r in rows.values():
            votes = {label: r.has_target(key) for label, key in routes.items() if r.has_target(key) is not None}
            if len(set(votes.values())) > 1:
                res.disagreements.append({"accession": r.accession, "company": r.company, "item_3_02": votes})
            items_sets = {label: getattr(r, f"items_{key}") for label, key in routes.items()
                          if getattr(r, f"items_{key}") is not None}
            if len({tuple(v) for v in items_sets.values()}) > 1 and not any(
                    x["accession"] == r.accession for x in res.disagreements):
                r.notes.append(f"item lists differ across routes: {items_sets}")
        res.requests = dict(client.stats)

        out_dir = settings.reports_dir / "phase0"
        out_dir.mkdir(parents=True, exist_ok=True)
        csv_path = out_dir / f"8k_item302_{d:%Y%m%d}.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["accession", "cik", "company", "tickers", "form", "filed", "item_3_02_efts",
                        "item_3_02_submissions", "item_3_02_header", "items_submissions", "filing_index_url",
                        "primary_document_url", "notes"])
            for r in sorted(union, key=lambda x: (x.company.lower(), x.accession)):
                w.writerow([r.accession, r.cik, r.company, r.tickers or "", r.form, r.filed, r.has_target("efts"),
                            r.has_target("submissions"), r.has_target("header"),
                            ",".join(r.items_submissions or []), r.filing_index_url,
                            r.primary_document_url or "", "; ".join(r.notes)])
        res.csv_path = str(csv_path)
        res.rows_302 = [asdict(r) for r in sorted(union, key=lambda x: (x.company.lower(), x.accession))]
        (out_dir / f"summary_{d:%Y%m%d}.json").write_text(json.dumps(asdict(res), indent=2, default=str))
        return res
    finally:
        con.close()
        if own_client:
            client.close()
