# CLAUDE.md: working rules for this repo

This repo builds the Clover Capital quarterly PIPE & structured equity market report.
`docs/SPEC.md` is the source of truth. Any change to it is recorded in `docs/DECISIONS.md`.

## Working rules (from SPEC §17)

- Read `docs/SPEC.md` first every session. Log decisions in `docs/DECISIONS.md` and keep `docs/DATA_DICTIONARY.md` current.
- Do the work yourself end to end. Brian wants results, not instructions to run. Ask only when truly blocked (credentials, a judgment call on methodology), and batch the questions.
- Never invent a data point, party, date or rule. Cite the filing for every term. If a filing can't be found, say so.
- Respect SEC fair access (declared User-Agent, ≤ 8 req/s, caching). Respect vendor terms of service: no scraping a vendor whose terms forbid it; use the exports Brian provides.
- Use subagents to parallelize backfill extraction (for example, one per month). Use a separate fresh-eyes subagent for the final QA (SPEC §15).
- Write tests alongside the code. Commit in small, well-described steps.
- At the end of each phase, write `docs/STATUS.md`: what was built, metrics (recall, accuracy, coverage), open issues, next step.

## Guardrails that apply to every change (from SPEC §2, §19, §20)

- EDGAR is the system of record. Vendor data (PrivateRaise, DilutionTracker, ListingTrack, SPACInsider, …) is for discovery and cross-checks only, and never appears in a client deliverable without an EDGAR citation.
- Public information only. Never read or use Helena-internal files, emails, term sheets or MNPI. When using the Gmail connector, search only for vendor newsletters (e.g. `from:alert@privateraise.com`) and do not open other mail.
- Unknown values are null with a reason code; estimates carry `is_estimate = true`.
- Numbers in prose must come from the `metrics` table by key.
- Client builds must never contain internal-edition (§20) tables or fields.
- Publisher branding is Clover Capital Advisors; never use Helena branding.

## Repo layout

- `src/pipereport/`: Python package (`pipereport.config`, `.edgar.*`, `.storage.*`, `.ratelimit`, `.sources.*`, `.phase0`, `.cli`). Not named `pipes`: that clashes with a Python 3.12 stdlib module
- `tests/`: pytest suite, offline by default; network tests are marked `@pytest.mark.network`
- `config.yaml`: non-secret configuration; `.env` holds secrets (never committed; see `.env.example`)
- Data lives under `PIPES_DATA_DIR` (default `./data`, gitignored): `raw/` is the immutable filing store, `http_cache/` the TTL cache, `db/pipes.duckdb` the database
- `docs/`: SPEC, DECISIONS, DATA_DICTIONARY, SOURCE_ACCESS, STATUS, RUN_LOG

## Commands

- `make setup`: create the venv with uv and install dependencies
- `make test`: run offline tests
- `make probe`: check reachability of every source and write `docs/source_probe.json`
- `make phase0-test DATE=YYYY-MM-DD`: pull that day's 8-Ks and list those with Item 3.02
- Later phases add the SPEC §16 targets (`backfill`, `daily`, `qa`, `league`, `report`, `cut`, `freeze`); until they are built they exit with a message saying so.
