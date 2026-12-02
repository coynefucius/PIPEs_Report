# Status, 2026-12-02

**Phase 0 is signed off except one item:** the SEC daily-index route still needs `SEC_USER_AGENT` (see
blockers). **Phase 1 is built but not yet run.** While waiting, groundwork for Phases 2, 3, 4 and 4b
was built and tested. 159 offline tests pass.

## Blockers (all on Brian)

1. **`SEC_USER_AGENT`** ("Helena Partners" + Brian's email, D-011). A privacy guard stops Claude from
   writing the email itself. Brian sets it in `.env` (a `!` command in the session) and as an
   environment variable in the cloud environment settings. Blocks the Phase 1 run and all EDGAR documents.
2. **`ANTHROPIC_API_KEY`** as an environment variable in the environment settings (Phase 2 extraction).
3. **Create the private GitHub data repository** `coynefucius/pipes_report_data` (approved; the session's
   GitHub connection cannot create repositories) and give the Claude GitHub App access to it.
4. **This repository is public.** It holds the spec, internal decisions and counsel flags. Recommend
   switching it to private.
5. **Vendor exports via Chrome.** Not reachable from the cloud session; needs a Claude session on
   Brian's computer that saves exports to a shared folder (D-013).
6. **Bloomberg pull** per `docs/MARKET_DATA_REQUEST.md` (Phase 4), plus counsel's view on Bloomberg licensing (D-014).

## Phase 1 (Discovery): built, waiting on the SEC User-Agent

- `make discover START=2026-09-01 END=2026-11-13`: daily index sweep over the SPEC §5.1 forms; issuer
  profiles and 8-K items from EDGAR submissions JSON; local SQLite FTS5 index of 8-K/6-K/424B documents
  and deal exhibits; phrase and party sweeps through EDGAR full-text search; deal candidates from
  rules R1–R8.
- `make recall MONTH=2026-10`: matches PrivateRaise placements to EDGAR candidates, fills `gap_queue`,
  writes an internal report under `data/reports/phase1/`.
- **Benchmark ready:** PrivateRaise PIPE Daily issues for Oct 1 – Nov 13 are parsed into vendor
  records. Counts and details are vendor content and stay in the private data repository and
  `data/reports/phase1/`, not in this repository. PIPE Daily lists only placements matching the
  subscription's selection settings, so recall is measured against that filtered set.

## Built ahead of schedule (tested; inputs pending)

| Phase | What | Where |
|---|---|---|
| 2 | Field catalog for types A–G (incl. 23/5 definition fields), JSON schemas with {value, unit, quote, document, locator, confidence, null_reason}; §7.3 validators; publishability gate; tables `deals`, `legs`, `terms`, `deal_events`, `deal_parties`, `review_queue`, `restatements` | `extraction/`, migration 3 |
| 3 | Entity resolution (exact → fuzzy → human, never auto-merge below 0.97 or against unverified aliases), vehicle → manager rollups, successor history, merge log; league-table credit engine (full + apportioned, estimates flagged, ELOCs kept out of PIPE $, prior-quarter rank, % verified, 90% gate) | `entities/`, `league/`, migration 4 |
| 4 | Base price (session-aware, review flags), post-deal returns vs index, Black-Scholes, realized vol, Treasury curve, effective discount, dilution, buckets; `prices` interface with a CSV source for Bloomberg exports | `metrics/`, `prices/` |
| 4b | Cusp indicators and score (weights in config) | `listing/cusp.py` |
| 4b | Regulatory tracker: 24 items verified against primary sources (SEC orders via GovInfo, exchange filings, DTC), each with verbatim quotes and a verdict on every SPEC §12.3 baseline claim; corrections logged in D-023 | `reference/reg_items_*.json` |
| 4b | Listing-rule table: 70 continued-listing standards (Nasdaq 36, NYSE 20, NYSE American 14) with thresholds, status and verbatim quotes; Nasdaq rows rest on SEC orders and Nasdaq guides because the rulebook blocks automated clients (D-021) | `reference/listing_rules.json` |
| 6 | Prose number checker (SPEC §2.8) | `report/numbers.py` |
| ops | Parquet snapshots with manifest hashes; publish to the data repo once approved | `storage/snapshot.py`, `make snapshot` |

Methodology decisions D-016 to D-020 (ELOCs in league tables, base-price session rule, return
horizons, effective-discount formula, entity thresholds) are in `docs/DECISIONS.md` for Brian's review.

---

# Phase 0 report (2026-12-01)

**State: built and tested; waiting for Brian's sign-off (SPEC §18).** One acceptance item is only partly
met: the www.sec.gov route needs the SEC User-Agent from SPEC §0 (see Open questions, Q1).

## What was built

| Piece | Where | Notes |
|---|---|---|
| Spec, working rules | `docs/SPEC.md` (verbatim), `CLAUDE.md` (§17 plus guardrails) | |
| Scaffold | `pyproject.toml` (Python 3.12, uv), `Makefile`, `config.yaml`, `.env.example`, `.gitignore` | Secrets only in `.env`; raw data in gitignored `data/` |
| Settings | `src/pipereport/config.py` | `config.yaml` + env; rejects a User-Agent with no contact email |
| Rate limiter | `src/pipereport/ratelimit.py` | Token bucket, 8 req/s, burst 1, **shared across processes** via a locked state file |
| Raw store and HTTP cache | `src/pipereport/storage/rawstore.py` | Filing files write-once and read-only by CIK/accession/filename; changed bytes go to `conflicts/` and raise. Other resources use a TTL cache |
| EDGAR client | `src/pipereport/edgar/client.py` | Declared User-Agent, gzip, backoff with jitter + `Retry-After`, request log, daily/full index, filing files, `.hdr.sgml` headers, submissions, companyfacts, full-text search |
| Parsers | `edgar/index.py`, `edgar/headers.py`, `edgar/efts.py` | Master index (daily and full formats); SGML and text headers (8-K item descriptions mapped to numbers); EFTS hit grouping |
| Database | `src/pipereport/storage/db.py` | DuckDB with numbered migrations; `filings`, `filing_entities`, `documents` |
| Source probe | `src/pipereport/sources/probe.py` → `docs/source_probe.md/json` | 34 sources; `make probe` |
| Phase 0 test | `src/pipereport/phase0.py` | `make phase0-test DATE=…` |
| Tests | `tests/` | 33 offline tests + 2 live tests, all passing (`make test`, `make test-network`) |

## Phase 0 acceptance

**1. Every source shows reachable / not reachable with its method:** done. See `docs/SOURCE_ACCESS.md`.
Of 34 sources probed: 21 reachable, 10 blocked on an input, 2 not reachable by automated client (both
have alternatives), 1 manual (PrivateRaise via Gmail). Blocked items:

- **www.sec.gov** (daily/full index, all filing documents, SEC rulemaking pages): needs `SEC_USER_AGENT`.
- **Anthropic API**: reachable, `ANTHROPIC_API_KEY` not set (needed from Phase 2).
- **DilutionTracker, ListingTrack, SPACInsider, SPAC Research, Boardroom Alpha**: no export, newsletter or connector found.
- **Market data**: no provider configured; the FactSet / LSEG / S&P / Morningstar connectors are installed but not authenticated.

**2. Test pull of yesterday's 8-Ks with Item 3.02** (filing date Mon 2026-11-30):

| Route | Status | 8-K/8-K/A filings | With Item 3.02 |
|---|---|---|---|
| A. Daily index + filing headers (www.sec.gov) | ⛔ blocked on User-Agent | — | — |
| B. EDGAR full-text search | ✅ | 211 | 16 |
| C. Submissions JSON for each of 204 filers | ✅ | 211 (all found) | 16 |

Routes B and C agree on all 211 filings, with **zero disagreements** on Item 3.02. Run time was 32 s
for 207 requests at ≤ 8 req/s. A second run made **0 network requests** (207 cache hits).
Route A runs automatically once the User-Agent is set, and the three routes are then reconciled.

The 16 filings (exchange and Nasdaq Financial Status from the Nasdaq Trader symbol directories as of 2026-12-01):

| Company | Ticker | Listing (status) | Form | Items | Filing |
|---|---|---|---|---|---|
| Andersen Group Inc. | ANDG | NYSE | 8-K/A | 3.02 | [0002065708-26-000016](https://www.sec.gov/Archives/edgar/data/2065708/000206570826000016/0002065708-26-000016-index.htm) |
| Antares Strategic Credit Fund | — | not listed | 8-K | 3.02, 7.01, 8.01 | [0001193125-26-482198](https://www.sec.gov/Archives/edgar/data/1993402/000119312526482198/0001193125-26-482198-index.htm) |
| Antares Strategic Credit Fund II LLC | — | not listed | 8-K | 3.02, 7.01, 8.01 | [0001193125-26-482192](https://www.sec.gov/Archives/edgar/data/2065397/000119312526482192/0001193125-26-482192-index.htm) |
| Apollo Debt Solutions BDC | — | not listed | 8-K | 3.02, 7.01, 8.01 | [0001193125-26-480945](https://www.sec.gov/Archives/edgar/data/1837532/000119312526480945/0001193125-26-480945-index.htm) |
| BlueOne Technologies, Inc. | BCRD | not in Nasdaq/NYSE directories | 8-K | 1.01, 3.02, 9.01 | [0001683168-26-009189](https://www.sec.gov/Archives/edgar/data/1496690/000168316826009189/0001683168-26-009189-index.htm) |
| Brookfield Private Equity Fund LP | — | not listed | 8-K | 3.02, 8.01 | [0001104659-26-132722](https://www.sec.gov/Archives/edgar/data/2074065/000110465926132722/0001104659-26-132722-index.htm) |
| Eureka Acquisition Corp | EURK | Nasdaq CM (D: deficient) | 8-K | 1.01, 2.03, 3.02, 9.01 | [0001213900-26-124977](https://www.sec.gov/Archives/edgar/data/2000410/000121390026124977/0001213900-26-124977-index.htm) |
| FibroBiologics, Inc. | FBLG | Nasdaq CM (N: normal) | 8-K | 1.01, 3.01, 3.02, 9.01 | [0001193125-26-482057](https://www.sec.gov/Archives/edgar/data/1958777/000119312526482057/0001193125-26-482057-index.htm) |
| G-INFRA LP | — | not listed | 8-K | 3.02, 7.01 | [0001193125-26-481812](https://www.sec.gov/Archives/edgar/data/2060192/000119312526481812/0001193125-26-481812-index.htm) |
| G-Private Equity LP | — | not listed | 8-K | 3.02, 7.01 | [0001193125-26-481810](https://www.sec.gov/Archives/edgar/data/2060316/000119312526481810/0001193125-26-481810-index.htm) |
| Netcapital Inc. | NCPL | Nasdaq CM (E: delinquent) | 8-K | 1.01, 3.02, 9.01 | [0001493152-26-054650](https://www.sec.gov/Archives/edgar/data/1414767/000149315226054650/0001493152-26-054650-index.htm) |
| PennantPark Private Income Fund | — | not listed | 8-K | 3.02, 8.01, 9.01 | [0001193125-26-482136](https://www.sec.gov/Archives/edgar/data/2089126/000119312526482136/0001193125-26-482136-index.htm) |
| Quantum Space, Inc. | QSPC | NYSE | 8-K | 1.01, 2.01, 2.02, 3.01, 3.02, 3.03, 4.01, 5.01, 5.02, 5.03, 5.05, 5.06, 9.01 | [0001213900-26-124660](https://www.sec.gov/Archives/edgar/data/2145371/000121390026124660/0001213900-26-124660-index.htm) |
| Stratum Holdings Corp. | SRTM | Nasdaq CM (D: deficient) | 8-K | 1.01, 3.02, 3.03, 5.02, 9.01 | [0001213900-26-125023](https://www.sec.gov/Archives/edgar/data/1879403/000121390026125023/0001213900-26-125023-index.htm) |
| Tempest Therapeutics, Inc. | TPST | Nasdaq CM (D: deficient) | 8-K | 1.01, 3.02, 9.01 | [0001213900-26-124969](https://www.sec.gov/Archives/edgar/data/1544227/000121390026124969/0001213900-26-124969-index.htm) |
| VistaOne, L.P. | — | not listed | 8-K | 1.01, 2.03, 3.02, 8.01, 9.01 | [0001193125-26-482182](https://www.sec.gov/Archives/edgar/data/2044820/000119312526482182/0001193125-26-482182-index.htm) |

These are filings that report Item 3.02. They are not yet deals: nothing has been extracted or verified
against the documents, which is Phase 1–2 work.

## Findings that shape Phase 1

1. **Item 3.02 is noisy.** 8 of the 16 are unlisted private funds and BDCs (e.g. Antares, Apollo Debt
   Solutions, Brookfield Private Equity Fund, PennantPark Private Income) that report ongoing private
   unit sales. Discovery has to filter against the listed universe (symbol directories + submissions
   `exchanges`), with OTC kept as a separate bucket per SPEC §3.1.
2. **Item 3.02 misses a lot.** Registered directs (424B5), FPIs (6-K, no items) and many ELOCs
   (Item 1.01 only) do not file Item 3.02. Phase 1 has to run the full SPEC §5.1 form list and phrase
   sweeps, not just 3.02.
3. **Free deficiency feed.** The Nasdaq symbol directory carries a daily Financial Status flag (357
   symbols deficient, 14 delinquent, 6 both on 2026-12-01). It is a cheap daily input for §11, to be
   reconciled against 8-K Item 3.01.
4. **EFTS quirk.** Combined form filters (`forms=8-K,8-K/A`) silently under-return. Query one root form
   at a time (documented in `edgar/efts.py` and `SOURCE_ACCESS.md`).

## Open questions for Brian (batched)

- **Q1. SEC User-Agent (blocking Route A and all document work).** What org name and contact email
  should we declare to SEC? The format is `"<Org name> <contact email>"`, e.g. "Clover Capital
  Advisors <a Clover address>". It is sent with every request to SEC, so use an address you are happy
  for SEC to see.
- **Q2. Anthropic API key.** Needed from Phase 2. Should it be a Clover key or a Helena key?
- **Q3. PrivateRaise.** The PIPE Daily emails reach the connected Gmail and appear to come from a
  Helena-held subscription. Can we use it for the Phase 1 recall test (internal QA only), and can you
  export October 2026 deals as CSV? SPEC §19 already flags Helena→Clover subscription use for counsel.
- **Q4. Other vendors.** Which of DilutionTracker, ListingTrack, SPACInsider, SPAC Research and
  Boardroom Alpha do we actually have, who holds each, and how will exports reach the pipeline (a Drive
  folder is easiest)?
- **Q5. Market data.** Which provider? Phase 4 needs daily OHLCV and closing bid, shares outstanding,
  Russell Microcap and OTC prices.
- **Q6. Durable storage.** This cloud container is ephemeral. The raw filing store (likely tens of GB
  by the end of backfill) and the DuckDB file need a durable home: a cloud bucket, a Drive folder, or a
  machine you run. Which one?
- **Q7. Report title.** Keep the working title "Clover Capital Structured Equity Quarterly"?

## Next step

After sign-off and Q1: rerun `make phase0-test` so Route A reconciles against B and C, then start
**Phase 1 (Discovery)** on October 2026: index sweep across the SPEC §5.1 forms, listed-universe filter,
local FTS5 full-text index, phrase and party sweeps, PrivateRaise PIPE Daily ingest into
`vendor_records`, and the `gap_queue`. Target: ≥ 95% recall against PrivateRaise for the month.
