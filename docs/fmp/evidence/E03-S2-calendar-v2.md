# E03-S2: NSE session calendar v2 (conservative option)

Status: built 2026-12-22 after the operator approved the conservative option of `E03-S2-calendar-investigation.md` section 5. It is not committed, and nothing reads it yet: the `qe` configs, `build_corrected_lake.py`, `pit.py` and the curators still read v1. Switching any of them to v2 is a separate operator decision.

| | |
|---|---|
| File | `governance/calendars/nse-session-v2.json` |
| Builder | `scripts/backtest/build_nse_calendar_v2.py` (`show`, `verify`, `build`) |
| v2 digest | `fbddb67f23bc0ca021b080bc7eb8d5c0ee87a1f7a29894abd65f2674957ab85b` |
| Built from | v1, digest `6c8f9f4e99c6d8e4fc94402011f2fabd7556acc08a10bdea9b0d1731b8ed7989` (v1 itself is unchanged) |
| Coverage | 2019-08-23 … 2026-09-30, the same as v1 |
| Tests | `tests/qe/test_session_calendar_v2.py` |

v2 is v1 plus a list of declared changes. Every other entry is copied from v1 unchanged. The loader in `qe/data/session_calendar.py` reads v2 as it is, so no code change was needed. The file header (`provenance`) lists every change, with its v1 state and its v2 state. It also lists the dates held back and the sessions left unsettled.

## What changed: 33 dates, not 38

| Change | Proposed | In v2 | Evidence recorded on each entry |
|---|---:|---:|---|
| Weekend UNVERIFIED → CONFIRMED HOLIDAY | 23 | **18** | 6 settled by NSE's own continuity around an NSE-filed session; 12 in the 2019 gap (outside sources, see below) |
| Weekday UNKNOWN → CONFIRMED HOLIDAY | 7 | **7** | 5 stale files settled by NSE continuity (2019-10-28, 2020-11-16, 2021-11-05, 2024-01-22, 2024-05-20); 2019-09-02 and 2019-09-10 by outside sources |
| → CONFIRMED SPECIAL, from NSE's own file | 5 | **5** | 2019-10-27, 2020-11-14, 2021-11-04, 2024-01-20, 2024-05-18 |
| CONFIRMED REGULAR → CONFIRMED SPECIAL (type only) | 3 | **3** | 2022-10-24 (0.287 of the surrounding median volume), 2024-11-01 (0.296), 2025-10-21 (0.252) |

### How each date was checked again

I did not copy the proposal's table. I recomputed each date with `build_nse_calendar_v2.py verify` from local files only: no network calls, and no iCloud-evicted file was opened. All the evidence holds.

- **The 5 NSE-filed sessions.** For each one:
  - The raw file requested for the next date has a single DATE1 equal to the special date.
  - Its sha256 is the same one v1 recorded.
  - NSE's PREV_CLOSE matches on both sides, with continuity 1.0000 in every case: previous v1 session → special session → next v1 session. (The neighbour sessions' close and prev_close come from the corrected lake `lake_v2/nse-cal-v1`, because their raw files are evicted. That lake's close is NSE's CLOSE_PRICE.)
  - EQ volume against the median of the 10 sessions on each side is 0.201, 0.288, 0.233, 0.744 and 0.190. Four of the five are short sessions. 2024-01-20 had full volume but fell on a Saturday.
  - None of the 5 is in the corrected lake yet.
- **The 11 dates around those sessions.** With the session admitted, v1's own rule settles every other day between its neighbours. They get v1's reason codes (`WEEKEND_NO_SESSION_CONTINUITY`, `HOLIDAY_STALE_FILE_CONTINUITY`) and v1's source. Each one's governing session is the special session or the session before it. XBOM is closed and FMP has no bar on any of them.
- **The 14 dates in the 2019 gap.** These are 12 weekend days plus 2019-09-02 and 2019-09-10.
  - No NSE raw file exists for any of them.
  - XBOM is closed on all 14, and FMP has a bar for none of its 7 names.
  - XBOM's sessions in the gap are exactly the 24 weekdays where FMP shows fresh bars for all 7 names.
  - NSE's own data says nothing about any single day here, so **outside sources decide these 14**. The source is recorded as `bse_calendar+fmp_absence`, and each entry says so.
  - `governing_session_date` is null after 2019-08-25 because the previous session is itself unsettled.
- **The 3 type changes.** These stay sessions and stay CONFIRMED. Their volume share was recomputed from the corrected lake.

## Dates that did not hold up: left as in v1

**2020-02-02, 2023-11-11, 2024-03-03, 2025-02-02, 2026-01-31.** Each is the other day of a two-day weekend. NSE's PREV_CLOSE proves exactly one session in that weekend, and only FMP places it on the neighbouring day (2020-02-01, 2023-11-12, 2024-03-02, 2025-02-01, 2026-02-01). Calling one day a CONFIRMED holiday would confirm FMP's location of the session by elimination. The conservative option leaves that to governance.

The evidence the proposal cites for these 5 dates is accurate: no file, XBOM closed, no FMP bars. What fails is the reasoning: the proposal's own basis for them ("once the special session of that weekend is located") does not apply when that session stays UNVERIFIED. These 5 dates are settled by the same decision as the full v2.

## What did not change

- **The 29 FMP-located sessions.** The 24 weekdays of the 2019 gap stay UNKNOWN, and the 5 weekend sessions stay UNVERIFIED, all exactly as in v1. No session type is attached. In v1's schema a non-session is always typed HOLIDAY, so writing SPECIAL or REGULAR on an entry that is not a session would invent a meaning v1 does not have.
- **What consumers see.** Strict functions still refuse any window that touches these 29 dates or the 5 held-back dates. They now answer around the 5 NSE-filed sessions. For example, `sessions_between(2019-10-25, 2019-10-29)` returns `[10-25, 10-27, 10-29]`.
- **The lake.** The 5 NSE-filed sessions are calendar sessions with no bars in `nse-cal-v1`. A corrected lake built on v2 could admit them from files we already hold. That is a separate decision.

## Open questions

1. **Governance for the full v2.** May FMP locate a session that NSE's own PREV_CLOSE proves? If yes:
   - the 29 sessions become CONFIRMED;
   - the 5 held-back weekend dates become CONFIRMED HOLIDAY;
   - the 2019-gap holidays get governing sessions.

   v1's provenance says outside sources are never decisive. v2 already relaxes that for 14 holidays, by the operator's approval, and says so in its provenance. A full v2 would extend it to sessions.
2. **The outside-source holidays.** Should the 14 gap holidays wait for an NSE file? NSE's older cm-bhavcopy archive may cover 2019-01-01 … 2019-09-30. Checking it needs one network fetch, which is the operator's call.
3. **Switching readers.** Should `qe`, `build_corrected_lake.py`, `pit.py` and the curators move from v1 to v2? Not done here.
