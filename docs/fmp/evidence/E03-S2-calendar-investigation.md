# E03-S2 — The 2019 missing weekdays, the special sessions and the shared mismatch dates

Status: investigation done 2026-12-22. A calendar v2 is **proposed** (section 5). Nothing was changed: no calendar, ledger or lake file was written. Building v2 is a person's decision.

Evidence table per date: `E03-S2-calendar-investigation-data.md`; raw numbers: `E03-S2-calendar-investigation.json`. Both are produced by `scripts/backtest/nse_calendar_investigation.py --hydrate` (read-only; it downloaded 19 evicted raw Bhavcopy files, which changes no content). The lake-wide numbers come from E03-S1 (`E03-S1-lake-quality-scan.md`).

## 1. Summary

| Question | Answer | How sure |
|---|---|---|
| Were 2019-08-26 … 2019-09-30 trading days? | **Yes, 24 of the 26 weekdays.** 2019-09-02 and 2019-09-10 were holidays | Four independent signals agree on every date (section 2) |
| Why does the lake have no bars for them? | **No NSE file was ever obtained.** The downloader treats an HTTP 404 as a holiday and skips it (`download_bhavcopy.py`, "404 = holiday"). The 2019-09-30 file it holds is a copy of 2019-06-27 | The 404 path is in the code; that NSE answered 404 for these dates is my inference |
| Are the weekend dates real sessions? | **10 dates were special sessions** (muhurat, budget-day and other weekend sessions); the other 22 weekend dates were closed | NSE's own files or NSE's own PREV_CLOSE prove a session for every one of the 10; FMP locates which day |
| Are the shared mismatch dates our error or FMP's? | **FMP's.** On every one our close equals NSE's official CLOSE_PRICE. FMP shows the muhurat close (2019-10-25), the last traded price (2024-07-15/16), or a price that is neither (2021-02-24) | Checked against the raw Bhavcopy files |
| Is a calendar v2 warranted? | **Yes.** All 64 uncertain dates in v1 can be settled; 3 sessions v1 calls REGULAR are short muhurat sessions | Section 5 |

## 2. The 2019 missing weekdays (2019-08-26 … 2019-09-30)

Calendar v1 marks 25 weekdays UNKNOWN (`CONTINUITY_BREAK_NO_FILE`, and `CONTINUITY_BREAK_STALE_FILE` for 2019-09-30).

| Signal | What it shows |
|---|---|
| Raw archive | No `sec_bhavdata_full` file at all for 2019-08-26 … 2019-09-27. The file named for 2019-09-30 is printed 2019-06-27 (95 days stale; quarantined as `SOURCE_DATE_FAR_STALE`) |
| Lake | Neither root has a bar on any of the 26 weekdays. The legacy root also has nothing from 2019-01-01 to 2019-08-22 (E03-S1 F2): the same 404-means-holiday path, my inference |
| NSE's own PREV_CLOSE | On 2019-10-01, the first session after the gap, 95.65% of symbols carry a PREV_CLOSE that is not the lake's 2019-08-23 close. NSE saw sessions in between |
| BSE calendar (XBOM, corroborating only) | Sessions on 24 dates; closed on 2019-09-02 and 2019-09-10 |
| FMP, 7 NSE names | Fresh bars (close or volume differs from the previous bar) for all 7 names on exactly the 24 XBOM sessions; none on 2019-09-02 and 2019-09-10. FMP's ^NSEI agrees |

Reading: 24 real sessions and 2 holidays (Ganesh Chaturthi and Muharram, by the public NSE holiday list — my addition, not a file we hold). The gap is missing data, not an uncertain calendar.

What would fill it: NSE's older "cm bhavcopy" ZIP archive, which the downloader already uses before 2019 (`PRE_2019_CUTOFF`), may hold 2019-01-01 … 2019-09-30 — a network fetch, so an operator decision. FMP's Indian bars are not a substitute: doc 07 §5 makes Bhavcopy the only NSE price source, and section 4 shows FMP's closes are not always NSE's official close.

## 3. Weekend and other special sessions

Calendar v1 holds 32 UNVERIFIED weekend dates and 7 UNKNOWN weekdays outside the 2019 gap. Each break in PREV_CLOSE continuity is real; what v1 could not say is on which day the session fell.

| Session (proposed) | Day | NSE's own evidence | FMP fresh bars | XBOM | What it was (public record, my addition) |
|---|---|---|---|---|---|
| 2019-10-27 | Sun | File printed 2019-10-27, filed under the 2019-10-28 request; short session | 4/7 | closed | Diwali muhurat |
| 2020-02-01 | Sat | PREV_CLOSE break on 2020-02-03: 88.7% | 6/7 | closed | Union Budget Saturday |
| 2020-11-14 | Sat | File printed 2020-11-14, filed under 2020-11-16; short session | 1/7 | closed | Diwali muhurat |
| 2021-11-04 | Thu | File printed 2021-11-04, filed under 2021-11-05; short session | 1/7 | closed | Diwali muhurat (regular hours were a holiday) |
| 2023-11-12 | Sun | PREV_CLOSE break on 2023-11-13: 74.3% | 6/7 | closed | Diwali muhurat |
| 2024-01-20 | Sat | File printed 2024-01-20, filed under 2024-01-22; full volume | 6/7 | session | Saturday session before the 2024-01-22 holiday |
| 2024-03-02 | Sat | PREV_CLOSE break on 2024-03-04: 65.1% | 6/7 | closed | Disaster-recovery site session |
| 2024-05-18 | Sat | File printed 2024-05-18, filed under 2024-05-20; short session | 6/7 | closed | Disaster-recovery site session |
| 2025-02-01 | Sat | PREV_CLOSE break on 2025-02-03: 75.8% | 7/7 | session | Union Budget Saturday |
| 2026-02-01 | Sun | PREV_CLOSE break on 2026-02-02: 83.7% | 7/7 | closed | Union Budget Sunday |

The weekday after five of these (2019-10-28, 2020-11-16, 2021-11-05, 2024-01-22, 2024-05-20) has a raw file printed with the special session's date: a stale file, so a holiday. FMP has no stock bar on any of them (FMP's ^NSEI does on 2024-01-22 and 2024-05-20, which is why the index is not counted as evidence). The legacy root holds those stale files as bars (E03-S1 F4).

Three sessions v1 calls CONFIRMED REGULAR are short muhurat sessions — total EQ volume 25–30% of the surrounding median in the corrected lake: **2022-10-24, 2024-11-01, 2025-10-21**. FMP has no bar on the first two for 6 of 7 names. Before calendar coverage the scan also found weekday sessions on BSE holidays, 2017-10-19 and 2018-11-07 (muhurat days, my inference).

## 4. The shared mismatch dates

Method: for the 7 probe names, FMP's non-split-adjusted close against the corrected lake on every common date (11,697 symbol-dates), after dividing out FMP's own adjustment factor (the median ratio over the surrounding 21 dates, which absorbs RELIANCE's 0.914 / 0.923 regimes). 10 symbol-dates differ by more than 0.1%; each was tested against the raw Bhavcopy file of that date.

| Date | Names off | FMP's close is | Detail |
|---|---:|---|---|
| 2019-10-25 (Fri) | 5 | **the 2019-10-27 muhurat close** | INFY 648.85, TCS 2115.70, PERSISTENT 599.40, HDFCBANK 1237.70, 20MICRONS 37.00 are exactly the CLOSE_PRICE of NSE's 2019-10-27 file. Open, high and low are Friday's. FMP wrote Sunday's close onto Friday's bar |
| 2024-07-15 (Mon) | 1 | **the last traded price** | COFORGE 5943.00 = LAST_PRICE; official CLOSE_PRICE 5916.00. TCS (4167.35 = LAST), HDFCBANK, 20MICRONS show the same, within 0.1% |
| 2024-07-16 (Tue) | 2 | **the last traded price** | PERSISTENT 4815.00 and COFORGE 5879.90 = LAST_PRICE; CLOSE_PRICE 4820.45 and 5896.90 |
| 2021-02-24 (Wed) | 1 | neither | HDFCBANK 1610.00; CLOSE_PRICE 1606.45, LAST_PRICE 1612.00. The day of NSE's trading halt and extended session (public record) |
| 2025-05-02 (Fri) | 1 | neither | RELIANCE 0.18% off; our close equals CLOSE_PRICE |

On every date our lake equals NSE's official CLOSE_PRICE. The disagreements are FMP's, and they explain why the probe's agreement is 99.87–99.94% rather than 100%. This is what the E10-S2 cross-check classifies as `fmp_is_last_price` on 2026 dates.

FMP also lacks three CONFIRMED sessions for 6 of 7 names (2022-10-24 and 2024-11-01, both muhurat; 2025-11-20, a full-volume session) and has one stock bar on a CONFIRMED holiday (RELIANCE, 2026-01-15, where NSE's file for that date is a copy of 2026-01-14). FMP cannot be the calendar's authority; it can only help locate a session that NSE's own data already proves.

## 5. Proposal: calendar v2 (not built)

Warranted: v1 leaves 64 dates uncertain, and qe's strict session functions raise on any window that touches them. The evidence settles all 64.

| Change | Dates | Basis | Who decides |
|---|---:|---|---|
| UNVERIFIED → CONFIRMED HOLIDAY (weekend) | 23 | Weekend days with no session once the special session of that weekend is located | Operator |
| UNKNOWN → CONFIRMED HOLIDAY (weekday) | 7 | Stale NSE file or no file; no FMP stock bar; BSE closed: 2019-09-02, 2019-09-10, 2019-10-28, 2020-11-16, 2021-11-05, 2024-01-22, 2024-05-20 | Operator |
| → CONFIRMED SPECIAL, NSE's own file | 5 | 2019-10-27, 2020-11-14, 2021-11-04, 2024-01-20, 2024-05-18: NSE files printed with those dates are already in the raw archive (quarantined under another request) | Operator |
| → CONFIRMED SPECIAL, located by FMP | 5 | 2020-02-01, 2023-11-12, 2024-03-02, 2025-02-01, 2026-02-01: NSE's PREV_CLOSE proves a session; FMP fresh bars say which day | **Governance**: v1 says outside sources are never decisive |
| UNKNOWN → CONFIRMED REGULAR, located by FMP and XBOM | 24 | The 2019 gap, section 2 | **Governance**, as above |
| CONFIRMED REGULAR → CONFIRMED SPECIAL (type only) | 3 | 2022-10-24, 2024-11-01, 2025-10-21: muhurat, 25–30% of normal volume | Operator |

A conservative v2 takes the first three rows and the last one (38 dates: 30 holidays, 5 NSE-filed special sessions, 3 type changes) and leaves the 29 FMP-located sessions UNVERIFIED with a session type, until an NSE file is found for them. The full v2 takes all six rows.

Consequences either way: the 5 NSE-filed special sessions could be added to a new corrected lake root from files we already hold; the other 29 sessions would be calendar sessions with no bars, which consumers in strict mode would see as missing data rather than as an unknown date. That is the honest state; a lake rebuild would need the missing NSE files. v1 stays as it is; a v2 is a new versioned file with its own digest (`qe/data/session_calendar.py`), and changing which calendar the lake build or `qe` reads is a separate decision.

## 6. Open items

- Whether NSE's cm-bhavcopy archive holds 2019-01-01 … 2019-09-30 (one network check by the operator).
- Whether FMP may locate a session that NSE's PREV_CLOSE proves (the governance question in section 5).
- `download_bhavcopy.py` treats every 404 as a holiday; a missing file and a holiday look the same in the raw archive. A change there (record 404s in the manifest) is a code change for its own story.
