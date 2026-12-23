# NSE Price Refresh — 2026-07-15 → 2026-09-30

> 2026-10-01 · operator-approved price refresh only. **Status: refresh succeeded, but STOPPED on a data-integrity finding (a holiday file stored as a trading day). Nothing was repaired.**
> Not touched: VIX, news corpus, paper cadence, broker, risk, execution, frozen v1, downloader code. No LLM client was created; $0 spent.

## Execution

Preparation (read-only, or additive only):
1. Hashed all 2,692 existing 2026 EQ Parquet files and verified every existing snapshot against the lake (baseline saved outside the repo).
2. Copied those 2,692 files to `backtest-data/lake_archive/pre-refresh-20261001/` (gitignored) and re-hashed the copy: **0 mismatches**.
3. `--dry-run --download-only`: listed the 56 weekdays to request; wrote nothing.

Command executed, exactly as approved, with the default arguments unchanged:
```bash
python scripts/backtest/download_bhavcopy.py --start 2026-07-15 --end 2026-09-30
```
(run with the project's Python 3.11.8). Exit code 0.

## Result

**Download succeeded: 56 new files, 0 skipped, 0 errors.** Normalise phase: 195 CSV files parsed for 2026, 480,242 rows, 2,935 symbols. Stopped afterwards by the integrity finding below.

## Dataset (2026 EQ lake after the refresh)

| Item | Value |
|---|---|
| Earliest date | 2026-01-01 |
| **Latest date** | **2026-09-30** |
| Files | 2,935 symbol/year Parquet files (was 2,692: 243 new symbols) |
| Rows | 480,242 |
| Distinct dates | 195 |
| Symbols with a 2026-09-30 row | 2,669 |
| Empty files / files missing a required column | 0 / 0 |
| Duplicate `(symbol, date)` rows | 0 |

## Integrity

| Check | Result |
|---|---|
| Duplicate dates / duplicate rows | none |
| Malformed or missing columns | none |
| Weekday gaps, 2026-01-01 → 09-30 | **0.** Every weekday has a row. This is not good news (see below) |
| Latest usable date | 2026-09-30 ✓ |

### ⚠ Finding: exchange-holiday files are stored as trading days

For a market holiday, NSE does not return a 404. It serves the **previous trading day's file**. The downloader accepts it, and the normaliser stamps rows from the **filename** date (`trading_date`, `download_bhavcopy.py:334`), not the file's internal `DATE1`. Result: a holiday becomes a full "trading day" carrying the prior day's prices and volumes.

- **New in this refresh:** `sec_bhavdata_full_14092026.csv` has internal date **11-Sep-2026** and is the same content as the 09-11 file. In the lake, RELIANCE shows `close 1257.5, volume 8,777,736` on both 2026-09-11 and 2026-09-14.
- **Pre-existing, same mechanism:** 28 earlier raw files since 2024 (15 in 2024, 3 in 2025, 10 in 2026 before this refresh: 01-15, 01-26, 03-03, 03-26, 03-31, 04-03, 04-14, 05-01, 05-28, 06-26). A lake-level check finds 11 2026 dates whose closes equal the previous date's for more than 98% of symbols: those 10 plus 09-14.
- This explains why there are no weekday gaps: the holiday ambiguity was never visible, because the downloader never reports a holiday.
- **Not resolved:** I did not delete or edit any file, and did not change the downloader. Which dates are genuine exchange holidays vs download failures cannot be decided from the repository (no holiday calendar). The 11 dates above all have an internal date different from their filename date, which is strong evidence of holidays, but that is evidence, not a calendar.
- Effect on research: for `as_of = 2026-09-30` the latest bar is correct, but windowed features (63-day volatility, the delivery factor, drawdown, the SMA-200 regime proxy) contain a few artificial zero-return days (one is inside the last 12 trading days). That is a distortion, not a look-ahead leak.

## Hashes

| Check | Result |
|---|---|
| `raw_files_checked` | 2,556 CSV files = every manifest entry across all 5 `ingest_date` directories (56 new) |
| `hashes_checked` | 2,556; **0 mismatches**; 0 size mismatches; 0 manifest entries without a file; CSV count on disk = manifest count (2,556) |
| `manifest_status` | consistent. The pre-existing manifests were not modified (mtimes unchanged; the new `ingest_date=2026-10-01/_manifest.json` was created by the downloader) |
| Derived data | The normaliser rewrote Parquet in place: of 2,692 pre-existing 2026 files, **110 unchanged, 2,582 changed**, 243 new, 0 removed. Parquet files carry no per-file hash of their own |

## Snapshot

New snapshot ID from the research resolver: **`ds-60d030a2873a1295`** (written to `lake/_snapshots/`, additive). The existing snapshot directory (15 manifests before) was neither deleted nor edited; 16 now exist.

| Snapshot | Files pinning 2026 | Problems before | Problems now |
|---|---|---|---|
| `ds-128033093dfdf28c` (2026-07-15) | 2,692 | 0 | **2,582** |
| `ds-8e978b0170994d13` (2026-07-15) | 2,692 | 0 | **2,582** |
| `ds-da952bfa382819e0` (2026-09-25, the last research run's lake) | 2,692 | 0 | **2,582** |
| `ds-1c17970f72458cf2` | 97 | 0 | 0 (unchanged) |
| `ds-380fdf4cd456ea88`, `ds-aa7d151cc88bb567` | 2,688 | 2,388 | 2,587 |
| `ds-80b8dad5c52c2870`, `ds-a34297ef0ac542e0` | 2,665 | 2,448 | 2,618 |
| `ds-4ae594…`, `ds-52511e…`, `ds-b9b110…` | 97 | 3 | 3 |
| the others (no 2026 files) | 0 | 0 | 0 |

- **Recoverable:** the three snapshots that were intact and now fail (`ds-128033…`, `ds-8e978b…`, `ds-da952b…`) verify with **0 problems** when their 2026 files are read from `backtest-data/lake_archive/pre-refresh-20261001/` and the other years from the live lake.
- The older snapshots (`ds-380fdf…`, `ds-80b8da…`, `ds-a34297…`, `ds-aa7d15…`) were **already unverifiable before today** (about 2,400 modified files each): the lake has been rewritten in place before, in July. Their 2026 bytes were not archived before that and are not recoverable from this copy.
- No manifest was edited to make anything pass.

## Research resolution (existing resolver + guard, no LLM client, no journal)

Called `resolve_research_data(book, 2026-09-30)` on the refreshed lake:

| | |
|---|---|
| `requested_as_of` | 2026-09-30 |
| `actual_price_date` (decision date) | **2026-09-30** |
| `information_cutoff` | 2026-09-30 15:30 IST |
| `staleness_trading_days` | **0** (maximum 5) |
| `snapshot_id` | `ds-60d030a2873a1295` |

## Dry run

Only the resolver and freshness guard were run; `run_research`, `ResearchRunConfig`, `build_client`, the journal and every LLM call were **not**. No journal was written (`journals/ai` still has 6 files). No real credentials were read or used, no network model request was made, **$0 spent**.

## Untouched (current state only)

- **VIX:** unchanged. The lake series ends **2025-12-31**; at the 2026-09-30 decision date it is **not usable** (`index_series` returns `None`).
- **News:** unchanged. 307 documents, latest `knowledge_ts` 2026-09-25 17:23 IST.
- **Paper cadence / books:** not touched; no paper script ran.
- **Broker, risk, execution, frozen v1, the downloader, AI code:** unchanged. No Zerodha credential was used.
- **Existing snapshots and manifests:** not edited or deleted.

## Remaining decision (state only)

The holiday-as-trading-day issue is for the operator to resolve; options and consequences are not recommended here. State: the lake is current to 2026-09-30 and verifiably hashed, and it contains 11 carried-forward dates in 2026 (plus about 18 earlier, in 2024–2025 raw files).
