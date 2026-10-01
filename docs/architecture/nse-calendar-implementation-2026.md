# NSE Session Calendar and Corrected Price Lake — Implementation Report

> 2026-10-01 · data-engineering only. No LLM, Anthropic/Bedrock, AWS, Zerodha, VIX, news, paper trading, broker, risk or execution was touched. Existing lake, raw files, manifests, snapshots and the pre-refresh archive were not modified.
> Design: [nse-trading-calendar-validation.md](nse-trading-calendar-validation.md).

## A. Files changed (all new; nothing existing edited in this task)

| File | Purpose |
|---|---|
| `qe/data/session_calendar.py` | Versioned calendar: `SessionInfo`, `SessionCalendar`, `is_session`, `session_info`, `sessions_between`, `sessions_after`; immutable versioned JSON files with a digest re-checked on load |
| `qe/data/session_ingest.py` | Source-date reading, at-the-door `validate_source`, evidence-based `derive_calendar`, `build_corrected_lake` (quarantine ledger, new root, snapshot) |
| `scripts/backtest/build_corrected_lake.py` | Operator script: `calendar` (derive + save a version) and `lake` (build into a new directory) |
| `governance/calendars/nse-session-v1.json` | Calendar version `v1` (2,596 dated entries, 2019-08-23 → 2026-09-30) |
| `tests/qe/test_session_calendar.py` | 41 tests |
| `docs/architecture/nse-calendar-implementation-2026.md` | this report |

Data written (all new, under gitignored `backtest-data/`): `backtest-data/lake_v2/nse-cal-v1/` (corrected lake, quarantine ledger, calendar copy, snapshot).
Earlier uncommitted work from previous tasks is unchanged by this one.

## B. Deliberately untouched

Confirmed by modification times and hashes: the current lake `backtest-data/lake/` (no file modified since the refresh; the only newer file, `ds-60d030a2873a1295.json`, was created at 15:30, before this task's calendar at 15:56); raw Bhavcopy and manifests (no raw file modified after the refresh); all 16 existing snapshot manifests, including `ds-128033093dfdf28c`, `ds-8e978b0170994d13`, `ds-da952bfa382819e0` and `ds-60d030a2873a1295`; the archive `lake_archive/pre-refresh-20261001/` (2,692 files, 0 hash mismatches against its baseline). Also untouched: `download_bhavcopy.py`, `qe/ai/*`, `qe/engine/*`, `qe/risk.py`, `qe/execution.py`, `qe/live_gate.py`, `qe/killswitch.py`, `qe/config.py`, `services/*`, the boundary and engine-integrity tests, and the paper books. VIX and news data were not touched.

## C. Calendar version and provenance

**`v1`**, digest `6c8f9f4e99c6d8e4fc94402011f2fabd7556acc08a10bdea9b0d1731b8ed7989`, coverage 2019-08-23 → 2026-09-30. Derived from the 1,816 modern raw files (raw-archive digest recorded in the file's provenance). Method: a file that carries its own `DATE1` is a session; the dates between two consecutive sessions are non-sessions only if the later session's `PREV_CLOSE` equals the earlier session's `CLOSE` for at least 90% of symbols (nothing traded in between). Anything not settled stays UNVERIFIED (weekend) or UNKNOWN (weekday).

**Provenance limits, stated in the file:** `authoritative_nse_calendar_consulted: false`. The BSE calendar is recorded per entry as a note (`bse_xc=agree|DISAGREE`) and is never decisive. The 3 disagreements are Muhurat evening sessions (2022-10-24, 2024-11-01, 2025-10-21) that NSE's own file confirms.

| Classification (2,596 dates) | Count |
|---|---|
| Sessions: CONFIRMED, REGULAR (self-dated NSE file) | 1,729 |
| Non-sessions: CONFIRMED HOLIDAY, stale file served | 80 |
| Non-sessions: CONFIRMED HOLIDAY, no file (404), settled by continuity | 13 |
| Non-sessions: CONFIRMED, weekends | 710 |
| UNVERIFIED (weekends inside a continuity break) | 32 (of which 4 have special-session evidence sitting in quarantined files) |
| UNKNOWN (weekdays inside a continuity break: failed download or unprovable) | 32 |
| Weekend/special sessions CONFIRMED in v1 | **0** (the type is supported; no weekend date has its own NSE file) |

The 11 known 2026 stale-holiday dates are all CONFIRMED non-sessions. **2026-02-01 is UNVERIFIED and is not claimed as a session.** The same method surfaced 10 more continuity breaks that coincide with known special sessions (for example the Saturday Budget sessions 2020-02-01 and 2025-02-01, the Muhurat evenings, and the Saturdays 2024-03-02 and 2024-05-18): all stay UNVERIFIED.

## D. Corrected data statistics (`backtest-data/lake_v2/nse-cal-v1`)

| Item | Value |
|---|---|
| Rows | 3,177,544 |
| Symbols | 3,437 |
| Parquet files | 17,272 (+ calendar copy and quarantine ledger as snapshot inputs) |
| Sessions | 1,729 |
| First / latest session | 2019-08-23 / **2026-09-30** |
| Quarantined files | **87** (86 `SOURCE_DATE_STALE`, 1 `SOURCE_DATE_FAR_STALE` = 2019-09-30, 95 days old); by year 2019: 7, 2020: 11, 2021: 14, 2022: 11, 2023: 15, 2024: 15, 2025: 3, 2026: 11 |
| Unknown / unverified dates (not in the lake, calendar) | 32 UNKNOWN + 32 UNVERIFIED (above) |
| Special (weekend) sessions in the lake | 0. Weekend dates in the lake: none |
| Empty files | 0 |

All 11 known 2026 stale dates and 2026-09-14 are in the quarantine ledger with requested date, source date, source path, SHA-256, size, reason, calendar version and digest, and validation timestamp. Raw sources are untouched.
Scope: EQ only; the lake covers the calendar's range (legacy 2016–2018 files and 2019-01 → 08-22 are outside it). INDICES (VIX/NIFTY) are not copied, so VIX is unavailable in this lake until its own refresh.

## E. Snapshot

**`ds-55f743b2f32a4243`** in `backtest-data/lake_v2/nse-cal-v1/_snapshots/` (17,274 files; verifies with 0 problems). Its inputs include `_calendar/nse-session-v1.json` and `_calendar/quarantine.jsonl`, so the calendar version/digest and every quarantine decision participate in the id. Scope metadata records `calendar_version` and `calendar_digest`. It is a separate snapshot directory from the old lake.

## F. Test results

| Suite | Result |
|---|---|
| `tests/qe/test_session_calendar.py` (new) | **41 passed, 0 failed, 0 skipped** |
| Full `tests/qe` | **871 passed, 1 failed, 0 skipped** |
| the 1 failure | the known untracked iCloud duplicate `qe/ai/llm/bedrock 2.py` tripping the (correct) boundary test; not caused by this work |
| Existing suites re-run | boundary 446 + 1 failed (same case), engine-integrity 5 passed, fusion 22 passed, freshness guard 26 passed, snapshot 8 passed |
| ruff (`qe/data`, `qe/ai`, `tests/qe`, the script) | clean |

The 14 designed tests are covered: the 11 known stale dates and 2026-09-14 (rejected, plus checks against the real `v1` file); ordinary day; consecutive sessions, including identical prices; weekend special session representable and valid; missing download, source mismatch, 95-day stale file, unknown date, unverified date; duplicate source file; calendar versioning (different version means different digest and snapshot id); snapshot reproducibility and old data untouched (an existing lake is hashed before and after a build, and a second build into the same directory is refused); features (no zero-return holiday row, rolling window counts real sessions, March month-end is 03-30, the weekend special session remains available); calendar session counting (holidays and weekends not counted, special sessions counted, unknown fails closed).

**Real-data feature validation** (2024-01-01 → 2026-09-30, old lake vs corrected; read-only):

| Check | Old lake | Corrected |
|---|---|---|
| Sessions | 707 | 678 |
| Holiday-as-session rows | 29 (29 dates, all quarantined) | 0 |
| All-zero-return rows (>98% of symbols unchanged) | 27 | **0** |
| 2026 March month-end | 2026-03-31 | **2026-03-30** (rows: 03-27, 03-30, **04-01**, 04-02) |
| 252-row lookback from 2026-09-30 starts | 2025-10-13 | 2025-09-22 |
| 63-row / 21-row starts | 2026-07-03 / 09-01 | 2026-07-02 / 08-31 |
| 63-day volatility, 6 liquid symbols | — | differs by at most 0.1 vol point |
| 252-row return, e.g. SBIN | 8.7% | 12.2% (momentum windows change by up to ~3.5 points) |
| Dates only in the corrected lake | — | none; every corrected date is a v1-confirmed session |

**Special sessions:** 2 of the 29 old-only dates (2024-01-22 and 2024-05-20) carried real Saturday sessions (01-20, 05-18). Those sessions are correctly not mislabelled as Mondays, but their data now lives only in quarantine, so the corrected lake has no row for them (they are UNVERIFIED in v1).

## G. Reproducibility

A second, independent build from the same raw files, the same calendar `v1` and the same validation timestamp, written to a scratch directory, produced the **same snapshot id `ds-55f743b2f32a4243`**, and an identical set of 17,274 `(path, size, sha256)` entries. Row, symbol and file counts matched. The build refuses to run into a non-empty directory and `save_calendar` refuses to overwrite a version, so rebuilds cannot silently replace artifacts. (The synthetic tests also show that a different calendar version, or a different validation timestamp in the quarantine ledger, gives a different snapshot id, as designed.)

## H. Remaining blockers

1. **No authoritative NSE calendar.** `v1` rests on NSE's own file stamps and price continuity; NSE's official holiday/special-session list has not been consulted. Reclassifications must become `v2`, never edits to `v1`.
2. **2026-02-01 (Sunday) remains UNVERIFIED.** Its data discontinuity is strong evidence, but its file was never requested. Resolving it needs permission to request weekend archive files.
3. **Historical special sessions** (Saturday Budget days, Muhurat evenings, the 2024 Saturdays) are UNVERIFIED and absent from the corrected lake; their data sits in quarantined files or was never fetched. 32 weekday dates are UNKNOWN (2019-08/09 download gap and stale-file dates inside continuity breaks).
4. **Freshness guard not updated (deferred, by design).** The guard in `qe/ai/orchestration/graph.py` still counts weekdays (over-counts, so it fails safe, and the five-session threshold is unchanged). Using `SessionCalendar.sessions_after` there needs `qe.data.session_calendar` on the import allowlist in the frozen `tests/qe/ai/test_ai_boundary.py` (`ALLOWED_QE`), which I may not edit, and the guard would need the calendar version supplied by the research config path. The calendar API it needs is built and tested (`sessions_after`: holidays/weekends not counted, special sessions counted, unknown fails closed).
5. **Research is not yet wired to the corrected lake.** `lake_v2/nse-cal-v1` follows the existing layout, so the existing loaders can read it, but no config points at it, and it contains no INDICES (VIX) data.
6. Calendar coverage starts 2019-08-23; 2016–2018 legacy data and 2019-01 → 08 are outside it.

Stopped here: no VIX, news, AI, Anthropic, Bedrock, paper trading, Fusion → Risk or execution work was started.
