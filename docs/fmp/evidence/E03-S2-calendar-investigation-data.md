# E03-S2 — Calendar v1's uncertain dates and the shared FMP mismatch dates

Generated 2026-12-22T16:43:25+00:00 by `scripts/backtest/nse_calendar_investigation.py`. Raw numbers: `E03-S2-calendar-investigation.json`. This is evidence and a proposal; no calendar, ledger or lake file was changed.

## Uncertain dates in calendar v1

64 dates (UNKNOWN or UNVERIFIED). Evidence per date: the raw NSE file requested for it and the date printed inside, any NSE file printed with this date but filed under a later request, BSE (XBOM) session, rows in each lake root, FMP bars for 7 NSE names (fresh = close or volume differs from FMP's previous bar) and FMP's ^NSEI bar (shown, not counted).

| Date | Day | v1 | NSE file for this date | NSE file printed with this date | XBOM | Legacy rows | Corrected rows | Next session PREV_CLOSE breaks | FMP names (fresh) | FMP ^NSEI | Proposed v2 |
|---|---|---|---|---|---|---:|---:|---:|---|---|---|
| 2019-08-24 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-08-25 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-08-26 | Mon | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-08-27 | Tue | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-08-28 | Wed | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-08-29 | Thu | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-08-30 | Fri | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-08-31 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-01 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-02 | Mon | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-03 | Tue | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-04 | Wed | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-05 | Thu | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-06 | Fri | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-07 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-08 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-09 | Mon | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-10 | Tue | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-11 | Wed | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-12 | Thu | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-13 | Fri | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-14 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-15 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-16 | Mon | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-17 | Tue | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-18 | Wed | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-19 | Thu | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-20 | Fri | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-21 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-22 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-23 | Mon | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-24 | Tue | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-25 | Wed | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-26 | Thu | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-27 | Fri | UNKNOWN CONTINUITY_BREAK_NO_FILE | absent | no | session | 0 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-09-28 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-29 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.9565 (2019-10-01) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-09-30 | Mon | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2019-06-27) | no | session | 1533 | 0 | 0.9565 (2019-10-01) | 7/7 (7) | bar | CONFIRMED REGULAR |
| 2019-10-26 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7706 (2019-10-29) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2019-10-27 | Sun | UNVERIFIED SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE | absent | yes (filed as 2019-10-28, 1470 EQ rows, short session) | closed | 0 | 0 | 0.7706 (2019-10-29) | 4/7 (4) | - | CONFIRMED SPECIAL |
| 2019-10-28 | Mon | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2019-10-27) | no | closed | 1470 | 0 | 0.7706 (2019-10-29) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2020-02-01 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.8872 (2020-02-03) | 6/7 (6) | - | CONFIRMED SPECIAL |
| 2020-02-02 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.8872 (2020-02-03) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2020-11-14 | Sat | UNVERIFIED SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE | absent | yes (filed as 2020-11-16, 1604 EQ rows, short session) | closed | 0 | 0 | 0.7441 (2020-11-17) | 1/7 (1) | - | CONFIRMED SPECIAL |
| 2020-11-15 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7441 (2020-11-17) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2020-11-16 | Mon | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2020-11-14) | no | closed | 1604 | 0 | 0.7441 (2020-11-17) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2021-11-04 | Thu | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2021-11-03) | yes (filed as 2021-11-05, 1665 EQ rows, short session) | closed | 1676 | 0 | 0.7922 (2021-11-08) | 1/7 (1) | bar | CONFIRMED SPECIAL |
| 2021-11-05 | Fri | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2021-11-04) | no | closed | 1665 | 0 | 0.7922 (2021-11-08) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2021-11-06 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7922 (2021-11-08) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2021-11-07 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7922 (2021-11-08) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2023-11-11 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7429 (2023-11-13) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2023-11-12 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7429 (2023-11-13) | 6/7 (6) | - | CONFIRMED SPECIAL |
| 2024-01-20 | Sat | UNVERIFIED SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE | absent | yes (filed as 2024-01-22, 1792 EQ rows) | session | 0 | 0 | 0.7338 (2024-01-23) | 6/7 (6) | - | CONFIRMED SPECIAL |
| 2024-01-21 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.7338 (2024-01-23) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2024-01-22 | Mon | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2024-01-20) | no | closed | 1792 | 0 | 0.7338 (2024-01-23) | 0/7 (0) | bar | CONFIRMED HOLIDAY |
| 2024-03-02 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.651 (2024-03-04) | 6/7 (6) | - | CONFIRMED SPECIAL |
| 2024-03-03 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.651 (2024-03-04) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2024-05-18 | Sat | UNVERIFIED SPECIAL_SESSION_EVIDENCE_IN_QUARANTINE | absent | yes (filed as 2024-05-20, 1892 EQ rows, short session) | closed | 0 | 0 | 0.6261 (2024-05-21) | 6/7 (6) | - | CONFIRMED SPECIAL |
| 2024-05-19 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.6261 (2024-05-21) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2024-05-20 | Mon | UNKNOWN CONTINUITY_BREAK_STALE_FILE | stale (printed 2024-05-18) | no | closed | 1892 | 0 | 0.6261 (2024-05-21) | 0/7 (0) | bar | CONFIRMED HOLIDAY |
| 2025-02-01 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | session | 0 | 0 | 0.758 (2025-02-03) | 7/7 (7) | bar | CONFIRMED SPECIAL |
| 2025-02-02 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.758 (2025-02-03) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2026-01-31 | Sat | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.8373 (2026-02-02) | 0/7 (0) | - | CONFIRMED HOLIDAY |
| 2026-02-01 | Sun | UNVERIFIED CONTINUITY_BREAK_WEEKEND | absent | no | closed | 0 | 0 | 0.8373 (2026-02-02) | 7/7 (7) | bar | CONFIRMED SPECIAL |

Proposed changes: 64 of 64 dates. Reasons: {"WEEKEND_NO_FILE_FMP_NO_BARS": 23, "CONTINUITY_BREAK_LOCATED_BY_FMP_XBOM_SESSION": 25, "HOLIDAY_NO_FILE_FMP_NO_BARS_XBOM_CLOSED": 2, "NSE_FILE_SELF_DATED_UNDER_ANOTHER_REQUEST_FMP_CORROBORATED": 3, "HOLIDAY_STALE_FILE_FMP_NO_BARS_XBOM_CLOSED": 5, "CONTINUITY_BREAK_LOCATED_BY_FMP": 4, "NSE_FILE_SELF_DATED_UNDER_ANOTHER_REQUEST": 2}

## CONFIRMED sessions FMP lacks

| Date | Day | FMP names missing | EQ rows | EQ volume vs a typical day | Short (muhurat) session | v1 type |
|---|---|---:|---:|---:|---|---|
| 2022-10-24 | Mon | 6 | 1794 | 0.12 | True | REGULAR |
| 2024-11-01 | Fri | 6 | 1912 | 0.168 | True | REGULAR |
| 2025-11-20 | Thu | 6 | 2309 | 0.838 | False | REGULAR |

## Shared mismatch dates (FMP close against the corrected lake)

11,697 symbol-dates compared for 20MICRONS, COFORGE, HDFCBANK, INFY, PERSISTENT, RELIANCE, TCS after dividing out FMP's own local adjustment factor; 10 differ by more than 0.1%. Dates where two or more names differ: 2; dates with a single name: 3.

| Date | Names off | Explanation found | Detail |
|---|---:|---|---|
| 2019-10-25 | 5 | {"fmp_is_next_special_session_close": 5} | INFY FMP 648.85 lake 637.45 raw LAST 637.1; TCS FMP 2115.7 lake 2124.95 raw LAST 2121.6; PERSISTENT FMP 599.4 lake 602.55 raw LAST 603.8; HDFCBANK FMP 1237.7 lake 1229.0 raw LAST 1227.9; 20MICRONS FMP 37 lake 36.15 raw LAST 36.15 |
| 2021-02-24 | 1 | {"lake_equals_official_close_fmp_differs": 1} | HDFCBANK FMP 1610 lake 1606.45 raw LAST 1612.0 |
| 2024-07-15 | 1 | {"fmp_is_last_price": 1} | COFORGE FMP 5943 lake 5916.0 raw LAST 5943.0 |
| 2024-07-16 | 2 | {"fmp_is_last_price": 2} | PERSISTENT FMP 4815 lake 4820.45 raw LAST 4815.0; COFORGE FMP 5879.9 lake 5896.9 raw LAST 5879.9 |
| 2025-05-02 | 1 | {"lake_equals_official_close_fmp_differs": 1} | RELIANCE FMP 1419.8 lake 1422.4 raw LAST 1422.5 |

