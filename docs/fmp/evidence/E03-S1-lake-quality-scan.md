# E03-S1 — Full local quality scan of the daily lake roots

Generated 2026-12-22T16:52:00+00:00 by `scripts/backtest/lake_quality_scan.py` (read-only; the raw numbers are in the JSON next to this file).

## Headline findings

Written after the run, from the numbers below and the JSON. Rerunning the script regenerates the data sections and keeps this one as written. The scan read every daily file of the three roots (22,334 legacy NSE, 17,272 corrected NSE, 2,100 US) after the iCloud-evicted copies were downloaded (41,955 files, `brctl download` per file; no content changed). The series check on 2024-09-27 and 2025-06-13 (F7) was run separately against the raw Bhavcopy files.

| # | Finding | Root | Evidence | Severity |
|---|---|---|---|---|
| F1 | **Rows that break a basic rule: none.** No duplicate (symbol, date), no null or non-positive price, no bar outside low <= open, close <= high and no weekend bar in any root; no zero-volume EQ bar in either NSE root (the US root has one, F11). The per-symbol suite raised no ERROR on any symbol | all | segment tables below | — |
| F2 | **The legacy NSE lake has no bars at all from 2019-01-01 to 2019-08-22** (159 BSE sessions; 2019 holds 68 dates, all from 2019-08-23). The 2018 → 2019-08-23 step is one "daily" return spanning eight months. Any study reading 2016–2019 from this root crosses it | legacy | missing sessions vs XBOM; coverage by year | High for multi-year studies |
| F3 | **Both NSE roots also have no bars for 2019-08-26 … 2019-09-30** (24 sessions, see E03-S2). No raw Bhavcopy file exists for them; the 2019-09-30 file is a copy of 2019-06-27 | legacy, corrected | E03-S2 | Medium |
| F4 | **The legacy lake carries 80 holiday dates (146,245 rows) on calendar v1 CONFIRMED non-sessions, plus 7 dates calendar v1 cannot settle (11,632 rows).** 81 dates repeat the previous bar for every symbol: a stale file stamped with the requested date. This is Q1 of doc 03, now counted; the corrected root has none | legacy | non-session bars; stale dates | High (known, Q1) |
| F5 | **Corrected = legacy minus those rows, exactly.** Inside 2019-08-23 … 2026-09-30 the 3,177,544 common rows are identical in open, close and volume; the legacy root has 157,877 more rows on 87 dates and the corrected root has none of its own | both | corrected against legacy | — |
| F6 | **Special sessions are missing from the corrected lake, and NSE's own PREV_CLOSE proves they happened.** On the session after each of 2020-02-01, 2020-11-14, 2021-11-04, 2023-11-12, 2024-01-20, 2024-03-02, 2024-05-18, 2025-02-01, 2026-02-01 and after the 2019 gap, 63–96% of symbols carry a PREV_CLOSE that is not the lake's previous close | corrected | prev_close continuity; E03-S2 | Medium (Q3) |
| F7 | **Per-symbol holes are mostly series changes, not lost files.** 321,479 symbol-sessions across 1,416 symbols are missing between a symbol's first and last bar in the corrected root. On 2024-09-27, 344 of the 361 missing symbols traded in series BE and 2 in BZ that day (raw Bhavcopy); on 2025-06-13, 231 BE and 2 BZ of 251. The lake keeps EQ only (Q4) | both | missing sessions; raw-file check | Medium (known, Q4) |
| F8 | **ISIN is null on every row from 2019 onward in both NSE roots** (legacy: present only in 2016–2018 rows; corrected: null on all 3,177,544 rows) and on every US row | all | No ISIN column | High for joins (known, Q5) |
| F9 | **SPY, TLT and GLD have no bars from 2026-01-02 to 2026-06-30 in the US lake** (123 sessions each). Their `year=2026` files were rewritten on 2026-07-14 with July only (9,858 bytes, against 16,890 pinned by snapshot ds-b9b110ac58d57cae). These are the three assets of the US RPLITE book | us | missing sessions vs XNYS; snapshot verification | **High** |
| F10 | **Existing snapshots no longer verify where a current-year file was rewritten.** Rehashing every manifest: 7 NSE snapshots (ds-128033093dfdf28c, ds-380fdf4cd456ea88, ds-80b8dad5c52c2870, ds-8e978b0170994d13, ds-a34297ef0ac542e0, ds-aa7d151cc88bb567, ds-da952bfa382819e0) fail on 2,582–2,618 `year=2026` files each, and 3 US snapshots (ds-b9b110ac58d57cae, ds-4ae594d8ce69f9da, ds-52511e0b44aa4384) fail on the three files in F9. Every failure is a `year=2026` partition; the other 9 manifests under `lake/_snapshots` and the corrected root's ds-55f743b2f32a4243 verify. The daily refresh rewrites the current-year partition in place, so a snapshot that pins it stops verifying | legacy, us | Snapshot verification section (`qe.data.snapshot.verify_snapshot` over every manifest) | High for reproducibility |
| F11 | **The US lake is otherwise clean.** No bar on a day NYSE was closed (XNYS), no missing session for 94 of 97 symbols, `adj_close / close` never falls, one zero-volume bar (AMD 2015-01-02) | us | US section | — |
| F12 | `data_quality.py` takes every date in IST. A US close at 16:00 New York is the next calendar day in IST, so its date checks shift US bars by one day; the scan re-stamps US bars on their own trading date before calling it. The module itself is unchanged | tooling | scan docstring | Low |

What this changes in doc 03: Q1, Q4 and Q5 are now measured; F2, F9 and F10 are new. Nothing here was changed in the lake; F2, F9 and F10 are decisions for the operator (refetch 2019-01 … 2019-08 into a new root; restore the three 2026 US files from a re-download into a new build; stop rewriting pinned partitions in place).

## Legacy NSE lake (backtest-data/lake, market=NSE)

| Segment | Rows | Symbols | First | Last | Dates | Dup (sym,date) | Null OHLC | Price <= 0 | Invalid OHLC | Zero volume | No ISIN |
|---|---|---|---|---|---|---|---|---|---|---|---|
| EQ | 4440984 | 3710 | 2016-01-01 | 2026-09-30 | 2556 | 0 | 0 | 0 | 0 | 0 | 3335421 |
| INDICES | 2984 | 2 | 2020-01-01 | 2025-12-31 | 1492 | 0 | 0 | 0 | 0 | 2984 | 2984 |

Files 22334; timestamp types {'timestamp[us, tz=Asia/Kolkata]': 22334}; time of day {'15:30': 4440984, '00:00': 2984}; column sets 2.

**Non-session bars.**

- weekend_dates: 0
- weekend_rows: 0
- calendar_v1_confirmed_non_session_dates_with_bars: 80
- calendar_v1_confirmed_non_session_rows: 146245
- calendar_v1_confirmed_non_session_examples: 2019-10-02 HOLIDAY_STALE_FILE_CONTINUITY (1484 rows), 2019-10-08 HOLIDAY_STALE_FILE_CONTINUITY (1488 rows), 2019-10-21 HOLIDAY_STALE_FILE_CONTINUITY (1486 rows), 2019-11-12 HOLIDAY_STALE_FILE_CONTINUITY (1470 rows), 2019-12-25 HOLIDAY_STALE_FILE_CONTINUITY (1505 rows), 2020-02-21 HOLIDAY_STALE_FILE_CONTINUITY (1465 rows), 2020-03-10 HOLIDAY_STALE_FILE_CONTINUITY (1560 rows), 2020-04-02 HOLIDAY_STALE_FILE_CONTINUITY (1545 rows), 2020-04-06 HOLIDAY_STALE_FILE_CONTINUITY (1544 rows), 2020-04-10 HOLIDAY_STALE_FILE_CONTINUITY (1544 rows)
- calendar_v1_uncertain_dates_with_bars: 7
- calendar_v1_uncertain_rows: 11632
- calendar_v1_uncertain_examples: 2019-09-30 UNKNOWN (1533 rows), 2019-10-28 UNKNOWN (1470 rows), 2020-11-16 UNKNOWN (1604 rows), 2021-11-04 UNKNOWN (1676 rows), 2021-11-05 UNKNOWN (1665 rows), 2024-01-22 UNKNOWN (1792 rows), 2024-05-20 UNKNOWN (1892 rows)
- dates_before_calendar_coverage: 740
- dates_after_calendar_coverage: 0
- pre_coverage_weekday_dates_not_bse_sessions: 2
- pre_coverage_not_bse_examples: 2017-10-19 (1469 rows), 2018-11-07 (1510 rows)

**Missing sessions — calendar v1 CONFIRMED sessions (2019-08-23 … 2026-09-30).**

- sessions in window 1729; sessions with no bar for any symbol 0
- per-symbol holes between first and last bar: 339072 across 1434 symbols; worst QUINTEGRA (1726), BLUECHIP (1654), BLUECOAST (1534), SABEVENTS (1492), GFSTEELS (1488), UNITECH (1453), ATLASCYCLE (1452), TARAPUR (1437), CCCL (1378), NORBTEAEXP (1363)
- dates with most symbols missing: 2024-09-27 (377), 2024-09-20 (375), 2024-10-04 (374), 2024-09-19 (373), 2024-09-26 (372), 2024-09-25 (370), 2024-10-03 (370), 2024-09-18 (368), 2024-09-24 (368), 2024-10-01 (368)

**Missing sessions — exchange_calendars XBOM (corroborating only) (2016-01-01 … 2019-08-23).**

- sessions in window 898; sessions with no bar for any symbol 159 (2019-01-01, 2019-01-02, 2019-01-03, 2019-01-04, 2019-01-07, 2019-01-08, 2019-01-09, 2019-01-10, 2019-01-11, 2019-01-14, 2019-01-15, 2019-01-16, 2019-01-17, 2019-01-18, 2019-01-21, 2019-01-22, 2019-01-23, 2019-01-24, 2019-01-25, 2019-01-28, 2019-01-29, 2019-01-30, 2019-01-31, 2019-02-01, 2019-02-04, 2019-02-05, 2019-02-06, 2019-02-07, 2019-02-08, 2019-02-11, 2019-02-12, 2019-02-13, 2019-02-14, 2019-02-15, 2019-02-18, 2019-02-19, 2019-02-20, 2019-02-21, 2019-02-22, 2019-02-25)
- per-symbol holes between first and last bar: 318558 across 1707 symbols; worst PILANIINVS (862), GLFL (831), INTEGRA (758), GISOLUTION (725), BLUECHIP (716), QUINTEGRA (703), HOTELRUGBY (702), EUROMULTI (693), LCCINFOTEC (684), EBANK (657)
- dates with most symbols missing: 2019-01-01 (1581), 2019-01-02 (1581), 2019-01-03 (1581), 2019-01-04 (1581), 2019-01-07 (1581), 2019-01-08 (1581), 2019-01-09 (1581), 2019-01-10 (1581), 2019-01-11 (1581), 2019-01-14 (1581)

**Stale dates** (more than 50% of symbols repeat the previous bar exactly): 81 dates, 147921 rows. Rows identical to the previous bar on any date: 148033.

- 2019-10-02 (1484/1484), 2019-10-08 (1488/1488), 2019-10-21 (1486/1486), 2019-11-12 (1470/1470), 2019-12-25 (1505/1505), 2020-02-21 (1465/1465), 2020-03-10 (1560/1560), 2020-04-02 (1545/1545), 2020-04-06 (1544/1544), 2020-04-10 (1544/1544), 2020-05-01 (1428/1428), 2020-05-25 (1390/1390), 2020-10-02 (1533/1533), 2020-11-30 (1614/1614), 2020-12-25 (1500/1500), 2021-01-26 (1446/1446), 2021-03-11 (1566/1566), 2021-03-29 (1540/1540), 2021-04-02 (1541/1541), 2021-04-14 (1532/1532), 2021-04-21 (1537/1537), 2021-05-13 (1644/1644), 2021-07-21 (1524/1524), 2021-08-19 (1513/1513), 2021-09-10 (1509/1509), 2021-10-15 (1683/1683), 2021-11-04 (1676/1676), 2021-11-19 (1654/1654), 2022-01-26 (1650/1650), 2022-03-01 (1648/1648), 2022-03-18 (1654/1654), 2022-04-14 (1801/1801), 2022-04-15 (1801/1801), 2022-05-03 (1763/1763), 2022-08-15 (1810/1810), 2022-08-31 (1801/1801), 2022-10-05 (1810/1810), 2022-10-26 (1791/1791), 2022-11-08 (1794/1794), 2023-01-26 (1855/1855), 2023-03-07 (1916/1916), 2023-03-30 (1924/1924), 2023-04-04 (1921/1921), 2023-04-07 (1921/1921), 2023-04-14 (1918/1918), 2023-05-01 (1890/1890), 2023-06-29 (1773/1773), 2023-08-15 (1705/1705), 2023-09-19 (1707/1707), 2023-10-02 (1731/1731), 2023-10-24 (1767/1767), 2023-11-14 (1807/1807), 2023-11-27 (1806/1806), 2023-12-25 (1805/1805), 2024-01-26 (1792/1792), 2024-03-08 (1784/1784), 2024-03-25 (1815/1815), 2024-03-29 (1835/1835), 2024-04-11 (1842/1842), 2024-04-17 (1848/1848), 2024-05-01 (1887/1887), 2024-06-17 (1928/1928), 2024-07-17 (1923/1923), 2024-08-15 (1886/1886), 2024-10-02 (1848/1848), 2024-11-20 (1956/1956), 2024-12-25 (1973/1973), 2025-10-22 (2291/2291), 2025-11-05 (2286/2286), 2025-12-25 (2375/2375), 2026-01-15 (2390/2390), 2026-01-26 (2395/2395), 2026-03-03 (2423/2423), 2026-03-26 (2438/2438), 2026-03-31 (2448/2448), 2026-04-03 (2451/2451), 2026-04-14 (2456/2456), 2026-05-01 (2455/2455), 2026-05-28 (2463/2463), 2026-06-26 (2406/2406)

**prev_close continuity** (tolerance 0.005): 131535 breaks in 4437274 rows (0.029643); 0 on ledger ex-dates. Dates with most breaks: 2026-03-31 (2287), 2026-03-03 (2241), 2026-01-26 (2102), 2026-03-26 (2063), 2026-02-02 (2017), 2026-05-01 (1908), 2026-09-14 (1907), 2026-04-14 (1891), 2026-04-03 (1838), 2026-06-26 (1756).

**Per-symbol suite (`data_quality.run_quality_checks`)**

| Check | Symbols | Rows / items | Examples |
|---|---|---|---|
| corporate_action_gaps | 1914 | 6235 | 20MICRONS: 2019-08-23; 2023-11-28; 21STCENMGM: 2019-08-23; 2019-09-30; 3IINFOTECH: 2019-08-23; 2019-09-30 |
| missing_trading_days | 1434 | 339072 | 20MICRONS: 2023-06-23; 2023-06-26; 21STCENMGM: 2019-10-14; 2019-10-29; 3PLAND: 2019-10-09; 2019-10-10 |
| outlier_jumps | 2039 | 6802 | 20MICRONS: 20MICRONS@2019-08-23 15:30:00+05:30: close=31.45; 20MICRONS@2022-01-10 15:30:00+05:30: close=89.4; 21STCENMGM: 21STCENMGM@2019-08-23 15:30:00+05:30: close=12.05; 21STCENMGM@2019-09-30 15:30:00+05:30: close=17.4; 360ONE: 360ONE@2023-03-02 15:30:00+05:30: close=441.05 |
| symbol_mapping_gaps | 3450 | 3338405 | 20MICRONS: 20MICRONS; 21STCENMGM: 21STCENMGM; 360ONE: 360ONE |

Symbols with at least one ERROR finding: 0.

**Coverage by year**

| Year | Symbols | Rows | Dates |
|---|---|---|---|
| 2016 | 1654 | 369146 | 246 |
| 2017 | 1691 | 368537 | 248 |
| 2018 | 1682 | 367880 | 246 |
| 2019 | 1650 | 100733 | 68 |
| 2020 | 1743 | 390145 | 261 |
| 2021 | 1895 | 408308 | 261 |
| 2022 | 2040 | 457512 | 259 |
| 2023 | 2176 | 471841 | 260 |
| 2024 | 2304 | 489930 | 261 |
| 2025 | 2552 | 536710 | 251 |
| 2026 | 2935 | 480242 | 195 |

## Corrected NSE lake (backtest-data/lake_v2/nse-cal-v1)

| Segment | Rows | Symbols | First | Last | Dates | Dup (sym,date) | Null OHLC | Price <= 0 | Invalid OHLC | Zero volume | No ISIN |
|---|---|---|---|---|---|---|---|---|---|---|---|
| EQ | 3177544 | 3437 | 2019-08-23 | 2026-09-30 | 1729 | 0 | 0 | 0 | 0 | 0 | 3177544 |

Files 17272; timestamp types {'timestamp[us, tz=Asia/Kolkata]': 17272}; time of day {'15:30': 3177544}; column sets 1.

**Non-session bars.**

- weekend_dates: 0
- weekend_rows: 0
- calendar_v1_confirmed_non_session_dates_with_bars: 0
- calendar_v1_confirmed_non_session_rows: 0
- calendar_v1_uncertain_dates_with_bars: 0
- calendar_v1_uncertain_rows: 0
- dates_before_calendar_coverage: 0
- dates_after_calendar_coverage: 0
- pre_coverage_weekday_dates_not_bse_sessions: 0

**Missing sessions — calendar v1 CONFIRMED sessions (2019-08-23 … 2026-09-30).**

- sessions in window 1729; sessions with no bar for any symbol 0
- per-symbol holes between first and last bar: 321479 across 1416 symbols; worst GFSTEELS (1488), UNITECH (1453), TARAPUR (1437), BLUECOAST (1405), GAYAHWS (1336), SUPREMEINF (1329), TCIFINANCE (1284), BLUECHIP (1276), SABEVENTS (1275), NORBTEAEXP (1234)
- dates with most symbols missing: 2024-09-27 (375), 2024-09-20 (373), 2024-10-04 (372), 2024-09-19 (371), 2024-09-26 (370), 2024-09-25 (368), 2024-10-03 (368), 2024-09-18 (366), 2024-09-24 (366), 2024-10-01 (366)

**Stale dates** (more than 50% of symbols repeat the previous bar exactly): 0 dates, 0 rows. Rows identical to the previous bar on any date: 16.

**prev_close continuity** (tolerance 0.005): 19107 breaks in 3174107 rows (0.00602); 1 on ledger ex-dates. Dates with most breaks: 2026-02-02 (2017), 2025-02-03 (1522), 2019-10-01 (1364), 2023-11-13 (1341), 2021-11-08 (1319), 2024-01-23 (1315), 2020-02-03 (1298), 2020-11-17 (1198), 2024-05-21 (1187), 2024-03-04 (1166).

**Per-symbol suite (`data_quality.run_quality_checks`)**

| Check | Symbols | Rows / items | Examples |
|---|---|---|---|
| corporate_action_gaps | 1345 | 2865 | 20MICRONS: 2019-10-01; 2023-11-28; 21STCENMGM: 2025-04-01; 3IINFOTECH: 2019-10-01 |
| missing_trading_days | 1416 | 321479 | 20MICRONS: 2023-06-23; 2023-06-26; 21STCENMGM: 2019-10-14; 2019-10-29; 3PLAND: 2019-10-09; 2019-10-10 |
| outlier_jumps | 1514 | 3280 | 20MICRONS: 20MICRONS@2019-10-01 15:30:00+05:30: close=37.9; 20MICRONS@2022-01-10 15:30:00+05:30: close=89.4; 21STCENMGM: 21STCENMGM@2025-04-01 15:30:00+05:30: close=67.9; 360ONE: 360ONE@2023-03-02 15:30:00+05:30: close=441.05 |
| symbol_mapping_gaps | 3437 | 3177544 | 20MICRONS: 20MICRONS; 21STCENMGM: 21STCENMGM; 360ONE: 360ONE |

Symbols with at least one ERROR finding: 0.

**Coverage by year**

| Year | Symbols | Rows | Dates |
|---|---|---|---|
| 2019 | 1627 | 90297 | 61 |
| 2020 | 1743 | 373418 | 250 |
| 2021 | 1895 | 386278 | 247 |
| 2022 | 2040 | 438189 | 248 |
| 2023 | 2176 | 444395 | 245 |
| 2024 | 2304 | 461929 | 246 |
| 2025 | 2552 | 529758 | 248 |
| 2026 | 2935 | 453280 | 184 |

## US lake (backtest-data/lake, market=US, Yahoo)

| Segment | Rows | Symbols | First | Last | Dates | Dup (sym,date) | Null OHLC | Price <= 0 | Invalid OHLC | Zero volume | No ISIN |
|---|---|---|---|---|---|---|---|---|---|---|---|
| EQ | 515322 | 97 | 2005-01-03 | 2026-07-09 | 5412 | 0 | 0 | 0 | 0 | 1 | 515322 |

Files 2100; timestamp types {'timestamp[us, tz=America/New_York]': 2100}; time of day {'16:00': 515322}; column sets 1.

**Non-session bars.**

- weekend_dates: 0
- weekend_rows: 0
- xnys_closed_dates_with_bars: 0
- xnys_closed_rows: 0

**Missing sessions — exchange_calendars XNYS (2005-01-03 … 2026-07-09).**

- sessions in window 5412; sessions with no bar for any symbol 0
- per-symbol holes between first and last bar: 369 across 3 symbols; worst GLD (123), SPY (123), TLT (123)
- dates with most symbols missing: 2026-01-02 (3), 2026-01-05 (3), 2026-01-06 (3), 2026-01-07 (3), 2026-01-08 (3), 2026-01-09 (3), 2026-01-12 (3), 2026-01-13 (3), 2026-01-14 (3), 2026-01-15 (3)

**Stale dates** (more than 50% of symbols repeat the previous bar exactly): 0 dates, 0 rows. Rows identical to the previous bar on any date: 0.

**adj_close / close ratio**: 515322 rows; falls > 0.1% 0; adj_close above close 0.

**Per-symbol suite (`data_quality.run_quality_checks`)**

| Check | Symbols | Rows / items | Examples |
|---|---|---|---|
| corporate_action_gaps | 17 | 42 | ADBE: 2010-09-22; AMD: 2008-10-07; 2009-11-12; AMZN: 2007-07-25; 2015-07-24 |
| missing_trading_days | 3 | 369 | GLD: 2026-01-02; 2026-01-05; SPY: 2026-01-02; 2026-01-05; TLT: 2026-01-02; 2026-01-05 |
| outlier_jumps | 32 | 114 | AMAT: AMAT@2020-03-16 15:30:00+05:30: close=40.529998779296875; AMD: AMD@2005-01-11 15:30:00+05:30: close=14.859999656677246; AMD@2008-09-30 15:30:00+05:30: close=5.25; AMZN: AMZN@2006-07-26 15:30:00+05:30: close=1.312999963760376; AMZN@2007-04-25 15:30:00+05:30: close=2.8405001163482666 |
| symbol_mapping_gaps | 97 | 515322 | AAPL: AAPL; ABBV: ABBV; ABT: ABT |
| zero_volume | 1 | 1 | AMD: 2015-01-02 15:30:00+05:30 |

Symbols with at least one ERROR finding: 0.

**Coverage by year**

| Year | Symbols | Rows | Dates |
|---|---|---|---|
| 2005 | 88 | 22176 | 252 |
| 2006 | 90 | 22411 | 251 |
| 2007 | 91 | 22774 | 251 |
| 2008 | 93 | 23425 | 253 |
| 2009 | 94 | 23539 | 252 |
| 2010 | 95 | 23818 | 252 |
| 2011 | 95 | 23940 | 252 |
| 2012 | 96 | 23905 | 250 |
| 2013 | 97 | 24444 | 252 |
| 2014 | 97 | 24444 | 252 |
| 2015 | 97 | 24444 | 252 |
| 2016 | 97 | 24444 | 252 |
| 2017 | 97 | 24347 | 251 |
| 2018 | 97 | 24347 | 251 |
| 2019 | 97 | 24444 | 252 |
| 2020 | 97 | 24541 | 253 |
| 2021 | 97 | 24444 | 252 |
| 2022 | 97 | 24347 | 251 |
| 2023 | 97 | 24250 | 250 |
| 2024 | 97 | 24444 | 252 |
| 2025 | 97 | 24250 | 250 |
| 2026 | 97 | 12144 | 129 |

## Snapshot verification

20 manifests rehashed; 10 no longer verify.

| Lake | Snapshot | Created | Files | Not matching | By year |
|---|---|---|---|---|---|
| lake | ds-128033093dfdf28c | 2026-07-15T06:30:02+00:00 | 7548 | 2582 | {"2026": 2582} |
| lake | ds-153a53a29e19574b | 2026-07-14T10:19:13+00:00 | 1130 | 0 | {} |
| lake | ds-1c17970f72458cf2 | 2026-07-14T16:34:22+00:00 | 97 | 0 | {} |
| lake | ds-26849f010ebb2d5f | 2026-12-22T06:17:13+00:00 | 2 | 0 | {} |
| lake | ds-380fdf4cd456ea88 | 2026-07-08T08:39:08+00:00 | 9720 | 2587 | {"2026": 2587} |
| lake | ds-3e790d7f29ee01ea | 2026-12-21T21:45:43+00:00 | 2 | 0 | {} |
| lake | ds-489a0e7d52277b1c | 2026-07-05T09:17:36+00:00 | 3 | 0 | {} |
| lake | ds-4ae594d8ce69f9da | 2026-07-14T10:19:21+00:00 | 1261 | 3 | {"2026": 3} |
| lake | ds-52511e0b44aa4384 | 2026-07-14T16:29:37+00:00 | 485 | 3 | {"2026": 3} |
| lake | ds-60d030a2873a1295 | 2026-10-01T19:30:03+00:00 | 7793 | 0 | {} |
| lake | ds-62e9c6a1dc9a2677 | 2026-12-22T06:17:23+00:00 | 2 | 0 | {} |
| lake | ds-709b8f1dd29f7124 | 2026-09-25T22:18:03+00:00 | 9076 | 0 | {} |
| lake | ds-80b8dad5c52c2870 | 2026-07-05T09:29:16+00:00 | 9697 | 2618 | {"2026": 2618} |
| lake | ds-8e978b0170994d13 | 2026-07-15T06:28:39+00:00 | 9724 | 2582 | {"2026": 2582} |
| lake | ds-a34297ef0ac542e0 | 2026-07-06T06:15:50+00:00 | 7521 | 2618 | {"2026": 2618} |
| lake | ds-aa7d151cc88bb567 | 2026-07-08T08:43:45+00:00 | 7544 | 2587 | {"2026": 2587} |
| lake | ds-b9b110ac58d57cae | 2026-07-10T04:50:06+00:00 | 2100 | 3 | {"2026": 3} |
| lake | ds-da952bfa382819e0 | 2026-09-25T21:57:24+00:00 | 7550 | 2582 | {"2026": 2582} |
| lake | ds-e3d57f81dbab9cb8 | 2026-07-06T04:29:31+00:00 | 12710 | 0 | {} |
| lake_v2/nse-cal-v1 | ds-55f743b2f32a4243 | 2026-10-01T22:20:40+00:00 | 17274 | 0 | {} |

## Corrected against legacy (segment EQ)

- corrected_window_start: 2019-08-23
- rows_only_in_legacy_within_corrected_window: 157877
- dates_only_in_legacy_within_window: 87
- legacy_only_dates_top: 2026-09-14 (2637), 2026-05-28 (2463), 2026-04-14 (2456), 2026-05-01 (2455), 2026-04-03 (2451), 2026-03-31 (2448), 2026-03-26 (2438), 2026-03-03 (2423), 2026-06-26 (2406), 2026-01-26 (2395)
- rows_only_in_corrected: 0
- corrected_only_dates_top: 
- common_rows: 3177544
- common_rows_with_different_values: 0
- different_value_examples: 

