"""Local full-text index over cached filing documents (SPEC §4, §5.2).

SQLite FTS5 (unicode61 tokenizer, no stemming, so phrase queries are exact). Lets any new phrase be
run retroactively over everything already downloaded, without going back to EDGAR.

Which documents: for in-scope issuers, the primary document and the deal exhibits (EX-1, EX-3, EX-4,
EX-5, EX-10, EX-99) of 8-K / 6-K / 424B filings. Document types come from the filing index page.
"""

from __future__ import annotations

import html
import re
import sqlite3
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from ..edgar.client import EdgarClient, EdgarError, filing_index_url
from ..storage.rawstore import normalize_accession, sha256_bytes

EXHIBIT_PREFIXES = ("EX-1.", "EX-3.", "EX-4.", "EX-5.", "EX-10.", "EX-99.")
TEXT_SUFFIXES = (".htm", ".html", ".txt", ".xml")
MAX_DOC_BYTES = 8_000_000


class _TextExtractor(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "td", "th"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "ix:header"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "ix:header") and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(content: bytes) -> str:
    raw = content.decode("utf-8", errors="replace")
    if "<" not in raw[:5000] and "<html" not in raw.lower()[:5000]:
        return raw
    p = _TextExtractor()
    p.feed(raw)
    text = html.unescape("".join(p.parts)).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


@dataclass
class IndexDoc:
    sequence: int | None
    description: str | None
    filename: str
    doc_type: str | None
    size: int | None


_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_HREF = re.compile(r'href="([^"]+)"', re.I)


def parse_filing_index(page: str) -> list[IndexDoc]:
    """Rows of the 'Document Format Files' table on an EDGAR -index.htm page."""
    docs = []
    for row in _ROW.findall(page):
        cells = _CELL.findall(row)
        if len(cells) < 4:
            continue
        m = _HREF.search(cells[2])
        if not m:
            continue
        fname = m.group(1).rsplit("/", 1)[-1].split("?")[0]
        if fname.startswith("ix?doc="):
            fname = fname.split("=", 1)[1].rsplit("/", 1)[-1]
        strip = lambda s: re.sub(r"<[^>]+>", "", s).strip()  # noqa: E731
        seq = strip(cells[0])
        size = strip(cells[4]) if len(cells) > 4 else ""
        docs.append(IndexDoc(int(seq) if seq.isdigit() else None, strip(cells[1]) or None, fname,
                             strip(cells[3]) or None, int(size) if size.isdigit() else None))
    return docs


def wanted(doc: IndexDoc, primary_form: str) -> bool:
    if not doc.filename.lower().endswith(TEXT_SUFFIXES):
        return False
    if doc.size and doc.size > MAX_DOC_BYTES:
        return False
    t = (doc.doc_type or "").upper()
    return t == primary_form.upper() or t.startswith(EXHIBIT_PREFIXES) or doc.sequence == 1


class FullTextIndex:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(path))
        self.con.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
            accession UNINDEXED, filename UNINDEXED, doc_type UNINDEXED, cik UNINDEXED, filed_at UNINDEXED,
            body, tokenize = 'unicode61')""")
        self.con.execute("CREATE TABLE IF NOT EXISTS indexed (accession TEXT, filename TEXT, sha256 TEXT, "
                         "PRIMARY KEY (accession, filename))")

    def has(self, accession: str, filename: str) -> bool:
        return self.con.execute("SELECT 1 FROM indexed WHERE accession = ? AND filename = ?",
                                [accession, filename]).fetchone() is not None

    def add(self, accession: str, filename: str, doc_type: str | None, cik: int, filed_at: str,
            text: str, sha: str) -> None:
        if self.has(accession, filename):
            return
        self.con.execute("INSERT INTO docs_fts VALUES (?, ?, ?, ?, ?, ?)",
                         [accession, filename, doc_type, cik, filed_at, text])
        self.con.execute("INSERT INTO indexed VALUES (?, ?, ?)", [accession, filename, sha])

    def commit(self) -> None:
        self.con.commit()

    def phrase(self, phrase: str) -> list[tuple[str, str, str]]:
        """(accession, filename, doc_type) of documents containing the exact phrase."""
        q = '"' + phrase.replace('"', '""') + '"'
        return self.con.execute("SELECT accession, filename, doc_type FROM docs_fts WHERE docs_fts MATCH ?",
                                [q]).fetchall()

    def close(self) -> None:
        self.con.close()


def index_filing(client: EdgarClient, fti: FullTextIndex, duck, accession: str, cik: int, form: str,
                 filed_at: str) -> int:
    """Download the wanted documents of one filing into the raw store and the FTS index."""
    acc = normalize_accession(accession)
    page = client.fetch(filing_index_url(cik, acc), max_age=None).content.decode("utf-8", "replace")
    n = 0
    for d in parse_filing_index(page):
        if not wanted(d, form) or fti.has(acc, d.filename):
            continue
        try:
            content = client.filing_file(cik, acc, d.filename)
        except EdgarError:
            continue
        text = html_to_text(content)
        sha = sha256_bytes(content)
        fti.add(acc, d.filename, d.doc_type, cik, filed_at, text, sha)
        ex = d.doc_type[3:] if d.doc_type and d.doc_type.upper().startswith("EX-") else None
        duck.execute("""INSERT INTO documents (accession, filename, sequence, doc_type, exhibit_no, description,
                        local_path, sha256, size_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT DO NOTHING""",
                     [acc, d.filename, d.sequence, d.doc_type, ex, d.description,
                      str(client.raw_store.path_for(cik, acc, d.filename)), sha, len(content)])
        n += 1
    return n


def build_and_sweep(settings, client: EdgarClient, start, end, progress=print, limit: int | None = None) -> dict:
    """Index in-scope 8-K / 6-K / 424B filings in [start, end], then run the lexicon locally."""
    import yaml

    from ..storage import db as dbmod
    from .index_sweep import add_hit

    duck = dbmod.connect(settings.db_path)
    fti = FullTextIndex(settings.data_dir / "db" / "fulltext.sqlite")
    stats = {"filings": 0, "documents": 0, "errors": 0, "phrase_hits": 0}
    try:
        rows = duck.execute("""
            SELECT f.accession, f.cik, f.form, f.filed_at FROM filings f JOIN issuers i ON i.cik = f.cik
            WHERE f.filed_at BETWEEN ? AND ?
              AND (i.listing_bucket IN ('nasdaq', 'nyse', 'nyse_american', 'otc') OR i.is_blank_check)
              AND (f.form IN ('6-K', '6-K/A', '424B1', '424B3', '424B4', '424B5', '424B7')
                   OR (f.form IN ('8-K', '8-K/A') AND len(list_intersect(coalesce(f.items, []),
                       ['1.01', '1.02', '2.03', '2.04', '3.02', '3.03', '5.03', '7.01', '8.01'])) > 0))
            ORDER BY f.filed_at, f.accession""", [start, end]).fetchall()
        if limit:
            rows = rows[:limit]
        progress(f"local index: {len(rows)} filings to index")
        for i, (acc, cik, form, filed) in enumerate(rows, 1):
            try:
                stats["documents"] += index_filing(client, fti, duck, acc, cik, form, str(filed))
                stats["filings"] += 1
            except EdgarError as exc:
                stats["errors"] += 1
                progress(f"  {acc}: {exc}")
            if i % 100 == 0:
                fti.commit()
                progress(f"  {i}/{len(rows)} filings indexed, {stats['documents']} documents")
        fti.commit()

        lex = yaml.safe_load((settings.repo_root / "config" / "lexicon.yaml").read_text())
        meta = {acc: (cik, form, filed) for acc, cik, form, filed in rows}
        for group in lex["groups"].values():
            for phrase in group["phrases"]:
                for acc, fname, _dt in fti.phrase(phrase):
                    if acc in meta:
                        cik, form, filed = meta[acc]
                        add_hit(duck, acc, "local_fts", f"phrase:{phrase.lower()}", cik, form, filed, detail=fname)
                        stats["phrase_hits"] += 1
        return stats
    finally:
        fti.close()
        duck.close()
