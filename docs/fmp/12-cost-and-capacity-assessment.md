# 12 — Cost and Capacity Assessment

Status: 2026-12-21. Existing figures are measured from file metadata. Forward figures are estimates built on doc 10's assumptions.

## 1. Existing local storage

| Area | Logical size | Files |
|---|---|---|
| NSE lake, legacy (daily and intraday) | 744 MB | 22,749 |
| NSE lake, corrected | 326 MB | 17,276 |
| US lake | 48 MB | 2,100 |
| Options and futures | 48 MB | 2,280 |
| Raw Bhavcopy | 624 MB | 2,562 |
| US raw responses | 140 MB | 195 |
| Archive of the pre-refresh lake | 42 MB | 2,692 |
| FMP probe run | 125 MB | 394 |
| Total | about 2.1 GB | about 50,000 |

The data sits in an iCloud-synced folder and is evicted from local disk when idle. That costs nothing but makes every read wait on a per-file download.

## 2. Incremental storage from FMP

| Item | Estimate | Assumption |
|---|---|---|
| Raw responses, Waves 1–6 | about 2.5 GB | 13 GB decoded, JSON stored gzip-compressed at about 7:1, bulk CSV at about 4:1 |
| Curated US prices | about 1.4 GB | Today's US lake is 0.49 MB per symbol for 22 years; 1,500 symbols over up to 40 years |
| Curated fundamentals, both markets | under 300 MB | Parquet compresses repeated numeric columns well |
| Reference tables | under 50 MB | |
| Total after Waves 1–6 | about 4–5 GB | |
| Growth after backfill | under 100 MB per month | Daily bulk file plus refreshes |

Raw JSON retention: keep everything, compressed. It is the only record of what FMP said on a given day, which is what the revision control in doc 11 depends on. At these sizes there is no reason to expire it.

## 3. Processing

| Workload | Engine | Capacity view |
|---|---|---|
| Per-symbol reads, panels | pandas + pyarrow, as today | Unchanged |
| Curation of fundamentals and reference | pandas | Tens of thousands of small JSON files; minutes |
| Whole-market scans, quality reports | DuckDB, optional | Reads the Parquet in place; no stored database file needed |
| Memory | A laptop | The largest single frame is a daily panel for one market: a few hundred MB |

Nothing here needs distributed compute.

## 4. Databases and services

| Item | Decision | Cost |
|---|---|---|
| PostgreSQL | Not added | None |
| MinIO | Not added | None |
| Job and usage tracking | JSONL files; under 10 MB per year | None |

## 5. FMP consumption

| Measure | Allowance | Backfill estimate | Steady state |
|---|---|---|---|
| Bandwidth, trailing 30 days | 150 GB | about 13 GB decoded if run inside one month (9%) | under 1 GB per month |
| Calls | 3,000 per minute published | about 33,000 in total at 5 per second | a few hundred per week |
| Subscription | Already paid; list price $139 per month | No change | No change |

The probe itself used 125 MB decoded, 62 MB on the wire.

Unknowns: whether FMP meters decoded or wire bytes, and what the asterisk on the rate limit means. The usage ledger and FMP's dashboard, compared after Wave 1, will settle the first.

## 6. Future AWS S3 storage

Not proposed now. For sizing only: the whole tree after Waves 1–6 is about 7 GB. At S3 Standard's list price of a few US cents per GB-month, that is well under one US dollar per month, plus negligible request charges. The layout already matches the bucket layout in `docs/backtesting/aws-data-lake-contract.md`, so migration is a sync of the directory tree. No recurring cloud cost is introduced without explicit approval.

## 7. Backup and recovery

| Asset | Rebuildable? | Current protection | Recommendation |
|---|---|---|---|
| Raw NSE files | Mostly, from NSE archives, slowly and behind a bot shield | iCloud sync | Keep; add one offline copy |
| Raw FMP responses | No. A re-pull returns today's view, not the view of the day it was taken | iCloud sync, once written | Treat as irreplaceable; include in the offline copy |
| Curated tables | Yes, from raw | iCloud sync | No extra protection needed |
| Governance files, configs, code | In git | Git remote | Unchanged |
| Snapshots | Yes, if curated files are intact | With the lake | Unchanged |

One offline copy means an external disk or a single archive bucket, refreshed monthly. That is an operator choice with a small one-off cost; it is recommended, not assumed.

## 8. Capacity risks

| Risk | Likelihood | Effect | Mitigation |
|---|---|---|---|
| iCloud eviction stalls jobs | Already happening | Jobs hang at near-zero CPU | Pre-flight check for evicted files in every job that reads the lake; consider moving `backtest-data/` out of the synced folder (operator decision) |
| Small-file count grows past 100,000 | Likely within the US price wave (1,500 symbols × up to 40 years) | Slow directory scans and slow sync | Write the new US root with one file per symbol, not per symbol-year; the loader contract allows it only if `resolve_files` is taught the layout, so this is decided in that wave's story |
| Bandwidth ceiling reached mid-backfill | Low | Job stops | Ceiling at 50%; waves run separately |
| FMP changes row caps or schemas | Medium over a year | Validation failures | Caps live in the catalog; schema drift fails loudly |

## 9. Cost summary

| Item | One-off | Recurring |
|---|---|---|
| FMP subscription | — | Existing; unchanged |
| Local disk | About 5 GB | — |
| New services | None | None |
| Cloud | None | None |
| Optional offline backup | A disk or a small archive bucket | Near zero |
