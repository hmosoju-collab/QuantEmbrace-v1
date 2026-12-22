# FMP Ultimate — API Verification Results

Run: `backtest-data/raw/fmp_probe/ingest=20261221T051723Z` (2026-12-21, 05:17–05:22 UTC, during NSE hours, before the US open).
Plan: `docs/fmp/05a-fmp-api-verification-plan.md`. Script: `scripts/backtest/probe_fmp_api.py`.
Evidence: every response is saved under the run directory; `_manifest.jsonl` has one line per call, `crosscheck.json` has the lake comparison.

Every statement below is an observation from this one run on the listed test symbols. It is not a claim about all symbols.

## 1. Run totals

| Item | Value |
|---|---|
| Calls | 393 of 450 allowed |
| Bytes received | 125 MB decoded, 62 MB on the wire (0.04% of the published 150 GB allowance) |
| Duration | 305 seconds |
| HTTP 429 or other throttling | None |
| Entitlement refusals (401/402/403 or plan-error body) | None on any tested endpoint |
| Auth style | `apikey` request header works; the key never appears in a URL |
| Key-string scan of the output directory | 0 matches |
| WebSocket | Not tested (skipped by operator decision) |

Provisional machine classes: 366 confirmed, 26 no data, 1 not verified. The final classes in section 3 include the depth judgement.

## 2. Symbol format

| Finding | Evidence |
|---|---|
| NSE symbols are `<NSE symbol>.NS`; BSE symbols are `<code>.BO` | `available-exchanges` returns `symbolSuffix` `.NS` for NSE and `.BO` for BSE |
| FMP states a 15-minute delay for both Indian exchanges | `available-exchanges` field `delay: "15 min"` |
| ISIN search resolved all 7 test names to their NSE symbol | `search-isin` returned exactly one row per ISIN, always the `.NS` listing |
| ISIN search does not return the BSE listing | `RELIANCE.BO` exists and its profile carries the same ISIN, but `search-isin` did not list it |
| Indian profiles carry ISIN, sector, industry, currency INR, country IN | All 7 profiles complete on those fields; `cik` is null |
| Index symbols | `^NSEI` (NIFTY 50), `^NSEBANK`, `^BSESN`. India VIX is not in `index-list` |
| FMP's Indian universe | `stock-list`: 3,020 `.NS` and 4,499 `.BO`. With statements: 2,491 `.NS` and 4,097 `.BO`. Our legacy lake has 3,710 NSE symbols including delisted ones |

## 3. Endpoint matrix

Classes: 1 confirmed working · 2 working with restrictions · 3 no data for tested symbol · 4 inaccessible · 5 not yet verified.

### Prices

| Endpoint | India | US | Notes |
|---|---|---|---|
| `historical-price-eod/full` | 2 | 2 | **5,000-row cap per call.** A 1990-to-today request returned only the latest 5,000 bars (India from 2006-09, US from 2007-02). Earlier history needs date-windowed calls and is not yet verified |
| `historical-price-eod/non-split-adjusted` | 2 | 2 | Same cap. Fields are named `adjOpen…adjClose` although the series is the unadjusted one. Not truly raw for RELIANCE (section 4) |
| `historical-price-eod/dividend-adjusted` | 2 | 2 | Same cap |
| `historical-chart/5min`, `1hour` | 1 | 1 | Indian bars 09:15–15:30, US 09:30–15:55; timestamps are exchange-local with no timezone marker |
| `historical-chart/1min` | 2 | 2 | A 7-day request returned only the latest session. India: present one year back, **absent five and ten years back**. US: present ten years back |
| `quote`, `batch-quote` | 1 | 1 | Indian quote timestamps were 3–19 seconds old during NSE hours, despite the stated 15-minute delay |
| `batch-exchange-quote` | 1 | — | NSE 3,017 rows (291 KB), BSE 4,488 rows (421 KB) in one call each |
| `stock-price-change` | 1 | 1 | |
| `aftermarket-trade`, `aftermarket-quote` | 3 | 1 | No Indian data |
| Index history `^NSEI` | 1 | — | 4,753 bars from 2007-09-17 |
| India VIX history | 5 | — | Symbol not found |
| `USDINR`, `GCUSD` history | 2 | — | Present; hit the 5,000-row cap |

### Reference

| Endpoint | India | US | Notes |
|---|---|---|---|
| `search-isin`, `search-symbol` | 1 | 1 | |
| `profile` | 1 | 1 | |
| `stock-list`, `financial-statement-symbol-list`, `available-exchanges`, `index-list` | 1 | 1 | |
| `delisted-companies` | 2 | 1 | First page (100 rows, December 2026 only) had 2 Indian entries. Depth for India not verified |
| `symbol-change` | 5 | 1 | First page (100 rows) had no Indian entry |
| `exchange-market-hours` | 1 | 1 | NSE and BSE 09:15–15:30 Asia/Kolkata |
| `holidays-by-exchange` | 2 | 2 | About one year only (2025-12 to 2026-11); not a historical calendar |
| `stock-peers`, `market-capitalization`, `shares-float`, `key-executives` | 1 | 1 | |
| `historical-market-capitalization` | 2 | 2 | Returned 3 months without a date range; depth not verified |
| `company-screener` (exchange filter) | 1 | — | |

### Fundamentals

| Endpoint | India | US | Notes |
|---|---|---|---|
| `income-statement`, `balance-sheet-statement`, `cash-flow-statement`, annual | 2 | 1 | India: 21–28 years, INR. Restricted because there is **no usable publication date** (section 5). US: 37–42 years |
| The same, quarterly | 2 | 1 | India: RELIANCE from 2013, INFY from 1999, 20MICRONS from 2009–2012. US from 1985–1990 |
| TTM statements | 1 | 1 | |
| `income-statement-as-reported`, `financial-statement-full-as-reported` | 3 | 1 | No Indian data. US from 2009 |
| `key-metrics`, `ratios`, `enterprise-values`, `income-statement-growth`, `owner-earnings`, TTM variants, `financial-scores` | 1 | 1 | India depth matches the statements |
| `revenue-product-segmentation`, `revenue-geographic-segmentation` | 3 | 1 | No Indian data |
| `financial-reports-dates`, `financial-reports-json` | 3 | 1 | No Indian data |

### Corporate actions and calendars

| Endpoint | India | US | Notes |
|---|---|---|---|
| `splits` | 1 | 1 | Bonus issues are recorded as splits. All 4 ledger events matched (section 4). RELIANCE back to 1997 |
| `dividends` | 1 | 1 | RELIANCE from 1996, 20MICRONS from 2010 |
| `earnings` | 2 | 1 | India: only 20 rows from 2022 for five of seven names; HDFCBANK from 2001. US from 1985 |
| `splits-calendar`, `earnings-calendar` | 1 | 1 | 30-day window: 19 of 361 splits and 41 of 3,782 earnings rows were Indian |
| `dividends-calendar`, `ipos-calendar` | 3 | 1 | No Indian rows in the window (the dividends response stopped at 4,000 rows) |

### Ownership, research, alternative data

| Endpoint | India | US | Notes |
|---|---|---|---|
| `institutional-ownership/symbol-positions-summary` (13F) | 2 | 1 | RELIANCE returned one US filer holding 0.0017%. This is US 13F data, not Indian shareholding |
| `insider-trading/search` | 3 | 1 | |
| `etf/holdings`, `etf/info`, `etf/sector-weightings` | 1 | 1 | NIFTYBEES returned 53 holdings with ISINs |
| `news/stock`, `news/press-releases` | 3 | 1 | No Indian company news |
| `news/general-latest` | — | 1 | |
| `earning-call-transcript-dates`, `earning-call-transcript` | 2 | 1 | INFY 78 transcripts from 2005; RELIANCE none |
| `analyst-estimates` | 1 | 1 | RELIANCE and INFY, annual to 2030 |
| `grades` | 2 | 1 | INFY 93 rows ending 2023; RELIANCE none |
| `price-target-consensus` | 3 | 1 | |
| `ratings-snapshot` | 1 | 1 | FMP's own score |
| `esg-disclosures`, `esg-ratings` | 3 | 1 | |
| `economic-calendar` | 1 | 1 | Indian events present |
| `economic-indicators` | — | 5 | `name=GDP` returned nothing; parameter probably wrong |
| `treasury-rates`, `sp500-constituent`, `historical-sp500-constituent` | — | 1 | S&P 500 changes from 1957. No NIFTY constituent endpoint found |

### Bulk

| Endpoint | Result | Size | Indian rows |
|---|---|---|---|
| `eod-bulk` (one date) | 1 | 1.6 MB CSV, 26,657 rows | 2,447 `.NS`, 3,222 `.BO` |
| `profile-bulk` (part 0) | 1 | 32 MB CSV, 24,191 rows | 179 `.NS`, 284 `.BO` in this part; more parts exist |
| `income-statement-bulk` (FY 2025) | 1 | 18 MB CSV, 53,044 rows | 2,251 `.NS`, 3,862 `.BO` |

Bulk responses are not compressed, so they count in full against bandwidth.

## 4. Cross-checks against our own data

Pass rules were fixed in the plan before any FMP data was seen.

### NSE closes: FMP non-split-adjusted against the corrected lake (2019-08-23 to 2026-09-30)

| Symbol | Common dates | Within 0.1% | Result |
|---|---|---|---|
| INFY, TCS, 20MICRONS | 1,557–1,726 | 99.94% | Pass |
| HDFCBANK, PERSISTENT | 1,726 | 99.88% | Pass |
| COFORGE | 1,507 | 99.87% | Pass |
| RELIANCE | 1,729 | 45.5% | **Fail** |

- For HDFCBANK, PERSISTENT and COFORGE the `full` series matches only 16–36% of dates and the non-split-adjusted series matches. So non-split-adjusted is the series comparable to Bhavcopy, and `full` is split-adjusted.
- **RELIANCE is not raw.** FMP's "non-split-adjusted" close is 0.923 times the Bhavcopy close on every date before 2023-07-20, and 0.914 before mid-2020. Those dates line up with the 2023 demerger and the 2020 rights issue (my inference). FMP's `splits` endpoint lists neither event. From 2023-07-20 the series match.
- The few remaining mismatches on the other names fall on the same dates (2019-10-25, 2021-02-24, 2024-07-15/16), up to 2.4%.

### NSE dates

| Observation | Count | Meaning |
|---|---|---|
| FMP has bars on weekdays our calendar marks UNKNOWN (Aug–Oct 2019) | 24–25 per symbol | A gap in our corrected lake, not an FMP error |
| FMP has bars on weekend dates our calendar marks UNVERIFIED | 4–8 per symbol | Special sessions (for example 2024-01-20, 2025-02-01). FMP can corroborate them |
| FMP has bars on confirmed sessions where our lake has none, 20MICRONS only | 169 | Our EQ-series-only lake drops the periods the stock traded in another series (my inference) |
| FMP is missing confirmed sessions we have | 2–3 per symbol | 2022-10-24, 2024-11-01, 2025-11-20 |
| FMP bar on a confirmed holiday | 1 | RELIANCE, 2026-01-15 |

### Corporate actions against the ledger `nse-ca-v1`

| Symbol | Ledger ex-date and ratio | FMP `splits` | Result |
|---|---|---|---|
| PERSISTENT | 2024-03-28, 0.5 | 2024-03-28, 2:1 | Match |
| RELIANCE | 2024-10-28, 0.5 | 2024-10-28, 2:1 | Match |
| COFORGE | 2025-06-04, 0.2 | 2025-06-04, 5:1 | Match |
| HDFCBANK | 2025-08-26, 0.5 | 2025-08-26, 2:1 | Match |

### US closes: FMP `full` against the lake (Yahoo, split-adjusted)

| Symbol | Common dates | Within 0.1% | Result |
|---|---|---|---|
| SPY, IBM | 4,763–4,886 | 100% | Pass |
| MSFT, JPM | 4,886 | 99.96% | Pass |
| AAPL | 4,886 | 98.2% | **Fail** (narrowly) |

AAPL's misses are all in 2007–2010 and at most 0.28%. FMP rounds prices to two decimals, which loses precision once old prices are divided by 28 for splits.

### NSE holidays

All 13 FMP holidays inside our calendar coverage are confirmed non-sessions in ours, and FMP is missing none of ours in that span. FMP's list covers about one year only.

## 5. Point-in-time findings

| Market | `filingDate` | `acceptedDate` | Usable as publication date? |
|---|---|---|---|
| India, annual (7 names, 3 statements) | Equals the period end on 100% of rows | Period end at 00:00:00 | **No** |
| India, quarterly (3 names) | Equals the period end on 95–100% of rows | Same | **No** |
| India, bulk file | Same pattern (RELIANCE FY2025: filed "2025-03-31") | Same | **No** |
| US, annual and quarterly | Real dates; median lag 29–59 days after period end | Has a time of day, no timezone | Yes for modern periods. On 10–26% of rows, the oldest periods, it equals the period end |

Consequences:

- Indian fundamentals from FMP cannot be used in a backtest as delivered. Using the period end as the availability date would be look-ahead by weeks or months.
- The `earnings` endpoint has Indian announcement dates, but only from 2022 for most names. It can supply a publication date for recent periods only.
- As-reported statements do not exist for India, so there is no way to see original versus restated values.
- Whether FMP silently revises history is still open. The saved raw statements for RELIANCE and AAPL are the baseline for the 30-day re-pull in the plan.

## 6. Observed limits

- No rate-limit or usage headers are returned, so remaining quota cannot be read from responses.
- 40 calls in 18 seconds completed without throttling. This says nothing about where the real limit is.
- Median latency 0.21 s, 95th percentile 0.69 s, maximum 3.1 s.
- JSON responses are gzip-compressed (about 7:1 across the run). Bulk CSV is not.
- Row caps seen: 5,000 on EOD history, 4,000 on the dividends calendar, 100 per page on the delisted list. The symbol-change list defaults to 100 rows but honours `limit` (section 10).

## 7. Not verified, and probe defects

Status after the follow-up run of 2026-12-21 (story E05-S1): every item below except WebSocket and licence now has a result in section 10. The original list is kept as written.

- WebSocket: not tested.
- EOD history before 2006–2007: hidden by the 5,000-row cap.
- A BSE-only company: the probe picked `JPL.BO`, which is a new listing (2026-10-28), not a BSE-only one. The test is invalid.
- BSE price history for a dual-listed name: not run, because ISIN search does not return the `.BO` symbol. `3IINFOTECH.BO` did return 2005–2024 history, so BSE history exists for at least that name.
- Indian delisted and symbol-change depth: only the first page was read.
- Intraday 5-minute and hourly depth: only the last week was requested.
- `economic-indicators`, India VIX: wrong parameter or symbol.
- The actual rate limit and the actual bandwidth accounting.
- Licence terms for anything beyond personal research.

## 8. What this changes in the first assessment

| First assessment said | Evidence now says |
|---|---|
| Indian fundamentals are a valuable new dataset | They exist with 20+ years of depth, but have no publication dates. Usable for research screens today; not usable for backtests without a separate source of announcement dates |
| FMP splits could validate the inferred NSE ledger | Confirmed on 4 of 4 events. Bonus issues appear as splits. Demergers and rights issues do not appear |
| FMP NSE prices are for cross-validation only | Confirmed, and with a caveat: the "non-split-adjusted" series is not raw where a demerger or rights issue occurred |
| Indian intraday unknown | 1-minute exists for about the last year or more, not five years back |
| FMP could fill gaps | It exposed gaps in our own lake: about 25 weekdays in Aug–Oct 2019, weekend special sessions, and non-EQ-series periods |
| 13F, insider, ESG, news, as-reported are US-only | Confirmed for the tested Indian names |
| US data is the strongest fit | Confirmed: 40 years of statements with filing dates, splits, dividends, S&P 500 changes from 1957, transcripts, 1-minute bars ten years back |

## 9. Acceptance criteria from the plan

| Criterion | Status |
|---|---|
| Every endpoint classified for India and the US, or a reason given | Met, except WebSocket (skipped) and the items in section 7 |
| No endpoint called available for India without a saved non-empty response | Met |
| All five cross-checks have a result | Met: NSE closes 6 of 7 pass, US closes 4 of 5 pass, corporate actions 4 of 4, holidays agree, date differences listed |
| Totals within guardrails | Met |
| Key-string scan returns zero | Met |
| No repository changes outside `docs/fmp/` and the probe script | Met |

## 10. Follow-up results (story E05-S1, 2026-12-21)

Run through the operator command as a verification pull: `fmp_ingest.py fetch --trial E05-S1 --catalog docs/fmp/evidence/E05-S1-trials.toml`.

| | |
|---|---|
| Responses | `backtest-data/quarantine/fmp-trials/E05-S1/` (apart from real ingests; not promotable) |
| What was tried | `docs/fmp/evidence/E05-S1-trials.toml` (hypotheses named `t_*`) and `E05-S1-bse-candidates.txt` |
| Computed results | `docs/fmp/evidence/E05-S1-results.json`, produced offline by `E05-S1-analysis.py` |
| Spend | 294 calls, 12.0 MB decoded, 1.7 MB on the wire. Budget was 700 calls and 150 MB |
| Checks | No 429. Trial ingests validate PASS. Key-string scan over every file written: 0 matches |

### 10.1 Results per open item

| Item from section 7 | Result | Evidence |
|---|---|---|
| EOD history before 2006–2007 | **Exists.** Asking for an earlier window returns earlier rows: IBM back to 1962-01-02 (11,328 rows before 2007), RELIANCE.NS to 1994-11-03, INFY.NS to 1996-01-01. The 5,000-row cap was hiding it | `dataset=eod_full` |
| A BSE-only company | **Found, and common.** Of 40 `.BO` symbols sampled from the 2,399 that have no same-ticker `.NS` symbol, 33 are BSE-only on two tests: the ISIN is absent from our NSE equity master, and FMP's ISIN search returns only `.BO` symbols for it. Of the other 7, 3 are NSE-listed under a different ticker and 4 are ETFs or funds. All 40 profiles carry an ISIN | `dataset=profile`, `dataset=search_isin` |
| Price history for a BSE-only name | **Exists, depth varies.** `BHILSPIN.BO` 2002-01-07 to today (6,168 rows); `RAMGOPOLY.BO` only from 2018-01-01 (1,846 rows) | `dataset=eod_full` |
| BSE price history for a dual-listed name | **Exists, deeper than NSE.** `RELIANCE.BO` 1990-01-01 to today (8,871 rows), against 1994-11-03 for `RELIANCE.NS` | `dataset=eod_full` |
| Delisted list depth | **Paged to the end: 17,455 rows in 175 pages.** `limit` above 100 is ignored. 95.8% of rows are dated 2020 or later (2000s: 19 rows, 2010s: 719). 232 rows repeat a (symbol, date) pair. Some dates are in the future; one is 1970-01-01. **Indian rows: 535** (NSE 296, BSE 239), dated 2016-03-23 to 2026-12-08 | `dataset=delisted_companies` |
| Symbol-change depth | **One call returns it all: 5,704 rows** with `limit=20000` (the default is 100). Dates 1998-01-02 to 2026-12-16, plus one 1969-12-31 placeholder. **Indian rows: 26, all from 2026-02-26 onwards** | `dataset=t_symbol_change_limit` |
| Intraday 5-minute and hourly depth | **India: at least three years, less than five.** `RELIANCE.NS` has bars in December 2025 and December 2023, none in December 2021, 2016, 2010 or 2005. **US: at least 21 years.** `AAPL` has bars in every one of those weeks back to December 2005 | `dataset=t_intraday_5min`, `t_intraday_1hour` |
| `economic-indicators` | **The parameter was right; a date range is required, and each call returns one calendar year.** `name=GDP` with 2000-to-2026 returned 2026 only; with `to=2010-12-31` it returned 2010; with `to=1990-12-31`, 1990. So history exists back to at least 1990, at one call per indicator per year. US indicators only | `dataset=t_economic_indicators_*` |
| India VIX | **Not available by any route tried.** Not in the index list; name search "India VIX" and symbol search "INDIAVIX" return nothing; `^INDIAVIX` returns no bars; none of the 50 results for "VIX" is Indian | `dataset=t_search_*`, `eod_full` |
| The actual rate limit | **Not tested, on purpose.** Finding it means sending requests until FMP throttles the key. We pace at 5 requests per second against a published 3,000 per minute; 294 more calls at that pace saw no 429 | usage ledger |
| The actual bandwidth accounting | **Cannot be read from the API** (no usage headers). Only the operator can compare FMP's account dashboard with our ledger. Our figures since 2026-12-21: ledger 12.0 MB decoded and 1.8 MB on the wire, plus the first probe's 125 MB decoded and 62 MB on the wire, which predates the ledger | `governance/providers/fmp-usage.jsonl` |
| WebSocket | Not tested (deferred, E05-S3) | — |
| Licence terms | Not a test; the operator reads them (E04-S1) | — |

### 10.2 What this changes

| Topic | Before | Now |
|---|---|---|
| Lower bound for daily history | The catalog walked back to 1980 | 1950. A 1980 bound would have silently dropped IBM's 1962–1979 rows |
| Symbol-change list | Declared incomplete at 100 rows | One request with `limit=20000`; a response of 20,000 rows would be flagged incomplete |
| Delisted list | Depth unknown | About 175 requests for the whole list. It must be de-duplicated, and its dates need care |
| Survivorship | Hoped the delisted list would give historical dead companies | **It mostly covers 2020 onwards.** For the US it has 4,495 NASDAQ, 1,650 NYSE and 713 AMEX rows, but few before 2020. It cannot, alone, make a pre-2020 universe free of survivorship bias |
| Indian dead and renamed symbols | Hoped FMP could map them | **It cannot.** Our lake has 727 NSE symbols that stopped trading between 2016 and 2025 (doc `evidence/E08-S1-…`); FMP lists 296 NSE delistings over a similar period and no Indian rename before February 2026. NSE's own symbol-change file is still needed |
| BSE coverage | One invalid test | FMP covers BSE-only companies with ISINs and prices. An estimated 1,980 of the 2,399 candidates are BSE-only (33 of 40 sampled; a sample, not a count) |
| `ipoDate` in profiles | Assumed usable as a listing date | Not reliable for BSE names: 9 of the 33 BSE-only profiles show 2024-12-30, and one is blank |
| Indian intraday history | 1-minute: about a year | 5-minute and hourly: between three and five years. Zerodha stays the Indian intraday source |
| India VIX | Unknown | Not on FMP. Zerodha stays the source |
| ISIN search | "Returns the NSE listing only" | True for dual-listed companies. For a company with no NSE listing it returns the `.BO` symbol |

The verified parameters and depths are recorded in the real catalog (`services/backtesting/providers/fmp/catalog.toml`, `evidence` fields marked E05-S1).

### 10.3 Still open

- WebSocket (E05-S3) and licence terms (E04-S1).
- Whether FMP counts wire or decoded bytes against the bandwidth allowance: needs the operator's dashboard figure.
- The exact start of Indian 5-minute history (somewhere between December 2021 and December 2023).
- How deep BSE-only price history is in general: two names were checked.
- `profile-bulk` behaviour past part 0: **resolved in the Wave 1 fetch (2026-12-21).** Parts 0–3 hold 96,779 rows in all, each about 24,200; the last part is not shorter. Part 4 answers HTTP 400 "Query Error: Invalid or missing query parameter - part". The catalog declares that status as the end of this one list (`end_of_list_status = 400`); everywhere else a 400 is still a failure.

