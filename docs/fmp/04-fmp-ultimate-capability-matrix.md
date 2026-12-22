# 04 — FMP Ultimate Capability Matrix

Status: 2026-12-21. Combines two kinds of evidence, kept apart in every table:

- **Probe** — observed in our run of 2026-12-21 (`05-fmp-api-verification-results.md`). This is the stronger evidence.
- **Docs** — from FMP's own pages as returned by web search. FMP's site refused automated page reads (HTTP 403), so I saw snippets, not full pages, and some pages contradict each other.

Anything in neither column is marked unverified.

## 1. Subscription terms

| Item | Value | Basis |
|---|---|---|
| Rate limit | 3,000 calls per minute (pricing page carries an unexplained asterisk) | Docs. Not tested |
| Bandwidth | 150 GB over a trailing 30 days; not a monthly reset | Docs. Not tested |
| Over-limit behaviour | HTTP 429; no permanent block | Docs. Not seen in the probe |
| Coverage | "Global" on Ultimate | Docs; probe confirms Indian and US access with no entitlement refusal on 100+ endpoints |
| Bulk and batch | Included | Probe: three bulk endpoints returned data |
| WebSocket | Listed as included; access is by "entitlements" to clusters | Docs. Not tested |
| History | "Up to 30 years" | Probe: US statements reach 1985; EOD depth hidden by a 5,000-row cap |
| List price | $139 per month, or $99 per month billed annually | Docs. Our actual billing was not verified |
| Usage visibility | No rate or quota headers on responses | Probe. Usage must be tracked on our side or read from FMP's dashboard |
| Licence | Display and redistribution are described as an Enterprise feature | Docs snippet only. **The actual terms were not read.** Treat anything beyond personal research as unverified |
| Stated delay for NSE and BSE | 15 minutes | Probe (`available-exchanges`) |
| Refresh timing | Contradictory: bulk "daily" on one page, "every 6–8 hours" on another; EOD "real time after close" and "every hour" | Docs |

## 2. Endpoint groups

API base `https://financialmodelingprep.com/stable/`. Key accepted in an `apikey` header (probe).

### A. Prices and trading data

| Dataset | Endpoint | US | NSE | BSE | Depth | Bulk | Notes |
|---|---|---|---|---|---|---|---|
| EOD, split-adjusted | `historical-price-eod/full` | Yes | Yes | Yes (one name tested) | Capped at 5,000 rows per call; earlier history unverified | `eod-bulk` by date | Two-decimal rounding |
| EOD, unadjusted | `historical-price-eod/non-split-adjusted` | Yes | Yes, with a caveat | Yes | Same cap | — | Not raw where a demerger or rights issue occurred |
| EOD, dividend-adjusted | `historical-price-eod/dividend-adjusted` | Yes | Yes | Unverified | Same cap | — | |
| Intraday 5 min, 1 hour | `historical-chart/5min`, `1hour` | Yes | Yes | Unverified | Only the last week tested | — | Exchange-local timestamps, no timezone marker |
| Intraday 1 min | `historical-chart/1min` | Yes, 10+ years | Yes, about 1 year; none at 5 years | Unverified | See left | — | One session per request |
| Other intervals (15 min, 30 min, 4 hour) | `historical-chart/…` | Unverified | Unverified | Unverified | — | — | Documented; not probed |
| Quotes | `quote`, `batch-quote` | Yes | Yes | Unverified | — | — | |
| Exchange-wide quotes | `batch-exchange-quote` | Unverified | Yes, 3,017 rows | Yes, 4,488 rows | — | — | |
| Price change | `stock-price-change` | Yes | Yes | Unverified | — | — | |
| After-market trades and quotes | `aftermarket-trade`, `aftermarket-quote` | Yes | No data | Unverified | — | — | |
| Market depth / order book | — | Not found in any FMP material | — | — | — | — | Assume not offered |
| Indices | `index-list`, EOD endpoints | Yes | `^NSEI`, `^NSEBANK` | `^BSESN` | `^NSEI` from 2007 | — | No India VIX. No NIFTY constituents |
| Forex, commodities | EOD endpoints | — | USDINR present | — | Capped at 5,000 rows | — | |
| Crypto | Documented | Unverified | — | — | — | — | Not relevant here |

### B. Company and reference

| Dataset | Endpoint | US | India | Notes |
|---|---|---|---|---|
| Profile | `profile`, `profile-bulk` | Yes | Yes | ISIN, sector, industry, currency, IPO date. `cik` null for India |
| Identifier search | `search-isin`, `search-symbol`, `search-name` | Yes | Yes | ISIN search returns the NSE listing only |
| Symbol lists | `stock-list`, `financial-statement-symbol-list` | Yes | 3,020 NSE, 4,499 BSE | |
| Exchanges, countries | `available-exchanges`, `available-countries` | Yes | Yes | Gives the symbol suffix and stated delay per exchange |
| Peers, market cap, float, executives | `stock-peers`, `market-capitalization`, `shares-float`, `key-executives` | Yes | Yes | Float source for RELIANCE is cited as NSE filings |
| Historical market cap | `historical-market-capitalization` | Yes | Yes | Depth unverified |
| Delisted companies | `delisted-companies` | Yes | Some entries | Paged, 100 per page; depth for India unverified |
| Symbol changes | `symbol-change` | Yes | None on the first page | Unverified for India |
| Market hours, holidays | `exchange-market-hours`, `holidays-by-exchange` | Yes | Yes | Holidays cover about one year only |
| ETF and fund reference | `etf/info`, `etf/holdings`, `etf/sector-weightings` | Yes | Yes (NIFTYBEES) | |
| Screener | `company-screener` | Unverified | Yes | |

### C. Financial statements and fundamentals

| Dataset | Endpoint | US | India | Notes |
|---|---|---|---|---|
| Income, balance sheet, cash flow (annual, quarterly) | `income-statement`, `balance-sheet-statement`, `cash-flow-statement` | 37–42 years, real filing dates | 21–28 years annual; quarterly from 1999–2013 | Indian `filingDate` equals the period end. Reported currency INR. Normalised to FMP's schema |
| TTM | `…-ttm` | Yes | Yes | |
| As reported | `income-statement-as-reported`, `financial-statement-full-as-reported` | From 2009 | No data | |
| Growth, key metrics, ratios, enterprise value, owner earnings, scores | `income-statement-growth`, `key-metrics`, `ratios`, `enterprise-values`, `owner-earnings`, `financial-scores` and TTM variants | Yes | Yes | Derived by FMP from the statements, so they inherit the Indian date problem |
| Revenue segmentation | `revenue-product-segmentation`, `revenue-geographic-segmentation` | From 2010 | No data | |
| Report dates and documents | `financial-reports-dates`, `financial-reports-json` | Yes | No data | |
| Statement bulk | `income-statement-bulk` (and, by FMP's naming, balance sheet and cash flow equivalents) | Yes | 2,251 NSE and 3,862 BSE rows for FY2025 | About 18 MB per year-and-period, uncompressed. Only the income statement bulk was probed |
| Accounting standard, restatements | — | Unverified | Unverified | No field identifies the standard. FMP's own articles say standard statements can be replaced by restated values |

### D. Corporate actions

| Dataset | Endpoint | US | India | Notes |
|---|---|---|---|---|
| Splits and bonus issues | `splits` | Yes, to the 1960s | Yes, to 1997 | 4 of 4 of our ledger events matched |
| Dividends | `dividends` | Yes | Yes, to 1996 | |
| Demergers, rights issues | — | Unverified | Not exposed | Their effect appears inside the "non-split-adjusted" price series |
| Earnings dates | `earnings`, `earnings-calendar` | From 1985 | Mostly from 2022 | |
| Calendars | `splits-calendar`, `dividends-calendar`, `ipos-calendar` | Yes | Splits yes; dividends and IPOs none in a 30-day window | |
| Delisted, symbol changes | See section B | | | |

### E. Ownership and investment activity

| Dataset | Endpoint | US | India |
|---|---|---|---|
| 13F institutional ownership | `institutional-ownership/…` | Yes | US filers' holdings only; not Indian shareholding |
| Insider trades | `insider-trading/search` | Yes | No data |
| ETF holdings | `etf/holdings` | Yes | Yes |
| Mutual fund holdings, historical ownership, position changes | Documented | Unverified | Unverified |

13F and insider data are US regulatory filings by nature.

### F. News, sentiment, research

| Dataset | Endpoint | US | India |
|---|---|---|---|
| Company news, press releases | `news/stock`, `news/press-releases` | Yes | No data |
| General news | `news/general-latest` | Yes | — |
| News sentiment | — | Unverified | Unverified |
| Earnings call transcripts | `earning-call-transcript` | From 2005 | INFY yes (78), RELIANCE none |
| Analyst estimates | `analyst-estimates` | Yes | Yes |
| Analyst grades | `grades` | Yes | Partial and stale (INFY to 2023) |
| Price targets | `price-target-consensus` | Yes | No data |
| FMP rating | `ratings-snapshot` | Yes | Yes |
| ESG | `esg-disclosures`, `esg-ratings` | Yes | No data |
| Economic calendar | `economic-calendar` | Yes | Indian events present |
| Economic indicators, treasury rates | `economic-indicators`, `treasury-rates` | Treasury yes; indicators unverified | — |
| Index constituents | `sp500-constituent`, `historical-sp500-constituent` | S&P 500 changes from 1957 | None |

### G. Streaming

Not tested. FMP documents WebSocket streams for stocks, crypto and forex, gated by entitlement. Given the 15-minute stated delay for Indian exchanges, FMP is not a candidate to replace Zerodha for Indian real-time data, and nothing in this project depends on FMP streaming.

## 3. Reading the matrix

- **Strong for the US:** long, dated fundamentals; corporate actions; index membership history; transcripts; ownership; deep intraday.
- **Useful for India:** identifiers and classification, splits and dividends, daily prices for cross-checking, ETF holdings, analyst estimates, exchange-wide quotes.
- **Weak or absent for India:** publication dates on fundamentals, as-reported data, news, insider and shareholding data, ESG, price targets, demergers, long intraday history, index constituents.
