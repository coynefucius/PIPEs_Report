"""Phrase and party sweeps through EDGAR full-text search (SPEC §5.2, §5.3).

One EFTS query per (term, root form) over the window. Every hit is recorded in `discovery_hits`
(route efts_phrase / efts_party), and filings not yet in `filings` are added with discovered_via=efts.
EFTS is undocumented, so these hits supplement the index sweep, never replace it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

import yaml

from ..edgar.client import EdgarClient, EdgarError, filing_index_url
from ..edgar.efts import group_hits, iter_all_hits
from ..storage import db as dbmod
from .index_sweep import add_hit


def load_lexicon(path: Path) -> tuple[list[tuple[str, str, bool]], list[str], set[str]]:
    """Returns ([(group, phrase, financing)], sweep_forms, efts_skip_phrases)."""
    cfg = yaml.safe_load(path.read_text())
    phrases = [(g, p, bool(spec.get("financing", True)))
               for g, spec in cfg["groups"].items() for p in spec["phrases"]]
    skip = {x["phrase"] for x in cfg.get("efts_skip", [])}
    return phrases, list(cfg["sweep_forms"]), skip


def load_party_terms(path: Path) -> list[tuple[str, str, str]]:
    """Returns [(category, party name, search term)]."""
    cfg = yaml.safe_load(path.read_text())
    return [(cat, p["name"], t) for cat, ps in cfg.items() for p in ps for t in p["search_terms"]]


def party_signal(name: str) -> str:
    return "party:" + "".join(ch.lower() if ch.isalnum() else "_" for ch in name).strip("_")


@dataclass
class EftsSweepResult:
    queries: int = 0
    hits: int = 0
    filings_new: int = 0
    by_term: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)


def _run_term(client: EdgarClient, con, res: EftsSweepResult, term: str, route: str, signal: str,
              forms: list[str], start: date, end: date, known: set[str]) -> None:
    count = 0
    for form in forms:
        res.queries += 1
        try:
            hits = list(iter_all_hits(client.efts, q=f'"{term}"', forms=[form], startdt=start, enddt=end))
        except EdgarError as exc:
            res.errors.append(f"{term} / {form}: {exc}")
            continue
        if len(hits) >= 10_000:
            res.truncated.append(f"{term} / {form}")
        for acc, f in group_hits(hits).items():
            if not (f.file_date and start <= f.file_date <= end):
                continue
            cik = f.ciks[0] if f.ciks else None
            if acc not in known and cik:
                dbmod.upsert_filing(con, accession=acc, cik=cik, form=f.form, filed_at=f.file_date,
                                    company_name=(f.display_names[0].split("  (")[0] if f.display_names else None),
                                    items=f.items or None, url=filing_index_url(cik, acc), discovered_via="efts")
                known.add(acc)
                res.filings_new += 1
            docs = ",".join(sorted({d for d, _ in f.documents}))[:500]
            add_hit(con, acc, route, signal, cik, f.form, f.file_date, detail=docs)
            count += 1
    res.hits += count
    res.by_term[f"{route}:{term}"] = count


def sweep(settings, client: EdgarClient, start: date, end: date,
          progress: Callable[[str], None] = print, phrases_only: bool = False,
          parties_only: bool = False) -> EftsSweepResult:
    repo = settings.repo_root
    phrases, forms, skip = load_lexicon(repo / "config" / "lexicon.yaml")
    parties = load_party_terms(repo / "config" / "parties_seed.yaml")
    res = EftsSweepResult()
    con = dbmod.connect(settings.db_path)
    try:
        known = {r[0] for r in con.execute("SELECT accession FROM filings").fetchall()}
        if not parties_only:
            for group, phrase, _fin in phrases:
                if phrase in skip:
                    continue
                _run_term(client, con, res, phrase, "efts_phrase", f"phrase:{phrase.lower()}", forms, start, end, known)
                progress(f"phrase {phrase!r}: {res.by_term[f'efts_phrase:{phrase}']} hits")
        if not phrases_only:
            for cat, name, term in parties:
                _run_term(client, con, res, term, "efts_party", party_signal(name), forms, start, end, known)
                progress(f"party {term!r}: {res.by_term[f'efts_party:{term}']} hits")
        return res
    finally:
        con.close()
