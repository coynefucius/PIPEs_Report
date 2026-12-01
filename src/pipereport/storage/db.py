"""DuckDB database: connection and schema migrations.

Phase 0 creates only the tables the EDGAR client needs (`filings`, `filing_entities`,
`documents`). The rest of the SPEC §9 model lands with the phase that first writes to it.
Each migration is applied once and recorded in `schema_migrations`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import duckdb

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "phase0: filings, filing_entities, documents", """
        CREATE TABLE filings (
            accession        VARCHAR PRIMARY KEY,   -- 0001234567-26-000001
            cik              BIGINT NOT NULL,       -- primary filer / subject company
            company_name     VARCHAR,
            form             VARCHAR NOT NULL,
            items            VARCHAR[],             -- 8-K item numbers, e.g. ['3.02','9.01']
            filed_at         DATE,
            accepted_at      TIMESTAMP,
            period_of_report DATE,
            url              VARCHAR,               -- EDGAR filing index page
            primary_document VARCHAR,
            header_path      VARCHAR,               -- local raw-store path of the header used
            header_sha256    VARCHAR,
            discovered_via   VARCHAR[],             -- daily_index / efts / submissions
            first_seen_at    TIMESTAMP DEFAULT current_timestamp,
            updated_at       TIMESTAMP DEFAULT current_timestamp
        );
        CREATE TABLE filing_entities (
            accession              VARCHAR NOT NULL,
            role                   VARCHAR NOT NULL,  -- filer / subject-company / filed-by / reporting-owner / issuer
            cik                    BIGINT NOT NULL,
            name                   VARCHAR,
            sic                    VARCHAR,
            state_of_incorporation VARCHAR,
            business_state         VARCHAR,
            PRIMARY KEY (accession, role, cik)
        );
        CREATE TABLE documents (
            accession   VARCHAR NOT NULL,
            filename    VARCHAR NOT NULL,
            sequence    INTEGER,
            doc_type    VARCHAR,       -- EDGAR document type, e.g. 8-K, EX-10.1, EX-99.1
            exhibit_no  VARCHAR,       -- '10.1' for EX-10.1
            description VARCHAR,
            local_path  VARCHAR,
            text_path   VARCHAR,
            sha256      VARCHAR,
            size_bytes  BIGINT,
            PRIMARY KEY (accession, filename)
        );
    """),
]


def connect(db_path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path), read_only=read_only)
    if not read_only:
        migrate(con)
    return con


def migrate(con: duckdb.DuckDBPyConnection) -> list[int]:
    con.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                       version INTEGER PRIMARY KEY, description VARCHAR,
                       applied_at TIMESTAMP DEFAULT current_timestamp)""")
    done = {r[0] for r in con.execute("SELECT version FROM schema_migrations").fetchall()}
    applied = []
    for version, desc, sql in MIGRATIONS:
        if version in done:
            continue
        con.execute("BEGIN")
        try:
            con.execute(sql)
            con.execute("INSERT INTO schema_migrations (version, description) VALUES (?, ?)", [version, desc])
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        applied.append(version)
    return applied


def upsert_filing(con: duckdb.DuckDBPyConnection, *, accession: str, cik: int, form: str,
                  company_name: str | None = None, items: Iterable[str] | None = None,
                  filed_at=None, accepted_at=None, period_of_report=None, url: str | None = None,
                  primary_document: str | None = None, header_path: str | None = None,
                  header_sha256: str | None = None, discovered_via: str) -> None:
    """Insert or merge a filing. Non-null new values win; discovery sources accumulate."""
    con.execute("""
        INSERT INTO filings (accession, cik, company_name, form, items, filed_at, accepted_at,
                             period_of_report, url, primary_document, header_path, header_sha256,
                             discovered_via)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, [?])
        ON CONFLICT (accession) DO UPDATE SET
            company_name     = COALESCE(excluded.company_name, filings.company_name),
            items            = COALESCE(excluded.items, filings.items),
            filed_at         = COALESCE(excluded.filed_at, filings.filed_at),
            accepted_at      = COALESCE(excluded.accepted_at, filings.accepted_at),
            period_of_report = COALESCE(excluded.period_of_report, filings.period_of_report),
            url              = COALESCE(excluded.url, filings.url),
            primary_document = COALESCE(excluded.primary_document, filings.primary_document),
            header_path      = COALESCE(excluded.header_path, filings.header_path),
            header_sha256    = COALESCE(excluded.header_sha256, filings.header_sha256),
            discovered_via   = list_sort(list_distinct(list_concat(filings.discovered_via, excluded.discovered_via))),
            updated_at       = now()
    """, [accession, cik, company_name, form, list(items) if items is not None else None, filed_at,
          accepted_at, period_of_report, url, primary_document, header_path, header_sha256, discovered_via])


def upsert_entity(con: duckdb.DuckDBPyConnection, *, accession: str, role: str, cik: int,
                  name: str | None, sic: str | None, state_of_incorporation: str | None,
                  business_state: str | None) -> None:
    con.execute("""
        INSERT INTO filing_entities VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (accession, role, cik) DO UPDATE SET
            name = COALESCE(excluded.name, filing_entities.name),
            sic = COALESCE(excluded.sic, filing_entities.sic),
            state_of_incorporation = COALESCE(excluded.state_of_incorporation, filing_entities.state_of_incorporation),
            business_state = COALESCE(excluded.business_state, filing_entities.business_state)
    """, [accession, role, cik, name, sic, state_of_incorporation, business_state])
