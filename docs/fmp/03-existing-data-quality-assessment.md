# 03 — Existing Data Quality Assessment

Status: partial, 2026-12-21.

**Scope limit.** The lake was iCloud-evicted during discovery. This assessment is built from manifests, governance files, existing build reports, and the FMP cross-check, which read 12 symbols' files. A full row-level scan of the lake has not been done; section 5 lists what that would cover.

## 1. What is already controlled

| Control | Status | Evidence |
|---|---|---|
| Raw files kept verbatim with SHA-256 | In place | `raw/bhavcopy/*/_manifest.json` |
| Runs pinned to exact bytes | In place | `qe/data/snapshot.py`; 16 manifests |
| Holiday files rejected at ingest | In place for the corrected lake | 87 raw files quarantined: 86 `SOURCE_DATE_STALE`, 1 `SOURCE_DATE_FAR_STALE` (`lake_v2/nse-cal-v1/_calendar/quarantine.jsonl`) |
| Calendar fails closed on uncertain dates | In place | `SessionCalendar.is_session` raises for UNVERIFIED and UNKNOWN |
| Unadjusted prices stored; adjustment at read time | In place | Lake schema; `qe/ai/tools/corporate_actions.py` |
| Low-trust sources quarantined before promotion | In place for US data | `download_us_eod.py` validate and promote stages |
| Fundamentals never invented by a model | In place | `qe/ai/tools/unavailable.py` |

## 2. Known defects and gaps

| # | Issue | Severity | Evidence | Affected consumers |
|---|---|---|---|---|
| Q1 | The legacy NSE lake contains holiday rows: a stale file stamped with the requested date | High | Design note `docs/architecture/nse-trading-calendar-validation.md`; fixed only in `lake_v2` | NSE factor books, which read the legacy root |
| Q2 | Calendar has 32 UNKNOWN weekdays, concentrated in August–October 2019 | Medium | Calendar v1 status counts. FMP has bars on 24–25 of them for every test symbol | Corrected lake has no data for real sessions |
| Q3 | Calendar has 32 UNVERIFIED weekend dates | Low | FMP has bars on several (2020-11-14, 2024-01-20, 2024-03-02, 2024-05-18, 2025-02-01, 2026-02-01) | Special sessions are missing from the corrected lake |
| Q4 | Only the EQ series is kept. A stock that moves to another series disappears for that period | Medium | 20MICRONS: 169 confirmed sessions with no lake bar, FMP has them. Cause is my inference | Any symbol that spent time in a trade-for-trade series |
| Q5 | `isin` is null from 2019 onward | High for integration | `download_bhavcopy.py` | Every cross-provider join |
| Q6 | No symbol history; at least 1,318 lake symbols are absent from the current master | Medium | 3,710 lake symbols against 2,392 master rows | Renames look like a delisting followed by a new listing |
| Q7 | Corporate actions are inferred from price | Medium | Ledger v1: 35 split-or-bonus and 13 consolidation entries are MEDIUM confidence | Adjusted return series |
| Q8 | No dividends, demergers or rights issues in the ledger | Medium | Ledger kinds | Total-return calculations; RELIANCE's 2023 demerger is unhandled |
| Q9 | US universe is survivorship-selected | High for single-stock studies | `download_us_eod.py` docstring | US single-stock strategies |
| Q10 | US prices come from unofficial free endpoints | Medium | Same | Reproducibility of a re-download |
| Q11 | Corrected lake ends 2026-09-30; raw archive ends 2026-09 | Low | Build manifest | Freshness |

## 3. What the FMP cross-check added

Twelve symbols, fixed pass rule of 99% of common dates within 0.1%.

| Check | Result | Reading |
|---|---|---|
| NSE closes, 6 names | 99.87–99.94% agreement | Our Bhavcopy closes are corroborated by an independent source |
| NSE closes, RELIANCE | 45.5% agreement | The disagreement is FMP's adjustment, not our data: a constant 0.923 factor before 2023-07-20 |
| Corporate-action ledger | 4 of 4 events match FMP on date and ratio | The detector is right on these HIGH and MEDIUM entries |
| US closes, 4 names | 99.96–100% agreement | The Yahoo-sourced US lake is corroborated |
| US closes, AAPL | 98.2% | FMP rounds to two decimals; our data is the more precise side |
| NSE holidays | Full agreement on the 13 overlapping dates | Calendar v1 corroborated for 2025-12 to 2026-09 |

The remaining mismatches fall on the same few dates across Indian names (2019-10-25, 2021-02-24, 2024-07-15, 2024-07-16). The cause is unexplained and is an open item; it could be on either side.

## 4. Assessment

- The corrected NSE daily lake is trustworthy on the dates it has. Its weakness is completeness: missing 2019 weekdays, special sessions, and non-EQ periods.
- The legacy lake should not be the source for new work. Moving the factor books off it is a separate decision with paper-trading consequences and is not part of this project.
- The largest structural gap is identity: no ISIN in the rows and no symbol history. Everything in the FMP integration depends on fixing that first.

## 5. Not yet assessed

A full scan needs the lake downloaded from iCloud (about 1.1 GB for both NSE roots and the US lake). It would cover:

- Duplicate rows, non-positive prices, high-below-low bars, zero-volume days per symbol.
- Per-symbol gap counts against calendar v1.
- `prev_close` continuity breaks not explained by the ledger.
- Intraday bar completeness for the 46 Zerodha symbols.
- Options and futures chain completeness per date.

The checks already exist in `services/backtesting/data_quality.py`; the work is running them locally and recording the report. This is story E03-S1 in the roadmap.
