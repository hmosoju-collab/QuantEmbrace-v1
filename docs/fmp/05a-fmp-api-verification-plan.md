# FMP Ultimate — API Verification Plan

Status: PROPOSED — awaiting operator approval. Nothing in this plan has been run against FMP.
Probe script: `scripts/backtest/probe_fmp_api.py` (written for review; `--dry-run` and `--self-test` are offline).
Created: 2026-12-21. Results will be written to `docs/fmp/05-fmp-api-verification-results.md`.

## 1. Purpose

Replace assumptions about our FMP Ultimate subscription with observed evidence, before any architecture is approved or any ingestion is built. The probe answers four questions:

1. Which endpoints does our key actually have access to?
2. Which of them return real data for NSE and BSE symbols, and how deep?
3. Does FMP agree with the data we already trust (Bhavcopy closes, our corporate-action ledger)?
4. What do the responses cost in calls, bytes and time?

It is a small, read-only probe. It is not a backfill.

## 2. Guardrails

| Rule | Value |
|---|---|
| Total calls | 450 at most (hard stop); the script's dry run plans an upper bound of 423 |
| Total bytes received | 300 MB at most (hard stop); 0.2% of the published 150 GB trailing-30-day allowance |
| Pace | 2 requests per second, single thread |
| Date windows | Price history: one full-history call per symbol per series, otherwise 30-day windows. Intraday: 5 trading days at most |
| Bulk endpoints | One call each, response streamed, aborted at 100 MB |
| Retries | One retry on 5xx or timeout after 5 s. No retry on 4xx. Stop the run on the first 429 |
| Writes | Only under `backtest-data/raw/fmp_probe/`. Nothing under `lake/`, `lake_v2/`, `raw/bhavcopy/` or `reference/` is written or modified |
| Trading systems | No broker, no paper or live state, no AWS |

The run stops and reports if any hard stop is hit. It never raises its own limits.

## 3. Credential handling

- The key is read from `.env` as `FMP_PROVIDER_API_KEY` (present; `.env` is gitignored).
- It is loaded in-process. It is never passed on a command line, never printed, never logged.
- Step 0 checks whether FMP accepts the key in an `apikey` request header. If it does, the header is used for every call. If only the query parameter works, saved URLs have the parameter stripped before they are written anywhere.
- If FMP echoes the key back inside a response body, it is replaced before the body is saved and the manifest flags it.
- After the run, the output directory is searched for the key string. The check reports a match count only and must be zero.
- The key is sent to `financialmodelingprep.com` hosts and nowhere else.

## 4. Test symbols

Indian symbols are resolved through FMP's ISIN search, using ISINs from our own `backtest-data/reference/symbol_map/equity_l.csv`. No suffix is assumed. Whatever symbol FMP returns is the one tested, and the mapping is recorded.

### India

| Role | Our symbol | ISIN | Why |
|---|---|---|---|
| Large-cap | RELIANCE | INE002A01018 | Listed 1995; ledger shows a 1:1 event on 2024-10-28 |
| Long reporting history | INFY | INE009A01021 | Listed 1995; also has a US ADR, which tests symbol ambiguity |
| Long reporting history | TCS | INE467B01029 | Listed 2004 |
| Mid-cap with corporate action | PERSISTENT | INE262H01021 | Ledger event 2024-03-28, ratio 0.5 |
| Mid-cap with corporate action | COFORGE | INE591G01025 | Ledger event 2025-06-04, ratio 0.2 |
| Large-cap with corporate action | HDFCBANK | INE040A01034 | Ledger event 2025-08-26, ratio 0.5 |
| Small-cap | 20MICRONS | INE144J01027 | Listed 2008 |
| BSE listing of an NSE name | RELIANCE on BSE | INE002A01018 | Same ISIN; tests whether FMP returns a separate BSE symbol |
| BSE-only company | Chosen at run time | — | First company in FMP's BSE symbol list whose ISIN is absent from `equity_l.csv` |
| Delisted or renamed | Chosen at run time | — | One lake symbol that is absent from `equity_l.csv` |
| Index | NIFTY 50, India VIX | — | Resolved through FMP's index list |

### United States

| Role | Symbol | Why |
|---|---|---|
| Large-cap, technology | AAPL | Splits in 2014 and 2020 |
| Technology | MSFT | |
| Financial | JPM | Bank statement layout |
| ETF | SPY | Our lake reference symbol |
| Long history | IBM | Tests the "30 years" claim |
| Symbol change | META | Formerly FB |
| Delisted | Chosen at run time | First entry returned by the delisted-companies endpoint |

## 5. Endpoint inventory to test

Base URL `https://financialmodelingprep.com/stable/`. Paths below are from FMP's documentation as recalled and from search snippets; I could not read the docs pages directly. A 404 therefore means "path is wrong", not "no entitlement", and is recorded as NOT YET VERIFIED.

"IN" means the Indian symbols in section 4, "US" the US ones.

### Step 0 — access and reference (up to 62 calls, typically about 35)

| Endpoint | Symbols | What to establish |
|---|---|---|
| `profile` with header auth, then query auth | AAPL | Which auth style works |
| `search-isin` | All Indian ISINs | FMP symbol format for NSE and BSE; number of listings per ISIN |
| `search-symbol`, `search-name` | RELIANCE, INFY | Ambiguity between NSE, BSE and ADR |
| `available-exchanges`, `available-countries` | — | Exact exchange codes for NSE and BSE |
| `stock-list`, `financial-statement-symbol-list` | — | Count of Indian symbols; count with statements |
| `delisted-companies`, `symbol-change` | — | Whether any Indian entries exist |
| `exchange-market-hours`, `holidays-by-exchange` | NSE, BSE, NYSE | Compare NSE holidays with `governance/calendars/nse-session-v1.json` |

### Step 1 — prices (90 calls)

| Endpoint | Symbols | What to establish |
|---|---|---|
| `historical-price-eod/full` | IN, US | First date, last date, row count, fields |
| `historical-price-eod/non-split-adjusted` | IN, US | Whether it matches Bhavcopy closes |
| `historical-price-eod/dividend-adjusted` | IN, US | Adjustment convention |
| `historical-chart/1min`, `5min`, `1hour` | RELIANCE, 20MICRONS, AAPL, SPY | Whether Indian intraday exists; timestamp timezone |
| `historical-chart/1min`, three-day windows 1, 5 and 10 years back | RELIANCE, AAPL | Intraday depth |
| `quote`, `batch-quote` | IN, US | Delay against wall clock; currency |
| `batch-exchange-quote` | NSE, BSE | Whether exchange-wide quotes work for India; response size |
| `stock-price-change`, `aftermarket-trade`, `aftermarket-quote` | RELIANCE, AAPL | India availability |
| Index, forex, commodity history | NIFTY 50, India VIX, USDINR, gold | Availability and depth |

### Step 2 — company and fundamentals (143 calls)

| Endpoint | Symbols | What to establish |
|---|---|---|
| `profile` | IN, US | Field completeness for India; ISIN present; sector and industry populated |
| `stock-peers`, `market-capitalization`, `historical-market-capitalization`, `shares-float`, `key-executives` | RELIANCE, 20MICRONS, AAPL, JPM | Availability for India |
| `income-statement`, `balance-sheet-statement`, `cash-flow-statement`, annual | IN, US companies | Number of periods, earliest period, reported currency, null rate |
| The same three, quarterly | RELIANCE, INFY, 20MICRONS, AAPL, JPM, IBM | Quarterly depth |
| The same three with `-ttm` | RELIANCE, AAPL | Availability |
| `income-statement-as-reported`, `financial-statement-full-as-reported` | RELIANCE, INFY, AAPL, JPM | Whether as-reported exists outside the US |
| `key-metrics`, `ratios`, both with `-ttm`, `financial-scores`, `owner-earnings`, `enterprise-values`, `income-statement-growth` | RELIANCE, 20MICRONS, AAPL, JPM | Availability and null rate |
| `revenue-product-segmentation`, `revenue-geographic-segmentation` | RELIANCE, AAPL | India availability |
| `financial-reports-dates`, `financial-reports-json` | RELIANCE, AAPL | India availability |

Point-in-time checks on every statement response:

- Are `filingDate` and `acceptedDate` present?
- For Indian companies, is `filingDate` a plausible publication date, or does it simply equal the period end? A filing date equal to period end is recorded as "no usable publication date".
- Is `acceptedDate` timezone-qualified?

### Step 3 — corporate actions and calendars (43 calls)

| Endpoint | Symbols | What to establish |
|---|---|---|
| `splits`, `dividends` | IN, US | Whether the four ledger events in section 4 appear, with date and ratio |
| `earnings` | IN, US | History depth; whether announcement dates exist for India |
| `splits-calendar`, `dividends-calendar`, `earnings-calendar`, `ipos-calendar` | 30-day window | Share of rows that are Indian |

### Step 4 — ownership, research and alternative data (about 42 calls)

These are expected to be US-only or thin for India. The probe confirms it instead of assuming it.

| Endpoint | Symbols |
|---|---|
| `institutional-ownership/symbol-positions-summary`, `insider-trading/search` | RELIANCE, AAPL |
| `etf/holdings`, `etf/info`, `etf/sector-weightings` | SPY, one Indian ETF resolved at run time |
| `news/stock`, `news/press-releases`, `news/general-latest` | RELIANCE, AAPL |
| `earning-call-transcript`, `earning-call-transcript-dates` | INFY, RELIANCE, AAPL |
| `analyst-estimates`, `grades`, `price-target-consensus`, `ratings-snapshot` | RELIANCE, INFY, AAPL |
| `esg-disclosures`, `esg-ratings` | RELIANCE, AAPL |
| `economic-calendar`, `economic-indicators`, `treasury-rates` | 30-day window; check for Indian events |
| `sp500-constituent`, `historical-sp500-constituent`, `index-list` | Check whether any NIFTY constituent data exists |

### Step 5 — bulk (3 calls, run last so a budget stop cannot starve the other steps)

| Endpoint | Parameters | What to establish |
|---|---|---|
| `eod-bulk` | One recent NSE session date | Response size; count of Indian rows; format (CSV or JSON) |
| `profile-bulk` | `part=0` | Response size; number of parts implied |
| `income-statement-bulk` | Latest full year, annual | Response size; count of Indian rows |

### Step 6 — WebSocket (2 short sessions) — SKIPPED by operator decision, 2026-12-21

Not implemented in the probe script. WebSocket coverage stays NOT YET VERIFIED.

| Session | When | Subscribe | What to establish |
|---|---|---|---|
| US | During NYSE hours, 60 seconds | AAPL | Login succeeds; message types; timestamp and delay |
| India | During NSE hours, 60 seconds | RELIANCE in FMP's symbol format | Whether any message arrives at all |

A successful login with no Indian messages is recorded as NO DATA, not as coverage.

### Step 7 — rate-limit observation (40 calls)

- Record every rate-limit or usage header FMP returns on normal calls.
- One burst of 40 `quote` calls for AAPL in about 10 seconds, well below the published 3,000 per minute. Record latency and whether any call is throttled.
- Do not try to provoke a 429.

## 6. Cross-checks against our own data

These need a handful of lake files read, which means downloading those specific files back from iCloud (per file, a few MB in total). No lake file is modified.

| Check | Our side | FMP side | Pass rule |
|---|---|---|---|
| NSE close agreement | Corrected-lake closes for the seven Indian symbols, 2019-08-23 to 2026-09-30 | `non-split-adjusted` closes | At least 99% of common dates within 0.1% |
| NSE date agreement | Corrected-lake session dates | FMP bar dates | Report dates present on one side only; FMP bars on our confirmed holidays count against FMP |
| Corporate actions | Four ledger events (RELIANCE, PERSISTENT, COFORGE, HDFCBANK) | `splits` | Same ex-date and ratio |
| US close agreement | Lake US closes for AAPL, MSFT, JPM, SPY, IBM (split-adjusted) | `historical-price-eod/full` | At least 99% of common dates within 0.1% |
| NSE holidays | `nse-session-v1.json` | `holidays-by-exchange` | Report disagreements |

These rules are fixed now, before any FMP data is seen.

## 7. What is recorded per call

One line per call in `backtest-data/raw/fmp_probe/ingest=<UTC stamp>/_manifest.jsonl`:

- Endpoint path and parameters, with the key removed.
- HTTP status, elapsed time, bytes received, SHA-256 of the body.
- Top-level shape, record count, field names, and per-field null rate.
- First and last date in the response, where there is a date field.
- Currency and exchange fields, where present.
- Classification (section 8).

The raw body is saved next to it, unmodified. Bulk responses are saved up to the abort limit.

## 8. Classification rules

| Class | Rule |
|---|---|
| 1. CONFIRMED WORKING | HTTP 200, non-empty, rows belong to the requested symbol, and depth is at least what the endpoint claims for that symbol. The script assigns this class provisionally; the depth judgement is made by a reviewer when the results document is written |
| 2. WORKING WITH RESTRICTIONS | HTTP 200 and non-empty, but truncated history, missing key fields, more than 50% nulls in core fields, or data only for some of the tested symbols |
| 3. NO DATA FOR TESTED SYMBOL | HTTP 200 with an empty list, empty object, or all-null rows |
| 4. INACCESSIBLE UNDER ENTITLEMENT | HTTP 401, 402 or 403, or a 200 whose body is an error message about plan or subscription |
| 5. NOT YET VERIFIED | HTTP 404, timeout, 5xx after retry, or not run |

Two rules that override the table:

- An HTTP 200 with an empty body is never coverage.
- A 200 body is always inspected for an error-message object before it is classified.

Each endpoint is classified separately for India and for the US.

## 9. Deliverable

`docs/fmp/05-fmp-api-verification-results.md`, containing:

1. Symbol-format findings: how FMP names NSE, BSE and index symbols, with the ISIN mapping table.
2. The endpoint matrix: one row per endpoint, India class and US class, depth, row count, response size.
3. Cross-check results against section 6, pass or fail per rule.
4. Point-in-time findings: which statement endpoints carry a usable publication date, per market.
5. Observed limits: auth style, rate-limit headers, burst behaviour, bulk response sizes.
6. Totals: calls made, bytes received, run duration.
7. Open questions that the probe could not settle.

No billing or account details go into the document.

## 10. Follow-up check (not part of this run)

To learn whether FMP revises history silently, re-pull the statements for RELIANCE and AAPL about 30 days after this run and compare with the saved raw responses. This is about 12 calls.

## 11. Acceptance criteria

- Every endpoint in section 5 has a class for India and a class for the US, or an explicit reason it was not run.
- No endpoint is described as available for India without a saved non-empty response.
- All five cross-checks in section 6 have a pass or fail result.
- Totals are within the section 2 guardrails.
- The key-string search of the output directory returns zero matches.
- `git status` shows no changes outside `docs/fmp/`.

## 12. Decisions needed before the run

1. ~~Who writes the probe script~~ — decided: Claude wrote it, operator reviews.
2. ~~WebSocket sessions~~ — decided: skipped.
3. Who runs `probe` after the review.
4. Whether the per-file iCloud download for the section 6 cross-checks is acceptable.
