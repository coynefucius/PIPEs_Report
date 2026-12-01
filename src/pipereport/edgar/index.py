"""Parse EDGAR daily-index and full-index `master` files.

Format (pipe-delimited after a dashed separator line):
    CIK|Company Name|Form Type|Date Filed|File Name
    --------------------------------------------------------------------------------
    1000045|EXAMPLE CORP|8-K|20261130|edgar/data/1000045/0000950170-26-123456.txt
Daily files write the date as YYYYMMDD; full-index files as YYYY-MM-DD.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

_FILE_RE = re.compile(r"edgar/data/(\d+)/(\d{10}-\d{2}-\d{6})\.txt$")


@dataclass(frozen=True)
class IndexEntry:
    cik: int
    company: str
    form: str
    date_filed: date
    filename: str
    accession: str


def _parse_date(s: str) -> date:
    s = s.strip()
    fmt = "%Y%m%d" if len(s) == 8 else "%Y-%m-%d"
    return datetime.strptime(s, fmt).date()


def parse_master_index(text: str) -> list[IndexEntry]:
    entries: list[IndexEntry] = []
    lines = text.splitlines()
    start = 0
    for i, line in enumerate(lines):
        if line.startswith("-----"):
            start = i + 1
            break
    for line in lines[start:]:
        if not line.strip() or "|" not in line:
            continue
        parts = line.split("|")
        if len(parts) != 5:
            continue
        cik_s, company, form, filed, fname = (p.strip() for p in parts)
        m = _FILE_RE.search(fname)
        if not m or not cik_s.isdigit():
            continue
        entries.append(IndexEntry(int(cik_s), company, form, _parse_date(filed), fname, m.group(2)))
    return entries


def filter_forms(entries: list[IndexEntry], forms: set[str]) -> list[IndexEntry]:
    return [e for e in entries if e.form in forms]


def unique_filings(entries: list[IndexEntry]) -> list[IndexEntry]:
    """An accession filed by several filers appears once per filer; keep the first."""
    seen: set[str] = set()
    out = []
    for e in entries:
        if e.accession not in seen:
            seen.add(e.accession)
            out.append(e)
    return out
