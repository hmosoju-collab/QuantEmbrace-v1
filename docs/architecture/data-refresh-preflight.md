# Data Refresh Preflight and Provenance Audit

> 2026-10-01 · READ-ONLY. Nothing was downloaded, refreshed, fetched or modified. No LLM was called.
> Goal: how to refresh the research datasets through **2026-09-30** before the first real AI run. Commands below are **proposed, not executed**.

## 1. Executive summary

**The repository can refresh all three datasets with its existing tools, but not yet cleanly or unattended.**

| Dataset | Existing tool | Ready? |
|---|---|---|
| NSE prices | `scripts/backtest/download_bhavcopy.py` | **Yes**, with explicit `--start/--end`. Gaps are silent, so the post-refresh gap check (§7) is mandatory |
| INDIAVIX | `scripts/backtest/kite_fetch_with_token.py` (wraps `fetch_zerodha_indices.py`) | **Available, needs operator action:** an interactive Kite login with the **real Zerodha API credentials**. Not `VIX_SOURCE_BLOCKED`, but it is a credential decision (§4) |
| NSE announcements | `scripts/backtest/download_nse_announcements.py` + `python -m qe.ai corpus ingest` | **Works, with a provenance limit and a coverage limit** (§5). Wording as of the original date cannot be reconstructed from today's retrieval |

Two findings change the plan:

1. **The freshness guard covers prices only.** It does not check INDIAVIX or the announcements corpus. A stale VIX silently becomes "UNAVAILABLE" evidence (`ResearchDataAPI.index_series` returns `None` unless the last row equals the decision date), and a stale corpus silently becomes "no announcements in the window". So the instruction "if any required dataset is stale, the guard should stop the run" is **not true today**; §7 therefore defines explicit pre-run checks that must be run by hand.
2. **The announcements corpus is a sparse sample, not market coverage:** 307 documents across 22 symbols, fetched in two batches on 2026-09-26 (a market-wide query returned only 13 records for 2 symbols over 17 days; the 295-record batch was symbol-restricted). News for 2026-09-26 → 09-30 therefore has to be fetched **per researched symbol**, and the symbols are only known after prices are refreshed.

## 2. NSE price refresh

| Question | Answer (from `download_bhavcopy.py` and the lake) |
|---|---|
| Downloader | `scripts/backtest/download_bhavcopy.py` |
| Source | NSE archives `nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv` (2019+; legacy `cm…bhav.csv.zip` before 2019), NSE-primed browser session (needs local network, not a sandbox) |
| Arguments | `--start` (default **2016-01-01**), `--end` (default **2025-12-31**), `--base`, `--rate-limit` (1.0 s), `--download-only`, `--normalize-only`, `--year`, `--dry-run` |
| Default range trap | A bare run ends **2025-12-31**, which is why the lake stalled (ADR-042 sharp edge). `--end` must be explicit |
| Output | Raw verbatim CSV: `backtest-data/raw/bhavcopy/ingest_date=<today>/sec_bhavdata_full_DDMMYYYY.csv`. Lake: `backtest-data/lake/ohlcv/market=NSE/segment=EQ/symbol=<SYM>/interval=1d/year=<YYYY>/part-0.parquet` (snappy, IST tz-aware) |
| Schema | `timestamp, symbol, isin, market, segment, interval, open, high, low, close, volume, prev_close, delivery_qty, delivery_pct, source, trust_level` (`source=bhavcopy`, `trust_level=HIGH`) |
| Incremental? | **Yes.** A date is skipped if a file with that name exists anywhere under `--base` (`rglob`) |
| Overwrite? | Raw CSVs are never overwritten. **The normalise phase rewrites every `symbol/year` Parquet for each year in `[start.year, end.year]` from ALL raw CSVs of that year** (it does not append). For 2026 that rewrites about 2,692 files. This is safe only if the raw CSVs for the whole year exist: verified, Jan–Jul 14 2026 are all present (22/20/22/22/21/22/10 files per month) |
| Content hashing | Raw: SHA-256 per file in `ingest_date=*/_manifest.json` (with URL, size, `downloaded_at`). Parquet: no per-file hash |
| Snapshot generated? | **No.** Data snapshots are created by `qe.ai`/`qe` at read time (`create_snapshot`) |
| Failed days | **A 404 (holiday or not yet published) and a non-404 failure both look like "skipped".** The "errors" counter is never incremented, so a transient failure leaves a **silent gap**. There is no holiday list (`NSE_HOLIDAYS` is empty) |
| Weekends/holidays | Weekdays are requested; Sat/Sun skipped; holidays 404 |
| Works for 2026? | Evidence only: raw files for 2026-07-01…07-14 were ingested on 2026-07-15 and parse into the lake. Not tested for 07-15 → 09-30 (no network probe was made) |
| Side effect on old snapshots | Rewriting the 2026 partitions changes their bytes. Any earlier data snapshot that pinned 2026 files (including prior research and paper-session snapshots) will no longer re-verify. Their journals remain valid records, but their manifests would not match the new bytes |

**Proposed command (not executed):**
```bash
python scripts/backtest/download_bhavcopy.py --start 2026-07-15 --end 2026-09-30
```
It downloads the missing days, then normalises only 2026 (start year = end year = 2026).

## 3. (reserved) Paper-trading interaction

The refresh writes only under `backtest-data/raw` and `backtest-data/lake`. It touches no paper state, journals or configs. The paper cadence's own first step is also a lake refresh, so this data will simply be present when that track resumes; no paper state is read or changed here.

## 4. INDIAVIX

| Question | Answer |
|---|---|
| Existing source/downloader | `scripts/backtest/fetch_zerodha_indices.py` (library + CLI) and its wrapper `scripts/backtest/kite_fetch_with_token.py` |
| Source | Zerodha **Kite Connect** `historical_data`, instrument token 264969 (INDIA VIX), daily candles |
| Authentication | **Yes.** `ZERODHA_API_KEY` and `ZERODHA_API_SECRET` (in `.env`, not opened) plus a **fresh single-use `request_token` from an interactive browser login** (token lives about 5 minutes; access tokens expire 07:30 IST). The wrapper exchanges the token in-process and never stores or prints it (no DynamoDB, no LocalStack) |
| Historical range | Daily history is available (the lake holds 2020-01-02 → 2025-12-31, 249 bars in 2025, fetched 2026-06-19). The source supports history, not only the latest value |
| Current latest date | **2025-12-31** (verified: the partition holds 2025-01-01 → 2025-12-31; there is **no 2026 partition at all**) |
| Output | `backtest-data/lake/ohlcv/market=NSE/segment=INDICES/symbol=INDIAVIX/interval=1d/year=<YYYY>/part-0.parquet` |
| Schema | `timestamp, symbol, market, segment, interval, open, high, low, close, volume, source, trust_level` (`source=zerodha_kite`, `trust_level=HIGH`) |
| Provenance | `backtest-data/raw/zerodha_indices/_manifest.json`: per symbol/interval, bars per year, SHA-256, `fetched_at`. License note: personal use, do not redistribute |
| 2026 retrievable? | **Expected yes (same endpoint and token)**, not tested. Last successful pull 2026-06-19 |
| Incremental? | Per **year partition**: an existing partition is skipped unless `--force`. Because no 2026 partition exists, a fetch starting 2026-01-01 writes the whole partition. **If a partial 2026 partition is ever written (for example by an early-day fetch), later runs skip it unless `--force`**, so always pass an explicit `--end` after the close |
| Wrapper trap | `kite_fetch_with_token.py` defaults `--end 2025-12-31` and **runs the vol-premium study afterwards** unless `--no-screen` is passed |

**Status: not `VIX_SOURCE_BLOCKED`.** The source exists and has worked. The blocker is an operator decision: this is the only step that needs **real Zerodha credentials** and a live broker-API login, even though it only reads history. CLAUDE.md's hard block is on real Zerodha credentials during **paper sessions**; this is a separate backtest-data pull, but it should be explicitly approved, run in a shell that is **not** the one used for the AI run, and the token must never reach the AI process. If you decline it, VIX stays UNAVAILABLE in research (the run still works; the regime evidence loses its VIX input). Do not substitute another provider (none is in the repository).

The fetch must start at **2026-01-01**, not 2026-07-15: the 2026 partition does not exist, so Jan–Jul would otherwise be missing.

**Proposed command (not executed; after the browser login yields `<REQUEST_TOKEN>`):**
```bash
python scripts/backtest/kite_fetch_with_token.py --request-token <REQUEST_TOKEN> \
    --indices niftyvix --intervals 1d --start 2026-01-01 --end 2026-09-30 --no-screen
```
It also fetches NIFTY50 for the same period (part of the `niftyvix` bundle; `qe.ai` does not read it).

## 5. NSE announcements

| Question | Answer |
|---|---|
| Source | NSE corporate-announcements JSON API `https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=&to_date=[&symbol=]` |
| Downloader | `scripts/backtest/download_nse_announcements.py` (the only network component of the AI news path), then `python -m qe.ai corpus ingest` (sanitise → injection screen → validate → promote/hold/reject) |
| Arguments | `--from`, `--to` (windows split at 31 days), `--symbols` (comma-separated; default market-wide), `--pause` (1.5 s) |
| Storage | Raw, immutable (opened mode `x`): `backtest-data/raw/nse_announcements/ingest=<UTC stamp>/announcements.jsonl`. Curated, append-only, deduped by `doc_id`: `backtest-data/ai_corpus/curated/announcements.jsonl` |
| Raw wrapper | `{fetched_at (tz-aware), source, endpoint, record}`; the record is NSE's verbatim JSON (`an_dt`, `exchdisstime`, `desc`, `attchmntText`, `attchmntFile`, `sm_name`, `symbol`, `old_new`, `seq_id`, …) |
| Announcement timestamp | `an_dt` (when NSE logged the filing) |
| Dissemination timestamp | `exchdisstime` (when NSE disseminated it). `knowledge_ts = max(exchdisstime, an_dt)` (a date-only item counts as 23:59:59 IST) |
| Download timestamp | `fetched_at` (per request, UTC). Curated documents carry `knowledge_ts`, `fetched_at` and `ingested_at` separately |
| Document versioning | **None.** NSE exposes no revision history through this feed. `doc_id` is a hash of symbol + `knowledge_ts` + headline, so a re-worded record would be a **new document, unlinked to the old one**. Raw batches are immutable, so wording as fetched is retained, but only from the dates you fetched |
| Content hashing | `raw_sha256` of each record; `corpus_hash` over the curated set |
| Can today's retrieval reproduce the original wording? | **Not provably.** The record has no "version time". `old_new` and `difference` fields exist but their meaning is unverified here. For items fetched on 2026-09-26 the wording was captured about 17 h or more after publication |
| Coverage | 307 docs, 22 symbols, knowledge_ts 2026-06-10 → **2026-09-25 17:23 IST**. Last days: one document per day for 09-22, 23, 24, 25. Nothing for 09-26 → 09-30 |
| Ingest guard | Rejects a record whose `knowledge_ts` is after `fetched_at + 5 min` (future-dated). **Nothing compares `fetched_at` to the research cutoff**, so a document fetched *after* the cutoff is accepted and used if its `knowledge_ts` is before the cutoff |

**2026-09-26 → 09-30:** retrievable, but a fetch made on or after 2026-10-01 has `fetched_at` after the 2026-09-30 cutoff. Every such document is **LOOKAHEAD_RISK_UNRESOLVED** (low in practice, because filings are rarely amended within days, but it cannot be proven from the data).

**Proposed commands (not executed):** because market-wide queries return almost nothing, fetch only the researched symbols, over the full 30-day window the news tool reads (2026-08-31 → 2026-09-30):
```bash
python scripts/backtest/download_nse_announcements.py --from 2026-08-31 --to 2026-09-30 --symbols <BASKET_SYMBOLS>
python -m qe.ai corpus ingest
python -m qe.ai corpus status
```
`<BASKET_SYMBOLS>` = the 3 symbols `qe.ai` will research at 2026-09-30, which is known only after the price refresh (read-only check in §6, step 4). Already-curated documents dedupe by `doc_id`.

## 6. Refresh procedure (ordered; NOT executed)

0. **Approvals** (§10). Run the downloaders from a normal terminal, **not** the shell used for the AI run.
1. `brctl`/`ls -lO` check that no lake files are iCloud-`dataless`; fix per `docs/operations/failure-handling.md`.
2. **Prices:** `python scripts/backtest/download_bhavcopy.py --start 2026-07-15 --end 2026-09-30`
3. **VIX:** Kite login in a browser, then the §4 command (needs the real credentials; the operator pastes the request token).
4. **Basket (read-only, no LLM):** after step 2, compute the 3 researched symbols for 2026-09-30 with `qe.ai.tools.quant_view` over the refreshed lake. No script exists for this today; it is a few lines run by hand, and it writes only a data snapshot manifest.
5. **Announcements:** the §5 commands for those symbols, run promptly; record the time.
6. Run the §7 validation. **Only if every check passes**, the next task may proceed to the probe.

## 7. Validation procedure (must pass before any real AI run)

Run each by hand after the refresh; all are read-only.

| # | Check | Pass condition |
|---|---|---|
| P1 | Latest price date: max `timestamp` over `segment=EQ` 2026 files, in IST | **== 2026-09-30** (and ≥ 2,000 symbols have a 2026-09-30 row, vs the usual ~2,000+ listed names per day) |
| P2 | Per-date row count over 2026-07-15 → 09-30 | no date with a row count under about 70% of its neighbours; no duplicate `(symbol, date)` |
| P3 | Gap scan: weekdays in 2026-07-15 → 09-30 with no raw CSV | only dates that are genuine NSE exchange holidays. **There is no holiday calendar in the repository**, so compare the list with NSE's published 2026 holiday list. Each unexplained gap must be re-requested, because a transient failure is indistinguishable from a holiday in the downloader output |
| P4 | Raw integrity: every new CSV has a `_manifest.json` entry; recompute SHA-256 and compare | all match |
| P5 | Schema: the Parquet columns and dtypes equal `PARQUET_SCHEMA`; `trust_level=HIGH`, `source=bhavcopy`; `timestamp` tz = Asia/Kolkata | all pass |
| V1 | VIX latest date: max `timestamp` of `INDIAVIX` | `<= 2026-09-30` **and** `== 2026-09-30`: `index_series` returns `None` unless the last row equals the decision date, so anything earlier is silently UNAVAILABLE. A VIX date earlier than the price date means VIX will not be used |
| V2 | VIX integrity | no duplicate dates; 2026 row count equals the price-calendar count for 2026-01-01 → 09-30; manifest entry present with SHA-256 and `fetched_at`; OHLC ordered, close > 0 |
| N1 | Corpus: every curated document has `knowledge_ts <= 2026-09-30 15:30 IST`, and the corpus contains documents for each researched symbol in the 30 days before the cutoff, or the absence is recorded | pass or recorded |
| N2 | Provenance split: for every document in the window, record `knowledge_ts` (public time) vs `fetched_at` (download time). List all with `fetched_at > 2026-09-30 15:30 IST` | those are flagged `LOOKAHEAD_RISK_UNRESOLVED` in the run report. This is a **manual check**: no code compares them |
| N3 | `python -m qe.ai corpus status` | no held or rejected backlog left unreviewed; `corpus_hash` recorded |
| S1 | Snapshot: `data_snapshot_id` created and recorded; the file list covers the 2026 EQ partitions and INDIAVIX | recorded in the run journal |
| S2 | Guard confirmation (no LLM): a fake-backend `run_research` at `--as-of 2026-09-30` | `RUN_MANIFEST.decision_date == 2026-09-30`, `data_freshness.staleness_trading_days == 0`, `contamination_risk == false` for every signal. This is the only way to see the actual resolved date; use the fake backend and a scratch base-dir so nothing is written to `journals/ai` |

If P1 or V1 fails, stop: the guard already refuses stale **prices**, but VIX and news staleness are caught only by these checks.

## 8. Provenance assessment

| Dataset | Required through | What the timestamp means | Historical version preserved? | Point-in-time safe? |
|---|---|---|---|---|
| NSE prices | 2026-09-30 | `timestamp` is the trading date at the close (15:30 IST). The official bhavcopy file is published **after** the close (evening IST), so the record is stamped before the file existed | Raw CSV retained verbatim with SHA-256; NSE does not restate bhavcopy in practice. The refresh **rewrites** 2026 Parquet from the raw, so only the raw CSVs are the source of record | **Yes for the research use**, with the engine-wide caveat that the close is treated as known at 15:30 IST |
| INDIAVIX | 2026-09-30 | Daily candle dated 00:00 IST for the session; the daily value is the day's close | The manifest stores SHA-256 and `fetched_at`, but the lake keeps only the latest write per year partition, and Kite's data can be revised | **Yes if fetched after the close** (use `--end 2026-09-30` on or after 2026-10-01); a fetch during the session would freeze a partial candle |
| NSE announcements | 2026-09-30 | `knowledge_ts` = max(dissemination, announcement) time = when NSE says it was public. **Not** when the text was captured and **not** the time of any later amendment | Raw batches are immutable, but there is no per-document version history, and re-fetching does not recover earlier wording | **Not proven.** Documents already fetched before the cutoff (2026-09-26, 09-25 and earlier): safe. Documents fetched on or after 2026-10-01: `LOOKAHEAD_RISK_UNRESOLVED` |

Three times that must stay separate for news: **publication/dissemination time** (`knowledge_ts`), **download time** (`fetched_at`), and **document version time** (not available from this source).

## 9. Blockers

1. **Real Zerodha credentials + an interactive login** are required for VIX (operator decision; §4). Without it, VIX stays UNAVAILABLE.
2. **News provenance cannot be fully proven** for anything fetched after the cutoff, and the corpus covers only 22 symbols; research symbols not in the corpus will have no news.
3. **No holiday calendar:** gap detection is manual (P3).
4. **Silent download failures:** the downloader cannot tell a failed day from a holiday.
5. **The freshness guard does not cover VIX or news:** the checks in §7 are manual.
6. **Network not probed:** whether NSE and Kite currently serve data for 2026-07-15 → 09-30 is unverified until the commands run.

## 10. Approval required (operator decisions only)

1. Approve the lake refresh, including the 2026 Parquet rewrite and the loss of byte-verifiability of older snapshots that pinned 2026 files.
2. Decide whether to use the real Zerodha credentials for the VIX history pull (and run it in a separate shell), or proceed with VIX UNAVAILABLE.
3. Accept that announcements fetched after 2026-09-30 15:30 IST are `LOOKAHEAD_RISK_UNRESOLVED` for the first run, or restrict the first run to documents fetched before the cutoff (that means no news for 2026-09-26 → 09-30).
4. Confirm the paper cadence stays untouched by this refresh (it is not restarted here).
