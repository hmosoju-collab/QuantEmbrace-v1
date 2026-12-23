# E03-S1 — Restoring SPY, TLT and GLD 2026 in the US lake, and the downloader fix

2026-12-22. Follows finding F9/F10 of `E03-S1-lake-quality-scan.md`. The operator approved the restore on 2026-12-22, including network fetches from the downloader's own source. Nothing was committed.

## Summary

- **Cause.** `scripts/backtest/download_us_eod.py` `promote_all` wrote each year group of the run's `[start, end]` window straight over `year={Y}/part-0.parquet`. On 2026-07-14 at 16:34:22 UTC it was run with `--symbols SPY,TLT,GLD --start 2026-07-01 --end 2026-07-14`. That replaced three full 2026 partitions with their 6 July rows.
- **Fix.** Promote now merges each year partition with the rows already there: one row per New York date. For a date already in the lake, the existing source values win and every difference is logged. `prev_close` is recomputed and seeded by the previous year. A partition that would not change is not rewritten. A run on a subset of symbols also no longer shrinks `reference/us_universe.json`.
- **Restore.** The three 2026 partitions are back to 129 rows each (2026-01-02 … 2026-07-09). They are **byte-identical** to the files pinned in July: SPY `87a57ff2…` (16,890 B), TLT `b46e6d98…` (16,385 B), GLD `68ef2a99…` (16,999 B). Each partition gained 123 rows.
- **Snapshots.** ds-b9b110ac58d57cae, ds-4ae594d8ce69f9da and ds-52511e0b44aa4384 now verify. ds-1c17970f72458cf2 no longer verifies (see below).

## 1. Root cause, with evidence

| Evidence | What it shows |
|---|---|
| `quarantine/us_eod/_validation_report.json` (before this task; archived) | `generated_at 2026-07-14T16:34:22Z`, `range 2026-07-01 … 2026-07-14`, symbols GLD, SPY, TLT only |
| `reference/us_universe.json` (same time) | `promoted: [GLD, SPY, TLT]`, `first_date 2026-07-01` for each, so the other 94 symbols were dropped from the file |
| Snapshot `ds-1c17970f72458cf2` | Created `2026-07-14T16:34:22Z` (the same second), with scope `start 2026-07-01, end 2026-07-14`. It pins the 9,858-byte SPY file. This is the snapshot stage of the same `--stage all` run |
| Snapshot `ds-52511e0b44aa4384` | Created `16:29:37Z`, five minutes earlier. It pins the full 16,890-byte SPY file, so the files were intact just before the run |
| Quarantine Yahoo JSON | Still the 2026-07-10 fetch: mtime Jul 10, and its sha256 matches `_manifest.json`. The bad run skipped the download because the files existed and `--refresh` was not given. Then validate and promote **re-cut the old raw to the July window** |
| Damaged files | 6 rows, 2026-07-01 … 2026-07-09. `prev_close` on 07-01 is NaN because the shift ran inside the window |
| **Reproduction** | Running the old `promote_all` on the unchanged quarantine raw over 2026-07-01 … 2026-07-14 reproduces all three damaged files **byte for byte**: SPY `7902d1ba…`, TLT `c5d3b805…`, GLD `e2699cea…`. Running it over 2005-01-01 … 2026-07-09 reproduces the pinned originals byte for byte |

The code: in the old `promote_all`, `for year, grp in df.groupby(year): pq.write_table(grp, …/part-0.parquet)`. `df` held only the window's rows, so the write replaced the whole year with them. Nothing in the code read the existing partition.

## 2. The fix (`scripts/backtest/download_us_eod.py`)

- `merge_year_partition(existing, new, seed_close)` merges one partition and returns the merged frame, the logged differences and a `changed` flag:
  - Dates found only in `new` are added.
  - On a date in both, the existing row is kept. Each source column whose value differs (`open, high, low, close, adj_close, volume`) is logged as `kind="source", kept="existing"`.
  - `prev_close` is derived, so it is recomputed over the merged year. Its first row is seeded with the previous year's last close. A changed `prev_close` on an existing row is logged as `kind="derived"`.
- `promote_all` reads each target partition, merges, prints a per-partition line and the first 5 differences, and writes **only if the content changed**. It writes every difference to `quarantine/us_eod/_promote_log.json`.
- `_merge_universe_ref` folds the run's symbols into the existing `us_universe.json`. It keeps the other symbols and widens the first/last dates and the range.
- Tests: `tests/backtest/test_download_us_eod_merge.py`, 7 tests on synthetic fixtures. They cover the 2026-07-14 case, a byte-identical repair of a truncated partition, the `prev_close` seed, a differing source value being kept and logged with no rewrite, appending without duplicates, the universe reference, and a unit test of the merge. `--self-test` still passes. Ruff: the new test file is clean, and the downloader has the same 30 findings it had before. None are new.

## 3. Restore

**Archive** (before any write): `backtest-data/lake_archive/us_restore_2026-12-22/`. `lake_archive/` is the repo's convention: `lake_archive/pre-refresh-20261001/` holds files relative to the lake root (`docs/architecture/price-refresh-2026-09-30.md`), and the FMP loaders treat `lake_archive` as a protected root. Contents:

- `ohlcv/market=US/…/symbol={SPY,TLT,GLD}/interval=1d/year=2026/part-0.parquet`: the damaged files, at their lake-relative paths.
- `backtest-data/quarantine/us_eod/…` and `backtest-data/reference/us_universe.json`: the July-10 Yahoo and Nasdaq raw for the three symbols, plus `_manifest.json`, `_validation_report.json` and `us_universe.json` as they were.
- `SHA256SUMS.txt`: the copies were re-hashed, with 0 differences from the originals.
- `refetch_2026-12-22/`: the fresh fetch, explained next.

**Fresh fetch.** The command was `download_us_eod.py --stage download --symbols SPY,TLT,GLD --start 2005-01-01 --end 2026-12-22 --base …/refetch_2026-12-22`. It used Yahoo through curl_cffi. Yahoo returned history to 2026-12-22 for all three. The Nasdaq verifier timed out three times and was not retried. Compared with the July-10 raw over 2026-01-02 … 2026-07-09, on the same 129 dates:

| Column | SPY | TLT | GLD |
|---|---|---|---|
| open / high / low / close | identical | identical | identical |
| volume | differs on 2026-07-09 only (+65,800; the July fetch had a provisional last bar) | 07-09 only (+15,100) | 07-09 only (+8,400) |
| adj_close | all 129 rows rescaled by 0.994281: the dividends of 2026-09-18 and 2026-12-18 were applied to past prices | all rows rescaled by 0.97235 to 0.97618, the factor changing at 2026-06-01 (dividends of Aug to Dec) | identical (no dividends) |

Across the full history (5,412 dates), `close` is identical on every date.

**Decision: write from the July-10 raw, cross-checked against the fresh fetch.** Writing Jan–Jun from the fresh fetch would have spliced two adjustment bases into `adj_close`. The new rows would carry December's adjustments, while 2025 and earlier and the July rows carry July's. That would create a false step of about 0.6% (SPY) and 2.4% (TLT) at both 2025-12-31→2026-01-02 and 2026-06-30→2026-07-01, which `run_us_rotation_study.py` would read as returns. The July-10 raw is the source record the whole US lake was promoted from. It is still in quarantine and its sha256 matches the manifest. The fresh fetch shows its prices are what Yahoo serves today. Steps:

1. The fixed downloader, on the real lake: `--stage validate` then `--stage promote`, `--symbols SPY,TLT,GLD --start 2026-01-01 --end 2026-07-09`. Validation gave all three WARN with reason `verifier-overlap-short=129d` (coverage 1.0). Promote reported: existing 6 + window 129 → 129 rows, 0 source differences, and 1 `prev_close` recomputed (07-01, NaN → June 30 close). It wrote exactly the three 2026 files; no other file under `market=US` changed.
2. The same merge from the **fresh** fetch, run in `refetch_2026-12-22/` against copies of the restored partitions: 261 differences logged (SPY 129 adj_close + 1 volume, TLT 129 + 1, GLD 1 volume), existing values kept, 0 files written. See `refetch_2026-12-22/quarantine/us_eod/_promote_log.json`.
3. `reference/us_universe.json` was put back to its pre-run bytes (`91673f6e…`). The restore would only have changed `first_date` and `range`. The instrument master records this file's sha256, so it is better left as is.

Rows gained: SPY +123, TLT +123, GLD +123. Each now has 129 rows (2026-01-02 … 2026-07-09), like the other 94 US symbols. The lake was **not** extended past 2026-07-09. Extending only three symbols would leave a ragged lake, and it would change what the RPLITE book reads. That is a refresh of all 97 symbols for the operator to decide on; with this fix, it is now safe.

## 4. Snapshot verification (`qe.data.snapshot.verify_snapshot`, every manifest)

The 20 older manifests are the 19 in `lake/_snapshots` dated before 2026-12-22 21:32 plus `lake_v2/nse-cal-v1` ds-55f743b2f32a4243.

| Snapshot | Before | After |
|---|---|---|
| ds-b9b110ac58d57cae (US, P1 lake) | FAIL 3 | **OK** |
| ds-4ae594d8ce69f9da (US, panel 2014→) | FAIL 3 | **OK** |
| ds-52511e0b44aa4384 (US, panel 2022→) | FAIL 3 | **OK** |
| ds-1c17970f72458cf2 (US, the 2026-07-14 bad run's own snapshot) | OK | **FAIL 3**: it pins the 6-row July files. It verifies with 0 problems when those three files are read from the archive |
| ds-153a53a29e19574b, ds-26849f010ebb2d5f, ds-3e790d7f29ee01ea, ds-489a0e7d52277b1c, ds-60d030a2873a1295, ds-62e9c6a1dc9a2677, ds-709b8f1dd29f7124, ds-e3d57f81dbab9cb8, lake_v2 ds-55f743b2f32a4243 | OK | OK |
| 7 NSE: ds-128033093dfdf28c, ds-380fdf4cd456ea88, ds-80b8dad5c52c2870, ds-8e978b0170994d13, ds-a34297ef0ac542e0, ds-aa7d151cc88bb567, ds-da952bfa382819e0 | FAIL | FAIL, unchanged (NSE `year=2026` rewrites; out of scope) |

Older manifests passing: **10 before, 12 after.** The 16 manifests created today at 21:32 verify before and after. No manifest was edited.

ds-1c17970f72458cf2 and the three July snapshots pin different bytes at the same three paths, so one of them must fail. The July snapshots describe the real lake, and ds-1c17970f72458cf2 describes the damage. The archive keeps ds-1c17970f72458cf2 recoverable. No journal or config references it; only the docs do. The two RPLITE journals reference snapshots that verify again: `journals/rplite-book-20260714T162941Z-bae558d16c5d.jsonl` and `journals/rplite-historical-oos-20260714T101929Z-808353ce3562.jsonl`.

## 5. Data quality of the restored partitions (2026-01-02 … 2026-07-09)

For each of SPY, TLT and GLD, against the 129 XNYS sessions: 0 missing sessions, 0 extra sessions, 0 duplicate dates, 0 OHLC violations, 0 nulls, 0 zero-volume bars. All timestamps are 16:00 America/New_York, and the schema is identical to 2025. The `prev_close` chain is unbroken, including 2025-12-31→2026-01-02. `adj_close/close` never falls by more than 0.1% across 2025–2026. The largest daily move is GLD −10.3% on 2026-01-30. That was a real metals sell-off: SLV fell 28.5% the same day, and both fetches agree.

## 6. Left for the operator

- `reference/us_universe.json` still lists 3 of the 97 symbols because of the 2026-07-14 run. `run_us_rotation_study.py` reads the stock list from it, and the instrument master reads asset types from it, so 94 US symbols have no type. It can be rebuilt with a full promote, which no longer drops symbols.
- `quarantine/us_eod/_validation_report.json` now describes this restore window; the July-10 full-history version was already lost on 2026-07-14. The new file `_promote_log.json` records this run.
- Extending the US lake past 2026-07-09 means a refresh of all 97 symbols. It would re-log `adj_close` differences for every dividend payer and keep the existing values.
