"""EDGAR full-text search (efts.sec.gov). Undocumented, so used alongside the indexes, never alone.

Each EFTS hit is one *document*; `_id` is "<accession>:<filename>". Filing-level records are
built by grouping hits on accession (`adsh`).

Observed behaviour (checked 2026-12-01, see docs/SOURCE_ACCESS.md):
  * `forms=8-K` matches on root form, so it returns 8-K and 8-K/A main documents.
  * Combining forms (`forms=8-K,8-K/A`) returned only the 5 amendments for 2026-11-30, not the
    211 filings `forms=8-K` returned. Query one root form at a time.
  * Pages hold 100 hits; page with `from`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterator

PAGE_SIZE = 100
MAX_WINDOW = 10_000  # EFTS will not page past this many hits for one query


@dataclass
class EftsFiling:
    accession: str
    form: str
    file_date: date | None
    ciks: list[int]
    display_names: list[str]
    items: list[str]
    sics: list[str] = field(default_factory=list)
    biz_locations: list[str] = field(default_factory=list)
    inc_states: list[str] = field(default_factory=list)
    period_ending: date | None = None
    documents: list[tuple[str, str]] = field(default_factory=list)  # (filename, file_type)
    primary_document: str | None = None


def _date(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def group_hits(hits: list[dict[str, Any]]) -> dict[str, EftsFiling]:
    out: dict[str, EftsFiling] = {}
    for hit in hits:
        src = hit.get("_source", {})
        adsh = src.get("adsh") or hit.get("_id", "").split(":", 1)[0]
        filename = hit.get("_id", "").split(":", 1)[-1]
        f = out.get(adsh)
        if f is None:
            f = EftsFiling(
                accession=adsh,
                form=src.get("form") or "",
                file_date=_date(src.get("file_date")),
                ciks=[int(c) for c in src.get("ciks") or [] if str(c).isdigit()],
                display_names=list(src.get("display_names") or []),
                items=list(src.get("items") or []),
                sics=list(src.get("sics") or []),
                biz_locations=list(src.get("biz_locations") or []),
                inc_states=list(src.get("inc_states") or []),
                period_ending=_date(src.get("period_ending")),
            )
            out[adsh] = f
        f.documents.append((filename, src.get("file_type") or ""))
        if src.get("sequence") in (1, "1") or (f.primary_document is None and src.get("file_type") == f.form):
            f.primary_document = filename
    return out


def iter_all_hits(search_page, **query: Any) -> Iterator[dict[str, Any]]:
    """Page through every hit for a query. `search_page(from_=n, **query)` returns one EFTS page."""
    start = 0
    while True:
        page = search_page(from_=start, **query)
        hits = page.get("hits", {}).get("hits", [])
        total = page.get("hits", {}).get("total", {}).get("value", 0)
        yield from hits
        start += len(hits)
        if not hits or start >= total or start >= MAX_WINDOW:
            break
