# Data dictionary

Database: DuckDB at `$PIPES_DATA_DIR/db/pipes.duckdb`. Schema changes are numbered migrations in
`src/pipereport/storage/db.py` and recorded in `schema_migrations`. Tables from SPEC §9 that are not
listed here do not exist yet.

## `filings` (migration 1)

One row per EDGAR accession.

| Column | Type | Meaning |
|---|---|---|
| accession | VARCHAR PK | EDGAR accession number, dashed form `0001234567-26-000001` |
| cik | BIGINT | Primary filer CIK (subject company for 13D/G; issuer for Forms 3/4) |
| company_name | VARCHAR | Conformed name at filing date |
| form | VARCHAR | EDGAR form type (`8-K`, `8-K/A`, `424B5`, …) |
| items | VARCHAR[] | 8-K item numbers (e.g. `['3.02','9.01']`). Source precedence: filing header > submissions JSON > EFTS |
| filed_at | DATE | EDGAR filing date |
| accepted_at | TIMESTAMP | EDGAR acceptance time (Eastern), from the header. Decides pre/post-market for the SPEC §2.6 base price |
| period_of_report | DATE | Date of the earliest event reported |
| url | VARCHAR | EDGAR filing index page |
| primary_document | VARCHAR | Primary document filename |
| header_path | VARCHAR | Raw-store path of the header file used |
| header_sha256 | VARCHAR | Hash of that header |
| discovered_via | VARCHAR[] | Every route that found the filing: `daily_index`, `efts`, `submissions` |
| first_seen_at / updated_at | TIMESTAMP | Pipeline timestamps |

## `filing_entities` (migration 1)

Every company named in a filing header. PK (accession, role, cik).

| Column | Type | Meaning |
|---|---|---|
| role | VARCHAR | `filer`, `subject-company`, `filed-by`, `reporting-owner`, `issuer` |
| cik, name | | Entity CIK and conformed name |
| sic | VARCHAR | Assigned SIC code (6770 = blank check) |
| state_of_incorporation | VARCHAR | From header; two-letter code or country code for FPIs |
| business_state | VARCHAR | Business-address state, **not** mail address (used for HQ country) |

## `documents` (migration 1)

One row per file in a filing. PK (accession, filename). Columns: `sequence`, `doc_type` (EDGAR type such
as `EX-10.1`), `exhibit_no` (`10.1`), `description`, `local_path` (raw store), `text_path` (extracted
text, Phase 2), `sha256`, `size_bytes`. Populated from Phase 1.

## On-disk stores

| Path | Contents | Mutability |
|---|---|---|
| `raw/edgar/<cik>/<accession>/<filename>` | Filing files exactly as served by EDGAR | Write-once, read-only. Differing bytes go to `raw/conflicts/` and raise an error |
| `http_cache/<host>/…` | Index files, JSON APIs, web pages (`.body` + `.json` metadata) | TTL per `config.yaml` `sec.cache_ttl_seconds`; past daily indexes never expire |
| `state/sec_ratelimit.json` | Shared token-bucket state | Rewritten under `flock` |
| `logs/fetch_YYYYMMDD.jsonl` | One line per network request: url, status, bytes, ms | Append-only |
| `reports/phase0/` | Phase 0 test outputs (CSV + JSON summary) | Regenerated per run |
