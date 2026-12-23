# NSE Trading Calendar Validation and Holiday Quarantine (design)

> 2026-10-01 · READ-ONLY investigation. Nothing was modified, downloaded or deleted: no Parquet file, manifest, snapshot or downloader code changed, and `backtest-data/lake_archive/pre-refresh-20261001/` is untouched. No LLM, no credentials, no network.
> Question answered: **"Which dates in the QuantEmbrace price lake are actual NSE trading sessions?"** Answer for 2026-01-01 → 09-30 is in §3. Method and limits are stated throughout; the one thing still missing is NSE's own official calendar (§4).

## 1. Current ingestion behaviour

```
weekday D (Mon–Fri only; weekends are never requested)
   │  download_bhavcopy.py: URL = …/sec_bhavdata_full_<DDMMYYYY of D>.csv
   ▼
NSE archive answers
   ├─ 404                        → skipped silently (counted as "skipped", never as an error)
   └─ 200 + a file               → saved verbatim as sec_bhavdata_full_<D>.csv
                                    manifest: trading_date = D (the REQUESTED date), sha256, url, downloaded_at
   ▼
normalise_to_parquet: for each raw CSV, d = the date parsed from the FILENAME
   _parse_bhavcopy(csv, d):  timestamp = d @ 15:30 IST      (download_bhavcopy.py:334)
                             the file's own DATE1 column is never read
   ▼
lake row: (symbol, timestamp = D 15:30 IST, close, volume, …)  ← a "trading session" for D
```

`DATE1` appears nowhere in the downloader's parse path (checked by grep). The only validation of the response is the HTTP status. So **whatever NSE returns for D becomes D's session**, and the manifest records D as `trading_date` even when the file says otherwise. The v1 loader `services/shared/universe/feeds/bhavcopy.py:244` has the same assumption ("None for holidays" on 404).

**Repository intent vs reality.** `docs/backtesting/daily-bhavcopy-ingestion-design.md:42` says to "skip weekends and NSE holidays via an NSE calendar". It was never built: `NSE_HOLIDAYS` in the downloader is an empty set and its comment says no list is needed because holidays 404. That assumption is false for the modern source (below).

## 2. Evidence

### 2.1 What the whole raw archive shows (2,556 raw files, 2016-01-01 → 2026-09-30)

| Finding | Number |
|---|---|
| Files whose internal date (`DATE1`; `TIMESTAMP` in legacy files) ≠ filename date | **87**, all in the modern source (2019-08-23 →) |
| …in the legacy source (2016 → 2018) | **0**: the old source 404s on holidays |
| Files with more than one internal date | 0 (the stamp is reliable within a file) |
| Served session is later than the filename date | 0 (the stale file is always *older*) |
| Gap between filename date and served session | 1 day ×68, 2 days ×4, 3 days ×14 (long weekends), **95 days ×1** |
| Byte-identical file pairs | 79 pairs + 1 triple: every one is exactly a holiday file and its source session, nothing else |
| Mismatches by year | 2019: 7 · 2020: 11 · 2021: 14 · 2022: 11 · 2023: 15 · 2024: 15 · **2025: 3** · **2026: 11** |
| One file is an XLSX saved as `.csv` | `08082022`; the parser has a special path for it |

**The behaviour is not uniform.** In 2025, NSE answered 10 holiday dates with a clean 404 (no raw file exists for them) but served a previous-session file for 3 others (2025-10-22, 2025-11-05, 2025-12-25). In 2026 it served a previous-session file for all 11 holidays. So "every holiday" is false: the source returned either a 404 or a previous-session file, and nothing in the repository predicts which.

Other special cases found:
- **Weekend / evening sessions are served as holiday files.** Four holiday-dated files carry a Saturday or Sunday session: 2024-01-22 ← Sat 2024-01-20, 2024-05-20 ← Sat 2024-05-18, 2020-11-16 ← Sat 2020-11-14 (Muhurat), 2019-10-28 ← Sun 2019-10-27 (Muhurat). The real session exists in the archive only under the wrong date, and has **no row of its own** in the lake because weekends are never requested.
- **Self-dated files on days the BSE calendar calls non-sessions:** 2022-10-24, 2024-11-01, 2025-10-21 (Diwali Muhurat evening sessions). They are real sessions and must not be dropped by a calendar-only rule.
- **A 95-day-stale file for a real trading day:** the file for 2019-09-30 carries 2019-06-27's data. A trading day with garbage content, not a holiday.
- **23 BSE-session weekdays with no raw file** (2019-08-26 → 09-27) and 15 BSE-holiday weekdays with none (2019-09-02, 2020-04-14, 2022-08-09, 2024-11-15 and the ten 2025 dates): downloads that 404'd or never ran, and the downloader cannot say which.

### 2.2 The suspicious 2026 dates (every one confirmed)

All eleven: the file is **byte-identical** to the served-session file, and the 6 representative symbols (RELIANCE, TCS, HDFCBANK, INFY, SBIN, ITC) have identical close **and** volume to that session. Share of EQ symbols with identical close: **1.0000** for every date.

| Requested date (lake date) | Day | Served session (file's own `DATE1`) | Previous actual trading date | Byte-identical to source file | Rows (date / source) | Conclusion |
|---|---|---|---|---|---|---|
| 2026-01-15 | Thu | 2026-01-14 Wed | 2026-01-14 | yes | 2390 / 2390 | holiday, not a session |
| 2026-01-26 | Mon | 2026-01-23 Fri | 2026-01-23 | yes | 2395 / 2395 | holiday (Republic Day) |
| 2026-03-03 | Tue | 2026-03-02 Mon | 2026-03-02 | yes | 2423 / 2423 | holiday |
| 2026-03-26 | Thu | 2026-03-25 Wed | 2026-03-25 | yes | 2438 / 2438 | holiday |
| 2026-03-31 | Tue | 2026-03-30 Mon | 2026-03-30 | yes | 2448 / 2448 | holiday; **fake month-end** |
| 2026-04-03 | Fri | 2026-04-02 Thu | 2026-04-02 | yes | 2451 / 2451 | holiday |
| 2026-04-14 | Tue | 2026-04-13 Mon | 2026-04-13 | yes | 2456 / 2456 | holiday |
| 2026-05-01 | Fri | 2026-04-30 Thu | 2026-04-30 | yes | 2455 / 2455 | holiday |
| 2026-05-28 | Thu | 2026-05-27 Wed | 2026-05-27 | yes | 2463 / 2463 | holiday |
| 2026-06-26 | Fri | 2026-06-25 Thu | 2026-06-25 | yes | 2406 / 2406 | holiday |
| 2026-09-14 | Mon | 2026-09-11 Fri | 2026-09-11 | yes | 2637 / 2637 | holiday |

Representative values (2026-09-14 vs 2026-09-11, close / volume): RELIANCE 1257.5 / 8,777,736 both days; TCS 2200.8 both; HDFCBANK 708.25 both; INFY 1037.7 both; SBIN 995.7 both; ITC 259.85 both.

Holiday names are not asserted here (no authoritative source was consulted); the date set matches the BSE calendar exactly (§4).

### 2.3 The list is not complete in a second direction

**One session is missing from the lake: Sunday 2026-02-01.** Independent test: every NSE file carries `PREV_CLOSE`, which should equal the previous session's close. For all 184 self-dated 2026 sessions it matches the previous lake session for a median of **100%** of symbols, except **2026-02-02, which matches only 0.8%** against 2026-01-30. A session therefore happened between them. A Sunday is the only slot; this is consistent with the Union Budget special session. It is **evidenced, not confirmed by a calendar**, and its file was never requested (weekends are skipped). In the lake, the Jan-30 → Feb-2 "daily" return is really two sessions.

### 2.4 Could legitimate consecutive sessions be mistaken for duplicates?

- Using the file's own date stamp: **no, by construction.** A legitimate session always carries its own date, and two different sessions can never have the same `DATE1`.
- Using a content heuristic ("close unchanged for >98% of symbols"): in 2026 the **maximum for any legitimate consecutive pair is 2.0%** (2026-08-21 vs the prior session), far from the 100% of holiday files. A heuristic would also work, but is unnecessary and weaker. **Do not use content similarity as the rule; use the date stamp.**

## 3. Complete 2026 classification (2026-01-01 → 2026-09-30, 195 weekdays)

| Class | Count | Basis |
|---|---|---|
| Confirmed trading day | **184** | NSE file carries its own date for that day, **and** the BSE calendar lists a session, **and** `PREV_CLOSE` continuity holds (except 02-02: see below) |
| Confirmed holiday | **11** | NSE served a previous-session file (internal date ≠ requested), **and** the BSE calendar lists no session |
| Failed download / no file | 0 | every weekday has a raw file |
| Ambiguous | 0 weekdays | none; but see "other" |
| Other | **1 non-weekday** | **2026-02-01 (Sun): evidenced special session, absent from the lake** (§2.3) |

"Confirmed" here means two independent sources agree (NSE's own file stamp and the BSE calendar). **It does not mean NSE's official calendar was consulted**: that is the remaining gap (§4). 2026-02-02 is a confirmed trading day, but its previous-close discontinuity is the signal for the missing Sunday session. The full per-weekday table is in the Appendix. Pre-2026 classification is not claimed here: the same method gives 87 mismatches (§2.1), but 2019–2025 also needs the NSE calendar for the special sessions and the 95-day-stale file.

Do **not** infer "trading day" from the existence of a Parquet file: today every weekday has one.

## 4. Calendar source options

| Option | In repo? | Finding |
|---|---|---|
| NSE's own file stamp (`DATE1`) | yes, in every raw file | **Strongest available for individual files.** It authoritatively says which session a file *contains*. It proves "date D has no session of its own" when `DATE1 ≠ D`, and "D was a session" when `DATE1 = D`. It cannot detect a session that was never requested (weekends) and says nothing for a 404 |
| `exchange_calendars` 4.13.2, calendar **XBOM** | installed in the project's 3.11.8 interpreter, **not declared in any requirements file** (so CI would not have it) | Covers 2006-10-03 → 2026-12-31. For 2026-01-01 → 09-30 it lists exactly the **same 11** weekday non-sessions. Its source is hard-coded **BSE** holidays, not NSE. It disagrees with NSE evidence on special sessions: it lists the Sat 2024-01-20 and Sat 2025-02-01 sessions but **not** the Sat 2024-05-18 session nor the Muhurat evening sessions; it lists no 2026-02-01 session |
| Other calendars / holiday lists in the repo | no | `NSE_HOLIDAYS` is an empty set; there is no holiday YAML/JSON; design docs call for one |
| **NSE's official holiday and special-session list** | no | **Required for an authoritative answer** (NSE trading-holiday circulars / the exchange's holiday master). Not downloaded in this task. It would also be needed to settle Muhurat and weekend special sessions and 2019–2025 |
| Probing weekend archive files for special sessions | no | Would require requesting weekend dates from the NSE archive. Not done |

**Authoritative calendar status: NOT AVAILABLE.** The best defensible position for 2026 is "two independent sources agree on 11 holidays", plus the discovery of Sunday 2026-02-01 from a data discontinuity. The BSE calendar must be treated as a cross-check, not the source of truth.

## 5. Recommended data model (not implemented)

A calendar table, versioned and kept out of the Parquet price rows:

| Field | Meaning |
|---|---|
| `calendar_date` | the requested/calendar day (weekday or weekend) |
| `is_trading_session` | boolean; `true` only when a session's own data exists (`source_file_date == calendar_date`), or a special session is attested |
| `session_date` | the session whose data governs this date: itself if a session, else the previous session. Never used as a price row |
| `source_file_date` | the file's own `DATE1`/`TIMESTAMP`; null if no file |
| `source_file_sha256` | raw file hash, tying the calendar to the immutable raw archive |
| `reason` | `TRADING`, `HOLIDAY`, `WEEKEND`, `SPECIAL_SESSION`, `MUHURAT`, `DOWNLOAD_FAILED`, `STALE_FILE`, `UNKNOWN` |
| `evidence` | which sources agree: `nse_file_stamp`, `bse_xc`, `nse_official`, `prev_close_continuity` |
| `calendar_version` | monotonic ID; any reclassification creates a new version, never an edit |

Rules: the `timestamp` of a price row must come from `source_file_date`; a row is written only when `source_file_date == calendar_date`; `UNKNOWN` and `DOWNLOAD_FAILED` are explicit states, never "assumed trading day" or "assumed holiday".

## 6. Snapshot implications

Snapshots are content-addressed manifests of file path, size and SHA-256; they are immutable records of the bytes a run saw.

| Snapshot | State today | Effect of the correction | Recoverability |
|---|---|---|---|
| `ds-60d030a2873a1295` (new, post-refresh) | pins the refreshed 2026 files **including the 11 holiday rows** | Never edited. It becomes "known-defective, superseded". A corrected lake gets a **new** snapshot ID | Pinned files are the live ones; keep a copy of the pre-correction 2026 Parquet before any rewrite (same archive pattern) |
| `ds-128033093dfdf28c`, `ds-8e978b0170994d13`, `ds-da952bfa382819e0` | already fail verification against the live lake (2,582 changed files); verify cleanly against `lake_archive/pre-refresh-20261001/` | **No change.** They also contain 10 of the 11 holiday rows (all but 09-14), because the July lake already held them | Recoverable from the archive today (verified in the refresh task); **do not move, edit or delete the archive** |
| Older snapshots with 2,400+ missing/modified files | already unverifiable before this work | none | not recoverable |

The correction must **add** (a defect annotation naming the affected snapshot IDs and dates, and a corrected-lake snapshot) and never **mutate**. Journals that referenced the old snapshots stay valid as records of what ran on that data.

## 7. Research impact

Direction of the error matters: a holiday row carries **older** information under a **later** label (the prior session's prices stamped at 15:30 on the holiday). It therefore never gives a run information from after its cutoff. **There is no look-ahead leak from this defect.** The effects are statistical distortion and mis-dated labels, which are conservative in the look-ahead sense but still wrong.

| Area | Effect | Class |
|---|---|---|
| Daily returns | each holiday row has return exactly 0 for every symbol; the next real session's return is correct. 2026 has 11 such rows (5.6% of 195) | distortion |
| Rolling returns / momentum / delivery windows | row-count windows (21, 63, 252 rows) span fewer real sessions: about 5% shorter in a 252-row window with ~11–14 holidays | distortion |
| Volatility | one zero in a 63-row window lowers the estimate by roughly 0.8%; annualisation by row count is slightly off | distortion (small) |
| Moving averages (SMA-200 regime proxy, sma gaps) | repeated price values weigh a session twice | distortion (small) |
| Missing Sunday 2026-02-01 | the Jan-30 → Feb-2 return aggregates two sessions (Budget move), so one "day" is double length | distortion |
| HMM / regime features | the v1 HMM and GBT are untrained stubs, so nothing is contaminated today. A future model trained on rows would learn an artificial zero-volatility state on ~2–6% of days | future risk only |
| Walk-forward windows | month-end = last lake row of the month. **Five month-ends are holiday rows:** 2019-09-30, 2020-11-30, 2022-08-31, 2024-03-29, **2026-03-31**. Prices equal the prior session's, so returns and NAV are unaffected, but the rebalance is dated one trading day late and the "last trading day" is wrong | label error, minor effect on returns |
| Information-cutoff logic | `ResearchDataAPI.at(as_of=<holiday>)` returns the holiday row at that date's 15:30 cutoff. **The freshness guard counts Mon–Fri only, so it reports 0 days of staleness** for a holiday as-of, while the content is a day or more older | freshness mislabel, not look-ahead |
| AI research inputs | technical, risk and regime evidence for 2026-09-30 includes the 2026-09-14 zero-return row inside the 21- and 63-row windows; evidence values are slightly distorted, never from the future | distortion |
| 2026-09-30 itself | a genuine session (`DATE1` = 30-Sep-2026, BSE session): price date correct | none |

## 8. Proposed correction strategy (fail-closed)

Principle: **a date that is not an NSE trading session must never become one because NSE returned an earlier session's file when it was requested.**

1. **Raw stays as it is.** Raw CSVs and their manifests are immutable provenance. The stale files remain, annotated, never deleted.
2. **Validate at the door.** The normaliser reads the file's own date. If it differs from the requested date, the file is **quarantined** (calendar row `HOLIDAY` or `STALE_FILE`), produces **no lake row**, and is reported loudly. An unparseable or multi-date file fails the run.
3. **Fail closed on unknowns.** No file and no recorded reason is `UNKNOWN`/`DOWNLOAD_FAILED`; a research run whose requested date or look-back window touches an `UNKNOWN` date refuses, as the freshness guard does for stale data. The guard should count **sessions** from the calendar, not weekdays.
4. **Corrected lake = a new, versioned artifact** (new snapshot ID, `calendar_version` recorded), built from raw plus the calendar. The existing lake files and snapshots are not edited; a pre-correction copy of the affected Parquet is taken first.
5. **Special sessions** (weekend, Muhurat) need the authoritative calendar plus permission to request weekend dates; until then they are `UNKNOWN`, not silently absent.
6. **Defect registry:** record "holiday-as-session, calendar v0" against the four snapshots and the affected journals.

Nothing in this strategy changes a past research result silently: results computed on the old lake stay reproducible from the archive and are labelled.

## 9. Tests required before implementation

| Test | Asserts |
|---|---|
| Known 2026-09-14 case | the file is classified `HOLIDAY`, yields no lake row, and the 09-11 session is unaffected |
| All 11 known 2026 dates | each is non-session; the served date is the previous actual session; byte-identity with the source is recorded |
| Ordinary trading day (2026-09-30) | one row per symbol, `timestamp` date == `DATE1` |
| Consecutive legitimate sessions | two sessions with identical-looking prices are **both** kept (date stamp rule), including a >98% unchanged synthetic case |
| Missing / failed download | produces `DOWNLOAD_FAILED`/`UNKNOWN`, not a trading day and not a holiday; the research guard refuses a window touching it |
| Duplicate source file | two identical files under different `ingest_date` directories are handled idempotently (one session, both hashes retained) |
| Calendar versioning | a reclassification creates a new `calendar_version`; old versions stay readable; a snapshot records the version it used |
| Snapshot reproducibility | the old snapshots (`ds-128033…`, `ds-8e978b…`, `ds-da952b…`) still verify from the archive after the correction; the corrected lake gets a new ID; old manifests are byte-unchanged |
| Special sessions | a Saturday/Muhurat file whose `DATE1` is a non-weekday is recognised as a session, not dropped |
| 95-day-stale file | a file whose `DATE1` is far older than the requested date is rejected as `STALE_FILE` |
| XLSX-as-csv | the date is still read from inside the file |
| Feature generation across holidays | return/volatility/rolling-window features computed on the corrected lake contain no zero-return holiday rows; month-end is the last real session (2026-03-30, not 03-31); the 2026-02-02 return is flagged as a two-session gap until the Sunday session is resolved |
| Freshness guard | counts sessions, not weekdays; an `as_of` on a holiday resolves to the prior session with staleness reported honestly |
| Boundary | the calendar module is not imported by `qe.ai` unless added to the allowlist test deliberately |

## 10. Summary for the operator

- **Files inspected:** `scripts/backtest/download_bhavcopy.py`, `services/shared/universe/feeds/bhavcopy.py`, `qe/engine/sim.py`, `qe/research/wf_v1.py`, `qe/ai/tools/{regime,market_data}.py`, `qe/data/snapshot.py`, the calendar-related design docs, all 2,556 raw files with their manifests, the 2026 lake Parquet, and the installed `exchange_calendars` package.
- **Suspicious dates:** 11 in 2026 (all confirmed) plus the missing Sunday 2026-02-01; 87 across the modern source since 2019, and 5 fake month-ends (2019-09, 2020-11, 2022-08, 2024-03, 2026-03).
- **Authoritative calendar status:** not available. NSE's official calendar has not been consulted; two independent sources agree on the 2026 holidays.
- **Is implementation safe to begin?** Yes for the additive parts: a calendar artifact and an at-the-door date check, with the corrected lake as a new versioned artifact, are all additive and do not touch existing snapshots. It is **not** safe to rewrite or "clean" the current lake, to drop rows, or to delete anything before the operator has approved the design and decided how to obtain NSE's official calendar. No implementation was done here.

## Appendix: per-weekday classification, 2026-01-01 → 2026-09-30

"PREV_CLOSE continuity" is the share of symbols whose reported previous close equals the previous lake session's close.

| Date | Day | Classification | NSE file's own date (DATE1) | BSE calendar | PREV_CLOSE continuity |
|---|---|---|---|---|---|
| 2026-01-01 | Thu | confirmed trading day | self-dated | session | - |
| 2026-01-02 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-05 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-06 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-07 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-08 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-09 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-12 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-13 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-14 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-15 | Thu | confirmed holiday | served 2026-01-14 | non-session | n/a |
| 2026-01-16 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-19 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-20 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-21 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-22 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-23 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-26 | Mon | confirmed holiday | served 2026-01-23 | non-session | n/a |
| 2026-01-27 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-28 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-29 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-01-30 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-02 | Mon | confirmed trading day | self-dated | session | 0.008 |
| 2026-02-03 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-04 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-05 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-06 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-09 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-10 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-11 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-12 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-13 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-16 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-17 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-18 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-19 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-20 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-23 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-24 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-25 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-26 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-02-27 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-02 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-03 | Tue | confirmed holiday | served 2026-03-02 | non-session | n/a |
| 2026-03-04 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-05 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-06 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-09 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-10 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-11 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-12 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-13 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-16 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-17 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-18 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-19 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-20 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-23 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-24 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-25 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-26 | Thu | confirmed holiday | served 2026-03-25 | non-session | n/a |
| 2026-03-27 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-30 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-03-31 | Tue | confirmed holiday | served 2026-03-30 | non-session | n/a |
| 2026-04-01 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-02 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-03 | Fri | confirmed holiday | served 2026-04-02 | non-session | n/a |
| 2026-04-06 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-07 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-08 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-09 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-10 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-13 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-14 | Tue | confirmed holiday | served 2026-04-13 | non-session | n/a |
| 2026-04-15 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-16 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-17 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-20 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-21 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-22 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-23 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-24 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-27 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-28 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-29 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-04-30 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-01 | Fri | confirmed holiday | served 2026-04-30 | non-session | n/a |
| 2026-05-04 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-05 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-06 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-07 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-08 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-11 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-12 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-13 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-14 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-15 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-18 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-19 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-20 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-21 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-22 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-25 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-26 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-27 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-05-28 | Thu | confirmed holiday | served 2026-05-27 | non-session | n/a |
| 2026-05-29 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-01 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-02 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-03 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-04 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-05 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-08 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-09 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-10 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-11 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-12 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-15 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-16 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-17 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-18 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-19 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-22 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-23 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-24 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-25 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-26 | Fri | confirmed holiday | served 2026-06-25 | non-session | n/a |
| 2026-06-29 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-06-30 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-01 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-02 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-03 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-06 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-07 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-08 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-09 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-10 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-13 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-14 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-15 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-16 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-17 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-20 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-21 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-22 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-23 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-24 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-27 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-28 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-29 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-30 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-07-31 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-03 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-04 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-05 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-06 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-07 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-10 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-11 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-12 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-13 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-14 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-17 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-18 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-19 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-20 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-21 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-24 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-25 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-26 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-27 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-28 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-08-31 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-01 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-02 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-03 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-04 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-07 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-08 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-09 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-10 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-11 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-14 | Mon | confirmed holiday | served 2026-09-11 | non-session | n/a |
| 2026-09-15 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-16 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-17 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-18 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-21 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-22 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-23 | Wed | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-24 | Thu | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-25 | Fri | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-28 | Mon | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-29 | Tue | confirmed trading day | self-dated | session | 1.000 |
| 2026-09-30 | Wed | confirmed trading day | self-dated | session | 1.000 |
