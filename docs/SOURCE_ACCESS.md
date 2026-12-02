# Source access (SPEC §4, Phase 0)

Last verified: **2026-12-01**, from the cloud build environment (network: unrestricted).
Machine-generated probe results are in `docs/source_probe.md` / `.json` (`make probe` regenerates them).
This file explains what those results mean, how each source will be accessed, and what is still
needed. Status key: ✅ reachable and working · ⛔ blocked on an input from Brian · ❌ not reachable
by automated client (alternative noted) · ✋ manual / connector, not probeable from Python.

## 1. SEC EDGAR (system of record)

| Source | Method | Status | Notes |
|---|---|---|---|
| Daily index `/Archives/edgar/daily-index` | HTTPS GET of `master.YYYYMMDD.idx` | ⛔ | `www.sec.gov` answers **403 "Your Request Originates from an Undeclared Automated Tool"** to every User-Agent without a contact email (tested 4 variants on 2026-12-01). Needs `SEC_USER_AGENT="<Org name> <contact email>"` (SPEC §0). The client refuses to call `www.sec.gov` until it is set, so we never hammer SEC with undeclared requests. |
| Full index `/Archives/edgar/full-index` | HTTPS GET of `master.idx` per quarter | ⛔ | Same host and same block. Needed for the 2023→ backfill. |
| Filing archives (8-K/6-K and exhibits, 424B, S-1/F-1/S-3/F-3, Form D XML, 13D/G, Forms 3/4, Form 25, EFFECT, proxies) | HTTPS GET into the immutable raw store, keyed by CIK/accession/filename | ⛔ | Same host and same block. Every document-level step (extraction, Form D agents, Exhibit 5.1 counsel, SPA investors) depends on this. |
| Submissions API `data.sec.gov/submissions/CIK##########.json` | JSON, cached 24h | ✅ | Gives form, filing date, acceptance time, **8-K item numbers**, primary document, tickers, exchanges, SIC, state of incorporation. Accepted our generic User-Agent; we will still send the declared one once it exists. |
| XBRL API `data.sec.gov/api/xbrl/companyfacts/…` | JSON, cached 24h | ✅ | Shares outstanding, equity, cash for §11 and dilution. |
| Full-text search `efts.sec.gov/LATEST/search-index` | JSON GET, cached 1h | ✅ | Returns item numbers per 8-K. Behaviour verified: `forms=8-K` returns 8-K **and** 8-K/A main documents; `forms=8-K,8-K/A` misbehaves (returned only 5 of 211), so query one root form at a time; 100 hits per page, paged with `from`, 10,000-hit window. Undocumented, so it is a second route, never the only one (SPEC §4). |
| Rate limiting | Shared token bucket, **8 req/s, burst 1**, state file `data/state/sec_ratelimit.json` locked with `flock` | ✅ | One budget across all SEC hosts **and all processes**, so parallel backfill subagents cannot add up past the limit. Backoff: exponential with jitter, honours `Retry-After`, retries 429/5xx and throttling 403s, never retries the "Undeclared Automated Tool" 403. Every request is logged to `data/logs/fetch_YYYYMMDD.jsonl`. |
| `edgartools` library | — | not used yet | Our own client is ~300 lines and gives us the immutable raw store and shared limiter the spec needs. Revisit in Phase 2 for XBRL helpers. |

## 2. Exchanges and listing data (§11)

| Source | Method | Status | Notes |
|---|---|---|---|
| Nasdaq Trader symbol directory `nasdaqlisted.txt` | Pipe-delimited file, daily | ✅ | Includes **Market Category** (Q/G/S = Global Select/Global/Capital) and **Financial Status** (D deficient, E delinquent, Q bankrupt, H/J/K combinations). On 2026-12-01: 357 symbols D, 14 E, 6 H, 5,228 N. Counts are per symbol (units/warrants included), not per issuer. A direct daily feed for the §11 universe and cusp list. |
| Nasdaq Trader `otherlisted.txt` | Pipe-delimited file, daily | ✅ | NYSE (N), NYSE American (A), NYSE Arca (P), Cboe (Z), IEX (V) listings. No deficiency flag; NYSE/NYSE American deficiency data must come from 8-K 3.01 and NYSE notices. |
| Nasdaq trading halts | RSS | ✅ | |
| Nasdaq non-compliant company list | Moved from listingcenter.nasdaq.com to `nasdaq.com/market-activity/stocks/non-compliant-company-list` | ✅ page / data endpoint TBD | Page is JavaScript-rendered. Its backing JSON endpoint (`api.nasdaq.com/api/quote/list-type-extended/…`) answers but needs parameters; to be pinned down in Phase 4b. Check nasdaq.com terms before automating; fall back to the symbol-directory Financial Status flag plus 8-K Item 3.01. |
| Nasdaq Listing Center | Web | ✅ | |
| Nasdaq rulebook (5000 series) | Web | ❌ 403 to automated clients | Rule text will be cited from the rulebook pages captured manually or via the SEC-filed rule text (SR-NASDAQ filings on sec.gov, which need the User-Agent). |
| NYSE delistings, NYSE rule filings | Web | ✅ | No machine-readable "below continued listing criteria" list found at the URLs tried; to be located in Phase 4b. |
| NYSE Listed Company Manual, NYSE American Company Guide (srorules.com) | Web | ✅ | Source for §802.01 / Part 10 rule citations. |

## 3. Regulatory watch (§12)

| Source | Method | Status | Notes |
|---|---|---|---|
| SEC SRO rule filings, proposed/final rules, releases, trading suspensions | Web on www.sec.gov | ⛔ | Same User-Agent block as §1. |
| Federal Register API | JSON API | ✅ | Search and document metadata work (`/api/v1/documents...`). One filtered query returned 403 once; the client throttles to 1 req/s and retries. |
| Federal Register full-text pages | `federalregister.gov/documents/full_text/...` | ❌ "Request Access" page for automated clients (2026-12-02) | Use **GovInfo** for document text: `govinfo.gov/content/pkg/FR-<date>/html/<doc number>.htm` (✅, verified 2026-12-02). |
| FINRA regulatory notices | Web | ✅ | |
| DTCC important notices | Web | ✅ | |

## 4. Other public sources

| Source | Method | Status | Notes |
|---|---|---|---|
| OTC Markets | Web | ✅ site | Post-delisting tier is visible on the site; **prices need a licensed feed** (see market data). |
| Press releases: PR Newswire, GlobeNewswire, Business Wire | Web | ✅ | Secondary only; we prefer the EDGAR EX-99.1 copy (SPEC §4). |
| ACCESS Newswire (formerly ACCESSWIRE) | Web | ❌ 403 | Use the EDGAR EX-99.1 copy. |
| U.S. Treasury daily par yield curve | Web table | ✅ | Black-Scholes risk-free input. |
| FRED (DGS1MO…DGS30) | CSV | ✅ | Backup for the Treasury curve; occasionally timed out during testing. |

## 5. Vendors (discovery and cross-check only; SPEC §2.4)

Rule for all vendors: **no scraping**; we use exports or newsletters Brian provides (CLAUDE.md).
Nothing from a vendor is published without an EDGAR citation.

| Vendor | Access found | Status | Subscription holder | Notes |
|---|---|---|---|---|
| PrivateRaise (The Deal) | **PIPE Daily email** from `alert@privateraise.com`, received daily (latest: Tue 2026-12-01) in the connected Gmail; the newsletter is addressed to a Helena Partners mailbox | ✋ Gmail feed confirmed; CSV export not provided | **Appears to be Helena** (delivered to a Helena mailbox). Confirm. | Website blocks automated clients (403), which is fine: we will not log in programmatically. Phase 1 recall test needs PrivateRaise's **October 2026 deal list**: the PIPE Daily emails for October are enough if they are all in Gmail, but a CSV export is cleaner. |
| DilutionTracker | none found (no emails in last 60 days) | ⛔ | unknown | No public API; needs exports from Brian. |
| ListingTrack (formerly SPAC Track) | none found (no emails in last 60 days); website 403 to automated clients | ⛔ | unknown | Needs Excel export or newsletter subscription. |
| SPACInsider | none found; **no SPACInsider MCP connector in this session** | ⛔ | unknown | |
| SPAC Research / Boardroom Alpha | none found | ⛔ | unknown | Website reachable. |

## 6. Market data (prices, volume, shares, market cap, Russell Microcap)

Not configured (SPEC §0 still open). In this session the FactSet, LSEG, S&P Global, Morningstar,
Moody's, PitchBook, Daloopa and Aiera connectors are installed but **not authenticated**, and MT
Newswires failed to connect. Phase 4 needs one licensed source for: daily OHLCV and closing bid
(Nasdaq bid-price test), shares outstanding history, Russell Microcap total return, and OTC prices
after delisting. It will sit behind the `prices` interface so it can be swapped.

## 7. Extraction (Claude API)

`api.anthropic.com` is reachable; `ANTHROPIC_API_KEY` is **not set** in this environment. Needed from
Phase 2. Models per SPEC §7: `claude-sonnet-5-5` bulk, `claude-opus-5-5` adjudication/narrative.

## 8. Gmail connector scope

The Gmail connector reads the mailbox it is connected to, which is a Helena mailbox. Per SPEC §2.3 the
pipeline will query it **only** with sender-scoped vendor queries (e.g. `from:alert@privateraise.com
subject:"PIPE Daily"`) and will not open or use any other mail. A Phase 0 keyword search surfaced
unrelated internal threads in the result list; none were opened or used, and the Phase 1 ingester
uses the sender-scoped query only.
