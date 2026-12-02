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
    (2, "phase1: issuers, discovery_hits, vendor_records, vendor_deals, vendor_matches, gap_queue, deal_candidates", """
        CREATE TABLE issuers (
            cik                     BIGINT PRIMARY KEY,
            name                    VARCHAR,
            tickers                 VARCHAR[],
            exchanges               VARCHAR[],      -- as reported by EDGAR submissions JSON at fetch time
            listing_bucket          VARCHAR,        -- nasdaq / nyse / nyse_american / otc / other / none
            sic                     VARCHAR,
            sic_description         VARCHAR,
            is_blank_check          BOOLEAN,        -- SIC 6770
            is_fpi                  BOOLEAN,        -- files 20-F / 40-F / 6-K
            state_of_incorporation  VARCHAR,
            business_state_or_country VARCHAR,      -- EDGAR code: US state or country code
            business_is_foreign     BOOLEAN,
            entity_type             VARCHAR,
            filer_category          VARCHAR,
            fiscal_year_end         VARCHAR,
            former_names            JSON,
            submissions_fetched_at  TIMESTAMP,
            listing_status_note     VARCHAR         -- caveat: exchanges are current, not as of the deal date
        );
        CREATE TABLE discovery_hits (
            accession   VARCHAR NOT NULL,
            route       VARCHAR NOT NULL,   -- items / efts_phrase / efts_party / local_fts / form
            signal      VARCHAR NOT NULL,   -- e.g. item:3.02, phrase:standby equity purchase agreement, party:yorkville
            cik         BIGINT,
            form        VARCHAR,
            filed_at    DATE,
            detail      VARCHAR,
            found_at    TIMESTAMP DEFAULT now(),
            PRIMARY KEY (accession, route, signal)
        );
        CREATE TABLE vendor_records (
            record_id        VARCHAR PRIMARY KEY,   -- sha256 of vendor + source_ref + listing text
            vendor           VARCHAR NOT NULL,
            feed             VARCHAR NOT NULL,      -- pipe_daily / export / newsletter
            received_date    DATE,
            source_ref       VARCHAR,               -- e.g. Gmail message id or export file name
            section          VARCHAR,
            issuer_name      VARCHAR,
            ticker           VARCHAR,
            exchange         VARCHAR,
            announce_date    DATE,
            close_date       DATE,
            pricing_date     DATE,
            security_type    VARCHAR,
            deal_type        VARCHAR,
            amount_usd       DOUBLE,
            price_per_share  DOUBLE,
            investors        VARCHAR[],
            placement_agents VARCHAR[],
            legal_counsel    VARCHAR[],
            vendor_deal_id   VARCHAR,
            vendor_deal_key  VARCHAR,               -- our dedup key across daily issues
            raw              JSON,
            loaded_at        TIMESTAMP DEFAULT now()
        );
        CREATE TABLE deal_candidates (
            candidate_id  VARCHAR PRIMARY KEY,      -- <cik>:<first accession>
            cik           BIGINT NOT NULL,
            first_filed   DATE,
            last_filed    DATE,
            accessions    VARCHAR[],
            signals       VARCHAR[],
            strength      VARCHAR,                  -- strong / weak
            built_at      TIMESTAMP DEFAULT now()
        );
        CREATE TABLE vendor_matches (
            vendor           VARCHAR NOT NULL,
            vendor_deal_key  VARCHAR NOT NULL,
            cik              BIGINT,
            candidate_id     VARCHAR,
            match_method     VARCHAR,               -- ticker / name / none
            status           VARCHAR NOT NULL,      -- matched / unmatched / out_of_scope
            detail           VARCHAR,
            matched_at       TIMESTAMP DEFAULT now(),
            PRIMARY KEY (vendor, vendor_deal_key)
        );
        CREATE TABLE gap_queue (
            gap_id       VARCHAR PRIMARY KEY,
            kind         VARCHAR NOT NULL,          -- vendor_not_found / edgar_not_in_vendor
            vendor       VARCHAR,
            vendor_deal_key VARCHAR,
            cik          BIGINT,
            candidate_id VARCHAR,
            reason       VARCHAR,
            opened_at    TIMESTAMP DEFAULT now(),
            resolved_at  TIMESTAMP,
            resolution   VARCHAR
        );
    """),
    (3, "phase2: deals, legs, terms (field-level provenance), deal_events, deal_parties, review_queue, restatements", """
        CREATE TABLE deals (
            deal_id            VARCHAR PRIMARY KEY,
            cik                BIGINT NOT NULL,
            primary_type       VARCHAR NOT NULL,   -- A..G (extraction/catalog.py)
            sub_type           VARCHAR,
            status             VARCHAR NOT NULL,   -- announced / closed / pending / terminated
            announcement_date  DATE, signing_date DATE, pricing_date DATE, closing_date DATE,
            termination_date   DATE, shareholder_approval_date DATE, registration_effective_date DATE,
            quarter            VARCHAR,            -- attribution per SPEC §3.4
            gross_proceeds_usd DOUBLE, cash_funded_usd DOUBLE, face_usd DOUBLE, committed_usd DOUBLE,
            currency           VARCHAR DEFAULT 'USD',
            flags              VARCHAR[],
            candidate_id       VARCHAR,
            created_at         TIMESTAMP DEFAULT now(),
            updated_at         TIMESTAMP DEFAULT now()
        );
        CREATE TABLE legs (
            deal_id        VARCHAR NOT NULL,
            leg_id         VARCHAR NOT NULL,
            security_type  VARCHAR NOT NULL,       -- common / prefunded_warrant / warrant / note / preferred / unit / ...
            series         VARCHAR,
            quantity       DOUBLE,
            price          DOUBLE,
            exercise_price DOUBLE,
            term_years     DOUBLE,
            PRIMARY KEY (deal_id, leg_id)
        );
        CREATE TABLE terms (
            term_id        VARCHAR PRIMARY KEY,
            deal_id        VARCHAR NOT NULL,
            leg_id         VARCHAR,
            field          VARCHAR NOT NULL,       -- name from extraction/catalog.py
            value_json     JSON,
            value_num      DOUBLE,
            value_text     VARCHAR,
            unit           VARCHAR,
            null_reason    VARCHAR,                -- not_disclosed / redacted / not_found / ambiguous / pending_filing
            is_estimate    BOOLEAN DEFAULT false,
            effective_from DATE,
            superseded_by  VARCHAR,                -- term_id of the newer version (amendments)
            source_type    VARCHAR NOT NULL,       -- edgar / derived / manual / vendor (vendor never publishable)
            accession      VARCHAR,
            document       VARCHAR,
            locator        VARCHAR,
            quote          VARCHAR,
            derived_from   VARCHAR[],              -- term_ids a derived value was computed from
            extractor      VARCHAR,                -- rule / llm / human
            model          VARCHAR,
            schema_version VARCHAR,
            confidence     DOUBLE,
            reviewed_by    VARCHAR,
            reviewed_at    TIMESTAMP,
            created_at     TIMESTAMP DEFAULT now()
        );
        CREATE TABLE deal_events (
            event_id    VARCHAR PRIMARY KEY,
            deal_id     VARCHAR NOT NULL,
            event_type  VARCHAR NOT NULL,          -- announced / priced / closed / tranche_funded / upsized / amended /
                                                   -- reset_triggered / draw / conversion / default / terminated
            event_date  DATE,
            amount_usd  DOUBLE,
            shares      DOUBLE,
            price       DOUBLE,
            accession   VARCHAR,
            quote       VARCHAR,
            is_lagged   BOOLEAN DEFAULT false      -- e.g. ELOC draws learned from the next 10-Q
        );
        CREATE TABLE deal_parties (
            deal_id        VARCHAR NOT NULL,
            party_name_raw VARCHAR NOT NULL,       -- as named in the filing
            party_id       VARCHAR,                -- canonical party (Phase 3)
            role           VARCHAR NOT NULL,       -- investor / placement_agent / underwriter / issuer_counsel / ...
            sub_role       VARCHAR,                -- lead / co-agent / bookrunner / co-manager
            allocation_usd DOUBLE,
            is_estimate    BOOLEAN DEFAULT false,
            accession      VARCHAR,
            document       VARCHAR,
            quote          VARCHAR,
            PRIMARY KEY (deal_id, party_name_raw, role)
        );
        CREATE TABLE review_queue (
            item_id     VARCHAR PRIMARY KEY,
            deal_id     VARCHAR,
            term_id     VARCHAR,
            reason      VARCHAR NOT NULL,          -- low_confidence / validation:<rule> / top50 / league_top10 / ...
            severity    VARCHAR NOT NULL,          -- high / medium / low
            detail      VARCHAR,
            status      VARCHAR DEFAULT 'open',    -- open / approved / edited / rejected
            created_at  TIMESTAMP DEFAULT now(),
            resolved_by VARCHAR,
            resolved_at TIMESTAMP,
            resolution  VARCHAR
        );
        CREATE TABLE restatements (
            restatement_id VARCHAR PRIMARY KEY,
            edition        VARCHAR NOT NULL,       -- edition in which the original value was published
            deal_id        VARCHAR,
            field          VARCHAR,
            old_value      VARCHAR,
            new_value      VARCHAR,
            reason         VARCHAR,
            recorded_at    TIMESTAMP DEFAULT now()
        );
    """),
    (4, "phase3: parties, party_aliases, party_history, party_match_proposals, merge_log", """
        CREATE TABLE parties (
            party_id        VARCHAR PRIMARY KEY,
            canonical_name  VARCHAR NOT NULL,
            party_type      VARCHAR NOT NULL,    -- investor_fund / fund_manager / broker_dealer / law_firm / auditor /
                                                 -- spac_sponsor / fpa_provider / other
            parent_party_id VARCHAR,             -- vehicle -> manager rollup
            notes           VARCHAR,
            created_at      TIMESTAMP DEFAULT now()
        );
        CREATE TABLE party_aliases (
            alias_norm  VARCHAR PRIMARY KEY,     -- normalized alias (entities/resolve.normalize)
            alias       VARCHAR NOT NULL,        -- as first seen
            party_id    VARCHAR NOT NULL,
            verified    BOOLEAN DEFAULT false,   -- true once seen naming this party in a filing
            source      VARCHAR,                 -- accession or 'seed:SPEC §8'
            added_by    VARCHAR,
            added_at    TIMESTAMP DEFAULT now()
        );
        CREATE TABLE party_history (
            party_id           VARCHAR NOT NULL,
            name               VARCHAR NOT NULL, -- name in use during [valid_from, valid_to)
            valid_from         DATE,
            valid_to           DATE,
            successor_party_id VARCHAR,          -- credit rolls up to the successor (SPEC §8)
            event              VARCHAR,          -- merger / rebrand / acquisition
            source             VARCHAR,
            PRIMARY KEY (party_id, name)
        );
        CREATE TABLE party_match_proposals (
            raw_name     VARCHAR NOT NULL,
            party_id     VARCHAR NOT NULL,
            score        DOUBLE,
            method       VARCHAR,                -- fuzzy / llm
            status       VARCHAR DEFAULT 'open', -- open / accepted / rejected
            context      VARCHAR,                -- accession where the raw name appeared
            created_at   TIMESTAMP DEFAULT now(),
            PRIMARY KEY (raw_name, party_id)
        );
        CREATE TABLE merge_log (
            log_id      VARCHAR PRIMARY KEY,
            action      VARCHAR NOT NULL,        -- add_alias / merge_parties / set_parent / reject_proposal
            from_ref    VARCHAR,
            to_party_id VARCHAR,
            score       DOUBLE,
            method      VARCHAR,
            decided_by  VARCHAR NOT NULL,
            note        VARCHAR,
            decided_at  TIMESTAMP DEFAULT now()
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
