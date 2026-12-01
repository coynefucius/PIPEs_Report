# Decisions log

Every change to `docs/SPEC.md`, and every methodology or engineering decision the spec leaves open, is
recorded here with its date and reason. Newest first.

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
