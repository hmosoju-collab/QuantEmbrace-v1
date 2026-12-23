# 10 — FMP Ingestion Strategy

Status: APPROVED as a strategy by the operator 2026-12-21. No ingestion runs until each wave's own plan is approved.

## 1. Basis for the estimates

Every figure in this document is an estimate. They rest on sizes observed in the probe and on stated assumptions.

| Observation from the probe | Value |
|---|---|
| Daily price response at the 5,000-row cap | about 1.1 MB decoded |
| JSON compression on the wire | about 7:1 |
| Bulk CSV | not compressed |
| `income-statement-bulk`, one year and period, global | 18 MB |
| `profile-bulk`, one part | 32 MB for 24,191 rows |
| `eod-bulk`, one date, global | 1.6 MB |
| Median latency | 0.21 s |

| Assumption | Value | Risk if wrong |
|---|---|---|
| Bandwidth is counted on decoded bytes | Worst case; if FMP counts wire bytes, JSON usage is about one seventh | None; conservative |
| US wave-1 universe | 1,500 symbols: S&P 500 members past and present plus about 100 ETFs | Scales linearly |
| Quarterly statement response | about 250 KB | Not measured directly |
| Pacing | 5 requests per second | Published limit is 50 per second |
| US price history | 40 years, so 2–3 windows per series | Depth before 2007 is unverified |

Allowance: 150 GB per trailing 30 days. Self-imposed ceiling: 50% of it.

## 2. Order of work

```mermaid
flowchart LR
  A[Wave 0<br/>adapter + ledger<br/>no data] --> B[Wave 1<br/>global reference<br/>instrument master]
  B --> C[Wave 2<br/>US corporate actions<br/>earnings dates · S&P membership]
  C --> D[Wave 3<br/>US fundamentals]
  D --> E[Wave 4<br/>US prices, new root<br/>gate decides]
  B --> F[Wave 5<br/>India splits + dividends]
  F --> G[Wave 6<br/>India fundamentals<br/>research-only]
  D --> H[Wave 7<br/>transcripts, news<br/>on demand]
```

Each wave ends with a gate report and stops for approval.

## 3. Plans by area

### 3.1 Global reference data (Wave 1)

| Item | Method | Calls | Decoded size |
|---|---|---|---|
| Symbol lists | `stock-list`, `financial-statement-symbol-list` | 2 | 18 MB |
| Profiles | `profile-bulk`, all parts | about 4 | about 130 MB |
| Exchanges, hours | `available-exchanges`, `exchange-market-hours` | under 10 | negligible |
| Delisted companies | `delisted-companies`, all pages | unknown; capped at 300 pages | under 60 MB |
| Symbol changes | `symbol-change`, all pages | unknown; capped at 300 pages | under 50 MB |
| S&P 500 membership | `sp500-constituent`, `historical-sp500-constituent` | 2 | under 1 MB |

Total: under 650 calls, under 260 MB, a few minutes. Refresh monthly. Output: instrument master and index membership tables.

**Actual, fetched 2026-12-21 into `quarantine/fmp/…/ingest_date=2026-12-21` (story E12-S1): 192 calls, 142.3 MB decoded, all nine datasets validate PASS.**

| Dataset | Calls | Decoded | Rows | Note |
|---|---|---|---|---|
| `stock_list` | 1 | 8.2 MB | 97,150 | |
| `statement_symbol_list` | 1 | 9.9 MB | 69,234 | |
| `profile_bulk` | 6 | 119.9 MB | 96,779 | Four parts of about 24,200 rows; the part after the last answers HTTP 400, declared in the catalog as the end of the list. Not gzip-compressed on the wire. 5,192 rows have no ISIN |
| `available_exchanges` | 1 | 11 KB | 64 | |
| `exchange_market_hours` | 5 | 1 KB | 5 | NSE, BSE, NYSE, NASDAQ, AMEX |
| `delisted_companies` | 175 | 2.9 MB | 17,455 | Mostly 2020 onwards (doc 05 section 10) |
| `symbol_changes` | 1 | 0.8 MB | 5,704 | One call with `limit=20000` |
| `sp500_constituent` | 1 | 0.1 MB | 503 | |
| `sp500_constituent_history` | 1 | 0.5 MB | 1,536 | |

Nothing from this wave is in the lake. Each dataset is `QUARANTINED` (or has no registry entry) until a person approves its gate report.

First deliverable inside this wave: establish how deep the Indian delisted and symbol-change lists go, which the probe left open.

### 3.2 Corporate actions (Waves 2 and 5)

| Scope | Endpoints | Calls | Decoded size |
|---|---|---|---|
| US, 1,500 symbols | `splits`, `dividends`, `earnings` | 4,500 | about 90 MB |
| India, about 2,500 NSE symbols with FMP coverage | `splits`, `dividends` | 5,000 | about 50 MB |

About 30 minutes each at the default pace. Refresh: weekly through `splits-calendar` and `earnings-calendar` (the dividends calendar hit a 4,000-row cap, so dividends refresh per symbol monthly).

India gate before promotion: agreement with the detector ledger on overlapping events at or above a threshold fixed in the story, and a listed set of disagreements.

### 3.3 Financial statements (Waves 3 and 6)

| Scope | Method | Calls | Decoded size |
|---|---|---|---|
| US, 1,500 symbols, 3 statements, annual and quarterly | Per symbol | 9,000 | about 1.4 GB |
| US as-reported, same universe, annual | Per symbol | 1,500 | about 1 GB (JPM's alone was 1.2 MB) |
| India, liquid subset of about 500 symbols, 3 statements, both frequencies | Per symbol | 3,000 | about 300 MB |
| India, whole market, forward capture | Statement bulk, 3 statements × latest 2 periods, each quarter | 6 per quarter | about 110 MB per quarter |

US: about one hour. Refresh weekly for symbols with an earnings date in the past week.

India is ingested as `RESEARCH_ONLY`. The forward bulk capture matters more than the history: it gives each new period a `first_seen_at` from our own clock (doc 11).

### 3.4 US equities prices (Wave 4)

| Item | Method | Calls | Decoded size |
|---|---|---|---|
| Split-adjusted and dividend-adjusted daily, 1,500 symbols, up to 3 windows each | Per symbol, date-windowed | up to 9,000 | up to 9.9 GB |
| Daily increment | `eod-bulk`, one call per session | 1 per day | 1.6 MB per day |

This is the largest job: about 7% of the monthly allowance in the worst case, one to two hours. It runs only after Waves 1–3 show the universe is right.

Gate before the new root is used by anything:

- Agreement with the existing Yahoo-sourced lake on the 97 overlapping symbols under the probe's rule.
- Effect of two-decimal rounding on daily returns, measured and reported.
- No bars on NYSE holidays; no missing sessions above a threshold.
- Delisted names carry data to their delisting date.

### 3.5 India equities prices

No backfill. The NSE Bhavcopy lake is complete enough and is the source of truth.

Optional, cheap, and useful: one `eod-bulk` call per NSE session (1.6 MB) kept in bronze as a standing cross-check. It gives a daily disagreement report and corroborates session dates.

### 3.6 Institutional and ETF holdings

Deferred. When wanted: ETF holdings for the ETFs in the US universe (about 100 calls, under 20 MB, current holdings only). 13F data is US-only and has no consumer today.

### 3.7 News and transcripts (Wave 7)

On demand, per symbol, for the AI research layer. A transcript is about 50 KB. Anything fetched goes through the existing corpus pipeline (`qe.ai corpus ingest`: sanitise, screen, promote or hold) before a model sees it. No bulk transcript download.

### 3.8 Intraday and real-time

Not ingested. The programme is positional. Zerodha remains the Indian intraday and streaming source. US 1-minute history exists on FMP if that changes; at about 390 rows per symbol per day it would dominate the bandwidth budget and needs its own plan.

## 4. Totals for Waves 1–6

| Measure | Estimate |
|---|---|
| Calls | about 33,000 |
| Decoded bytes | about 13 GB (9% of the allowance; under 2 GB if FMP counts wire bytes) |
| Run time | about 3–4 hours in total, spread over separate approved jobs |
| Steady state after backfill | under 1 GB per month |

## 5. Mechanics common to every job

| Requirement | How it is met |
|---|---|
| Initial backfill only for approved datasets | Registry entry must exist and be approved before `fetch` runs at scale |
| Incremental | Each dataset declares its refresh method (section 3) |
| Idempotent | Request-hash files; rerun is a no-op |
| Retry and checkpoint | Doc 09, section 4 |
| Rate-limit awareness | Fixed pace; stop on 429 |
| Bandwidth monitoring | Usage ledger; pre-flight check against the ceiling |
| Bulk and batch use | Bulk where the whole market is wanted (profiles, daily EOD, forward statement capture); per symbol where the universe is small |
| Duplicate detection | Curated tables are keyed; a duplicate key in a build fails validation |
| Schema versioning | `schema_version` per table; the mapping file is versioned with it |
| Quality validation | Gate report per ingest |
| Failed-job recovery | Rerun the same command |
| Lineage | `raw_ref` on every curated row |

## 6. Acceptance criteria

- Each wave's actual calls and bytes are within 1.5× of its plan, or the variance is explained in its report.
- The usage ledger total stays under the ceiling.
- No wave starts before the previous wave's gate report is approved.
- Existing lake snapshots verify unchanged after every wave.
