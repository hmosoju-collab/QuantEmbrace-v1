# E11-S3 / E11-S4 — Indian statements preview, forward capture and the NSE announcement join

Status: built 2026-12-22, awaiting review. Nothing was promoted; no lake file was written. Previews were written to the scratchpad (`/private/tmp/claude-501/s/729070871092/scratchpad/agent-fundamentals/`) with `FmpAdapter`-equivalent curation (`curators_fundamentals.map_dataset`) and read back with the point-in-time loader.

Code: `services/backtesting/providers/fmp/curators_fundamentals.py` (datasets `income_statement_in`, `balance_sheet_statement_in`, `cash_flow_statement_in`, `income_statement_bulk`), `services/backtesting/announcement_dates.py` (E11-S4), `services/backtesting/fundamentals_loader.py` (the join is applied at load time).

## 1. Ingests used

| Dataset | Ingest | Gate | Scope |
|---|---|---|---|
| `income_statement_in` | `quarantine/fmp/dataset=income_statement_in/ingest_date=2026-12-22` | PASS, 1 warning | top 500 `.NS` by market cap × annual, quarter (1,000 responses) |
| `balance_sheet_statement_in` | same date | PASS, 1 warning | same |
| `cash_flow_statement_in` | same date | PASS, 2 warnings | same |

Instrument master: build `b282c18839900634` (resolver from `lake/reference/instruments`).

## 2. Preview results

| Dataset | Rows | Annual | Quarter | Files (symbols × freq) | Unresolved | FIRST_SEEN | ESTIMATED | FILED | Peak RSS | Time |
|---|---|---|---|---|---|---|---|---|---|---|
| income | 29,381 | 8,429 | 20,952 | 932 | 0 | 461 | 28,920 | 0 | 195 MB | 4.8 s |
| balance | 27,859 | 8,424 | 19,435 | 931 | 0 | 461 | 27,398 | 0 | 205 MB | 6.0 s |
| cash flow | 37,886 | 8,408 | 29,478 | 930 | 0 | 404 | 37,482 | 0 | 211 MB | 6.3 s |

- 467 of the 500 symbols returned statements; the other 33 are mostly ETFs (`NIFTYBEES`, `GOLDBEES`, `CPSEETF`, …). Every symbol with data resolved to an instrument.
- No row was dropped as unusable; no duplicate or conflicting rows.
- Every row is `INR`.
- **No row is FILED**, by rule. FMP's filing date differs from the period end on 89 of 29,381 income rows (0.3%), and 43 of those are about seven months **before** the period end — confirming doc 05 §5: the field is not a publication date.
- **FIRST_SEEN** rows are the September 2026 quarter (period end 2026-09-30, first seen 2026-12-22, 83–84 days later, inside the 120-day window). Everything older is ESTIMATED, which no study reads without an opt-in.
- Indian builds are meant to be registered `RESEARCH_ONLY`; the loader refuses them without `OptIn(research_only=True, reason=…)`.

Finding on cash flow: 2,412 quarterly cash-flow rows have a period end of **31 January**, which is not a quarter end for an April–March company (income and balance-sheet quarterly rows are 99.8% on calendar quarter ends). Cash-flow quarterly history also starts much earlier than income (RELIANCE: 2005 against 2013). Indian companies publish cash flow half-yearly, so FMP's quarterly Indian cash flow is at least partly derived. These rows are stored as given; a study should not treat Indian quarterly cash flow as reported data.

## 3. The NSE results-announcement join (E11-S4)

### Source data

There was almost nothing locally (two raw batches from 2026-09-26, 308 records, no results announcements). The existing downloader (`scripts/backtest/download_nse_announcements.py`, no FMP, one request per 31-day window) was run for three bounded spans on 2026-12-22:

| Raw batch | Window | Requests | Records |
|---|---|---|---|
| `ingest=20261222T161924877328Z` | 2026-10-15 … 2026-11-14 | 1 | 18,755 |
| `ingest=20261222T162001635128Z` | 2026-07-01 … 2026-10-14 | 4 | 61,195 |
| `ingest=20261222T164226960984Z` | 2019-07-15 … 2019-08-14 (history check) | 1 | 11,356 |

Each run took under two minutes; there were no failed requests. NSE serves 2019 history from the same endpoint.

### Rules (in `announcement_dates.py`)

- Categories counted: "Outcome of Board Meeting", "Integrated Filing- Financial", "Financial Result Updates" (the 2019 category for the same filing). Intimations, press releases, newspaper copies, analyst-call notices and clarifications are not counted: some of them precede the results (a conference-call notice names the period before the results are out).
- The text must mention financial results, must not be a delay or non-submission notice, and must name a month-end period ("ended September 30, 2026", "ended 30th September, 2026", "ended 30.09.2026", "ended onSeptember 30, 2026", …).
- Time = the later of `an_dt` and `exchdisstime`; its IST date is used.
- Earliest qualifying announcement per (symbol, period end) wins. A missed early announcement can only make the date later.
- At load time, an NSE row that is FIRST_SEEN, ESTIMATED or NONE becomes ANNOUNCED with `available_at` = open of the first NSE session after the announcement date — unless the announcement is on or before the period end or after our own retrieval, in which case the row keeps its quality. The Q4 row and the FY row share a period end, so one announcement serves both.

### Results

Table from all five local batches: 91,306 records, 6,374 qualifying results announcements, 6,121 (symbol, period end) keys, source hash `nse-ann:5af55dc28a16de3c`.

| Period end | Income rows (top 500) | ANNOUNCED after the join | Left as before |
|---|---|---|---|
| 2026-09-30 | 458 | 416 (91%) | 42 FIRST_SEEN |
| 2026-06-30 | 462 | 427 (92%) | 35 ESTIMATED |
| 2019-06-30 | 387 | 332 (86%) | 55 ESTIMATED (the window starts 15 July; early reporters such as TCS and INFY fall before it) |

Upgrades applied by the loader: income 1,175, balance sheet 1,120, cash flow 1,072. Median lag from period end to announcement: 32 days. No row ends with `available_at` on or before its period end (checked over every row of all three builds).

Spot checks: RELIANCE quarter ended 2026-06-30 announced Friday 2026-07-17 → usable from Monday 2026-07-20 09:15 IST; quarter ended 2026-09-30 announced 2026-10-30. TCS 2026-07-09 and 2026-10-08; INFY 2026-07-23 and 2026-10-23; HDFCBANK 2026-07-18 and 2026-10-17.

Why misses happen (53 of the top 500 for the September quarter): ETFs have no results; some outcomes say only "Outcome of the Board Meeting held on 28th October, 2026" with the results in the PDF (HINDUNILVR, ETERNAL, TRENT); one names the period as "30th Sep 26" (COALINDIA). These rows keep FIRST_SEEN or ESTIMATED; nothing is guessed.

### What the operator must run for history

The join is only as deep as the downloaded announcements. To cover the Indian statement history:

```bash
# one request per 31-day window, market-wide; about 130 requests for 2016-2026
python scripts/backtest/download_nse_announcements.py --from 2016-01-01 --to 2026-12-31
```

Size: 11,000–21,000 records and 15–20 MB per month, so roughly 2–2.5 GB of raw JSONL in `backtest-data/raw/nse_announcements/` (iCloud-synced). Depth before 2019 is not verified. After it, `announcement_dates.from_raw_batches(announcement_dates.raw_batches(data_root))` builds the table; pass it to `FundamentalsLoader(..., announcements=...)`. The table's `source` hash is recorded in the loader's provenance.

Doc 11 makes ANNOUNCED backtest-eligible "once the announcement dataset is validated". That validation is a human decision and has not been made. Indian statements stay RESEARCH_ONLY in any case.

## 4. Forward capture (`income_statement_bulk`) — curator built, untested on real data

`income_statement_bulk` was **not fetched** on 2026-12-22: the run stopped at `eod_bulk`, which received HTTP 429 ("Limit Reach … bulk endpoint") after its first date, and the operator has not yet decided the pacing for bulk endpoints. So the bulk curator is tested on fixtures only (`test_bulk_keeps_ns_rows_reads_text_numbers_and_hashes_like_json`), plus the probe's header (`backtest-data/raw/fmp_probe/…/0393_income-statement-bulk.csv`: the same 39 fields as the per-symbol endpoint).

What the curator does with it:

- Keeps `.NS` rows only (the Indian forward capture, doc 10 §3.3); counts the rest by suffix. `.BO` duplicates of NSE listings and BSE-only companies are not stored.
- Reads CSV text as numbers (except `cik` and links), so a bulk row and the per-symbol JSON row for the same values have the same `values_hash` (tested). A period seen first in the per-symbol pull and again in a later bulk capture is therefore the same version, not a revision.
- Rows are FIRST_SEEN when the capture is within 120 days (quarter) or 180 days (year) of the period end, otherwise ESTIMATED. This is what makes the quarterly capture useful: each new Indian quarter gets a `first_seen_at` from our own clock and becomes eligible from the next session, with or without an announcement date.

Cadence: `services/backtesting/providers/refresh.py` already schedules `income_statement_bulk` quarterly for "the two most recently ended calendar quarters" (`fmp_ingest.py refresh-plan`). It notes, correctly, that **FMP's `year`/`period` labels for April–March fiscal years are unverified**: in the per-symbol data FMP labels the quarter ended 2026-09-30 as fiscal year 2027, Q2 (`fiscalYear` "2027", `period` "Q2"), so a request for calendar `year=2026, period=Q3` may not return it. The first real capture should be a `--trial` that checks which `year`/`period` returns the latest Indian quarter. Balance-sheet and cash-flow bulk files were never probed and are not in the catalog.
