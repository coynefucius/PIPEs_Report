# Build Spec: Quarterly PIPE & Structured Equity Market Report

> **How to use this prompt.** Fill in the `[FILL IN]` items in §0, open Claude Code in an empty folder, and paste this whole file as your first message.
>
> **Claude Code — your first actions:** (1) save this file word for word to `docs/SPEC.md`; (2) create `CLAUDE.md` from §17; (3) run **Phase 0** (§18) and stop for sign-off when it is done. Re-read `docs/SPEC.md` at the start of every session. It is the source of truth; record any change to it in `docs/DECISIONS.md`.

---

## 0. Inputs (fill in before running)

| Item | Value |
|---|---|
| Publisher / brand on the report | **Clover Capital Advisors LLC** ("Clover Capital") |
| Report title | **Clover Capital Quarterly Micro and Small Cap PIPEs Report** (set 2026-12-02, D-010) |
| SEC User-Agent (required by EDGAR) | "Helena Partners" + Brian's Helena email, read from env `SEC_USER_AGENT` (never committed). On any SEC throttling, pause all workers for a cooldown (D-011) |
| Anthropic API key (extraction) | env `ANTHROPIC_API_KEY`; budget: the existing $340/month credit (D-012) |
| PrivateRaise (The Deal) access | PIPE Daily emails in Gmail (Helena-held subscription; approved for internal recall measurement) + web login in Brian's Chrome (D-013) |
| DilutionTracker access | Web login in Brian's Chrome (D-013) |
| ListingTrack (formerly SPAC Track) access | Web login in Brian's Chrome (D-013) |
| SPAC data: SPACInsider / SPAC Research / Boardroom Alpha | Web logins in Brian's Chrome (D-013); no SPACInsider MCP in the cloud session |
| Market data (prices, volume, shares, market cap) | Bloomberg (Brian pulls on request; existing Bloomberg pull in the shadow fund admin). License question flagged for counsel (D-014) |
| Clover Capital brand assets (logo, colors, fonts) | `[FILL IN path]` (if none exist, propose a simple Clover Capital identity in Phase 6 for Brian to approve; do not use Helena branding) |
| Pilot quarter | Q3 2026 (Jul 1 – Sep 30, 2026) |
| First paid edition | Q4 2026 + FY2026 annual review |
| Historical backfill start | 2023-01-01 (≥ 12 quarters for trend charts) |
| Minimum deal size for league tables | $1.0mm gross (configurable) |

---

## 1. Mission

Build a reproducible system that produces the most complete quarterly report on the U.S. small- and micro-cap structured equity market. It covers PIPEs, registered directs, ELOCs/SEPAs and pre-paid advances, convertible notes, convertible preferreds, common-and-warrant deals, SPAC IPOs and de-SPACs. The report includes deal-level data, market-terms benchmarks, post-deal performance, and league tables for investors (funds), placement agents/underwriters, law firms and other service providers. It also tracks exchange listing compliance: deficiencies, delistings with reasons, and an "on the cusp" watchlist of companies near deficiency. And it tracks the regulatory and market-structure changes that move the PIPE market (exchange rules, SEC rulemaking, 23/5 trading).

This is a **paid, recurring product**. Subscribers are investment banks, law firms, PIPE/ELOC funds, issuer CFOs, LPs and SPAC sponsors. They pay for (a) the quarterly report, (b) the deal-level data appendix, and (c) custom cuts, such as a law firm's own league-table position or a placement agent's fee comps. **Accuracy and provenance are the product.** One wrong league-table rank can cost a subscriber relationship.

---

## 2. Non-negotiables

1. **EDGAR is the system of record.** Every deal and every term traces to an accession number, document, location and a verbatim supporting quote. Vendor data is used for discovery, reconciliation and gap-flagging. A published fact always cites the filing it came from, not the vendor that surfaced it.
2. **Dates on everything.** Each deal carries every date that applies: announcement, signing, pricing, closing (per tranche), filing, registration effectiveness, shareholder approval, amendment, termination. Narrative text never mentions a financing without its date.
3. **Public information only.** Never use Helena's internal files, deal emails, term sheets or any non-public information. Helena's own deals appear only as publicly disclosed, under the same rules as every other party.
4. **Vendor data rule.** The underlying deal facts are public and come from EDGAR. Vendors surface them; they are not the source we publish. Every field carries a `source_type`. Any fact a vendor surfaces is publishable once it is verified against the filing and the filing is cited. Client deliverables do not copy vendor exports, tables, league tables, narrative text, proprietary scores or derived fields wholesale. Our numbers are computed from our own EDGAR-built dataset. The export layer blocks any published field without a primary-source citation, which §2.1 requires anyway.
5. **No fabrication.** An unknown value is null with a reason code (`not_disclosed`, `redacted`, `not_found`, `ambiguous`, `pending_filing`). Estimated values, such as equal-split investor allocations, carry `is_estimate = true` and are labeled as estimates in every output.
6. **Prices are never single prints.** The pre-deal base price is the median of the last 3 traded closes before announcement (prior day if the announcement is pre-market). Check volume on extreme moves and route outliers to review before reporting.
7. **Reproducible editions.** Raw filings are cached immutably by accession. Each quarterly edition freezes a snapshot (DB file plus code commit hash). Later corrections go into `restatements` and show as "revised" in the next edition.
8. **Numbers in prose come from the metrics table by key.** Narrative drafting may only use figures pulled from computed metrics. A checker scans every number in the prose and fails the build if any number has no matching metric key.

---

## 3. Scope and definitions

### 3.1 Issuer universe
- **U.S.-listed:** Nasdaq (CM/GM/GS), NYSE, NYSE American. Report OTC (OTCQX/OTCQB/Pink) as a separate bucket.
- **Include foreign private issuers.** They file 6-K, F-1, F-3 and 424B, not 8-K, and are a large share of micro-cap deal flow. Tag HQ country and domicile, and flag China/HK-based, Israel, Europe and others.
- **Market-cap buckets** at announcement (configurable): nano < $50mm; micro $50–300mm; small $300mm–$2bn; > $2bn. The report focuses on < $2bn. Larger deals are included in totals but can be filtered out.
- **Phase 2 international module:** European-listed converts and equity lines (Euronext, Nasdaq Nordic/First North, BME Growth, AIM). Make the schema market-agnostic from day one (currency, exchange, regulator ID, filing-system ID).

### 3.2 Deal model
One **deal** is one financing transaction. It has one **primary type** and one or more **legs** (securities). Example: a registered direct of common plus pre-funded warrants plus Series A and Series B warrants is 1 deal with 4 legs. Deals have **events**: announced, priced, closed, tranche funded, upsized, amended, reset triggered, draw, conversion, default, terminated.

### 3.3 Primary types and the fields each must capture

**A. Equity lines (ELOC / SEPA / committed equity facility / ChEF), including pre-paid advances (PPA)**
- Commitment size; term; investor; purchase-price formula (discount, VWAP reference such as lowest daily VWAP over N days, pricing period); max purchase per notice (% of ADV, $ cap); commitment fee (cash and/or shares, % of commitment); structuring/legal fees; floor price; beneficial-ownership cap; exchange cap (19.99%) and whether shareholder approval was sought.
- Resale registration: S-1/F-1 filed date, shares registered, effectiveness date.
- PPA leg: advance amount, OID, interest, maturity, conversion price formula, floor, monthly payment triggers, security.
- **Utilization:** $ drawn and shares sold per quarter, from 10-Q/10-K liquidity notes and subsequent events, 424B3 supplements, and 8-Ks. Data lags by one quarter; label it as such. Drawn vs committed is a headline statistic.

**B. Common equity and warrant deals**
- B1 PIPE (private placement of common / pre-funded / warrants; 8-K Item 3.02)
- B2 Registered direct (424B5 off S-3/F-3)
- B3 Best-efforts public offering (S-1/F-1 + 424B4), including units
- B4 Firm-commitment underwritten follow-on (small caps)
- B5 CMPO / overnight / wall-crossed
- B6 Warrant inducement (exercise of existing warrants for new warrants)
- B7 ATM program: establishment, upsizes and disclosed utilization. Report ATMs separately; they are **not** in PIPE totals.
- Fields: price per share/unit; discount or premium to the base price and to the last close; shares, pre-funded warrants, gross and net proceeds; warrant coverage per series (A/B/C…) and in total; exercise price; term; exercisability date; reset features (see flags); alternate cashless or zero-price exercise; placement agent / underwriter; cash fee %; agent warrants (% and strike); expense reimbursement; lock-ups; insider participation; use of proceeds.

**C. Convertible notes / debentures**
- Principal (face) and cash funded (purchase price); OID; coupon (cash/PIK); maturity; conversion price (fixed / variable / alternate, such as 90% of the lowest VWAP over N days); floor; amortization schedule and pay-in-shares mechanics; redemption premium; security (senior secured, UCC, guarantees); events of default; default interest; mandatory default amount; ratchets/MFN; warrants; commitment shares; tranching and closing conditions (registration effectiveness, shareholder approval); investor.

**D. Convertible preferred**
- Series; stated value; purchase price/OID; dividend (cash/PIK/accreting); conversion price and adjustments; variable conversion; redemption rights and premium; liquidation preference; voting; warrants; triggers; Certificate of Designations exhibit.

**E. SPAC IPO**
- Units, base and over-allotment exercised; trust per unit; warrant/right coverage; sponsor; bookrunners and co-managers; deferred underwriting fee; issuer and underwriter counsel; auditor; exchange; target focus (sector/geography); months to deadline; extension mechanics.

**F. De-SPAC (business combination) and attached financing**
- BCA announced/closed/terminated dates; pre-money EV; minimum cash condition; vote date; redemption % (shares redeemed ÷ public shares); cash from trust at close.
- Attached financing legs: PIPE (common/convert/pref), FPA/prepaid forward (counterparty, size, reset price, prepayment amount, shortfall, settlement adjustment $/sh, maturity, VWAP triggers), non-redemption agreements (shares, sponsor shares transferred), backstops, ELOC signed at close.
- Advisors: financial, capital markets, counsel for SPAC/target/placement agent.
- Also track extensions (with contributions to trust), liquidations, terminations.

**G. Other structured**
- Secured/term loans from PIPE funds with equity kickers; disclosed MCAs; 3(a)(9) exchanges; 3(a)(10) court-approved settlements; debt-for-equity swaps; Reg S; Reg A+; **digital-asset-treasury (DAT) PIPEs** (crypto in-kind contributions, convert-funded token buys).

**Flags (all types):** variable-price; reset type (subsequent-financing full ratchet / weighted average / MFN, scheduled reset, reverse-split reset, purchase-price reset); zero-price / alternate cashless warrant; shareholder approval required (Nasdaq 5635(d) / NYSE American 713); baby-shelf constrained (S-3 General Instruction I.B.6); going concern at time of deal; listing deficiency within the prior 12 months (8-K Item 3.01); reverse split within ±12 months; FPI; China/HK-based; serial issuer (≥ 3 deals over the last twelve months); insider participation; upsized; priced at the Nasdaq "Minimum Price".

### 3.4 Counting conventions (publish these in the Methodology section)
- **Quarter attribution:** closing date (pricing date only if the closing date is missing). Deals announced but not closed by quarter end go in a "Pending" table.
- **Size:** gross proceeds at closing, including the price paid for pre-funded warrants. Warrant exercise proceeds are excluded and shown separately as "potential warrant proceeds".
- **Converts:** report both face and cash funded. League tables use cash funded.
- **ELOCs:** committed $ (headline) and drawn $ (lagged) are separate figures. They are never added together and never added into PIPE gross proceeds.
- **Multi-tranche deals:** each tranche counts in the quarter it funds; the total commitment is also shown.
- **SPAC IPO:** base plus over-allotment exercised. **De-SPAC:** counted at closing, with cash at close shown by component (trust after redemptions, PIPE, FPA, other).
- **Currency:** USD at the closing-date FX rate.
- **Amendments:** effective-dated versions supersede earlier terms. **Terminated deals** stay in the DB with their status and are excluded from league tables.

---

## 4. Sources

| Source | Use | Access | Notes |
|---|---|---|---|
| **SEC EDGAR, daily and full indexes** (`/Archives/edgar/daily-index`, `/full-index`) | Primary discovery: every filing by form type | HTTPS | Declared User-Agent required; stay ≤ 8 req/s (the limit is 10); gzip; back off exponentially on 403/429; cache everything |
| **EDGAR submissions and XBRL APIs** (`data.sec.gov/submissions/CIK##########.json`, `/api/xbrl/companyfacts/…`) | Issuer metadata, SIC, shares outstanding, cash, going-concern context | JSON | Use the `edgartools` library if convenient; set the identity env vars |
| **EDGAR full-text search** (`efts.sec.gov/LATEST/search-index`) | Phrase and party sweeps, back to 2001 | JSON GET | Undocumented, so don't depend on it alone. Build a **local full-text index** (SQLite FTS5 or similar) over cached filings so new phrases can be run retroactively |
| **Form D** (XML) | Reg D PIPEs; offering amount; **sales compensation recipients** (placement agents, with CRD numbers) | EDGAR | Strong agent-credit source for private placements |
| **Schedules 13D/13G; Forms 3/4** | Investor identification and post-deal holdings | EDGAR | 13G filings shortly after closing can reveal registered-direct investors. Many investors use 4.99%/9.99% blockers, so a missing 13G does not mean the investor wasn't in the deal |
| **Form 25, EFFECT notices, 8-K Item 3.01** | Delistings, registration effectiveness, deficiencies | EDGAR | |
| **PrivateRaise (The Deal)** | Discovery cross-check; recall measurement; reconciling league tables against theirs | Export / PIPE Daily email | Discovery and cross-check; publish facts only after EDGAR verification |
| **DilutionTracker** | Cross-check of warrants outstanding, ATM/ELOC status, cash runway | Logged-in session / export | No documented public API. Discovery and cross-check |
| **ListingTrack** (formerly SPAC Track) | SPAC, IPO, M&A and spin-off event universe; calendars | Excel export / newsletter | Discovery and cross-check |
| **SPACInsider / SPAC Research / Boardroom Alpha** | SPAC universe, de-SPAC financing detail, their league tables (underwriters, counsel, auditors) | Export / API / MCP | Discovery and cross-check |
| **Nasdaq / NYSE / NYSE American** listing centers: non-compliant / below-criteria company lists, symbol directories, trader halts, rulebooks | Listing universe, deficiencies, delistings, halts (§11) | Web / files | Reconcile against 8-K Item 3.01 and Form 25 |
| **SEC SRO rule filings, Federal Register API, SEC rulemaking pages, FINRA notices, DTCC notices** | Regulatory watch (§12) | Web / API | Cite the primary filing for every item |
| **OTC Markets** | Post-delisting venue and tier, prices | Web / data | For post-delisting returns |
| **Press releases** (usually EX-99.1; otherwise GlobeNewswire / PR Newswire / Business Wire / ACCESSWIRE) | Agent and counsel naming; investor naming | Web | Prefer the EDGAR exhibit copy |
| **Market data vendor** | Prices, volume, shares, market cap, index returns (Russell Microcap) | §0 | Abstract behind a `prices` interface |
| **Gmail** (if connected) | PrivateRaise PIPE Daily, ListingTrack daily: discovery feed only | MCP | Parse into `vendor_records`; never quote verbatim in deliverables |

Phase 0 must verify each source's access method and document it in `docs/SOURCE_ACCESS.md`, and record in `docs/SOURCE_ACCESS.md`, per vendor, which entity holds the subscription (Helena or Clover).

---

## 5. Discovery (finding every deal)

1. **Daily index sweep.** Pull every filing of these forms: 8-K and 8-K/A (parse item numbers 1.01, 1.02, 2.03, 2.04, 3.01, 3.02, 3.03, 4.01, 4.02, 5.03, 5.07, 7.01, 8.01, 9.01); NT 10-K, NT 10-Q, NT 20-F; 15-12B/15-12G; 6-K; S-1, F-1, S-3, F-3 and amendments; 424B1/B2/B3/B4/B5/B7; S-4, F-4; PREM14A/DEFM14A; DEF 14A (approval proposals for > 20% issuances); 425; D and D/A; SC 13D/G; EFFECT; 25-NSE; 10-Q/10-K (ELOC utilization, subsequent events). Blank-check issuers: SIC 6770.
2. **Phrase sweeps** (EFTS daily plus the local index). Seed lexicon, to be expanded from data:
   - ELOC/PPA: "standby equity purchase agreement", "equity purchase agreement", "common stock purchase agreement", "committed equity facility", "ChEF", "equity line", "pre-paid advance", "purchase notice", "VWAP purchase", "commitment shares".
   - Converts/prefs: "senior secured convertible note", "convertible promissory note", "original issue discount", "alternate conversion price", "certificate of designations", "convertible preferred stock", "stated value".
   - Common/warrants: "registered direct offering", "private placement", "pre-funded warrants", "Series A warrants", "Series B warrants", "warrant inducement", "inducement letter", "placement agency agreement", "best efforts".
   - SPAC: "business combination agreement", "forward purchase agreement", "prepaid forward", "non-redemption agreement", "backstop", "trust account", "extension".
   - Other: "3(a)(10)", "exchange agreement", "forbearance", "event of default", "digital asset treasury".
3. **Party sweeps.** Query every alias of every known investor and placement agent (§8 seed lists). This catches FPIs and unusual wording.
4. **Vendor reconciliation.** Any vendor-listed deal not matched to an EDGAR deal within 10 business days goes to `gap_queue` with a reason. Also log deals we found that the vendors missed; that is a selling point.
5. **Recall target:** ≥ 95% of PrivateRaise-listed deals for the pilot month found by EDGAR discovery alone before moving past Phase 1.

---

## 6. Assembling filings into deals

A deal links its announcement 8-K/6-K, SPA/PA/agency agreement exhibits, press release, 424B, closing 8-K, Certificate of Designations (Item 5.03), resale S-1 and EFFECT, approval proxy, amendments, and later 10-Q mentions. Link by CIK plus date window plus matching on security, price and parties. An LLM adjudicates ambiguous links; anything below the confidence threshold goes to human review. Store link reasons.

---

## 7. Extraction

1. **Pre-parse deterministically:** split documents into sections and exhibits, normalize tables, and regex out $, %, share counts and dates as hints.
2. **Structured extraction with Claude.** Default `claude-sonnet-5-5` for bulk work and `claude-opus-5-5` for adjudication and narrative (both configurable). Use temperature 0 and one JSON schema per primary type. Each field returns `{value, unit, quote, document, locator, confidence}`. Send only relevant sections. Cache by (accession, document hash, schema version, model).
3. **Validation rules** (failures go to review), for example:
   - Gross ≈ shares × price + pre-funded × (price − nominal exercise).
   - Warrant coverage recomputes from leg share counts.
   - A conversion price below the base price triggers the variable/discount flags.
   - The fee % reconciles to $ fees.
   - The ELOC exchange cap is consistent with shares outstanding.
   - Closing date ≥ signing date.
   - Values in the press release and the 8-K agree.
4. **Where counterparties are disclosed** (extract all; record which source named them):
   - *Placement agent / underwriter:* 8-K body; press release; placement agency or underwriting agreement exhibit; 424B "Plan of Distribution" (fees, agent warrants); Form D sales compensation recipients.
   - *Issuer counsel:* **Exhibit 5.1 legal opinion** (registered deals); prospectus "Legal Matters"; press release.
   - *Agent/underwriter counsel:* prospectus "Legal Matters"; press release.
   - *Investor counsel:* **SPA notices clause** ("with a copy to (which shall not constitute notice)"); legal-fee reimbursement clause; press release.
   - *Investors:* SPA signature pages and schedule of buyers; resale S-1/424B3 "Selling Stockholders" table; 13D/13G; Forms 3/4; press release; FPA and subscription agreements. If none of these name the investors, record "undisclosed".
   - *SPAC:* sponsor, underwriters, counsel and auditor from the S-1; de-SPAC advisors from the S-4/proxy.
   - *Service providers (Phase 2):* auditor, transfer agent, warrant agent, escrow agent, trustee.
5. **Review queue:** low-confidence fields, validation failures, the top 50 deals by size each quarter, and any deal that changes a top-10 league-table position. Build a simple local review UI (Streamlit or static HTML) showing the field, value, quote and a link to the filing, with approve/edit buttons. Store the reviewer and timestamp.

---

## 8. Entity resolution

- Keep a canonical `parties` table with `aliases`, `party_type` (investor fund, fund family/manager, broker-dealer, law firm, auditor, SPAC sponsor, FPA provider, other), parent rollups, and **effective-dated name history** (law firm mergers, bank rebrands). Example: Schulte Roth & Zabel combined with McDermott Will & Emery in 2025, and CBIZ acquired Marcum. Credit goes to the entity as named at deal date, with a rollup to the successor.
- Roll investor vehicles up to managers (e.g., YA II PN → Yorkville; CVI Investments → Heights Capital; Lind Global Fund → The Lind Partners). League tables show the manager, with vehicles in the appendix.
- Matching: exact alias, then fuzzy match, then LLM proposal, then human confirmation. **Never auto-merge** below the threshold. Log every merge decision.
- **Seed lists** (not exhaustive; expand from data and verify each against filings):
  - ELOC/PPA providers: Yorkville (YA II PN), Lincoln Park Capital Fund, B. Riley Principal Capital II, CF Principal Investments (Cantor ChEF), Keystone Capital Partners, White Lion Capital, Tumim Stone Capital, Arena Business Solutions, GHS Investments, Alumni Capital, Triton Funds, Mast Hill Fund, Ionic Ventures, Helena Global Investment Opportunities 1.
  - Convert/PIPE investors: Alpha Capital Anstalt, Armistice, Anson, Hudson Bay, Iroquois, Intracoastal, CVI/Heights, 3i, L1 Capital, Lind, High Trail, ATW, Ayrton/Alto, Streeterville, Empery, Bigger Capital, District 2, 1800 Diagonal Lending.
  - FPA / non-redemption providers: Meteora, Vellar, Polar, Atsion, New Circle.
  - Placement agents/underwriters: H.C. Wainwright, Maxim, ThinkEquity, Aegis, Roth, A.G.P./Alliance Global Partners, Spartan, Univest, D. Boral, Dawson James, Joseph Gunnar, Kingswood, Craig-Hallum, Ladenburg, Lucid, R.F. Lafferty, Chardan, EarlyBirdCapital, BTIG, Cantor, Clear Street, Cohen & Company Capital Markets, Brookline, Benchmark, Titan Partners, Rodman & Renshaw, Boustead, Network 1, WallachBeth.
  - Counsel: Ellenoff Grossman & Schole, Lucosky Brookman, Sichenzia Ross Ference Carmel, Sullivan & Worcester, Kelley Drye, Haynes and Boone, Loeb & Loeb, Lowenstein Sandler, Pryor Cashman, McDermott Will & Schulte, Mintz, Olshan, Hunter Taubman Fischer & Li, Ortoli Rosenstadt, Carmel Milazzo & Feil, Greenberg Traurig, White & Case, Kirkland, Skadden.

---

## 9. Data model (DuckDB for analytics; immutable raw store on disk; Parquet exports)

- `issuers` (cik, name history, tickers, exchange history, SIC, HQ country, FPI flag)
- `filings` (accession, cik, form, items, filed_at, url, local path, hash)
- `documents` (accession, doc name, exhibit no., type, text path, hash)
- `deals` (deal_id, issuer, primary_type, status, all key dates, quarter attribution, size fields, flags)
- `legs` (deal_id, leg_id, security type, series, quantities, prices, terms)
- `terms` (**field-level provenance**: deal_id, leg_id, field, value, unit, effective_from, superseded_by, source_type, accession, document, locator, quote, extractor, model, confidence, reviewed_by, reviewed_at)
- `deal_events` (draws, conversions, resets, amendments, defaults, terminations; dated)
- `parties`, `party_aliases`, `party_history`
- `deal_parties` (deal_id, party_id, role, sub-role such as lead/co-agent/bookrunner/co-manager, allocation $, is_estimate, source)
- `market_data` (daily prices/volume/shares), `metrics` (keyed values per edition), `league_tables` (per edition)
- `listed_universe` (daily listed-company snapshot by exchange/tier), `listing_rules` (thresholds with rulebook citations and effective dates), `listing_events`, `delistings` (reason code, path, linked deals), `cusp_daily` (indicator values and score by issuer and date)
- `reg_items` (regulatory tracker, §12)
- `vendor_records`, `gap_queue`, `review_queue`, `restatements`, `editions` (snapshot hash, commit, frozen_at)

If Brian's existing terms-store design (effective-dated versioning, supersession, field-level provenance) is available, reuse its patterns.

---

## 10. Analytics (computed per quarter, YTD and last twelve months, with QoQ and YoY comparisons)

1. **Volume:** count and $ by type, sub-type, exchange, market-cap bucket, sector (map SIC to a GICS-like sector), HQ country, FPI vs domestic.
2. **Market terms benchmarks:** median and interquartile range (not just means) by type:
   - Common/warrant: discount to base, warrant coverage, exercise premium, term, % with resets by reset type, % zero-price warrants, agent cash fee %, agent warrant %.
   - Converts: OID, coupon, conversion discount/premium, % variable, % secured, amortization start, redemption premium.
   - Prefs: dividend, conversion discount, % variable, redemption features.
   - ELOC: discount, pricing period, commitment fee %, size as % of market cap, term, utilization.
   - PPA: OID, interest, conversion discount, floor.
   - SPAC IPO: trust per unit, warrant/right coverage, deferred fee.
   - De-SPAC: redemption %, PIPE/FPA/ELOC attach rates, FPA terms.
3. **All-in cost of capital ("effective discount"):** price discount + cash fees + agent warrants + Black-Scholes value of investor warrants. Inputs: base price, strike, term, realized vol (configurable window and cap), Treasury curve, no dividends. Note that Black-Scholes understates the value of reset warrants. This is a signature metric of the report.
4. **Dilution:** shares issued and issuable as % of pre-deal outstanding; fully diluted; dilution velocity for serial issuers.
5. **Post-deal performance:** returns at T+1, T+5, T+30, T+90 versus the base price, raw and versus the Russell Microcap. Cut by type, investor, placement agent and flag (resets, variable price, FPI). Include delisting within 12 months, measured from the day before the Form 25/event.
6. **Distress & enforcement:** declared defaults (Item 2.04), forbearances, exchanges, 3(a)(10) settlements, and bankruptcies or delistings of issuers that financed in the last 24 months.
7. **Listing environment and regulation:** see §11 (compliance, delistings, cusp watchlist) and §12 (regulatory and market-structure watch).
8. **Pipeline / outlook:** on-file resale S-1s, pending de-SPACs and votes, shelf capacity among frequent issuers, ELOC capacity remaining.

---

## 11. Listing compliance, delistings and the "on the cusp" watchlist

This module covers **every** company listed on Nasdaq, NYSE and NYSE American, not just deal issuers. Build the universe from the exchange symbol directories (Nasdaq Trader symbol directory files) and EDGAR. Deficient and near-deficient companies are tomorrow's PIPE, ELOC and convert issuers, so this module both feeds the report and drives the pipeline.

### 11.1 Listing-event model (`listing_events`)
- **Fields:** issuer; exchange and tier; event type; rule cited; deficiency category; notice date; 8-K/6-K filing date; compliance deadline; extension granted (and to when); cure method; outcome; source accession and verbatim quote.
- **Event types:** deficiency notice → compliance plan submitted/accepted → second compliance period / extension → Staff Delisting Determination → hearing requested → Hearings Panel decision → Listing Council appeal → suspension → Form 25 filed → delisting effective. Also: compliance regained, voluntary delisting, transfer or downlisting (e.g., Nasdaq GM → CM, NYSE → NYSE American), move to OTC (record the tier).
- **Primary sources:** 8-K Item 3.01 and 6-Ks (the issuer must disclose); exchange press releases and notices; Form 25 / 25-NSE; Form 15; SEC 12(k) trading suspensions. Cross-check against the Nasdaq Listing Center non-compliant company list and NYSE / NYSE American below-continued-listing-criteria lists where published, plus ListingTrack (cross-check).

### 11.2 Deficiency taxonomy
Build the rule table from the **current** rulebooks (Nasdaq 5000 series; NYSE Listed Company Manual 802.01; NYSE American Company Guide Part 10). Cite the section for every threshold; never hard-code thresholds from memory.
- **Price-based:** $1.00 minimum bid (Nasdaq: 30 consecutive business days; NYSE: 30-trading-day average close); Nasdaq ≤ $0.10 accelerated trigger; new low-price floors (§12.3).
- **Value-based:** stockholders' equity (and the MVLS / net-income alternatives); MVLS; market value of publicly held shares; NYSE market-cap tests; NYSE American market-cap and equity tiers.
- **Distribution:** publicly held shares; round-lot holders; market makers.
- **Filing:** late 10-K/10-Q/20-F (NT filings).
- **Governance:** audit committee; board independence; annual meeting; shareholder-approval violations (e.g., Nasdaq 5635).
- **Qualitative / discretionary:** public interest; reverse-merger / change of control; bankruptcy; SEC trading suspension; auditor issues; ceased operations / shell status; unpaid fees.
- **SPAC-specific:** failure to complete a business combination within the exchange deadline; distribution / holder deficiencies.

### 11.3 Delistings: every delisting gets a reason
- **Reason codes:**
  - D1 failure to regain compliance (with deficiency sub-type)
  - D2 accelerated price-based (≤ $0.10, reverse split within the prior year, cumulative reverse-split ratio limit, new floors)
  - D3 public interest / discretionary (including after an SEC 12(k) suspension)
  - D4 bankruptcy / liquidation
  - D5 late filings
  - D6 governance
  - D7 SPAC deadline / liquidation
  - D8 voluntary (Form 25 by issuer, often with Form 15 deregistration)
  - D9 M&A / going private (not distress; report separately)
  - D10 transfer to another U.S. exchange (not a delisting from the U.S. market; report separately)
- **Per delisting, capture:**
  - First-deficiency date and the full path of events
  - Days from first notice to delisting
  - Reverse splits during the path
  - **Financing history over the prior 24 months**, linked to `deals` (type, investors, agents)
  - OTC tier after delisting
  - Returns measured from the day before the Form 25 / delisting event (T+1, T+30, T+90)
- **Neutral financing link:** report "delisted within 12/24 months of a financing" by instrument, and by investor and agent where disclosed. Present it factually with counts and denominators and no characterizations.

### 11.4 "On the cusp" watchlist (recomputed daily, published as of quarter end)
For every listed company, compute transparent indicators (no black box):
- **Bid price:** consecutive business days with closing bid < $1.00 (flag at ≥ 15 of 30); days left in the current compliance period; eligibility for a second 180-day period; reverse-split constraints (split within the prior 12 months → no compliance period; cumulative ratio over 2 years versus the exchange limit); reverse-split authorization (pending proxy proposal, 8-K Item 5.07 vote results).
- **Accelerated triggers:** consecutive days ≤ $0.10 (Nasdaq 10-day trigger). Days below the new low-price floors and market-value floors (§12.3), including rules that are approved but not yet effective or are stayed. Model these as "if effective" with the status shown.
- **Equity / value:** stockholders' equity from latest XBRL versus the threshold, plus a pro forma column for disclosed post-quarter financings; MVLS and market cap versus thresholds (30-day averages where the rule uses averages); MVPHS / publicly held shares estimated from shares outstanding less officers, directors and 10% holders (from proxy / 13D/G). Label estimates as estimates.
- **Filing and audit stress:** NT 10-K / NT 10-Q filed; going-concern language in the latest filing; cash runway (cash ÷ trailing quarterly operating burn); auditor resignation or dismissal (8-K Item 4.01); non-reliance (Item 4.02).
- **Financing capacity:** effective shelf and remaining baby-shelf capacity; live ELOC/ATM and remaining capacity; recent deals (date, type, investor).
- **Cusp score (0–100):** a documented, weighted sum of the indicators above. It is presented as a descriptive screen of public data, **not** a prediction of delisting. Show the component breakdown for every name.

### 11.5 Metrics for the report
- Deficiency notices by category, exchange and quarter
- Compliance-regained rate and median days to cure, by category and cure method (reverse split vs equity raise vs other)
- Reverse splits: count and distribution of ratios
- Delistings by reason code
- Median days from first notice to delisting
- Share of deficient companies that raised capital during the cure period, and which instruments they used
- Equity-deficiency cures funded by PIPEs, ELOCs and converts
- Post-delisting returns
- The cusp list: top N per exchange, with indicators

---

## 12. Regulatory and market-structure watch

### 12.1 Tracker (`reg_items`)
Each item records:
- Body: SEC, Nasdaq, NYSE, NYSE American, NYSE Arca, Cboe, NYSE Texas, Nasdaq Texas, TXSE, FINRA, DTCC/NSCC, courts, Congress, states
- Title and release / file number (e.g., SR-NASDAQ-2026-004)
- Status: proposed / comment period / proceedings instituted / approved / stayed / effective / withdrawn / vacated
- All key dates: filed, Federal Register publication, comment deadline, approval, effective, compliance
- Substance (2–4 sentences, our own words)
- **Why it matters for PIPEs.** Impact tags: delisting risk, deal structure, shareholder approval, registration/shelf access, pricing mechanics, investor eligibility, disclosure cadence, settlement
- **Affected population computed from our DB.** Example: "N listed companies currently below $5mm MVLS; M of them raised capital in the last twelve months."
- Primary source plus up to two law-firm or exchange explainers
- `last_verified_at`

### 12.2 Monitoring sources
- SEC: SRO rule-filing pages for each exchange; proposed and final rules; press releases; statements; Compliance & Disclosure Interpretations; no-action letters; trading suspensions; litigation and administrative proceedings involving PIPE/ELOC/convert participants.
- Federal Register (it has an API).
- Nasdaq Listing Center rule filings and notices; NYSE rule filings; FINRA regulatory notices (e.g., the corporate-financing rules); DTCC/NSCC notices (including deposit chills); relevant court decisions.
- Law-firm alerts are secondary and used only to find items. Always cite the primary filing.

**Status rule:** re-verify each item's status within 48 hours of publishing an edition.

### 12.3 Seed baseline (as of Dec 1, 2026)
Re-verify every item and update its status before using it.

**Nasdaq 23/5 trading** (not 24/5):
- SEC approved the framework in April 2026.
- A new night session runs 9:00 pm–4:00 am ET alongside the existing 4:00 am–8:00 pm day session, with a one-hour pause from 8–9 pm.
- Launch is targeted for **Sunday, Dec 6, 2026**, subject to SIP and industry readiness.
- Overnight sessions were also approved for NYSE Arca, Cboe EDGX and MEMX.
- An amended trading-halt rule for corporate actions (splits, ticker/CUSIP changes, mergers) takes effect with 23/5.
- **PIPE impact to analyze and track in new deal documents:**
  - How "Trading Day", "VWAP" (source and session), "Closing Price" and Nasdaq Official Closing Price / Rule 5635(d) "Minimum Price" are defined.
  - Whether ELOC volume caps and purchase-price formulas, variable-conversion lookbacks and reset triggers count overnight prints.
  - Reverse-split halts and reset mechanics.
  - Reg M restricted periods.
  - Settlement of draws.
  - Add extraction fields `vwap_session_definition`, `trading_day_definition` and `price_reference_definitions`, and report adoption trends from Q1 2027.

**Nasdaq $5mm MVLS continued-listing standard** (SR-NASDAQ-2026-004):
- Approved by the Division of Trading and Markets on July 22, 2026; automatically stayed July 29.
- The Commission granted petitions for review, so the rule is **not effective** pending a Commission order.
- As drafted: 30 consecutive business days below $5mm → immediate suspension; an appeal does not stay the suspension; the Hearings Panel may grant up to 180 days to meet initial listing standards.

**NYSE American $5mm market-cap continued-listing standard:** SEC approved Nov 13, 2026 (30-trading-day average; immediate suspension and delisting proceedings). Verify the effective date and whether days before approval count.

**NYSE and NYSE American $0.25 minimum price** (immediate suspension if the close is below $0.25 on any trading day): approved; **effective July 1, 2027**.

**Nasdaq bid-price changes in force since January 2025:**
- No compliance period if a reverse split occurred within the prior year.
- Cumulative reverse-split ratio limit over 2 years.
- After 360 days of non-compliance, a hearing request no longer stays suspension.
- ≤ $0.10 for 10 consecutive business days → delisting determination.

**Nasdaq IM-5101-4** (discretionary delisting after an SEC 12(k) trading suspension where trading suggests manipulation): approved June 2026.

**Initial-listing tightening:** Nasdaq SPAC standards (effective May 15, 2026); Nasdaq China-based issuer criteria ($25mm from U.S. public holders in a firm-commitment offering; effective June 14, 2026); NYSE American elevated initial standards (March 2026: $4 price, $15mm unrestricted MVPHS from offering proceeds). These matter for uplistings and de-SPACs.

**New venues:** Nasdaq Texas and NYSE Texas dual listings; the Texas Stock Exchange began trading in July 2026, with primary listings targeted from October 2026.

**Tokenization:** DTC-based tokenized-securities pilot, adopted and pending DTC infrastructure. SEC transfer-agent modernization proposal.

**SEC Registered Offering Reform** (proposed May 19, 2026; comments closed July 27, 2026):
- Would drop S-3 seasoning and transaction requirements, including the $75mm float test and **baby-shelf limits**.
- Penny-stock, shell and blank-check issuers would remain ineligible.
- Expands ATM and shelf access.
- **Potentially the biggest structural driver of PIPE vs registered direct vs ATM vs ELOC mix.** Model the share of today's PIPE/ELOC issuers that would become S-3 eligible.

**SEC optional semiannual reporting** (Form 10-S; proposed May 5, 2026), plus the companion EGC / filer-status proposal. Impact: staler financials for diligence and registration, and less frequent ELOC utilization data (adjust §3.3 lag handling).

**Background rules still shaping deals** (verify): Schedule 13D/G deadline amendments; 2024 SPAC rules; T+1 settlement; Nasdaq 5635(d) treatment of alternate-cashless and reset warrants (track via proxy approval proposals).

### 12.4 Report output
A "Regulatory & Market Structure Watch" section containing: a status table (item, body, status, key date, impact tags, affected population); 1–2 paragraphs per material item on what it means for PIPE structures and issuers; and a "dates to watch next quarter" calendar.

---

## 13. League tables

**Tables** (each by count, $, market share %, average deal size, prior-quarter rank and change; quarter, YTD and last twelve months):
- **Investors (fund families):** overall; by type (ELOC providers, convert investors, common/warrant, prefs, SPAC PIPE/FPA/non-redemption providers). Use disclosed participation only, with a coverage note.
- **ELOC providers:** facilities signed, $ committed, $ drawn (lagged, separate column), median discount, median commitment fee.
- **Placement agents / underwriters:** overall and by type; fees earned ($ and %). SPAC IPOs: bookrunners and co-managers shown separately.
- **Law firms:** issuer counsel, investor counsel, agent/underwriter counsel, SPAC counsel (SPAC side / target side), each separately and combined.
- **De-SPAC advisors** (financial and capital markets).
- **Service providers (Phase 2):** auditors, transfer agents, warrant agents, escrow agents.
- **Issuer tables:** most active (serial) issuers, largest deals, most dilutive deals, best/worst post-deal performance.

**Credit rules** (publish them): full credit to each named party in the role (industry standard), plus an apportioned-credit view. Investor $ uses the disclosed allocation; if only the aggregate is disclosed, split equally, mark it as estimated, and footnote it. Undisclosed parties are excluded. Terminated deals are excluded. Deals below the §0 minimum are excluded from ranks but included in totals. Each row shows **% primary-source verified** for that party's deals.

**Helena** is ranked under the same rules as everyone else, with no special treatment.

---

## 14. Deliverables (each edition)

1. **Flagship report:** Word (.docx) plus PDF, branded per §0, roughly 30–50 pages:
   - Cover and contents
   - Executive summary: one page, 5–7 headline takeaways, each with numbers and dates
   - Market dashboard
   - Sections: Common & Warrant Deals (incl. inducements); Equity Lines & Pre-Paid Advances; Convertible Notes; Convertible Preferred; SPAC IPOs; De-SPACs & SPAC Financing (FPAs, non-redemptions, backstops); Other Structured / DAT
   - Market Terms Monitor (benchmark tables)
   - All-in Cost of Capital
   - Post-Deal Performance
   - League Tables
   - Investor Spotlight (new entrants, exits, most active)
   - Distress & Enforcement Watch
   - Listing Compliance & Delisting Monitor (§11): deficiencies by type, cures, reverse splits, delistings by reason, financing-to-delisting link
   - On the Cusp Watchlist (§11.4): top names per exchange with indicator breakdown
   - Regulatory & Market Structure Watch (§12): status table, PIPE impact, dates to watch
   - Pipeline & Outlook
   - Notable Deals (10–15 mini case studies, each with dates and EDGAR links)
   - Methodology & Definitions
   - Disclaimers
   - Every chart and table carries a source line ("Source: SEC EDGAR filings; Clover Capital Advisors analysis") and a figure number.
2. **Data appendix (.xlsx):** one tab per type at deal level (all fields plus flags), legs, league tables, listing events, delistings (with reason codes), the cusp watchlist, the regulatory tracker, definitions, and an EDGAR link per source filing. Formatted with filters and frozen panes. Every field has a primary-source citation.
3. **One-page tear sheet (PDF)** for marketing.
4. **Custom-cut generator:** `make cut PARTY="<name>" Q=2026Q4` produces a branded 3–5 page PDF for one firm (their ranks, deals, terms versus market). This powers paid custom work.
5. **Phase 3 (optional):** a subscriber web dashboard.

Charts: one consistent palette and type system, readable in grayscale, no 3D, no pie charts for more than 4 categories. Narrative: plain, specific, numbers with dates, no hype. Claude drafts it from the metrics table only (§2.8), and Brian edits.

---

## 15. QA and verification

- **Golden set:** about 75 hand-verified deals across all types (Phase 2) used as regression tests. Targets: ≥ 98% exact match on size, price, coverage, investor, agent and counsel fields; ≥ 95% on all other fields.
- **Each edition:**
  - Reconcile counts and $ by type against PrivateRaise / SPACInsider / ListingTrack (internal only) and explain every gap over 5%.
  - Run an independent re-extraction of a random 10% sample (minimum 25 deals) and diff it.
  - Fully verify every deal of every top-10 league-table party.
  - Manually review the top 50 deals by size.
  - Reconcile listing events against exchange non-compliant lists and ListingTrack. Every delisting must have a reason code backed by a filing or exchange notice.
  - Re-verify the status of every regulatory item within 48 hours of publication.
  - Spot-check 20 cusp-watchlist names by hand (indicator inputs against filings and prices).
- **Fresh-eyes review:** a separate subagent that did not build the edition reads the final report against the data appendix and EDGAR. It checks every number, date, rank and name, and lists problems by severity.
- Build fails on: unverified prose numbers, published fields without a primary-source citation, unresolved high-severity review items, or league-table rows below a verification threshold (configurable, default 90%).

---

## 16. Operations and cadence

- **Daily** (scheduled): ingest, discover, link, extract, enqueue review; refresh listing events and recompute cusp counters. Keeps the database current so quarter close is fast.
- **Weekly:** clear the review and gap queues; reconcile vendor gaps; sweep regulatory sources and update `reg_items`.
- **Quarter close:**
  - Data freeze at quarter end + 10 business days (allows for 4-business-day 8-Ks, 424Bs and late closings).
  - Publish target: quarter end + 15 business days.
  - ELOC utilization and other 10-Q-sourced data update in the following edition, labeled as lagged.
- **Commands:** `make backfill START=2023-01-01`, `make daily`, `make qa Q=2026Q4`, `make league Q=2026Q4`, `make report Q=2026Q4`, `make cut PARTY=… Q=…`, `make freeze Q=2026Q4`.
- **Stack:** Python 3.12 + uv; DuckDB; httpx with a token-bucket limiter; python-docx (or docx-js) for Word; matplotlib for charts; openpyxl for Excel; pytest. Configuration lives in `config.yaml` plus `.env`, and secrets are never committed. Raw data lives outside git.
- **Cost control:** cache LLM calls; batch backfill extraction; log token spend per edition in `docs/RUN_LOG.md`.

---

## 17. Working rules for Claude Code (put these in `CLAUDE.md`)

- Read `docs/SPEC.md` first every session. Log decisions in `docs/DECISIONS.md` and keep `docs/DATA_DICTIONARY.md` current.
- Do the work yourself end to end. Brian wants results, not instructions to run. Ask only when truly blocked (credentials, a judgment call on methodology), and batch the questions.
- Never invent a data point, party, date or rule. Cite the filing for every term. If a filing can't be found, say so.
- Respect SEC fair access (declared User-Agent, ≤ 8 req/s, caching). Respect vendor terms of service: no scraping a vendor whose terms forbid it; use the exports Brian provides.
- Use subagents to parallelize backfill extraction (for example, one per month). Use a separate fresh-eyes subagent for the final QA (§15).
- Write tests alongside the code. Commit in small, well-described steps.
- At the end of each phase, write `docs/STATUS.md`: what was built, metrics (recall, accuracy, coverage), open issues, next step.

---

## 18. Build phases and acceptance criteria

| Phase | Build | Done when |
|---|---|---|
| **0. Setup & access** | Repo scaffold, config, `SOURCE_ACCESS.md`, EDGAR client with rate limiting and caching; test pull of yesterday's 8-Ks with Item 3.02 | Every source shows reachable/not reachable with its method. **Stop for Brian's sign-off.** |
| **1. Discovery** | Index sweeps, local full-text index, phrase and party sweeps, vendor ingest, gap queue; run on Oct 2026 | ≥ 95% recall vs PrivateRaise for the month; list of deals found that vendors missed |
| **2. Extraction** | Deal assembly, schemas for all types, validation rules, review UI, golden set | Golden-set accuracy targets met (§15) |
| **3. Entities & league tables** | Parties, aliases, rollups, history; credit engine | Q3 2026 league tables reconcile to vendor tables, with every difference explained |
| **4. Market data & metrics** | Price interface, base-price rule, returns, Black-Scholes, dilution, benchmarks | Metrics unit-tested; outlier review clean |
| **4b. Listing & regulatory** | Listed-company universe, `listing_events`, rule table with citations, delisting reason codes, cusp indicators and score, `reg_items` seeded from §12.3 with every status re-verified | Listing events for Q3 2026 reconcile to exchange lists; 20-name hand spot-check of the cusp list passes; each reg item has a primary-source citation |
| **5. Backfill** | 2023Q1 → present | Coverage report by quarter and type; gaps explained |
| **6. Pilot report** | Full Q3 2026 edition: docx, PDF, xlsx, tear sheet | Fresh-eyes QA passes. **Send to Brian for review.** |
| **7. Production** | Scheduling, runbook (`docs/RUNBOOK.md`), custom-cut generator, edition freeze | Q4 2026 + FY2026 annual edition ships on the §16 timeline |

---

## 19. Compliance and disclaimers

- The report is factual market data and analysis. It contains no buy/sell recommendations on specific securities and no forward-looking views on individual issuers.
- No affiliation disclosure in the report. Keep a config flag `disclose_affiliation: false` so a one-line footnote can be switched on if Brian ever wants it.
- Before the first paid edition, flag for Brian to have counsel confirm: the regulatory posture of selling the report (for example, the Advisers Act publisher exclusion), the disclaimer text, and that subscriptions held by Helena can be used for a Clover product (or move them to Clover).
- No MNPI, ever (§2.3). Helena-internal knowledge of a deal that isn't yet public must not influence timing, inclusion or commentary.

---

## 20. Optional: internal Helena edition (never shipped to clients)

Using the same database, generate an internal-only appendix that is physically separated from client builds (different output folder and a build flag). It contains:
- Deals matching Helena's buy box: common/warrant deals with ≥ 100% total warrant coverage **and** at least one reset feature; converts/prefs with Helena-style protections.
- Competitor activity by fund.
- Origination leads: cusp-watchlist names (§11.4) needing equity to cure, issuers with expiring ELOCs or exhausted shelves, and going-concern issuers with recent deficiency notices.
- Placement agents most active with Helena-type structures.

Client builds must fail if any internal-edition table or field appears in them.
