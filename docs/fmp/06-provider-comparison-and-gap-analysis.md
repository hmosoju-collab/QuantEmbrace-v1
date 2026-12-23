# 06 — Provider Comparison and Gap Analysis

Status: 2026-12-21. Based on the inventory (02) and the probe (05).

FMP role per dataset: NEW DATA · GAP FILL · CROSS VALIDATION · ENRICHMENT · REPLACEMENT CANDIDATE · NOT REQUIRED · NOT AVAILABLE.

## 1. Comparison matrix

| Dataset | Existing provider | Existing coverage | FMP endpoint | FMP India | FMP US | Depth seen | Value added | Recommendation |
|---|---|---|---|---|---|---|---|---|
| NSE daily OHLCV | NSE Bhavcopy | 3,437–3,710 symbols, 2016–2026, with delivery data | `historical-price-eod/non-split-adjusted`, `eod-bulk` | Yes | — | 2006+ per call | Independent check; evidence for missing sessions | **CROSS VALIDATION.** Never overwrite. Do not backfill |
| NSE missing sessions (Aug–Oct 2019, special sessions) | None (gap) | 64 uncertain calendar dates | Same | Yes | — | — | Corroborates that a date was a session | **GAP FILL of the calendar only.** Fetch the missing Bhavcopy files from NSE; use FMP as the second witness, not as the data |
| NSE intraday | Zerodha | 46 symbols, about 3 years | `historical-chart/*` | About 1 year of 1-minute | — | Short | Little | **NOT REQUIRED** |
| NSE real-time | Zerodha WebSocket | Live | WebSocket (untested), 15-minute stated delay | Unlikely | — | — | None | **NOT REQUIRED.** Zerodha stays primary |
| NSE indices | Zerodha | NIFTY50, INDIAVIX | `^NSEI`, `^NSEBANK`, `^BSESN` | Yes, no VIX | — | 2007+ | Two more index series | **ENRICHMENT**, low priority |
| NIFTY constituents history | None | — | None found | No | — | — | — | **NOT AVAILABLE** |
| NSE F&O | NSE F&O Bhavcopy | 760 days | None | No | — | — | — | **NOT AVAILABLE** |
| ISIN on price rows | NSE master (current only) | 2,392 symbols | `profile`, `profile-bulk` | Yes | Yes | Current | Fills the null `isin`; adds BSE cross-listing | **ENRICHMENT**, high priority. NSE master stays primary; FMP fills what it lacks |
| Sector and industry | None | — | `profile` | Yes | Yes | Current only | Sector-neutral studies | **NEW DATA** (current classification; not point-in-time) |
| Symbol changes and delistings, India | None | — | `symbol-change`, `delisted-companies` | Unverified | Yes | Unknown | Possibly large | **Verify first** (one paged read) |
| Indian splits and bonuses | Inferred ledger | 249 events from 2019-08 | `splits` | Yes, 1997+ | — | Long | Independent validation; history before 2019 | **CROSS VALIDATION** then **ENRICHMENT** as a second ledger source |
| Indian dividends | None | — | `dividends` | Yes, 1996+ | — | Long | Total-return series | **NEW DATA** |
| Indian demergers, rights | None | — | None | No | — | — | — | **NOT AVAILABLE** |
| Indian fundamentals | None | — | statements, metrics, ratios, bulk | Yes, no publication date | — | 21–28 years | Screens, AI research context | **NEW DATA, research-only.** Not backtest-eligible until joined to announcement dates (doc 11) |
| Indian results dates | Script only, no data | — | `earnings` | From 2022 | — | Short | Partial publication dates | **ENRICHMENT.** Primary source should be NSE announcements via the existing script |
| Indian estimates | None | — | `analyst-estimates` | Yes | — | Forward-looking | AI research context | **NEW DATA**, low priority |
| Indian news, insider, ESG, price targets, as-reported | None | — | Various | No data | — | — | — | **NOT AVAILABLE** |
| US daily OHLCV | Yahoo and Nasdaq (free) | 97 symbols, 2005+ | `historical-price-eod/*` | — | Yes | 1985+ likely; cap hides it | Licensed source, any symbol, delisted names | **REPLACEMENT CANDIDATE**, in a new lake root, after a validation gate. Two-decimal rounding must be assessed |
| US delisted universe | None | — | `delisted-companies` + EOD | — | Yes | Unknown | Removes survivorship bias | **NEW DATA**, highest priority |
| S&P 500 membership history | None | — | `historical-sp500-constituent` | — | Yes | 1957+ | Point-in-time universe | **NEW DATA**, highest priority |
| US corporate actions | Yahoo event lists | 97 symbols | `splits`, `dividends` | — | Yes | Decades | Wider universe | **NEW DATA** |
| US fundamentals | None | — | statements, as-reported, metrics | — | Yes, dated | ~40 years | Fundamental factors, PEAD, quality | **NEW DATA**, high priority |
| US earnings dates | None | — | `earnings` | — | Yes | 1985+ | Event studies | **NEW DATA** |
| US transcripts, news, press releases | None | — | `earning-call-transcript`, `news/*` | — | Yes | 2005+ | AI research corpus | **NEW DATA**, medium priority, on demand |
| US 13F, insider | None | — | `institutional-ownership/*`, `insider-trading/*` | — | Yes | Unverified | Ownership signals | **NEW DATA**, low priority |
| US intraday | None | — | `historical-chart/1min` | — | Yes, 10+ years | Deep | Large bandwidth cost | **NOT REQUIRED** now. Positional-only programme |
| Macro calendar, treasury rates | None | — | `economic-calendar`, `treasury-rates` | Events yes | Yes | Unverified | Regime features, event filters | **NEW DATA**, low priority |
| ETF holdings | None | — | `etf/holdings` | Yes | Yes | Current only | Look-through exposure | **ENRICHMENT**, low priority |

## 2. Priority ranking

Scored on research value, data quality seen, depth, integration cost and backtesting impact.

| Rank | Dataset | Why |
|---|---|---|
| 1 | Instrument master with ISIN, both markets | Every other dataset joins on it. Fixes existing debt D1 and D2 |
| 2 | US delisted universe and S&P 500 membership history | Removes the known survivorship problem in the US programme |
| 3 | US corporate actions and earnings dates | Small, dated, immediately usable |
| 4 | US fundamentals with filing dates | The only fundamentals that are backtest-eligible today |
| 5 | Indian splits and dividends | Validates and extends the ledger; enables total return |
| 6 | US daily prices for the wider universe | Needed by 2–4; costs the most bandwidth |
| 7 | Indian fundamentals, research-only | Valuable for screens and AI context; blocked for backtests |
| 8 | Transcripts and news, US | On demand for the AI layer |
| 9 | Everything else | Defer |

## 3. Gaps FMP does not close

| Gap | Where to look instead |
|---|---|
| Publication dates for Indian results | NSE corporate announcements (`fetch_earnings_calendar.py` already targets them) |
| NIFTY index membership history | NSE index archives |
| Indian demergers and rights issues | NSE corporate-actions feed |
| Indian shareholding patterns, insider trades | NSE/BSE filings |
| Indian company news | The existing NSE announcements corpus |
| Deep Indian intraday | A licensed Indian vendor, if intraday research is ever reopened |
| The 64 uncertain calendar dates | NSE archives, with FMP as corroboration |

## 4. Risks carried by using FMP

| Risk | Evidence | Mitigation |
|---|---|---|
| Silent revision of history | FMP's own articles; no revision endpoint found | Keep every raw pull; diff on re-pull (doc 11) |
| Adjustment conventions hidden in "unadjusted" prices | RELIANCE 0.923 factor | FMP prices never become the NSE source of truth |
| Occasional wrong bars | RELIANCE bar on a holiday; three missing sessions | Calendar check on every promoted price row |
| Two-decimal rounding | AAPL 2007–2010 | Measure the effect on returns before promoting US prices |
| Row caps truncate silently | 5,000 on EOD, 4,000 on a calendar | The adapter treats "exactly the cap" as incomplete and pages |
| Licence scope | Terms not read | Personal research only until read |
