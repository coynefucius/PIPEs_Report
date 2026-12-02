# Decisions log

Every change to `docs/SPEC.md`, and every methodology or engineering decision the spec leaves open, is
recorded here with its date and reason. Newest first.

## 2026-12-02: continued-listing rule table (`reference/listing_rules.json`)

- **D-021 Sources for Nasdaq thresholds.** The Nasdaq rulebook (`listingcenter.nasdaq.com/rulebook/...`,
  its `/assets/rulebook/` filings and `RulebookSearch.aspx`) returns 403 to our declared client, and
  sec.gov is off limits until the SEC User-Agent is supplied. Nasdaq rows therefore cite, in order of
  preference: SEC orders and Nasdaq notices in the Federal Register (full text from govinfo.gov, since
  federalregister.gov blocks automated full-text requests outside its API), Nasdaq Listing Center FAQs, and the Nasdaq
  Continued Listing Guide (Aug. 2026). Every such row says in `notes` that it is not verbatim current
  rulebook text. NYSE and NYSE American rows quote the srorules.com rulebooks verbatim. Replace the
  Nasdaq quotes with rulebook text once a manual capture or an SEC Exhibit 5 can be used.
- **D-022 Operator convention.** In `listing_rules.json`, `metric operator threshold` describes the
  deficiency condition (e.g. closing bid `<` 1.00), not the requirement. A rule whose test is a lookback
  window, a binary event or Exchange judgment has `threshold: null` and says why in `notes`.

## 2026-12-02: build decisions while Phase 1 waits on the SEC User-Agent

- **D-023 SPEC §12.3 baseline vs verified status.** The baseline stays in SPEC.md as written; the
  verified status of each item lives in `reference/reg_items_*.json` (primary-source quotes, a verdict
  on each baseline claim, `last_verified_at`). Where they differ, the reference file wins. Corrections
  found on 2026-12-02: the 250:1 reverse-split limit and the ≤ $0.10 trigger date from
  SR-NASDAQ-2020-001 (not 2025); the $0.10 trigger was then amended by SR-NASDAQ-2025-065 (approved Dec 5, 2025) to count ten consecutive business days whether or not a compliance period is running, with immediate suspension; MEMX's overnight session was an
  immediately effective filing; the EGC/filer-status proposal is dated May 19, 2026 (not May 5); TXSE
  primary listings are already live (first transfer Oct 8, 2026); DTC's tokenization service has been
  live since Oct 28, 2026. New item not in the baseline: the SEC's Sept 17, 2026 exemptive order on
  trading tokenized NMS stocks. Dates a source does not state are left null, never computed.

- **D-016 ELOCs in overall league tables.** SPEC §3.4 says ELOC commitments are never added to PIPE
  gross proceeds. Overall investor and agent tables therefore count an ELOC as a deal with $0, and ELOC
  providers are ranked by committed $ in their own table (SPEC §13); drawn $ is a separate lagged
  column. Converts are sized by cash funded, everything else by gross proceeds.
- **D-017 Base-price session rule.** "Before announcement" (SPEC §2.6) is applied by session: the
  announcement day's close counts only if the news came after 4:00 pm ET. If the time is unknown, the
  day is excluded and the deal is flagged for review.
- **D-018 Post-deal horizons.** T+k is the close of the k-th session that closes after the
  announcement; the index return runs from the last base-price close to T+k; excess return = stock
  return − index return.
- **D-019 Effective discount.** Value given up ÷ market value at base of the shares sold (common +
  pre-funded). Value given up = price discount + cash fees and reimbursed expenses + Black-Scholes value
  of investor and agent warrants (vol: 90 trading days realized, capped at 150%; rate: Treasury CMT for
  the warrant's term, converted to continuous). Flagged as understated when warrants carry resets or
  alternate cashless exercise.
- **D-020 Entity matching thresholds.** Fuzzy auto-match at ≥ 0.97 similarity and only against a
  verified alias; 0.80–0.97 goes to a human; seed search terms never count as verified.

## 2026-12-02: Phase 0 sign-off answers (SPEC §0 filled in)

- **D-010 Report title:** "Clover Capital Quarterly Micro and Small Cap PIPEs Report" (Brian, 2026-12-02;
  supersedes the working title). Set in `config.yaml` `publisher.report_title`.
- **D-011 SEC User-Agent:** "Helena Partners" plus Brian's Helena email (Brian, 2026-12-02). It lives
  only in the environment (`SEC_USER_AGENT`), never in git. Brian's rule: if we ever push up against
  throttle limits, pause and wait for a cooldown. Implemented as a shared cooldown: any 429 or throttling
  403 pauses **every** worker on the shared limiter for 600 s (SEC's documented block length; configurable
  `sec.throttle_cooldown_seconds`), then resumes. A 4th throttle in one run stops the run
  (`sec.max_cooldowns_per_run`). Ordinary 5xx errors keep the short exponential backoff.
- **D-012 LLM budget:** extraction runs on the existing $340/month Anthropic credit. Phase 2 will add a
  hard spend cap per run and log token spend in `RUN_LOG.md`.
- **D-013 Vendor access through Brian's logged-in Chrome.** Brian is logged in to PrivateRaise,
  DilutionTracker, ListingTrack and the SPAC services. Claude in Chrome is **not reachable from the cloud
  session** (no browser tools, no connected computer, checked 2026-12-02), so vendor pulls run from a
  Claude session on Brian's computer and drop exports into a shared folder the pipeline ingests. Only
  the vendors' own export/download features are used; no page scraping (CLAUDE.md). PrivateRaise use for
  the Phase 1 recall test is approved (Brian, 2026-12-02); PIPE Daily emails are the interim feed.
- **D-014 Market data from Bloomberg.** Brian can pull any Bloomberg data needed, and a Bloomberg pull
  already exists in the shadow fund admin. **Flag for counsel (adds to SPEC §19):** Bloomberg Terminal
  data is licensed to the subscriber, and its terms generally restrict redistribution. Prices, returns
  and market caps published in a paid report sold by a different entity (Clover, on a Helena
  subscription) may need Bloomberg's consent or a data license. Only the price-pull mechanism and price
  files will be read from the shadow fund admin, never positions, trades or other fund data.
- **D-015 Storage (delegated to Claude).** Raw EDGAR files are a rebuildable cache: every file's sha256
  is recorded in the database, so a re-download is verified byte-for-byte against the original, and SEC
  never changes a filed accession. What cannot be rebuilt is our own work (reviewed terms, reviewer
  decisions, entity merges, vendor records, edition freezes). That goes to a **private GitHub data
  repository** as Parquet snapshots (`EXPORT DATABASE`) after each run, plus one GitHub Release per edition
  holding the DuckDB file and an archive of every filing document the edition cites. Reasons: no new
  credentials (GitHub already works from cloud sessions and scheduled runs), full version history as an
  audit trail, private, free at this size. Move to a cloud bucket if snapshots outgrow ~2 GB.
  Approved by Brian 2026-12-02. Repository: `coynefucius/pipes_report_data` (private), created by Brian
  because the session's GitHub connection cannot create repositories. `make snapshot` publishes `db/`
  plus parsed vendor records under `vendor/`.
- **D-015a Vendor content stays out of this repository.** This code repository is public on GitHub
  (checked 2026-12-02), so vendor-derived counts and listings live only in the private data repository
  and `data/` (gitignored).

## 2026-12-01: Phase 0

- **D-001 Package name `pipereport`, not `pipes`.** Python 3.12's standard library still ships a
  module named `pipes`, which would shadow ours. Import path is `pipereport.*`.
- **D-002 Own EDGAR client instead of `edgartools`.** SPEC §4 allows `edgartools` "if convenient". We
  need two things it does not give us: an immutable, write-once raw store keyed by accession (SPEC
  §2.7) and a rate limiter shared across processes (parallel backfill subagents, SPEC §17). The client
  is small and fully tested. Revisit for XBRL helpers in Phase 2.
- **D-003 SEC rate limit: 8 req/s, burst 1, shared across hosts and processes.** A burst above 1 lets
  the first second carry more than 10 requests, which breaks SEC's limit. One `flock`-guarded state file
  makes all workers share one budget.
- **D-004 Never send undeclared requests to www.sec.gov.** The client raises before sending if
  `SEC_USER_AGENT` lacks a contact email, and the "Undeclared Automated Tool" 403 is never retried.
- **D-005 No placeholder contact in the User-Agent.** The SEC User-Agent must name a real contact
  (SPEC §0). We did not invent one or use a personal address without Brian's approval, so Route A of the
  Phase 0 test is blocked until it is supplied.
- **D-006 Phase 0 test uses three routes.** Daily index + `.hdr.sgml` headers (SPEC §5.1 route), EDGAR
  full-text search, and the submissions JSON. Phase 1 discovery keeps at least two independent routes
  so each run measures its own recall.
- **D-007 Raw store and caches live under `data/` (gitignored).** It is outside git as SPEC §16
  requires, but inside this container, which is ephemeral. **Open:** a durable home for the raw store
  and DuckDB file before the Phase 5 backfill (see STATUS open questions).
- **D-008 Synthetic test fixtures.** Header and index fixtures use fictitious "TEST ISSUER" names and
  CIKs 1–5 so no test can be mistaken for report data. The EFTS fixture is a trimmed real response
  (public SEC data, 2026-11-30).
- **D-009 Tables are created by the phase that first writes to them.** Phase 0 creates `filings`,
  `filing_entities`, `documents`; the rest of SPEC §9 follows via numbered migrations.
