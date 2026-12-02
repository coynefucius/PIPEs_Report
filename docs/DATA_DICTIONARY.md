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

## Phase 1 tables (migration 2)

| Table | Key | Purpose |
|---|---|---|
| `issuers` | cik | Issuer profile from EDGAR submissions JSON: name, tickers, exchanges, `listing_bucket` (nasdaq / nyse / nyse_american / otc / other / none; NYSE American split out with the Nasdaq Trader symbol directory), SIC (`is_blank_check` = 6770), `is_fpi` (files 20-F/40-F/6-K and no 10-K/10-Q), incorporation state, business state/country, filer category. **Listing is as of the fetch date, not the deal date** (`listing_status_note`). |
| `discovery_hits` | (accession, route, signal) | Why a filing was found. Routes: `form`, `items` (8-K item numbers), `efts_phrase`, `efts_party`, `local_fts`. Signals like `item:3.02`, `phrase:pre-funded warrants`, `party:yorkville`. |
| `deal_candidates` | candidate_id = `<cik>:<first accession>` | Financing filings of one issuer within 14 days of each other, with the rules R1–R8 they met (`discovery/candidates.py`) and `strength` (strong if any of R1 item 3.02, R3 offering prospectus, R4 resale prospectus with phrase, R6 Form D). Not deals: Phase 2 builds deals from them. |
| `vendor_records` | record_id | One vendor listing as received (PrivateRaise PIPE Daily: one row per placement per daily issue). `vendor_deal_key` de-duplicates across issues (`pr:<placementid>`). `raw` keeps every labeled field. **Internal only; never published.** |
| `vendor_matches` | (vendor, vendor_deal_key) | Whether EDGAR discovery found the vendor's placement, the candidate matched and how the issuer was resolved (ticker / name). |
| `gap_queue` | gap_id | Open discovery gaps: `vendor_not_found` (with reason) and, from Phase 2, `edgar_not_in_vendor`. |

## Phase 2 tables (migration 3)

| Table | Key | Purpose |
|---|---|---|
| `deals` | deal_id | One financing transaction (SPEC §3.2): primary type A–G, sub-type, status, every key date, quarter attribution (§3.4), size fields kept separate (gross, cash funded, face, committed), flags. |
| `legs` | (deal_id, leg_id) | Securities in the deal: common, pre-funded, each warrant series, note, preferred, unit. |
| `terms` | term_id | **Field-level provenance.** One row per field value per version: value (num/text/json), unit, `null_reason`, `is_estimate`, `effective_from` and `superseded_by` (amendments), `source_type` (edgar / derived / manual / vendor), accession, document, locator, verbatim quote, `derived_from`, extractor, model, schema version, confidence, reviewer. Field names come from `extraction/catalog.py`. Only `edgar` terms with a quote, or `derived` terms with inputs, can be published (`extraction/validate.publishable`). |
| `deal_events` | event_id | Dated events: announced, priced, closed, tranche funded, upsized, amended, reset triggered, draw, conversion, default, terminated. `is_lagged` marks 10-Q-sourced events (ELOC draws). |
| `deal_parties` | (deal_id, party_name_raw, role) | Parties as named in the filing, with role, sub-role, allocation and `is_estimate`; `party_id` filled by entity resolution (Phase 3). |
| `review_queue` | item_id | Items needing a human: low confidence, validation failures, top-50 deals, league-table movers. Stores the resolution and reviewer. |
| `restatements` | restatement_id | Corrections to values already published in an edition (SPEC §2.7). |

## Reference files (committed, curated, cited)

| File | Contents |
|---|---|
| `config/lexicon.yaml` | Phrase-sweep lexicon (SPEC §5.2) and the forms swept |
| `config/parties_seed.yaml` | Seed parties and discovery search terms (SPEC §8); terms marked `unverified` are search inputs only |
| `reference/reg_items_*.json` | Regulatory tracker items (SPEC §12) with primary-source citations and a check of each seed-baseline claim |
| `reference/listing_rules.json` | Continued-listing thresholds with rule citations and verbatim quotes (SPEC §11.2). One object per standard, exchange and tier; `operator`/`threshold` state the deficiency condition (D-022); `status` is effective / approved_not_effective / stayed / proposed; Nasdaq rows quote SEC orders, Listing Center FAQs or the Continued Listing Guide, not the rulebook (D-021). Checked by `tests/test_listing_rules.py`. |

## Phase 3 tables (migration 4)

| Table | Key | Purpose |
|---|---|---|
| `parties` | party_id (slug of the canonical name) | Canonical party with `party_type` and `parent_party_id` (vehicle → manager rollup; league tables show the manager, vehicles go in the appendix). |
| `party_aliases` | alias_norm | Normalized alias → party. `verified` becomes true only when the alias is seen naming that party in a filing (`source` = accession) or a person confirms it. Seed search terms load as unverified. |
| `party_history` | (party_id, name) | Effective-dated names and successor firms (mergers, rebrands, acquisitions). Credit goes to the name in use at the deal date, rolling up to the successor. |
| `party_match_proposals` | (raw_name, party_id) | Fuzzy matches between 0.80 and 0.97, or against unverified aliases, waiting for a human. Nothing below the auto threshold merges on its own. |
| `merge_log` | log_id | Every alias addition, parent link, merge and rejected proposal, with method, score and who decided. |
