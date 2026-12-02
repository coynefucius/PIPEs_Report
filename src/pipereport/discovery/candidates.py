"""Turn discovery signals into deal candidates.

A filing is a *financing filing* when its signals meet one of the rules below. Financing filings of
the same issuer that fall within CLUSTER_GAP_DAYS of each other form one candidate. Candidates are
not deals: Phase 2 assembles and verifies deals from them. This step only measures discovery.

Rules (all require the issuer to be in scope: Nasdaq / NYSE / NYSE American / OTC, or a blank check):
  R1  8-K / 8-K/A reporting Item 3.02
  R2  8-K / 8-K/A reporting Item 1.01, 2.03, 3.03, 5.03, 7.01 or 8.01 plus a financing phrase or party hit
  R3  424B1 / 424B4 / 424B5 / 424B7 (offering prospectus), excluding structured-note programs
  R4  424B3 plus a financing phrase or party hit (resale / ELOC registrations)
  R5  S-1 / F-1 (and amendments)
  R6  Form D / D/A
  R7  6-K / 6-K/A plus a financing phrase or party hit
  R8  any other swept form with a party hit (e.g. SC 13G naming a PIPE fund)
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from . import forms as F

CLUSTER_GAP_DAYS = 14
IN_SCOPE_BUCKETS = {"nasdaq", "nyse", "nyse_american", "otc"}


@dataclass
class FilingSignals:
    accession: str
    cik: int
    form: str
    filed_at: date
    signals: set[str]


def financing_rule(fs: FilingSignals, structured_note_ciks: set[int]) -> str | None:
    s = fs.signals
    items = {x.split(":", 1)[1] for x in s if x.startswith("item:")}
    phrase_or_party = any(x.startswith(("phrase:", "party:")) for x in s)
    party = any(x.startswith("party:") for x in s)
    form = fs.form
    if form in F.CURRENT_REPORT:
        if items & F.FINANCING_ITEMS_STRONG:
            return "R1"
        if items & F.FINANCING_ITEMS_WITH_PHRASE and phrase_or_party:
            return "R2"
    if form in F.OFFERING_PROSPECTUS and fs.cik not in structured_note_ciks:
        return "R3"
    if form in F.RESALE_PROSPECTUS and phrase_or_party:
        return "R4"
    if form in F.REGISTRATION:
        return "R5"
    if form in F.FORM_D:
        return "R6"
    if form in F.FPI_REPORT and phrase_or_party:
        return "R7"
    if party:
        return "R8"
    return None


def build(con, start: date, end: date, structured_note_ciks: set[int] | None = None) -> dict[str, int]:
    """Rebuild `deal_candidates` for filings filed in [start, end]. Returns counts by rule."""
    structured_note_ciks = structured_note_ciks or set()
    rows = con.execute("""
        SELECT f.accession, f.cik, f.form, f.filed_at, list(DISTINCT h.signal) AS signals,
               i.listing_bucket, i.is_blank_check
        FROM filings f
        LEFT JOIN discovery_hits h ON h.accession = f.accession
        LEFT JOIN issuers i ON i.cik = f.cik
        WHERE f.filed_at BETWEEN ? AND ?
        GROUP BY ALL""", [start, end]).fetchall()

    by_cik: dict[int, list[tuple[FilingSignals, str]]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)
    for acc, cik, form, filed, signals, bucket, blank in rows:
        if bucket not in IN_SCOPE_BUCKETS and not blank:
            counts["out_of_scope_issuer"] += 1
            continue
        fs = FilingSignals(acc, cik, form, filed, {x for x in (signals or []) if x})
        rule = financing_rule(fs, structured_note_ciks)
        if rule:
            counts[rule] += 1
            by_cik[cik].append((fs, rule))

    con.execute("DELETE FROM deal_candidates WHERE first_filed BETWEEN ? AND ?", [start, end])
    n = 0
    for cik, items in by_cik.items():
        items.sort(key=lambda x: (x[0].filed_at, x[0].accession))
        cluster: list[tuple[FilingSignals, str]] = []

        def flush() -> None:
            nonlocal n
            if not cluster:
                return
            sigs = sorted({r for _, r in cluster} | {s for fs, _ in cluster for s in fs.signals})
            strong = any(r in ("R1", "R3", "R4", "R6") for _, r in cluster)
            con.execute("""INSERT OR REPLACE INTO deal_candidates
                           (candidate_id, cik, first_filed, last_filed, accessions, signals, strength)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        [f"{cik}:{cluster[0][0].accession}", cik, cluster[0][0].filed_at, cluster[-1][0].filed_at,
                         [fs.accession for fs, _ in cluster], sigs, "strong" if strong else "weak"])
            n += 1

        for fs, rule in items:
            if cluster and (fs.filed_at - cluster[-1][0].filed_at).days > CLUSTER_GAP_DAYS:
                flush()
                cluster = []
            cluster.append((fs, rule))
        flush()
    counts["candidates"] = n
    return dict(counts)
